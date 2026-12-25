# Search results

Measured with `evaluation/score_search.py` on the tuning questions. The 12 held-out
questions are not included: they are run once, in Milestone 8.

| Date | Embedding model | Right document first | In the top 3 |
|---|---|---|---|
| 2026-12-25 | gemini-embedding-2, 768 dimensions | 13 of 14 | 14 of 14 |

Fourteen questions is a small sample. Follow-up questions are not scored yet, because
search does not see earlier messages until Milestone 3.

## What this means for the cutoff

A cutoff on the best score cannot separate the questions by itself:

- lowest score for an answerable question: 0.734
- highest score for a question the documents do not cover: 0.727
- a complaint that needs a person: 0.736

So the cutoff can only remove clearly unrelated questions. The other Milestone 3 checks
have to catch the rest.
