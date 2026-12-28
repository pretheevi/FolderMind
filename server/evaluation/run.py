"""Measures how often search finds the right passage. Run in server/:

    python -m evaluation.run

It indexes the made-up documents in evaluation/files into temporary tables that
are rolled back, then asks every question in questions.json with the same code and
models as the app. Your own files are never read. Needs PostgreSQL, Ollama and the
reranking model.
"""
import json
import logging
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from db.database import get_db
from db.migrate import STATEMENTS, enable_vectors
from document.doc_loader import DocLoader
from document.sheet_formatter import format_workbook, row_section
from search import rag, retrieval
from search.reranker import RerankerUnavailable, reranker

HERE = Path(__file__).parent
TOP = 5
# the scores from which the app calls a passage closely related or a possible match
STRONG, POSSIBLE = 0.5, 0.02  # as in client/src/SearchWindow.jsx


@contextmanager
def temporary_tables():
    enable_vectors()
    with contextmanager(get_db)() as cur:
        try:
            cur.execute("CREATE SCHEMA foldermind_evaluation")
            cur.execute("SET LOCAL search_path TO foldermind_evaluation, public")
            for statement in STATEMENTS:
                cur.execute(statement)

            @contextmanager
            def same_transaction():
                yield cur

            with patch.object(rag, "db_session", same_transaction), \
                    patch.object(retrieval, "db_session", same_transaction):
                yield cur
        finally:
            cur.connection.rollback()


def index(cur, path: Path) -> None:
    """The steps of an upload, without copying the file into storage/."""
    sheets = None
    if path.suffix == ".xlsx":
        sheets = format_workbook(str(path))
        sections = [row_section(sheet["name"], number, data)
                    for sheet in sheets for number, data in sheet["rows"]]
    else:
        sections = DocLoader(str(path)).load_sections()
    file_id = uuid4()
    cur.execute("INSERT INTO files (id, display_name, disk_path) VALUES (%s, %s, %s);",
                (file_id, path.name, str(path)))
    rag.index_file(file_id, path.name, sections, sheets)


def holds_answer(chunk: dict, item: dict) -> bool:
    text = " ".join(chunk["chunk_text"].split())
    return chunk["display_name"] == item["file"] and item["text"] in text


def ask(item: dict) -> dict:
    """The place of the right passage, from 1, or None if it is not in the top 5."""
    started = time.perf_counter()
    chunks = retrieval.retrieve(item["question"], limit=TOP, neighbours=False)["chunks"]
    seconds = time.perf_counter() - started
    place = next((at for at, chunk in enumerate(chunks, start=1)
                  if "text" in item and holds_answer(chunk, item)), None)
    return {**item, "place": place, "best": chunks[0], "seconds": seconds}


def report(name: str, results: list[dict]) -> None:
    answerable = [r for r in results if "text" in r]
    print(f"\n{name}")
    for kind in [*dict.fromkeys(r["kind"] for r in answerable), "all"]:
        group = [r for r in answerable if kind in (r["kind"], "all")]
        first = sum(r["place"] == 1 for r in group)
        top = sum(r["place"] is not None for r in group)
        print(f"  {kind:<12} first: {first:>2} of {len(group):<2}   top {TOP}: {top:>2} of {len(group)}")
    print(f"  average time {sum(r['seconds'] for r in results) / len(results):.2f} s")
    for r in answerable:
        if r["place"] != 1:
            found = f"place {r['place']}" if r["place"] else f"not in the top {TOP}"
            wrong = " ".join(retrieval.FILE_PREFIX.sub("", r["best"]["chunk_text"]).split())[:90]
            print(f"  - {r['question']}\n      {found}; first was {r['best']['display_name']}: {wrong}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.disable(logging.INFO)
    items = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    reranker.warm_up()
    with temporary_tables() as cur:
        for path in sorted((HERE / "files").iterdir()):
            index(cur, path)
        chunks = cur.execute(
            "SELECT f.display_name, c.chunk_text FROM document_chunks c JOIN files f ON f.id = c.file_id;"
        ).fetchall()
        lost = [i["question"] for i in items
                if "text" in i and not any(holds_answer(chunk, i) for chunk in chunks)]
        if lost:
            sys.exit(f"No indexed passage holds the answer to: {lost}")
        print(f"{len(items)} questions, {len(chunks)} passages")

        retrieval.retrieve("warm up", limit=1)
        reranked = [ask(item) for item in items]
        if reranked[0]["best"]["score"] is None:
            sys.exit("The reranking model is not available. Run: python -m search.reranker")
        with patch.object(reranker, "score", side_effect=RerankerUnavailable("turned off")):
            hybrid = [ask(item) for item in items]

    report("With reranking (the default)", reranked)
    unanswerable = [r for r in reranked if "text" not in r]
    fooled = [r for r in unanswerable if r["best"]["score"] >= STRONG]
    print(f"  no answer in the files: {len(unanswerable) - len(fooled)} of {len(unanswerable)} "
          "correctly not called closely related")
    for r in fooled:
        print(f"  - {r['question']}\n      closely related in {r['best']['display_name']}")
    scores = [r["best"]["score"] for r in reranked if r["place"] == 1]
    unsure = sum(score < POSSIBLE for score in scores)
    strong = sum(score >= STRONG for score in scores)
    print(f"  right passage first, and called: closely related {strong}, "
          f"possible {len(scores) - strong - unsure}, not sure {unsure}")
    report("Without reranking", hybrid)


if __name__ == "__main__":
    main()
