---
id: T383
title: The server can run as two copies with the same limits
group: upgrades
track: full
tags: schema, security
depends: T378, T379
touches: `apps/api/src/aibos_api/core` (`rate_limit.py`, `turns.py`, `db.py`), `modules/identity/limits.py`, `modules/llm/platform_cap.py`, `modules/channels/door.py`, `modules/onboarding`, `app.py`, settings, a migration, `tests/load`
status: done
lane: project thread
branch: task/T383-second-server-copy
pr: 249
done: 2027-01-01
waits: the Mac (guarded read, migration before the code, merge)
spend: 2027-01-01 0.00
---
# T383: The server can run as two copies with the same limits

## Brief (`planner`, 2027-01-01, read at 11a200c6: main with T353, plus T378; the scope is the plan the owner approved that day)

### Goal
When one copy of the server is not enough, or stops, a second one takes requests too, and no limit becomes looser because of it. A restart forgets no limit either. No hosting vendor is assumed: copies are plain processes behind any load balancer. From the production review (owner, 2027-01-01).

### In scope
1. One small table and its functions, which keep only a user's or a salon's id, the kind and the time. Nobody can read or change it except through the functions, and a user can only use up their own allowance. Old rows go as new ones come.
2. The limits marked "moves" use it, with the numbers, messages and settings of today. A refused request still counts for nothing. If the count cannot be read, the change is refused (503), never let through.
3. A place held by a copy that died frees itself after the longest time an answer may take.
4. The API's database connections become settings, sized from what it does. The runbook gets one table with the sum for any number of copies and workers.
5. A load test with two copies behind a small local balancer. ADR-050 (the next free number; T381 needs one too and takes 051).

### Out of scope
- New limits, also on the routes that have none today, and spend per account (`BEFORE_PILOT.md`, T051 (2) and (3)). A connection pooler in front of the database.
- Containers, the balancer, rolling updates and web copies of different versions (T382). Web copies of one build keep nothing in memory that a user needs, as far as read; the load test tries it.

### Every count kept in one process, and its place (rule: protects one copy, stays; protects a user's or a salon's allowance, moves)
| What, and where | Decision |
|---|---|
| `core/rate_limit.py`, four per user: `brain_write` 120 in 60 s, `diary_write` the same numbers counted apart, `publish` 20 in 600 s (publish and rollback together), `draft_start` 30 in 600 s. Used by `identity/limits.py` and `receptionist/router.py` | **Moves** |
| `core/turns.py`, 5 practice and setup answers together per salon (`MAX_RUNNING_PER_BUSINESS`) | **Moves**, kind `turn` |
| `onboarding/preferences.py` `SuggestGate`, 1 per salon | **Moves**, kind `preferences_suggest`; the class and `GATE` go |
| `core/turns.py`, 20 answers per copy; `channels/inbox_gate.py`, 3 lists per user, 40 waiting (one line of its docstring changes) | Stays |
| `llm/platform_cap.py`, calls in flight | Stays (question 1): a dated note in ADR-039 and a test |
| `diary/draft.py` `_PRESSES`, one reading of notes per salon; T373's `diary/gift_read.py` has the same kind | Stays: a daily cap in the database bounds each |
| The demo calendar; each copy's Google access tokens, sign-in keys and pools | Stays: local only, or a cache and no limit |
| T378's daily cap of documents (lock `sources.daily_cap`; its `sources/gate.py` is gone; T353 added no count in memory); businesses per account (lock), WhatsApp's limits per contact and its repeated deliveries (unique id), daily spend per salon (`llm_calls`), one answer per chat and publishing (locks) | Shared already, checked in the code |

### Design, for the builder
1. **Migration `20270101170000_shared_limits.sql`** (T373 holds 20270101160000): `private.limit_uses (id uuid primary key default gen_random_uuid(), kind text, subject_id uuid, expires_at timestamptz)`, all not null. `kind` is one of the six above (a check). Indexes `(kind, subject_id, expires_at)` and `(expires_at)`. RLS on and forced, no policy, no grant to anyone. No foreign key and no `business_id`: `subject_id` is a user or a salon, and a row lives minutes (a day at most, by the settings).
2. **Three functions in `private`**: `SECURITY DEFINER`, `volatile`, plpgsql, `search_path = ''`, owner `postgres`, every name qualified. Revoke from `public`; EXECUTE to `authenticated` alone: not `aibos_api` itself, `aibos_worker`, `aibos_job` or `anon`.
   - `take_allowance(p_kind text, p_limit int4, p_window_seconds float8) returns int4`: 0 means allowed and counted; a number above 0 means refused, in whole seconds. Never null, so a missing answer cannot read as a yes. The user comes from the claims, exactly as `private.is_business_member` reads them, never from the caller; no user is 42501.
   - `take_place(p_kind text, p_business_id uuid, p_limit int4, p_lease_seconds float8) returns uuid`: the place, or null when all are taken. It calls `private.is_business_member`; a stranger is 42501 and takes nothing.
   - `leave_place(p_place uuid) returns void`: deletes that row only when its kind is a place, so nobody can give themselves an allowance back.
   - A null, a wrong kind, or a number outside its bounds is 22023: limit 1 to 100000, window 1 to 86400, lease 1 to 600.
3. **The count, in this order:** `pg_advisory_xact_lock(hashtextextended('limits:' || kind || ':' || subject, 0))`; then `clock_timestamp()` (`now()` would be the time before the wait); count rows with `expires_at >` it; below the limit, insert with `expires_at` = it + window or lease.
   At the limit, insert nothing and answer `greatest(1, ceil(seconds until the row at offset (used - limit), oldest first, expires))`. That is today's sliding window and today's `Retry-After`, also right after a limit was lowered.
   A successful take then deletes at most 50 expired rows of anyone, `for update skip locked`. No new job, and no deadlock: a transaction holds one lock and waits for nothing after it. The planner tried it on a scratch database: 20 clients, 3 users, 71,575 calls gave exactly 120 each, no deadlock, 0.2 ms a call alone.
4. **Each take is a short transaction of its own** through the user's scope (`UserScopeDep`), finished before the route's session or the claim opens. Time is the database's: copies' clocks may differ. No function takes a time; a test that needs time to pass ages the rows as `postgres`.
5. **Port and fake.** `core/rate_limit.py` holds `LimitStore` and `DatabaseLimits`; `core/rate_limit_fake.py` gets `MemoryLimits(clock)`, on today's `SlidingWindow`. `create_app(..., limits: LimitStore | None = None)`: none means `DatabaseLimits()`, never the fake. `RequestLimits` keeps the numbers from the settings.
   - `async take(scope, user_id, kind, *, limit, window_seconds) -> int`; `async take_place(scope, kind, business_id, *, limit, lease_seconds) -> UUID | None`; `async leave_place(scope, place) -> None`. `core` imports no module: `scope` is a plain callable that opens a session.
   - **Fails closed:** any exception while counting, and an answer that is not a number of 0 or more, is 503 `database_unavailable`, logged by class name. A missing function too, so the migration is applied before the code runs. `leave_place` never raises: it logs, and the lease does the rest.
6. **The practice chat's start** counts in a dependency that takes the body (as `read_suggestion` does) and stands before `UserSessionDep` (inside the handler it would hold two connections). Still: a wrong body (422) counts nothing, only `draft: true` counts, and a start that then fails has counted.
7. **An answer, both send routes:** the member or role is checked first (404, 403), then the copy's own place out of 20 (no await), then the salon's (429 `receptionist_busy`, `Retry-After: 5`, nothing stored), then the claim, then the task.
   All of it, the task's start included, runs in a dependency before `UserSessionDep`; today these two routes hold two connections at once. The salon's place is given back inside the task, in a `finally`, so before `turn_runner.running` goes down; and at once when the claim fails or the key was seen before.
8. **The lease is 120 s for both kinds**, one constant in `core/rate_limit.py`: a model may work 90 s (60 s for preferences), and the short reads and writes around it are held too. It equals `STALE_TURN_SECONDS`, after which both chats already call an answer dead. A test ties them together. No renewing.
9. **Connections.** New settings, all with no overflow: `API_DATABASE_CONNECTIONS` 12 (2 to 100), `API_SPEND_GATE_CONNECTIONS` 2 (1 to 20), `API_WEBHOOK_CONNECTIONS` 4 (1 to 50), used in `app.py` and, through `process_llm`, in `build_platform_gate`. Scripts keep `create_engine`'s default. The workers' pools do not change (ADR-047).

| At most, each | One API copy | `customers` | `background` | Sign-in and storage | Two copies and both workers |
|---|---|---|---|---|---|
| Connections | 12 + 2 + 4 = 18 (was 45) | 28 | 19 | 4 (seen today: 3 + 1; the runbook says 2) | 36 + 47 + 4 = **87 of 97**, 10 free |

   For A copies, C customers and B background processes, 18A + 28C + 19B + 4 must stay at 87 or less; a third copy needs a higher `max_connections` or smaller numbers.
   Measure before cutting: run `full` (below) with 15, 15, 15, then with 12, 2, 4. If a request waits out its 3 s, move numbers inside the 18. If 18 is not enough, stop and report: never eat into the 10 free.

Rejected, simpler or heavier: one row per user with a list of times (one update, but 120 times rewritten on each save, and places need rows); a fixed window per minute (one number, but not today's limits); Redis (not before Phase 4).

### Steps (each leaves the checks green)
1. **The migration**, its self-check and isolation entries, its refusals tested; `security-reviewer` reads this step when it is ready.
2. **The four limits per user**: port, fake, `identity/limits.py`, the practice start, the tests' fixtures. 3. **The places per salon**: `core/turns.py`, both routers, `preferences.py`.
4. **The connections**: the load script's `full` first, then the settings, the runbook's table. 5. **Two copies under load**, the cap's test, ADR-050, the docs.

### Acceptance criteria (the owner's nine, same numbers; all on the local stack, scripted model, no paid call)
1. With two copies and requests spread over both, a user gets exactly the allowed number of changes, publishes and practice starts, and then 429 with a true waiting time.
2. Restarting a copy, or both, gives nobody a new allowance.
3. Six answers of one salon started at the same moment on two copies: five run and one is refused as busy. A copy killed in the middle of an answer frees its place within the time limit of an answer (the 120 s of design 8).
4. One user's requests never use up another's allowance, and no role can read, add or remove counts directly (isolation tests).
5. A change to the Brain takes at most 10 ms longer (median) than today.
6. Two copies and both workers at full work stay under the database's limit, with the peak measured and at least 10 connections free, and no request fails for want of one.
7. Killing one of two copies: new requests are answered by the other, and a stored chat can be read there at once.
8. The platform's AI cap with two copies is passed by no more than ADR-039 says.
9. With one copy, everything behaves as before; the existing limit tests pass unchanged except for where the count is kept.

### Files likely touched
- `supabase/migrations/20270101170000_shared_limits.sql`; `apps/api/src/aibos_api/app.py`; `core/{rate_limit,rate_limit_fake,turns,settings}.py`; `modules/identity/limits.py`; `modules/receptionist/{router,deps}.py`; `modules/onboarding/{router,preferences}.py`; docstrings only in `core/db.py`, `modules/llm/platform_cap.py`, `modules/channels/inbox_gate.py`.
- `apps/api/tests/{test_request_limits,test_settings,test_db,test_receptionist_wiring}.py`; `tests/integration/{test_request_limits,test_receptionist_routes,test_interview,test_preferences}.py`, new `test_two_copies.py`; `tests/support/migration_window.py`; `tests/tenant-isolation/`; new `tests/load/{two_copies,api_process,balancer}.py`.
- `.env.example`, contracts only if they change, `docs/decisions/` (ADR-050; dated notes in 039 and 047), `docs/runbooks/job-queue.md`, `docs/security/README.md` (lines 19 to 23), `overview.md`. Evidence in `tasks/evidence/T383/`.
- **Also changed by T373** (`origin/task/T373-regular-customer-gift`): `apps/api/tests/test_request_limits.py` (its one line, 16 to 19 diary writes) and `test_settings.py`. Its three diary routes use `diary_write_limit`: keep that name and call. **T381**: no code file but settings. Shared on purpose: settings, `.env.example`, contracts, docs, isolation tests.

### Tests
- **Unit:** the existing limit tests, on `MemoryLimits`; the counting that fails or answers null is 503 and the handler never runs; the real app gets `DatabaseLimits`; the new settings' bounds; the lease against both 120 s values.
- **Integration, in CI** (`test_two_copies.py`: two `create_app` on one throwaway database): criteria 1, 2 and 3 with requests at the same moment, places freed by ageing; a lowered limit; old rows go; 503 and nothing written while the lock is held elsewhere (the 3 s statement limit); a place given back after an answer, a failure, a cancel, a repeated key. With a pool of 1, both sends, the suggestion and the practice start succeed (no request holds two). Criterion 8: two `PlatformSpendGate`s on one database.
- **Isolation:** user B and a stranger against all three functions; every role against the table; an allowance's id given to `leave_place`; a planted `pg_temp` type. Self-check: `private` may hold exactly this one table (pinned: owner, RLS forced, no policy, no grant), and the three functions join the allowed list for `authenticated`. Gate all of it with a `t383_applied` beside T379's.
- **Load, by hand** (`uv run --all-packages python -m tests.load.two_copies limits|places|writes|full|web`, each with `--small`; together under 10 minutes; exits 1 when a criterion is missed). It starts real `uvicorn` processes on a throwaway database as `worker_lanes.py` does, and reuses its `Load` and `Peak`.
  `api_process.py` gives the real app a scripted model **with** the real spend gate (an app that is handed a model opens none by itself). `balancer.py` is a TCP forwarder on `asyncio` alone: a new connection goes to the next copy, or to the other when one does not answer.
  `limits`: 1 and 2, at the default numbers. `places`: 3 and 7, with `kill -9`. `writes`: 5, 300 saves each on `DatabaseLimits` and `MemoryLimits`, taken in turn, limits raised by settings. `full`: 6, 20 answers on each copy, saves, lists and webhooks, both workers busy; the peak of **all** client connections, polled every 20 ms.
  `web`: two `next start` of one `make build` behind the balancer, left running until Ctrl-C; the verifier signs in, saves a detail and chats in a browser. Two sign-ups at most (local Auth allows 30 in 5 minutes). Then `make e2e` once: its API processes now share one count.

### Review panel
`reviewer`; `security-reviewer` (`security`: functions that run as the owner, a new table, a limit that guards tenants); `qa-reviewer` (`schema`, `security`; requests at the same moment, kills, tests that must not be flaky). Then `verifier`. Not `ux-reviewer` (no screen changes) nor `eval-engineer` (no prompt, tool or model call changes).

### Risks, invariants and what to read first
- **Invariants 1 to 3** (`overview.md` section 6): no business or user id from a request decides whose count is used. `user_session_scope` stays the only door, and every user route keeps `UserSessionDep` (`test_user_routes.py`).
- **One more database write per change** (criterion 5; reading screens is not touched). **Smaller pools can make requests wait**, so they are measured first. **A count that fails closed** refuses changes when the database is unwell; those would fail anyway.
- **Moving the sends' claim** (design 7): if the route's own session then fails (503), the answer still runs and is stored, and the same `message_key` returns it. The order of refusals must not change: 401, 503 for no model, 422, 404, 403, 429. The stop must still fit `start.sh`'s 10 s (its test). **All copies need the same limit settings**: say it in the runbook.
- Read: `.claude/rules/{database,api}.md`, the `db-migration` skill, ADR-017, 019, 039, 044, 047; `docs/runbooks/job-queue.md` ("Connections, at most"); `gotchas.md`; `testing.md` ("Running tests as an agent"). No design is needed. **Needs the Mac:** the migration and the merge (standing yes). T378 merges first. No paid test.

### Owner approval
Questions: none open. Both are answered with the plan: (1) the platform's daily AI cap may be passed by the answers already running in the other copy; (2) a limit that cannot be checked refuses the change.
Needed: yes (`schema`, `security`). Given on: 2027-01-01, 13:15 UTC, "Yes, build it" on the card for this plan, with its recommendations (project thread "Find parts not ready for production").

---

## Build log — written by `builder`

**Step 1 (migration).** `private.limit_uses`, the three functions, self-check pins (`t383_applied`), `test_shared_limits.py`, `test_limit_functions.py`.
Deviation, stricter: `leave_place` deletes only for a member of the place's salon (call it through the user's scope); else it does nothing.
The count is one query (the `p_limit`-th newest live row), same answer as design 3. Lock or a `pg_catalog.` type removed by hand: the tests fail.
Results: limit functions 30 passed; tenant-isolation without `matrix` (unchanged) 205 + 768 passed; job role subset 83; `make lint`, `typecheck`, `imports` clean.
For step 2: counts now outlive an app object, so fixtures that reuse a user must empty the table. ADR-050 is named in files and written in step 5.
**Step 2 (four limits per user).** Port in `core/rate_limit.py` (fail closed in `DatabaseLimits`), `MemoryLimits`, `create_app(limits=)`, `count_draft_start`, `test_two_copies.py` (criteria 1, 2).
Existing tests: only the count's place moved (unit: `MemoryLimits`, allowed is 0, not None; integration: rows age instead of a clock). An autouse fixture empties the counts.
**Needs the owner:** the migration is Red for `land` ("deletes rows": expired rows of its own new table); listed in `RED_MIGRATIONS` of `test_flow.py` (outside the touched list).
Results: `make test` 10,080 passed, 1 failed (that list, since green), web 6,590; affected integration 1,014 passed, 2 skipped; lint, typecheck, imports, contract-check clean.
**Step 3 (places per salon).** `hold_place`/`Place` (`core/rate_limit.py`, 120 s lease) and `TurnRunner.reserve` (copy's 20, then the salon's); both sends claim in a dependency; `SuggestGate` is gone.
Take and give-back run in tasks of their own, so a cancel leaks neither; a turn waits 1 s at most for its give-back (`LEAVE_SECONDS`, in the stop-time test). S1 is criterion 1's 409 publishes.
Known: a suggestion cut by a restart keeps its button busy until the lease ends (120 s). Step 5 still owes S2 (ADR-050 and `docs/security/README.md`: the numbers bind the app, not a login that bypasses it).
Results: unit 123 passed; integration 445 passed (files that use the two chats or preferences); isolation matrix, chat and preference cases 218 passed; lint, typecheck, imports, contract-check clean.
**Step 4 (connections).** `tests/load/two_copies.py full` (`api_process.py`, `balancer.py`), `API_*_CONNECTIONS` 12, 2, 4 with no overflow, the runbook's sum. Runs in `tasks/evidence/T383/`.
Measured, of 97: before 93 used; 15,15,15 again 97 used, 15 practice and 9 WhatsApp turns failed; 12,2,4 76 used (21 free), nothing failed, longest wait 0.5 s; by the pools 87.
The script also fails on a failed turn (its job still succeeds) and on any logged warning. `.env.example` no longer says the request limits count per process.
Results: unit (settings, db, wiring, limits, flow) 368 passed; lint, typecheck, imports clean. No whole stage run (step 5). `--connections` asks for other sizes; new scenarios join `SCENARIOS`.
**Step 5 (two copies under load).** The script's `limits`, `places` (`kill -9`), `writes`, `web`; ADR-050, notes in ADR-039 and 047, security, overview, runbook, `BEFORE_PILOT`. Criterion 8: T323's two-gates test, cited.
Results (`tasks/evidence/T383/`): 120/120/20/30 then 429, also after restarts; 5 run, 1 busy; killed copy's places free 120.0 s after; a save +3.4 ms median; 76 connections of 97; web signed in, saved, chatted.
`balancer.py` could send one connection to the dead copy twice; fixed. Publish and draft-start waits (600 s) are aged, not waited. `make e2e` 147 passed, 5 skipped, no 429; lint, typecheck, imports, contract-check clean; no `make test`/integration stage here.
**Fix pass.** C1: `database_unavailable` is unclear in the web (same key again). C2: `settle` beside the turns' wait. C3, S3 to S5, Q1 to Q9 done; `each=()` in the load script for mypy.
C1 limit, as for `api_unreachable`: a press while it still runs gets 409 and drops the key. Q3 checked: a 600 s lease fails the test.
Results: `make test` Python 10,094 passed, 2 skipped; web 6,307, ui 279, contracts 5; chat, limit, preference and two-copies integration 323 passed; self-check + shared limits 223.
Lint, typecheck, `mypy tests/integration`, imports clean. Not run: whole integration, e2e, isolation matrix, load scenarios.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer` (1e473ce3)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | both send routes; web `chat/failure.ts` `isUnclear` | The answer starts before the route's own session opens. If that session then fails, the client gets 503 though the message is stored and answered; the web calls that "not sent" and sends again under a new key, so it is stored and answered twice. | The route's session forced to 503 once, then the same text under a new key: two messages, two answers. | fixed in 9e1eaf7a |
| C2 | minor | `core/turns.py` `shutdown`, `core/rate_limit.py` | An ordinary stop does not wait for a suggestion's give-back, so its button is busy for up to 120 s after a restart. | Read. | fixed in 3e845e83 |
| C3 | minor | `docs/process/gotchas.md` 133-135 | Still says the limits count in one process and that tests move a clock. | Read. | fixed in d7451bff |

Verdict: changes needed (C1).

### Security — `security-reviewer` (step 1 at e7f1acd3, the rest at 1e473ce3)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | note | `take_allowance` | A hit counts only when its own transaction commits: the count must end before the request's work. | A rollback gives the hit back. | kept on every route, checked |
| S2 | note | the three functions | The numbers bind the app, not a login that bypasses it. | Read. | written in ADR-050 and `docs/security/README.md` |
| S3 | minor | `tests/load/two_copies.py` `throwaway_user` | Signs up its test user before anything checks that the stack is local. | A stubbed sign-up with another address is called. | fixed in 6eebba43 |
| S4 | note | `DatabaseLimits._ask` | A login that can bypass RLS is still refused, but these routes now log it as a warning, not an error. | Read. | fixed in 3e845e83 |
| S5 | note | `leave_place` | A member removed during their answer: the place waits for its lease. | Membership deleted mid-answer. | fixed in d7451bff |

Verdict: ready.

### QA — `qa-reviewer` (1e473ce3)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `tests/integration/test_two_copies.py:374` | mypy refuses a line, so no integration leg ran in CI. | `uv run mypy tests/integration` | fixed in 2ff2cd15 |
| Q2 | blocker | `test_webhook_engine.py`, `test_spend_cap_wiring.py` | Seven existing unit tests fail on the new argument and app state. | Run the two files. | fixed in 2ff2cd15 |
| Q3 | major | `hold_place` | No CI test sees the lease that a real answer takes. | With five times the lease all tests pass. | fixed in 2ff2cd15 |
| Q4 | minor | `test_two_copies.py` | The brief's test "503 and nothing written while the lock is held elsewhere" is missing. | It is not there; tried by hand, the behaviour is right. | fixed in 2ff2cd15 |
| Q5 | minor | `tests/integration/conftest.py` | The fixture empties the whole table on the shared database, other runs' counts too. | The delete has no `where`. | fixed in 2ff2cd15 |
| Q6 | minor | `two_copies.py` `report_connections` | The sum by the pools is printed, not checked. | `--connections 16,2,4` would pass on its peak. | fixed in 6eebba43 |
| Q7 | minor | `test_two_copies.py` | Reading a chat through the other copy while it is answered has no CI test. | It is not there. | fixed in 2ff2cd15 |
| Q8 | note | `test_interview.py` 1480-1507 | No longer says which salon holds the place. | Compare with main. | fixed in 2ff2cd15 |
| Q9 | note | `test_schema_self_check.py` | The exception does not pin the table's columns. | Read. | fixed in 2ff2cd15 |

Verdict: changes needed.

---

## Verification — written by `verifier` (full track only)

At ee531ddc, 2027-01-01, local stack, scripted model. Commands and outputs: `tasks/evidence/T383/verify.txt` (the other files there are the builder's, from before the fix pass). `two_copies X` is `uv run --all-packages python -m tests.load.two_copies X`.

AC 1: pass - `two_copies limits` (exit 0), requests split evenly over two copies: Brain 120 then 10x429, diary 120 then 10, publish 20 then 10, practice starts 30 then 10; waits 59-60 s and 600 s. A Brain change was still 429 5 s before its time and 200 after it (waited); publish and practice-start waits by ageing rows.
AC 2: pass - same run: copy 1, copy 2, then both restarted; each time all four kinds answered 429 twice.
AC 3: pass - `two_copies places` (exit 0): six at once gave 5 `done`, 1 `429 receptionist_busy`; after `kill -9` of a copy its three places stayed taken, none was held 120.0 s after the kill, then five ran.
AC 4: pass - `pytest tests/tenant-isolation/test_shared_limits.py test_schema_self_check.py`: 223 passed (another user, a stranger, every role against the table).
AC 5: pass - `two_copies writes`, 300 saves each: median 17.1 ms counted in the database, 13.2 ms in memory, added 3.9 ms.
AC 6: pass - `two_copies full`, 30 s: no failed request or turn, 20 answers at once on each copy, no wait of 3 s or more; peak 78 of 97 (19 free), by the pools 87 (10 free).
AC 7: pass - `two_copies places`: with a copy killed mid-answer, its chat was read through the balancer 16 ms later (200) and 20 more requests were all 200.
AC 8: pass - `pytest tests/integration/test_spend_caps.py -k two_ports`: 2 passed (two gates on one database pass the cap by no more than the other's calls in flight).
AC 9: pass - the two-copies, limit-function and both request-limit files: 93 passed; limit, place and connection cases of six more files: 71 passed; CI's ten legs green on this head. Existing tests changed where the count is kept, for the async call and pool argument, and the stop-time sum.

Review C1, tried: a send whose own session answers 503, same key 6 s later, on the same and on the other copy: one message, one reply, one model call. The same in Chrome ("try again"): one of each.
Review C2, tried: SIGTERM and Ctrl-C (SIGINT) during a suggestion left no place held and the next press was accepted; after `kill -9` the place stayed and the press was 429.
Also seen (the build log's "C1 limit"): in Chrome, "try again" while the first answer still ran got 409; the page then said the message was not sent, with the text in the field and the answer on screen; one more press stored it a second time (2 messages, 2 replies).

What this does not show: one machine, a TCP forwarder as the balancer, scripted model, 30 s of full work; C1's 503 was forced by a dependency override; C2 stopped one copy's process, not `make start` itself; AC 8 is two gates in one process, not two copies; no earlier-code run to see that the fix tests failed there.

Definition of done, lines not ticked: "no limit hard-coded" - the 120 s lease (the brief asks for one constant), the 1 s give-back wait and the 50 rows per prune are constants, not settings; bookkeeping - the status block's `done` and `spend` and the Outcome section are still empty; "a bug fix has a test that failed before" - the C1 and C2 tests exist and pass, the failing-before half I did not check. CI: all ten legs passed; the `verify` check was still queued when I looked.

---

## Outcome — written by the orchestrator

- Pull request: #249
- Works now: two copies of the API keep one count of every limit, a restart forgets none, and a place held by a copy that died is free after 120 s. One copy uses at most 17 database connections instead of 45 (12, 2 and 3: the brief's webhook pool of 4 became 3, because T381's watch took 2 in the customers' worker; measured again with it: 76 at the peak, 21 free, by the pools 87 of 97, `tasks/evidence/T383/full-with-watch.txt`).
- Order: the migration names nothing of T381, and applied after `20270101180001` it makes the same tables and functions (tried on a throwaway database).
- Added to `BEFORE_PILOT.md`: T383, a second "try again" after an unclear send.
- Docs, rules or skills changed because of what we learned: ADR-050 (new), `gotchas.md` (limits are counted in the database), the connections table in `docs/runbooks/job-queue.md`.
