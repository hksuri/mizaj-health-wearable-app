"""ingest_checkpoint.json read/write."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ingest.settings import DATA_TYPES


def checkpoint_path(data_root: Path) -> Path:
    return data_root / "ingest_checkpoint.json"


def empty_checkpoint() -> dict[str, Any]:
    return {
        "version": 1,
        "data_types": {
            name: {
                "last_success_end_date": None,
                "last_run_at": None,
                "last_error": None,
            }
            for name in DATA_TYPES
        },
    }


def load_checkpoint(data_root: Path) -> dict[str, Any]:
    path = checkpoint_path(data_root)
    if not path.is_file():
        return empty_checkpoint()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return empty_checkpoint()
    base = empty_checkpoint()
    types = payload.get("data_types")
    if isinstance(types, dict):
        for name in DATA_TYPES:
            if name in types and isinstance(types[name], dict):
                base["data_types"][name].update(types[name])
    return base


def save_checkpoint(data_root: Path, payload: dict[str, Any]) -> None:
    path = checkpoint_path(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def mark_success(data_root: Path, data_type: str, end_inclusive: date) -> None:
    payload = load_checkpoint(data_root)
    payload["data_types"][data_type] = {
        "last_success_end_date": end_inclusive.isoformat(),
        "last_run_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "last_error": None,
    }
    save_checkpoint(data_root, payload)


def mark_error(data_root: Path, data_type: str, message: str) -> None:
    payload = load_checkpoint(data_root)
    current = payload["data_types"].setdefault(data_type, {})
    current["last_run_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    current["last_error"] = message
    save_checkpoint(data_root, payload)


def last_success(data_root: Path, data_type: str) -> date | None:
    payload = load_checkpoint(data_root)
    raw = payload["data_types"].get(data_type, {}).get("last_success_end_date")
    if not raw:
        return None
    return date.fromisoformat(str(raw))
