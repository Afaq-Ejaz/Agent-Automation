"""Reads Markdown, text, Word and PDF files, and splits them into passages."""

import io
import re
from dataclasses import dataclass
from pathlib import Path

import docx
from docx.table import Table
from pypdf import PdfReader

SUPPORTED = {".md", ".txt", ".docx", ".pdf"}
MAX_CHARS = 1200

# Where a long section may be cut, best place first: paragraph, line, sentence, word.
CUTS = [(r"\n\n+", "\n\n"), (r"\n", "\n"), (r"(?<=[.!?]) ", " "), (r" ", " ")]


class DocumentError(Exception):
    """A document cannot be used. The message is safe to show to its owner."""


@dataclass
class Section:
    heading: str
    text: str


def read_document(name: str, data: bytes) -> str:
    """Return the text of a file, with headings marked by #."""
    kind = Path(name).suffix.lower()
    if kind not in SUPPORTED:
        raise DocumentError(f"{name}: use one of {', '.join(sorted(SUPPORTED))}.")
    try:
        if kind == ".docx":
            text = _read_word(data)
        elif kind == ".pdf":
            text = "\n\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
        else:
            text = data.decode("utf-8-sig")
    except Exception as error:
        raise DocumentError(f"{name}: the file is damaged, locked or not readable.") from error
    if not text.strip():
        raise DocumentError(f"{name}: no text found. A scanned file needs a text version.")
    return text.replace("\r\n", "\n")


def _read_word(data: bytes) -> str:
    blocks = []
    for block in docx.Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            rows = ["| " + " | ".join(c.text.strip() for c in row.cells) + " |" for row in block.rows]
            blocks.append("\n".join(rows))
        elif block.text.strip():
            style = block.style.name if block.style else ""
            level = re.fullmatch(r"Heading (\d)", style)
            marks = "#" * int(level[1]) + " " if level else "# " if style == "Title" else ""
            blocks.append(marks + block.text.strip())
    return "\n\n".join(blocks)


def split_document(name: str, text: str, max_chars: int = MAX_CHARS) -> tuple[str, list[Section]]:
    """Return the document's title and its passages, one or more per heading."""
    title, heading, lines, sections = None, None, [], []

    def close_section():
        body = "\n".join(lines).strip()
        if body:
            sections.append((heading, body))
        lines.clear()

    for line in text.split("\n"):
        match = re.match(r"#{1,6}\s+(.+?)\s*#*$", line)
        if match:
            close_section()
            heading = match[1]
            title = title or heading
        else:
            lines.append(line)
    close_section()

    title = title or Path(name).stem.replace("-", " ").replace("_", " ")
    return title, [
        Section(section_heading or title, piece)
        for section_heading, body in sections
        for piece in _cut(body, max_chars, CUTS)
    ]


def _cut(text: str, max_chars: int, cuts: list[tuple[str, str]]) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    if not cuts:
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]
    (pattern, joiner), *finer_cuts = cuts
    pieces = []
    for part in re.split(pattern, text):
        for piece in _cut(part, max_chars, finer_cuts):
            if pieces and len(pieces[-1]) + len(joiner) + len(piece) <= max_chars:
                pieces[-1] += joiner + piece
            else:
                pieces.append(piece)
    return pieces
