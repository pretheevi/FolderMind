"""Refuses requests for what a user may not see or change, see db/spaces.py."""
from uuid import UUID

from fastapi import HTTPException

from db import spaces
from db.database import DB


def require_change(owner: UUID | None) -> None:
    if not spaces.may_see(owner):
        raise HTTPException(status_code=404, detail="Not found")  # not even that it is there
    if not spaces.may_change(owner):
        raise HTTPException(status_code=403, detail="Only an editor can change Shared Space")


def change_folder(db: DB, folder_id: UUID | None) -> None:
    require_change(spaces.owner_of_folder(db, folder_id))


def change_file(db: DB, file: dict) -> None:
    require_change(spaces.owner_of_file(db, file))


def refuse_fixed(folder: dict) -> None:
    """Shared Space and a My Space stay where and what they are."""
    if (folder["id"] == spaces.SHARED_ID or folder["holds_projects"]
            or (folder["owner_id"] and folder["parent_id"] is None)):
        raise HTTPException(status_code=409, detail=f"{folder['name']} is a fixed folder")


def target(db: DB, folder_id: UUID | None) -> UUID | None:
    """Where something is put. No folder means the user's own space, so that nothing
    is shared by accident."""
    if folder_id is None and spaces.viewer_id() and spaces.exist(db):
        return spaces.home(db, spaces.viewer_id())
    return folder_id
