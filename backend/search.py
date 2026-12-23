"""Finds the passages closest in meaning to a question."""

from dataclasses import dataclass

import numpy as np
from sqlalchemy import select

from database import Document, Passage


@dataclass
class Result:
    document: str
    title: str
    heading: str
    text: str
    score: float  # 1 means the same direction, 0 means unrelated


def search(sessions, embedder, question: str, limit: int = 3) -> list[Result]:
    return search_many(sessions, embedder, [question], limit)[0]


def search_many(sessions, embedder, questions: list[str], limit: int = 3) -> list[list[Result]]:
    """Search for several questions with one call to the embedding service."""
    with sessions() as session:
        rows = session.execute(
            select(
                Document.name, Document.title, Passage.heading, Passage.text, Passage.embedding
            ).join(Passage.document).order_by(Passage.id)
        ).all()
    if not rows:
        return [[] for _ in questions]

    passages = np.stack([np.frombuffer(row.embedding, dtype=np.float32) for row in rows])
    queries = np.asarray(embedder.embed_queries(questions), dtype=np.float32)
    lengths = np.linalg.norm(queries, axis=1, keepdims=True)
    scores = (queries / np.where(lengths == 0, 1, lengths)) @ passages.T
    return [
        [
            Result(rows[i].name, rows[i].title, rows[i].heading, rows[i].text, float(row[i]))
            for i in np.argsort(-row, kind="stable")[:limit]
        ]
        for row in scores
    ]
