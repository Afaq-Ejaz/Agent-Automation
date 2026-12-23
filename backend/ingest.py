"""Loads documents into the database.

    .venv\\Scripts\\python backend\\ingest.py

makes the database match the knowledge_base folder: new and changed files are added,
and documents whose file is gone are removed.
"""

import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from sqlalchemy import select

import settings
from ai import AIError, GeminiEmbedder
from database import Document, Passage, open_database
from documents import MAX_CHARS, SUPPORTED, DocumentError, read_document, split_document


@dataclass
class Report:
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


def ingest_document(sessions, embedder, name: str, data: bytes) -> bool:
    """Add a document, or replace its old version. Returns False if nothing changed."""
    text = read_document(name, data)
    fingerprint = hashlib.sha256(f"{embedder.name}|{MAX_CHARS}|{text}".encode()).hexdigest()
    with sessions() as session:
        old = session.scalar(select(Document).where(Document.name == name))
        if old and old.fingerprint == fingerprint:
            return False

    title, sections = split_document(name, text)
    if not sections:
        raise DocumentError(f"{name}: it has headings but no text under them.")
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
    files = sorted(p for p in Path(folder).glob("*") if p.suffix.lower() in SUPPORTED)
    if not files:
        # Most likely a wrong path. Carrying on would delete every document.
        raise DocumentError(f"No documents found in {folder}.")
    report = Report()
    for path in files:
        try:
            changed = ingest_document(sessions, embedder, path.name, path.read_bytes())
            (report.updated if changed else report.unchanged).append(path.name)
        except DocumentError as error:
            report.failed[path.name] = str(error)

    with sessions() as session:
        stored = session.scalars(select(Document.name).order_by(Document.name)).all()
    for name in set(stored) - {path.name for path in files}:
        delete_document(sessions, name)
        report.removed.append(name)
    return report


def _to_bytes(vector) -> bytes:
    """Scale to length 1, so comparing two embeddings is a single multiplication."""
    array = np.asarray(vector, dtype=np.float32)
    return (array / np.linalg.norm(array)).tobytes()


def main() -> int:
    try:
        report = ingest_folder(
            open_database(settings.database_url()), GeminiEmbedder(), settings.KNOWLEDGE_BASE
        )
    except (AIError, DocumentError) as error:
        print(f"Stopped: {error}")
        return 1
    for label in ("updated", "unchanged", "removed"):
        names = getattr(report, label)
        print(f"{label:>9}: {len(names)}  {', '.join(names)}")
    for message in report.failed.values():
        print(f"   failed: {message}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
