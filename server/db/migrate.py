"""Small, repeatable database changes. Runs each time the server starts."""
from contextlib import contextmanager

from db.database import get_db

STATEMENTS = [
    "ALTER TABLE files ADD COLUMN IF NOT EXISTS index_status TEXT",
    # Indexing runs inside the server, so a restart ends any unfinished job.
    """
    UPDATE files f SET index_status =
        CASE WHEN EXISTS (SELECT 1 FROM document_chunks c WHERE c.file_id = f.id)
             THEN 'ready' ELSE 'failed' END
    WHERE f.index_status IS NULL OR f.index_status = 'indexing'
    """,
    "ALTER TABLE files ALTER COLUMN index_status SET DEFAULT 'indexing'",
    # for keyword search, and for fetching neighbouring chunks
    """CREATE INDEX IF NOT EXISTS document_chunks_fts_idx
       ON document_chunks USING gin (to_tsvector('english', chunk_text))""",
    """CREATE INDEX IF NOT EXISTS document_chunks_file_idx
       ON document_chunks (file_id, chunk_index)""",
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
]


def migrate() -> None:
    with contextmanager(get_db)() as cur:
        for statement in STATEMENTS:
            cur.execute(statement)
