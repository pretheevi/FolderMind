"""Makes pictures searchable in two ways: by how they look, and by the words in them.

The look is one embedding that can be compared with the embedding of a question,
because the picture model was trained to match nomic-embed-text v1.5. The words
become ordinary chunks. Pictures inside a PDF, Word or Excel file and scanned pages
work the same, and know their place in it. Both models run on the CPU. The server never downloads
them; run `python -m search.pictures` once to do that.
"""
import logging
import threading
import time
from itertools import islice
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.errors import ForeignKeyViolation

from document.office_pictures import office_pictures
from document.pdf_pictures import look_at_pages
from document.picture import SETUP, PictureSearchUnavailable, open_picture, word_reader
from document.sheet_formatter import row_section
from search import rag
from search.reranker import THREADS
from search.speech import words_by_minute

logger = logging.getLogger("uvicorn.error")

MODEL = "nomic-ai/nomic-embed-vision-v1.5"
# as accurate as the full model on ten test pictures, and a quarter of its size
MODEL_FILE = "onnx/model_int8.onnx"
REVISION = "e3a725bce72db07ca4adb1d83da08903f3ee02f8"
SIDE = 224  # pixels; the model sees every picture as a small square
MEAN = (0.48145466, 0.4578275, 0.40821073)
SPREAD = (0.26862954, 0.26130258, 0.27577711)


class LookModel:
    def __init__(self):
        self._lock = threading.Lock()  # one picture at a time, to save memory
        self._session = None

    def load(self) -> None:
        if self._session is not None:
            return
        try:
            import onnxruntime
            from huggingface_hub import hf_hub_download
            from huggingface_hub.errors import LocalEntryNotFoundError
        except ImportError as error:
            raise PictureSearchUnavailable(SETUP) from error
        try:
            path = hf_hub_download(MODEL, MODEL_FILE, revision=REVISION, local_files_only=True)
        except LocalEntryNotFoundError as error:
            raise PictureSearchUnavailable(SETUP) from error
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        self._session = onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])

    def embed(self, picture) -> list[float]:
        import numpy

        pixels = numpy.asarray(picture.resize((SIDE, SIDE), 3), numpy.float32) / 255  # 3: bicubic
        pixels = ((pixels - MEAN) / SPREAD).transpose(2, 0, 1)[None].astype(numpy.float32)
        with self._lock:
            self.load()
            layers = self._session.run(None, {self._session.get_inputs()[0].name: pixels})[0]
        look = layers[0, 0]
        return (look / numpy.linalg.norm(look)).tolist()


look_model = LookModel()  # shared by every request in this process


def check_ready() -> None:
    """Raises PictureSearchUnavailable, so an upload can be refused with a reason."""
    look_model.load()
    word_reader.load()


NOWHERE = dict.fromkeys((
    "page_number", "section_number", "heading", "sheet_name", "row_number", "start_seconds"))


def save(cur, file_id: UUID, picture, look: list[float] | None, words: str = "",
         place: dict | None = None, disk_path: str | None = None, picture_id: UUID | None = None) -> UUID:
    """`place` is where it stands in its document, as columns of the table."""
    return cur.execute(
        """
        INSERT INTO pictures (id, file_id, page_number, section_number, heading, sheet_name, row_number,
                              start_seconds, disk_path, embedding, width, height, words)
        VALUES (%(id)s, %(file_id)s, %(page_number)s, %(section_number)s, %(heading)s, %(sheet_name)s,
                %(row_number)s, %(start_seconds)s, %(disk_path)s, %(look)s, %(width)s, %(height)s, %(words)s) RETURNING id;
        """,
        {**NOWHERE, **(place or {}), "id": picture_id or uuid4(), "file_id": file_id,
         "disk_path": disk_path, "look": look, "width": picture.width, "height": picture.height,
         "words": words},
    ).fetchone()["id"]


def index_picture(file_id: UUID, filename: str, path: str) -> None:
    started = time.perf_counter()
    picture = open_picture(path)
    look = look_model.embed(picture)
    with rag.db_session() as cur:  # saved first, because reading the words takes longer
        picture_id = save(cur, file_id, picture, look)
    words = word_reader.read(picture)
    logger.info("%s: picture read in %.1fs, %d characters of text",
                filename, time.perf_counter() - started, len(words))
    if words:
        with rag.db_session() as cur:
            cur.execute("UPDATE pictures SET words = %s WHERE id = %s;", (words, picture_id))
        rag.index_file(file_id, filename, [words], pictures=[picture_id])
    else:
        rag.set_status(file_id, "ready")


def index_picture_in_background(file_id: UUID, filename: str, path: str) -> None:
    try:
        index_picture(file_id, filename, path)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")


FEW_LETTERS = 20  # a page with less text than this is read as a scan
LITTLE_TEXT = 60  # a page-sized picture with less text than this is a photo, not a document
MAX_PICTURES = 300  # in one document; scanned pages do not count


def save_cut_out(file_id: UUID, picture, words: str, place: dict, largest: int | None = None) -> UUID:
    """A picture from a document, on disk and in the database. The one on disk is made
    smaller when a side has more than `largest` pixels."""
    picture_id = uuid4()
    path = Path("storage", f"{picture_id}.webp")
    look = look_model.embed(picture)
    copy = picture
    if largest and max(picture.size) > largest:
        copy = picture.copy()
        copy.thumbnail((largest, largest))
    copy.save(path, quality=85)
    try:
        with rag.db_session() as cur:
            return save(cur, file_id, picture, look, words, place, path.as_posix(), picture_id)
    except Exception:  # such as when the document was deleted in the meantime
        path.unlink(missing_ok=True)
        raise


def read_page(file_id: UUID, page, known: set[str]) -> list[tuple[str, UUID, int]]:
    """Save the pictures of one PDF page. Returns the words in each, its id and the
    page. `known` holds the pictures seen so far, so a logo on every page is saved once."""
    if page.blank:
        return []
    found = []
    words = ""
    place = {"page_number": page.number}
    is_scan = page.text_length < FEW_LETTERS
    if is_scan:
        words = word_reader.read(page.picture)
    if page.covered and page.text_length + len(words) < LITTLE_TEXT:
        found.append((words, save_cut_out(file_id, page.picture, words, place), page.number))
    elif words:
        with rag.db_session() as cur:
            found.append((words, save(cur, file_id, page.picture, None, words, place), page.number))
    for box, name in page.boxes:
        if name in known or len(known) >= MAX_PICTURES:
            continue
        known.add(name)
        picture = page.picture.crop(box)
        inside = "" if is_scan else word_reader.read(picture)  # a scan is already read whole
        found.append((inside, save_cut_out(file_id, picture, inside, place), page.number))
    return found


def read_office_picture(file_id: UUID, found) -> list[tuple[str, UUID, None]]:
    """Save one picture of a Word or Excel file. Its words get the heading or row above
    them, which tells search where they are."""
    words = word_reader.read(found.picture)
    picture_id = save_cut_out(file_id, found.picture, words, found.place)
    return [(f"{found.title}\n{words}".strip() if words else "", picture_id, None)]


def index_document(file_id: UUID, filename: str, sections: list[str], units, read,
                   sheets: list[dict] | None = None, pages: list[int] | None = None,
                   times: list[float] | None = None) -> None:
    """The text first, so it can be found soon, then the pictures. A problem with those
    never costs the text. `units` are the pages, pictures or frames to look at, and `read`
    saves one and returns (words, picture id, page or time) for each picture in it."""
    if sections:
        rag.index_file(file_id, filename, sections, sheets, pages, status="indexing", times=times)
    started = time.perf_counter()
    found, problems = [], 0
    try:
        check_ready()
        for unit in units:
            try:
                found += read(unit)
            except ForeignKeyViolation:
                logger.info("%s: deleted while its pictures were being read", filename)
                return
            except Exception:
                problems += 1
                logger.exception("%s: page, picture or frame %d could not be read", filename, unit.number)
    except ValueError as error:
        problems += 1
        logger.warning("%s: pictures not read: %s", filename, error)
    logger.info("%s: %d pictures and scanned pages in %.1fs, %d problems",
                filename, len(found), time.perf_counter() - started, problems)

    with_words = [entry for entry in found if entry[0]]
    if with_words:
        rag.index_file(
            file_id, filename, sections + [words for words, _, _ in with_words], sheets,
            None if pages is None else pages + [page for _, _, page in with_words],
            pictures=[None] * len(sections) + [picture for _, picture, _ in with_words],
            times=None if times is None else times + [start for _, _, start in with_words],
        )
    else:
        if sheets is not None and not sections:  # not saved yet, but the app lists them
            with rag.db_session() as cur:
                rag.save_sheets(cur, file_id, sheets)
        rag.set_status(file_id, "ready" if sections or found else "failed")


def index_pdf(file_id: UUID, filename: str, path: str, sections: list[str], pages: list[int]) -> None:
    known = set()
    index_document(file_id, filename, sections, look_at_pages(path),
                   lambda page: read_page(file_id, page, known), pages=pages)


def index_pdf_in_background(file_id: UUID, filename: str, path: str, sections: list[str],
                            pages: list[int]) -> None:
    try:
        index_pdf(file_id, filename, path, sections, pages)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")


def index_office(file_id: UUID, filename: str, path: str, sections: list[str],
                 sheets: list[dict] | None = None) -> None:
    """A Word or Excel file. `sheets` holds its rows in the order of `sections`."""
    titles = {
        (sheet["name"], number): "\n".join(row_section(sheet["name"], number, data).split("\n")[:2])
        for sheet in sheets or [] for number, data in sheet["rows"]
    }
    index_document(file_id, filename, sections, islice(office_pictures(path, titles), MAX_PICTURES),
                   lambda found: read_office_picture(file_id, found), sheets)


def index_office_in_background(file_id: UUID, filename: str, path: str, sections: list[str],
                               sheets: list[dict] | None = None) -> None:
    try:
        index_office(file_id, filename, path, sections, sheets)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")


def words_by_place(cur, file_id: UUID) -> dict:
    """What was read from the pictures and scanned pages of a document: by page in a
    PDF, by section in a Word file and by (sheet, row) in an Excel file. For a
    recording, what is said in each minute."""
    places = {}
    for row in cur.execute(
            """SELECT page_number, section_number, sheet_name, row_number, words FROM pictures
               WHERE file_id = %s AND words <> ''
                 AND num_nonnulls(page_number, section_number, row_number) > 0
               ORDER BY page_number, section_number, sheet_name, row_number, disk_path IS NOT NULL, id;""",
            (file_id,)).fetchall():
        place = (row["sheet_name"], row["row_number"]) if row["sheet_name"] is not None else (
            row["section_number"] if row["page_number"] is None else row["page_number"])
        places.setdefault(place, []).append(row["words"])
    return {place: "\n\n".join(words) for place, words in places.items()} or words_by_minute(cur, file_id)


if __name__ == "__main__":
    from huggingface_hub import hf_hub_download

    print("Saved", hf_hub_download(MODEL, MODEL_FILE, revision=REVISION))
    word_reader.load(download=True)
    check_ready()
    print("Picture search is ready.")
