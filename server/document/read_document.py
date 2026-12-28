"""Reads a stored document in full, or one part of it. Search returns only the
closest pieces; this is for when the whole text around them matters."""
import re
from pathlib import Path

from document.doc_loader import DocLoader
from document.picture import is_picture, open_picture, word_reader
from document.video import is_recording
from document.sheet_formatter import format_workbook, row_section
from document.redact import redact

DEFAULT_CHARS = 20_000  # about 5,000 tokens
MAX_CHARS = 100_000
TITLE_CHARS = 100
HEADING_LINE = re.compile(r"(#{1,6}) (.+)")


def _key(text: str) -> str:
    return " ".join(text.split()).lower()


def _title(text: str) -> str:
    """The heading of a section, or else its first line."""
    line = text.split("\n", 1)[0]
    match = HEADING_LINE.fullmatch(line)
    return (match.group(2) if match else line).strip()


def _with_words(texts: dict[int, str], words: dict[int, str]) -> list[tuple[int, str]]:
    """The parts of a Word or Excel file, with the words read from their pictures."""
    return [
        (n, redact("\n\n".join(filter(None, (
            texts.get(n), n in words and f"Text in a picture:\n{words[n]}")))))
        for n in sorted({*texts, *words})
    ]


def _parts(path: str, sheet: str, words: dict) -> tuple[str, str | None, list[tuple[int, str]]]:
    """What the document is divided into: the unit's name, the sheet being read,
    and every part as (number, text). `words` were read from the pictures and scanned
    pages, or heard in a recording, by the place that `words_by_place` in search/pictures.py gives them."""
    extension = Path(path).suffix.lower()
    if extension != ".xlsx" and sheet:
        raise ValueError("Only Excel files have sheets.")
    if extension == ".xlsx":
        sheets = format_workbook(path)
        found = [s for s in sheets if _key(s["name"]) == _key(sheet)] if sheet else sheets
        if len(found) != 1:
            names = [s["name"] for s in sheets]
            problem = f"No sheet named {sheet!r}" if sheet else "Choose one sheet to read"
            raise ValueError(f"{problem}. Sheets: {names}")
        name = found[0]["name"]
        label = f"## Sheet: {name}\n"  # said once by the caller, not on every row
        return "row", name, _with_words(
            {number: row_section(name, number, data).removeprefix(label)
             for number, data in found[0]["rows"]},
            {number: text for (on_sheet, number), text in words.items() if on_sheet == name})
    if is_recording(path):
        return "minute", None, [(n, redact(text)) for n, text in sorted(words.items())]
    if is_picture(path):
        words = word_reader.read(open_picture(path))
        return "section", None, [(1, redact(words))] if words else []
    loader = DocLoader(path)
    if extension == ".pdf":
        texts, numbers = loader.load_pages()
        by_page = dict(zip(numbers, texts))
        return "page", None, [
            (n, redact("\n\n".join(filter(None, (by_page.get(n), words.get(n))))))
            for n in sorted({*by_page, *words})
        ]
    if extension == ".docx":  # pictures before all text are in section 0
        return "section", None, _with_words(dict(enumerate(loader.load_sections(), start=1)), words)
    unit = "row" if extension == ".csv" else "section"
    return unit, None, [
        (number, redact(text)) for number, text in enumerate(loader.load_sections(), start=1)
    ]


def _under_heading(parts: list[tuple[int, str]], heading: str) -> list[tuple[int, str]]:
    """The sections with this heading and the smaller headings below them. If no
    heading is exactly this, those that contain it."""
    marks = [HEADING_LINE.fullmatch(text.split("\n", 1)[0]) for _, text in parts]
    names = [_key(mark.group(2)) if mark else None for mark in marks]
    wanted = _key(heading)
    starts = [i for i, name in enumerate(names) if name == wanted]
    starts = starts or [i for i, name in enumerate(names) if name and wanted in name]
    if not starts:
        raise ValueError(f"No heading matches {heading!r}. The outline lists the headings.")
    chosen = set()
    for start in starts:
        chosen.add(start)
        level = len(marks[start].group(1))
        for i in range(start + 1, len(parts)):
            if marks[i] and len(marks[i].group(1)) <= level:
                break
            chosen.add(i)
    return [parts[i] for i in sorted(chosen)]


def read_text(path: str, sheet: str = "", heading: str = "", start: int | None = None,
              end: int | None = None, offset: int = 0, max_chars: int = DEFAULT_CHARS,
              words: dict | None = None) -> dict:
    """The text of a document, at most `max_chars` at a time. `start` and `end` are
    row numbers in Excel and CSV files, page numbers in PDFs, minutes in recordings
    (the first is 1) and section numbers in the rest. Raises ValueError when the part asked for does not exist."""
    unit, sheet_name, parts = _parts(path, sheet, words or {})
    total = len(parts)
    if not parts and is_picture(path):
        raise ValueError("There is no readable text in this picture.")
    if not parts and is_recording(path):
        raise ValueError("There is no transcript. This recording has no speech or readable text, or it is still being indexed.")
    if heading.strip():
        if unit != "section":
            raise ValueError(f"This file is divided into {unit}s, not headings. Use start and end.")
        parts = _under_heading(parts, heading)
    chosen = [(number, text) for number, text in parts
              if (start is None or number >= start) and (end is None or number <= end)]
    if not chosen:
        known = f"{parts[0][0]} to {parts[-1][0]}" if parts else "none"
        raise ValueError(f"No text in that range. This file has {unit}s {known}.")

    pieces = [f"## Page {n}\n{text}" for n, text in chosen] if unit == "page" else [
        text for _, text in chosen]
    if sheet_name is not None:
        pieces.insert(0, f"## Sheet: {sheet_name}")
    text = "\n\n".join(pieces)
    if offset >= len(text):
        raise ValueError(f"offset is past the end: this text has {len(text)} characters.")

    stop = min(offset + min(max_chars, MAX_CHARS), len(text))
    if stop < len(text):  # end on a whole line where there is one
        line_end = text.rfind("\n", offset, stop)
        stop = line_end + 1 if line_end > offset else stop
    return {
        "sheet": sheet_name,
        "unit": unit,
        "first": chosen[0][0],
        "last": chosen[-1][0],
        "units_selected": len(chosen),
        "units_in_total": total,  # of the sheet, for an Excel file
        "offset": offset,
        "total_chars": len(text),
        "next_offset": stop if stop < len(text) else None,  # None: this is the end
        "text": text[offset:stop],
    }


def outline(path: str, words: dict | None = None) -> dict:
    """What a document contains, to choose a part to read: its sheets, or its
    sections or pages with their size."""
    if path.lower().endswith(".xlsx"):
        return {"unit": "sheet", "parts": [
            {"sheet": sheet["name"], "rows": len(sheet["rows"]),
             "first_row": sheet["rows"][0][0] if sheet["rows"] else None,
             "last_row": sheet["rows"][-1][0] if sheet["rows"] else None}
            for sheet in format_workbook(path)
        ]}
    unit, _, parts = _parts(path, "", words or {})
    return {"unit": unit, "parts": [
        {"number": number, "title": _title(text)[:TITLE_CHARS], "chars": len(text)}
        for number, text in parts
    ]}
