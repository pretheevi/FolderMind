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


def index_file(file_id: UUID, filename: str, sections: list[str],
               sheets: list[dict] | None = None, pages: list[int] | None = None):
    """`pages` holds the page number of each section of a PDF."""
    started = time.perf_counter()
    # spreadsheets and PDFs are chunked section by section, so each chunk knows
    # its row or page
    chunks, sources = [], []  # sources: the section each chunk came from
    if sheets is None and pages is None:
        chunks = document_chunker.chunk_document(sections, filename)
        sources = [None] * len(chunks)
    else:
        for position, section in enumerate(sections):
            parts = document_chunker.chunk_document([section], filename)
            chunks += parts
            sources += [position] * len(parts)
    if not chunks:
        set_status(file_id, "failed")
        return

    logger.info(
        "%s: %d chunks to embed | chunking took %.2fs",
        filename,
        len(chunks),
        time.perf_counter() - started,
    )
    embeddings = []
    for start in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
        batch = chunks[start : start + EMBEDDING_BATCH_SIZE]
        batch_started = time.perf_counter()
        vectors = embed_texts(batch, "search_document: ")
        embeddings.extend(vectors)
        logger.info(
            "%s: embedded %d/%d | batch %.2fs | total %.1fs | size=%d | first values=%s",
            filename,
            len(embeddings),
            len(chunks),
            time.perf_counter() - batch_started,
            time.perf_counter() - started,
            len(vectors[0]),
            [round(value, 4) for value in vectors[0][:5]],
        )

    save_started = time.perf_counter()
    with db_session() as cur:
        row_ids = save_sheets(cur, file_id, sheets) if sheets is not None else []
        for idx, (text_chunk, embedding) in enumerate(zip(chunks, embeddings)):
            source = sources[idx]
            cur.execute(
                """
                INSERT INTO document_chunks
                    (file_id, chunk_index, chunk_text, embedding, row_id, page_number)
                VALUES (%s, %s, %s, %s, %s, %s);
                """,
                (file_id, idx, text_chunk, embedding,
                 row_ids[source] if sheets is not None else None,
                 pages[source] if pages is not None else None),
            )
        # same transaction, so "ready" always means the chunks are saved
        cur.execute("UPDATE files SET index_status = 'ready' WHERE id = %s;", (file_id,))
    logger.info(
        "%s: saved %d chunks to database | save %.2fs | total %.1fs",
        filename,
        len(chunks),
        time.perf_counter() - save_started,
        time.perf_counter() - started,
    )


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
