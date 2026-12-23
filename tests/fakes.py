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
