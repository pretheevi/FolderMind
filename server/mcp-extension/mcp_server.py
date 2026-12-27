import json

from mcp.server.fastmcp import FastMCP
from rag import FOLDER_SCOPE, db_session, find_folder, retrieve
from redact import redact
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


@mcp.tool()
def search_documents(question: str, folder_path: str = "", limit: int | None = None) -> str:
    """Search the FolderMind documents and return the matching text.
    folder_path (such as /Work/Projects) limits it to that folder and its subfolders.
    limit keeps only that many best matches (at least 1), for a shorter reply."""
    _, rows = retrieve(question, folder_id_for(folder_path),
                       limit=None if limit is None else max(1, limit))
    return "\n\n---\n\n".join(redact(r["chunk_text"]) for r in rows) or "No matches."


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
    mcp.run()  # talks to the desktop app over stdin/stdout