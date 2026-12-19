# ADR 0001 — Google Health data access

Status: accepted (pre-sample)  
Date: 2026-12-20  
Related: HLD D3, D4, D8, D16 · LLD A1–A3, D3

Official Google Health API docs win over the LLD when they disagree (PLAN.md). This ADR records those differences until a live response sample is captured.

## Context

Tasks 1.3–1.4 implement `ingest auth` and bronze → silver → gold. The LLD marked several field names and methods **freeze-after-sample**. Implementation follows the current REST reference so the first live pull can succeed; column freeze still waits on that sample.

History depth is unknown until the first real backfill (HLD D16). Takeout is not designed here.

## Decisions

### OAuth capture

- Client type remains **Web application** (HLD D4).
- Default redirect URI is `https://www.google.com`, matching the official setup wizard and first-call codelab. After consent, the operator pastes the redirected URL (or the `code` value).
- Optional: set `--redirect-uri http://127.0.0.1:8765/callback` after adding that URI in Cloud Console. Loopback capture uses a short-lived local listener (LLD A1).
- Credentials JSON lives outside the repo at `~/.config/mizaj/client_secret.json` (override with `MIZAJ_GOOGLE_CLIENT_SECRETS` or `--credentials`). Tokens go in the OS keychain, service `mizaj-google-health`.

### Methods (docs vs LLD A2)

| Product type | LLD A2 method | Implemented method | Why |
| --- | --- | --- | --- |
| `steps` | `dailyRollUp` | `dailyRollUp` | Matches docs. Max range 90 days; ingest uses 7-day chunks. |
| `active_minutes` | `dailyRollUp` (source freeze-after-sample) | `dailyRollUp` on `active-minutes` | Official data type `active-minutes` supports `dailyRollUp`. Silver `active_min` sums `MODERATE` + `VIGOROUS` (`LIGHT` excluded), matching the API “active minutes” calculation notes. Max range 14 days. |
| `daily_resting_heart_rate` | `dailyRollUp` | `reconcile` (`list` also works) | Official operations are `list` and `reconcile` only. `dailyRollUp` on this type returns a personal **range**, not `beatsPerMinute`. |
| `sleep` | `list` or sleep rollup | `reconcile` | Sleep guide: retrieve sessions with `reconcile`. `list` cannot filter by data source family. Sleep has no `dailyRollUp`. Page size max 25. |

### Field mapping used until the live sample

- Steps: `rollupDataPoints[].steps.countSum`. Omitted `steps` object → silver null (unworn / no data). `"0"` is a true zero.
- Resting HR: `dataPoints[].dailyRestingHeartRate.date` + `beatsPerMinute`.
- Sleep `session_id`: resource `name` or reconcile `dataPointName`; else hash of start+end.
- Sleep `local_date`: local wake date = `endTime` + `endUtcOffset` (sleep guide).
- Sleep duration: `summary.minutesAsleep`. Efficiency: `minutesAsleep / minutesInSleepPeriod`.
- Gold sleep join: sum `duration_min` per `local_date`; `sleep_efficiency_pct` from the longest session that day.

### Fixtures

`tests/fixtures/api_shapes/` currently holds **documented example shapes** with invented values so parsers can be tested offline. After the first successful auth/backfill, check in redacted live responses and update LLD freeze items.

## Consequences

- First live backfill may still need parser tweaks if response JSON differs from the REST reference.
- ADR will be updated with measured history depth after that backfill. If history is shorter than product needs, Takeout stays a later fallback (HLD D16).
