import json
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from rag import FOLDER_SCOPE, db_session, find_folder
from redact import redact
from reranker import import_libraries
from retrieval import retrieve
from row_count import count_rows
from row_query import query_rows
from sheet_report import sheet_report

mcp = FastMCP("foldermind")
LISTED_ROWS = 100


def folder_id_for(folder_path: str):
    """None means every folder. A wrong path is an error, never a wider search."""
    if not folder_path.strip(" /"):
        return None
    folder_id = find_folder(folder_path)
    if folder_id is None:
        raise ValueError(f"No folder at {folder_path!r}. Use a path such as /Work/Projects.")
    return folder_id


def describe(chunk: dict) -> str:
    """One line that says where a chunk came from and why it is here."""
    parts = [f"chunk {chunk['id']}"]
    if "neighbour_of" in chunk:
        parts.append(f"context for chunk {chunk['neighbour_of']}")
    elif chunk["score"] is not None:
        parts.append(f"relevance {chunk['score']:.3f}")
    elif chunk["similarity"] is not None:
        parts.append(f"similarity {chunk['similarity']:.3f}")
    else:
        parts.append("keyword match")
    parts.append(f"{chunk['folder_path'].rstrip('/')}/{chunk['display_name']}")
    parts += [f"{name} {redact(str(value))}" for name, value in chunk["location"].items()]
    copies = [copy["display_name"] for copy in chunk.get("duplicates", [])]
    if copies:
        parts.append(f"same text in {', '.join(copies)}")
    return f"[{' | '.join(parts)}]"


@mcp.tool()
def search_documents(question: str, folder_path: str = "", limit: int | None = None,
                     candidate_limit: int | None = None,
                     exclude_chunk_ids: list[str] | None = None,
                     refinement: str = "", include_neighbours: bool = True) -> str:
    """Search the FolderMind documents by meaning and keywords, and return the
    best matching text with its source.

    The results are evidence, not everything the documents say. Only the closest
    chunks are compared, so never claim to have read or checked every document.
    For "how many" or "list all" questions do not count these results: use
    count_test_cases or query_sheet_rows, which are exact.

    If the results do not answer the question, search again: pass the ids listed
    under returned_chunk_ids as exclude_chunk_ids to get different text, and put
    other words for the same thing in refinement, or ask a more specific question.
    Stop when the answer is found or new rounds add nothing useful, and say so if
    the documents do not seem to answer it.

    folder_path (such as /Work/Projects) limits it to that folder and its subfolders.
    limit is how many best matches to return (default 10).
    candidate_limit is how many chunks to compare first (default 25, at most 100);
    more finds more but is slower.
    include_neighbours also returns the text just before and after each match."""
    try:
        exclude = [UUID(chunk_id) for chunk_id in exclude_chunk_ids or []]
    except ValueError:
        raise ValueError("exclude_chunk_ids must be ids copied from returned_chunk_ids") from None
    found = retrieve(
        question, folder_id_for(folder_path),
        None if limit is None else max(1, limit),
        None if candidate_limit is None else max(1, candidate_limit),
        exclude, refinement, include_neighbours,
    )
    if not found["chunks"]:
        return "No matches." if not exclude_chunk_ids else "No matches besides the excluded chunks."
    ranking = "reranked" if found["reranked"] else (
        f"hybrid order, not reranked: {found['fallback_reason']}")
    more = "yes, but they may not be relevant" if found["more_available"] else "no"
    summary = "\n".join([
        f"{found['result_count']} matches from {found['candidate_count']} candidates in "
        f"{found['folder_path']} ({ranking}).",
        f"Other chunks not shown: {more}.",
        f"returned_chunk_ids: {json.dumps([str(i) for i in found['returned_ids']])}",
    ])
    blocks = [f"{describe(chunk)}\n{redact(chunk['chunk_text'])}" for chunk in found["chunks"]]
    return "\n\n---\n\n".join([*blocks, summary])


@mcp.tool()
def count_test_cases(keywords: list[str], folder_path: str = "", full: bool = False,
                     fields: list[str] | None = None) -> str:
    """Count and list spreadsheet rows (test cases) containing ALL the keywords.
    Use this, not search_documents, for "how many" and "list all" questions.
    An empty list counts every row. The total is exact; at most 100 rows are listed,
    or 10 when full=True, which returns each row's whole text (all test steps).
    folder_path (such as /Work/Projects) limits it to that folder and its subfolders.
    fields (such as ["TC ID", "Title"]) returns only those labelled parts of each row."""
    result = count_rows(keywords, folder_id_for(folder_path), full, fields)
    result["rows"] = result["rows"][:10 if full else LISTED_ROWS]  # keep the reply readable
    return json.dumps(result, ensure_ascii=False)


@mcp.tool()
def excel_sheet_report(file_name: str, folder_path: str = "") -> str:
    """List every sheet of an Excel file, empty and hidden ones included, with its
    header row, headers, data row count and what looks messy. Use this for "how
    many sheets" and "what columns" questions. file_name is the exact file name."""
    folder_id = folder_id_for(folder_path)
    scope = FOLDER_SCOPE if folder_id else ""
    with db_session() as cur:
        files = cur.execute(
            f"SELECT f.disk_path FROM files f WHERE f.display_name = %(name)s {scope};",
            {"name": file_name, "folder": folder_id},
        ).fetchall()
    reports = [
        {"file": file_name, "sheets": sheet_report(file["disk_path"])}
        for file in files if file["disk_path"].lower().endswith(".xlsx")
    ]
    return json.dumps(reports, ensure_ascii=False) if reports else "No Excel file with that name."


@mcp.tool()
def query_sheet_rows(file_name: str = "", sheet: str = "", where: dict[str, str] | None = None,
                     keywords: list[str] | None = None, group_by: str = "",
                     fields: list[str] | None = None, folder_path: str = "",
                     limit: int = 50) -> str:
    """Filter, count and group Excel rows by column, such as where={"Method": "GET"}
    or group_by="Status". Values match exactly ("" means blank). The total and groups
    are exact; only `limit` rows are listed (at most 100). Get sheet and column names
    from excel_sheet_report. Files named in not_loaded are not included in the total."""
    result = query_rows(folder_id_for(folder_path), file_name, sheet, where, keywords,
                        group_by, fields, min(max(limit, 0), 100))
    return json.dumps(result, ensure_ascii=False)


if __name__ == "__main__":
    import_libraries()  # must come first, see there
    mcp.run()  # talks to the desktop app over stdin/stdout
