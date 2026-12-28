"""Exact counting and listing. Search returns only the closest matches, so this
goes through everything: the saved rows of Excel files, and every other file."""
import logging
import re
from uuid import UUID

from document.doc_loader import DocLoader
from document.picture import is_picture
from document.video import is_recording
from document.sheet_formatter import format_workbook, row_section
from search.rag import file_scope, db_session
from search.speech import words_by_minute
from document.redact import redact

logger = logging.getLogger("uvicorn.error")
TABLE_TYPES = (".xlsx", ".csv")  # one section of these is one row
SNIPPET = 140
SECTIONS_LISTED = 100  # per file that is not a table
# a label at the start of a line, such as "TC ID:" or "Then (Expected Result):"
LABEL = re.compile(r"^([A-Za-z][A-Za-z0-9 ()/_-]{0,40}):(?=\s|$)", re.MULTILINE)


def _snippet(section: str, pattern: re.Pattern | None) -> str:
    text = re.sub(r"^(## [^\n|]*(\n|\| ))+", "", section)  # drop sheet and row labels
    text = " ".join(text.split())
    match = pattern.search(text) if pattern else None
    start = max(0, match.start() - SNIPPET // 2) if match else 0
    return text[start:start + SNIPPET]


def _field_name(label: str) -> str:
    """"TC ID", "tc id" and "tc_id" are the same field."""
    return "_".join(label.lower().replace("_", " ").split())


def parse_fields(section: str) -> dict[str, str]:
    """The labelled parts of a row ("Title: ...") as separate values. A value
    runs until the next label, so numbered steps stay together."""
    labels = list(LABEL.finditer(section))
    fields = {}
    for index, label in enumerate(labels):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(section)
        fields.setdefault(_field_name(label.group(1)), section[label.end():end].strip())
    return fields


def _in_column_order(data: dict, number: int, columns: list[str], header_rows: list[int]) -> dict:
    """PostgreSQL does not keep the order of the values, so put them back as they
    are in the sheet: "Section", then the columns from left to right."""
    # rows above the header are titles, which are labelled by cell letter
    named = columns if header_rows and number > header_rows[0] else []
    place = {name: at for at, name in enumerate(named)}

    def order(name: str) -> tuple:
        return (name != "Section" or name in place, place.get(name, len(place)), len(name), name)

    return {name: data[name] for name in sorted(data, key=order)}


def _saved_rows(cur, file_ids: list[UUID]) -> dict[UUID, list[tuple]]:
    """(where, text, values) of every saved row, for each Excel file that has them."""
    sheets = cur.execute(
        """SELECT id, file_id, name, columns, header_rows FROM sheets
           WHERE file_id = ANY(%s) ORDER BY file_id, position;""",
        (file_ids,),
    ).fetchall()
    rows_of = {sheet["id"]: [] for sheet in sheets}
    for row in cur.execute(
        """SELECT sheet_id, row_number, data FROM sheet_rows
           WHERE sheet_id = ANY(%s) ORDER BY row_number;""",
        (list(rows_of),),
    ):
        rows_of[row["sheet_id"]].append(row)

    saved = {}
    for sheet in sheets:
        found = saved.setdefault(sheet["file_id"], [])
        for row in rows_of[sheet["id"]]:
            number = row["row_number"]
            data = _in_column_order(row["data"], number, sheet["columns"] or [],
                                    sheet["header_rows"] or [])
            found.append(({"sheet": sheet["name"], "row": number},
                          row_section(sheet["name"], number, data), data))
    return saved


def _file_rows(path: str) -> list[tuple]:
    """The same, read from the stored file. A CSV row has no separate values."""
    if path.lower().endswith(".xlsx"):
        return [
            ({"sheet": sheet["name"], "row": number},
             row_section(sheet["name"], number, data), data)
            for sheet in format_workbook(path) for number, data in sheet["rows"]
        ]
    return [({"sheet": None, "row": number}, section, None)
            for number, section in enumerate(DocLoader(path).load_sections(), start=1)]


def _words_in(cur, file: dict) -> list[str] | None:
    """What was read or heard in a picture or recording; None for any other file."""
    if is_recording(file["disk_path"]):
        return list(words_by_minute(cur, file["id"]).values())
    if is_picture(file["disk_path"]):
        return [row["words"] for row in cur.execute(
            "SELECT words FROM pictures WHERE file_id = %s AND words <> '';", (file["id"],)).fetchall()]
    return None


def _values(section: str, data: dict | None) -> dict[str, str]:
    """The labelled values of a row, with secrets masked."""
    if data is None:
        return parse_fields(section)
    return {_field_name(k): redact(f"{k}: {v}")[len(k) + 2:] for k, v in data.items()}


def _entry(where: dict, section: str, data: dict | None, pattern: re.Pattern | None,
           full: bool, fields: list[str] | None) -> dict:
    if fields:  # exactly what was asked for; "file" means the file name
        available = {**_values(section, data), **where, "file": where["source"]}
        return {name: available.get(name) for name in map(_field_name, fields)}
    content = {"text": section} if full else {"snippet": _snippet(section, pattern)}
    return {**where, **content}


def count_rows(keywords: list[str], folder_id: UUID | None = None,
               full: bool = False, fields: list[str] | None = None) -> dict:
    """Rows containing every keyword. With no keywords, every row is listed.
    `full` returns each row's whole text instead of a short snippet. `fields`
    returns only those labelled parts, such as ["TC ID", "Title"]."""
    # a keyword matches the start of a word, so "heart" does not match "sweetheart"
    patterns = [
        re.compile(r"(?<!\w)" + re.escape(word.strip()), re.IGNORECASE)
        for word in keywords if word.strip()
    ]

    def matching(section: str) -> str | None:
        """The text with secrets masked, if every keyword is in what remains."""
        # masking is the slow part, so first drop rows that cannot match; a word
        # may also be found in the "[hidden]" that masking adds
        if not all(p.search(section) or p.search("[hidden]") for p in patterns):
            return None
        section = redact(section)
        return section if all(p.search(section) for p in patterns) else None

    with db_session() as cur:
        scope = file_scope(folder_id)
        files = cur.execute(
            f"SELECT f.id, f.display_name, f.disk_path FROM files f WHERE TRUE {scope} "
            "ORDER BY f.display_name;",
            {"folder": folder_id},
        ).fetchall()
        saved = _saved_rows(cur, [f["id"] for f in files])
        words = {f["id"]: _words_in(cur, f) for f in files}

    rows, other_files, unreadable = [], [], []
    for file in files:
        name, path = file["display_name"], file["disk_path"]
        is_table = path.lower().endswith(TABLE_TYPES)
        try:
            if is_table:
                # not saved while indexing, or if uploaded before rows were saved
                table = saved.get(file["id"]) or _file_rows(path)
            elif (sections := words[file["id"]]) is None:
                sections = DocLoader(path).load_sections()
        except (OSError, ValueError):
            logger.exception("%s: could not read for counting", name)
            unreadable.append(name)
            continue

        if not is_table:
            found = [text for text in map(matching, sections) if text is not None]
            if found:  # not a table, so these are not counted as rows
                other_files.append({
                    "source": name,
                    "matching_sections": len(found),
                    # the first two lines name a section, e.g. a request and its URL
                    "sections": [
                        section if full else "\n".join(section.split("\n")[:2])[:300]
                        for section in found[:SECTIONS_LISTED]
                    ],
                })
            continue

        for where, section, data in table:
            text = matching(section)
            if text is not None:
                rows.append(_entry({"source": name, **where}, text, data,
                                   patterns[0] if patterns else None, full, fields))

    return {
        "total": len(rows),
        "rows": rows,
        "other_files": other_files,
        "unreadable": unreadable,
    }
