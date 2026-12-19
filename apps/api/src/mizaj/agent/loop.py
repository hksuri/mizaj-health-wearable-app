from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import duckdb
from anthropic import AsyncAnthropic
from anthropic.types import MessageParam, ToolParam
from sqlalchemy.orm import Session

from mizaj.agent import tools as tool_fns
from mizaj.agent.chart_spec import build_chart_spec
from mizaj.agent.grounding import find_ungrounded
from mizaj.agent.metrics_registry import registry_prompt_lines
from mizaj.agent.pricing import estimate_cost_usd
from mizaj.agent.tools import ToolError
from mizaj.config import settings
from mizaj.db.models import MessageRow, TraceRow

PROMPT_VERSION = "sys_v3"
MAX_TOOL_CALLS = 4
HISTORY_MESSAGES = 12
LOOKUP_TOOLS = frozenset(
    {
        "list_available_metrics",
        "get_metric_series",
        "compare_periods",
        "get_baseline_and_anomalies",
        "get_sleep_summary",
        "correlate_metrics",
    }
)
CHARTABLE_LOOKUP_TOOLS = frozenset({"get_metric_series", "get_sleep_summary"})
TOOL_SHAPES = {
    "get_metric_series": "series",
    "compare_periods": "series",
    "get_baseline_and_anomalies": "series",
    "get_sleep_summary": "sleep",
    "correlate_metrics": "pairs",
}

TOOL_SCHEMAS: list[ToolParam] = [
    {
        "name": "list_available_metrics",
        "description": "List metrics with units and coverage dates.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_metric_series",
        "description": "Get a metric time series by day or week.",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "granularity": {"type": "string", "enum": ["day", "week"]},
            },
            "required": ["metric", "start", "end"],
        },
    },
    {
        "name": "compare_periods",
        "description": "Compare metric means across two date ranges.",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "a_start": {"type": "string"},
                "a_end": {"type": "string"},
                "b_start": {"type": "string"},
                "b_end": {"type": "string"},
            },
            "required": ["metric", "a_start", "a_end", "b_start", "b_end"],
        },
    },
    {
        "name": "get_baseline_and_anomalies",
        "description": "Return baseline mean/std and high-z days.",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "window_days": {"type": "integer"},
            },
            "required": ["metric"],
        },
    },
    {
        "name": "get_sleep_summary",
        "description": "Per-night sleep stages and averages.",
        "input_schema": {
            "type": "object",
            "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
            "required": ["start", "end"],
        },
    },
    {
        "name": "correlate_metrics",
        "description": "Spearman correlation between two metrics.",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric_x": {"type": "string"},
                "metric_y": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
            },
            "required": ["metric_x", "metric_y", "start", "end"],
        },
    },
    {
        "name": "render_chart",
        "description": (
            "Request a chart from a prior lookup. Pass the tool_call_id returned "
            "by that lookup as source_call_id. If source_call_id is omitted or unknown, "
            "the latest successful get_metric_series or get_sleep_summary from this turn "
            "or a replayed prior turn is used."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "source_call_id": {
                    "type": "string",
                    "description": "tool_call_id returned by the lookup to chart",
                },
                "kind": {"type": "string", "enum": ["line", "bar", "scatter"]},
                "title": {"type": "string"},
            },
            "required": ["kind", "title"],
        },
    },
]


def load_system_prompt(today: date | None = None) -> str:
    path = Path(__file__).parent / "prompts" / "system.md"
    text = path.read_text(encoding="utf-8")
    today = today or date.today()
    return text.replace("{{metrics}}", "\n".join(registry_prompt_lines())).replace(
        "{{today}}", today.isoformat()
    )


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def attach_tool_call_id(name: str, result: Any, call_id: str) -> Any:
    """Copy a successful lookup result and include the Anthropic tool call id."""
    if name not in LOOKUP_TOOLS or not isinstance(result, dict):
        return result
    return {**result, "tool_call_id": call_id}


def resolve_chart_source(
    stored: dict[str, dict[str, Any]],
    args: dict[str, Any],
    *,
    ignore_id: str | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve the rows a chart should use.

    A known source_call_id from this turn or a replayed prior turn is used as
    given. If the id is missing or unknown, fall back to the latest successful
    get_metric_series or get_sleep_summary stored in this conversation window.
    """
    raw_id = args.get("source_call_id")
    source_id = raw_id.strip() if isinstance(raw_id, str) else ""
    if source_id and source_id != ignore_id:
        source = stored.get(source_id)
        if source is not None:
            return source_id, source

    latest: tuple[str, dict[str, Any]] | None = None
    for call_id, source in stored.items():
        if call_id == ignore_id:
            continue
        if source.get("name") not in CHARTABLE_LOOKUP_TOOLS:
            continue
        if _is_error_payload(source.get("result")):
            continue
        latest = (call_id, source)
    if latest is None:
        return None, None
    return latest


def _execute_tool(
    con: duckdb.DuckDBPyConnection,
    name: str,
    args: dict[str, Any],
    stored: dict[str, dict[str, Any]],
) -> tuple[Any, str | None]:
    """Return (result, source_shape for chart)."""
    if name == "list_available_metrics":
        return tool_fns.list_available_metrics(con), None
    if name == "get_metric_series":
        result = tool_fns.get_metric_series(
            con,
            args["metric"],
            _parse_date(args["start"]),
            _parse_date(args["end"]),
            args.get("granularity", "day"),
        )
        return result, "series"
    if name == "compare_periods":
        result = tool_fns.compare_periods(
            con,
            args["metric"],
            _parse_date(args["a_start"]),
            _parse_date(args["a_end"]),
            _parse_date(args["b_start"]),
            _parse_date(args["b_end"]),
        )
        return result, "series"
    if name == "get_baseline_and_anomalies":
        result = tool_fns.get_baseline_and_anomalies(
            con, args["metric"], int(args.get("window_days", 30))
        )
        return result, "series"
    if name == "get_sleep_summary":
        result = tool_fns.get_sleep_summary(
            con, _parse_date(args["start"]), _parse_date(args["end"])
        )
        return result, "sleep"
    if name == "correlate_metrics":
        result = tool_fns.correlate_metrics(
            con,
            args["metric_x"],
            args["metric_y"],
            _parse_date(args["start"]),
            _parse_date(args["end"]),
        )
        return result, "pairs"
    if name == "render_chart":
        _source_id, source = resolve_chart_source(stored, args)
        if source is None:
            return (
                ToolError(error_code="SOURCE_NOT_FOUND", message="Unknown source_call_id"),
                None,
            )
        shape = source.get("shape", "unknown")
        ack = tool_fns.render_chart_ack(shape, args["kind"])
        return ack, shape
    return ToolError(error_code="INTERNAL", message=f"Unknown tool {name}"), None


def _summarize(result: Any) -> str:
    if isinstance(result, ToolError):
        return f"error {result.error_code}: {result.message}"
    if isinstance(result, dict) and "n" in result:
        return f"ok n={result.get('n')}"
    if isinstance(result, dict) and "metrics" in result:
        return f"ok metrics={len(result['metrics'])}"
    if isinstance(result, dict) and result.get("chart_queued"):
        return "chart queued"
    return "ok"


_last_stamp: datetime | None = None


def _utcnow() -> datetime:
    """Return a strictly increasing naive UTC timestamp for SQLite ordering."""
    global _last_stamp
    now = datetime.now(UTC).replace(tzinfo=None)
    if _last_stamp is not None and now <= _last_stamp:
        now = _last_stamp + timedelta(microseconds=1)
    _last_stamp = now
    return now


def _is_error_payload(payload: Any) -> bool:
    if isinstance(payload, ToolError):
        return True
    return isinstance(payload, dict) and payload.get("ok") is False and "error_code" in payload


def _parse_tool_trace(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    calls: list[dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict) and item.get("id") and item.get("name"):
            calls.append(item)
    return calls


def _replay_blocks(
    calls: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tool_uses: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    for call in calls:
        call_id = str(call["id"])
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        payload = call.get("result")
        tool_uses.append(
            {
                "type": "tool_use",
                "id": call_id,
                "name": str(call["name"]),
                "input": args,
            }
        )
        tool_results.append(
            {
                "type": "tool_result",
                "tool_use_id": call_id,
                "content": json.dumps(payload, default=str),
                "is_error": _is_error_payload(payload),
            }
        )
    return tool_uses, tool_results


def _take_matching_trace(
    traces: list[TraceRow], start: int, question: str, answer: str
) -> tuple[TraceRow | None, int]:
    for index in range(start, len(traces)):
        trace = traces[index]
        if trace.question == question and trace.answer == answer:
            return trace, index + 1
    return None, start


def load_history_for_turn(
    db: Session, session_id: str
) -> tuple[list[dict[str, Any]], list[Any], dict[str, dict[str, Any]]]:
    """Rebuild the recent conversation, replaying prior-turn tool payloads.

    Returns Anthropic messages for the history window, the tool result payloads
    from those turns, and stored lookup rows keyed by original tool call id.
    """
    history = (
        db.query(MessageRow)
        .filter(MessageRow.session_id == session_id)
        .order_by(MessageRow.created_at.asc(), MessageRow.id.asc())
        .all()
    )
    conversation = [m for m in history if m.role in {"user", "assistant"}]
    recent = conversation[-HISTORY_MESSAGES:]
    traces = (
        db.query(TraceRow)
        .filter(TraceRow.session_id == session_id)
        .order_by(TraceRow.created_at.asc(), TraceRow.trace_id.asc())
        .all()
    )

    messages: list[dict[str, Any]] = []
    prior_results: list[Any] = []
    prior_stored: dict[str, dict[str, Any]] = {}
    trace_index = 0
    index = 0
    while index < len(recent):
        current = recent[index]
        nxt = recent[index + 1] if index + 1 < len(recent) else None
        if current.role == "user" and nxt is not None and nxt.role == "assistant":
            messages.append({"role": "user", "content": current.content})
            trace, trace_index = _take_matching_trace(
                traces, trace_index, current.content, nxt.content
            )
            calls = _parse_tool_trace(trace.tool_calls_json if trace is not None else None)
            if calls:
                tool_uses, tool_results = _replay_blocks(calls)
                messages.append({"role": "assistant", "content": tool_uses})
                messages.append({"role": "user", "content": tool_results})
                for call in calls:
                    payload = call.get("result")
                    prior_results.append(payload)
                    call_id = str(call["id"])
                    name = str(call["name"])
                    if name in LOOKUP_TOOLS and not _is_error_payload(payload):
                        prior_stored[call_id] = {
                            "result": payload,
                            "shape": TOOL_SHAPES.get(name),
                            "name": name,
                            "args": call.get("args") if isinstance(call.get("args"), dict) else {},
                        }
            messages.append({"role": "assistant", "content": nxt.content})
            index += 2
            continue
        messages.append({"role": current.role, "content": current.content})
        index += 1
    return messages, prior_results, prior_stored


def _chart_rows_from_source(source: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
    payload = source["result"]
    shape = source.get("shape")
    if _is_error_payload(payload):
        return [], "value", "Series"
    if shape == "series" and "rows" in payload:
        return payload["rows"], payload.get("unit", "value"), payload.get("metric", "Series")
    if shape == "sleep" and "nights" in payload:
        rows = [{"date": n["date"], "value": n["duration_min"]} for n in payload["nights"]]
        return rows, "min", "Sleep"
    if shape == "pairs" and payload.get("spearman_r") is not None:
        # scatter needs pairs; correlate tool doesn't return pairs — empty chart
        return [], "y", "Correlation"
    return [], "value", "Series"


async def run_chat_turn(
    *,
    db: Session,
    gold: duckdb.DuckDBPyConnection,
    session_id: str,
    question: str,
    client: AsyncAnthropic | None = None,
    model: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    model = model or settings.app_model
    client = client or AsyncAnthropic(api_key=settings.anthropic_api_key)
    trace_id = str(uuid.uuid4())

    messages, prior_tool_results, prior_stored = load_history_for_turn(db, session_id)
    messages.append({"role": "user", "content": question})

    db.add(
        MessageRow(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role="user",
            content=question,
            created_at=_utcnow(),
        )
    )
    db.commit()

    stored_results: dict[str, dict[str, Any]] = dict(prior_stored)
    tool_trace: list[dict[str, Any]] = []
    answer_parts: list[str] = []
    chart_spec: dict[str, Any] | None = None
    input_tokens = 0
    output_tokens = 0
    tool_calls = 0

    system = load_system_prompt()

    while True:
        response = await client.messages.create(
            model=model,
            max_tokens=2048,
            system=system,
            tools=TOOL_SCHEMAS,
            messages=cast(list[MessageParam], messages),
        )
        input_tokens += response.usage.input_tokens
        output_tokens += response.usage.output_tokens

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        text_blocks = [b for b in response.content if b.type == "text"]

        for block in text_blocks:
            answer_parts.append(block.text)
            yield {"event": "text_delta", "data": {"text": block.text}}

        if response.stop_reason != "tool_use" or not tool_uses:
            break

        tool_results_content: list[dict[str, Any]] = []
        for block in tool_uses:
            if tool_calls >= MAX_TOOL_CALLS:
                tool_results_content.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(
                            {"ok": False, "error_code": "INTERNAL", "message": "tool call cap"}
                        ),
                        "is_error": True,
                    }
                )
                continue
            tool_calls += 1
            args = block.input if isinstance(block.input, dict) else {}
            yield {"event": "tool_call", "data": {"id": block.id, "name": block.name, "args": args}}
            result, shape = _execute_tool(gold, block.name, args, stored_results)
            result = attach_tool_call_id(block.name, result, block.id)
            payload = result.model_dump() if isinstance(result, ToolError) else result
            stored_results[block.id] = {
                "result": result,
                "shape": shape,
                "name": block.name,
                "args": args,
            }
            tool_trace.append({"id": block.id, "name": block.name, "args": args, "result": payload})
            yield {
                "event": "tool_result",
                "data": {
                    "id": block.id,
                    "ok": not isinstance(result, ToolError),
                    "summary": _summarize(result),
                },
            }

            if (
                block.name == "render_chart"
                and isinstance(result, dict)
                and result.get("chart_queued")
            ):
                _source_id, source = resolve_chart_source(stored_results, args, ignore_id=block.id)
                kind = cast(Literal["line", "bar", "scatter"], args["kind"])
                title = str(args["title"])
                if source:
                    rows, y_label, series_name = _chart_rows_from_source(source)
                    chart_spec = build_chart_spec(
                        kind, title, rows, y_label=y_label, series_name=series_name
                    )
                    yield {"event": "chart", "data": chart_spec}

            tool_results_content.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(payload, default=str),
                    "is_error": isinstance(result, ToolError),
                }
            )

        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": tool_results_content})

    answer = "".join(answer_parts).strip()
    ungrounded = find_ungrounded(answer, [*prior_tool_results, *[t["result"] for t in tool_trace]])
    cost = estimate_cost_usd(model, input_tokens, output_tokens)
    latency_ms = int((time.perf_counter() - started) * 1000)
    finished_at = _utcnow()

    db.add(
        MessageRow(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role="assistant",
            content=answer,
            created_at=finished_at,
        )
    )
    db.add(
        TraceRow(
            trace_id=trace_id,
            session_id=session_id,
            question=question,
            model=model,
            prompt_version=PROMPT_VERSION,
            tool_calls_json=json.dumps(tool_trace, default=str),
            answer=answer,
            chart_json=json.dumps(chart_spec) if chart_spec else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
            ungrounded_numbers_json=json.dumps(ungrounded) if ungrounded else None,
            created_at=finished_at,
        )
    )
    db.commit()

    yield {
        "event": "done",
        "data": {
            "trace_id": trace_id,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost,
            "latency_ms": latency_ms,
        },
    }


# Convenience for tests injecting a fake client factory
ClientFactory = Callable[[], AsyncAnthropic]
