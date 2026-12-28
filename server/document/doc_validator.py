
import csv
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


from document.audio import AUDIO_TYPES, check_recording
from document.picture import PICTURE_TYPES, open_picture
from document.video import VIDEO_TYPES, check_video


class DocumentValidator:
    def __init__(self, file_path: str):
        self.file_path = file_path

    def validate(self) -> bool:
        extension = Path(self.file_path).suffix.lower()
        supported_extensions = {
            ".txt": self.validate_txt,
            ".md": self.validate_md,
            ".html": self.validate_html,
            ".pdf": self.validate_pdf,
            ".csv": self.validate_csv,
            ".json": self.validate_json,
            ".xml": self.validate_xml,
            ".docx": self.validate_docx,
            ".xlsx": self.validate_xlsx,
        }
        supported_extensions |= dict.fromkeys(PICTURE_TYPES, self.validate_picture)
        supported_extensions |= dict.fromkeys(AUDIO_TYPES, self.validate_recording)
        supported_extensions |= dict.fromkeys(VIDEO_TYPES, self.validate_video)
        if extension not in supported_extensions:
            raise ValueError(f"Unsupported file extension: {extension}")
        return supported_extensions[extension]()

    def _require_extension(self, expected_extension: str) -> None:
        extension = Path(self.file_path).suffix.lower()
        if extension != expected_extension:
            raise ValueError(f"File is not a {expected_extension} file.")

    def _validate_text_file(self, extension: str) -> bool:
        self._require_extension(extension)
        try:
            contents = Path(self.file_path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError(f"{extension} file must use UTF-8 encoding.") from error

        if not contents.strip():
            raise ValueError(f"{extension} file is empty.")
        return True

    def validate_picture(self) -> bool:
        open_picture(self.file_path)
        return True

    def validate_recording(self) -> bool:
        check_recording(self.file_path)
        return True

    def validate_video(self) -> bool:
        check_video(self.file_path)
        return True

    def validate_txt(self) -> bool:
        return self._validate_text_file(".txt")

    def validate_md(self) -> bool:
        return self._validate_text_file(".md")

    def validate_html(self) -> bool:
        return self._validate_text_file(".html")

    def validate_pdf(self) -> bool:
        self._require_extension(".pdf")
        with Path(self.file_path).open("rb") as file:
            if file.read(5) != b"%PDF-":
                raise ValueError("Invalid PDF file.")
        return True

    def validate_csv(self) -> bool:
        self._require_extension(".csv")

        try:
            with Path(self.file_path).open("r", encoding="utf-8-sig", newline="") as file:
                reader = csv.reader(file, strict=True)
                try:
                    headers = next(reader)
                except StopIteration:
                    raise ValueError("CSV file is empty.") from None

                if not headers or any(not header.strip() for header in headers):
                    raise ValueError("CSV must have a non-empty header for every column.")

                normalized_headers = [header.strip().casefold() for header in headers]
                if len(set(normalized_headers)) != len(normalized_headers):
                    raise ValueError("CSV column headers must be unique.")

                expected_columns = len(headers)
                for record_number, row in enumerate(reader, start=2):
                    if len(row) != expected_columns:
                        raise ValueError(
                            f"CSV record {record_number} has {len(row)} columns; "
                            f"expected {expected_columns}."
                        )
        except csv.Error as error:
            raise ValueError(f"Invalid CSV format: {error}") from error
        except UnicodeDecodeError as error:
            raise ValueError("CSV file must use UTF-8 encoding.") from error

        return True

    def validate_json(self) -> bool:
        self._require_extension(".json")
        try:
            with Path(self.file_path).open("r", encoding="utf-8-sig") as file:
                json.load(file)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid JSON at line {error.lineno}, column {error.colno}."
            ) from error
        except UnicodeDecodeError as error:
            raise ValueError("JSON file must use UTF-8 encoding.") from error
        return True

    def validate_xml(self) -> bool:
        self._require_extension(".xml")
        try:
            ET.parse(self.file_path)
        except ET.ParseError as error:
            raise ValueError(f"Invalid XML: {error}") from error
        return True

    def validate_docx(self) -> bool:
        self._require_extension(".docx")
        self._validate_ooxml_archive(
            ".docx",
            {"[Content_Types].xml", "word/document.xml"},
        )
        return True

    def validate_xlsx(self) -> bool:
        self._require_extension(".xlsx")
        self._validate_ooxml_archive(
            ".xlsx",
            {
                "[Content_Types].xml",
                "xl/workbook.xml",
                "xl/_rels/workbook.xml.rels",
            },
            require_worksheets=True,
        )
        return True

    def _validate_ooxml_archive(
        self,
        extension: str,
        required_parts: set[str],
        require_worksheets: bool = False,
    ) -> None:
        try:
            with zipfile.ZipFile(self.file_path) as archive:
                names = set(archive.namelist())
                missing_parts = required_parts - names
                if missing_parts:
                    missing = ", ".join(sorted(missing_parts))
                    raise ValueError(
                        f"Invalid {extension} file; missing required parts: {missing}."
                    )

                xml_parts = set(required_parts)
                if require_worksheets:
                    worksheet_parts = {
                        name
                        for name in names
                        if name.startswith("xl/worksheets/")
                        and "/_rels/" not in name
                        and name.endswith(".xml")
                    }
                    if not worksheet_parts:
                        raise ValueError(f"{extension} file contains no worksheets.")
                    xml_parts.update(worksheet_parts)

                for part in xml_parts:
                    ET.fromstring(archive.read(part))
        except zipfile.BadZipFile as error:
            raise ValueError(f"Invalid {extension} file: not a valid Office document.") from error
        except ET.ParseError as error:
            raise ValueError(f"Invalid {extension} file: malformed XML content.") from error
