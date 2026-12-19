"""Backfill, sync, and silver/gold build."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ingest.bronze import write_bronze
from ingest.checkpoint import last_success, mark_error, mark_success
from ingest.client import HealthApi, iter_chunks
from ingest.settings import CHUNK_DAYS, DAILY_ROLLUP_MAX_DAYS, data_dir
from ingest.silver import write_silver


class PipelineError(Exception):
    """Ingest pipeline failed."""


def _today() -> date:
    return date.today()


def _write_pages(
    data_root: Path,
    product_type: str,
    chunk_start: date,
    fingerprint_prefix: str,
    pages: list[dict[str, Any]],
) -> None:
    for index, page in enumerate(pages):
        fingerprint = f"{fingerprint_prefix}|page={index}"
        write_bronze(data_root, product_type, chunk_start, fingerprint, page)


def _pull_rollup(
    api: HealthApi,
    data_root: Path,
    product_type: str,
    google_type: str,
    start: date,
    end_inclusive: date,
) -> None:
    max_days = DAILY_ROLLUP_MAX_DAYS[product_type]
    chunk_days = min(CHUNK_DAYS, max_days)
    for chunk_start, chunk_end in iter_chunks(start, end_inclusive, chunk_days):
        pages = api.daily_rollup(google_type, chunk_start, chunk_end)
        prefix = f"{google_type}|dailyRollUp|{chunk_start.isoformat()}|{chunk_end.isoformat()}"
        _write_pages(data_root, product_type, chunk_start, prefix, pages)
        mark_success(data_root, product_type, chunk_end - timedelta(days=1))


def _pull_sleep(api: HealthApi, data_root: Path, start: date, end_inclusive: date) -> None:
    end_exclusive = end_inclusive + timedelta(days=1)
    for chunk_start, chunk_end in iter_chunks(start, end_inclusive, CHUNK_DAYS):
        filter_expr = (
            f'sleep.interval.civil_end_time >= "{chunk_start.isoformat()}" AND '
            f'sleep.interval.civil_end_time < "{chunk_end.isoformat()}"'
        )
        pages = api.list_or_reconcile("sleep", filter_expr, reconcile=True, page_size=25)
        prefix = f"sleep|reconcile|{chunk_start.isoformat()}|{chunk_end.isoformat()}"
        _write_pages(data_root, "sleep", chunk_start, prefix, pages)
        mark_success(data_root, "sleep", chunk_end - timedelta(days=1))
    _ = end_exclusive


def _pull_resting_hr(api: HealthApi, data_root: Path, start: date, end_inclusive: date) -> None:
    end_exclusive = end_inclusive + timedelta(days=1)
    for chunk_start, chunk_end in iter_chunks(start, end_inclusive, CHUNK_DAYS):
        filter_expr = (
            f'daily_resting_heart_rate.date >= "{chunk_start.isoformat()}" AND '
            f'daily_resting_heart_rate.date < "{chunk_end.isoformat()}"'
        )
        pages = api.list_or_reconcile(
            "daily-resting-heart-rate",
            filter_expr,
            reconcile=True,
            page_size=1000,
        )
        prefix = (
            f"daily-resting-heart-rate|reconcile|{chunk_start.isoformat()}|{chunk_end.isoformat()}"
        )
        _write_pages(data_root, "daily_resting_heart_rate", chunk_start, prefix, pages)
        mark_success(data_root, "daily_resting_heart_rate", chunk_end - timedelta(days=1))
    _ = end_exclusive


def pull_range(
    api: HealthApi,
    start: date,
    end_inclusive: date | None = None,
    data_root: Path | None = None,
) -> None:
    data_root = data_root or data_dir()
    end_inclusive = end_inclusive or _today()
    if start > end_inclusive:
        raise PipelineError("--since must be on or before today.")
    data_root.mkdir(parents=True, exist_ok=True)
    jobs = (
        ("steps", lambda: _pull_rollup(api, data_root, "steps", "steps", start, end_inclusive)),
        (
            "active_minutes",
            lambda: _pull_rollup(
                api, data_root, "active_minutes", "active-minutes", start, end_inclusive
            ),
        ),
        (
            "daily_resting_heart_rate",
            lambda: _pull_resting_hr(api, data_root, start, end_inclusive),
        ),
        ("sleep", lambda: _pull_sleep(api, data_root, start, end_inclusive)),
    )
    errors: list[str] = []
    for name, job in jobs:
        try:
            job()
        except Exception as exc:  # noqa: BLE001 — persist checkpoint error, then re-raise
            mark_error(data_root, name, str(exc))
            errors.append(f"{name}: {exc}")
            break
    if errors:
        raise PipelineError("; ".join(errors))


def sync_from_checkpoint(api: HealthApi, data_root: Path | None = None) -> date:
    data_root = data_root or data_dir()
    starts: list[date] = []
    for name in ("steps", "active_minutes", "daily_resting_heart_rate", "sleep"):
        last = last_success(data_root, name)
        if last is None:
            raise PipelineError(
                "No ingest checkpoint yet. Run `ingest backfill --since YYYY-MM-DD` first."
            )
        starts.append(last)
    start = min(starts)
    pull_range(api, start, data_root=data_root)
    return start


def build_from_bronze(data_root: Path | None = None) -> Path:
    data_root = data_root or data_dir()
    write_silver(data_root)
    from mizaj.data.gold_build import build_gold

    return build_gold(
        silver_root=data_root / "silver",
        published_path=data_root / "health.duckdb",
        staging_path=data_root / "_staging" / "health.duckdb",
    )
