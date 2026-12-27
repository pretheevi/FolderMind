"""What the formatter makes of each sheet of an Excel file, to check before
trusting it. Reads the stored file and changes nothing."""
from document.sheet_formatter import format_workbook
from document.redact import redact


def sheet_report(path: str) -> list[dict]:
    """One entry per sheet, in workbook order, empty and hidden ones included."""
    return [_describe(sheet) for sheet in format_workbook(path)]


def _describe(sheet: dict) -> dict:
    warnings = []
    if not sheet["rows"] and not sheet["header_rows"]:
        warnings.append("empty sheet")
    if sheet["hidden"]:
        warnings.append("hidden sheet, but it is still indexed")
    if sheet["rows"] and not sheet["header_rows"]:
        warnings.append("no header row found: values are labelled by column letter")
    unnamed = [c for c in sheet["columns"] if c.isalpha() and c.isupper() and len(c) <= 2]
    if unnamed:
        warnings.append(f"columns with values but no header: {', '.join(unnamed)}")
    if sheet["carried"]:
        warnings.append(redact(
            f"group name guessed from the left for: {', '.join(sheet['carried'])}"
        ))
    return {
        "sheet": sheet["name"],
        "hidden": sheet["hidden"],
        "header_rows": sheet["header_rows"],
        "columns": [redact(name) for name in sheet["columns"]],
        "data_rows": len(sheet["rows"]),
        "merged_ranges": sheet["merged"],
        "warnings": warnings,
    }
