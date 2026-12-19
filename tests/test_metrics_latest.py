from datetime import date
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from mizaj.agent.tools import latest_home_metrics
from mizaj.data.gold_build import build_gold
from mizaj.main import app

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SILVER = ROOT / "tests" / "fixtures" / "synthetic" / "silver"


def test_latest_home_metrics_from_synthetic_gold(tmp_path: Path) -> None:
    published = build_gold(
        silver_root=FIXTURE_SILVER,
        published_path=tmp_path / "health.duckdb",
        staging_path=tmp_path / "staging.duckdb",
    )
    con = duckdb.connect(str(published), read_only=True)
    try:
        today = date(2099, 1, 1)
        out = latest_home_metrics(con, today=today)
        by_id = {m["id"]: m for m in out["metrics"]}
        assert set(by_id) == {"resting_hr_bpm", "sleep_min", "steps", "active_min"}
        for metric in by_id.values():
            assert metric["value"] is not None
            assert metric["date"] is not None
            expected = con.execute(
                f"""
                SELECT date, {metric["id"]}
                FROM daily_summary
                WHERE {metric["id"]} IS NOT NULL AND date < ?
                ORDER BY date DESC
                LIMIT 1
                """,
                [today],
            ).fetchone()
            assert expected is not None
            assert metric["date"] == expected[0].isoformat()
            assert metric["value"] == float(expected[1])
            assert metric["series"]
            assert metric["series"][-1]["date"] == metric["date"]
            assert all(point["date"] < today.isoformat() for point in metric["series"])
    finally:
        con.close()


def test_home_metrics_skip_today_partial_day(tmp_path: Path) -> None:
    published = tmp_path / "partial.duckdb"
    con = duckdb.connect(str(published))
    con.execute(
        """
        CREATE TABLE daily_summary AS
        SELECT * FROM (
          VALUES
            (DATE '2026-12-18', 8000, 40, 60.0, 420.0, 90.0),
            (DATE '2026-12-19', 9000, 50, 59.0, 430.0, 91.0),
            (DATE '2026-12-20', 16, 0, 70.0, 100.0, 80.0)
        ) AS t(date, steps, active_min, resting_hr_bpm, sleep_min, sleep_efficiency_pct)
        """
    )
    con.close()
    gold = duckdb.connect(str(published), read_only=True)
    try:
        out = latest_home_metrics(gold, today=date(2026, 12, 20))
        by_id = {m["id"]: m for m in out["metrics"]}
        assert by_id["steps"]["value"] == 9000
        assert by_id["steps"]["date"] == "2026-12-19"
        assert by_id["active_min"]["value"] == 50
        assert all(point["date"] != "2026-12-20" for point in by_id["steps"]["series"])
    finally:
        gold.close()


def test_resting_hr_delta_is_percent_of_prior_week(tmp_path: Path) -> None:
    published = tmp_path / "rhr.duckdb"
    con = duckdb.connect(str(published))
    rows = []
    for day in range(1, 8):
        rows.append(f"(DATE '2026-12-{day:02d}', 8000, 40, 60.0, 420.0, 90.0)")
    for day in range(8, 15):
        rows.append(f"(DATE '2026-12-{day:02d}', 8000, 40, 66.0, 420.0, 90.0)")
    con.execute(
        f"""
        CREATE TABLE daily_summary AS
        SELECT * FROM (
          VALUES {", ".join(rows)}
        ) AS t(date, steps, active_min, resting_hr_bpm, sleep_min, sleep_efficiency_pct)
        """
    )
    con.close()
    gold = duckdb.connect(str(published), read_only=True)
    try:
        out = latest_home_metrics(gold, today=date(2026, 12, 15))
        by_id = {m["id"]: m for m in out["metrics"]}
        assert by_id["resting_hr_bpm"]["delta"] == 10.0
        assert by_id["steps"]["delta"] == 0.0
        assert by_id["sleep_min"]["delta"] == 0.0
        assert by_id["active_min"]["delta"] == 0.0
    finally:
        gold.close()


def test_latest_home_metrics_null_when_column_empty(tmp_path: Path) -> None:
    published = tmp_path / "empty.duckdb"
    con = duckdb.connect(str(published))
    con.execute(
        """
        CREATE TABLE daily_summary AS
        SELECT DATE '2026-01-01' AS date,
               CAST(NULL AS INTEGER) AS steps,
               CAST(NULL AS INTEGER) AS active_min,
               CAST(NULL AS DOUBLE) AS resting_hr_bpm,
               CAST(NULL AS DOUBLE) AS sleep_min,
               CAST(NULL AS DOUBLE) AS sleep_efficiency_pct
        """
    )
    con.close()
    gold = duckdb.connect(str(published), read_only=True)
    try:
        out = latest_home_metrics(gold, today=date(2026, 1, 2))
        assert all(m["value"] is None and m["date"] is None for m in out["metrics"])
    finally:
        gold.close()


def test_metrics_latest_route(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    published = build_gold(
        silver_root=FIXTURE_SILVER,
        published_path=tmp_path / "health.duckdb",
        staging_path=tmp_path / "staging.duckdb",
    )
    monkeypatch.setattr("mizaj.data.duckdb.settings.duckdb_path", published)
    client = TestClient(app)
    response = client.get("/api/metrics/latest")
    assert response.status_code == 200
    body = response.json()
    assert len(body["metrics"]) == 4
    assert all("series" in item and "delta" in item for item in body["metrics"])
