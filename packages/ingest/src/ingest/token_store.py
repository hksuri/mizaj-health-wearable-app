"""Persist OAuth tokens in the OS keychain. Never log token values."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import keyring

from ingest.settings import KEYRING_SERVICE


class ReauthRequired(Exception):
    """Refresh token is missing or rejected; operator must run ingest auth."""


@dataclass
class StoredTokens:
    refresh_token: str
    access_token: str | None = None
    expiry_utc: str | None = None
    health_user_id: str | None = None

    def access_expired(self, *, skew_seconds: int = 60) -> bool:
        if not self.access_token or not self.expiry_utc:
            return True
        expiry = datetime.fromisoformat(self.expiry_utc)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        return datetime.now(UTC) >= expiry - timedelta(seconds=skew_seconds)


class TokenBackend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...


class KeyringBackend:
    def get_password(self, service: str, username: str) -> str | None:
        return keyring.get_password(service, username)

    def set_password(self, service: str, username: str, password: str) -> None:
        keyring.set_password(service, username, password)


class MemoryBackend:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._data.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._data[(service, username)] = password


DEFAULT_USERNAME = "default"


class TokenStore:
    def __init__(
        self,
        backend: TokenBackend | None = None,
        *,
        username: str = DEFAULT_USERNAME,
    ) -> None:
        self._backend = backend or KeyringBackend()
        self.username = username

    def load(self) -> StoredTokens | None:
        raw = self._backend.get_password(KEYRING_SERVICE, self.username)
        if not raw:
            return None
        payload = json.loads(raw)
        return StoredTokens(
            refresh_token=str(payload["refresh_token"]),
            access_token=payload.get("access_token"),
            expiry_utc=payload.get("expiry_utc"),
            health_user_id=payload.get("health_user_id"),
        )

    def save(self, tokens: StoredTokens) -> None:
        self._backend.set_password(
            KEYRING_SERVICE,
            self.username,
            json.dumps(asdict(tokens)),
        )
        if tokens.health_user_id and tokens.health_user_id != self.username:
            # Keep a stable alias under the health user id as well (LLD A1).
            self._backend.set_password(
                KEYRING_SERVICE,
                tokens.health_user_id,
                json.dumps(asdict(tokens)),
            )

    def require(self) -> StoredTokens:
        tokens = self.load()
        if tokens is None or not tokens.refresh_token:
            raise ReauthRequired("No refresh token in the keychain. Run `ingest auth`.")
        return tokens
