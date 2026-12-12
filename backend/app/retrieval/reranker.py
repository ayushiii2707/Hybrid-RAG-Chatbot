"""Cross-encoder reranking with ONNX Runtime, which avoids a PyTorch dependency."""

import threading
from functools import lru_cache
from typing import Protocol

import numpy as np

from app.config import Settings, get_settings

BATCH = 8


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: list[str]) -> list[float]:
        """Relevance of each passage to the query, between 0 and 1."""
        ...


class OnnxReranker:
    def __init__(self, settings: Settings) -> None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        self.name = settings.reranker_repo

        def fetch(filename: str) -> str:
            return hf_hub_download(settings.reranker_repo, filename, revision=settings.reranker_revision)

        self.tokenizer = Tokenizer.from_file(fetch("tokenizer.json"))
        # Shorten only the passage: cutting the question would change what is being asked.
        self.tokenizer.enable_truncation(settings.reranker_max_tokens, strategy="only_second")
        self.tokenizer.enable_padding()
        self.session = ort.InferenceSession(fetch(settings.reranker_file), providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        query = " ".join(query.split()[:200])
        # Similar lengths together means less padding to compute.
        order = sorted(range(len(passages)), key=lambda i: len(passages[i]))
        logits = np.zeros(len(passages), dtype=np.float64)
        for start in range(0, len(order), BATCH):
            batch = order[start : start + BATCH]
            encoded = self.tokenizer.encode_batch([(query, passages[i]) for i in batch])
            feed = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
            }
            output = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            logits[batch] = np.asarray(output).reshape(-1)
        scores: list[float] = (1 / (1 + np.exp(-logits))).tolist()
        return scores


_lock = threading.Lock()


@lru_cache
def _build() -> Reranker:
    settings = get_settings()
    if settings.reranker_provider == "fake":
        from app.llm.fakes import FakeReranker

        return FakeReranker()
    return OnnxReranker(settings)


def get_reranker() -> Reranker:
    with _lock:  # loading takes seconds; do it once
        return _build()
