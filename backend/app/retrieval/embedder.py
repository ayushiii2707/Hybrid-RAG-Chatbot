"""Text embeddings."""

from functools import lru_cache
from typing import Any, Protocol

import httpx
import numpy as np

from app.config import Settings, get_settings
from app.errors import ModelUnavailable
from app.llm.http import post_json

BATCH = 16


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...

    def healthy(self) -> bool: ...


class HttpEmbedder:
    """Ollama (`/api/embed`) or any OpenAI-compatible server (`/v1/embeddings`)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.name = settings.embedding_model
        self.native = settings.embedding_provider == "ollama"
        headers = {}
        if key := settings.embedding_api_key.get_secret_value():
            headers["Authorization"] = f"Bearer {key}"
        self.client = httpx.Client(
            base_url=settings.embedding_base_url.rstrip("/"),
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=5),
            headers=headers,
        )

    def _embed(self, texts: list[str]) -> list[list[float]]:
        path = "/api/embed" if self.native else "/v1/embeddings"
        body: dict[str, Any] = {"model": self.name, "input": texts}
        if self.native:
            # The batch size sets how much memory Ollama reserves; 512 halves it.
            body["options"] = {"num_ctx": self.settings.embedding_context_tokens, "num_batch": 512}
        payload = post_json(self.client, path, body)
        if self.native:
            raw = payload["embeddings"]
        else:
            raw = [item["embedding"] for item in sorted(payload["data"], key=lambda item: item["index"])]
        vectors = np.asarray(raw, dtype=np.float32)
        expected = (len(texts), self.settings.embedding_dimensions)
        if vectors.shape != expected:
            raise ModelUnavailable(
                f"The embedding model returned shape {vectors.shape}, expected {expected}. "
                "Check EMBEDDING_MODEL and EMBEDDING_DIMENSIONS."
            )
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        normalised: list[list[float]] = (vectors / np.maximum(norms, 1e-12)).tolist()
        return normalised

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors += self._embed(texts[start : start + BATCH])
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.settings.embedding_query_prefix + text])[0]

    def healthy(self) -> bool:
        try:
            return self.client.get("/api/tags" if self.native else "/v1/models", timeout=3).is_success
        except httpx.HTTPError:
            return False


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embedding_provider == "fake":
        from app.llm.fakes import FakeEmbedder

        return FakeEmbedder(settings.embedding_dimensions)
    return HttpEmbedder(settings)
