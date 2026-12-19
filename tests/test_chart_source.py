from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from mizaj.agent import tools
from mizaj.agent.loop import (
    attach_tool_call_id,
    load_system_prompt,
    resolve_chart_source,
    run_chat_turn,
)
from mizaj.agent.tools import ToolError
from mizaj.data.gold_build import build_gold
from mizaj.db.models import Base, SessionRow

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SILVER = ROOT / "tests" / "fixtures" / "synthetic" / "silver"


@pytest.fixture(scope="module")
def gold_con(tmp_path_factory: pytest.TempPathFactory) -> duckdb.DuckDBPyConnection:
    base = tmp_path_factory.mktemp("gold-chart")
    published = build_gold(
        silver_root=FIXTURE_SILVER,
        published_path=base / "health.duckdb",
        staging_path=base / "staging.duckdb",
    )
    return duckdb.connect(str(published), read_only=True)


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    db = factory()
    db.add(SessionRow(id="session-1"))
    db.commit()
    try:
        yield db
    finally:
        db.close()


def _coverage_window(gold_con: duckdb.DuckDBPyConnection, metric: str) -> tuple[str, str]:
    cov = tools.list_available_metrics(gold_con)["metrics"]
    row = next(m for m in cov if m["name"] == metric)
    last = date.fromisoformat(row["last_date"])
    start = date.fromordinal(last.toordinal() - 29)
    first = date.fromisoformat(row["first_date"])
    if start < first:
        start = first
    return start.isoformat(), last.isoformat()


def test_attach_tool_call_id_on_success_only() -> None:
    ok = attach_tool_call_id("get_metric_series", {"n": 3, "rows": []}, "toolu_series")
    assert ok["tool_call_id"] == "toolu_series"
    err = ToolError(error_code="OUT_OF_COVERAGE", message="outside coverage")
    assert attach_tool_call_id("get_metric_series", err, "toolu_fail") is err
    ack = {"ok": True, "chart_queued": True}
    assert attach_tool_call_id("render_chart", ack, "toolu_chart") is ack


def test_resolve_known_source_call_id() -> None:
    stored = {
        "toolu_a": {"name": "get_metric_series", "result": {"n": 1}, "shape": "series"},
        "toolu_b": {"name": "get_metric_series", "result": {"n": 2}, "shape": "series"},
    }
    source_id, source = resolve_chart_source(stored, {"source_call_id": "toolu_a"})
    assert source_id == "toolu_a"
    assert source is stored["toolu_a"]


def test_resolve_unknown_or_missing_uses_latest_successful_series() -> None:
    stored = {
        "toolu_fail": {
            "name": "get_metric_series",
            "result": ToolError(error_code="OUT_OF_COVERAGE", message="no"),
            "shape": "series",
        },
        "toolu_list": {"name": "list_available_metrics", "result": {"metrics": []}, "shape": None},
        "toolu_ok": {"name": "get_metric_series", "result": {"n": 30}, "shape": "series"},
        "toolu_sleep": {"name": "get_sleep_summary", "result": {"n": 7}, "shape": "sleep"},
    }
    source_id, source = resolve_chart_source(stored, {"source_call_id": "toolu_made_up"})
    assert source_id == "toolu_sleep"
    assert source is stored["toolu_sleep"]

    source_id, source = resolve_chart_source(stored, {})
    assert source_id == "toolu_sleep"
    assert source is stored["toolu_sleep"]


def test_resolve_unknown_without_chartable_lookup() -> None:
    stored = {
        "toolu_list": {"name": "list_available_metrics", "result": {"metrics": []}, "shape": None},
    }
    source_id, source = resolve_chart_source(stored, {"source_call_id": "nope"})
    assert source_id is None
    assert source is None


def test_prompt_uses_lookup_id_and_current_data_year() -> None:
    prompt = load_system_prompt(today=date(2026, 12, 20))
    assert "2026-12-20" in prompt
    assert "current data year" in prompt
    assert "tool_call_id" in prompt
    assert "source_call_id" in prompt
    assert "{{today}}" not in prompt
    assert "{{metrics}}" not in prompt


class _FakeMessages:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.script.pop(0)


class _FakeClient:
    def __init__(self, script: list[Any]) -> None:
        self.messages = _FakeMessages(script)


def _tool_use(call_id: str, name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=args)


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _response(content: list[Any], stop_reason: str) -> SimpleNamespace:
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=11, output_tokens=7),
    )


def _run_turn(
    db: Session,
    gold: duckdb.DuckDBPyConnection,
    client: _FakeClient,
) -> list[dict[str, Any]]:
    async def _collect() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        async for item in run_chat_turn(
            db=db,
            gold=gold,
            session_id="session-1",
            question="chart my last 30 days of steps",
            client=client,  # type: ignore[arg-type]
            model="claude-haiku-5-5",
        ):
            events.append(item)
        return events

    return asyncio.run(_collect())


def _tool_results_from_followup(client: _FakeClient) -> list[dict[str, Any]]:
    followup = client.messages.calls[1]["messages"]
    content = followup[-1]["content"]
    return [json.loads(item["content"]) for item in content]


def test_successful_lookup_result_includes_tool_call_id(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    client = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_series_ok",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response([_text("Steps were steady.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, client)
    payloads = _tool_results_from_followup(client)
    assert payloads[0]["tool_call_id"] == "toolu_series_ok"
    assert payloads[0]["n"] > 0


def test_chart_with_returned_tool_call_id(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    client = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_series_ok",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response(
                [
                    _tool_use(
                        "toolu_chart_ok",
                        "render_chart",
                        {
                            "source_call_id": "toolu_series_ok",
                            "kind": "line",
                            "title": "Steps",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("Here is the chart.")], "end_turn"),
        ]
    )
    events = _run_turn(db_session, gold_con, client)
    charts = [e for e in events if e["event"] == "chart"]
    assert len(charts) == 1
    assert charts[0]["data"]["series"][0]["points"]


def test_chart_with_unknown_source_id_uses_latest_series(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    client = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_ooc",
                        "get_metric_series",
                        {
                            "metric": "steps",
                            "start": "1990-01-01",
                            "end": "1990-01-31",
                        },
                    )
                ],
                "tool_use",
            ),
            _response(
                [
                    _tool_use(
                        "toolu_series_ok",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response(
                [
                    _tool_use(
                        "toolu_chart_1",
                        "render_chart",
                        {
                            "source_call_id": "wrong-id",
                            "kind": "line",
                            "title": "Steps",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("Here is the last 30 days.")], "end_turn"),
        ]
    )
    events = _run_turn(db_session, gold_con, client)
    charts = [e for e in events if e["event"] == "chart"]
    assert len(charts) == 1
    assert charts[0]["data"]["series"][0]["points"]
    results = [e for e in events if e["event"] == "tool_result"]
    assert results[0]["data"]["ok"] is False
    assert "OUT_OF_COVERAGE" in results[0]["data"]["summary"]
    assert results[1]["data"]["ok"] is True
    assert results[-1]["data"]["ok"] is True
    assert results[-1]["data"]["summary"] == "chart queued"


def test_chart_with_missing_source_id_uses_sleep_summary(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "sleep_min")
    client = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_sleep_ok",
                        "get_sleep_summary",
                        {"start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response(
                [
                    _tool_use(
                        "toolu_chart_sleep",
                        "render_chart",
                        {"kind": "bar", "title": "Sleep"},
                    )
                ],
                "tool_use",
            ),
            _response([_text("Sleep duration by night.")], "end_turn"),
        ]
    )
    events = _run_turn(db_session, gold_con, client)
    charts = [e for e in events if e["event"] == "chart"]
    assert len(charts) == 1
    assert charts[0]["data"]["y"]["label"] == "min"
    assert charts[0]["data"]["series"][0]["points"]


def test_chart_without_chartable_source_still_not_found(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    client = _FakeClient(
        [
            _response(
                [_tool_use("toolu_list", "list_available_metrics", {})],
                "tool_use",
            ),
            _response(
                [
                    _tool_use(
                        "toolu_chart_miss",
                        "render_chart",
                        {
                            "source_call_id": "missing",
                            "kind": "line",
                            "title": "Steps",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("I could not chart that.")], "end_turn"),
        ]
    )
    events = _run_turn(db_session, gold_con, client)
    assert not any(e["event"] == "chart" for e in events)
    results = [e for e in events if e["event"] == "tool_result"]
    assert results[-1]["data"]["ok"] is False
    assert "SOURCE_NOT_FOUND" in results[-1]["data"]["summary"]
