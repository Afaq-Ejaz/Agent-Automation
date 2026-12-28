import json

import httpx
import pytest

import settings
import sheet
from conversations import add_contact, add_question, add_reply, delete_customer

URL = "https://script.google.com/macros/s/test/exec"


class FakeSheet:
    """Keeps one row per ID, like the script in the Google Sheet."""

    def __init__(self):
        self.rows, self.received, self.error = {}, [], None

    def __call__(self, enquiry):
        self.received.append(enquiry)
        if self.error:
            raise self.error
        self.rows[enquiry["id"]] = enquiry


@pytest.fixture
def google():
    return FakeSheet()


def ask(sessions, text, conversation_id=None, status="answered"):
    conversation_id = add_question(sessions, conversation_id, text).conversation_id
    add_reply(sessions, conversation_id, status, "A reply")
    return conversation_id


def test_a_conversation_is_one_row_that_is_kept_up_to_date(sessions, google):
    conversation = ask(sessions, "What does a lesson cost?")
    sheet.send_waiting(sessions, google)
    assert google.rows[conversation]["needs_person"] is False
    assert google.rows[conversation]["name"] == ""

    ask(sessions, "Can I talk to someone?", conversation, "escalated")
    add_contact(sessions, conversation, "Sara", None, "+44 20 7946 0000")
    sheet.send_waiting(sessions, google)
    row = google.rows[conversation]
    assert len(google.rows) == 1
    assert (row["needs_person"], row["name"], row["email"]) == (True, "Sara", "")
    assert row["phone"] == "+44 20 7946 0000"
    assert row["messages"] == "What does a lesson cost?\nCan I talk to someone?"
    assert row["started"].endswith("+00:00")


def test_nothing_is_sent_twice(sessions, google):
    ask(sessions, "Hello")
    sheet.send_waiting(sessions, google)
    sheet.send_waiting(sessions, google)
    assert len(google.received) == 1


@pytest.mark.parametrize("error", [httpx.ConnectError("down"), sheet.SheetError("refused")])
def test_a_failed_enquiry_is_sent_later(sessions, google, error):
    conversation = ask(sessions, "Hello")
    google.error = error
    sheet.send_waiting(sessions, google)
    assert google.rows == {}
    google.error = None
    sheet.send_waiting(sessions, google)
    assert list(google.rows) == [conversation]


def test_one_refused_enquiry_does_not_hold_back_the_others(sessions):
    refused, accepted = ask(sessions, "First"), ask(sessions, "Second")
    sent = []

    def post(enquiry):
        if enquiry["id"] == refused:
            raise sheet.SheetError("refused")
        sent.append(enquiry["id"])

    sheet.send_waiting(sessions, post)
    assert sent == [accepted]


def test_a_message_that_arrives_while_sending_is_sent_next_time(sessions, google):
    conversation = ask(sessions, "First")

    def post(enquiry):
        google(enquiry)
        if len(google.received) == 1:
            ask(sessions, "Second", conversation)

    sheet.send_waiting(sessions, post)
    sheet.send_waiting(sessions, post)
    assert google.rows[conversation]["messages"] == "First\nSecond"


def test_deleting_a_customer_also_removes_their_row(sessions, google):
    conversation = ask(sessions, "Hello")
    add_contact(sessions, conversation, "Sara", "sara@example.com", None)
    sheet.send_waiting(sessions, google)
    assert delete_customer(sessions, "sara@example.com") == 1
    sheet.send_waiting(sessions, google)
    assert google.received[-1] == {"id": conversation, "deleted": True}


def test_failures_are_logged_without_customer_details(sessions, google, caplog):
    add_contact(sessions, None, "Sara", "sara@example.com", None)
    google.error = sheet.SheetError("refused")
    sheet.send_waiting(sessions, google)
    assert "refused" in caplog.text
    assert "Sara" not in caplog.text and "sara@" not in caplog.text


def poster(handler):
    transport = httpx.MockTransport(handler)
    return sheet.poster(URL, "secret", httpx.Client(transport=transport, follow_redirects=True))


def test_google_answers_through_a_redirect():
    def handler(request):
        if request.method == "POST":
            assert json.loads(request.content) == {"id": "1", "secret": "secret"}
            return httpx.Response(302, headers={"location": "https://example.test/result"})
        return httpx.Response(200, json={"ok": True})

    poster(handler)({"id": "1"})


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"ok": False, "error": "wrong secret"}),
        httpx.Response(200, html="<p>Script error</p>"),  # Google sends errors as a page
        httpx.Response(500),
    ],
)
def test_only_a_clear_yes_from_google_counts_as_sent(response):
    with pytest.raises(sheet.SheetError):
        poster(lambda request: response)({"id": "1"})


def test_the_sheet_is_optional(monkeypatch):
    monkeypatch.delenv("SHEET_URL", raising=False)
    monkeypatch.delenv("SHEET_SECRET", raising=False)
    assert settings.sheet() is None


@pytest.mark.parametrize(
    "url, secret",
    [(URL, ""), ("", "a-long-enough-secret"), (URL, "short"),
     ("https://example.com/exec", "a-long-enough-secret")],
)
def test_a_wrong_sheet_setting_is_refused(monkeypatch, url, secret):
    monkeypatch.setenv("SHEET_URL", url)
    monkeypatch.setenv("SHEET_SECRET", secret)
    with pytest.raises(RuntimeError, match="SHEET_"):
        settings.sheet()
