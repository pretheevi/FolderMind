"""Small, repeatable database changes. Runs each time the server starts."""
from contextlib import contextmanager

from database import get_db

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
]


def migrate() -> None:
    with contextmanager(get_db)() as cur:
        for statement in STATEMENTS:
            cur.execute(statement)
