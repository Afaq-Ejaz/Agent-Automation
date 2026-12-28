"""Saves conversations, so a restart loses nothing and a person can take over.

To delete everything about a customer, give their email, phone or conversation ID:

    .venv\\Scripts\\python backend\\conversations.py delete jane@example.com
"""

import re
import secrets
import sys
from datetime import datetime, timezone
from typing import NamedTuple

from sqlalchemy import select

import settings
from answers import Message
from database import ChatMessage, Conversation, Unsent, open_database

_EMAIL = re.compile(r"[^\s@<>,;:()]+@[^\s@<>,;:()]+\.\w+")
_PHONE = re.compile(r"\+?\(?\d(?:[ ().-]*\d){6,}")


class Turn(NamedTuple):
    conversation_id: str
    handed_over: bool
    has_contact: bool
    declined: bool  # an earlier question got no answer
    history: list[Message]


def hide_contact_details(text: str) -> str:
    """Remove emails and phone numbers before a message is sent to the AI."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


def add_question(sessions, conversation_id: str | None, text: str) -> Turn:
    """Save a customer's message, in a new conversation if the ID is missing or unknown."""
    with sessions.begin() as session:
        conversation = _get_or_start(session, conversation_id)
        earlier = list(conversation.messages)
        conversation.messages.append(ChatMessage(role="customer", text=text))
        session.add(Unsent(conversation_id=conversation.id))
        return Turn(
            conversation.id,
            conversation.handed_over_at is not None,
            conversation.name is not None,
            any(message.status == "no_answer" for message in earlier),
            [Message(role=m.role, text=hide_contact_details(m.text)) for m in earlier],
        )


def add_reply(sessions, conversation_id: str, status: str, text: str) -> None:
    with sessions.begin() as session:
        conversation = session.get(Conversation, conversation_id)
        if not conversation:  # the owner deleted it a moment ago
            return
        conversation.messages.append(ChatMessage(role="assistant", status=status, text=text))
        if status == "escalated":
            _hand_over(conversation)
            session.add(Unsent(conversation_id=conversation_id))


def add_contact(sessions, conversation_id: str | None, name: str, email, phone) -> str:
    with sessions.begin() as session:
        conversation = _get_or_start(session, conversation_id)
        conversation.name, conversation.email, conversation.phone = name, email, phone
        _hand_over(conversation)
        session.add(Unsent(conversation_id=conversation.id))
        return conversation.id


def delete_customer(sessions, who: str) -> int:
    """Delete the conversations with this ID, email or phone number. Returns how many."""
    # shortcut: reads every conversation, add an index on email and phone if there are thousands
    wanted = _contact_details(who)
    with sessions.begin() as session:
        found = [
            c
            for c in session.scalars(select(Conversation))
            if c.id == who or wanted & _contact_details(_written_by_customer(c))
        ]
        for conversation in found:
            session.delete(conversation)
            session.add(Unsent(conversation_id=conversation.id))
        return len(found)


def _get_or_start(session, conversation_id: str | None) -> Conversation:
    conversation = conversation_id and session.get(Conversation, conversation_id)
    if not conversation:
        # The ID is the only key to a conversation, so it must be impossible to guess.
        conversation = Conversation(id=secrets.token_urlsafe(16))
        session.add(conversation)
    return conversation


def _hand_over(conversation: Conversation) -> None:
    conversation.handed_over_at = conversation.handed_over_at or datetime.now(timezone.utc)


def _written_by_customer(conversation: Conversation) -> str:
    texts = [m.text for m in conversation.messages if m.role == "customer"]
    return "\n".join([conversation.email or "", conversation.phone or "", *texts])


def _contact_details(text: str) -> set[str]:
    emails = {email.lower() for email in _EMAIL.findall(text)}
    return emails | {re.sub(r"\D", "", phone) for phone in _PHONE.findall(text)}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "delete":
        sys.exit(__doc__)
    deleted = delete_customer(open_database(settings.database_url()), sys.argv[2])
    print(f"Conversations deleted: {deleted}")
