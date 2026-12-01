# T076 — Job principal everywhere (from T047)

| | |
|---|---|
| Phase | 0 — Foundation (M0), job queue |
| Tags | — (none: no schema, no migration, nothing paid; no owner approval needed beyond the start, given 2026-12-01) |
| Depends on | T047 (#65), T049 (#64); builds on T070 (#71) |
| Branch | `task/T076-job-principal-everywhere` (cut from `main` at `49cc44a`) |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by the task session (planner role)

The task is small and the session had already read every caller, so the task session wrote the
brief itself instead of starting a separate `planner`. The review panel below is unchanged by that.

### Process rules for every agent on this task

This task runs as a task session started by the lane A orchestrator (`docs/process/workflow.md`,
"One orchestrator, several task sessions").

- Nobody on this task brings `main` into the branch, merges the pull request, or edits
  `tasks/BOARD.md` or `HANDOFF.md`. The one exception is the orchestrator's own instruction:
  `git merge origin/main` once it says "window closed", before the first shared-stack run.
  Proposed board rows and handoff lines go in this file's Outcome draft. New follow-up rows are
  numbered from **T092** (T090 and T091 are taken).
- **One shared local Supabase stack.** Lane B (T104) holds the shared database until the
  orchestrator says "window closed". Until then: no `make verify`, `make integration`,
  `make tenant-isolation`, `make up`, `make down`, and no pytest run that touches the database.
  `make lint`, `make typecheck`, `make imports` and `make test` (the unit stage) are allowed.
  Never `supabase stop`, `db reset` or a restart. Never grant anything to `aibos_api` on the shared
  stack: tests use throwaway, uniquely named roles, and cleanup drops only the run's own names
  (T047 incident rule).
- Use Node 24 (`source ~/.nvm/nvm.sh && nvm use 24`) for `make verify` and commits. Never print
  anything from the root `.env`.
- No migration, no new dependency, no new `make verify` stage. No real Claude API call.
- **Do not touch:** `apps/web/**`, `supabase/migrations/**`, `Makefile`, `scripts/verify.sh`,
  `uv.lock`, any `pyproject.toml`, `apps/api/tests/conftest.py`, `modules/llm`, `core/db.py`.
- **Owned:** `apps/api/src/aibos_api/core/jobs/**` (mainly `business.py`),
  `tests/integration/test_job_queue.py`, `apps/api/tests/test_jobs.py`, and this task file. Also
  touched, because they call the mode this task deletes (see "How the code stands"):
  `tests/integration/test_job_principal.py` (a fixture and a parametrisation) and
  `tests/integration/test_worker_process.py` (one call). ADR-020 Decision 4 is amended in place
  with a dated line, because it describes the deleted mode.

### Goal

No job transaction ever runs as the database login. Since T047, every real worker runs its handlers
as the NOLOGIN job role (`aibos_job`), but `business_scope(engine)` without a `job_role` still
builds a scope whose handler runs as the login itself. Only tests use that mode today, so it is
dead weight in production code and a trap: a future caller that forgets the argument would get a
scope that runs a job as `aibos_api`. This task deletes the mode and moves its last users to the
principal.

### How the code stands (checked at `49cc44a`)

`apps/api/src/aibos_api/core/jobs/business.py`: `business_scope(engine, *, job_role: str | None =
None)`. With `None` it skips the role switch (`set_config('role', ..., true)`) and the end-of-attempt
principal check (`_refuse_a_changed_principal`). Every other step (the login check, the business and
marker, the wrapper session, the transaction guards, the moved-transaction backstop) runs in both
modes. `open_business_scope` always passes a role (default `JOB_ROLE`). The module docstring and the
function docstring both describe the `None` mode.

Callers of the `None` mode, all tests:

| File | Use |
|---|---|
| `tests/integration/test_job_queue.py:560` | fixture `job_scope` (`business_scope(engine)`), used by about 25 tests |
| `tests/integration/test_job_queue.py:1645` | the scope-that-cannot-open test |
| `tests/integration/test_job_principal.py:207` | fixture `none_scope`, used by the `scope` fixture parametrised over `principal` and `none` (criterion 16 and S2 tests, "both modes") |
| `tests/integration/test_worker_process.py:566` | the signal-handler pass-through test (no job runs) |
| `apps/api/tests/test_jobs.py:995` | "None is today's scope" line in the identifier test |
| `apps/api/tests/test_jobs.py:1112` | `test_the_scope_without_a_job_role_is_the_scope_as_t033_built_it` |
| `apps/api/tests/test_jobs.py:1152` | misuse test parametrised `principal` / `no principal` |
| `apps/api/tests/test_jobs.py:1179` | moved-transaction test loops over `("aibos_job", None)` |
| `apps/api/tests/test_jobs.py:442`, `:449` | `business_scope(unguarded)` and `business_scope(create_engine(...))` with no role |

Not callers: `tests/integration/test_queue_schema.py` has its own helper named `business_scope`;
`test_user_routes.py`, `test_entrypoint.py` and `test_handler_imports.py` plant the text
`business_scope(ENGINE)` in temporary files for their static scans and never call it.

What the `test_job_queue.py` tests rely on that changes under the principal:

1. `test_the_handler_session_is_the_api_login_and_cannot_read_the_queue` asserts
   `current_user == session_user == login`. Under the principal, `current_user` is the job role and
   `session_user` the login.
2. The `writes` table is granted to the login only; the handler now writes as the job role.
3. Follow-up enqueues run `aibos_enqueue_v1` in the seam's schema: the job role needs USAGE on the
   schema and EXECUTE on the function (the grants T047's principal migration gives `aibos_job` on
   `procrastinate`; `test_job_principal.py`'s `JobSchemaPool` makes the same two for its schemas).
4. `test_a_role_switch_in_one_job_is_refused_for_the_next_one` does a session-level `set role`.
   Under the principal the end-of-attempt check sees `current_user` is no longer the job role, so
   the first job fails with `JobPrincipalChanged` and its rollback undoes the `SET` (a `SET` inside
   a rolled-back transaction is reverted). The next job then runs on the same backend, as the job
   role. The "refused for the next job, discarded connection" path (`UnsafeJobConnection`) is
   already covered in principal mode by
   `test_job_principal.py::test_a_session_level_role_switch_is_still_refused_for_the_next_job`.

### Design

- `business_scope(engine, *, job_role: str)`: required, keyword-only, no default. A caller that
  forgets it gets a `TypeError` at the call (and a mypy error where mypy runs). A default of
  `JOB_ROLE` was rejected: it would hide the choice, and test callers must pass their throwaway
  name anyway. `job_role` that is not a `str`, or not a plain lower-case identifier, stays a
  `ValueError` before any connection (`None` included, for an untyped caller).
- The scope always switches to the role and always runs the principal check. The `if job_role is
  not None` branches go. The docstrings stop describing a second mode.
- `test_job_queue.py` gets a module-scoped throwaway job role, made by a new helper
  `create_job_role(admin_sql, login)` (name `t047j_<hex>`, the prefix the throwaway-db fixture and
  `EXCLUDED_ROLE` already know; NOLOGIN, granted to the throwaway login with SET only, INHERIT and
  ADMIN false, the shape of the role migration) and `drop_job_role`. `test_job_principal.py`'s
  `job_role` fixture calls the same helpers instead of its own copy.
- `SchemaPool` takes an optional `job_role`: when given, each schema it installs also grants the
  job role USAGE on the schema and EXECUTE on its `aibos_enqueue_v1(text, jsonb)`, through one
  helper `job_grants_sql(schema, job_role)` that `JobSchemaPool` uses too. `job_scope` becomes
  `business_scope(engine, job_role=job_role)`.
- The four tests in "How the code stands" are rewritten for the principal, with their meaning kept:
  (1) the handler runs as the job role on the login's session and still cannot read the queue
  table (42501); (2) `writes` is granted to the job role only; (3) follow-ups work through the new
  grants; (4) the session-level role switch is caught at the end of the attempt
  (`JobPrincipalChanged`, failed once, its writes and the `SET` rolled back) and the next job runs
  as the job role on the same backend.
- `test_job_principal.py`: delete `none_scope` and the `principal`/`none` parametrisation (the
  tests run once, in principal mode); the `writes` grant drops the login.
- `test_worker_process.py`: pass the module's `job_role` fixture.

### In scope

The scope's signature and body; its docstrings; the test changes above; the ADR-020 Decision 4
amendment.

### Out of scope

- Any migration or grant to a real role. `aibos_job`'s grants on the real `procrastinate` schema are
  T047's and unchanged.
- Folding `JobSchemaPool` into `SchemaPool` (different batch and drop policy; T071's area).
- T043 (worker's own login) and the tamper-and-restore residual (ADR-020 Decision 6).
- T025's role-guard work in `core/db.py` and the queue pool.

### Acceptance criteria

1. `business_scope` has no mode without a principal: `job_role` is a required keyword-only `str`
   parameter with no default (unit test reads the signature).
2. `business_scope(engine)` raises `TypeError` and `business_scope(engine, job_role=None)` raises
   `ValueError`, both before any connection (unit test).
3. Every scope switches to its role and runs the principal check: the statement order is the
   principal order for every scope (the T033-order unit test is gone; the misuse and
   moved-transaction unit tests run with a role only).
4. No code or test calls `business_scope` without `job_role`: `grep` over `apps` and `tests` finds
   only calls with `job_role=` (planted scan strings and `test_queue_schema.py`'s own helper aside).
5. `test_job_queue.py`'s scope runs every handler as the module's throwaway job role:
   `current_user` is the job role and `session_user` the login, and the job role still cannot read
   the queue table (42501) (integration test).
6. The `test_job_queue.py` scope tests that wrote, enqueued follow-ups or checked the business
   (S2–S5, the swallowed error, the two-business reuse) pass under the principal unchanged in
   meaning (integration).
7. A session-level `set role` inside a handler is caught at the end of that attempt
   (`JobPrincipalChanged`, failed after one attempt) and does not reach the next job, which runs as
   the job role on the same backend (integration).
8. `test_job_principal.py` has no `none` mode left and passes; `test_worker_process.py` passes.
9. Cleanup: the new job role is dropped when the module ends, even on failure, and the run leaves
   no `t047j_` role of its own (integration, as `test_job_principal.py` does today).
10. Docs: `business.py`'s docstrings and ADR-020 Decision 4 no longer describe a `None` mode.
11. `make verify` passes on the branch (after "window closed" and the merge of `origin/main`).

### Files likely touched

`apps/api/src/aibos_api/core/jobs/business.py`, `apps/api/tests/test_jobs.py`,
`tests/integration/test_job_queue.py`, `tests/integration/test_job_principal.py`,
`tests/integration/test_worker_process.py`, `docs/decisions/ADR-020-job-principal.md`, this file.

### Test plan

Tests first: change the unit tests (criteria 1–3) and the integration tests (5–9), see the unit
ones fail on the current code, then change `business.py`. `make test`, `make lint`,
`make typecheck`, `make imports` during the hold; `make integration` (the three integration files)
and `make verify` after "window closed".

### Review panel

`reviewer`. The row has no tags; the diff narrows a security boundary rather than opening one, and
it adds no test layer or stage, so no specialist is required (workflow "The review panel").

### Risks and invariants at stake

- Tenant isolation: the change removes a way to run a job as the login. Risk is only that a test
  loses meaning; each rewritten test keeps its claim (criteria 5–7).
- T047 incident rule: the new throwaway role is unique per run, NOLOGIN, granted only to the
  throwaway login, and dropped by name.
- The shared-stack hold (above).

### Read first

ADR-020; `tasks/T047-job-tenant-security.md` (Outcome); `business.py`; `test_job_principal.py`'s
fixtures (the shapes this task reuses).

### Open questions

None.

### Proposed follow-up rows (for the Outcome draft)

None expected.

## Build log — written by the task session (builder role)

(pending)

## Review — written by the review panel (one round)

### Code — `reviewer`

Reviewed `git diff 49cc44a..ed47e84` (commit `ed47e84`) against the brief, CLAUDE.md, overview
§6 and ADR-020. Integration tests were **not run** (shared-stack hold): the integration findings
below are reasoned from the code and Postgres semantics. Run here, Node 24: `make lint` (ruff, ruff
format, eslint, prettier: all pass), `make typecheck` (mypy "Success: no issues found in 90 source
files", tsc pass), `make imports` (17 kept, 0 broken), `uv run pytest apps/api/tests/test_jobs.py`
(124 passed), `make test` (passes). Note: mypy does not cover `tests/integration`, so a missing
`job_role=` there would surface only as a runtime `TypeError`.

**Counts:** 0 blocker, 0 major, 3 minor, 4 nit.

#### Findings

1. **minor** `docs/decisions/ADR-020-job-principal.md:34` (Consequences, "Bad"). It still says
   "A `None` mode lives in `business_scope` until the follow-up." That contradicts the amended
   Decision 4 and the code. Criterion 10 says "ADR-020 Decision 4". Its intent is that ADR-020
   no longer describes a `None` mode, so this sentence fails it. To see it:
   `grep -n "None. mode" docs/decisions/ADR-020-job-principal.md` finds this line next to the
   amendment that deletes the mode. Fix: amend the bullet in place with the same dated marker
   (struck through, "deleted by T076").
2. **minor** `apps/workers/README.md:10`. It says `open_business_scope` "builds
   `business_scope(engine)`" and that "the session runs as `aibos_api`, which has no privilege on
   a tenant table … Row-Level Security does not yet apply to jobs (a job principal is ADR-017
   Decision 8)". The README has been stale since T047, and now it states the exact opposite of
   T076's guarantee: no handler transaction runs as the login. CLAUDE.md says "If a doc and the
   code disagree, fix the doc as part of your task." The file is not in the brief's Owned list,
   so the orchestrator decides whether it goes into this PR or a follow-up row (T092+). To see it:
   read the line next to `business.py:21-30`.
3. **minor** The task file's `## Build log` is still "(pending)". Nothing records that the unit
   tests were seen failing on the old code (Test plan: "tests first … see the unit ones fail"),
   and no command output backs the build (Hard rule 3). I checked independently that each new
   unit test would fail on `49cc44a`. `test_the_job_role_is_a_required_keyword_with_no_default`
   fails because the old default is `None`, not `Parameter.empty`, and the annotation is
   `str | None`. `test_a_scope_without_a_job_role_is_refused_before_any_connection` fails
   because the old `business_scope(engine)` returns a scope and raises nothing. The record
   still belongs in the build log.
4. **nit** `tests/integration/test_job_queue.py:1556-1571`
   (`test_the_handler_runs_as_the_job_role_and_cannot_read_the_queue`). The docstring says the
   job role "has USAGE on the queue schema but no right to its tables". The assertion `42501`
   cannot tell those two apart, because a missing schema USAGE also gives `42501`. If
   `job_grants_sql` stopped granting USAGE, this test would still pass. The follow-up tests
   (`test_a_handler_enqueues_a_follow_up_for_its_own_business`) would catch it, so the suite
   stays sound. To pin the claim here, assert `has_schema_privilege(current_user, schema,
   'USAGE')` in the probe, or match "table" in the error.
5. **nit** `tests/integration/test_job_queue.py:1847`
   (`test_a_role_switch_in_one_job_fails_it_and_never_reaches_the_next_one`). Design item (4)
   says "its writes and the `SET` rolled back", but the handler writes nothing, so the rollback
   of writes is never asserted for a session-level `set role`. `test_job_principal.py`'s
   `TAMPERS` cover only `set local role`. A cheap fix: insert into `writes` before the `set role`
   and assert `written(...) == []`.
6. **nit** `tests/integration/test_worker_process.py:215-230` and `:239-250`. The module keeps its
   own copy of the job-role creation, which never asserts at drop that the role is gone, and its
   own copy of the two grants. It does not use `create_job_role` / `drop_job_role` /
   `job_grants_sql`. The brief only asked for the `job_role=` argument there, so this is
   follow-up material, not a defect.
7. **nit** `docs/decisions/ADR-020-job-principal.md:17` (Decision 5). "in both modes" was
   removed in place without the dated marker that Decision 4 got. The text is accurate now, but
   the edit is unmarked.

#### Checked, nothing found

- **Criterion 1–3.** `business.py:312`: `job_role: str`, keyword-only, no default. `isinstance`
  plus `_IDENTIFIER.fullmatch` gives `ValueError` for `None` before the engine check and before
  any connection. Both `if job_role is not None` branches are gone, so every scope runs switch
  then principal check. The unit order test (`test_jobs.py:1106`) pins the principal order.
  The T033-order test is deleted. The misuse and moved-transaction unit tests use a role only.
- **Criterion 4.** `grep -rn -A2 "business_scope(" apps tests` lists every call. Each one passes
  `job_role=`, except the planted scan strings (`test_user_routes.py:191`,
  `test_entrypoint.py:114,117`), `test_queue_schema.py`'s own helper (`:756`, its own
  definition), the deliberate `TypeError`/`ValueError` calls (`test_jobs.py:1014,1016`) and
  `test_job_principal.py:935` (passes the function, never calls it). `open_business_scope`
  always passes `job_role`.
- **Criterion 5 (reasoned).** After `set_config('role', job_role, true)`, `current_user` is the
  job role and `session_user` stays the login. The job role has `job_grants_sql`'s USAGE and no
  table grant, so a select on `procrastinate_jobs` gives `42501`. Within the nit above, the
  assertions would fail if the scope stopped switching.
- **Criterion 6 (reasoned).** `writes` is granted to the job role only (`:1592-1609`). Follow-ups
  go through `aibos_enqueue_v1`, and `job_grants_sql` matches
  `20261201144442_job_principal.sql:61-62` exactly. The business, marker, swallowed-error,
  permanent-error, retry and two-business tests touch nothing the job role lacks. I read every
  `job_scope` user at `:903-1293` and `:1543-2000`; none reads a login-only object inside a
  handler. `SCOPE_PROBE` uses only `current_setting`, `pg_current_xact_id`, `current_user`,
  `session_user` and `pg_backend_pid`.
- **Criterion 7, the Postgres reasoning.**
  - The handler's `set role` checks membership against the session user (PG16+
    `member_can_set_role(GetSessionUserId(), …)`), so the switch succeeds even with
    `current_user` set to the job role. `switch_role` is granted to the login with `set true`.
  - The scope's own end checks still run as the switched role: `select 1` works, as do
    `pg_current_xact_id()` and the `_STILL_THE_JOB` built-ins. `_STILL_THE_JOB` then sees
    `current_user ≠ job_role`, and `JobPrincipalChanged` (a `PermanentJobError`) fails the job
    after one attempt.
  - A `SET` (session-level) issued inside a transaction that is rolled back is reverted, and so
    is the earlier local `set_config`. The connection therefore returns to the pool as the
    login, and the next `_refuse_a_switched_role` passes.
  - `pids["a"] == pids["b"]` is deterministic. The `engine` fixture is per test
    (`conftest.py:117`), the two `enqueue` calls use one connection in sequence, procrastinate
    uses its own psycopg pool, and the worker runs one job at a time. The same backend is the
    only one in the pool, the same reasoning that
    `test_each_job_gets_its_own_business_when_the_backend_is_reused` already relies on.
  - If the `SET` survived, the second job would get `UnsafeJobConnection`: errors would be 2 and
    attempts 2. The assertions would catch that.
  - The discarded-connection path is still covered, in principal mode, by
    `test_job_principal.py:778`.
- **Scope-that-cannot-open (`:1703`).** The frozen proxy fails the connect before any role
  statement, so passing `job_role` changes nothing it proves.
- **Criterion 9 and throwaway hygiene.**
  - `create_job_role` makes a `t047j_<10 hex>` role, NOLOGIN, with every attribute off, granted
    only to an asserted `t019l_` login with INHERIT false, SET true, ADMIN false. Nothing is
    granted to `aibos_api` or `aibos_job`.
  - `drop_job_role` drops only a name matching `t047j_[0-9a-f]{10}` and asserts `count(*) = 0`
    on the cluster-wide `pg_roles` (`admin_sql` is `psql -At`, so it returns `["0"]`).
  - Fixture order: `schema_pool` requests `job_role`, so pytest tears down the schemas (and the
    `writes` tables and grants inside them) first, then the role, then `queue_roles`. The
    per-test `engine` is disposed before that. The same order holds in `test_job_principal.py`
    through `JobSchemaPool`.
  - The create-failure path drops its own name. A name collision is about 2^-40, and the
    pattern predates this task.
- **Lost coverage from deleting `none`.** I found none. The `None` mode differed only by
  skipping the switch and the principal check. Every guard (wrapper methods, statement and
  commit events, aborted and moved-transaction backstops) is shared code that the principal
  runs still exercise. The check order (aborted, then moved, then principal) means a
  moved-transaction case still reports `HandlerSessionMisuse` under the principal.
- **No other module imports the changed fixtures.** `test_queue_schema`, `test_job_role`,
  `test_queue_role_guard` and `test_worker_process` import only helpers from
  `test_job_queue.py`, so the new `job_role` dependency of `schema_pool` reaches no other
  module.
- **Scope of the diff.** Only the brief's files changed. There is no migration, no dependency,
  no env var and no stage. The Do-not-touch list is respected.
- **Invariants (overview §6).** None breached. The change narrows the job path: no handler
  transaction can run as the login.

**Verdict:** ready for verification. Fix the three minors before merge, or record them as
follow-ups. Criteria 5–9 and 11 still need the integration run after "window closed".

## Verification

(pending)

## Outcome — written by the orchestrator

(pending)
