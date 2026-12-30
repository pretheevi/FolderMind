import io
import os
import tempfile
import zipfile
from unittest.mock import patch
from uuid import uuid4

import openpyxl
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

import main
import mcp_server
from db.bin import BIN_ID
from db.database import get_db
from db.migrate import STATEMENTS
from db.projects import PROJECTS_ID
from search import map_builder, rag, retrieval, row_count, row_query
from tests.support import DatabaseTest


class BinApi(DatabaseTest):
    def setUp(self):
        super().setUp()
        for target in (row_count, row_query, mcp_server):
            self.use(patch.object(target, "db_session", rag.db_session))  # the test tables
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    def stored(self, name, folder=None):
        """A file with one chunk and a real file on disk. Returns its id and path."""
        [chunk] = self.file(name, [(f"text of {name}", 0.9)], folder)
        path = os.path.join(self.directory, f"{uuid4()}{os.path.splitext(name)[1]}")
        with open(path, "w") as file:
            file.write("text")
        file_id = self.cur.execute(
            """UPDATE files SET disk_path = %s
               WHERE id = (SELECT file_id FROM document_chunks WHERE id = %s) RETURNING id;""",
            (path, chunk)).fetchone()["id"]
        return file_id, path

    def call(self, method, path, status=200, **body):
        reply = self.client.request(method, f"/api{path}", json=body or None)
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json()

    def names(self, folder=None):
        items = self.call("GET", f"/items?folder_id={folder}" if folder else "/items")
        return [f["name"] for f in items["folders"] if f["id"] != str(PROJECTS_ID)] + [f["display_name"] for f in items["files"]]

    def binned(self):
        return {i["name"]: i["old_path"] for i in self.call("GET", "/bin")}

    def found(self, **body):
        return {c["file_name"] for c in self.call("POST", "/search", question="text", **body)["chunks"]}

    def test_a_deleted_file_waits_in_the_bin_and_goes_back(self):
        work = self.folder("Work")
        file_id, path = self.stored("a.txt", self.folder("Notes", work))
        self.call("DELETE", f"/files/{file_id}")
        self.assertEqual(self.binned(), {"a.txt": "/Work/Notes"})
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.names(), ["Work"])  # neither the file nor the Bin itself

        self.call("POST", f"/bin/{file_id}/restore")
        self.assertEqual(self.binned(), {})
        self.assertEqual(self.found(folder_path="/Work/Notes"), {"a.txt"})

    def test_a_deleted_folder_keeps_its_contents(self):
        work = self.folder("Work")
        notes = self.folder("Notes", work)
        self.stored("a.txt", notes)
        self.call("DELETE", f"/folders/{work}")
        self.assertEqual(self.binned(), {"Work": "/"})
        self.call("POST", f"/bin/{work}/restore")
        self.assertEqual((self.names(), self.names(work), self.names(notes)),
                         (["Work"], ["Notes"], ["a.txt"]))

    def test_results_are_saved_and_exported_without_changing_the_file(self):
        file_id, path = self.stored("cases.xlsx", self.folder("Work"))
        book = openpyxl.Workbook()
        book.active.title = "Cases"
        book.active.append(["TC_ID", "Test Cases", "Actual Result - Status", "AutomationStatus"])
        book.active.append(["T-1", "Log in", "Not Executed", "NA"])
        book.create_sheet("Other").append(["not downloaded"])
        book.save(path)
        sheet = self.cur.execute(
            """INSERT INTO sheets (file_id, name, position, header_rows, columns)
               VALUES (%s, 'Cases', 1, '{1}', %s) RETURNING id;""",
            (file_id, ["TC_ID", "Test Cases", "Actual Result - Status", "AutomationStatus"])).fetchone()["id"]
        self.cur.execute("INSERT INTO sheet_rows (sheet_id, row_number, data) VALUES (%s, 2, %s);",
                         (sheet, Jsonb({"TC_ID": "T-1", "Test Cases": "Log in"})))

        [run] = self.call("GET", "/test-runs")
        self.assertEqual((run["sheet"], run["folder_path"]), ("Cases", "/Work"))
        saved = self.client.put(f"/api/test-runs/{file_id}/sheets/1/rows/2", json={"status": "FAIL", "note": "=1+1"})
        self.assertEqual(saved.status_code, 200, saved.text)
        [case] = self.call("GET", f"/test-runs/{file_id}/sheets/1")["cases"]
        self.assertEqual((case["title"], case["status"], case["note"]), ("Log in", "FAIL", "=1+1"))

        reply = self.client.get(f"/api/test-runs/{file_id}/sheets/1/export")
        self.assertIn("cases-Cases-results.xlsx", reply.headers["content-disposition"])
        downloaded = openpyxl.load_workbook(io.BytesIO(reply.content))
        self.assertEqual(downloaded.sheetnames, ["Cases"])
        filled = downloaded["Cases"]
        self.assertEqual([c.value for c in filled[2]], ["T-1", "Log in", "FAIL", "NA", "=1+1"])
        self.assertEqual(filled["E2"].data_type, "s")
        self.assertEqual(openpyxl.load_workbook(path)["Cases"]["C2"].value, "Not Executed")

    def test_every_row_of_any_sheet_can_be_run(self):
        file_id, path = self.stored("list.xlsx")
        book = openpyxl.Workbook()
        book.active.title = "List"
        book.active.append(["Name", "Owner"])
        book.active.append(["Login", "QE"])
        book.save(path)
        sheet = self.cur.execute(
            """INSERT INTO sheets (file_id, name, position, header_rows, columns)
               VALUES (%s, 'List', 1, '{1}', %s) RETURNING id;""", (file_id, ["Name", "Owner"])).fetchone()["id"]
        self.cur.execute("INSERT INTO sheet_rows (sheet_id, row_number, data) VALUES (%s, 2, %s);",
                         (sheet, Jsonb({"Name": "Login", "Owner": "QE"})))
        self.assertFalse(self.call("GET", "/test-runs")[0]["has_ids"])
        [case] = self.call("GET", f"/test-runs/{file_id}/sheets/1")["cases"]
        self.assertEqual((case["id"], case["title"], case["fields"][1]),
                         ("Row 2", "Login", {"name": "Owner", "text": "QE"}))
        self.client.put(f"/api/test-runs/{file_id}/sheets/1/rows/2", json={"status": "PASS"})
        filled = openpyxl.load_workbook(io.BytesIO(self.client.get(f"/api/test-runs/{file_id}/sheets/1/export").content))
        self.assertEqual([c.value for c in filled["List"][2]], ["Login", "QE", "PASS"])

    def test_the_file_map_places_alike_files_together(self):
        work = self.folder("Work")
        for name, similarity in [("a.txt", 0.99), ("b.txt", 0.98), ("c.txt", 0.2), ("d.txt", 0.19), ("e.txt", 0.6)]:
            self.stored_at(name, similarity, work)
        gone, _ = self.stored("old.txt", work)
        self.call("DELETE", f"/files/{gone}")
        first = self.call("GET", "/file-map")
        self.assertEqual((first["files"], first["updating"], first["waiting"]), ([], True, 5))
        map_builder.build()
        reply = self.call("GET", "/file-map")
        self.assertFalse(reply["updating"])
        files = {f["name"]: f for f in reply["files"]}
        self.assertEqual(sorted(files), ["a.txt", "b.txt", "c.txt", "d.txt", "e.txt"])
        self.assertEqual(files["a.txt"]["near"][0]["id"], files["b.txt"]["id"])
        self.assertEqual(files["c.txt"]["near"][0]["id"], files["d.txt"]["id"])
        self.assertTrue(all(0 <= f["x"] <= 1 and 0 <= f["y"] <= 1 for f in files.values()))
        self.stored_at("f.txt", 0.4, work)
        later = self.call("GET", "/file-map")
        self.assertEqual((later["updating"], later["waiting"], len(later["files"])), (True, 1, 5))

    def stored_at(self, name, similarity, folder):
        self.file(name, [(f"text of {name}", similarity)], folder)

    def test_videos_are_listed_with_their_folder(self):
        work = self.folder("Work")
        self.stored("clip.mp4", work)
        self.stored("top.webm")
        self.stored("a.txt", work)
        gone = self.folder("Old")
        self.stored("old.mkv", gone)
        self.call("DELETE", f"/folders/{gone}")
        self.assertEqual([(v["display_name"], v["folder_path"]) for v in self.call("GET", "/files/videos")],
                         [("clip.mp4", "/Work"), ("top.webm", "/")])

    def test_a_folder_downloads_as_a_zip(self):
        work = self.folder("Work")
        notes = self.folder("Notes", work)
        self.folder("Empty", work)
        self.stored("a.txt", notes)
        self.stored("a.txt", notes)
        self.stored("..", work)
        reply = self.client.get(f"/api/folders/{work}/download")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertIn("Work.zip", reply.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(reply.content)) as archive:
            self.assertEqual(set(archive.namelist()), {
                "Work/", "Work/Empty/", "Work/Notes/", "Work/_",
                "Work/Notes/a.txt", "Work/Notes/a (2).txt"})
        self.call("DELETE", f"/folders/{work}")
        self.call("GET", f"/folders/{work}/download", status=409)

    def test_nothing_finds_what_is_in_the_bin(self):
        work = self.folder("Work")
        inside, _ = self.stored("inside.xlsx", self.folder("Notes", work))
        alone, _ = self.stored("alone.xlsx")
        self.stored("kept.xlsx")
        self.call("DELETE", f"/folders/{work}")
        self.call("DELETE", f"/files/{alone}")
        self.assertEqual(self.found(), {"kept.xlsx"})
        self.assertIsNone(rag.find_folder("/Bin"))
        self.assertIsNone(retrieval.folder_in_question("what is in /Bin", self.cur))
        self.assertIsNone(rag.find_folder("/Work"))
        self.assertEqual(row_count.count_rows([])["unreadable"], ["kept.xlsx"])
        self.assertEqual(row_query.query_rows(None)["not_loaded"], ["kept.xlsx"])
        with self.assertRaisesRegex(ValueError, "No file named"):
            mcp_server.stored_file("inside.xlsx", "")
        self.call("GET", f"/files/{inside}/text", 409)

    def test_items_in_the_bin_cannot_be_changed_or_added_to(self):
        work, other = self.folder("Work"), self.folder("Other")
        inside, _ = self.stored("a.txt", work)
        free, _ = self.stored("b.txt")
        self.call("DELETE", f"/folders/{work}")
        for folder in (work, BIN_ID):
            self.call("DELETE", f"/folders/{folder}", 409)
            self.call("PATCH", f"/folders/{folder}/rename", 409, name="x")
            self.call("PATCH", f"/folders/{folder}/move", 409, target_folder_id=str(other))
            self.call("PATCH", f"/folders/{other}/move", 409, target_folder_id=str(folder))
            self.call("PATCH", f"/files/{free}/move", 409, target_folder_id=str(folder))
            self.call("POST", f"/files/{free}/copy", 409, target_folder_id=str(folder))
            self.call("POST", "/folders/", 409, name="x", parent_id=str(folder))
            reply = self.client.post("/api/files/upload", files={"file": ("c.txt", b"hi")},
                                     data={"folder_id": str(folder)})
            self.assertEqual(reply.status_code, 409)
        self.call("DELETE", f"/files/{inside}", 409)
        self.call("PATCH", f"/files/{inside}/rename", 409, name="x")
        self.call("POST", f"/bin/{inside}/restore", 404)  # only its folder is an item

    def test_restoring_follows_a_renamed_folder(self):
        work = self.folder("Work")
        file_id, _ = self.stored("a.txt", work)
        self.call("DELETE", f"/files/{file_id}")
        self.call("PATCH", f"/folders/{work}/rename", name="Job")
        self.call("POST", f"/bin/{file_id}/restore")
        self.assertEqual(self.names(work), ["a.txt"])

    def test_restoring_makes_a_missing_folder_again(self):
        for gone_for_good in (False, True):
            with self.subTest(gone_for_good=gone_for_good):
                work = self.folder("Work")
                file_id, _ = self.stored("a.txt", self.folder("Notes", work))
                self.call("DELETE", f"/files/{file_id}")
                self.call("DELETE", f"/folders/{work}")
                if gone_for_good:
                    self.call("DELETE", f"/bin/{work}")
                self.call("POST", f"/bin/{file_id}/restore")
                notes = rag.find_folder("/Work/Notes")
                self.assertEqual(self.names(notes), ["a.txt"])
                self.call("DELETE", f"/folders/{rag.find_folder('/Work')}")
                self.call("DELETE", "/bin")

    def test_restoring_never_repeats_a_name(self):
        file_id, _ = self.stored("a.txt")
        work = self.folder("Work.v1")
        self.call("DELETE", f"/files/{file_id}")
        self.call("DELETE", f"/folders/{work}")
        self.stored("a.txt")
        self.folder("Work.v1")
        self.assertEqual(self.call("POST", f"/bin/{file_id}/restore")["name"], "a (2).txt")
        self.assertEqual(self.call("POST", f"/bin/{work}/restore")["name"], "Work.v1 (2)")

    def test_deleting_for_good(self):
        work = self.folder("Work")
        _, inside = self.stored("a.txt", self.folder("Notes", work))
        file_id, alone = self.stored("b.txt")
        _, kept = self.stored("c.txt")
        self.call("DELETE", f"/bin/{file_id}", 404)  # not in the Bin yet
        self.call("DELETE", f"/folders/{work}")
        self.call("DELETE", f"/files/{file_id}")
        self.call("DELETE", f"/bin/{file_id}")
        self.assertEqual((self.binned(), os.path.exists(alone)), ({"Work": "/"}, False))
        self.call("DELETE", "/bin")
        self.assertEqual((self.binned(), os.path.exists(inside)), ({}, False))
        self.assertTrue(os.path.exists(kept))
        rows = self.cur.execute("SELECT display_name FROM files;").fetchall()
        self.assertEqual([r["display_name"] for r in rows], ["c.txt"])
        self.assertEqual(self.names(), ["c.txt"])
        again, _ = self.stored("d.txt")
        self.call("DELETE", f"/files/{again}")  # the Bin itself is still there

    def test_a_file_in_use_stays_in_the_bin(self):
        work = self.folder("Work")
        self.stored("free.txt", work)
        _, held = self.stored("held.txt", work)
        self.call("DELETE", f"/folders/{work}")
        unlink = os.unlink
        with patch("pathlib.Path.unlink", autospec=True, side_effect=lambda path, missing_ok: (
                (_ for _ in ()).throw(PermissionError()) if str(path) == held else unlink(path))):
            self.assertEqual(self.call("DELETE", "/bin")["not_deleted"], ["held.txt"])
        self.assertEqual((self.binned(), self.names(work)), ({"Work": "/"}, ["held.txt"]))
        self.assertEqual(self.call("DELETE", "/bin")["not_deleted"], [])
        self.assertEqual(self.binned(), {})

    def test_starting_again_keeps_the_bin(self):
        file_id, _ = self.stored("a.txt")
        self.call("DELETE", f"/files/{file_id}")
        for statement in STATEMENTS:
            self.cur.execute(statement)
        self.assertEqual(self.binned(), {"a.txt": "/"})
