import pytest

import answers
from ai import AIError
from answers import Check, Draft, Message, Quote, Understood, answer_question
from fakes import FakeWriter
from ingest import ingest_document

QUESTION = "What does a lesson cost?"
GOOD = Draft(
    answered=True,
    answer="A lesson costs $45.",
    quotes=[Quote(passage=1, quote="A lesson costs $45")],
)
SUPPORTED = Check(supported=True, problem="")


@pytest.fixture(autouse=True)
def documents(sessions, embedder, monkeypatch):
    # The real cutoff suits Gemini's scores, not those of the fake embedder.
    monkeypatch.setattr(answers, "MIN_SCORE", 0.2)
    ingest_document(sessions, embedder, "fees.md", b"# Fees\n\n## Lessons\n\nA lesson costs $45.")
    ingest_document(sessions, embedder, "contact.md", b"# Contact\n\nThe office opens at ten.")


def ask(sessions, embedder, writer, question=QUESTION, history=()):
    writer.replies.setdefault(Understood, [Understood(intent="question", question="")])
    return answer_question(sessions, embedder, writer, question, list(history))


def changed(**changes):
    return GOOD.model_copy(update=changes)


def test_supported_answer_is_sent_with_its_source(sessions, embedder):
    reply = ask(sessions, embedder, FakeWriter(GOOD, SUPPORTED))
    assert (reply.status, reply.answer) == ("answered", "A lesson costs $45.")
    assert [(s.title, s.heading, s.text) for s in reply.sources] == [
        ("Fees", "Lessons", "A lesson costs $45.")
    ]


def test_passage_quoted_twice_is_one_source(sessions, embedder):
    writer = FakeWriter(changed(quotes=GOOD.quotes * 2), SUPPORTED)
    assert len(ask(sessions, embedder, writer).sources) == 1


@pytest.mark.parametrize(
    "draft, reason",
    [
        (changed(quotes=[]), "no source"),
        (changed(quotes=[Quote(passage=9, quote="A lesson costs $45")]), "source"),
        (changed(quotes=[Quote(passage=0, quote="A lesson costs $45")]), "source"),
        (changed(quotes=[Quote(passage=1, quote="A lesson costs $30")]), "quote"),
        (changed(quotes=[*GOOD.quotes, Quote(passage=1, quote="and is free")]), "quote"),
        (changed(answer="A lesson costs $30."), "$30"),
    ],
)
def test_draft_that_fails_a_check_twice_is_declined(sessions, embedder, draft, reason):
    writer = FakeWriter(draft)
    reply = ask(sessions, embedder, writer)
    assert (reply.status, reply.sources) == ("no_answer", [])
    assert reason in reply.reason
    assert draft.answer not in reply.answer
    assert [schema for schema, _ in writer.calls] == [Understood, Draft, Draft]


def test_draft_that_fails_a_check_is_corrected_once(sessions, embedder):
    writer = FakeWriter(changed(answer="A lesson costs $30."), GOOD, SUPPORTED)
    reply = ask(sessions, embedder, writer)
    assert (reply.status, reply.answer) == ("answered", "A lesson costs $45.")
    assert "$30" in writer.calls[2][1]  # the second request says what was wrong
    assert [schema for schema, _ in writer.calls] == [Understood, Draft, Draft, Check]


@pytest.mark.parametrize("draft", [changed(answered=False), changed(answer="  ")])
def test_question_the_documents_do_not_answer_is_declined_at_once(sessions, embedder, draft):
    writer = FakeWriter(draft)
    reply = ask(sessions, embedder, writer)
    assert (reply.status, reply.reason) == ("no_answer", "not in the documents")
    assert len(writer.calls) == 2


def test_fact_must_be_in_a_cited_passage_not_just_any_passage(sessions, embedder):
    ingest_document(sessions, embedder, "packs.md", b"# Packs\n\nA lesson pack costs $400.")
    reply = ask(sessions, embedder, FakeWriter(changed(answer="A lesson costs $400."), SUPPORTED))
    assert reply.status == "no_answer"


def test_promise_rejected_by_the_second_check_is_declined(sessions, embedder):
    draft = changed(answer="A lesson costs $45 and you will certainly pass.")
    writer = FakeWriter(draft, Check(supported=False, problem="promises a pass"))
    reply = ask(sessions, embedder, writer)
    assert reply.status == "no_answer"
    assert "promises a pass" in reply.reason
    assert len(writer.calls) == 3  # a refused claim gets no second chance


def test_unrelated_question_is_declined_without_a_draft(sessions, embedder):
    writer = FakeWriter()
    reply = ask(sessions, embedder, writer, "Zebra xylophone quantum?")
    assert reply.status == "no_answer"
    assert [schema for schema, _ in writer.calls] == [Understood]


@pytest.mark.parametrize("intent, status", [("person", "escalated"), ("small_talk", "answered")])
def test_message_that_is_not_a_question_is_not_searched(sessions, embedder, intent, status):
    writer = FakeWriter(Understood(intent=intent, question=""))
    reply = ask(sessions, embedder, writer)
    assert (reply.status, reply.sources, len(writer.calls)) == (status, [], 1)


def test_follow_up_is_searched_as_a_complete_question(sessions, embedder):
    writer = FakeWriter(Understood(intent="question", question=QUESTION), GOOD, SUPPORTED)
    history = [Message(role="customer", text="Tell me about lessons")]
    assert ask(sessions, embedder, writer, "And the price?", history).status == "answered"
    schema, text = writer.calls[0]
    assert schema is Understood and "Tell me about lessons" in text and "And the price?" in text


def test_only_the_last_few_messages_are_used(sessions, embedder):
    writer = FakeWriter(Understood(intent="question", question=QUESTION), GOOD, SUPPORTED)
    history = [Message(role="customer", text=f"message-{i};") for i in range(10)]
    ask(sessions, embedder, writer, "And the price?", history)
    assert "message-3;" not in writer.calls[0][1] and "message-4;" in writer.calls[0][1]


@pytest.mark.parametrize("ready", [(), (GOOD,)])
def test_ai_failure_is_never_reported_as_no_answer(sessions, embedder, ready):
    with pytest.raises(AIError):
        ask(sessions, embedder, FakeWriter(*ready, AIError("free limit reached")))


def test_slow_service_stops_before_the_next_step(sessions, embedder, monkeypatch):
    monkeypatch.setattr(answers, "TIME_LIMIT", -1)
    with pytest.raises(AIError, match="long"):
        ask(sessions, embedder, FakeWriter(GOOD, SUPPORTED))
