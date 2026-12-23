import json
from pathlib import Path

from evaluation.score_search import score
from search import Result

PROJECT = Path(__file__).resolve().parent.parent
QUESTIONS = json.loads((PROJECT / "evaluation/questions.json").read_text(encoding="utf-8"))


def found(*names):
    return [Result(name, "", "", "", 0.5) for name in names]


def test_score_counts_first_place_and_top_three():
    questions = [{"question": q, "documents": ["right.md"]} for q in ("first", "third", "missed")]
    results = [found("right.md"), found("a.md", "b.md", "right.md"), found("a.md")]
    assert score(questions, results) == (1, 2, [("missed", ["a.md"])])


def test_questions_point_to_documents_that_exist():
    names = {path.name for path in (PROJECT / "knowledge_base").iterdir()}
    assert {name for q in QUESTIONS for name in q["documents"]} <= names
    assert all(q["documents"] for q in QUESTIONS if q["type"] == "answerable")


def test_twelve_questions_across_all_types_are_set_aside():
    held_out = [q for q in QUESTIONS if q["set"] == "held_out"]
    assert (len(QUESTIONS), len(held_out)) == (40, 12)
    assert {q["type"] for q in held_out} == {q["type"] for q in QUESTIONS}
