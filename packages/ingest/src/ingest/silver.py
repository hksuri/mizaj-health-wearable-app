"""Transform bronze JSON into validated silver Parquet."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, Field, field_validator

from ingest.bronze import iter_bronze_files
from ingest.parse import (
    active_min_from_rollup_point,
    resting_hr_from_point,
    sleep_from_point,
    steps_from_rollup_point,
)


class DailyMetricRow(BaseModel):
    local_date: date
    steps: int | None = Field(default=None, ge=0)
    active_min: int | None = Field(default=None, ge=0)
    resting_hr_bpm: float | None = None
    source_bronze_paths: list[str]
    ingested_at_utc: datetime

    @field_validator("resting_hr_bpm")
    @classmethod
    def _warn_range(cls, value: float | None) -> float | None:
        return value


class SleepSessionRow(BaseModel):
    session_id: str
    local_date: date
    start_utc: datetime
    end_utc: datetime
    duration_min: float = Field(ge=0)
    deep_min: float | None = Field(default=None, ge=0)
    rem_min: float | None = Field(default=None, ge=0)
    light_min: float | None = Field(default=None, ge=0)
    awake_min: float | None = Field(default=None, ge=0)
    efficiency_pct: float | None = Field(default=None, ge=0, le=100)
    ingested_at_utc: datetime


class SilverError(Exception):
    """Silver transform failed validation."""


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SilverError(f"Bronze file {path} is not a JSON object.")
    return payload


def _pages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    # Live bronze stores the raw API page. Tests may wrap pages for convenience.
    if "pages" in payload and isinstance(payload["pages"], list):
        return [p for p in payload["pages"] if isinstance(p, dict)]
    return [payload]


def _rel(path: Path, data_root: Path) -> str:
    try:
        return str(path.relative_to(data_root))
    except ValueError:
        return str(path)


def _merge_daily(
    rows: dict[date, dict[str, Any]],
    day: date,
    field: str,
    value: int | float | None,
    source: str,
    ingested_at: datetime,
) -> None:
    current = rows.setdefault(
        day,
        {
            "local_date": day,
            "steps": None,
            "active_min": None,
            "resting_hr_bpm": None,
            "source_bronze_paths": [],
            "ingested_at_utc": ingested_at,
        },
    )
    if value is not None:
        current[field] = value
    if source not in current["source_bronze_paths"]:
        current["source_bronze_paths"].append(source)
    if ingested_at >= current["ingested_at_utc"]:
        current["ingested_at_utc"] = ingested_at


def collect_daily(data_root: Path, ingested_at: datetime) -> tuple[list[DailyMetricRow], bool]:
    rows: dict[date, dict[str, Any]] = {}
    saw_payload = False

    for path in iter_bronze_files(data_root, "steps"):
        payload = _load_json(path)
        source = _rel(path, data_root)
        for page in _pages(payload):
            points = page.get("rollupDataPoints") or []
            if points:
                saw_payload = True
            if not isinstance(points, list):
                continue
            for point in points:
                if not isinstance(point, dict):
                    continue
                parsed = steps_from_rollup_point(point)
                if parsed is None:
                    continue
                day, steps = parsed
                _merge_daily(rows, day, "steps", steps, source, ingested_at)

    for path in iter_bronze_files(data_root, "active_minutes"):
        payload = _load_json(path)
        source = _rel(path, data_root)
        for page in _pages(payload):
            points = page.get("rollupDataPoints") or []
            if points:
                saw_payload = True
            if not isinstance(points, list):
                continue
            for point in points:
                if not isinstance(point, dict):
                    continue
                parsed = active_min_from_rollup_point(point)
                if parsed is None:
                    continue
                day, active = parsed
                _merge_daily(rows, day, "active_min", active, source, ingested_at)

    for path in iter_bronze_files(data_root, "daily_resting_heart_rate"):
        payload = _load_json(path)
        source = _rel(path, data_root)
        for page in _pages(payload):
            points = page.get("dataPoints") or []
            if points:
                saw_payload = True
            if not isinstance(points, list):
                continue
            for point in points:
                if not isinstance(point, dict):
                    continue
                parsed = resting_hr_from_point(point)
                if parsed is None:
                    continue
                day, bpm = parsed
                _merge_daily(rows, day, "resting_hr_bpm", bpm, source, ingested_at)

    validated = [DailyMetricRow.model_validate(row) for row in rows.values()]
    validated.sort(key=lambda r: r.local_date)
    return validated, saw_payload


def collect_sleep(data_root: Path, ingested_at: datetime) -> tuple[list[SleepSessionRow], bool]:
    by_id: dict[str, SleepSessionRow] = {}
    saw_payload = False
    for path in iter_bronze_files(data_root, "sleep"):
        payload = _load_json(path)
        for page in _pages(payload):
            points = page.get("dataPoints") or []
            if points:
                saw_payload = True
            if not isinstance(points, list):
                continue
            for point in points:
                if not isinstance(point, dict):
                    continue
                parsed = sleep_from_point(point)
                if parsed is None:
                    continue
                parsed["ingested_at_utc"] = ingested_at
                row = SleepSessionRow.model_validate(parsed)
                by_id[row.session_id] = row
    sessions = sorted(by_id.values(), key=lambda r: (r.local_date, r.session_id))
    return sessions, saw_payload


def _write_partitioned(table: pa.Table, silver_root: Path, name: str, date_col: str) -> None:
    dataset = silver_root / name
    if dataset.exists():
        shutil.rmtree(dataset)
    if table.num_rows == 0:
        dataset.mkdir(parents=True, exist_ok=True)
        empty_dir = dataset / "month=1970-01"
        empty_dir.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, empty_dir / "part-000.parquet")
        return
    dates = table.column(date_col).to_pylist()
    months = sorted({(d.year, d.month) for d in dates})
    for year, month in months:
        mask = [(d.year == year and d.month == month) for d in dates]
        part = table.filter(pa.array(mask))
        out = dataset / f"month={year:04d}-{month:02d}"
        out.mkdir(parents=True, exist_ok=True)
        pq.write_table(part, out / "part-000.parquet")


DAILY_SCHEMA = pa.schema(
    [
        ("local_date", pa.date32()),
        ("steps", pa.int64()),
        ("active_min", pa.int64()),
        ("resting_hr_bpm", pa.float64()),
        ("source_bronze_paths", pa.list_(pa.string())),
        ("ingested_at_utc", pa.timestamp("us", tz="UTC")),
    ]
)

SLEEP_SCHEMA = pa.schema(
    [
        ("session_id", pa.string()),
        ("local_date", pa.date32()),
        ("start_utc", pa.timestamp("us", tz="UTC")),
        ("end_utc", pa.timestamp("us", tz="UTC")),
        ("duration_min", pa.float64()),
        ("deep_min", pa.float64()),
        ("rem_min", pa.float64()),
        ("light_min", pa.float64()),
        ("awake_min", pa.float64()),
        ("efficiency_pct", pa.float64()),
        ("ingested_at_utc", pa.timestamp("us", tz="UTC")),
    ]
)


def write_silver(data_root: Path, silver_root: Path | None = None) -> tuple[int, int]:
    silver_root = silver_root or (data_root / "silver")
    ingested_at = datetime.now(UTC)
    daily_rows, daily_payload = collect_daily(data_root, ingested_at)
    sleep_rows, sleep_payload = collect_sleep(data_root, ingested_at)
    if daily_payload and not daily_rows:
        raise SilverError(
            "Bronze daily payloads were non-empty but silver daily_metrics has 0 rows."
        )
    if sleep_payload and not sleep_rows:
        raise SilverError(
            "Bronze sleep payloads were non-empty but silver sleep_sessions has 0 rows."
        )

    daily_table = pa.Table.from_pylist(
        [row.model_dump() for row in daily_rows],
        schema=DAILY_SCHEMA,
    )
    sleep_table = pa.Table.from_pylist(
        [row.model_dump() for row in sleep_rows],
        schema=SLEEP_SCHEMA,
    )
    silver_root.mkdir(parents=True, exist_ok=True)
    _write_partitioned(daily_table, silver_root, "daily_metrics", "local_date")
    _write_partitioned(sleep_table, silver_root, "sleep_sessions", "local_date")
    return daily_table.num_rows, sleep_table.num_rows
