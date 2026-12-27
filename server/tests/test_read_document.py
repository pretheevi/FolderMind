import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import main
import mcp_server
from search import rag
from document import read_document
from db.database import get_db
from document.doc_loader import DocLoader
from document.read_document import outline, read_text
from tests.support import DatabaseTest

GUIDE = "Intro\n# Guide\nHello\n## Login\nSign in\n### Reset\nNew password\n## Logout\nBye"
SHEETS = [
    {"name": "Login", "rows": [(3, {"ID": "A"}), (5, {"ID": "B"}), (9, {"ID": "C"})]},
    {"name": "Empty", "rows": []},
]


class Folder:
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder_path = folder.name

    def write(self, name, text):
        path = os.path.join(self.folder_path, name)
        with open(path, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        return path


class ReadText(Folder, unittest.TestCase):
    def test_a_whole_document(self):
        found = read_text(self.write("a.md", GUIDE))
        self.assertEqual(found["text"].replace("\n\n", "\n"), GUIDE)
        self.assertEqual((found["unit"], found["units_in_total"]), ("section", 5))
        self.assertIsNone(found["next_offset"])

    def test_a_heading_comes_with_the_smaller_ones_below_it(self):
        path = self.write("a.md", GUIDE)
        self.assertEqual(read_text(path, heading=" login ")["text"],
                         "## Login\nSign in\n\n### Reset\nNew password")
        self.assertEqual(read_text(path, heading="Logout")["text"], "## Logout\nBye")
        self.assertIn("Sign in", read_text(path, heading="log")["text"])  # part of a heading
        with self.assertRaisesRegex(ValueError, "No heading matches"):
            read_text(path, heading="Billing")

    def test_parts_join_back_to_the_whole_text(self):
        path = self.write("a.txt", "\n".join(f"line {n}" for n in range(200)) + "x" * 300)
        whole = read_text(path)["text"]
        pieces, offset = [], 0
        while offset is not None:
            found = read_text(path, offset=offset, max_chars=70)
            self.assertLessEqual(len(found["text"]), 70)
            self.assertTrue(found["text"])
            pieces.append(found["text"])
            offset = found["next_offset"]
        self.assertEqual("".join(pieces), whole)
        with self.assertRaisesRegex(ValueError, "past the end"):
            read_text(path, offset=len(whole))

    def test_secrets_are_masked_even_across_two_parts(self):
        path = self.write("a.txt", "password: hunter2hunter2 end")
        for size in (13, 100):
            first = read_text(path, max_chars=size)
            self.assertNotIn("hunter", first["text"])
        self.assertNotIn("hunter", json.dumps(outline(path)))

    def test_excel_is_read_by_sheet_and_real_row_number(self):
        with patch.object(read_document, "format_workbook", return_value=SHEETS):
            found = read_text("a.xlsx", sheet="login", start=4, end=9)
            self.assertEqual(found["text"].count("## Sheet: Login"), 1)
            self.assertNotIn("ID: A", found["text"])
            self.assertEqual((found["first"], found["last"]), (5, 9))
            with self.assertRaisesRegex(ValueError, "Choose one sheet.*Login.*Empty"):
                read_text("a.xlsx")
            with self.assertRaisesRegex(ValueError, "No sheet named"):
                read_text("a.xlsx", sheet="Nope")
            with self.assertRaisesRegex(ValueError, "3 to 9"):
                read_text("a.xlsx", sheet="Login", start=50)
            with self.assertRaisesRegex(ValueError, "rows none"):
                read_text("a.xlsx", sheet="Empty")
            self.assertEqual(outline("a.xlsx")["parts"][0],
                             {"sheet": "Login", "rows": 3, "first_row": 3, "last_row": 9})

    def test_pdf_uses_real_page_numbers(self):
        with patch.object(DocLoader, "_load_pdf", return_value=["one", " ", "three"]):
            self.assertEqual(read_text("a.pdf", start=2)["text"], "## Page 3\nthree")
            self.assertEqual([p["number"] for p in outline("a.pdf")["parts"]], [1, 3])
            with self.assertRaisesRegex(ValueError, "divided into pages"):
                read_text("a.pdf", heading="one")

    def test_outline_lists_headings_and_sizes(self):
        found = outline(self.write("a.md", GUIDE))
        self.assertEqual([p["title"] for p in found["parts"]],
                         ["Intro", "Guide", "Login", "Reset", "Logout"])
        self.assertEqual(found["parts"][4], {"number": 5, "title": "Logout", "chars": 13})


class Endpoints(Folder, DatabaseTest):
    def setUp(self):
        super().setUp()
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)

    def save(self, name, path, folder=None):
        file_id = uuid4()
        self.cur.execute(
            "INSERT INTO files (id, display_name, folder_id, disk_path) VALUES (%s, %s, %s, %s);",
            (file_id, name, folder, path))
        return file_id

    def test_api(self):
        url = f"/api/files/{self.save('guide.md', self.write('x.md', GUIDE))}"
        reply = self.client.get(f"{url}/text", params={"heading": "Logout"}).json()
        self.assertEqual((reply["file_name"], reply["text"]), ("guide.md", "## Logout\nBye"))
        self.assertEqual(len(self.client.get(f"{url}/outline").json()["parts"]), 5)
        self.assertEqual(self.client.get(f"{url}/text?heading=Nope").status_code, 422)
        self.assertEqual(self.client.get(f"{url}/text?max_chars=9999999").status_code, 422)
        self.assertEqual(self.client.get(f"/api/files/{uuid4()}/text").status_code, 404)
        gone = self.save("gone.pdf", os.path.join(self.folder_path, "gone.pdf"))
        self.assertEqual(self.client.get(f"/api/files/{gone}/text").status_code, 404)

    def test_mcp(self):
        def call(name, **arguments):
            content, _ = asyncio.run(mcp_server.mcp.call_tool(name, arguments))
            return content[0].text

        self.use(patch.object(mcp_server, "db_session", rag.db_session))  # the test tables
        path = self.write("x.md", GUIDE)
        self.save("guide.md", path, self.folder("Work"))
        details, text = call("read_document", file_name="guide.md", heading="Logout").split("\n\n", 1)
        self.assertEqual(text, "## Logout\nBye")
        self.assertIsNone(json.loads(details)["next_offset"])
        self.assertEqual(len(json.loads(call("document_outline", file_name="guide.md"))["parts"]), 5)
        with self.assertRaisesRegex(Exception, "No file named"):
            call("read_document", file_name="other.md")
        self.save("guide.md", path)
        with self.assertRaisesRegex(Exception, "2 files are named"):
            call("read_document", file_name="guide.md")
        self.assertIn("Bye", call("read_document", file_name="guide.md", folder_path="/Work"))
