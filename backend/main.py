"""Customer support API: answers from the business's documents, or declines."""

import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints, model_validator

import settings
from ai import GeminiEmbedder, GeminiWriter, connect_for_chat
from answers import HANDED_OVER, Reply, Status, answer_question
from conversations import Turn, add_contact, add_question, add_reply, hide_contact_details
from database import open_database
from limits import VisitorLimit, use_daily_quota

logging.basicConfig()
log = logging.getLogger("support")
log.setLevel(logging.INFO)  # so that the reason for each declined answer is shown
app = FastAPI(title="AI Customer Support Agent")

MINUTE, DAY = 60, 24 * 60 * 60
VISITOR_LIMITS = [(5, MINUTE), (25, DAY)]

UNAVAILABLE = (
    "Sorry, I can't answer right now because of a technical problem on our side. "
    "Please try again in a few minutes, or leave your details for a person from our team."
)
LIMITED = (
    "Sorry, I've reached the number of questions I can answer for now. "
    "Please try again later, or leave your details for a person from our team."
)
WAITING = (
    "Thank you. A person from our team will use the details you left to reply, but nobody has "
    "yet. You can add anything else here."
)


ConversationId = Annotated[str, StringConstraints(max_length=64)]


class ChatRequest(BaseModel):
    # The length cap limits what one request can cost once a paid model is attached.
    # Spaces are stripped before the length is checked, so a blank question is rejected.
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    conversation_id: ConversationId | None = None


class ContactRequest(BaseModel):
    conversation_id: ConversationId | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: Annotated[
        str, StringConstraints(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    ] | None = None
    phone: Annotated[
        str, StringConstraints(max_length=40, pattern=r"^\+?\(?\d(?:[ ().-]*\d){6,}$")
    ] | None = None

    @model_validator(mode="after")
    def has_a_way_to_reply(self):
        if not (self.email or self.phone):
            raise ValueError("Give an email address or a phone number.")
        return self


class Source(BaseModel):
    document: str
    heading: str
    passage: str


class ChatResponse(BaseModel):
    # The frontend and n8n will branch on `status`, never on the answer's wording.
    status: Status
    answer: str
    sources: list[Source] = []
    # The page sends this back with the next message. Missing only if nothing could be saved.
    conversation_id: str | None = None


@dataclass
class Support:
    """Everything needed to answer. Tests replace it with fakes."""

    sessions: Any
    embedder: Any
    writer: Any
    visitors: VisitorLimit
    daily_limit: int


_starting = threading.Lock()


def support() -> Support:
    # Without the lock, first requests arriving together would each count visitors separately.
    with _starting:
        return _build_support()


@lru_cache
def _build_support() -> Support:
    client = connect_for_chat()
    return Support(
        sessions=open_database(settings.database_url()),
        embedder=GeminiEmbedder(client),
        writer=GeminiWriter(client),
        visitors=VisitorLimit(VISITOR_LIMITS),
        daily_limit=settings.daily_question_limit(),
    )


@app.get("/", include_in_schema=False)
def page() -> FileResponse:
    return FileResponse(settings.PROJECT / "frontend" / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat")
def chat(body: ChatRequest, request: Request) -> ChatResponse:
    # Whatever fails, the customer gets a reply. The error is logged as a failure.
    conversation_id = body.conversation_id
    try:
        service = support()
        if not service.visitors.allow(_visitor(request)):
            log.warning("A visitor reached their limit")
            return ChatResponse(status="limited", answer=LIMITED, conversation_id=conversation_id)
        turn = add_question(service.sessions, conversation_id, body.question)
        conversation_id = turn.conversation_id
        reply = _reply(service, turn, hide_contact_details(body.question))
        add_reply(service.sessions, conversation_id, reply.status, reply.answer)
    except Exception:
        log.exception("Could not reply to a customer")
        reply = Reply("unavailable", UNAVAILABLE)
    return ChatResponse(
        status=reply.status,
        answer=reply.answer,
        sources=[Source(document=s.title, heading=s.heading, passage=s.text) for s in reply.sources],
        conversation_id=conversation_id,
    )


@app.post("/contact")
def contact(body: ContactRequest, request: Request) -> ChatResponse:
    """Save how to reach a customer, and hand the conversation to a person."""
    service = support()
    # Counted apart from questions, so that a customer at the question limit can still use it.
    if not service.visitors.allow(f"contact {_visitor(request)}"):
        raise HTTPException(429, "Too many tries. Please wait a minute.")
    conversation_id = add_contact(
        service.sessions, body.conversation_id, body.name, body.email, body.phone
    )
    return ChatResponse(status="escalated", answer=WAITING, conversation_id=conversation_id)


def _visitor(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _reply(service: Support, turn: Turn, question: str) -> Reply:
    if turn.handed_over:
        return Reply("escalated", WAITING if turn.has_contact else HANDED_OVER)
    try:
        if not use_daily_quota(service.sessions, service.daily_limit):
            log.warning("The daily limit of %s questions is used up", service.daily_limit)
            return Reply("limited", LIMITED)
        reply = answer_question(
            service.sessions, service.embedder, service.writer, question, turn.history
        )
    except Exception:
        log.exception("Could not answer a question")
        return Reply("unavailable", UNAVAILABLE)
    if reply.reason:
        log.info("Declined: %s", reply.reason)
    if reply.status == "no_answer" and turn.declined:
        return Reply("escalated", HANDED_OVER)
    return reply
