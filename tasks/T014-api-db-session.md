---
id: T014
title: API database session
group: phase-0
track:
tags:
depends: T003 (merged, pull request #7)
touches:
status: done
lane:
branch: task/T014-api-db-session
pr: 12
done: 2026-11-28
waits:
spend:
---
# T014 — API database session, `/health` database check, `make verify` integration stage, module packages

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — (none; see "Review panel" for why `security-reviewer` is on the panel anyway) |
| Depends on | T003 (merged, pull request #7) |
| Branch | `task/T014-api-db-session` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
`apps/api` gets its database layer: a required, secret `DATABASE_URL`, one async engine, a
one-transaction-per-unit-of-work session, and a `GET /health` that reports the database and
answers `503 database_unavailable` fast when it is down. The `make verify` integration stage stops
being `SKIP`, runs real tests against the local Supabase Postgres, and fails (never skips) when the
stack is down. The twelve ADR-001 module packages exist as empty packages under
`aibos_api.modules`.

This serves the Phase 0 exit criterion "a clean clone can be started, tested and demoed with three
commands" (`make up`, `make verify`). It is the base T006 (RLS auth context per transaction),
T011 (job queue) and T005 (CI) build on; T006 and T011 depend on T014 only. Source: the board row,
`tasks/T003-api-skeleton.md` "Split to T014", and T003's [B] design under In scope, Files likely
touched, Test plan and Risks.

**Split (see Decisions): the import-boundary check is T016.** The whole row was estimated at
800 to 850 changed lines (tests included; T003's estimate was half its real size). By the
orchestrator's decision, T014 keeps the database work and the 13 empty `__init__.py` files
(about 580 lines: about 230 source and config, 300 tests, 50 docs). The import-linter dependency,
the boundary contracts, their tests and their gate wiring moved to T016, recorded under
"Split to T016" below. T014 is still over the 400-line budget; it is the smallest vertical slice
(the session is not proven without the integration stage), and the orchestrator accepted it.

Conventions in this brief: commands run from the worktree root. `uvr` is short for
`uv run --locked --all-packages`. The API port is **8010** (8011 for a second server). `$SCRATCH`
is any folder outside the repo (use the session scratchpad).

### In scope

**Dependencies** in `apps/api/pyproject.toml` (free, open source, run locally). Record resolved
versions and upload dates in the build log, and take no release published in the last 24 hours
(T001's supply-chain rule):
- `sqlalchemy[asyncio]>=2.1,<2.2`: the async engine and session (stack choice in `CLAUDE.md`).
  The `asyncio` extra is required because SQLAlchemy 2.1 no longer installs `greenlet` by default
  (`docs/references/python-api-stack.md`). 2.1.9 was published 2026-11-16.
- `psycopg[binary]>=3.3,<3.4`: the Postgres driver (stack choice). `binary` so no local libpq
  build is needed. 3.3.9 was published 2026-11-12 (reference file; confirm on PyPI).
- Rejected: `asyncpg` (not the stack), `psycopg[pool]` (SQLAlchemy's pool is enough until T006
  picks the pooling mode).
- No `pytest-asyncio`: async tests use the anyio pytest plugin that comes with anyio (already
  locked through FastAPI).
- No `import-linter` (T016).

**Settings** (`apps/api/src/aibos_api/core/settings.py`)
- New field `database_url`, read from `DATABASE_URL`, held as a `SecretStr` (or a SQLAlchemy
  `URL`, whose `repr` hides the password), so the password never reaches `repr`, `str`, logs or
  `app.state.settings` as plain text (T003 Security S6).
- Required. Missing or empty fails fast with a message that names `DATABASE_URL` and says
  "run make up". Pydantic's default "Field required" message does not say that. The builder
  chooses how (for example an empty default with `validate_default=True` and a validator, or
  catching the error in `load_settings`). The message must not include the value.
- `postgresql://` and `postgresql+psycopg://` are accepted, and the engine always uses
  `postgresql+psycopg`. Do not rely on SQLAlchemy 2.1's default driver. Any other scheme is refused
  with a message saying only `postgresql://` is accepted, without echoing the value.
- `hide_input_in_errors=True` is already set (T003 S1). T014 adds the test that a malformed
  `DATABASE_URL` with a password sentinel is not printed in the startup validation error
  (S1 follow-through).
- Still no field for `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY`, `ANTHROPIC_API_KEY` or a
  service-role credential. T003's permanent guard test must keep passing.

**Database session** (`apps/api/src/aibos_api/core/db.py`)
- `create_async_engine` from the settings URL with `hide_parameters=True` (S6: SQLAlchemy error
  messages otherwise include bound parameters), and a psycopg `connect_timeout` (via
  `connect_args`) small enough that `/health` answers within 5 s.
- `async_sessionmaker(expire_on_commit=False)`.
- The engine is created in the app lifespan, kept on `app.state`, and disposed of at shutdown.
- `session_scope()` is an async context manager that opens **one transaction**
  (`async with session.begin()`). It commits on a normal exit and rolls back on an exception. The
  `get_session` FastAPI dependency uses the same function. One transaction per unit of work is what
  T006's `SET LOCAL` pattern needs (`docs/references/rls-from-fastapi.md`). T006 owns the role and
  claims and may reshape this.
- One engine only. There is no "admin" or service-role engine, no autocommit, and application code
  sets no session-level state.

**Error code and health**
- `ErrorCode.DATABASE_UNAVAILABLE = "database_unavailable"` (503).
- `GET /health` runs `SELECT 1` through `session_scope` and returns
  `200 {"status": "ok", "database": "ok"}`. If the database cannot be reached, it returns `503`
  with the `database_unavailable` envelope within 5 s. The envelope `message` is fixed text, with
  no exception text, host, user or password.
- It is still one unversioned endpoint (T003 rejected the live/ready split; unchanged).

**Logging fix carried from T003 S6**
- `JsonFormatter`: `fields` passed in `extra` can no longer overwrite the core keys `ts`, `level`,
  `logger`, `message`, `request_id` (or `exception`). Either core keys win or `fields` are nested.
  The builder picks the simpler one, and the README says which.
- uvicorn's duplicate 500 traceback (S6 point 2) is **not** suppressed here (see Out of scope).
  T014 makes sure no database error text in either copy carries the password or bound
  parameters, through `hide_parameters=True` and the secret URL.

**Unit-test hermeticity (T003 QA 10)**
- `apps/api/tests/conftest.py` scrubs `DATABASE_URL` from the environment in the autouse fixture.
- Tests that build `Settings(...)` pass an explicit unreachable URL such as
  `postgresql://u:pw-sentinel@127.0.0.1:1/db`. No unit test reads the root `.env` or the real
  `DATABASE_URL`, and `make test` needs no Docker.

**Integration stage**
- New `tests/integration/conftest.py` and `tests/integration/test_database.py` (`.gitkeep` may
  go). They load settings the way the API does (`load_settings()`: root `.env` plus the
  environment) and use `core.db`, so they connect exactly as the API does.
- Stack-down behaviour lives in the conftest, so running pytest directly also fails:
  - `DATABASE_URL` empty or missing: `pytest.exit("…DATABASE_URL is not set… run make up", returncode=1)`.
  - Cannot connect within about 3 s:
    `pytest.exit("…cannot reach Postgres at <host>:<port>… run make up", returncode=1)`.
  - Never `skip`. Never print the password or the full URL; print host and port only.
- How the stage runs. This keeps each stage a make target, as the header of `scripts/verify.sh`
  says:
  - A new, separate T014 block in the `Makefile` with its own `.PHONY: integration` line (do not
    edit the shared `.PHONY` line) and an `integration:` target with a `## ` help comment. The
    target runs `$(UV_RUN) mypy tests/integration`, then `$(UV_RUN) pytest tests/integration`.
    `make typecheck` does not cover `tests/integration`, and its `PY_PATHS` line is shared.
  - In `scripts/verify.sh`, the one line `skip_stage "integration" T014` becomes
    `run_stage integration`. Nothing else in that file changes.
  - Rejected: a helper function in `scripts/verify.sh`. That was T003's plan, made when the
    Makefile was off limits, and it adds lines outside T014's one line in a file T012 also edits.
  - pytest exit code 5 ("no tests collected") is a failure, as `run_stage` already treats any
    non-zero exit.
- The tests write no rows, run no DDL, and assume nothing about what is in the database.

**Module packages** (placement decided by the orchestrator: T003's design)
- `apps/api/src/aibos_api/modules/__init__.py` and 12 packages: `identity`, `audit`, `llm`,
  `brain`, `proposals`, `sources`, `onboarding`, `snapshots`, `integrations`, `tools`,
  `receptionist`, `simulation`. Each holds only an `__init__.py` with a one-line docstring taken
  from the Responsibility column of `docs/architecture/overview.md` §3. No other files.
- `apps/api/README.md` documents the convention without creating the files:
  - `router.py` is the HTTP edge, imported only by `app.py` (by convention).
  - `service.py` holds public functions other modules may call.
  - `schemas.py` holds public Pydantic models.
  - `_`-prefixed files are private, for example `_models.py` and `_repository.py`.
  - Port adapters live in the module that owns the integration (ADR-008).
  - The may-import table in overview §3 applies.
  - The README says the import-boundary check that enforces these rules arrives with T016.

**Docs.** Each line this task makes untrue. T003 already renamed their owner to T014. For the lines
that list the `SKIP` stages, T014 edits only the integration stage's words. T012 edits its own,
and the second to merge keeps both (orchestrator decision 2).
- `apps/api/README.md`:
  - `DATABASE_URL` in the settings table
  - the session and transaction rule
  - `/health` with the database, and `database_unavailable`
  - how to run the integration tests (`make integration`)
  - that the database role is still the local superuser until T006
  - the module convention
- `README.md`:
  - The existing "API" subsection: the `/health` output with the database, and that
    `make verify` now needs `make up` first.
  - The `make verify` row of the "Running it" table (line 56): only the integration words
    (it no longer prints `SKIP`, and the gate now needs the stack).
- `CLAUDE.md` line 82: drop "integration T014" from the SKIP list, and add that `make verify`
  needs `make up` first. The layout block names the modules without a path and stays as it is.
- `docs/process/testing.md`, "What exists now" (lines 28–39): the integration stage runs, and the
  gate needs the stack.
- `.claude/skills/verify/SKILL.md` lines 5–7 and 22: the gate now needs the stack.
- `Makefile` `verify:` help text ("…secrets, then SKIP lines"): only the integration words.
- `.claude/rules/api.md` first bullet: "One module per folder under `apps/api`" becomes one
  package per module under `apps/api/src/aibos_api/modules/<name>` (orchestrator decision 3).
- `docs/architecture/overview.md` §3: one sentence saying modules live in `aibos_api.modules`
  and `aibos_api.core` is shared platform code that imports no module.
- Docstrings, README and comments may cite T-numbers; code identifiers may not.

### Out of scope
- The import-boundary check: the `import-linter` dependency, `[tool.importlinter]` contracts,
  `test_import_boundaries.py`, and any gate wiring for it (T016, "Split to T016").
- JWT verification, sign-up, login, and any `identity` code (T007).
- The RLS auth context (T006): `SET LOCAL ROLE`, JWT claims, the application database role, the
  pooling mode, and changing what `DATABASE_URL` points to. It stays the local `postgres`
  superuser that `make up` writes.
- Any migration, table, row or change under `supabase/`. No ADR is needed.
- `packages/api-contracts/`, the Makefile contracts target and the `contract check` line of
  `scripts/verify.sh` (T012, in parallel). The one exception is the merge-time regeneration in
  AC 13, which is not build work.
- `apps/workers/` (T011). Its tests must still pass.
- Suppressing uvicorn's duplicate 500 traceback record (T003 S6 point 2). That is a change to the
  logging shape beyond the carried guidance; it becomes a board row if the reviewers want it.
- `HEAD /health` (405), `GET /health/` (307), trusted `X-Request-ID` sources, the server header
  and `nosniff`. These are the pre-deployment items in T003's Outcome.
- The `httpx` vs `httpx2` deprecation warning (T003 QA 12).
- CORS, rate limits, any route other than `/health`, port interfaces, any module code beyond empty
  packages, `LLMPort`, and any model call. This task makes **no** LLM calls.
- These files: `.env.example` (its `DATABASE_URL` line and comment are already true),
  `.gitignore`, root `pyproject.toml`, `package.json`, `pnpm-lock.yaml`, `apps/web/`, `packages/`,
  `.pre-commit-config.yaml`, `eslint.config.mjs`, `.prettierignore`.
- `tasks/BOARD.md` and `HANDOFF.md` (the orchestrator's).
- Never run `make down`, `supabase stop` or `supabase db reset`: the stack is shared with T012.

### Acceptance criteria
Unless an AC says otherwise, the stack is up (`make status` ends `STACK: up`) and this worktree has
the `.env` that `make up` writes. Never print values from `.env`. For the HTTP ACs, start the API
with
`uvr uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010 > "$SCRATCH/api.log" 2>&1 &`
and wait until `/health` answers. Stop every server you start.

1. **`DATABASE_URL` is required, secret and normalised.**
   - Run: `uvr pytest apps/api/tests -v -k "settings and database"`
   - Expect passing tests for:
     - missing, empty and wrong-scheme (`mysql://…`) values, each with its message;
     - `postgresql://` and `postgresql+psycopg://`, which both give an engine URL whose driver is
       `psycopg`;
     - a password sentinel that is absent from `repr(settings)`, `str(settings)` and the text of
       `settings.model_dump()`;
     - a malformed URL whose password sentinel is absent from `str(ValidationError)` (S1
       follow-through).
   - `grep -rniE "secret_key|publishable|anthropic|service_role" apps/api/src` prints nothing.

2. **A missing, empty or wrong-scheme `DATABASE_URL` stops the app with a clear message.**
   - `DATABASE_URL= uvr python -c "from aibos_api.app import create_app; create_app()"; echo "exit=$?"`
     exits non-zero, and the output contains `DATABASE_URL` and `make up`.
   - `DATABASE_URL=mysql://u:pw-sentinel@h/db uvr python -c "from aibos_api.app import create_app; create_app()" > "$SCRATCH/bad.txt" 2>&1; echo "exit=$?"; grep -c pw-sentinel "$SCRATCH/bad.txt"`
     exits non-zero, the output says only `postgresql://` is accepted, and the grep prints `0`.

3. **Health reports the database when it is up.**
   - `curl -si http://127.0.0.1:8010/health` returns `HTTP/1.1 200 OK`, an `x-request-id` header,
     and the body `{"status":"ok","database":"ok"}`.
   - Its access line in `$SCRATCH/api.log` has `"status": 200`.

4. **Health with an unreachable database: 503, within 5 s, nothing leaked.**
   - Start a second server on port 8011 with
     `DATABASE_URL=postgresql://aibos:pw-sentinel@127.0.0.1:1/aibos`, logging to
     `$SCRATCH/api-8011.log`.
   - `time curl -s -o "$SCRATCH/body" -w '%{http_code}\n' http://127.0.0.1:8011/health` prints
     `503` in under 5 s. The body has `"code":"database_unavailable"` and a `request_id` equal to
     the response header.
   - `grep -c pw-sentinel "$SCRATCH/body" "$SCRATCH/api-8011.log"` prints `0` for both files, and
     every line of the log parses as JSON.
   - Unit tests cover the same cases without the stack: a refused port (`127.0.0.1:1`), and a local
     TCP listener that accepts and never answers. The listener test proves that the connect
     timeout keeps the wait under 5 s.

5. **The session is one transaction and behaves correctly against real Postgres.**
   - Run: `uvr pytest tests/integration -v`
   - Expect at least these passing tests:
     - `/health` with the real settings reports `database: ok`.
     - `session_scope` commits on a normal exit.
     - It rolls back on an exception.
     - A transaction-local setting does not leak into the next transaction on the same
       connection.
     - A failing statement with a bound-parameter sentinel raises an error whose text does not
       contain the sentinel (`hide_parameters=True`).
   - `grep -rniE "create (temp |temporary )?table|insert into|update .* set|delete from|drop |truncate|alter " tests/integration`
     prints nothing: no rows, no DDL.

6. **Log fields cannot overwrite the core keys.**
   - Run: `uvr pytest apps/api/tests -v -k "fields"`
   - Expect a passing test that logs inside a bound request ID with
     `extra={"fields": {"level": "X", "request_id": "forged", "message": "forged", "ts": "x", "logger": "x"}}`
     and finds the real `level`, `logger`, `message`, `ts` and `request_id` in the JSON line.

7. **The integration stage is real in `make verify`.**
   - Run: `make verify` (Node 24, `/usr/bin/make`).
   - Expect, under `== integration ==`: the mypy success line for `tests/integration`, then
     `N passed` with no `skipped`.
   - There is no `SKIP integration` line. The other `SKIP` lines are unchanged unless T012 has
     merged.
   - The run ends `RESULT: pass` with exit 0.
   - The build log records the wall time of the whole run and of the integration stage.
   - `make integration` runs the same stage alone, and `make help` lists it.

8. **A stack that is down or unreachable is a failure, never a pass or a skip.** Simulate it with
   the environment; never run `make down`.
   - `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres make verify; echo "exit=$?"`
     - The unit `test` stage still passes.
     - The integration output says it cannot reach Postgres at `127.0.0.1:1` and to run
       `make up`.
     - The run ends `RESULT: fail at integration` and a non-zero exit (`verify.sh` exits 1;
       make reports it as `exit=2`; amended by the orchestrator after review C7/QA9).
   - `DATABASE_URL= make verify; echo "exit=$?"` fails at integration with the
     "DATABASE_URL is not set … run make up" message, and a non-zero exit (2 from make).
   - `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres uvr pytest tests/integration; echo "exit=$?"`
     exits non-zero with the same message and no `skipped`.

9. **Unit tests stay hermetic.**
   - `DATABASE_URL=postgresql://u:pw-sentinel@127.0.0.1:1/db LOG_LEVEL=ERROR uvr pytest apps/api/tests apps/workers/tests -q`
     passes, and `grep -n DATABASE_URL apps/api/tests/conftest.py` shows it in the scrubbed keys.
   - Docker is never stopped to show this (the stack is shared). The hostile-URL run above and
     AC 8's passing `test` stage stand in for "unit tests need no database".

10. **Nothing stops or resets the shared stack.**
    - `grep -rnE "make down|stack.sh down|supabase (stop|db reset)" tests/ apps/api/ scripts/verify.sh`
      prints nothing.
    - `git diff origin/main...HEAD -- Makefile | grep '^+' | grep -E "down|stop|reset"` prints
      nothing.

11. **The module packages exist and are empty.**
    - `ls apps/api/src/aibos_api/modules` lists exactly `__init__.py` plus the 12 module names.
    - `find apps/api/src/aibos_api/modules -type f | grep -v __pycache__ | wc -l` prints `13`.
    - `uvr python -c "import importlib; [importlib.import_module('aibos_api.modules.'+m) for m in 'identity audit llm brain proposals sources onboarding snapshots integrations tools receptionist simulation'.split()]; print('ok')"`
      prints `ok`.

12. **The docs are true, and the parallel split is respected.**
    - `apps/api/README.md` covers all of these:
      - `DATABASE_URL`
      - the session rule
      - `/health` with the database, and `database_unavailable`
      - `make integration`
      - the superuser note
      - the module convention, with the boundary check named as T016's
    - `grep -rn "integration T014\|until T014\|delivered by T014\|needs the stack only from T014" CLAUDE.md README.md docs/process .claude/skills scripts/verify.sh Makefile`
      prints nothing.
    - `grep -n "apps/api/src/aibos_api/modules" .claude/rules/api.md` prints the tightened line.
    - `git diff origin/main...HEAD -- README.md` changes only the "API" subsection and the
      integration words of the `make verify` row.
    - `git diff origin/main...HEAD -- scripts/verify.sh` shows exactly one changed line (the
      integration stage).
    - `git diff origin/main...HEAD -- Makefile` shows only the added T014 `integration` block and
      the integration words of the `verify:` help text.
    - `git diff --name-only origin/main...HEAD | grep -E '^(packages/|apps/web/|apps/workers/|supabase/|pyproject\.toml|package\.json|pnpm-lock\.yaml|\.env\.example|\.gitignore|\.pre-commit-config\.yaml|eslint\.config\.mjs|\.prettierignore)'`
      prints nothing before the ship step (AC 13 is the only allowed exception).

13. **Ship-time, not build work: the contract stays in sync with `/health`** (orchestrator
    decision 4).
    - T014 changes the `/health` response model (`database`) and adds a 503, so T012's exported
      OpenAPI and generated types change. Whichever of T014 and T012 merges second regenerates.
    - If T012 merged first, the orchestrator (or the builder at ship time):
      1. merges `origin/main` into this branch (no rebase);
      2. runs T012's generate target;
      3. commits only the regenerated output in `packages/api-contracts/`;
      4. records the exception in the pull request body.
    - Then `make verify` on the merged commit passes its `contract check` stage, and
      `git diff origin/main...HEAD --name-only -- packages/` lists only generated files.
    - If T014 merges first, nothing is needed here; T012 regenerates.

### Files likely touched
T014 owns `apps/api/`, `tests/integration/` and the `integration` line of `scripts/verify.sh`.
The shared root files are touched only in clearly separate T014 sections:

| Root file | What T014 changes |
|---|---|
| `uv.lock` | re-lock for `sqlalchemy[asyncio]` and `psycopg[binary]` (declared in `apps/api/pyproject.toml`) |
| `Makefile` | a new `integration` block (its own `.PHONY` line and target); the integration words of the `verify:` help text |
| `scripts/verify.sh` | the one `integration` line |
| `README.md` | the existing "API" subsection; the integration words of the `make verify` row |
| `CLAUDE.md` | line 82 only (integration words, and that `make verify` needs `make up`) |

Not touched: root `pyproject.toml` (no new dev dependency; T016 adds import-linter there),
`.env.example`, `.gitignore`, `package.json`, `pnpm-lock.yaml`, `packages/` (except AC 13 at ship
time).

Paths:
- `apps/api/pyproject.toml`
- `apps/api/README.md`
- `apps/api/src/aibos_api/app.py` (lifespan, engine on `app.state`)
- `apps/api/src/aibos_api/core/settings.py`
- `apps/api/src/aibos_api/core/db.py` (new)
- `apps/api/src/aibos_api/core/errors.py` (`database_unavailable`)
- `apps/api/src/aibos_api/core/health.py`
- `apps/api/src/aibos_api/core/logs.py` (S6 core keys)
- `apps/api/src/aibos_api/core/__init__.py` (docstring: add the database)
- `apps/api/src/aibos_api/modules/__init__.py` and
  `apps/api/src/aibos_api/modules/{identity,audit,llm,brain,proposals,sources,onboarding,snapshots,integrations,tools,receptionist,simulation}/__init__.py` (new)
- `apps/api/tests/conftest.py` (scrub `DATABASE_URL`; a test URL in the `app` fixture)
- `apps/api/tests/test_settings.py`, `test_health.py`, `test_correlation_and_logs.py`
- `apps/api/tests/test_db.py` (new, optional; unit cases for `core.db`)
- `tests/integration/conftest.py`, `tests/integration/test_database.py` (new; `.gitkeep` may go)
- `scripts/verify.sh`, `Makefile`, `uv.lock`, `README.md`, `CLAUDE.md` (sections above)
- `docs/process/testing.md` ("What exists now")
- `.claude/skills/verify/SKILL.md` (lines 5–7, 22)
- `.claude/rules/api.md` (first bullet)
- `docs/architecture/overview.md` (§3, one sentence)

### Test plan
Layers (`docs/process/testing.md`):
- **Unit:** `apps/api/tests`, runs in `make test`, no Docker.
- **Integration:** `tests/integration`, the new stage, against real local Postgres.
- Not applicable: tenant isolation (no tenant table), contract (T012; AC 13 at ship time),
  replay (T104), e2e, eval.

Unit cases:

| Area | Cases |
|---|---|
| Settings | `DATABASE_URL` missing, empty and wrong-scheme give their messages and never echo the value; `postgresql://` and `postgresql+psycopg://` are both normalised to the psycopg driver; the password sentinel is absent from `repr`, `str` and the dumped text; a malformed URL's sentinel is absent from `str(ValidationError)`; `load_settings` still reads the root `.env` path (the T003 test still passes); the forbidden key names are still absent |
| Engine and session | The engine URL driver is `psycopg`; `hide_parameters` is on; the connect timeout is set; the lifespan creates the engine and disposes of it at shutdown (`with TestClient(app)`); there is one engine on `app.state` |
| Health | A refused port gives 503 `database_unavailable` with a `request_id` equal to the header, a fixed message, and no sentinel in the body or the captured logs. A never-answering local TCP listener gives 503 in under 5 s (proves the timeout). The 200 path is shown at the integration layer, or in a unit test by overriding the database-check dependency; the build log says which |
| Logs | `fields` cannot overwrite `ts`, `level`, `logger`, `message` or `request_id`; the existing T003 log tests still pass |
| Hermeticity | `DATABASE_URL` is in the scrubbed keys; the whole unit suite passes with a hostile `DATABASE_URL` in the shell (AC 9) |
| Modules | All 12 packages import (a parametrised test, or AC 11's command) |

Integration cases (`tests/integration`, connecting through `load_settings()` and `core.db`):
- **Health:** `/health` with the real settings returns 200 with `database: ok`.
- **Commit:** a test engine with `pool_size=1, max_overflow=0`, so both scopes use the same
  connection. `session_scope` runs `set_config('aibos.t014_<uuid>', 'v', false)` and exits
  normally, and the next scope sees the setting.
- **Rollback:** the same, but the scope raises. The next scope sees the setting unset (Postgres
  rolls back a session-level `set_config` with the transaction).
- **No leak:** `set_config(..., true)` is visible inside the scope and absent in the next
  transaction on the same connection.
- **Hidden parameters:** `select cast(:p as integer)` with `p = "param-sentinel-<uuid>"` raises,
  and the sentinel is absent from `str(exc)`.
- **Cleanup:** reset the probe settings and dispose of the test engine. Names are unique per run,
  so a run in another worktree cannot collide.
- No tables, rows or DDL (AC 5's grep). Stack-down behaviour is shown by AC 8, not by a test.

Every new test must be seen to fail once. The builder breaks the code it guards (for example drops
`hide_parameters`, removes the timeout, lets `fields` win, or stops scrubbing `DATABASE_URL`) and
records in the build log that a test turned red.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel"). Confirmed by the
orchestrator.

- `reviewer`: always on the panel.
- `qa-reviewer`: the task adds a `make verify` stage (integration) and the first integration test
  layer.
- `security-reviewer`: the diff handles a secret and changes a public endpoint. The `DATABASE_URL`
  password must stay out of logs, envelopes, the settings `repr`, startup errors and SQL error
  text. `/health` now touches the database and gains a 503.
- No `ux-reviewer` (no UI) and no `eval-engineer` (no model calls).

### Risks and invariants at stake
- **Invariant 3 (no RLS-bypassing role on a user request).** `DATABASE_URL` is still the local
  `postgres` superuser.
  - This is acceptable only because there is no user data, no tenant table and no authenticated
    route. `/health` is not a user request.
  - The README and docstrings must not suggest that RLS applies.
  - Integration tests passing as `postgres` prove connectivity and transaction behaviour, not
    isolation (`testing.md` says a superuser test proves nothing about isolation).
  - T006 switches the role. Until then the database URL does not meet `.claude/rules/api.md`
    ("no superuser connection"); the README says so.
- **T006 compatibility.** One transaction per unit of work, no autocommit, no connection held
  across requests, and no session-level state set by application code. The commit and rollback
  tests set a session-level value only on their own test engine.
- **Leaking the password or parameters.** Four ways it can happen:
  - `str()` of a plain URL string shows the password.
  - Pydantic errors echo the input unless it is hidden.
  - SQLAlchemy errors carry bound parameters unless `hide_parameters=True`.
  - psycopg connection errors name the host and port, which is fine, but their text must not be
    copied into the envelope.

  ACs 1, 2, 4 and 5 cover these.
- **The async engine and the test event loop.** An `AsyncEngine` is tied to the loop it first
  connects on. With anyio's pytest plugin, create and dispose of engines inside each test (or use a
  matching fixture scope), or the second test fails with a closed-loop error. The conftest
  connectivity probe can be a short synchronous check.
- **Lifespan in unit tests.** T003's tests use `TestClient(app)` without `with`, so the lifespan
  does not run. Once the engine lives in the lifespan, tests that hit `/health` must use
  `with TestClient(app)`, or the route fails for the wrong reason.
- **The connect timeout.** psycopg's `connect_timeout` bounds connection establishment. Confirm
  against psycopg 3.3 that it also covers a server that accepts TCP and never answers (the
  never-answering-listener test). If it does not, also bound the check with `asyncio.timeout` and
  record why.
- **The gate's behaviour changes.**
  - From this task, `make verify` needs Docker and `make up`.
  - A fresh worktree or clone without `.env` fails at integration with "run make up".
  - Note for T005: CI must run `make up` before `make verify`.
- **Gate time.** `make verify` must stay under about five minutes. The never-answering-listener
  test adds about the timeout (seconds). Record the times.
- **Shared stack with T012.** The tests write nothing and use unique setting names. Never stop or
  reset the stack.
- **Merge with T012.** Both edit `scripts/verify.sh` (one line each), the `Makefile` (separate
  blocks) and the shared SKIP-list lines. Each task edits only its own stage's words, and the
  second to merge keeps both (merge, never rebase). The `/health` contract change is handled at
  ship time (AC 13).
- **Size.** About 580 lines. Stay within the listed files. Anything else is a deviation in the
  build log.

### Read first
- `CLAUDE.md`: hard rules, invariants, stack, commands.
- `tasks/T003-api-skeleton.md`: "Split to T014", the [B] items of the Brief, the Review section
  (S1, S6, QA 10 and the C notes), and the Outcome.
- `docs/architecture/overview.md`: §2 runtime boundaries, §3 module map, §6 invariants.
- `docs/decisions/ADR-001-modular-monolith-worker-voice-runtime.md` (the modules).
- `docs/decisions/ADR-003-tenant-isolation-rls-auth-context.md`: why one transaction per unit of
  work, and what T006 adds.
- `docs/decisions/ADR-008-ports-and-adapters-claude-dev-llm.md`: adapters live in the owning
  module.
- `docs/process/testing.md`, `docs/process/definition_of_done.md`, and
  `docs/process/workflow.md` ("Working in parallel", "The review panel", "Git rules").
- `.claude/rules/api.md`.
- `docs/references/`:
  - `python-api-stack.md`: SQLAlchemy 2.1, psycopg 3, async session rules.
  - `rls-from-fastapi.md`: the transaction-local pattern.
  - `supabase-local.md`: the local `DB_URL` form, port 54322.
- Code: `apps/api/src/aibos_api/**`, `apps/api/tests/**`, `apps/api/README.md`,
  `scripts/verify.sh`, `scripts/stack.sh` (`status`), `Makefile`.
- External docs (confirm against the installed versions):
  - SQLAlchemy on PyPI: https://pypi.org/project/SQLAlchemy/ (2.1.9 on 2026-11-16; extras
    include `asyncio`).
  - pydantic-settings precedence and `hide_input_in_errors`:
    https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/
  - psycopg connection parameters (`connect_timeout`): https://www.psycopg.org/psycopg3/docs/

### Open questions
None open. The orchestrator answered all four on 2026-11-28 (see Decisions). Nothing is for the
owner: nothing here is paid or needs an account or a secret, and the new packages are free and
run locally.

### Decisions
Recorded from the orchestrator, 2026-11-28, answering the planner's four open questions.

1. **Split, smaller cut.** T014 keeps the database session, the `/health` database check, the
   integration stage and the 13 empty module `__init__.py` files. The import-linter dependency,
   the boundary contracts, their tests and the gate wiring move to new row T016 (tags none,
   depends on T014). T006 and T011 keep depending on T014 only. The orchestrator adds the T016
   board row.
2. **SKIP wording on shared lines.** The shared lines are `README.md` line 56, `CLAUDE.md`
   line 82, `docs/process/testing.md`, the verify skill and the `Makefile` `verify:` help. Each
   task edits only its own stage's words, and the second to merge keeps both.
3. **Module placement.** `apps/api/src/aibos_api/modules/<name>` (T003's design). T014 tightens
   `.claude/rules/api.md` to match. `CLAUDE.md`'s layout names the modules without a path and
   needs no change.
4. **Contract drift.** Whichever of T014 and T012 merges second regenerates. If T014 is second,
   it merges `origin/main` in (no rebase), runs T012's generate target, commits only that output
   in `packages/api-contracts`, and records the exception in the pull request body. This is
   AC 13: a ship-time step, not build work.

### Split to T016
Proposed board row (the orchestrator adds it): **T016 — "API import-boundary check (ADR-001):
import-linter contracts for the 12 modules; split from T014"**. Tags none. Depends on T014.
Touches `apps/api` config and tests, root `pyproject.toml`, `uv.lock`, and `scripts/verify.sh`
only if its planner adds a stage. Estimated at about 280 lines (config ~90, tests ~150, docs ~40).
T016's planner starts from this section and renumbers the criteria.

**Design carried for T016**
- **Dependency.** `import-linter` goes in the root `[dependency-groups] dev`. It is the ADR-001
  boundary check and runs offline.
  - Latest is 2.17 (2026-11-18); 2.16 is 2026-11-06. Requires-Python >= 3.11.
  - PyPI flags a change of provenance for 2.17: the repository moved from
    `seddonym/import-linter` to `import-linter/import-linter`, and the release workflow changed.
    Confirm that the new repository is the same project, or pin `==2.16`, and record which.
  - It brings `grimp` (compiled wheels); record its version.
  - Rejected: a hand-written AST checker (more code to review, and relative imports and
    `TYPE_CHECKING` handling would be ours to get right), and `tach` or similar tools (another
    config format, with no advantage for 15 forbidden contracts).
- **Contracts.** Config in the root `pyproject.toml` under `[tool.importlinter]`, with
  `root_package = "aibos_api"`:
  1. Forbidden: `aibos_api.core` must not import `aibos_api.modules` or `aibos_api.app`.
  2. Forbidden: `aibos_api.modules` must not import `aibos_api.app`.
  3. Twelve forbidden contracts, one per module. `source_modules` is that module.
     `forbidden_modules` is every module **not** in its "May import" column in overview §3.
     `allow_indirect_imports = true`, so legal chains such as tools → snapshots → brain and
     receptionist → tools → integrations pass. Each contract's `name` names its module.
  4. `private_modules`: nothing outside a module's parent package may import its `_`-prefixed
     modules; siblings may. Use the non-private ancestor (`aibos_api` or `aibos_api.modules`) in
     `packages_with_private_modules`, not a `.*` wildcard: the docs warn that a wildcard breaks
     once a private module appears.

  That makes 1 + 1 + 12 + 1 = 15 contracts. Imports under `TYPE_CHECKING` count (keep the
  default).
- **Gate wiring.** T014's plan, which T016's planner may change:
  - `apps/api/tests/test_import_boundaries.py` runs the venv's `lint-imports`
    (`Path(sys.executable).parent / "lint-imports"`) from the repo root with `--no-cache`. The
    cache folder is not git-ignored.
  - It asserts exit 0 **and** the kept-contract count, so an emptied config fails.
  - It runs in `make test`, so it is part of `make verify`.
  - Alternatives: a `lint-imports` line in the shared `lint` recipe, or its own stage in
    `scripts/verify.sh`. Either touches a shared line, and the count assertion would still need
    a test.
- **Docs.**
  - `apps/api/README.md`: the boundary check, how to run it, and that `_` files are enforced
    private.
  - `docs/architecture/overview.md` §3: "CI checks imports" becomes true.
  - Optional: `docs/references/import-linter.md` with facts confirmed against the installed
    version.

**Criteria carried for T016**
- **The boundary check passes and is part of the gate.**
  - `uvr lint-imports --no-cache` exits 0 and reports 15 kept and 0 broken (or the number its
    build log explains).
  - `uvr pytest apps/api/tests/test_import_boundaries.py -v` passes, including the count check.
- **The boundary check fails on violations and allows legal imports.**
  - Automated violation tests. Each runs on a temporary copy of `aibos_api` placed first on
    `PYTHONPATH`, with `lint-imports --config <copy of the config>`:
    - identity imports brain (the identity contract breaks);
    - core imports a module (the core contract breaks);
    - proposals imports `brain._private` (only the private-modules contract breaks);
    - a module imports `aibos_api.app`.
  - Automated legal-import tests, on the same kind of copy:
    - proposals imports brain's public module;
    - the indirect chain tools → snapshots → brain;
    - a sibling imports its own `_private` module.
  - Manual check:
    1. Create `apps/api/src/aibos_api/modules/identity/probe.py` containing
       `import aibos_api.modules.brain`.
    2. Run `make verify`. It fails, and the output names the identity contract.
    3. Delete the file. `git status --porcelain` prints nothing.
- **The docs are true:** the README section on the boundary check, and the overview §3 sentence.
- **The parallel split is respected:** only T016's own paths.

**Risks carried for T016.** Confirm these against the installed version:
- the `private_modules` option name and its wildcard behaviour;
- the error for a contract that names a missing module;
- the `--config` option for the copy-based tests;
- the output format the count assertion parses.

Without `allow_indirect_imports = true`, legal chains break.

**Links (opened 2026-11-28)**
- https://import-linter.readthedocs.io/en/stable/contract_types/ (forbidden: `source_modules`,
  `forbidden_modules`, `allow_indirect_imports`, `as_packages` with default `True`,
  `ignore_imports`. Wildcards: `*` matches one level, `**` any depth, whole names only).
- https://import-linter.readthedocs.io/en/stable/contract_types/private_modules/
  (`type = "private_modules"`, optional `packages_with_private_modules`; dunder modules are not
  private; siblings may import; only direct imports are checked).
- https://pypi.org/project/import-linter/ (the versions and the provenance notice).

**Panel for T016 (proposed):** `reviewer`, and `qa-reviewer` (it adds a gate check and its tests).
`security-reviewer` is optional.

### Owner approval
Needed? No. The task has no `schema`, `security`, `paid` or `owner` tag and does not change scope.
The split is a board change made by the orchestrator. `security-reviewer` is on the panel because
the workflow table requires it for secrets and a public endpoint, not because of a tag.
· Given on: —

---

## Build log — written by `builder`

### What was built
Commits on `task/T014-api-db-session` (each ends with the Co-Authored-By line):
- `698d68c` database session, `DATABASE_URL`, `/health` check, module packages, tests.
- `c346d19` `make integration` target and the `integration` line of `scripts/verify.sh`.
- `1bf3e72` docs (README, `apps/api/README.md`, CLAUDE.md line 82, testing.md, verify skill, api rules, overview §3).

By file:
- `apps/api/pyproject.toml`, `uv.lock`: `sqlalchemy[asyncio]>=2.1,<2.2` and `psycopg[binary]>=3.3,<3.4`. Resolved
  (upload dates from `uv.lock`, all older than 24 h on 2026-11-28): sqlalchemy 2.1.9 (2026-11-16),
  psycopg and psycopg-binary 3.3.9 (2026-11-12), greenlet 3.5.6 (2026-09-14, pulled by the `asyncio`
  extra), tzdata 2026.6 (2026-10-28, pulled by psycopg). No other dependency.
- `core/settings.py`: `database_url: SecretStr` (empty default with `validate_default=True`, so a missing
  value reaches the validator and gets the "run make up" message). The validator strips, refuses empty,
  malformed and non-`postgresql` URLs with fixed messages (`from None`, value never echoed), and
  normalises to `postgresql+psycopg`. `Settings.engine_url` returns a SQLAlchemy `URL`.
- `core/db.py` (new): `create_engine` (`hide_parameters=True`, `connect_timeout=3`),
  `create_session_factory` (`expire_on_commit=False`), `session_scope` (`async with factory() as session,
  session.begin()`), `get_session` dependency.
- `app.py`: lifespan creates the engine and session factory on `app.state` and disposes of the engine at shutdown.
- `core/health.py`: `check_database` dependency (`SELECT 1` through `session_scope`; `SQLAlchemyError`/`OSError`
  become `AppError(database_unavailable, 503)` with fixed text; only the exception type is logged);
  `HealthResponse` gains `database`; the 503 is declared in the route's `responses` (`ErrorEnvelope`) so
  T012's OpenAPI export sees it.
- `core/errors.py`: `ErrorCode.DATABASE_UNAVAILABLE`. `core/logs.py`: the core keys win; a reserved key in
  `fields` is dropped (the simpler of the two options; the README says so).
- `modules/`: `__init__.py` plus 12 packages, each with a docstring from overview §3.
- Unit tests (`apps/api/tests`): `conftest.py` scrubs `DATABASE_URL` and has `make_settings`/`make_app`/`app`
  fixtures (the `app` fixture overrides `check_database` so tests of other things need no database);
  `test_settings.py` (14 DATABASE_URL cases plus the T003 tests updated), `test_health.py` (200 path with the
  overridden check; 503 for a refused port; 503 within 5 s for a listener that accepts and never answers),
  `test_db.py` (driver, `hide_parameters`, connect timeout, one engine in the lifespan and disposal, 12
  modules import), `test_correlation_and_logs.py` (`fields` cannot overwrite core keys).
- Integration (`tests/integration`, `.gitkeep` removed): `conftest.py` (`pytest_sessionstart` exits 1 with
  host and port only when `DATABASE_URL` is unusable or Postgres cannot be reached in 3 s; per-test engine
  fixture) and `test_database.py` (5 tests: real `/health`, commit, rollback, transaction-local no-leak,
  hidden parameters). The commit/rollback/no-leak tests prove the same connection with `pg_backend_pid()`.
- `Makefile` (`integration` block with its own `.PHONY`, plus `verify:` help words), `scripts/verify.sh` (one line).
- Docs as listed above. Wall time of `make verify` (stack up, warm caches): 12.5 s; `make integration` alone: 1.8 s.

Acceptance criteria, each run (stack up, Node 24):
1. `pytest apps/api/tests -k "settings and database"`: 14 passed. The `grep` for secret key names in `apps/api/src`: nothing.
2. `DATABASE_URL=` gives exit 1 with "DATABASE_URL is required. Run make up ..."; `mysql://...pw-sentinel...` gives exit 1,
   "only postgresql:// and postgresql+psycopg:// are accepted", and `grep -c pw-sentinel` prints 0.
3. `curl -si :8010/health`: `HTTP/1.1 200 OK`, `x-request-id`, body `{"status":"ok","database":"ok"}`; the access line has `"status": 200`.
4. Server on 8011 with the port-1 URL: `503`, body `{"error":{"code":"database_unavailable",...,"request_id":...}}` equal to the header,
   `grep -c pw-sentinel` prints 0 for the body and the log, every log line parses as JSON. A refused port answers in
   milliseconds. The unit test with the never-answering listener passes (3.0 s, under the 5 s the test asserts).
5. `pytest tests/integration`: 5 passed; the no-writes grep prints nothing.
6. `pytest -k fields`: the forged-fields test passes.
7. `make verify`: see below; `make integration` runs alone and `make help` lists it.
8. Port 1 URL: unit `test` stage passes, integration says "cannot reach Postgres at 127.0.0.1:1 ... Run make up", `RESULT: fail at integration`.
   Empty `DATABASE_URL`: "DATABASE_URL is not set ... Run make up", `RESULT: fail at integration`. Direct `pytest tests/integration` with the
   port 1 URL: exit 1, same message, no "skipped". Note: `make verify` itself exits **2** (GNU/BSD make reports 2 when a recipe fails;
   `verify.sh` exits 1). The brief says `exit=1`. This is the T003 gate's behaviour and unchanged here; the `RESULT:` line is the contract.
9. Hostile `DATABASE_URL` with `LOG_LEVEL=ERROR`: 106 passed. `DATABASE_URL` is in the scrubbed keys.
10. Both greps print nothing (after I reworded the Makefile help text, which first said "fails if it is down").
11. 13 files, 12 packages, import line prints `ok`.
12. README covers every item; the stale-words grep prints nothing; `verify.sh` has one changed line; the Makefile diff is the block plus the `verify:` help;
    the forbidden-paths grep prints nothing; `README.md` diff has two hunks (API subsection, `make verify` row).
13. Ship-time; not done here (see below).

Every new test was seen to fail (red), then the code restored:
- connect timeout removed: the never-answering test hung (killed after 40 s by my runner);
- `hide_parameters` removed: `test_db` hide-parameters test and the integration hidden-parameters test failed;
- `fields` let win: `test_logs_fields_cannot_overwrite_the_core_keys` failed;
- `DATABASE_URL` not scrubbed (hostile value in the shell): two settings tests failed;
- `hide_input_in_errors=False`: 6 settings tests failed (after I changed them to pass a plain string via the environment; with a `SecretStr` input they passed even then);
- `session_scope` without its own transaction: the commit test failed;
- the no-leak test with `set_config(..., false)`: failed;
- the 503 handling removed: both unhealthy-database tests failed with an unhandled 500.

### Decisions and deviations from the brief
- **Hidden-parameter integration test.** The brief's `select cast(:p as integer)` fails on the server with
  `invalid input syntax for type integer: "<value>"`, so the error text carries the sentinel whatever `hide_parameters` says.
  I use `select cast(:p as text) from "no_such_table_<uuid>"` instead: it fails for an unrelated reason and the value could only
  appear through SQLAlchemy's `[parameters: ...]`. The test also asserts the table name is in the error, so it cannot fail for another cause.
- **Pool size.** I did not use `pool_size=1, max_overflow=0`: the tests use `core.db.create_engine` exactly as the API does, and assert
  the same connection by comparing `pg_backend_pid()` before and after (one engine, sequential use, so the pool reuses its one connection).
- **Cleanup.** The commit test leaves a session-level setting on a pooled connection; disposing the engine closes it, so there is nothing to reset.
- **The 200 path in unit tests** is shown by overriding the `check_database` dependency (the `app` fixture); the real 200 is the integration test and AC 3.
- **Health-check design.** `check_database` is a route dependency (so it can be overridden); it calls `session_scope` directly, not `get_session`, so a
  failure at commit or connect is caught in one place. I did not add an `asyncio.timeout`: psycopg 3.3.9's `connect_timeout` does cover a server
  that accepts TCP and never answers (proved by the listener test, which hangs without it).
- **Startup error shape.** A bad `DATABASE_URL` ends with a pydantic traceback ending in the fixed message. I did not wrap `load_settings` to hide the traceback (brief allowed either).
- `ValidationError.errors()` (not `str()`) still contains the raw `input`; that is Pydantic's behaviour and nothing in the API prints it. The test covers `str` and `repr`.
- `tests/integration/.gitkeep` removed. `pnpm install --frozen-lockfile` was run once in this worktree (no lockfile change) because `apps/web` had no `node_modules`.
- Module docstrings wrap to two lines where the Responsibility text is over 88 columns (ruff E501); the brief said one line.
- Size: about 1,000 inserted lines excluding `uv.lock` and the task file, over the brief's 580 estimate: most is test code and README text.

### `make verify` output
Stack up, Node 24, after the last commit; `make verify` took 12.5 s in total (integration stage about 2 s). Blank lines and the
`httpx` deprecation warning lines are removed; nothing else.

```
$ /usr/bin/make verify
== doctor ==
  ok    uv          uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin)
  ok    python      Python 3.12.14 (/Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/.venv/bin/python)
  ok    node        v24.22.3
  ok    pnpm        12.23.0
  ok    gitleaks    8.30.1
  ok    pre-commit  pre-commit 4.7.0
  ok    docker      29.8.0 (daemon answers)
  ok    supabase    3.4.0 (pinned in package.json)
  ok    pre-commit-hook installed (/Users/giladmeidan/ai_recepcionist/.git/hooks/pre-commit)
doctor: all required tools present
== lint ==
uv run --locked --all-packages ruff check .
All checks passed!
uv run --locked --all-packages ruff format --check .
33 files already formatted
pnpm --config.verify-deps-before-run=error exec eslint --max-warnings 0 .
pnpm --config.verify-deps-before-run=error exec prettier --check .
Checking formatting...
All matched files use Prettier code style!
== typecheck ==
uv run --locked --all-packages mypy apps/api/src apps/workers/src apps/api/tests apps/workers/tests
Success: no issues found in 31 source files
pnpm --config.verify-deps-before-run=error -r run typecheck
Scope: 2 of 3 workspace projects
$ tsc --noEmit
$ NEXT_TELEMETRY_DISABLED=1 next typegen && tsc --noEmit
Generating route types...
✓ Types generated successfully
== test ==
uv run --locked --all-packages pytest
============================= test session starts ==============================
platform darwin -- Python 3.12.14, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48
configfile: pyproject.toml
testpaths: apps/api/tests, apps/workers/tests
plugins: platformdirs-4.14.9, anyio-4.16.0
collected 106 items
apps/api/tests/test_correlation_and_logs.py ............................ [ 26%]
.................                                                        [ 42%]
apps/api/tests/test_db.py ................                               [ 57%]
apps/api/tests/test_errors.py ............                               [ 68%]
apps/api/tests/test_health.py ....                                       [ 72%]
apps/api/tests/test_package.py .                                         [ 73%]
apps/api/tests/test_settings.py ..........................               [ 98%]
apps/workers/tests/test_package.py ..                                    [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
======================== 106 passed, 1 warning in 3.64s ========================
pnpm --config.verify-deps-before-run=error -r run test
Scope: 2 of 3 workspace projects
$ vitest run
 RUN  v5.1.2 /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/packages/ui
 Test Files  2 passed (2)
      Tests  7 passed (7)
   Start at  12:03:43
   Duration  115ms (import 52%, tests 22%, transform 17%, worker 8%)
$ vitest run
 RUN  v5.1.2 /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/apps/web
 Test Files  8 passed (8)
      Tests  46 passed (46)
   Start at  12:03:43
   Duration  230ms (import 43%, transform 32%, tests 16%, worker 8%)
== secrets ==
gitleaks git --redact --no-banner .
12:03PM INF 20 commits scanned.
12:03PM INF scanned ~1376099 bytes (1.38 MB) in 231ms
12:03PM INF no leaks found
== integration ==
uv run --locked --all-packages mypy tests/integration
Success: no issues found in 2 source files
uv run --locked --all-packages pytest tests/integration
============================= test session starts ==============================
platform darwin -- Python 3.12.14, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48
configfile: pyproject.toml
plugins: platformdirs-4.14.9, anyio-4.16.0
collected 5 items
tests/integration/test_database.py .....                                 [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
========================= 5 passed, 1 warning in 0.24s =========================
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract check ==
SKIP contract check - not implemented yet, delivered by T012
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
/usr/bin/make verify  11.88s user 1.83s system 109% cpu 12.497 total
```

### Fix pass (after the review panel)
Commits: `cdec439` (S2), `94b593c` (C1, C2, C4, C5, S1, QA1 to QA8), `cdec3af` (README: C1, C2, C3).
Because `db.py` carries several fixes at once, they share `94b593c`; the table says which test goes red for each.
"Red" below means: I mutated the code the item guards, ran the test with a hard stop, saw it fail, restored the code.

| Item | What changed | Test that fails without it | Red shown |
|---|---|---|---|
| C1 / S1 / QA1 | `/health` runs the probe as a task and waits at most 4 s (`CHECK_TIMEOUT_SECONDS`); `pool_timeout` 3 s; keepalives and `tcp_user_timeout`. On timeout the probe is cancelled and its cleanup runs in the background. README claim corrected. | `tests/integration`: `test_health_stalled_established_connection_is_503_in_time_then_recovers` (proxy freezes an established connection after one good check; 503 under 5 s; after thawing the next check is 200, a new connection reached the proxy, and `checkedout()` returns to 0). Unit: `test_health_twenty_concurrent_checks_against_a_silent_database_each_end_in_time` (20 parallel calls, each 503 under 5 s). | With the timeout set to 1000 s: both fail (the run took 34 s, no hang). Green: 8 integration, 119 unit. |
| C1 note: why a task | Plain `asyncio.timeout` around `session_scope` fired at 4 s but the response waited 12 s: cancelling a stalled query makes psycopg ask the server to cancel and wait up to 10 s, then drop the connection (`query not terminated after cancellation: closing connection`, measured). The connection is invalidated (the next check was 200 on a new connection), but the delay broke the 5 s promise, so the cleanup runs in the background. | same two tests | measured with a script before the change: `outer TimeoutError 12.01` |
| C2 | `SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]` in `core/db.py` (signature confirmed on FastAPI 0.165.0: `scope: Literal["function","request"]`). README documents it. | `test_db_session_dep_a_failed_commit_is_an_error_not_a_2xx` (fake session whose commit fails: 500, order begin, handler, commit, close). A second test pins the plain `Depends(get_session)` behaviour (200 with a failed commit), so a FastAPI change shows up. | `SessionDep` without `scope`: the first test fails. |
| C3 | README: `hide_parameters` drops only SQLAlchemy's `[parameters: ...]`; server text can repeat values, so driver text never goes into an envelope or a log message. | doc only | n/a |
| C4 | The rollback test records `pg_backend_pid()` inside and after and asserts they are equal. | `test_session_scope_rolls_back_on_an_exception` | `poolclass=NullPool`: fails (different connections). |
| C5 / QA5 | `pool_pre_ping=True`. | `test_health_recovers_after_the_server_drops_every_connection` (200, proxy closes every socket, 200). `test_health_is_503_while_the_database_is_down_and_200_once_it_is_back` (503 on a port with no listener, then 200 on the same app once the proxy starts). | `pool_pre_ping=False`: the first fails. |
| S2 | A host that is not a plain hostname (letters, digits, `.`, `_`, `-`) or an IP address is refused with the fixed malformed message. | `test_settings_database_url_a_password_tail_in_the_host_is_refused_unprinted` (3 values, including `postgresql://u:pwhead@pw-tail-sentinel@127.0.0.1:1/db`; the tail is absent from `str` and `repr` of the error), plus ordinary hosts accepted (`[::1]`, `db`, `my_db-1`, `host.docker.internal`). | host check disabled: 3 failures. |
| QA2 | The 503 test builds a URL with a distinctive user and asserts user, `127.0.0.1`, `port 1` and the sentinel are absent from the body and the captured logs, and that the `aibos_api.health` record has exactly the keys ts, level, logger, message, request_id, error. | `test_health_unreachable_database_is_503_with_a_fixed_envelope` | adding `"detail": str(exc)` to the log: fails. |
| QA3 | The silent-listener tests run in a daemon thread with a hard stop and fail with a message if it is still alive. The integration proxy tests use the same helper (`run_bounded`). | the same tests | timeout removed: the tests fail (the unit run took 9 s, the integration run 34 s) instead of hanging. In my first attempt the integration test did hang with the timeout removed, which is why `run_bounded` exists. |
| QA4 / C6 | The stack probe is a session-scoped autouse fixture (`stack_is_up`), not `pytest_sessionstart`. | run: `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres pytest tests` exits 1 and prints "cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up ..."; with an empty URL or the password-tail URL it prints "DATABASE_URL is not set ... Run make up"; no `skipped`; no sentinel. | not re-shown red: the old behaviour (exit 1, no message) is the reviewers' repro on `3cb8f58`. |
| QA6 | Kept `(SQLAlchemyError, OSError)`: `TimeoutError` is an `OSError`, so the timeout path now exercises the `OSError` branch (comment in the code). | the stalled and concurrent tests | catching only `SQLAlchemyError`: both fail. |
| QA7 | `pool_of(engine).checkedout() == 0` after a normal exit and after an exception. | commit and rollback tests | a `session_scope` that never closes: both fail (so does the commit, so this guard is a second signal). |
| QA8 | The conftest message prints the exception class name only, never its text. | seen in the QA4 run above | n/a |

Not done in this pass, as instructed: S3, S4, S5, C7 to C9, QA9.
Not shown red: the doc-only C3 and the old-behaviour half of QA4.
Deviation: the proxy helper (`FreezableProxy`) lives in `tests/integration/conftest.py`; the tests take it as `Any` because `conftest` cannot be imported from a test module under `--import-mode=importlib`.
Side note: while the probe is abandoned, its pooled connection stays checked out until the driver's cancel wait ends (up to about 10 s); during that time other checks use other connections or fail with a 503 after `pool_timeout`.

`make verify` after the fix pass (stack up, Node 24; 21 s in total, integration stage about 5 s):

```
$ /usr/bin/make verify
== doctor ==
  ok    uv          uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin)
  ok    python      Python 3.12.14 (/Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/.venv/bin/python)
  ok    node        v24.22.3
  ok    pnpm        12.23.0
  ok    gitleaks    8.30.1
  ok    pre-commit  pre-commit 4.7.0
  ok    docker      29.8.0 (daemon answers)
  ok    supabase    3.4.0 (pinned in package.json)
  ok    pre-commit-hook installed (/Users/giladmeidan/ai_recepcionist/.git/hooks/pre-commit)
doctor: all required tools present
== lint ==
uv run --locked --all-packages ruff check .
All checks passed!
uv run --locked --all-packages ruff format --check .
33 files already formatted
pnpm --config.verify-deps-before-run=error exec eslint --max-warnings 0 .
pnpm --config.verify-deps-before-run=error exec prettier --check .
Checking formatting...
All matched files use Prettier code style!
== typecheck ==
uv run --locked --all-packages mypy apps/api/src apps/workers/src apps/api/tests apps/workers/tests
Success: no issues found in 31 source files
pnpm --config.verify-deps-before-run=error -r run typecheck
Scope: 2 of 3 workspace projects
$ tsc --noEmit
$ NEXT_TELEMETRY_DISABLED=1 next typegen && tsc --noEmit
Generating route types...
✓ Types generated successfully
== test ==
uv run --locked --all-packages pytest
============================= test session starts ==============================
platform darwin -- Python 3.12.14, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48
configfile: pyproject.toml
testpaths: apps/api/tests, apps/workers/tests
plugins: platformdirs-4.14.9, anyio-4.16.0
collected 119 items
apps/api/tests/test_correlation_and_logs.py ............................ [ 23%]
.................                                                        [ 37%]
apps/api/tests/test_db.py ...................                            [ 53%]
apps/api/tests/test_errors.py ............                               [ 63%]
apps/api/tests/test_health.py .....                                      [ 68%]
apps/api/tests/test_package.py .                                         [ 68%]
apps/api/tests/test_settings.py ...................................      [ 98%]
apps/workers/tests/test_package.py ..                                    [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
======================== 119 passed, 1 warning in 7.50s ========================
pnpm --config.verify-deps-before-run=error -r run test
Scope: 2 of 3 workspace projects
$ vitest run
 RUN  v5.1.2 /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/packages/ui
 Test Files  2 passed (2)
      Tests  7 passed (7)
   Start at  12:23:54
   Duration  130ms (import 49%, transform 22%, tests 21%, worker 8%)
$ vitest run
 RUN  v5.1.2 /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48/apps/web
 Test Files  8 passed (8)
      Tests  46 passed (46)
   Start at  12:23:55
   Duration  324ms (import 46%, transform 30%, tests 16%, worker 8%)
== secrets ==
gitleaks git --redact --no-banner .
12:23PM INF 31 commits scanned.
12:23PM INF scanned ~1467633 bytes (1.47 MB) in 260ms
12:23PM INF no leaks found
== integration ==
uv run --locked --all-packages mypy tests/integration
Success: no issues found in 2 source files
uv run --locked --all-packages pytest tests/integration
============================= test session starts ==============================
platform darwin -- Python 3.12.14, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/giladmeidan/ai_recepcionist/.claude/worktrees/t014-api-db-session-4d0b48
configfile: pyproject.toml
plugins: platformdirs-4.14.9, anyio-4.16.0
collected 8 items
tests/integration/test_database.py ........                              [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
========================= 8 passed, 1 warning in 4.50s =========================
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract check ==
SKIP contract check - not implemented yet, delivered by T012
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
/usr/bin/make verify  11.14s user 2.44s system 63% cpu 21.279 total
```

### Not done / open questions
- AC 13 (regenerate `packages/api-contracts` after T012) is ship-time and not done: T012 has not merged. `/health` now returns `database` and documents a 503.
- Nothing pushed, no pull request opened.
- For T005: CI must run `make up` before `make verify`.
- `make verify` exits 2, not 1, on failure (see AC 8); not changed.
- If a 500 happens inside the check (not a `SQLAlchemyError` or `OSError`), the traceback logged by the middleware contains the driver message (host and port, never the password).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

Panel: `reviewer`, `security-reviewer`, `qa-reviewer`, all on commit 3cb8f58, run in parallel.
The panel agents returned their findings to the orchestrator, who recorded them here verbatim in
substance (three agents writing one file at once would race).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `core/health.py:31-33`, `core/db.py:27,33-38`, `apps/api/README.md:57` | `/health` is bounded only while opening a new connection. On a pooled connection that stops answering, `SELECT 1` waits with no limit; under pool exhaustion it waits the default 30 s `pool_timeout`. The README's "answers within 5 seconds even when the database … never replies" is untrue. | Freezable TCP proxy in front of local Postgres: first `/health` 200 in 0.02 s, then freeze; the second is still waiting after 15 s. Fix: `asyncio.timeout(4)` around the whole check; unit test that freezes after one good check; correct the README. | fixed in 94b593c, cdec3af |
| C2 | major | `core/db.py:52-56` | With FastAPI 0.165 the code after `yield` in a dependency runs after the response is sent, so `get_session` commits after the client has its 200; a failed commit shows as success (sets up invariant 8 to fail from T006 on). `get_session` has no test. | A yield dependency that raises after `yield` gives `200`; with `Depends(dep, scope="function")` it gives `500`. Fix: one sanctioned dependency that commits before the response (e.g. `SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]`), README note, unit test where the commit fails and the response is not 2xx. | fixed in 94b593c, cdec3af |
| C3 | minor | `apps/api/README.md:55-56` | "SQLAlchemy's error text never carries bound values" overclaims: `hide_parameters` drops only the `[parameters: …]` suffix; Postgres's own messages (`invalid input syntax … "<value>"`, unique-violation `DETAIL`) repeat values. | `select cast(:p as integer)` with `p="secret"` → `str(exc)` contains `secret`. Fix: reword; driver text must never reach an envelope or log message. | fixed in cdec3af |
| C4 | minor | `tests/integration/test_database.py:63-73` | The rollback test does not prove the next scope used the same connection, so it would pass even if `session_scope` committed on an exception. | Fix: capture `pg_backend_pid()` inside and after, assert equal (as the other two tests do). | fixed in 94b593c |
| C5 | minor | `core/db.py:33-38` | No `pool_pre_ping`: after Postgres drops connections (restart), the first `/health` is 503 though the DB is up. | Proxy closes sockets after first request: `200`, `503`, `200`. Fix: `pool_pre_ping=True`, or accept and note. | fixed in 94b593c |
| C6 | note | `tests/integration/conftest.py:21` | `pytest_sessionstart` in a non-root conftest does not run for `pytest tests`; the run still fails (5 failed, no skip) but loses the "run make up" message. | Same as QA4. | fixed in 94b593c (QA4) |
| C7 | note | AC 8 | `make verify` exits 2 (make), `verify.sh` exits 1; the `RESULT:` line is the contract. | Amend AC 8 wording. | not fixed — AC 8 wording amended by the orchestrator (make exits 2; `RESULT:` is the contract) |
| C8 | note | `docs/architecture/overview.md:70` | "CI checks imports" is untrue until T016 and T005. | Optional reword, or leave for T016. | not fixed — left for T016 |
| C9 | note | build log | About 1,000 inserted lines vs 580 estimated, mostly tests and README. | For the orchestrator. | noted |

Verdict: changes needed (C1, C2).

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `core/health.py:31`, `core/db.py:34-37` | Public `/health` has no overall bound and uses the shared pool: a stalled pooled connection hangs (61.6 s measured); concurrent calls exhaust the pool then wait 30 s; `localhost` costs 2 × 3 s (v6 + v4). Unauthenticated callers can starve every future route during a DB stall. | Proxy on 15433, freeze after first 200: access line `"status": 200, "duration_ms": 61605`. Silent listener on `localhost`: one call 503 in 6.0 s; 40 concurrent: 15 at 6 s, 10 at 30 s, 15 at 36 s. Fix: `asyncio.timeout(~4)` around checkout+connect+`SELECT 1`+commit; prove a cancelled connection is invalidated (next `/health` after unfreeze is 200); consider `pool_pre_ping`, small `pool_timeout`, keepalives / `tcp_user_timeout`; unit test with a stalled established connection. | fixed in 94b593c |
| S2 | minor | `core/settings.py:52-55`, `tests/integration/conftest.py:43` | A password with an unencoded `@` is split; its tail becomes the host and is printed by the integration conftest and in psycopg's error text. | `DATABASE_URL='postgresql://u:pwhead@pw-tail-sentinel@127.0.0.1:1/db' uvr pytest tests/integration` prints `cannot reach Postgres at pw-tail-sentinel@127.0.0.1:1`. Fix: refuse a host containing `@` (or not a valid hostname/IP) with the fixed malformed message; test. | fixed in cdec439 |
| S3 | note | `core/settings.py:52-62` | The URL query string passes unchecked as connect kwargs: `?password=` is shown by `repr(engine_url)` (docstring at :62 overclaims); `?host=` redirects; `?async_creator_fn=x` reaches SQLAlchemy internals (500). Operator-set, not exploitable today. | Allow-list query keys or refuse a query string; can wait for T006 / pre-deploy. | not fixed — pre-deployment follow-up row |
| S4 | note | `core/db.py:34-37` | No TLS policy (libpq `sslmode=prefer`); libpq also reads `PG*` env and `~/.pgpass`. | Pre-deploy: `sslmode=verify-full` outside `APP_ENV=local`. | not fixed — pre-deployment follow-up row |
| S5 | note | `core/health.py:44-48` | Public, unthrottled `/health` costs a DB transaction per call and reveals DB state. Acceptable for Phase 0. | Pre-deploy: rate limit or keep the DB check off the public edge. | not fixed — pre-deployment follow-up row |

Secret handling found sound (14 URL shapes fuzzed through `repr`/`str`/`model_dump`/`ValidationError`/engine; startup errors; 503 and 500 envelopes and logs; one engine; log-field precedence; hermetic unit tests; lockfile adds only greenlet 3.5.6, psycopg/psycopg-binary 3.3.9, sqlalchemy 2.1.9, tzdata 2026.6, all hashed and older than 24 h).

Verdict: changes needed (S1).

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| QA1 | major | `apps/api/tests/test_health.py:99`, `core/db.py:37` | "503 within 5 s" is tested with one request only; under concurrency it is false (brief lists concurrent requests as an unhappy path). `connect_timeout` covers only connect; a stall after auth has no bound. | 40 concurrent `/health` against a silent listener: all 503, slowest `duration_ms` 33003. Fix: bound the check (`pool_timeout`, `asyncio.timeout(4)` or `statement_timeout`) and a test with ~20 parallel requests, each under 5 s. | fixed in 94b593c |
| QA2 | minor | `apps/api/tests/test_health.py:48-58` | The no-leak-in-logs assertion checks only the password, which libpq text never contains; host, port and user are not checked in logs. | Adding `"detail": str(exc)` to the health warning leaves all 4 health tests green. Fix: assert `127.0.0.1`, `:1` and the user are absent from captured logs; the `aibos_api.health` record has no keys beyond `error`. | fixed in 94b593c |
| QA3 | minor | `apps/api/tests/test_health.py:99` | Removing the connect timeout makes the silent-listener test hang forever instead of failing (no `pytest-timeout`). | Fix: run the request in a thread and `join(8)`, fail if alive; or add `pytest-timeout`. | fixed in 94b593c |
| QA4 | minor | `tests/integration/conftest.py:24` | The fail-not-skip guard (`pytest_sessionstart`) does not run for `pytest tests`; it still fails but without the "run make up" message. | Port-1 URL, `pytest tests`: exit 1, "5 failed". Fix: session-scoped autouse fixture calling `pytest.exit`, or document. | fixed in 94b593c |
| QA5 | minor | `tests/integration/test_database.py:36` | No test shows recovery (503 then 200 on the same app); no `pool_pre_ping`. | Suggest `pool_pre_ping=True` and a unit test with a listener that starts after the first 503. | fixed in 94b593c |
| QA6 | note | `core/health.py:30` | The `OSError` branch is never exercised (mutating it to `except SQLAlchemyError` stays green). | Test it or drop it. | fixed in 94b593c (timeout path exercises the OSError branch) |
| QA7 | note | `tests/integration/test_database.py` | `session_scope` is never shown to return its connection (`engine.pool.checkedout() == 0` after normal exit and after an exception). | Add the assertion. | fixed in 94b593c |
| QA8 | note | `tests/integration/conftest.py:33-42` | Any `psycopg.Error` (wrong password, unknown DB) prints "cannot reach Postgres", misleading when reachable. | Optional: print the exception class name only. | fixed in 94b593c |
| QA9 | note | AC 8 | `make verify` exits 2, not 1. | Same as C7. | not fixed — same as C7 |

Mutations that went red: `hide_parameters=False`, always-commit, never-commit, check removed, host in the 503 message. The builder's `cast(:p as text) from "<missing table>"` swap still proves `hide_parameters`.

Verdict: changes needed (QA1; QA2, QA3 fix or accept).

### Fix check — orchestrator

Read the fix diff (`82aaded..4e6e904`) against each major. C1/S1/QA1: `check_database` runs the probe as a task and waits at most 4 s (`asyncio.wait`), maps the timeout to the same 503, and leaves the driver's cancel cleanup in the background; `pool_timeout=3`, `pool_pre_ping=True`, keepalives set; integration test with a frozen proxy (503 in time, then 200 on a fresh connection, `checkedout()` back to 0) and a 20-concurrent unit test. C2: `SessionDep` uses `Depends(get_session, scope="function")`; a unit test shows a failed commit gives 500, and a second pins the plain-`Depends` behaviour. All three majors are addressed. Accepted side effect: an abandoned probe holds its pooled connection for up to about 10 s while psycopg cancels the query (build log).

---

## Verification — written by `verifier`

Commit under test: `e58a348` (branch `task/T014-api-db-session`, worktree clean, Node 24.22.3, stack up: `make status` ends `STACK: up`). Servers were started on ports 8010, 8011, 8015 (plus a freezable TCP proxy on 15433 in front of the local Postgres) and 8016; all were stopped (`lsof` shows no listener on any of them). No `.env` value was read or printed. `make down`, `supabase stop` and `db reset` were not run; a down database was simulated only with `DATABASE_URL` overrides.

Per acceptance criterion: the command or steps, and the actual output.

### make verify (Node 24, `/usr/bin/make`)

```
$ /usr/bin/make verify        (27.5 s wall; exit 0)
== doctor ==      ... doctor: all required tools present
== lint ==        ruff: All checks passed! / 36 files already formatted / prettier: All matched files use Prettier code style!
== typecheck ==   mypy: Success: no issues found in 34 source files ; tsc: packages/ui, packages/api-contracts, apps/web Done
== test ==        ======================= 158 passed, 1 warning in 14.34s =======================
                  vitest: api-contracts 2 passed, ui 7 passed, web 46 passed
== secrets ==     INF 25 commits scanned.  INF no leaks found

== integration ==
uv run --locked --all-packages mypy tests/integration
Success: no issues found in 2 source files
uv run --locked --all-packages pytest tests/integration
collected 8 items
tests/integration/test_database.py ........                              [100%]
========================= 8 passed, 1 warning in 4.45s =========================

== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009

== contract-check ==
uv run --locked --all-packages python packages/api-contracts/scripts/contracts.py check
contract-check: in sync (openapi.json, src/schema.ts)

== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104

RESULT: pass
```

Only T009 and T104 print SKIP. `grep -c "SKIP integration"` on the output prints `0`.

### AC1 — PASS
```
$ uvr pytest apps/api/tests -v -k "settings and database"
... 23 PASSED (missing, empty x2, wrong scheme x3, malformed x3, both schemes use psycopg x2,
    password absent from every text form, tail-in-host x3, ordinary hosts x6 ...)
================= 23 passed, 94 deselected, 1 warning in 0.12s =================
$ grep -rniE "secret_key|publishable|anthropic|service_role" apps/api/src
(no output; grep exit 1)
```

### AC2 — PASS
```
$ DATABASE_URL= uvr python -c "from aibos_api.app import create_app; create_app()"; echo "exit=$?"
pydantic_core._pydantic_core.ValidationError: 1 validation error for Settings
database_url
  Value error, DATABASE_URL is required. Run make up to start the local database. [type=value_error]
exit=1
$ DATABASE_URL=mysql://u:pw-sentinel@h/db uvr python -c "..." > bad.txt 2>&1; echo "exit=$?"; grep -c pw-sentinel bad.txt
exit=1
  Value error, DATABASE_URL must be a postgresql:// URL; only postgresql:// and postgresql+psycopg:// are accepted. [type=value_error]
0
```

### AC3 — PASS
```
$ curl -si http://127.0.0.1:8010/health
HTTP/1.1 200 OK
x-request-id: 7f5711ff55314487973bfb05388d1dca
{"status":"ok","database":"ok"}
api.log: {"ts": "...", "level": "INFO", "logger": "aibos_api.access", "message": "request", "request_id": "7f5711ff...", "method": "GET", "path": "/health", "status": 200, "duration_ms": 3.77}
```

### AC4 — PASS
Server on 8011 with `DATABASE_URL=postgresql://aibos:pw-sentinel@127.0.0.1:1/aibos`.
```
$ curl -s -D hdr -o body -w '%{http_code}\n' http://127.0.0.1:8011/health      -> 503  (curl time_total 0.0023 s; refused port)
body: {"error":{"code":"database_unavailable","message":"The database is unavailable.","request_id":"4a9a9902d1fa4224ad7994d855c6d82b"}}
hdr:  x-request-id: 4a9a9902d1fa4224ad7994d855c6d82b                              (equals body request_id)
$ grep -c pw-sentinel body api-8011.log            -> body:0   api-8011.log:0
every log line parses as JSON: True
log: {"level": "WARNING", "logger": "aibos_api.health", "message": "database check failed", "request_id": "41955e13...", "error": "OperationalError"}
20 concurrent requests to 8011: all 503, slowest 0.017 s
```
Unit tests for the refused port and the silent listener: `test_health_unreachable_database_is_503_with_a_fixed_envelope`, `test_health_database_that_never_answers_is_503_within_five_seconds`, `test_health_twenty_concurrent_checks_against_a_silent_database_each_end_in_time` all PASSED (24 passed across `test_db.py` + `test_health.py`).

### AC5 — PASS on the tests; FAIL on the literal grep (docstring false positive)
```
$ uvr pytest tests/integration -v
test_health_with_the_real_settings_reports_the_database_ok PASSED
test_session_scope_commits_on_a_normal_exit PASSED
test_session_scope_rolls_back_on_an_exception PASSED
test_a_transaction_local_setting_does_not_leak_into_the_next_transaction PASSED
test_a_failing_statement_does_not_show_its_bound_parameters PASSED
test_health_stalled_established_connection_is_503_in_time_then_recovers PASSED
test_health_recovers_after_the_server_drops_every_connection PASSED
test_health_is_503_while_the_database_is_down_and_200_once_it_is_back PASSED
========================= 8 passed, 1 warning in 4.42s =========================
$ grep -rniE "create (temp |temporary )?table|insert into|update .* set|delete from|drop |truncate|alter " tests/integration
tests/integration/conftest.py:82:    """A TCP proxy in front of the real Postgres that can stall or drop connections.
```
The AC says this grep prints nothing; it prints one line. It is the word "drop" in a docstring about the TCP proxy, not SQL. There are no rows or DDL, so the intent holds; the AC's regex is the only thing that fails.

### AC6 — PASS
```
$ uvr pytest apps/api/tests -v -k "fields"
test_correlation_and_logs.py::test_logs_fields_cannot_overwrite_the_core_keys PASSED
test_settings.py::test_settings_source_declares_no_secret_key_fields PASSED
2 passed, 115 deselected
```

### AC7 — PASS
`make verify` output is above: under `== integration ==` the mypy success line, then `8 passed` with no `skipped`; no `SKIP integration`; `RESULT: pass`, exit 0. The other SKIPs are T009 and T104 only (T012 has merged, so no contract SKIP). Wall time of the whole run 27.5 s (the integration stage itself: pytest 4.45 s). `make integration` alone: `8 passed, 1 warning in 4.41s`. `make help` lists it: `integration     Integration tests against the local Postgres (needs make up; fails if Postgres is unreachable)`; `verify` help text says `integration (needs make up)`.

### AC8 — PASS (amended wording: non-zero exit; make reports 2)
```
$ DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres make verify; echo "exit=$?"
== test ==  ... 158 passed, 1 warning in 14.06s        (unit test stage still passes)
== integration ==
! _pytest.outcomes.Exit: integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up (the stack must be running). !
RESULT: fail at integration
exit=2
$ DATABASE_URL= make verify; echo "exit=$?"
! _pytest.outcomes.Exit: integration: DATABASE_URL is not set (or is not a postgresql:// URL). Run make up, which writes it to the root .env. !
RESULT: fail at integration
exit=2
$ DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres uvr pytest tests/integration; echo "exit=$?"
! _pytest.outcomes.Exit: integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up (the stack must be running). !
exit=1       (no "skipped", "passed" or "failed" counts in the output)
```

### AC9 — PASS
```
$ DATABASE_URL=postgresql://u:pw-sentinel@127.0.0.1:1/db LOG_LEVEL=ERROR uvr pytest apps/api/tests apps/workers/tests -q
119 passed, 1 warning in 7.45s
$ grep -n DATABASE_URL apps/api/tests/conftest.py
14:_ENV_KEYS = ("APP_ENV", "LOG_LEVEL", "DATABASE_URL")
```

### AC10 — PASS
```
$ grep -rnE "make down|stack.sh down|supabase (stop|db reset)" tests/ apps/api/ scripts/verify.sh
(no output; exit 1)
$ git diff origin/main...HEAD -- Makefile | grep '^+' | grep -E "down|stop|reset"      (no output)
$ git diff origin/main..HEAD  -- Makefile | grep '^+' | grep -E "down|stop|reset"      (no output)
```
How the diff checks were read: `origin/main` is now `71c6c28` (#11, docs only), newer than the T012 merge (`3011013`) that is in this branch; `git merge-base origin/main HEAD` is `3011013`. The three-dot form is the branch's own change and is the one to trust. The two-dot form (`origin/main..HEAD`) matches it for README.md, Makefile, scripts/verify.sh and `packages/`; the only difference between the two forms is three docs-only files from #11 (`.claude/skills/next-task/SKILL.md`, `docs/process/agents.md`, `docs/process/workflow.md`), which show as reversed in the two-dot form only because #11 is not merged in. Not a T014 change; merging main again before the pull request removes the artefact.

### AC11 — PASS
```
$ ls apps/api/src/aibos_api/modules
__init__.py audit brain identity integrations llm onboarding proposals receptionist simulation snapshots sources tools
$ find apps/api/src/aibos_api/modules -type f | grep -v __pycache__ | wc -l
13
$ uvr python -c "import importlib; [importlib.import_module(...)...]; print('ok')"
ok
```
(The 12 names are listed alongside `__init__.py`. Note `identity` and `sources` `__init__.py` files have 3 lines; the rest 1. Still "empty" of code.)

### AC12 — PASS (with the interpretation in AC10)
```
apps/api/README.md term counts (case-insensitive grep -c): DATABASE_URL 6, session 9, database_unavailable 2, make integration 1, superuser 1, T016 1, module 10
$ grep -rn "integration T014\|until T014\|delivered by T014\|needs the stack only from T014" CLAUDE.md README.md docs/process .claude/skills scripts/verify.sh Makefile
(no output; exit 1)
$ grep -n "apps/api/src/aibos_api/modules" .claude/rules/api.md
8:- One package per module under `apps/api/src/aibos_api/modules/<name>`: identity, brain,
$ git diff origin/main...HEAD --stat -- README.md scripts/verify.sh Makefile
README.md 9 insertions(+), 3 deletions(-) | scripts/verify.sh 1 insertion(+), 1 deletion(-) | Makefile 9 insertions(+), 1 deletion(-)
verify.sh:  -skip_stage "integration" T014   /   +run_stage integration
README.md:  the integration words of the make verify row, the /health example line, and the API paragraph (DATABASE_URL, 503, make up) only
Makefile:   the verify: help text, plus the T014 `integration` block (mypy tests/integration, pytest tests/integration)
$ git diff --name-only origin/main...HEAD | grep -E '^(packages/|apps/web/|apps/workers/|supabase/|pyproject\.toml|package\.json|pnpm-lock\.yaml|\.env\.example|\.gitignore|\.pre-commit-config\.yaml|eslint\.config\.mjs|\.prettierignore)'
packages/api-contracts/openapi.json
packages/api-contracts/src/schema.ts
packages/api-contracts/tests/test_contracts.py
```
The `packages/` check prints three files, which is AC 13's allowed exception (and the one approved test line). I did not read the README prose beyond the diff above and the term counts.

### AC13 — PASS
```
$ git merge-base --is-ancestor 3011013 HEAD   (T012 merged first: e6593f6 merges origin/main at 3011013)
$ make contract-check
contract-check: in sync (openapi.json, src/schema.ts)
$ git diff origin/main..e58a348 --stat -- packages/
 packages/api-contracts/openapi.json            | 111 ++++++++++++++++++++++++-
 packages/api-contracts/src/schema.ts           |  42 ++++++++++
 packages/api-contracts/tests/test_contracts.py |   1 -
 3 files changed, 152 insertions(+), 2 deletions(-)
```
`git diff 9533e4c..e58a348 --stat -- packages/` lists 10 files (README, package.json, scripts/contracts.py, tests/conftest.py, index.ts and the rest) because `9533e4c` predates the T012 merge, so that range contains all of T012. Against main (`origin/main..e58a348` and `e6593f6..e58a348` give identical output) it is exactly `openapi.json`, `src/schema.ts` and the one deleted line in `test_contracts.py` (`assert len(schemas["ErrorCode"]["enum"]) == 5`).
```
openapi.json /health get responses: ['200', '503']
503: {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}}, "description": "Service Unavailable"}
HealthResponse: {"properties": {"database": {"const": "ok", ...}, "status": {"const": "ok", ...}}, "required": ["status", "database"], ...}
```
The pull request body must record the exception (orchestrator's step; not checked here).

### Fix-pass behaviour — PASS
Live, on port 8015, with a freezable TCP proxy (15433) in front of the local Postgres (`postgres:postgres` test credentials from the task file):
```
before freeze:   {"status":"ok","database":"ok"} 200 0.0038 s
frozen, 2 sequential:   503 4.002 s   503 3.007 s
frozen, 20 concurrent:  all 503; durations_ms from the access log: 3000.69 ... 3005.97 (15 requests), 4001.29 ... 4002.45 (7 requests); max 4.002 s
unfrozen, 6 calls 2 s apart:  200 0.0037 s, 200, 200, 200, 200, 200   (503 -> 200 recovery)
```
Healthy path: 40 concurrent `/health` against the real database on 8016, all `200`.
SessionDep commits before the response (unit tests, all PASSED): `test_db_session_dep_a_failed_commit_is_an_error_not_a_2xx`, `test_db_session_dep_success_is_a_200_after_the_commit`, and `test_db_a_plain_get_session_dependency_commits_after_the_response_is_sent` (pins why `scope="function"` is needed). Integration: `test_health_stalled_established_connection_is_503_in_time_then_recovers`, `test_health_recovers_after_the_server_drops_every_connection`, `test_health_is_503_while_the_database_is_down_and_200_once_it_is_back` PASSED.

### Two things a real user would do that the brief did not list
1. `POST /health` and `HEAD /health` on the live server: `POST` gives `{"error":{"code":"method_not_allowed",...,"request_id":"d92c..."}} 405` (envelope, request id present); `HEAD` gives `405`. Health probes that use HEAD (some load balancers) would see a 405. Not a defect against the brief; worth knowing for deployment.
2. A client-supplied `x-request-id: ../../etc/passwd` on `/health`: the response carries a fresh generated id (`x-request-id: e78568cd3fb6496996e8826444e4f37b`), the hostile value is not echoed.

Also observed: under a stalled connection the 503 arrives at 3 to 4 s, not instantly, and abandoned probes hold a pooled connection for a while (build log records this accepted side effect); the second request in a burst still answered in about 3 s, so the pool did not starve.

### Definition-of-done lines not met

Every task:
- [x] Every acceptance criterion shown working with evidence: AC1 to AC13 pass. The one literal miss is AC5's "no output" grep (one docstring line, see AC5); the AC's intent holds.
- [x] `make verify` passes on the branch, output pasted above (`RESULT: pass`; integration 8 passed; contract-check in sync; only T009 and T104 SKIP).
- [x] New behaviour has tests (settings, db, health, session dep, integration).
- [x] Review panel ran its one round; the three majors (C1/S1/QA1, C2) are recorded fixed and re-seen working above. Not met in full: the minors/notes left "not fixed" (C8 reword left for T016; S3, S4, S5 "pre-deployment follow-up row") need board rows, and `tasks/BOARD.md` on this branch has no T016 row and no row for S3 to S5 (`grep -c T016 tasks/BOARD.md` prints `0`). The orchestrator owns the board; this line is open until they exist.
- [x] Nothing outside the brief changed (diffs above match the AC12 list; the packages exception is AC13). The build log says about 1,000 inserted lines against the 580 estimate (C9, noted by review).
- [x] No secrets, real customer data or commented-out code: gitleaks `no leaks found`; I did not audit every diff line for commented-out code.
- [x] Docs the change made untrue are updated (CLAUDE.md, README.md, `.claude/skills/verify/SKILL.md`, `.claude/rules/api.md`, `docs/process/testing.md`, `apps/api/README.md`; stale-wording grep is empty). Known leftover: `docs/architecture/overview.md` "CI checks imports" is untrue until T016/T005 (C8, deliberately left).
- [ ] Pull request merged with green CI, board row moved to `done`, Outcome section: NOT MET yet; those are the orchestrator's steps after this verification.

Tag-specific lines: the task has no `schema`, `security`, `ai`, `ui` or `spike` tag, so none apply (the security-reviewer sat on the panel anyway; its major S1 is fixed and seen working above).

---

## Outcome — written by the orchestrator

Draft by the T014 task session. Under the owner rule in workflow.md (PR #11) the orchestrator
owns `tasks/BOARD.md` and `HANDOFF.md`; the changes proposed for them are below, not applied.

- Merged as: squash of pull request #12 (commit on `main` named in the Done table row). Board
  and `HANDOFF.md` changes above applied by the orchestrator on this branch; `origin/main` (PR #11,
  docs) merged in again by the orchestrator.
- Merge-second steps done on this branch (the orchestrator asked for them before PR #11 changed
  the rule, then said to keep them): `origin/main` (T012, PR #10) merged in as e6593f6, no
  rebase; conflicts in `CLAUDE.md`, `Makefile`, `README.md` and `docs/process/testing.md`
  resolved by keeping both sides. `make contracts` output committed alone (26bdec0). One
  approved line deleted from T012's `packages/api-contracts/tests/test_contracts.py`
  (e58a348): the hard-coded `ErrorCode` count of 5, which the equality assert above it already
  covers. AC 5's no-DDL grep matched the word "drop" in a test docstring; reworded after
  verification (comment only).
- Proposed board changes:
  - T014 row: Status `done`; text "API database session, `/health` DB check, `make verify`
    integration stage, module packages (split: import-boundary check → T016)".
  - New Phase 0 row **T016** "API import-boundary check: import-linter contracts (ADR-001) and
    their verify wiring; split from T014, criteria in `tasks/T014-api-db-session.md`
    "Split to T016"" · tags — · depends on T014 · touches `apps/api` config, `pyproject.toml`,
    `uv.lock`, `scripts/verify.sh` if it adds a stage. It also makes overview §3's "CI checks
    imports" true (review C8; CI itself is T005).
  - Done table: "T014 | API database session | 2026-11-28, pull request #<n>".
  - Pre-deployment follow-ups (security review S3–S5, no row of their own yet; add to the M4
    list with T003's): allow-list `DATABASE_URL` query keys (S3); require
    `sslmode=verify-full` outside `APP_ENV=local` (S4); rate-limit `/health` or keep its DB
    check off the public edge (S5). Also seen by the verifier: `HEAD /health` is 405 (already
    on T003's list).
- Proposed HANDOFF lines:
  - Under "Where things stand": **T014 (API database session), pull request #<n>.**
    `DATABASE_URL` is required and held as a secret; one async engine
    (`hide_parameters`, `pool_pre_ping`, 3 s connect and pool timeouts); `session_scope` is one
    transaction; routes take `SessionDep` (commits before the response). `GET /health` returns
    `{"status":"ok","database":"ok"}`, or `503 database_unavailable` within about 4 s even on a
    stalled connection. `make verify` runs the integration stage (`make integration`) and now
    needs `make up` first; a down stack fails, never skips. The 12 ADR-001 module packages
    exist, empty, under `aibos_api.modules`.
  - Under "Next": T016 (import-boundary check) after T014; T005 (CI, `owner`) must run
    `make up` before `make verify`; T006 and T011 are unblocked.
- Follow-up tasks created: T016 (proposed above).
- Docs, rules or skills changed because of what we learned: `.claude/rules/api.md` module path
  tightened to `apps/api/src/aibos_api/modules/<name>`; README and `apps/api/README.md` say the
  gate needs the stack; no process change.
