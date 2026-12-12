"""Deterministic stand-ins so tests run without any model."""

import re
import zlib
from collections.abc import Iterator

import numpy as np

from app.llm.chat_models import ChatMessage

_STOP = set(
    "a an and are as at be by do does for from how i in is it my of on or the this to was what".split()  # noqa: SIM905
)


def tokens(text: str) -> list[str]:
    return [w[:6] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]


class FakeChatModel:
    """Echoes what it was asked, citing the first source when it was given any."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[list[ChatMessage]] = []
        self.reply: str | None = None
        self.fail_after: int | None = None

    def stream(
        self, messages: list[ChatMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> Iterator[str]:
        from app.errors import ModelUnavailable

        self.calls.append(messages)
        question = messages[-1]["content"]
        if self.reply is not None:
            answer = self.reply
        elif "Standalone question:" in question:
            answer = question.rsplit("Latest message:", 1)[-1].split("\n")[0].strip()
        elif '<source id="S1"' in "".join(m["content"] for m in messages):
            answer = "According to your documents, yes [S1]."
        else:
            answer = "General answer."
        for index, word in enumerate(re.findall(r"\S+\s*", answer)):
            if self.fail_after is not None and index >= self.fail_after:
                raise ModelUnavailable()
            yield word

    def healthy(self) -> bool:
        return True


class FakeEmbedder:
    name = "fake"

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vector = np.zeros(self.dimensions, dtype=np.float32)
        for word in tokens(text):
            vector[zlib.crc32(word.encode()) % self.dimensions] += 1
        vector[0] += 1e-3
        result: list[float] = (vector / np.linalg.norm(vector)).tolist()
        return result

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def healthy(self) -> bool:
        return True


class FakeReranker:
    name = "fake"

    def score(self, query: str, passages: list[str]) -> list[float]:
        wanted = set(tokens(query))
        return [len(wanted & set(tokens(p))) / max(len(wanted), 1) for p in passages]
