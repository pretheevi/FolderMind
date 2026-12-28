"""Opens uploaded pictures and reads the words in them, on this computer."""
import logging
import threading
from pathlib import Path

PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
FORMATS = ("PNG", "JPEG", "WEBP", "GIF")
EMBEDDED_FORMATS = (*FORMATS, "BMP", "TIFF")  # inside Word and Excel files
MAX_PIXELS = 50_000_000  # a small file can unpack to a huge picture
LEAST_CERTAIN = 0.8  # shapes that are not text score lower
SETUP = "Picture search is not set up. Run `python -m search.pictures` in server/."


class PictureSearchUnavailable(ValueError):
    """The message is safe to show to whoever is uploading or reading."""


def is_picture(path: str) -> bool:
    return Path(path).suffix.lower() in PICTURE_TYPES


def open_picture(path, formats: tuple = FORMATS):
    """The picture, from a path or an open file, as it is meant to be seen: turned upright, and the first one
    if it moves. Raises ValueError when it is not a usable picture."""
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise PictureSearchUnavailable(SETUP) from error
    try:
        with Image.open(path, formats=formats) as picture:
            if picture.width * picture.height > MAX_PIXELS:
                raise ValueError(f"This picture has more than {MAX_PIXELS // 1_000_000} million pixels.")
            upright = ImageOps.exif_transpose(picture).convert("RGBA")
        page = Image.new("RGBA", upright.size, "white")  # behind see-through parts
        return Image.alpha_composite(page, upright).convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("This file is not a readable picture.") from error


def in_lines(found: list[tuple[list, str]]) -> str:
    """Pieces of text as (corners, text), put in reading order. Pieces at the same
    height, such as a name and its price, share a line."""
    pieces = []
    for corners, text in found:
        across, down = [float(c[0]) for c in corners], [float(c[1]) for c in corners]
        pieces.append((sum(down) / len(down), min(across), max(down) - min(down), text.strip()))
    lines = []
    for piece in sorted(pieces):
        middle, _, height, _ = piece
        if lines and middle - lines[-1][0][0] < 0.5 * min(height, lines[-1][0][2]):
            lines[-1].append(piece)
        else:
            lines.append([piece])
    return "\n".join("  ".join(p[3] for p in sorted(line, key=lambda p: p[1])) for line in lines)


def import_libraries() -> None:
    """Load the native libraries before an MCP server starts; see search/reranker.py."""
    try:
        import rapidocr  # noqa: F401
    except ImportError:
        pass  # reported when a picture is read


class WordReader:
    def __init__(self):
        self._lock = threading.Lock()  # one picture at a time, to save memory
        self._engine = None

    def load(self, download: bool = False) -> None:
        """RapidOCR downloads its models by itself, so only `download` may start it
        when they are missing."""
        if self._engine is not None:
            return
        try:
            import rapidocr
        except ImportError as error:
            raise PictureSearchUnavailable(SETUP) from error
        models = Path(rapidocr.__file__).parent / "models"
        if not download and not all(any(models.glob(f"*{kind}*.onnx")) for kind in ("det", "rec", "cls")):
            raise PictureSearchUnavailable(SETUP)
        self._engine = rapidocr.RapidOCR()
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)  # it warns when there is no text

    def read(self, picture) -> str:
        """All text in the picture, or "" if there is none."""
        import numpy

        with self._lock:
            self.load()
            # RapidOCR expects blue first
            found = self._engine(numpy.asarray(picture)[:, :, ::-1])
        if not found.txts:
            return ""
        return in_lines([
            (corners, text) for corners, text, certain in zip(found.boxes, found.txts, found.scores)
            if certain >= LEAST_CERTAIN and any(letter.isalnum() for letter in text)
        ])


word_reader = WordReader()  # shared by every request in this process
