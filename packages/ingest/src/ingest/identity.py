"""Call users.getIdentity and persist the non-secret health user id."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from ingest.settings import IDENTITY_URL, identity_path


class IdentityError(Exception):
    """Identity lookup failed."""


class AccountNotLinked(IdentityError):
    """Google account is not linked to a Google Health profile."""


@dataclass(frozen=True)
class Identity:
    health_user_id: str
    legacy_user_id: str | None
    name: str | None


def _reason(payload: dict[str, Any]) -> str | None:
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    details = error.get("details") or []
    if isinstance(details, list):
        for item in details:
            if isinstance(item, dict) and item.get("reason"):
                return str(item["reason"])
    message = str(error.get("message") or "")
    if "ACCOUNT_NOT_LINKED" in message or "not linked to Google Health" in message:
        return "ACCOUNT_NOT_LINKED"
    return None


def fetch_identity(access_token: str, http: httpx.Client | None = None) -> Identity:
    client = http or httpx.Client(timeout=30)
    close = http is None
    try:
        response = client.get(
            IDENTITY_URL,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    finally:
        if close:
            client.close()
    try:
        payload = response.json()
    except ValueError as exc:
        raise IdentityError(
            f"Identity endpoint returned non-JSON ({response.status_code})."
        ) from exc
    if not isinstance(payload, dict):
        raise IdentityError("Identity endpoint returned an unexpected payload.")
    if response.status_code == 400 and _reason(payload) == "ACCOUNT_NOT_LINKED":
        raise AccountNotLinked(
            "Your Google Account isn't linked to Google Health yet. Open the Google Health "
            "mobile app, tap Sign in with Google, create a profile or migrate your Fitbit "
            "account, then run `ingest auth` again. "
            "Help: https://fitbit.google.com/auth/signup"
        )
    if response.status_code >= 400:
        raise IdentityError(f"Identity request failed with HTTP {response.status_code}.")
    health_user_id = payload.get("healthUserId")
    if not isinstance(health_user_id, str) or not health_user_id:
        raise IdentityError("Identity response missing healthUserId.")
    legacy = payload.get("legacyUserId")
    name = payload.get("name")
    return Identity(
        health_user_id=health_user_id,
        legacy_user_id=legacy if isinstance(legacy, str) else None,
        name=name if isinstance(name, str) else None,
    )


def save_identity(identity: Identity) -> None:
    path = identity_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "healthUserId": identity.health_user_id,
                "legacyUserId": identity.legacy_user_id,
                "name": identity.name,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
