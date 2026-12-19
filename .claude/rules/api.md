---
paths:
  - "apps/api/**"
  - "apps/workers/**"
---
# API and worker rules

- One package per module under `apps/api/src/aibos_api/modules/<name>`: identity, brain,
  proposals, sources, onboarding, snapshots, receptionist, tools, integrations, simulation,
  audit, llm, channels (T315: `MessagingPort`, its fake, the webhook; `receptionist` never imports it), billing (B1, ADR-038: money in whole minor units, never a float). A module exposes a service interface; other modules call that, never its
  tables or internals.
- `make imports` checks imports, not SQL. Do not add a query on another module's table: call its service, or a named read
  file such as `tools/inbox_reads.py`. The reads that exist are listed in `docs/architecture/overview.md`, section 3; they
  are not a pattern to copy.
- No branch on a business's category or vertical, and no vertical word in new product code or prompts: it comes from the
  template (`docs/architecture/modular-business-os.md`, section 4). Prices, plans and limits live in `billing` only.
- Every request runs with the caller's auth context set on the database transaction so RLS
  applies (ADR-003). No user request uses the service-role key or a superuser connection.
- A route that serves a signed-in user takes `UserSessionDep` (identity) and declares `responses=AUTH_RESPONSES`. It never takes `SessionDep`, and `UserContext` is built only from a verified token. `apps/api/tests/test_user_routes.py` fails a route that breaks this.
- `business_id` comes from verified membership on the server, never from the request body alone.
- Validate input with Pydantic at the edge. Return the standard error envelope with a stable code; do not override the `default` error response, and give an explicit error status `ErrorEnvelope`. Operation IDs are handler names and must be unique. A streaming route (SSE) takes `response_class=StreamingResponse` (errors stay the JSON envelope), declares its 200 with `event_stream_response(<event model>)` and `openapi_extra=EVENT_STREAM` (`core/openapi.py`), and never raises inside its body generator. Work that outlives its request (a turn) takes `UserScopeDep` beside `UserSessionDep` and runs in a task the app holds.
- Mutations that can be retried take an idempotency key. Mutations write an audit event.
- External systems are reached only through a port (`LLMPort`, `StoragePort`, `JobQueuePort`,
  `CalendarPort`, `MessagingPort`). Each port has a fake; tests use the fake.
- Tell a customer an action succeeded only after the external system confirmed it.
- Anything about time takes an injected clock and an explicit IANA time zone. Never server local time.
- Long work goes to the job queue; request handlers stay fast. Jobs are idempotent.
- Request limits (T051): a body over `REQUEST_BODY_MAX_BYTES` is refused by `core/body_limit.py` before anything reads it, so a new
  route that takes a larger body must cap its own while reading and be added to `EXEMPT` there (the route-table test fails an
  uncapped one). A route that writes the Brain or publishes takes the per-account limit as a ROUTE dependency
  (`identity/limits.py`), after sign-in and before the user transaction, keyed by the verified user id, never a business id. The
  counters are in this process's memory, so a second API process needs them moved first. An error's `details` are cut by
  `core/errors.py`: never put a caller's text in one without it.
- Changing a route or schema means regenerating `packages/api-contracts` (`make contracts`) in the same change.
- Third-party API shapes: read `docs/references/` or the official docs. Do not write them from memory.
