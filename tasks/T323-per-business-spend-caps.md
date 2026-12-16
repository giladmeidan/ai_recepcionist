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
- **ADR-038** (`new-adr`): spend caps, the definer on the API login, what the platform cap can and cannot bound. Docs that say "per process": `docs/process/gotchas.md`, `docs/architecture/overview.md` (llm row), `docs/runbooks/{upload-documents,read-website,setup-agent,demo-phase-2}.md`, `.env.example`'s `LLM_RUN_BUDGET_USD` comment; the plan's O6 and "no migration".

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
- `docs/decisions/ADR-038-*.md` (new), `docs/architecture/overview.md`, `docs/process/gotchas.md`, `docs/runbooks/{upload-documents,read-website,setup-agent,demo-phase-2}.md`, `docs/plan/whatsapp-protection-plan.md`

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

**Steps 1-2 of 5 (a later builder fills steps 3-5 below the line).**
- Step 1 (`959ec89f`): migration `20261216120000_platform_llm_spend.sql`: `private.platform_llm_spend(int4)` (definer, `search_path=''`, `aibos_api` only, window 3600..604800 else 22023) and `llm_calls_created_at_idx`. Self-check: new `spend` fact, `PLATFORM_SPEND_SIG`, `wanted_definers()`, 3 mutation cases; `test_platform_spend.py` (10: sum over businesses and window, one number no id, bounds, pg_temp plant, ACL, index).
- Step 2: `llm/platform_cap.py` (`PlatformSpendGate`, `DatabasePlatformSpend`, `build_platform_gate`); `CallRunner(budget=|platform=)`, exactly one; `Budget` is script-only (gets `acquire`/`release`). Reservation released in `_deliver`, after the row write (or its failure). Refusal = `PlatformCapReached(BudgetExceeded)` + ERROR line (reason, business_id, purpose); unreadable sum = `SpendCheckFailed` (new outcome `spend_check_failed`, not a `BudgetExceeded`: paths end it as any model failure). Settings `LLM_PLATFORM_DAILY_CAP_USD` (0..1000, none = default only under explicit local, 5.00) and `LLM_SPEND_WINDOW_SECONDS` (3600..604800), `.env.example`. API (`create_app()` -> `process_llm(settings)`) and worker (`run_process` -> `extract.configure_llm`, `StartupRefused`) refuse to start without the cap.
- Decisions: a read that overlaps a call's end adds back what was released during the read (errs to refuse; mutation-checked). A cancel during the read spends and records nothing. `CallRunner.budget` raises `LookupError` on a platform port. The read has a 3 s deadline constant (as the webhook's lookup). `platform_cap.py` is in `SESSION_OWNERS` (test_user_routes). Worker `load_settings` is forbidden in handlers, so `worker.py` passes settings in.
- Brief vs code: the worktree had no `.venv`/`.env` (ran `uv sync`, `pnpm install`, `make up`; stack already up). An unmerged migration is not applied to the shared DB (db-migration skill, step 6): proved on the throwaway DB only.
- Ran: `pytest tests/tenant-isolation` 1494 passed; `pytest apps` 4257 passed (+3 fixed); `make typecheck`, `ruff check/format`, `make imports` (24 kept) clean; `make llm-replay` 35 passed.
- Open: none for the owner so far.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
