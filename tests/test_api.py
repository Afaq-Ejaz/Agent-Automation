import logging
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import answers
import main
import sheet
from ai import AIError
from answers import Check, Draft, Quote, Understood
from conversations import delete_customer
from database import Conversation, open_database
from fakes import FakeEmbedder, FakeWriter
from ingest import ingest_document
from limits import VisitorLimit

client = TestClient(main.app)
QUESTION = {"question": "What does a lesson cost?"}
DRAFT = Draft(
    answered=True,
    answer="A lesson costs $45.",
    quotes=[Quote(passage=1, quote="A lesson costs $45")],
)


@pytest.fixture
def support(tmp_path, monkeypatch):
    """The API with a real database file, and fakes in place of Gemini."""
    # Requests run in another thread, which would not see an in-memory database.
    sessions = open_database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    ingest_document(
        sessions, FakeEmbedder(), "fees.md", b"# Fees\n\n## Lessons\n\nA lesson costs $45."
    )
    question = Understood(intent="question", question=QUESTION["question"])
    writer = FakeWriter(question, DRAFT, Check(supported=True, problem=""))
    support = main.Support(sessions, FakeEmbedder(), writer, VisitorLimit([(100, 60)]), 100)
    monkeypatch.setattr(main, "support", lambda: support)
    monkeypatch.setattr(answers, "MIN_SCORE", 0.2)
    return support


def ask(body=QUESTION):
    response = client.post("/chat", json=body)
    assert response.status_code == 200
    return response.json()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_chat_page_is_served():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "AI assistant" in response.text and "Leave your details" in response.text


def test_answer_comes_with_its_source(support):
    body = ask()
    assert len(body.pop("conversation_id")) > 20  # too long to guess
    assert body == {
        "status": "answered",
        "answer": "A lesson costs $45.",
        "sources": [{"document": "Fees", "heading": "Lessons", "passage": "A lesson costs $45."}],
    }


def test_unsupported_question_is_declined_without_sources(support):
    body = ask({"question": "Zebra xylophone quantum?"})
    assert (body["status"], body["sources"]) == ("no_answer", [])
    assert "person" in body["answer"]


def test_earlier_messages_are_used(support):
    first = ask({"question": "Tell me about lessons"})["conversation_id"]
    assert ask({"question": "And the price?", "conversation_id": first})["status"] == "answered"
    assert "Tell me about lessons" in support.writer.calls[-3][1]


@pytest.mark.parametrize("error", [AIError("free limit reached"), RuntimeError("bug")])
def test_failure_gets_a_friendly_reply_and_is_recorded(support, caplog, error):
    support.writer.replies, support.writer.error = {}, error
    with caplog.at_level(logging.ERROR):
        body = ask()
    assert (body["status"], body["sources"]) == ("unavailable", [])
    assert "person" in body["answer"] and str(error) not in body["answer"]
    assert str(error) in caplog.text


def test_missing_key_still_gets_a_reply(monkeypatch):
    def broken():
        raise AIError("GEMINI_API_KEY is empty")

    monkeypatch.setattr(main, "support", broken)
    assert ask()["status"] == "unavailable"


def test_first_requests_at_the_same_time_share_one_visitor_count(monkeypatch):
    def connect():
        time.sleep(0.05)
        return object()

    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setattr(main, "connect_for_chat", connect)
    main._build_support.cache_clear()
    try:
        with ThreadPoolExecutor(4) as pool:
            built = list(pool.map(lambda _: main.support(), range(4)))
    finally:
        main._build_support.cache_clear()
    assert len({id(service.visitors) for service in built}) == 1


def test_visitor_over_the_limit_does_not_reach_the_ai(support):
    support.visitors = VisitorLimit([(1, 60)])
    assert ask()["status"] == "answered"
    calls = len(support.writer.calls)
    assert ask()["status"] == "limited"
    assert len(support.writer.calls) == calls


def test_daily_limit_covers_everyone(support):
    support.daily_limit = 1
    assert ask()["status"] == "answered"
    body = ask()
    assert body["status"] == "limited" and "person" in body["answer"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "   "},
        {"question": "a" * 1001},
    ],
)
def test_invalid_request_is_rejected(body):
    assert client.post("/chat", json=body).status_code == 422


DECLINED = {"question": "Zebra xylophone quantum?"}
JANE = {"name": "Jane", "email": "jane@example.com"}


def say(question, conversation_id):
    return ask({"question": question, "conversation_id": conversation_id})


def saved(support, conversation_id):
    with support.sessions() as session:
        messages = session.get(Conversation, conversation_id).messages
        return [(m.role, m.status, m.text) for m in messages]


def test_details_reach_the_owners_sheet_while_the_site_runs(support, monkeypatch):
    received = queue.Queue()
    monkeypatch.setenv("SHEET_URL", "https://script.google.com/macros/s/test/exec")
    monkeypatch.setenv("SHEET_SECRET", "a-long-enough-secret")
    monkeypatch.setattr(sheet, "poster", lambda url, secret: received.put)
    with TestClient(main.app) as running:
        running.post("/contact", json=JANE)
        assert received.get(timeout=5)["name"] == "Jane"
    assert "google-sheet" not in [thread.name for thread in threading.enumerate()]


def test_second_decline_hands_over_and_the_ai_stops(support):
    support.writer.replies[Understood] = [Understood(intent="question", question="")]
    first = ask(DECLINED)
    second = say("Zebra again?", first["conversation_id"])
    assert (first["status"], second["status"]) == ("no_answer", "escalated")
    assert "Nobody has replied yet" in second["answer"] and "only to reply" in second["answer"]

    calls = len(support.writer.calls)
    assert say(QUESTION["question"], first["conversation_id"])["status"] == "escalated"
    assert len(support.writer.calls) == calls
    assert saved(support, first["conversation_id"])[-2][2] == QUESTION["question"]


def test_message_is_saved_even_if_the_ai_fails(support):
    support.writer.replies, support.writer.error = {}, AIError("down")
    messages = saved(support, ask()["conversation_id"])
    assert [(role, status) for role, status, _ in messages] == [
        ("customer", None),
        ("assistant", "unavailable"),
    ]


def test_conversation_continues_after_a_restart(support):
    support.writer.replies[Understood] = [Understood(intent="question", question="")]
    first = ask(DECLINED)["conversation_id"]
    support.sessions = open_database(str(support.sessions.kw["bind"].url))
    assert say(DECLINED["question"], first)["status"] == "escalated"


def test_unknown_conversation_starts_a_new_one(support):
    assert ask({**QUESTION, "conversation_id": "deleted"})["conversation_id"] != "deleted"


def test_details_can_be_left_at_any_time_even_at_the_question_limit(support):
    support.visitors = VisitorLimit([(1, 60)])
    ask()
    body = client.post("/contact", json=JANE).json()
    assert body["status"] == "escalated" and "nobody has" in body["answer"]
    assert client.post("/contact", json=JANE).status_code == 429


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Jane"},
        {"name": " ", "email": "jane@example.com"},
        {"name": "Jane", "email": "jane"},
        {"name": "Jane", "phone": "call me"},
    ],
)
def test_details_without_a_way_to_reply_are_rejected(body):
    assert client.post("/contact", json=body).status_code == 422


def test_contact_details_never_reach_the_ai(support):
    first = say("I am at jane@example.com or +1 (555) 010-9999, what is $45 for?", None)
    say("And the price?", first["conversation_id"])
    client.post("/contact", json={**JANE, "conversation_id": first["conversation_id"]})
    say("My number is 555 010 9999", first["conversation_id"])
    sent = " ".join(text for _, text in support.writer.calls)
    assert "$45" in sent and "[email]" in sent
    assert "jane@" not in sent and "9999" not in sent


@pytest.mark.parametrize("who", ["JANE@example.com", "555-010-9999", "id"])
def test_owner_can_delete_a_customers_data(support, who):
    jane = say("Call me on 555 010 9999", None)["conversation_id"]
    client.post("/contact", json={**JANE, "conversation_id": jane})
    other = ask()["conversation_id"]
    assert delete_customer(support.sessions, "a") == 0
    assert delete_customer(support.sessions, jane if who == "id" else who) == 1
    with support.sessions() as session:
        assert session.get(Conversation, jane) is None
    assert len(saved(support, other)) == 2
