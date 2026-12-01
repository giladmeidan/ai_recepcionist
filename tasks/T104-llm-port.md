# T104 — `LLMPort`: Claude adapter, scripted fake, record/replay, cost cap, call logging (`llm_calls` in stage 2)

| | |
|---|---|
| Phase | 1 — Walking skeleton (started ahead of the Phase 0 exit, owner's yes of 2026-12-01) |
| Tags | `ai` `owner` (stage 2 adds a tenant table: `schema`, see Open question 4) |
| Depends on | T003 (done) |
| Branch | `task/T104-llm-port` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions"). Lane A (T047) runs in parallel on the same shared local stack.

- Never merge, never bring `main` into this branch, never clean up the worktree. Never edit
  `tasks/BOARD.md` or `HANDOFF.md`: proposed rows and handoff lines go in this file's Build log.
- **Paths this task owns:** `apps/api/src/aibos_api/modules/llm/**`; **new** files under
  `apps/api/tests/llm/**` (tests, helpers, cassettes); the dependency lines in
  `apps/api/pyproject.toml` and `uv.lock` (**flag the diff to the orchestrator before committing**).
  T047 edits only `apps/api/tests/test_jobs.py` among these areas, so there is no overlap.
- **Never edit:** any existing file in `apps/api/tests/` (including `conftest.py`), `tests/integration`,
  `tests/tenant-isolation`, `tests/support`, `apps/api/src/aibos_api/core/**` (T047 owns `core/jobs`),
  `apps/api/src/aibos_api/app.py`, `supabase/migrations`, `apps/workers`, `apps/web`, `packages/ui`.
  The exceptions are the items under "Needs orchestrator sign-off" below, and only once signed off.
  Stage 2 widens this list only when the orchestrator gives the migration slot (see Stage 2).
- **No migration is written or applied until the orchestrator says the slot is free** (after T047
  merges). Stage 1 must be complete and green on its own.
- **API key:** the owner puts `ANTHROPIC_API_KEY` into this worktree's root `.env` themself (via the
  orchestrator). Never ask for the key, never print, log, echo or commit it, never copy it from
  anywhere, never read any `.env` other than through the app's normal settings loading, and never
  read the main checkout's `.env`. Build and test with the fake and replay first. **Stop and report
  to the orchestrator before the first real call** (AC 17); the real calls happen only once the key
  is present.
- **Real calls:** `claude-haiku-5-5` only (CLAUDE.md rule 7), at most a handful in total, hard cap
  $1 per run, expected total well under $0.10. `make verify` never makes a real call and never
  needs a key.
- Load the `claude-api` skill before writing code that calls the Anthropic API (`.claude/rules/ai.md`).
  Third-party facts come from `docs/references/claude-api.md`, `docs/references/llm-testing-and-evals.md`
  or a doc page opened now; where the installed SDK disagrees with a reference, the installed SDK
  wins and the reference is corrected in this PR.
- A new worktree needs `make setup`, then `make up`, before `make verify`. Use Node 24 (`nvm use`).
  On the shared stack never run `make down`, `supabase stop`, `db reset` or a restart.

### Goal

Every model call in the product goes through one typed `LLMPort`: a Claude adapter for real calls,
a scripted fake and a replay adapter for tests, a hard per-run cost cap, and one record per call
(stage 1: a structured log line behind a sink seam; stage 2: an `llm_calls` row). This is the
foundation T105 (conversation core), T106 (tools) and T108 (evals) build on, and it delivers
`make verify` stage 9 ("LLM replay"), which today prints `SKIP ... T104`. It serves the Phase 1
exit criteria indirectly: the receptionist and the eval baseline both run through it.

### Owner approval

Given on 2026-12-01 (relayed by the Lane B orchestrator):

- T104 (tags `ai` `owner`) may start now, ahead of the Phase 0 exit (T046 → T013).
- **Two stages, one PR.** Stage 1 (build now): everything except the `llm_calls` table — the
  `LLMPort` port, the Claude adapter, the scripted fake, record/replay for tests, the per-run hard
  cost cap, and logging of every call (structured log lines for now, behind a sink/recorder seam so
  the database table plugs in later). Stage 2 (only when the orchestrator says the migration slot is
  free, after Lane A's T047 merges): the `llm_calls` migration and its persistence, in this same PR.
  No migration is written or applied until the orchestrator says so. Stage 1's seam must make
  stage 2 a small, separate add (migration + a database-backed sink + its tests). If T104 is
  otherwise ready before the slot opens, the orchestrator decides whether to wait or ship the table
  as a follow-up row.
- Real API calls: Haiku only (`claude-haiku-5-5`), hard cap $1 per run, a handful of calls in total
  (estimate well under $0.10). The owner puts `ANTHROPIC_API_KEY` in this worktree's `.env`.
  Cassette recording and the one real-adapter check happen only once the key is present.
  `make verify` never makes a real call (replay only) and needs no key.
- **Brief approved, both stages** (owner, typed in the orchestrator's session, 2026-12-01). The
  builder starts on stage 1.
- **Q4:** yes, the approval covers stage 2's `schema` tag. Stage 2 still waits for the
  orchestrator's "slot is yours" after T047 merges.
- **Q2 (owner):** yes, $1 per process for now, set by `LLM_RUN_BUDGET_USD`. The per-business
  spend policy comes later.
- **Owner's rule: whenever a check can be done without a real Claude call, do it that way.**
  - Every error path, cost, budget and logging criterion runs on the fake, or on synthetic
    responses served through the recorder's httpx transport. None makes a real call.
  - Record each cassette exactly once, in one recording session, with the smallest set that proves
    the adapter (Hebrew text, structured output, tool use, one streamed). Drop any cassette that
    another one already proves.
  - That recording session is AC 17's real-adapter check. There is no separate live test, and no
    re-record unless a cassette is wrong; the orchestrator is told before any second session.
  - Nothing in `make verify` or CI ever needs the key.
- **Q1 (orchestrator):** OK, no `stream()` on the port now.
- **Q3 (orchestrator's call, from the invariants and T010's pattern), for stage 2:**
  - (a) Any member role may insert, viewer included, as with `audit_events`, because any member
    can trigger a call. SELECT goes to members.
  - (b) The sink writes in its own short transaction, under the same user's RLS session
    (`user_session_scope`), never the service role.
  - (c) If the sink fails, the model's result is returned, the failure is logged at ERROR, and the
    JSON log line is kept.
  - (d) A call with no business writes no row; the log line still covers it.
- **Q5 (orchestrator):** one PR, as the owner asked, committed in two slices so the review can read
  them apart: (1) port, fake, budget, sink; (2) adapter, record/replay, verify stage.
- **Sign-off items 1–5:** approved in principle, with these holds:
  - The `apps/api/pyproject.toml` / `uv.lock` diff is shown to the orchestrator before it is
    committed.
  - `Makefile`, `scripts/verify.sh`, `.env.example`, `CLAUDE.md` and `docs/process/testing.md` are
    edited locally but not committed until the orchestrator relays Lane A's answer on overlap.
  - `core/logs.py`: stop and ask, as written below.
  - Stage 2's `tests/integration/test_llm_calls.py` and the `REGISTRY` entry come only after T047
    merges.

### Design constraints (from the plan, ADRs and references; not optional)

- **Interface (ADR-007, ADR-008).** One async method, `complete(request) -> response`, Pydantic v2
  models, frozen, `extra="forbid"`. The request carries: `model` (default from
  `LLM_DEFAULT_MODEL`), explicit `max_tokens`, `system` blocks (each with an optional cache
  breakpoint flag — ADR-008's "optional caching hints"), `messages` (user/assistant turns whose
  content is text, `tool_use` or `tool_result` blocks, enough for T105/T106's tool loop), optional
  `tools` (name, description, JSON schema; always sent `strict: true`), an optional structured
  output model (a Pydantic model class), and logging metadata: `purpose`, `prompt_version`,
  `business_id: UUID | None`, `conversation_id: UUID | None`. The response carries text,
  `parsed` (the validated structured output), `tool_calls` (id, name, input as a dict — T106
  validates tool input, not the port), `stop_reason`, usage (input, output, cache read, cache
  creation tokens), the model the provider reported, the provider request id, and `cost_usd`.
  The adapter declares its capabilities (structured output, tools, cache hints; streaming: no).
- **No sampling parameters, no forced tool choice** (dev-plan risk row; `claude-api.md`:
  `temperature`/`top_p`/`top_k` are 400 on API `2026-10-21`; forced `tool_choice` is 400 on
  Opus/Sonnet 5.5). The request model has no field for them; `tool_choice` is never sent other
  than `auto`. Structured output uses `output_config.format` (json_schema); check the exact
  parameter the installed SDK takes (`claude-api.md` lists both `output_config.format` and the
  `messages.parse(output_format=...)` helper).
- **The model proposes, code decides.** A structured output is validated against its Pydantic
  model by the port; a response that fails validation, or ends in `refusal` or `max_tokens`, is a
  typed error, never a half-filled object.
- **Provider SDK only in the adapter** (ADR-008). `anthropic` (and `httpx2`) are imported only by
  the adapter file(s) in `modules/llm`, checked by a static test, not by a new import-linter
  contract. The adapter passes `api_key`, `base_url` and `max_retries` explicitly so the SDK never
  picks up `ANTHROPIC_API_KEY` or `ANTHROPIC_BASE_URL` from the process environment.
- **Settings stay in the module.** An `LLMSettings` (pydantic-settings) in `modules/llm` reads the
  same root `.env` (`aibos_api.core.settings.ENV_FILE`), with the key as `SecretStr`. No change
  to `core/settings.py`.
- **One code path for every adapter.** The fake, the Claude adapter and the replay adapter share
  one helper that does budget check → call → cost → record (like `core/jobs` shares
  `validate_enqueue`/`execute_job` between its fake and its adapter), so cost and logging cannot
  drift between test and real.
- **"Run" and the cost cap.** A run is one `Budget` object: every call through one port instance
  draws on its budget. The factory that builds the Claude adapter makes one `Budget` per call of
  the factory, so one API or worker process is one run, and one pytest session that records is one
  run. The limit is `LLM_RUN_BUDGET_USD` (default `1.00`; zero, negative or non-numeric refused at
  load). Before a call the port reserves `max_tokens × output price` and refuses (`budget_exceeded`,
  no request sent) if spent + reserved would pass the limit; after the call it settles to the actual
  cost. Reservations are taken under a lock so concurrent calls cannot overshoot together. Input
  cost is not pre-estimated, so the cap can be passed by at most the input cost of the calls in
  flight; say so in the code's docstring. Rejected: pre-flight `count_tokens` (a network call per
  request, and one more recording per test).
- **Cost** = from `usage` × a price table in code, `Decimal`, per MTok. Today the table holds only
  `claude-haiku-5-5`: $0.10 input, $0.125 cache write (5 min), $0.01 cache read, $0.50 output; above
  100K prompt tokens (cache reads included) $0.50 / $0.625 / $0.05 / $2.50 (`claude-api.md`, Cost,
  verified 2026-11-27). The builder re-opens the pricing page and records the check in the Build
  log. A model not in the table is refused before any request (`unknown_model_price`): adding a
  model is adding its price row, which is also the point where the owner's yes for a larger model
  applies (CLAUDE.md rule 7).
- **Call record and sink seam.** One `LLMCallRecord` (Pydantic) per call, success or failure,
  with every field ADR-008 asks for `llm_calls` to hold: provider, model requested, model reported
  (the version), prompt version, purpose, business id, conversation id, input/output/cache tokens,
  cost, latency in ms, outcome (a stable code: `ok`, `budget_exceeded`, `unknown_model_price`,
  `refused`, `truncated`, `invalid_output`, `rejected`, `auth_error`, `rate_limited`,
  `spend_limit`, `overloaded`, `unavailable`, `timeout`, `recording_missing`, or the builder's
  equivalent set), stop reason, provider request id; the correlation `request_id` comes from the
  existing log formatter. A `CallSink` protocol with one method, `record(record)`; stage 1 ships a
  `LogCallSink` (one JSON line on logger `aibos_api.modules.llm`, message `llm call`, fields in
  `extra={"fields": ...}` as `core/logs.py` expects). Stage 2 adds a database sink and nothing in
  the port changes.
- **Never logged or recorded by default:** system text, messages, tool definitions' descriptions,
  tool inputs and results, response text, parsed output, thinking blocks, the API key, request
  headers, raw provider error bodies (log the error type and status only). There is no switch to
  turn content logging on in this task.
- **Errors.** Typed port errors with the outcome code: budget, unknown model price, refusal,
  truncation, invalid output, request rejected (400/413), auth (401/403; message never holds the
  key), rate limited (429), spend limit (429 with `enforced_spend_limit_reached`, not retryable),
  overloaded (529), unavailable (5xx, connection), timeout, recording missing. SDK retries stay at
  the SDK default (2) for the real adapter and are `0` in every test (`llm-testing-and-evals.md`:
  retries can consume cassette entries).
- **Record/replay sits under the real adapter**, so replay exercises the adapter's translation,
  not just a stored Python object. The tool is chosen by a probe, not from memory (dev-plan risk
  row: the SDK's HTTP layer is now `httpx2`, and patch-based mocks such as respx miss it):
  - Candidate A (preferred, no new dependency, no patching): a record transport and a replay
    transport passed to the SDK through its documented `http_client=DefaultAsyncHttpxClient(transport=...)`
    hook; JSON cassettes; match on method, path and the canonical JSON body (sorted keys).
  - Candidate B: `vcrpy` ≥ 9.4.2 + `pytest-recording` ≥ 0.15 with `match_on` including `body`.
  - Candidate C (rejected unless A and B both fail): respx with `httpx2.alias_httpx()`.
  The probe proves, against the installed SDK, that the candidate replays a non-streamed response,
  a tool-use response, an error status, **and a streamed (SSE) response through the SDK's
  `messages.stream` helper**, and that a missing recording fails without touching the network. The
  port itself has no streaming method (Open question 1); the streamed case is a test-only probe so
  that T105/T107 can add streaming without changing the replay tool.
  - Cassette rules: UTF-8, Hebrew stored literally (`ensure_ascii=False`), NFC; **no request
    headers stored at all**; response headers limited to an allowlist (content type, request id);
    a "recording missing" error names the cassette and a short hash of the key, never the body.
  - Recording is opt-in by an environment variable (for example `LLM_RECORD=1`) read by the test
    helper; it uses `LLMSettings` for the key and a `Budget` of `LLM_RUN_BUDGET_USD`. No new
    Makefile target for recording.

### In scope

**Stage 1**
- `modules/llm`: request/response/record models, `LLMPort` protocol, typed errors, `Budget` and
  the price table, `CallSink` + `LogCallSink`, `LLMSettings`, the scripted fake, the Claude adapter,
  the record and replay transports (or the probe's winner), a factory that builds the real port
  from settings, and the public names in `modules/llm/__init__.py`.
- The `anthropic` dependency in `apps/api/pyproject.toml` / `uv.lock` (pinned like the others,
  for example `>=2.14,<3`), plus a test dependency only if the probe picks candidate B.
- Unit tests and replay tests under `apps/api/tests/llm/`, with a small set of real cassettes
  (Hebrew plain answer, structured output, tool use, one streamed probe).
- `make verify` stage 9: a `llm-replay` make target that runs the replay tests with
  `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` and the record variable removed from the environment,
  and `scripts/verify.sh` running it instead of the `SKIP` line (sign-off item; the line in
  `verify.sh` says the delivering task replaces it).
- Docs that the change makes stale: `docs/process/testing.md` (stage 9 is real; how to re-record),
  the `make verify ... SKIP ... (LLM replay T104)` sentence in `CLAUDE.md`, `.env.example`
  (`LLM_RUN_BUDGET_USD`), the "Not verified" items the probe settles in
  `docs/references/llm-testing-and-evals.md` and `claude-api.md`.

**Stage 2 (only after the orchestrator gives the migration slot)**
- One migration creating `public.llm_calls` per the `db-migration` skill, the columns matching
  `LLMCallRecord`; a database `CallSink`; its `REGISTRY` entry in `tests/tenant-isolation/conftest.py`;
  its tests.

### Out of scope

- Prompts, prompt files and prompt versioning beyond carrying a `prompt_version` string (T105).
- The conversation core, the tool loop, tool execution and tool-input validation (T105, T106).
- The eval harness, `make eval`, datasets, `EVAL_BUDGET_USD` (T108).
- A streaming method on the port, SSE routes (T105/T107; Open question 1).
- Any wiring into `app.py`, routes or the worker; no caller uses the port yet. No HTTP route, no
  user-facing string, no OpenAPI change.
- Price rows for any model other than `claude-haiku-5-5`; any real call on another model.
- Thinking/effort controls, Batch API, `count_tokens`, prompt-cache tuning (only the breakpoint
  flag is carried).
- Product spend policy (per business, per month, alerts): T104 ships the per-run `Budget`
  primitive only (Open question 2).
- Stage 2: any grant or policy for the job principal (`aibos_job`) on `llm_calls`; a job writing
  `llm_calls` is a follow-up row. Reading `llm_calls` in the API or the web app (AN-2 is M2).

### Acceptance criteria

Stage 1 is criteria 1–18. Stage 2 is S1–S6 and can be cut into a follow-up row unchanged.

**Port, fake and adapter**
1. `LLMPort` has one method, `complete`. Building an `LLMRequest` with `temperature`, `top_p`,
   `top_k` or `tool_choice` raises a Pydantic `ValidationError`; so does an empty `messages` list
   or `max_tokens < 1`. *Check:* `uv run pytest apps/api/tests/llm -k request`.
2. The scripted fake returns queued responses and raises queued errors in order, keeps the requests
   it received, raises a clear "script exhausted" error when the queue is empty, and goes through
   the same budget, cost and sink path as the real adapter (same `LLMCallRecord` shape, cost from
   its scripted usage). *Check:* `pytest ... -k fake`.
3. The Claude adapter, against an `httpx2.MockTransport` returning response bodies shaped as the
   docs show, sends: the model, `max_tokens`, system blocks with `cache_control` only on flagged
   blocks, tools with `strict: true`, the structured-output schema (with `additionalProperties:
   false`), and never `temperature`, `top_p`, `top_k`, or a `tool_choice` other than `auto`; it sends
   `x-api-key` with the configured key and to the configured base URL even when
   `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` in the process environment hold other values.
   *Check:* a test inspects the captured request.
4. The adapter maps a text response, a `tool_use` response (one and two parallel calls) and a
   structured-output response to the port's types; thinking blocks are ignored and never surface.
   `parsed` is an instance of the requested model. *Check:* `pytest ... -k adapter`.
5. Unhappy paths, each a typed error **and** exactly one call record with the right outcome code:
   structured output failing validation; `stop_reason` `refusal`; `stop_reason` `max_tokens`; 400;
   401 (the error text and the record contain no part of the key); 429 rate limit; 429
   `enforced_spend_limit_reached`; 529; 500; a connection error; a timeout. With `max_retries=0`
   each makes exactly one HTTP request. *Check:* `pytest ... -k error` (parametrized).
6. Building the real port with no `ANTHROPIC_API_KEY` fails with an error that names the variable
   and holds no value; `LLM_RUN_BUDGET_USD` of `0`, `-1` or `abc` is refused at load; unset means
   `1.00`. *Check:* `pytest ... -k settings`.

**Cost and cap**
7. Cost for `claude-haiku-5-5` is exact for fixed usages: plain input/output; with cache read and
   cache creation; and a prompt above 100K tokens (higher tier). *Check:* `pytest ... -k cost`
   with literal `Decimal` expectations worked out in the test.
8. A request for a model not in the price table (for example `claude-sonnet-5-5`) is refused
   before any HTTP request (the mock transport saw 0 requests), outcome `unknown_model_price`.
9. With a budget of `X`, a call whose reservation would pass `X` is refused before any HTTP request
   (`budget_exceeded`, record written, 0 requests); after successful calls `spent` equals the sum
   of their costs; ten concurrent calls (`asyncio.gather`) never hold more than `X` reserved plus
   spent, and the ones refused sent no request. A failed call (error status) settles to $0.
   *Check:* `pytest ... -k budget`.

**Logging and secrets**
10. Every call — success, each error of AC 5, budget and unknown-model refusals — writes exactly one
    JSON log line `llm call` with: provider, model requested, model reported, prompt version,
    purpose, business id, conversation id, token counts, cost, latency, outcome, stop reason,
    provider request id, and the correlation `request_id` when one is set. *Check:* a test
    captures stdout through `configure_logging` and parses the lines.
11. A test puts distinct sentinels in the system text, a message, a tool description, a tool input,
    the response text, the structured output and the API key, runs success and error calls with
    the log level at `DEBUG`, and none of the sentinels appears in any captured log output (all
    loggers, the SDK's and `httpx2`'s included) or in any call record. If the SDK or `httpx2`
    logs request bodies at `DEBUG`, this test fails: stop and raise it (fixing it means a
    `core/logs.py` change — sign-off item).
12. The sink seam: a port built with a list sink receives the same `LLMCallRecord` the log line
    shows; a sink that raises does not hide the call's own result or error from the caller and is
    logged at `ERROR` with the record's fields (no content).
13. **Cassette secret scan (orchestrator):** a test reads every committed cassette under
    `apps/api/tests/llm/` and fails if any `x-api-key` or `authorization` header (any case) appears
    in it, or any string matching `sk-ant-`. Its mutation case plants each of the three in a
    temporary cassette and shows the scan catches each one. A second test records through the
    record transport (backed by a mock transport) with a sentinel key and shows the written
    cassette holds no request header and no sentinel.
14. A static test fails if any file under `apps/api/src` or `apps/workers/src` other than the
    adapter/transport file(s) in `modules/llm` imports `anthropic` or `httpx2`; its mutation case
    shows a planted import is found.

**Replay and the verify stage**
15. The probe result is in the Build log: which candidate was tried, the commands, and whether it
    replays non-streamed, tool-use, error and **streamed** responses against the installed SDK
    version (named), and why the chosen one won.
16. Replay: each committed cassette replays through the real adapter with `ANTHROPIC_API_KEY`
    unset and outbound sockets blocked (a guard that fails the test on any non-loopback connect);
    a request with no matching recording raises the "recording missing" error naming the cassette;
    the streamed probe cassette replays through the SDK's stream helper to the same final text.
    `make llm-replay` passes; moving one cassette away makes it fail with "recording missing".
    *Check:* run both and paste the output.
17. **Owner gate before any real call.** The builder stops after AC 1–16 and AC 18 pass on replay
    and hand-built cassettes, and reports. Once the orchestrator confirms the key is in this
    worktree's `.env`: one recording session (`LLM_RECORD=1`, `claude-haiku-5-5`, budget $1)
    records the cassettes; the evidence shows one `llm call` log line per real call with tokens,
    cost and a provider request id, the call count, and a total cost under $0.10; then AC 13 and
    AC 16 pass on the recorded cassettes with the key removed from the environment.
18. `make verify` passes with `== llm-replay ==` running for real and no `SKIP` line for it, and
    makes no real call even when `.env` holds a key (AC 16's socket guard covers the replay stage;
    `make test` never builds the real port from settings).

**Stage 2 — `llm_calls` (only once the orchestrator gives the slot; T047's rules are not readable
until T047 merges, so these are written against them by name)**
- **S1.** One migration made with the Supabase CLI, following the `db-migration` skill: `public.llm_calls`
  with the `LLMCallRecord` columns, `business_id uuid not null` referencing `businesses(id)` with an
  index starting with it, `created_at`; RLS enabled and forced; policies `to authenticated` using
  `(select auth.uid())` and membership; the `id` has a server default (`gen_random_uuid()`) and is
  left out of `authenticated`'s INSERT column grant (T052's pattern, as in
  `supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql` and the
  `audit_events` migration); `authenticated` gets SELECT and that column INSERT only (append-only:
  no UPDATE, DELETE, TRUNCATE); nothing for `anon`; **no grant or policy for `aibos_job`**. Tested
  on a throwaway database; never applied to the shared one by the builder (the orchestrator's window).
- **S2.** `llm_calls` is registered in `REGISTRY` in `tests/tenant-isolation/conftest.py` and
  `make tenant-isolation` passes under the self-check rules as T047 left them (T4/T5/F/Q, widened
  for the `aibos_job` principal): user B cannot select A's rows nor insert one naming A's business
  (refused by policy, 42501), a held `id` cannot be chosen, and the matrix's no-UPDATE/DELETE guard
  holds.
- **S3.** The database sink writes exactly one row per call that has a `business_id`, matching the
  log line's fields; a call with no `business_id` writes no row and its log line says so
  (`persisted: false` or similar). *Check:* a new integration test against the local Postgres
  through the API's own engine and a user session.
- **S4.** A database failure in the sink follows the answer to Open question 3 (proposed: the
  call's result still reaches the caller, an `ERROR` line carries the record's fields, test shows it).
- **S5.** The sink's write path follows the answer to Open question 3 (proposed: its own short
  transaction, so a rolled-back caller transaction keeps the cost row), with a test.
- **S6.** `make verify` passes on a throwaway/probe stack (or after the orchestrator's window), with
  the window flags at zero skips.

### Files likely touched

Stage 1 (owned):
- `apps/api/src/aibos_api/modules/llm/__init__.py`
- `apps/api/src/aibos_api/modules/llm/port.py` (models, protocol, errors, shared call path)
- `apps/api/src/aibos_api/modules/llm/budget.py` (price table, `Budget`)
- `apps/api/src/aibos_api/modules/llm/calls.py` (`LLMCallRecord`, `CallSink`, `LogCallSink`)
- `apps/api/src/aibos_api/modules/llm/settings.py`
- `apps/api/src/aibos_api/modules/llm/fake.py`
- `apps/api/src/aibos_api/modules/llm/_claude.py` (the only `anthropic` import)
- `apps/api/src/aibos_api/modules/llm/recording.py` (record/replay transports, cassette format)
- `apps/api/tests/llm/**` (new: `test_llm_*.py`, a helper module, `cassettes/*.json`)
- `apps/api/pyproject.toml`, `uv.lock` (flag before commit)

Stage 1 (needs orchestrator sign-off, see below): `Makefile`, `scripts/verify.sh`,
`docs/process/testing.md`, `CLAUDE.md` (one sentence), `.env.example`,
`docs/references/llm-testing-and-evals.md`, `docs/references/claude-api.md`.

Stage 2 (after the slot): `supabase/migrations/<timestamp>_llm_calls.sql`,
`apps/api/src/aibos_api/modules/llm/_db_sink.py`, `tests/tenant-isolation/conftest.py` (REGISTRY
entry only), one new file `tests/integration/test_llm_calls.py` (sign-off: Lane A owns that directory).

### Needs orchestrator sign-off (prefer to avoid; listed so nothing lands silently)

1. `apps/api/pyproject.toml` + `uv.lock`: add `anthropic` (brings `httpx2`); and, only if the probe
   picks candidate B, `vcrpy`/`pytest-recording` in the root `pyproject.toml` dev group.
2. `Makefile` (new `llm-replay` target) and `scripts/verify.sh` (replace `skip_stage "LLM replay"
   T104` with `run_stage llm-replay`). This **is** part of T104's definition: `docs/process/testing.md`
   stage 9 and the `verify.sh` comment assign it to T104.
3. Docs: `docs/process/testing.md`, the one `CLAUDE.md` sentence naming the T104 SKIP,
   `.env.example` (`LLM_RUN_BUDGET_USD`), the two reference files.
4. Only if AC 11 shows the SDK or `httpx2` logs bodies or URLs at `DEBUG`/`INFO`: a `core/logs.py`
   change capping those loggers (like the existing `httpx`/`httpcore` line). Stop and raise; do not
   work around it inside `modules/llm` by changing global logger state.
5. Stage 2: the migration, the `tests/tenant-isolation/conftest.py` REGISTRY entry, the new
   `tests/integration/test_llm_calls.py`.

Not needed, by design: no new import-linter contract (AC 14 is a test), no `core/settings.py`
change (`LLMSettings` lives in the module), no `app.py` change, no route, no OpenAPI change.

### Test plan

- **Unit (scripted fake, mock transport), in `make test`:** AC 1–12, 14. Parametrize the error
  matrix of AC 5. Hand-built response bodies follow the shapes in the docs pages linked from
  `claude-api.md`; mark them as hand-built in the file name so they are never mistaken for
  recordings.
- **Replay (`make llm-replay`, stage 9; also collected by `make test`, which is harmless):** AC 13,
  16 on the committed cassettes; the socket guard; the missing-recording failure; the streamed probe.
- **Real (once, owner-gated, not in CI):** AC 17's recording session on Haiku.
- **Integration and tenant isolation (stage 2 only):** S2, S3, S5.
- **Evals:** none — this task adds no prompt and no behaviour (`eval-engineer` checks that the
  port gives T108 what it needs: per-call cost, model, prompt version, replayable cassettes).
- Hermetic tests: the existing `apps/api/tests/conftest.py` does not clear `ANTHROPIC_*` or `LLM_*`
  variables, so the new tests clear them themselves. **Watch mypy:** `make typecheck` covers
  `apps/api/tests` with `explicit_package_bases`; a second `conftest.py` in `apps/api/tests/llm/`
  may be reported as a duplicate module `conftest`. Use unique module names (`test_llm_*.py`, a
  helper such as `llm_support.py`) and check `make typecheck` early.

### Review panel

- `reviewer` — always: brief met, invariants, simplicity, scope (no prompt or conversation code).
- `eval-engineer` — tagged `ai`: replay fidelity (body matching, staleness), the streamed probe,
  cost and metadata per call that T108 will need, nothing that forces a tool or sends sampling params.
- `qa-reviewer` — tagged `ai` and the task adds a `make verify` stage: every unhappy path in AC 5,
  8, 9, 11, 13, 14 has a test that would fail; the replay stage cannot pass vacuously (zero
  cassettes collected must fail).
- `security-reviewer` — the diff touches a secret (`ANTHROPIC_API_KEY`), logging of model
  traffic, committed cassettes, and in stage 2 a tenant table with RLS and grants.

### Risks and invariants at stake

- **Invariant: every model call goes through `LLMPort` and is logged** (overview §6.12,
  `.claude/rules/ai.md`). Until stage 2, "logged" means a log line, not an `llm_calls` row;
  §6.12's row is only true after stage 2 (or its follow-up row).
- **Invariant: model output never writes data without schema validation** — AC 4, 5.
- **Invariant: tenant table rules** (stage 2) — S1, S2.
- **Secrets:** the key could leak through a log line, an exception message, a cassette or the
  SDK's debug logging — AC 5, 6, 11, 13.
- **Prompt content in logs:** customer messages and business text are personal and tenant data;
  logging them by default would put tenant data in process logs — AC 11.
- **HTTP layer:** the SDK uses `httpx2`; a patch-based mock can silently miss calls and reach the
  network — the probe (AC 15) and the socket guard (AC 16).
- **Stale recordings** give false confidence (ADR-013) — body matching means any request change
  fails replay loudly; re-recording is a deliberate, separate commit.
- **Cost cap overshoot** by the input cost of in-flight calls — stated, bounded by Haiku prices.
- **Size:** stage 1 is likely 500–700 changed lines without cassettes, above the ~400-line guide.
  If it grows past that, the natural cut is (a) port types, fake, budget, sink and logging and
  (b) Claude adapter, record/replay and the verify stage; the builder reports instead of splitting.
- **SDK drift:** the references were verified on 2026-11-27 against SDK 2.14.0; record the
  installed version in the Build log.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §3 (llm imports no other module), §4 (ports), §6.
- `docs/decisions/ADR-007-*.md`, `ADR-008-*.md`, `ADR-013-*.md`; for stage 2 also `ADR-017-*.md`,
  `ADR-019-*.md` and the `db-migration` skill.
- `docs/references/claude-api.md`, `docs/references/llm-testing-and-evals.md`.
- `docs/process/testing.md` ("Testing things that talk to a model", "Which model real API calls use").
- `.claude/rules/ai.md`, `.claude/rules/api.md` (and `.claude/rules/database.md` for stage 2).
- Pattern to follow: `apps/api/src/aibos_api/core/jobs/port.py` and `fake.py` (protocol, typed
  errors, one shared path for fake and adapter); `core/logs.py` (`extra={"fields": ...}`);
  `core/settings.py` (`SecretStr`, `hide_input_in_errors`).
- `docs/plan/mvp_dev_plan.md` Phase 1 and the risks table (T104 rows).

### Open questions

Work on stage 1 can start around all of them; 3 and 4 block stage 2 only.

1. **Streaming on the port (orchestrator).** The plan does not require a streaming method for T104
   (ADR-008 lists structured output, tools and caching hints; T107 wants streaming chat). Proposed:
   no `stream()` on the port now; the replay tool is proven on a streamed response so T105/T107 can
   add it. Confirm.
2. **Product spend cap (owner, later).** "A hard cost cap per run" is met by the per-run `Budget`.
   For the running API, one process is one run, so a long-running server would stop calling the
   model after `LLM_RUN_BUDGET_USD` until restart. Whether the product needs a different cap (per
   business, per day/month) is for T105 or the owner; T104 does not decide it.
3. **Stage 2 persistence (orchestrator/owner).** (a) Which member roles may insert an `llm_calls`
   row (any member, a `viewer` included, as with `audit_events`?); (b) the row is written in its
   own short transaction (proposed, so a failed turn keeps its cost) or in the caller's;
   (c) a sink failure returns the model's result and logs at `ERROR` (proposed) or fails the call;
   (d) calls without a business (recording sessions, future system calls) get no row (proposed).
4. **Stage 2 is a `schema` task (owner).** Adding a tenant table carries the `schema` tag, which
   needs the owner's approval. Does the 2026-12-01 yes cover it, or does the orchestrator ask?
5. **Size (orchestrator).** Stage 1 likely exceeds 400 lines (see Risks). Keep it one session as the
   owner asked, with the stated cut line as the fallback?

---

## Build log — written by `builder`

### What was built

Branch `task/T104-llm-port`. Six commits on top of the brief: the dependency and its knock-on
fixes; slice 1 (port, fake, budget, sink); slice 2 (adapter, record/replay, verify stage);
the annotation-only fix in `tests/integration`; `origin/main` merged (clean, no conflict);
stage 2 (`llm_calls`).

**Stage 1** (`apps/api/src/aibos_api/modules/llm/`):
- `port.py`: `LLMPort` (one method, `complete`, plus a `capabilities` attribute), frozen
  `extra="forbid"` request and response models. No field for `temperature`, `top_p`, `top_k`
  or `tool_choice`; messages carry text, `tool_use` and `tool_result` blocks; tools are always
  sent `strict: true`; `output_model` is a Pydantic class.
- `errors.py`: `LLMError` and one subclass per outcome code (`budget_exceeded`,
  `unknown_model_price`, `refused`, `truncated`, `invalid_output`, `rejected`, `auth_error`,
  `rate_limited`, `spend_limit`, `overloaded`, `unavailable`, `timeout`, `recording_missing`,
  `script_exhausted`, `internal_error`). Messages hold status and request id, never a body.
- `budget.py`: price table (`claude-haiku-5-5` only), exact `Decimal` cost, the 100K-prompt
  tier, `Budget` (reserve, settle, lock) .
- `calls.py`: `LLMCallRecord`, `CallSink`, `LogCallSink` (one JSON line `llm call`).
- `runner.py`: `CallRunner`, the one path every adapter shares (price check, reservation,
  call, cost, stop-reason and schema validation, one record, sink isolation).
- `fake.py`: `ScriptedLLM`. `settings.py`: `LLMSettings`.
- `_claude.py` (the only `anthropic` import), `recording.py` (record and replay transports,
  `httpx2` import), `_db_sink.py` (stage 2).
- `make llm-replay` (stage 9), `scripts/verify.sh` runs it; `.env.example`, `CLAUDE.md`,
  `docs/process/testing.md` (stage-9 text only), `README.md` (one sentence), the two reference
  files.

**Stage 2**: migration `supabase/migrations/20261201165423_llm_calls.sql` (made with the
Supabase CLI), `_db_sink.py` (`DatabaseCallSink`, `persisting_sinks`), the REGISTRY entry
(`absent_on={"real"}` until the window), the `COLUMN_GRANT_TABLES` entry of the schema
self-check and the job matrix's `TABLES` literal, and `tests/integration/test_llm_calls.py`.

Tests: `apps/api/tests/llm/` (89 pass, 1 opt-in recording test skipped), `tests/integration/
test_llm_calls.py` (24, throwaway database only), the tenant-isolation suite with the new
table (222 pass, 12 declared-absent skips on `real`).

### Record/replay probe (AC 15)

Installed: `anthropic` 2.15.0, `httpx2` 2.17.0 (the references said 2.14.0).
- **Candidate A (chosen): transport-level record and replay under the real adapter**, with
  `AsyncAnthropic(http_client=DefaultAsyncHttpxClient(transport=T))`; JSON cassettes, match on
  method + path + canonical JSON body. No dependency, no patching.
  Commands: `uv run pytest apps/api/tests/llm/test_llm_replay.py apps/api/tests/llm/
  test_llm_boundaries.py -rs` (what `make llm-replay` runs). Results: replays a non-streamed
  response, a `tool_use` response, a recorded 429 (typed `RateLimited` on replay) and a
  streamed (SSE) response through `client.messages.stream` (`text_stream` equals the final
  message text); a request with no recording raises `RecordingMissing` naming the cassette and
  an 8-character key hash, before any socket opens (the socket guard fails the test otherwise).
  Moving `tool_use.json` away makes `make llm-replay` fail with `no recording in cassette
  'tool_use.json' for POST /v1/messages (key e6b9792b)`.
- Candidates B (vcrpy + pytest-recording) and C (respx + `alias_httpx`) were not tried: A met
  every requirement with no new dependency, which is why it won.
- The four cassettes were first hand-built stand-ins (`"source": "handbuilt"`, commit a95d323)
  and were replaced by the one recording session (AC 17, below, commit e637d1e).

### Decisions and deviations from the brief

1. **The SDK sends the key as `Authorization: Bearer <key>`, not `x-api-key`** (SDK 2.15). AC 3's
   test asserts the Bearer header; the cassette scan covers `x-api-key`, `authorization`,
   `sk-ant-` and a bare `Bearer ` value, each with a planted case. References corrected.
2. **Adding `anthropic` swaps `httpx` for `httpx2` under starlette's `TestClient`** (it prefers
   `httpx2` when installed). Consequences, all fixed in the first commit with the orchestrator's
   approval: `httpx2` logs `HTTP Request: POST <url>` at INFO and the SDK logger prints whole
   request bodies at DEBUG (AC 11 failed; 8 existing log tests went red), so `core/logs.py`
   caps `httpx`, `httpcore`, `httpx2`, `httpcore2` and `anthropic` at WARNING and both test
   conftests list them for restore; the test client's response type changed, so 8 annotations
   in 5 existing test files say `httpx2.Response` now (annotation only; the two files in
   `tests/integration` in their own commit, with Lane A's yes).
3. **`test_settings.py` guard** (it forbade the word `anthropic` anywhere in `apps/api/src`) now
   exempts exactly three files: `modules/llm/settings.py` (declares the key),
   `modules/llm/_claude.py` (imports the SDK) and `core/logs.py` (names the SDK logger to cap
   it). They stay forbidden from the other words. Accepted by the orchestrator.
4. **The key field is `SecretStr | None` with default `None`** (the brief said "no default"):
   `LLMSettings()` must build in tests and in `make verify` with no key. The adapter refuses to
   be built without it, naming `ANTHROPIC_API_KEY` and no value. A test asserts the field is a
   `SecretStr`, the default is `None`, and the key is in no `repr`, `str`, `model_dump`,
   `model_dump_json` or log line. Accepted by the orchestrator.
5. **Shared path in `runner.py`, errors in `errors.py`** (the brief put both in `port.py`): `budget.py`
   needs `Usage` from `port.py`, so the runner could not live there without a cycle.
6. **Base URL is a constructor argument** of `build_claude_port` (default
   `https://api.anthropic.com`), not an environment variable: the brief names no variable for
   it. The SDK still reads `ANTHROPIC_CUSTOM_HEADERS`; nothing here sets it.
7. **Reservation uses the highest output rate** of the model (Haiku's above-100K tier,
   $2.50/MTok), so the output side can never pass the cap even when the prompt turns out long.
8. A 400 whose message starts "You have reached your specified" (a limit the owner set in the
   Console) maps to `spend_limit`; documented in the pricing page, but the wording can change.
9. `LogCallSink` adds `persisted` (true only when a database sink is wired and the call has a
   business), which is how a call without a business "says so" (stage 2, S3).
10. `DatabaseCallSink` takes a session scope from its caller (the llm module may not import
    identity), so the row is written in its own transaction under whatever RLS session the
    caller binds (`user_session_scope`); a failed write is logged at ERROR by the runner.
11. `llm_calls` has no `actor_user_id` (not in `LLMCallRecord`) and no FK on `conversation_id`
    (no conversations table yet).
12. Tests were written alongside the code, not strictly before it; each guard was proven
    by a mutation (a budget that never reserves, a `temperature` on the wire, a granted
    UPDATE on `llm_calls`, a planted import and planted secrets): the tests fail.
13. Hold items honoured: nothing applied to the shared database (the migration is exercised on
    throwaway databases only), no real call made, `.env` never read except through settings.

### `make verify` output

```
$ make verify    (Node 24; the stack was already up; no `make up`, so nothing was applied)
== doctor ==
== lint ==            All checks passed!
== typecheck ==
== imports ==         Contracts: 17 kept, 0 broken.
== test ==            964 passed, 1 skipped (apps/web 746, packages/ui 107, api-contracts 5)
== secrets-guard ==
== secrets ==
== integration ==     764 passed, 1 skipped, 2 warnings
== tenant-isolation ==  222 passed, 12 skipped (public.llm_calls is not on the real: declared absent)
== contract-check ==
== llm-replay ==      27 passed, 1 skipped (the opt-in recording test)
== build ==
RESULT: pass

`llm-replay` runs for real and there is no `SKIP` stage line. After the run: `public.llm_calls`
is absent from the shared database, `supabase_migrations.schema_migrations` has no
`20261201165423`, and no `t104_*` database is left. No real call was made (the key was never
read by any test; the socket guard covers the replay stage).
```

### AC 17: the one recording session (orchestrator's go, 2026-12-01)

Command: `LLM_RECORD=1 LLM_RUN_BUDGET_USD=1 uv run --locked --all-packages pytest
apps/api/tests/llm/test_llm_replay.py -k test_record_cassettes -s -p no:cacheprovider`.
Model `claude-haiku-5-5`, `max_retries=0`, `max_tokens` 1500 each. Every case check passed on
the first run; no second session. One `llm call` line per port call (the streamed probe goes
through the SDK helper, not the port, so it has no line):

| purpose | input | output | cost USD | stop | provider request id |
|---|---|---|---|---|---|
| replay-plain | 65 | 55 | 0.000034 | end_turn | req_011ChbPnfv59752XSdd2wGBC |
| replay-structured | 349 | 26 | 0.0000479 | end_turn | req_011ChbPnkLECkKregv4uQ8du |
| replay-tool | 481 | 71 | 0.0000836 | tool_use | req_011ChbPns3YnsmeAShCRVzBB |
| stream_probe (SDK stream) | settled by the test | | | | |

`RECORDING SESSION: 4 real calls, total cost $0.0001731` (budget $1, limit in the test $0.10).

After the session:
- (a) `env -u ANTHROPIC_API_KEY make llm-replay` (the target also strips `ANTHROPIC_BASE_URL`
  and `LLM_RECORD`; outside sockets blocked by the autouse guard): `27 passed, 1 skipped` (the
  skip is the opt-in recording test).
- (b) the cassette secret scan passes (inside the 27). Counts per cassette, all four: `x-api-key`
  0, `authorization` 0, `sk-ant-` 0, `Bearer ` 0; `"source": "recorded"` on all four; request
  `headers` entries 0; and the real key (and its last 8 characters), read through
  `load_llm_settings()` and compared without printing, is in 0 of the cassettes.
- (c) `make secrets`: `159 commits scanned ... no leaks found` (also the pre-commit gitleaks).
- (d) 4 real calls, $0.0001731.
- (e) the cassettes are alone in commit e637d1e.

### Not done / open questions

- The `REGISTRY` entry for `llm_calls` carries `absent_on={"real"}`; remove it in the change that
  the migration window applies (the entry says so).
- Follow-up rows proposed (numbered from T080): (a) a job that calls a model needs a grant and a
  policy for `aibos_job` on `llm_calls` (writes need the owner's yes first, ADR-020); (b) wire
  the real port and the database sink in `app.py` and the worker when the first caller exists
  (T105); (c) product spend policy per business (Open question 2); (d) a streaming method on the
  port (T107); (e) `ANTHROPIC_CUSTOM_HEADERS` is read by the SDK from the environment: decide
  whether the adapter should refuse it.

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
