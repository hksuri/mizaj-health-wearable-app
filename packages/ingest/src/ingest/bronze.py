"""Write immutable bronze JSON exactly as returned by the API."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any


def bronze_dir(data_root: Path, product_type: str, day: date) -> Path:
    return data_root / "bronze" / product_type / f"dt={day.isoformat()}"


def request_id(fingerprint: str) -> str:
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]


def write_bronze(
    data_root: Path,
    product_type: str,
    day: date,
    fingerprint: str,
    payload: dict[str, Any],
) -> Path:
    folder = bronze_dir(data_root, product_type, day)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{request_id(fingerprint)}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def iter_bronze_files(data_root: Path, product_type: str) -> list[Path]:
    root = data_root / "bronze" / product_type
    if not root.exists():
        return []
    return sorted(root.rglob("*.json"))
