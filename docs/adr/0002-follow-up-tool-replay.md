# ADR 0002 — Replay prior-turn tool results on follow-up chat turns

Status: accepted  
Date: 2026-12-20  
Related: HLD D9, D11 · LLD B3, B5, Part C

## Context

HLD D9 originally sent only user and assistant text on the next turn and required tools to be re-invoked. The system prompt also requires every number in an answer to come from a tool result. After a grounded first reply, a follow-up such as "are those averages right?" therefore saw the earlier numbers in assistant text without the tool payloads that produced them. A later turn could retract those numbers as unverified.

Traces already stored `tool_calls_json` for each turn. The gap was that those payloads were not loaded into the next Anthropic request.

## Decision

- Keep persisting user and assistant text, and keep tool payloads on the trace.
- On each new turn, rebuild the bounded 12-message window and replay the matching prior `tool_use` / `tool_result` blocks from traces for turns inside that window.
- Treat replayed prior-turn tool results as valid grounding evidence for the new answer, alongside any tools called on this turn.
- Instruct the model not to retract a number that appears in those tool results, and to re-query only when the follow-up needs different data.
- Bound replay to the same history window so token use stays predictable.

## Consequences

- Follow-up replies can confirm numbers that an earlier tool already returned without calling the tool again.
- Anthropic requests on later turns include prior tool payloads from the recent window, which is a privacy and cost change from text-only memory (see `docs/privacy.md`).
- Chart lookups may resolve a `source_call_id` from a replayed prior turn in that window.
- Prompt version is `sys_v3`.
