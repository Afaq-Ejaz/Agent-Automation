"""Loads documents into the database.

    .venv\\Scripts\\python backend\\ingest.py

makes the database match the knowledge_base folder: new and changed files are added,
and documents whose file is gone are removed.
"""

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from sqlalchemy import select

import settings
from ai import AIError, GeminiEmbedder
from database import Document, Passage, open_database
from documents import SUPPORTED, DocumentError, read_document, split_document


@dataclass
class Report:
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


def ingest_document(sessions, embedder, name: str, data: bytes) -> bool:
    """Add a document, or replace its old version. Returns False if nothing changed."""
    if len(name) > 255:
        raise DocumentError("Use a shorter file name.")
    text = read_document(name, data)
    title, sections = split_document(name, text)
    title = title[:255]
    if not sections:
        raise DocumentError(f"{name}: it has headings but no text under them.")
    # Taken from the passages, not the file, so better reading or splitting also counts as a change.
    content = [embedder.name, title, [(s.heading, s.text) for s in sections]]
    fingerprint = hashlib.sha256(json.dumps(content).encode()).hexdigest()
    with sessions() as session:
        old = session.scalar(select(Document).where(Document.name == name))
        if old and old.fingerprint == fingerprint:
            return False

    # Embed before touching the database, so a failure leaves the old version in place.
    vectors = embedder.embed_documents([(f"{title} - {s.heading}", s.text) for s in sections])

    with sessions.begin() as session:
        old = session.scalar(select(Document).where(Document.name == name))
        if old:
            session.delete(old)
            session.flush()
        session.add(
            Document(
                name=name,
                title=title,
                fingerprint=fingerprint,
                passages=[
                    Passage(position=i, heading=s.heading, text=s.text, embedding=_to_bytes(vector))
                    for i, (s, vector) in enumerate(zip(sections, vectors, strict=True))
                ],
            )
        )
    return True


def delete_document(sessions, name: str) -> bool:
    with sessions.begin() as session:
        document = session.scalar(select(Document).where(Document.name == name))
        if document:
            session.delete(document)
        return document is not None


def ingest_folder(sessions, embedder, folder: Path) -> Report:
    files = sorted(
        path
        for path in Path(folder).glob("*")
        if path.suffix.lower() in SUPPORTED and not _is_temporary(path)
    )
    if not files:
        # Most likely a wrong path. Carrying on would delete every document.
        raise DocumentError(f"No documents found in {folder}.")
    report = Report(skipped=_not_loaded(Path(folder)))

    # Remove first: if the AI fails below, customers must not get a withdrawn document.
    with sessions() as session:
        stored = session.scalars(select(Document.name).order_by(Document.name)).all()
    for name in stored:
        if name not in {path.name for path in files}:
            delete_document(sessions, name)
            report.removed.append(name)

    for path in files:
        try:
            changed = ingest_document(sessions, embedder, path.name, path.read_bytes())
            (report.updated if changed else report.unchanged).append(path.name)
        except DocumentError as error:
            report.failed[path.name] = str(error)
    return report


def _is_temporary(path: Path) -> bool:
    """Hidden files, and the ~$ files Word makes while a document is open."""
    return path.name.startswith((".", "~$"))


def _not_loaded(folder: Path) -> list[str]:
    """Files the owner may expect to be loaded: wrong type, or inside a subfolder."""
    return sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.is_file()
        and not _is_temporary(path)
        and (path.parent != folder or path.suffix.lower() not in SUPPORTED)
    )


def _to_bytes(vector) -> bytes:
    """Scale to length 1, so comparing two embeddings is a single multiplication."""
    array = np.asarray(vector, dtype=np.float32)
    return (array / np.linalg.norm(array)).tobytes()


def main() -> int:
    if not settings.database_url().startswith("sqlite"):
        # It would delete every document that the owner uploaded there.
        print("Stopped: this is only for the laptop. Online, use the /admin page.")
        return 1
    try:
        report = ingest_folder(
            open_database(settings.database_url()), GeminiEmbedder(), settings.KNOWLEDGE_BASE
        )
    except (AIError, DocumentError) as error:
        print(f"Stopped: {error}")
        print("Documents not reached yet keep their old version. Run this again to finish.")
        return 1
    for label in ("updated", "unchanged", "removed"):
        names = getattr(report, label)
        print(f"{label:>9}: {len(names)}  {', '.join(names)}")
    for message in report.failed.values():
        print(f"   failed: {message}")
    for name in report.skipped:
        print(f"  skipped: {name} (use {', '.join(sorted(SUPPORTED))}, not in a subfolder)")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
