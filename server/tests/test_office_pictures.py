"""Pictures inside Word and Excel files, small real ones made here. No model is used."""
import io
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

import main
import mcp_server
from db.database import get_db
from db.file_folder_query import FileFolderHandler
from document import picture as opener
from document.doc_loader import DocLoader
from document.office_pictures import has_pictures, office_pictures
from document.sheet_formatter import format_workbook, row_section
from routes import files as file_routes
from search import pictures, rag, retrieval
from tests.support import DatabaseTest, vector

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
D = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"


def png(colour, size=(100, 60)):
    data = io.BytesIO()
    Image.new("RGB", size, colour).save(data, "PNG")
    return data.getvalue()


def links(**targets):
    """Relationships as id=(type, target)."""
    return f'<Relationships xmlns="{P}">' + "".join(
        f'<Relationship Id="{key}" Type="{R}/{kind}" Target="{target}"'
        f'{" TargetMode=" + chr(34) + "External" + chr(34) if target.startswith("http") else ""}/>'
        for key, (kind, target) in targets.items()) + "</Relationships>"


def blip(key, crop=""):
    return f'<a:blipFill xmlns:a="{A}"><a:blip r:embed="{key}"/>{crop}</a:blipFill>'


def paragraph(text="", style="", inside=""):
    style = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{style}<w:r><w:t>{text}</w:t>{inside}</w:r></w:p>"


class OfficePictures(DatabaseTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.words = []
        self.use(patch.object(pictures.look_model, "embed", lambda _: vector(0.08)))
        self.use(patch.object(opener.WordReader, "read", lambda *_: self.words.pop(0) if self.words else ""))
        self.ready = [self.use(patch.object(module, "check_ready")) for module in (pictures, file_routes)]
        self.use(patch.object(rag, "embed_texts", lambda texts, _: [vector(0.5) for _ in texts]))
        self.use(patch.object(pictures, "Path", lambda _, name: self.root / name))  # not in storage/
        self.use(patch.object(mcp_server, "db_session", rag.db_session))

    def write(self, name, parts):
        path = self.root / name
        with zipfile.ZipFile(path, "w") as archive:
            for part, data in {"[Content_Types].xml": "<Types/>", **parts}.items():
                archive.writestr(part, data)
        return str(path)

    def word(self, *paragraphs, media=None, **targets):
        return self.write("a.docx", {
            "word/document.xml": f'<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{"".join(paragraphs)}</w:body></w:document>',
            "word/_rels/document.xml.rels": links(**{k: ("image", v) for k, v in targets.items()}),
            **{f"word/media/{k}": v for k, v in (media or {}).items()}})

    def excel(self, *pictures_at, rows=()):
        """`pictures_at` is a list of (row, colour); a row is a list of values."""
        cells = "".join(
            f'<row r="{n}">' + "".join(f'<c r="{chr(65 + i)}{n}" t="inlineStr"><is><t>{v}</t></is></c>'
                                       for i, v in enumerate(row)) + "</row>"
            for n, row in enumerate(rows, start=1))
        anchors = "".join(
            f"<d:oneCellAnchor><d:from><d:col>2</d:col><d:colOff>0</d:colOff><d:row>{row - 1}</d:row></d:from>"
            f"<d:pic>{blip(f'p{n}')}</d:pic></d:oneCellAnchor>" for n, (row, _) in enumerate(pictures_at))
        return self.write("a.xlsx", {
            "xl/workbook.xml": f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="Login" r:id="s1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": links(s1=("worksheet", "worksheets/sheet1.xml")),
            "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{S}"><sheetData>{cells}</sheetData></worksheet>',
            "xl/worksheets/_rels/sheet1.xml.rels": links(d1=("drawing", "../drawings/drawing1.xml")),
            "xl/drawings/drawing1.xml": f'<d:wsDr xmlns:d="{D}" xmlns:r="{R}">{anchors}</d:wsDr>',
            "xl/drawings/_rels/drawing1.xml.rels": links(**{
                f"p{n}": ("image", f"../media/{n}.png") for n in range(len(pictures_at))}),
            **{f"xl/media/{n}.png": png(colour) for n, (_, colour) in enumerate(pictures_at)}})

    def index(self, path):
        name = Path(path).name
        file = FileFolderHandler(self.cur).create_file(uuid4(), name, None, path, None, 1)
        sheets = format_workbook(path) if name.endswith(".xlsx") else None
        sections = DocLoader(path).load_sections() if sheets is None else [
            row_section(s["name"], number, data) for s in sheets for number, data in s["rows"]]
        with patch.object(pictures, "logger"):
            pictures.index_office_in_background(file["id"], name, path, sections, sheets)
        return self.cur.execute("SELECT * FROM files WHERE id = %s;", (file["id"],)).fetchone()

    def chunks(self, file):
        return self.cur.execute("SELECT * FROM document_chunks WHERE file_id = %s ORDER BY chunk_index;",
                                (file["id"],)).fetchall()

    def test_a_word_picture_belongs_to_the_nearest_heading(self):
        path = self.word(
            paragraph(inside=blip("a")), paragraph("Oven", "Heading1"), paragraph("Text", inside=blip("b")),
            f'<w:tbl><w:tr><w:tc>{paragraph("Cell", inside=blip("c"))}</w:tc></w:tr></w:tbl>',
            media={"a.png": png("red"), "b.png": png("blue"), "c.png": png("green")},
            a="media/a.png", b="/word/media/b.png", c="media/c.png")
        self.assertEqual([(f.place["section_number"], f.place["heading"]) for f in office_pictures(path)],
                         [(0, None), (1, "Oven"), (1, "Oven")])

    def test_what_is_left_out(self):
        path = self.word(
            paragraph(inside=blip("a") + blip("a") + blip("tiny") + blip("web") + blip("bad") + blip("gone")),
            f'<mc:Fallback xmlns:mc="x">{blip("b")}</mc:Fallback>',
            media={"a.png": png("red"), "b.png": png("blue"), "tiny.png": png("red", (16, 16)), "bad.emf": b"EMF"},
            a="media/a.png", b="media/b.png", tiny="media/tiny.png", web="http://example.com/a.png",
            bad="media/bad.emf", gone="media/gone.png")
        self.assertEqual(len(list(office_pictures(path))), 1)
        self.assertFalse(has_pictures(self.word(paragraph("Only text"))))

    def test_the_part_that_was_cropped_away_is_not_kept(self):
        path = self.word(paragraph(inside=blip("a", '<a:srcRect l="25000" b="40000"/>')),
                         media={"a.png": png("red")}, a="media/a.png")
        self.assertEqual([f.picture.size for f in office_pictures(path)], [(75, 36)])

    def test_search_and_reading_a_word_file(self):
        self.words = ["ValueError: no program"]
        path = self.word(paragraph("Intro"), paragraph("Oven", "Heading1"), paragraph("Look here.", inside=blip("a")),
                         paragraph("End", "Heading1"), paragraph("Bye"), media={"a.png": png("red")}, a="media/a.png")
        file = self.index(path)
        self.assertEqual(file["index_status"], "ready")
        self.assertIn("# Oven\nValueError: no program", self.chunks(file)[-1]["chunk_text"])
        [chunk] = [c for c in retrieval.retrieve("x")["chunks"] if c["picture_id"]]
        self.assertEqual(chunk["location"], {"heading": "Oven"})
        self.assertEqual(retrieval.retrieve("x")["pictures"][0]["location"], {"heading": "Oven"})
        self.assertIn("a.docx, heading Oven (likeness", mcp_server.search_documents("x"))
        self.assertIn("# Oven\n\nLook here.\n\nText in a picture:\nValueError: no program",
                      mcp_server.read_document("a.docx", heading="Oven"))

    def test_text_is_chunked_as_without_pictures(self):
        parts = [paragraph("Alone", "Heading1"), paragraph("Oven", "Heading2"), paragraph("Look here.")]
        plain = [c["chunk_text"] for c in self.chunks(self.index(self.word(*parts)))]
        self.words = ["words"]
        with_picture = self.index(self.word(*parts, paragraph(inside=blip("a")), media={"a.png": png("red")}, a="media/a.png"))
        self.assertEqual([c["chunk_text"] for c in self.chunks(with_picture)][:-1], plain)

    def test_an_excel_picture_belongs_to_its_row(self):
        self.words = ["ValueError: no program", "Far below"]
        path = self.excel((2, "red"), (9, "blue"), rows=[["TC ID", "Title", "Status"], ["OV-1", "Wrong temperature", "Fail"]])
        file = self.index(path)
        row, first, second = self.chunks(file)[-3:]
        self.assertTrue(row["row_id"])
        self.assertIsNone(first["row_id"])
        self.assertIn("## Row 2 | TC ID: OV-1\nValueError", first["chunk_text"])
        self.assertIn("## Sheet: Login\n## Row 9\nFar below", second["chunk_text"])
        places = {str(c["location"]) for c in retrieval.retrieve("x")["chunks"] if c["picture_id"]}
        self.assertEqual(places, {"{'sheet': 'Login', 'row': 2}", "{'sheet': 'Login', 'row': 9}"})
        text = mcp_server.read_document("a.xlsx", sheet="Login", start=2)
        self.assertIn("Status: Fail\n\nText in a picture:\nValueError", text)
        self.assertIn("Text in a picture:\nFar below", text)
        copy = FileFolderHandler(self.cur).copy_file(uuid4(), file, None, str(self.root / "b.xlsx"))
        rows = self.cur.execute("SELECT sheet_name, row_number FROM pictures WHERE file_id = %s ORDER BY row_number;", (copy["id"],)).fetchall()
        self.assertEqual([tuple(r.values()) for r in rows], [("Login", 2), ("Login", 9)])

    def test_files_with_only_pictures(self):
        for path in (self.excel((5, "red")), self.word(paragraph(inside=blip("a")), media={"a.png": png("red")}, a="media/a.png")):
            file = self.index(path)
            self.assertEqual((file["index_status"], self.chunks(file)), ("ready", []))
        self.assertEqual(self.cur.execute("SELECT count(*) AS n FROM sheets;").fetchone()["n"], 1)

    def test_uploading(self):
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        client = TestClient(main.app)
        paths = [self.excel((5, "red")), self.word(paragraph())]
        self.ready[1].side_effect = opener.PictureSearchUnavailable("not set up")
        answers = [client.post("/api/files/upload", files={"file": (Path(p).name, Path(p).read_bytes())}) for p in paths]
        self.assertEqual([a.status_code for a in answers], [503, 400])

    def test_damaged_pictures_never_cost_the_text(self):
        path = self.excel((2, "red"), rows=[["A", "B", "C"], ["1", "2", "3"]])
        with zipfile.ZipFile(path) as archive:
            parts = {n: archive.read(n) for n in archive.namelist()}
        file = self.index(self.write("a.xlsx", {**parts, "xl/drawings/drawing1.xml": "<broken"}))
        self.assertEqual(file["index_status"], "ready")
        self.assertTrue(self.chunks(file))
