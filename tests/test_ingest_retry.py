import httpx
import pytest

from ingest.http_retry import HttpRetryError, request_with_retry


def test_retries_then_succeeds() -> None:
    attempts = {"n": 0}

    def send() -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429)
        return httpx.Response(200, json={"ok": True})

    sleeps: list[float] = []
    response = request_with_retry(send, sleeper=sleeps.append)
    assert response.status_code == 200
    assert attempts["n"] == 3
    assert sleeps == [1.0, 2.0]


def test_gives_up_after_five() -> None:
    def send() -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(HttpRetryError):
        request_with_retry(send, sleeper=lambda _d: None)
