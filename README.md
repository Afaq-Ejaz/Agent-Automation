# AI Customer Support Agent

Answers customer questions from a business's own documents, cites the passage it
used, and declines when no document supports an answer.

**Status:** Milestone 1 of 8. The API runs; no knowledge base is connected yet.

## Run it (Windows)

From this folder:

    python -m venv .venv
    .venv\Scripts\python -m pip install -r backend\requirements.txt
    .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload

Open http://127.0.0.1:8000/docs to try the API in the browser.

## Test it

    .venv\Scripts\python -m pytest

## API

| Route | Purpose |
|---|---|
| `GET /health` | Confirms the service is running |
| `POST /chat` | Takes `question`; returns `status`, `answer` and `sources` |

`status` is `answered`, `no_answer` or `escalated`.
