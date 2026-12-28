# AI Customer Support Agent

Answers customer questions from a business's own documents, cites the passage it
used, and declines when no document supports an answer.

This is a demo project: the business, Larkfield Tutoring Academy, is fictional. The chat page
answers from the documents and hands over to a person. The owner can change documents in the
browser, and see enquiries in a Google Sheet.

## Run it (Windows)

From this folder:

    python -m venv .venv
    .venv\Scripts\python -m pip install -r backend\requirements.txt
    .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload

Open http://127.0.0.1:8000 for the chat page, or http://127.0.0.1:8000/docs for the API. The
chat needs the documents loaded first, as below.

## Change the documents in the browser

Set `ADMIN_PASSWORD` in `.env`, open http://127.0.0.1:8000/admin and enter it. Documents can be
added, replaced and deleted there, and the chat uses a change from the next question on. If
`ACCESS_CODE` is also set, visitors must enter it to open the chat.

## Load the documents from a folder

Copy `.env.example` to `.env` and add a Gemini API key. Then load the files in
`knowledge_base/` (Markdown, text, Word or PDF):

    .venv\Scripts\python backend\ingest.py

Run it again after any change. Changed files replace their old version, and documents that are
not in the folder are removed, including any added in the browser. It refuses to run on the
online database. To measure how often search finds the right document:

    .venv\Scripts\python evaluation\score_search.py

To see real answers to the test questions (about four minutes on the free limits):

    .venv\Scripts\python evaluation\score_answers.py

Results are in [evaluation/results.md](evaluation/results.md).

## How an answer is checked

An answer is sent only if every check passes. Otherwise the agent says it does not know and
offers a person.

1. The best passage found is close enough to the question.
2. The AI writes an answer and quotes the passages it used.
3. Plain code confirms that each quote is really in its passage, and that every price,
   percentage, date, time and number in the answer is in a quoted passage.
4. A second AI request confirms that the passages support the whole answer, including any
   policy or promise.

## Handover to a person

The agent hands over when a customer asks for a person, accepts the offer of one, is upset, or
gets no answer twice. It then stops answering, says that nobody has replied yet, and asks for
a name and an email or phone number. Every message is saved, so a restart loses nothing.

Emails and phone numbers are removed from messages before they are sent to the AI. To delete
everything about a customer, use their email, phone number or conversation ID:

    .venv\Scripts\python backend\conversations.py delete jane@example.com

## Enquiries in a Google Sheet

Optional and free. Each conversation is one row in the owner's sheet, kept up to date, and the
owner gets an email when a customer leaves their details. If Google is down, enquiries are kept
and sent later. Setup: [docs/google-sheet.md](docs/google-sheet.md).

## Test it

    .venv\Scripts\python -m pytest

## API

| Route | Purpose |
|---|---|
| `GET /` | The chat page |
| `GET /admin` | The owner's page for documents |
| `GET /health` | Confirms the service is running |
| `POST /chat` | Takes `question`; returns `status`, `answer`, `sources` and `conversation_id` |
| `POST /contact` | Takes `name`, and `email` or `phone`; hands over to a person |

| `status` | Meaning |
|---|---|
| `answered` | Supported by the documents, with its sources |
| `no_answer` | The documents do not support an answer |
| `unavailable` | Something failed, such as the AI service. Recorded in the log as a failure |
| `limited` | The visitor or the day has reached its limit on questions |
| `escalated` | Passed to a person, and the AI no longer answers |

Send `conversation_id` back with the next message or contact details, so that follow-ups such
as "and for two people?" are understood. Without it, a new conversation starts.
