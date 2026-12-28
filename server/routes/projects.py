"""Project folders on this computer: open one, see its state, or remove it again."""
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from db.database import DB, get_db
from db.projects import Projects
from project import media, watcher
from project.disk import list_files

router = APIRouter()


class ProjectCreate(BaseModel):
    path: str  # a folder on the computer the server runs on


def refuse_if_in_project(db: DB, folder_id: UUID | None) -> None:
    if Projects(db).holds(folder_id):
        raise HTTPException(
            status_code=409, detail="This belongs to a project. Change it in the project's own folder.")


@router.get("")
def list_projects(db: DB = Depends(get_db)):
    return [{**project, "media_problem": media.problem if project["media_waiting"] else ""}
            for project in Projects(db).all()]


@router.post("", status_code=201)
def open_project(body: ProjectCreate, db: DB = Depends(get_db)):
    path = Path(body.path.strip().strip('"'))
    if not path.is_absolute() or not path.is_dir():
        raise HTTPException(status_code=400, detail="Give the full path of a folder on this computer.")
    root = path.resolve()
    if root == Path(root.anchor) or root in (Path.home(), *Path.home().parents):
        raise HTTPException(status_code=400, detail="Choose the project's own folder, not a whole drive or home folder.")
    projects = Projects(db)
    for other in projects.all():
        there = Path(other["root"])
        if root == there or root in there.parents or there in root.parents:
            raise HTTPException(status_code=409, detail=f"This overlaps with the project {other['name']!r}.")
    try:
        if not list_files(root):
            raise ValueError("There are no files in this folder.")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    project = projects.get(projects.add(root.name, root.as_posix()))
    db.connection.commit()  # the watcher must see it
    watcher.check_now()
    return project


@router.post("/{project_id}/refresh")
def refresh_project(project_id: UUID, db: DB = Depends(get_db)):
    project = Projects(db).get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    watcher.check_now()
    media.wake()
    return project


# Only FolderMind's list and chunks go; the folder on disk is not touched
@router.delete("/{project_id}")
def forget_project(project_id: UUID, db: DB = Depends(get_db)):
    cut_outs = Projects(db).cut_outs(project_id)
    if not Projects(db).forget(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    db.connection.commit()
    media.remove_from_disk(cut_outs)
    watcher.check_now()
    return {"status": "removed", "id": project_id}
