import json
import logging
import os
import time
import urllib.request
from contextlib import contextmanager
from uuid import UUID
from dotenv import load_dotenv
from psycopg.types.json import Jsonb
from db.bin import BIN_ID
from db.database import get_db
from document.doc_chunk import DocumentChunker

load_dotenv()

db_session = contextmanager(get_db)
EMBEDDING_BATCH_SIZE = 32
EMBEDDING_MODEL = "nomic-embed-text"  # 768 numbers, matches vector(768)
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
document_chunker = DocumentChunker()
logger = logging.getLogger("uvicorn.error")  # shows in the server terminal

def call_ollama(endpoint: str, body: dict) -> dict:
    request = urllib.request.Request(
        f"{OLLAMA_URL}{endpoint}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)


def embed_texts(texts: list[str], prefix: str) -> list[list[float]]:
    """Embed with the local Ollama server. Nomic expects a task prefix."""
    body = {"model": EMBEDDING_MODEL, "input": [prefix + text for text in texts]}
    embeddings = call_ollama("/api/embed", body)["embeddings"]

    if len(embeddings) != len(texts):
        raise RuntimeError(
            f"Expected {len(texts)} embeddings; received {len(embeddings)}."
        )
    return embeddings


# 3. Background Worker: Embed chunks with Ollama & save to pgvector using get_db()
def set_status(file_id: UUID, status: str) -> None:
    with db_session() as cur:
        cur.execute("UPDATE files SET index_status = %s WHERE id = %s;", (status, file_id))


def index_file_in_background(file_id: UUID, filename: str, sections: list[str],
                             sheets: list[dict] | None = None,
                             pages: list[int] | None = None):
    try:
        index_file(file_id, filename, sections, sheets, pages)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        set_status(file_id, "failed")


def save_sheets(cur, file_id: UUID, sheets: list[dict]) -> list[int]:
    """Save sheets and their rows; return the row ids in sheet and row order."""
    row_ids = []
    for sheet in sheets:
        sheet_id = cur.execute(
            """
            INSERT INTO sheets (file_id, name, position, hidden, header_rows, columns)
            VALUES (%s, %s, %s, %s, %s::int[], %s::text[]) RETURNING id;
            """,
            (file_id, sheet["name"], sheet["position"], sheet["hidden"],
             sheet["header_rows"], sheet["columns"]),
        ).fetchone()["id"]
        for number, data in sheet["rows"]:
            row_ids.append(cur.execute(
                """
                INSERT INTO sheet_rows (sheet_id, row_number, data)
                VALUES (%s, %s, %s) RETURNING id;
                """,
                (sheet_id, number, Jsonb(data)),
            ).fetchone()["id"])
    return row_ids


STAMP_SQL = """
    UPDATE files SET index_status = %(status)s,
           content_hash = COALESCE(%(content_hash)s, content_hash),
           size_bytes = COALESCE(%(size_bytes)s, size_bytes),
           mtime_ns = COALESCE(%(mtime_ns)s, mtime_ns)
    WHERE id = %(id)s;
"""
NO_STAMP = {"content_hash": None, "size_bytes": None, "mtime_ns": None}


def rename_chunks(file_id: UUID, old: str, new: str) -> int:
    """The name is part of the text of each chunk. Nothing is read again, which matters
    for a recording or video. Returns the number of chunks."""
    with db_session() as cur:
        rows = cur.execute("SELECT id, chunk_text FROM document_chunks WHERE file_id = %s;", (file_id,)).fetchall()
    before = f"File: {old}\n\n"
    texts = [f"File: {new}\n\n{row['chunk_text'].removeprefix(before)}" for row in rows]
    vectors = []
    for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        vectors += embed_texts(texts[start : start + EMBEDDING_BATCH_SIZE], "search_document: ")
    with db_session() as cur:
        cur.executemany("UPDATE document_chunks SET chunk_text = %s, embedding = %s WHERE id = %s;",
                        [(text, vector, row["id"]) for text, vector, row in zip(texts, vectors, rows)])
    return len(rows)


def save_without_chunks(file_id: UUID, status: str, stamp: dict) -> None:
    """For a project file with nothing to search. It is not tried again until it changes."""
    with db_session() as cur:
        cur.execute("DELETE FROM document_chunks WHERE file_id = %s;", (file_id,))
        cur.execute("DELETE FROM sheets WHERE file_id = %s;", (file_id,))
        cur.execute(STAMP_SQL, {**stamp, "status": status, "id": file_id})


def index_file(file_id: UUID, filename: str, sections: list[str],
               sheets: list[dict] | None = None, pages: list[int] | None = None,
               stamp: dict | None = None, pictures: list[UUID | None] | None = None,
               status: str = "ready", times: list[float] | None = None) -> tuple[int, int]:
    """Save the chunks of a file, in place of any it had. Only text that none of
    those had is embedded. Returns the number of chunks, and how many were embedded.

    `pages` holds the page number of each section of a PDF. `stamp` tells what a
    project file was when it was read. `pictures` holds the picture that each section
    was read from, if any; those come last. `status` is what the file is afterwards. `times` holds the
    second at which each passage of a recording starts."""
    started = time.perf_counter()
    # spreadsheets, PDFs, pictures and recordings are chunked section by section, so
    # each chunk knows its row, page, picture or time
    chunks, sources = [], []  # sources: the section each chunk came from
    together = 0  # other text is chunked as a whole, so a lone heading joins what follows
    if sheets is None and pages is None and times is None:
        together = pictures.count(None) if pictures is not None else len(sections)
        chunks = document_chunker.chunk_document(sections[:together], filename)
        sources = [None] * len(chunks)
    for position, section in enumerate(sections[together:], start=together):
        parts = document_chunker.chunk_document([section], filename)
        chunks += parts
        sources += [position] * len(parts)
    if not chunks:
        set_status(file_id, "failed")
        return 0, 0

    with db_session() as cur:
        vectors = {row["chunk_text"]: row["embedding"] for row in cur.execute(
            "SELECT chunk_text, embedding FROM document_chunks WHERE file_id = %s;",
            (file_id,)).fetchall() if row["embedding"] is not None}
    new = [text for text in dict.fromkeys(chunks) if text not in vectors]

    logger.info(
        "%s: %d of %d chunks to embed | chunking took %.2fs",
        filename,
        len(new),
        len(chunks),
        time.perf_counter() - started,
    )
    for start in range(0, len(new), EMBEDDING_BATCH_SIZE):
        batch = new[start : start + EMBEDDING_BATCH_SIZE]
        batch_started = time.perf_counter()
        embedded = embed_texts(batch, "search_document: ")
        vectors.update(zip(batch, embedded))
        logger.info(
            "%s: embedded %d/%d | batch %.2fs | total %.1fs | size=%d | first values=%s",
            filename,
            start + len(batch),
            len(new),
            time.perf_counter() - batch_started,
            time.perf_counter() - started,
            len(embedded[0]),
            [round(value, 4) for value in embedded[0][:5]],
        )

    save_started = time.perf_counter()
    with db_session() as cur:
        cur.execute("DELETE FROM document_chunks WHERE file_id = %s;", (file_id,))
        cur.execute("DELETE FROM sheets WHERE file_id = %s;", (file_id,))
        row_ids = save_sheets(cur, file_id, sheets) if sheets is not None else []
        for idx, text_chunk in enumerate(chunks):
            source = sources[idx]
            cur.execute(
                """
                INSERT INTO document_chunks
                    (file_id, chunk_index, chunk_text, embedding, row_id, page_number, picture_id, start_seconds)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                """,
                (file_id, idx, text_chunk, vectors[text_chunk],
                 # a picture has no row of its own; its text names the row
                 row_ids[source] if sheets is not None and source < len(row_ids) else None,
                 pages[source] if pages is not None else None,
                 pictures[source] if pictures is not None and source is not None else None,
                 times[source] if times is not None else None),
            )
        # same transaction, so "ready" always means the chunks are saved
        cur.execute(STAMP_SQL, {**(stamp or NO_STAMP), "status": status, "id": file_id})
    logger.info(
        "%s: saved %d chunks to database | save %.2fs | total %.1fs",
        filename,
        len(chunks),
        time.perf_counter() - save_started,
        time.perf_counter() - started,
    )
    return len(chunks), len(new)


def find_folder(path: str) -> UUID | None:
    """The folder at an exact path such as "/Work/Test cases", or None."""
    folder_id = None
    with db_session() as cur:
        for name in (part for part in path.strip().split("/") if part):
            row = cur.execute(
                "SELECT id FROM folders WHERE name = %s AND parent_id IS NOT DISTINCT FROM %s AND id <> %s;",
                (name, folder_id, BIN_ID),
            ).fetchone()
            if not row:
                return None
            folder_id = row["id"]
    return folder_id


# Limits a query on files f to a folder and its subfolders
FOLDER_SCOPE = """
    AND f.folder_id IN (
        WITH RECURSIVE subfolders AS (
            SELECT id FROM folders WHERE id = %(folder)s
            UNION ALL
            SELECT c.id FROM folders c JOIN subfolders s ON c.parent_id = s.id
        )
        SELECT id FROM subfolders
    )
"""
# Limits it to every file that is not in the Bin. No path leads into the Bin, so
# a search in one folder needs no such check.
NOT_IN_BIN = f"""
    AND (f.folder_id IS NULL OR f.folder_id NOT IN (
        WITH RECURSIVE binned AS (
            SELECT id FROM folders WHERE id = '{BIN_ID}'
            UNION ALL
            SELECT c.id FROM folders c JOIN binned b ON c.parent_id = b.id
        )
        SELECT id FROM binned
    ))
"""


def file_scope(folder_id: UUID | None) -> str:
    """SQL limiting files f to %(folder)s, or to all files outside the Bin."""
    return FOLDER_SCOPE if folder_id else NOT_IN_BIN
