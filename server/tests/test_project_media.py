"""Pictures, recordings, videos and scans in project folders. The models are fake."""
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from PIL import Image

import mcp_server
from document import picture as opener
from project import media
from project.sync import sync
from search import pictures, rag, retrieval, speech
from search.speech import Line
from tests.support import vector
from tests.test_projects import ProjectTest


class ProjectMedia(ProjectTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.storage = Path(folder.name)
        self.looked = 0
        self.words = "Rent: 480 euros"
        self.use(patch.object(pictures.look_model, "embed", self._look))
        self.use(patch.object(opener.WordReader, "read", lambda *_: self.words))
        self.use(patch.object(pictures, "Path", lambda _, name: self.storage / name))  # not in storage/
        self.use(patch.object(pictures, "check_ready"))
        self.ready = self.use(patch.object(media, "check_ready"))
        self.find = self.use(patch.object(media.speech_model, "find"))
        self.use(patch.object(media, "COPY", f"test-{self.storage.name}"))
        self.use(patch.object(media, "problem", ""))
        self.use(patch.object(media, "check_recording"))
        self.use(patch.object(mcp_server, "db_session", rag.db_session))
        self.hear = self.use(patch.object(speech.speech_model, "hear", side_effect=lambda _: iter(
            [[Line(2, 4, "The oven stopped.")]])))
        for module in (media, speech, pictures):
            self.use(patch.object(module, "logger"))

    def _look(self, _):
        self.looked += 1
        return vector(0.09)

    def picture(self, name, colour="red", size=(200, 150)):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, colour).save(path)
        return path

    def read(self, project):
        """What the two threads do: one round for the text, one for the media."""
        sync(project)
        media.read_waiting()
        return self.files(project)

    def row(self, name):
        return self.cur.execute("SELECT * FROM files WHERE display_name = %s;", (name,)).fetchone()

    def cut_outs(self):
        return len(list(self.storage.glob("*.webp")))

    def test_code_does_not_wait_for_a_picture(self):
        path = self.picture("docs/stall.png")
        self.picture("icon.png", size=(64, 64))
        project = self.open()
        self.assertEqual(self.files(project), {"src/app.py": "ready", "README.md": "ready",
                                               "docs/stall.png": "indexing", "icon.png": "indexing"})
        state = self.call("GET", "/projects")[0]
        self.assertEqual((state["status"], state["waiting"], state["media_waiting"]), ("ready", 0, 2))

        files = self.read(project)
        self.assertEqual((files["docs/stall.png"], files["icon.png"]), ("ready", "skipped"))
        after = self.call("GET", "/projects")[0]
        self.assertEqual(after["media_waiting"], 0)
        self.assertGreater(after["revision"], state["revision"])  # the app shows it
        [found] = self.call("POST", "/search", question="stall")["pictures"]
        self.assertEqual(found["disk_path"], path.as_posix())
        self.assertIn(f"on disk {path.as_posix()}", mcp_server.search_documents("stall"))
        self.assertEqual(self.update(project), [])
        media.read_waiting()
        self.assertEqual(self.looked, 1)

    def test_moving_and_renaming_read_nothing_again(self):
        self.write("talk.mp3", b"sound")
        project = self.open()
        self.assertEqual(self.read(project)["talk.mp3"], "ready")
        (self.root / "old").mkdir()
        (self.root / "talk.mp3").rename(self.root / "old/talk.mp3")
        self.assertEqual(self.update(project), [])
        (self.root / "old/talk.mp3").rename(self.root / "old/meeting.mp3")
        self.assertEqual(self.update(project), ["File: meeting.mp3\n\nThe oven stopped."])
        self.assertEqual(self.read(project)["old/meeting.mp3"], "ready")
        self.assertEqual(self.hear.call_count, 1)
        [found] = [c for c in retrieval.retrieve("oven")["chunks"] if c["display_name"] == "meeting.mp3"]
        self.assertEqual(found["location"]["seconds"], 2)
        self.assertEqual(self.update(project), [])

    def test_a_change_replaces_what_was_seen(self):
        scan = self.root / "contract.pdf"
        Image.new("RGB", (850, 1100), "white").save(scan)
        page = pictures.look_at_pages
        self.use(patch.object(pictures, "look_at_pages", lambda path: self._not_blank(page(path))))
        project = self.open()
        self.words = ""  # a photo that fills the page, so it is cut out
        self.assertEqual(self.read(project)["contract.pdf"], "ready")
        self.assertEqual(self.cut_outs(), 1)
        first = set(self.storage.iterdir())
        Image.new("RGB", (850, 1000), "white").save(scan)
        self.assertEqual(self.read(project)["contract.pdf"], "ready")
        self.assertEqual(self.cut_outs(), 1)
        self.assertTrue(first.isdisjoint(self.storage.iterdir()))
        scan.unlink()
        self.read(project)
        self.assertEqual(self.cut_outs(), 0)

    @staticmethod
    def _not_blank(pages):
        for page in pages:
            page.blank = False
            yield page

    def test_removing_the_project_removes_only_what_was_made(self):
        self.picture("a.png")
        project = self.open()
        self.read(project)
        made = self.storage / "made.webp"
        made.write_bytes(b"x")
        self.cur.execute("UPDATE pictures SET disk_path = %s;", (made.as_posix(),))
        self.call("DELETE", f"/projects/{project}")
        self.assertFalse(made.exists())
        self.assertTrue((self.root / "a.png").exists())

    def test_a_file_that_changes_while_it_is_read(self):
        path = self.write("talk.mp3", b"first")
        project = self.open()

        def hear(copy):
            self.assertEqual(Path(copy).read_bytes(), b"first")
            path.unlink()  # not in use, although it is being read
            path.write_bytes(b"second version")
            sync(project)
            return iter([[Line(2, 4, "First.")]])

        self.hear.side_effect = lambda copy: hear(copy) if self.hear.call_count == 1 else iter([[Line(1, 2, "Second.")]])
        self.assertEqual(self.read(project)["talk.mp3"], "ready")
        self.assertEqual(self.hear.call_count, 2)
        texts = self.cur.execute("SELECT chunk_text AS t FROM document_chunks WHERE file_id = %s;", (self.row("talk.mp3")["id"],)).fetchall()
        self.assertEqual([row["t"] for row in texts], ["File: talk.mp3\n\nSecond."])
        self.assertEqual(list(Path("temporary").glob(f"{media.COPY}*")), [])

    def test_a_missing_model(self):
        self.write("talk.mp3", b"sound")
        self.picture("a.png")
        self.find.side_effect = ValueError("Audio search is not set up.")
        project = self.open()
        files = self.read(project)
        self.assertEqual((files["talk.mp3"], files["a.png"]), ("skipped", "ready"))
        state = self.call("GET", "/projects")[0]
        self.assertEqual((state["media_waiting"], state["media_problem"]), (1, "Audio search is not set up."))
        media.read_waiting()
        self.assertEqual(self.call("GET", "/projects")[0]["revision"], state["revision"])  # the app stays quiet
        self.find.side_effect = None
        self.assertEqual(self.read(project)["talk.mp3"], "ready")
        self.assertEqual(self.call("GET", "/projects")[0]["media_problem"], "")

    def test_ollama_not_running(self):
        self.write("talk.mp3", b"sound")
        project = self.open()
        self.embed.side_effect = URLError("refused")
        media.read_waiting()
        self.hear.assert_not_called()  # an hour of listening would be lost
        self.assertIn("Ollama", self.call("GET", "/projects")[0]["media_problem"])
        self.embed.side_effect = self._embed_chunks
        self.assertEqual(self.read(project)["talk.mp3"], "ready")

    def test_unreadable_and_large_files(self):
        self.write("broken.png", b"\x89PNG\0\0")
        self.write("empty.mp3", b"")
        self.write("large.mp3", b"123456")
        with patch.dict("project.sync.MEDIA_BYTES", {".mp3": 5}):
            project = self.open()
            files = self.read(project)
            self.assertEqual([files[n] for n in ("broken.png", "empty.mp3", "large.mp3")],
                             ["failed", "skipped", "skipped"])
            self.assertEqual(self.update(project), [])
        self.assertEqual(self.call("GET", "/projects")[0]["media_waiting"], 0)

    def test_quick_files_come_first(self):
        for name in ("a.mp4", "b.mp3", "c.png"):
            self.write(name, b"x")
        self.open()
        order = []
        with patch.object(media, "_read", lambda file, _: order.append(file["display_name"])):
            media.read_waiting()
        self.assertEqual(order, ["c.png", "b.mp3", "a.mp4"])

    def test_files_listed_before_this_was_built(self):
        from db.migrate import STATEMENTS
        self.picture("a.png")
        project = self.open()
        self.cur.execute("UPDATE files SET media_waiting = NULL;")
        self.cur.execute("UPDATE files SET index_status = 'skipped' WHERE display_name = 'a.png';")
        for statement in STATEMENTS:
            if "media_waiting" in statement:
                self.cur.execute(statement)
        self.assertEqual(self.call("GET", "/projects")[0]["media_waiting"], 1)
        self.assertEqual(self.read(project)["a.png"], "ready")

