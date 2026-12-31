"""A project from the user's computer: its files are sent one by one, then it becomes a
folder in projects/ on the server, which is read like any other project.

Secrets, .git and what tools make again are not kept. A .git folder must not be: it can
name programs for Git to run."""
import os
import shutil
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from db import spaces
from db.database import DB, get_db
from db.projects import Projects
from project import disk, watcher
from project.disk import CHANGING, MAX_FILES, SKIP_DIRS, is_secret
from project.files import BAD_NAME, remove_copy
from routes.spaces import change_folder

router = APIRouter()

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
STALE = 24 * 3600  # seconds after which an upload that never finished is removed

_uploads: dict[UUID, dict] = {}  # forgotten when the server stops
_lock = threading.Lock()


class NewUpload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    shared: bool = False  # in Shared Space, for editors and admins


def projects_folder(db: DB, shared: bool) -> UUID:
    """Where the project goes, if the user may put one there."""
    folder_id = spaces.projects_of(db, None if shared else spaces.viewer_id())
    change_folder(db, folder_id)
    return folder_id


def staging(upload_id: UUID) -> Path:
    return disk.PROJECTS_DIR / f".adding-{upload_id.hex}"


def own(upload_id: UUID) -> dict:
    upload = _uploads.get(upload_id)
    if not upload or upload["user"] != spaces.viewer_id():
        raise HTTPException(status_code=404, detail="No such upload. Start it again.")
    return upload


def clear_stale() -> None:
    """Uploads that were left half done."""
    for folder in disk.PROJECTS_DIR.glob(".adding-*"):
        if time.time() - folder.stat().st_mtime > STALE:
            remove_copy(folder)


def kept(path: str) -> list[str] | None:
    """The parts of a path inside the project, or None for a file that is not kept."""
    parts = path.split("/")
    if any(BAD_NAME.search(part) for part in parts):
        raise HTTPException(status_code=400, detail=f"{path!r} cannot be a file path.")
    if is_secret(parts[-1]) or not SKIP_DIRS.isdisjoint(part.lower() for part in parts):
        return None
    return parts


@router.post("", status_code=201)
def start(body: NewUpload, db: DB = Depends(get_db)):
    name = body.name.strip()
    if BAD_NAME.search(name) or name.startswith("."):
        raise HTTPException(status_code=400, detail=f"{body.name!r} cannot be a project name.")
    projects_folder(db, body.shared)
    clear_stale()
    upload_id = uuid4()
    staging(upload_id).mkdir(parents=True)
    _uploads[upload_id] = {"user": spaces.viewer_id(), "name": name, "shared": body.shared, "files": 0, "bytes": 0}
    return {"id": upload_id}


@router.put("/{upload_id}/files")
async def add_file(upload_id: UUID, request: Request, path: str = Query(min_length=1, max_length=1000)):
    upload = own(upload_id)
    parts = kept(path)
    if parts is None:
        return {"kept": False}
    if upload["files"] >= MAX_FILES:
        raise HTTPException(status_code=413, detail=f"A project can have {MAX_FILES:,} files.")
    target = staging(upload_id).joinpath(*parts)
    size = 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as file:
            async for part in request.stream():
                size += len(part)
                if size > MAX_FILE_BYTES or upload["bytes"] + size > MAX_TOTAL_BYTES:
                    raise HTTPException(status_code=413, detail=f"{path!r} makes the project too large.")
                file.write(part)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except OSError as error:
        raise HTTPException(status_code=409, detail=f"Could not save {path!r}.") from error
    upload["files"] += 1
    upload["bytes"] += size
    return {"kept": True}


@router.post("/{upload_id}/finish", status_code=201)
def finish(upload_id: UUID, db: DB = Depends(get_db)):
    upload = own(upload_id)
    if not upload["files"]:
        raise HTTPException(status_code=400, detail="There are no files in this folder.")
    folder_id = projects_folder(db, upload["shared"])  # the role may have changed
    with _lock:
        root, number = disk.PROJECTS_DIR / upload["name"], 2
        while os.path.lexists(root):
            root, number = disk.PROJECTS_DIR / f"{upload['name']} ({number})", number + 1
        staging(upload_id).rename(root)
    try:
        with CHANGING:
            projects = Projects(db)
            project_id = projects.add(upload["name"], root.as_posix(), folder_id, uploaded=True)
            project = projects.get(project_id)
            db.connection.commit()  # the watcher must see it
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    del _uploads[upload_id]
    watcher.check_now()
    return project


@router.delete("/{upload_id}", status_code=204)
def cancel(upload_id: UUID):
    own(upload_id)
    remove_copy(staging(upload_id))
    del _uploads[upload_id]
