"""Read-only check of how chunks are saved in PostgreSQL.

Run from the server folder:   venv\\Scripts\\python check_chunks.py
Writes chunk_report.txt next to this file.
"""
import os
import sys

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

SEARCH = " ".join(sys.argv[1:]) or "After KNO2CQ.ACTIVE set True Carequality button is available"
report = []


def show(title: str, rows: list) -> None:
    report.append(f"\n=== {title}")
    report.extend(" | ".join(str(v) for v in row) for row in rows)
    if not rows:
        report.append("(none)")


load_dotenv()
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.read_only = True  # this script cannot change anything
    register_vector(conn)

    def query(sql: str, params: tuple | None = None) -> list:
        return conn.execute(sql, params).fetchall()

    show("Per file: name | chunks | no embedding | vector size | min, avg, max length", query("""
        SELECT f.display_name, count(c.file_id),
               count(*) FILTER (WHERE c.file_id IS NOT NULL AND c.embedding IS NULL),
               max(vector_dims(c.embedding)),
               min(length(c.chunk_text)), round(avg(length(c.chunk_text))), max(length(c.chunk_text))
        FROM files f LEFT JOIN document_chunks c ON c.file_id = f.id
        GROUP BY f.id, f.display_name ORDER BY f.display_name"""))

    show("Repeated chunk_index: file_id | chunk_index | copies", query("""
        SELECT file_id, chunk_index, count(*) FROM document_chunks
        GROUP BY file_id, chunk_index HAVING count(*) > 1 LIMIT 10"""))

    show("Identical text stored twice: copies | start of text", query("""
        SELECT count(*), left(chunk_text, 120) FROM document_chunks
        GROUP BY file_id, chunk_text HAVING count(*) > 1 LIMIT 10"""))

    show("Rows 442 and 455 as stored: chunk_index | text", query("""
        SELECT chunk_index, chunk_text FROM document_chunks
        WHERE chunk_text LIKE '%%## Sheet: ITG%%'
          AND (chunk_text LIKE '%%## Row 442 |%%' OR chunk_text LIKE '%%## Row 455 |%%')
        ORDER BY chunk_index"""))

    try:
        from rag import embed_texts

        vector = embed_texts([SEARCH], "search_query: ")[0]
        show(f"Top 5 for: {SEARCH}  (distance | chunk_index | heading)", query("""
            SELECT round((embedding <=> %s::vector)::numeric, 4), chunk_index,
                   left(replace(chunk_text, E'\\n', ' / '), 200)
            FROM document_chunks ORDER BY embedding <=> %s::vector LIMIT 5""", (vector, vector)))
    except Exception as error:
        report.append(f"\nSearch test skipped: {type(error).__name__}: {error}")

with open("chunk_report.txt", "w", encoding="utf-8") as output:
    output.write("\n".join(report))
sys.stdout.reconfigure(errors="replace")  # Windows console safety
print("\n".join(report))
print("\nDone. Also saved to chunk_report.txt")
