"""Answers the test questions with the real AI, and shows the results for a person to judge.

    .venv\\Scripts\\python evaluation\\score_answers.py

Add question numbers to try only those. All of them take about four minutes, because the free
limit is 15 requests a minute. Questions marked "held_out" are left alone until the final test
in Milestone 8.
"""

import json
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

import answers  # noqa: E402
import settings  # noqa: E402
from ai import AIError, GeminiEmbedder, GeminiWriter, connect_for_chat  # noqa: E402
from answers import Message, answer_question  # noqa: E402
from database import open_database  # noqa: E402

AT_ONCE = 4
A_MINUTE = 14


class PacedWriter:
    """Waits when needed, to stay under the free limit on requests a minute."""

    def __init__(self, writer):
        self._writer, self._sent, self._lock = writer, deque(maxlen=A_MINUTE), threading.Lock()

    def generate(self, *args):
        with self._lock:
            if len(self._sent) == A_MINUTE:
                time.sleep(max(0, self._sent[0] + 61 - time.monotonic()))
            self._sent.append(time.monotonic())
        try:
            return self._writer.generate(*args)
        except AIError as error:
            if "PerMinute" not in str(error):
                raise
            time.sleep(60)  # an earlier run used up this minute
            return self._writer.generate(*args)


def earlier_messages(question) -> list[Message]:
    """The history alternates between the customer and the assistant, customer first."""
    roles = ("customer", "assistant")
    return [
        Message(role=roles[i % 2], text=text) for i, text in enumerate(question.get("history", []))
    ]


def main() -> int:
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    chosen = {int(number) for number in sys.argv[1:]}
    questions = [
        q for q in questions if q["set"] == "tuning" and (not chosen or q["id"] in chosen)
    ]
    if not questions:
        print("Stopped: none of those are tuning questions.")
        return 1
    answers.TIME_LIMIT = 300  # waiting for the limit is not the service being slow
    sessions = open_database(settings.database_url())
    client = connect_for_chat()
    embedder, writer = GeminiEmbedder(client), PacedWriter(GeminiWriter(client))

    def run(question):
        try:
            reply = answer_question(
                sessions, embedder, writer, question["question"], earlier_messages(question)
            )
            result = reply.status, reply.answer if reply.status == "answered" else reply.reason
        except AIError as error:
            result = "unavailable", str(error)
        return result

    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = list(pool.map(run, questions))

    for question, (status, text) in zip(questions, results):
        print(f"\n{question['id']}. [{question['type']}] {question['question']}")
        print(f"   expected: {question['expected']}")
        print(f"   {status}: {text}")

    print()
    for kind in dict.fromkeys(q["type"] for q in questions):
        statuses = [r[0] for q, r in zip(questions, results) if q["type"] == kind]
        print(f"{kind:<13} answered {statuses.count('answered')} of {len(statuses)}")
    failed = sum(status == "unavailable" for status, _ in results)
    print(f"{'failed':<13} {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
