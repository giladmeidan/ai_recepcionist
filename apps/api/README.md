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
| `SUPABASE_URL` | `http://` or `https://` origin of Supabase Auth, such as `http://127.0.0.1:54321` | none: required |

`DATABASE_URL` is a secret (`SecretStr`): its password never appears in `repr`, `str`, a dumped
settings dict, a startup error or a log line. Both URL spellings use the `psycopg` (version 3)
driver; any other scheme is refused, and so is a host that is not a plain hostname or IP
address (an unencoded `@` in the password would otherwise turn its tail into the host). A missing, empty or invalid value stops the app at startup
with a message that names `DATABASE_URL` and (when it is missing) says to run `make up`; the
message never contains the value. `Settings.engine_url` is the value as a SQLAlchemy `URL`.

`SUPABASE_URL` is where the API finds Supabase Auth's public keys. It must be a bare origin: a
scheme of `http` or `https`, no user name, no path (other than `/`), no query, no fragment; a missing
or bad value stops the app at startup with a message that names `SUPABASE_URL` and never contains
the value. It must be exactly the address Supabase Auth puts in the token's `iss`, which is the
value `make up` writes (`http://127.0.0.1:54321`): the issuer is matched exactly, so
`http://localhost:54321` is a different issuer and every real token would be refused. The token
issuer (`<SUPABASE_URL>/auth/v1`) and the keys URL
(`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`) are derived from it (`Settings.supabase_issuer`,
`Settings.supabase_jwks_url`). `make up` writes it to `.env`.

The one `.env` at the repo root is the only config file. Real environment variables override
it. Keys that belong to other apps (`ANTHROPIC_API_KEY`, `GOOGLE_*`) and the other `SUPABASE_*`
keys (the publishable and secret keys) are ignored and never declared here: the API holds no
Supabase secret (invariant 3).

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
  keepalives and `tcp_user_timeout` (Linux) let the OS notice a dead peer, but only a peer's kernel
  that stops answering; a stalled middlebox or a paused server keeps answering the probes. A host
  that resolves to both `::1` and `127.0.0.1` can use the connect timeout twice; the 4-second
  bound still holds.
- **Every user transaction has a deadline (T036).** `identity.user_session_scope` runs inside
  `core.db.transaction_deadline`: the whole transaction (waiting for a pooled connection, the
  pre-ping, connecting, the role check, the context statement, the route's statements, the commit
  and the rollback) ends within `USER_TRANSACTION_DEADLINE_SECONDS = 4.0`, or the user route
  answers 503 `database_unavailable` (`TransactionDeadlineExceeded`, which `is_database_unavailable`
  counts as an outage; a bare `TimeoutError` is not). At 4 s the task is cancelled, and cancelled
  again every `DEADLINE_CLEANUP_SECONDS = 0.25` until the block exits (standard library only). One
  cancellation is not enough: psycopg answers the first cancellation of a wait by asking the server
  to cancel the query on a new connection and waiting for it (about 5 s plus 5 s on a silent
  network), and answers a second one by closing the connection at once. When the first lands in a
  statement, the second ends it (4.25 s). When it lands in a wait that is not the database (a
  provider call), the rollback that follows is the first database wait to meet the silence, so it
  needs the second and a third (4.5 s, the worst case, under the 5 s promise). The log line carries
  `interruptions` (1: the first was enough; more: a wait did not let go). A cancellation inside a
  driver wait (a statement, the pre-ping, the commit) makes SQLAlchemy invalidate the connection, so
  it is never checked back in with the old transaction's role and claims. A deadline that lands
  outside the database on a healthy network rolls back and the same connection goes back to the
  pool clean: the context is transaction-local, so the rollback clears it (a test pins both). The
  scope must be entered and exited in one task (FastAPI does this); a route that does long
  non-database work inside a user transaction is cut at 4 s, so long work goes to the job queue. A
  deadline that falls during the commit leaves the outcome unknown: the server may still commit, so
  a retried non-idempotent mutation can run twice. psycopg's own warning when its cancel request
  cannot connect names the host and port, so `create_engine` installs a filter that keeps only
  `query cancellation failed`.
- **`pool_pre_ping`** is on, so a connection the server dropped (a restart) is replaced instead of
  failing the next check.
- **One engine.** There is no admin or service-role engine.

**The database role is `aibos_api`** (ADR-017): a login role that cannot bypass Row-Level
Security, owns nothing and can only `SET ROLE authenticated`. `make up` writes `DATABASE_URL` as
that role, after you have applied the migrations (`pnpm exec supabase migration up`); it never
falls back to the `postgres` superuser. Used on its own, `session_scope` has no privilege on a
tenant table: it fails with "permission denied" instead of bypassing RLS.

**The API refuses to run on a login that can bypass RLS (T007).** Every new physical connection
of the API's SQLAlchemy engine (`create_engine`) runs one query on `pg_roles` (the SQLAlchemy
`connect` event, so once per connection, not per transaction). The login is refused when it is a
superuser, has `BYPASSRLS`, or may switch role (`pg_has_role(..., 'SET')`, PostgreSQL 16 and later)
to a role that is or has either (Supabase's `authenticator` can become the privileged API role this
way). At startup the lifespan opens one connection so a reachable bad login stops the app
(`UnsafeDatabaseRole`; the message names the role and says "make up", never the URL or password). A login whose `session_user` differs from its `current_user` (a `role` option in `DATABASE_URL`, `PGOPTIONS` or a role setting on the login) is refused first, because the role query would test the role it runs as and not the login (T044).
If the database cannot be reached at startup the app starts anyway, because `/health` reports a
down database (T014); each later connection is then checked as it is made, and `/health` answers
503 `database_unavailable` for a refused one. Code that builds its own engine calls
`guard_against_bypass_role(engine)`. The worker's job-queue connection pool runs the same query and decision on every new connection, then switches to the narrow `aibos_queue` role (see "Job queue").

**User data goes through `identity.user_session_scope(factory, UserContext(user_id=...))`.** It
opens the same one transaction and, as its first statement, switches to `authenticated` and sets
the caller's JWT claims, all transaction-local, so RLS evaluates as that user and nothing reaches
the next transaction on the pooled connection. Do not commit or roll back inside it.

**A route that serves a signed-in user takes `UserSessionDep`** (`from
aibos_api.modules.identity.service import UserSessionDep`), never `SessionDep`. It checks the
bearer token first (`get_current_user`) and only then opens `user_session_scope` for that user,
so a refused token costs no database connection. `UserContext` is built in one place, from a
verified token. A unit test walks every route and fails if one other than `GET /health` lacks
`get_user_session` or takes `get_session`. Give such a route `responses=AUTH_RESPONSES` (from
`aibos_api.core.openapi`) so its `401` and `503` are in the spec.

**Every user transaction has two server-side bounds (T008, T068).** The one context statement
also runs `set_config('statement_timeout', :timeout, true)` and
`set_config('idle_in_transaction_session_timeout', :idle_timeout, true)`
(`modules/identity/_auth_context.py`). Both are transaction-local, so the next transaction on the
pooled connection is back to the login role's own values. They sit on either side of the client's
transaction deadline (4 s, plus at most two 0.25 s gaps, T036):

- `USER_STATEMENT_TIMEOUT = "3s"` is shorter. A single slow statement ends on the server with
  SQLSTATE 57014, which `is_database_unavailable` treats as class 57: a `503`
  `database_unavailable`, and the log holds the driver error class and no SQL text. The client
  rolls back and the connection goes back to the pool. With a longer timeout, the deadline would
  cancel the statement first, which costs a cancel connection and a discarded pooled connection.
  (Supabase's own 8 s role setting for `authenticated` does not apply after
  `set_config('role', ...)`.)
- `USER_IDLE_IN_TRANSACTION_TIMEOUT = "5s"` is longer than the whole client bound, so it never
  ends a live request's transaction. When a client gives up at the deadline (a silent network),
  the backend it leaves in a live transaction is ended by the server 5 s after its last statement,
  and its locks are released. Limit: Postgres resets transaction-local settings when a statement
  error aborts the transaction, so a backend left in an aborted transaction is not ended by this.
  It holds no lock there, only a connection slot, until server-side TCP keepalive notices (T090).
  An error inside a savepoint (`begin_nested`, as `enqueue` uses) aborts only the savepoint: the
  outer transaction keeps its locks and this setting, so the server still ends that backend 5 s
  after it went idle, and a lock is held for 8 s at most (3 s statement + 5 s idle).

**The role check (T008).** `identity.businesses.require_role(session, business_id, allowed)` is what
a later module's route calls to authorize by role (`owner`, `administrator`, `operator`, `viewer`).
`allowed` is a frozenset the caller lists; there is no hierarchy. Not a member (or no such business):
`404` `not_found`, so the answer never says the business exists. A member with another role: `403`
`forbidden`. It decides by `auth.uid()` in the database, never by an email or phone claim.

### Access tokens

`Authorization: Bearer <access token>` from Supabase Auth, checked by the API itself
(`modules/identity/_jwt.py`, PyJWT):

- Only `ES256` is accepted; the algorithm list is ours, never the token's, so `alg: none` and HS256
  tokens (the local anon key is one) are refused on the header.
- The public key is the one in Supabase Auth's JWKS with the token's `kid`. The API keeps its own
  copy of the key set for 5 minutes and answers a known `kid` from it without waiting. An unknown
  `kid` refetches at most once per 30 seconds, one fetch at a time (a request that finds one running
  gets 503 at once, it does not queue). Any failure of a fetch (refused, timed out, reset, not JSON,
  not an object, no usable ES256 key, over 64 KiB) is a 503 and stops all fetching for 5 seconds. A
  fetch runs in a thread, with a 2 second timeout per socket operation and a 3 second total, follows
  no redirect, and the whole check ends within 4 seconds. Nothing is fetched at startup. After the 5
  minutes, with Auth down (a failed or timed-out fetch, a garbled or oversized body), a known `kid`
  is still served from the copy (one warning per serve in the log) until the copy is 1 hour old, one
  token lifetime, counted by the larger of the monotonic and the wall clock so a sleeping host cannot
  stretch it; after that it gets 503 until Auth is back. An unknown `kid` is never served from an old
  copy. A fetch that works replaces the copy whole, so a key Auth no longer publishes stops working
  on the next lookup (a lookup that arrives while that fetch is still running may still get the old
  copy). If Auth answers with a key set that holds no usable ES256 key, that is Auth's answer, not an
  outage: the old copy is dropped, and every lookup is a 503 until Auth publishes a key. The cost: a
  signing key that is revoked while the API cannot reach Auth keeps working for up to an hour, and
  whoever holds a stolen key has a reason to cause that outage; the cap must be re-checked when the
  hosted JWKS arrives. To stop trusting the copy now, restart the API: with no copy, every key lookup
  is a 503 until Auth is reachable again.
- Checked: signature, `exp`, `iat` and `nbf` (10 seconds of leeway for clock skew between the
  Docker VM and the host), `aud` is exactly `authenticated`, `iss` is exactly
  `<SUPABASE_URL>/auth/v1`, `exp`, `iat`, `sub`, `aud`, `iss` are present, `role` is
  `authenticated`, `is_anonymous` is absent or exactly `false`, `sub` is a UUID in its canonical
  lower-case form. A second `Authorization` header is refused; the scheme name `Bearer` is not
  case-sensitive. A token over 16 KiB is refused first.
- The database context carries only `aud`, `exp`, `iat`, `iss`, `role`, `email`, `phone`,
  `session_id`, `aal`, `amr`, `is_anonymous` and `app_metadata`. `user_metadata` is editable by the
  user, so it never reaches `auth.jwt()`.
- Every refusal is the same `401` `unauthenticated` with `WWW-Authenticate: Bearer`; the response
  never says which check failed. The log gets one line with the exception class name only, never
  the token or the email. If the keys cannot be fetched the answer is `503` `auth_unavailable`,
  not 401, so a web app does not sign a user out because Auth is down.
- A token stays valid until `exp` (at most one hour locally) even after the user signs out: the API
  does not ask Auth whether the session was revoked.

## Error envelope

Every error response has one shape:

```json
{"error": {"code": "not_found", "message": "Not Found", "request_id": "3f2a..."}}
```

- `code` is stable. The web app translates by `code` (Hebrew first); it never shows `message`,
  which is English text for developers and logs.
- `request_id` equals the `X-Request-ID` response header.
- `details` is a list of `{loc, msg, type}`. `validation_error`, `duplicate_entry`, `undo_refused`,
  `proposal_decided` and `publish_refused` have it. The request input is never echoed back.
- Unexpected exceptions give `internal_error` (500) with no exception text; the traceback is
  logged with the request ID.

| Code | Status | When |
|---|---|---|
| `validation_error` | 422 | The request body, query or path failed validation |
| `not_found` | 404 | No such route |
| `method_not_allowed` | 405 | Wrong HTTP method |
| `http_error` | the original | Any other HTTP exception, or an `AppError` using this code |
| `internal_error` | 500 | An unhandled exception |
| `database_unavailable` | 503 | `/health`, or a route that serves a signed-in user, could not use the database: it was unreachable, the connection broke, the pool was full, the server cancelled the work, or the login was refused (fixed message, no driver text) |
| `unauthenticated` | 401 | No valid access token (one fixed message, header `WWW-Authenticate: Bearer`) |
| `auth_unavailable` | 503 | The keys that check access tokens could not be fetched |
| `forbidden` | 403 | A member of the business whose role may not do this |
| `duplicate_entry` | 409 | The Brain already has this name, date or weekday; the detail's `loc` is `["body", <field>]` |
| `entry_limit_reached` | 409 | The list is full (services 200, employees 50, FAQs 100, hours 100: `limit` in `brain/service.py`) |
| `undo_refused` | 409 | An owner's change cannot be undone, and nothing was written; the detail's `type` is `already_undone`, `changed_again`, `key_taken` or `list_full` |
| `proposal_decided` | 409 | The suggestion was already decided; the detail's `type` is `approved`, `rejected` or `superseded` |
| `proposal_changed` | 409 | The entry is not the one `seen_updated_at` names any more; nothing was written |
| `proposal_incomplete` | 409 | The suggestion is not a whole entry as it is: it can only be approved edited |
| `publish_refused` | 409 | The Brain cannot be published; one detail per reason, its `type` is `no_services`, `no_weekly_hours` or `document_too_large` |

Module code raises `AppError(code, status_code, message, details=...)` (in `aibos_api.core.errors`) for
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

A streaming route (server-sent events, the receptionist's chat) takes
`response_class=StreamingResponse`, whose media type is None, so its errors are declared
under `application/json` and the checker passes as it is. Its 200 is declared with
`event_stream_response(<event model>)` plus `openapi_extra=EVENT_STREAM`, and
`install_event_streams` (called by `create_app`) moves it to `text/event-stream`: the
generated TypeScript types then hold the event union (`ChatEvent`) under that media type.
FastAPI's own `EventSourceResponse` is not used: it needs a generator route, and the user's
session must commit before the stream starts. The events and the way a turn reaches them are
in `modules/receptionist/events.py` and `router.py`.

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
endpoint (no live/ready split).

`GET /v1/me` returns `{"id": "<uuid>", "email": "<string or null>"}` for the bearer token's user. Both
values are read from the database inside `user_session_scope` (`auth.uid()`,
`auth.jwt() ->> 'email'`), which shows that the database sees the caller. It answers `401`
`unauthenticated`, or `503` `auth_unavailable` (see Access tokens), or `503` `database_unavailable` when the
database cannot be used (a `permission denied` or any other bug stays `500` `internal_error`). `POST /v1/businesses` (operation `create_business`) takes `{"name", "time_zone", "category"}`, all
required, and answers `201` with the business view: `id`, `name`, `time_zone`, `category`, `role` (the
caller's, `owner` here) and `created_at`; never `created_by`. The name is trimmed, 1 to 120
characters, with no control character. The time zone must be an exact, case-sensitive IANA name known
to Python's `zoneinfo` (`Asia/Jerusalem`, `UTC`); an offset, a padded or a lower-case name is `422`
`validation_error`. The category is one of `hair_salon`, `barbershop`, `nail_studio`,
`beauty_salon`, `other`. Any other field (`id`, `created_by`, `role`) is `422`. The business and the
`owner` membership are written in the caller's one transaction. `GET /v1/businesses`
(`list_businesses`) answers `{"businesses": [view, ...]}`, the caller's, oldest first.
`GET /v1/businesses/{business_id}` (`get_business`) answers the view, or `404` `not_found` for an id
that does not exist or is not the caller's (the same answer), or `422` for a malformed id. All three
answer `401`, and `503` when the database cannot be used. There is no update or delete route for the business itself yet.

**The Brain and publishing (T102)**, under `/v1/businesses/{business_id}`. Any member reads, the owner
and an administrator edit, only the owner publishes (`403` `forbidden`).

| Route | Does |
|---|---|
| `GET /brain` | The whole Brain; a null is "not known" |
| `POST /brain/<list>`, `PUT` and `DELETE /brain/<list>/{entry_id}` | `services`, `employees`, `faqs`, `hours`. `PUT` replaces every field |
| `PUT /brain/location`, `PUT /brain/preferences` | Create or replace the one row |
| `PUT /brain/weekly-hours` `{days}`, `PUT /brain/policies` `{policies}` | The whole set in one transaction: a weekday or topic that is not sent loses its row. Dated days are not touched |
| `POST /brain/changes/{change_id}/undo` | `204`: takes back one save of the owner or an administrator (a whole week or all the policies is one save), with the old ids and sources. `409` `undo_refused` when an entry was changed since; the newest change goes first. A published version is not changed |
| `GET /snapshots/live`, `POST /snapshots` | The live version without its document, or null; publish (`created` is false when nothing changed) |

The routes that change the Brain are in the `proposals` module, the only one that may write it (ADR-024). A save
leaves one `proposals` row per entry it changed (before, after, who) in the same transaction as its audit event;
a save that changes nothing leaves none.

**What was suggested (T201)**, under `/v1/businesses/{business_id}/proposals`. Any member reads, the owner and an
administrator decide. No route makes a suggestion: `proposals.suggest.suggest` does, called by our own code.

| Route | Does |
|---|---|
| `GET /proposals` | `waiting` (at most 200, `more` says there are others): each with the entry as it is (`before`), as it would be (`after`), what keeps it out of bulk (`blocks`) and where it was found; `origins`: the approved suggestion behind each entry of the Brain; `changes`: the last five saves that were not undone |
| `GET /proposals/count` | `{"waiting": n}` |
| `POST /proposals/{id}/approve?seen_updated_at=` | `204`: applies it as it is. `seen_updated_at` is `before.updated_at` exactly as it was given, or `none` when `before` was null; it is always sent |
| `POST /proposals/{id}/approve/<kind>?seen_updated_at=` | `204`: applies the whole entry in the body instead (the same body as the form's). `404` for another kind |
| `POST /proposals/{id}/reject` | `204` |
| `POST /proposals/bulk-approve` `{proposal_ids}` | One to a hundred. `{approved, not_approved: [{id, reason}]}`: what has to be decided alone stays as it is. An id that is not this business's suggestion: `404`, nothing written |

In a `422` the `loc` ends in the field (`["body", "name"]`, `["body", "days", 2, "opens_at"]`). The rules between
fields have no field name: `["body"]` for a service's price pair, a day's times or the languages,
`["body", "days", 2]` for one day of the week.

There are no other routes; Swagger, ReDoc and `/openapi.json` are
switched off; the schema is exported offline by `make contracts` into `packages/api-contracts`.

## Modules

The twelve modules of ADR-001 are packages under `aibos_api.modules`: `identity`, `audit`,
`llm`, `brain`, `proposals`, `sources`, `onboarding`, `snapshots`, `integrations`, `tools`,
`receptionist` and `simulation`. Only `identity` has code so far (`service.py`, `businesses.py`, `router.py`, `schemas.py`,
`_jwt.py` and `_auth_context.py`; T006, T007, T008); the others hold only an `__init__.py`. The may-import table is
in [`docs/architecture/overview.md`](../../docs/architecture/overview.md) section 3. Files are
added as a module needs them, by this convention:

- `router.py` is the HTTP edge. Only `app.py` imports it (by convention).
- `service.py` holds the public functions other modules may call.
- `schemas.py` holds the public Pydantic models.
- Files that start with `_`, such as `_models.py` and `_repository.py`, are private to the module.
- A port adapter lives in the module that owns the integration (ADR-008).
- `aibos_api.core` is shared platform code. It imports no module and not `aibos_api.app`.

`make imports` enforces the boundaries with import-linter (19 contracts under
`[tool.importlinter]` in the root `pyproject.toml`; a stage of `make verify`, no stack or `.env`
needed):

- the may-import table: a module imports only the modules in its "May import" column (one
  `module-<name>` contract each). A chain through modules it may import is fine
  (tools -> snapshots -> brain): each step is checked by its own module's contract;
- `aibos_api.core` imports no module and not `aibos_api.app`; no module imports `aibos_api.app`;
- `aibos_api/__init__.py` and `modules/__init__.py` import no module, so they cannot relay one;
- a file whose name starts with `_` is imported only from inside its own package. The worker
  (`aibos_workers`) is analysed too, so this holds for it: it calls a module's service, never
  its `_` files;
- `aibos_api` never imports `aibos_workers` (`api-not-workers`, ADR-001), directly or through a
  chain;
- only `proposals` imports `brain/writes.py`, the file that changes the Brain (`brain-writes`), and
  `sources`, the worker and `proposals/suggest.py` cannot reach it, `proposals/owner.py` or `proposals/review.py`
  through anything (`owner-path`, ADR-024).
- only `proposals` and `onboarding/confirm.py` (rule C of the setup agent, T235) import `proposals/review.py`, the
  file that approves a suggestion (`review-importers`, ADR-024, ADR-035).

Imports under `TYPE_CHECKING`, relative imports and imports inside functions all count.
`apps/api/tests/test_import_boundaries.py` also keeps the layout closed: the top of `aibos_api`
holds only `__init__.py`, `app.py`, `core/` and `modules/`, and `modules/` holds only module
packages, so no code sits outside every contract. It also requires the table to stay acyclic.
Run one contract by id with
`uv run --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo --contract module-identity`.
It does not check the "(status)" qualifier or "(read)" of any module but `brain`, that only `app.py` imports
`router.py`, dynamic imports (`importlib.import_module`), or the tests (they are not analysed).
Adding a module or changing the table means changing the contracts in the same pull request;
the test fails until they match.

## Tests

`make test` runs `apps/api/tests`. They are hermetic: they never read the real `.env` (the
`DATABASE_URL` is scrubbed and tests pass an unreachable one) and need no Docker.

`make integration` runs `tests/integration` against the local Postgres. It is the integration
stage of `make verify`. Run `make up` first. If `DATABASE_URL` is missing or Postgres cannot be
reached, the run fails with "run make up"; it never skips. The identity tests (T007) sign up two throwaway users through local Auth (random `t007-` addresses, deleted at the end of the run; local Auth allows 30 sign-ups and sign-ins per 5 minutes per IP) and create and drop throwaway login roles through `admin_sql`; the older tests write no rows and run no DDL.

## Job queue

Background work goes through `JobQueuePort` (ADR-016). The port, its in-memory fake and the Procrastinate adapter live in `aibos_api.core.jobs`, not in a module: `sources`, `onboarding` and `simulation` all enqueue and may not import each other. This is the one exception to "an adapter lives in the module that owns the integration".

- `enqueue` needs the caller's `AsyncSession`, so the job is written in the caller's transaction and is lost if that transaction rolls back. The API process never opens a queue connection pool.
- **A job's definition says where it waits (T379, ADR-047):** `lane` (`customers` or `background`, the default), `priority` (one of the lane's list, `LANE_PRIORITIES`) and, in `customers` only, `spread_by`, the payload's id field that spreads one business's jobs over its `WORKER_TURNS_PER_BUSINESS` places. Call sites name none of them. At most one job runs per business, lane and place.
- Every job carries a `business_id` (a `UUID`, from verified membership) and a Pydantic payload that holds identifiers, not content or secrets.
- Tests use `InMemoryJobQueue` (`run_pending` runs jobs inline). Only `procrastinate_adapter.py` imports the `procrastinate` library, and the worker connects with the same URL parameters as the engine (`sslmode`, ...).
- **The queue schema and roles (T019, ADR-018).** Two migrations install Procrastinate 3.12.0 in the schema `procrastinate` and a NOLOGIN role `aibos_queue`. Only `aibos_queue` has rights on the queue tables. `aibos_api` has USAGE on the schema and EXECUTE on two `SECURITY DEFINER` functions, `procrastinate.aibos_enqueue_v3(task_name, payload, lane, priority, place)` and the older `aibos_enqueue_v1(task_name, payload)`; the delayed `v4` and `v2` are the job role's alone. Since T043 only the worker's login may `SET ROLE aibos_queue`. Nothing is granted to `anon`, `authenticated`, `service_role` or PUBLIC.
- **To enqueue:** in one transaction, call `apply_job_business(session, business_id)` (`aibos_api.core.jobs.business`), then `queue.enqueue(session, job, business_id=..., payload=...)`. The helper sets `aibos.job_business_id` and a marker `aibos.job_xact` (this transaction's id), both transaction-local; no `request.jwt` setting is touched. The function takes the business from that setting, never from an argument, and refuses it unless the marker is the current transaction's, so a stale session-level value is not trusted. The adapter refuses an enqueue whose setting names another business or none. The fake needs no setting, and has no 8 KB payload cap (the real function refuses a payload over 8,192 bytes), so a caller that forgets the setting or sends a large payload passes the unit tests and fails the integration tests, closed. Only `JobRejected` (the function's fixed refusal, or `permission denied`) means the job itself was refused; any other database error is `JobQueueUnavailable`. Enqueue inside `user_session_scope` is refused (`JobRejected`): that decision belongs to the first user route that enqueues (ADR-018).
- **The worker's pool (T019).** `open()` makes a psycopg pool whose every new connection, and Procrastinate's LISTEN connection, runs the bypass-role query and decision of `core/db.py`, then `SET ROLE aibos_queue`. A login that can bypass RLS fails `open()` at once with `UnsafeDatabaseRole`. `job_status()` is operations-only: a test fails if a module outside `core.jobs` imports the adapter or names it.
- The process that runs the worker is `python -m aibos_workers` (T034; start, stop and every startup line in `docs/runbooks/job-queue.md` section 4). At startup it calls `ProcrastinateJobQueue.preflight()` (the database is reachable, the login cannot bypass RLS, the queue is installed), then builds `open_business_scope(settings)` (`aibos_api.core.jobs.business`: its own engine, disposed at the end) for `run_worker(handlers, scope, wait=..., install_signal_handlers=..., shutdown_timeout=...)`, which has no default scope. The scope gives each handler `context.session`: one transaction that starts with `apply_job_business`, commits when the handler returns and rolls back when it raises (T033). A handler's follow-up enqueue goes through that session, with no second `apply_job_business`. `make integration` runs the adapter in throwaway schemas with throwaway roles; it never creates the real `procrastinate` schema or touches `aibos_api`'s memberships. Migrations and upgrades: `docs/runbooks/job-queue.md`.
