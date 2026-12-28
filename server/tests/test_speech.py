"""Recordings: real sound made here, and a fake speech model."""
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import numpy
from fastapi.testclient import TestClient

import main
import mcp_server
from db.database import get_db
from db.file_folder_query import FileFolderHandler
from document import audio
from routes import files as file_routes
from search import rag, retrieval, row_count, speech
from search.speech import Line, passages
from tests.support import DatabaseTest, vector


def tone(path, seconds, rate=8000, quiet_at=None):
    sound = 9000 * numpy.sin(numpy.arange(int(seconds * rate)) / 5)
    if quiet_at is not None:
        sound[int(quiet_at * rate):int((quiet_at + 1) * rate)] = 0
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(sound.astype(numpy.int16).tobytes())
    return str(path)


class Folder(unittest.TestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class Sound(Folder):
    def test_a_long_recording_is_cut_where_it_is_quiet(self):
        with patch.multiple(audio, PIECE=20 * audio.RATE, SEARCH=8 * audio.RATE):
            found = list(audio.pieces(tone(self.root / "a.wav", 50, quiet_at=15)))
        starts = [start for start, _ in found]
        self.assertEqual(starts[0], 0)
        self.assertTrue(15 <= starts[1] <= 16)
        ends = [start + len(sound) / audio.RATE for start, sound in found]
        self.assertEqual(ends[:-1], starts[1:])  # nothing lost or repeated
        self.assertAlmostEqual(ends[-1], 50, delta=0.1)

    def test_what_cannot_be_used(self):
        bad = self.root / "bad.mp3"
        bad.write_bytes(b"not sound" * 100)
        with self.assertRaisesRegex(ValueError, "not a readable recording"):
            audio.check_recording(str(bad))
        path = tone(self.root / "a.wav", 2)
        audio.check_recording(path)
        with patch.object(audio, "MAX_HOURS", 1 / 3600), self.assertRaisesRegex(ValueError, "longer than"):
            audio.check_recording(path)

    def test_times(self):
        self.assertEqual([audio.clock(s) for s in (0, 65.9, 3725)], ["0:00", "1:05", "1:02:05"])


class Passages(unittest.TestCase):
    def test_sentences_are_joined_until_there_is_enough(self):
        lines = [Line(i, i + 1, "x" * 100) for i in range(10)]
        found = passages(lines)
        self.assertEqual([start for start, _ in found], [0, 2, 4, 6, 8])
        self.assertTrue(all(len(text) <= speech.PASSAGE for _, text in found))

    def test_a_long_pause_starts_a_new_one(self):
        lines = [Line(0, 5, "a" * 250), Line(9, 10, "b"), Line(20, 21, "c")]
        self.assertEqual([start for start, _ in passages(lines)], [0, 9])  # "b" alone is too short
        self.assertEqual(passages([]), [])


class Recordings(Folder, DatabaseTest):
    def setUp(self):
        super().setUp()
        self.said = [[Line(0, 4, "Good morning.")], [Line(64.2, 70, "The rent is 480 euros.")]]
        self.use(patch.object(speech.speech_model, "hear", lambda _: iter(self.said)))
        self.use(patch.object(rag, "embed_texts", lambda texts, _: [vector(0.5) for _ in texts]))
        for module in (mcp_server, row_count):
            self.use(patch.object(module, "db_session", rag.db_session))

    def index(self):
        file = FileFolderHandler(self.cur).create_file(uuid4(), "a.mp3", None, "storage/none.mp3", None, 1)
        with patch.object(speech, "logger"):
            speech.index_recording_in_background(file["id"], "a.mp3", "none")
        return self.cur.execute("SELECT * FROM files WHERE id = %s;", (file["id"],)).fetchone()

    def test_search_gives_the_time(self):
        with patch.object(speech, "PASSAGE", 20):
            self.assertEqual(self.index()["index_status"], "ready")
        self.scores = {"rent": 0.9}
        self.assertEqual(retrieval.retrieve("x")["chunks"][0]["location"], {"time": "1:04", "seconds": 64.2})
        self.assertIn("time 1:04", mcp_server.search_documents("x"))

    def test_reading_and_counting(self):
        self.index()
        minute = "[1:04] The rent is 480 euros."
        with patch("os.path.exists", return_value=True):
            self.assertIn(minute, mcp_server.read_document("a.mp3", start=2))
        self.assertIn('"unit": "minute"', mcp_server.document_outline("a.mp3"))
        found = row_count.count_rows(["rent"])
        self.assertEqual((found["other_files"][0]["sections"], found["unreadable"]), ([minute], []))

    def test_a_recording_without_speech(self):
        self.said = [[]]
        self.assertEqual(self.index()["index_status"], "ready")
        with self.assertRaisesRegex(ValueError, "no transcript"):
            mcp_server.read_document("a.mp3")

    def test_a_copy_keeps_the_times(self):
        file = self.index()
        copy = FileFolderHandler(self.cur).copy_file(uuid4(), file, None, "storage/copy.mp3")
        self.assertEqual(speech.transcript(self.cur, copy["id"]), speech.transcript(self.cur, file["id"]))
        [chunk] = self.cur.execute("SELECT start_seconds FROM document_chunks WHERE file_id = %s;", (copy["id"],)).fetchall()
        self.assertEqual(chunk["start_seconds"], 0)

    def test_a_deleted_recording_is_not_finished(self):
        with patch.object(speech, "_exists", return_value=False), patch.object(rag, "index_file") as save:
            self.index()
        save.assert_not_called()

    def test_the_api(self):
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        client = TestClient(main.app)
        file = self.index()
        reply = client.get(f"/api/files/{file['id']}/transcript").json()
        self.assertEqual([line["text"] for line in reply["lines"]], ["Good morning.", "The rent is 480 euros."])
        sound = Path(tone(self.root / "a.wav", 1)).read_bytes()
        with patch.object(file_routes.speech_model, "find", side_effect=audio.SpeechUnavailable("not set up")):
            self.assertEqual(client.post("/api/files/upload", files={"file": ("a.wav", sound)}).status_code, 503)
        with patch.object(file_routes.speech_model, "find"):
            self.assertEqual(client.post("/api/files/upload", files={"file": ("a.wav", b"RIFF")}).status_code, 400)
            with patch.object(file_routes, "MAX_AUDIO_MB", 0):
                self.assertEqual(client.post("/api/files/upload", files={"file": ("a.wav", sound)}).status_code, 413)
