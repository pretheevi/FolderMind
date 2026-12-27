import json
import logging
import os
import time
import urllib.request
from contextlib import contextmanager
from uuid import UUID
from dotenv import load_dotenv
from psycopg.types.json import Jsonb
from database import get_db
from document.doc_chunk import DocumentChunker
import re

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
                             sheets: list[dict] | None = None):
    try:
        index_file(file_id, filename, sections, sheets)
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
               sheets: list[dict] | None = None):
    started = time.perf_counter()
    # a spreadsheet is chunked row by row, so each chunk knows its row
    chunks, rows_of_chunks = [], []
    if sheets is None:
        chunks = document_chunker.chunk_document(sections, filename)
        rows_of_chunks = [None] * len(chunks)
    else:
        for position, section in enumerate(sections):
            parts = document_chunker.chunk_document([section], filename)
            chunks += parts
            rows_of_chunks += [position] * len(parts)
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
            row = rows_of_chunks[idx]
            cur.execute(
                """
                INSERT INTO document_chunks (file_id, chunk_index, chunk_text, embedding, row_id)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (file_id, idx, text_chunk, embedding,
                 None if row is None else row_ids[row]),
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


# Helper: Resolves "/Work/Projects" pasted in chat to its folder UUID
def resolve_path_to_folder_id(question: str, cur) -> UUID | None:
    match = re.search(r'(?:^|\s)(/[a-zA-Z0-9_\-./]+)', question)
    if not match:
        return None

    parts = [p for p in match.group(1).strip("/").split("/") if p]
    parent_id = None

    for part in parts:
        if parent_id is None:
            row = cur.execute(
                "SELECT id FROM folders WHERE name = %s AND parent_id IS NULL;", (part,)
            ).fetchone()
        else:
            row = cur.execute(
                "SELECT id FROM folders WHERE name = %s AND parent_id = %s;", (part, parent_id)
            ).fetchone()
        if not row:
            return None
        parent_id = row["id"]

    return parent_id

def find_folder(path: str) -> UUID | None:
    """The folder at an exact path such as "/Work/Test cases", or None."""
    folder_id = None
    with db_session() as cur:
        for name in (part for part in path.strip().split("/") if part):
            row = cur.execute(
                "SELECT id FROM folders WHERE name = %s AND parent_id IS NOT DISTINCT FROM %s;",
                (name, folder_id),
            ).fetchone()
            if not row:
                return None
            folder_id = row["id"]
    return folder_id


def add_neighbours(cur, hits: list, window: int = 1) -> list:
    """Also fetch the chunks just before and after each match, best match first."""
    found = {}
    for hit in hits:
        nearby = cur.execute(
            """
            SELECT chunk_index, chunk_text FROM document_chunks
            WHERE file_id = %s AND chunk_index BETWEEN %s AND %s
            ORDER BY chunk_index;
            """,
            (hit["file_id"], hit["chunk_index"] - window, hit["chunk_index"] + window),
        ).fetchall()
        for row in nearby:
            found.setdefault(
                (hit["file_id"], row["chunk_index"]),
                {"chunk_text": row["chunk_text"], "display_name": hit["display_name"]},
            )
    return list(found.values())


# 4. Hybrid search: vector (meaning) + full text (exact words)
SEARCH_SQL = """
    SELECT dc.file_id, dc.chunk_index, dc.chunk_text, f.display_name
    FROM document_chunks dc
    JOIN files f ON dc.file_id = f.id
    WHERE {match} {scope}
    ORDER BY {order}
    LIMIT %(limit)s;
"""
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
# Keyword matches, where rare words (837, carequality) count more than common ones
KEYWORD_SQL = """
    WITH terms AS (
        SELECT lexeme FROM unnest(to_tsvector('english', %(question)s))
    ),
    matches AS (
        SELECT t.lexeme, dc.file_id, dc.chunk_index, dc.chunk_text, f.display_name,
               count(*) OVER (PARTITION BY t.lexeme) AS found_in
        FROM terms t
        JOIN document_chunks dc
          ON to_tsvector('english', dc.chunk_text) @@ quote_literal(t.lexeme)::tsquery
        JOIN files f ON dc.file_id = f.id
        WHERE TRUE {scope}
    )
    SELECT file_id, chunk_index, chunk_text, display_name
    FROM matches, (SELECT count(*) AS total FROM document_chunks) AS everything
    GROUP BY file_id, chunk_index, chunk_text, display_name, total
    ORDER BY sum(ln(total::float / found_in)) DESC, chunk_index
    LIMIT %(limit)s;
"""
TOP_K = 8   # best matches by meaning, always kept
EXTRA = 2   # new matches each additional search may add


def merge(best: list, *others: list) -> list:
    """Keep the best matches, then add a few new ones from each other search."""
    result = list(best)
    seen = {(row["file_id"], row["chunk_index"]) for row in result}
    for ranking in others:
        new = [r for r in ranking if (r["file_id"], r["chunk_index"]) not in seen][:EXTRA]
        result += new
        seen.update((r["file_id"], r["chunk_index"]) for r in new)
    return result


def retrieve(question: str, folder_id: UUID | None = None,
             hybrid: bool = True, limit: int | None = None) -> tuple:
    """Return (best matches, matches plus their neighbouring chunks)."""
    query_vector = embed_texts([question], "search_query: ")[0]

    with db_session() as cur:
        # Override folder_id if the user pasted a path like /Work/Projects in their question
        folder = resolve_path_to_folder_id(question, cur) or folder_id
        scope = FOLDER_SCOPE if folder else ""
        params = {
            "folder": folder,
            "vector": query_vector,
            "question": question,
            "limit": TOP_K,
        }

        by_meaning = cur.execute(
            SEARCH_SQL.format(
                match="TRUE", scope=scope,
                order="dc.embedding <=> %(vector)s::vector",
            ),
            params,
        ).fetchall()

        others = []
        if hybrid:
            params["limit"] = TOP_K + 2 * EXTRA
            others.append(cur.execute(KEYWORD_SQL.format(scope=scope), params).fetchall())

        hits = merge(by_meaning, *others)[:limit]  # None keeps them all
        return hits, add_neighbours(cur, hits)
