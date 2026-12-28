"""Reads the pictures, recordings, videos and scanned pages of project folders.

This takes far longer than reading code, so it has its own thread, and code never waits
for it. What is still to be read is marked in the database (files.media_waiting), so it
goes on after a restart."""
import hashlib
import logging
import os
import threading
from pathlib import Path
from urllib.error import URLError
from uuid import UUID

from psycopg.errors import ForeignKeyViolation

from document.audio import check_recording, is_audio
from document.doc_loader import DocLoader
from document.picture import is_picture, open_picture
from document.sheet_formatter import format_workbook, row_section
from document.video import check_video, is_video
from search import rag
from search.pictures import check_ready, index_office, index_pdf, index_picture
from search.speech import index_recording, speech_model
from search.video import index_video

logger = logging.getLogger("uvicorn.error")

SMALLEST = 100  # pixels; a project has many icons, which are not worth finding
CHECK_EVERY = 30  # seconds, also without a notice
# Reading can take long, and Windows would not let the user rename or delete a file
# that is open here. So a copy is read, with this name.
COPY = "project-media"
PICTURE, DOCUMENT, AUDIO, VIDEO = range(4)  # the quick ones go first

_wake = threading.Event()
_stopped = threading.Event()
problem = ""  # why some files cannot be read, such as a missing model


def wake() -> None:
    _wake.set()


def start() -> None:
    _stopped.clear()
    for left in Path("temporary").glob(f"{COPY}*"):  # by a server that was stopped
        left.unlink(missing_ok=True)
    threading.Thread(target=_run, name="project media", daemon=True).start()


def stop() -> None:
    _stopped.set()
    _wake.set()


def _run() -> None:
    while not _stopped.is_set():
        _wake.clear()
        try:
            read_waiting()
        except Exception:
            logger.exception("Reading the media of projects failed; trying again")
        _wake.wait(CHECK_EVERY)


def file_hash(path: str, copy_to: Path | None = None) -> str | None:
    """Of the contents, read in parts because a video can be large. None when the file
    is gone, or in use by another program."""
    found = hashlib.sha256()
    try:
        with open(path, "rb") as file, open(copy_to or os.devnull, "wb") as copy:
            while part := file.read(1024 * 1024):
                found.update(part)
                copy.write(part)
    except OSError:
        return None
    return found.hexdigest()


def forget(file_id: UUID) -> None:
    """Remove what was seen and heard in an older version of a file."""
    with rag.db_session() as cur:
        cur.execute("""DELETE FROM document_chunks WHERE file_id = %s
                       AND (picture_id IS NOT NULL OR start_seconds IS NOT NULL);""", (file_id,))
        cur.execute("DELETE FROM transcript_lines WHERE file_id = %s;", (file_id,))
        old = cur.execute("DELETE FROM pictures WHERE file_id = %s RETURNING disk_path;", (file_id,)).fetchall()
    remove_from_disk([row["disk_path"] for row in old])


def remove_from_disk(paths: list[str | None]) -> None:
    """Pictures that FolderMind cut out of files. Call it once the database is saved."""
    for path in paths:
        if path:
            Path(path).unlink(missing_ok=True)


def _kind(name: str) -> int:
    return PICTURE if is_picture(name) else AUDIO if is_audio(name) else VIDEO if is_video(name) else DOCUMENT


def _next(seen: set) -> dict | None:
    with rag.db_session() as cur:
        rows = cur.execute(
            """SELECT id, project_id, display_name, disk_path, content_hash, size_bytes FROM files
               WHERE media_waiting AND content_hash IS NOT NULL AND project_id IS NOT NULL;""").fetchall()
    return min((row for row in rows if (row["id"], row["content_hash"]) not in seen),
               key=lambda row: (_kind(row["display_name"]), row["size_bytes"] or 0), default=None)


def _missing(kind: int) -> str:
    """Why files of this kind cannot be read now, or nothing."""
    try:
        if kind != AUDIO:
            check_ready()
        if kind in (AUDIO, VIDEO):
            speech_model.find()
    except ValueError as error:
        return str(error)
    return ""


def read_waiting() -> None:
    """Everything that waits, once. What cannot be read now stays marked."""
    global problem
    seen, missing = set(), {}
    while not _stopped.is_set() and (file := _next(seen)):
        seen.add((file["id"], file["content_hash"]))
        kind = _kind(file["display_name"])
        if kind not in missing:
            missing[kind] = _missing(kind)
            problem = next(filter(None, missing.values()), "")
        if missing[kind]:
            _save(file, "skipped", waiting=True)
            continue
        try:
            _read(file, kind)
        except URLError:  # Ollama is not running; the project says so when its text waits too
            problem = "The embedding model is not reachable. Is Ollama running?"
            return
    problem = next(filter(None, missing.values()), "")


def _save(file: dict, status: str | None, waiting: bool = False) -> None:
    """Unless the file has changed since, because then it must be read again. A document
    whose text can be found stays ready."""
    with rag.db_session() as cur:
        changed = cur.execute(
            """UPDATE files f SET media_waiting = %(waiting)s,
                      index_status = CASE WHEN %(status)s::text IN ('failed', 'skipped') AND EXISTS (
                          SELECT 1 FROM document_chunks c WHERE c.file_id = f.id) THEN 'ready'
                          ELSE COALESCE(%(status)s::text, index_status) END
               WHERE id = %(id)s AND content_hash = %(hash)s
                 AND (NOT %(waiting)s OR index_status = 'indexing') RETURNING id;""",
            {"waiting": waiting, "status": status, "id": file["id"], "hash": file["content_hash"]}).fetchone()
        if changed:  # so that the app shows it
            cur.execute("UPDATE projects SET revision = revision + 1 WHERE folder_id = %s;", (file["project_id"],))


def _read(file: dict, kind: int) -> None:
    name = file["display_name"]
    copy = Path("temporary", COPY + Path(name).suffix.lower())
    status = None  # as the indexing leaves it
    try:
        if file_hash(file["disk_path"], copy) != file["content_hash"]:
            return  # changed or gone; the watcher will notice
        if kind in (AUDIO, VIDEO):
            rag.embed_texts(["ready"], "search_document: ")  # or an hour of work could be lost
        forget(file["id"])
        status = _index(file["id"], name, str(copy), kind)
    except URLError:
        raise
    except ForeignKeyViolation:
        logger.info("%s: deleted while it was being read", name)
    except ValueError as error:
        logger.warning("%s: not read: %s", name, error)
        status = "failed"
    except Exception:
        logger.exception("%s: indexing failed", name)
        status = "failed"
    finally:
        copy.unlink(missing_ok=True)
    _save(file, status)


def _index(file_id: UUID, name: str, path: str, kind: int) -> str | None:
    if kind == PICTURE:
        if min(open_picture(path).size) < SMALLEST:
            return "skipped"
        index_picture(file_id, name, path)
    elif kind == AUDIO:
        check_recording(path)
        index_recording(file_id, name, path)
    elif kind == VIDEO:
        check_video(path)
        index_video(file_id, name, path)
    else:
        if name.lower().endswith(".pdf"):
            sections, pages = DocLoader(path).load_pages()
            index_pdf(file_id, name, path, sections, pages)
        elif name.lower().endswith(".xlsx"):
            sheets = format_workbook(path)
            sections = [row_section(sheet["name"], number, row) for sheet in sheets for number, row in sheet["rows"]]
            index_office(file_id, name, path, sections, sheets)
        else:
            sections = DocLoader(path).load_sections()
            index_office(file_id, name, path, sections)
        with rag.db_session() as cur:
            found = cur.execute("SELECT 1 FROM pictures WHERE file_id = %s LIMIT 1;", (file_id,)).fetchone()
        if not sections and not found:
            return "skipped"  # empty
    return None
