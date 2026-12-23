# AI Customer Support Agent

Answers customer questions from a business's own documents, cites the passage it
used, and declines when no document supports an answer.

**Status:** Milestone 2 of 8. Documents can be loaded and searched; the chat does not use
them yet. The business, Larkfield Tutoring Academy, is fictional: this is a demo project.

## Run it (Windows)

From this folder:

    python -m venv .venv
    .venv\Scripts\python -m pip install -r backend\requirements.txt
    .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload

Open http://127.0.0.1:8000/docs to try the API in the browser.

## Load the documents

Copy `.env.example` to `.env` and add a Gemini API key. Then load the files in
`knowledge_base/` (Markdown, text, Word or PDF):

    .venv\Scripts\python backend\ingest.py

Run it again after any change. Changed files replace their old version, and deleted files
are removed. To measure how often search finds the right document:

    .venv\Scripts\python evaluation\score_search.py

## Test it

    .venv\Scripts\python -m pytest

## API

| Route | Purpose |
|---|---|
| `GET /health` | Confirms the service is running |
| `POST /chat` | Takes `question`; returns `status`, `answer` and `sources` |

`status` is `answered`, `no_answer` or `escalated`.
