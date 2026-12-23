"""Customer support API - Milestone 1.

There is no knowledge base yet, so /chat declines every question. That is not a
stub: declining when no supporting document exists is the behaviour the finished
product needs too. Milestones 2 and 3 add the "answered" path around it.
"""

from typing import Annotated, Literal

from fastapi import FastAPI
from pydantic import BaseModel, StringConstraints

app = FastAPI(title="AI Customer Support Agent")


class ChatRequest(BaseModel):
    # The length cap limits what one request can cost once a paid model is attached.
    # Spaces are stripped before the length is checked, so a blank question is rejected.
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class Source(BaseModel):
    document: str
    passage: str


class ChatResponse(BaseModel):
    # The frontend and n8n will branch on `status`, never on the answer's wording.
    status: Literal["answered", "no_answer", "escalated"]
    answer: str
    sources: list[Source]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat")
def chat(request: ChatRequest) -> ChatResponse:
    return ChatResponse(
        status="no_answer",
        answer="I don't have a document that answers that.",
        sources=[],
    )
