"""Turns the speech in recordings into text, on this computer.

Every sentence keeps the time where it was said, so a search result can open the
recording there. The server never downloads the model; run `python -m search.speech`
once to do that.
"""
import logging
import os
import threading
import time
from collections.abc import Iterator
from typing import NamedTuple
from uuid import UUID

from document.audio import SETUP, SpeechUnavailable, clock, pieces
from search import rag
from search.reranker import THREADS

logger = logging.getLogger("uvicorn.error")

DEFAULT_MODEL = "Systran/faster-whisper-small"
MODEL = os.getenv("SPEECH_MODEL", DEFAULT_MODEL)
REVISION = "536b0662742c02347bc0e980a01041f333bce120" if MODEL == DEFAULT_MODEL else None
PASSAGE = 300  # characters, about 20 seconds; a result opens at its start
LONG_PAUSE = 2.5  # seconds; often a new subject
ENOUGH = 120  # characters before a pause may end a passage


class Line(NamedTuple):
    start: float  # seconds
    end: float
    text: str


class SpeechModel:
    def __init__(self):
        self._lock = threading.Lock()  # one recording at a time, to save memory

    def find(self) -> str:
        """Where the model is stored. Raises SpeechUnavailable when it is not ready."""
        try:
            import av  # noqa: F401
            import faster_whisper  # noqa: F401
            from huggingface_hub import snapshot_download
            from huggingface_hub.errors import LocalEntryNotFoundError
        except ImportError as error:
            raise SpeechUnavailable(SETUP) from error
        try:
            path = snapshot_download(MODEL, revision=REVISION, local_files_only=True)
        except LocalEntryNotFoundError as error:
            raise SpeechUnavailable(SETUP) from error
        return path

    def hear(self, path: str) -> Iterator[list[Line]]:
        """What is said in a recording, one list of sentences for every few minutes.
        The model is loaded for this only, because it needs much memory."""
        folder = self.find()
        from faster_whisper import WhisperModel

        with self._lock:
            model = WhisperModel(folder, device="cpu", compute_type="int8", cpu_threads=THREADS)
            language = None  # of the first piece in which someone speaks
            for start, sound in pieces(path):
                # silence and music are left out, because the model invents words for them
                said, about = model.transcribe(sound, language=language, vad_filter=True,
                                               condition_on_previous_text=False)
                lines = [Line(start + s.start, start + s.end, s.text.strip()) for s in said if s.text.strip()]
                if lines:
                    language = about.language
                yield lines


speech_model = SpeechModel()  # shared by every request in this process


def passages(lines: list[Line]) -> list[tuple[float, str]]:
    """Sentences that belong together, as (start, text), for searching."""
    found = []
    previous = None
    for line in lines:
        text = found[-1][1] if found else ""
        pause = line.start - previous.end if previous else 0
        if not found or len(text) + len(line.text) >= PASSAGE or (pause >= LONG_PAUSE and len(text) >= ENOUGH):
            found.append((line.start, line.text))
        else:
            found[-1] = (found[-1][0], f"{text} {line.text}")
        previous = line
    return found


def _exists(file_id: UUID) -> bool:
    with rag.db_session() as cur:
        return cur.execute("SELECT 1 FROM files WHERE id = %s;", (file_id,)).fetchone() is not None


def index_recording(file_id: UUID, filename: str, path: str) -> None:
    started = time.perf_counter()
    lines = []
    for said in speech_model.hear(path):
        lines += said
        if not _exists(file_id):  # deleted for good in the meantime
            return
    logger.info("%s: %d sentences heard in %.1fs", filename, len(lines), time.perf_counter() - started)
    if not lines:
        rag.set_status(file_id, "ready")  # music, for example; it can still be played
        return
    with rag.db_session() as cur:
        cur.execute("DELETE FROM transcript_lines WHERE file_id = %s;", (file_id,))
        cur.executemany(
            "INSERT INTO transcript_lines (file_id, position, start_seconds, end_seconds, text) "
            "VALUES (%s, %s, %s, %s, %s);",
            [(file_id, position, *line) for position, line in enumerate(lines)])
    found = passages(lines)
    rag.index_file(file_id, filename, [text for _, text in found], times=[start for start, _ in found])


def index_recording_in_background(file_id: UUID, filename: str, path: str) -> None:
    try:
        index_recording(file_id, filename, path)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")


def transcript(cur, file_id: UUID) -> list[dict]:
    return cur.execute(
        "SELECT start_seconds, end_seconds, text FROM transcript_lines WHERE file_id = %s ORDER BY position;",
        (file_id,)).fetchall()


def words_by_minute(cur, file_id: UUID) -> dict[int, str]:
    """What was said in each minute, with the times. Minute 1 is the first."""
    minutes = {}
    for line in transcript(cur, file_id):
        minutes.setdefault(int(line["start_seconds"]) // 60 + 1, []).append(
            f"[{clock(line['start_seconds'])}] {line['text']}")
    return {minute: "\n".join(lines) for minute, lines in minutes.items()}


if __name__ == "__main__":
    from huggingface_hub import snapshot_download

    print("Saved", snapshot_download(MODEL, revision=REVISION))
    speech_model.find()
    print("Audio search is ready.")
