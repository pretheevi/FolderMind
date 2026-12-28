"""Looks at the pages of a PDF, to find scanned pages and the pictures on the others.

Pages are drawn first and pictures are cut out of that, so each one looks as it does
to a reader: turned, masked, or put together from strips as many scanners do.
"""
import hashlib
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field

from document.picture import SETUP, PictureSearchUnavailable

DPI = 200  # enough to read small print
LONGEST_SIDE = 3000  # pixels, for posters and plans
SMALLEST = 100  # pixels, half an inch; less is an icon or a line
WHOLE_PAGE = 0.8  # of the page; a picture this large is a scan or a background
TOUCHING = 4  # pixels between the strips of one picture

_lock = threading.Lock()  # PDFium may only be used by one thread at a time


@dataclass
class Page:
    number: int
    text_length: int  # characters that need no reading from the picture
    picture: object  # the whole page
    blank: bool
    covered: bool = False  # by one picture
    boxes: list[tuple[tuple[int, int, int, int], str]] = field(default_factory=list)  # and a hash


def _join(boxes: list[tuple[tuple, str]]) -> list[tuple[tuple, str]]:
    """Boxes that touch or overlap become one."""
    joined = []
    for box, name in boxes:
        apart = []
        for other, other_name in joined:
            if (box[0] <= other[2] + TOUCHING and other[0] <= box[2] + TOUCHING
                    and box[1] <= other[3] + TOUCHING and other[1] <= box[3] + TOUCHING):
                box = (min(box[0], other[0]), min(box[1], other[1]),
                       max(box[2], other[2]), max(box[3], other[3]))
                name = hashlib.sha1((other_name + name).encode()).hexdigest()
            else:
                apart.append((other, other_name))
        joined = [*apart, (box, name)]
    return joined if len(joined) == len(boxes) else _join(joined)


def _look(page, number: int, scale: float) -> Page:
    import pypdfium2.raw as raw

    text = page.get_textpage()
    try:
        length = len("".join(text.get_text_bounded().split()))
    finally:
        text.close()
    scale = min(scale, LONGEST_SIDE / max(page.get_size()))
    bitmap = page.render(scale=scale)
    try:
        picture = bitmap.to_pil().convert("RGB")  # a copy, so the bitmap can go
        place = bitmap.get_posconv(page)
        boxes = []
        for item in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=5):
            left, bottom, right, top = item.get_bounds()
            corners = [place.to_bitmap(left, bottom), place.to_bitmap(right, top)]
            across, down = sorted(c[0] for c in corners), sorted(c[1] for c in corners)
            box = (max(0, across[0]), max(0, down[0]),
                   min(picture.width, across[1]), min(picture.height, down[1]))
            if box[0] < box[2] and box[1] < box[3]:
                boxes.append((box, hashlib.sha1(bytes(item.get_data())).hexdigest()))
    finally:
        bitmap.close()
    seen = Page(number, length, picture, all(high - low < 8 for low, high in picture.getextrema()))
    for box, name in _join(boxes):
        width, height = box[2] - box[0], box[3] - box[1]
        if width * height >= WHOLE_PAGE * picture.width * picture.height:
            seen.covered = True
        elif min(width, height) >= SMALLEST:
            seen.boxes.append((box, name))
    return seen


def look_at_pages(path: str, dpi: int = DPI) -> Iterator[Page]:
    """Every page in turn. Raises ValueError when the PDF cannot be opened."""
    try:
        import pypdfium2
    except ImportError as error:
        raise PictureSearchUnavailable(SETUP) from error
    with _lock:
        try:
            pdf = pypdfium2.PdfDocument(path)
        except pypdfium2.PdfiumError as error:
            raise ValueError("Could not read this PDF file.") from error
        count = len(pdf)
    try:
        for index in range(count):
            with _lock:
                page = pdf[index]
                try:
                    seen = _look(page, index + 1, dpi / 72)
                finally:
                    page.close()
            yield seen
    finally:
        with _lock:
            pdf.close()


def shows_something(path: str) -> bool:
    """Whether any page is not blank."""
    return any(not page.blank for page in look_at_pages(path, dpi=20))
