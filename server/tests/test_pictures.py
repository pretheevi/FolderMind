"""Pictures are found by their look and by their words. No model is used here."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

import main
from routes.access import current_user
from tests.support import ADMIN
import mcp_server
from db.database import get_db
from db.file_folder_query import FileFolderHandler
from document import picture as opener
from document import read_document
from routes import files as file_routes
from search import pictures, rag, retrieval
from tests.support import DatabaseTest, vector


def drawing(kind="PNG", size=(40, 20), mode="RGB", **options) -> bytes:
    data = io.BytesIO()
    Image.new(mode, size, "red" if mode == "RGB" else (0, 0, 0, 0)).save(data, kind, **options)
    return data.getvalue()


def box(left, top, width=100, height=20):
    return [[left, top], [left + width, top], [left + width, top + height], [left, top + height]]


class OpeningAPicture(unittest.TestCase):
    def open(self, data, name="a.png"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, name)
            path.write_bytes(data)
            return opener.open_picture(str(path))

    def test_every_type(self):
        for kind in opener.FORMATS:
            self.assertEqual(self.open(drawing(kind)).size, (40, 20))

    def test_a_photo_taken_sideways_is_turned(self):
        turned = Image.Exif()
        turned[0x0112] = 6
        self.assertEqual(self.open(drawing("JPEG", exif=turned)).size, (20, 40))

    def test_see_through_parts_are_white(self):
        self.assertEqual(self.open(drawing(mode="RGBA")).getpixel((0, 0)), (255, 255, 255))

    def test_bad_files_are_refused(self):
        for data in (b"", b"not a picture", drawing()[:40], b"<svg></svg>"):
            with self.assertRaisesRegex(ValueError, "not a readable picture"):
                self.open(data)

    def test_a_huge_picture_is_refused(self):
        with patch.object(opener, "MAX_PIXELS", 100), self.assertRaisesRegex(ValueError, "million pixels"):
            self.open(drawing())

    def test_words_are_put_in_lines(self):
        found = [(box(300, 52), "5.50"), (box(0, 100), "TOTAL"), (box(0, 50), "Loaf"), (box(0, 0), "SHOP")]
        self.assertEqual(opener.in_lines(found), "SHOP\nLoaf  5.50\nTOTAL")


class Pictures(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.words = ""
        self.use(patch.object(pictures.look_model, "embed", lambda _: vector(0.08)))
        self.use(patch.object(opener.WordReader, "read", lambda *_: self.words))
        self.use(patch.object(file_routes, "check_ready", lambda: None))
        self.use(patch.object(rag, "embed_texts", lambda texts, _: [vector(0.5) for _ in texts]))

    def picture(self, name, similarity, folder=None):
        self.file(name, [], folder)
        file_id = self.cur.execute("SELECT id FROM files WHERE display_name = %s;", (name,)).fetchone()["id"]
        self.cur.execute("INSERT INTO pictures (file_id, embedding, width, height) VALUES (%s, %s, 40, 20);", (file_id, vector(similarity)))
        return file_id

    def names(self, **options):
        return [p["display_name"] for p in retrieval.retrieve("x", **options)["pictures"]]

    def test_only_pictures_that_look_like_the_question(self):
        for name, similarity in (("far.png", 0.03), ("near.png", 0.08), ("best.png", 0.09), ("weaker.png", 0.06)):
            self.picture(name, similarity)
        self.assertEqual(self.names(), ["best.png", "near.png"])

    def test_none_when_nothing_is_close(self):
        self.picture("far.png", 0.03)
        self.assertEqual(self.names(), [])

    def test_folder_bin_and_later_rounds(self):
        work = self.folder("Work")
        self.picture("in.png", 0.08, work)
        self.picture("out.png", 0.08)
        self.picture("deleted.png", 0.09, rag.BIN_ID)
        self.assertEqual(self.names(folder_id=work), ["in.png"])
        self.assertEqual(sorted(self.names()), ["in.png", "out.png"])
        self.assertEqual(self.names(exclude=[uuid4()]), [])

    def index(self):
        file = FileFolderHandler(self.cur).create_file(uuid4(), "a.png", None, "storage/a.png", None, 1)
        with patch.object(pictures, "open_picture", lambda _: Image.new("RGB", (40, 20))):
            pictures.index_picture_in_background(file["id"], "a.png", "storage/a.png")
        return self.cur.execute("SELECT * FROM files WHERE id = %s;", (file["id"],)).fetchone()

    def chunks(self, file_id):
        return [r["chunk_text"] for r in self.cur.execute(
            "SELECT chunk_text FROM document_chunks WHERE file_id = %s;", (file_id,)).fetchall()]

    def test_words_become_text_and_a_copy_keeps_both(self):
        self.words = "TOTAL  13.50"
        file = self.index()
        self.assertEqual(file["index_status"], "ready")
        copy = FileFolderHandler(self.cur).copy_file(uuid4(), file, None, "storage/b.png")
        for file_id in (file["id"], copy["id"]):
            self.assertEqual(self.chunks(file_id), ["File: a.png\n\nTOTAL  13.50"])
        self.assertEqual(sorted(self.names()), ["Copy of a.png", "a.png"])

    def test_a_picture_without_words_is_ready(self):
        file = self.index()
        self.assertEqual((file["index_status"], self.chunks(file["id"])), ("ready", []))
        self.assertEqual(self.names(), ["a.png"])

    def test_a_failure_is_shown_but_the_look_stays(self):
        with patch.object(opener.WordReader, "read", side_effect=RuntimeError), \
                patch.object(pictures, "logger"):
            self.assertEqual(self.index()["index_status"], "failed")
        self.assertEqual(self.names(), ["a.png"])

    def test_search_replies(self):
        self.picture("a.png", 0.08, self.folder("Work"))
        reply = TestClient(main.app).post("/api/search", json={"question": "x"}).json()
        [found] = reply["pictures"]
        self.assertEqual((found["file_name"], found["folder_path"], found["width"]), ("a.png", "/Work", 40))
        self.assertEqual(reply["chunks"], [])
        self.assertIn("/Work/a.png (likeness 0.080)", mcp_server.search_documents("x"))

    def test_reading_masks_secrets(self):
        with patch.object(read_document, "open_picture"):
            self.words = "password: hunter2"
            self.assertNotIn("hunter2", read_document.read_text("a.png")["text"])
            self.assertEqual(read_document.outline("a.png")["parts"][0]["number"], 1)
            self.words = ""
            self.assertEqual(read_document.outline("a.png")["parts"], [])
            with self.assertRaisesRegex(ValueError, "no readable text"):
                read_document.read_text("a.png")


class Uploading(unittest.TestCase):
    """What is refused before anything is saved."""

    def upload(self, data, ready=lambda: None):
        main.app.dependency_overrides[get_db] = lambda: None
        main.app.dependency_overrides[current_user] = lambda: ADMIN
        self.addCleanup(main.app.dependency_overrides.clear)
        with patch.object(file_routes, "check_ready", ready), \
                patch.object(file_routes, "refuse_target", lambda *_: None):
            return TestClient(main.app).post("/api/files/upload", files={"file": ("a.png", data)})

    def test_a_broken_picture(self):
        reply = self.upload(b"text")
        self.assertEqual((reply.status_code, reply.json()["detail"]), (400, "This file is not a readable picture."))

    def test_missing_models_are_explained(self):
        def missing():
            raise opener.PictureSearchUnavailable(opener.SETUP)

        reply = self.upload(drawing(), missing)
        self.assertEqual(reply.status_code, 503)
        self.assertIn("python -m search.pictures", reply.json()["detail"])
