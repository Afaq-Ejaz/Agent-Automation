"""The only module that talks to the AI provider, so another one can replace it."""

import settings
from google import genai
from google.genai import types
from pydantic import BaseModel

EMBEDDING_MODEL = "gemini-embedding-2"
WRITING_MODEL = "gemini-3.5-flash-lite"
DIMENSIONS = 768
BATCH_SIZE = 50
TIMEOUT_MS = 30_000
CHAT_TIMEOUT_MS = 10_000  # a customer is waiting


class AIError(Exception):
    """The AI service is not set up, or did not give a usable reply."""


def connect(timeout_ms: int = TIMEOUT_MS, attempts: int = 3) -> genai.Client:
    key = settings.gemini_api_key()
    if not key:
        raise AIError("GEMINI_API_KEY is empty. Add your key to the .env file.")
    return genai.Client(
        api_key=key,
        http_options=types.HttpOptions(
            timeout=timeout_ms, retry_options=types.HttpRetryOptions(attempts=attempts)
        ),
    )


def connect_for_chat() -> genai.Client:
    return connect(CHAT_TIMEOUT_MS, attempts=2)


class GeminiWriter:
    def __init__(self, client=None):
        self._client = client or connect_for_chat()

    def generate(self, instructions: str, text: str, schema: type[BaseModel]) -> BaseModel:
        """Return the reply as an object of the given shape."""
        try:
            response = self._client.models.generate_content(
                model=WRITING_MODEL,
                contents=text,
                config=types.GenerateContentConfig(
                    system_instruction=instructions,
                    response_mime_type="application/json",
                    response_schema=schema,
                    # "minimal" declined questions that needed two passages read together.
                    thinking_config=types.ThinkingConfig(thinking_level="low"),
                ),
            )
        except Exception as error:
            raise AIError(f"Gemini could not write a reply: {error}") from error
        if not isinstance(response.parsed, schema):
            raise AIError("Gemini sent an empty or broken reply.")
        return response.parsed


class GeminiEmbedder:
    name = f"{EMBEDDING_MODEL}:{DIMENSIONS}"

    def __init__(self, client=None):
        self._client = client or connect()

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
