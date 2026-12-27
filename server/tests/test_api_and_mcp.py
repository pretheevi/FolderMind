import asyncio
import json
import os
import subprocess
import sys
from unittest.mock import patch
from urllib.error import URLError
from uuid import uuid4

from fastapi.testclient import TestClient

import main
import mcp_server
from search import rag, retrieval, row_count
from tests.support import DatabaseTest


class SearchApi(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)  # not started, so nothing is migrated

    def search(self, **body):
        return self.client.post("/api/search", json=body)

    def test_an_old_request_still_gets_source_and_text(self):
        self.file("a.txt", [("hello", 0.9)])
        reply = self.search(question="x", limit=1).json()
        self.assertEqual(reply["chunks"][0]["source"], "a.txt")
        self.assertEqual(reply["chunks"][0]["text"], "File: a.txt\n\nhello")

    def test_reply_describes_the_retrieval(self):
        folder = self.folder("Work")
        [first, second] = self.file("a.md", [("# One\nred", 0.9), ("# Two\nblue", 0.8)], folder)
        self.scores = {"blue": 0.9}
        reply = self.search(question="x", folder_path="/Work", limit=1, candidate_limit=5,
                            include_neighbours=False, round=2).json()
        [chunk] = reply["chunks"]
        self.assertEqual(chunk["chunk_id"], str(second))
        self.assertEqual(chunk["score"], 0.9)
        self.assertEqual(chunk["location"], {"heading": "Two"})
        self.assertEqual((chunk["file_name"], chunk["folder_path"]), ("a.md", "/Work"))
        self.assertEqual(reply["returned_chunk_ids"], [str(second)])
        self.assertEqual((reply["candidate_count"], reply["result_count"]), (2, 1))
        self.assertTrue(reply["more_candidates_available"])
        self.assertEqual(reply["retrieval"]["round"], 2)
        self.assertEqual(reply["retrieval"]["ranking"], "reranker")

        reply = self.search(question="x", exclude_chunk_ids=reply["returned_chunk_ids"]).json()
        self.assertEqual(reply["returned_chunk_ids"], [str(first)])
        self.assertFalse(reply["more_candidates_available"])

    def test_fallback_is_visible(self):
        self.file("a.txt", [("hello", 0.9)])
        self.break_reranker("The model is not downloaded.")
        details = self.search(question="x").json()["retrieval"]
        self.assertEqual(details["ranking"], "hybrid")
        self.assertEqual(details["fallback_reason"], "The model is not downloaded.")
        self.assertIsNone(details["reranker_model"])

    def test_secrets_stay_masked(self):
        self.file("a.md", [("# password: hunter2hunter2\npassword: hunter2hunter2", 0.9)])
        self.assertNotIn("hunter2", self.search(question="x").text)

    def test_wrong_requests_are_refused(self):
        self.assertEqual(self.search(question="x", folder_path="/Nope").status_code, 404)
        self.assertEqual(self.search(question="x", exclude_chunk_ids=["chunk_1"]).status_code, 422)
        self.assertEqual(self.search(question="x", limit=0).status_code, 422)

    def test_unreachable_embedding_model(self):
        with patch.object(retrieval, "embed_texts", side_effect=URLError("refused")):
            reply = self.search(question="x")
        self.assertEqual(reply.status_code, 503)
        self.assertIn("Ollama", reply.json()["detail"])


class CountSavedRows(DatabaseTest):
    """Excel rows are counted from the tables, so the stored file is not opened."""

    def setUp(self):
        super().setUp()
        self.use(patch.object(row_count, "db_session", rag.db_session))  # the test tables

    def save(self, columns, header_rows, rows):
        file_id = uuid4()
        self.cur.execute("INSERT INTO files (id, display_name, disk_path) VALUES (%s, 'a.xlsx', 'gone.xlsx');",
                         (file_id,))
        rag.save_sheets(self.cur, file_id, [{"name": "S", "position": 1, "hidden": False,
                                             "columns": columns, "header_rows": header_rows, "rows": rows}])

    def test_rows_keep_the_order_of_the_sheet(self):
        self.save(["Title", "ID", "A long name"], [2], [
            (1, {"AA": "x", "B": "y"}), (3, {"Section": "Login", "Title": "t", "ID": "1", "A long name": "n"})])
        title, row = row_count.count_rows([], full=True)["rows"]
        self.assertTrue(title["text"].endswith("B: y\nAA: x"))
        self.assertTrue(row["text"].endswith("Section: Login\nTitle: t\nID: 1\nA long name: n"))

    def test_counts_masks_and_picks_fields(self):
        self.save(["ID", "Note"], [1], [(2, {"ID": "1", "Note": "password: madeup123"}),
                                        (3, {"ID": "2", "Note": "other"})])
        self.assertEqual(row_count.count_rows(["password"], fields=["ID", "Note"])["rows"],
                         [{"id": "1", "note": "password: [hidden]"}])
        self.assertEqual(row_count.count_rows(["madeup123"])["total"], 0)  # cannot be probed for
        self.assertEqual(row_count.count_rows(["hidden"])["total"], 1)
        self.assertEqual(row_count.count_rows([])["total"], 2)

    def test_a_file_without_saved_rows_is_read_instead(self):
        self.cur.execute("INSERT INTO files (id, display_name, disk_path) VALUES (%s, 'b.xlsx', 'b.xlsx');", (uuid4(),))
        with patch.object(row_count, "format_workbook",
                          return_value=[{"name": "S", "rows": [(5, {"ID": "zebra"})]}]):
            self.assertEqual(row_count.count_rows(["zebra"])["rows"][0]["row"], 5)
        self.assertEqual(row_count.count_rows(["zebra"])["unreadable"], ["b.xlsx"])


class McpTools(DatabaseTest):
    def call(self, name, **arguments):
        content, _ = asyncio.run(mcp_server.mcp.call_tool(name, arguments))
        return content[0].text

    def test_tools_keep_their_names_and_old_arguments(self):
        tools = {t.name: t for t in asyncio.run(mcp_server.mcp.list_tools())}
        self.assertEqual(set(tools), {"search_documents", "count_test_cases",
                                      "excel_sheet_report", "query_sheet_rows",
                                      "document_outline", "read_document", "list_projects"})
        schema = tools["search_documents"].inputSchema
        self.assertEqual(schema["required"], ["question"])
        self.assertLessEqual({"question", "folder_path", "limit", "candidate_limit",
                              "exclude_chunk_ids", "refinement"}, set(schema["properties"]))
        for promise in ("evidence", "never claim", "search again", "count_test_cases"):
            self.assertIn(promise, tools["search_documents"].description)

    def test_search_names_sources_and_ids_for_the_next_round(self):
        folder = self.folder("Work")
        [first, second] = self.file("a.pdf", [("red", 0.9), ("blue", 0.8)], folder, pages=[1, 4])
        self.scores = {"blue": 0.9}
        text = self.call("search_documents", question="x", folder_path="/Work", limit=1,
                         include_neighbours=False)
        self.assertIn(f"[chunk {second} | relevance 0.900 | /Work/a.pdf | page 4]", text)
        self.assertIn("File: a.pdf\n\nblue", text)
        returned = json.loads(text.split("returned_chunk_ids: ")[1])
        self.assertEqual(returned, [str(second)])
        text = self.call("search_documents", question="x", exclude_chunk_ids=returned)
        self.assertIn(str(first), text)
        self.assertNotIn(str(second), text)

    def test_an_invented_chunk_id_is_explained(self):
        with self.assertRaisesRegex(Exception, "copied from returned_chunk_ids"):
            self.call("search_documents", question="x", exclude_chunk_ids=["chunk_1"])

    def test_no_matches(self):
        self.assertEqual(self.call("search_documents", question="x"), "No matches.")
        self.assertIn("besides the excluded", self.call(
            "search_documents", question="x", exclude_chunk_ids=[str(uuid4())]))

    def test_native_libraries_are_loaded_before_the_server_listens(self):
        # loading them later hangs on Windows, see search.reranker.import_libraries
        check = (
            "import runpy, sys; from mcp.server.fastmcp import FastMCP; "
            "FastMCP.run = lambda self: print('onnxruntime' in sys.modules); "
            "runpy.run_path('mcp_server.py', run_name='__main__')"
        )
        result = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True,
                                timeout=60, env={**os.environ, "RERANKER_ENABLED": "true"})
        self.assertEqual(result.stdout.strip(), "True", result.stderr)

    def test_both_copies_of_the_server_are_the_same(self):
        with open("mcp_server.py") as one, open("mcp-extension/mcp_server.py") as two:
            self.assertEqual(one.read(), two.read())
