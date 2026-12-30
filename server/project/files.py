"""Changes the real files of project folders, when the user asks for it in the app.

The disk and the database change together, so a moved file keeps its chunks. A file that
leaves a project, also for the Bin, goes to storage/ like an uploaded one."""
import os
import re
import shutil
import stat
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.rows import DictRow

from db.bin import BIN_ID, Bin
from project.disk import PROJECTS_DIR, SKIP_DIRS, is_listed
from project.sync import Folders

# not possible in a file name on Windows, or a way out of the folder
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]|[. ]$|^$')


class Refused(Exception):
    """Why a change is not possible. Nothing was changed."""


class Changes:
    """What one request did on disk, to take it back when the rest of it fails."""

    def __init__(self):
        self._steps = []

    def __bool__(self) -> bool:
        return bool(self._steps)

    def move(self, source: str, target: str) -> None:
        self._write(shutil.move, source, target)
        self._steps.append(lambda: shutil.move(target, source))

    def copy(self, source: str, target: str) -> None:
        self._write(shutil.copy2, source, target)
        self._steps.append(lambda: Path(target).unlink())

    @staticmethod
    def _write(action, source: str, target: str) -> None:
        name = Path(target).name
        if not Path(source).is_file():
            raise Refused("The file is not on disk any more.")
        if os.path.lexists(target):
            raise Refused(f"There is already a file named {name!r} in that folder.")
        try:
            action(source, target)
        except OSError as error:
            if Path(source).exists():  # half done, to another drive
                Path(target).unlink(missing_ok=True)
            raise Refused(f"Not possible: {error.strerror or error}. Is the file open in another program?") from error

    def take_back(self) -> None:
        while self._steps:
            self._steps.pop()()


def storage_path(file_id: UUID, filename: str) -> str:
    return f"storage/{file_id}{os.path.splitext(filename)[1]}"


def _place(cur, folder_id: UUID | None) -> DictRow | None:
    """The project that a folder is in, and the folder's path in it. None for other folders."""
    return cur.execute(
        """
        WITH RECURSIVE up AS (
            SELECT id, name, parent_id, project_id, 0 AS depth FROM folders
            WHERE id = %s AND project_id IS NOT NULL
            UNION ALL
            SELECT p.id, p.name, p.parent_id, p.project_id, up.depth + 1
            FROM folders p JOIN up ON p.id = up.parent_id WHERE up.id <> up.project_id
        )
        SELECT p.folder_id AS id, p.root,
               ARRAY(SELECT name FROM up WHERE id <> project_id ORDER BY depth DESC) AS folders
        FROM projects p WHERE p.folder_id = (SELECT project_id FROM up LIMIT 1);
        """, (folder_id,)).fetchone()


def _directory(project: DictRow) -> str:
    if not Path(project["root"]).is_dir():
        raise Refused("The project's folder is not there any more.")
    return "/".join([Path(project["root"]).as_posix(), *project["folders"]])


def _check_name(project: DictRow, name: str) -> None:
    if BAD_NAME.search(name):
        raise Refused(f"{name!r} cannot be a file name on disk. Rename it first.")
    if not is_listed(Path(project["root"]), "/".join([*project["folders"], name])):
        raise Refused(f"This project leaves out {name!r}, because of .gitignore or because such "
                      "files hold secrets. It would not be shown or found.")


def _free_name(directory: str, name: str) -> str:
    stem, extension = os.path.splitext(name)
    free, number = name, 2
    while os.path.lexists(f"{directory}/{free}"):
        free, number = f"{stem} ({number}){extension}", number + 1
    return free


def _tidy(cur, *project_ids: UUID | None) -> None:
    """After a change: drop folders that became empty, and let every window show it."""
    for project_id in {*project_ids} - {None}:
        Folders(cur, project_id).remove_empty()
        cur.execute("UPDATE projects SET revision = revision + 1 WHERE folder_id = %s;", (project_id,))


def _enter(cur, file: DictRow, project_id: UUID, folder_id: UUID, path: str) -> DictRow:
    """Save a file's new place in a project. One that was never read as a project file,
    or has a new name, is read by sync.py; text it had before is not embedded again."""
    details, name = os.stat(path), Path(path).name
    return cur.execute(
        """UPDATE files SET folder_id = %(folder)s, project_id = %(project)s, disk_path = %(path)s,
                  display_name = %(name)s, size_bytes = %(size)s, mtime_ns = %(mtime)s,
                  content_hash = CASE WHEN %(known)s THEN content_hash END,
                  media_waiting = %(known)s AND media_waiting,
                  index_status = CASE WHEN %(known)s THEN index_status ELSE 'indexing' END
           WHERE id = %(id)s RETURNING *;""",
        {"folder": folder_id, "project": project_id, "path": path, "name": name, "size": details.st_size,
         "mtime": details.st_mtime_ns, "id": file["id"],
         "known": bool(file["content_hash"]) and name == file["display_name"]}).fetchone()


def _leave(cur, file: DictRow, folder_id: UUID | None, path: str) -> DictRow:
    """Save that a file is FolderMind's own now. One that was not read yet loses its hash,
    so that it is read when it comes back."""
    unread = file["index_status"] == "indexing" or file["media_waiting"]
    return cur.execute(
        """UPDATE files SET folder_id = %(folder)s, project_id = NULL, disk_path = %(path)s,
                  content_hash = CASE WHEN NOT %(unread)s THEN content_hash END, media_waiting = false,
                  index_status = CASE WHEN index_status = 'indexing' THEN 'failed' ELSE index_status END
           WHERE id = %(id)s RETURNING *;""",
        {"folder": folder_id, "path": path, "unread": unread, "id": file["id"]}).fetchone()


def move(cur, changes: Changes, file: DictRow, folder_id: UUID | None) -> DictRow:
    """Move a file into, out of, between or inside projects."""
    if file["folder_id"] == folder_id:
        return file
    project, old = _place(cur, folder_id), file["project_id"]
    if not (project and old) and (file["index_status"] == "indexing" or file["media_waiting"]):
        raise Refused("This file is still being read. Try again when that is done.")
    if project:
        _check_name(project, file["display_name"])
        path = f"{_directory(project)}/{file['display_name']}"
        changes.move(file["disk_path"], path)
        row = _enter(cur, file, project["id"], folder_id, path)
    else:
        path = storage_path(file["id"], file["display_name"])
        changes.move(file["disk_path"], path)
        row = _leave(cur, file, folder_id, path)
    _tidy(cur, old, project and project["id"])
    return row


def copy(cur, changes: Changes, file: DictRow, folder_id: UUID) -> DictRow:
    """Copy any file into a project, where sync.py then reads it as a new one."""
    project = _place(cur, folder_id)
    directory, name = _directory(project), file["display_name"]
    _check_name(project, name)
    if os.path.lexists(f"{directory}/{name}"):
        name = _free_name(directory, f"Copy of {name}")
        _check_name(project, name)
    path = f"{directory}/{name}"
    changes.copy(file["disk_path"], path)
    row = cur.execute(
        """INSERT INTO files (display_name, folder_id, project_id, disk_path, size_bytes)
           VALUES (%s, %s, %s, %s, %s) RETURNING *;""",
        (name, folder_id, project["id"], path, os.path.getsize(path))).fetchone()
    _tidy(cur, project["id"])
    return row


def put_in_bin(cur, changes: Changes, file: DictRow) -> None:
    path = storage_path(file["id"], file["display_name"])
    changes.move(file["disk_path"], path)
    Bin(cur).put_file(file, file["project_id"])
    _leave(cur, file, BIN_ID, path)
    _tidy(cur, file["project_id"])


def restore(cur, changes: Changes, item: DictRow) -> dict:
    """Put a file from the Bin back into its project, in its old folder if that is still known."""
    project_id = item["old_project_id"]
    project = _place(cur, item["old_parent_id"]) or {
        **_place(cur, project_id),
        "folders": item["old_path"][item["old_path"].index("Projects") + 2:]}  # after the project
    directory = _directory(project)
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as error:
        raise Refused(f"Its old folder cannot be made again: {error.strerror or error}.") from error
    file = cur.execute("SELECT * FROM files WHERE id = %s;", (item["id"],)).fetchone()
    path = f"{directory}/{_free_name(directory, file['display_name'])}"
    changes.move(file["disk_path"], path)
    folder_id = Folders(cur, project_id).at("/".join(project["folders"]))
    row = _enter(cur, file, project_id, folder_id, path)
    Bin(cur).forget(item["id"])
    _tidy(cur, project_id)
    return {"id": row["id"], "type": "file", "name": row["display_name"], "folder_id": folder_id}


def _not_copied(folder: str, names: list[str]) -> set[str]:
    """What npm, pip and Python make again. A junction may lead anywhere, also to itself."""
    return {name for name in names
            if name in SKIP_DIRS - {".git"} or os.path.isjunction(os.path.join(folder, name))}


def bring_in(source: Path) -> Path:
    """Copy a folder, with its Git history, into projects/. One that is in there stays."""
    if PROJECTS_DIR in source.parents:
        return source
    if source == PROJECTS_DIR or source in PROJECTS_DIR.parents:
        raise Refused("FolderMind's own projects folder is in there. Choose one project.")
    target = PROJECTS_DIR / source.name
    if os.path.lexists(target):
        raise Refused(f"There is already a folder {source.name!r} in {PROJECTS_DIR}. "
                      "Add that one by its path, or rename one of them.")
    part = PROJECTS_DIR / f".adding-{uuid4().hex[:8]}"  # half a project is never shown
    try:
        PROJECTS_DIR.mkdir(exist_ok=True)
        shutil.copytree(source, part, symlinks=True, ignore=_not_copied)
        part.rename(target)
    except OSError as error:  # copytree gives a list of all that failed
        remove_copy(part)
        failed = error.args[0] if isinstance(error, shutil.Error) else None
        reason = f"{len(failed)} files, such as {failed[0][0]}: {failed[0][2]}" if failed else error
        raise Refused(f"The project could not be copied: {reason}") from error
    return target


def remove_copy(folder: Path) -> None:
    """Remove a copy made by bring_in. Git makes some of its files read-only."""
    def writable(action, path, _):
        os.chmod(path, stat.S_IWRITE)
        action(path)
    if folder.exists():
        shutil.rmtree(folder, onexc=writable)
