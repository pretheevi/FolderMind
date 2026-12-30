"""Running the test cases of an Excel file: mark each Pass or Fail with a note.

Every row of a sheet is a case, named by its "TC ID" where the sheet has one. Results are kept in the database, so
the file stays as it was. They can be downloaded as a filled-in copy."""
import io
import re
from typing import Literal
from uuid import UUID

import openpyxl
from openpyxl.cell.cell import MergedCell
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from document.redact import redact
from routes.bin import refuse_if_in_bin

router = APIRouter()

ID_COLUMN = re.compile(r"^tc[ _-]?(id|#|no)", re.I)
TITLE_COLUMN = re.compile(r"^(test cases?|title|scenario)\b", re.I)
STATUS_COLUMN = re.compile(r"^(?!.*automation).*status", re.I)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Result(BaseModel):
    status: Literal["PASS", "FAIL", "NA", "Not Executed"]
    note: str = Field("", max_length=4000)


def column(names, pattern) -> str | None:
    return next((name for name in names if pattern.search(name)), None)


def live_file(file_id: UUID, db: DB) -> dict:
    file = FileFolderHandler(db).get_file(file_id)
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    refuse_if_in_bin(db, file["folder_id"])
    return file


def shown(name: str, value) -> str:
    """One cell, with secrets masked as in the preview."""
    return redact(f"{name}: {value}")[len(name) + 2:]


def read_cases(db: DB, file_id: UUID, position: int) -> tuple[str, list[dict]]:
    sheet = db.execute("SELECT id, name, columns FROM sheets WHERE file_id = %s AND position = %s;",
                       (file_id, position)).fetchone()
    if not sheet:
        raise HTTPException(status_code=404, detail="Sheet not found")
    headers = sheet["columns"] or []
    id_name = column(headers, ID_COLUMN)
    title_name, status_name = column(headers, TITLE_COLUMN), column(headers, STATUS_COLUMN)
    saved = {(r["row_number"], r["tc_id"]): r for r in db.execute(
        "SELECT * FROM test_results WHERE file_id = %s AND sheet_name = %s;",
        (file_id, sheet["name"])).fetchall()}
    cases = []
    for row in db.execute("SELECT row_number, data FROM sheet_rows WHERE sheet_id = %s ORDER BY row_number;",
                          (sheet["id"],)).fetchall():
        data = row["data"]
        # the named columns in their order, then "Section" and cell letters
        names = [n for n in headers if n in data] + sorted(set(data) - set(headers), key=lambda n: (len(n), n))
        if not names:
            continue
        tc_id = (str(data.get(id_name, "")).strip() if id_name else "") or f"Row {row['row_number']}"
        title = title_name if title_name in data else next((n for n in names if n != id_name), names[0])
        result = saved.get((row["row_number"], tc_id))
        cases.append({
            "row": row["row_number"], "id": tc_id,
            "title": shown(title, data[title]),
            "fields": [{"name": redact(n), "text": shown(n, data[n])}
                       for n in names if n not in (id_name, title_name)],
            "sheet_status": str(data.get(status_name, "")),
            "status": result["status"] if result else None,
            "note": result["note"] if result else "",
        })
    return sheet["name"], cases


# Every sheet that has rows. `has_ids` tells which of them are written as test cases.
@router.get("")
def list_runs(db: DB = Depends(get_db)):
    sheets = db.execute(
        """SELECT file_id, position, name, columns FROM sheets s
           WHERE EXISTS (SELECT 1 FROM sheet_rows r WHERE r.sheet_id = s.id) ORDER BY position;""").fetchall()
    by_file = {}
    for sheet in sheets:
        by_file.setdefault(sheet["file_id"], []).append(sheet)
    return [
        {"file_id": file["id"], "file_name": file["display_name"], "folder_path": file["folder_path"],
         "position": sheet["position"], "sheet": sheet["name"],
         "has_ids": bool(column(sheet["columns"] or [], ID_COLUMN))}
        for file in FileFolderHandler(db).files_with_paths()
        for sheet in by_file.get(file["id"], [])
    ]


@router.get("/{file_id}/sheets/{position}")
def get_run(file_id: UUID, position: int, db: DB = Depends(get_db)):
    live_file(file_id, db)
    name, cases = read_cases(db, file_id, position)
    return {"sheet": name, "cases": cases}


@router.put("/{file_id}/sheets/{position}/rows/{row}")
def save_result(file_id: UUID, position: int, row: int, result: Result, db: DB = Depends(get_db)):
    live_file(file_id, db)
    name, cases = read_cases(db, file_id, position)
    case = next((c for c in cases if c["row"] == row), None)
    if not case:
        raise HTTPException(status_code=404, detail="Test case not found")
    db.execute(
        """
        INSERT INTO test_results (file_id, sheet_name, row_number, tc_id, status, note)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (file_id, sheet_name, row_number, tc_id)
        DO UPDATE SET status = EXCLUDED.status, note = EXCLUDED.note, updated_at = now();
        """,
        (file_id, name, row, case["id"], result.status, result.note))
    return {**case, "status": result.status, "note": result.note}


def fill_sheet(sheet, header_rows: list[int], results: list[dict]) -> None:
    """Write each result into its row, in the status and comments columns."""
    headers = {}  # column number -> header text
    for number in header_rows:
        for cell in sheet[number]:
            if isinstance(cell.value, str):
                headers[cell.column] = f"{headers.get(cell.column, '')} {cell.value}".strip()

    def place(pattern, title: str) -> int:
        found = next((c for c in sorted(headers) if pattern.search(" ".join(headers[c].split()))), None)
        if found is None:
            found = max([sheet.max_column, *headers]) + 1
            if header_rows:
                sheet.cell(header_rows[-1], found, title)
            headers[found] = title
        return found

    status = place(STATUS_COLUMN, "Status")
    notes = place(re.compile(r"comment", re.I), "Comments") if any(r["note"] for r in results) else None

    def write(row: int, number: int, value: str) -> None:
        cell = sheet.cell(row, number)
        if not isinstance(cell, MergedCell):  # part of a merged cell, which holds no value
            cell.value = value
            cell.data_type = "s"  # a note that starts with "=" is not a formula

    for result in results:
        row, tc_id = result["row_number"], result["tc_id"]
        # not when the row has moved since, as it may in a project
        if tc_id != f"Row {row}" and tc_id not in (str(cell.value).strip() for cell in sheet[row]):
            continue
        write(row, status, result["status"])
        if result["note"]:
            write(row, notes, result["note"])


def keep_only(workbook, name: str, path: str) -> None:
    """Remove every other sheet. A formula that reads another sheet becomes the value Excel last showed."""
    sheet = workbook[name]
    across = [cell for row in sheet.iter_rows() for cell in row
              if cell.data_type == "f" and "!" in str(cell.value)]
    if across:
        values = openpyxl.load_workbook(path, data_only=True)[name]
        for cell in across:
            cell.value = values[cell.coordinate].value
    for other in workbook.worksheets:
        if other is not sheet:
            workbook.remove(other)
    sheet.sheet_state = "visible"
    workbook.active = 0


# A copy of one sheet of the Excel file, with the results filled in
@router.get("/{file_id}/sheets/{position}/export")
def export_results(file_id: UUID, position: int, db: DB = Depends(get_db)):
    file = live_file(file_id, db)
    sheet = db.execute("SELECT name, header_rows FROM sheets WHERE file_id = %s AND position = %s;",
                       (file_id, position)).fetchone()
    if not sheet:
        raise HTTPException(status_code=404, detail="Sheet not found")
    try:
        workbook = openpyxl.load_workbook(file["disk_path"])
        if sheet["name"] not in workbook.sheetnames:
            raise HTTPException(status_code=404, detail="The sheet is not in the file any more.")
        keep_only(workbook, sheet["name"], file["disk_path"])
    except OSError as error:
        raise HTTPException(status_code=404, detail="The stored file is missing.") from error
    results = db.execute("SELECT * FROM test_results WHERE file_id = %s AND sheet_name = %s;",
                         (file_id, sheet["name"])).fetchall()
    if results:
        fill_sheet(workbook[sheet["name"]], sheet["header_rows"] or [], results)
    out = io.BytesIO()
    workbook.save(out)
    stem = f"{file['display_name'].rsplit('.', 1)[0]}-{sheet['name']}-results.xlsx"
    name = "".join(c if c.isascii() and (c.isalnum() or c in " -_.") else "_" for c in stem)
    return Response(out.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
