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
    HISTORY_MESSAGES,
    load_history_for_turn,
    load_system_prompt,
    run_chat_turn,
)
from mizaj.data.gold_build import build_gold
from mizaj.db.models import Base, SessionRow, TraceRow

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SILVER = ROOT / "tests" / "fixtures" / "synthetic" / "silver"


@pytest.fixture(scope="module")
def gold_con(tmp_path_factory: pytest.TempPathFactory) -> duckdb.DuckDBPyConnection:
    base = tmp_path_factory.mktemp("gold-followup")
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
    question: str,
) -> list[dict[str, Any]]:
    async def _collect() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        async for item in run_chat_turn(
            db=db,
            gold=gold,
            session_id="session-1",
            question=question,
            client=client,  # type: ignore[arg-type]
            model="claude-haiku-5-5",
        ):
            events.append(item)
        return events

    return asyncio.run(_collect())


def _replayed_tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                payloads.append(json.loads(block["content"]))
    return payloads


def _first_series_value(payload: dict[str, Any]) -> float:
    for row in payload["rows"]:
        if row.get("value") is not None:
            return float(row["value"])
    raise AssertionError("series payload had no numeric values")


def test_prompt_keeps_prior_turn_tool_results_grounded() -> None:
    prompt = load_system_prompt(today=date(2026, 12, 20))
    assert "prior-turn tool result" in prompt
    assert "Do not retract a number" in prompt
    assert "unverified" in prompt


def test_followup_replays_prior_tool_results(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "resting_hr_bpm")
    first = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_hr_week",
                        "get_metric_series",
                        {
                            "metric": "resting_hr_bpm",
                            "start": start,
                            "end": end,
                            "granularity": "week",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("Weekly resting heart rate is available.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, first, "What was my weekly resting heart rate?")

    follow = _FakeClient([_response([_text("Those weekly averages still match.")], "end_turn")])
    _run_turn(db_session, gold_con, follow, "Are those weekly averages right?")

    sent = follow.messages.calls[0]["messages"]
    payloads = _replayed_tool_results(sent)
    assert payloads
    assert payloads[0]["tool_call_id"] == "toolu_hr_week"
    assert payloads[0]["rows"]
    assert any(
        isinstance(message.get("content"), list)
        and any(block.get("type") == "tool_use" for block in message["content"])
        for message in sent
        if isinstance(message.get("content"), list)
    )
    assert sent[-1] == {"role": "user", "content": "Are those weekly averages right?"}


def test_followup_keeps_prior_numbers_grounded_without_new_tools(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "resting_hr_bpm")
    first = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_hr_week",
                        "get_metric_series",
                        {
                            "metric": "resting_hr_bpm",
                            "start": start,
                            "end": end,
                            "granularity": "week",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("Weekly resting heart rate is available.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, first, "What was my weekly resting heart rate?")
    history_messages, prior_results, _stored = load_history_for_turn(db_session, "session-1")
    assert history_messages
    value = _first_series_value(prior_results[0])

    follow = _FakeClient(
        [_response([_text(f"The earlier weekly value {value} still holds.")], "end_turn")]
    )
    _run_turn(db_session, gold_con, follow, "Confirm that weekly number.")

    traces = db_session.query(TraceRow).order_by(TraceRow.created_at.asc()).all()
    assert len(traces) == 2
    assert traces[1].ungrounded_numbers_json is None
    assert traces[1].tool_calls_json == "[]"


def test_followup_still_flags_numbers_absent_from_prior_tools(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    first = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_steps",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response([_text("Steps were steady.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, first, "How were my steps?")

    follow = _FakeClient([_response([_text("Steps jumped to 987654.")], "end_turn")])
    _run_turn(db_session, gold_con, follow, "And then?")

    traces = db_session.query(TraceRow).order_by(TraceRow.created_at.asc()).all()
    ungrounded = json.loads(traces[1].ungrounded_numbers_json or "[]")
    assert 987654.0 in ungrounded


def test_history_window_drops_tool_results_outside_last_messages(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    first = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_old",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response([_text("Oldest steps answer.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, first, "Oldest steps question")

    pairs = HISTORY_MESSAGES // 2
    for index in range(pairs):
        client = _FakeClient([_response([_text(f"Later answer {index}.")], "end_turn")])
        _run_turn(db_session, gold_con, client, f"Later question {index}")

    messages, prior_results, stored = load_history_for_turn(db_session, "session-1")
    replayed_ids = [
        block["id"]
        for message in messages
        if isinstance(message.get("content"), list)
        for block in message["content"]
        if isinstance(block, dict) and block.get("type") == "tool_use"
    ]
    assert "toolu_old" not in replayed_ids
    assert prior_results == []
    assert stored == {}
    assert messages[0]["content"] == "Later question 0"


def test_followup_chart_can_use_replayed_lookup_id(
    db_session: Session, gold_con: duckdb.DuckDBPyConnection
) -> None:
    start, end = _coverage_window(gold_con, "steps")
    first = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_series_prior",
                        "get_metric_series",
                        {"metric": "steps", "start": start, "end": end},
                    )
                ],
                "tool_use",
            ),
            _response([_text("Steps were steady.")], "end_turn"),
        ]
    )
    _run_turn(db_session, gold_con, first, "How were my steps?")

    follow = _FakeClient(
        [
            _response(
                [
                    _tool_use(
                        "toolu_chart_follow",
                        "render_chart",
                        {
                            "source_call_id": "toolu_series_prior",
                            "kind": "line",
                            "title": "Steps",
                        },
                    )
                ],
                "tool_use",
            ),
            _response([_text("Here is the earlier series.")], "end_turn"),
        ]
    )
    events = _run_turn(db_session, gold_con, follow, "Chart that series.")
    charts = [event for event in events if event["event"] == "chart"]
    assert len(charts) == 1
    assert charts[0]["data"]["series"][0]["points"]
