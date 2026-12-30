"""The File Map: every indexed file as a point, near the files that mean something alike.
search/map_builder.py makes it in the background."""
from fastapi import APIRouter, Depends

from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from search.map_builder import current, saved

router = APIRouter()


@router.get("")
def file_map(db: DB = Depends(get_db)):
    """The saved map of what the viewer may see, with names and folders as they are now.
    `updating` is true while files have changed since it was made."""
    made_of, files, _ = current(db)
    old = saved(db)
    points = old["points"] if old else {}
    listed = {f["id"] for f in FileFolderHandler(db).files_with_paths()}
    without_text = len(listed - {f["id"] for f in files})
    files = [f for f in files if f["id"] in listed]
    ids = {str(i) for i in listed}
    shown = []
    for f in files:
        if point := points.get(str(f["id"])):
            shown.append({"id": f["id"], "name": f["display_name"], "folder_path": f["folder_path"],
                          "chunks": f["chunks"], **point,
                          "near": [n for n in point["near"] if n["id"] in ids]})
    return {"files": shown, "not_shown": without_text, "waiting": len(files) - len(shown),
            "updating": not old or old["made_of"] != made_of}
