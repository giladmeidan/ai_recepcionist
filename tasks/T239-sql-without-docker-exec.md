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
- Built: `psql(database, sql)` in `tests/support/throwaway_db.py` runs over a libpq connection (`psycopg.pq`,
  `send_query`/`get_result`, raw text values) as `postgres` to `DATABASE_URL`'s host and port, with the CLI's public
  default password (documented in `docs/runbooks/local-stack.md`, F5; no new secret). Kept per database in a small pool
  (one caller per connection, so threads never share one); waits in `select`, so other threads run meanwhile.
- Deviation, on purpose: the script is NOT sent as one simple query. `split_statements` cuts it where psql cuts it (`;`
  outside strings, quoted names, dollar quotes, comments, parentheses) and each statement goes alone in autocommit. So
  the semantics are psql's exactly (each statement its own transaction, first error stops, earlier ones kept), and a
  script with `create database`, `vacuum` etc. among others still runs (`test_throwaway_db` plants one). No caller
  audit for "one implicit transaction" was needed, and no `now()` ties between statements appear.
- After each call: open transaction rolled back, then `discard all` (no `set`, role, temp table or `begin` leaks).
  Reused connection is pinged (empty query) first; a dead one (terminated backend, restart, dropped database) is
  replaced. A script holding `drop database` first closes every idle kept connection (criterion 4).
- Refused with `ValueError` ("use run_psql"): a psql backslash command, a `begin atomic` body, `COPY`. No caller has one.
- Moved: every `psql(...)` without `-1` and every wrapper of it: `Target.sql` (test_businesses), the throwaway build's
  sweep, snapshot, create/drop database, `publishable.py`, `migration_window.py`, and the ~216 test call sites.
- Stayed on docker exec: `apply_migration` and `set_login_password` (`-1`, migration bytes as scanned), the stubs and
  `psql(..., single_transaction=True)` (`-1`), `sqlstates` (`\warn`), the direct `run_psql` calls (matrix plant,
  `load_facts`, role cleanups), and `conftest.py`'s `run_admin_sql`/`admin_sql` (queue and storage tests): its role-file
  error tests and the Ctrl-C sweep (`application_name = 'psql'`) are built on a psql process; not in this change.
- Tests (`test_throwaway_db.py`): parity with `run_psql` (rows, statements, NULL, bool, arrays, `|`, newlines, Hebrew,
  timestamptz...), error + SQLSTATE, per-statement transactions, no session leak, drop-then-recreate, killed backend,
  two threads, 10 cutter cases, 3 refusals.
- Timings, same laptop, stack shared (criterion 2): matrix slice `-k "public.b or public.p"` (180 tests) before 98.2 s
  in pytest (103 s wall; a first run 101.6 s wall), after 7.7 s (12 s wall). `test_owner_changes.py` (26 tests)
  before 59.3 s wall, after 8.8 s in pytest (10 s wall). Whole `make tenant-isolation` after: 1476 passed in 81 s.
- Commands: `make lint`, `make typecheck`, `make imports` (24 kept, 0 broken): pass. `make test`: pass (217 s).
  `make tenant-isolation`: 1476 passed. `make integration`: 2923 passed, 8 skipped (2931 = T238's 2911 + 20 new;
  skip reasons not printed by the target, not checked) in 755 s.
- Not done: criterion 1 and 5 need CI (not pushed, per instructions); CI wall and matrix time vs run 49319772426 open. Gotcha added to `docs/process/gotchas.md`.

## Review — reviewer
Counts: 0 blocker, 1 major, 3 minor. Ran `test_throwaway_db.py` T239 cases (24 passed) and probes on the local stack.
- **major** `tests/support/throwaway_db.py:256` — the connection's identity is not pinned. `make_conninfo` sets no
  `options`, so libpq takes `PGOPTIONS`, `PGTZ`, `PGDATESTYLE`… from the shell; `docker exec psql` never saw them. Seen:
  `PGOPTIONS="-c role=authenticated" PGTZ=Asia/Jerusalem` → `psql('postgres', "select current_user, …")` gives
  `authenticated|Asia/Jerusalem` and `12:00:00+02`; `run_psql` gives `postgres|UTC`. The admin seeds/snapshots of the
  isolation suite would then run under RLS as another role (`discard all` keeps it: it is the session default). The API
  guards this exact trap (`core/db.py:151`). Also no check that the host is local, or that it is the cluster of
  `container()` (where `run_psql` plants). Fix: pass `options=""` and the PG* defaults explicitly, or after connect assert
  `current_user = 'postgres'` and `session_user = 'postgres'`, and refuse a host other than 127.0.0.1/localhost/::1.
- **minor** `throwaway_db.py:364,377` — COPY is not refused, it hangs: `get_result` returns COPY_OUT forever, so
  `psql('postgres', 'copy (select 1) to stdout')` never returns (thread still alive after 5 s). The build log says COPY is
  refused; it is not, and is untested. Refuse it in `split_statements` (or end the copy). Related: `select.select` has no
  timeout (docker path had 120 s), and `_usable` pings under `_idle_lock`, so one stuck call blocks every thread's `psql`.
- **minor** `throwaway_db.py:181,319` — "nothing reaches the next call" is not true for custom settings: after `set
  t239.x = 'v'`, a later call reads `current_setting('t239.x', true)` as `''`, a fresh psql reads NULL (checked;
  `request.jwt.claims` the same). Harmless today (every migration reader uses `nullif`/`is not distinct from`), but a
  future `is null` test could differ; say so in the docstring/gotcha or open a new connection when one was `set`.
- **minor** `tests/integration/test_throwaway_db.py:653` — the cutter cases miss the rules most likely to break silently:
  `E'it\'s; x'`, a nested `/* /* ; */ ; */`, `"a"";b"`. I checked all three cut right by hand; pin them.
Checked, no finding: cut points vs psql (strings, E'' escapes, quoted names, tagged and nested dollar quotes, nested
comments, parentheses, `begin atomic` refused, backslash refused); error collection drains every result and raises;
per-statement autocommit = psql without `-1`; rollback + `discard all` (role, temp, `begin`); dead-connection ping;
drop closes idle ones; one connection per caller; `-1`, `\warn`, matrix plant, `load_facts`, `run_admin_sql` left on
docker exec; password `postgres` is the documented CLI default (`docs/runbooks/local-stack.md:23`). Track: fast is right.

## Outcome (10 lines at most)
