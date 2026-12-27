"""Brings the database in line with a project folder on disk.

    list the folder ─> find new, changed, moved and deleted files ─> index only those

A file is read again only when its size or time changed, and indexed again only when
its contents changed. Indexing then embeds only the chunks whose text is new."""
import hashlib
import logging
import os
from pathlib import Path
from urllib.error import URLError
from uuid import UUID

from psycopg.types.json import Jsonb

from document.doc_loader import DocLoader
from document.sheet_formatter import format_workbook, row_section
from project.disk import is_searchable, list_files
from search import rag

logger = logging.getLogger("uvicorn.error")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        on_disk = {f"{root.as_posix()}/{name}": (name, details)
                   for name, details in list_files(root).items()}
    except ValueError as error:
        _set(project_id, "failed", str(error))
        return False

    pending, changes = _compare(project_id, on_disk)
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
    return changed


def _compare(project_id: UUID, on_disk: dict) -> tuple[list[dict], dict]:
    """Update the list of files. Returns the files to index, and how many were
    added, moved and removed."""
    with rag.db_session() as cur:
        known = {row["disk_path"]: row for row in cur.execute(
            """SELECT id, display_name, disk_path, size_bytes, mtime_ns, content_hash, index_status
               FROM files WHERE project_id = %s;""", (project_id,)).fetchall()}
        folders = _Folders(cur, project_id)
        pending = []
        gone = {path: row for path, row in known.items() if path not in on_disk}
        by_hash = {row["content_hash"]: path for path, row in gone.items() if row["content_hash"]}
        counts = {"added": 0, "moved": 0, "removed": 0}

        for path, (name, details) in on_disk.items():
            folder, _, last = name.rpartition("/")
            row = known.get(path)
            if row:
                same_stamp = (row["size_bytes"], row["mtime_ns"]) == (details.st_size, details.st_mtime_ns)
                if row["index_status"] == "indexing" or not same_stamp:
                    contents = None if row["index_status"] == "indexing" else _read(path)
                    if contents is not None and _hash(contents) == row["content_hash"]:
                        cur.execute("UPDATE files SET size_bytes = %s, mtime_ns = %s WHERE id = %s;",
                                    (details.st_size, details.st_mtime_ns, row["id"]))
                        continue
                    pending.append(row)
                continue

            # a file with the same contents as one that is gone was moved or renamed
            contents = _read(path) if by_hash else None
            old_path = by_hash.pop(_hash(contents), None) if contents is not None else None
            if old_path:
                row = gone.pop(old_path)
                renamed = row["display_name"] != last  # the name is in the text of each chunk
                row = cur.execute(
                    """UPDATE files SET folder_id = %s, display_name = %s, disk_path = %s, mtime_ns = %s,
                              content_hash = CASE WHEN %s THEN NULL ELSE content_hash END
                       WHERE id = %s RETURNING id, display_name, disk_path;""",
                    (folders.at(folder), last, path, details.st_mtime_ns, renamed, row["id"])).fetchone()
                counts["moved"] += 1
                if renamed:
                    pending.append(row)
                continue
            pending.append(cur.execute(
                """INSERT INTO files (display_name, folder_id, project_id, disk_path, size_bytes)
                   VALUES (%s, %s, %s, %s, %s) RETURNING id, display_name, disk_path;""",
                (last, folders.at(folder), project_id, path, details.st_size)).fetchone())
            counts["added"] += 1

        cur.execute("DELETE FROM files WHERE id = ANY(%s);", ([row["id"] for row in gone.values()],))
        counts["removed"] = len(gone)
        cur.execute("UPDATE files SET index_status = 'indexing' WHERE id = ANY(%s);",
                    ([row["id"] for row in pending],))
        if gone or counts["moved"]:
            folders.remove_empty()
        if any(counts.values()):  # the app shows the new list before the indexing is done
            cur.execute("UPDATE projects SET revision = revision + 1 WHERE folder_id = %s;", (project_id,))
    return pending, {name: count for name, count in counts.items() if count}


class _Folders:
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


def _read(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError:  # open in another program, or deleted a moment ago
        return None


def _index(file: dict) -> tuple[int, int]:
    """Index one file. Returns its number of chunks, and how many were embedded."""
    path, name = file["disk_path"], file["display_name"]
    try:
        details = os.stat(path)  # before reading, so a later edit is noticed
    except OSError:
        return 0, 0
    data = _read(path)
    if data is None:
        return 0, 0  # still pending, for the next round
    stamp = {"content_hash": _hash(data), "size_bytes": details.st_size, "mtime_ns": details.st_mtime_ns}
    status = "skipped"
    try:
        if is_searchable(name, data):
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
    except Exception:
        logger.exception("%s: indexing failed", name)
        status = "failed"
    rag.save_without_chunks(file["id"], status, stamp)
    return 0, 0
