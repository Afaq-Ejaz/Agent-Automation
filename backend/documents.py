"""Reads Markdown, text, Word and PDF files, and splits them into passages."""

import io
import math
import re
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import docx
from docx.table import Table
from pypdf import PdfReader

SUPPORTED = {".md", ".txt", ".docx", ".pdf"}
MAX_CHARS = 1200
MAX_HEADING_CHARS = 120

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
            text = _read_pdf(data)
        else:
            text = data.decode("utf-8-sig")
    except Exception as error:
        raise DocumentError(f"{name}: the file is damaged, locked or not readable.") from error
    if not text.strip():
        raise DocumentError(f"{name}: no text found. A scanned file needs a text version.")
    # PostgreSQL cannot store the zero character, which some PDFs contain.
    return text.replace("\r\n", "\n").replace("\0", "")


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


def _read_pdf(data: bytes) -> str:
    """A PDF does not say what is a heading, so judge by larger or bold text."""
    pages = [_pdf_lines(page) for page in PdfReader(io.BytesIO(data)).pages]
    lines = [line for page in pages for line in [*page, ("", 0, False)]]

    # The most common style is the body text. Anything clearly larger is a heading.
    styles = Counter()
    for text, size, bold in lines:
        styles[size, bold] += len(text)
    if not styles:
        return ""
    body_size, body_bold = styles.most_common(1)[0][0]
    sizes = sorted({size for text, size, _ in lines if text and size > body_size * 1.1}, reverse=True)
    # A line at the top or bottom of several pages is a page header or footer.
    edges = Counter(text for page in pages if page for text in {page[0][0], page[-1][0]})

    blocks = []  # (heading level or 0, text)
    for text, size, bold in lines:
        level = 0
        if text and edges[text] < 2:
            if size in sizes:
                level = sizes.index(size) + 1
            elif bold and not body_bold and size == body_size:
                level = len(sizes) + 1
        if level and blocks and blocks[-1][0] == level:
            blocks[-1] = (level, f"{blocks[-1][1]} {text}")  # one heading on two lines
        else:
            blocks.append((level, text))

    # A heading with nothing under it would be dropped later, so keep it as ordinary text.
    output, below = [], None
    for level, text in reversed(blocks):
        if level and (below is None or 0 < below < level or len(text) > MAX_HEADING_CHARS):
            level = 0
        output.append("#" * min(level, 6) + " " + text if level else text)
        if text:
            below = level
    return "\n".join(reversed(output)).strip()


def _pdf_lines(page) -> list[tuple[str, float, bool]]:
    """Return the page's lines, each with its text size and whether all of it is bold."""
    lines = [[]]

    def visit(text, matrix, text_matrix, font, size):
        size *= math.hypot(*matrix[2:4]) * math.hypot(*text_matrix[2:4])
        bold = "bold" in str((font or {}).get("/BaseFont", "")).lower()
        for i, part in enumerate(text.split("\n")):
            if i:
                lines.append([])
            lines[-1].append((part, round(size, 1), bold))

    page.extract_text(visitor_text=visit)
    result = []
    for line in lines:
        text = "".join(part for part, _, _ in line).strip()
        if text:
            shown = [(size, bold) for part, size, bold in line if part.strip()]
            result.append((text, min(size for size, _ in shown), all(bold for _, bold in shown)))
    return result


def split_document(name: str, text: str, max_chars: int = MAX_CHARS) -> tuple[str, list[Section]]:
    """Return the document's title and its passages, one or more per heading.

    A passage's heading includes the ones above it, such as "Group courses > Late".
    """
    title, path, lines, sections = None, [], [], []

    def close_section():
        body = "\n".join(lines).strip()
        if body:
            headings = [heading for _, heading in path]
            if len(headings) > 1 and headings[0] == title:
                headings = headings[1:]
            sections.append((" > ".join(headings), body))
        lines.clear()

    for line in text.split("\n"):
        match = re.match(r"(#{1,6})\s+(.+?)\s*#*$", line)
        if match:
            close_section()
            level, heading = len(match[1]), match[2]
            path = [above for above in path if above[0] < level] + [(level, heading)]
            title = title or heading
        else:
            lines.append(line)
    close_section()

    title = title or Path(name).stem.replace("-", " ").replace("_", " ")
    return title, [
        Section(heading or title, piece)
        for heading, body in sections
        for piece in _split_section(body, max_chars)
    ]


def _split_section(body: str, max_chars: int) -> list[str]:
    if len(body) <= max_chars:
        return [body]
    pieces = []
    for is_table, lines in groupby(body.split("\n"), key=lambda line: line.startswith("|")):
        block = "\n".join(lines).strip()
        if not block:
            continue
        first, *others = (_cut_table if is_table else _cut_text)(block, max_chars)
        if pieces and len(pieces[-1]) + 2 + len(first) <= max_chars:
            pieces[-1] += "\n\n" + first
        else:
            pieces.append(first)
        pieces += others
    return pieces


def _cut_table(table: str, max_chars: int) -> list[str]:
    """Cut between rows, and repeat the column names so that each part makes sense alone."""
    rows = table.split("\n")
    has_ruler = len(rows) > 1 and re.fullmatch(r"[|\s:-]+", rows[1])
    names = "\n".join(rows[: 2 if has_ruler else 1])
    rows = rows[2 if has_ruler else 1 :]
    if not rows or len(names) + 1 + max(map(len, rows)) > max_chars:
        return _cut_text(table, max_chars)  # a row too long to keep whole
    pieces = [names]
    for row in rows:
        if len(pieces[-1]) + 1 + len(row) > max_chars:
            pieces.append(names)
        pieces[-1] += "\n" + row
    return pieces


def _cut_text(text: str, max_chars: int) -> list[str]:
    return _cut(text, max_chars, CUTS)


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
