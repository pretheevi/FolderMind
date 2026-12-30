"""Empty database tables to test against, made the way the server makes them.

They are in a temporary schema inside one transaction that is always
rolled back, so the real folders, files and chunks are never read or changed.
No model is used: tests give each chunk the similarity they want.
"""
import atexit
import logging
import math
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4

import psycopg

import main
from search import rag
from search import retrieval
from db.database import DATABASE_URL, get_db
from db.migrate import STATEMENTS, enable_vectors
from psycopg.types.json import Jsonb
from search.reranker import RerankerUnavailable
from routes.access import current_user

logging.disable(logging.INFO)
QUESTION_VECTOR = [1.0] + [0.0] * 767
ADMIN = {"id": uuid4(), "username": "tester", "role": "admin", "must_change_password": False, "by": "session"}


def vector(similarity: float) -> list[float]:
    """An embedding with this cosine similarity to every question."""
    return [similarity, math.sqrt(1 - similarity ** 2)] + [0.0] * 766


_cursor = None


def test_tables():
    """Made once per run. Each test then undoes only its own changes."""
    global _cursor
    if _cursor is None:
        enable_vectors()
        session = contextmanager(get_db)()
        cur = session.__enter__()

        def close():
            cur.connection.rollback()
            session.__exit__(None, None, None)

        atexit.register(close)
        schema = f"foldermind_test_{os.getpid()}"  # so runs side by side do not clash
        cur.execute(f"CREATE SCHEMA {schema}")
        cur.execute(f"SET LOCAL search_path TO {schema}, public")
        for statement in STATEMENTS:
            cur.execute(statement)
        _cursor = cur
    return _cursor


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        if not DATABASE_URL:
            self.skipTest("DATABASE_URL is not set")
        try:
            self.cur = test_tables()
        except psycopg.OperationalError as error:
            self.skipTest(f"PostgreSQL is not reachable: {error}")
        # the other tests are about what a logged-in admin gets; test_auth takes this out
        self.use(patch.dict(main.app.dependency_overrides, {current_user: lambda: ADMIN}))
        self.cur.execute("SAVEPOINT before_test")
        self.addCleanup(self.cur.execute, "ROLLBACK TO SAVEPOINT before_test")

        @contextmanager
        def same_transaction():
            yield self.cur

        self.scores = {}  # word in a chunk -> reranker score
        self.scored = []  # (question, texts) of every reranker call
        for target in (rag, retrieval):
            self.use(patch.object(target, "db_session", same_transaction))
        self.embedded = []
        self.use(patch.object(retrieval, "embed_texts", self._embed))
        self.reranker = self.use(patch.object(retrieval.reranker, "score", side_effect=self._score))

    def use(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _embed(self, texts, prefix):
        self.embedded += texts
        return [QUESTION_VECTOR for _ in texts]

    def _score(self, question, texts):
        self.scored.append((question, texts))
        return [max((s for word, s in self.scores.items() if word in t), default=0.1) for t in texts]

    def break_reranker(self, reason="The model is not downloaded."):
        self.reranker.side_effect = RerankerUnavailable(reason)

    def folder(self, name, parent=None):
        return self.cur.execute(
            "INSERT INTO folders (name, parent_id) VALUES (%s, %s) RETURNING id;", (name, parent)
        ).fetchone()["id"]

    def file(self, name, chunks, folder=None, pages=None, rows=None):
        """`chunks` is a list of (text, similarity). Returns the chunk ids."""
        file_id = uuid4()
        self.cur.execute(
            "INSERT INTO files (id, display_name, folder_id, disk_path) VALUES (%s, %s, %s, %s);",
            (file_id, name, folder, f"storage/{file_id}.{name.split('.')[-1]}"),
        )
        ids = []
        for index, (text, similarity) in enumerate(chunks):
            ids.append(self.cur.execute(
                """INSERT INTO document_chunks
                       (file_id, chunk_index, chunk_text, embedding, page_number, row_id)
                   VALUES (%s, %s, %s, %s, %s, %s) RETURNING id;""",
                (file_id, index, f"File: {name}\n\n{text}", vector(similarity),
                 pages[index] if pages else None, rows[index] if rows else None),
            ).fetchone()["id"])
        return ids

    def sheet_rows(self, name, numbers):
        """Saved rows of one sheet, for chunks to point at."""
        file_id = uuid4()
        self.cur.execute("INSERT INTO files (id, display_name, disk_path) VALUES (%s, 'x', 'x');",
                         (file_id,))
        sheet = self.cur.execute(
            "INSERT INTO sheets (file_id, name, position) VALUES (%s, %s, 1) RETURNING id;",
            (file_id, name),
        ).fetchone()["id"]
        return [self.cur.execute(
            "INSERT INTO sheet_rows (sheet_id, row_number, data) VALUES (%s, %s, %s) RETURNING id;",
            (sheet, number, Jsonb({})),
        ).fetchone()["id"] for number in numbers]
