"""Exact questions about spreadsheet rows, answered from the saved sheet_rows:
filter by column value, count, and group."""
from collections import Counter
from uuid import UUID

from search.rag import FOLDER_SCOPE, db_session
from document.redact import redact

NAMES_SHOWN = 100  # column or sheet names listed in an error


def _key(name: str) -> str:
    """Column names and values match whatever their case and spacing."""
    return " ".join(str(name).split()).lower()


def _clean(data: dict) -> dict:
    return {name: redact(f"{name}: {value}")[len(name) + 2:] for name, value in data.items()}


def query_rows(folder_id: UUID | None = None, file: str = "", sheet: str = "",
               where: dict[str, str] | None = None, keywords: list[str] | None = None,
               group_by: str = "", fields: list[str] | None = None,
               limit: int = 50) -> dict:
    """Rows matching every condition in `where` (exact value, "" for blank) and
    every keyword. The total and groups cover all matches, not just those listed.
    Raises ValueError for a file, sheet or column that does not exist."""
    scope = FOLDER_SCOPE if folder_id else ""
    params = {"folder": folder_id}
    with db_session() as cur:
        files = cur.execute(
            f"""SELECT f.id, f.display_name,
                       EXISTS (SELECT 1 FROM sheets s WHERE s.file_id = f.id) AS loaded
                FROM files f WHERE lower(f.disk_path) LIKE '%%.xlsx' {scope};""",
            params,
        ).fetchall()
        if file:
            files = [f for f in files if _key(f["display_name"]) == _key(file)]
            if not files:
                raise ValueError(f"No Excel file named {file!r}.")
        ids = [f["id"] for f in files]
        sheets = cur.execute(
            "SELECT id, file_id, name, position, columns FROM sheets WHERE file_id = ANY(%s);",
            (ids,),
        ).fetchall()
        if sheet:
            found = [s for s in sheets if _key(s["name"]) == _key(sheet)]
            if not found:
                names = sorted({s["name"] for s in sheets})[:NAMES_SHOWN]
                raise ValueError(f"No sheet named {sheet!r}. Sheets: {names}")
            sheets = found
        rows = cur.execute(
            """SELECT sheet_id, row_number, data FROM sheet_rows
               WHERE sheet_id = ANY(%s);""",
            ([s["id"] for s in sheets],),
        ).fetchall()

    names = {f["id"]: f["display_name"] for f in files}
    by_id = {s["id"]: s for s in sheets}
    # a column belongs to a sheet if it is a header there or any row has it
    columns = {s["id"]: {_key(c): c for c in s["columns"] or []} for s in sheets}
    for row in rows:
        for name in row["data"]:
            columns[row["sheet_id"]].setdefault(_key(name), name)

    wanted = {_key(c): _key(v) for c, v in (where or {}).items()}
    needed = [*wanted, *([_key(group_by)] if group_by else [])]
    with_columns = {i for i, have in columns.items() if all(c in have for c in needed)}
    if needed and not with_columns:
        known = sorted({name for have in columns.values() for name in have.values()})
        raise ValueError(
            f"No sheet has all of these columns: {needed}. Columns: {known[:NAMES_SHOWN]}"
        )

    words = [_key(word) for word in keywords or [] if word.strip()]
    matches, groups = [], Counter()
    rows.sort(key=lambda r: (names[by_id[r["sheet_id"]]["file_id"]],
                             by_id[r["sheet_id"]]["position"], r["row_number"]))
    for row in rows:
        if needed and row["sheet_id"] not in with_columns:
            continue
        data = _clean(row["data"])
        values = {_key(name): _key(value) for name, value in data.items()}
        if any(values.get(column, "") != value for column, value in wanted.items()):
            continue
        text = " ".join(values.values())
        if not all(word in text for word in words):
            continue
        if group_by:
            value = next((v for n, v in data.items() if _key(n) == _key(group_by)), "")
            groups[" ".join(value.split()) or "(blank)"] += 1
        matches.append((row, data))

    listed = []
    for row, data in matches[:limit]:
        if fields:
            chosen = {_key(f) for f in fields}
            data = {n: v for n, v in data.items() if _key(n) in chosen}
        owner = by_id[row["sheet_id"]]
        listed.append({"file": names[owner["file_id"]], "sheet": owner["name"],
                       "row": row["row_number"], "data": data})

    result = {"total": len(matches), "rows": listed,
              # uploaded before rows were saved, so they are NOT in the total
              "not_loaded": sorted(f["display_name"] for f in files if not f["loaded"])}
    if group_by:
        result["groups"] = dict(groups.most_common())
    return result
