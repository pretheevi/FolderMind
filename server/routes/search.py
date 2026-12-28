from typing import Optional
from urllib.error import URLError
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from search.rag import find_folder
from document.redact import redact
from search.reranker import reranker
from search.retrieval import MAX_CANDIDATES, retrieve
from search.row_count import count_rows
from search.row_query import query_rows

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
    refinement: str = ""  # extra words to search for; scoring still uses the question
    limit: Optional[int] = Field(None, ge=1)  # best matches to return, with their neighbours
    candidate_limit: Optional[int] = Field(None, ge=1)  # chunks to compare before choosing
    exclude_chunk_ids: list[UUID] = Field([], max_length=2000)  # already seen in earlier rounds
    include_neighbours: bool = True  # also return the chunk before and after each match
    round: Optional[int] = Field(None, ge=1)  # the caller's own count, returned unchanged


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


def as_location(place: dict) -> dict:
    return {name: redact(value) if isinstance(value, str) else value for name, value in place.items()}


def as_source(chunk: dict) -> dict:
    """One chunk as evidence: its text, where it came from and why it matched."""
    is_match = "neighbour_of" not in chunk
    return {
        "source": chunk["display_name"],  # older clients read source and text
        "text": redact(chunk["chunk_text"]),
        "chunk_id": chunk["id"],
        "file_id": chunk["file_id"],
        "file_name": chunk["display_name"],
        "folder_path": chunk["folder_path"],
        # the real file, for an assistant that can edit it; only in projects
        "disk_path": chunk["disk_path"] if chunk["project_id"] else None,
        "location": as_location(chunk["location"]),
        "picture_id": chunk["picture_id"],  # when the text was read from a picture or a scan
        "is_match": is_match,
        "neighbour_of": chunk.get("neighbour_of"),
        "score": chunk.get("score"),
        "similarity": chunk.get("similarity"),
        "found_by": chunk.get("found_by", []),
        "duplicates": [
            {"chunk_id": copy["id"], "file_id": copy["file_id"], "file_name": copy["display_name"]}
            for copy in chunk.get("duplicates", [])
        ],
    }


# The chunks that best match a question, for an AI assistant to answer from. The
# assistant decides whether to search again, passing back the ids it already has.
@router.post("/search")
def search(body: SearchRequest):
    try:
        found = retrieve(
            body.question, body.resolve(), body.limit, body.candidate_limit,
            body.exclude_chunk_ids, body.refinement, body.include_neighbours,
        )
    except URLError as error:
        raise HTTPException(
            status_code=503, detail="The embedding model is not reachable. Is Ollama running?"
        ) from error
    return {
        "chunks": [as_source(chunk) for chunk in found["chunks"]],
        # they look like the question; the words in a picture are among the chunks
        "pictures": [
            {**{name: picture[key] for name, key in (
                ("picture_id", "id"), ("file_id", "file_id"), ("file_name", "display_name"),
                ("folder_path", "folder_path"), ("width", "width"), ("height", "height"),
                ("similarity", "similarity"))},
             "disk_path": picture["disk_path"] if picture["project_id"] else None,
             "location": as_location(picture["location"])}
            for picture in found["pictures"]
        ],
        "returned_chunk_ids": found["returned_ids"],
        "candidate_count": found["candidate_count"],
        "result_count": found["result_count"],
        # other chunks exist in this scope; it does not mean they are relevant
        "more_candidates_available": found["more_available"],
        "retrieval": {
            "round": body.round,
            "ranking": "reranker" if found["reranked"] else "hybrid",
            "reranker_model": reranker.model if found["reranked"] else None,
            "fallback_reason": found["fallback_reason"] or None,
            "limit": found["limit"],
            "candidate_limit": found["candidate_limit"],
            "max_candidate_limit": MAX_CANDIDATES,
            "excluded_count": found["excluded_count"],
            "folder_path": found["folder_path"],
        },
    }
