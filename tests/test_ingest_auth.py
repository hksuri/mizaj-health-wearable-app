from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from ingest.auth_flow import run_auth
from ingest.credentials import CredentialsError, load_oauth_client
from ingest.identity import AccountNotLinked, fetch_identity
from ingest.oauth import build_authorization_url, parse_authorization_response
from ingest.settings import SCOPES
from ingest.token_store import MemoryBackend, TokenStore

ROOT = Path(__file__).resolve().parents[1]
CLIENT_JSON = ROOT / "tests" / "fixtures" / "oauth" / "client_secret.example.json"


def test_load_oauth_client() -> None:
    client = load_oauth_client(CLIENT_JSON)
    assert client.client_id.endswith(".apps.googleusercontent.com")
    assert "https://www.google.com" in client.redirect_uris


def test_missing_credentials(tmp_path: Path) -> None:
    with pytest.raises(CredentialsError):
        load_oauth_client(tmp_path / "missing.json")


def test_authorization_url_contains_required_params() -> None:
    client = load_oauth_client(CLIENT_JSON)
    url = build_authorization_url(client, "https://www.google.com")
    assert "response_type=code" in url
    assert "access_type=offline" in url
    assert "prompt=consent" in url
    for scope in SCOPES:
        assert scope.replace(":", "%3A").replace("/", "%2F") in url or scope in url


def test_parse_redirect_url() -> None:
    code = parse_authorization_response(
        "https://www.google.com/?code=abc123&scope=https://www.googleapis.com/auth/googlehealth.sleep.readonly"
    )
    assert code == "abc123"


def test_identity_account_not_linked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "message": "The account is not linked to Google Health.",
                    "status": "FAILED_PRECONDITION",
                    "details": [{"reason": "ACCOUNT_NOT_LINKED"}],
                }
            },
        )

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http:
        with pytest.raises(AccountNotLinked):
            fetch_identity("token", http=http)


def test_run_auth_stores_refresh_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(
                200,
                json={
                    "access_token": "access",
                    "refresh_token": "refresh",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        return httpx.Response(
            200,
            json={"name": "users/me/identity", "healthUserId": "user-1", "legacyUserId": "L1"},
        )

    store = TokenStore(MemoryBackend())
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        tokens = run_auth(
            credentials=CLIENT_JSON,
            redirect="https://www.google.com",
            paste=True,
            open_browser_fn=lambda _url: None,
            prompt=lambda _msg: "https://www.google.com/?code=the-code",
            http=http,
            store=store,
        )
    assert tokens.refresh_token == "refresh"
    loaded = store.load()
    assert loaded is not None
    assert loaded.health_user_id == "user-1"
    identity_file = tmp_path / ".config" / "mizaj" / "identity.json"
    payload = json.loads(identity_file.read_text(encoding="utf-8"))
    assert payload["healthUserId"] == "user-1"
    assert "refresh" not in identity_file.read_text(encoding="utf-8")
