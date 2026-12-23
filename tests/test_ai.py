from types import SimpleNamespace

import pytest

from ai import AIError, GeminiEmbedder


class FakeModels:
    """Like the real model, it merges plain strings but keeps Content objects separate."""

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def embed_content(self, model, contents, config):
        if self.error:
            raise self.error
        self.calls.append(contents)
        separate = all(hasattr(item, "parts") for item in contents)
        count = len(contents) if separate else 1
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, 2.0])] * count)


def make_embedder(**kwargs):
    models = FakeModels(**kwargs)
    return GeminiEmbedder(client=SimpleNamespace(models=models)), models


def sent_texts(models):
    return [content.parts[0].text for call in models.calls for content in call]


def test_every_passage_gets_its_own_embedding():
    embedder, models = make_embedder()
    assert len(embedder.embed_documents([("Fees", "a"), ("Refunds", "b")])) == 2
    assert sent_texts(models) == ["title: Fees | text: a", "title: Refunds | text: b"]


def test_question_uses_the_search_format():
    embedder, models = make_embedder()
    embedder.embed_queries(["How much?"])
    assert sent_texts(models) == ["task: question answering | query: How much?"]


def test_large_jobs_are_sent_in_batches():
    embedder, models = make_embedder()
    assert len(embedder.embed_queries(["q"] * 120)) == 120
    assert len(models.calls) == 3


def test_service_failure_becomes_one_clear_error():
    embedder, _ = make_embedder(error=ConnectionError("down"))
    with pytest.raises(AIError):
        embedder.embed_queries(["q"])


def test_missing_key_is_explained(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(AIError, match="GEMINI_API_KEY"):
        GeminiEmbedder()
