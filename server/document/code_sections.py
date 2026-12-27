"""Divides source code at its top-level definitions, so each function or class is a
chunk of its own. An edit then changes only the chunks it touches. There are no line
numbers in the text, because one new line would change every chunk below it."""
import re

# formats that DocLoader reads in their own way; every other text file is code
DOCUMENT_TYPES = {".txt", ".md", ".html", ".pdf", ".csv", ".json", ".xml", ".docx", ".xlsx"}

_WORDS = (r"(?:export|default|public|private|protected|internal|static|abstract|final|async|"
          r"pub(?:\([^)]*\))?|unsafe|open|data|sealed|override|inline|virtual|partial|declare)\s+")
_DEFINITION = re.compile(
    rf"(?:{_WORDS})*(?:"
    r"(?:def|class|function\*?|func|fun|fn|interface|enum|struct|trait|impl|module|namespace|"
    r"record|object|protocol|extension|mixin|sub)\b"
    r"|(?:type|const|let|var|val)\s.*(?:=>|\bfunction\b|[({\[]\s*$)"
    r"|(?i:create\s+(?:or\s+replace\s+)?(?:temp(?:orary)?\s+)?"
    r"(?:table|view|function|procedure|trigger|type)\b)"
    r"|<(?:script|template|style)\b"
    r"|[\w-]+\s*\(\)\s*\{)"  # a shell function
)
_LEADS_IN = ("#", "//", "/*", "*", "@", "--", "[")  # comments and decorators above one
SMALL = 300  # definitions this short share a chunk


def is_code(filename: str) -> bool:
    dot = filename.rfind(".")
    return dot < 0 or filename[dot:].lower() not in DOCUMENT_TYPES


def is_definition(line: str) -> bool:
    return bool(_DEFINITION.match(line))


def split_code(text: str) -> list[str]:
    """The code before the first definition, then one section for each definition
    with the comments and decorators right above it."""
    lines = text.split("\n")
    starts = [0]
    for number, line in enumerate(lines):
        if not is_definition(line):
            continue
        while number > starts[-1] and lines[number - 1].strip().startswith(_LEADS_IN):
            number -= 1
        if number > starts[-1]:
            starts.append(number)
    sections = []
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        section = "\n".join(lines[start:end]).strip("\n")
        if sections and len(sections[-1]) + len(section) < SMALL:
            sections[-1] += "\n\n" + section
        elif section.strip():
            sections.append(section)
    return sections
