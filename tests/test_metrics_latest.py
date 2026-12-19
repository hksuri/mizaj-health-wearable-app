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
        out = latest_home_metrics(con)
        by_id = {m["id"]: m for m in out["metrics"]}
        assert set(by_id) == {"resting_hr_bpm", "sleep_min", "steps", "active_min"}
        for metric in by_id.values():
            assert metric["value"] is not None
            assert metric["date"] is not None
            expected = con.execute(
                f"""
                SELECT date, {metric["id"]}
                FROM daily_summary
                WHERE {metric["id"]} IS NOT NULL
                ORDER BY date DESC
                LIMIT 1
                """
            ).fetchone()
            assert expected is not None
            assert metric["date"] == expected[0].isoformat()
            assert metric["value"] == float(expected[1])
    finally:
        con.close()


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
        out = latest_home_metrics(gold)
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
    assert all(item["value"] is not None for item in body["metrics"])
