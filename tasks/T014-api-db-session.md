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
     - The run ends `RESULT: fail at integration` and `exit=1`.
   - `DATABASE_URL= make verify; echo "exit=$?"` fails at integration with the
     "DATABASE_URL is not set … run make up" message, and `exit=1`.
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
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
