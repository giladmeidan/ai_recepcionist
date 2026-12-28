---
id: T230
title: The setup interview stops at 0.50 USD a day per business (rolling 24 h, `SETUP_DAILY_CAP_USD`): the next message gets the approved Hebrew line, no model call, nothing written, the message kept; checked on the server at each turn's start, turns of one business serialised, failed and re-sent turns counted, read through `llm.spent_since`
group: upgrades
track: full
tags: ai, security
depends:
touches:
status: done
lane:
branch: task/T230-setup-spend-cap
pr: 134
done: 2026-12-12
waits:
spend:
---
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

**Fix pass.** QA 1 / reviewer 1: criterion 3 now seeds over-cap rows on a second business of the same user, and the "at once" test (7) adds
a business C of A's user that must still reply (sent after A and B, so the scripted replies are not shared). Proof: with `business_id = :business_id and`
removed from `_SPENT`, 2 of 11 tests went red (criteria 3 and 7), 9 green; restored (`git checkout`), 11 green. QA 2: the route test sets
`app.release` first and wraps the call in `wait_for(10)`, so a route that ignores the cap fails fast, not after 90 s. QA 3: deadline 0.3 s
to 2 s, the held call sleeps 30 s. QA 4: the route test re-sends the same `message_key` and gets the same stored failed turn, zero requests.
QA 5: other purposes are `receptionist_turn`, `document_extract`, `preferences_suggest`. Reviewer 3: `overview.md` flow (a) step 2 and the llm row.
Eval E3: "at Haiku's prices, a larger model's price row makes it larger" in the `interview.py` docstring and the runbook. Tests: 11 passed
(`test_setup_spend_cap.py`, no new test count; the route and two others got more assertions). No behaviour change.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/integration/test_setup_spend_cap.py:172-189`, `:373-404` (criteria 3, 7) | "Another business's rows do not count" is proved only by RLS: the other business belongs to `auth_users[1]`, of which user 0 is not a member, so the `business_id = :business_id` filter of `llm/spend.py:27` is never exercised. An owner of two salons is the case it guards. | Delete `business_id = :business_id and` from `_SPENT`: all 11 tests still pass, yet an owner with salon B at its cap is refused on salon A. Fix: seed the other row on a second business of the same user (`Seed(auth_users[0].id, ...)`). | |
| 2 | minor | `tasks/T230-setup-spend-cap.md:150-183` | The build commit pasted a second copy of the planner's "Review panel", "Risks", "Questions" and "Owner approval", plus a second empty "Build log" heading, below the build log. The handoff now holds two copies of the planner's sections; a later edit to one leaves the other stale. | `grep -n '^### Owner approval' tasks/T230-setup-spend-cap.md` gives two lines (112, 175). Delete lines 150-183 (from the duplicate `## Review panel` to the second `## Build log` heading). | |
| 3 | minor | `docs/architecture/overview.md:126` (flow (a), step 2), `:88` (llm row) | Not updated. Step 2 says the turn reads the Brain and calls `llm`, with no mention of the spend check that now comes first and can end the turn `budget_exhausted`. The `llm` row does not list the new public read (`spent_since`) that another module now depends on. | Read flow (a): nothing there says a turn can fail before any model call. One clause in each place fixes it. | |

Checked, with no finding: every criterion against the code and tests (1-10; 11 is the verifier's screenshot; 12 is CI). The check runs in
the owner's RLS session, after `TurnClosed` and inside the turn's `try`/`timeout_at`, so the failure takes the ordinary `turn_failed`
path. `llm_calls` select is by membership (no role), so an editor's turn sees the same sum. `cost_usd >= 0` is a CHECK and
`created_at` is not in the insert grant, so a member cannot lower the sum or change a row's age. The bound argument: one `complete` plus
one stream per turn, the 90 s `ends_at` covers both calls, and the stale window is 120 s. `Decimal(str(float))` on the route is exact.
`>=` against `>` is pinned by the "at" case. Rows at 23 and 25 hours pin the window. The route test shows the configured value is used.
The `INTERVIEW_PURPOSES` constants come from `prompts.py`. No prompt, migration or contract change, no new dependency, and no
fast/full-track issue (the task is on the full track). The new test file run alone: 11 passed in 12.1 s.

Verdict: **ready**. No blocker or major. The three minors are a test gap and two doc fixes.

### AI — `eval-engineer`

Read: `git diff main...efd81551` (13 files), `scripts/interview_evals.py` (`attempt`, `execute`), `tests/integration/test_interview_cassettes.py`,
`interview.baseline.json`, T229's worktree (`scripts/conversation_evals.py`, its brief). Ran: `make llm-replay` (35 passed, 1 skipped, no key).
No real-model run, no cost.

**No behaviour change confirmed.** `git diff --stat main...efd81551` touches nothing in `prompts.py`, `supabase/migrations`, `packages/api-contracts`,
`packages/eval-datasets`, `scripts/`, `Makefile`. Prompt versions stay `interview-extract-v6+interview-ask-v8` (the baseline's). Schemas, `LLMPort`
use and the sinks are unchanged; both interview requests still carry `business_id`, so their `llm_calls` rows are the ones `spent_since` sums.
The only change on the model path is one earlier failure (`SetupCapReached` before the first call). No new eval case is needed: the capped path
makes no call, and the integration tests assert zero requests on the fake.

**Does the harness stay under 0.50?** Yes, by about three orders of magnitude.
- `interview_evals.attempt` creates a new business for every case and every run (`create_business`, name per case and run), so no business carries
  more than one attempt's spend, and the 24 h window never accumulates across cases or runs. The retry after a provider failure is a new attempt, so a new business.
- One business plays at most 2 turns (55 cases: 51 with 1 turn, 4 with 2), so at most 4 calls. The baseline's whole 165-attempt run cost 0.0497 USD,
  about 0.0003 USD a business: 0.06 % of the cap. Even booked at the worst case (reservation, about 0.026 a turn) two turns are 0.05.
- `make record-interview`: 8 calls on one business under a process budget of 0.25, which stops first. The cassette replay books the recorded usage (cents at most).
- `--set all` shares one `EVAL_BUDGET_USD` of at most 1.00; the per-business cap is independent of it and not reachable.
- A cap hit would not pass silently: `attempt` maps `budget_exhausted` to `stopped`, the run becomes `incomplete` and `--set all` exits non-zero.
  The code is shared with the process budget, so the report could not say which limit it was (see E1).

**T229's benchmark.** It plays 6 to 10 owner turns per scenario on a fresh salon per run (its brief D3) and calls `run_turn` with no `daily_cap_usd`,
so the 0.50 default applies. On Haiku: about 0.00028 a turn (its own figure) so about 0.003 a business, far under. On the comparison run with Sonnet or
Opus the picture differs: its own brief guesses about 0.02 (Sonnet) and 0.04 (Opus) a turn, so 10 turns on Opus is about 0.40 before a larger Brain,
the long prompt and the 3x thinking factor it assumes; a scenario could then stop at turn 8 or 9 with `budget_exhausted` while the model is not at
fault. T229 already says "re-check after T230 merges"; the cap is a `run_turn` parameter, so nothing needs to change in T230 (E2).

| # | Severity | Where | What | How to see it fail |
|---|---|---|---|---|
| E1 | minor | `apps/web/messages/{he,en}.json` `Setup.failure.budget`; `interview.failure_code`; `scripts/interview_evals.py` `attempt` | `budget_exhausted` now means three things: the per-business daily cap, the process budget (`LLM_RUN_BUDGET_USD`) and the account limit. The approved words say "daily usage limit ... send again later", which is wrong for the other two (the process budget ends with a restart or a new run, not "later"). In the harness all three show as `stopped`/`incomplete` with no cause, so a reader of an eval report cannot tell a spent run budget from a capped business. Known and accepted in the brief ("it also shows for the process budget and the account limit"). | Set `LLM_RUN_BUDGET_USD=0.0001`, send one setup message: the screen says "daily usage limit" though no daily cap is involved. |
| E2 | minor (for T229, not T230) | T229 `scripts/conversation_evals.py` calls `run_turn` without `daily_cap_usd` | A larger-model comparison run (Sonnet/Opus, 8 to 10 turns a scenario at 0.02 to 0.04 or more a turn, bigger Brain, F = 3) can cross the 0.50 default inside one salon; the scenario ends `failed` with `budget_exhausted`, which the judge would count as a model failure unless it is labelled. Haiku runs are not affected. Needs a decision in T229: pass `daily_cap_usd` explicitly (for example the run's own budget) or label the stop as `cap`, not `model`. No change to T230 code. | Not reproducible without a real larger-model run (not run: costs money). Arithmetic only: 10 turns at 0.04 = 0.40, at 0.06 = 0.60. |
| E3 | minor | `interview.py` docstring "THE BOUND" and runbook | The bound (0.026, about 0.04 with a 50 KB Brain) is computed for Haiku's reservation. `request_reservation_usd` is priced per model, so on Sonnet or Opus (T229's comparison, any later model change) the overshoot is several times larger. The text says "today's `max_tokens`", not "at Haiku prices". Wording only. | Read the docstring; compute `request_reservation_usd` for a larger model's price row. |

Not findings, checked: the rolling 24 h window and 0.50 default leave the eval and cassette paths untouched; `make llm-replay` (35 passed) does not go through `onboarding`;
`scripts/demo_brain.py` and the other eval sets do not call the interview's `run_turn` (the receptionist's own `run_turn` is a different function); `spent_since` binds
the interval and purposes as parameters (no string built into SQL).

Verdict: **approve from the eval side.** No prompt, schema or model-behaviour change; no safety-tag case affected; the interview harness, the cassettes and
`make llm-replay` run under the default cap with a margin of about 1,000x; no real-model run was needed or made. E1 to E3 are minor, none blocks;
E2 is for T229 to carry into its own review (its brief already lists the re-check).

### Security — `security-reviewer`

| # | Severity | Where | What | How to see it fail |
|---|---|---|---|---|
| S1 | note | `supabase/migrations/20261201165423_llm_calls.sql:106-120` | Any member, a viewer included, may INSERT `llm_calls` with any `purpose` and `cost_usd`, so the insert could block the interview for 24 h. This cannot be exploited today. The Data API is off (`supabase/config.jsonc` `api.enabled: false`; local `POST :54321/rest/v1/llm_calls` gives 503). The only path a user has is the FastAPI, which sets `purpose` in code, and a viewer's send is 403 (`require_role(WRITERS)` before the slot). The planner's draft is already in BEFORE_PILOT. | No HTTP request reproduces it. It fails only if the Data API is turned on (a hosted project has it on by default): then a viewer's `POST /rest/v1/llm_calls {"business_id":A,"purpose":"interview_extract","cost_usd":1e9,...}` blocks A. |
| S2 | note | `llm/_claude.py:64-65`, `docs/references/claude-api.md:31` | The SDK retries (2x) after a connection drop on the non-streaming extraction. A billed attempt that drops can be retried, and it writes no row. This raises real spend, not the recorded sum. Only a provider fault triggers it, never a tenant. The SDK timeout (120 s) is longer than the turn deadline (90 s), so a timed-out attempt is never retried inside a turn. Already in the Outcome draft. | Not reproducible without a real provider fault. |
| S3 | note | `onboarding/interview.py` "THE BOUND", `identity/router.py:47` | The cap is per business. One account can create businesses freely, each with 0.50, so one account can still use up the per-process `LLM_RUN_BUDGET_USD` and stop every tenant. This was so before T230 and is already tracked (BEFORE_PILOT line 151-152, "limit per account too, or do T051 first"). | Create 3 businesses with one account and spend 0.50 on each: the process budget of 1.00 runs out. |

Checked, with no blocker, major or minor:
- **Enforced on the server, no client bypass.** The cap comes from `app.state.settings`, never from the body. The check is in `_context`, after `TurnClosed`
  and before the first `port.complete`. A retried `message_key` returns the stored turn with no call. A stale-closed retry gives `interrupted` with no call.
  `finish_turn`'s only HTTP caller is this route, and `run_turn` is used only by tests, evals and recording. A NaN or inf cap stops the settings from
  loading (tried `SETUP_DAILY_CAP_USD=nan`: `ValidationError`).
- **Tenant isolation.** `spent_since` runs on the session of the turn's `UserScope` (the caller's RLS, never the service role). It filters on
  `business_id`, and the RLS select policy allows only member rows. `business_id` comes from the path and has passed `require_role` in the claim.
  Another tenant cannot add to A's sum: RLS checks every insert for membership, the Data API is off, and the app sets `business_id` from the authorized
  turn. Purposes and the interval are bound parameters.
- **Nobody can lower the sum.** The table has `cost_usd >= 0` as a CHECK. Only SELECT and a column INSERT are granted (no UPDATE, DELETE or TRUNCATE),
  and `created_at` is not insertable, so no row can be backdated out of the window. `test_llm_calls_are_append_only` and `..._server_makes_id_and_created_at`
  pin this.
- **Concurrency.** The interview is per business, not per user. `begin_turn` takes `pg_advisory_xact_lock` on the business and refuses a new key while
  the last turn is open and younger than 120 s, so this holds across processes. `TurnRunner.start` makes the task at once, so `ends_at` is about claim + 90 s.
  `_asking` and `_question` run under `timeout_at(ends_at)`, so no call starts after it. A turn closed as stale meets `TurnClosed` in `_context`. Each
  call's row is written and awaited (shielded) before the call returns or re-raises its cancel, so the next turn sees it.
- **Every billed call counts.** `_run` counts an error after the stream began, and a sink failure, at the full reservation. A cancel is booked at the
  reservation and the row is awaited. `InvalidOutput` counts at its usage. A failure before the reply costs 0 (nothing was billed).
- **No leak.** `SetupCapReached` has no message. `failure_code` gives only the code. `_warn` logs the class name, code, business and turn. The stream
  sends `failed` with the code only.
- I ran `uv run pytest tests/integration/test_setup_spend_cap.py`: 11 passed.

Verdict: **ready** (security). No blocker, major or minor. S1 to S3 are notes on risks that were already there and are recorded in BEFORE_PILOT or the
Outcome draft.

### Tests — `qa-reviewer`

I ran `tests/integration/test_setup_spend_cap.py` (11 passed) and then broke the code eleven ways on a scratch copy outside the worktree (nothing in the worktree changed). Each row says whether a test went red.

| # | Severity | Where | What is missing or weak | How to see it fail |
|---|---|---|---|---|
| 1 | major | `test_setup_spend_cap.py:172-189` (criterion 3), `:373-404` (criterion 7) | The `business_id` filter of `llm/spend.py:26` is not pinned by any test. Both "other business" cases use `auth_users[1]`, so RLS alone hides those rows from user 0, with or without the filter. The case the filter exists for is one user who is a member of two businesses (an owner of two salons): business A at its cap must not block business B. Nothing tests it. Same finding as code-review #1; I confirm it by mutation. | On a copy, change `spend.py:26` to `where purpose = any(:purposes) ` (no `business_id`). All 11 tests stay green. Fix: seed `CAP + 1` into a second business of the same user (`seed(target, Seed(user.id, role="owner"))`) and assert this business still replies. Do the same for the "at once" case. |
| 2 | minor | `test_setup_spend_cap.py:270-302` (criterion 8, route) | If the route ignored the configured cap, the test would not go red quickly. The first request then reaches the extraction, where `served()` holds the fake (`app.release` is never set), and `mine.call` has no timeout. It goes red only after the 90 s turn deadline (turn_timeout, then the event assertion fails). I measured 101 s for the three tests hit by this mutation. A CI hang of 90 s per run is not a pass, but it is slow and looks like a flake. | On a copy, set `router.py` to `cap = Decimal("0.50")`. The test fails only after about 90 s. Fix: `app.release.set()` before the first call, or `asyncio.wait_for(..., 10)` around it, as the concurrency test does. |
| 3 | minor | `test_setup_spend_cap.py:222-225` (deadline) | `deadline_seconds=0.3` also covers the open-turn read, the sum query and the Brain reads that run before the model call, on a shared CI database. If they take over 0.3 s the turn times out before any call, no `cancelled` row exists, and `(row,) = ...` fails. It is a timing race on wall-clock, small but real. | Add a 0.4 s `asyncio.sleep` to `_context` on a copy: the test goes red with no row. Fix: a deadline of about 2 s (the stand-in sleeps 5 s, so it still cuts) . |
| 4 | minor | `test_setup_spend_cap.py:243-258` (criterion 5) | The re-send of the same key is tested through `run_turn` only. The route's own path for a stored failed turn (`closing(begun.stored)`, no `_run`, no model) is not tested for a `budget_exhausted` turn. It is existing code and already covered by `test_interview.py` for other failures, so low risk. | Not needed to merge; one extra HTTP send with the same `message_key` in the route test would close it. |
| 5 | minor | `test_setup_spend_cap.py:177` | Two of the three "other purpose" names are not real ones (`receptionist_reply`, `source_extract`; the real ones are `receptionist_turn`, `document_extract`). It still proves "not interview", but a prefix or `like` filter bug on real names would pass. | Cosmetic. Use `receptionist_turn`, `document_extract`. |

What I checked and found sound:

- **Mutations that went red:** check moved after the extract call (10 of 11 fail, all the at-cap tests via `model.requests == []`); `>=` to `>` (5 fail: at, zero cap, re-send, tenant, and others); window removed (the 25 h row); window 48 h (the 25 h row); window shortened (the 23 h plus ASK row, by reasoning); purpose filter removed (the "other purposes" row); outcome filter `ok` only (the invalid-output and deadline tests); route ignoring the setting (3 fail, slowly: row 2). Dropping either purpose from `INTERVIEW_PURPOSES` is caught by the ASK-only seed in test 2 and the 0.03 + 0.02 split in test 3.
- **Right layer:** the cap, the RLS read and the lock are tested against a real database (throwaway DB, owner's RLS session, own tenants, rows tagged by `provider_request_id`, aged by the harness's superuser SQL only). The fake is the model port; "no call" is `model.requests == []`. The settings bounds are a unit test. Criterion 9 is in the table test.
- **Concurrency test is deterministic:** the first send is held at the extraction; the three 409s are counted and the release happens only after the third (`all_busy`), under `wait_for` of 10 s and 30 s; no sleeps; rows are counted or summed, never read by order. The bound is computed from the requests the fake saw. It would go red if the lock failed (more than one 200, or `len(model.requests) != 2`) or if the next send were not refused. The bound assertion is loose (about 0.026 USD against a real overshoot of about 0.0003), so it guards the order of magnitude only.
- **Gate:** the file is under `tests/integration`, so it is in the `rest` leg of `make integration`; `test_settings.py` and `test_interview_said.py` are in `make test`. `gate (checks)`, `integration-timeouts` and `integration-worker` passed on PR #134 when I looked; `integration-rest` was still pending, and `isolation-e2e` failed at the `make up` step (before any test ran, so not a verdict on this task; re-run it). The old Hebrew string is not asserted anywhere.
- **Criteria not by tests:** 10 (no prompt, migration or contract change) is the diff and `make contract-check`; 11 is the verifier's screenshot; 12 is CI.

Verdict: **changes needed (one major, the missing two-businesses-one-user test).** The other four are minors; the builder may take rows 2 and 3 in the same pass because they are one-line edits.

---

### Fixes — checked by the orchestrator against each finding
- QA 1 (major) = reviewer 1: fixed in d8610425 (same user's second business seeded over cap in criteria 3 and 7; red without the
  `business_id` filter, 2 tests). QA 2, 3, 4, 5: fixed in d8610425 (route test released and bounded at 10 s; deadline 2 s, call held 30 s;
  route re-send of the failed key; real purpose names). Reviewer 2: fixed in 702794ae (duplicate removed). Reviewer 3: fixed in d8610425
  (`overview.md` flow (a) and llm row). Eval E3: fixed in d8610425 (bound figures at Haiku's prices). Eval E1, E2 and security S1–S3: no
  change (accepted residuals; E2 sent to T229; S1–S3 in the Outcome draft).

## Verification — written by `verifier`

Commit 1dac4b2a, branch `task/T230-setup-spend-cap`, shared local stack (T229 and the main checkout's app on 3000/8010 left untouched).

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Under the cap a turn is unchanged | pass | `pytest tests/integration/test_setup_spend_cap.py -v`: `test_under_the_cap_a_turn_replies_and_leaves_its_two_calls PASSED`. `pytest test_interview.py test_interview_cassettes.py apps/api/tests/test_interview_said.py apps/api/tests/test_settings.py -q`: `363 passed, 1 skipped` |
| 2 | At or over the cap: `turn_failed` `budget_exhausted`, zero requests, message kept, no write | pass | `test_at_or_over_the_cap_the_turn_fails_with_no_call_and_no_write[at]` and `[over]` PASSED. Live: `onboarding_messages` rows `1 owner_message` and `2 turn_failed budget_exhausted`, `llm_calls` rows 0, `proposals` 0 (see 11) |
| 3 | Only this business, the two purposes, last 24 h | pass | `test_only_this_business_s_interview_rows_of_the_last_day_count PASSED` |
| 4 | Failed and aborted turns count | pass | `test_a_billed_then_refused_extraction_counts_toward_the_cap`, `test_a_turn_cut_by_its_deadline_is_booked_at_its_reservation` PASSED |
| 5 | Re-send: same key returns stored turn, new key a new failure, no call | pass | `test_a_re_sent_message_returns_the_stored_failure_and_a_new_key_a_new_one PASSED` |
| 6 | Concurrency: one claims, others 409, spend within the bound | pass | `test_concurrent_sends_one_claims_and_the_spend_stays_within_the_bound PASSED` |
| 7 | Tenant isolation | pass | `test_one_business_at_its_cap_does_not_block_another_sending_at_once PASSED` |
| 8 | The setting: default, bounds, 0 refuses, route uses configured value | pass | `test_a_cap_of_zero_refuses_every_turn`, `test_the_route_uses_the_configured_cap_not_the_default` PASSED; `test_settings.py` inside the 363 passed |
| 9 | `failure_code(SetupCapReached) == "budget_exhausted"` | pass | `interview.py:210` maps it; `test_interview_said.py` in the 363 passed. Whole new file: `11 passed in 12.56s` |
| 10 | No prompt, migration or contract change | pass | `git diff --stat main...HEAD` lists 14 files, none in `prompts.py`, `supabase/migrations`, `packages/api-contracts`; `make contract-check`: `in sync (openapi.json, src/schema.ts)`; `make llm-replay`: `35 passed, 1 skipped` |
| 11 | Screen: Hebrew line under the kept message, RTL | pass | `SETUP_DAILY_CAP_USD=0` in `.env`; API on 8110 and web on 3100 (ports 3000/8010 were taken by the main checkout, so `make start` was not used; same commands as `scripts/start.sh` with `API_BASE_URL=http://127.0.0.1:8110`, no worker, `ANTHROPIC_API_KEY` a dummy given on the command line because the route answers 503 without a model port; cap 0 makes no call). Signed in as `demo-brain@example.com`, new business "T230 בדיקת מכסה", sent a message in `/setup`. Under it: "הגענו למכסת השימוש היומית של סוכן ההקמה. ההודעה שלכם נשמרה, ואפשר לשלוח אותה שוב מאוחר יותר." (exact approved words; computed `direction: rtl`, `<html dir=rtl lang=he>`), with a retry button. DB: `onboarding_messages` seq 1 `owner_message`, seq 2 `turn_failed` `budget_exhausted`; `select count(*) from llm_calls where business_id=...` gives 0 before and after. The failure is still shown after a reload. English: "The setup agent has reached its daily usage limit. Your message is saved, and you can send it again later." Screenshots: `tasks/evidence/T230/desktop-he-cap-reached.jpg`, `phone-he-cap-reached-after-reload.jpg`, `phone-en-cap-reached.jpg` |
| 12 | `make verify` green (CI) | unverified here | `gh pr checks 134` at the time of writing: `gate (integration-timeouts)` pass, GitGuardian pass; `gate (checks)`, `gate (integration-rest)`, `gate (integration-worker)`, `gate (isolation-e2e)` pending. Not run by me, by instruction |

**Unlisted things tried.** (a) Before the API had a model port, a send answered 503 and the screen showed the "not available in this environment" line; nothing was written (no turn claimed), the message stayed in the box. After restart, the same message gave the cap line. (b) Reload and the English locale at phone width keep the stored failure and the right words. Pressing "Try again" through the emulated phone did not register (my click, not confirmed as a bug); re-send is covered by criterion 5's test.

**Observations, not failures.** Stage-3 setup chapters with every item answered show no message box, so a fresh business was needed to reach the box. The local demo-brain account now also holds a business "T230 בדיקת מכסה" (left in place; harmless local data). No `ANTHROPIC_API_KEY` or real key was used or written; `.env` restored (no `SETUP_DAILY_CAP_USD` line); my API and web servers stopped, ports 3000/8010 untouched.

**Definition of done** (lines that apply to this verification): acceptance criteria seen working: met for 1 to 11; 12 waits for CI. Evidence in the task file and `tasks/evidence/T230/`: met. No definition-of-done line is known unmet apart from the CI check.

---

## Outcome — written by the orchestrator

- A business whose setup-interview spend in
  the last 24 h reached `SETUP_DAILY_CAP_USD` (0.50) gets the approved Hebrew line in the setup chat, with no model call and nothing
  written; over by at most one turn's two reservations (~0.03–0.04 USD at Haiku). Panel: 1 major and 9 minors in total, all fixed in
  d8610425 and 702794ae (see "Fixes"); verifier 11/11, plus CI. Paid: 0 USD.
- Pull request: #134 (https://github.com/giladmeidan/ai_recepcionist/pull/134).
- Board (proposed): Done row "T230 · setup interview daily spend cap per business · #134 · 2026-12-12".
- BEFORE_PILOT (proposed): (1) T080: "From T230 the setup interview is capped per business (`SETUP_DAILY_CAP_USD`, 0.50, rolling 24 h,
  checked at each turn's start; one turn's two calls can pass it). The playground, documents, websites and preferences have no cap."
  (2) "SDK retries (2×) after a dropped connection write no `llm_calls` row; reconcile the sums with the Console before the pilot."
  (3) "Any member, a viewer included, can insert `llm_calls` rows (the grant); harmless while the Data API is off, but with it on a
  viewer could block the interview for 24 h: write cost rows only through a server path; have WhatsApp's cap read through
  `llm.spent_since` too." (4) `budget_exhausted` also covers the process budget, where "daily" is not exact (eval E1).
- Handoff (proposed, "Where we are"): "T230 (#134): the setup interview stops at 0.50 USD a day per business, with a Hebrew line and
  no model call (`SETUP_DAILY_CAP_USD`; guide `docs/runbooks/setup-agent.md`)."
- Docs changed: `docs/architecture/overview.md` (flow (a), llm row), `docs/runbooks/setup-agent.md` ("The daily spend cap").
- Seen, not followed up: the verifier's click on "נסו שוב" at the emulated phone width did not register (desktop not tried).
