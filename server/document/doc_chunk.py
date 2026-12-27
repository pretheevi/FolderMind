import re

from document.code_sections import is_code, is_definition


class DocumentChunker:
    """Structure-aware + recursive chunking.

    1. Structure: DocLoader returns the file's natural sections
       (heading section, PDF page, table row, JSON item, XML element).
    2. Recursive: a section over `size` is split by paragraph, then line,
       then sentence, then word, and only as a last resort by character.
    """

    SEPARATORS = [
        r"(?<=\n\n)",          # paragraphs
        r"(?<=\n)",            # lines
        r"(?<=[.!?])(?=\s)",   # sentences
        r"(?=\s)",             # words
    ]
    HEADING = re.compile(r"#{1,6} [^\n]*")

    def __init__(self, size: int = 500, overlap: int = 50, row_size: int = 1500):
        if not 0 <= overlap < size:
            raise ValueError("overlap must be 0 or more and smaller than size")
        self.size = size
        self.overlap = overlap
        self.row_size = row_size  # bigger, to keep a spreadsheet row together

    def chunk_document(self, sections: list[str], filename: str) -> list[str]:
        sections = [s.strip() for s in sections if s.strip()]
        if is_code(filename):
            return [f"File: {filename}\n\n{chunk}"
                    for section in sections for chunk in self._split_code(section)]
        return [
            f"File: {filename}\n\n{chunk}"
            for section in self._attach_lone_headings(sections)
            for chunk in self._split_section(section)
        ]

    def _attach_lone_headings(self, sections: list[str]) -> list[str]:
        """A heading with no text of its own joins the section below it."""
        result, pending = [], ""
        for section in sections:
            section = pending + section
            if all(self.HEADING.fullmatch(line) for line in section.split("\n") if line):
                pending = section + "\n"
            else:
                result.append(section)
                pending = ""
        if pending:
            result.append(pending.strip())
        return result

    def _split_section(self, section: str) -> list[str]:
        """Split one section, repeating its heading on every chunk."""
        size = self.row_size if section.startswith(("## Sheet: ", "## Postman: ")) else self.size
        if len(section) <= size:
            return [section]
        lines = section.split("\n")
        count = 0
        while count < len(lines) and self.HEADING.fullmatch(lines[count]):
            count += 1
        heading = "\n".join(lines[:count])
        room = size - len(heading) - 1
        if not count or room < size // 2:
            return self._split(section, size)
        body = "\n".join(lines[count:]).strip()
        return [f"{heading}\n{chunk}" for chunk in self._split(body, room)]

    def _split_code(self, section: str) -> list[str]:
        """Split a long function or class, repeating its first line on every chunk."""
        if len(section) <= self.row_size:
            return [section]
        first, _, body = section.partition("\n")
        if not body or len(first) > 200 or not is_definition(first):
            return self._split(section, self.row_size)
        return [f"{first}\n{chunk}" for chunk in self._split(body, self.row_size - len(first) - 1)]

    def _split(self, text: str, size: int) -> list[str]:
        """Pack the recursive pieces into chunks, overlapping whole sentences."""
        chunks, current = [], ""
        for piece in self._pieces(text, size, 0):
            if current and len(current) + len(piece) > size:
                chunks.append(current.strip())
                tail = self._tail(current)
                current = tail if len(tail) + len(piece) <= size else ""
            current += piece
        chunks.append(current.strip())
        return [chunk for chunk in chunks if chunk]

    def _pieces(self, text: str, size: int, level: int) -> list[str]:
        """Break text into parts no longer than `size`, biggest breaks first."""
        if len(text) <= size:
            return [text]
        if level == len(self.SEPARATORS):
            return [text[i:i + size] for i in range(0, len(text), size)]
        return [
            piece
            for part in re.split(self.SEPARATORS[level], text) if part
            for piece in self._pieces(part, size, level + 1)
        ]

    def _tail(self, chunk: str) -> str:
        """The last whole sentences of a chunk that fit within `overlap`."""
        tail = ""
        for sentence in reversed(re.split(self.SEPARATORS[2], chunk)):
            if len(sentence) + len(tail) > self.overlap:
                break
            tail = sentence + tail
        return tail.lstrip()
