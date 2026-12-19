"""Google OAuth 2.0 authorization-code flow for a Web application client."""

from __future__ import annotations

import webbrowser
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ingest.credentials import OAuthClient
from ingest.settings import AUTH_URI, SCOPES, TOKEN_URI
from ingest.token_store import ReauthRequired, StoredTokens


class OAuthError(Exception):
    """OAuth exchange or capture failed."""


def build_authorization_url(
    client: OAuthClient,
    redirect: str,
    *,
    prompt_consent: bool = True,
) -> str:
    params = {
        "client_id": client.client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "access_type": "offline",
        "scope": " ".join(SCOPES),
        "include_granted_scopes": "true",
    }
    if prompt_consent:
        params["prompt"] = "consent"
    return f"{AUTH_URI}?{urlencode(params)}"


def parse_authorization_response(raw: str) -> str:
    text = raw.strip()
    if not text:
        raise OAuthError("Empty authorization response.")
    if "://" in text or text.startswith("?") or "code=" in text:
        parsed = urlparse(text if "://" in text else f"https://placeholder{text}")
        query = parse_qs(parsed.query)
        if "error" in query:
            raise OAuthError(f"Google returned OAuth error: {query['error'][0]}")
        codes = query.get("code")
        if not codes:
            raise OAuthError("Redirect URL did not contain an authorization code.")
        return codes[0]
    return text


def _is_loopback(redirect: str) -> bool:
    host = urlparse(redirect).hostname
    return host in {"127.0.0.1", "localhost"}


def capture_code_via_local_listener(redirect: str, *, timeout_s: float = 300) -> str:
    parsed = urlparse(redirect)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    path = parsed.path or "/"
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            req = urlparse(self.path)
            if req.path != path:
                self.send_response(404)
                self.end_headers()
                return
            query = parse_qs(req.query)
            if "error" in query:
                result["error"] = query["error"][0]
            elif "code" in query:
                result["code"] = query["code"][0]
            body = (
                b"<html><body><p>Mizaj received the Google sign-in. "
                b"You can close this tab and return to the terminal.</p></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A003
            return

    server = HTTPServer((host, port), Handler)
    server.timeout = 1
    deadline = datetime.now(UTC) + timedelta(seconds=timeout_s)
    try:
        while datetime.now(UTC) < deadline and "code" not in result and "error" not in result:
            server.handle_request()
    finally:
        server.server_close()
    if "error" in result:
        raise OAuthError(f"Google returned OAuth error: {result['error']}")
    if "code" not in result:
        raise OAuthError("Timed out waiting for the OAuth redirect.")
    return result["code"]


def capture_authorization_code(
    redirect: str,
    *,
    paste: bool,
    prompt: Any = input,
) -> str:
    if not paste and _is_loopback(redirect):
        return capture_code_via_local_listener(redirect)
    print(
        "After you approve access, Google redirects the browser. "
        "Copy the full URL from the address bar (or just the code= value) and paste it here."
    )
    raw = str(prompt("Redirect URL or authorization code: "))
    return parse_authorization_response(raw)


def open_browser(url: str) -> None:
    webbrowser.open(url, new=1, autoraise=True)


def _token_request(data: dict[str, str], http: httpx.Client | None = None) -> dict[str, Any]:
    client = http or httpx.Client(timeout=30)
    close = http is None
    try:
        response = client.post(TOKEN_URI, data=data)
    finally:
        if close:
            client.close()
    payload: dict[str, Any]
    try:
        payload = response.json()
    except ValueError as exc:
        raise OAuthError(f"Token endpoint returned non-JSON ({response.status_code}).") from exc
    if response.status_code >= 400:
        error = payload.get("error", "unknown_error")
        if error == "invalid_grant":
            raise ReauthRequired("Refresh token was rejected. Run `ingest auth`.")
        raise OAuthError(f"Token endpoint error: {error}")
    return payload


def exchange_code(
    client: OAuthClient,
    code: str,
    redirect: str,
    http: httpx.Client | None = None,
) -> StoredTokens:
    payload = _token_request(
        {
            "code": code,
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
        },
        http=http,
    )
    refresh = payload.get("refresh_token")
    access = payload.get("access_token")
    if not isinstance(refresh, str) or not refresh:
        raise OAuthError(
            "Google did not return a refresh token. Re-run `ingest auth` "
            "(prompt=consent is sent automatically)."
        )
    if not isinstance(access, str) or not access:
        raise OAuthError("Google did not return an access token.")
    expires_in = int(payload.get("expires_in") or 3600)
    expiry = datetime.now(UTC) + timedelta(seconds=expires_in)
    return StoredTokens(
        refresh_token=refresh,
        access_token=access,
        expiry_utc=expiry.isoformat(),
    )


def refresh_access_token(
    client: OAuthClient,
    tokens: StoredTokens,
    http: httpx.Client | None = None,
) -> StoredTokens:
    payload = _token_request(
        {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "refresh_token": tokens.refresh_token,
            "grant_type": "refresh_token",
        },
        http=http,
    )
    access = payload.get("access_token")
    if not isinstance(access, str) or not access:
        raise OAuthError("Refresh response missing access_token.")
    expires_in = int(payload.get("expires_in") or 3600)
    expiry = datetime.now(UTC) + timedelta(seconds=expires_in)
    new_refresh = payload.get("refresh_token")
    return StoredTokens(
        refresh_token=(
            new_refresh if isinstance(new_refresh, str) and new_refresh else tokens.refresh_token
        ),
        access_token=access,
        expiry_utc=expiry.isoformat(),
        health_user_id=tokens.health_user_id,
    )
