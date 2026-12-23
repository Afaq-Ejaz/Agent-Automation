"""Measures how often search finds the right document for the test questions.

    .venv\\Scripts\\python evaluation\\score_search.py

Questions marked "held_out" are left alone until the final test in Milestone 8.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

import settings  # noqa: E402
from ai import AIError, GeminiEmbedder  # noqa: E402
from database import open_database  # noqa: E402
from search import search_many  # noqa: E402


def score(questions, results):
    """Return how many questions have the right document first, in the top 3, and the misses."""
    first = top3 = 0
    misses = []
    for question, found in zip(questions, results, strict=True):
        names = [result.document for result in found[:3]]
        first += bool(names) and names[0] in question["documents"]
        if set(names) & set(question["documents"]):
            top3 += 1
        else:
            misses.append((question["question"], names))
    return first, top3, misses


def main() -> int:
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    tuning = [q for q in questions if q["set"] == "tuning" and q["type"] != "follow_up"]
    try:
        results = search_many(
            open_database(settings.database_url()), GeminiEmbedder(), [q["question"] for q in tuning]
        )
    except AIError as error:
        print(f"Stopped: {error}")
        return 1
    if not any(results):
        print("Stopped: no documents loaded. Run backend\\ingest.py first.")
        return 1

    pairs = [(q, r) for q, r in zip(tuning, results) if q["type"] == "answerable"]
    first, top3, misses = score([q for q, _ in pairs], [r for _, r in pairs])
    print(f"Right document first:    {first} of {len(pairs)}")
    print(f"Right document in top 3: {top3} of {len(pairs)} ({top3 / len(pairs):.0%})")
    for question, names in misses:
        print(f"  missed: {question} -> {names}")

    print("\nBest score per question (helps choose the cutoff in Milestone 3)")
    for question, found in sorted(zip(tuning, results), key=lambda pair: -pair[1][0].score):
        print(f"  {found[0].score:.3f}  {question['type']:<12}  {question['question'][:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
