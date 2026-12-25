"""Stand-ins for outside services, so tests are free, fast and work offline."""

import re
import zlib

import numpy as np


class FakeEmbedder:
    """Texts that share words get similar vectors, which is enough to test search."""

    name = "fake"

    def __init__(self):
        self.embedded_texts = []

    def embed_documents(self, passages):
        self.embedded_texts += [text for _, text in passages]
        return [self._embed(f"{title} {text}") for title, text in passages]

    def embed_queries(self, questions):
        return [self._embed(question) for question in questions]

    def _embed(self, text):
        vector = np.zeros(256, dtype=np.float32)
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 256] += 1
        return vector


class FakeWriter:
    """Gives prepared replies for each kind of request, in order, or raises a prepared error.

    The last reply of each kind is repeated.
    """

    def __init__(self, *replies):
        self.replies = {}
        for reply in replies:
            if not isinstance(reply, Exception):
                self.replies.setdefault(type(reply), []).append(reply)
        self.error = next((reply for reply in replies if isinstance(reply, Exception)), None)
        self.calls = []

    def generate(self, instructions, text, schema):
        self.calls.append((schema, text))
        if schema not in self.replies:
            raise self.error or AssertionError(f"unexpected request for {schema.__name__}")
        queue = self.replies[schema]
        return queue.pop(0) if len(queue) > 1 else queue[0]
