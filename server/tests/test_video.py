"""Videos: small real ones made here, and fake models."""
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import av
import numpy
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import main
import mcp_server
from db.bin import Bin
from db.database import get_db
from db.file_folder_query import FileFolderHandler
from document import picture as opener
from document import video as opening
from document.video import Frame, check_video, frames, has_sound
from routes import files as file_routes
from search import pictures, rag, retrieval, speech, video
from search.speech import Line
from tests.support import DatabaseTest, vector


def scene(left, dot=False):
    picture = Image.new("RGB", (320, 180), "white")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((left, 40, left + 60, 120), fill="black")
    if dot:
        draw.rectangle((300, 5, 303, 15), fill="black")
    return picture


def film(path, *scenes, sound=False):
    """`scenes` are (picture, seconds), at 5 frames a second."""
    with av.open(str(path), "w") as file:
        stream = file.add_stream("mpeg4", rate=5)
        stream.codec_context.width, stream.codec_context.height = 320, 180
        voice = file.add_stream("aac", rate=16000) if sound else None
        count = 0
        for picture, seconds in scenes:
            for _ in range(seconds * 5):
                frame = av.VideoFrame.from_image(picture)
                frame.pts, frame.time_base = count, Fraction(1, 5)
                count += 1
                file.mux(stream.encode(frame))
        file.mux(stream.encode(None))
        if voice:
            quiet = av.AudioFrame.from_ndarray(numpy.zeros((1, 16000), numpy.int16), format="s16", layout="mono")
            quiet.sample_rate = 16000
            file.mux(voice.encode(quiet))
            file.mux(voice.encode(None))
    return str(path)


class Folder(unittest.TestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class Frames(Folder):
    def test_only_frames_that_differ(self):
        path = film(self.root / "a.mp4", (Image.new("RGB", (320, 180), "black"), 5), (scene(20), 5),
                    (scene(20, dot=True), 5), (scene(200), 10))
        self.assertEqual([(f.number, round(f.seconds)) for f in frames(path)], [(1, 5), (2, 15)])

    def test_a_long_video_gets_fewer(self):
        path = film(self.root / "a.mp4", *[(scene(20 + 80 * (n % 3)), 5) for n in range(6)])
        with patch.object(opening, "MAX_FRAMES", 3):
            self.assertEqual([round(f.seconds) for f in frames(path)], [0, 10, 20])

    def test_a_phone_held_upright(self):
        path = Path(film(self.root / "a.mp4", (scene(20), 1)))
        data = bytearray(path.read_bytes())
        at = data.index(b"tkhd") + 4 + 40  # the turn of the picture, as nine numbers
        for n, value in enumerate((0, 1, 0, -1, 0, 0)):
            data[at + 4 * n:at + 4 * n + 4] = (value * 65536).to_bytes(4, "big", signed=True)
        path.write_bytes(data)
        [frame] = frames(str(path))
        self.assertEqual(frame.picture.size, (180, 320))
        # a quarter turn clockwise brings the box from the left side to the top
        self.assertLess(frame.picture.getpixel((100, 50))[0], 50)
        self.assertGreater(frame.picture.getpixel((100, 270))[0], 200)

    def test_what_cannot_be_used(self):
        bad = self.root / "bad.mp4"
        bad.write_bytes(b"not a video" * 100)
        with self.assertRaisesRegex(ValueError, "not a readable video"):
            check_video(str(bad))
        path = film(self.root / "a.mp4", (scene(20), 2))
        check_video(path)
        self.assertFalse(has_sound(path))
        self.assertTrue(has_sound(film(self.root / "b.mp4", (scene(20), 1), sound=True)))
        with patch.object(opening, "MAX_HOURS", 1 / 3600), self.assertRaisesRegex(ValueError, "longer than"):
            check_video(path)


class Videos(Folder, DatabaseTest):
    def setUp(self):
        super().setUp()
        self.words = ["MENU\nRent: 480 euros", "Menu\nNotice: six weeks", "menu"]
        self.looks = [vector(0.07), vector(0.09), vector(0.08)]
        self.use(patch.object(pictures.look_model, "embed", lambda _: self.looks.pop(0)))
        self.use(patch.object(opener.WordReader, "read", lambda *_: self.words.pop(0)))
        self.use(patch.object(pictures, "check_ready"))
        self.use(patch.object(rag, "embed_texts", lambda texts, _: [vector(0.5) for _ in texts]))
        self.use(patch.object(pictures, "Path", lambda _, name: self.root / name))  # not in storage/
        self.use(patch.object(mcp_server, "db_session", rag.db_session))
        self.hear = self.use(patch.object(speech.speech_model, "hear", side_effect=lambda _: iter(
            [[Line(2, 4, "Good morning."), Line(64, 66, "The oven stopped.")]])))

    def index(self, sound=True):
        file = FileFolderHandler(self.cur).create_file(uuid4(), "a.mp4", None, "storage/none.mp4", None, 1)
        seen = [Frame(n, seconds, scene(20).resize((1280, 720))) for n, seconds in enumerate((0.0, 30.0, 70.0), 1)]
        with patch.object(video, "has_sound", return_value=sound), patch.object(video, "frames", return_value=seen), \
                patch.object(video, "logger"), patch.object(speech, "logger"), patch.object(pictures, "logger"):
            video.index_video_in_background(file["id"], "a.mp4", "none")
        return self.cur.execute("SELECT * FROM files WHERE id = %s;", (file["id"],)).fetchone()

    def test_speech_words_on_screen_and_looks(self):
        file = self.index()
        self.assertEqual(file["index_status"], "ready")
        chunks = self.cur.execute("SELECT * FROM document_chunks WHERE file_id = %s ORDER BY chunk_index;", (file["id"],)).fetchall()
        self.assertEqual([(c["start_seconds"], bool(c["picture_id"])) for c in chunks], [(2, False), (0, True), (30, True)])
        self.assertTrue(chunks[2]["chunk_text"].endswith("On screen:\nNotice: six weeks"))  # the menu once
        [picture] = retrieval.retrieve("x")["pictures"]  # the best of three frames
        self.assertEqual(picture["location"], {"time": "0:30", "seconds": 30.0})
        self.assertEqual(picture["width"], 1280)
        with Image.open(self.root / f"{picture['id']}.webp") as saved:
            self.assertEqual(saved.size, (640, 360))
        self.assertIn("a.mp4, time 0:30", mcp_server.search_documents("x"))
        text = mcp_server.read_document("a.mp4")
        self.assertIn("[0:00] On screen: MENU | Rent: 480 euros\n[0:02] Good morning.\n[0:30] On screen: Notice", text)
        self.assertIn("[1:04] The oven stopped.", text)

    def test_one_part_failing_does_not_cost_the_other(self):
        self.hear.side_effect = RuntimeError
        self.assertEqual(self.index()["index_status"], "ready")
        self.assertEqual(len(retrieval.retrieve("x")["pictures"]), 1)
        self.hear.side_effect = lambda _: iter([[Line(2, 4, "Good morning.")]])
        with patch.object(video, "read_frame", side_effect=RuntimeError):
            file = self.index()
        self.assertEqual(file["index_status"], "ready")
        self.assertEqual(len(speech.transcript(self.cur, file["id"])), 1)

    def test_without_sound(self):
        self.assertEqual(self.index(sound=False)["index_status"], "ready")
        self.hear.assert_not_called()

    def test_a_copy_and_deleting_for_good(self):
        file = self.index()
        copy = FileFolderHandler(self.cur).copy_file(uuid4(), file, None, "storage/none2.mp4")
        times = self.cur.execute("SELECT start_seconds AS s FROM pictures WHERE file_id = %s ORDER BY 1;", (copy["id"],)).fetchall()
        self.assertEqual([row["s"] for row in times], [0, 30, 70])
        self.assertEqual(len(list(self.root.glob("*.webp"))), 6)
        Bin(self.cur).put_file(file)
        Bin(self.cur).delete(file["id"])
        self.assertEqual(len(list(self.root.glob("*.webp"))), 3)

    def test_uploading(self):
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        client = TestClient(main.app)
        with patch.object(file_routes, "check_ready"), patch.object(file_routes.speech_model, "find"):
            reply = client.post("/api/files/upload", files={"file": ("a.mp4", b"nothing")})
            self.assertEqual((reply.status_code, reply.json()["detail"]), (400, "This file is not a readable video."))
            with patch.object(file_routes, "MAX_VIDEO_MB", 0):
                self.assertEqual(client.post("/api/files/upload", files={"file": ("a.mp4", b"x")}).status_code, 413)
