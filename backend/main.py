"""Customer support site: the chat, its API, and the owner's page for documents."""

import logging
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints, model_validator
from sqlalchemy import select

import access
import settings
import sheet
from ai import AIError, GeminiEmbedder, GeminiWriter, connect_for_chat
from answers import HANDED_OVER, Reply, Status, answer_question
from conversations import Turn, add_contact, add_question, add_reply, hide_contact_details
from database import Document, open_database
from documents import DocumentError
from ingest import delete_document, ingest_document
from limits import VisitorLimit, use_daily_quota

logging.basicConfig()
log = logging.getLogger("support")
log.setLevel(logging.INFO)  # so that the reason for each declined answer is shown
settings.check_online()


@asynccontextmanager
async def lifespan(app: FastAPI):
    wanted = settings.sheet()
    stop = wanted and sheet.start(lambda: support().sessions, sheet.poster(*wanted))
    yield
    if stop:
        stop()


app = FastAPI(title="AI Customer Support Agent", lifespan=lifespan)

MINUTE, DAY = 60, 24 * 60 * 60
VISITOR_LIMITS = [(5, MINUTE), (25, DAY)]
MAX_FILE_BYTES = 5 * 1024 * 1024
FRONTEND = settings.PROJECT / "frontend"

logins = VisitorLimit([(5, MINUTE)])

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
    # The chat page branches on `status`, never on the answer's wording.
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


@app.middleware("http")
async def only_with_a_pass(request: Request, call_next):
    # Not request.url.path: that is built from the Host header, which a visitor can make up.
    path = request.scope["path"]
    cookie = request.cookies.get(access.COOKIE, "")
    allowed = access.is_owner if path.startswith("/admin") else access.may_visit
    if path in ("/health", "/enter") or allowed(cookie):
        return await call_next(request)
    if path in ("/", "/admin"):
        return _enter_page(401)
    return JSONResponse({"detail": "Please open the site again and enter the code."}, 401)


def _enter_page(status: int, problem: str = "") -> HTMLResponse:
    html = (FRONTEND / "enter.html").read_text(encoding="utf-8")
    alert = f'<p role="alert">{problem}</p>' if problem else ""
    return HTMLResponse(html.replace("<!--problem-->", alert), status)


@app.post("/enter", include_in_schema=False)
def enter(request: Request, code: Annotated[str, Form(max_length=200)]):
    if not logins.allow(_visitor(request)):
        return _enter_page(429, "Too many tries. Please wait a minute.")
    value = access.pass_for(code.strip())
    if not value:
        return _enter_page(401, "That code is not right.")
    response = RedirectResponse("/admin" if access.is_owner(value) else "/", 303)
    response.set_cookie(
        access.COOKIE,
        value,
        max_age=30 * DAY,
        httponly=True,
        samesite="lax",  # other sites cannot send changes with it
        secure=request.url.scheme == "https",
    )
    return response


@app.get("/", include_in_schema=False)
def page() -> FileResponse:
    return FileResponse(FRONTEND / "index.html")


@app.get("/admin", include_in_schema=False)
def admin_page() -> FileResponse:
    return FileResponse(FRONTEND / "admin.html")


@app.get("/admin/documents")
def list_documents() -> list[dict]:
    with support().sessions() as session:
        return [
            {
                "name": document.name,
                "title": document.title,
                "updated_at": _in_utc(document.updated_at),
                "passages": len(document.passages),
            }
            for document in session.scalars(select(Document).order_by(Document.name))
        ]


def _in_utc(moment: datetime) -> datetime:
    """SQLite forgets the time zone; PostgreSQL keeps it."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@app.post("/admin/documents")
def upload_document(file: UploadFile) -> dict:
    name = Path(file.filename or "").name
    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "The file is too large.")
    service = support()
    try:
        changed = ingest_document(service.sessions, service.embedder, name, data)
    except DocumentError as error:
        raise HTTPException(422, str(error)) from error
    except AIError as error:
        log.exception("Could not load a document")
        raise HTTPException(
            503, "The AI service did not respond. Any old version is still in use. Try again soon."
        ) from error
    return {"name": name, "changed": changed}


@app.delete("/admin/documents/{name}")
def remove_document(name: str) -> dict:
    if not delete_document(support().sessions, name):
        raise HTTPException(404, "There is no such document.")
    return {"name": name}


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
    sheet.wake()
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
    sheet.wake()
    return ChatResponse(status="escalated", answer=WAITING, conversation_id=conversation_id)


def _visitor(request: Request) -> str:
    # Cloudflare, in front of Render, sets this and refuses visitors who send it themselves.
    # request.client comes from X-Forwarded-For there, which a visitor can fake.
    address = request.headers.get("cf-connecting-ip")
    return address or (request.client.host if request.client else "unknown")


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
