"""HTTP helpers with exponential backoff for 429 and 5xx."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 5
BASE_DELAY_S = 1.0
BACKOFF_FACTOR = 2.0


class HttpRetryError(Exception):
    """Request failed after retries."""


def request_with_retry(
    send: Callable[[], httpx.Response],
    *,
    sleeper: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    delay = BASE_DELAY_S
    last: httpx.Response | None = None
    last_exc: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = send()
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == MAX_ATTEMPTS:
                raise HttpRetryError(f"HTTP request failed after {MAX_ATTEMPTS} attempts.") from exc
            sleeper(delay)
            delay *= BACKOFF_FACTOR
            continue
        last = response
        if response.status_code not in RETRY_STATUS:
            return response
        if attempt == MAX_ATTEMPTS:
            break
        sleeper(delay)
        delay *= BACKOFF_FACTOR
    status = last.status_code if last is not None else "error"
    raise HttpRetryError(f"HTTP {status} after {MAX_ATTEMPTS} attempts.") from last_exc


def json_body(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise HttpRetryError(f"Non-JSON response ({response.status_code}).") from exc
    if not isinstance(payload, dict):
        raise HttpRetryError("Expected a JSON object response.")
    return payload
