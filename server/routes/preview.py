"""The saved sheets and rows of one Excel file, for the preview in the React app."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from document.redact import redact

router = APIRouter()


def _column_order(name: str) -> tuple:
    """Columns that are not headers: "Section" first, then A, B ... Z, AA."""
    return (name != "Section", len(name), name)


def require_file(db: DB, file_id: UUID) -> None:
    if not FileFolderHandler(db).get_file(file_id):
        raise HTTPException(status_code=404, detail="File not found")


@router.get("/{file_id}/sheets")
def list_sheets(file_id: UUID, db: DB = Depends(get_db)):
    """Empty when the file was uploaded before rows were saved."""
    if db.execute("SELECT 1 FROM files WHERE id = %s;", (file_id,)).fetchone():
        require_file(db, file_id)
    return db.execute(
        """
        SELECT s.position, s.name, s.hidden, s.header_rows,
               (SELECT count(*) FROM sheet_rows r WHERE r.sheet_id = s.id) AS row_count
        FROM sheets s WHERE s.file_id = %s ORDER BY s.position;
        """,
        (file_id,),
    ).fetchall()


@router.get("/{file_id}/sheets/{position}/rows")
def sheet_rows(file_id: UUID, position: int, offset: int = Query(0, ge=0),
               limit: int = Query(100, ge=1, le=500), db: DB = Depends(get_db)):
    require_file(db, file_id)
    sheet = db.execute(
        "SELECT id, columns FROM sheets WHERE file_id = %s AND position = %s;",
        (file_id, position),
    ).fetchone()
    if not sheet:
        raise HTTPException(status_code=404, detail="Sheet not found")

    headers = sheet["columns"] or []
    used = db.execute(
        """
        SELECT DISTINCT jsonb_object_keys(data) AS name
        FROM sheet_rows WHERE sheet_id = %s;
        """,
        (sheet["id"],),
    ).fetchall()
    extra = sorted({row["name"] for row in used} - set(headers), key=_column_order)
    # "Section" leads; cell letters from title rows go after the named columns
    columns = [c for c in extra if c == "Section"] + headers + [c for c in extra if c != "Section"]

    rows = db.execute(
        """
        SELECT row_number, data, count(*) OVER () AS total
        FROM sheet_rows WHERE sheet_id = %s
        ORDER BY row_number LIMIT %s OFFSET %s;
        """,
        (sheet["id"], limit, offset),
    ).fetchall()

    def shown(name: str, data: dict) -> str:
        if name not in data:
            return ""
        return redact(f"{name}: {data[name]}")[len(name) + 2:]

    return {
        "columns": [redact(c) for c in columns],
        "rows": [
            {"row": r["row_number"], "values": [shown(c, r["data"]) for c in columns]}
            for r in rows
        ],
        "total": rows[0]["total"] if rows else 0,
    }
