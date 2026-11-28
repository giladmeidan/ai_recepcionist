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

**Phase 1 of 2: only the [A] criteria are built. [B] is not started** (waiting on the split decision).

### What was built
- `pyproject.toml`: `httpx` dev dependency; `plugins = ["pydantic.mypy"]` plus `[tool.pydantic-mypy]`
  (three options true); the "T003 adds plugins" comment is gone.
- `apps/api/pyproject.toml`: runtime deps `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn`
  (bounded ranges); description no longer says placeholder. `uv.lock` updated.
- `apps/api/src/aibos_api/app.py`: `create_app(settings=None)`. Order: settings, `configure_logging`,
  FastAPI (docs, redoc and openapi routes off), middleware, error handlers, health router.
- `core/settings.py`: `Settings` (`APP_ENV`, `LOG_LEVEL`), `ENV_FILE` computed from `__file__`,
  `load_settings(env_file=ENV_FILE)`; `extra="ignore"`; no env_file in `model_config`, so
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
0.29.0 (2026-11-26), anyio 4.16.0, python-dotenv 1.2.4.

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
```
$ /usr/bin/make verify   (Node 24; stack not needed for the [A] half)
== doctor == ... == lint == ... == typecheck ==
Success: no issues found in 16 source files
== test ==
======================== 40 passed, 1 warning in 0.21s =========================
 Test Files  1 passed (1)   Tests  1 passed (1)   (vitest)
== secrets ==
INF 46 commits scanned. no leaks found
== integration ==
SKIP integration - not implemented yet, delivered by T003
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract check ==
SKIP contract check - not implemented yet, delivered by T012
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104

RESULT: pass
```
Wall time about 10.5 s. The integration `SKIP` is still there: [B] is not built, so it is not a pass.

### Not done / open questions
- Everything labelled [B]: `DATABASE_URL`, `core/db.py`, the DB check in `/health`,
  `database_unavailable`, the integration stage and tests, the 12 module packages, the
  import-boundary check, the doc lines that describe them (AC 8 to 14, 16 to 18, and the [B] part of 19).
- Note for T005 (CI): once [B] lands, `make verify` needs `make up` first.
- `httpx2` deprecation warning (above).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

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
