"""Parse Google Health JSON into silver-ready values. FREEZE_AFTER_SAMPLE markers apply."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any


def as_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        return int(value)
    return None


def as_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        return float(value)
    return None


def civil_date(civil: object) -> date | None:
    if not isinstance(civil, dict):
        return None
    raw_date = civil.get("date")
    if not isinstance(raw_date, dict):
        return None
    year = raw_date.get("year")
    month = raw_date.get("month")
    day = raw_date.get("day")
    if not isinstance(year, int) or not isinstance(month, int) or not isinstance(day, int):
        return None
    return date(year, month, day)


def parse_rfc3339(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_utc_offset(value: object) -> timedelta:
    if not isinstance(value, str) or not value.endswith("s"):
        return timedelta(0)
    try:
        return timedelta(seconds=int(value[:-1]))
    except ValueError:
        return timedelta(0)


def google_date(value: object) -> date | None:
    if not isinstance(value, dict):
        return None
    year = value.get("year")
    month = value.get("month")
    day = value.get("day")
    if not isinstance(year, int) or not isinstance(month, int) or not isinstance(day, int):
        return None
    return date(year, month, day)


# FREEZE_AFTER_SAMPLE: confirm live dailyRollUp field names after first backfill.
def steps_from_rollup_point(point: dict[str, Any]) -> tuple[date, int | None] | None:
    day = civil_date(point.get("civilStartTime"))
    if day is None:
        return None
    steps = point.get("steps")
    if not isinstance(steps, dict):
        return day, None
    return day, as_int(steps.get("countSum"))


# FREEZE_AFTER_SAMPLE: active minutes = MODERATE + VIGOROUS per API calculations docs.
ACTIVE_LEVELS = {"MODERATE", "VIGOROUS"}


def active_min_from_rollup_point(point: dict[str, Any]) -> tuple[date, int | None] | None:
    day = civil_date(point.get("civilStartTime"))
    if day is None:
        return None
    payload = point.get("activeMinutes")
    if not isinstance(payload, dict):
        return day, None
    rows = payload.get("activeMinutesRollupByActivityLevel") or []
    total = 0
    saw = False
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            level = row.get("activityLevel")
            minutes = as_int(row.get("activeMinutesSum"))
            if level in ACTIVE_LEVELS and minutes is not None:
                total += minutes
                saw = True
            elif minutes is not None:
                saw = True
    return day, (total if saw else None)


def resting_hr_from_point(point: dict[str, Any]) -> tuple[date, float | None] | None:
    payload = point.get("dailyRestingHeartRate")
    if not isinstance(payload, dict):
        return None
    day = google_date(payload.get("date"))
    if day is None:
        return None
    bpm = as_float(payload.get("beatsPerMinute"))
    return day, bpm


def _stage_minutes(sleep: dict[str, Any], stage: str) -> float | None:
    summary = sleep.get("summary")
    if isinstance(summary, dict):
        stages = summary.get("stagesSummary") or []
        if isinstance(stages, list):
            for row in stages:
                if isinstance(row, dict) and row.get("type") == stage:
                    minutes = as_float(row.get("minutes"))
                    if minutes is not None:
                        return minutes
    stages = sleep.get("stages") or []
    if not isinstance(stages, list) or not stages:
        return None
    total = 0.0
    found = False
    for row in stages:
        if not isinstance(row, dict) or row.get("type") != stage:
            continue
        start = parse_rfc3339(row.get("startTime"))
        end = parse_rfc3339(row.get("endTime"))
        if start is None or end is None:
            continue
        total += max(0.0, (end - start).total_seconds() / 60.0)
        found = True
    return total if found else None


# FREEZE_AFTER_SAMPLE: session_id from resource name; local_date is local wake date.
def sleep_from_point(point: dict[str, Any]) -> dict[str, Any] | None:
    sleep = point.get("sleep")
    if not isinstance(sleep, dict):
        return None
    interval = sleep.get("interval")
    if not isinstance(interval, dict):
        return None
    start = parse_rfc3339(interval.get("startTime"))
    end = parse_rfc3339(interval.get("endTime"))
    if start is None or end is None or end <= start:
        return None
    offset = parse_utc_offset(interval.get("endUtcOffset") or interval.get("startUtcOffset"))
    local_end = end + offset
    summary = sleep.get("summary") if isinstance(sleep.get("summary"), dict) else {}
    duration = as_float(summary.get("minutesAsleep")) if isinstance(summary, dict) else None
    if duration is None:
        duration = (end - start).total_seconds() / 60.0
    period = as_float(summary.get("minutesInSleepPeriod")) if isinstance(summary, dict) else None
    awake = as_float(summary.get("minutesAwake")) if isinstance(summary, dict) else None
    efficiency = None
    if period and period > 0 and duration is not None:
        efficiency = min(100.0, max(0.0, 100.0 * duration / period))
    name = point.get("name") or point.get("dataPointName")
    session_id = str(name) if name else f"{start.isoformat()}_{end.isoformat()}"
    return {
        "session_id": session_id,
        "local_date": local_end.date(),
        "start_utc": start,
        "end_utc": end,
        "duration_min": float(duration),
        "deep_min": _stage_minutes(sleep, "DEEP"),
        "rem_min": _stage_minutes(sleep, "REM"),
        "light_min": _stage_minutes(sleep, "LIGHT"),
        "awake_min": awake if awake is not None else _stage_minutes(sleep, "AWAKE"),
        "efficiency_pct": efficiency,
    }
