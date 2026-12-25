"""Customer support API: answers from the business's documents, or declines."""

import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Request
from pydantic import BaseModel, Field, StringConstraints

import settings
from ai import GeminiEmbedder, GeminiWriter, connect_for_chat
from answers import Message, answer_question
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
    "Please try again in a few minutes, or ask for a person from our team to help you."
)
LIMITED = (
    "Sorry, I've reached the number of questions I can answer for now. "
    "Please try again later, or ask for a person from our team to help you."
)


class EarlierMessage(Message):
    text: Annotated[str, StringConstraints(max_length=2000)]


class ChatRequest(BaseModel):
    # The length cap limits what one request can cost once a paid model is attached.
    # Spaces are stripped before the length is checked, so a blank question is rejected.
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    # Sent by the browser, so it could be made up. It only helps to understand the question;
    # an answer must still be supported by the documents. Milestone 4 stores it here instead.
    history: Annotated[list[EarlierMessage], Field(max_length=20)] = []


class Source(BaseModel):
    document: str
    heading: str
    passage: str


class ChatResponse(BaseModel):
    # The frontend and n8n will branch on `status`, never on the answer's wording.
    status: Literal["answered", "no_answer", "escalated", "unavailable", "limited"]
    answer: str
    sources: list[Source] = []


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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat")
def chat(body: ChatRequest, request: Request) -> ChatResponse:
    # Whatever fails, the customer gets a reply. The error is logged as a failure.
    try:
        return _chat(support(), body, request.client.host if request.client else "unknown")
    except Exception:
        log.exception("Could not answer a question")
        return ChatResponse(status="unavailable", answer=UNAVAILABLE)


def _chat(service: Support, body: ChatRequest, visitor: str) -> ChatResponse:
    if not service.visitors.allow(visitor):
        log.warning("A visitor reached their limit")
        return ChatResponse(status="limited", answer=LIMITED)
    if not use_daily_quota(service.sessions, service.daily_limit):
        log.warning("The daily limit of %s questions is used up", service.daily_limit)
        return ChatResponse(status="limited", answer=LIMITED)

    reply = answer_question(
        service.sessions, service.embedder, service.writer, body.question, body.history
    )
    if reply.reason:
        log.info("Declined: %s", reply.reason)
    sources = [Source(document=s.title, heading=s.heading, passage=s.text) for s in reply.sources]
    return ChatResponse(status=reply.status, answer=reply.answer, sources=sources)
