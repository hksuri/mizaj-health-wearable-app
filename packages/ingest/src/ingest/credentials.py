"""Load Google OAuth client JSON from a path outside the repo."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class CredentialsError(Exception):
    """Raised when the client JSON is missing or malformed."""


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str
    redirect_uris: tuple[str, ...]


def load_oauth_client(path: Path) -> OAuthClient:
    if not path.is_file():
        raise CredentialsError(
            f"OAuth client JSON not found at {path}. "
            "Download it from Google Cloud and save it outside the repo "
            "(default: ~/.config/mizaj/client_secret.json)."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CredentialsError(f"OAuth client JSON at {path} is not valid JSON.") from exc

    block = payload.get("web") or payload.get("installed")
    if not isinstance(block, dict):
        raise CredentialsError(
            f"OAuth client JSON at {path} must contain a 'web' object "
            "(Web application client, HLD D4)."
        )
    client_id = block.get("client_id")
    client_secret = block.get("client_secret")
    if not isinstance(client_id, str) or not client_id:
        raise CredentialsError("OAuth client JSON is missing client_id.")
    if not isinstance(client_secret, str) or not client_secret:
        raise CredentialsError("OAuth client JSON is missing client_secret.")
    uris_raw = block.get("redirect_uris") or []
    redirect_uris = tuple(u for u in uris_raw if isinstance(u, str))
    return OAuthClient(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uris=redirect_uris,
    )
