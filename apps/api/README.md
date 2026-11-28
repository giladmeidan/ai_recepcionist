# api

FastAPI + Pydantic backend (ADR-001: a modular monolith). Python package `aibos_api`
(src layout, strict mypy, pytest). This README covers what exists today: the HTTP skeleton, the database session and the module
layout.

## Run it

From the repo root (any directory works; the repo-root `.env` is found from the package
location):

```sh
uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app \
  --host 127.0.0.1 --port 8010
curl -si http://127.0.0.1:8010/health
```

The API needs the local database: run `make up` first (it writes `DATABASE_URL` to `.env`).

The port is 8010 because 8000 is often taken. `create_app(settings=None)` is the factory;
tests pass their own `Settings`.

## Settings

`aibos_api.core.settings.Settings`, read with `load_settings()`:

| Variable | Values | Default |
|---|---|---|
| `APP_ENV` | any text | `local` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` |
| `DATABASE_URL` | `postgresql://` or `postgresql+psycopg://` URL | none: required |

`DATABASE_URL` is a secret (`SecretStr`): its password never appears in `repr`, `str`, a dumped
settings dict, a startup error or a log line. Both URL spellings use the `psycopg` (version 3)
driver; any other scheme is refused, and so is a host that is not a plain hostname or IP
address (an unencoded `@` in the password would otherwise turn its tail into the host). A missing, empty or invalid value stops the app at startup
with a message that names `DATABASE_URL` and (when it is missing) says to run `make up`; the
message never contains the value. `Settings.engine_url` is the value as a SQLAlchemy `URL`.

The one `.env` at the repo root is the only config file. Real environment variables override
it. Keys that belong to other apps (`ANTHROPIC_API_KEY`, `SUPABASE_*`, `GOOGLE_*`) are ignored
and never declared here: the API has no use for them yet.

## Database session

`aibos_api.core.db` holds the one async engine (SQLAlchemy 2.1 with psycopg 3). The app creates
it in its lifespan, keeps it and the session factory on `app.state`, and disposes of it at
shutdown. Creating the engine opens no connection, so the app starts when the database is down and
`/health` reports it.

- **One transaction per unit of work.** `session_scope(factory)` opens one transaction, commits on
  a normal exit and rolls back on an exception. Code never commits or rolls back by hand, uses
  autocommit, holds a connection between units of work or sets session-level state (use
  `set_config(..., true)` / `SET LOCAL`, which end with the transaction). The per-transaction
  auth context is built on this shape (see below).
- **In a route, take the session with `SessionDep`** (`from aibos_api.core.db import SessionDep`),
  never `Depends(get_session)`. With FastAPI 0.165 the code after `yield` in a plain dependency
  runs after the response has been sent, so the commit would happen after the client already got
  its `200` and a failed commit would look like a success. `SessionDep` uses
  `scope="function"`, which commits when the route function returns and before the response is
  sent, so a failed commit is an error response. A unit test pins both behaviours.
- **No parameters in SQLAlchemy's own error text.** The engine is created with
  `hide_parameters=True`, which drops the `[parameters: ...]` part of SQLAlchemy's errors. It does
  not clean the server's own message: Postgres can repeat a value (`invalid input syntax ... "x"`,
  a unique-violation `DETAIL`). So driver and database error text never goes into an error
  envelope or a log message; code reports the exception type or a fixed message instead.
- **Timeouts.** `connect_timeout` is 3 seconds and waiting for a pooled connection (`pool_timeout`)
  is 3 seconds. `/health` also bounds the *whole* check (waiting for a connection, connecting,
  `SELECT 1`, commit) to 4 seconds, so it answers within 5 seconds even when the database accepts
  connections and never replies, or stops replying on a connection that was already open, or many
  requests arrive at once. A check that times out is cancelled in the background; the driver then
  drops that connection and SQLAlchemy invalidates it, so it is never handed out again. TCP
  keepalives and `tcp_user_timeout` (Linux) let the OS notice a dead peer. A host that resolves to
  both `::1` and `127.0.0.1` can use the connect timeout twice; the 4-second bound still holds.
- **`pool_pre_ping`** is on, so a connection the server dropped (a restart) is replaced instead of
  failing the next check.
- **One engine.** There is no admin or service-role engine.

**The database role is `aibos_api`** (ADR-017): a login role that cannot bypass Row-Level
Security, owns nothing and can only `SET ROLE authenticated`. `make up` writes `DATABASE_URL` as
that role, after you have applied the migrations (`pnpm exec supabase migration up`); it never
falls back to the `postgres` superuser. Used on its own, `session_scope` has no privilege on a
tenant table: it fails with "permission denied" instead of bypassing RLS.

**User data goes through `identity.user_session_scope(factory, UserContext(user_id=...))`.** It
opens the same one transaction and, as its first statement, switches to `authenticated` and sets
the caller's JWT claims, all transaction-local, so RLS evaluates as that user and nothing reaches
the next transaction on the pooled connection. Do not commit or roll back inside it. Verifying the
JWT and building the `UserContext` is T007's job.

## Error envelope

Every error response has one shape:

```json
{"error": {"code": "not_found", "message": "Not Found", "request_id": "3f2a..."}}
```

- `code` is stable. The web app translates by `code` (Hebrew first); it never shows `message`,
  which is English text for developers and logs.
- `request_id` equals the `X-Request-ID` response header.
- `details` appears only for `validation_error`: a list of `{loc, msg, type}`. The request
  input is never echoed back.
- Unexpected exceptions give `internal_error` (500) with no exception text; the traceback is
  logged with the request ID.

| Code | Status | When |
|---|---|---|
| `validation_error` | 422 | The request body, query or path failed validation |
| `not_found` | 404 | No such route |
| `method_not_allowed` | 405 | Wrong HTTP method |
| `http_error` | the original | Any other HTTP exception, or an `AppError` using this code |
| `internal_error` | 500 | An unhandled exception |
| `database_unavailable` | 503 | `/health` could not reach the database (fixed message, no driver text) |

Module code raises `AppError(code, status_code, message)` (in `aibos_api.core.errors`) for
expected failures.

For module authors: `message` and validator error text go back to the client as written. Never
put request input (names, phone numbers, field values) in a validator message, in an
`AppError` message or in an `HTTPException` detail. Only a plain-string `HTTPException`
detail is used as the message; any other detail becomes the generic phrase for the status.
Keys the client chose can still appear in a validation error's `loc`.

### OpenAPI

`create_app` gives every route a `default` response, `ErrorEnvelope` (`core/openapi.py`), so the
exported spec declares the one error body the API returns and FastAPI's `HTTPValidationError`
never appears. Two rules for route authors:

- Never override `default` in a route's `responses`.
- An explicit error status (`404`, `409`, `503`) uses `{"model": ErrorEnvelope}`.

Not covered yet: a non-JSON route (SSE, `EventSourceResponse`), because FastAPI puts the app
`default` under that route's own media type. The first streaming task decides its error
declaration and updates the checker.

The operation ID is the handler's function name: unique across the API, one method per route.
A duplicate fails `make contracts`; rename the handler or pass `operation_id=`.

## Request IDs and logs

- A valid incoming `X-Request-ID` (`[A-Za-z0-9._-]`, 1 to 64 characters) is kept. Anything
  else is replaced with a new 32-character hex ID and is never logged. Every response carries
  the header, including 500s.
- Logs are one JSON object per line on stdout: `ts`, `level`, `logger`, `message`,
  `request_id` (inside a request) and `exception` (when there is one). uvicorn's loggers use
  the same format; its own access log is off.
- Extra keys go in `extra={"fields": {...}}`. The core keys win: a field named `ts`, `level`,
  `logger`, `message`, `request_id` or `exception` is dropped, never written over the real one.
- Each request writes one access line with `method`, `path`, `status` and `duration_ms`. The
  query string, headers and bodies are never logged. A path longer than 512 characters is cut
  and the line gets `"path_truncated": true`.
- `LOG_LEVEL` applies to every logger, uvicorn's included. `httpx` and `httpcore` stay at
  `WARNING` so outbound URLs (which may carry keys in the query string) are never logged.

## Routes

`GET /health` runs `SELECT 1` through `session_scope` and returns
`200 {"status": "ok", "database": "ok"}`. When the database cannot be reached it returns `503` with
the `database_unavailable` envelope within 5 seconds (see Timeouts above). The message is fixed text: no exception text,
host, user or password. The log line records only the exception type. It is one unversioned
endpoint (no live/ready split). There are no other routes; Swagger, ReDoc and `/openapi.json` are
switched off; the schema is exported offline by `make contracts` into `packages/api-contracts`.

## Modules

The twelve modules of ADR-001 are packages under `aibos_api.modules`: `identity`, `audit`,
`llm`, `brain`, `proposals`, `sources`, `onboarding`, `snapshots`, `integrations`, `tools`,
`receptionist` and `simulation`. Only `identity` has code so far (`service.py` and
`_auth_context.py`, T006); the others hold only an `__init__.py`. The may-import table is
in [`docs/architecture/overview.md`](../../docs/architecture/overview.md) section 3. Files are
added as a module needs them, by this convention:

- `router.py` is the HTTP edge. Only `app.py` imports it (by convention).
- `service.py` holds the public functions other modules may call.
- `schemas.py` holds the public Pydantic models.
- Files that start with `_`, such as `_models.py` and `_repository.py`, are private to the module.
- A port adapter lives in the module that owns the integration (ADR-008).
- `aibos_api.core` is shared platform code. It imports no module and not `aibos_api.app`.

`make imports` enforces the boundaries with import-linter (16 contracts under
`[tool.importlinter]` in the root `pyproject.toml`; a stage of `make verify`, no stack or `.env`
needed):

- the may-import table: a module imports only the modules in its "May import" column (one
  `module-<name>` contract each). A chain through modules it may import is fine
  (tools -> snapshots -> brain): each step is checked by its own module's contract;
- `aibos_api.core` imports no module and not `aibos_api.app`; no module imports `aibos_api.app`;
- `aibos_api/__init__.py` and `modules/__init__.py` import no module, so they cannot relay one;
- a file whose name starts with `_` is imported only from inside its own package.

Imports under `TYPE_CHECKING`, relative imports and imports inside functions all count.
`apps/api/tests/test_import_boundaries.py` also keeps the layout closed: the top of `aibos_api`
holds only `__init__.py`, `app.py`, `core/` and `modules/`, and `modules/` holds only module
packages, so no code sits outside every contract. It also requires the table to stay acyclic.
Run one contract by id with
`uv run --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo --contract module-identity`.
It does not check the "(read)" and "(status)" qualifiers, that only `app.py` imports
`router.py`, dynamic imports (`importlib.import_module`), or the tests (they are not analysed).
Adding a module or changing the table means changing the contracts in the same pull request;
the test fails until they match.

## Tests

`make test` runs `apps/api/tests`. They are hermetic: they never read the real `.env` (the
`DATABASE_URL` is scrubbed and tests pass an unreachable one) and need no Docker.

`make integration` runs `tests/integration` against the local Postgres. It is the integration
stage of `make verify`. Run `make up` first. If `DATABASE_URL` is missing or Postgres cannot be
reached, the run fails with "run make up"; it never skips. The tests write no rows and run no DDL.

## Job queue

Background work goes through `JobQueuePort` (ADR-016). The port, its in-memory fake and the Procrastinate adapter live in `aibos_api.core.jobs`, not in a module: `sources`, `onboarding` and `simulation` all enqueue and may not import each other. This is the one exception to "an adapter lives in the module that owns the integration".

- `enqueue` needs the caller's `AsyncSession`, so the job is written in the caller's transaction and is lost if that transaction rolls back. The API process never opens a queue connection pool.
- Every job carries a `business_id` (a `UUID`, from verified membership) and a Pydantic payload that holds identifiers, not content or secrets.
- Tests use `InMemoryJobQueue` (`run_pending` runs jobs inline). Only `procrastinate_adapter.py` imports the `procrastinate` library, and the worker connects with the same URL parameters as the engine (`sslmode`, ...).
- The worker side (`aibos_workers`) and the persistent queue schema in the development database come with T019. `make integration` runs the adapter in a throwaway schema.
