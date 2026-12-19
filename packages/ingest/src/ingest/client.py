"""Google Health API client for v1 ingest pulls."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any, Protocol

import httpx

from ingest.credentials import OAuthClient
from ingest.http_retry import HttpRetryError, json_body, request_with_retry
from ingest.oauth import refresh_access_token
from ingest.settings import HEALTH_BASE
from ingest.token_store import StoredTokens, TokenStore


class HealthApi(Protocol):
    def daily_rollup(
        self,
        data_type: str,
        start: date,
        end_exclusive: date,
    ) -> list[dict[str, Any]]: ...

    def list_or_reconcile(
        self,
        data_type: str,
        filter_expr: str,
        *,
        reconcile: bool,
        page_size: int,
    ) -> list[dict[str, Any]]: ...


def _civil_midnight(day: date) -> dict[str, Any]:
    return {
        "date": {"year": day.year, "month": day.month, "day": day.day},
        "time": {"hours": 0, "minutes": 0, "seconds": 0, "nanos": 0},
    }


class GoogleHealthClient:
    def __init__(
        self,
        oauth_client: OAuthClient,
        store: TokenStore,
        http: httpx.Client | None = None,
    ) -> None:
        self._oauth = oauth_client
        self._store = store
        self._http = http or httpx.Client(timeout=60)
        self._owns_http = http is None

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def _tokens(self) -> StoredTokens:
        tokens = self._store.require()
        if tokens.access_expired():
            tokens = refresh_access_token(self._oauth, tokens, http=self._http)
            self._store.save(tokens)
        return tokens

    def _headers(self) -> dict[str, str]:
        tokens = self._tokens()
        assert tokens.access_token is not None
        return {
            "Authorization": f"Bearer {tokens.access_token}",
            "Accept": "application/json",
        }

    def daily_rollup(
        self,
        data_type: str,
        start: date,
        end_exclusive: date,
    ) -> list[dict[str, Any]]:
        url = f"{HEALTH_BASE}/users/me/dataTypes/{data_type}/dataPoints:dailyRollUp"
        pages: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            body: dict[str, Any] = {
                "range": {
                    "start": _civil_midnight(start),
                    "end": _civil_midnight(end_exclusive),
                },
                "windowSizeDays": 1,
            }
            if page_token:
                body["pageToken"] = page_token
            response = request_with_retry(
                lambda b=body: self._http.post(url, headers=self._headers(), json=b)
            )
            if response.status_code >= 400:
                raise HttpRetryError(
                    f"dailyRollUp {data_type} failed with HTTP {response.status_code}."
                )
            payload = json_body(response)
            pages.append(payload)
            token = payload.get("nextPageToken")
            if not token:
                break
            page_token = str(token)
        return pages

    def list_or_reconcile(
        self,
        data_type: str,
        filter_expr: str,
        *,
        reconcile: bool,
        page_size: int,
    ) -> list[dict[str, Any]]:
        suffix = "dataPoints:reconcile" if reconcile else "dataPoints"
        url = f"{HEALTH_BASE}/users/me/dataTypes/{data_type}/{suffix}"
        pages: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params: dict[str, str | int] = {"pageSize": page_size, "filter": filter_expr}
            if page_token:
                params["pageToken"] = page_token
            response = request_with_retry(
                lambda p=params: self._http.get(url, headers=self._headers(), params=p)
            )
            if response.status_code >= 400:
                raise HttpRetryError(
                    f"{'reconcile' if reconcile else 'list'} {data_type} "
                    f"failed with HTTP {response.status_code}."
                )
            payload = json_body(response)
            pages.append(payload)
            token = payload.get("nextPageToken")
            if not token:
                break
            page_token = str(token)
        return pages


def iter_chunks(start: date, end_inclusive: date, chunk_days: int) -> Iterator[tuple[date, date]]:
    """Yield [chunk_start, chunk_end_exclusive) covering start..end_inclusive."""
    cursor = start
    last_exclusive = end_inclusive + timedelta(days=1)
    while cursor < last_exclusive:
        nxt = min(cursor + timedelta(days=chunk_days), last_exclusive)
        yield cursor, nxt
        cursor = nxt
