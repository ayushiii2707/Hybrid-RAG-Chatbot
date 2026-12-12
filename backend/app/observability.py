"""Structured logs, request ids and Prometheus metrics."""

import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from prometheus_client import Counter, Gauge, Histogram

request_id: ContextVar[str] = ContextVar("request_id", default="-")

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_SECONDS = Histogram("http_request_seconds", "Time to first byte of the response", ["route"])
CHAT_ANSWERS = Counter("chat_answers_total", "Answers by route and outcome", ["route", "status"])
STAGE_SECONDS = Histogram(
    "chat_stage_seconds",
    "Time spent in each chat stage",
    ["stage"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
DOCUMENTS = Counter("documents_processed_total", "Ingested documents by outcome", ["status"])
QUEUE_DEPTH = Gauge("documents_queued", "Documents waiting to be processed")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id.get(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # These repeat every request and would log full URLs.
    for noisy in ("httpx", "httpx2", "httpcore", "uvicorn.access", "pdfminer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class Trace:
    """Collects stage timings and facts for one answer."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.data: dict[str, Any] = {"request_id": request_id.get(), "ms": {}}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed = time.perf_counter() - start
            self.data["ms"][name] = round(elapsed * 1000)
            STAGE_SECONDS.labels(name).observe(elapsed)

    def mark(self, name: str) -> None:
        self.data["ms"][name] = round((time.perf_counter() - self.started) * 1000)

    def set(self, **facts: Any) -> None:
        self.data.update(facts)
