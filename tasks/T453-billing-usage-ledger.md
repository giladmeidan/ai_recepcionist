# T453 — The usage ledger (billing row B3)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (a new tenant table written from three modules' transactions; brief by the orchestrator) |
| Tags | `schema` |
| Depends on | T452 (merged on `claude/beautiful-archimedes-r9cpcu`, PR #156) |
| Branch | `task/T453-billing-usage` (local worktree from `claude/beautiful-archimedes-r9cpcu`; the orchestrator merges, do not push) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
Every billable thing a customer causes leaves one immutable ledger row, in the same transaction as the event, so a
statement (T455) can be computed from the ledger alone. The owner sees this period's usage on "חיוב".

### In scope
- Migration: `usage_events` (`business_id`, `metric`, `quantity` int > 0, `source_kind`, `source_id` text,
  `recorded_at` timestamptz default `now()`). Forced RLS; append-only (`APPEND_ONLY` in the self-check); unique
  `(business_id, metric, source_kind, source_id)`; index `(business_id, recorded_at)`. Every member reads; the job
  principal inserts named columns only (ADR-020 decision 6, as T452); no update or delete for anyone. A metric must be
  a catalog metric (checked in Python; optionally a check on the code shape).
- `billing/usage.py`: `record_usage(session, business_id, metric, quantity, source_kind, source_id) -> bool`
  (`insert … on conflict do nothing`; False on a duplicate), and `usage_totals(session, business_id, start, end)`
  for the period `[start, end)` by `recorded_at`. This file is the one writer; an import-linter contract (like
  `sources-proposals`) lets `channels`, `receptionist` and `tools` import `billing.usage` and nothing else of billing.
  Update overview §3: those three modules may import `billing (usage)`; `billing` still imports only identity, audit.
- The three calls (plan §3.4), each in the transaction that already exists, never for the playground or a simulation:
  `whatsapp.outbound_part` when `channels/outbox.py` records a part as `sent` (source: the `channel_messages` id);
  `receptionist.turn` when a customer turn completes in `receptionist/turn.py` (source: the turn's event id; skip
  playground and simulation conversations by the conversation's own flag); `booking.confirmed` in
  `tools/booking.py` `_write_booking` (source: the booking key; skip simulated calendars as that code already does).
- "חיוב": a "this period" card: per catalog metric, used against the subscription's prorated allowance (call
  `rating.py` for the allowance arithmetic only if it is a pure helper; else show used numbers only and say so).
  Route field added; `make contracts`.

### Out of scope
Statements, overage money on screen, enforcement, voice, Meta's billable flag (T322).

### Acceptance criteria
1. A retried job or a duplicate webhook records a source once (unique key; test each of the three writers twice).
2. A playground turn, a simulation run and a simulated booking record nothing.
3. A rolled-back turn or send leaves no usage row (same transaction).
4. No member can insert, update or delete `usage_events`; members of business B cannot read A's (tenant-isolation).
5. `make whatsapp-sim`, one booking, then "חיוב" shows parts, turns and one booking this period (e2e or integration).
6. `usage_totals` puts a row at the period's exact end into the next period.
7. Import contracts: only `billing.usage` is importable by those three modules; the overview table matches.

### Files likely touched
`supabase/migrations/<new>`, `billing/usage.py`, `billing/router.py`, `channels/outbox.py`, `receptionist/turn.py`,
`tools/booking.py`, `pyproject.toml`, `docs/architecture/overview.md` §3, `tests/tenant-isolation/**`,
`tests/integration/test_billing_usage.py`, the web billing screen and messages, `packages/api-contracts/**`.

### Review panel
`reviewer`; `security-reviewer` (job grants, append-only, cross-module write path); `qa-reviewer` (schema).

### Risks, invariants and what to read first
ADR-020, ADR-031 (outbound rows), ADR-038 and its T452 note; T452's migrations as the pattern; `db-migration`
skill. Receptionist must stay channel-agnostic (invariant 15): it records a turn, never a channel part. The real
Supabase stack cannot start in this container: test on a native Postgres as T452 did, and CI runs the real stack.

### Owner approval
Given 2026-12-16 (the plan, then "orchestrate").

---

## Build log — written by `builder`

---

## Review — one round

---

## Outcome — written by the orchestrator
