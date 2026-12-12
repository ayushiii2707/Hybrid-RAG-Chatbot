"""Language model providers behind one small interface."""

import json
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Literal, Protocol, TypedDict

import httpx

from app.config import Settings, get_settings
from app.errors import ModelBusy, ModelUnavailable
from app.llm.http import open_stream

logger = logging.getLogger(__name__)


class ChatMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatModel(Protocol):
    name: str

    def stream(
        self, messages: list[ChatMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> Iterator[str]: ...

    def healthy(self) -> bool: ...


def complete(
    model: ChatModel, messages: list[ChatMessage], *, max_tokens: int, temperature: float = 0.0
) -> str:
    return "".join(model.stream(messages, max_tokens=max_tokens, temperature=temperature)).strip()


class _HttpChatModel:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.name = settings.llm_model
        headers = {}
        if key := settings.llm_api_key.get_secret_value():
            headers["Authorization"] = f"Bearer {key}"
        self.client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=5),
            headers=headers,
        )
        self._slots = threading.BoundedSemaphore(settings.llm_max_concurrency)

    @contextmanager
    def _slot(self) -> Iterator[None]:
        if not self._slots.acquire(timeout=30):
            raise ModelUnavailable("The assistant is busy right now. Please try again in a moment.")
        try:
            yield
        finally:
            self._slots.release()


class OllamaChatModel(_HttpChatModel):
    """Uses the native API because the OpenAI-compatible one cannot set the context length."""

    def stream(
        self, messages: list[ChatMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> Iterator[str]:
        body = {
            "model": self.name,
            "messages": messages,
            "stream": True,
            "options": {
                "num_ctx": self.settings.llm_context_tokens,
                "num_predict": max_tokens or self.settings.llm_max_output_tokens,
                "temperature": self.settings.llm_temperature if temperature is None else temperature,
            },
        }
        with self._slot(), open_stream(self.client, "/api/chat", body) as response:
            for line in response.iter_lines():
                if not line:
                    continue
                event: dict[str, Any] = json.loads(line)
                if event.get("error"):
                    logger.error("Ollama error: %s", event["error"])
                    raise ModelUnavailable()
                if piece := event.get("message", {}).get("content"):
                    yield piece
                if event.get("done"):
                    return
            raise ModelUnavailable("The answer was cut off because the language model stopped responding.")

    def healthy(self) -> bool:
        try:
            response = self.client.get("/api/tags", timeout=3)
            names = {m["name"] for m in response.raise_for_status().json()["models"]}
        except (httpx.HTTPError, KeyError, ValueError):
            return False
        return self.name in names or f"{self.name}:latest" in names


class OpenAICompatibleChatModel(_HttpChatModel):
    def stream(
        self, messages: list[ChatMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> Iterator[str]:
        fallback = self.settings.llm_fallback_model
        try:
            yield from self._stream(self.name, messages, max_tokens, temperature)
        except ModelBusy:  # raised before any text, so nothing is repeated
            if not fallback:
                raise
            yield from self._stream(fallback, messages, max_tokens, temperature)

    def _stream(
        self, name: str, messages: list[ChatMessage], max_tokens: int | None, temperature: float | None
    ) -> Iterator[str]:
        body = {
            "model": name,
            "messages": messages,
            "stream": True,
            "max_tokens": (max_tokens or self.settings.llm_max_output_tokens)
            + self.settings.llm_thinking_tokens,
            "temperature": self.settings.llm_temperature if temperature is None else temperature,
            **self.settings.llm_extra_body,
        }
        with self._slot(), open_stream(self.client, "/v1/chat/completions", body) as response:
            finished = False
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                event = json.loads(data)
                for choice in event.get("choices", []):
                    if piece := choice.get("delta", {}).get("content"):
                        yield piece
                    finished = finished or bool(choice.get("finish_reason"))
            if not finished:
                raise ModelUnavailable(
                    "The answer was cut off because the language model stopped responding."
                )

    def healthy(self) -> bool:
        try:
            return self.client.get("/v1/models", timeout=3).is_success
        except httpx.HTTPError:
            return False


@lru_cache
def get_chat_model() -> ChatModel:
    settings = get_settings()
    if settings.llm_provider == "ollama":
        return OllamaChatModel(settings)
    if settings.llm_provider == "openai":
        return OpenAICompatibleChatModel(settings)
    from app.llm.fakes import FakeChatModel

    return FakeChatModel()
