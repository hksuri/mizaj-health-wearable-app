"""Ingest configuration. Credentials and tokens never live in the repo or .env."""

from __future__ import annotations

import os
from pathlib import Path

KEYRING_SERVICE = "mizaj-google-health"
DEFAULT_REDIRECT_URI = "https://www.google.com"
LOCAL_CALLBACK_PORT = 8765
LOCAL_CALLBACK_PATH = "/callback"
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
HEALTH_BASE = "https://health.googleapis.com/v4"
IDENTITY_URL = f"{HEALTH_BASE}/users/me/identity"

SCOPES = (
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
)

# Product bronze folder -> Google Health dataType path segment.
DATA_TYPES = {
    "steps": "steps",
    "active_minutes": "active-minutes",
    "daily_resting_heart_rate": "daily-resting-heart-rate",
    "sleep": "sleep",
}

# Per-request max range from official dailyRollUp docs.
DAILY_ROLLUP_MAX_DAYS = {
    "steps": 90,
    "active_minutes": 14,
}

# LLD A2 prefers weekly chunks; API max range still caps active-minutes at 14.
CHUNK_DAYS = 7


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "data"))


def credentials_path(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser()
    raw = os.environ.get("MIZAJ_GOOGLE_CLIENT_SECRETS")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / "mizaj" / "client_secret.json"


def redirect_uri(override: str | None = None) -> str:
    if override:
        return override
    return os.environ.get("MIZAJ_OAUTH_REDIRECT_URI", DEFAULT_REDIRECT_URI)


def identity_path() -> Path:
    return Path.home() / ".config" / "mizaj" / "identity.json"
