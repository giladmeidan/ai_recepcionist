# T230 — Setup interview spend cap

| | |
|---|---|
| Phase | 3 (setup agent v2 audit, row 14 "T3 Setup spend cap") |
| Track | `full` |
| Tags | `ai` `security` |
| Depends on | — (pattern: T315's WhatsApp cap, `channels/turn.py`) |
| Branch | `task/T230-setup-spend-cap` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
A business whose setup-interview spend in the last 24 hours has reached its cap gets a clear Hebrew failure in the setup
chat, with no model call. The server enforces it per business, it holds under concurrent sends with a documented bound,
and failed, aborted and re-sent turns count. Closes the interview part of BEFORE_PILOT T080 (audit row 14).

### In scope
- **The check** (orchestrator 2026-12-12: no direct table read, `.claude/rules/api.md`): new `modules/llm/spend.py`,
  `spent_since(session, business_id, purposes, since_interval)` exported from `modules/llm/__init__.py`, in the caller's
  RLS session; `onboarding` calls it (no `onboarding/spend.py`). One query summing `llm_calls.cost_usd` for this business, `purpose` in
  `interview_extract`/`interview_ask` (the `prompts.py` constants), `created_at > now() - interval '24 hours'` (DB clock,
  as T315). Run in the owner's RLS session, at the start of `finish_turn` before `interview-extract` (after the open-turn
  read of `_context`, inside the turn's `try`). `spent >= cap` raises a new onboarding error that `failure_code` maps to
  `budget_exhausted`: the turn ends `turn_failed` the existing way (message kept, nothing written, lock and endings as today).
- **Why check-then-call is enough here, and the bound.** Turns of one business are already serialised across processes:
  `begin_turn` takes the interview advisory lock and refuses a new key with 409 `turn_in_progress` while the last turn is
  open (under 120 s; the turn deadline is 90 s, so a turn closed as stale has stopped calling). Each call's
  `llm_calls` row is written before the call returns, so the next turn sees it. A turn that passes the check can add at most
  its own two calls, and each call costs at most the runner's reservation for it (a cancelled or broken stream is booked at
  exactly that). **Bound: spent ≤ cap + reservation(extract) + reservation(ask) of one turn** (about 0.04 USD at today's
  `max_tokens` 6,000 + 3,000 and a Brain under 50 KB; the builder writes the computed figure in the docstring and runbook).
- **The cap:** `SETUP_DAILY_CAP_USD` in `core/settings.py` (default **0.50**, `ge=0, le=100`; 0 refuses every turn),
  commented in `.env.example` next to `WHATSAPP_DAILY_CAP_USD`. The route passes it (`app.state.settings`) into
  `finish_turn`; `run_turn` defaults to the same 0.50, so `scripts/interview_evals.py` and the cassettes need no change.
  Separate from the WhatsApp cap; neither counts the other's rows.
- **Words:** the code stays `budget_exhausted`, which the setup screen already maps to `Setup.failure.budget`. Owner-approved
  (2026-12-12), `Setup.failure.budget` only (Playground's unchanged): he "הגענו למכסת השימוש היומית של סוכן ההקמה. ההודעה
  שלכם נשמרה, ואפשר לשלוח אותה שוב מאוחר יותר." · en "The setup agent has reached its daily usage limit. Your message is
  saved, and you can send it again later."
- Docs: `interview.py` docstring (the guard and the bound), `docs/runbooks/setup-agent.md` (the cap, how to change it).

### Out of scope
- Documents (T206), websites (T207), preferences suggestion (T211/T227), playground: own paths, not counted or capped here.
  No change to `modules/llm/` beyond the new `spend.py` and its export (never `budget.py`: T229's), prompts, `scripts/`, `Makefile`, `packages/eval-datasets/`; no migration, no contract change.
- Rejected: a reservation row with a worst-case cost (zero overshoot; needs a migration and an llm export, while serialised
  turns already bound it to one turn); a second check before `interview-ask` (a fallback path to save about 0.02 USD).
- Disabling the send box at the cap, showing spend to the owner, a distinct failure code: not asked for.

### Acceptance criteria
1. Under the cap a turn is unchanged: it replies, writes what it wrote before, and leaves two `llm_calls` rows
   (`interview_extract`, `interview_ask`). `test_interview.py` and `test_interview_cassettes.py` pass unchanged.
2. At or over the cap (`run_turn` and `POST .../onboarding/messages`): the turn ends `turn_failed` `budget_exhausted`;
   the scripted fake received **zero** requests; the owner's message is stored on the turn; no Brain row, proposal, none or
   suggestion is written; the stream sends no `recorded`/`partial`, one `failed`; `GET .../onboarding/messages` shows it.
3. What counts: only this business's rows of the two interview purposes in the last 24 hours. A row older than 24 h, a row
   of another purpose (receptionist, preferences, sources) and another business's rows do not count.
4. Failed and aborted turns count: a turn whose extract reply is billed then refused (`model_invalid_output`) and a turn cut
   by its deadline mid-call (`cancelled`, booked at its reservation) leave cost rows; once they reach the cap the next turn
   is refused with zero model requests.
5. Re-sending: the same `message_key` returns the stored failed turn with no call; a new key is a new failed turn, no call.
6. Concurrency: several sends at once for one business just under the cap: at most one claims (the others 409
   `turn_in_progress`), and after all settle `spent ≤ cap + the bound`; the next send is refused with no call.
7. Tenant isolation: business A at its cap does not block business B's turn, also when both send at once.
8. The setting: default 0.50; a value under 0 or over 100 stops the settings from loading; 0 refuses every turn; the route
   uses the configured value, not the default (an HTTP test with a small cap).
9. `failure_code(<the new error>) == "budget_exhausted"` (the existing table test).
10. No prompt, migration or contract change: `git diff --stat main` shows none in `prompts.py`, `supabase/migrations`,
    `packages/api-contracts`; `make contract-check` and `make llm-replay` pass.
11. Screen: `SETUP_DAILY_CAP_USD=0` in the worktree `.env`, `make start`, send in the setup chat: the Hebrew words show
    under the kept owner's message, RTL (screenshot in Verification).
12. `make verify` green.

### Files likely touched
- `apps/api/src/aibos_api/modules/llm/spend.py` (new), `.../llm/__init__.py` (export), `.../onboarding/interview.py`,
  `.../onboarding/router.py`
- `apps/api/src/aibos_api/core/settings.py`, `.env.example`
- `apps/web/messages/he.json`, `apps/web/messages/en.json` (`Setup.failure.budget` only)
- `tests/integration/test_setup_spend_cap.py` (new), `apps/api/tests/test_interview_said.py`, the settings unit test
- `docs/runbooks/setup-agent.md`, `tasks/T230-setup-spend-cap.md`

### Tests
- Integration (new file, ScriptedLLM, own tenants): criteria 1–8. Seed spend with `llm_calls` rows inserted as the owner;
  age a row with the harness's superuser SQL; "no call" is the fake's `requests`; concurrency by `asyncio.gather` of HTTP
  sends, the bound computed from the two requests' reservations. Unit: criterion 9, criterion 8's bounds.
- Web: no logic change (`failure.test.ts` checks the key). No eval run: no prompt change; the capped path makes no call.

### Review panel
`reviewer` (always) · `security-reviewer` (`security`: per-business limit, RLS read of `llm_calls`, abuse of the sum) ·
`qa-reviewer` (`ai`/`security`: each criterion and unhappy path, deadline, invalid output, concurrency, has a test) ·
`eval-engineer` (`ai`: no prompt or behaviour change; the eval harness still runs under `run_turn`'s default cap).

### Risks, invariants and what to read first
- Invariants: tenant isolation (owner's RLS session, never service role); the turn's write rules (quote check,
  said/inferred, provenance, undo, `message_key`, lock, endings) untouched: the guard only adds an earlier failure.
- **SDK retries:** one `llm_calls` row per logical call. The SDK retries (2×) only attempts with no reply, which carry no
  usage; whether Anthropic bills those is not in the docs. Needs `modules/llm/`: Outcome-draft line (Console reconcile).
- Under-count: a failed `llm_calls` write (logged, swallowed) is not summed. Over-count: cancelled calls at reservation.
  Any member, a viewer included, may insert `llm_calls` rows, so can block the business's interview for 24 h.
- Boundary: `llm_calls` is the llm module's table; `onboarding` reads it only through `llm.spent_since` (T315's direct
  read in `channels/turn.py` stays as is: a precedent, not changed here).
- Outer limits stay: per-process `LLM_RUN_BUDGET_USD` (1.00, every tenant on the API) and the account's 10 USD a month.
  0.50 keeps one business from draining the process budget alone; about 1,500 real turns (T225: ~0.0003 USD a turn).
- Read: `onboarding/interview.py`, `messages.py` (claim, lock), `llm/runner.py`, `llm/budget.py`, `llm/_db_sink.py`,
  `channels/turn.py` (`_SPENT`, `cap_reached`), `docs/references/claude-api.md` (retries), BEFORE_PILOT T080.

### Questions for the owner
None block the start. Owner: default 0.50 USD (the orchestrator suggested 1.00, WhatsApp's)? The Hebrew draft (it also
shows for the process budget and the account limit)? (Orchestrator answered: read through `llm`.)

### Owner approval
Needed: yes (`security`, and the spend policy default) · Given on: 2026-12-12 (relayed by the orchestrator: cap 0.50,
the Hebrew line above, read through `modules/llm`)

---

## Build log — written by `builder`

**Built.** `llm.spent_since(session, business_id, purposes, since_interval: timedelta)` (new `modules/llm/spend.py`, exported): one
`sum(cost_usd)` over `llm_calls` of the business and purposes, `created_at > now() - interval` (DB clock), in the caller's RLS session.
`interview._context` calls it right after the open-turn check, before `interview-extract`; `spent >= cap` raises `SetupCapReached`,
which `failure_code` maps to `budget_exhausted` (the turn ends `turn_failed` the ordinary way). `finish_turn` and `run_turn` take
`daily_cap_usd` (default `SETUP_DAILY_CAP_USD = Decimal("0.50")`, so evals and cassettes are unchanged); the route passes
`Decimal(str(settings.setup_daily_cap_usd))`. New setting `SETUP_DAILY_CAP_USD` (0.5, 0 to 100) in `settings.py` and `.env.example`.
`Setup.failure.budget` (he, en) holds the approved words; Playground's is unchanged. Docs: `interview.py` docstring, runbook "The daily
spend cap". No prompt, migration or contract change (`contract-check` in sync).

**Bound.** `spent <= cap + reservation(extract) + reservation(ask)`. Measured with the code's own `request_reservation_usd`: extraction
0.0163 USD (empty Brain, 2,000-character message; max_tokens 6,000 at the long-prompt output rate 2.50 USD/M dominates), question about
0.009, so about 0.026 USD; about 0.04 USD with a 50 KB Brain. The concurrency test computes it from the two requests it saw.

**Tests** (`tests/integration/test_setup_spend_cap.py`, 11 tests, ScriptedLLM, throwaway DB, no row order used): criteria 1 to 8 as
named in the brief. Concurrency: the first send is held at the extraction, three others sent at once all get 409 `turn_in_progress`
(released only after the third 409, no sleeps), exactly one owner message and two model requests, `cap < spent <= cap + bound`, the next
send refused with zero requests. Aborted turn: deadline mid-call is booked `cancelled` at exactly its reservation. Unit: criterion 9 in
`test_interview_said.py`, the setting's default and bounds in `test_settings.py`.

**Deviations.** None from the brief. `since_interval` is a `timedelta` (bound as a Postgres interval), not a string. Criterion 11
(screenshot) left to the verifier; `make e2e`, `make tenant-isolation`, `make integration` (whole) not run by me (CI). No new test for
`spent_since` alone: the integration file covers it through the turn.

**Ran.** `make lint` pass; `make typecheck` pass; `mypy tests/integration/test_setup_spend_cap.py` pass; `make imports` 23 kept, 0 broken;
`make contract-check` in sync; `make llm-replay` 35 passed, 1 skipped (opt-in recording); `make test` 3369 passed, 1 skipped (api/workers)
and vitest api-contracts 5, ui 278, web 4295 passed; `pytest tests/integration/test_interview.py test_interview_cassettes.py
test_interview_evals.py test_setup_spend_cap.py` 188 passed, 1 skipped. The new file was first run red (unknown `daily_cap_usd`), then green.

**Open.** The SDK-retry and any-member-can-insert caveats are in the brief's Outcome draft for `BEFORE_PILOT`; nothing new found.

---

## Review panel
`reviewer` (always) · `security-reviewer` (`security`: per-business limit, RLS read of `llm_calls`, abuse of the sum) ·
`qa-reviewer` (`ai`/`security`: each criterion and unhappy path, deadline, invalid output, concurrency, has a test) ·
`eval-engineer` (`ai`: no prompt or behaviour change; the eval harness still runs under `run_turn`'s default cap).

### Risks, invariants and what to read first
- Invariants: tenant isolation (owner's RLS session, never service role); the turn's write rules (quote check,
  said/inferred, provenance, undo, `message_key`, lock, endings) untouched: the guard only adds an earlier failure.
- **SDK retries:** one `llm_calls` row per logical call. The SDK retries (2×) only attempts with no reply, which carry no
  usage; whether Anthropic bills those is not in the docs. Needs `modules/llm/`: Outcome-draft line (Console reconcile).
- Under-count: a failed `llm_calls` write (logged, swallowed) is not summed. Over-count: cancelled calls at reservation.
  Any member, a viewer included, may insert `llm_calls` rows, so can block the business's interview for 24 h.
- Boundary: `llm_calls` is the llm module's table; `onboarding` reads it only through `llm.spent_since` (T315's direct
  read in `channels/turn.py` stays as is: a precedent, not changed here).
- Outer limits stay: per-process `LLM_RUN_BUDGET_USD` (1.00, every tenant on the API) and the account's 10 USD a month.
  0.50 keeps one business from draining the process budget alone; about 1,500 real turns (T225: ~0.0003 USD a turn).
- Read: `onboarding/interview.py`, `messages.py` (claim, lock), `llm/runner.py`, `llm/budget.py`, `llm/_db_sink.py`,
  `channels/turn.py` (`_SPENT`, `cap_reached`), `docs/references/claude-api.md` (retries), BEFORE_PILOT T080.

### Questions for the owner
None block the start. Owner: default 0.50 USD (the orchestrator suggested 1.00, WhatsApp's)? The Hebrew draft (it also
shows for the process budget and the account limit)? (Orchestrator answered: read through `llm`.)

### Owner approval
Needed: yes (`security`, and the spend policy default) · Given on: 2026-12-12 (relayed by the orchestrator: cap 0.50,
the Hebrew line above, read through `modules/llm`)

---

## Build log — written by `builder`

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md` (planner's draft):
  - T080 entry: "From T230: the setup interview has a per-business cap (`SETUP_DAILY_CAP_USD`, 0.50, rolling 24 h, checked
    at each turn's start; can be passed by one turn's two calls). The playground, documents, websites and preferences still
    have none."
  - "SDK retries (2×) of failed attempts write no `llm_calls` row; reconcile the sums with the Console before the pilot."
  - "Any member can insert `llm_calls` rows (the sink's grant) and so block the business's interview for 24 h; write cost
    rows only through a server path, and read both caps' sums through one llm function."
- Docs, rules or skills changed because of what we learned:
