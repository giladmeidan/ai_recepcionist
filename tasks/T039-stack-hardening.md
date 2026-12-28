---
id: T039
title: Stack hardening as `supabase_admin`
group: phase-0
track:
tags: security
depends: T020 (done, pull request #29)
touches:
status: done
lane:
branch: task/T039-stack-hardening
pr: 32
done: 2026-11-28
waits:
spend:
---
# T039 — Stack hardening as `supabase_admin`: the JWT secret setting, `supabase_admin`'s default grants, the `db` health line

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | `security` |
| Depends on | T020 (done, pull request #29) |
| Branch | `task/T039-stack-hardening` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

After `make up`, no database role can read a JWT secret from SQL. The database-wide setting
`app.settings.jwt_secret` is gone, and `supabase_admin`'s default privileges in `public` grant
nothing to `anon`, `authenticated` or `service_role`. `make status` has a `db` line that proves
both, and two integration tests pin them in `make verify`.

Why this matters for Phase 0: the exit criterion "the tenant-isolation suite proves user B cannot
read or change business A's rows" and invariant 3 (no user path bypasses RLS) both need the
`service_role` path to be closed.
- On a fresh volume (CI, a new machine, any wipe) the setting holds the per-machine JWT secret.
  That secret is itself an HS256 `service_role` signing key (T020 crit 9, review R4 and S8).
- So any SQL that runs as `aibos_api`, for example an injection in the API, could read it and
  become Auth admin.

This is T020's size split: S3 and S10, its criteria 10 and 11, and the `db` line. The statements
worked in commit c00e169.

### Hard rules for this task

- **Files.** The task owns `scripts/stack.sh` and `tests/integration/test_stack_surface.py` (new
  tests go there; a new file in `tests/integration` only if the builder shows it is simpler). It
  may also touch these docs: `docs/references/supabase-local.md`, `docs/runbooks/local-stack.md`
  and this task file. Do **not** touch:
  - `supabase/migrations`, `supabase/config.jsonc`
  - `apps/web`, `apps/api/src/aibos_api/modules/identity`, `apps/api/src/aibos_api/core/db.py`
    (T008 is being built in parallel)
  - `tests/integration/conftest.py`, `Makefile`, `.github/`
  - `docs/decisions` (see Open question 3)

  If the design needs any of these, stop and raise it as an open question.
- **The shared stack** (project `ai_recepcionist`):
  - Never run `make down`. Never restart it. Never run `supabase start`, `supabase stop` or
    `db reset` in a checkout whose `project_id` is `ai_recepcionist`.
  - **Never run `make up` from this branch against it**: that would apply the change. Applying it
    is the orchestrator's step (Apply plan, below).
  - Never run `ALTER DATABASE`, `ALTER DEFAULT PRIVILEGES`, `GRANT`, `CREATE ROLE` or any DDL
    against it. Never grant anything to `aibos_api`.
  - Read-only `SELECT`s through `docker exec … psql` and `make status` are fine.
- **The probe stack** (Test plan) is where state changes are proved. It uses its own
  `project_id`. Check that `project_id` before every `start`, `stop` or teardown. Any role it
  needs is a throwaway with a unique name (`t039_<hex>`), dropped afterwards. On the shared
  stack, the only allowed DDL is a `begin; … rollback;` block in the [post] step of criterion 6.
- **Never print a value** from `~/.config/aibos/` or the probe's secrets directory. Not in the
  build log, evidence, CI logs or test failure messages. Compare with `match`/`differ`, or count
  with `grep -cFf <mode-600 scratch file>`. Test assertions compare booleans and counts, never
  the setting's value.
- **Do not restore** the parts of c00e169 that T020 removed: the `postgres` password in
  `harden_db`, `AIBOS_STACK_DB_PASSWORD`, and the `test_auth_context.py` change.
- **Task session rules** (`docs/process/workflow.md`, "One orchestrator, several task sessions"):
  no merging, no bringing `main` in, no edits to `tasks/BOARD.md` or `HANDOFF.md`. Follow-up rows
  and handoff lines go in the Outcome draft.
- Real Claude API calls: none.

### Facts established while planning (2026-11-28, read-only, shared stack, CLI 3.4.0, Postgres 17.12)

- **P1. The shared stack holds no live secret in the setting today.**
  - `pg_db_role_setting` has `app.settings.jwt_secret` and `app.settings.jwt_exp` for database
    `postgres` (`setrole = 0`).
  - The value is 55 characters and does not match `^[0-9a-f]{64}$`, while the per-machine
    `AIBOS_STACK_JWT_SECRET` is 64 hex characters. So it is the CLI's old public default (T020 F5:
    an old volume keeps it), not the per-machine secret.
  - The urgency is fresh volumes. T020's fix pass (R8) found the setting equal to the per-machine
    secret on a fresh probe volume.
- **P2. How the CLI writes the setting.**
  - The db container's start command writes `/etc/postgresql.schema.sql` at every start. That file
    holds `ALTER DATABASE postgres SET "app.settings.jwt_secret" TO :'jwt_secret'`, a psql
    variable taken from the container's `JWT_SECRET`, plus the role passwords.
  - `/docker-entrypoint-initdb.d/migrate.sh` runs that file as `supabase_admin`, **only at initdb**.
    Later starts log "Database directory appears to contain a database; Skipping initialization".
  - So a `RESET` survives restarts on the same volume.
  - `migrate.sh` ends with `select extensions.pg_stat_statements_reset()`, so the init statements
    should not stay in `pg_stat_statements`.
  - Not checked: whether the init's `ALTER DATABASE … TO '<value>'` line, with the value filled
    in, reaches the first container's log on a fresh volume (`log_statement = ddl` comes from
    `/etc/postgresql/postgresql.conf`). The builder checks this (E2).
- **P3. Nothing reads the setting.**
  - No function and no view in the database mentions `app.settings` (`pg_proc.prosrc`,
    `pg_views.definition`: 0).
  - The Auth container's environment has no `app.settings`.
- **P4. Who can change it.**
  - `postgres` is not a superuser, but it owns database `postgres`.
  - `has_parameter_privilege('postgres', p, 'SET')` is `f` for `app.settings.jwt_secret`,
    `log_statement` and `pg_stat_statements.track_utility`. T020 found that `postgres` gets
    "permission denied to set parameter" on the `RESET` (F6).
  - `supabase_admin` is a superuser with login. `pg_hba` has `local all supabase_admin trust`.
  - `docker exec -i supabase_db_ai_recepcionist psql -U supabase_admin -d postgres -X -tA`, with
    SQL on stdin, connects (`current_user` `supabase_admin`, `is_superuser` `on`; only a SELECT
    was run).
- **P5. Correction to the request.** Main's password step (`ensure_app_role`) runs as
  `psql -U postgres` with `\password`, not as `supabase_admin`. The `supabase_admin` socket pattern
  to reuse is c00e169's `harden_db`: `docker exec -i "$DB_CONTAINER" psql -U supabase_admin -d
  postgres -X -q -v ON_ERROR_STOP=1`, with SQL in `$RUN_IN` and the call through `run_to`.
- **P6. `pg_default_acl` on the shared stack.**
  - `supabase_admin`'s rows in `public` for `r` (tables), `S` (sequences) and `f` (functions)
    grant to `postgres`, `anon`, `authenticated` and `service_role`.
  - The same pattern is in `graphql`, `graphql_public` and `supabase_functions`. They are out of
    scope (Open question 2).
  - `postgres`'s own rows in `public` are clean (T006). Its rows in `storage` grant to the Data
    API roles; those are Supabase's own, out of scope.
- **P7. Logging.**
  - `log_statement = ddl`, `log_min_duration_statement = -1`, `pgaudit.log = none`,
    `auto_explain.log_min_duration = 10000`.
  - `pg_stat_statements.track_utility = on`, `save = on`, `track = top`.
  - `aibos_api` is not a member of `pg_read_all_stats`.
  - `aibos_api` can `SELECT` from `pg_db_role_setting` and `pg_default_acl`.
- **P8. When a change takes effect.** PostgreSQL 17 `ALTER DATABASE`: "Whenever a new session is
  subsequently started in that database, the specified value becomes the session default value"
  (https://www.postgresql.org/docs/17/sql-alterdatabase.html, read 2026-11-28).
  - So the `RESET` is live for new sessions with no restart. Sessions that are already open
    (pooled API or worker connections) keep the value until they reconnect.
  - `ALTER DEFAULT PRIVILEGES` changes only objects created afterwards.
  - Only the `SET TABLESPACE` form of `ALTER DATABASE` is barred from a transaction block.

### Design

**D1. The `db` health line** (both `status` and `up`, checks only):
- Runs as `postgres` over the container's socket, with SQL on stdin (`$RUN_IN`) and `run_to`, as
  in c00e169.
- Prints two counts, never a value:
  - (a) rows of `pg_db_role_setting`, any role and any database, with an entry
    `app.settings.jwt_secret=…`
    (`select count(*) from pg_db_role_setting, unnest(setconfig) c where c like
    'app.settings.jwt_secret=%'`);
  - (b) `aclexplode` entries of `supabase_admin`'s `pg_default_acl` rows in `public` whose grantee
    is `anon`, `authenticated` or `service_role`.

  Use `aclexplode`, as `tests/integration/test_auth_context.py` does, not c00e169's text regex.
- `ok db` when both are 0. Otherwise `FAIL db` names which part is there and says that `make up`
  removes it with no restart. A failing query gives `FAIL db … the check query failed`.
- `final_line` gets a case for `db`. Do not print the generic "Try again in a few seconds … make
  down && make up" for it:
  - in `status`, say "Run: make up (no restart needed)";
  - in `up`, when the fix did not take, point to the runbook.

**D2. The fix, `harden_db`** (only in `up`):
- One `psql -U supabase_admin` session over the container's socket. Fixed SQL on stdin,
  `ON_ERROR_STOP=1`, and one `begin; … commit;` if Postgres accepts it (P8; record it):
  - `alter database postgres reset "app.settings.jwt_secret";`
  - `alter default privileges for role supabase_admin in schema public revoke all on tables from
    anon, authenticated, service_role;` and the same for `sequences` and `functions`.
- `app.settings.jwt_exp` stays. `postgres`'s entries in `supabase_admin`'s rows stay.
- On failure: `STACK: fail - could not …`, exit 1, and `.env` and `supabase/.env.local` unchanged.
- No statement holds a value, so no logging guard is needed. Rejected (heavier): the CLI's
  `SET LOCAL log_statement = 'none'` and the other guards that T020 D6 described. They hide
  nothing secret here, and they would remove a superuser change from the Postgres log.
- Rejected:
  - A migration: `postgres` cannot do either statement (P4).
  - The global `for role supabase_admin revoke execute on functions from public`: it would change
    Supabase's own future internal functions (T020 D6). It stays a residual.
  - Covering other schemas: not in the row (Open question 2).

**D3. `cmd_up` flow**, as in c00e169 `cmd_up`:
- A running stack whose **only** failing line is `db` counts as "already running": no restart,
  `[ "$UNHEALTHY" = db ]`. Without this, today's code would take the "every container runs but a
  check failed" branch and exit 1 with nothing fixed.
- After the start-or-skip step, run the report:
  - when `UNHEALTHY` is exactly `db`, run `harden_db`, then report again;
  - `ensure_app_role`, `write_cli_env` and `sync_env` still run only when `UNHEALTHY` is empty.
- When any other line fails, `harden_db` does not run. This keeps T020's promise (crit 16) that
  `make up` on a stack failing other checks changes nothing.
- `make status` never runs `harden_db`.

**D4. Tests.** Two read-only integration tests in `tests/integration/test_stack_surface.py`
(Test plan). Update its module docstring, which still says the two database checks are "in the
follow-up row".

**D5. Docs.**
- `docs/references/supabase-local.md`:
  - F6: the statements now run in `make up` (T039).
  - F5: a fresh volume stores the per-machine secret in the setting.
  - A dated T039 block with E1–E4.
  - The residuals: other schemas, PUBLIC EXECUTE, and E2 if it holds.
- `docs/runbooks/local-stack.md`: the `db` line (what it checks, that `make up` fixes it with no
  restart, that open sessions keep the old value until they reconnect), and one line in "What is
  protected".

**Size.**
- `stack.sh` about 50 changed lines: the check SQL, the `db` line, `harden_db`, `cmd_up` and
  `final_line`.
- Tests about 50 lines, docs about 40.
- Well under 400.

**ADR.** None. This is local dev tooling and reversible (Apply plan, rollback). The hosted-parity
note in `supabase-local.md` already covers M4.

### Facts to establish first (on the probe, before most of the code)

Record each in `docs/references/supabase-local.md` with the date. If one breaks the design, stop
and report to the orchestrator.

- **E1.** On a fresh probe volume, started by main's code, the setting is present and equals the
  probe's per-machine `AIBOS_STACK_JWT_SECRET` (print `match`/`differ`). It is readable as
  `aibos_api`: a boolean, not the value.
- **E2.** On that fresh volume, the first db container's log and `pg_stat_statements` either do
  or do not contain the per-machine JWT secret from the CLI's init:
  `docker logs supabase_db_aibos_t039_probe 2>&1 | grep -cFf "$SCRATCH/jwt"`, and
  `select query from extensions.pg_stat_statements` piped through the same `grep -cFf`. This is
  evidence, not a pass/fail. A hit is a CLI residual that T039 cannot scrub. The container log is
  gone after the next `make down`, and anyone who can read it can also `docker exec … env`.
  Record it, and add a runbook line.
- **E3.** The `RESET` as `supabase_admin` is live with no restart:
  - a new `aibos_api` session sees no setting;
  - a session opened before the `RESET` still sees it until it reconnects;
  - a second `RESET` and the revokes run again without an error;
  - whether `begin; … commit;` around them is accepted.
- **E4.** The `harden_db` lines in the Postgres log and in `pg_stat_statements` hold no
  per-machine value (`grep -cFf` of all five values, from the start of the run).

### In scope

- D1–D5: the `db` line, `harden_db`, the `cmd_up` and `final_line` changes, 2 integration tests,
  and the two docs.
- Proof on a probe stack (fresh volume) and in the pull request's CI run. The [now] read-only
  checks on the shared stack. The [post] checks after the orchestrator's Apply plan.

### Out of scope

- `supabase_admin`'s default grants in `graphql`, `graphql_public` and `supabase_functions`. The
  `supabase_functions` tables are T041. The others: Open question 2.
- PUBLIC's built-in EXECUTE on functions that `supabase_admin` creates. It is a residual (T020
  D6).
- A per-machine `postgres` password, and `supabase_admin` accepting `postgres` from the host
  (T040).
- `test_identity.py`'s skipped HS256-with-the-real-secret test (T042).
- Scrubbing any CLI init log line (E2) and the `JWT_SECRET` in the db container's environment
  (T020 residual).
- Removing `app.settings.jwt_exp`.
- Any restart of the shared stack, any migration, `supabase/config.jsonc`, `Makefile`,
  `.github/`, `apps/*`, `core/*`, `conftest.py`, `docs/decisions`, `README.md`, `.env.example`,
  `tasks/BOARD.md`, `HANDOFF.md`.

### Acceptance criteria

Conventions:
- `DB` = `docker exec -i supabase_db_<project_id> psql -U postgres -d postgres -X -tA`, and
  `DBA` = the same with `-U supabase_admin`, SQL on stdin.
- `$SCRATCH` = the session scratchpad. `$VALS` = a mode-600 scratch file holding the probe's (or,
  for [post], this machine's) per-machine values, one per line.
- `ACL` = `select pg_get_userbyid(defaclrole), defaclnamespace::regnamespace, defaclobjtype,
  defaclacl::text from pg_default_acl order by 1, 2, 3`.
- `IDS` = `docker ps -q --filter name=_<project_id> | sort | shasum`.

Where each criterion is proved:
- **[now]**: today's shared stack, read-only;
- **[pre]**: the probe and/or the pull request's CI run;
- **[post]**: the shared stack after the Apply plan.

1. **[now] It bites, read-only.** On the shared stack, from this branch:
   - `make status` prints `FAIL db`, naming both the JWT secret setting and the default grants,
     and says `make up` fixes it with no restart. It ends `STACK: unhealthy` and exits 1.
   - `uv run --locked --all-packages pytest tests/integration/test_stack_surface.py -k
     "jwt_secret or supabase_admin"` fails both new tests, each with its own message, and neither
     message holds a value (`grep -cFf $VALS` on the output: 0).
   - Before and after: `ACL | shasum` and `select setconfig from pg_db_role_setting` piped through
     `shasum` are identical (only hashes are printed), and so is `IDS`.
2. **[pre] Fresh volume, fixed in one `make up`.** On the probe, first started by main's code (E1
   recorded), one `make up` from this branch:
   - prints `ok db` and ends `STACK: up`, exit 0;
   - starts and stops nothing: `IDS` is the same before and after;
   - as `aibos_api` through the probe's `DATABASE_URL`, `current_setting('app.settings.jwt_secret',
     true)` is NULL or empty, and the `pg_db_role_setting` count from D1(a) is 0;
   - `supabase_admin`'s `public` rows (`r`, `S`, `f`) have no `anon`, `authenticated` or
     `service_role` entry and still have their `postgres` entry;
   - every other `ACL` row is identical to before (`diff` of the rows without `supabase_admin` in
     `public`);
   - `app.settings.jwt_exp` is still set.
3. **[pre] Idempotent and quiet.** A second `make up`:
   - prints `ok db` and exits 0, with `IDS` and `ACL` unchanged;
   - `harden_db` does not run: the count of `statement: alter database` and
     `alter default privileges` lines in the probe's db log is the same before and after.
4. **[pre] It comes back, `status` reports it, `up` removes it.** On the probe, as `DBA`:
   - run `alter database postgres set "app.settings.jwt_secret" to 'x'`, then `make status`:
     `FAIL db` (setting), `STACK: unhealthy`, exit 1, and the setting is still there after it;
   - one `make up`: `ok db`, exit 0, and `IDS` unchanged;
   - the same with `alter default privileges for role supabase_admin in schema public grant select
     on tables to anon` (`FAIL db` naming the grants, then fixed by `make up`).
5. **[pre] Unhappy paths, each leaving `.env` and `supabase/.env.local` byte-identical (`cmp`).**
   - (a) **Gate.** The setting is put back as in criterion 4, and `make up` runs with
     `AIBOS_SECRETS_DIR` pointing at a copy whose `AIBOS_STACK_SECRET_KEY` is a different valid
     value. It prints `FAIL storage` and `FAIL db` and ends `STACK: unhealthy`, exit 1. The
     setting is still there (`harden_db` did not run), and `IDS` is unchanged.
   - (b) **Fix fails.** A scratch copy of `stack.sh`, never committed, has `-U supabase_admin`
     replaced by a role that does not exist. It ends `STACK: fail - could not …`, exit 1.
   - (c) **Check fails.** The same kind of copy with a broken check query prints `FAIL db … the
     check query failed`.
6. **[pre, post] Live effect on new objects, in a transaction that is rolled back.** As `DBA`,
   inside `begin; … rollback;`, create `public.t039_<hex>` (a table), a sequence and a function:
   - `has_table_privilege` and `has_sequence_privilege` are `f` for `anon`, `authenticated` and
     `service_role`, and `t` for `postgres`;
   - the function's `proacl` has no entry for the three roles;
   - record `has_function_privilege('anon', …, 'execute')`, expected `t` through PUBLIC's built-in
     grant, as the residual;
   - after the rollback, `select count(*) from pg_class where relname like 't039_%'` and the
     same in `pg_proc` are 0.
7. **[pre] Nothing sensitive is recorded.**
   - `make up 2>&1 | grep -cFf $VALS`: 0, on the probe and in CI's `make up` step.
   - The probe db log from just before the first T039 `make up` (`docker logs --since <stamp>`)
     piped through `grep -cFf $VALS`: 0. `select query from extensions.pg_stat_statements` piped
     through `grep -cFf $VALS`: 0 (E4).
   - Code reading: SQL reaches psql only on stdin, and no statement holds a value.
   - E2's result is recorded either way.
8. **[pre] Tests.**
   - The two new tests pass on the hardened probe and in CI.
   - They are read-only: no `admin_sql`, no DDL, no `grant`, no role created (code reading).
   - They connect as `aibos_api`: the test asserts `current_user`.
   - Their assertion messages hold no value: they compare booleans and counts only.
9. **[pre] The gate.** On the probe, `make verify` prints `RESULT: pass`. In the pull request's
   CI run (a fresh volume, fresh secrets), `make setup`, `make up` and `make verify` pass, and the
   `make up` log shows `ok db`. A `SKIP` line (tenant isolation T009, LLM replay T104) is not a
   pass for its stage.
10. **[post] On the shared stack, after the Apply plan.**
    - The Apply plan's `make up` prints `ok db` and `STACK: up`, and `IDS` is unchanged: no
      restart.
    - Criterion 2's database checks hold.
    - Criterion 6 passes.
    - `make verify` from this worktree prints `RESULT: pass`.
    - The API's `/health` reports database `ok`.
    - `make status` from the main checkout (pre-T039 code) still ends `STACK: up`.
11. **Scope.**
    - `git diff --stat origin/main...` lists only `scripts/stack.sh`,
      `tests/integration/test_stack_surface.py` (or a new `tests/integration` file),
      `docs/references/supabase-local.md`, `docs/runbooks/local-stack.md` and this task file.
    - It has no migration, config, `conftest.py`, `apps/`, `Makefile` or `.github/` change.
    - About 250 changed lines or fewer.
12. **Docs.** `supabase-local.md` has E1–E4 with the date and the corrected F5 and F6 lines. The
    runbook describes the `db` line, says no restart is needed, and says open sessions keep the old
    value until they reconnect.

### Files likely touched

- `scripts/stack.sh`
- `tests/integration/test_stack_surface.py`
- `docs/references/supabase-local.md`
- `docs/runbooks/local-stack.md`
- `tasks/T039-stack-hardening.md` (Build log)

Overlap: T008, running in parallel, owns `supabase/migrations`, `modules/identity`, `core/db.py`
and its own tests. There is no shared path. T008's objects are created by `postgres`, so the
`supabase_admin` revoke does not affect them.

### Test plan

- **Integration** (`make integration`, part of `make verify`), in
  `tests/integration/test_stack_surface.py`. Read-only, through the `engine` fixture (the
  `aibos_api` login, exactly as the API connects), with fixtures from `conftest.py` only:
  1. `test_the_jwt_secret_is_not_readable_from_sql`:
     - `current_user` is `aibos_api`;
     - `coalesce(current_setting('app.settings.jwt_secret', true), '') <> ''` is false;
     - the `pg_db_role_setting` count from D1(a) is 0, so no role-level or database-level copy is
       left.

     The engine is new per test, so its connection is new and sees the current database setting.
  2. `test_supabase_admin_defaults_grant_nothing_to_the_data_api_roles`:
     - `aclexplode` over `pg_default_acl` where `defaclrole = 'supabase_admin'::regrole` and
       `defaclnamespace = 'public'::regnamespace`: no grantee in (`anon`, `authenticated`,
       `service_role`);
     - `postgres` is still a grantee for each of `r`, `S` and `f`, which catches a revoke that is
       too broad.

  Messages name the fix ("run make up") and hold no value. Both must fail on today's shared stack
  (criterion 1).
  - Rejected: an automated version of criterion 6 (rolled-back DDL as `supabase_admin`). It would
    add a superuser path to the test suite, and the catalog check is exact for what new objects
    get. Criterion 6 is proved by hand on the probe and once on the shared stack.
- **Probe stack (fresh volume).** T020's recipe (`tasks/T020-stack-access.md`, Test plan, "Probe
  stack"):
  1. Run `git archive origin/main | tar -x -C "$SCRATCH/probe"`. In the copy only, set
     `project_id` to `aibos_t039_probe` and shift every port into 55320–55329. Use
     `AIBOS_SECRETS_DIR="$SCRATCH/probe-secrets"`, then `make setup` and `make up` there. This
     gives a fresh volume on main's code. Record E1 and E2.
  2. Copy this branch's `scripts/stack.sh` (and tests) into the probe copy. Run criteria 2–9 and
     E3–E4 there, with `make verify` last.
  3. Teardown: `pnpm exec supabase --agent no stop --no-backup` **in the probe copy only**, after
     checking its `project_id`. Then remove the `aibos_t039_probe` volumes and network by name.

  Budget: about 1 GB RAM and a few minutes. It runs next to the shared stack, which it never
  touches.
- **CI.** The pull request's run is the second fresh-volume proof: `make up` must show `ok db`, and
  the new tests run in `make verify`.
- **Script harness.** Criterion 5 (b) and (c) use scratch copies of `stack.sh` against the probe.
  Nothing is committed.
- Unit, contract, replay, e2e, eval: not affected.

### Apply plan (for the orchestrator; no restart and no window needed)

After review, the fix pass and the [pre] proof:
1. Run `make up` once from the T039 worktree. On the running shared stack it takes the "already
   running" path (the only failing line is `db`), runs `harden_db` and reports `ok db`. It starts
   or stops nothing.
2. Then the verifier runs the [post] criterion 10.

Effects on other worktrees:
- Nothing to do. Pooled sessions that are already open keep the setting's old value (the CLI's
  public default, P1) until they reconnect. That is harmless, because nothing trusts that value
  since T020.
- A pre-T039 checkout's `make up` does not undo the change. Only a new volume brings the setting
  back, and the next T039 `make up` removes it again.

Rollback, if ever needed:
- As `DBA`, `alter default privileges for role supabase_admin in schema public grant all on
  tables, sequences, functions` (one statement per object type) `to anon, authenticated,
  service_role`.
- The setting does not need to come back: nothing reads it (P3).

### Review panel

- `reviewer`: always. Checks the brief is met, the scope (allowed files only, no c00e169 password
  parts), POSIX sh correctness, the `cmd_up` gate and idempotency, and simplicity.
- `security-reviewer`: required by the `security` tag. Checks the superuser session in
  `stack.sh` (fixed statements only, socket only, never in `.env` or API code), that no value
  reaches argv, logs or `pg_stat_statements`, the E2 residual, the completeness of the revoke, and
  the residuals named in Out of scope.
- `qa-reviewer`: required by the `security` tag, and the task adds tests to the `integration`
  stage. Checks that each criterion and unhappy path has a command or test that would fail, the
  [now] proof that the tests bite, and that the tests are read-only and do not leak values.

### Risks and invariants at stake

- **Invariant 3** (no user path bypasses RLS). A readable HS256 `service_role` key makes any SQL
  injection an RLS bypass. The new test is the guard.
- **Superuser in `stack.sh`.** `supabase_admin` runs only over the container's socket, only for
  the fixed `harden_db` statements, and never from `.env`, the API or tests.
- **Breaking `make up` for every worktree.** A wrong `cmd_up` change could restart a running
  stack, or refuse to sync `.env`. Criteria 2, 3 and 5(a) pin "no restart" (`IDS`), and the D3
  gate.
- **A revoke that is too broad**, removing `postgres`'s defaults, would break migrations that use
  objects `supabase_admin` creates. The test asserts that `postgres` keeps its entries.
- **A value leak** through a test failure message, the check query or the log. Booleans and counts
  only, and `grep -cFf` checks.
- **Pooled sessions** keep the old value until they reconnect (P8). Harmless on the shared stack
  (P1). On a new machine nothing is connected before `make up` finishes.
- **Hosted parity (M4).** None of this can be done on hosted (`supabase-local.md`, hosted-parity
  note). `.claude/rules/database.md` stays the rule there.

### Read first

- `CLAUDE.md`. `docs/architecture/overview.md` §6. `docs/process/workflow.md` (the review panel,
  "One orchestrator, several task sessions", reading `scripts/` diffs before a merge).
  `docs/process/testing.md`.
- `tasks/T020-stack-access.md`:
  - Design D6 and D7 (the `db` line);
  - "Facts to establish first";
  - criteria 10, 11 and 16, the Test plan (probe recipe) and the Restart plan;
  - Build log decisions 1–3;
  - Review: R4, R8, S2, S8 and S10;
  - the Outcome.
- `git show c00e169 -- scripts/stack.sh tests/integration/test_stack_surface.py`. Take
  `DB_CHECK_SQL`, the `db` line, `harden_db` (without its `postgres`-password part) and `cmd_up`.
- `scripts/stack.sh` on this branch (all of it), `tests/integration/test_stack_surface.py`,
  `tests/integration/conftest.py` (`engine`, `settings`, `run_admin_sql`), and
  `tests/integration/test_auth_context.py` around the `pg_default_acl` checks (the `aclexplode`
  pattern).
- `docs/references/supabase-local.md` (F5, F6, F10 and the hosted-parity note),
  `docs/runbooks/local-stack.md`, `.claude/rules/database.md`.
- PostgreSQL 17: `ALTER DATABASE` (SET/RESET, session start), `ALTER DEFAULT PRIVILEGES`,
  `aclexplode`, `pg_db_role_setting`.

### Open questions

Work can start once the owner approves the brief. None of these blocks the build.

1. **(Orchestrator)** May `make up` from the T039 worktree be run against the shared stack before
   the merge (the Apply plan)? It changes the shared database live, with no restart. Default: yes,
   once, by the orchestrator or the verifier, after review and the probe proof.
2. **(Owner)** What to do about `supabase_admin`'s default grants to `anon`, `authenticated` and
   `service_role` in `graphql` and `graphql_public` (P6)? They are reachable only through
   PostgREST, which is off. Default: record them as a residual in `supabase-local.md`, with no
   follow-up row. `supabase_functions` is already T041.
   *Corrected premise (T039 review S1, fix pass): they are not reachable only through PostgREST.
   `aibos_api` can `SET ROLE authenticated` (ADR-017) and use them from SQL. Owner re-confirmed
   2026-11-28: residual kept with corrected wording; T041 widened.*
3. **(Orchestrator)** Two docs that T039 may not edit become stale:
   - ADR-017 Decision 4 ("Defaults owned by `supabase_admin` stay as they are until T020");
   - `docs/references/rls-from-fastapi.md` line 42 ("Defaults owned by `supabase_admin` are
     separate rows and unchanged").

   Default: the orchestrator allows two one-line dated edits in this pull request, or makes a
   docs pull request.
4. **(Owner, only if E2 is positive)** Is it acceptable that the CLI's init writes the per-machine
   JWT secret into the first db container's log on a fresh volume? The log is gone at the next
   `make down`, and the same trust boundary already exposes `docker exec … env`. Default: accept
   it, and record it in the runbook and the references.

### Owner approval

Needed: yes, because the task is tagged `security`.

The owner approves:
1. This brief.
2. `make up` opening a `supabase_admin` (superuser) session over the db container's socket for
   two fixed statement groups, and only when the `db` line is the only failure.
3. Changing the shared database live, with no restart, through the Apply plan (Open question 1).
4. The residuals:
   - PUBLIC EXECUTE on functions created by `supabase_admin`;
   - the defaults in `graphql` and `graphql_public` (Open question 2);
   - E2, if it holds (Open question 4).

· Given on: 2026-11-28, by the owner in the orchestrator session, relayed by the orchestrator.
The owner's answers were:
- (1): "Approve (Recommended)".
- (2) and (3): "Yes to both (Recommended)".
- (4): "Accept, record them (Recommended)". The residuals are recorded in this file, with no
  board rows.
- (4), residual (2), re-decided after review S1 (the defaults in `graphql`, `graphql_public` and
  `supabase_functions` are reachable by SQL as `aibos_api` through `SET ROLE authenticated`, not only
  through PostgREST): "Residual + widen T041 (Recommended)". Owner re-confirmed 2026-11-28: residual
  kept with corrected wording; T041 widened. `harden_db` is not extended.

The orchestrator's answers to the open questions (2026-11-28):
- **Q1.** Yes, but **the orchestrator** runs the Apply plan on the shared stack, not the builder
  or the verifier. It does so in a window right before the merge, so it does not overlap T008's
  or T033's test runs. The builder writes the exact commands for the Apply plan and the [post]
  checks (criteria 6 and 10) in the Build log. Everything else is proved on the probe stack. The
  probe:
  - must not reuse the shared stack's ports, containers or volumes;
  - must leave the shared stack's `make status` untouched;
  - must be removed afterwards.
- **Q3.** Allowed, as two one-line edits:
  - one dated line added to ADR-017's **Status** line, with no Decision text edited;
  - one dated line in `docs/references/rls-from-fastapi.md`.

  T008 adds lines in the same places. Keep these as separate lines; the orchestrator resolves
  the conflict at merge. This is the only `docs/decisions` change allowed.

---

## Build log — written by `builder`

### What was built

Commit 20632b9 (175 changed lines outside this file).
- `scripts/stack.sh`: `DB_CHECK_SQL` and the `db` health line (two counts, never a value: settings
  holding `app.settings.jwt_secret`, and `aclexplode` entries of `supabase_admin`'s `public` default ACL rows
  for the three roles); `harden_db` (one `psql -U supabase_admin` session over the container's socket, SQL on
  stdin, `begin; reset; 3 x revoke; commit;`, `ON_ERROR_STOP=1`); `cmd_up` treats "only `db` fails" as
  already running, runs `harden_db` then reports again, and runs it on no other failure; `final_line` has a
  `db` case ("Run: make up (no restart needed)" in `status`, a runbook pointer after a fix that did not
  take). `status` never fixes anything.
- `tests/integration/test_stack_surface.py`: `test_the_jwt_secret_is_not_readable_from_sql` and
  `test_supabase_admin_defaults_grant_nothing_to_the_data_api_roles`. Both connect through the `engine`
  fixture as `aibos_api` (asserted), read only, booleans and counts only. Docstring updated.
- Docs: `supabase-local.md` (F5, F6 corrected, a dated T039 block with E1-E4 and residuals),
  `local-stack.md` (the `db` line section, one "Closed (T039)" bullet), and the two allowed one-liners:
  a separate paragraph after ADR-017's Status paragraph, and a separate bullet after the line in
  `rls-from-fastapi.md`.

### Decisions and deviations from the brief

1. **E4 corrects the brief's rationale.** `supabase_admin` has the role setting `log_statement=none`, so
   `harden_db`'s statements are not in the Postgres log at all (and `pg_stat_statements` holds them,
   each calls=1, no value). The brief's "it would remove a superuser change from the Postgres log" does not
   hold. No guard is needed either way (no statement holds a value). Consequence for criterion 3: the
   "count of `alter database` lines in the db log" cannot show whether `harden_db` ran. I used the
   `pg_stat_statements` calls of the four statements instead (below).
2. **E2 is negative.** The CLI's init leaves no copy of the secret (or any `app.settings` statement) in the
   fresh container's log or in `pg_stat_statements`. No new residual, no owner question 4.
3. T020 removed the `postgres` password, so there are four per-machine values (not five) in `$VALS`.
4. `make` returns 2 when the script exits 1; the script's own exit is 1 (`sh scripts/stack.sh status`).
5. `harden_db` also prints (masked, 5 lines) psql's error output on failure, before `STACK: fail`.
6. A symlink `.env` -> the main checkout's `.env` (git-ignored, the convention of the other worktrees) exists in
   this worktree so the [now] tests could run. `make up` here writes the same values through it
   ("up to date").
7. Probe: `git archive origin/main` (8d1ef69, includes the T019 migrations, which the CLI applied at the
   first start), a scratch `git init` in the copy so `make setup` could install the hook, project_id
   `aibos_t039_probe`, ports 55320-55329, `AIBOS_SECRETS_DIR` in the scratchpad. The shared stack was only
   read (SELECTs, `make status`); its `ACL`, settings and `IDS` hashes were identical before and after.

### Evidence

Notation: hashes are the first 12 hex characters of `shasum`. All "leaks" are `grep -cFf <mode-600 file of
the four per-machine values>`. `make`'s exit is the script's exit plus one level (2 for a script exit 1).

- **1 [now] (shared stack, read-only).** `make status`: `FAIL db ... the JWT secret setting (app.settings.jwt_secret)
  is readable by every role; supabase_admin's default grants to anon, authenticated, service_role are there;
  make up fixes this, no restart`, `STACK: unhealthy - db`, `Run: make up (no restart needed)`, script exit 1.
  The two new tests fail on it with their own messages ("A session reads app.settings.jwt_secret. The
  database is not hardened: run make up (no restart needed)." and "supabase_admin's defaults in public
  still grant to the Data API roles for object types ['S', 'f', 'r'] ..."); leaks in that output 0.
  Before/after: `ACL 0d1b26467e17  SET aafbdd62370f  IDS 75365beba58c`, identical.
- **E1.** Fresh probe volume, main's code: setting vs `AIBOS_STACK_JWT_SECRET`: `match`; as `aibos_api`
  `readable=True`, 1 `pg_db_role_setting` row.
- **E2.** Container log: 0 lines mention `app.settings`, 0 value hits; `pg_stat_statements`: 0 rows mention
  it, 0 value hits (564 rows).
- **2 [pre].** One `make up` (this branch's `stack.sh`): "Stack is already running; not restarting it",
  `ok db`, `STACK: up`, exit 0; `IDS 2093c0f07450` before and after; as `aibos_api` the setting is empty
  and the D1(a) count is 0; `supabase_admin|public|S/f/r` rows now `{postgres=...}` only; the diff of all
  other `pg_default_acl` rows: identical; `app.settings.jwt_exp` count 1; `.env` and `supabase/.env.local`
  `cmp` identical; leaks in the output 0.
- **E3.** A session open before the run: `open_before_reset=True`, `same_session_after_reset=True`; a new
  session: `False`. The statements re-run by hand as `supabase_admin` (same `begin; ...; commit;`): no
  error. `begin/commit` is accepted (`harden_db` ran in it).
- **3 [pre].** Second `make up`: `ok db`, exit 0, `ACL 47b8ff3a722f` and `IDS` unchanged. The log counts are
  uninformative (46 before and after; decision 1). `pg_stat_statements` calls of the four statements
  stayed 4 across the second and every later no-op `make up`, and went 4 -> 8 -> 13 only on the runs
  that fixed a re-introduced setting or grant (13 includes my own test `alter default privileges ... grant`).
- **4 [pre].** Setting put back (`alter database postgres set "app.settings.jwt_secret" to 'x'` as
  `supabase_admin`): `make status` -> `FAIL db` (setting), `STACK: unhealthy - db`, exit 1, setting still
  there (count 1); `make up` -> `ok db`, exit 0, setting count 0, `IDS` unchanged, `.env` files identical.
  Same with `alter default privileges for role supabase_admin in schema public grant select on tables to
  anon`: `FAIL db` naming the grants, `make up` fixes it, `ACL` byte-identical to the post-fix state.
- **5 [pre].** (a) setting back, `AIBOS_SECRETS_DIR` = a copy with a different valid `AIBOS_STACK_SECRET_KEY`:
  `FAIL storage` (HTTP 400) and `FAIL db`, `STACK: unhealthy - storage, db`, exit 1, setting still there,
  `pg_stat_statements` calls unchanged (13), `IDS` unchanged, both env files identical. (b) scratch copy
  with `psql -U t039_nosuchrole`: `psql: error ... Peer authentication failed`, `STACK: fail - could not
  harden the database ...`, exit 1, env files identical. (c) scratch copy with `pg_db_role_settingX`:
  `FAIL db ... the check query failed` in `status` and `up` (exit 1); in `up` the fix still ran (setting 0)
  and the last line says `make up ran the hardening and the check still fails; see docs/runbooks/...`.
- **6 [pre].** `crit6.sh` below, on the probe: table and sequence `anon`/`authenticated`/`service_role` all
  `f`, `postgres` `t`; function: `proacl` entries naming the three roles 0, `has_function_privilege`
  `t` for all (PUBLIC's built-in EXECUTE, the residual); left behind in `pg_class` and `pg_proc`: 0.
- **7 [pre].** Leaks: every `make up`/`status`/`verify` output 0; probe db log since before the first T039
  `make up` 0 (whole log 0); `pg_stat_statements` 0 (E4). Code reading: SQL reaches psql only on stdin; no
  statement holds a value.
- **8 [pre].** On the hardened probe the two tests pass (5 passed in the file). They use `engine`
  (`aibos_api`, `current_user` asserted), no `admin_sql`, no DDL, no role created, messages hold booleans,
  counts and object-type letters only.
- **9 [pre].** `make verify` on the probe, below. CI (fresh volume): not yet run (needs the pull request).
- **12.** Docs done: E1-E4 dated, F5 and F6 corrected, runbook section.
- **11.** Scope: `scripts/stack.sh`, `tests/integration/test_stack_surface.py`, `docs/references/supabase-local.md`,
  `docs/runbooks/local-stack.md`, the two allowed one-line doc edits, and this file. No migration, config,
  `conftest.py`, `apps/`, `Makefile`, `.github/`.

### `make verify` output

On the probe (project `aibos_t039_probe`, this branch's files; the probe's tree is `origin/main` plus them):
```
$ make verify
== doctor ==  == lint ==  All checks passed!  == typecheck ==  == imports ==
== test ==  500 passed, 1 warning (python); web 372 passed, ui 12 passed, api-contracts 5 passed
== secrets ==
== integration ==  324 passed, 1 skipped, 1 warning
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
Two SKIP lines (T009, T104) are not passes for those stages, and the integration stage has one skipped test
(the HS256 test, T042). Not run in this worktree against the shared stack (it would need the Apply plan
first). The 324 integration tests include this task's two.

### Apply plan and [post] commands for the orchestrator (not run by the builder)

Run from `/Users/giladmeidan/ai_recepcionist/.claude/worktrees/agitated-torvalds-82dccd` with Node 24, in a
window that does not overlap T008's or T033's test runs. Nothing restarts.

```sh
cd /Users/giladmeidan/ai_recepcionist/.claude/worktrees/agitated-torvalds-82dccd
source ~/.nvm/nvm.sh && nvm use 24
grep -m1 '"project_id"' supabase/config.jsonc            # must print ai_recepcionist
git rev-parse --abbrev-ref HEAD                           # task/T039-stack-hardening (or the merged tip)
unset AIBOS_SECRETS_DIR
SCRATCH=<a scratch dir>; P=ai_recepcionist
( umask 077; sed -n 's/^[A-Z_]*=//p' ~/.config/aibos/stack-$P.env > $SCRATCH/vals-shared )   # never print it
snap() { q() { docker exec -i supabase_db_$P psql -U postgres -d postgres -X -tA; }
  echo "ACL $(echo 'select pg_get_userbyid(defaclrole), defaclnamespace::regnamespace, defaclobjtype, defaclacl::text from pg_default_acl order by 1, 2, 3' | q | shasum | cut -c1-12)  SET $(echo 'select setdatabase, setrole, setconfig from pg_db_role_setting order by setdatabase, setrole' | q | shasum | cut -c1-12)  IDS $(docker ps -q --filter name=_$P | sort | shasum | cut -c1-12)"; }
echo before; snap
echo "select pg_get_userbyid(defaclrole), defaclnamespace::regnamespace, defaclobjtype, defaclacl::text from pg_default_acl order by 1, 2, 3" | docker exec -i supabase_db_$P psql -U postgres -d postgres -X -tA > $SCRATCH/acl-before.txt

# Apply plan: the one change to the shared stack (no restart)
make up > $SCRATCH/up-shared.out 2>&1; echo "up exit $?"
grep -E "ok    db|STACK|already|hardened the database" $SCRATCH/up-shared.out   # expect: already running, the note, ok db, STACK: up
echo "hardening notes: $(grep -c 'hardened the database' $SCRATCH/up-shared.out)"          # expect 1 (a second make up prints 0)
echo "leaks in make up output: $(grep -cFf $SCRATCH/vals-shared $SCRATCH/up-shared.out)"   # expect 0
echo after; snap                                        # IDS must equal "before"; ACL and SET change
```

[post] criterion 10 (and the database half of 2):
```sh
q() { docker exec -i supabase_db_$P psql -U postgres -d postgres -X -tA; }
echo "select pg_get_userbyid(defaclrole), defaclnamespace::regnamespace, defaclobjtype, defaclacl::text from pg_default_acl order by 1, 2, 3" | q > $SCRATCH/acl-after.txt
grep -E '^supabase_admin\|public\|' $SCRATCH/acl-after.txt                  # only {postgres=...} on S, f, r
diff <(grep -vE '^supabase_admin\|public\|' $SCRATCH/acl-before.txt) <(grep -vE '^supabase_admin\|public\|' $SCRATCH/acl-after.txt) && echo other rows identical
echo "select count(*) from pg_db_role_setting, unnest(setconfig) c where c like 'app.settings.jwt_secret=%'" | q   # 0
echo "select count(*) from pg_db_role_setting, unnest(setconfig) c where c like 'app.settings.jwt_exp=%'" | q      # 1
make status; echo "exit $?"                                                        # STACK: up
uv run --locked --all-packages pytest tests/integration/test_stack_surface.py     # 5 passed
make verify 2>&1 | tail -15                                                       # RESULT: pass (2 SKIP lines)
curl -s http://127.0.0.1:8010/health                                              # only if the API is running; database ok
( cd /Users/giladmeidan/ai_recepcionist && make status )                        # pre-T039 code: STACK: up
```

[post] criterion 6 (rolled back, as `supabase_admin`; one `begin; ... rollback;` block, the only DDL allowed):
```sh
H=$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n'); T=t039_$H
docker exec -i supabase_db_$P psql -U supabase_admin -d postgres -X -q -tA -v ON_ERROR_STOP=1 <<SQL
begin;
create table public.$T (id int);
create sequence public.${T}_seq;
create function public.${T}_fn() returns int language sql as 'select 1';
select 'table  ', r, has_table_privilege(r, 'public.$T', 'select,insert,update,delete,truncate,references,trigger') from unnest(array['anon','authenticated','service_role','postgres']) r;
select 'seq    ', r, has_sequence_privilege(r, 'public.${T}_seq', 'usage,select,update') from unnest(array['anon','authenticated','service_role','postgres']) r;
select 'func   ', r, has_function_privilege(r, 'public.${T}_fn()', 'execute') from unnest(array['anon','authenticated','service_role','postgres']) r;
select 'proacl entries naming the three roles', count(*) from pg_proc p, aclexplode(p.proacl) a where p.proname = '${T}_fn' and a.grantee in (select oid from pg_roles where rolname in ('anon','authenticated','service_role'));
rollback;
select 'left behind in pg_class', count(*) from pg_class where relname like 't039_%';
select 'left behind in pg_proc', count(*) from pg_proc where proname like 't039_%';
SQL
```
Expected: table and sequence `f f f t`, function `t t t t` (the PUBLIC residual), proacl count 0, both left-behind counts 0.

Rollback of the change: see the brief (Apply plan, Rollback). Not needed in practice.

### Not done / open questions

- Criteria 1 [post] side, 6 [post] and 10: the orchestrator's Apply plan above. The CI run of the pull request
  (second fresh-volume proof, criterion 9) cannot happen before the push.
- The probe was removed after the last check (see the final report).
- Residuals recorded in `supabase-local.md`: PUBLIC EXECUTE; the defaults in `graphql`, `graphql_public` and `supabase_functions` (reachable by SQL as `aibos_api` through `SET ROLE authenticated`; owner re-confirmed 2026-11-28, T041 widened); a copy of the setting outside database `postgres` or for one role (reported by the `db` line, removed by hand); no E2 residual.
- Not covered by a test: criterion 6 and the `cmd_up` gate (by design; proved by hand on the probe).

### Re-runnable commands for the [pre] evidence (Q1)

Probe `aibos_t039_probe` (its own `project_id`, ports 55320-55329, `AIBOS_SECRETS_DIR` = a scratch dir), run from the
probe copy of this branch. `D()` is `docker exec -i supabase_db_aibos_t039_probe psql -U supabase_admin -d postgres -X -tA`
with SQL on stdin; `snap` is the Apply plan's `snap` with `P=aibos_t039_probe`; `cmp` of `.env` and
`supabase/.env.local` against copies taken before each run is the "env files identical" check.

```sh
PGSS="select coalesce(sum(calls),0) from extensions.pg_stat_statements where query ilike 'alter database postgres reset%' or query ilike 'alter default privileges for role supabase_admin%revoke%'"
CNT="select count(*) from pg_db_role_setting, unnest(setconfig) c where c like 'app.settings.jwt_secret=%'"
# 3: pgss calls are 4 per harden_db run. A no-op make up leaves them at 4 and prints no hardening note.
echo "$PGSS" | D; make up | grep -E "ok    db|STACK|hardened the database"; echo "$PGSS" | D
# 4a: put the setting back; status fails and changes nothing; up fixes it (4 -> 8, one note)
echo "alter database postgres set \"app.settings.jwt_secret\" to 'x'" | D; make status; echo "$CNT" | D; make up
# 4b: the grant
echo "alter default privileges for role supabase_admin in schema public grant select on tables to anon" | D; make status; make up
# 5a: a secrets dir copy whose AIBOS_STACK_SECRET_KEY is another valid value (shape sb_secret_<22>_<8>), setting put back
mkdir -m 700 $SC/bad && cp $AIBOS_SECRETS_DIR/* $SC/bad/ \
  && sed -i '' "s/^AIBOS_STACK_SECRET_KEY=.*/AIBOS_STACK_SECRET_KEY=sb_secret_$(openssl rand -base64 24 | tr '+/' '-_' | tr -d '=\n' | cut -c1-22)_$(openssl rand -hex 4)/" $SC/bad/stack-aibos_t039_probe.env
AIBOS_SECRETS_DIR=$SC/bad make up     # FAIL storage + FAIL db, exit 2 from make, no hardening note, $CNT still 1, PGSS unchanged, env files identical
# 5b: the fix fails (scratch copy, never committed)
sed 's/psql -U supabase_admin/psql -U t039_nosuchrole/' scripts/stack.sh > $SC/stack-b.sh; sh $SC/stack-b.sh up
# 5c: the check fails
sed 's/from pg_db_role_setting, unnest(setconfig) c where c like/from pg_db_role_settingX, unnest(setconfig) c where c like/' scripts/stack.sh > $SC/stack-c.sh; sh $SC/stack-c.sh status; sh $SC/stack-c.sh up
# Q3: tests red (each state, then repaired)
echo "alter role authenticator set \"app.settings.jwt_secret\" to 'x'" | D; pytest tests/integration/test_stack_surface.py -k jwt_secret
# Q6: names-only listing and removal (the runbook)
echo "alter database template1 set \"app.settings.jwt_secret\" to 'x'" | D; make up
```

### Fix pass

Commits: `30ed0ef` (code, tests and docs) and the task-file commit that follows it. The new probe was built from
this branch's files: first started by **main's** `stack.sh` (fresh volume, unhardened), then wiped with
`supabase stop --no-backup`, then `make up` from this branch with no containers and no volume.

Evidence on the new probe (every `grep -cFf` leak count 0):
- **Q2, fresh start.** `make up` from nothing: `Starting the stack`, the migrations, `Waiting for health checks...`,
  `note  hardened the database: removed the JWT secret setting and supabase_admin default grants`, all `ok`,
  `ok db`, `STACK: up`, exit 0. There is no "already running" line: the first report after `sb start`
  had `db` as its only failure. `make verify` on this probe: `RESULT: pass` (500 unit, 326 integration passed and 1
  skipped, SKIP T009 and T104 as before).
- **Q3.** Both tests red on the fresh volume with the per-machine secret, before the first T039 `make up`
  (test 1: "A session reads app.settings.jwt_secret", test 2: "... for object types ['S', 'f', 'r']").
  After `alter database postgres set ... to 'x'` test 1 is red; after `grant select on tables to anon` test 2 is red
  ("['r']"). After `alter role authenticator set "app.settings.jwt_secret" to 'x'` test 1 is red **on the count
  alone** ("1 role or database settings hold app.settings.jwt_secret"; the session assertion passes because
  `aibos_api` is not that role). Test 2 is red for a global default (`alter default privileges for role
  supabase_admin grant select on tables to anon`, "a global supabase_admin default or a PUBLIC entry...") and for a
  PUBLIC entry in `public`.
- **Q1.** Commands above; outputs re-run: 3 (pgss 4 before and after, no note), 4a (`FAIL db`, status leaves the setting,
  `make up` prints the note, pgss 4 -> 8), 4b, 5a (`FAIL storage`, `FAIL db`, `STACK: unhealthy - storage, db`, pgss 12 -> 12,
  setting still 1, `IDS` same, env files identical), 5b (`Peer authentication failed`, `STACK: fail - could not harden ...`, exit 1), 5c
  (`FAIL db ... the check query failed`; in `up` the note, then "make up ran the hardening and the check still fails").
- **Q6.** Role-level copy (`authenticator`) and a copy in `template1`: `FAIL db ... a copy outside database postgres or
  for one role is there: make up cannot remove it, see docs/runbooks/local-stack.md`, final line "make up cannot remove it",
  exit 1 (2 from make), both env files identical. The runbook's names-only query lists
  `<all databases>|authenticator|app.settings.jwt_secret` and `template1|<all roles>|...` and prints no value; the
  `alter role ... reset` and `alter database ... reset` lines remove them and `make status` is `ok db` again.

| Finding | Status |
|---|---|
| R1 = S2 | Fixed in 30ed0ef. The runbook query lists names only; separate steps for `STACK: fail - could not harden` and for "hardened, check still fails"; `alter role X reset`, `alter role X in database Y reset`, `alter database Y reset`. Tried on the probe. |
| R2 | Fixed in 30ed0ef. `harden_db` prints `note  hardened the database: removed the JWT secret setting and supabase_admin default grants` (no value). The Apply plan greps for it and expects 1; criterion 3's evidence shows 0 on a no-op run. |
| R3, Q5 | Fixed in 30ed0ef. `{"r","S","f"} <= kept`. A fresh probe has no global `supabase_admin` default (count 0) and no PUBLIC entry, so test 2 now also covers `defaclnamespace = 0` and grantee PUBLIC (its own message: "make up cannot remove it"). `DB_CHECK_SQL` is unchanged for those two (it only counts what `harden_db` can fix), so the `db` line says `ok` while that test is red; the test message points to the runbook. |
| R4 | Left as is, on purpose: `harden_db` still runs when the check query failed (UNHEALTHY is `db`). The statements are fixed and idempotent, within the approval; shown in 5(c). Not a guarantee that the fix runs only after a defect is seen. |
| R5 | Fixed in the Apply plan: `snap` hashes `select setdatabase, setrole, setconfig ... order by setdatabase, setrole`. |
| R6 | Fixed in 30ed0ef (runbook): hardening waits for the next `make up` when another line is not `ok` on a first start. |
| S1 | Fixed in 30ed0ef (`supabase-local.md` residual 2, runbook) and in this file (Open question 2, Owner approval, Not done). The owner re-decided: residual kept, T041 widened, `harden_db` not extended. Decision line: "Owner re-confirmed 2026-11-28: residual kept with corrected wording; T041 widened". |
| S3 | Fixed in 30ed0ef (runbook): the "Closed (T039)" bullet says "sessions opened after `make up`"; a volume created after T020 holds the per-machine secret in old sessions, so restart the API and worker after the first `make up` that prints the note. |
| Q1 | Fixed: commands above, outputs re-run on the new probe. |
| Q2 | Fixed: fresh-start path run, recorded above. CI is still the second proof. |
| Q3 | Fixed: red runs recorded above. |
| Q4 | Fixed in 30ed0ef: `test_status_prints_one_db_line_and_never_hardens` (exactly one `ok|FAIL db` line, no note, no `harden_db` in `cmd_status`, no value) and `test_harden_db_sends_only_the_fixed_statements` (`run_to` stubbed; the SQL on stdin is `begin`, one `reset`, three `revoke` statements, `commit`; the note has no `=`). Not covered: `cmd_up`'s `UNHEALTHY = db` gate (by hand, 5a). |
| Q6 | Fixed in 30ed0ef: a third count in `DB_CHECK_SQL` (settings that `harden_db` cannot remove), a message and a final line for it, the runbook removal. `harden_db` was not widened. |
| N1, N2, N3 | No change (N1 only in the test, see R3). N2 (another setting name after a CLI upgrade) and N3 (`ALTER SYSTEM`; the integration test already catches it) are noted. |
| N4 | One clause in the runbook ("or, most likely, `supabase db reset`: not verified"). |
| N5, Q7 | No change; as recorded (E4 explains N5). |

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed commit 15a131a (`git diff 2ebc1ed..15a131a`). Checked: each of D1–D5 and criteria 1–12 against the code;
every `cmd_up` path (stack down, running and healthy, running with only `db` failing, `db` plus another line
failing, the check query failing or timing out, `harden_db` failing); `final_line`'s cases in `status` and `up`;
the `case $_n` parsing (psql without `ON_ERROR_STOP` exits 0 on an SQL error, and the error text falls through to
`*)`, so that is handled); `RUN_IN` set and reset around every `run_to`; no c00e169 password parts restored; scope
(7 files, 175 lines; the ADR-017 and `rls-from-fastapi.md` lines are the two the orchestrator allowed); no new
dependency or env var; `sh -n` and `dash -n` on `stack.sh`; mypy, ruff and ruff format on `tests/integration`.
Run by me, read-only, on the shared stack: `make status` gives `FAIL db` naming both parts, `STACK: unhealthy - db`,
`Run: make up (no restart needed)`, exit 2 from make; `pytest tests/integration/test_stack_surface.py` gives
2 failed (each with its own message), 3 passed; `grep -cFf` of the four per-machine values over both outputs: 0.
Catalog read: one `pg_db_role_setting` row holds the setting (database oid 5, `setrole` 0); `supabase_admin` has
`log_statement=none` (E4 holds); `supabase_admin` owns no object in `public` today.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `docs/runbooks/local-stack.md:40-42` | The recovery step for "`make up` ends `FAIL db` after running the fix" tells the reader to run `select * from pg_db_role_setting` as `supabase_admin`. That prints `app.settings.jwt_secret=<value>` in full, and on a fresh volume the value is the per-machine HS256 `service_role` key (E1). That breaks the brief's "never print a value" rule, and an agent following the runbook puts the key into its transcript. The step is also wrong: after a fix that ran and did not take, `make up` prints no "`could not harden`" message to read. That message appears only when `harden_db` itself failed, and then `make up` ends `STACK: fail`, not `FAIL db`. The case the step must cover is a copy that `harden_db` cannot remove (a role-level setting, or one in another database: the D1(a) count covers every role and database, but the `RESET` covers only database `postgres` with role 0), and the runbook gives no fix for it. | As `DBA` on the probe: `alter role authenticator set "app.settings.jwt_secret" to 'x'`, then `make up`. You get `FAIL db`, then "make up ran the hardening and the check still fails; see docs/runbooks/local-stack.md (the db line)". Follow the runbook: `select * from pg_db_role_setting` prints the value, and there is no "could not harden" message to read. | fixed in 30ed0ef (runbook: names only, two failure cases, role/database removal) |
| R2 | minor | `scripts/stack.sh:865-871` | When `harden_db` runs, `make up` discards the first report (the one with `FAIL db`) and prints only the later report with `ok db`. Nothing in the output says that a superuser session changed the database, so "already hardened" and "just hardened" print the same text. That is why criterion 3's "did `harden_db` run" check had to fall back to `pg_stat_statements` call counts (Build log decision 1). For the Apply plan it means the orchestrator's `grep -E "ok    db\|STACK\|already"` cannot tell whether the change was applied. | On the probe, run `make up` twice, the first time with the setting present. The two outputs match line for line in the `db` and `STACK` lines. Fix: print one `note  db: removed the JWT secret setting and supabase_admin's default grants (harden_db)` line after a successful `harden_db` (no value in it). | fixed in 30ed0ef (hardening note line) |
| R3 | minor | `tests/integration/test_stack_surface.py:117` | `kept == {"r", "S", "f"}` uses exact equality, but it is meant to catch "a revoke that is too broad". If a CLI or image upgrade adds another `supabase_admin` default row in `public` that grants to `postgres` (for example `T`, types), the test fails with "postgres lost default privileges (kept: ['S', 'T', 'f', 'r'])". That message is false, and it sends the reader the wrong way in `make verify`. | Give `supabase_admin` an extra `postgres` default on types in a scratch stack: `alter default privileges for role supabase_admin in schema public grant usage on types to postgres`. The test fails and says postgres lost privileges. Fix: `assert {"r", "S", "f"} <= kept`. | fixed in 30ed0ef (subset check) |
| R4 | note | `scripts/stack.sh:582-585, 866` | When the check query fails or times out (`the check query failed`), `UNHEALTHY` is `db`, so `make up` opens the `supabase_admin` session even though the state is unknown. This is harmless, because the statements are fixed and idempotent. It is within the owner's approval ("only when the `db` line is the only failure"), and the builder's 5(c) evidence shows it. It is recorded so nobody reads 5(c) as "the fix runs only when a defect is seen". | 5(c) in the Build log: the fix ran while the check query was broken. | accepted, no change (idempotent fixed statements, within approval) |
| R5 | note | `tasks/T039-stack-hardening.md:666` (Apply plan `snap`) | `select setconfig from pg_db_role_setting order by 1::text`: `1::text` is a constant expression, not a column position, so the rows are not ordered. The `SET` hash depends on the catalog's scan order. It is stable in practice, and after the Apply plan `SET` is expected to change anyway. But a before/after "identical" comparison could fail spuriously. Use `order by setdatabase, setrole`. | Not reproduced. Reading the SQL: `order by 1::text` sorts every row by the same value. | fixed in 3191e3b (Apply plan `snap` order) |
| R6 | note | `docs/runbooks/local-stack.md:36` | "It runs on every fresh volume (CI, a new machine)" holds only when every other line is `ok` on the first report after `supabase start`. If, for example, `storage` is still starting, `harden_db` does not run, and `make up` ends with the generic "Try again in a few seconds … make down && make up" (the `final_line` `*)` case for `storage, db`). The next `make up` then hardens. Worth one clause in the runbook. Not a code change. | Reading `cmd_up`/`final_line`: `UNHEALTHY="storage, db"` takes the `*)` branch. | fixed in 30ed0ef (runbook clause) |

Not findings, recorded for the verifier: criterion 9's CI run, and criteria 6 and 10 on the shared stack [post],
are not proven yet (they need the pull request and the Apply plan). The `cmd_up` gate and the `db`-line parsing have
no automated test (the Build log says so, by design). `tests/integration/test_stack_script.py` already lifts
helpers out of the script for synthetic-input tests, so the `case $_n` parsing could be tested the same way; the
QA reviewer decides whether that is needed.

Verdict: changes needed (R1).

### Security — `security-reviewer`

Reviewed commit 15a131a (`git diff 2ebc1ed..15a131a`). The checks below were read-only on the shared stack:
`SELECT`s as `postgres` and as `supabase_admin`, and one rolled-back `aibos_api` session through `.env`'s
`DATABASE_URL`. No DDL, no `make up`, no restart, no probe. Only names, counts and booleans were printed.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `docs/references/supabase-local.md:73` (residual 2); same premise in this brief, Open question 2 (line 481), and the owner's approval (4) | The residual says `supabase_admin`'s defaults in `graphql`, `graphql_public` and `supabase_functions` are "reachable only through PostgREST, which is off". That is false. `aibos_api` is a member of `authenticated` with `set_option = t` (ADR-017). So any SQL as `aibos_api`, which is the threat this task names, can `SET ROLE authenticated` and use every grant those defaults hand to `authenticated`, as `public` allowed before T039. The impact today is low: those schemas hold no tenant data, and the tenant tables stay under RLS. But the owner approved residual (2) on the PostgREST-only premise. | As `aibos_api` (psycopg, `.env` URL, rolled back): `current_user` is `aibos_api`; after `set local role authenticated`, `current_user` is `authenticated`. `select count(*) from supabase_functions.hooks` succeeds (0 rows). `has_function_privilege` is `t` for `graphql_public.graphql(text,text,jsonb,jsonb)` and for `supabase_functions.http_request`, which is `SECURITY DEFINER`. `pg_auth_members`: `aibos_api`→`authenticated` with inherit `f` and set `t`; `authenticated` is a member of nothing. **Fix:** reword residual (2) to "reachable by any SQL as `aibos_api` through `SET ROLE authenticated`, and by PostgREST if it is turned on". The orchestrator relays the corrected premise to the owner to re-confirm Q2, and corrects T041's brief the same way. | fixed in 30ed0ef and 3191e3b (wording corrected; owner re-confirmed 2026-11-28: residual kept, T041 widened) |
| S2 | minor | `docs/runbooks/local-stack.md:40-42` | The recovery step tells the reader to run `select * from pg_db_role_setting` as `supabase_admin`. That prints `setconfig` in full, including `app.settings.jwt_secret=<value>`. The step is used exactly when the fix did not take, so on a post-T020 volume the value is the live per-machine HS256 `service_role` key. In this project the reader is usually an agent, so the key lands in a tool transcript and a model prompt. That breaks this task's own "never print a value" rule. The same paragraph says "read its `could not harden` message", but when the fix ran and the check still fails (the `HARDEN_RAN` path) no such message is printed. | Read the runbook lines. Then on any unhardened stack, `select setconfig from pg_db_role_setting` returns the setting with its value. (Not run here, to avoid printing it. The names-only form of the same query, `split_part(c,'=',1)`, lists `app.settings.jwt_secret` for database `postgres`.) **Fix:** give a names-only query, for example `select coalesce(d.datname,'<all>'), coalesce(r.rolname,'<all>'), split_part(c,'=',1) from pg_db_role_setting s left join pg_database d on d.oid = s.setdatabase left join pg_roles r on r.oid = s.setrole, unnest(setconfig) c`, plus the `ACL` query from the brief. Split the two failure cases ("could not harden" against "hardened, check still fails"). | fixed in 30ed0ef (= R1) |
| S3 | minor | `docs/runbooks/local-stack.md:39` and `:17-18` | "Open sessions keep the old value … when the old value matters (nothing trusts it since T020)" is true only for a pre-T020 volume such as the shared stack (P1). On a volume created after T020, the old value is this machine's live JWT secret: E1 found it equal to `AIBOS_STACK_JWT_SECRET`, and Auth and Storage trust it. So an API or worker pool opened before the first T039 `make up` keeps a readable `service_role` signing key in every pooled session until it reconnects (E3). Line 18 says without condition that "no SQL as `aibos_api` reads a signing key". | E3 in the Build log: a session opened before the `RESET` still reads the value (`True`). E1: on a fresh volume that value is the per-machine secret (`match`). **Fix:** say "on a volume created after T020 the old value is this machine's JWT secret: restart the API and worker after the first `make up` that prints `ok db`". Qualify line 18 with "for sessions opened after `make up`". CI is unaffected (ephemeral, nothing connects before `make up`). | fixed in 30ed0ef (runbook: restart API and worker on a post-T020 volume) |
| N1 | note | `scripts/stack.sh:471` (`DB_CHECK_SQL`, second count); `tests/integration/test_stack_surface.py` (second test) | Both checks count only the grantees `anon`, `authenticated` and `service_role` in `supabase_admin`'s `public` row. A PUBLIC entry (grantee 0) in that row, or a global `supabase_admin` row (`defaclnamespace = 0`) that grants to those roles, also reaches new `public` objects, and both checks would still say ok. Neither exists today: the full `pg_default_acl` list for namespace 0 or `public` was read. Only a superuser can write such rows, so there is no attacker path. | Read-only listing of `pg_default_acl`: `supabase_admin` has no row with namespace 0, and no `public` row has a PUBLIC entry. **Fix (cheap, optional):** use `defaclnamespace in (0, 'public'::regnamespace)` and `a.grantee = 0 or a.grantee in (…)` in both places. | note; test 2 widened to global defaults and PUBLIC in 30ed0ef, `db` line unchanged |
| N2 | note | `scripts/stack.sh:471` (first count); first test | The setting is matched by its exact name, `app.settings.jwt_secret=%`. If a CLI or image upgrade stores the secret under another name, the `db` line and the test still pass while the secret is readable. The CLI is pinned (3.4.0), so this matters only after an upgrade. | **Fix (optional):** count `setconfig` entries whose name (`split_part(c,'=',1)`) matches `%secret%` or `%jwt%`, excluding `app.settings.jwt_exp`. The output is still names and counts, never values. | note, no change |
| N3 | note | `scripts/stack.sh:471` | The `db` line reads only `pg_db_role_setting`. A copy of the secret in `postgresql.conf` or `postgresql.auto.conf` (`ALTER SYSTEM`) would give `ok db`. The integration test catches that case through `current_setting(...)`, so `make verify` still fails. Today `pg_file_settings` has 0 entries matching `%jwt%`, `%secret%` or `app.%` (read as `supabase_admin`). | **Fix (optional):** add the test's boolean `coalesce(current_setting('app.settings.jwt_secret', true), '') <> ''` to `DB_CHECK_SQL`, so the line and the test check the same thing. | note, no change (the test covers it) |
| N4 | note | `docs/runbooks/local-stack.md:43` | "Only a new volume brings the setting back." `supabase db reset` (recommended in `docs/references/supabase-local.md:20,83-84`) most likely recreates the database through the init, which writes the setting again with the per-machine secret. Not verified on 3.4.0, because it was not run on the shared stack. The `db` line and both tests would then fail, so the setting would not come back unnoticed. | **Fix:** name `supabase db reset` next to "a new volume" in the runbook, or verify it on the next probe. | fixed in 30ed0ef (runbook clause, not verified) |
| N5 | note | `harden_db`, E4 | `supabase_admin`'s role setting `log_statement=none` (confirmed in `pg_db_role_setting`) means this superuser change leaves no line in the Postgres log. Its only trace is `make up`'s output and `pg_stat_statements`, which can be reset. That is acceptable for local tooling, and the builder already recorded it. | — | note, accepted |

What I tested and found sound:
- **The superuser session.** `harden_db` runs the fixed SQL from `$RUN_IN` (in `$TMP`, mode 700) on stdin. Its argv is `docker exec -i supabase_db_<id> psql -U supabase_admin -d postgres -X -q -v ON_ERROR_STOP=1`: no password (socket `trust`) and no value. The four statements run in one transaction. On failure, psql's output goes through `mask`, and the function fails before `.env` or `supabase/.env.local` are touched. The input file is deleted. Nothing in `.env`, the API or the tests uses `supabase_admin`.
- **The gate.** `harden_db` runs only when `UNHEALTHY` is exactly `db`, both in the "already running" test (line 833) and after a start (line 866). It runs under the lock and never in `status`. Any other failing line skips it, which keeps T020 crit 16. A failing check query on its own still triggers the fix. That is harmless: the statements are fixed and idempotent.
- **No value in argv, logs, `pg_stat_statements`, output or test messages.** The check SQL, the fix and both tests hold no value. The tests return booleans, counts and object-type letters only, so pytest's assertion rewriting shows nothing more. The CLI's init passes the secret through psql `\set jwt_secret \`echo "$JWT_SECRET"\`` (`/etc/postgresql.schema.sql`). `echo` is a shell builtin, so the value is in no argv.
- **The integrity of the `db` line.** `0|0` is the only `ok` output. An SQL error or notice breaks that pattern and gives `FAIL` (psql without `ON_ERROR_STOP` exits 0, but the text does not match). The first count covers every database and role, so a copy the `RESET` misses fails closed, with the runbook pointer. Shadowing the catalog names or operators through `search_path` is not reachable: `aibos_api`, `authenticated` and `aibos_queue` have `CREATE` in no schema, and only `pg_database_owner` (`postgres`) can create in `public`.
- **No other SQL path from `aibos_api` to the secret.** `vault.secrets` has 0 rows, and `aibos_api` and `authenticated` cannot read it. `aibos_api` and `authenticated` are not members of `pg_read_server_files`, `pg_read_all_settings` or `pg_read_all_stats`. `pg_read_file` execute is `f` for them, and for `postgres`. No `dblink` or `postgres_fdw` is installed. `pg_file_settings` has no JWT entry. `_supabase` has no Realtime tenants table.
- **The revoke is complete for `public`.** It covers `r`, `S` and `f`, the only `supabase_admin` rows in `public`. No relation or function in `public` is owned by `supabase_admin` today (0 and 0), so revoking only the defaults leaves no existing object behind. The PUBLIC EXECUTE residual (1) is stated accurately. Residual (2) is not: see S1.
- **The [now] state.** As `aibos_api` through `.env`, the shared stack's setting is readable (`True`, 1 row). That is expected before the Apply plan; there the value is the CLI's old public default (P1).

Verdict: **ready**: 0 blocker, 0 major, 3 minor, 5 note. The three minors are documentation fixes for the fix pass. S1 changes the premise of an owner-approved residual, so the orchestrator should re-confirm Q2 with the owner on the corrected wording.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | Build log, Evidence 2, 3, 4, 5 (and E1-E4) | The [pre] proof is prose and hashes only, and the probe is removed. The commands for criteria 3, 4 and 5(a)-(c) are not recorded: the `pg_stat_statements` query that replaced the brief's log count, the scratch `stack.sh` copies for 5(b) and 5(c), the `AIBOS_SECRETS_DIR` copy for 5(a). Only criterion 6 and the Apply plan have commands. The verifier cannot re-run [pre] without rebuilding the probe. 5(a) is the one proof that `make up` on a stack failing another line changes nothing (T020 crit 16), and it is one sentence. Definition of done: "evidence in the task file". | The verifier asks "show me criterion 5(a)" and there is no command or output to re-run. | fixed in 3191e3b (re-runnable commands, re-run on a new probe) |
| Q2 | major | Build log, Evidence 2 and 9 | The fresh-volume path of `cmd_up` on this branch was never run. Criterion 2 started the probe with main's code, so the branch's `make up` took the "already running" branch. The path every new machine and CI takes is: no containers, `sb start`, one `health_report`, `UNHEALTHY` is exactly `db`, `harden_db`, report again, `sync_env`. Only the CI run covers it, and it has not run (criterion 9 is open). | In CI, if Auth or Kong is not yet healthy right after `sb start`, `UNHEALTHY` is `db, auth`, `harden_db` is skipped and `make up` ends unhealthy; the evidence cannot show this either way. Before merge: `make down` then `make up` on a probe volume that was never hardened, from this branch, and record `ok db` and exit 0. The CI `make up` log must show `ok db`. | fixed in 3191e3b (fresh-start path on a new probe); CI fresh-volume run pending on the fix-pass head |
| Q3 | minor | Build log, Evidence 1, 4, 8 | The tests were shown red only on the shared stack, where the setting is the CLI's public default. They were not run red on a fresh-volume probe (the per-machine secret), nor after re-introducing the setting (`set ... to 'x'`) or the grant (`grant select on tables to anon`) in criterion 4, where `make status` was the only check. Test 1's second assertion (the `pg_db_role_setting` count) is only reached when the first passes, and nothing shows it red alone (a role-level copy, for example `alter role postgres set app.settings.jwt_secret`). | Record one red run of each test per re-introduced state in the probe. | fixed in 3191e3b (red runs recorded) |
| Q4 | minor | `tests/integration/test_stack_script.py` (not touched) | `status` is the only entry point with a harness (`run_status`, `function_source`, `run_shell`), and no test covers the new `db` line. A regression that drops the line, prints it twice, prints a value, or calls `harden_db` from `status` is caught by nothing on a hardened stack (CI): the surface tests still pass. Cheap, read-only additions: `run_status` output has exactly one `db` line matching `(ok|FAIL)`, and contains none of `SecretSet.every_value()`; `function_source("harden_db")` run with a stub `run_to` that copies `$RUN_IN` shows exactly `begin`, one `reset`, three `revoke ... for role supabase_admin in schema public`, `commit`, and no `=`-assigned value. The `cmd_up` gate itself (`UNHEALTHY = db`) is inline in `cmd_up` and would need a fake `docker`; given T020's precedent (no `cmd_up` test) it is acceptable by hand, but 5(a) must then be recorded (Q1). | Change `harden_db` to run for any `UNHEALTHY`, or make `cmd_status` call it: `make verify` stays green on a hardened stack. | fixed in 30ed0ef (two script tests) |
| Q5 | minor | `tests/integration/test_stack_surface.py:109-120` | Test 2 only looks at `defaclnamespace = 'public'`. A global default (`defaclnamespace = 0`, `alter default privileges for role supabase_admin grant ...` with no `in schema`) also reaches new objects in `public`, and the `db` check and the test would both pass. None exists today (I read `pg_default_acl`). The final `kept == {"r", "S", "f"}` is exact equality: a CLI that adds a `postgres` row for another object type (`T`, `n`) turns the test red for a reason unrelated to a leak, and it checks that a `postgres` entry exists, not that its privileges are intact. | Use `defaclnamespace in (0, 'public'::regnamespace)` for the leak check (the `postgres` check stays on `public`), and `kept >= {"r", "S", "f"}`. | fixed in 30ed0ef (subset, global defaults, PUBLIC) |
| Q6 | minor | `scripts/stack.sh` `DB_CHECK_SQL` and `harden_db` vs the tests | The check counts `app.settings.jwt_secret` in any database or role, but `harden_db` resets only database `postgres`. A copy in another database or role (a later CLI writing `_supabase`, say) makes `FAIL db` permanent after the fix. `UNHEALTHY` then stays non-empty, so `make up` never runs `ensure_app_role`, `write_cli_env` or `sync_env`, and every worktree is blocked. The behaviour is loud and the runbook points at `pg_db_role_setting`, so it is not a defect. No test or recorded run shows what `make up` prints in that state (criterion 5(c) used a broken query, not an unfixable row). | On a probe: `alter database template1 set "app.settings.jwt_secret" to 'x'` as `supabase_admin`, then `make up`: expect `FAIL db`, the runbook line and exit 1; record it. | fixed in 30ed0ef (third count, `make up cannot remove it`, runbook) |
| Q7 | note | Unhappy paths | Covered by recorded evidence, not by tests: retry (criterion 3, 4), a failing fix (5(b), `Peer authentication failed` from the nonexistent role, so the `begin`/`commit` rollback on a mid-script error was not exercised), a failing check (5(c)). Not covered: `run_to 20` timing out in `harden_db` (exit 124 goes to the same `fail`), a slow check query (`run_to 10`) giving `check query failed` and so a harmless extra `harden_db`, and two concurrent `make up` (the existing `take_lock` serialises them). None blocks. | | note, no change |

What I checked, and found sound:
- **Ran the two tests read-only against the shared stack** (unhardened). Both fail, each with its own message and no value: test 1 `A session reads app.settings.jwt_secret. ... run make up (no restart needed).` (`assert True is False`), test 2 `... object types ['S', 'f', 'r'] ...`. The other three tests in the file pass (3 passed). `make status` prints `FAIL db`, `STACK: unhealthy - db`, `Run: make up (no restart needed)`. `test_stack_script.py`: 13 passed with the new `db` line in `status`. Nothing was written to the shared stack (I ran only SELECTs and the read-only tests).
- **Read-only and no leak, by reading the diff.** Both tests use the `engine` fixture (the `aibos_api` login), assert `current_user`, run only `select` statements, and use no `admin_sql`, DDL, grant or created role. Assertions compare a boolean, a count and a sorted list of object-type letters. `pyproject.toml` has no `showlocals`, so a failure prints no locals. The failing output I read holds no value. The check SQL in `stack.sh` returns two counts; `harden_db` sends fixed statements over stdin with no value.
- **Would it fail?** For the brief's behaviours: test 1 goes red on the setting present (role-level or database-level), test 2 on any of `r`, `S`, `f` still granted and on a revoke that removes `postgres` (the `kept` check). The engine is new per test, so pooled sessions cannot hide the setting. Layer: a catalog and session-visible rule tested against the real database as the real login, which is right. Criterion 6 (new objects) is correctly not a test: the catalog check on `pg_default_acl` is exact for what new objects receive, and it avoids a superuser path in the suite.
- **The gate.** `tests/integration/test_stack_surface.py` is under `tests/integration`, which `make integration` runs after `mypy tests/integration`, so both tests are collected by `make verify` (5 tests in the file). I did not run `make verify` here: the shared stack is not hardened until the Apply plan, so the integration stage would fail by design. The builder's probe `make verify` shows `RESULT: pass` with two `SKIP` lines (T009, T104), which are not passes for those stages, and one skipped test (T042).
- **Mapping of criteria to proof.** 1: [now] run, matched by me. 2-5: probe, by hand (Q1, Q2). 6: by hand, commands recorded for [post]. 7: `grep -cFf` counts recorded, code reading matches the diff. 8: tests, matched. 9: CI not run yet. 10: Apply plan commands recorded; pending. 11: scope matches `git diff --stat` (the stat shows only the allowed files; the two one-line decision and reference edits are allowed by the orchestrator's answer to Q3). 12: docs present.

Before merge, the orchestrator should see: the CI `make up` log with `ok db` and a green `make verify` on a fresh volume (Q2), and the [post] criteria 6 and 10 after the Apply plan.

Verdict: changes needed (0 blockers, 2 major, 4 minor, 1 note). The two new tests are sound, read-only and bite; the gaps are in the recorded evidence and the fresh-start path.

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Verified at head `b960514` (2026-11-28), by `verifier`, my own probe `aibos_t039_verify` (ports 44320-44329, own volumes,
secrets in a scratch dir), the shared stack read-only, and CI run 46187399965. Hashes are the first 12 hex characters of
`shasum`; every leak count is `grep -cFf` against a mode-600 scratch file of the probe's four per-machine values (deleted
afterwards). The probe is a copy of `origin/main` (8d1ef69) plus this branch's `scripts/stack.sh`,
`tests/integration/test_stack_surface.py` and `tests/integration/test_stack_script.py`. `make` returns 2 when the script
exits 1; the script's own exit is quoted where it matters.

Summary: 1, 2, 3, 4, 5, 6 (pre), 7, 8, 9, 11, 12 pass; 6 [post] and 10 not run (the orchestrator's); 0 fail; 0 unverified
among the ones I was asked to run. One caveat on 11 (line count) and one probe artifact (below).

**1 [now] PASS.** Shared stack (`ai_recepcionist`), read-only, no `make up`.
- `make status` (make exit 2, script exit 1): `FAIL  db ... the JWT secret setting (app.settings.jwt_secret) is there;
  supabase_admin's default grants to anon, authenticated, service_role are there; make up fixes this, no restart`,
  `STACK: unhealthy - db`, `Run: make up (no restart needed)`. Every other line `ok`. Leaks 0.
- `uv run --locked --all-packages pytest tests/integration/test_stack_surface.py -k "jwt_secret or supabase_admin"`: exit 1,
  `2 failed, 3 deselected`. Messages: "A session reads app.settings.jwt_secret. The database is not hardened: run make up
  (no restart needed)." and "supabase_admin's defaults in public still grant to the Data API roles for object types ['S',
  'f', 'r']. The database is not hardened: run make up (no restart needed)." Leaks 0.
- Before and after hashes identical: `ACL 0d1b26467e17  SET abb7f7679518  IDS 75365beba58c` (SET hash is over
  `setdatabase, setrole, setconfig`).

**2 [pre] PASS.** Probe first started by main's `stack.sh` (`make up` there: `STACK: up`, fresh volume).
- E1: the setting equals the per-machine `AIBOS_STACK_JWT_SECRET` (`grep -cFf` of the setting: 1); as `aibos_api`
  `readable=True`; 1 `pg_db_role_setting` row; `jwt_exp` 1 row. `supabase_admin|public|S/f/r` = `{postgres,anon,
  authenticated,service_role}`. Both new tests fail on it. `status` from this branch: `FAIL db` naming both parts.
- One `make up` from this branch (exit 0): `Stack is already running; not restarting it.`, `note  hardened the database:
  removed the JWT secret setting and supabase_admin default grants`, `ok    db ... no JWT secret setting, no default
  grants to anon, authenticated, service_role`, `STACK: up`. `IDS 30087a592ced` before and after.
- As `aibos_api` (the probe's `DATABASE_URL`): `current_user` `aibos_api`, setting readable `False`; D1(a) count 0;
  `jwt_exp` count 1; `supabase_admin|public|S|{postgres}`, `|f|{postgres}`, `|r|{postgres}`; `diff` of all other ACL rows
  (without `supabase_admin` in `public`): identical, 28 rows before and after. Leaks in the output 0.
- `.env` `cmp` identical. `supabase/.env.local` differed in one line: `AIBOS_STACK_SIGNING_KEYS_PATH` (a path, by
  per-line hash) and 10 bytes shorter, because I started the probe with `AIBOS_SECRETS_DIR=.../vprobe/../vprobe-secrets`
  and later runs used the normalised path. Not a script change; from then on both env files were `cmp` identical.

**3 [pre] PASS.** Second `make up`: `Stack is already running`, `ok db`, `STACK: up`, exit 0, no hardening note, `IDS`
and `ACL 47b8ff3a722f` unchanged, env files identical. Note: the brief's db-log line count is uninformative here
(76 before and after; E4: `supabase_admin` has `log_statement=none`), so I used the builder's measure,
`pg_stat_statements` calls of the four statements: 4 before, 4 after (4 per `harden_db` run).

**4 [pre] PASS.**
- 4a: `alter database postgres set "app.settings.jwt_secret" to 'x'` as `supabase_admin`; `make status`: `FAIL  db ... the JWT
  secret setting (app.settings.jwt_secret) is there; make up fixes this, no restart`, `STACK: unhealthy - db`, exit 2 (script
  1), setting count still 1 after it. `make up`: note, `ok db`, `STACK: up`, exit 0, count 0, `IDS` unchanged; pgss 4 -> 8.
- 4b: `alter default privileges for role supabase_admin in schema public grant select on tables to anon`; `status`: `FAIL db`
  naming "supabase_admin's default grants ... are there", row `supabase_admin|public|r|{postgres,anon}`; `make up` fixes it
  (`|S|{postgres}`, `|f|{postgres}`, `|r|{postgres}`), `ACL 47b8ff3a722f`, `IDS` unchanged, pgss 8 -> 12, env files identical.
  Leaks 0.

**5 [pre] PASS** (setting put back before each; env files `cmp` identical after each).
- (a) `AIBOS_SECRETS_DIR` = a copy with a different valid `AIBOS_STACK_SECRET_KEY`: `FAIL storage ... HTTP 400, expected 200`,
  `FAIL db`, `STACK: unhealthy - storage, db`, script exit 1. Setting count still 1, pgss 12 -> 12 (`harden_db` did not run),
  `IDS` unchanged. Copy deleted.
- (b) scratch copy with `psql -U t039_nosuchrole`: `psql: error ... Peer authentication failed for user "t039_nosuchrole"`,
  `STACK: fail - could not harden the database (the JWT secret setting, supabase_admin's default grants).` and
  `.env and supabase/.env.local were not changed.`, exit 1; setting count still 1.
- (c) scratch copy with `pg_db_role_settingX`: `status` `FAIL  db ... the check query failed`, `STACK: unhealthy - db`, exit 1;
  `up`: the note (the fix still ran, setting count 0: review finding R4, left as is by the builder), `FAIL db ... the check
  query failed`, `make up ran the hardening and the check still fails; see docs/runbooks/local-stack.md (the db line)`, exit 1.
- Leaks in (a) to (c): 0.

**6 [pre] PASS; [post] NOT RUN (the orchestrator's).** The builder's block, on the probe, as `supabase_admin` in `begin; ...
rollback;`: table `anon/authenticated/service_role` `f f f`, `postgres` `t`; sequence `f f f`, `postgres` `t`; function
`has_function_privilege` `t` for all four (PUBLIC's built-in EXECUTE, the residual); `proacl` entries naming the three
roles 0; left behind in `pg_class` 0, in `pg_proc` 0.

**7 [pre] PASS.** `make up`/`status`/`verify` outputs, 12 runs: 0 leaks. Probe db log since the stamp taken before the first
T039 `make up`: 0; whole log: 0. `pg_stat_statements` (604 rows): 0. pytest output: 0. Code reading (`stack.sh`): the SQL
reaches psql only through `$RUN_IN` on stdin; `harden_db`'s statements hold no value (also pinned by
`test_harden_db_sends_only_the_fixed_statements`, which passed). E2 (CLI init leaves no copy): 0 log hits, 0 pgss hits on the
fresh volumes, as the builder recorded. CI `make up` output: no value (CI is masked; I did not have its secrets, so I checked
that `ok db` and the note appear and nothing else).

**8 [pre] PASS.** Hardened probe: `test_stack_surface.py` 5 passed, `test_stack_script.py` 15 passed (in `make verify`).
Code reading: both new surface tests use the `engine` fixture and assert `current_user == "aibos_api"`; no `admin_sql`, no DDL,
no `grant`, no role created; the messages hold booleans, counts and object-type letters only. Red proof: on the fresh
unhardened probe both fail; on the shared stack both fail (criterion 1).

**9 [pre] PASS.**
- Probe, `make verify` (exit 0): doctor, lint `All checks passed!`, typecheck, imports, test `500 passed, 1 warning` (python),
  web 372, ui 12, api-contracts 5; secrets; integration `326 passed, 1 skipped, 1 warning`; `SKIP tenant isolation - not
  implemented yet, delivered by T009` (SKIP, not a pass); contract-check; `SKIP LLM replay - not implemented yet, delivered by
  T104` (SKIP, not a pass); build; `RESULT: pass`. The one skipped test is the HS256 one (T042). Leaks 0.
- Probe artifact, not a T039 defect: the first `make verify` was `RESULT: fail at integration`, 1 failed, in main's
  `test_ports_are_read_from_the_config` (`['44321', ...] == ['55321', ...]`). It replaces the literal `"port": 54321` and
  expects `55321`, so it only passes when the stack's API port is 54321 or 55321, and my probe's is 44321. I changed that one
  literal in my scratch copy of the test to `44321` (not in the repo) and re-ran: `RESULT: pass`. The shipped test is
  unchanged by T039 (the diff only adds tests) and CI and the shared stack use 54321.
- CI: `gh pr checks 32`: `verify pass 3m33s`, `GitGuardian Security Checks pass`. Run 46187399965 is on head
  `b9605142f4c14a362b13639475b7b24b9aaceebb` (= this worktree's HEAD), conclusion `success`. `gh run view 46187399965 --log`:
  `Starting the stack`, `note  hardened the database: removed the JWT secret setting and supabase_admin default grants`,
  `ok    db ... no JWT secret setting, no default grants to anon, authenticated, service_role`, `STACK: up`; `500 passed`,
  `326 passed, 1 skipped`, two SKIP lines as above, `RESULT: pass`; `test_stack_surface.py .....` and
  `test_stack_script.py ...............` ran. (Two earlier runs: one `cancelled` after 22 s, one `success` on an earlier head.)

**10 [post] NOT RUN (the orchestrator's).** Apply plan and the [post] checks are not mine to run.

**11 PASS, with one caveat.** `git diff --stat origin/main...`: `docs/decisions/ADR-017-...md` (+2), `docs/references/
rls-from-fastapi.md` (+1) (the two one-line edits the owner allowed, Q3), `docs/references/supabase-local.md`,
`docs/runbooks/local-stack.md`, `scripts/stack.sh`, this task file, `tests/integration/test_stack_script.py` (+38, a new
file in `tests/integration`) and `tests/integration/test_stack_surface.py`. `git diff --name-only | grep -E
'migrations|config.jsonc|conftest|apps/|Makefile|\.github'`: nothing. Caveat: outside this file the change is 275 added
plus 8 deleted = 283 lines, against "about 250 or fewer". I call that about 250 plus the owner-allowed one-liners and the
fix pass; the orchestrator decides.

**12 PASS.** `docs/references/supabase-local.md`: heading "Verified on the installed CLI (3.4.0, 2026-11-28, task T039 ...)"
with E1 to E4, F5 and F6 corrected, residuals (line 73). `docs/runbooks/local-stack.md`: the `db` line section, "make up
fixes it ... no restart", "Open sessions keep the old value until they reconnect", a "Closed (T039)" bullet. (E1 heading
says the builder's ports 55320-55329; that is their probe, accurate.)

**Fresh-start path (the lead's extra, criterion 2's other half) PASS.** Probe stopped with `supabase stop --no-backup`
(project_id checked), secrets, `.env` and `supabase/.env.local` deleted, 0 containers and 0 volumes, then one `make up` from
this branch (exit 0): secrets created, `Starting the stack`, the five migrations, `Waiting for health checks...`, `note
hardened the database: ...` (printed once, before the report), all `ok`, `ok    db`, `STACK: up`. No "already running" line.
As `aibos_api`: setting readable `False`, D1(a) count 0. Leaks in `make up` 0, db log 0, pgss 0. A following `make up`
printed `ok db`, `STACK: up`, no note.

**Two things the brief did not list, both on the probe.**
1. Two `make up` started at once with the setting and a `grant select on tables to authenticated` put back: the second one
   printed `Another make up or make down for this project is running (lock ...); waiting for it to finish.`, the first
   hardened once (pgss 4 -> 8, one note), the second saw `ok db` and ran nothing; both exit 0; end state clean (setting 0,
   `S/f/r` `{postgres}`).
2. `sh scripts/stack.sh status` from `/tmp` (not the repo root): `STACK: fail - could not read project_id from
   supabase/config.jsonc (run from the repo root)`, no Docker call.

**Cleanup.** Probe stopped with `supabase stop --no-backup` (project_id `aibos_t039_verify` checked first); containers 0,
volumes 0, networks 0 by name; scratch secrets, value files and the probe copy removed. Shared stack afterwards:
`make status` `FAIL  db ...` and `STACK: unhealthy - db` only, `Run: make up (no restart needed)`; its 5 containers still
running; `git status` of the worktree clean (I edited only this section).

Not run, the orchestrator's: criterion 6 [post], criterion 10 and the Apply plan.

Definition-of-done lines not met (at the time of this verification):
- Review panel: the review verdict in the file is "changes needed (0 blockers, 2 major, 4 minor, 1 note)". The builder's Fix pass table marks each finding fixed or left on purpose (R4, N1 to N5); I did not see a re-review by the panel, so "no open blocker or major finding" is the orchestrator's to confirm.
- Every acceptance criterion shown working: criteria 6 [post] and 10 are not yet shown (the orchestrator's Apply plan).
- Nothing outside scope: met by file list; the 283 changed lines are above "about 250" (criterion 11 caveat).
- Pull request merged with green CI, board row `done`, Outcome section: not yet (CI is green on the head; merge and Outcome are the orchestrator's).
- `security`: `security-reviewer` findings S1 to S3 are recorded as fixed or re-decided by the owner (S1 residual, T041 widened); closing them is the orchestrator's call.
- Met: `make verify` passes (probe and CI, two SKIPs reported as SKIP), new behaviour has tests that were seen red then green, no secret or commented-out code in the diff (leaks 0), docs updated.

---

## Outcome — written by the orchestrator

- Merged as: pull request #32 (squash), 2026-11-28.
- The Apply plan ran on the shared stack before the merge, from this worktree, 2026-11-28, run
  by the orchestrator:
  - `make up` printed one hardening note, `ok db` and `STACK: up`. There were 0 leaks of
    per-machine values in its output, and the container IDs were unchanged (no restart).
  - [post] criterion 10:
    - `supabase_admin|public` defaults are `postgres` only, on S, f and r;
    - the other default-ACL rows are identical;
    - 0 `jwt_secret` rows and 1 `jwt_exp` row;
    - `make status` reports `STACK: up` from this worktree and from `main`;
    - `test_stack_surface.py`: 5 passed.
  - [post] criterion 6, rolled back: tables and sequences give `f f f t`; functions give
    `t t t t` (the PUBLIC residual); 0 proacl entries; 0 left behind.
- Follow-up tasks created:
  - T041 widened (owner decision 2026-11-28, "Residual + widen T041").
  - T049: the hard-coded API port in `test_ports_are_read_from_the_config`.
- Docs, rules or skills changed because of what we learned: `docs/references/supabase-local.md`,
  `docs/runbooks/local-stack.md`, and a dated line on ADR-017's Status line and in
  `rls-from-fastapi.md`. No rule or skill was changed.

Outcome draft (task session: proposed follow-up rows and `HANDOFF.md` lines go here):

**Task session, 2026-11-28.** PR #32, head b960514, CI `verify` green:
https://github.com/giladmeidan/ai_recepcionist/actions/runs/46187399965. The CI log shows the
hardening note, `ok db`, `STACK: up` and `RESULT: pass`. `SKIP tenant isolation` (T009) and
`SKIP LLM replay` (T104) are SKIPs, not passes.

Status of the work:
- **Review: one round, closed by the task session.** The panel was reviewer, security-reviewer
  and qa-reviewer. It found 0 blockers and 3 majors: R1 (= S2), Q1 and Q2. The builder fixed all
  of them in one fix pass, in 30ed0ef and 3191e3b.
  - I read the fix diff against each major myself: the runbook query prints names only, the
    commands are recorded, and the fresh-start path was run on a new probe. The Status column
    above records each finding.
  - Per the workflow, the panel did not run again.
  - R4 (harden runs after a failed check query) is accepted on purpose.
- **Owner decisions:** brief approved; residuals accepted; S1 re-decided on the corrected
  premise. See "Owner approval".
- **Verified:** criteria 1–9, 11 and 12, on a fresh probe of the verifier's own and in CI.
- **Not done (orchestrator's):** the Apply plan and the [post] checks, criteria 6 [post] and 10.
  The exact commands are in "Apply plan and [post] commands for the orchestrator". Run them in
  this worktree right before the merge. The shared stack shows `FAIL db` until then, so a
  `make verify` of this branch on the shared stack fails at integration before the Apply plan
  and passes after it.
- **Size:** 275 + / 8 − outside the task file, above the brief's "about 250". The difference is
  the review-driven script tests (Q4) and the runbook recovery steps (R1/S2).

Proposed board rows:
- **T041, widened** (owner decision 2026-11-28, "Residual + widen T041"). Replace its
  description with: "`supabase_admin`'s grants to `anon`, `authenticated` and `service_role` in
  `graphql`, `graphql_public` and `supabase_functions`, on existing and future objects (default
  privileges), plus `supabase_functions.hooks` and `.migrations` writable by `authenticated`
  (T020 Q5, from a T006 note). `aibos_api` reaches all of them through `SET ROLE authenticated`,
  not only through PostgREST (T039 S1). Revoke, with tests." Tag, dependencies and area are
  unchanged, plus a dependency on T039.
- **New, small, no tag** (optional): `test_ports_are_read_from_the_config` in
  `tests/integration` hard-codes the API port. That fails `make verify` on any probe stack whose
  ports differ (T039 verifier). Read the port from the config.

Proposed `HANDOFF.md` lines:
- T039 merged as #… The shared stack was hardened live with the Apply plan, with no restart.
  `make status` now has a `db` line. A new volume (a new machine, CI, a wipe) is hardened by its
  first `make up`, which prints `note  hardened the database: …`. On a volume created after
  T020, restart the API and the worker after that first `make up`, because pooled sessions keep
  the old setting until they reconnect.
- Residuals (`docs/references/supabase-local.md`): PUBLIC EXECUTE on functions that
  `supabase_admin` creates. `supabase_admin`'s defaults in `graphql`, `graphql_public` and
  `supabase_functions` are now T041.
- Conflict at merge: ADR-017's Status line and `docs/references/rls-from-fastapi.md` each got one
  dated T039 line. T008 adds lines in the same places; keep both.
