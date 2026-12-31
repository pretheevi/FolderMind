"""Project folders on this computer: open one, see its state, or remove it again."""
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import settings
from db import spaces
from db.database import DB, get_db
from db.projects import PROJECTS_ID, Projects
from project import disk, media, watcher
from project.disk import CHANGING, PROJECTS_DIR, list_files
from project.files import Changes, Refused, bring_in, remove_copy

from routes.access import admin_only
from routes.spaces import change_folder

router = APIRouter()


class ProjectCreate(BaseModel):
    path: str  # a folder on the computer the server runs on


def refuse_if_in_project(db: DB, folder_id: UUID | None) -> None:
    refuse_projects_folder(folder_id, db)
    if Projects(db).holds(folder_id):
        raise HTTPException(
            status_code=409, detail="This belongs to a project. Change it in the project's own folder.")


def refuse_projects_folder(folder_id: UUID | None, db: DB | None = None) -> None:
    if folder_id == PROJECTS_ID or (db and folder_id and db.execute(
            "SELECT 1 FROM folders WHERE id = %s AND holds_projects;", (folder_id,)).fetchone()):
        raise HTTPException(
            status_code=409, detail="The Projects folder is fixed and holds only projects. Use \"Add a project\".")


@contextmanager
def changing_files(db: DB):
    """For a change to real files. Disk and database both change, or neither does, and
    the watcher waits until it is done."""
    with CHANGING:
        changes = Changes()
        try:
            yield changes
            if changes:  # save it before the watcher may look
                db.connection.commit()
        except BaseException as error:
            changes.take_back()
            if isinstance(error, Refused):
                raise HTTPException(status_code=409, detail=str(error)) from error
            raise
    if changes:
        watcher.check_now()


def refuse_overlap(projects: Projects, root: Path, except_id: UUID | None = None) -> None:
    for other in projects.all():
        there = Path(other["root"])
        if other["id"] != except_id and (root == there or root in there.parents or there in root.parents):
            raise HTTPException(status_code=409, detail=f"This overlaps with the project {other['name']!r}.")


@router.get("")
def list_projects(db: DB = Depends(get_db)):
    return [{**project, "media_problem": media.problem if project["media_waiting"] else ""}
            for project in Projects(db).all() if spaces.may_see(spaces.owner_of_folder(db, project["id"]))]


def require_local_projects() -> None:
    if not settings.LOCAL_PROJECTS:
        raise HTTPException(status_code=404, detail="Upload the folder instead, see /projects/uploads.")


# A folder from elsewhere is copied into projects/, and the original is not touched. If an
# older version opened it where it is, that project goes on with the copy.
@router.post("", status_code=201, dependencies=[Depends(require_local_projects), Depends(admin_only)])
def add_project(body: ProjectCreate, db: DB = Depends(get_db)):
    path = Path(body.path.strip().strip('"'))
    if not path.is_absolute() or not path.is_dir():
        raise HTTPException(status_code=400, detail="Give the full path of a folder on this computer.")
    root = path.resolve()
    if root == Path(root.anchor) or root in (Path.home(), *Path.home().parents):
        raise HTTPException(status_code=400, detail="Choose the project's own folder, not a whole drive or home folder.")
    projects = Projects(db)
    opened = next((p["id"] for p in projects.all()
                   if Path(p["root"]) == root and PROJECTS_DIR not in root.parents), None)
    refuse_overlap(projects, root, opened)
    try:
        if not list_files(root):
            raise ValueError("There are no files in this folder.")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    try:
        kept = bring_in(root)
    except Refused as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    try:
        refuse_overlap(projects, kept)  # one that was deleted on disk may still be listed
        with CHANGING:
            if opened:
                projects.relocate(opened, kept.as_posix())
            project = projects.get(opened or projects.add(kept.name, kept.as_posix()))
            db.connection.commit()  # the watcher must see it
    except BaseException:
        if kept != root:
            remove_copy(kept)
        raise
    watcher.check_now()
    return project


@router.post("/{project_id}/refresh")
def refresh_project(project_id: UUID, db: DB = Depends(get_db)):
    project = Projects(db).get(project_id)
    if not project or not spaces.may_see(spaces.owner_of_folder(db, project_id)):
        raise HTTPException(status_code=404, detail="Project not found")
    watcher.check_now()
    media.wake()
    return project


# A project that was uploaded goes with its files. One added by its path keeps its folder.
@router.delete("/{project_id}")
def forget_project(project_id: UUID, db: DB = Depends(get_db)):
    project = db.execute("SELECT root, uploaded FROM projects WHERE folder_id = %s;", (project_id,)).fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    change_folder(db, project_id)
    cut_outs = Projects(db).cut_outs(project_id)
    Projects(db).forget(project_id)
    db.connection.commit()
    media.remove_from_disk(cut_outs)
    root = Path(project["root"])
    if project["uploaded"] and root.parent == disk.PROJECTS_DIR:
        with CHANGING:
            remove_copy(root)
    watcher.check_now()
    return {"status": "removed", "id": project_id}
