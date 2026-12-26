import os
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import Depends, APIRouter, HTTPException
from pydantic import BaseModel

from database import DB, get_db
from file_folder_query import FileFolderHandler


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


def storage_path(file_id: UUID, filename: str) -> str:
    return f"storage/{file_id}{os.path.splitext(filename)[1]}"


def remove_from_disk(path: str) -> None:
    Path(path).unlink(missing_ok=True)


router = APIRouter()

# 1. Create a new folder
@router.post("/")
def create_folder(folder: FolderCreate, db: DB = Depends(get_db)):
    return FileFolderHandler(db).create_folder(folder.name, folder.parent_id)

# 2. Rename a folder
@router.patch("/{folder_id}/rename")
def rename_folder(folder_id: UUID, body: RenameRequest, db: DB = Depends(get_db)):
    row = FileFolderHandler(db).rename_folder(folder_id, body.name)
    return require_row(row, "Folder")

# 3. Move a folder to a different parent
@router.patch("/{folder_id}/move")
def move_folder(folder_id: UUID, body: MoveRequest, db: DB = Depends(get_db)):
    if folder_id == body.target_folder_id:
        raise HTTPException(status_code=400, detail="Cannot move a folder into itself")
    row = FileFolderHandler(db).move_folder(folder_id, body.target_folder_id)
    return require_row(row, "Folder")

# 4. Move a file to a different folder
@router.delete("/{folder_id}")
def delete_folder(folder_id: UUID, db: DB = Depends(get_db)):
    handler = FileFolderHandler(db)
    nested_files = handler.get_folder_file_paths(folder_id)
    require_row(handler.delete_folder(folder_id), "Folder")

    for f in nested_files:
        remove_from_disk(f["disk_path"])
    return {"status": "deleted", "id": folder_id}
