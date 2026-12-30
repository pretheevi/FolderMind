"""Brings the database in line with a project folder on disk.

    list the folder ─> find new, changed, moved and deleted files ─> index only those

A file is read again only when its size or time changed, and indexed again only when
its contents changed. Indexing then embeds only the chunks whose text is new."""
import logging
import os
from pathlib import Path
from urllib.error import URLError
from uuid import UUID

from psycopg.types.json import Jsonb

from document.doc_loader import DocLoader
from document.office_pictures import has_pictures
from document.sheet_formatter import format_workbook, row_section
from project import media
from project.disk import (
    BINARY_DOCUMENTS, CHANGING, MAX_DOCUMENT_BYTES, MAX_READ_BYTES, MEDIA_BYTES, is_searchable, list_files)
from search import rag

logger = logging.getLogger("uvicorn.error")


def _hash(path: str, size: int) -> str | None:
    return media.file_hash(path) if size <= MAX_READ_BYTES else None


def _set(project_id: UUID, status: str, error: str | None = None) -> None:
    with rag.db_session() as cur:
        cur.execute("UPDATE projects SET status = %s, error = %s WHERE folder_id = %s;",
                    (status, error, project_id))


def sync(project_id: UUID) -> bool:
    """Whether anything had changed. Problems are saved on the project."""
    with rag.db_session() as cur:
        project = cur.execute("SELECT root FROM projects WHERE folder_id = %s;",
                              (project_id,)).fetchone()
    if not project:
        return False
    root = Path(project["root"])
    if not root.is_dir():  # perhaps a drive that is not connected, so keep what is known
        _set(project_id, "missing", "The folder is not there any more.")
        return False
    try:
        with CHANGING:
            on_disk = {f"{root.as_posix()}/{name}": (name, details)
                       for name, details in list_files(root).items()}
            pending, changes = _compare(project_id, on_disk)
    except ValueError as error:
        _set(project_id, "failed", str(error))
        return False

    if pending:
        _set(project_id, "indexing")
    chunks = embedded = done = 0
    problem = None
    for file in pending:
        try:
            counts = _index(file)
        except URLError:
            problem = "The embedding model is not reachable. Is Ollama running?"
            break  # these files stay pending, and the next round tries again
        chunks, embedded, done = chunks + counts[0], embedded + counts[1], done + 1

    changed = bool(changes or done)
    with rag.db_session() as cur:
        cur.execute(
            """UPDATE projects SET status = %s, error = %s, revision = revision + %s,
                      last_update = CASE WHEN %s THEN %s ELSE last_update END
               WHERE folder_id = %s;""",
            ("waiting" if problem else "ready", problem, int(changed), changed,
             Jsonb({"files": done, "chunks": chunks, "embedded": embedded, **changes}), project_id))
    if changed:
        logger.info("%s: %d files read, %d of %d chunks embedded | %s",
                    root.name, done, embedded, chunks, changes)
        media.wake()
    return changed


def _compare(project_id: UUID, on_disk: dict) -> tuple[list[dict], dict]:
    """Update the list of files. Returns the files to index, and how many were
    added, moved and removed."""
    with rag.db_session() as cur:
        known = {row["disk_path"]: row for row in cur.execute(
            """SELECT id, display_name, disk_path, size_bytes, mtime_ns, content_hash, index_status, media_waiting
               FROM files WHERE project_id = %s;""", (project_id,)).fetchall()}
        folders = Folders(cur, project_id)
        pending = []
        gone = {path: row for path, row in known.items() if path not in on_disk}
        by_hash = {row["content_hash"]: path for path, row in gone.items() if row["content_hash"]}
        sizes = {row["size_bytes"] for row in gone.values()}  # only a file of such a size can be one of them
        counts = {"added": 0, "moved": 0, "removed": 0}

        for path, (name, details) in on_disk.items():
            folder, _, last = name.rpartition("/")
            row = known.get(path)
            if row:
                same_stamp = (row["size_bytes"], row["mtime_ns"]) == (details.st_size, details.st_mtime_ns)
                # one that waits for media.py is known already
                unread = row["index_status"] == "indexing" and not (row["media_waiting"] and row["content_hash"])
                if unread or not same_stamp:
                    found = None if unread else _hash(path, details.st_size)
                    if found and found == row["content_hash"]:
                        cur.execute("UPDATE files SET size_bytes = %s, mtime_ns = %s WHERE id = %s;",
                                    (details.st_size, details.st_mtime_ns, row["id"]))
                        continue
                    pending.append(row)
                continue

            # a file with the same contents as one that is gone was moved or renamed
            found = _hash(path, details.st_size) if by_hash and details.st_size in sizes else None
            old_path = by_hash.pop(found, None) if found else None
            if old_path:
                old = gone.pop(old_path)
                renamed = old["display_name"] != last  # the name is in the text of each chunk
                row = cur.execute(
                    """UPDATE files SET folder_id = %s, display_name = %s, disk_path = %s, mtime_ns = %s,
                              content_hash = CASE WHEN %s THEN NULL ELSE content_hash END
                       WHERE id = %s RETURNING id, display_name, disk_path;""",
                    (folders.at(folder), last, path, details.st_mtime_ns, renamed, old["id"])).fetchone()
                counts["moved"] += 1
                if renamed:
                    same_type = Path(last).suffix.lower() == Path(old["display_name"]).suffix.lower()
                    if same_type and old["index_status"] != "indexing" and not old["media_waiting"]:
                        row["was"] = old
                    pending.append(row)
                continue
            pending.append(cur.execute(
                """INSERT INTO files (display_name, folder_id, project_id, disk_path, size_bytes)
                   VALUES (%s, %s, %s, %s, %s) RETURNING id, display_name, disk_path;""",
                (last, folders.at(folder), project_id, path, details.st_size)).fetchone())
            counts["added"] += 1

        gone_ids = [row["id"] for row in gone.values()]
        cut_outs = cur.execute("SELECT disk_path FROM pictures WHERE file_id = ANY(%s);", (gone_ids,)).fetchall()
        cur.execute("DELETE FROM files WHERE id = ANY(%s);", (gone_ids,))
        counts["removed"] = len(gone)
        cur.execute("UPDATE files SET index_status = 'indexing', media_waiting = false WHERE id = ANY(%s);",
                    ([row["id"] for row in pending],))
        if gone or counts["moved"]:
            folders.remove_empty()
        if any(counts.values()):  # the app shows the new list before the indexing is done
            cur.execute("UPDATE projects SET revision = revision + 1 WHERE folder_id = %s;", (project_id,))
    media.remove_from_disk([row["disk_path"] for row in cut_outs])
    return pending, {name: count for name, count in counts.items() if count}


class Folders:
    """The folders of one project, by their path inside it."""

    def __init__(self, cur, project_id: UUID):
        self.cur, self.project_id = cur, project_id
        rows = {row["id"]: row for row in cur.execute(
            "SELECT id, name, parent_id FROM folders WHERE project_id = %s;", (project_id,)).fetchall()}
        self.ids = {"": project_id}
        for folder_id, row in rows.items():
            names = []
            while row and row["id"] != project_id:
                names.insert(0, row["name"])
                row = rows.get(row["parent_id"])
            if names:
                self.ids["/".join(names)] = folder_id

    def at(self, path: str) -> UUID:
        if path not in self.ids:
            parent, _, name = path.rpartition("/")
            self.ids[path] = self.cur.execute(
                "INSERT INTO folders (name, parent_id, project_id) VALUES (%s, %s, %s) RETURNING id;",
                (name, self.at(parent), self.project_id)).fetchone()["id"]
        return self.ids[path]

    def remove_empty(self) -> None:
        while self.cur.execute(
            """DELETE FROM folders d WHERE project_id = %s AND id <> project_id
               AND NOT EXISTS (SELECT 1 FROM files f WHERE f.folder_id = d.id)
               AND NOT EXISTS (SELECT 1 FROM folders c WHERE c.parent_id = d.id) RETURNING id;""",
            (self.project_id,)).fetchall():
            pass  # each round may leave a parent empty


def _index(file: dict) -> tuple[int, int]:
    """Index one file. Returns its number of chunks, and how many were embedded."""
    path, name = file["disk_path"], file["display_name"]
    if "was" in file:  # only renamed
        count = rag.rename_chunks(file["id"], file["was"]["display_name"], name)
        with rag.db_session() as cur:
            cur.execute("UPDATE files SET index_status = %s, content_hash = %s WHERE id = %s;",
                        (file["was"]["index_status"], file["was"]["content_hash"], file["id"]))
        return count, count
    try:
        details = os.stat(path)  # before reading, so a later edit is noticed
    except OSError:
        return 0, 0
    size, kind = details.st_size, Path(name).suffix.lower()
    found = _hash(path, size)
    if found is None and size <= MAX_READ_BYTES:  # open in another program, or deleted a moment ago
        return 0, 0  # still pending, for the next round
    stamp = {"content_hash": found, "size_bytes": size, "mtime_ns": details.st_mtime_ns}
    if kind in MEDIA_BYTES:
        readable = 0 < size <= MEDIA_BYTES[kind]
        _leave_for_media(file["id"], readable)
        rag.save_without_chunks(file["id"], "indexing" if readable else "skipped", stamp)
        return 0, 0
    status = "skipped"
    try:
        if size <= MAX_DOCUMENT_BYTES and is_searchable(name, Path(path).read_bytes()):
            if kind in BINARY_DOCUMENTS:
                shows = kind == ".pdf" or has_pictures(path)
                _leave_for_media(file["id"], shows)
                if shows:
                    status = "indexing"  # when it has no text, as a scan
            sheets = pages = None
            if name.lower().endswith(".pdf"):
                sections, pages = DocLoader(path).load_pages()
            elif name.lower().endswith(".xlsx"):
                sheets = format_workbook(path)
                sections = [row_section(sheet["name"], number, row)
                            for sheet in sheets for number, row in sheet["rows"]]
            else:
                sections = DocLoader(path).load_sections()
            if sections:
                return rag.index_file(file["id"], name, sections, sheets, pages, stamp)
    except URLError:
        raise
    except OSError:
        return 0, 0
    except Exception:
        logger.exception("%s: indexing failed", name)
        status = "failed"
        _leave_for_media(file["id"], False)
    rag.save_without_chunks(file["id"], status, stamp)
    return 0, 0


def _leave_for_media(file_id: UUID, wanted: bool) -> None:
    """Mark a file for media.py, which waits until its new hash is saved. Otherwise
    forget what was seen in an older version."""
    if not wanted:
        media.forget(file_id)
    with rag.db_session() as cur:
        cur.execute("UPDATE files SET media_waiting = %s WHERE id = %s;", (wanted, file_id))
