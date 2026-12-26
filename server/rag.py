import json
import logging
import os
import time
import urllib.request
from contextlib import contextmanager
from uuid import UUID
from dotenv import load_dotenv
from database import get_db
from document.doc_chunk import DocumentChunker
import re

load_dotenv()

db_session = contextmanager(get_db)
EMBEDDING_BATCH_SIZE = 32
EMBEDDING_MODEL = "nomic-embed-text"  # 768 numbers, matches vector(768)
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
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


def ask_gemini(prompt: str) -> str:
    from google import genai

    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    response = client.models.generate_content(model=CHAT_MODEL, contents=prompt)
    return (response.text or "").strip()


def generate_answer(prompt: str) -> str:
    """Gemini for "gemini-..." model names, local Ollama for anything else."""
    started = time.perf_counter()
    if CHAT_MODEL.startswith("gemini"):
        answer = ask_gemini(prompt)
    else:
        answer = ask_ollama(prompt)
    logger.info("answer from %s took %.2fs", CHAT_MODEL, time.perf_counter() - started)
    return answer


def ask_ollama(prompt: str) -> str:
    body = {
        "model": CHAT_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"num_ctx": 8192},
    }
    if CHAT_MODEL.startswith("qwen3"):
        body["think"] = False  # qwen:1.8b has no reasoning step to turn off
    return call_ollama("/api/chat", body)["message"]["content"].strip()


# 3. Background Worker: Embed chunks with Ollama & save to pgvector using get_db()
def index_file_in_background(file_id: UUID, filename: str, sections: list[str]):
    started = time.perf_counter()
    chunks = document_chunker.chunk_document(sections, filename)
    if not chunks:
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
        for idx, (text_chunk, embedding) in enumerate(zip(chunks, embeddings)):
            cur.execute(
                """
                INSERT INTO document_chunks (file_id, chunk_index, chunk_text, embedding)
                VALUES (%s, %s, %s, %s);
                """,
                (file_id, idx, text_chunk, embedding),
            )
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


# 4. Scoped RAG Retrieval + LLM Answer
def ask_question(question: str, folder_id: UUID | None = None) -> dict:
    query_vector = embed_texts([question], "search_query: ")[0]

    with db_session() as cur:
        # Override folder_id if the user pasted a path like /Work/Projects in their question
        pasted_folder_id = resolve_path_to_folder_id(question, cur)
        active_folder_id = pasted_folder_id or folder_id

        if active_folder_id:
            rows = cur.execute(
                """
                WITH RECURSIVE subfolders AS (
                    SELECT id FROM folders WHERE id = %s
                    UNION ALL
                    SELECT f.id FROM folders f INNER JOIN subfolders s ON f.parent_id = s.id
                )
                SELECT dc.file_id, dc.chunk_index, dc.chunk_text, f.display_name
                FROM document_chunks dc
                JOIN files f ON dc.file_id = f.id
                WHERE f.folder_id IN (SELECT id FROM subfolders)
                ORDER BY dc.embedding <=> %s::vector
                LIMIT 5;
                """,
                (active_folder_id, query_vector),
            ).fetchall()
        else:
            rows = cur.execute(
                """
                SELECT dc.file_id, dc.chunk_index, dc.chunk_text, f.display_name
                FROM document_chunks dc
                JOIN files f ON dc.file_id = f.id
                ORDER BY dc.embedding <=> %s::vector
                LIMIT 5;
                """,
                (query_vector,),
            ).fetchall()

        rows = add_neighbours(cur, rows)

    if not rows:
        return {"answer": "No indexed documents found in this scope.", "sources": []}

    context = "\n\n---\n\n".join(r["chunk_text"] for r in rows)
    sources = list(dict.fromkeys(r["display_name"] for r in rows))

    prompt = f"""You are a helpful AI assistant for FolderMind. Answer the user's question using the document snippets provided below.
If the user asks what files or information exist here, summarize the snippets below. you can talk out of this foldermind context if user use this code word: "abc123"

Context:
{context}

Question: {question}"""


    return {"answer": generate_answer(prompt), "sources": sources}
