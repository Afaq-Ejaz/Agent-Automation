"""The only module that talks to the AI provider, so another one can replace it."""

import settings
from google import genai
from google.genai import types

EMBEDDING_MODEL = "gemini-embedding-2"
DIMENSIONS = 768
BATCH_SIZE = 50
TIMEOUT_MS = 30_000


class AIError(Exception):
    """The AI service is not set up, or did not give a usable reply."""


class GeminiEmbedder:
    name = f"{EMBEDDING_MODEL}:{DIMENSIONS}"

    def __init__(self, client=None):
        if client is None:
            key = settings.gemini_api_key()
            if not key:
                raise AIError("GEMINI_API_KEY is empty. Add your key to the .env file.")
            client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(
                    timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=3)
                ),
            )
        self._client = client

    def embed_documents(self, passages: list[tuple[str, str]]) -> list[list[float]]:
        """Embed (title, text) pairs."""
        return self._embed([f"title: {title} | text: {text}" for title, text in passages])

    def embed_queries(self, questions: list[str]) -> list[list[float]]:
        return self._embed([f"task: question answering | query: {q}" for q in questions])

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            # Plain strings would be merged into one embedding for the whole list.
            contents = [types.Content(parts=[types.Part(text=text)]) for text in batch]
            try:
                response = self._client.models.embed_content(
                    model=EMBEDDING_MODEL,
                    contents=contents,
                    config=types.EmbedContentConfig(output_dimensionality=DIMENSIONS),
                )
            except Exception as error:
                raise AIError(f"Gemini could not embed the text: {error}") from error
            embeddings = response.embeddings or []
            if len(embeddings) != len(batch):
                raise AIError(f"Gemini sent {len(embeddings)} embeddings for {len(batch)} texts.")
            vectors += [embedding.values for embedding in embeddings]
        return vectors
