# T043 — The worker's own database login

| | |
|---|---|
| Phase | Before the pilot (BEFORE_PILOT batch of 2026-12-18) |
| Track | `full` |
| Tags | `security` `schema` |
| Depends on | nothing merged; holds the batch's only migration slot |
| Branch | `task/T043-worker-login` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The worker logs in to Postgres as its own role, so the API login (`aibos_api`) can no longer become the job role or the queue role: code serving a signed-in owner cannot read, write or forge another business's jobs or job-principal rows. Closes the residuals that ADR-017/018/020/032/033/043 accepted "until T043", before the first real salon.

### In scope (exactly these `tasks/BEFORE_PILOT.md` entries; read each in full)
- **T043** `security`: worker login; drop `aibos_api` → `aibos_queue` and → `aibos_job`; re-decide ADR-020 Decision 6. Every grant the job role holds today keeps working under the new login: T206/T207 sources, T315 WhatsApp + `aibos_enqueue_v2`, T303 integrations/credentials/claims, T306 simulation, T452/T455/T457/T458 billing and shadow, T323 spend, T301 configuration, T309 inbox, T318 WhatsApp connection, T321 blocks (grep `*job_policy*.sql` and every `to aibos_api` / `aibos_job` grant).
- **Phase 2 security pass (3)**: `proposals_insert_job` also requires `kind not in ('preferences','location')` (jobs suggest only the five kinds of `sources/verify.py` `KINDS`).
- **T318** `security`: the job role's read of every business's sealed WhatsApp token (`channel_credentials`): decide (D7).
- **T321** `security`: block/unblock through the Data API skipping audit and lock: decide (D8).

### Out of scope
Every other BEFORE_PILOT entry; a per-business role; a role of its own for the webhook (D2 W2, proposed as a pilot entry); hosted deployment; the re-seal command; any change to `authenticated`'s grants or policies; prompts, booking, Google calendar code.

### Decisions (recommendation first; the owner approves the brief)
- **D1 Role shape.** New `aibos_worker`: `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT`, owns nothing, member of exactly `aibos_queue` and `aibos_job` (SET true, INHERIT false, ADMIN false), not of `authenticated`; same chain as today, only the member changes. Revoke both from `aibos_api` (back to ADR-017's one membership). Their members become exactly `aibos_worker` + the migration role; the file refuses anything else and is re-runnable (pattern of `20261201144440_job_role.sql`), pinned in `CLUSTER_WIDE_PINS`/`PINNED_ROLES`. *Rejected:* direct table grants to the login (a second policy target on every table).
- **D2 The webhook** (`channels/door.py` runs `business_scope` on the API engine). **W1 (recommended):** `DatabaseDoor` gets its own engine on the worker login, built only where `WHATSAPP_WEBHOOK_ENABLED=1`; `connection_for` runs on that login too. Live (`make start-live`): only the listener on 8011 holds it; the main API has the webhook off and never opens it. Simulator (`make start`) and e2e: the main API holds it. Residual: the process serving the webhook reaches what the worker login reaches. **W1b:** the webhook served only by a listener process in every mode (sim, e2e): no user-serving process holds the worker login; costs a 4th process in `make start`, a sim port the tunnel never targets, `whatsapp_sim.py`/e2e changes. **W2:** a third login (`aibos_job` only, no queue): +1 role/password/stand-in for little reach gained (job role can enqueue anyway); pilot entry. **W3 enqueue-only webhook:** customer text in an 8 KB identifiers-only payload of an RLS-less table, and the store-once, lock and block-hold logic moves (ADR-032 D6, ADR-043 D6): rejected. **W4 keep `aibos_job` on `aibos_api`:** closes nothing that matters: rejected.
- **D3 Settings.** `WORKER_DATABASE_URL` (worker login, per-machine password); the worker process uses it for every engine it builds (scope, queue pool and LISTEN, billing lookups, platform cap) and never `DATABASE_URL`; refuses to start without it (fixed message, no URL). *Rejected:* `start.sh` overriding `DATABASE_URL` for the worker (one name, two meanings; a hand-run worker silently uses the API login).
- **D4 Guards.** The API refuses a `DATABASE_URL` login that may SET ROLE the job or queue role; the worker (and the webhook door engine) refuse a login that may SET ROLE `authenticated` (so `aibos_api` is refused), plus today's bypass and `session_user = current_user` checks (`core/db.py`, `_QueueConnectionGuard`). Name-independent where possible, so tests' stand-ins pass.
- **D5 Function grants.** To `aibos_worker`: USAGE on `private`; EXECUTE on `billing_due_businesses`, `billing_collect_due`, `channel_connection_for_webhook` (all three revoked from `aibos_api`) and `platform_llm_spend` (kept for `aibos_api`: both processes call it). `aibos_enqueue_v1` stays `aibos_api`'s (definer, needs no membership: ADR-018 D4, `core/jobs/user.py`). Nothing on any tenant table.
- **D6 ADR-020 Decision 6.** Out-of-process isolation removes the API login from the set that can switch; it does not close tamper-and-restore, which needs no role switch (a handler resets the business setting and marker). Residual becomes: code on the worker login (handlers, the webhook door) can name another business mid-transaction; the end check still catches a state left changed. Recommend accepting it as the worker's trust boundary (payloads ids only, no SQL from text); `test_tamper_and_restore_commits_the_recorded_residual` stays, runs on the worker login, docstring says so. *Not closable in-process* (ADR-020 alternatives: per-business role rejected).
- **D7 `channel_credentials` (T318).** Keep the one-shape SELECT policy; record in ADR-044 + ADR-033 note: after T043 only worker-login processes reach it, one named business per transaction, ciphertext only; the live listener has no `CONNECTION_CREDENTIALS_KEY` (`start-live` blanks it). Same as `integration_credentials`. *Rejected:* a definer returning the token (same reach, more code).
- **D8 T321.** T043 changes no `authenticated` grant, and the Data API is off (`supabase/config.jsonc` `api.enabled: false`, `stack.sh` checks it). Record the reason in ADR-043's note; propose re-triggering the entry to "if the Data API is ever turned on". Its "job role's reach" part (ADR-043 Consequences) closes here.
- **D9 Throwaway roles before the window (ADR-020 D8).** The new role file is absent on the shared cluster until the window, so mode B makes stand-ins for every role whose membership it touches, tagged per run (`t043a_` API login, `t043w_` worker login, `t043j_` job, `t043q_` queue), renames them in the files it applies, never grants a real role to a stand-in or a stand-in to a real role, drops only its own tag; refused under `CI` or `REQUIRE_WORKER_LOGIN`. A gate in `tests/support/migration_window.py` (`t043_state`) skips `real` cases before the window and fails a partly applied database. *Rejected:* a probe stack (nothing in the repo proves it again).

### Steps (each ends with its checks green; step 1 is reviewed early by `security-reviewer` and `qa-reviewer`)
1. Migrations (role file; grants file; `*_proposals_job_policy.sql` for the `kind` limit), throwaway mode B + gate + pins, self-check (`MEMBERSHIPS_ALLOWED`, `API_REACHABLE`, `SETTING_ROLES`, `DEFINERS`, T4 for the worker login, `JOB_NARROWED`), exact-membership and role-file tests, ADR-044 draft.
2. Logins at the edges: `Settings`, D4 guards, `stack.sh` (password made once per machine in its own file, ADR-033 D6's pattern; `WORKER_DATABASE_URL` into `.env`, masked; role absent = one note, exit 0), `doctor.sh`, `.env.example`.
3. The worker on its own login (D3); scripts `billing_close/collect/adjust/card.py`, `demo_salon.py`; e2e `playwright.config.ts`, `throwaway_run.py`, `e2e_worker.py`.
4. The webhook door per D2; `start.sh`.
5. Every test that opens a job scope uses the worker login (32 files open one: grep `business_scope(`, `JOB_LOGIN`, `login_connection`, `DatabaseDoor(`); a test that seeds as a user and acts as a job uses two engines.
6. `scripts/run_evals.py` engine lines (open question 1).
7. Docs: dated notes, testing.md, gotchas.md, runbooks, `.claude/rules/database.md`, `db-migration` skill; Outcome draft lines.

### Acceptance criteria
1. Catalog (CI fresh stack; `real` after the window): `aibos_worker` has D1's attributes and memberships exactly; `aibos_api` is a member of `authenticated` only; `aibos_job`'s and `aibos_queue`'s members are `aibos_worker` and the migration role only (`test_job_role.py`, `test_queue_role_guard.py`, `test_auth_context.py`, self-check S9).
2. On an `aibos_api` connection, `set role aibos_job`, `set role aibos_queue` and `set_config('role','aibos_job',true)` each fail 42501 (new test); the job matrix's "login without the switch" stays 42501 everywhere.
3. The role file applied twice changes nothing; applied where `aibos_job` has an extra member, or `aibos_worker` an extra membership, it raises (tests plant both, on throwaway names).
4. Self-check: `aibos_worker` holds nothing on any tenant table and exactly D5's EXECUTEs and USAGE; `aibos_api` lost the three lookups and keeps `aibos_enqueue_v1` and `platform_llm_spend`; each with one plant giving one finding.
5. The job matrix (`test_job_isolation.py`) passes for every `REGISTRY` table with the principal logged in as the worker login; A sees only A, B's rows 0 or 42501.
6. Every job path works under the new login: website and document jobs, WhatsApp webhook + turn + send (token opened), booking via the job with `booking_claims`, simulation runs, billing close/collect/shadow, block hold (`make integration`, all six groups; `make tenant-isolation`).
7. A user route that enqueues (upload a document, read a website, start a simulation) still queues its job with `aibos_api` holding no queue membership (named integration test).
8. Worker refuses, exit 1 with a fixed line and no URL: no `WORKER_DATABASE_URL`; a login that may SET ROLE `authenticated` (the API's URL); the existing bypass and role-option cases (`test_worker_process.py`).
9. The API refuses at startup a `DATABASE_URL` login that may SET ROLE the job or queue role (the worker's URL), `UnsafeDatabaseRole`.
10. Webhook (W1): with the webhook off, `create_app` builds no engine on `WORKER_DATABASE_URL`; with it on, one, used only by the door; a signed message stores and queues once (`test_whatsapp_webhook.py`, `test_webhook_isolation.py`); the listener refuses to start without `WORKER_DATABASE_URL`.
11. `proposals_insert_job` refuses `location` and `preferences` (42501) and still accepts the five source kinds (job matrix granted-branch case; `JOB_NARROWED` literal).
12. Tamper-and-restore test passes on the worker login with D6's docstring; the same body on an `aibos_api` connection fails at the switch.
13. `make up` with the role present writes `WORKER_DATABASE_URL` (masked in output; password file 600, made once, never rewritten); without the role, one note and exit 0, `.env` otherwise unchanged; `make status`/`make doctor` show it (`test_stack_script.py`).
14. Mode B (shared stack, before the window): the fixture builds and drops its four stand-ins, the cluster snapshot is equal before and after, the rendered SQL grants no real role to a stand-in or back; under `CI`/`REQUIRE_WORKER_LOGIN` it refuses before `create database` (`test_throwaway_db.py`).
15. After the window, `make start`: `make whatsapp-sim` "שלום" is answered; `pg_stat_activity` shows the worker's connections as `aibos_worker` and none of the API's (`usename = 'aibos_api'`) running as the queue role. `make e2e` green; `make billing-close`, `make demo-salon` and `make eval EVAL_ARGS="--set whatsapp --case wa-voice-note-no-model-call"` (no key) work.
16. `make verify` green in CI; after the window the zero-skip suite with `REQUIRE_WORKER_LOGIN=1` passes on the shared stack.
17. Every "until T043" sentence in ADR-017/018/020/032/033/039/040/041/043 has a dated note answering it (`grep -n "T043" docs/decisions`), and ADR-044 records D1–D9.

### Files likely touched
`supabase/migrations/<ts>_worker_login.sql`, `<ts>_worker_login_grants.sql`, `<ts>_proposals_job_policy.sql`; `tests/support/throwaway_db.py`, `migration_window.py`; `apps/api/src/aibos_api/{app.py,core/db.py,core/settings.py,core/jobs/business.py,core/jobs/procrastinate_adapter.py,core/webhook_only.py}`, `modules/channels/{door.py,connections.py,token.py}`, `modules/llm/platform_cap.py`, `modules/billing/{statements.py,charges.py,subscriptions.py}` (docstrings); `apps/workers/src/aibos_workers/worker.py`; `scripts/{stack.sh,start.sh,doctor.sh,billing_close.py,billing_collect.py,billing_adjust.py,billing_card.py,demo_salon.py}`, `.env.example`, `Makefile` if needed; `tests/integration/*` and `tests/tenant-isolation/*` that open job scopes (step 5), `apps/api/tests/{test_jobs.py,test_user_routes.py}`, `apps/workers/tests/*`, `tests/e2e/playwright.config.ts`, `tests/e2e/support/{throwaway_run.py,e2e_worker.py}`; `docs/decisions/ADR-044-worker-login.md` (new; check the number is free), notes in ADR-017/018/020/032/033/039/040/041/043, `docs/decisions/README.md`; `docs/process/{testing.md,gotchas.md}`, `docs/runbooks/{job-queue.md,local-stack.md,whatsapp-phone.md}`, `.claude/rules/database.md`, `.claude/skills/db-migration/SKILL.md`.
**Off limits (parallel batch):** T330 `modules/receptionist`, `scripts/*_evals.py`, `scripts/run_evals.py` (open question 1), `packages/eval-datasets`; T331 `modules/tools/booking.py`, Google code in `modules/integrations`; PR #177/#178: `CLAUDE.md`, `docs/architecture/overview.md`, `.claude/rules/api.md` (propose their lines in the Outcome draft). Session rule: no edits to `tasks/BOARD.md`/`HANDOFF.md`, no merge, no bringing `main` in.

### Tests
Layers per `docs/process/testing.md`: integration (roles, guards, worker process, webhook, scripts), tenant-isolation (self-check, job matrix, webhook isolation), unit (`apps/api/tests`, `apps/workers/tests`), e2e (WhatsApp specs post webhooks). Cases: criteria 1–14 each name theirs. Before the window, `make verify` on the shared stack ends with declared skips (T052 precedent); the green proof is CI (mode A) and mode-B runs.

### Review panel
- `reviewer`: always; a wide diff over the worker, scripts and tests.
- `security-reviewer`: tagged `security`; database roles, grants, the webhook's principal, sealed-token reach, the guards.
- `qa-reviewer`: tagged `schema`/`security`; the mode-B harness, the window gate and the exact-membership tests must fail when the design breaks.

### Risks, invariants and what to read first
Invariants 1–3 (§6) and "no user request uses the service-role key": a wrong revoke or a stand-in left on the cluster breaks every session. Roles are cluster-wide: never `migration up` before the window; after it older checkouts fail exact-membership tests and their worker cannot become the queue role (bring `main` in; update the gotchas line). A forgotten engine still on `DATABASE_URL` fails as 42501 (fail closed), so the tests find it. Read: ADR-017, 018, 020 (D6, D8, notes), 032, 033, 040, 041, 043; `docs/process/testing.md` (job principal, throwaway database, modes A and B); `docs/process/gotchas.md`; `.claude/rules/database.md`; `db-migration` skill; `tasks/T047-job-tenant-security.md`.

### Questions for the owner
1. (Orchestrator) `scripts/run_evals.py` (T330 and #177) must build its job scope on the worker engine (about 4 lines; `test_evals.py`, `test_whatsapp_evals.py`, `test_whatsapp_cassettes.py` run it on the stack, so CI needs it). Edit here and resolve at merge, or sequence after T330/#177. Recommend: edit here.
2. (Owner) The webhook: W1 (recommended) or W1b (D2).
3. (Owner) Accept D6's narrowed tamper-and-restore residual as permanent for worker-login code.
4. (Owner) D7: record the `channel_credentials` residual rather than narrow it.
5. (Orchestrator) Window timing: T330/T331 hold stack runs and bring `main` in after; T331's tests that open job scopes need the worker login too.
Work can start on step 1 at once; steps 4 and 6 wait for answers 2 and 1.

### Owner approval
Needed: yes (`schema`, `security`; D2, D6, D7 are the owner's) · Given on: 2026-12-18, by the orchestrator within the owner's approved scope: D1, D3, D4, D5, D8, D9, steps, criteria and panel approved; Q1 edit `scripts/run_evals.py` here, engine lines only (resolved at merge against #177/T330); Q5 window as written, whichever of T043/T331 merges second converts the other's job-scope tests. Owner, typed in the orchestrator session 2026-12-18: D2 **W1** (record the `make start`/e2e residual in ADR-044); D6 **accept** the narrowed residual as the worker login's trust boundary, pinned test on the worker login; D7 **narrow** (against the recommendation): a definer function returns the scope's business's sealed token only, the job role's table SELECT revoked, pinned in `DEFINERS`, tested to refuse another business and return ciphertext only; `integration_credentials` unchanged, named in ADR-044 as a candidate.

---

## Build log — written by `builder`

**Step 1 of 7 (migrations, throwaway mode B, window gate, self-check, ADR-044 draft).** Branch `task/T043-worker-login`, nothing pushed, nothing applied to the shared database.
- Built: the role file `20261218100000_worker_login.sql` (D1, pinned by name and hash), the grants file (D5, plus the D7 function `private.job_channel_token` and the dropped `channel_credentials_select_job`), the `proposals_insert_job` kind limit; mode B in `throwaway_db.py` with four tagged stand-ins; `t043_state` in `migration_window.py`; the self-check (memberships, API-reachable set, definers, T4 for the worker, `JOB_NARROWED`) with one plant per new finding; `tests/integration/test_worker_login.py`; `docs/decisions/ADR-044-worker-login.md` (D2, D6, D7 marked decided, owner, 2026-12-18).
- D7 as the owner narrowed it: a definer function bound to `private.job_business_id()`, EXECUTE for the job role only; the job role's direct SELECT is gone. Tests: other business, no scope and a stale marker give no row; ciphertext only; direct SELECT, INSERT, UPDATE and DELETE give 42501. `integration_credentials` unchanged, named in ADR-044 as the next candidate.
- Deviation 1: the Python caller `modules/channels/token.py` is NOT switched to the function here. The shared stack lacks the function until the window, so switching would turn the token tests red; it is step 3's (one line: `select key_id, nonce, ciphertext from private.job_channel_token(:b, :c, :p)`).
- Deviation 2: in mode B the one real role touched is `grant authenticated to t043a_...` (the app role file does it; precedent `t047l_`). A stand-in API login must be able to become `authenticated`. Nothing real is granted the other way. Brief's D9 wording says "never grant a real role to a stand-in": this is the one exception, flagged for the reviewer.
- Deviation 3: `JobPrincipal.login` is now the worker login (`api_login` is the API's), so the existing job-scope tests run on the worker login without edits. In mode A the real worker has no password until step 2: tests that connect as it skip with a message naming step 2 (`WorkerLoginUnavailable`).
- Deviation 4: in mode A the fixture leaves out the two older role files (`SUPERSEDED_ROLE_FILES`): they grant `aibos_api` both roles again and their member checks refuse the worker.
- Also changed (membership expectations): `test_job_role.py`, `test_auth_context.py`, `test_queue_schema.py`, `tenant-isolation/conftest.py`, `test_job_isolation.py` (token reads through the function; kind cases), `test_schema_self_check.py`.
- Commands (all targeted): `pytest tests/integration/test_worker_login.py` 21 passed, 2 skipped (the two `real_*` cases, before the window); `pytest tests/tenant-isolation/test_schema_self_check.py` 189 passed; `pytest tests/integration/test_job_role.py` 46 passed, 5 skipped; `pytest tests/tenant-isolation/test_job_isolation.py` 317 passed, 315 skipped (real-target cases, declared skips before the window); `test_queue_role_guard.py`, `test_auth_context.py`, `test_throwaway_db.py`, `test_queue_schema.py` pass. `make lint`, `make typecheck`, `make imports` pass; `make tenant-isolation` 1689 passed, 315 skipped (declared, before the window). `make integration` was started and stopped: every test that opens a job scope on the API login now fails at `set_config('role', ...)` (42501), the design working; converting them is step 5 (32 files). Tests that call the API login directly follow `API_LOGIN_OF` in `settings_for`.
- Proven only in mode A or CI: the `real` cases (shared database after the window), a connection as the real `aibos_worker` (needs step 2), the fixture's refusal under real `CI`.
- Open: (1) CI is red between step 1 and steps 2 and 5 for what needs the real worker password; (2) `kind not in ('preferences','location')` was chosen over a positive list so a new kind is allowed by default: reviewer to judge.

**Step 2 of 7 (logins at the edges).** Same branch, nothing pushed, nothing applied to the shared database, no role made there.
- Built: `Settings.worker_database_url` (optional, checked like `DATABASE_URL`, fixed texts) and `worker_engine_url` (raises `WorkerDatabaseUrlMissing`); D4 in `core/db.py`, decided from the catalog (`pg_has_role(.., 'SET')`), not names: the API at startup (`check_role_at_startup`) refuses a login that may become any role but `authenticated`; `create_engine(login="worker")` and `_QueueConnectionGuard` (so `preflight`) refuse a login that may become `authenticated`; today's bypass and `session_user = current_user` checks kept. `stack.sh`: password in its own file `worker-<project>.env` (mode 600, once, only when the role exists), `\password` over stdin, `WORKER_DATABASE_URL` into `.env` through a shared `put_env_value` (masked, not printed), role absent = one note and nothing else; `worker` line in `make status`; `doctor.sh` note; `.env.example`. No `ci.yml` change: CI's `make up` runs `stack.sh` on a fresh stack, so mode A finds the value in `.env`.
- QA step-1 majors, taken in: `worker_password_from_environment` reads the environment, then the root `.env`; a missing value in mode A is an `AssertionError` ("run make up"), never a skip, so `worker_settings`/`worker_connection` fail (the `WorkerLoginUnavailable` skip is gone; the only skip left is the declared `T043_ABSENT` one). `worker_settings` also sets `worker_database_url`.
- Deviation 1: the API guard runs at startup, not on every connection: step 1's tests (and step 5) put the worker URL in `database_url` for engines that are not an API process.
- Deviation 2: `create_queue_roles` (`test_job_queue.py`) now makes the throwaway login worker-shaped (no `authenticated`); `test_queue_role_guard.py` is green on it. Two tests that need a user session on that login got their own grant (`login_may_be_a_user`) or a corrected expectation (`test_queue_schema.py`).
- CONSEQUENCE, open question 1: before the merge window the real `aibos_api` still holds the job and queue roles, so every test that starts the app on the real `DATABASE_URL` (`TestClient(app)`, e.g. in `test_identity.py`, `test_database.py`) FAILS at startup on the shared stack, by the guard working. In CI (fresh stack) it passes. Decide: accept, or gate those with the T043 window skip.
- Commands: `pytest apps/api/tests apps/workers/tests` 5396 passed, 1 skipped; `pytest tests/integration/test_{worker_login,login_guards,stack_script,queue_role_guard,queue_schema,job_queue,worker_process,throwaway_db,auth_context,job_role}.py` all pass (2 declared `real_*` skips; one mutation check turned the 4 guard tests red); `make lint`, `make typecheck`, `make imports` pass; `make test` pass (web 4961). Not run: `make integration` whole, `make tenant-isolation`, `make verify`.
- Waits for CI or the window: the real `aibos_worker` login with a password from `make up` (`stack.sh` `up` path proven only with a fake `docker`), the API guard on the real `aibos_api`, criterion 13's `make up` end to end.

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
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
