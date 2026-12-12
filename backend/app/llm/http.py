"""HTTP calls to model servers. Retries only happen before any output has been produced."""

import logging
import random
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from app.errors import ModelBusy, ModelUnavailable

logger = logging.getLogger(__name__)

ATTEMPTS = 3
RETRYABLE = {408, 429, 500, 502, 503, 504}


def _send(client: httpx.Client, path: str, body: dict[str, Any], stream: bool) -> httpx.Response:
    for attempt in range(1, ATTEMPTS + 1):
        busy = False
        try:
            response = client.send(client.build_request("POST", path, json=body), stream=stream)
        except httpx.TransportError as exc:
            reason = type(exc).__name__
            # A timeout means the server is already working on it; asking again would only add load.
            if isinstance(exc, httpx.ReadTimeout):
                attempt = ATTEMPTS
        else:
            if response.is_success:
                return response
            response.read()
            response.close()
            reason = f"HTTP {response.status_code}: {response.text[:200]}"
            busy = response.status_code == 429
            if response.status_code not in RETRYABLE:
                attempt = ATTEMPTS
        if attempt >= ATTEMPTS:
            break
        logger.warning("Model call %s failed (%s), retrying", path, reason)
        time.sleep(0.5 * 2 ** (attempt - 1) + random.uniform(0, 0.25))  # noqa: S311
    logger.error("Model call %s failed: %s", path, reason)
    raise ModelBusy() if busy else ModelUnavailable()


def post_json(client: httpx.Client, path: str, body: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = _send(client, path, body, stream=False).json()
    return result


@contextmanager
def open_stream(client: httpx.Client, path: str, body: dict[str, Any]) -> Iterator[httpx.Response]:
    response = _send(client, path, body, stream=True)
    try:
        yield response
    except httpx.TransportError as exc:
        logger.error("Model stream broke: %s", type(exc).__name__)
        raise ModelUnavailable(
            "The answer was cut off because the language model stopped responding."
        ) from exc
    finally:
        response.close()
