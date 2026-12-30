"""The File Map: every indexed file as a point, near the files that mean something alike.
search/map_builder.py makes it in the background."""
from fastapi import APIRouter, Depends

from db.database import DB, get_db
from search.map_builder import current, saved

router = APIRouter()


@router.get("")
def file_map(db: DB = Depends(get_db)):
    """The saved map, with names and folders as they are now. `updating` is true while
    files have changed since it was made."""
    made_of, files, without_text = current(db)
    old = saved(db)
    points = old["points"] if old else {}
    shown = [
        {"id": f["id"], "name": f["display_name"], "folder_path": f["folder_path"],
         "chunks": f["chunks"], **points[str(f["id"])]}
        for f in files if str(f["id"]) in points
    ]
    return {"files": shown, "not_shown": without_text, "waiting": len(files) - len(shown),
            "updating": not old or old["made_of"] != made_of}
