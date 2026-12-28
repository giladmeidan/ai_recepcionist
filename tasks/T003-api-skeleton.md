---
id: T003
title: API skeleton
group: phase-0
track:
tags: security
depends: T002 (merged, pull request #3)
touches:
status: done
lane:
branch: task/T003-api-skeleton
pr: 7
done: 2026-11-28
waits:
spend:
---
# T003 — API skeleton: app factory, settings, health, error envelope, correlation IDs, logs, module convention, DB session, import-boundary check

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — (none; see "Review panel" for why `security` is not proposed) |
| Depends on | T002 (merged, pull request #3) |
| Branch | `task/T003-api-skeleton` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
`apps/api` becomes a runnable FastAPI app. It reads its config from the single root `.env`,
answers `GET /health` with the database state, returns one error envelope with a stable code and
a request ID, and logs one JSON object per line. The twelve ADR-001 module packages exist, and an
import-boundary check that fails the gate enforces their may-import rules. The `make verify`
integration stage stops being `SKIP` and runs real tests against the local Supabase Postgres.
This serves the Phase 0 exit criterion "on a clean clone `make up` and `make verify` pass". It is
also the base that T006 (RLS context per transaction), T011 (job queue), T012 (OpenAPI export)
and T104 (`LLMPort`) build on.

**Split (see Decisions): this task is [A] only; [B] is T014.** Original size warning: I estimate the whole row at about 650 to 750
changed lines, excluding `uv.lock`: about 330 lines of source and config, 300 of tests and 60 of
docs. That is over the 400-line budget. Each acceptance criterion is labelled **[A]** or **[B]**
so the orchestrator can split the row before building starts. If it is not split, the builder
builds both parts in this task.

- **[A] HTTP skeleton:** app factory, settings from the root `.env`, `/health` liveness, error
  envelope, correlation IDs, JSON logs, pydantic mypy plugin.
- **[B] Database and boundaries:** async engine and session, `/health` database check, the
  integration stage, the 12 module packages, the import-boundary check.

Conventions in this brief: commands run from the repo (worktree) root. `uvr` is short for
`uv run --locked --all-packages`. The API port is **8010**, not 8000: T002 found port 8000
taken on this laptop by another project's container.

### In scope

**Dependencies and tool config**
- Runtime dependencies in `apps/api/pyproject.toml`: `fastapi`, `pydantic`, `pydantic-settings`,
  `sqlalchemy[asyncio]` (2.1 series; greenlet comes only with the `asyncio` extra),
  `psycopg[binary]` and `uvicorn`.
  - Use bounded ranges in the existing style, such as `>=2.1,<2.2`.
  - Versions on PyPI on 2026-11-28: fastapi 0.165.0, pydantic 2.14.4, pydantic-settings 2.16.3,
    sqlalchemy 2.1.9, psycopg 3.3.9, uvicorn 0.54.0.
- Dev dependencies in the root `[dependency-groups] dev`: `httpx` (FastAPI's `TestClient` needs
  it; 0.29.0) and `import-linter` (2.17, 2026-11-18).
  - Async tests use the anyio pytest plugin, which comes with anyio. Do not add `pytest-asyncio`.
  - T001's supply-chain lesson applies: do not take a release published in the last 24 hours.
    Record the resolved versions in the build log.
- [A] **Pydantic mypy plugin** in the root `pyproject.toml`. Use `plugins = ["pydantic.mypy"]`
  and a `[tool.pydantic-mypy]` table with `init_forbid_extra`, `init_typed` and
  `warn_required_dynamic_aliases` all `true` (`docs/references/python-api-stack.md`). Remove the
  "T003 adds plugins…" comment.

**Package layout** (names are suggestions; the ACs test behaviour, not names)
```
apps/api/src/aibos_api/
  app.py            create_app(settings: Settings | None = None) -> FastAPI   (uvicorn --factory)
  core/             shared platform code; imports no module and not app.py
    settings.py     Settings + load_settings()
    errors.py       ErrorCode (StrEnum), ErrorEnvelope (Pydantic), AppError, handler install
    correlation.py  request-ID middleware (pure ASGI) + current_request_id()
    logs.py         JSON formatter + configure_logging(level) (not "logging.py": shadows stdlib)
    db.py           [B] engine factory, sessionmaker, session_scope(), get_session dependency
    health.py       GET /health router
  modules/          [B] the 12 ADR-001 modules, each a package with only __init__.py for now
```

**[A] Settings** (`pydantic-settings`)
- The env file is the repo-root `.env`. Compute the path from the package location, not from
  the current directory, so it works from any directory.
- Real environment variables override `.env`. This is pydantic-settings' documented precedence.
- Set `extra="ignore"`. The root `.env` holds keys for other apps (`ANTHROPIC_API_KEY`,
  `GOOGLE_*`, `SUPABASE_*`), and pydantic-settings' default `forbid` would refuse to start on them.
- No env prefix. Fields:
  - [A] `APP_ENV`: default `local`.
  - [A] `LOG_LEVEL`: one of `DEBUG`, `INFO`, `WARNING`, `ERROR`; default `INFO`.
  - [B] `DATABASE_URL`: required, a `SecretStr`.
- **[B] `DATABASE_URL` rules:**
  - Empty or missing fails fast with a message naming `DATABASE_URL` and saying "run make up".
    The `.env.example` copy has `DATABASE_URL=` empty until `make up` fills it.
  - `postgresql://` and `postgresql+psycopg://` are accepted, and the engine always uses
    `postgresql+psycopg`. Do not rely on SQLAlchemy 2.1's default driver. Any other scheme is
    refused with a clear message.
- The settings model declares **no** field for `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY`,
  `ANTHROPIC_API_KEY` or any service-role credential. The API has no use for them yet
  (invariant 3).
- `load_settings(env_file=…)` lets tests pass a temporary file or `None`.

**[A] Error envelope.** Every error response has this shape:
`{"error": {"code": "<stable code>", "message": "<developer text, English>", "request_id": "<id>"}}`.
- `details` is added only for `validation_error`: a list of `{loc, msg, type}`. Never include
  Pydantic's `input` or `ctx`, so the request body is never echoed back.
- `message` is for developers and logs. The web app translates by `code` (Hebrew-first, no
  hard-coded user-facing strings), and `apps/api/README.md` says so.
- Initial codes, in one `StrEnum`:
  - `validation_error` (422)
  - `not_found` (404)
  - `method_not_allowed` (405)
  - `http_error` (any other Starlette `HTTPException`; the status is kept)
  - `internal_error` (500)
  - `database_unavailable` (503) [B]
- `AppError(code, status_code, message)` is what module code raises for expected failures.
- An unhandled exception gives a 500 `internal_error`. The body contains no exception text and
  no traceback. The traceback is logged at `ERROR` with the request ID.

**[A] Correlation IDs**
- Pure ASGI middleware (not `BaseHTTPMiddleware`). If the incoming `X-Request-ID` matches
  `^[A-Za-z0-9._-]{1,64}$`, it is used. Otherwise a new `uuid4().hex` is generated.
- The ID is stored in a contextvar and returned in the `X-Request-ID` response header on every
  response, **including 500s**. It also appears in the envelope and in every log line written
  during the request.
- An invalid incoming value is never echoed or logged. This prevents log injection.

**[A] Structured logs**
- Standard-library `logging` with a small JSON formatter writing to stdout. Rejected: structlog.
  It adds a dependency and nothing here needs it.
- One JSON object per line, with keys `ts` (ISO 8601 UTC), `level`, `logger`, `message`,
  `request_id` (when inside a request), and `exception` when there is one.
- One access line per request: `method`, `path` (**without the query string**), `status`,
  `duration_ms` and `request_id`. Never log headers, query strings or bodies: tokens and personal
  data will travel there later.
- uvicorn's own access log is switched off in code, because ours replaces it. uvicorn's other
  loggers go through the JSON formatter. `configure_logging` is idempotent: building several apps
  in tests must not duplicate handlers.

**Health**
- [A] `GET /health` returns `200 {"status": "ok"}`.
- [B] It runs `SELECT 1` through the session and returns `200 {"status": "ok", "database": "ok"}`.
  If the database cannot be reached, it returns `503` with the `database_unavailable` envelope
  within 5 s. Bound the connect with psycopg's `connect_timeout`.
- One endpoint, not separate liveness and readiness endpoints. Rejected: `/health/live` plus
  `/health/ready`. That split matters only for a cloud orchestrator (M4), and it adds a second
  public endpoint. The path is unversioned. Module routers will use `/v1/...` (product plan §10).

**[B] Database session**
- `create_async_engine` from `DATABASE_URL` with a connect timeout, and
  `async_sessionmaker(expire_on_commit=False)`.
- The engine is created in the app lifespan, kept on `app.state` and disposed of at shutdown.
- `session_scope()` is an async context manager that opens **one transaction**
  (`async with session.begin()`). It commits on success and rolls back on an exception. The
  `get_session` FastAPI dependency uses the same function. One transaction per unit of work is
  what T006's `SET LOCAL` pattern needs (`docs/references/rls-from-fastapi.md`). T006 owns the
  role and claims and may reshape this.
- There is only one engine. Do not add an "admin" or service-role engine.

**[B] Module convention**
- Create `modules/__init__.py` and 12 packages: `identity`, `audit`, `llm`, `brain`,
  `proposals`, `sources`, `onboarding`, `snapshots`, `integrations`, `tools`, `receptionist`,
  `simulation`. Each package holds only an `__init__.py` with a one-line docstring taken from
  `docs/architecture/overview.md` §3.
- `apps/api/README.md` documents the convention without creating the files:
  - `router.py`: the HTTP edge. Only `app.py` imports it (convention, not enforced yet).
  - `service.py`: public functions that other modules may call.
  - `schemas.py`: public Pydantic models.
  - `_`-prefixed files are private (enforced), for example `_models.py` (tables) and
    `_repository.py` (queries).
  - Adapters for ports live in the module that owns the integration (ADR-008).
  - "(read)" in the may-import table is a convention: the check cannot tell a read from a write.

**[B] Import-boundary check** (import-linter, config in the root `pyproject.toml` under
`[tool.importlinter]`, `root_package = "aibos_api"`). The contracts:
1. Forbidden: `aibos_api.core` must not import `aibos_api.modules` or `aibos_api.app`.
2. Forbidden: `aibos_api.modules` must not import `aibos_api.app`.
3. Twelve forbidden contracts, one per module. Each has `source_modules` = that module and
   `forbidden_modules` = every module **not** in its "May import" column in overview §3.
   - Set `allow_indirect_imports = true`. The allowed graph has legal chains such as
     tools → snapshots → brain and receptionist → tools → integrations, and these must pass.
   - Each contract's `name` says which module it covers.
4. `private_modules`: nothing outside a module may import its `_`-prefixed modules. Confirm the
   option name (`packages_with_private_modules`) and its wildcard behaviour against the installed
   version.

Imports under `TYPE_CHECKING` count (keep the default). How the check is wired into the gate,
with no Makefile change:
- A unit test, `apps/api/tests/test_import_boundaries.py`, runs the venv's `lint-imports`
  (`Path(sys.executable).parent / "lint-imports"`) from the repo root with `--no-cache`. The
  cache folder `.import_linter_cache` is not git-ignored, and `.gitignore` is not on our list.
- The test asserts exit 0 **and** the reported kept-contract count, so an emptied config fails.
  It runs in `make test`, so in `make verify`.
- The same test file proves the check can fail, as listed in the Test plan.
- People can run `uvr lint-imports --no-cache` directly.
- Rejected: a hand-written AST import checker. It means more code to review, and relative
  imports and `TYPE_CHECKING` handling would have to be written by us.

**[B] Integration stage in `scripts/verify.sh`.** Replace only the line
`skip_stage "integration" T003` with a real stage (a small helper function is fine). It prints
`== integration ==`, then runs, stopping at the first failure:
1. `uv run --locked --all-packages mypy tests/integration`. `make typecheck` does not cover
   `tests/integration`, and the Makefile is not ours to change.
2. `uv run --locked --all-packages pytest tests/integration`.

On failure it prints `RESULT: fail at integration` and exits 1, like `run_stage`. Note that
pytest exit code 5 ("no tests collected") is also a failure.

Stack-down behaviour lives in `tests/integration/conftest.py`, so running pytest directly also
fails:
- A session-scoped fixture loads settings the way the API does: root `.env` plus the environment.
- If `DATABASE_URL` is empty or missing, it calls `pytest.exit("…DATABASE_URL is not set… run make up", returncode=1)`.
- It then connects with a 3 s timeout. If that fails, it calls
  `pytest.exit("…cannot reach Postgres at <host>:<port>… run make up", returncode=1)`.
- It never uses `skip`. It never prints the password: use the URL with the password hidden.

**Docs**
- `apps/api/README.md`: rewrite it. Cover how to run the API, the envelope and codes,
  `X-Request-ID`, the module convention, the boundary check and the integration tests.
- `.env.example`: add only a new, separate `# --- API (T003) ---` section with `LOG_LEVEL=INFO`.
  Do not edit other sections.
- `README.md`: add only a new, separate "API" subsection with the run command, the `/health`
  check, and the fact that `make verify` now needs `make up` first.
- Update the lines this task makes untrue:
  - `docs/process/testing.md`, the "What exists now" paragraph.
  - `.claude/skills/verify/SKILL.md`, lines 6 and 22.
  - `CLAUDE.md` line 82 ("integration T003" in the SKIP list).
  - `docs/architecture/overview.md` §3: one sentence saying `aibos_api.core` is shared platform
    code that imports no module.
  - The `apps/api` package docstring and the `pyproject.toml` description.
- Docstrings, README and comments may cite T-numbers, but code identifiers may not.

### Out of scope
- JWT verification, sign-up and login, `identity` code (T007).
- The RLS auth context: `SET LOCAL ROLE`, JWT claims, the application database role, pooling
  mode, changing what `DATABASE_URL` points to (T006).
- Any migration, table or change under `supabase/`. No ADR is needed: ADR-001 already decides the
  boundary check, and the envelope is documented in `apps/api/README.md` and frozen by T012's
  OpenAPI export.
- Job queue, worker changes, the `JobQueuePort` (T011). `apps/workers` is not touched, and its
  existing tests must still pass.
- OpenAPI export, generated TypeScript types, custom operation IDs (T012).
- `LLMPort` and any LLM call (T104). This task makes **no** model calls.
- CORS, rate limiting, auth headers, any route other than `/health`.
- Port interfaces (`StoragePort`, `CalendarPort`) and any module code beyond empty packages.
- Changes to the `Makefile`, including a `make api` target. The run command is documented
  instead. Also untouched: `package.json`, `pnpm-lock.yaml`, `eslint.config.mjs`,
  `.prettierignore`, `.pre-commit-config.yaml`, `.gitignore`, `apps/web/`, `packages/`.
- The shared "Running it" table row for `make verify` in `README.md` (line 56). See Open
  question 2.
- `tasks/BOARD.md`, `HANDOFF.md` (the orchestrator's).
- Sentry, OpenTelemetry, metrics (M4), Dockerfile, deployment.

### Acceptance criteria
After the split (see Decisions) T003 keeps ACs 1–7, 15, 19 and 20, with their original numbers;
the missing numbers moved to "Split to T014".

Unless an AC says otherwise, the stack is up (`make status` ends `STACK: up`). Start the API for
the HTTP ACs with:
`uvr uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010 > "$SCRATCH/api.log" 2>&1 &`
(`$SCRATCH` is any folder outside the repo), then wait until `/health` answers.

1. **[A] The app starts from the root `.env` and answers health.**
   - Run: `curl -si http://127.0.0.1:8010/health`
   - Expect: `HTTP/1.1 200 OK`, an `x-request-id` header of 32 hex characters, and the body
     `{"status":"ok"}`. (T014 adds `"database":"ok"`.)
   - The same works with the server started from `apps/api/`
     (`cd apps/api && uvr uvicorn --factory aibos_api.app:create_app --port 8010`). That proves
     `.env` is found from the repo root, not the current directory.

2. **[A] Logs are JSON lines, and query strings are not logged.**
   - After `curl -s 'http://127.0.0.1:8010/health?token=sentinel-q7'`, stop the server and run
     `python3 -c "import json,sys; [json.loads(l) for l in open(sys.argv[1]) if l.strip()]; print('all json')" "$SCRATCH/api.log"`.
     It prints `all json`.
   - The log has exactly one access line for that request with `"path": "/health"`, `"status": 200`,
     `method`, `duration_ms`, and a `request_id` equal to the response header.
   - `grep -c sentinel-q7 "$SCRATCH/api.log"` prints `0`.

3. **[A] Request ID passthrough and replacement.**
   - `curl -si -H 'X-Request-ID: verify-abc-123' http://127.0.0.1:8010/health` returns
     `x-request-id: verify-abc-123`, and the matching log line has `"request_id": "verify-abc-123"`.
   - `curl -si -H 'X-Request-ID: bad id with spaces' http://127.0.0.1:8010/health` returns a fresh
     32-hex ID, and `grep -c 'bad id' "$SCRATCH/api.log"` prints `0`.
   - Unit tests also cover a 65-character value and values containing `"` and `\n`.

4. **[A] Envelope on routing errors.**
   - `curl -s http://127.0.0.1:8010/nope` → status 404, body
     `{"error":{"code":"not_found","message":"…","request_id":"<same as header>"}}`.
   - `curl -s -X POST http://127.0.0.1:8010/health` → 405, code `method_not_allowed`.

5. **[A] Envelope on validation, application and unexpected errors.**
   - Run: `uvr pytest apps/api/tests -v -k "envelope or error"`
   - Expect passing tests on test-only routes added to an app from `create_app(...)`. Each case
     and what it must show:

     | Case | Must show |
     |---|---|
     | Bad JSON body | 422 `validation_error` with `details` items having exactly `loc`/`msg`/`type`. The posted sentinel value is absent from the response |
     | `AppError` | Its status and code |
     | `RuntimeError("boom-sentinel")` (`TestClient(raise_server_exceptions=False)`) | 500 `internal_error`. `boom-sentinel` is absent from the body. The `x-request-id` header is present and equals the envelope's `request_id`. One captured `ERROR` log record with the traceback and the same `request_id` |

6. **[A] Settings come from the root `.env`, with the environment taking precedence.**
   - Run: `uvr pytest apps/api/tests -v -k settings`
   - Expect passing tests:
     - The default env-file path is `<repo root>/.env`; the test checks that `.env.example`
       exists beside it.
     - A value from a temporary `.env` is used.
     - A real environment variable overrides it.
     - Unknown keys (`ANTHROPIC_API_KEY`, `SUPABASE_SECRET_KEY`, `GOOGLE_OAUTH_CLIENT_ID`) in the
       file cause no error and do not appear on the settings object.
     - `LOG_LEVEL=WARNING` suppresses `INFO` access lines.

7. **[A] Settings hold no secret keys.**
   - `grep -rniE "secret_key|publishable|anthropic|service_role" apps/api/src` prints nothing.

15. **[A] The pydantic mypy plugin is on.**
    - `grep -n 'plugins = \["pydantic.mypy"\]' pyproject.toml` prints one line.
    - `[tool.pydantic-mypy]` has the three options.
    - `grep -n "T003 adds plugins" pyproject.toml` prints nothing.
    - `make typecheck` passes. A plugin that fails to load makes mypy stop with
      "Error importing plugin".

19. **[A] The docs are true.**
    - `apps/api/README.md` covers the run command, the envelope and codes and `X-Request-ID`.
    - `.env.example` and `README.md` each gain one separate T003 section, and their other lines
      are unchanged: `git diff main -- .env.example README.md` shows only added lines.
    - `grep -rn "integration T003\|until T003\|(T003)\|T003's integration" CLAUDE.md docs/process .claude/skills README.md scripts/verify.sh`
      prints nothing: the lines that named T003 as the integration stage's owner now name T014
      (added at the split; see Decisions).

20. **The parallel split is respected.**
    - Run: `git diff --name-only main...HEAD | grep -E '^(package\.json|pnpm-lock\.yaml|eslint\.config\.mjs|\.prettierignore|\.pre-commit-config\.yaml|\.gitignore|Makefile|apps/web/|packages/|supabase/)'`
    - Expect: no output.

### Files likely touched
T003 owns `pyproject.toml`, `uv.lock`, `apps/api/` and the integration stage of
`scripts/verify.sh`. In `.env.example` and `README.md` it adds only its own separate section.

- `pyproject.toml` (root): dev dependencies, mypy plugin, `[tool.pydantic-mypy]`,
  `[tool.importlinter]` contracts.
- `uv.lock`
- `apps/api/pyproject.toml`
- `apps/api/README.md`
- `apps/api/src/aibos_api/__init__.py` (docstring only)
- `apps/api/src/aibos_api/app.py`
- `apps/api/src/aibos_api/core/__init__.py`
- `apps/api/src/aibos_api/core/settings.py`
- `apps/api/src/aibos_api/core/errors.py`
- `apps/api/src/aibos_api/core/correlation.py`
- `apps/api/src/aibos_api/core/logs.py`
- `apps/api/src/aibos_api/core/db.py` [B]
- `apps/api/src/aibos_api/core/health.py`
- `apps/api/src/aibos_api/modules/__init__.py` and
  `apps/api/src/aibos_api/modules/{identity,audit,llm,brain,proposals,sources,onboarding,snapshots,integrations,tools,receptionist,simulation}/__init__.py` [B]
- `apps/api/tests/conftest.py` (optional: hermetic settings fixture)
- `apps/api/tests/test_settings.py`
- `apps/api/tests/test_errors.py`
- `apps/api/tests/test_correlation_and_logs.py`
- `apps/api/tests/test_health.py`
- `apps/api/tests/test_import_boundaries.py` [B]
- `tests/integration/conftest.py`, `tests/integration/test_database.py` [B] (`.gitkeep` may go)
- `scripts/verify.sh` (the integration stage only) [B]
- `.env.example` (new separate API section only)
- `README.md` (new separate API subsection only)
- `docs/process/testing.md` ("What exists now" paragraph)
- `docs/architecture/overview.md` (§3, one sentence on `aibos_api.core`)
- `.claude/skills/verify/SKILL.md` (lines 6 and 22)
- `CLAUDE.md` (line 82 only; see Open question 2)

### Test plan
Layers from `docs/process/testing.md`: **unit** (`apps/api/tests`, runs in `make test`, no Docker
needed) and **integration** (`tests/integration`, the new `make verify` stage). Not applicable
yet: tenant isolation (no tenant table), contract (T012), replay (T104), e2e, eval.

**Unit tests must be hermetic.** They never read the real root `.env` or the real
`DATABASE_URL`: pass `env_file=None` and explicit values, or use a fixture. AC 13 proves this by
running the unit stage with a broken `DATABASE_URL`.

Unit cases:

| Area | Cases |
|---|---|
| Settings | Default path is repo-root `.env`. Value read from a temporary `.env`. The environment overrides the file. Unknown keys are ignored and not exposed. [B] `DATABASE_URL` missing, empty, wrong scheme (with messages); `postgresql://` normalised to the psycopg driver; password absent from `repr`/`str` |
| Errors | 404 `not_found`; 405 `method_not_allowed`; 422 `validation_error` with `details` and no `input` echo (sentinel); `AppError` passes its status and code through; a 4xx `HTTPException` other than 404/405 gives `http_error` with the original status; 500 `internal_error` with no exception text, `x-request-id` header equal to `request_id`, and an `ERROR` record with the traceback |
| Correlation | Generated ID is 32 hex characters; a valid incoming ID is echoed; invalid values (space, 65 characters, `"`, `\n`, empty) are replaced and never logged; two concurrent requests keep separate IDs (contextvar isolation) |
| Logs | Each record is one JSON object with the required keys; the access line has `method`/`path`/`status`/`duration_ms`/`request_id`; the query string is not logged; `LOG_LEVEL` filters; calling `configure_logging` twice leaves one handler |
| Health | [A] 200 `{"status":"ok"}`. [B] Unreachable database (`127.0.0.1:1`) gives 503 `database_unavailable` in under 5 s with no password in the body or logs |
| Boundaries [B] | (1) The real tree passes with the expected kept-contract count. (2) Violations, each on a temporary copy of `aibos_api` placed first on `PYTHONPATH`, with `lint-imports` run against a copy of the `[tool.importlinter]` config: identity imports brain (identity contract broken); core imports a module (core contract broken); proposals imports `brain._private` (only the private contract breaks, since proposals may import brain). (3) Legal imports, on the same kind of copy: proposals imports brain's public module; the indirect chain tools → snapshots → brain. If import-linter cannot be pointed at a copy, say so in the build log and keep AC 18's manual check as the evidence; QA will see the gap |

Integration cases (`tests/integration`, real local Postgres, connecting exactly as the API does
through `load_settings()` and `core.db`):
- **Health:** `/health` reports `database: ok`.
- **Commit:** with a test engine of `pool_size=1` so both transactions use the same connection,
  `session_scope` sets a uniquely named session-level setting,
  `set_config('aibos.t003_<uuid>', 'v', false)`, and exits normally. The next scope still sees it.
- **Rollback:** the same, but the scope raises. The next scope sees the setting unset (Postgres
  rolls back session `SET` with the transaction).
- **No leak:** `set_config(..., true)` (transaction-local) is visible inside the scope and absent
  in the next transaction on the same connection.
- **Cleanup:** reset the probe settings and dispose of the test engine.

No table, row or DDL is used, so T004 and other runs cannot be affected. Stack-down behaviour is
in `tests/integration/conftest.py` and is shown by AC 13, not by a test.

Evidence: paste the command and the real output per AC (`testing.md`, "Evidence format").

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel").

- `reviewer`: always.
- `qa-reviewer`: T003 adds a `make verify` stage (integration) and the first real unit and
  integration test layers for the API.
- `security-reviewer`: not proposed now. It joins if the diff touches auth or adds a public
  endpoint beyond `/health`. The orchestrator should decide whether this diff "touches secrets"
  under the workflow table: settings read `DATABASE_URL`, which contains a local password, and
  this task designs the error and log paths so it never leaks (ACs 7 and 10). It creates, stores
  and prints no secret. `security` is not proposed as a tag for the same reason. If the
  orchestrator disagrees, adding the reviewer does not change scope.

**Confirmed by the orchestrator (2026-11-28):** `reviewer` + `qa-reviewer` + `security-reviewer`,
one round on the final T003 commit ([A] only, after the split). `security-reviewer` is required because the diff handles a
secret: the `DATABASE_URL` password must stay out of logs, error envelopes and the settings repr.

### Risks and invariants at stake
- **Invariant 3 (no RLS-bypassing role on user requests).** `DATABASE_URL` is still the local
  `postgres` superuser that T002 writes. That is acceptable only because no user data, tenant
  table or authenticated route exists yet.
  - The README and docstrings must not suggest RLS applies.
  - Do not read `SUPABASE_SECRET_KEY`, and do not add a second "admin" engine.
  - T006 switches `DATABASE_URL` to the application role.
  - Integration tests passing as `postgres` prove connectivity and transaction behaviour, not
    isolation.
- **T006 compatibility.** One transaction per request or unit of work, with no autocommit and no
  session-level state set by application code, is what makes `SET LOCAL` safe later. Do not
  build anything that holds a connection across requests.
- **Leaking internals.** Exception text, SQL, tracebacks or the database URL in a response; the
  password in logs (SQLAlchemy URL `repr` hides it, but `str()` of a plain string does not);
  echoing request input in validation errors. ACs 5, 7 and 10 cover these.
- **Log injection and over-logging.** Client-supplied `X-Request-ID` values are allow-listed.
  Query strings, headers and bodies are never logged.
- **500s missing the request ID.** Starlette's outermost `ServerErrorMiddleware` runs the
  `Exception` handler outside user middleware. Confirm by test (AC 5) that the header and the
  envelope `request_id` are both present on a 500. A pure ASGI middleware that adds the header on
  `http.response.start`, without resetting the contextvar before the error handler runs, is the
  likely shape.
- **uvicorn logging order.** uvicorn sets up its logging before calling the factory. Confirm that
  every line in AC 2's capture is JSON. If uvicorn prints a line before the factory runs that
  cannot be routed, record it in the build log rather than loosening the check silently.
- **`extra="ignore"` is required**, or the root `.env` (with `ANTHROPIC_API_KEY` and others)
  stops the API from starting.
- **Path from `__file__`** works for the editable uv workspace install. AC 6's test fails loudly
  if the file moves.
- **import-linter details to confirm against the installed version:** the `private_modules`
  option name and its wildcards, the error for a contract naming a missing module, and the output
  format the count assertion parses. Without `allow_indirect_imports = true`, legal chains break.
- **Gate behaviour change.** From this task, `make verify` needs Docker and `make up`. A fresh
  worktree or clone without `.env` fails at integration with "run make up", as `testing.md`
  intends. T005 (CI) must run `make up` before `make verify`. Note this in the build log for T005.
- **Shared stack with T004.** The tests write nothing. Never run `make down` or `supabase stop`.
- **Gate time.** `make verify` must stay under about 5 minutes; this stage should add seconds.
  Record the time in the build log.
- **Size.** See Open question 1. Stay within the listed files; anything else goes in the build
  log as a deviation.
- **Merge order with T004.** `.env.example` and `README.md` sections must be separate blocks, so
  whichever task merges second rebases cleanly. `CLAUDE.md` line 82 may also be touched by T004;
  keep the edit to that line.

### Read first
- `CLAUDE.md`: hard rules, invariants, stack, layout.
- `docs/architecture/overview.md`: §2 runtime boundaries, §3 the module map (the may-import
  column is the contract source), §6 invariants.
- `docs/decisions/ADR-001-modular-monolith-worker-voice-runtime.md`: the boundary check.
- `docs/decisions/ADR-002-local-first-supabase-local.md`: `.env`, structured logs.
- `docs/decisions/ADR-003-tenant-isolation-rls-auth-context.md`: why the session is one
  transaction; what T006 will add.
- `docs/decisions/ADR-008-ports-and-adapters-claude-dev-llm.md`: adapters live in the owning module.
- `docs/process/testing.md`: layers, the rules that keep layers honest, evidence format.
- `docs/process/definition_of_done.md`: "Every task".
- `docs/process/workflow.md`: "Working in parallel", "The review panel".
- `.claude/rules/api.md`.
- `docs/references/python-api-stack.md`: versions, SQLAlchemy async session rules, mypy snippet.
- `docs/references/rls-from-fastapi.md`: the transaction-local pattern T006 will put on top.
- `docs/references/supabase-local.md`: the default `DB_URL` form `postgresql://…@127.0.0.1:54322/postgres`.
- `scripts/verify.sh`, `scripts/stack.sh` (`status`), `Makefile` (read it; do not change it).
- `tasks/T001-repo-tooling.md` and `tasks/T002-local-stack.md`, Outcome sections.
- External docs opened while planning (2026-11-28); confirm against the installed versions:
  - pydantic-settings: https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/
    (environment beats dotenv; `extra` defaults to forbid for dotenv keys; `_env_file` override).
  - import-linter: https://import-linter.readthedocs.io/en/stable/ and its pages on
    `contract_types/forbidden/`, `contract_types/private_modules/`, `get_started/configure/`
    (pyproject `[tool.importlinter]`, root package must be importable) and `get_started/run/`
    (`lint-imports`, `--no-cache`, cache folder `.import_linter_cache`).
  - Wildcards: `*` matches one module name, `**` matches any depth; mid-path use like
    `pkg.*.baz` is valid (https://import-linter.readthedocs.io/en/stable/contract_types/#wildcards).
- No `docs/references/` entry covers import-linter. If the builder confirms the facts above,
  adding a short `docs/references/import-linter.md` is in scope. If that pushes the size, skip it
  and note it.

### Open questions
None blocks the start. Work can begin with the [A] criteria whatever the answers.

1. **For the orchestrator: split or not.** The estimate is about 650 to 750 changed lines
   (excluding `uv.lock`), against a budget of about 400.
   - Proposed split:
     - **T003** = the [A] criteria (HTTP skeleton, settings, envelope, correlation IDs, logs,
       `/health` without the database check, mypy plugin), about 380 lines.
     - New row **T014** = "API database session, `/health` DB check, `make verify` integration
       stage, module packages and import-boundary check (ADR-001)", depends on T003, about 380
       lines.
   - Both touch `pyproject.toml`, `uv.lock` and `apps/api/`, so they run one after the other.
     T006 and T011 would then depend on T014: both put code in modules and use the session.
   - This split moves two of the carried-over items (integration stage, boundary check) out of
     T003, which the board row and the coordinator listed in T003's scope. That is why I have
     not made the split the default.
   - If not split, the builder builds A and B here and the reviewers accept the size.
   - A smaller cut that saves about 170 lines: move only the module packages and the boundary
     check to T014. T003 would still be about 550 lines.
2. **For the orchestrator: shared lines that become untrue.**
   - `README.md` line 56 (the `make verify` row says integration is `SKIP` until T003 and that
     it does not need the stack) sits in the shared table, which the parallel split keeps out of
     T003's edits. Should the orchestrator fix it at merge?
   - `CLAUDE.md` line 82 is listed as touched. If the orchestrator prefers to make that edit
     itself, drop it from the builder's list.
3. None for the owner. Nothing here is paid, needs an account, or needs a secret. The new
   dependencies are free open-source packages, and `import-linter` is the only tool not already
   named in the stack.

### Decisions
Recorded by the orchestrator, 2026-11-28, answering Open questions 1 and 2.

- Split at the orchestrator's call: [A] measured +882 lines; [B] → T014.
  - T003 is the [A] criteria only (ACs 1–7, 15, 19, 20 as edited above). The [B] criteria moved
    to "Split to T014" below, with their original numbers, for the T014 planner to start from.
  - The [B] items under In scope, Files likely touched, Test plan and Risks are T014's too; they
    are left in place, still labelled [B], so the T014 planner has the full design.
  - Superseded: an earlier decision the same day to keep it as one task built in two runs.
- `README.md` line 56 is not rewritten in T003: the integration stage is T014's. Only the owner
  named in it changes (T003 → T014), with the same rename in `CLAUDE.md` line 82,
  `docs/process/testing.md`, `.claude/skills/verify/SKILL.md` and the `skip_stage` line in
  `scripts/verify.sh`, so those lines stay true after T003 merges.

### Split to T014
New board row T014: "API database session, `/health` DB check, `make verify` integration stage,
module packages and import-boundary check (ADR-001)". Depends on T003. Touches `apps/api`,
`scripts/verify.sh`. T006 and T011 depend on T014. These acceptance criteria keep their numbers
from the original T003 brief; the T014 planner renumbers them.

Carried from T003's review for the T014 planner:
- Security S6: create the engine with `hide_parameters=True`; hold `DATABASE_URL` as a
  `SecretStr` (or a SQLAlchemy `URL`) so its password never reaches `repr`, `str` or logs; do not
  let log `fields` overwrite the formatter's core keys (`ts`, `level`, `logger`, `message`,
  `request_id`); the 500 traceback is logged twice under real uvicorn.
- Security S1 follow-through: `hide_input_in_errors=True` is already on the settings model; T014
  adds a test that a malformed typed `DATABASE_URL` (password sentinel inside) is not printed in
  the startup validation error.
- QA 10: scrub `DATABASE_URL` in `apps/api/tests/conftest.py` so unit tests stay hermetic.

7. **[B] (from AC 7) The DB password never prints.**
   - A unit test builds settings with `DATABASE_URL=postgresql://u:pw-sentinel@127.0.0.1:1/db`.
     It asserts `pw-sentinel` is absent from `repr(settings)` and `str(settings)`, from the
     engine-URL log line if one is written, and from every log record captured in AC 10's unit
     test.

8. **[B] A missing, empty or wrong-scheme `DATABASE_URL` fails fast.**
   - Run each and check the exit code:
     - `DATABASE_URL= uvr python -c "from aibos_api.app import create_app; create_app()"; echo "exit=$?"`
     - `DATABASE_URL=mysql://u:p@h/db uvr python -c "from aibos_api.app import create_app; create_app()"; echo "exit=$?"`
   - Expect, for the empty value: a non-zero exit, and output containing `DATABASE_URL` and
     `make up`.
   - Expect, for the mysql URL: a non-zero exit, and output saying only `postgresql://` is accepted.

9. **[B] Health checks the database when it is up.**
   - Run: `curl -s http://127.0.0.1:8010/health`
   - Expect: `{"status":"ok","database":"ok"}` with status 200.

10. **[B] Health with an unreachable database: 503, fast, no leak.**
    - Start a second server on port 8011 with
      `DATABASE_URL=postgresql://aibos:pw-sentinel@127.0.0.1:1/aibos`.
    - `time curl -s -o "$SCRATCH/body" -w '%{http_code}\n' http://127.0.0.1:8011/health` prints
      `503` in under 5 s, and the body has `"code":"database_unavailable"` and a `request_id`.
    - `grep -c pw-sentinel "$SCRATCH/body" "$SCRATCH/api-8011.log"` prints `0` for both files.
    - A unit test checks the same case without the stack (port 1 is refused locally), so
      `make test` needs no Docker.

11. **[B] Session semantics against real Postgres.**
    - Run: `uvr pytest tests/integration -v`
    - Expect at least these tests to pass:
      - `/health` with the real `DATABASE_URL` reports `database: ok`.
      - `session_scope` commits on a normal exit.
      - It rolls back on an exception.
      - A transaction-local setting does not leak into the next transaction on the same
        connection.
    - The tests write no rows and run no DDL: `grep -rniE "create (temp |temporary )?table|insert into|drop |truncate" tests/integration`
      prints nothing.

12. **[B] The integration stage is real in `make verify`.**
    - Run: `make verify`
    - Expect, under `== integration ==`: the mypy line, then `N passed` with no `skipped`. No line
      `SKIP integration`. The other three `SKIP` lines (T009, T012, T104) are unchanged. The run
      ends `RESULT: pass` with exit 0.

13. **[B] The stack down or unreachable means a failure, never a pass or a skip.** Simulate it
    with the environment; never run `make down`, because the stack is shared with T004.
    - `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres make verify; echo "exit=$?"`:
      - The unit `test` stage still passes. Unit tests must not depend on the real `DATABASE_URL`.
      - The integration output says it cannot reach Postgres at `127.0.0.1:1` and to run `make up`.
      - The run ends `RESULT: fail at integration` and `exit=1`.
    - `DATABASE_URL= make verify; echo "exit=$?"` fails at integration with the "DATABASE_URL is
      not set … run make up" message, and `exit=1`.
    - `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres uvr pytest tests/integration; echo "exit=$?"`
      gives a non-zero exit with the same message.

14. **[B] Nothing stops or resets the shared stack.**
    - Run: `grep -rnE "make down|stack.sh down|supabase (stop|db reset)" tests/ apps/api/ scripts/verify.sh`
    - Expect: no output.

16. **[B] The module packages exist and are empty.**
    - Run: `ls apps/api/src/aibos_api/modules` and
      `find apps/api/src/aibos_api/modules -name '*.py' | wc -l`
    - Expect: `ls` lists exactly `__init__.py` plus the 12 module names, and `find` counts 13.

17. **[B] The boundary check passes and is part of the gate.**
    - `uvr lint-imports --no-cache` exits 0 and reports every contract kept, 0 broken. The count
      equals the configured contracts: 1 + 1 + 12 + 1 = 15 unless the build log explains
      otherwise.
    - `uvr pytest apps/api/tests/test_import_boundaries.py -v` passes, including the count check.

18. **[B] The boundary check fails on violations.**
    - Automated: the test file covers each case in the Test plan's boundary list.
    - Manual check by the verifier:
      1. Create `apps/api/src/aibos_api/modules/identity/probe.py` containing
         `import aibos_api.modules.brain`.
      2. Run `make verify`. It ends `RESULT: fail at test`, and the output names the identity
         contract.
      3. Delete the file. `git status --porcelain` prints nothing.

19. **[B] (from AC 19) The docs are true.**
    - `apps/api/README.md` also covers the module convention, the boundary check and the
      integration tests; `README.md` T003 API subsection says `make verify` needs `make up`.
    - The integration-stage lines (`CLAUDE.md`, `docs/process/testing.md`,
      `.claude/skills/verify/SKILL.md`, `README.md` "Running it" `make verify` row,
      `scripts/verify.sh`) stop saying the stage is skipped (T003 renamed their owner to T014).

### Owner approval
Needed? No. The task has no `schema`, `security`, `paid` or `owner` tag and no scope change.
Splitting the row (Open question 1) is a board change for the orchestrator, not a scope change.
· Given on: —

---

## Build log — written by `builder`

**Run 1 built the [A] criteria. Afterwards the row was split: T003 is [A] only and [B] moved to
T014 (orchestrator commit 8e48e8a). Run 2 is the fix pass, below. No [B] item is built here.**

The orchestrator's split commit 8e48e8a renamed the integration-stage owner from T003 to T014 in
`CLAUDE.md` (line 82), `README.md` (line 56), `docs/process/testing.md`,
`.claude/skills/verify/SKILL.md` and the `skip_stage` line in `scripts/verify.sh`. So the notes
below that say those docs were "not touched" mean "not touched by the builder"; they now name T014,
and `make verify` prints `SKIP integration ... delivered by T014`.

### What was built
- `pyproject.toml`: `httpx` dev dependency; `plugins = ["pydantic.mypy"]` plus `[tool.pydantic-mypy]`
  (three options true); the "T003 adds plugins" comment is gone.
- `apps/api/pyproject.toml`: runtime deps `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn`
  (bounded ranges); description no longer says placeholder. `uv.lock` updated.
- `apps/api/src/aibos_api/app.py`: `create_app(settings=None)`. Order: settings, `configure_logging`,
  FastAPI (docs, redoc and openapi routes off), middleware, error handlers, health router.
- `core/settings.py`: `Settings` (`APP_ENV`, `LOG_LEVEL`), `ENV_FILE` computed from `__file__`,
  `load_settings(env_file=...)` (the default `...` means the repo-root `.env`, resolved at call
  time); `extra="ignore"`; no env_file in `model_config`, so
  `Settings()` is hermetic and only `load_settings` reads the file.
- `core/errors.py`: `ErrorCode` StrEnum, `ErrorEnvelope`/`ErrorBody`/`ErrorDetail`, `AppError`,
  `install_error_handlers` (AppError, Starlette HTTPException with 404/405 mapping, validation with
  only `loc`/`msg`/`type`, and a catch-all `Exception` giving 500).
- `core/correlation.py`: pure ASGI `RequestContextMiddleware` (request ID allow-list via
  `fullmatch`, contextvar, `X-Request-ID` on the response, one access line). `resolve_request_id`,
  `current_request_id`, `bind_request_id`.
- `core/logs.py`: `JsonFormatter`, idempotent `configure_logging(level)` that routes uvicorn's
  loggers to the root JSON handler and disables `uvicorn.access`.
- `core/health.py`: `GET /health` returning `{"status":"ok"}`.
- Tests (40 pass, 8 of them pre-existing package tests): `test_settings.py`, `test_errors.py`,
  `test_correlation_and_logs.py`, `test_health.py`, `conftest.py` (hermetic env, logging restore).
- Docs: `apps/api/README.md` rewritten for the [A] half; `README.md` gets a new "API" subsection;
  `.env.example` gets a new `# --- API (T003) ---` section (`LOG_LEVEL=INFO`).

Resolved versions (all published more than 24 h before 2026-11-28): fastapi 0.165.0, pydantic
2.14.4, pydantic-core 2.50.5, pydantic-settings 2.16.3, uvicorn 0.54.0, starlette 1.10.0, httpx
0.29.0 (2026-11-26), anyio 4.16.0, python-dotenv 1.2.4, opentelemetry-api 1.45.2 (a new
transitive package pulled in by fastapi 0.165; the API package alone is inert without an SDK, and
nothing here uses it).

AC evidence for [A] (real server, started from `apps/api/`, port 8010):
- AC 1: `HTTP/1.1 200 OK`, `x-request-id: 855d349ad93643cca90d84f7ac44fd7d`, body `{"status":"ok"}`.
  This worktree has no root `.env`, so the "found from the repo root" part is shown by the unit
  test on `ENV_FILE`, not by a live `.env`.
- AC 2: every line of the log is JSON (`all json`); one access line per request with `path`
  `/health`; `grep -c sentinel-q7` printed 0. uvicorn's startup and shutdown lines are also JSON.
- AC 3: `x-request-id: verify-abc-123` echoed and logged; `bad id with spaces` replaced by a
  fresh 32-hex ID; `grep -c 'bad id'` printed 0.
- AC 4: `/nope` gave 404 `not_found`; `POST /health` gave 405 `method_not_allowed` with `allow: GET`;
  both `request_id` values equal the header.
- AC 5, 6: covered by `test_errors.py` and `test_settings.py` (all pass).
- AC 7 (the [A] grep): `grep -rniE "secret_key|publishable|anthropic|service_role" apps/api/src`
  printed nothing (exit 1).
- AC 15: plugin line present, three options present, old comment gone, `make typecheck` passes.

### Decisions and deviations from the brief
- **Docs routes off.** `docs_url`, `redoc_url` and `openapi_url` are `None`, so `/health` is the
  only route (the brief rules out any other route; Swagger loads assets from a CDN). T012 uses
  `app.openapi()` offline, which still works. Tested in `test_health.py`.
- **500 handling.** Starlette's `ServerErrorMiddleware` builds the 500 outside our middleware, so
  (a) the `Exception` handler sets `X-Request-ID` itself from the ID stored on `scope["state"]`,
  and (b) the middleware logs the traceback at ERROR (ID bound) and records status 500 for the
  access line, because it never sees the 500 response. The contextvar is reset normally.
  Starlette re-raises after sending the 500, so under real uvicorn there will also be one
  `uvicorn.error` "Exception in ASGI application" record without a request ID. Not suppressed.
- **Access line lives in the correlation middleware** (one middleware, one place that knows the
  status and duration), not in `logs.py`. Extra log fields travel in `extra={"fields": {...}}`.
- **Stdout handler** resolves `sys.stdout` at emit time (a small `logging.Handler`), so capture
  and redirects work; a plain `StreamHandler(sys.stdout)` kept a stale stream in tests.
- **No `database_unavailable` code and no `DATABASE_URL` field yet**; both are [B].
- **Docs not touched, because they describe the integration stage ([B])**: `docs/process/testing.md`,
  `.claude/skills/verify/SKILL.md`, `CLAUDE.md` line 82, `docs/architecture/overview.md` section 3.
  The `README.md` note that `make verify` now needs `make up` is also left for [B].
- Starlette 1.10's TestClient prints `StarletteDeprecationWarning: Using httpx with
  starlette.testclient is deprecated; install httpx2 instead`. The brief names `httpx`, so I did
  not add `httpx2`. The warning does not fail the gate. Open question for the orchestrator.
- Ruff here also enforces E501 in docstrings and comments (88 columns); I wrapped them.

### `make verify` output
Final run, after the fix pass (Node 24, `/usr/bin/make`, exit 0):
```
$ /usr/bin/make verify
== doctor ==
== lint ==
All checks passed!
16 files already formatted
== typecheck ==
Success: no issues found in 16 source files
== test ==
======================== 73 passed, 1 warning in 0.25s =========================
 Test Files  1 passed (1)
      Tests  1 passed (1)
== secrets ==
INF no leaks found
== integration ==
SKIP integration - not implemented yet, delivered by T014
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract check ==
SKIP contract check - not implemented yet, delivered by T012
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104

RESULT: pass
```
Run 1's output (before the fix pass) was the same shape with 40 tests and `delivered by T003`. The
`SKIP` lines are not passes for those stages.

### Fix pass (run 2)
Each finding from the Review section, with the commit that fixes it. Commit 1db2fbe is one commit
for all the code and test changes, because the new tests share files with the old ones.

| Finding | What changed | Commit |
|---|---|---|
| QA 1 (major) | `load_settings()` resolves the default `.env` at call time; a test monkeypatches `ENV_FILE` to a temp file with `LOG_LEVEL=WARNING` and checks `create_app()` picks it up (no access line, `app_env` from the file) | 1db2fbe |
| QA 2 | test traces `LOG_LEVEL` env var through `load_settings` to `create_app` to the access-log filter | 1db2fbe |
| QA 3 | lifespan run via `with TestClient(app)`; lifespan and websocket scopes sent straight through the middleware | 1db2fbe |
| QA 4 | `bind_request_id` restore and reset-on-exception tests; the reset is checked in the test's own task after a normal request and after an unhandled one | 1db2fbe |
| QA 5 | trailing `\n`, `\r`, non-ASCII (UTF-8 and latin-1 bytes), empty, 65-char values through a raw ASGI scope; empty header over HTTP; duplicate headers (first wins). `fullmatch` was already used | 1db2fbe |
| QA 6 | 422 tests for `min_length`/`ge` (`ctx`), several errors at once, a custom validator, a bad query parameter: only `loc`/`msg`/`type`, no `ctx`, no input | 1db2fbe |
| QA 7 | uvicorn and uvicorn.error records leave through the JSON handler even with a foreign handler and `propagate=False`; `uvicorn.access` emits nothing | 1db2fbe |
| QA 8 | access-line assertions for 404 and 405 (one line, status, path, request ID equals header) | 1db2fbe |
| QA 9 | permanent test: no `secret_key`, `publishable`, `anthropic` or `service_role` anywhere under `apps/api/src` | 1db2fbe |
| QA note | `X_REQUEST_ID` removed from `conftest.py` | 1db2fbe |
| S1 | `hide_input_in_errors=True`; test that a bad `LOG_LEVEL` is not in the error text | 1db2fbe |
| S2 | `httpx` and `httpcore` set to WARNING in `configure_logging`; test with a MockTransport call carrying a key in the query string. `conftest.py` no longer disables the httpx logger, so the existing tests now rely on this fix | 1db2fbe |
| S3 | non-string `HTTPException.detail` gets the generic status phrase; test. README line for module authors | 1db2fbe, d70f8b4 |
| S5 | logged path capped at 512 characters, `path_truncated: true`; tests for long and short paths | 1db2fbe |
| C1 | root `README.md` API subsection no longer mentions the module convention | d70f8b4 |
| C2 | `configure_logging` resets uvicorn's logger levels to NOTSET; test with `uvicorn.error` pre-set to INFO | 1db2fbe |
| C5 | `starlette>=1.10,<2` declared in `apps/api/pyproject.toml`; `opentelemetry-api` listed in the resolved versions above | 5f9f136 |
| C6 | this section: the split, the T003 to T014 renames, the final `make verify` output | the commit that adds this table |

Checked, not just written: I mutated the code each new test guards (default env path to `None`,
`Settings()` in `create_app`, no contextvar reset, `match` with `$`, no NOTSET reset, no httpx
level, no `hide_input_in_errors`, `str(detail)`, no path cap, no non-HTTP guard) and each mutation
turned at least one test red. Left alone as instructed: S4, S6, S7, C3, C4. S6's guidance is
for T014. The custom-validator message and client key names in `loc` are documented, not changed.

### Not done / open questions
- Everything labelled [B], now T014's: `DATABASE_URL`, `core/db.py`, the DB check in `/health`,
  `database_unavailable`, the integration stage and tests, the 12 module packages, the
  import-boundary check, the doc lines that describe them (AC 8 to 14, 16 to 18, and the [B] part of 19).
- Note for T005 (CI): once [B] lands, `make verify` needs `make up` first.
- `httpx2` deprecation warning (above).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

I reviewed commit 8e48e8a with `git diff main...8e48e8a`. I re-ran everything myself:
- `pytest apps/api/tests`: 38 passed.
- `mypy apps/api` and `ruff check apps/api`: clean.
- `make verify` (Node 24): `RESULT: pass`, and the integration line now says `SKIP … delivered by T014`.
- The greps for AC 7, AC 19 and AC 20 print nothing. AC 15 holds.
- Live `uvicorn --factory`, started from `apps/api/` on spare ports 18733 to 18735:
  - every log line is JSON, and `grep -c sentinel-q7` gives 0;
  - the 404 envelope's `request_id` equals the header;
  - a 500 carries `x-request-id` and no exception text;
  - the 404 response has exactly one `x-request-id` header (the handler and the middleware both set it, with no duplicate);
  - `app.openapi()` still works with `openapi_url=None`, so T012 is not blocked.
- New locked packages: all uploaded at least 24 h ago (the newest is httpx, 2026-11-26).
- Invariants (§6, CLAUDE.md): no breach. There are no secret fields, no service-role key, no model call, and no user-facing strings (`message` is developer text and the web app translates by `code`). The diff touches no T004-owned path.
- Fit for T014: nothing blocks it.
  - `app.state.settings` exists, and a lifespan can be added to `create_app`.
  - `ErrorCode` and `AppError` take `database_unavailable`/503 without reshaping.
  - Once `database_url` becomes a required field, every bare `Settings()` in the tests (`conftest.py:37`, `test_settings.py:56,62,70`) needs it, which is expected.

These overlap with other panel findings, which I confirmed and do not repeat here:
- QA 5: the trailing-newline ID is not tested.
- QA 10: `X_REQUEST_ID` in `_ENV_KEYS`.
- S2: root logger at INFO lets httpx log full URLs with query strings. My probe logged `GET http://testserver/_t/q?n=sentinel-zz`, and `conftest.py:26` hides it by disabling `httpx`.
- S3: `str(exc.detail)` puts a dict detail into `message` as its Python repr.
- S6 / QA 7: under real uvicorn a 500 is logged twice, and the second `uvicorn.error` record has no `request_id`. I reproduced this live.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `README.md:81-82` | The new API subsection says "Errors, request IDs, logs and the module convention are described in `apps/api/README.md`". `apps/api/README.md` has no module convention section, because that is [B]/T014. AC 19 is "the docs are true". | `grep -n convention apps/api/README.md` prints nothing. Fix: drop "and the module convention" (T014 adds it back with the section). | fixed in d70f8b4 |
| C2 | minor | `apps/api/src/aibos_api/core/logs.py:57-62` | `LOG_LEVEL` sets only the root logger. uvicorn's dictConfig has already set `uvicorn` and `uvicorn.error` to their own level (INFO, from uvicorn's `--log-level`), and `configure_logging` clears their handlers but leaves their levels alone. Records are filtered at the originating logger, so `LOG_LEVEL=WARNING` still writes uvicorn's INFO lines, and `LOG_LEVEL=DEBUG` does not turn on uvicorn's DEBUG lines. The setting does only half of what the README table says. | `LOG_LEVEL=WARNING uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --port 18734`, then hit `/health` and stop the server. The log holds 8 `"level": "INFO", "logger": "uvicorn.error"` lines (Started server process, Uvicorn running on …, Shutting down, …). Only the access line is suppressed. Fix: in the `_UVICORN` loop, `uvicorn_logger.setLevel(logging.NOTSET)` (or `setLevel(level)`). Add a test that pre-sets `uvicorn.error` to INFO, calls `configure_logging("WARNING")`, and asserts an `uvicorn.error` INFO record is not emitted. | fixed in 1db2fbe |
| C3 | note | `apps/api/src/aibos_api/core/health.py:15` | `HEAD /health` returns 405 `method_not_allowed`. Many uptime checkers and some load-balancer probes use HEAD. The brief specifies only `GET`, so this is not a defect today. | `curl -sI http://127.0.0.1:8010/health` gives `405`. Decide before deployment (M4): add `methods=["GET", "HEAD"]` via `api_route`, or document GET-only. | not fixed — note, left for a later task (decide before deployment) |
| C4 | note | `apps/api/src/aibos_api/core/correlation.py:70-72, 85-90` | `status` defaults to 500 for the case where `ServerErrorMiddleware` sends the response. A `CancelledError` (a `BaseException`, e.g. a client disconnect or a shutdown cancelling the handler) skips the `except Exception` branch. The `finally` then writes an access line with `"status": 500` even though no response was sent, and no error record is written. | Cancel the app task mid-request (e.g. `asyncio.wait_for` around `app(scope, …)` on a slow route). The access line reads status 500. Cosmetic for now. A `None` or `0` status for "no response sent" would be accurate. | not fixed — note, left |
| C5 | note | `apps/api/src/aibos_api/core/correlation.py:16-17`, `core/errors.py:14`, `apps/api/pyproject.toml:6-11`, `uv.lock` | The source imports `starlette` directly, but `starlette` is not a declared dependency; it arrives through fastapi's pin. Separately, fastapi 0.165 pulls in `opentelemetry-api` 1.45.2, a new transitive package that the build log's "resolved versions" list leaves out. CLAUDE.md puts OpenTelemetry at M4. The API-only package is inert without an SDK, so nothing is in use, but the version list should be complete. | `uv tree --locked --invert --package opentelemetry-api` prints `fastapi v0.165.0`. Fix: list it in the build log. Optionally declare `starlette` with a bounded range. | fixed in 5f9f136 |
| C6 | note | build log; AC 19 | The build log no longer matches the reviewed commit, which affects the verifier. It says `CLAUDE.md` line 82, `testing.md` and `SKILL.md` were not touched, and its `make verify` paste shows `delivered by T003`. At 8e48e8a those lines name T014 (the orchestrator's split commit), and `make verify` shows `delivered by T014`. AC 19's literal check "`git diff main -- .env.example README.md` shows only added lines" fails, because `README.md:56` is deliberately modified (T003 → T014, per Decisions). | `git diff main...8e48e8a -- README.md` shows a `-`/`+` pair on the `make verify` row. The verifier should read AC 19 together with the Decisions entry. Re-run `make verify` on the final commit for the evidence. | fixed in 408f996 |

Verdict: ready for verification. From the code angle there are no blockers or majors. C1 and C2 are one-line fixes and should be fixed in the fix pass. The panel's QA major (finding 1) still stands on its own.

### QA — `qa-reviewer`

What I checked: ran `uv run --locked --all-packages pytest apps/api/tests -q` (38 passed, 1 deprecation warning); ran each test file alone with `LOG_LEVEL=ERROR APP_ENV=prod DATABASE_URL=garbage` in the shell (all pass, so the unit tests are hermetic: `Settings()` has no `env_file`, only `load_settings` reads the root `.env`, and there is no root `.env` in this worktree anyway); applied 16 one-line mutations and restored each. Mutations that turned a test red: `extra="forbid"`, `fullmatch` to `match`, 500 handler without the header, validation `input` echoed, query string in the log path, `uvicorn.access` not disabled, `configure_logging` not idempotent, exception text in the 500 message, 404/405 mapped to `http_error`, `LOG_LEVEL` ignored, no ERROR log for the unhandled exception, naive `ts`. Unit-test layer is right for all [A] cases (no database in [A]). Greps for ACs 7, 15 and 20 give the expected output when I run them. `git status --porcelain` is clean.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/api/tests/test_settings.py:11-14`, `apps/api/src/aibos_api/app.py:12`, `core/settings.py:31` | AC 1 and AC 6 claim the API reads the root `.env`. The tests only check that the `ENV_FILE` constant points at a folder holding `.env.example` and `pyproject.toml`. Nothing proves `load_settings()` defaults to `ENV_FILE` or that `create_app()` with no argument calls `load_settings()`. This worktree has no root `.env`, so the build log's AC 1 run did not show it live either. The test-plan row "Default path is repo-root `.env`" is covered only halfway. | Change `load_settings(env_file: Path \| None = ENV_FILE)` to default `None`, or `settings or load_settings()` in `create_app` to `settings or Settings()`. Both leave 38 passed. The API would then ignore the root `.env` (a `LOG_LEVEL=DEBUG` in it would do nothing). Add a test that checks the default (`inspect.signature(load_settings).parameters["env_file"].default == ENV_FILE`, and `create_app()` with a monkeypatched `load_settings` or `ENV_FILE`-pointing tmp file). | fixed in 1db2fbe (checked: test fails if the default or `create_app` stops using the root `.env`) |
| 2 | minor | `apps/api/tests/test_settings.py:57-72` | The `LOG_LEVEL` tests build `Settings(log_level=...)` directly. No test goes env var to `load_settings` to `create_app` to the log filter, which is the AC 6 sentence "`LOG_LEVEL=WARNING` suppresses INFO access lines". | Break the field-to-env mapping (e.g. `validation_alias="LOGLEVEL"` on `log_level`): the file/env tests above would catch it, but the app-level test would not. Low risk now, cheap to close with one test using `monkeypatch.setenv("LOG_LEVEL", "WARNING")` and `create_app(load_settings(env_file=None))`. | fixed in 1db2fbe |
| 3 | minor | `apps/api/tests/` (no test), `core/correlation.py:60-62` | No test runs the ASGI lifespan or sends a non-HTTP scope through the middleware. `TestClient(app)` is used without `with`, so lifespan never runs. The `scope["type"] != "http"` early return is untested. Under uvicorn the lifespan scope has no `headers`. | Replace the guard with `if False:`: still 38 passed. A one-line `with TestClient(app): ...` test would catch it. | fixed in 1db2fbe |
| 4 | minor | `apps/api/tests/test_correlation_and_logs.py:40-75` | Contextvar reset is not tested. The final `assert current_request_id() is None` runs in the test's own task, so it cannot see a leak from the per-request tasks; a sync `TestClient` call cannot see it either. A stale ID would stamp later log lines in the same task (for example the uvicorn re-raise record, or any lifespan log). | Replace `_request_id.reset(token)` with `pass`: 38 passed. Test `bind_request_id` directly: after the `with` block `current_request_id()` is `None`, and nested binds restore the outer ID. | fixed in 1db2fbe |
| 5 | minor | `apps/api/tests/test_correlation_and_logs.py:16` | Edge IDs not covered: a trailing newline (`"abc\n"`; the `^...$` form of the regex accepts it, `fullmatch` does not), a non-ASCII value, an empty `X-Request-ID` sent over HTTP (only `resolve_request_id("")` is checked), and two `X-Request-ID` headers (the middleware takes the first). | Change the pattern to `r"^[A-Za-z0-9._-]{1,64}$"` with `.fullmatch` swapped for `.match`: still 38 passed. Add `"abc\n"` and `"é"` to `INVALID_IDS` and one HTTP-level request with an empty and a duplicated header. | fixed in 1db2fbe |
| 6 | minor | `apps/api/tests/test_errors.py:55-79` | The 422 tests use only a type error and malformed JSON. Neither produces Pydantic's `ctx`, a query or path parameter error, or several errors at once, so the "never include `input` or `ctx`" rule is shown only for `input`. The `set(item) == {...}` check passes by construction because `ErrorDetail` has three fields. Field names from the request (extra keys under `extra="forbid"`) appear in `loc`; that is allowed but not stated or tested. | Add a model field `Field(ge=1)` and post `0`; assert `"ctx"` and the posted value are absent from `response.text`. Add a bad query parameter (`loc[0] == "query"`). | fixed in 1db2fbe |
| 7 | minor | no test; `apps/api/src/aibos_api/core/logs.py:57-64`, AC 1 and AC 2 | The real `uvicorn --factory aibos_api.app:create_app` path (start from `apps/api/`, every output line JSON, uvicorn startup lines routed, uvicorn's re-raise record on a 500) is shown only by the builder's pasted manual run. Nothing automated starts the server. All unit tests run in-process. The 500 under real uvicorn also emits an extra `uvicorn.error` record without a request ID (the build log says so); no test pins that behaviour. A change to the logging order would pass `make verify`. | Remove `uvicorn` and `uvicorn.error` from `_UVICORN` in `core/logs.py`, so uvicorn's startup lines stay plain text: all 38 still pass. An optional subprocess test on a free port (start, `GET /health`, check stdout is JSON, stop) would cover AC 1, AC 2 and "from any directory". Acceptable as manual evidence for now if the verifier repeats it. | fixed in 1db2fbe (unit test of logger routing; the live uvicorn run stays manual evidence) |
| 8 | minor | `apps/api/tests/test_errors.py:42-54` | Access-line assertions are made for 200 and 500 only. A 404 or 405 is not checked for its access line (`status`, one line, request ID equal to the header), though AC 2 and AC 4 together imply it. | Make the middleware log `status` 200 for non-2xx responses: only the 500 test notices. Assert the access line in `test_envelope_on_unknown_route`. | fixed in 1db2fbe |
| 9 | minor | AC 7, AC 15, AC 19, AC 20 (no test) | These are grep or `git diff` checks run by hand. AC 7 in particular (no secret-key names in `apps/api/src`) is a cheap, permanent guard and would hold for T006 and T104, which will touch settings. Without a test, a later task can add `SUPABASE_SECRET_KEY` to `Settings` with no red test; the current test only checks the two fields that exist now. | Add `anthropic_api_key: str = ""` to `Settings`: `test_settings_ignore_keys...` fails (model_dump keys), which is good, but only by accident of the exact-set assert. A test that greps the `apps/api/src` tree for the forbidden names would state the rule. | fixed in 1db2fbe (AC 7 guard test; ACs 15, 19, 20 stay manual) |
| 10 | note | `apps/api/tests/conftest.py:12` | `_ENV_KEYS` includes `X_REQUEST_ID`, which nothing reads. `DATABASE_URL` is not scrubbed, which is fine today (no field uses it) but T014 must scrub it in the same fixture. The `httpx` logger is disabled globally and restored afterwards; correct. | n/a | fixed in 1db2fbe (`X_REQUEST_ID` removed; `DATABASE_URL` scrub is T014's) |
| 11 | note | `apps/api/tests/test_correlation_and_logs.py:75-95` | The concurrency test uses `asyncio.sleep(0.05)` and `(0.01)` to interleave two requests. It asserts IDs, not timing, so it is not flaky, and it does fail if the ID is kept in a global (I confirmed the logic by reading; the sleeps force the overlap). Fine. | n/a | no change needed |
| 12 | note | `pyproject.toml`, test run output | `StarletteDeprecationWarning` (httpx vs `httpx2`) is printed on every run. It does not fail the gate. `filterwarnings = error` would turn it into a failure later; the orchestrator's open question. | n/a | not fixed — note, left |

Verdict: changes needed. One major (finding 1): the "reads the root `.env`" wiring has no test that fails if it breaks. Findings 2 to 9 are small gaps; 3 and 4 are one-line tests. The envelope, request-ID, logging and settings-precedence tests are sound: they assert on real responses and captured log lines, mutations I tried were caught, and they do not touch the real `.env` or `DATABASE_URL`.

### Security — `security-reviewer`

Reviewed commit 8e48e8a ([A] only). I ran the unit tests (38 passed) and a probe script with
TestClient, and started a live server from `apps/api/` on port 8012, then stopped it. I read no
`.env` values. The worktree has no root `.env`.

These checks held up:
- `/docs`, `/redoc`, `/openapi.json` and `/docs/oauth2-redirect` all return 404.
- Unknown `.env` keys never reach the settings object. `repr` shows only `app_env` and
  `log_level`, `__pydantic_extra__` is `None`, and `ANTHROPIC_API_KEY` is not copied into
  `os.environ`.
- These values were sent and none appear in the log (`grep -c SENTINEL` = 0): an
  `Authorization` header, a `Cookie` header, a request body, and a query string.
- An `X-Request-ID` value outside the allow-list is replaced with a fresh ID.
- Newlines, quotes and ESC in a path are escaped in the JSON log, so a log line cannot be split.
  Every captured line parsed as JSON.
- `OPTIONS` and `TRACE` return the 405 envelope. There are no CORS headers.
- A 500 response does not include the exception text.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/core/settings.py:20` | A settings validation error prints the rejected value in full (`input_value='…'`). Startup crashes to stderr with a plain-text traceback. Today that only exposes `LOG_LEVEL`. When T014 adds a typed `DATABASE_URL` (for example `PostgresDsn`), a malformed URL will print its password in the startup output and in CI logs. The same applies to any later secret field. | Run `cd apps/api && LOG_LEVEL=pw-SENTINEL uv run uvicorn --factory aibos_api.app:create_app --port 8012`. The output contains `input_value='pw-SENTINEL'`. Fix: add `hide_input_in_errors=True` to `SettingsConfigDict`. Add a test that builds `Settings` with a bad value and asserts the sentinel is not in `str(ValidationError)`. | fixed in 1db2fbe |
| S2 | minor | `apps/api/src/aibos_api/core/logs.py:57` | The root logger is set to the app level (INFO) and every library propagates to it, so third-party INFO records land in the API log. httpx logs `HTTP Request: GET <full URL with query string>` at INFO. Any outbound call made through httpx will log its query string: the Anthropic SDK, Google APIs that take `?key=`, OAuth calls, and the T1xx crawler. That breaks the "query strings are never logged" rule this task sets. `conftest.py:24` already disables `httpx` to keep it out of test output. | Run an `httpx.Client(transport=MockTransport(...))` request to `https://maps.example/api?key=APIKEY-SENTINEL` after `create_app(Settings())`. It logs `{"logger": "httpx", "message": "HTTP Request: GET https://maps.example/api?key=APIKEY-SENTINEL ..."}`. Fix: in `configure_logging`, set `httpx` and `httpcore` to WARNING, or only let the `aibos_api` and `uvicorn` loggers through at INFO. Add a test that asserts an httpx call with a sentinel query string logs nothing. | fixed in 1db2fbe |
| S3 | minor | `apps/api/src/aibos_api/core/errors.py:97` and `:88` | The envelope's promise that responses "never carry ... request input" does not hold, in three ways. (a) `loc` includes keys the client supplied: an unknown field name when `extra="forbid"`, or a key of a `dict[...]` field. (b) `msg` from a custom validator carries whatever the validator writes, for example `Value error, bad phone <input>`. (c) `HTTPException.detail` is copied into `message` unchanged. None of this is reachable yet, because `/health` is the only route. It becomes reachable as soon as module routes use these patterns, and customer text (phone numbers, names) then goes back into responses and into the web app's error UI. | Probe on test routes: posting `{"EXTRA-SENTINEL":1}` to an `extra="forbid"` model returns `"loc":["body","EXTRA-SENTINEL"]`. A validator returns `"msg":"Value error, bad phone PHONE-SENTINEL"`. `HTTPException(404, detail=f"no item {q}")` returns `"message":"no item DETAIL-SENTINEL"`. Fix: for `extra_forbidden`, and for `loc` items after a mapping key, replace the client key (for example with `"*"`). Use a fixed message per `type` for `value_error`, or document that validators must not echo input. For HTTPException, map the status to a fixed message instead of `str(exc.detail)`. Extend AC 5's sentinel test to cover these three cases. | fixed in 1db2fbe (non-string `detail`) and d70f8b4 (README rule for validator, `AppError` and `HTTPException` text); `loc` key names left as accepted |
| S4 | note | `apps/api/src/aibos_api/core/correlation.py:20` | Any unauthenticated client can choose its own `X-Request-ID`, including the ID of another request. Two requests' log lines can then be merged under one ID, or a client can make its traffic look like someone else's. That is harmless today. Once the web app forwards IDs, trust a client ID only from the web app (or a trusted proxy) and otherwise generate a new one. | `curl -H 'X-Request-ID: <id seen in another response>' :8012/health` gives the same ID in two access lines. | not fixed — note, left |
| S5 | note | `apps/api/src/aibos_api/core/correlation.py:96` | The access log records the decoded `path` with no length limit. One 12 KB path produced a 12 KB log line, so log volume can be inflated. C1 controls (U+009B) and bidi overrides (U+202E) are written raw because of `ensure_ascii=False`, and can garble what a terminal or log viewer shows. Any future route that carries a token in the path (invite or signed links) would log that token. | `curl ":8012/$(python3 -c 'print("A"*12000)')"` makes a 12,223-character line. `/x%C2%9B%E2%80%AE` is logged raw. Fix direction: truncate `path` (for example to 512 characters), and log the route template once routes exist. | fixed in 1db2fbe |
| S6 | note | `apps/api/src/aibos_api/core/logs.py:28`, `correlation.py:88` | Two things for T014. (1) `payload.update(fields)` lets a caller's `fields` overwrite `level`, `request_id` or `message`. Keep request-derived values out of `fields`, or put them under a nested key. (2) An unhandled exception's traceback is logged twice: once by our middleware and once more by `uvicorn.error`, without a request ID. A SQLAlchemy `StatementError` message includes the bound parameters. Create the T014 engine with `hide_parameters=True`, and keep `DATABASE_URL` a `SecretStr` (or wrap it in `sqlalchemy.URL`) so that `app.state.settings` and its `repr` never hold the password as plain text. | Not reachable in [A]; this is design guidance for T014. | not fixed — guidance carried to T014 |
| S7 | note | live server headers | Responses carry `server: uvicorn`, and there is no `X-Content-Type-Options: nosniff`. That reveals the server software; it is not exploitable on a JSON-only API. | `curl -si :8012/health`. Fix direction: run uvicorn with `--no-server-header` when deployment config exists. | not fixed — note, left |

Verdict: ready. There are no blockers and no majors: 3 minors and 4 notes. Fix S1 and S2
before or in T014, because T014's `DATABASE_URL` and the first outbound adapters make them
reachable.

---

## Verification — written by `verifier`

**Re-run on commit 15ad9f5 (branch `task/T003-api-skeleton`) after the rebase onto `origin/main` at
cda1611 (T004, the web skeleton, merged), 2026-11-28, Node 24.22.3, `/usr/bin/make`.** The earlier
evidence on 10466be was replaced; everything below is from this run. Scope: T003's ACs 1-7, 15, 19, 20
(not the "Split to T014" ACs). The API ran on port 8010 (free), logs went to a scratch folder outside the
repo, and every server was stopped afterwards (`lsof -i :8010` and `pgrep -fl 'uvicorn --factory'` both
empty). The stack was not needed for [A]. No LLM calls.

**Result: 10 of 10 criteria pass, 0 fail, 0 unverified.** Two minor notes under "Beyond the brief".

AC1: PASS. App starts and answers health, from the repo root and from `apps/api/`
```
$ uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010 > "$SCRATCH/api.log" 2>&1 &
$ curl -si http://127.0.0.1:8010/health        (cwd = repo root)
HTTP/1.1 200 OK
content-type: application/json
x-request-id: db8638283162482daa1f76a7c7fe2949
{"status":"ok"}

$ cd apps/api && uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --port 8010 &
$ curl -si http://127.0.0.1:8010/health        (cwd = apps/api)
HTTP/1.1 200 OK
x-request-id: d5aee52e07e64445aa7fa1ea3b33b255
{"status":"ok"}
```
The ID is 32 hex characters in both runs. "Reads the root `.env`", shown live (this worktree has no `.env`;
I created one holding only `LOG_LEVEL=WARNING`, ran the server from `apps/api/`, and deleted the file afterwards):
```
$ printf 'LOG_LEVEL=WARNING\n' > .env ; cd apps/api ; uvicorn --factory aibos_api.app:create_app --port 8010 > api3.log &
$ curl -si http://127.0.0.1:8010/health | head -1   ->  HTTP/1.1 200 OK
$ curl -s http://127.0.0.1:8010/nope                ->  {"error":{"code":"not_found",...,"request_id":"e28138c18e994b55a97dffa12c5a88c3"}}
(stop server)   log lines with the .env present: 0     log lines for the same server without it (api2.log): 10
$ rm -f .env ; ls -a | grep -c '^\.env$'  ->  0
```
So the root `.env` was found from a different working directory and `LOG_LEVEL=WARNING` was applied.

AC2: PASS. JSON lines, no query string
```
$ curl -si 'http://127.0.0.1:8010/health?token=sentinel-q7' | grep -iE '^HTTP|x-request-id'
HTTP/1.1 200 OK
x-request-id: cf5ce15513ec42549658b80951fb51c4
$ python3 -c "import json,sys; [json.loads(l) for l in open(sys.argv[1]) if l.strip()]; print('all json')" "$SCRATCH/api.log"
all json
$ grep '"aibos_api.access"' api.log        (the line for that request)
{"ts": "2026-11-28T09:32:15.250+00:00", "level": "INFO", "logger": "aibos_api.access", "message": "request", "request_id": "cf5ce15513ec42549658b80951fb51c4", "method": "GET", "path": "/health", "status": 200, "duration_ms": 0.16}
$ grep -c sentinel-q7 api.log
0
```
Exactly one access line carries that `request_id`, and it equals the response header. (The log also holds the
line for my readiness probe and one line per later request; 7 access lines in all.)

AC3: PASS. Request ID passthrough and replacement
```
$ curl -si -H 'X-Request-ID: verify-abc-123' http://127.0.0.1:8010/health | grep -i x-request-id
x-request-id: verify-abc-123
log: {"logger": "aibos_api.access", "request_id": "verify-abc-123", "method": "GET", "path": "/health", "status": 200, "duration_ms": 0.15, ...}
$ curl -si -H 'X-Request-ID: bad id with spaces' http://127.0.0.1:8010/health | grep -i x-request-id
x-request-id: 0dfd6d36ad634bb99b81612d33fe2d37
$ grep -c 'bad id' api.log
0
```
A 65-character ID sent live also got a fresh 32-hex ID (`x-request-id: 4a56fa1714784419b21544624bfa97d4`).
The 65-character, `"`, `\n`, empty and non-ASCII cases are in `test_correlation_and_logs.py` (44 tests, green in the full run).

AC4: PASS. Envelope on routing errors
```
$ curl -si http://127.0.0.1:8010/nope
HTTP/1.1 404 Not Found
x-request-id: 0d241f38fe484980a04739ec26043d63
{"error":{"code":"not_found","message":"Not Found","request_id":"0d241f38fe484980a04739ec26043d63"}}
$ curl -si -X POST http://127.0.0.1:8010/health
HTTP/1.1 405 Method Not Allowed
allow: GET
x-request-id: 9b454fe43c8b424c9ddebbe74c46b362
{"error":{"code":"method_not_allowed","message":"Method Not Allowed","request_id":"9b454fe43c8b424c9ddebbe74c46b362"}}
```
Both `request_id` values equal their header, and each request has one access line (status 404 and 405).

AC5: PASS. Envelope on validation, application and unexpected errors
```
$ uv run --locked --all-packages pytest apps/api/tests -v -k "envelope or error"
collected 71 items / 56 deselected / 15 selected
test_correlation_and_logs.py::test_logs_access_line_for_routing_errors[GET-/nope-404] PASSED
test_correlation_and_logs.py::test_logs_access_line_for_routing_errors[POST-/health-405] PASSED
test_errors.py::test_envelope_on_unknown_route PASSED
test_errors.py::test_envelope_on_wrong_method PASSED
test_errors.py::test_error_validation_lists_loc_msg_type_and_never_echoes_input PASSED
test_errors.py::test_error_validation_on_malformed_json_never_echoes_the_body PASSED
test_errors.py::test_error_app_error_keeps_its_status_and_code PASSED
test_errors.py::test_error_other_http_exception_keeps_status_with_http_error_code PASSED
test_errors.py::test_error_unexpected_exception_is_a_500_without_internals PASSED
test_errors.py::test_error_validation_constraint_errors_drop_ctx_and_input PASSED
test_errors.py::test_error_validation_custom_validator_message_has_no_ctx PASSED
test_errors.py::test_error_validation_on_a_query_parameter PASSED
test_errors.py::test_error_non_string_http_detail_gets_the_generic_phrase PASSED
test_errors.py::test_error_string_http_detail_is_kept_as_the_message PASSED
test_settings.py::test_settings_a_rejected_value_is_not_printed_in_the_error PASSED
================= 15 passed, 56 deselected, 1 warning in 0.12s =================
```
The three brief cases map to: bad JSON (`..._malformed_json_never_echoes_the_body`, `..._never_echoes_input`),
`AppError` (`..._app_error_keeps_its_status_and_code`), `RuntimeError("boom-sentinel")` 500
(`..._unexpected_exception_is_a_500_without_internals`). I did not read the test bodies line by line;
the pass is the tests' own assertions. The 500 path was not run live (see "Not verified").

AC6: PASS. Settings from the root `.env`, environment wins
```
$ uv run --locked --all-packages pytest apps/api/tests -v -k settings
collected 71 items / 59 deselected / 12 selected
test_settings_default_env_file_is_repo_root_dotenv PASSED
test_settings_defaults_without_any_file PASSED
test_settings_value_is_read_from_env_file PASSED
test_settings_environment_overrides_env_file PASSED
test_settings_ignore_keys_that_belong_to_other_apps PASSED
test_settings_reject_an_unknown_log_level PASSED
test_settings_log_level_warning_suppresses_info_access_lines PASSED
test_settings_log_level_info_writes_one_json_access_line PASSED
test_settings_create_app_reads_the_root_env_file_by_default PASSED
test_settings_log_level_env_var_reaches_the_access_log_filter PASSED
test_settings_a_rejected_value_is_not_printed_in_the_error PASSED
test_settings_source_declares_no_secret_key_fields PASSED
================= 12 passed, 59 deselected, 1 warning in 0.08s =================
```
The live `.env` run under AC1 is the end-to-end proof that `LOG_LEVEL=WARNING` from the root `.env`
suppresses INFO lines.

AC7: PASS. No secret keys in the API source
```
$ grep -rniE "secret_key|publishable|anthropic|service_role" apps/api/src ; echo "exit=$?"
exit=1
```
(no output; grep exit 1 = no match).

AC15: PASS. Pydantic mypy plugin on
```
$ grep -n 'plugins = \["pydantic.mypy"\]' pyproject.toml
36:plugins = ["pydantic.mypy"]
$ grep -n -A4 'tool.pydantic-mypy' pyproject.toml
38:[tool.pydantic-mypy]
39-init_forbid_extra = true
40-init_typed = true
41-warn_required_dynamic_aliases = true
$ grep -n "T003 adds plugins" pyproject.toml ; echo "exit=$?"
exit=1
$ /usr/bin/make typecheck
uv run --locked --all-packages mypy apps/api/src apps/workers/src apps/api/tests apps/workers/tests
Success: no issues found in 16 source files
pnpm --config.verify-deps-before-run=error -r run typecheck
$ tsc --noEmit
$ NEXT_TELEMETRY_DISABLED=1 next typegen && tsc --noEmit
✓ Types generated successfully
```
(web typecheck now runs too, since T004 merged; it passes.)

AC19: PASS (judged with the Decisions entry). The docs are true, compared against `origin/main` (cda1611)
- `apps/api/README.md` has "Run it" (uvicorn command, line 12), "Error envelope" with the code table, and
  "Request IDs and logs" (`X-Request-ID` rules, lines 66-77).
- The literal check does NOT show "only added lines", exactly as the Decisions predicted: one line of
  `README.md` changes, line 56 (the `make verify` row), `T003, T009, T012 and T104` to `T014, T009, T012 and T104`.
```
$ git diff -U0 origin/main -- .env.example README.md      (hunks)
.env.example   @@ -32,0 +33,4 @@   + blank, "# --- API (T003) ---", a comment line, "LOG_LEVEL=INFO"     (4 added, 0 removed)
README.md      @@ -56 +56 @@      the `make verify` row: "until T003, T009, T012 and T104" -> "until T014, T009, T012 and T104"
README.md      @@ -83,0 +84,12 @@  + "### API" subsection (12 added lines)
$ git diff --numstat origin/main -- .env.example README.md
4	0	.env.example
13	1	README.md
```
(the numstat's 13 added lines = the 12 hunk lines + the new line 56; 1 removed = old line 56.)
README.md headings after the rebase, both subsections intact and in order:
```
45:## Running it
71:### Web app (T004)
84:### API
96:### Local network exposure
```
The only changed (non-added) line is 56, T003 to T014. T004's "Web app (T004)" subsection and the
"Local network exposure" section are untouched (no hunk touches lines 71-83 or 96+).
```
$ grep -rn "integration T003\|until T003\|(T003)\|T003's integration" CLAUDE.md docs/process .claude/skills README.md scripts/verify.sh ; echo "exit=$?"
exit=1
```
(no output).

AC20: PASS. Parallel split respected, against `origin/main` (cda1611)
```
$ git diff --name-only origin/main...HEAD | grep -E '^(package\.json|pnpm-lock\.yaml|eslint\.config\.mjs|\.prettierignore|\.pre-commit-config\.yaml|\.gitignore|Makefile|apps/web/|packages/|supabase/)' ; echo "exit=$?"
exit=1
$ git diff --name-only origin/main HEAD | grep -E '<same pattern>' ; echo "exit=$?"      (two-dot form, same result)
exit=1
```
(no output either way). The full changed-file list is: `.claude/skills/verify/SKILL.md`, `.env.example`,
`CLAUDE.md`, `README.md`, `apps/api/` (README, pyproject, 5 source files, 5 test files), `docs/process/testing.md`,
`pyproject.toml`, `scripts/verify.sh`, `tasks/BOARD.md`, `tasks/T003-api-skeleton.md`, `uv.lock`. None is T004-owned.

### `make verify`, full run
```
$ /usr/bin/make verify        (Node 24; exit code 0)
== doctor ==       ... doctor: all required tools present
== lint ==
All checks passed!
16 files already formatted
All matched files use Prettier code style!
== typecheck ==
Success: no issues found in 16 source files
== test ==
======================== 73 passed, 1 warning in 0.24s =========================
 Test Files  2 passed (2)    Tests  7 passed (7)       (packages/ui)
 Test Files  8 passed (8)    Tests  46 passed (46)     (apps/web)
== secrets ==
INF 92 commits scanned.
INF no leaks found
== integration ==
SKIP integration - not implemented yet, delivered by T014
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract check ==
SKIP contract check - not implemented yet, delivered by T012
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104

RESULT: pass
```
I ran the gate twice on this commit (the second time to a log file); both gave `RESULT: pass` and exit 0.
The four SKIP lines are not passes for those stages. The 1 warning is Starlette's
`StarletteDeprecationWarning` (httpx vs `httpx2`), already noted in the build log.

### Beyond the brief (things a real user would do)
1. Bad `LOG_LEVEL` at startup: `LOG_LEVEL=pw-SENTINEL uvicorn --factory ...` exits 1 with a pydantic
   traceback saying `Input should be 'DEBUG', 'INFO', 'WARNING' or 'ERROR' [type=literal_error]`.
   The rejected value is not printed. The failure is a raw plain-text Python traceback, not a
   one-line message and not JSON (cosmetic).
2. Odd requests against a live server (all 14 log lines parsed as JSON):
   - `HEAD /health` returns 405 (reviewer note C3, left as a note in the review).
   - `GET /health/` returns 307 (redirect to `/health`) without an error envelope. Not in the brief.
   - A 5000-character path returns 404; its access line has `path` cut to 512 characters and
     `"path_truncated": true`.
   - `GET /docs` returns 404 (docs routes are off by design).

### Not verified
- A live 500 under real uvicorn (the unhandled-exception path) was not run live; there is no route that
  raises, by design. It is covered only by the in-process test
  `test_error_unexpected_exception_is_a_500_without_internals`, which passed.
- The reading of the test bodies for AC 5 and AC 6 was not independent; I relied on the test names and their pass.
- Everything labelled [B] / "Split to T014" (database, `DATABASE_URL`, integration stage, module
  packages, import-boundary check) is out of this task's scope and was not verified.
- The web pieces of `make verify` (T004: tsc, vitest, next typegen) passed but were not examined beyond that.
- `git status --porcelain` after all runs and before this edit was empty; after this edit only the task
  file differs (final check below the hand-back). The temporary `.env` was deleted.

Definition-of-done lines not met:
- "Pull request merged with green CI; board row moved to `done`; task file has its Outcome section":
  not met yet (merge-stage item for the orchestrator; Outcome is still empty).
- The review-panel line ("no open blocker or major finding") is met per the Review section (QA 1 major is
  `fixed in 1db2fbe`; the open items C3, C4, S4, S6, S7 and QA 12 are notes, not blockers or majors).
- All other applicable lines are met: every in-scope AC is shown with evidence above, `make verify`
  passes with output pasted, new behaviour has tests (73 pass), scope respected (AC 20), docs updated
  (AC 19), no secrets (`gitleaks`: no leaks found). I did not audit the source line by line for
  commented-out code.

---

## Outcome — written by the orchestrator

- Merged as: PR #7 (squash), filled in after merge. No CI yet (T005); the evidence is local:
  - Split at the orchestrator's call: [A] measured +882 lines, so [B] (DB session, `/health` DB
    check, `make verify` integration stage, module packages, import-boundary check) became T014.
  - Review panel, one round on 8e48e8a: `reviewer`, `qa-reviewer`, `security-reviewer`. 0
    blockers, 1 major (QA 1), fixed in one pass and checked against each finding.
  - Verifier: 10 of 10 criteria pass on 15ad9f5, after the rebase onto cda1611 (T004).
  - `make verify` gives `RESULT: pass` on 25aa2a9, run by this session and by the parallel
    orchestrator. Four stages were `SKIP`, not passes: integration (T014), tenant isolation
    (T009), contract check (T012), LLM replay (T104).
- Follow-up tasks created:
  - T014 (board row added): its criteria and the carry-overs from this review (S6, S1
    follow-through, QA 10) are under "Split to T014" above.
  - Before deployment (M4), no row yet: C3 (`HEAD /health` returns 405; uptime checkers use
    HEAD), S4 (trust a client `X-Request-ID` only from the web app or a proxy), S7 (uvicorn
    `--no-server-header`, `X-Content-Type-Options: nosniff`).
  - Notes only: C4 (a cancelled request is logged with status 500), QA 12 (Starlette's
    deprecation warning about `httpx` vs `httpx2` on every test run), `GET /health/` returns a
    307 redirect without the envelope.
- Docs, rules or skills changed because of what we learned:
  - Lines that named T003 as the integration stage's owner now name T014 (`CLAUDE.md`,
    `README.md` line 56, `docs/process/testing.md`, `.claude/skills/verify/SKILL.md`,
    `scripts/verify.sh`).
  - Lesson for the planner: the size estimate was half the real size ([A] estimated ~380, measured
    +882). Estimate tests as well as source; on this task tests were about half the lines.
