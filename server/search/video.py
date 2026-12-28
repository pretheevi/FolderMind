"""Makes videos searchable by what is said, how they look and the words on screen.

Speech is handled as in a recording, and a frame every few seconds as a picture.
"""
import logging
from uuid import UUID

from document.video import frames, has_sound
from document.picture import word_reader
from search import rag
from search.pictures import index_document, save_cut_out
from search.speech import hear_and_save

logger = logging.getLogger("uvicorn.error")

SMALL_COPY = 640  # pixels; it is only shown in search results, which open the video


def _key(line: str) -> str:
    return "".join(letter for letter in line.lower() if letter.isalnum())


def read_frame(file_id: UUID, frame, shown: set[str]) -> list[tuple[str, UUID, float]]:
    """Save one frame. `shown` holds the lines seen so far, so that a slide which stays,
    or a menu that is always there, is found once: where it appears first."""
    new = []
    for line in word_reader.read(frame.picture).split("\n"):
        key = _key(line)
        if len(key) > 2 and key not in shown:
            shown.add(key)
            new.append(line)
    words = "\n".join(new)
    picture_id = save_cut_out(file_id, frame.picture, words, {"start_seconds": frame.seconds}, SMALL_COPY)
    return [(f"On screen:\n{words}" if words else "", picture_id, frame.seconds)]


def index_video(file_id: UUID, filename: str, path: str) -> None:
    said = []
    if has_sound(path):
        try:
            said = hear_and_save(file_id, filename, path)
        except Exception:  # the pictures can still be found
            logger.exception("%s: the speech could not be read", filename)
        if said is None:  # deleted in the meantime
            return
    shown = set()
    index_document(file_id, filename, [text for _, text in said], frames(path),
                   lambda frame: read_frame(file_id, frame, shown), times=[start for start, _ in said])


def index_video_in_background(file_id: UUID, filename: str, path: str) -> None:
    try:
        index_video(file_id, filename, path)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")
