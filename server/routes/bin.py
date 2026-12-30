"""Deleted files and folders: list them, put them back, or delete them for good."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from db import spaces
from db.bin import Bin
from db.database import DB, get_db
from project import files as project_files
from routes.projects import changing_files
from routes.spaces import require_change

router = APIRouter()


def refuse_if_in_bin(db: DB, folder_id: UUID | None) -> None:
    if Bin(db).holds(folder_id):
        raise HTTPException(status_code=409, detail="This is in the Bin. Restore it first.")


def path_of(names: list[str]) -> str:
    return "/" + "/".join(names)


# Newest first. A deleted folder is one item, whatever it contains.
@router.get("")
def list_bin(db: DB = Depends(get_db)):
    return [
        {"id": i["id"], "type": i["type"], "name": i["name"], "old_path": path_of(i["old_path"]),
         "deleted_at": i["deleted_at"], "size_bytes": i["size_bytes"]}
        for i in Bin(db).items()
    ]


@router.post("/{item_id}/restore")
def restore_item(item_id: UUID, db: DB = Depends(get_db)):
    with changing_files(db) as changes:
        item = Bin(db).take(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Not in the Bin")
        require_change(item["owner_id"])
        if item["old_project_id"]:
            return project_files.restore(db, changes, item)
        return Bin(db).restore(item_id)


# `not_deleted` names files that another program holds open; they stay in the Bin
@router.delete("/{item_id}")
def delete_item(item_id: UUID, db: DB = Depends(get_db)):
    if item := Bin(db).take(item_id):
        require_change(item["owner_id"])
    kept = Bin(db).delete(item_id)
    if kept is None:
        raise HTTPException(status_code=404, detail="Not in the Bin")
    return {"status": "partly deleted" if kept else "deleted", "not_deleted": kept}


@router.delete("")
def empty_bin(db: DB = Depends(get_db)):
    # members empty only what is their own
    kept = [name for item in Bin(db).items() if spaces.may_change(item["owner_id"])
            for name in Bin(db).delete(item["id"]) or []]
    return {"status": "partly deleted" if kept else "deleted", "not_deleted": kept}
