"""Copies each conversation to the owner's Google Sheet, one row each.

The script inside the sheet (google-sheet/enquiries.gs) writes the row and emails the owner.
Every change is noted in the database first, and the note is removed only after Google confirms,
so an enquiry is sent later if Google or this site was down.
"""

import logging
import threading
from datetime import timezone

import httpx
from sqlalchemy import delete, select

from database import Conversation, Unsent

log = logging.getLogger("support")
RETRY_SECONDS = 5 * 60
MAX_CELL = 45_000  # a Google Sheets cell holds 50,000 characters

_changed = threading.Event()


class SheetError(Exception):
    """Google answered, but did not confirm that the row was saved."""


def wake() -> None:
    """Send now instead of at the next retry. The customer does not wait for it."""
    _changed.set()


def start(get_sessions, post):
    """Send in the background until the returned function is called."""
    stopped = threading.Event()

    def keep_sending():
        while not stopped.is_set():
            _changed.clear()
            try:
                send_waiting(get_sessions(), post)
            except Exception:
                log.exception("Could not check for enquiries to send")
            if not stopped.is_set():
                _changed.wait(RETRY_SECONDS)

    thread = threading.Thread(target=keep_sending, daemon=True, name="google-sheet")
    thread.start()

    def stop() -> None:
        stopped.set()
        wake()
        thread.join(timeout=5)

    return stop


def send_waiting(sessions, post) -> None:
    waiting: dict[str, list[int]] = {}
    with sessions() as session:
        for note in session.scalars(select(Unsent).order_by(Unsent.id)):
            waiting.setdefault(note.conversation_id, []).append(note.id)
    for conversation_id, notes in waiting.items():
        with sessions() as session:
            enquiry = _enquiry(session, conversation_id)
        # Never log the enquiry or its ID: the ID is the key to the conversation.
        try:
            post(enquiry)
        except SheetError as error:
            log.error("An enquiry was not saved in the Google Sheet: %s", error)
            continue
        except httpx.HTTPError as error:
            log.error("Could not reach the Google Sheet: %s", type(error).__name__)
            return
        # Only the notes read above: a change made while sending is sent next time.
        with sessions.begin() as session:
            session.execute(delete(Unsent).where(Unsent.id.in_(notes)))


def poster(url: str, secret: str, client: httpx.Client | None = None):
    # Google answers through a redirect, and its scripts can take several seconds.
    client = client or httpx.Client(timeout=30, follow_redirects=True)

    def post(enquiry: dict) -> None:
        response = client.post(url, json={**enquiry, "secret": secret})
        try:
            result = response.json()
        except ValueError:  # Google shows problems with a script as a web page
            raise SheetError(f"no clear answer from Google, status {response.status_code}") from None
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise SheetError(result.get("error") if isinstance(result, dict) else "unknown answer")

    return post


def _enquiry(session, conversation_id: str) -> dict:
    conversation = session.get(Conversation, conversation_id)
    if not conversation:
        return {"id": conversation_id, "deleted": True}
    started = conversation.created_at
    if not started.tzinfo:  # SQLite forgets the time zone
        started = started.replace(tzinfo=timezone.utc)
    messages = "\n".join(m.text for m in conversation.messages if m.role == "customer")
    return {
        "id": conversation.id,
        "started": started.isoformat(),
        "needs_person": conversation.handed_over_at is not None,
        "name": conversation.name or "",
        "email": conversation.email or "",
        "phone": conversation.phone or "",
        "messages": messages[-MAX_CELL:],
    }
