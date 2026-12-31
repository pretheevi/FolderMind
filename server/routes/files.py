import os
import shutil
from pathlib import Path
from typing import Optional
from uuid import UUID, uuid4

from fastapi.responses import FileResponse
from pydantic import BaseModel
from fastapi import Depends, APIRouter, File, Form, HTTPException, Query, UploadFile, BackgroundTasks

from db.database import DB, get_db
from document.doc_loader import DocLoader
from document.doc_validator import DocumentValidator
from document.sheet_formatter import format_workbook, row_section
from db.bin import Bin
from db.file_folder_query import FileFolderHandler
from db.projects import Projects
from routes.bin import refuse_if_in_bin
from project import files as project_files
from project.files import storage_path
from routes.projects import changing_files, refuse_if_in_project, refuse_projects_folder
from routes.spaces import change_file, change_folder, target
from search.rag import index_file_in_background
from document.read_document import DEFAULT_CHARS, MAX_CHARS, outline, read_text
from document.sheet_report import sheet_report
from document.audio import SpeechUnavailable, is_audio
from document.video import is_recording, is_video
from document.picture import PictureSearchUnavailable, is_picture
from document.office_pictures import has_pictures
from document.pdf_pictures import shows_something
from search.pictures import (
    check_ready, index_office_in_background, index_pdf_in_background, index_picture_in_background,
    words_by_place)
from search.speech import index_recording_in_background, speech_model, transcript
from search.video import index_video_in_background

# ---------- Schemas ----------
class RenameRequest(BaseModel):
    name: str


class MoveRequest(BaseModel):
    target_folder_id: Optional[UUID] = None  # None means root


# ---------- Helpers ----------
def require_row(row, kind: str):
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind} not found")
    return row


def get_live_file(file_id: UUID, db: DB):
    """A file that is not in the Bin."""
    file = require_row(FileFolderHandler(db).get_file(file_id), "File")
    refuse_if_in_bin(db, file["folder_id"])
    return file


def get_own_file(file_id: UUID, db: DB):
    """A live file that FolderMind may change, so not one of a project."""
    file = get_live_file(file_id, db)
    change_file(db, file)
    refuse_if_in_project(db, file["project_id"])
    return file


def refuse_target(db: DB, folder_id: UUID | None) -> UUID | None:
    """The folder to upload into, if the user may."""
    folder_id = target(db, folder_id)
    change_folder(db, folder_id)
    refuse_if_in_bin(db, folder_id)
    refuse_if_in_project(db, folder_id)
    return folder_id


def remove_from_disk(path: str) -> None:
    Path(path).unlink(missing_ok=True)
    
router = APIRouter()
MAX_UPLOAD_MB = 20
MAX_AUDIO_MB = 100  # about two hours of ordinary MP3
MAX_VIDEO_MB = 500

@router.post("/upload")
def upload_file(background_tasks: BackgroundTasks, file: UploadFile = File(...), folder_id: Optional[UUID] = Form(None), db: DB = Depends(get_db),):
    folder_id = refuse_target(db, folder_id)
    file_id = uuid4()
    # keep only the last part, in case a client sends "Folder/Sub/file.txt"
    filename = os.path.basename((file.filename or "").replace("\\", "/")) or "untitled"
    file_extension = os.path.splitext(filename)[1]
    temporary_disk_path = f"temporary/{file_id}{file_extension}"
    permanent_disk_path = storage_path(file_id, filename)
    file_persisted = False

    os.makedirs("temporary", exist_ok=True)
    try:
        with open(temporary_disk_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        size_bytes = os.path.getsize(temporary_disk_path)
        picture, recording = is_picture(filename), is_recording(filename)
        largest = (MAX_VIDEO_MB if is_video(filename) else
                   MAX_AUDIO_MB if is_audio(filename) else MAX_UPLOAD_MB)
        if size_bytes > largest * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"File is larger than {largest} MB.")

        try:
            if picture or is_video(filename):
                check_ready()
            if recording:
                speech_model.find()
            DocumentValidator(temporary_disk_path).validate()
            sheets = pages = None
            only_pictures = False  # such as a scan, or a screenshot pasted into Word
            if picture or recording:
                sections = []  # its words are read or heard in the background
            elif file_extension.lower() == ".pdf":
                sections, pages = DocLoader(temporary_disk_path).load_pages()
                only_pictures = not sections and shows_something(temporary_disk_path)
            elif file_extension.lower() == ".xlsx":
                sheets = format_workbook(temporary_disk_path)
                sections = [
                    row_section(sheet["name"], number, data)
                    for sheet in sheets for number, data in sheet["rows"]
                ]
            else:
                sections = DocLoader(temporary_disk_path).load_sections()
            if file_extension.lower() in (".docx", ".xlsx") and not sections:
                only_pictures = has_pictures(temporary_disk_path)
            if only_pictures:
                check_ready()
        except (PictureSearchUnavailable, SpeechUnavailable) as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if not (sections or picture or recording or only_pictures):
            raise HTTPException(
                status_code=400,
                detail="No text could be extracted from the uploaded file.",
            )

        print(f"content: {len(sections)} sections")
        os.replace(temporary_disk_path, permanent_disk_path)
        row = FileFolderHandler(db).create_file(
            file_id,
            filename,
            folder_id,
            permanent_disk_path,
            file.content_type,
            size_bytes,
        )

        db.connection.commit()
        file_persisted = True

        if picture:
            background_tasks.add_task(
                index_picture_in_background, file_id, filename, permanent_disk_path)
            return row
        if recording:
            background_tasks.add_task(
                index_video_in_background if is_video(filename) else index_recording_in_background,
                file_id, filename, permanent_disk_path)
            return row
        if pages is not None:
            background_tasks.add_task(
                index_pdf_in_background, file_id, filename, permanent_disk_path, sections, pages)
            return row
        if file_extension.lower() in (".docx", ".xlsx"):
            background_tasks.add_task(
                index_office_in_background, file_id, filename, permanent_disk_path, sections, sheets)
            return row
        background_tasks.add_task(
            index_file_in_background,
            file_id,
            filename,
            sections,
        )
        return row
    finally:
        remove_from_disk(temporary_disk_path)
        if not file_persisted:
            remove_from_disk(permanent_disk_path)





# Every video, for the Video Player
@router.get("/videos")
def list_videos(db: DB = Depends(get_db)):
    return [f for f in FileFolderHandler(db).files_with_paths() if is_video(f["disk_path"])]


# What the indexer sees in each sheet of an Excel file, and what looks messy
@router.get("/{file_id}/sheet-report")
def get_sheet_report(file_id: UUID, db: DB = Depends(get_db)):
    file = get_live_file(file_id, db)
    if not file["disk_path"].lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Sheet reports are only for .xlsx files.")
    try:
        sheets = sheet_report(file["disk_path"])
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=422, detail="Could not read this file.") from error
    return {"file": file["display_name"], "sheet_count": len(sheets), "sheets": sheets}


def read_stored(file_id: UUID, db: DB, read) -> dict:
    """Run `read` on a stored file, with clear errors, and name the file."""
    file = get_live_file(file_id, db)
    if not os.path.exists(file["disk_path"]):
        raise HTTPException(status_code=404, detail="The stored file is missing.")
    try:
        found = read(file["disk_path"])
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"file_id": file_id, "file_name": file["display_name"], **found}


# What a document contains, so an assistant can choose the part to read
@router.get("/{file_id}/outline")
def get_outline(file_id: UUID, db: DB = Depends(get_db)):
    return read_stored(file_id, db, lambda path: outline(path, words_by_place(db, file_id)))


# A whole document as text, or one part of it. Secrets are masked, as in search.
@router.get("/{file_id}/text")
def get_text(
    file_id: UUID,
    sheet: str = "",
    heading: str = "",  # with the smaller headings below it
    start: Optional[int] = Query(None, ge=1),  # row, page, minute or section number
    end: Optional[int] = Query(None, ge=1),
    offset: int = Query(0, ge=0),  # next_offset of the previous reply
    max_chars: int = Query(DEFAULT_CHARS, ge=1, le=MAX_CHARS),
    db: DB = Depends(get_db),
):
    return read_stored(file_id, db, lambda path: read_text(
        path, sheet, heading, start, end, offset, max_chars, words_by_place(db, file_id)))


# The stored file itself, for the preview. Unlike search, nothing is masked.
@router.get("/{file_id}/content")
def file_content(file_id: UUID, db: DB = Depends(get_db)):
    file = require_row(FileFolderHandler(db).get_file(file_id), "File")
    if not os.path.exists(file["disk_path"]):
        raise HTTPException(status_code=404, detail="The stored file is missing.")
    return FileResponse(file["disk_path"], filename=file["display_name"])


# What is said in a recording, with the times. Like the file itself, nothing is masked.
@router.get("/{file_id}/transcript")
def get_transcript(file_id: UUID, db: DB = Depends(get_db)):
    file = get_live_file(file_id, db)
    if not is_recording(file["disk_path"]):
        raise HTTPException(status_code=400, detail="Only recordings have a transcript.")
    return {"file_id": file_id, "file_name": file["display_name"], "lines": transcript(db, file_id)}


# A picture of a search result: the uploaded picture, or one from inside a document
@router.get("/{file_id}/pictures/{picture_id}")
def picture_content(file_id: UUID, picture_id: UUID, db: DB = Depends(get_db)):
    file = require_row(FileFolderHandler(db).get_file(file_id), "File")
    picture = require_row(db.execute(
        "SELECT disk_path FROM pictures WHERE id = %s AND file_id = %s AND embedding IS NOT NULL;",
        (picture_id, file_id)).fetchone(), "Picture")
    path = picture["disk_path"] or file["disk_path"]
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="The stored picture is missing.")
    return FileResponse(path)


@router.patch("/{file_id}/rename")
def rename_file(file_id: UUID, body: RenameRequest, db: DB = Depends(get_db)):
    get_own_file(file_id, db)
    row = FileFolderHandler(db).rename_file(file_id, body.name)
    return require_row(row, "File")



@router.patch("/{file_id}/move")
def move_file(file_id: UUID, body: MoveRequest, db: DB = Depends(get_db)):
    destination = target(db, body.target_folder_id)
    change_folder(db, destination)
    refuse_if_in_bin(db, destination)
    refuse_projects_folder(destination, db)
    with changing_files(db) as changes:
        file = get_live_file(file_id, db)
        change_file(db, file)
        if file["project_id"] or Projects(db).holds(destination):  # a real file moves too
            return project_files.move(db, changes, file, destination)
        return FileFolderHandler(db).move_file(file_id, destination)


# 6. Copy a file (duplicates DB row + disk file + existing vector chunks)
@router.post("/{file_id}/copy")
def copy_file(file_id: UUID, body: MoveRequest, db: DB = Depends(get_db)):
    handler = FileFolderHandler(db)
    destination = target(db, body.target_folder_id)
    change_folder(db, destination)
    refuse_if_in_bin(db, destination)
    refuse_projects_folder(destination, db)
    if Projects(db).holds(destination):
        with changing_files(db) as changes:
            return project_files.copy(db, changes, get_live_file(file_id, db), destination)
    original = get_live_file(file_id, db)

    new_id = uuid4()
    file_extension = os.path.splitext(original["disk_path"])[1]
    new_disk_path = f"storage/{new_id}{file_extension}"
    if os.path.exists(original["disk_path"]):
        shutil.copy2(original["disk_path"], new_disk_path)

    new_file = handler.copy_file(
        new_id,
        original,
        destination,
        new_disk_path,
    )
    return new_file


# Move a file to the Bin, also a real one from a project. DELETE /bin/{id} deletes it for good.
@router.delete("/{file_id}")
def delete_file(file_id: UUID, db: DB = Depends(get_db)):
    with changing_files(db) as changes:
        file = get_live_file(file_id, db)
        change_file(db, file)
        if file["project_id"]:
            project_files.put_in_bin(db, changes, file)
        else:
            Bin(db).put_file(file)
    return {"status": "in the bin", "id": file_id}
