"""End-to-end ingest auth: browser consent, token store, identity check."""

from __future__ import annotations

from pathlib import Path

import httpx

from ingest.credentials import load_oauth_client
from ingest.identity import AccountNotLinked, fetch_identity, save_identity
from ingest.oauth import (
    build_authorization_url,
    capture_authorization_code,
    exchange_code,
    open_browser,
)
from ingest.settings import credentials_path, redirect_uri
from ingest.token_store import StoredTokens, TokenStore


def run_auth(
    *,
    credentials: Path | None = None,
    redirect: str | None = None,
    paste: bool | None = None,
    open_browser_fn=open_browser,
    prompt=input,
    http: httpx.Client | None = None,
    store: TokenStore | None = None,
) -> StoredTokens:
    path = credentials_path(credentials)
    client = load_oauth_client(path)
    redirect_value = redirect_uri(redirect)
    if client.redirect_uris and redirect_value not in client.redirect_uris:
        print(
            f"Warning: redirect URI {redirect_value} is not listed in the client JSON. "
            "It must still be added as an Authorized redirect URI in Google Cloud Console."
        )
    use_paste = True if paste is None else paste
    if paste is None:
        host = redirect_value.split("://", 1)[-1]
        use_paste = not (host.startswith("127.0.0.1") or host.startswith("localhost"))

    url = build_authorization_url(client, redirect_value, prompt_consent=True)
    print("Opening the system browser for Google sign-in.")
    print(f"If it does not open, visit:\n{url}\n")
    open_browser_fn(url)
    code = capture_authorization_code(redirect_value, paste=use_paste, prompt=prompt)
    tokens = exchange_code(client, code, redirect_value, http=http)
    identity = fetch_identity(tokens.access_token or "", http=http)
    tokens.health_user_id = identity.health_user_id
    store = store or TokenStore()
    store.save(tokens)
    save_identity(identity)
    return tokens


__all__ = ["AccountNotLinked", "run_auth"]
