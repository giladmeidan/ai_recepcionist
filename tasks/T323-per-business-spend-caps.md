---
id: T323
title: One business's spend cannot stop another's (gate G1): a platform-wide rolling cap read from `llm_calls` through one definer (each business at most a ceiling of it), failing closed; per-business caps on the playground, sources and preferences; only a turn's first call meets the platform cap; every cap and window a bounded setting; ADR-039
group: phase-3
track: full
tags: ai, security, schema, schema
depends: T320 (merged); the migration slot (not beside T309, which also writes a migration)
touches:
status: done
lane:
branch: task/T323-per-business-spend-caps
pr: 158
done: 2026-12-16
waits:
spend:
---
# T323 — One business's spend cannot stop another's (gate G1)

| | |
|---|---|
| Phase | 3 (Receptionist that books, on WhatsApp) |
| Track | `full` |
| Tags | `ai` `security` `schema` (`schema` added by this brief: see Q2) |
| Depends on | T320 (merged); the migration slot (not beside T309, which also writes a migration) |
| Branch | `task/T323-per-business-spend-caps` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

**A migration IS needed (the plan and the board said none; Q2).** A platform-wide sum of `llm_calls` crosses every business, and no role may read across businesses (RLS: `authenticated` and `aibos_job` see one business). One migration: a `SECURITY DEFINER` function in `private` that returns the platform's `sum(cost_usd)` over a rolling window (one number, nothing else), executable by `aibos_api` only, like the webhook's lookup (ADR-032 d7); and an index on `llm_calls (created_at)` (the existing one starts with `business_id`, so the sum would scan the whole table on every model call). The comparison with the cap stays in code (`.claude/rules/database.md`: no business rule in a function).

### Questions for the owner (work starts on each recommendation; an answer changes a default or a line of scope)
- **Q1 (plan O6) The platform cap's value.** **Rec:** `LLM_PLATFORM_DAILY_CAP_USD`, with a default only under an explicit `APP_ENV=local` (5.00: above one salon's caps on every path, 3.60 at the defaults below); any other `APP_ENV` without it and the API and the worker refuse to start, naming the variable. For the pilot: the pilot salons' daily caps summed plus your margin (5 salons ≈ 18.00, so 25.00), and a monthly spend limit set in the Anthropic Console as an outer breaker (no code; `docs/references/claude-api.md`).
- **Q2 Scope: the migration above** (tag `schema`, the migration slot, T309 waits or goes first). **Rec:** approve. Rejected: a per-process rolling window in memory (a restart forgets it, and the API and the worker would each have their own: criterion 2 fails); the Console's limit alone (monthly, and it stops every business at once with no record per business).
- **Q3 Defaults of the three new caps** (rolling window, `llm_calls` by purpose; about 0.001 USD per Haiku call at today's sizes): playground 0.50 (hundreds of turns), reading sources 0.50 (documents and websites together: both write purpose `document_extract`; two caps would need a schema change to tell them apart; still under the existing 50 readings a day), preferences suggestion 0.10 (about 100 presses). **Rec:** approve as starting values.
- **Q4 One account, many businesses.** Caps are per business, so one account that makes N businesses gets N times every cap and can still reach the platform cap and stop everyone (BEFORE_PILOT "Phase 1 security pass, chat" (2), T051). **Rec:** not in T323; mark T051 (a cap on businesses per user) blocking before public sign-up, beside G1.

### Goal
With one salon at every one of its caps, every other salon's paid paths still run, and no budget lives in a process's memory: spend is read from `llm_calls` over a rolling window, per business for each path and once platform-wide as a circuit breaker. Gate G1 (plan §6): merged before any phone but the owner's test recipients reaches the receptionist (T232 depends on it).

### In scope
- **The platform cap in `LLMPort`.** The API's and the worker's process ports stop using the lifetime `Budget(LLM_RUN_BUDGET_USD)`. Before each call the port reads the platform's spend in the window (the definer, on a short `aibos_api` session with no role switch, as `channels/door.py`) and refuses when that spend + this process's reservations in flight + this call's reservation would pass the cap. The per-call reservation of `llm.budget` stays. A reservation is released only once its `llm_calls` row is written (or its write failed), so a settled call is never counted nowhere (today `_finish` settles before it writes). The sum cannot be read: refused before the provider (fail closed). A refusal writes its `llm_calls` row (cost 0, outcome `budget_exceeded`, as today) and an ERROR log line with ids only. Departure from plan criterion 3 ("an audit event"): `llm` imports no module and the cap is not a business's action; the row and the log are the record.
- `Budget` (the in-memory run cap) stays for script runs only: recordings (`LLM_RUN_BUDGET_USD`, Makefile), `make eval` (`EVAL_BUDGET_USD`), tests.
- **Per-business caps on the paths that have none**, checked at each path's start before any model call, summed in the caller's own RLS session (the job role's for the worker: its `llm_calls` SELECT policy exists), each counting only its own path: **playground** (`receptionist_turn` of `playground` chats, not simulation or WhatsApp ones; the turn ends `budget_exhausted`, the web's existing words); **preferences** (`preferences_suggest`; 502 `model_failed` type `budget_exhausted`, nothing written, as for any failed call); **reading sources** (`document_extract`; the document or website source fails `model_budget`, permanent, no retry). One reading or turn in flight can pass its cap (as setup and WhatsApp today).
- **WhatsApp at the platform cap**: the turn ends `budget_exhausted` and the "not available" line goes at most once per chat per roll, then silence, as at the business cap (today a port refusal writes no `notify`, so the line would go every turn).
- **Settings (DoD: every limit a bounded setting)**, in `core/settings.py` and `.env.example`, passed in, none a default inside a function: `LLM_PLATFORM_DAILY_CAP_USD` (Q1), `PLAYGROUND_DAILY_CAP_USD` 0.50, `SOURCES_DAILY_CAP_USD` 0.50, `PREFERENCES_DAILY_CAP_USD` 0.10 (each ≥ 0, ≤ 100; 0 refuses every call, as setup's), and `LLM_SPEND_WINDOW_SECONDS` 86400 (3600 to 604800), the window of the platform cap, the three new caps, setup's (replaces `interview.SPEND_WINDOW` and the constant `SETUP_DAILY_CAP_USD` default) and simulation's (replaces its `interval '24 hours'`). WhatsApp keeps T320's `WHATSAPP_CONTACT_DAY_SECONDS`.
- **ADR-039** (`new-adr`): spend caps, the definer on the API login, what the platform cap can and cannot bound. Docs that say "per process": `docs/process/gotchas.md`, `docs/architecture/overview.md` (llm row), `docs/runbooks/{upload-documents,read-website,setup-agent,demo-phase-2}.md`, `.env.example`'s `LLM_RUN_BUDGET_USD` comment; the plan's O6 and "no migration".

### Out of scope
Per-account caps (Q4); owner-set or per-business values (a table); a screen or any new web string; an API contract change; changing WhatsApp's, setup's or simulation's cap logic beyond the window setting; SDK retries (below); prompts, tools, cassettes; `sources/limits.py`'s constants (`DAILY_UPLOAD_CAP` and the file limits: a proposed BEFORE_PILOT entry); alerts.

### Steps (each a commit, the touched checks green)
1. Migration, the self-check's `DEFINERS`, the definer's tests (reviewable alone, the risky step).
2. The platform cap in `llm` (reader, in-flight, release after the row, fail closed), settings, the API and worker wiring; unit tests.
3. The three new caps and the shared window; one integration test per path.
4. WhatsApp once per roll at the platform cap; the cross-business, restart, roll and concurrency tests.
5. ADR and docs; the verifier's live check.

### Acceptance criteria (U unit · I integration on the stack · T tenant isolation · L live, verifier)
1. I: business A at its cap on every path (rows seeded in `llm_calls` and `simulation_results`): B's WhatsApp turn, playground answer, document reading, website reading (fake fetcher), preferences suggestion, setup turn (v1 and v2) and simulation scenario each reach the model (a scripted fake behind the real platform cap on the stack), through `create_app` with the fake and the worker's handlers.
2. I, one test per path: A over its own cap is refused with no fake call and its code: playground `budget_exhausted`; preferences 502 type `budget_exhausted` and no suggestion row; document and website `model_budget`, attempted once; setup `budget_exhausted`, WhatsApp `budget_exhausted` and simulation `daily_cap` (existing tests kept, now on the window setting). Just under the cap, each runs.
3. I: each cap counts only its path and business: playground ignores A's simulation and WhatsApp `receptionist_turn` rows; sources ignores interview rows; B's rows never count for A.
4. U+I: the API's real-process port and the worker's process port hold no lifetime budget; two ports over one database (a restart, or API and worker) allow the same: what one spent, the other sees.
5. I: platform cap reached by rows of several businesses: every path refuses with its code above and no provider call; each refusal has its `llm_calls` row (cost 0, `budget_exceeded`) and one ERROR line (no text, no phone); once the rows leave the window (backdated as `postgres`, a short window passed in), calls run again with no restart.
6. I: at the platform cap a WhatsApp chat gets the "not available" line once per roll, then nothing; a voice note too.
7. U: 40 concurrent calls of 10 businesses through one port, slow fake backend: spent + reserved never passes the cap; the reservation is held until the row is written. I: two ports at once: total `llm_calls` cost passes the cap by at most the other port's reservations in flight when it was reached (plan criterion 5).
8. U: the platform sum fails to read (database error): the call is refused before the provider and each path ends with its existing error code (never a success, never a hang).
9. T: the definer runs for `aibos_api` only (`authenticated`, `aibos_job`, `aibos_queue`, `anon`: 42501); it returns one number, no id; `search_path = ''`, and a planted `pg_temp` type changes nothing; an out-of-range window is refused; the self-check pins it.
10. U: each new setting is bounded and fails out of bounds at load; a non-default value is honoured by a test; outside an explicit `APP_ENV=local` with no `LLM_PLATFORM_DAILY_CAP_USD` the API and the worker refuse to start; `SPEND_WINDOW`, the setup constant and simulation's literal are gone.
11. Every replay and cassette test passes unchanged, with no recording; `make contract-check` shows no diff; no `apps/web` change; `make verify` green in CI.
12. L (`make start`, Haiku, at most 0.10 USD): demo salon B answers in the playground, the setup turn, the preferences press, a document, `dana-salon.example` and `make whatsapp-sim`, while business A, its `llm_calls` filled past its caps, gets each path's existing words; then the platform cap set just above today's sum: every path refuses and no `llm_calls` row costs more than 0. Evidence in the task file.

### Files likely touched
- `supabase/migrations/20261216*_platform_llm_spend.sql` (new); `tests/tenant-isolation/test_schema_self_check.py`, `tests/tenant-isolation/test_platform_spend.py` (new)
- `apps/api/src/aibos_api/modules/llm/{budget.py,runner.py,spend.py,_claude.py,errors.py,settings.py,__init__.py}`, `apps/api/src/aibos_api/core/settings.py`, `apps/api/src/aibos_api/app.py`, `.env.example`
- `apps/api/src/aibos_api/modules/receptionist/{deps.py,router.py,turn.py}`, `modules/onboarding/{preferences.py,router.py,interview.py,agent.py}`, `modules/sources/{extract.py,website_job.py}`, `modules/simulation/service.py`, `modules/channels/turn.py`
- `apps/workers/src/aibos_workers/{extract.py,website.py,whatsapp.py,simulation.py}`
- `apps/api/tests/llm/test_llm_platform_cap.py` (new), `apps/api/tests/test_settings.py`, `tests/integration/test_spend_caps.py` (new; the `rest` group), `tests/integration/test_setup_spend_cap.py`
- `docs/decisions/ADR-039-*.md` (new), `docs/architecture/overview.md`, `docs/process/gotchas.md`, `docs/runbooks/{upload-documents,read-website,setup-agent,demo-phase-2}.md`, `docs/plan/whatsapp-protection-plan.md`

### Tests
- Unit (scripted fake, fake platform reader): 4, 7, 8, 10. Integration (stack, two businesses each, rows seeded or backdated as `postgres`): 1–3, 5–7. Tenant isolation: 9. Replay: 11. Live: 12.
- Evals: no prompt, tool or schema of model output changes, so no set is re-run (Owner approval); `eval-engineer` checks that the harnesses build their own `Budget` and no cap reaches a case.

### Review panel
- `reviewer`: brief met, scope (no web, no contract change), simplicity, module boundaries (`llm` imports no module), invariant 12.
- `security-reviewer`: tagged `security`; a definer that reads across every business on the API login, fail closed, caps that a member, a customer or one business cannot pass or turn against another; Q4.
- `qa-reviewer`: tagged `ai` `security` `schema`; a test per path that fails without its cap, the concurrency bound, the roll, the restart, each boundary.
- `eval-engineer`: tagged `ai`; replays and harnesses unchanged, WhatsApp's line once per roll, no eval case limited by a cap.

### Risks, invariants and what to read first
- A process left on a lifetime budget, or a path that misses its cap, defeats the gate: criteria 2 and 4 name each one. An extra `await` before the reservation changes `CallRunner`'s cancel reasoning (its docstring): a cancel there must spend and record nothing.
- Undercount: a sink write that fails, and SDK retries after a dropped connection (2× by default) write no row. BEFORE_PILOT's SDK-retries entry is **not taken**: the SDK hides them inside one call; Q1's margin covers them, and the Console reconcile stays a pilot step. T080's entry is taken except per-account (Q4) and "any member can insert `llm_calls` rows": still unreachable (Data API off), but now a forged row would stop every business; its line should say so.
- Invariants: 2 and 3 (the definer bypasses RLS for one number, server code only, ADR-032 d7's pattern); 12; 13 is untouched (no audit event, see In scope).
- Read first: plan §1, §4–§6; BEFORE_PILOT T080 and "WhatsApp protection plan · T323"; `llm/{budget,runner,spend}.py` docstrings; `channels/{door,turn}.py`; T320's brief; `.claude/rules/database.md`; testing.md "Testing things that talk to a model".
- Cost: Haiku only; criterion 12 about 0.05 USD (six paths once), cap 0.10. No recording.

### Owner approval
Needed: `security`, `schema` (new), a scope change (the migration), Q1–Q4, and no eval run for an `ai` task (DoD) because no model input changes. · Given on: 2026-12-16 ("Yes"): the brief as
written, Q1–Q4 as recommended, the migration, and no eval-set run.

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

**Steps 1-5 built (steps 1-2 by an earlier builder), then one fix pass on the review (M1, R1-R4, Q1-Q3, Q5, Q6, S1-S3, S5, M2, M4).**
- Step 1: migration `20261216140000_platform_llm_spend.sql` (definer, `search_path=''`, `aibos_api` only, window 3600..604800; index on `llm_calls (created_at)`), the self-check's `spend` fact, `test_platform_spend.py`. Never applied to the shared DB (throwaway DBs only).
- Step 2: `llm/platform_cap.py` (`PlatformSpendGate`, `DatabasePlatformSpend`); `CallRunner(budget=|platform=)`, `Budget` script-only; a reservation is released after the row write; refusal = `PlatformCapReached` + one ERROR line, an unreadable sum = `SpendCheckFailed` (fail closed); API and worker refuse to start without the cap outside an explicit `APP_ENV=local`.
- Step 3: `SpendCap` is the one cap a path takes (`None` = script run); playground, preferences, sources caps and the shared window setting. Step 4: WhatsApp's line once per chat per roll (`cap_line_told`); `test_spend_caps.py` plays all 8 doors behind the real gate. Step 5: ADR-039 and the "per process" docs.
- **M1, the orchestrator's ruling (owner-delegated):** the platform cap refuses only the FIRST model call of a turn. `LLMRequest.opens_turn` (default True, set by the code that runs the loop, never from model output): `converse` (WhatsApp, playground, simulation) sends False from its 2nd call; setup v1's ask and v2's reply/retry send False (v2's reply opens the turn when the extraction was skipped). Later calls still reserve, count and write their row. A turn can pass the cap by its rounds x the turns in flight (ADR-039); the S3 bound assumes one API process and one worker.
- Fix pass: `cap` is a required keyword on every path function and `TurnDeps.platform_reached` is required (scripts and tests say `None`); non-default cap/window/ceiling/deadline asserted in the worker, router and wiring tests (`test_spend_cap_wiring.py`, `test_extract_binding.py`, ...). Q2: each path fails closed (documented codes), the real reader fails closed on a dead DB and a missing definer, a locked-table test proves the read deadline. S1: the definer sums `least(per-business sum, ceiling)` (`LLM_PLATFORM_PER_BUSINESS_CEILING_USD`, default 5.00, startup refuses it above the cap; the definer's signature is now `(int, numeric)`). S5: a self-check finding if the definer's owner lacks `rolbypassrls`. R2: `LLM_SPEND_READ_DEADLINE_SECONDS` (0..30, default 3), definer bounds read from the setting's metadata in the test. R3: platform cap `le=100`. M2: one SQL for "told" (honours `notify` and a failed send). Q5/Q6: `in_flight == 0` after five endings of a streamed call; the two-ports bound is `cap + room x reserved`; a 5 s timeout on the 40-call test.
- Deviations: (1) per-path caps tests live in each path's own file; (2) criterion 1 seeds A's rows in `llm_calls` only, QA Q4's `simulation_results` seeding is NOT done (optional); (3) a simulation at the platform cap ends not passed with no code of its own; (4) `ceiling <= cap` means a platform cap below 5.00 needs an explicit ceiling (tests did); (5) the setup rigs' `with_cap` now says `cap=None` itself.
- Not in this pass (orchestrator's BEFORE_PILOT): R5, M3, S4. The verifier's live check (criterion 12) is not done.
- Ran (after the fixes): `apps/api/tests` + `apps/workers/tests` 4417 passed, 1 skipped; `make lint`, `make typecheck`, `make imports` (25 kept), `make contract-check` (in sync), `make llm-replay` (35 passed, 1 skipped), `mypy tests/integration tests/tenant-isolation` clean; `make integration` 3094 passed, 8 skipped (14m33); `make tenant-isolation` 1551 passed, 52 skipped; `test_spend_caps.py` 35 passed. No real model call, `make verify` not run, nothing pushed.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `apps/workers/src/aibos_workers/extract.py:76`, `website.py:64`, `whatsapp.py:172`; `sources/extract.py:162`, `website_job.py:124` (`cap: SpendCap \| None = None`); `apps/workers/tests/test_extract_binding.py:117-123` | No test proves the worker passes the sources cap or the platform probe to the jobs. Criterion 1 says "through ... the worker's handlers", but `test_spend_caps.py`'s `document`/`website` doors call `extract_source`/`read_website_source` directly with `cap=None`, and the per-path tests pass `cap=` themselves. Because `cap` defaults to None (no cap), losing the wiring is silent. | Delete `cap=process_cap()` from `handle_extract` (or `handle_read_website`), or `platform_reached=` from `handle_whatsapp_turn`: every test stays green, and in production a business reads documents and websites with no cap. Fix: assert `seen["cap"] == SpendCap.of(settings.sources_daily_cap_usd, window)` after `configure_llm` in the binding tests, do the same for `handle_extract` and `platform_reached`, and drop the `= None` defaults so a caller must choose (scripts pass None explicitly). | |
| R2 | minor | `llm/platform_cap.py:51`; migration line 36; `tests/tenant-isolation/test_platform_spend.py:37` | `READ_DEADLINE_SECONDS = 3.0` is a code constant. That breaks the DoD line "every limit ... a bounded setting" (owner, 2026-12-16), and the build log does not list it as a departure (door.py's 3 s predates the rule). The SQL bounds 3600..604800 copy `LLM_SPEND_WINDOW_SECONDS`'s `ge`/`le`, but the test uses its own literals, so nothing ties the two together. | Change the setting's `le` to 1209600 and set the window to 14 days: settings load, then every model call ends `SpendCheckFailed` (SQL 22023) and every paid path fails. Fix: make the deadline a setting, or have the owner accept it in the Outcome. Read the bounds from `Settings.model_fields["llm_spend_window_seconds"].metadata` in the definer test. | |
| R3 | minor | `core/settings.py:166` | `LLM_PLATFORM_DAILY_CAP_USD` is bounded `le=1000`. The brief's settings line gives the four caps "each ≥ 0, ≤ 100", and the build log does not mention the change. | `LLM_PLATFORM_DAILY_CAP_USD=500` loads, where the brief's bound would refuse it. Either use `le=100` (the pilot needs 25) or log it as a deviation. | |
| R4 | minor | `app.py:102` "(one client, one budget)"; `sources/reading.py:22` "one budget the worker shares"; `onboarding/preferences.py:979` "the process's one budget"; `apps/api/tests/test_receptionist_wiring.py:5` | Comments the change made untrue: the processes no longer hold a budget (DoD, "Docs that the change made untrue"). | Read the lines against ADR-039 decision 1. | |
| R5 | minor | `receptionist/spend.py:18-25` | `receptionist` sums `public.llm_calls` (llm's table) itself, against `llm/spend.py`'s own docstring ("a caller ... asks here and never reads it itself") and `.claude/rules/api.md`. `channels/turn.py` and `simulation/runner.py` already do this, so it extends an existing breach rather than starting one. | Not a runtime failure. Either add a sum to `llm.spend` that takes the conversation ids (or a subquery of `conversations` passed in), or record the pattern as accepted. | |

Departures judged: (a) The definer's window bounds as SQL literals are acceptable as a guard against an unbounded scan, but they must be pinned to the setting (R2). The 3 s deadline is R2. (b) `SpendCap | None` as "script run" is sound as a type. The `= None` default is the problem (R1). (c) `TurnDeps.platform_reached` with a failed read counted as "not reached" is acceptable: no model is called either way, and the next typed message meets the fail-closed gate. The probe uses `>=` while the gate checks `+ reservation >`, so near the cap a voice note can still get the fixed NON_TEXT line before a text gets the cap line. That is harmless. (d) The `aibos_job` comment in the migration is acceptable but fragile: it steers a test fixture's regex, and if someone rewords it, `test_job_role` fails loudly rather than silently. (e) The eval `TrackedBudget` change is correct: the amount is kept at reserve time and `assume` adds it once beside the held reservation, which is then released at $0. Its race between concurrent calls is the same as before. Deviations (1) to (5) in the build log are acceptable. Criterion 12 (live) is the verifier's.

Checked with no finding:
- The reservation is released in `_deliver`'s `finally`, after every sink ran. `PersistingCallSink` commits its own short transaction, so the row is visible before the release. The "released since `before`" add-back can only count a call twice (which refuses), never zero times.
- A cancel inside `acquire` records nothing and spends nothing. A cancel after it spends the reservation in full.
- A `PlatformCapReached` refusal writes a $0 `budget_exceeded` row and one ERROR line with ids only. An unreadable sum (including `TransactionDeadlineExceeded`, a `RuntimeError`) becomes `SpendCheckFailed` before the provider.
- `llm` imports only `core`.
- Every start path: `make start` and the e2e worker set `APP_ENV=local`. The e2e API, the contracts script, every test app and every eval or recording are not real processes or carry their own `Budget`. The worker refuses with `EXIT_FAILED`.
- Each per-path code: playground `budget_exhausted` before `finish_turn`, preferences 502 inside the mapped `try`, sources `model_budget` permanent, setup and simulation on the window setting.
- The playground sum's join and `conversation_id` on `loop.py`'s requests.
- WhatsApp's once per roll: `_cap_told_before` and `_CAP_TOLD`.
- No `apps/web` change and no contract change in the diff.
- I ran `apps/api/tests/llm/test_llm_platform_cap.py` and `apps/workers/tests/test_extract_binding.py`: 25 passed.

Verdict: changes needed (R1).

### QA — `qa-reviewer`

Read the brief, the diff, every new and changed test of the 12 criteria and the source they
pin. CI on PR 158 was still pending when I read it (all legs "pending"), so point 7 (new files
collected) is by the Makefile's groups only: `test_spend_caps.py` falls in `integration-rest`,
`test_platform_spend.py` in `isolation-rest`, `test_llm_platform_cap.py` in `make test`; none is
named in an `--ignore` list. I ran no test: the doubts below are read off the code (each
"how to see it fail" is a one-line change that leaves every test green).

What is sound: the platform cap per path (`test_spend_caps.py`, 8 paths x refuse/lift, real
`DatabasePlatformSpend` on a throwaway DB, refusal row at cost 0, one ERROR line with ids only,
rows backdated as `postgres`); the two-ports test (fails if the second port ignores the DB:
total would be under the cap); the unit tests of the gate (reservation held until the row is
written, failing sink releases, a call that ended during the read is counted, 40 calls of 10
businesses with a high-water mark, cancel before and after the reservation); the definer's
tenant-isolation tests (six roles, one number, window range and edges, pg_temp planting, ACL
read from the catalog) plus three plants in the self-check; the per-path caps' own tests
(playground, preferences, sources, setup, simulation): `>=` boundary, 0 refuses, other purpose,
other business, other channel, and a non-default window all asserted; settings bounds and
non-default values; refusal to start (API `create_app`, worker `run_process`, naming the
variable). All use throwaway databases and their own tenants.

| # | Severity | Where | What is missing | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `apps/workers/src/aibos_workers/extract.py:62` (`process_cap`, `configure_llm`), `:75` and `website.py:60` (`cap=process_cap()`); `apps/workers/tests/test_extract_binding.py` | The sources cap (criteria 2 and 10, documents and websites) has no test of its WIRING. Every per-path test calls `extract_source` / `read_website_source` with a hand-made `cap=SpendCap(...)`, and `cap` defaults to `None`, which means no cap. Nothing asserts that `configure_llm` builds `SpendCap.of(settings.sources_daily_cap_usd, settings.llm_spend_window_seconds)` (the binding test checks only the platform gate's cap), or that `handle_extract` and `handle_read_website` pass it (the website binding test records the kwargs and asserts `fetcher` only). Same for simulation: `workers/simulation.configure` copying `llm_spend_window_seconds` into `SimulationConfig.window_seconds` and the API router's `_window` are unasserted (`test_simulation_binding` checks only `daily_cap_usd`; the integration tests pass `window_seconds` straight in). | Delete `cap=process_cap()` from `handle_extract` and `handle_read_website`, or make `configure_llm` read `playground_daily_cap_usd`, or hard-code `86400` in `simulation.configure`: every test stays green, and in production a business's document and website readings have no cap at all. Add to `test_extract_binding.py`: after `configure_llm(settings_with(sources_daily_cap_usd=0.3, llm_spend_window_seconds=7200))`, `process_cap() == SpendCap(Decimal("0.3"), 7200)`, and `handle_extract` / `handle_read_website` hand it to the monkeypatched job; likewise `simulation.configure(settings(llm_spend_window_seconds=7200))` gives `window_seconds == 7200`. | |
| Q2 | major | `tests/integration/test_spend_caps.py` (no test); `apps/api/tests/llm/test_llm_platform_cap.py:318` | Criterion 8 ("each path ends with its existing error code, never a success, never a hang") is proved at the port only. No path is played with a reader that raises: the new `SpendCheckFailed` (not a `BudgetExceeded`) is mapped by each path's generic `LLMError` branch (`turn.py:130`, `interview.py:220`, `extract.failure_code` -> `model_failed`, retryable), a mapping nobody has seen happen for WhatsApp (does the customer get a line, is the turn retried?), playground, preferences, setup v1/v2, document, website, simulation. Also `test_a_sum_that_never_answers_...` raises `TimeoutError` at once from a fake, so it passes with `READ_DEADLINE_SECONDS` and `transaction_deadline` deleted: the "no hang" half is unproved, and the real `DatabasePlatformSpend` has no failure test at all (a revoked execute right, a dead engine). | Make `acquire` let the reader's exception through, or make a path treat `SpendCheckFailed` as a success: the unit test goes red, no path test does. Add to the `PATHS` table a third parametrised run with a reader that raises (or a `gate_over` whose engine points at a closed port or whose role lacks execute), asserting no provider call, the path's own failure code, one `spend_check_failed` row, and that the call returns within a bound. | |
| Q3 | minor | `apps/api/tests/test_receptionist_wiring.py:60`; `tests/integration/test_spend_caps.py:370`; `apps/workers/src/aibos_workers/whatsapp.py:172` | Non-default honoured for the PLATFORM gate: the wiring test asserts `window_seconds == 86400`, the default, and the cap 7.5; so `build_platform_gate` passing a constant window, or the worker not passing `platform_reached=gate.reached` (a voice note at the platform cap then gets the fixed "text only" line), fails nothing (the integration tests pass `platform_reached` and the window by hand). The lift test builds a NEW `gate_over(..., window=3600)` and calls it "the same objects, no restart". | Hard-code `window_seconds=86400` in `build_platform_gate`; drop `platform_reached=` in `handle_whatsapp_turn`. Add `llm_spend_window_seconds=7200` to the `capped(...)` settings in the wiring test and assert `built.platform.window_seconds == 7200`; one binding test that `handle_whatsapp_turn`'s deps carry `platform_reached` after `configure_llm`. | |
| Q4 | minor | `tests/integration/test_spend_caps.py:326`, doors `document`, `website`, `setup_v1`, `setup_v2`, `simulation` | Criterion 1's per-business half is not exercised on five of eight doors: they run with `cap=None` (`arun` default, `rig.turn` with no `daily_cap_usd`, simulation seeds no `simulation_results` row; deviation 2 in the log), so B "reaching the model" there proves only that the platform cap is not B's. The business-isolation of those caps is proved elsewhere (criterion 3 tests), so no hole, but the criterion as written is only partly met and the log says it. | Remove the `business_id` filter from `spent_since`: criterion 3's tests go red, criterion 1's document, website and setup doors stay green. Give each door its path's default `SpendCap`, and seed `simulation_results` for A. | |
| Q5 | minor | `tests/integration/test_spend_caps.py:156-160` (`Outcome`), `apps/api/tests/llm/test_llm_platform_cap.py` | Nothing asserts `gate.in_flight == 0` after a path that streams (the playground uses `stream`, a failure after the provider began) or after the `internal_error` and `SinkFailure` branches of `_run`; the unit tests release-check `complete` only. A leaked reservation is never given back in a real process, so every leak shrinks the platform cap for ALL businesses until restart. Reading `_run`, each branch goes through `_finish` and `_deliver`'s `finally`, so none leaks today; nothing keeps it so. | In `_run`, skip `_finish` in the `except Exception` branch: no test goes red. Add a unit test per branch (stream ok, stream failing after `begun`, a backend raising `RuntimeError`, `on_text` failing) ending `gate.in_flight == 0`, and have `gate_over` doors assert it after the playground turn. | |
| Q6 | minor | `tests/integration/test_spend_caps.py:546`; `apps/api/tests/llm/test_llm_platform_cap.py:286` | The two-ports bound is `total <= cap + each * reserved` with `each = 10` and a cap of 8 reservations: two ports can grant at most 16, below the 18 allowed, so the assertion is loose (it catches "no gate at all", not "one port also counts nothing in flight"), though `granted and refused` and the final truth check help. The unit 40-call test spins on `asyncio.sleep(0)` with no timeout: a regression hangs CI to its job limit instead of failing. | Make a port's own in-flight count wrong by one reservation: the 18 bound still holds. Assert `total <= cap + other_in_flight_at_read` with `each` equal to the other port's in-flight limit (8), and wrap the spin in `asyncio.timeout(5)`. | |

Verdict: changes needed. No blocker. Two majors (Q1, Q2): a worker handler that silently drops
the sources cap, and a fail-closed claim (criterion 8) proved at the port and nowhere else. Q3 to
Q6 are cheap and worth one builder pass. Criterion 12 (live) is the verifier's and not done.

### Security — `security-reviewer`

Read `git diff origin/main...6cccba6c`, the brief, plan §4–6, ADR-039, ADR-020/032, `.claude/rules/database.md`
and the `llm_calls` migration. Ran no test (the stack was not needed for what is below; the definer's own cases
in `test_platform_spend.py` cover the checks I would have written). Checked and sound:
- **The definer** (`20261216140000_platform_llm_spend.sql`): `security definer`, `set search_path = ''`, in
  `private`; every relation, type and function qualified (`public.llm_calls`, `pg_catalog.sum/now/make_interval`,
  `::pg_catalog.numeric`); operators are never looked up in `pg_temp`; returns one `numeric`, no id, no row;
  window null or outside 3600..604800 is 22023, the same bounds as `LLM_SPEND_WINDOW_SECONDS`; `revoke all from
  public`, `execute` to `aibos_api` only (the test reads the ACL: owner and login only; `authenticated`, the job
  role, `anon`, `service_role`, `aibos_queue`, `authenticator` hold nothing); `private` is not under Supabase's
  `public` default privileges. The self-check pins definer, ACL and `search_path` (three plants).
- **Who calls it**: a separate engine on the API's login, `session_scope` with no role switch
  (`guard_against_bypass_role` on the engine), the worker on the login it already had (ADR-020): no new privilege.
- **Fail closed**: any reader error or the 3 s `transaction_deadline` (covers pool wait) is `SpendCheckFailed`
  before the provider; a cancel before the reservation spends and records nothing; the worker builds no port
  without `configure_llm`; the API and the worker refuse to start without the cap unless `APP_ENV=local` was
  given explicitly (`model_fields_set`); NaN/inf/negative are refused by the field bounds and the gate.
- **Per-business caps** run in the caller's RLS session (user scope, or the job role's own `llm_calls` SELECT
  policy) with `business_id` from the claimed turn or the job, never the body; B's rows cannot count for A.
  Overshoot per business is bounded by `MAX_RUNNING_PER_BUSINESS = 5`, one preferences press at a time, and
  `WORKER_CONCURRENCY` readings of at most 60 000 characters.
- **Records**: the ERROR line carries `reason`, `business_id`, `purpose`; the gate's line the error's class
  name; `PlatformCapReached`'s text (dollar figures) reaches no response, turn payload or source row (no
  `str(error)` on any path); refusal rows are `LLMCallRecord`s (no text column exists).
- **WhatsApp**: the once-per-roll rule reads only the chat's own stored endings; the voice-note probe failing
  open calls no model.

| # | Severity | Where | Attack / what is wrong | Fix direction | Status |
|---|---|---|---|---|---|
| S1 | minor | `supabase/migrations/20261201165423_llm_calls.sql:75,116`; `20261216140000_platform_llm_spend.sql:40` | Any member, a viewer of a business they created themselves included, may INSERT an `llm_calls` row with any `cost_usd` (membership-only policy, no upper bound). Before T323 that blocked their own interview; now one row `cost_usd = 1e9` stops **every** business's paid paths for the window, repeatable. Unreachable today only because the Data API is off (`supabase/config.jsonc`) and no server path takes a cost from a client. | Cheapest and also closes a single business's overshoot: bound each business's share inside the sum (`sum(least(per_business_sum, :ceiling))`, `ceiling` passed in from settings: one business's caps plus margin), so no one tenant can trip the platform cap. Either way add `llm_calls` (now "stops every business") to BEFORE_PILOT's "Before the Data API is enabled anywhere" bullet. | |
| S2 | minor | `sources/extract.py:162`, `sources/website_job.py:124`, `onboarding/preferences.py:1054`, `onboarding/interview.py:625,714`, `onboarding/agent.py:676,781` | Every per-business cap now defaults to **off** (`cap: SpendCap \| None = None`). Before T323 setup's default was the 0.50 cap (fail-safe); now a new call site, or a refactor that drops the keyword (QA Q1 shows the worker's two are untested), silently runs that path uncapped in production, leaving only the platform cap. | Make `cap` a required keyword with no default; script runs, evals and tests pass `cap=None` explicitly. | |
| S3 | note | `llm/platform_cap.py:1-25`, ADR-039 "Bad" | The overshoot bound ("the other process's in-flight") assumes exactly one API and one worker process; `uvicorn --workers N` or a second worker replica adds N gates that cannot see each other. ADR-039 should state the bound as "sum of every other process's in-flight". | | |
| S4 | note | `tasks/BEFORE_PILOT.md:394` (T051) | Q4 accepted: one account with N businesses gets N times every cap and can reach the platform cap. The T051 entry still says "before M4" and does not say it is blocking before public sign-up beside G1, as the brief's Q4 decided (orchestrator's edit). | | |
| S5 | note | `20261216140000_platform_llm_spend.sql` | The sum crosses tenants only because the owner `postgres` bypasses RLS on a `FORCE`d table; a deploy that runs migrations as a role without BYPASSRLS gets 0 from the function (the cap silently never trips). Same dependency as the webhook lookup; the throwaway-DB test proves it only for CI's target. A self-check fact on the owner's `rolbypassrls` would pin it. | | |

Verdict: ready from the security angle. No blocker, no major. S1 and S2 are cheap and worth the builder pass
(S1 matters the day the Data API or any client-supplied cost appears); S3–S5 are one-line doc or bookkeeping.

### AI behaviour — `eval-engineer`

Read `git diff origin/main...6cccba6c`, the brief, the build log and the other reviewers' rows. Cost spent: 0.00 USD
(no model call; every check below is a diff read or a replay with no key).

**Claim 1, no model input changes: confirmed.** The diff touches no prompt module, `RULES`, tool schema, model-output
schema, cassette, `packages/eval-datasets` file or `apps/web` file (the only `sources/prompts` change is an import of
`EXTRACT_PURPOSE` in `sources/extract.py`). `max_tokens`, model, `temperature` and request builders are untouched. Ran
here: `make llm-replay` 35 passed 1 skipped (the opt-in recording); the seven cassette tests
(`test_{receptionist,interview,interview_v2,document,preferences,whatsapp,simulation}_cassettes.py`) 45 passed 7
skipped (the record tests); the nine eval-harness test files (`test_evals`, `test_whatsapp_evals`,
`test_interview{,_v2}_evals`, `test_document_evals`, `test_website_evals`, `test_preferences_evals`,
`test_conflict_evals`, `test_conversation_evals`) 578 passed. The one cassette-named file in the diff is
`test_simulation_cassettes.py`: one line, `window_seconds=86400`, a required new argument.

**Claim 2, no cap can stop or alter an eval case: confirmed.** Every harness gets its port from
`build_claude_port(settings, max_retries=0, budget=Budget(...))` (`run_evals.real_port`) or a test's `make_port`
(`Budget(cap)`), and the record targets build `Budget(settings.llm_run_budget_usd)`; none passes a `platform` gate
and none reads `Settings.platform_cap_usd()` (`load_llm_settings` is used, which has no platform cap), so
`LLM_PLATFORM_DAILY_CAP_USD` is not needed for `make eval` or `make record-*`. The new per-business caps are
`cap: SpendCap | None = None` on `run_turn`, `finish_turn`, `run_turn_v2`, `finish_turn_v2`, `prepare` and
`extract_source`; the harnesses call the first four without it (None, no cap) and the document and website sets
never reach `extract_source` or `suggest_from` (they call `read_in_halves` themselves). The playground cap lives in
the route's task, not in `finish_turn`, so the receptionist set (`run_evals` calls `run_turn`/`finish_turn`) cannot
meet it. WhatsApp's `TurnDeps.platform_reached` defaults to None. The only things a cap could now reach in an eval
are the WhatsApp business cap and the contact limits, both T315/T320 and unchanged. See M1 for S2's fix direction.

**`TrackedBudget` / `assume()`: correct.** Old: `Meter` (a sink) did `reserve(last)` then `settle(held, amount)` on an
unknown-cost call (`timeout`, `unavailable`). Now the port releases after its sinks ran, so `settle` had not yet
set `last_reserved`; moving the write to `reserve` is right, and `Budget.acquire` calls `self.reserve`, so the
override (and the `exhausted` flag on a refusal) is honoured. `assume(amount)` adds to `_spent` while the call's own
reservation is still held and is then released at $0: `spent` ends at `amount` once, `reserved` at 0. During the sink
`spent + reserved` is `2 x amount`, but a sink reserves nothing, so no call is refused for it. A real improvement:
the old `reserve` inside the sink could raise `BudgetExceeded` at the cap, which `_deliver` swallowed, losing the
assumed spend; `assume` cannot refuse. Covered by `test_evals.py:1267-1298` (assumed > 0, real + assumed = spent,
both `ProviderTimeout` and `ProviderUnavailable`); they pass. `last_reserved` is last-writer-wins under concurrent
calls on one budget, as before.

**What a customer sees.** WhatsApp at the platform cap: the turn ends `budget_exhausted`, the existing line ("not
available right now", feminine, no claim of any action) goes if no earlier `budget_exhausted` ending of the chat is
inside the roll and none carries `notify: false`, else nothing; a voice note takes the same rule through the probe
at the claim. Playground: `budget_exhausted`, the web's existing `budget` words (`chat/failure.ts`). Preferences: 502
`model_failed` (the web has one generic model-failed state, no budget words). Sources: `model_budget`, the web's
existing "usage limit reached, upload again later". A platform-sum read that fails (`SpendCheckFailed`, an `LLMError`
but not a `BudgetExceeded`) ends as `model_error` (turn paths: the WhatsApp generic apology each turn, the
playground's error words) and as retryable `model_failed` for a source: nothing says anything succeeded. No refusal
text, dollar figure or phone reaches a customer or a row (`str(error)` is never stored). The customer is never told
something false; the one gap is the reverse (M1).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| M1 | major | `llm/platform_cap.py` `acquire` (checked on every call, not once per turn); `receptionist/turn.py` `finish_turn`; `channels/turn.py` `_outgoing` / `_cap_told_before` | The platform cap is checked on every model call, and a receptionist turn makes several (tool call, then the reply). The business caps are checked once at the start, so a turn never died halfway; this one can. If the first call chose `book_appointment` and the booking was made, and the next call is refused, the turn ends `budget_exhausted`: the customer gets "I am not available, try later" (or, if that line already went in her chat this roll, silence) while the appointment exists on the salon's calendar. The breaker trips for every business at once, so every conversation mid-booking at that moment is hit. Nothing is claimed that did not happen, but the customer is told the opposite of what happened and may book again. Nothing in ADR-039, the docstrings or the tests mentions a mid-turn refusal (`grep` finds none; `test_spend_caps.py` refuses only the first call). | Read-only finding, I ran nothing: a scripted fake whose first reply is a `book_appointment` call, the gate refusing the second `acquire` (reader returns the cap after one call), a WhatsApp turn: expect `turn_failed budget_exhausted` after a booked event, and no line on the second such turn in the roll. | |
| M2 | minor | `channels/turn.py` `_CAP_TOLD` (SQL, claim of a non-text message) vs `_cap_told_before` (Python, text turns) | Two definitions of "the line was already told": the SQL counts any `budget_exhausted` ending in the chat inside `day_seconds` whatever its `notify`; the Python one counts only endings with `notify` true and `turn` before this one. They agree on the cases tested, and differ when an earlier ending was silent (`notify: false`) and nothing told the chat, or when an ending was written but its send failed (the line never reached her, yet it counts as told). | Chat whose only `budget_exhausted` ending is `notify: false` (a held-back line) then a voice note at the platform cap: SQL says told, silence; a text message in the same state would send the line. | |
| M3 | minor | `onboarding/preferences.py` `failure_code` with `web/src/api/preferences.ts` | At a cap (business `budget_exhausted` or platform) the preferences press shows the screen's generic "the model did not answer" state; `ModelCode` knows only `model_failed`, so the web cannot tell the owner it is a limit and retrying at once is pointless. Brief says no web change, so intended; worth a line in BEFORE_PILOT. | 0.10 cap reached, press the button: the same words as a provider outage. | |
| M4 | minor | S2 above (the security row), for the builder pass | Making `cap` a required keyword is right, but eight call sites in the harnesses (`run_evals.py` 902 and 1515, `interview_evals.py` 1135/1147, `conversation_evals.py` 1765/1777, the interview and v2 tests) must then pass `cap=None` explicitly; do that in the same commit or `make eval --set interview` and `--set conversation` fail with a `TypeError` before any case runs. A harness that ever passes a real cap would make a case fail `budget_exhausted` and look like a model regression. | Make `cap` required and run `make test`: the harness tests go red; `make eval` is not run by `make verify`. | |

No row needs an eval run, a new case or a baseline change. Transcripts for the owner: none (no model output changed;
the one new customer-visible text is the existing "not available" line, now also sent after a refusal by the port).

Verdict: ready from the eval and AI-behaviour angle for the claims asked (no model input change, replays byte for
byte, no harness reaches a cap, `assume()` sound); one major, M1 (a mid-turn platform refusal after a booking tells
the customer "not available" while the booking stands): a fix is a code (for example a turn that already ran a
side-effecting tool ends with the generic apology line, not the cap line and not silence) plus one integration case,
or the owner accepting it with a BEFORE_PILOT entry. M2 to M4 are cheap.

---

### Fix pass — checked by the orchestrator against each finding

- M1 (orchestrator's ruling: only a turn's first call meets the platform cap; `LLMRequest.opens_turn`, set by the loop
  as `number == 1`): `bda0df1e`. R1/Q1/S2/M4 (cap required, wiring asserted): `9a2a53ca`. S1 (per-business ceiling
  inside the definer's sum, `LLM_PLATFORM_PER_BUSINESS_CEILING_USD`), S5, R2 (read deadline a setting), R3, R4:
  `97baf78f`. Q2 (fail closed on all 8 paths): `0d06ac3f`. Q5/Q6: `31585e33`. M2: `95e3a07f`. ADR-039: `16b2a62b`.
- Not fixed, to `BEFORE_PILOT.md`: R5, M3, S4 (T051 blocking before public sign-up), Q4's `simulation_results` seed.

---

## Verification — written by `verifier`

Commit `f4cdb772`, worktree only, shared database untouched (migration never applied there; all DB work on throwaway databases). `make verify` not run (CI).

| # | Result | Evidence |
|---|---|---|
| 1 | pass | `tests/integration/test_spend_caps.py` (all 8 doors behind the real gate, A at caps, B reaches the model): 35 passed within the 216-test run below |
| 2 | pass | per-path files: `test_preferences`, `test_extraction`, `test_website_job`, `test_simulation_runs`, `test_whatsapp_turn`, `test_receptionist_routes`, `test_llm_calls`, `test_interview`, `test_interview_v2` + `test_setup_spend_cap`: 346 passed, 3 skipped, 111 s |
| 3 | pass | same runs (path/business/window counting tests, e.g. `test_the_playground_cap_counts_only_its_own_path_business_and_window`) |
| 4 | pass | `apps/api/tests/llm/test_llm_platform_cap.py`, `test_spend_cap_wiring.py`, `apps/workers/tests/test_job_wiring.py`, `test_extract_binding.py`, `test_simulation_binding.py`, `test_settings.py`: 117 passed; two-ports tests in `test_spend_caps.py` |
| 5, 6, 7 | pass | `test_spend_caps.py` (refusal rows, one ERROR line, roll with no restart, WhatsApp line once per roll, two-port bound) + unit concurrency test: in the 216 passed |
| 8 | pass | unit fail-closed tests in `test_llm_platform_cap.py`, and `SpendCheckFailed` tests in `test_spend_caps.py`: passed |
| 9 | pass | `tests/tenant-isolation/test_platform_spend.py` + `test_schema_self_check.py`: passed (216 passed, 47 s, with the integration files above) |
| 10 | pass | settings tests (117 passed) and the start checks below |
| 11 | pass (CI for verify) | cassette/replay tests `test_interview_cassettes`, `test_interview_v2_cassettes`, `test_simulation_cassettes` pass unchanged; `make contract-check`: `in sync`; `git diff origin/main...HEAD -- apps/web`: empty. `make verify` itself: not run here, CI's |
| 12 | PARTIAL (playground only) | see below |

Start checks (`APP_ENV` set, no `LLM_PLATFORM_DAILY_CAP_USD`, port 8123 for the API, uvicorn factory `aibos_api.app:create_app`):
- API `APP_ENV=local`: still running after 12 s (stopped by me). `APP_ENV=production`: exit 1, `ValueError: LLM_PLATFORM_DAILY_CAP_USD is required: ... only an explicit APP_ENV=local has a default.`
- Worker `APP_ENV=local`: running, "worker stopped" on my stop. `APP_ENV=production`: exit 1, ERROR `LLM_PLATFORM_DAILY_CAP_USD is required ...`.

Criterion 12, live on Haiku (`claude-haiku-5-5`), real `build_claude_port` + real `DatabasePlatformSpend` gate, throwaway database, through the real playground route (`tasks/evidence/T323/live_check.py.txt`, copied to `tests/integration/test_zz_t323_live.py` to run, then removed):
- Business A with a 0.60 row (over its 0.50 playground cap): turn `['failed']`, code `budget_exhausted`, no provider call.
- Business B: `['partial', 'done']`; a real call row `receptionist_turn|ok|0.00077385|claude-haiku-5-5`.
- Platform cap set to today's sum + 0.0005: B's turn `['failed']` `budget_exhausted` (log: `PlatformCapReached`); A refused too. A new row `budget_exceeded|0`; max cost of a `budget_exceeded` row `0`.
- Cost: 0.00077 USD (one real call).
- NOT done live: setup turn, preferences, document, `dana-salon.example`, `make whatsapp-sim`. They need `make start` against the shared stack (and the shared database, which has no T323 migration, so the real gate cannot run there), and their parsers expect specific model outputs that the existing doors script. Their refusals and passes are covered only by the scripted tests above. Needed: the migration applied to the local DB (owner's go) and `make start`.

Unverified: 12 for five of six paths. No code fixed. The `.env` of the worktree got the key line copied (ignored by git).

---

## Outcome — written by the orchestrator

- Pull request: #158, merged 2026-12-16. Gate G1 is met: no AI budget lives in a process; every call checks the
  platform's rolling spend from `llm_calls` (one definer, each business at most a ceiling of it), failing closed; the
  playground, sources and preferences got per-business caps; WhatsApp tells the cap line once per chat per roll; every
  cap and window a bounded setting; production refuses to start without the platform cap. ADR-039, migration
  `20261216140000_platform_llm_spend.sql` (renumbered twice for billing's #156 and #157).
- Criteria 1–11 verified; 12 live on the playground only (0.0008 USD); the other paths' live check waits for the owner
  after the merge (the migration reaches the local database then). Review: 0 blockers; M1 ruled (only a turn's first
  call meets the platform cap) and fixed with the other majors. CI caught 3 worker tests that leaned on a local `.env`.
- Added to `BEFORE_PILOT.md`: T323 `ai` `security`; T051 blocking before public sign-up; `llm_calls` inserts under
  the Data API line; T080 marked done.
- Docs, rules or skills changed: ADR-039; overview, gotchas and five runbooks no longer say "per process".
