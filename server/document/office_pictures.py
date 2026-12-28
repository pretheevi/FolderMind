"""Finds the pictures inside Word and Excel files, and where each one stands.

They are stored whole inside the file, so nothing has to be drawn. Pictures that
are only linked are never fetched, and those in page headers are left out.
"""
import hashlib
import io
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass

from document.doc_loader import HEADING, PACKAGE_REL_NS, DocLoader
from document.picture import EMBEDDED_FORMATS, PictureSearchUnavailable, open_picture

SMALLEST = 32  # pixels; less is an icon or a line
LARGEST_BYTES = 50 * 1024 * 1024  # unpacked; a small file can hold a huge one
NOT_CROPPED = (0.0, 0.0, 0.0, 0.0)


@dataclass
class Found:
    number: int
    picture: object
    place: dict  # columns of the pictures table
    title: str  # the headings that belong above its words


def _name(element: ET.Element) -> str:
    """The tag without its namespace, which differs between versions of Office."""
    return element.tag.rpartition("}")[2]


def _attribute(element: ET.Element, name: str) -> str | None:
    """An attribute that points at another part of the file, such as r:embed."""
    return next((v for key, v in element.items() if key.endswith("}" + name)), None)


def _used(element: ET.Element) -> Iterator[tuple[str, tuple]]:
    """The relationship id and crop of every picture in an element, in order."""
    name = _name(element)
    if name == "Fallback":  # the same content again, for older programs
        return
    if name == "blipFill":
        parts = {_name(child): child for child in element}
        target = _attribute(parts["blip"], "embed") if "blip" in parts else None
        if target:
            crop = parts.get("srcRect")
            yield target, NOT_CROPPED if crop is None else tuple(
                max(0.0, int(crop.get(side, "0").rstrip("%")) / 100_000) for side in "ltrb")
        return
    if name == "imagedata" and _attribute(element, "id"):  # Word 2007 and older
        yield _attribute(element, "id"), NOT_CROPPED
    for child in element:
        yield from _used(child)


def _targets(archive: zipfile.ZipFile, part: str, kind: str) -> dict[str, str]:
    """The parts that `part` points at, by relationship id."""
    folder, name = posixpath.split(part)
    path = f"{folder}/_rels/{name}.rels"
    if path not in archive.namelist():
        return {}
    return {
        r.get("Id"): posixpath.normpath(posixpath.join("/" + folder, r.get("Target", ""))).lstrip("/")
        for r in ET.fromstring(archive.read(path)).findall(f"{PACKAGE_REL_NS}Relationship")
        if r.get("TargetMode") != "External" and r.get("Type", "").endswith("/" + kind)
    }


def _in_word(archive: zipfile.ZipFile, path: str) -> Iterator[tuple]:
    sections, elements = DocLoader(path).word_sections()
    targets = _targets(archive, "word/document.xml", "image")
    number = 0
    for text, inside in zip(sections, elements):
        number += bool(text.strip())  # as load_sections counts them
        line = text.strip().split("\n", 1)[0]
        title = line if HEADING.fullmatch(line) else ""
        place = {"section_number": number, "heading": title.lstrip("#").strip() or None}
        for element in inside:
            for target, crop in _used(element):
                yield targets.get(target), crop, place, title


def _in_excel(archive: zipfile.ZipFile, path: str, titles: dict[tuple, str]) -> Iterator[tuple]:
    for sheet, _, part in DocLoader(path).worksheet_parts(archive):
        for drawing in _targets(archive, part, "drawing").values():
            targets = _targets(archive, drawing, "image")
            for anchor in ET.fromstring(archive.read(drawing)):
                # the cell under its top left corner, counted from 0
                corner = next((e for e in anchor.iter() if _name(e) == "from"), None)
                row = 1 if corner is None else next(
                    int(e.text) + 1 for e in corner if _name(e) == "row")
                title = titles.get((sheet, row)) or f"## Sheet: {sheet}\n## Row {row}"
                for target, crop in _used(anchor):
                    yield targets.get(target), crop, {"sheet_name": sheet, "row_number": row}, title


def office_pictures(path: str, titles: dict[tuple, str] | None = None) -> Iterator[Found]:
    """Every picture once, where it is used first. `titles` holds the first lines of
    known Excel rows by (sheet, row). Raises ValueError when the file cannot be read."""
    seen = set()
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            used = (_in_excel(archive, path, titles or {}) if path.lower().endswith(".xlsx")
                    else _in_word(archive, path))
            for part, crop, place, title in used:
                if part not in names or archive.getinfo(part).file_size > LARGEST_BYTES:
                    continue
                data = archive.read(part)
                key = (hashlib.sha1(data).digest(), crop)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    picture = open_picture(io.BytesIO(data), EMBEDDED_FORMATS)
                except PictureSearchUnavailable:
                    raise
                except ValueError:
                    continue  # such as a drawing in the EMF format
                left, top, right, bottom = crop
                box = (round(left * picture.width), round(top * picture.height),
                       round((1 - right) * picture.width), round((1 - bottom) * picture.height))
                if min(box[2] - box[0], box[3] - box[1]) >= SMALLEST:
                    yield Found(len(seen), picture.crop(box), place, title)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, StopIteration, RuntimeError) as error:
        raise ValueError("Could not read the pictures in this file.") from error


def has_pictures(path: str) -> bool:
    return any(True for _ in office_pictures(path))
