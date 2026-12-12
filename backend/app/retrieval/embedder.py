"""Text embeddings."""

import threading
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


class OnnxEmbedder:
    """The same model family as the default, made smaller and run by ONNX Runtime in this process."""

    def __init__(self, settings: Settings) -> None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        self.settings = settings
        self.name = f"{settings.embedding_repo}/{settings.embedding_file}"

        def fetch(filename: str) -> str:
            return hf_hub_download(settings.embedding_repo, filename, revision=settings.embedding_revision)

        self.tokenizer = Tokenizer.from_file(fetch("tokenizer.json"))
        self.tokenizer.enable_truncation(settings.embedding_context_tokens)
        options = ort.SessionOptions()
        options.enable_cpu_mem_arena = False  # gives memory back after each passage
        self.session = ort.InferenceSession(
            fetch(settings.embedding_file), options, providers=["CPUExecutionProvider"]
        )
        # The export can continue a text it has already read. Here every text starts from nothing.
        self.empty = {
            i.name: np.zeros((1, i.shape[1], 0, i.shape[3]), np.float16 if "16" in i.type else np.float32)
            for i in self.session.get_inputs()
            if i.name.startswith("past_key_values")
        }
        self._lock = threading.Lock()  # one text at a time keeps memory use flat

    def _embed(self, text: str) -> list[float]:
        ids = self.tokenizer.encode(text).ids
        feed = {
            "input_ids": np.array([ids], dtype=np.int64),
            "attention_mask": np.ones((1, len(ids)), dtype=np.int64),
            "position_ids": np.arange(len(ids), dtype=np.int64)[None],
        }
        with self._lock:
            states = self.session.run(["last_hidden_state"], feed | self.empty)[0]
        vector = np.asarray(states[0, -1], dtype=np.float32)  # this model puts the meaning in the last token
        normalised: list[float] = (vector / max(float(np.linalg.norm(vector)), 1e-12)).tolist()
        return normalised

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(self.settings.embedding_query_prefix + text)

    def healthy(self) -> bool:
        return True


_lock = threading.Lock()


def get_embedder() -> Embedder:
    with _lock:  # loading takes seconds; do it once
        return _build()


@lru_cache
def _build() -> Embedder:
    settings = get_settings()
    if settings.embedding_provider == "onnx":
        return OnnxEmbedder(settings)
    if settings.embedding_provider == "fake":
        from app.llm.fakes import FakeEmbedder

        return FakeEmbedder(settings.embedding_dimensions)
    return HttpEmbedder(settings)
