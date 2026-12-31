"""Creates the tables in an empty database and updates older ones. Every statement
is repeatable, because this runs each time the server starts."""
import re
from contextlib import contextmanager

import psycopg

from db.bin import BIN_ID
from db.database import DATABASE_URL, get_db
from db.spaces import adopt
from db.projects import PROJECTS_ID
from project.disk import BINARY_DOCUMENTS, MAX_READ_BYTES, MEDIA_BYTES

STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS folders (
        id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name       text NOT NULL,
        parent_id  uuid REFERENCES folders(id) ON DELETE CASCADE,
        created_at timestamptz DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_folders_parent ON folders (parent_id)",
    """
    CREATE TABLE IF NOT EXISTS files (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        display_name text NOT NULL,
        folder_id    uuid REFERENCES folders(id) ON DELETE CASCADE,
        disk_path    text NOT NULL,
        file_type    text,
        size_bytes   bigint,
        created_at   timestamptz DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_files_folder ON files (folder_id)",
    # a folder on this computer that is shown and searched where it is. Everything
    # in it has its project_id, so removing the project removes all of that.
    """
    CREATE TABLE IF NOT EXISTS projects (
        folder_id   uuid PRIMARY KEY REFERENCES folders(id) ON DELETE CASCADE,
        root        text NOT NULL UNIQUE,
        status      text NOT NULL DEFAULT 'indexing',
        error       text,
        revision    int NOT NULL DEFAULT 0,
        last_update jsonb,
        created_at  timestamptz NOT NULL DEFAULT now()
    )
    """,
    """ALTER TABLE folders ADD COLUMN IF NOT EXISTS project_id uuid
       REFERENCES projects(folder_id) ON DELETE CASCADE""",
    """ALTER TABLE files ADD COLUMN IF NOT EXISTS project_id uuid
       REFERENCES projects(folder_id) ON DELETE CASCADE""",
    "CREATE INDEX IF NOT EXISTS idx_folders_project ON folders (project_id)",
    "CREATE INDEX IF NOT EXISTS idx_files_project ON files (project_id)",
    # what a project file was when it was last indexed; both are empty until then
    "ALTER TABLE files ADD COLUMN IF NOT EXISTS content_hash text",
    "ALTER TABLE files ADD COLUMN IF NOT EXISTS mtime_ns bigint",
    # no index on the embeddings: search compares every chunk, to miss nothing
    """
    CREATE TABLE IF NOT EXISTS document_chunks (
        id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        file_id     uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        chunk_index int NOT NULL,
        chunk_text  text NOT NULL,
        embedding   vector(768),
        created_at  timestamptz DEFAULT now()
    )
    """,
    # Pictures: an uploaded one, those inside a document, and scanned pages. The embedding
    # is its look, which a scanned page does not need. disk_path is only for a picture
    # cut out of a document. The words in it are also ordinary chunks.
    """
    CREATE TABLE IF NOT EXISTS pictures (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        file_id      uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        page_number  int,
        disk_path    text,
        embedding    vector(768),
        width        int NOT NULL,
        height       int NOT NULL,
        words        text NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pictures_file ON pictures (file_id)",
    # where it stands in a Word file, as `read_document` numbers its sections, or in Excel
    "ALTER TABLE pictures ADD COLUMN IF NOT EXISTS section_number int",
    "ALTER TABLE pictures ADD COLUMN IF NOT EXISTS heading text",
    "ALTER TABLE pictures ADD COLUMN IF NOT EXISTS sheet_name text",
    "ALTER TABLE pictures ADD COLUMN IF NOT EXISTS row_number int",
    # when a video shows it
    "ALTER TABLE pictures ADD COLUMN IF NOT EXISTS start_seconds real",
    # the picture whose words a chunk holds
    """ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS picture_id uuid
       REFERENCES pictures(id) ON DELETE SET NULL""",
    # an older version kept one picture for each file, in another table
    """
    DO $$ BEGIN
        IF to_regclass(quote_ident(current_schema()) || '.picture_looks') IS NOT NULL THEN
            INSERT INTO pictures (file_id, embedding, width, height)
            SELECT file_id, embedding, width, height FROM picture_looks;
            UPDATE document_chunks c SET picture_id = p.id FROM pictures p WHERE p.file_id = c.file_id;
            DROP TABLE picture_looks;
        END IF;
    END $$
    """,
    "ALTER TABLE files ADD COLUMN IF NOT EXISTS index_status TEXT",
    # Indexing runs inside the server, so a restart ends any unfinished job. Project
    # files are left as they are, because the watcher goes on with them.
    """
    UPDATE files f SET index_status =
        CASE WHEN EXISTS (SELECT 1 FROM document_chunks c WHERE c.file_id = f.id)
             THEN 'ready' ELSE 'failed' END
    WHERE (f.index_status IS NULL OR f.index_status = 'indexing') AND f.project_id IS NULL
    """,
    "ALTER TABLE files ALTER COLUMN index_status SET DEFAULT 'indexing'",
    # a project file whose pictures or sound are still to be read, by project/media.py.
    # Empty only when the column is new, so files that were listed before it are read once.
    "ALTER TABLE files ADD COLUMN IF NOT EXISTS media_waiting boolean",
    rf"""
    UPDATE files SET media_waiting = true,
           index_status = CASE WHEN index_status = 'skipped' THEN 'indexing' ELSE index_status END
    WHERE media_waiting IS NULL AND project_id IS NOT NULL AND content_hash IS NOT NULL
      AND index_status IN ('ready', 'skipped') AND size_bytes BETWEEN 1 AND {MAX_READ_BYTES}
      AND lower(display_name) ~ '({"|".join(re.escape(kind) for kind in (*MEDIA_BYTES, *sorted(BINARY_DOCUMENTS)))})$'
    """,
    "UPDATE files SET media_waiting = false WHERE media_waiting IS NULL",
    "ALTER TABLE files ALTER COLUMN media_waiting SET DEFAULT false",
    # for keyword search, and for fetching neighbouring chunks
    """CREATE INDEX IF NOT EXISTS document_chunks_fts_idx
       ON document_chunks USING gin (to_tsvector('english', chunk_text))""",
    """CREATE INDEX IF NOT EXISTS document_chunks_file_idx
       ON document_chunks (file_id, chunk_index)""",
    # what is said in a recording, sentence by sentence; a chunk holds several
    """
    CREATE TABLE IF NOT EXISTS transcript_lines (
        file_id       uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        position      int NOT NULL,
        start_seconds real NOT NULL,
        end_seconds   real NOT NULL,
        text          text NOT NULL,
        PRIMARY KEY (file_id, position)
    )
    """,
    "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS start_seconds real",
    # cleaned spreadsheet data: one record per sheet, one per data row
    """
    CREATE TABLE IF NOT EXISTS sheets (
        id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        file_id     uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        name        text NOT NULL,
        position    int NOT NULL,
        hidden      boolean NOT NULL DEFAULT false,
        header_rows int[],
        columns     text[],
        UNIQUE (file_id, position)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sheet_rows (
        id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        sheet_id   uuid NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
        row_number int NOT NULL,
        data       jsonb NOT NULL,
        UNIQUE (sheet_id, row_number)
    )
    """,
    # the row a chunk was made from; empty for files that are not spreadsheets
    """ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS row_id bigint
       REFERENCES sheet_rows(id) ON DELETE SET NULL""",
    """CREATE INDEX IF NOT EXISTS document_chunks_row_idx
       ON document_chunks (row_id)""",
    # the PDF page a chunk came from; databases made earlier may lack it
    "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_number int",
    # the Bin, and where each deleted item was: old_path holds the folder names,
    # for when the old folder no longer exists
    f"INSERT INTO folders (id, name) VALUES ('{BIN_ID}', 'Bin') ON CONFLICT (id) DO NOTHING",
    """
    CREATE TABLE IF NOT EXISTS bin_items (
        file_id       uuid UNIQUE REFERENCES files(id) ON DELETE CASCADE,
        folder_id     uuid UNIQUE REFERENCES folders(id) ON DELETE CASCADE,
        old_parent_id uuid REFERENCES folders(id) ON DELETE SET NULL,
        old_path      text[] NOT NULL,
        deleted_at    timestamptz NOT NULL DEFAULT now(),
        CHECK (num_nonnulls(file_id, folder_id) = 1)
    )
    """,
    # the project that a deleted file was in; its real file goes back there
    """ALTER TABLE bin_items ADD COLUMN IF NOT EXISTS old_project_id uuid
       REFERENCES projects(folder_id) ON DELETE SET NULL""",
    # the folder of all projects; in older versions they were at the top level
    f"INSERT INTO folders (id, name) VALUES ('{PROJECTS_ID}', 'Projects') ON CONFLICT (id) DO NOTHING",
    f"UPDATE folders SET parent_id = '{PROJECTS_ID}' WHERE id = project_id AND parent_id IS NULL",
    # what the Test Runner was told about a test case; the file itself is not changed
    """
    CREATE TABLE IF NOT EXISTS test_results (
        file_id    uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        sheet_name text NOT NULL,
        row_number int NOT NULL,
        tc_id      text NOT NULL,
        status     text NOT NULL,
        note       text NOT NULL DEFAULT '',
        updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (file_id, sheet_name, row_number, tc_id)
    )
    """,
    # the File Map as it was last made, see search/map_builder.py
    """
    CREATE TABLE IF NOT EXISTS file_map (
        id      int PRIMARY KEY CHECK (id = 1),
        made_of text NOT NULL,
        points  jsonb NOT NULL,
        made_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    # whose My Space a folder is, and a binned item was in, see db/spaces.py
    "ALTER TABLE folders ADD COLUMN IF NOT EXISTS owner_id uuid",
    "ALTER TABLE bin_items ADD COLUMN IF NOT EXISTS owner_id uuid",
    # a fixed folder for a user's own projects; uploaded ones are removed with their files
    "ALTER TABLE folders ADD COLUMN IF NOT EXISTS holds_projects boolean NOT NULL DEFAULT false",
    "ALTER TABLE projects ADD COLUMN IF NOT EXISTS uploaded boolean NOT NULL DEFAULT false",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_home ON folders (owner_id) WHERE parent_id IS NULL",
    # accounts, see routes/auth.py; only hashes of passwords and tokens are saved
    """
    CREATE TABLE IF NOT EXISTS users (
        id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        username      text NOT NULL UNIQUE,
        password_hash text NOT NULL,
        role          text NOT NULL CHECK (role IN ('admin', 'editor', 'member')),
        active        boolean NOT NULL DEFAULT true,
        must_change_password boolean NOT NULL DEFAULT false,
        created_at    timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash text PRIMARY KEY,
        user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at timestamptz NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS api_tokens (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name         text NOT NULL,
        token_hash   text NOT NULL UNIQUE,
        created_at   timestamptz NOT NULL DEFAULT now(),
        last_used_at timestamptz
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS auth_log (
        id       bigserial PRIMARY KEY,
        actor_id uuid REFERENCES users(id) ON DELETE SET NULL,
        user_id  uuid REFERENCES users(id) ON DELETE CASCADE,
        action   text NOT NULL,
        at       timestamptz NOT NULL DEFAULT now()
    )
    """,
]


def enable_vectors() -> None:
    """get_db needs the vector type, so a new database must have it first."""
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL is missing. Copy .env.example to .env and set it.")
    with psycopg.connect(DATABASE_URL) as conn:
        try:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        except (psycopg.errors.FeatureNotSupported, psycopg.errors.UndefinedFile) as error:
            raise RuntimeError(
                "PostgreSQL has no pgvector. Install it: https://github.com/pgvector/pgvector"
            ) from error
        except psycopg.errors.InsufficientPrivilege as error:
            raise RuntimeError(
                "This database user may not add pgvector. As an administrator, run "
                "CREATE EXTENSION vector; in this database once."
            ) from error


def migrate() -> None:
    enable_vectors()
    with contextmanager(get_db)() as cur:
        for statement in STATEMENTS:
            cur.execute(statement)
        adopt(cur)  # Shared Space, see db/spaces.py
