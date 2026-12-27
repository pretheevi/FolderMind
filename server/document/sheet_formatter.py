"""Turn a messy Excel sheet into clean rows: find the header rows (one or two),
join them into one name per column, and fill merged cells."""
import re
from collections import Counter

from document.doc_loader import SHEET_NS, DocLoader

HEADER_SEARCH = 15  # the header starts within this many filled rows
LONGEST_LABEL = 60  # a longer value in the second row means it is data
NAME_PART = 60
# values that repeat across a row of data, so they never mark a sub-header
RESULTS = {"pass", "passed", "fail", "failed", "n/a", "na", "yes", "no", "x",
           "blocked", "done", "open", "closed", "y", "n", "-"}
TITLE_COLUMNS = re.compile(r"^tc ?(#|id|no)|test case|scenario|jira title", re.I)


def format_workbook(path: str) -> list[dict]:
    """Every sheet, empty and hidden ones included, as columns and clean rows."""
    shared_strings, worksheets = DocLoader(path).load_workbook()
    return [
        _format_sheet(position, name, hidden, worksheet, shared_strings)
        for position, (name, hidden, worksheet) in enumerate(worksheets, start=1)
    ]


def row_section(sheet_name: str, number: int, data: dict[str, str]) -> str:
    """One clean row as the text that is indexed and searched."""
    title = [f"Row {number}"] + [
        f"{name}: {' '.join(value.split())[:150]}"
        for name, value in data.items() if TITLE_COLUMNS.search(name)
    ]
    lines = "\n".join(f"{name}: {value}" for name, value in data.items())
    return f"## Sheet: {sheet_name}\n## {' | '.join(title[:3])}\n{lines}"


def _column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - ord("A") + 1
    return number


def _column_letters(number: int) -> str:
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _merges(worksheet) -> list[tuple]:
    """Merged ranges as (first row, first column, last row, last column)."""
    found = []
    for merge in worksheet.findall(f".//{SHEET_NS}mergeCell"):
        match = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", merge.get("ref", ""))
        if match:
            left, top, right, bottom = match.groups()
            found.append((int(top), _column_number(left),
                          int(bottom), _column_number(right)))
    return found


def _is_label(value: str) -> bool:
    return value.strip().lower() not in RESULTS and not re.fullmatch(r"[\d.,%/ -]+", value)


def _repeated_labels(cells: dict) -> set[str]:
    counts = Counter(v.lower() for v in cells.values() if _is_label(v))
    return {label for label, times in counts.items() if times > 1}


def _wide(merge: tuple, width: int) -> bool:
    """A range across most of the table is a title, not a group of columns."""
    return merge[3] - merge[1] + 1 >= max(3, width * 0.8)


def _is_sub_header(header: tuple, below: tuple, merges: list) -> bool:
    number, cells = header
    next_number, next_cells = below
    if next_number != number + 1:
        return False
    # a header cell merged down into this row, such as "Module" over A1:A2
    if any(top == number and bottom >= next_number and left in cells
           for top, left, bottom, _ in merges):
        return True
    if len(next_cells) < 2 or any(len(v) > LONGEST_LABEL for v in next_cells.values()):
        return False
    repeated = _repeated_labels(next_cells)
    marked = [v for v in next_cells.values() if v.lower() in repeated]
    if len(marked) >= 2 and len(marked) * 3 >= len(next_cells):
        return True  # "Status", "Comments", "Status", "Comments"
    width = max(cells) - min(cells) + 1
    for merge in merges:  # a group such as "Release 1" merged over two columns
        top, left, bottom, right = merge
        if top == bottom == number and right > left and not _wide(merge, width):
            under = [v for c, v in next_cells.items() if left <= c <= right]
            if len(set(under)) >= 2 and all(map(_is_label, under)):
                return True
    return False


def _header_rows(rows: list, merges: list) -> list[int]:
    """Positions in `rows` of the rows that name the columns."""
    first = next((i for i, (_, cells) in enumerate(rows[:HEADER_SEARCH])
                  if len(cells) >= 3), None)
    if first is None:
        return []
    found = [first]
    number, cells = rows[first]
    width = max(cells) - min(cells) + 1
    if first and rows[first - 1][0] == number - 1 and any(
        top == bottom == number - 1 and right > left
        and not _wide((top, left, bottom, right), width)
        for top, left, bottom, right in merges
    ):
        found.insert(0, first - 1)  # group names above the column names
    elif first + 1 < len(rows) and _is_sub_header(rows[first], rows[first + 1], merges):
        found.append(first + 1)
    return found


def _column_names(header: list, columns: list[int], merges: list) -> tuple[dict, list]:
    """One name per column, and the names whose group was carried from the left."""
    grid = {number: dict(cells) for number, cells in header}
    for top, left, bottom, right in merges:
        if top in grid and left in grid[top]:
            for number in range(top, bottom + 1):
                if number in grid:
                    for column in range(left, right + 1):
                        grid[number].setdefault(column, grid[top][left])

    numbers = [number for number, _ in header]
    last = grid[numbers[-1]] if numbers else {}
    repeated = _repeated_labels(last)
    names, carried, used = {}, [], set()
    for column in columns:
        parts, from_left = [], False
        for number in numbers:
            value = grid[number].get(column)
            # an unmerged group: "Release 1" then a blank above "Comments"
            if not value and number != numbers[-1] and last.get(column, "").lower() in repeated:
                value = next((grid[number][c] for c in range(column - 1, 0, -1)
                              if c in grid[number]), None)
                from_left = from_left or bool(value)
            if value:
                part = " ".join(value.split())[:NAME_PART]
                if part not in parts:
                    parts.append(part)
        name = " - ".join(parts) or _column_letters(column)
        if name in used:
            name = f"{name} ({_column_letters(column)})"
        used.add(name)
        names[column] = name
        if from_left:
            carried.append(name)
    return names, carried


def _format_sheet(position, name, hidden, worksheet, shared_strings) -> dict:
    rows = []  # (row number, {column number: value})
    for row in worksheet.findall(f".//{SHEET_NS}row"):
        cells = DocLoader.row_cells(row, shared_strings)
        if cells:
            rows.append((int(row.get("r", 0)),
                         {_column_number(column): value for column, _, value in cells}))
    merges = _merges(worksheet)
    header_at = _header_rows(rows, merges)
    header = [rows[i] for i in header_at]
    columns = sorted({c for i, (_, cells) in enumerate(rows)
                      if not header_at or i >= header_at[0] for c in cells})
    names, carried = _column_names(header, columns, merges)

    # a value merged down, such as a module name, belongs to every row it covers
    by_number = dict(rows)
    for top, left, bottom, _ in merges:
        if bottom > top and left in by_number.get(top, {}) and top not in dict(header):
            for number in range(top + 1, bottom + 1):
                if number in by_number:
                    by_number[number].setdefault(left, by_number[top][left])

    output, section = [], None
    first_header = header[0][0] if header else 0
    for number, cells in rows:
        if number in dict(header):
            continue
        data = {
            # rows above the header are titles, so they keep their cell letters
            (names[c] if number > first_header else _column_letters(c)): cells[c]
            for c in sorted(cells)
        }
        banner = len(cells) == 1 and any(
            top == bottom == number and right - left >= 2 and left in cells
            for top, left, bottom, right in merges
        )
        if section and not banner and number > first_header:
            data = {"Section": section, **data}
        if banner and number > first_header:
            section = next(iter(cells.values()))
        output.append((number, data))

    return {
        "name": name,
        "position": position,
        "hidden": hidden,
        "header_rows": [number for number, _ in header],
        "columns": [names[c] for c in columns] if header else [],
        "carried": carried,
        "merged": len(merges),
        "rows": output,
    }
