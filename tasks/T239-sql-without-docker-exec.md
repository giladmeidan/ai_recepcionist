# T239 — Faster CI: the test helpers talk to Postgres over one connection, not `docker exec psql`

| | |
|---|---|
| Phase | 3 (Upgrades and additions) |
| Track | `fast` (test harness only: no migration, policy, role, route, prompt or secret; the SQL the tests send is unchanged) |
| Tags | — |
| Depends on | T238 (#146, merged) |
| Branch | `task/T239-sql-without-docker-exec` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
CI's slowest leg, `isolation-matrix` (11.8 min on T238's last run, 844 tests), and the integration legs get faster because
the test helpers stop starting a `docker exec … psql` process for every SQL call (~40 ms each locally, about 9 per matrix
case). Audit fix S2, `tasks/evidence/test-audit-2026-12-13/REPORT.md`. Owner: "Yes, start S2" (2026-12-14).

### In scope
- `tests/support/throwaway_db.py`: `psql(database, sql)` (strict, no `-1`) runs over a psycopg connection kept open per
  database name for the session, as `postgres`, autocommit, to the local stack's host port (read the address the way the
  suite already does, e.g. `make up`'s `.env` values or `supabase/config.*`; never a new secret). Output must be exactly what
  `psql -X -q -At` printed: one line per row of every statement's result, fields joined by `|`, NULL as an empty string,
  values in Postgres text format. Use libpq's text results (`psycopg.pq`: `send_query`, then `get_result` until None, raw
  `get_value`), not Python-typed rows. An error raises with the server's message (as the `assert … stderr` does today).
- Semantics: psql without `-1` runs each statement in its own transaction; a multi-statement simple query runs them in one
  implicit transaction, and refuses `create/drop database`, `vacuum`, `… concurrently`, `alter system`. Find every caller
  (`psql(`, `Target.sql`, `seed`, `state`, `proposals()` and the like in `tests/`; ~216 call sites in ~66 files) and keep
  `docker exec` for any script that cannot run that way, or that holds a psql backslash command. Say in the build log which.
- Keep `run_psql` (docker) for `apply_migration` (`-1`, migration bytes as scanned), `sqlstates` (`\warn`), and the
  cluster-wide `create database` / `drop database` / role statements, unless one is provably the same over the connection.
- Connections close before their database is dropped (`drop database` refuses while one is open) and at session end; a
  dropped or restarted server (the `freeze` / proxy tests) must not leave a broken cached connection that fails a later test.
- Same for `Target.sql` in `tests/integration/test_businesses.py` and any other helper that wraps `run_psql`/`psql`.

### Out of scope
A template database (S3), moving no-stack tests (S4), Playwright workers (S5), shorter bounds (S6), xdist, test bodies.

### Acceptance criteria
1. The same tests pass: CI green on all 10 legs with the same collected counts as T238 (2,911 integration, 1,476 isolation).
2. Local before/after on the same machine: `isolation-matrix` on a fixed slice (e.g. `-k` one registry entry or the first
   ~100 cases) and one integration file (`test_owner_changes.py`), times in the build log.
3. A unit-level test of the new helper against the stack: multi-row, multi-statement, NULL, boolean, array and text with `|`
   and newlines print exactly what `run_psql` prints for the same script; an error raises with the SQLSTATE/message.
4. No test relies on a cached connection to a dropped database (a drop-then-recreate test passes).
5. CI wall time and `isolation-matrix` time reported against T238's run 49319772426 (12.0 min, matrix 11.8 min).

### Files likely touched
`tests/support/throwaway_db.py`, `tests/integration/test_businesses.py` (Target), `tests/integration/conftest.py`,
`tests/tenant-isolation/conftest.py`, a new test in `tests/integration/test_throwaway_db.py`, `docs/process/gotchas.md` if a
trap is found, this file.

### Tests
The suites need the stack (`make up`, it is running locally). Run the slices of criterion 2, `test_throwaway_db.py`,
`test_businesses.py`, and the whole `make tenant-isolation` once locally if time allows. CI proves the rest.

## Build log — builder (30 lines at most)

## Review — reviewer

## Outcome (10 lines at most)
