"""Exact counting and listing. Search returns only the closest matches, so this
reads every stored file instead."""
import logging
import re
from uuid import UUID

from document.doc_loader import DocLoader
from document.sheet_formatter import format_workbook, row_section
from search.rag import FOLDER_SCOPE, db_session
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


def _table_rows(path: str):
    """(where, text, labelled parts) for every row of a spreadsheet."""
    if path.lower().endswith(".xlsx"):  # clean rows already have their parts
        for sheet in format_workbook(path):
            for number, data in sheet["rows"]:
                parts = {
                    _field_name(k): redact(f"{k}: {v}")[len(k) + 2:]
                    for k, v in data.items()
                }
                yield ({"sheet": sheet["name"], "row": number},
                       redact(row_section(sheet["name"], number, data)), parts)
        return
    for number, section in enumerate(DocLoader(path).load_sections(), start=1):
        section = redact(section)
        yield {"sheet": None, "row": number}, section, parse_fields(section)


def _entry(where: dict, section: str, parts: dict, pattern: re.Pattern | None,
           full: bool, fields: list[str] | None) -> dict:
    if fields:  # exactly what was asked for; "file" means the file name
        available = {**parts, **where, "file": where["source"]}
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
    with db_session() as cur:
        scope = FOLDER_SCOPE if folder_id else ""
        files = cur.execute(
            f"SELECT f.display_name, f.disk_path FROM files f WHERE TRUE {scope} "
            "ORDER BY f.display_name;",
            {"folder": folder_id},
        ).fetchall()

    rows, other_files, unreadable = [], [], []
    for file in files:
        name, path = file["display_name"], file["disk_path"]
        is_table = path.lower().endswith(TABLE_TYPES)
        try:
            if is_table:
                table = list(_table_rows(path))
            else:
                sections = [redact(s) for s in DocLoader(path).load_sections()]
        except (OSError, ValueError):
            logger.exception("%s: could not read for counting", name)
            unreadable.append(name)
            continue

        if not is_table:
            found = [
                (number, section) for number, section in enumerate(sections, start=1)
                if all(pattern.search(section) for pattern in patterns)
            ]
            if found:  # not a table, so these are not counted as rows
                other_files.append({
                    "source": name,
                    "matching_sections": len(found),
                    # the first two lines name a section, e.g. a request and its URL
                    "sections": [
                        section if full else "\n".join(section.split("\n")[:2])[:300]
                        for _, section in found[:SECTIONS_LISTED]
                    ],
                })
            continue

        for where, section, parts in table:
            if all(pattern.search(section) for pattern in patterns):
                rows.append(_entry({"source": name, **where}, section, parts,
                                   patterns[0] if patterns else None, full, fields))

    return {
        "total": len(rows),
        "rows": rows,
        "other_files": other_files,
        "unreadable": unreadable,
    }
