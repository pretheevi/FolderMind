from typing import Optional
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from rag import find_folder, retrieve
from redact import redact
from row_count import count_rows
from row_query import query_rows

router = APIRouter()


class Scope(BaseModel):
    folder_id: Optional[UUID] = None
    folder_path: str = ""  # such as /Work/Projects; used instead of folder_id

    def resolve(self) -> Optional[UUID]:
        """A wrong path is an error, never a wider search."""
        if not self.folder_path.strip(" /"):
            return self.folder_id
        found = find_folder(self.folder_path)
        if found is None:
            raise HTTPException(status_code=404, detail=f"No folder at {self.folder_path!r}")
        return found


class SearchRequest(Scope):
    question: str
    limit: Optional[int] = Field(None, ge=1)  # best matches to return, with their neighbours


class CountRequest(Scope):
    keywords: list[str] = []  # a row must contain all of them; empty lists every row
    limit: Optional[int] = Field(None, ge=0)  # rows to list; the total is always exact
    full: bool = False  # whole row text instead of a snippet
    fields: Optional[list[str]] = None  # only these labelled parts, e.g. ["TC ID", "Title"]


# How many rows (test cases) match, and which ones
@router.post("/count")
def count(body: CountRequest):
    result = count_rows(body.keywords, body.resolve(), body.full, body.fields)
    result["rows"] = result["rows"][: body.limit]
    for file in result["other_files"]:
        file["sections"] = file["sections"][: body.limit]
    return result


class RowsRequest(Scope):
    file: str = ""  # exact file name
    sheet: str = ""
    where: dict[str, str] = {}  # column name: exact value, "" for blank
    keywords: list[str] = []  # a row must contain all of them
    group_by: str = ""  # count the matches for each value of this column
    fields: Optional[list[str]] = None  # only these columns
    limit: int = Field(50, ge=0)  # rows to list; the total is always exact


# Exact filtering and counting of spreadsheet rows, from the saved sheet_rows
@router.post("/rows")
def rows(body: RowsRequest):
    try:
        return query_rows(body.resolve(), body.file, body.sheet, body.where,
                          body.keywords, body.group_by, body.fields, body.limit)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


# Matched chunks and their neighbours, for an AI assistant to answer from
@router.post("/search")
def search(body: SearchRequest):
    _, rows = retrieve(body.question, body.resolve(), limit=body.limit)
    return {
        "chunks": [
            {"source": row["display_name"], "text": redact(row["chunk_text"])}
            for row in rows
        ]
    }
