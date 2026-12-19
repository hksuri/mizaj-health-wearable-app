from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from ingest.bronze import write_bronze
from ingest.checkpoint import last_success, load_checkpoint
from ingest.pipeline import build_from_bronze, pull_range, sync_from_checkpoint
from ingest.silver import write_silver

ROOT = Path(__file__).resolve().parents[1]
SHAPES = ROOT / "tests" / "fixtures" / "api_shapes"


def _load(name: str) -> dict[str, Any]:
    return json.loads((SHAPES / name).read_text(encoding="utf-8"))


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def daily_rollup(
        self,
        data_type: str,
        start: date,
        end_exclusive: date,
    ) -> list[dict[str, Any]]:
        self.calls.append(f"rollup:{data_type}:{start}:{end_exclusive}")
        if data_type == "steps":
            return [_load("steps_daily_rollup.json")]
        if data_type == "active-minutes":
            return [_load("active_minutes_daily_rollup.json")]
        raise AssertionError(data_type)

    def list_or_reconcile(
        self,
        data_type: str,
        filter_expr: str,
        *,
        reconcile: bool,
        page_size: int,
    ) -> list[dict[str, Any]]:
        self.calls.append(f"{'reconcile' if reconcile else 'list'}:{data_type}")
        if data_type == "sleep":
            return [_load("sleep_reconcile.json")]
        if data_type == "daily-resting-heart-rate":
            return [_load("daily_resting_heart_rate.json")]
        raise AssertionError(data_type)


def test_silver_and_gold_from_doc_shapes(tmp_path: Path) -> None:
    write_bronze(tmp_path, "steps", date(2026, 2, 26), "steps-1", _load("steps_daily_rollup.json"))
    write_bronze(
        tmp_path,
        "active_minutes",
        date(2026, 2, 26),
        "active-1",
        _load("active_minutes_daily_rollup.json"),
    )
    write_bronze(
        tmp_path,
        "daily_resting_heart_rate",
        date(2026, 2, 26),
        "hr-1",
        _load("daily_resting_heart_rate.json"),
    )
    write_bronze(tmp_path, "sleep", date(2026, 2, 26), "sleep-1", _load("sleep_reconcile.json"))

    n_daily, n_sleep = write_silver(tmp_path)
    assert n_daily >= 2
    assert n_sleep == 1
    published = build_from_bronze(tmp_path)
    con = duckdb.connect(str(published), read_only=True)
    try:
        row = con.execute(
            "SELECT steps, active_min, resting_hr_bpm, sleep_min FROM daily_summary "
            "WHERE date = DATE '2026-02-26'"
        ).fetchone()
        assert row is not None
        assert row[0] == 3822
        assert row[1] == 45
        assert row[2] == 58
        assert row[3] == 455
        omitted = con.execute(
            "SELECT steps FROM daily_summary WHERE date = DATE '2026-02-27'"
        ).fetchone()
        assert omitted is not None
        assert omitted[0] is None
    finally:
        con.close()


def test_backfill_checkpoint_and_idempotent_rerun(tmp_path: Path) -> None:
    api = FakeApi()
    pull_range(api, date(2026, 2, 26), end_inclusive=date(2026, 2, 27), data_root=tmp_path)
    first = last_success(tmp_path, "steps")
    assert first == date(2026, 2, 27)
    bronze_files = list((tmp_path / "bronze").rglob("*.json"))
    assert bronze_files
    pull_range(api, date(2026, 2, 26), end_inclusive=date(2026, 2, 27), data_root=tmp_path)
    bronze_files_again = list((tmp_path / "bronze").rglob("*.json"))
    assert len(bronze_files_again) == len(bronze_files)
    checkpoint = load_checkpoint(tmp_path)
    assert checkpoint["data_types"]["sleep"]["last_error"] is None


def test_sync_requires_checkpoint(tmp_path: Path) -> None:
    api = FakeApi()
    try:
        sync_from_checkpoint(api, data_root=tmp_path)
        raise AssertionError("expected failure")
    except Exception as exc:  # noqa: BLE001
        assert "backfill" in str(exc)


def test_sync_resumes_from_checkpoint(tmp_path: Path) -> None:
    api = FakeApi()
    pull_range(api, date(2026, 2, 26), end_inclusive=date(2026, 2, 26), data_root=tmp_path)
    start = sync_from_checkpoint(api, data_root=tmp_path)
    assert start == date(2026, 2, 26)
