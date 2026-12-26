import csv
import json
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path


WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOCUMENT_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"

HEADING = re.compile(r"#{1,6} [^\n]*")


class _HTMLSections(HTMLParser):
    """Collects visible HTML text, starting a new section at each heading."""

    BLOCKS = {"p", "div", "li", "tr", "br", "table", "ul", "ol",
              "section", "article", "title"}

    def __init__(self):
        super().__init__()
        self.sections = [""]
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.sections.append("#" * int(tag[1]) + " ")
        elif tag in self.BLOCKS:
            self.sections[-1] += "\n"

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self.sections[-1] += "\n"

    def handle_data(self, data):
        if not self.skip:
            self.sections[-1] += re.sub(r"\s+", " ", data)


def _is_postman(data) -> bool:
    return (
        isinstance(data, dict)
        and isinstance(data.get("item"), list)
        and "postman" in str(data.get("info", {}).get("schema", "")).lower()
    )


def _postman_sections(data: dict) -> list[str]:
    """One section per request, plus a list of what each folder contains.

    Headers, auth, variables and form values are left out: they can hold secrets.
    """
    sections = []

    def walk(items: list, path: list[str]) -> None:
        listing = []
        for item in items:
            name = str(item.get("name", "")).strip()
            if "item" in item:
                listing.append(f"- {name} ({len(item['item'])} entries)")
                walk(item["item"], path + [name])
                continue
            listing.append(f"- {name}")

            request = item.get("request") or {}
            if isinstance(request, str):
                request = {"url": request}
            url = request.get("url", "")
            if isinstance(url, dict):
                url = url.get("raw", "")
            lines = [f"## Postman: {' > '.join(path + [name])}",
                     f"{request.get('method', 'GET')} {url}"]

            description = request.get("description") or item.get("description") or ""
            if isinstance(description, dict):
                description = description.get("content", "")
            if description:
                lines.append(str(description))

            body = request.get("body") or {}
            if body.get("raw"):
                lines.append(f"Body:\n{body['raw']}")
            for mode in ("urlencoded", "formdata"):
                if body.get(mode):
                    fields = ", ".join(str(f.get("key", "")) for f in body[mode])
                    lines.append(f"Form fields: {fields}")

            for event in item.get("event", []):
                code = event.get("script", {}).get("exec", [])
                code = code if isinstance(code, str) else "\n".join(code)
                if event.get("listen") == "test" and code.strip():
                    lines.append(f"Test script:\n{code}")
            sections.append("\n".join(lines))

        sections.append("\n".join([f"## Postman: {' > '.join(path)} (contents)", *listing]))

    walk(data["item"], [str(data["info"].get("name", "Collection"))])
    return sections


class DocLoader:
    def __init__(self, file_path: str):
        self.file_path = file_path

    def load_sections(self) -> list[str]:
        """Return the document as its natural sections, for chunking."""
        extension = Path(self.file_path).suffix.lower()
        loaders = {
            ".txt": self._load_text,
            ".md": self._load_markdown,
            ".html": self._load_html,
            ".pdf": self._load_pdf,
            ".csv": self._load_csv,
            ".json": self._load_json,
            ".xml": self._load_xml,
            ".docx": self._load_docx,
            ".xlsx": self._load_xlsx,
        }

        loader = loaders.get(extension)
        if loader is None:
            raise ValueError(f"Unsupported file extension: {extension}")

        return [section.strip() for section in loader() if section.strip()]

    def _load_text(self) -> list[str]:
        return [Path(self.file_path).read_text(encoding="utf-8-sig")]

    def _load_markdown(self) -> list[str]:
        sections, lines, in_code = [], [], False
        for line in self._load_text()[0].split("\n"):
            if line.lstrip().startswith("```"):
                in_code = not in_code
            if not in_code and HEADING.fullmatch(line) and lines:
                sections.append("\n".join(lines))
                lines = []
            lines.append(line)
        sections.append("\n".join(lines))
        return sections

    def _load_html(self) -> list[str]:
        parser = _HTMLSections()
        parser.feed(self._load_text()[0])
        parser.close()
        return [re.sub(r"[ \t]*\n\s*", "\n", s) for s in parser.sections]

    def _load_pdf(self) -> list[str]:
        from pypdf import PdfReader

        try:
            pages = []
            for page in PdfReader(self.file_path).pages:
                # keep blank lines as paragraph breaks, join wrapped lines
                paragraphs = re.split(r"\n\s*\n", page.extract_text() or "")
                pages.append("\n\n".join(" ".join(p.split()) for p in paragraphs))
            return pages
        except Exception as error:
            raise ValueError("Could not read this PDF file.") from error

    def _load_csv(self) -> list[str]:
        try:
            with Path(self.file_path).open(
                "r", encoding="utf-8-sig", newline=""
            ) as file:
                reader = csv.reader(file, strict=True)
                headers = next(reader, None)
                if headers is None:
                    return []

                sections = []
                for row_number, row in enumerate(reader, start=1):
                    if len(row) != len(headers):
                        raise ValueError(
                            f"CSV record {row_number + 1} has {len(row)} columns; "
                            f"expected {len(headers)}."
                        )
                    cells = [
                        f"{header}: {value}"
                        for header, value in zip(headers, row)
                    ]
                    sections.append("\n".join(cells))
                return sections
        except csv.Error as error:
            raise ValueError(f"Invalid CSV format: {error}") from error
        except UnicodeDecodeError as error:
            raise ValueError("CSV file must use UTF-8 encoding.") from error

    def _load_json(self) -> list[str]:
        try:
            with Path(self.file_path).open("r", encoding="utf-8-sig") as file:
                data = json.load(file)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid JSON at line {error.lineno}, column {error.colno}."
            ) from error
        except UnicodeDecodeError as error:
            raise ValueError("JSON file must use UTF-8 encoding.") from error

        if _is_postman(data):
            return _postman_sections(data)
        if isinstance(data, dict):
            data = [{key: value} for key, value in data.items()]
        elif not isinstance(data, list):
            data = [data]
        return [json.dumps(item, ensure_ascii=False, indent=2) for item in data]

    def _load_xml(self) -> list[str]:
        try:
            root = ET.parse(self.file_path).getroot()
        except ET.ParseError as error:
            raise ValueError(f"Invalid XML: {error}") from error

        ET.indent(root, space="  ")
        return [ET.tostring(element, encoding="unicode")
                for element in (list(root) or [root])]

    def _load_docx(self) -> list[str]:
        try:
            with zipfile.ZipFile(self.file_path) as archive:
                document = ET.fromstring(archive.read("word/document.xml"))
        except zipfile.BadZipFile as error:
            raise ValueError("Invalid DOCX file: not a valid Office document.") from error
        except KeyError as error:
            raise ValueError("DOCX file is missing word/document.xml.") from error
        except ET.ParseError as error:
            raise ValueError("DOCX document XML is malformed.") from error

        body = document.find(f"{WORD_NS}body")
        if body is None:
            raise ValueError("DOCX file has no document body.")

        sections, blocks = [], []
        for element in body:
            if element.tag == f"{WORD_NS}p":
                paragraph = self._word_text(element).strip()
                style = element.find(f"{WORD_NS}pPr/{WORD_NS}pStyle")
                name = style.get(f"{WORD_NS}val", "") if style is not None else ""
                level = re.match(r"Heading(\d)", name)
                if paragraph and (level or name == "Title"):
                    sections.append("\n\n".join(blocks))
                    depth = min(max(int(level.group(1)), 1), 6) if level else 1
                    blocks = [f"{'#' * depth} {' '.join(paragraph.split())}"]
                elif paragraph:
                    blocks.append(paragraph)
            elif element.tag == f"{WORD_NS}tbl":
                table_rows = []
                for row in element.findall(f"{WORD_NS}tr"):
                    cells = [
                        self._word_text(cell).strip()
                        for cell in row.findall(f"{WORD_NS}tc")
                    ]
                    table_rows.append(" | ".join(cells))
                if table_rows:
                    blocks.append("Table:\n" + "\n".join(table_rows))

        sections.append("\n\n".join(blocks))
        return sections

    @staticmethod
    def _word_text(element: ET.Element) -> str:
        text = []
        for node in element.iter():
            if node.tag == f"{WORD_NS}t" and node.text:
                text.append(node.text)
            elif node.tag == f"{WORD_NS}tab":
                text.append("\t")
            elif node.tag in {f"{WORD_NS}br", f"{WORD_NS}cr"}:
                text.append("\n")
        return "".join(text)

    def _load_xlsx(self) -> list[str]:
        try:
            with zipfile.ZipFile(self.file_path) as archive:
                names = set(archive.namelist())
                workbook = ET.fromstring(archive.read("xl/workbook.xml"))
                relationships = ET.fromstring(
                    archive.read("xl/_rels/workbook.xml.rels")
                )
                shared_strings = self._xlsx_shared_strings(archive, names)
                relationship_targets = {
                    relationship.get("Id"): relationship.get("Target")
                    for relationship in relationships.findall(
                        f"{PACKAGE_REL_NS}Relationship"
                    )
                }

                sheets = []
                for sheet in workbook.findall(f".//{SHEET_NS}sheet"):
                    sheet_name = sheet.get("name", "Unnamed sheet")
                    relationship_id = sheet.get(f"{DOCUMENT_REL_NS}id")
                    target = relationship_targets.get(relationship_id)
                    if not target:
                        raise ValueError(
                            f"XLSX sheet {sheet_name!r} has no worksheet relationship."
                        )

                    if target.startswith("/"):
                        worksheet_path = posixpath.normpath(target.lstrip("/"))
                    else:
                        worksheet_path = posixpath.normpath(
                            posixpath.join("xl", target)
                        )
                    if worksheet_path not in names:
                        raise ValueError(
                            f"XLSX worksheet part is missing: {worksheet_path}"
                        )

                    worksheet = ET.fromstring(archive.read(worksheet_path))
                    rows = self._xlsx_rows(worksheet, shared_strings)
                    sheets.extend(f"## Sheet: {sheet_name}\n{row}" for row in rows)

                if not sheets:
                    raise ValueError("XLSX workbook contains no data.")
                return sheets
        except zipfile.BadZipFile as error:
            raise ValueError("Invalid XLSX file: not a valid Office document.") from error
        except KeyError as error:
            raise ValueError(
                f"XLSX file is missing a required part: {error.args[0]}."
            ) from error
        except ET.ParseError as error:
            raise ValueError("XLSX workbook contains malformed XML.") from error

    @staticmethod
    def _xlsx_shared_strings(
        archive: zipfile.ZipFile,
        names: set[str],
    ) -> list[str]:
        if "xl/sharedStrings.xml" not in names:
            return []

        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        return [
            "".join(node.text or "" for node in item.iter(f"{SHEET_NS}t"))
            for item in root.findall(f"{SHEET_NS}si")
        ]

    @staticmethod
    def _xlsx_rows(
        worksheet: ET.Element,
        shared_strings: list[str],
    ) -> list[str]:
        output = []
        headers: dict[str, str] = {}
        for row in worksheet.findall(f".//{SHEET_NS}row"):
            cells = []
            for cell in row.findall(f"{SHEET_NS}c"):
                reference = cell.get("r", "cell")
                value_element = cell.find(f"{SHEET_NS}v")
                value = value_element.text if value_element is not None else ""
                cell_type = cell.get("t")

                if cell_type == "s" and value:
                    try:
                        value = shared_strings[int(value)]
                    except (ValueError, IndexError) as error:
                        raise ValueError(
                            f"XLSX cell {reference} has an invalid shared-string index."
                        ) from error
                elif cell_type == "inlineStr":
                    inline_string = cell.find(f"{SHEET_NS}is")
                    value = (
                        "".join(
                            node.text or ""
                            for node in inline_string.iter(f"{SHEET_NS}t")
                        )
                        if inline_string is not None
                        else ""
                    )
                elif cell_type == "b":
                    value = "TRUE" if value == "1" else "FALSE"

                formula = cell.find(f"{SHEET_NS}f")
                if formula is not None and formula.text:
                    formula_text = f"={formula.text}"
                    value = (
                        f"{value} (formula: {formula_text})"
                        if value
                        else formula_text
                    )

                value = (value or "").strip()
                if value:  # styled but empty cells would only add noise
                    cells.append((re.sub(r"\d", "", reference), reference, value))

            if not cells:
                continue
            # use the column title as the label once the header row is known
            line = "\n".join(
                f"{headers.get(column, reference)}: {value}"
                for column, reference, value in cells
            )
            # this line is a heading, so every piece of a long row repeats it
            title = [f"Row {row.get('r', '?')}"]
            for column, _, value in cells:
                header = headers.get(column, "")
                if re.search(r"^tc ?(#|id|no)|test case|scenario|jira title", header, re.I):
                    title.append(f"{header}: {' '.join(value.split())[:150]}")
            output.append(f"## {' | '.join(title[:3])}\n{line}")
            if not headers and len(cells) >= 3:
                headers = {c: " ".join(v.split())[:40] for c, _, v in cells}
        return output
