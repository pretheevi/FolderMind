import os
import tempfile
import zipfile
from typing import Optional
from uuid import UUID

from fastapi import Depends, APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel

from db import spaces
from db.bin import Bin
from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from db.projects import PROJECTS_ID, Projects
from db.projects import Projects
from routes.bin import refuse_if_in_bin
from routes.projects import refuse_if_in_project
from routes.spaces import change_folder, refuse_fixed, target


# ---------- Schemas ----------
class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[UUID] = None  # None means root folder


class RenameRequest(BaseModel):
    name: str


class MoveRequest(BaseModel):
    target_folder_id: Optional[UUID] = None  # None means root


# ---------- Helpers ----------
def require_row(row, kind: str):
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind} not found")
    return row


def zip_name(name: str) -> str:
    """A name that stays inside the folder it is unpacked into."""
    name = name.replace("/", "_").replace("\\", "_").replace(":", "_")
    return "_" if name in ("", ".", "..") else name


def write_zip(target, top: str, contents: list) -> None:
    taken = set()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1,
                         strict_timestamps=False) as archive:
        archive.writestr(f"{top}/", "")
        for item in contents:
            path = "/".join([top, *map(zip_name, item["parts"])])
            if item["disk_path"] is None:
                archive.writestr(f"{path}/", "")
                continue
            # two files may have the same name here, which a zip cannot hold
            stem, extension = os.path.splitext(path)
            free, number = path, 2
            while free.lower() in taken:
                free, number = f"{stem} ({number}){extension}", number + 1
            taken.add(free.lower())
            try:
                archive.write(item["disk_path"], free)
            except OSError as error:
                raise HTTPException(
                    status_code=409, detail=f"Could not read {item['parts'][-1]!r}.") from error


def share_project(db: DB, project_id: UUID, destination: UUID | None):
    """From the user's own Projects into the shared one. Its files stay where they are on
    disk, so nothing is read again. Needs the right to change Shared Space."""
    if destination not in (spaces.SHARED_ID, PROJECTS_ID):
        raise HTTPException(status_code=409, detail="A project can only be moved into Shared Space.")
    handler = FileFolderHandler(db)
    project = handler.get_folder(project_id)
    if project["parent_id"] == PROJECTS_ID:
        return project
    name = Bin(db).free_name("folder", project["name"], PROJECTS_ID)
    handler.rename_folder(project_id, name)
    row = handler.move_folder(project_id, PROJECTS_ID)
    db.execute("UPDATE projects SET revision = revision + 1 WHERE folder_id = %s;", (project_id,))
    db.execute("UPDATE file_map SET made_of = '';")  # its files are placed with the shared ones now
    return row


router = APIRouter()

# 1. Create a new folder
@router.post("/")
@router.post("", include_in_schema=False)  # no redirect happens beside the web app
def create_folder(folder: FolderCreate, db: DB = Depends(get_db)):
    parent_id = target(db, folder.parent_id)
    change_folder(db, parent_id)
    refuse_if_in_bin(db, parent_id)
    refuse_if_in_project(db, parent_id)
    return FileFolderHandler(db).create_folder(folder.name, parent_id)

# A folder and everything in it, as one zip file. Like a single file, nothing is masked.
@router.get("/{folder_id}/download")
def download_folder(folder_id: UUID, db: DB = Depends(get_db)):
    handler = FileFolderHandler(db)
    folder = require_row(handler.get_folder(folder_id), "Folder")
    refuse_if_in_bin(db, folder_id)
    top = zip_name(folder["name"])
    handle, path = tempfile.mkstemp(suffix=".zip")
    os.close(handle)
    try:
        write_zip(path, top, handler.folder_contents(folder_id))
    except BaseException:
        os.unlink(path)
        raise
    return FileResponse(path, filename=f"{top}.zip", media_type="application/zip",
                        background=BackgroundTask(os.unlink, path))

# 2. Rename a folder
@router.patch("/{folder_id}/rename")
def rename_folder(folder_id: UUID, body: RenameRequest, db: DB = Depends(get_db)):
    refuse_fixed(require_row(FileFolderHandler(db).get_folder(folder_id), "Folder"))
    change_folder(db, folder_id)
    refuse_if_in_bin(db, folder_id)
    if not Projects(db).get(folder_id):  # a project may have another name here than on disk
        refuse_if_in_project(db, folder_id)
    row = FileFolderHandler(db).rename_folder(folder_id, body.name)
    return require_row(row, "Folder")

# 3. Move a folder to a different parent
@router.patch("/{folder_id}/move")
def move_folder(folder_id: UUID, body: MoveRequest, db: DB = Depends(get_db)):
    if folder_id == body.target_folder_id:
        raise HTTPException(status_code=400, detail="Cannot move a folder into itself")
    refuse_fixed(require_row(FileFolderHandler(db).get_folder(folder_id), "Folder"))
    destination = target(db, body.target_folder_id)
    change_folder(db, folder_id)
    change_folder(db, destination)
    refuse_if_in_bin(db, folder_id)
    refuse_if_in_bin(db, destination)
    if Projects(db).get(folder_id):  # a whole project can only be shared
        return share_project(db, folder_id, destination)
    refuse_if_in_project(db, folder_id)
    refuse_if_in_project(db, destination)
    row = FileFolderHandler(db).move_folder(folder_id, destination)
    return require_row(row, "Folder")

# 4. Move a folder and everything in it to the Bin
@router.delete("/{folder_id}")
def delete_folder(folder_id: UUID, db: DB = Depends(get_db)):
    folder = require_row(FileFolderHandler(db).get_folder(folder_id), "Folder")
    refuse_fixed(folder)
    change_folder(db, folder_id)
    refuse_if_in_bin(db, folder_id)
    refuse_if_in_project(db, folder_id)
    Bin(db).put_folder(folder)
    return {"status": "in the bin", "id": folder_id}
