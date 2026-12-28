"""Pictures inside PDFs and scanned pages. Pages are really drawn; no model is used."""
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

import main
import mcp_server
from db.bin import Bin
from db.database import get_db
from db.file_folder_query import FileFolderHandler
from document import picture as opener
from document.doc_loader import DocLoader
from document.pdf_pictures import Page, _join, look_at_pages, shows_something
from routes import files as file_routes
from search import pictures, rag, retrieval
from tests.support import DatabaseTest, vector


def drawn(dark=True, size=(850, 1100)):
    page = Image.new("RGB", size, "white")
    if dark:
        ImageDraw.Draw(page).rectangle((100, 100, 500, 300), fill="black")
    return page


class PdfPictures(DatabaseTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.words = ["The rent is 480 euros. " * 12]
        self.use(patch.object(pictures.look_model, "embed", lambda _: vector(0.08)))
        self.use(patch.object(opener.WordReader, "read", lambda *_: self.words.pop(0) if self.words else ""))
        for module in (pictures, file_routes):
            self.use(patch.object(module, "check_ready", lambda: None))
        self.use(patch.object(rag, "embed_texts", lambda texts, _: [vector(0.5) for _ in texts]))
        self.use(patch.object(pictures, "Path", lambda _, name: self.root / name))  # not in storage/

    def pdf(self, *pages):
        path = self.root / "a.pdf"
        pages[0].save(path, save_all=True, append_images=pages[1:])
        return str(path)

    def index(self, path, sections=(), pages=()):
        file = FileFolderHandler(self.cur).create_file(uuid4(), "a.pdf", None, path, None, 1)
        with patch.object(pictures, "logger"):
            pictures.index_pdf_in_background(file["id"], "a.pdf", path, list(sections), list(pages))
        return self.cur.execute("SELECT * FROM files WHERE id = %s;", (file["id"],)).fetchone()

    def seen(self, *pages):
        return self.use(patch.object(pictures, "look_at_pages", lambda _: iter(pages)))

    def rows(self, table, file):
        order = "chunk_index" if table == "document_chunks" else "page_number, id"
        return self.cur.execute(f"SELECT * FROM {table} WHERE file_id = %s ORDER BY {order};", (file["id"],)).fetchall()

    def test_pages_are_drawn(self):
        path = self.pdf(drawn(), drawn(dark=False))
        first, second = look_at_pages(path)
        self.assertEqual((first.number, first.text_length, first.covered, first.blank), (1, 0, True, False))
        self.assertEqual((second.number, second.blank), (2, True))
        self.assertTrue(shows_something(path))
        self.assertFalse(shows_something(self.pdf(drawn(dark=False))))

    def test_turned_pages(self):
        turned = PdfWriter()
        for angle in (0, 90, 180, 270):
            turned.add_page(PdfReader(self.pdf(drawn())).pages[0]).rotate(angle)
        turned.write(self.root / "turned.pdf")
        seen = list(look_at_pages(str(self.root / "turned.pdf")))
        self.assertEqual([page.picture.width > page.picture.height for page in seen], [False, True, False, True])
        self.assertTrue(all(page.covered for page in seen))

    def test_a_file_that_is_no_pdf(self):
        path = self.root / "bad.pdf"
        path.write_bytes(b"%PDF-nothing")
        with self.assertRaisesRegex(ValueError, "Could not read this PDF"):
            list(look_at_pages(str(path)))

    def test_strips_become_one_picture(self):
        strips = [((0, 0, 100, 50), "a"), ((0, 100, 100, 150), "c"), ((0, 51, 100, 99), "b"), ((300, 0, 400, 50), "d")]
        self.assertEqual(sorted(box for box, _ in _join(strips)), [(0, 0, 100, 150), (300, 0, 400, 50)])

    def test_a_scan_is_found_by_its_words_and_page(self):
        file = self.index(self.pdf(drawn(dark=False), drawn()))
        self.assertEqual(file["index_status"], "ready")
        [picture] = self.rows("pictures", file)
        self.assertEqual((picture["page_number"], picture["embedding"], picture["disk_path"]), (2, None, None))
        chunk = self.rows("document_chunks", file)[0]
        self.assertEqual((chunk["page_number"], chunk["picture_id"]), (2, picture["id"]))
        found = retrieval.retrieve("x")
        self.assertEqual(found["chunks"][0]["location"], {"page": 2})
        self.assertEqual(found["pictures"], [])  # a page of text is no picture

    def test_pictures_and_text_of_the_same_page(self):
        self.words = ["ValueError", ""]
        logo = ((600, 0, 800, 200), "logo")
        self.seen(Page(1, 400, drawn(), False, boxes=[((100, 100, 500, 300), "error"), logo]),
                  Page(2, 400, drawn(), False, boxes=[logo]))
        file = self.index("a.pdf", ["Opening", "Closing"], [1, 2])
        self.assertEqual([(p["page_number"], p["width"], p["words"]) for p in
                          sorted(self.rows("pictures", file), key=lambda p: -p["width"])],
                         [(1, 400, "ValueError"), (1, 200, "")])  # the logo once
        self.assertEqual([(c["page_number"], bool(c["picture_id"])) for c in self.rows("document_chunks", file)],
                         [(1, False), (2, False), (1, True)])
        self.assertEqual({str(p["location"]) for p in retrieval.retrieve("x")["pictures"]}, {"{'page': 1}"})
        self.assertIn("/a.pdf, page 1 (likeness", mcp_server.search_documents("x"))
        with patch.object(mcp_server, "db_session", rag.db_session), \
                patch.object(DocLoader, "load_pages", lambda _: (["Opening", "Closing"], [1, 2])):
            self.assertIn("## Page 1\nOpening\n\nValueError\n\n## Page 2\nClosing", mcp_server.read_document("a.pdf"))

    def test_a_scan_with_its_own_text_is_not_read_again(self):
        self.seen(Page(1, 900, drawn(), False, covered=True))
        file = self.index("a.pdf", ["Its text"], [1])
        self.assertEqual((file["index_status"], self.rows("pictures", file)), ("ready", []))
        self.assertEqual(len(self.words), 1)

    def test_a_photo_page_is_a_picture(self):
        self.words = ["Harbour"]
        file = self.index(self.pdf(drawn()))
        [picture] = self.rows("pictures", file)
        self.assertIsNotNone(picture["embedding"])
        self.assertTrue(Path(picture["disk_path"]).exists())

    def test_a_problem_never_costs_the_text(self):
        with patch.object(pictures, "read_page", side_effect=RuntimeError):
            file = self.index(self.pdf(drawn()), ["Its text"], [1])
            self.assertEqual((file["index_status"], len(self.rows("document_chunks", file))), ("ready", 1))
            self.assertEqual(self.index(self.pdf(drawn()))["index_status"], "failed")
        with patch.object(pictures, "check_ready", side_effect=opener.PictureSearchUnavailable("x")):
            self.assertEqual(self.index(self.pdf(drawn()), ["Its text"], [1])["index_status"], "ready")

    def test_a_copy_and_deleting_for_good(self):
        self.words = ["Harbour"]
        file = self.index(self.pdf(drawn()))
        copy = FileFolderHandler(self.cur).copy_file(uuid4(), file, None, str(self.root / "b.pdf"))
        [first], [second] = self.rows("pictures", file), self.rows("pictures", copy)
        self.assertNotEqual(first["disk_path"], second["disk_path"])
        self.assertEqual(self.rows("document_chunks", copy)[0]["picture_id"], second["id"])
        Bin(self.cur).put_file(file)
        self.assertEqual(Bin(self.cur).delete(file["id"]), [])
        self.assertEqual([Path(p["disk_path"]).exists() for p in (first, second)], [False, True])

    def test_the_picture_itself(self):
        self.words = ["Harbour"]
        file = self.index(self.pdf(drawn()))
        [picture] = self.rows("pictures", file)
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        client = TestClient(main.app)
        reply = client.get(f"/api/files/{file['id']}/pictures/{picture['id']}")
        self.assertEqual((reply.status_code, reply.headers["content-type"]), (200, "image/webp"))
        self.assertEqual(client.get(f"/api/files/{uuid4()}/pictures/{picture['id']}").status_code, 404)

    def test_an_older_database_keeps_its_pictures(self):
        self.file("old.png", [("words", 0.5)])
        self.cur.execute("CREATE TABLE picture_looks (file_id uuid, embedding vector(768), width int, height int);")
        self.cur.execute("INSERT INTO picture_looks SELECT id, %s, 40, 20 FROM files;", (vector(0.08),))
        from db.migrate import STATEMENTS
        for _ in range(2):
            for statement in STATEMENTS:
                self.cur.execute(statement)
        [found] = retrieval.retrieve("x")["pictures"]
        chunk = self.cur.execute("SELECT picture_id FROM document_chunks;").fetchone()
        self.assertEqual((found["display_name"], chunk["picture_id"]), ("old.png", found["id"]))
