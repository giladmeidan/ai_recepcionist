---
id: T104
title: `LLMPort`: Claude adapter, fake, record and replay, `llm_calls`, cost cap
group: phase-1
track:
tags: ai, owner, schema
depends: T003 (done)
touches:
status: done
lane:
branch: task/T104-llm-port
pr: 73
done: 2026-12-01
waits:
spend:
---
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
- **What the streamed probe does and does not prove (E3):** a recorded SSE body parses through the
  SDK's stream helper and `text_stream` equals the final text. It is the happy path only: no
  mid-stream `error` event, no streamed `tool_use`, no streamed 4xx/5xx, and no timing (the record
  transport buffers the body). It bypasses the port, which has no `stream()`, so cost, budget and
  the record of a streamed call are only exercised by the test's own accounting helper. T107 adds
  `stream()` with its own record path and will hand-build the error-event and tool-stream cassettes.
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

14. **Pricing re-check (E10):** 2026-12-01, https://platform.claude.com/docs/en/about-claude/pricing:
    Haiku 5.5 up to 100,000 prompt tokens $0.10 input / $0.125 5-minute cache write / $0.01 cache
    read / $0.50 output per MTok; over 100,000 prompt tokens (cache reads and writes counted)
    $0.50 / $0.625 / $0.05 / $2.50, the whole request. They match `budget.PRICES` and
    `docs/references/claude-api.md`.
15. **Scope note (R9):** the `llm_calls` entries in `tests/tenant-isolation/test_job_isolation.py`
    (`TABLES`) and `tests/tenant-isolation/test_schema_self_check.py` (`COLUMN_GRANT_TABLES`)
    follow the orchestrator's instruction to follow T047's self-check rules (a new tenant table is
    classified for `authenticated` and for `aibos_job`; the schema self-check's own text says a task
    that adds a column-grant table "edits the literal on purpose").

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

After the fix pass (tip `ab8683b`; Node 24; stack up; no `make up`): 

```
== lint ==            All checks passed!
== test ==            1021 passed, 1 skipped (apps/web 746, packages/ui 107, api-contracts 5)
== integration ==     764 passed, 1 skipped, 2 warnings
== tenant-isolation ==  222 passed, 12 skipped (public.llm_calls is not on the real: declared absent)
== llm-replay ==      34 passed, 1 skipped (the opt-in recording test)
== build ==
RESULT: pass
```

Again `public.llm_calls` is absent from the shared database, `schema_migrations` has no
`20261201165423`, no `t104_*` database is left, and no real call was made.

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

### Fix pass after the review round (orchestrator's list)

Commits: `f1f5e7b` core/logs.py (own commit, approved); `679d87a` module code and its tests
(plus the `Makefile` lines); `8680500` the integration test; `ab8683b` the two invariant
wordings. No recorded request body changed (the four cassettes still replay; the SDK client now
gets `open_telemetry=False`, which adds nothing to the body).

| Finding | Result |
|---|---|
| R1 blocker | fixed in 679d87a. A cancel lands only inside the backend call (nothing awaits before it), so it settles the reservation as spent in full, writes one `cancelled` record (cost = the reserved upper bound, tokens 0) and re-raises, even when a sink is itself cancelled. There is no "before send" case to record. Reviewer's probe as a test: $0.01 budget, 20 `wait_for` cancels, 4 `cancelled` records then 16 `budget_exceeded`, `spent` $0.01, 4 requests sent. `cancelled` needs no migration change: the table's outcome check is a format check. A backend bug (`internal_error`) settles to $0: whether anything was sent is unknown. |
| Q1 | fixed in 679d87a (fake and adapter variants; the mutation that drops `_spent` goes red) |
| E1 | fixed in 679d87a: `ClaudeBackend` forces `max_retries=0` on a replay or record transport; a replayed 429 consumes exactly one entry, a missing recording is one lookup |
| E2 | fixed in 679d87a: `latency_ms` and `prompt_version` on `LLMResponse`; usage and cost on `InvalidOutput`, `ModelRefused`, `OutputTruncated` (and any error after an answer); `CollectingSink` in the module (tests use it). The `purpose="eval:<case id>"` convention is T108's, only documented |
| S1 | fixed in f1f5e7b (handler filter) and 679d87a (`make llm-replay` strips `ANTHROPIC_LOG`; subprocess test with `ANTHROPIC_LOG=debug`, both import orders, stdout and stderr; goes red without the filter in the configure-first order) |
| S2, R6 | fixed in 679d87a: errors raised outside the `except` (`__cause__` and `__context__` both None, asserted for every error of the matrix and for `InvalidOutput`); `build_params` outside the SDK-error try (a bad tool schema is `internal_error`, nothing sent) |
| S3 | fixed in 679d87a: `make test` runs `env -u LLM_RECORD`; recording also needs the test named (`-k test_record_cassettes` or its node id), and the record test skips itself otherwise; pure-function tests of the gate and the Makefile line |
| S4, Q5, R5 | fixed in 679d87a: `max_length` 128 on `model`, `purpose`, `prompt_version`; `LLMCallRecord` bounds equal the table's; provider strings cut to 128/64; a test that every `Outcome` satisfies the table's check (it reads the migration) |
| R2, Q2 | fixed in 679d87a: the guard records each hit, fails the test at teardown, handles `bytes`; tests of the guard, and a subprocess test that a test which swallows a blocked call still fails |
| R3 | fixed in 679d87a: the streamed probe reserves with `reservation_usd` and writes an `llm call` record through `settle_stream_probe` (tested by replaying the stream cassette); the code path of the real recording is the same function |
| R4 | fixed in 679d87a: the conftest keeps `LLM_RUN_BUDGET_USD` (and the key and the switch) while recording |
| R7 | fixed in 679d87a: `open_telemetry=False`. `ANTHROPIC_CUSTOM_HEADERS` is still read by the SDK: unchanged, in the follow-up list |
| R8 | fixed in ab8683b with the orchestrator's wording |
| R9 | recorded above (decision 15) |
| R11 | fixed in 679d87a: `PersistingCallSink` writes the row, then logs `persisted` truthfully; a failed write logs `persisted: false` and the ERROR line |
| R12 | fixed in 679d87a: `Reply.usage` is required; the fake's `scripted_reply` carries the test default |
| Q3 | fixed in 679d87a (spy scope never opened) and 8680500 (no ERROR line for a no-business call) |
| Q4 | fixed in 8680500: renamed, says the property belongs to the caller's scope, with the contrast case that loses the row |
| Q6 | fixed in 679d87a: 403, 502, 503, 504 cases; the real defaults (2 SDK retries sending 3 requests, a 120 s timeout) are pinned |
| Q7 | fixed in 679d87a (cancel and `internal_error`) |
| Q8 | fixed in 679d87a (a failing first sink, the next one still gets the record) |
| Q9 | fixed in 679d87a: the concurrency test waits on an event, no sleep |
| Q10 | fixed in 679d87a: the record test asserts the mock saw the key; the scan reads every non-`.py` file under `tests/llm` (a `.yaml`, `.jsonl` are planted cases); committed cassettes must be `"source": "recorded"` |
| Q11 | fixed in 679d87a: the tautological test is replaced by one that reads the Makefile lines and checks that settings see no key |
| E5 | fixed in 679d87a: `retry-after`, `retry-after-ms`, `x-should-retry` are kept in stored responses from now on (the four committed cassettes are unchanged); a replayed 429 gives `retry_after_seconds == 3.0` |
| E6 | fixed in 679d87a: a miss says "differs from the closest recording in: <field names>", never values |
| E8 | fixed in 679d87a: a warning (`llm usage is not priced`, field names only) for a non-standard `service_tier`, `speed`, `inference_geo` or a 1-hour cache write |
| E9 | fixed in 679d87a: docstring and test (`parsed` is None when the reply calls a tool) |
| E10 | recorded above (decision 14) |
| E3 | deferred, stated in the probe section; with port streaming (T107) |
| E4, R13, E7, E11 | deferred to the "replay tooling v2" row (below) |
| N1, N2, N3, N4, R10 | deferred, below |

### Not done / open questions

- The `REGISTRY` entry for `llm_calls` carries `absent_on={"real"}`; remove it in the change that
  the migration window applies (the entry says so).
- **Proposed follow-up rows, numbered from T080** (for the Outcome draft; the `purpose="eval:<case id>"`
  convention for mapping a record to an eval case is T108's, only documented here):
  - **T080 per-business spend policy** (Open question 2) **and N1: one customer of one business can
    exhaust the per-process `$1` budget and stop every tenant's receptionist until restart. Needed
    before any public chat** (T105 must not wire the public channel without a per-business limit).
  - **T081 job principal on `llm_calls`**: a job that calls a model needs a grant and a policy for
    `aibos_job` (writes need the owner's yes first, ADR-020).
  - **T082 wire the real port and the database sink** in `app.py` and the worker with the first caller
    (T105). **N2:** the sink needs a member's `user_session_scope`; a public customer chat has no
    member user, so T105 needs a principal for it (like ADR-020's) and must not use the service role or
    a superuser session to persist cost rows. **N4:** a non-`LLMError` from a backend is re-raised raw
    (`internal_error` record); T105 decides whether to wrap it so its text cannot reach a caller.
  - **T083 port streaming** (T107): a `stream()` method with its own record path, and the streamed
    coverage E3 lists (mid-stream error event, streamed `tool_use`, streamed 4xx/5xx).
  - **T084 replay tooling v2**: store responses verbatim and normalise NFC only on the match key (E4,
    R13; needs a re-record); record one cassette at a time with a name filter (E7); Hebrew test data in
    the salon domain and one register (E11; or T108).
  - **T085 `ANTHROPIC_CUSTOM_HEADERS`**: the SDK reads it from the environment; decide whether the
    adapter refuses it.
  - **N3:** when the conversations table lands, add a composite FK `(business_id, conversation_id)` on
    `llm_calls`, and treat `llm_calls` as member-writable in any spend report.
  - **R10:** until the migration window removes `absent_on={"real"}`, CI (whose `make up` applies every
    migration) fails `test_the_schema_self_check_finds_nothing`; the window commit must remove it.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

**Fix-pass status (task orchestrator, checked against the fix diff 55826e1..79cad0b):** every
finding below is either fixed or deferred to a named row; none is `not fixed`. The per-finding table
is in the Build log, "Fix pass after the review round".
- Blocker R1: fixed in 679d87a. I read `runner.py`: a cancel during the backend call settles the
  full reservation as spent *before* any await (`_finish` calls `_settle` first, synchronously),
  writes one `cancelled` record, and re-raises; the $0.01 / 20-cancel probe is now a test.
- Majors: Q1 fixed in 679d87a (`budget.py:136` checks `_spent + _reserved + amount`; dropping
  `_spent` turns 3 tests red, per the builder's mutation run). E1 and E2 fixed in 679d87a.
- S1: fixed in f1f5e7b (`core/logs.py` handler filter) and 679d87a (test, `ANTHROPIC_LOG` stripped).
- Other minors: S2–S4, R2–R7, R11, R12, Q2–Q11, E5, E6, E8, E9 fixed in 679d87a/8680500; R8 in
  ab8683b; R9 and E10 recorded in the Build log.
- Deferred to proposed rows T080–T085 (Build log "Not done"): E3, E4/R13, E7, E11, N1–N4; R10 is the
  orchestrator's migration window.
- Residual note for T082 (wiring): under an anyio cancel scope, cancellation is re-delivered at
  every await, so the database sink's write in `_finish` may itself be cancelled after a cancel. The
  budget is already settled and the JSON log line is written; only the `llm_calls` row could be
  lost. Check it when the first caller wires the database sink.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | blocker | `modules/llm/runner.py:116-118` | A cancelled call writes **no record** (no `llm call` line, no row) and settles its reservation to **$0**, even when the request already reached the provider. This breaks invariant 12 / AC 10 ("every call writes exactly one line") and the hard cap. Cancellation is the normal path, not a rare one: `user_session_scope` cancels its body at `USER_TRANSACTION_DEADLINE_SECONDS = 4.0` (`identity/service.py:59`, whose docstring says "long work ... is cut at the deadline too"), and a client disconnect also cancels it. A Haiku call that thinks easily takes longer than 4 s. | Scratch probe: a `CallRunner` over a backend that sleeps 1 s, `Budget("0.01")` (room for 4 reservations of $0.0025), 20 × `asyncio.wait_for(port.complete(req), 0.01)` → `sent 20 records 0 spent 0 reserved 0.0000`. Fix: on `CancelledError` after `send` started, settle the reservation as spent (the safe upper bound), write the record with a new outcome such as `cancelled` (at least the log sink, which does not await I/O), then re-raise. Add a test with `wait_for`. | |
| 2 | minor | `apps/api/tests/llm/support.py:50-68`, `conftest.py:21-22` | The socket guard raises `AssertionError` inside `connect`/`getaddrinfo`. The SDK catches it and turns it into `APIConnectionError`, and the adapter turns that into `ProviderUnavailable`. So any test that expects an `LLMError` still passes while the guard fires, which falls short of AC 16's "a guard that fails the test". Nothing tests the guard itself. Separately, `getaddrinfo` receives `bytes` hosts, and `is_loopback` only recognises `str`, so even loopback names given as bytes are blocked. | Probe: `build_claude_port(..., base_url="https://example.invalid")` with no transport, under the guard → raises `ProviderUnavailable`, chain `ProviderUnavailable ← APIConnectionError ← AssertionError("outbound name lookup blocked: b'example.invalid'")`. A test written as `with pytest.raises(LLMError)` would pass. Fix: have the guard record each hit, assert the list is empty at fixture teardown, and add one test showing that a call with no transport trips it. | |
| 3 | minor | `apps/api/tests/llm/test_llm_replay.py:251-267`; Build log AC 17 | The streamed probe goes to the SDK's `messages.stream` directly, so the recording session made 4 real calls but wrote 3 `llm call` lines. AC 17 asks for "one `llm call` log line per real call". **Judgement on the bypass:** acceptable as a test-only proof. The brief and Q1 require the probe to go through the SDK stream helper because the port has no stream method. It lives in `tests/`, AC 14 scans `src`, and no feature code can do the same. The bypass should still be logged. The reservation also uses a literal `Decimal("2.5")` instead of `reservation_usd(MODEL, STREAM_MAX_TOKENS)`, which drifts if the price table changes. | Build log table row "stream_probe … settled by the test" has no line. Fix: after the probe, build an `LLMCallRecord` from `final.usage` and `final._request_id` and pass it to `LogCallSink().record(...)`; use `reservation_usd`. No re-record is needed. | |
| 4 | minor | `apps/api/tests/llm/conftest.py:18-20` | When `LLM_RECORD=1`, the fixture still deletes every `LLM_*` variable except `LLM_RECORD`, `LLM_RUN_BUDGET_USD` included. The budget given on the command line is ignored, and `load_llm_settings()` falls back to the root `.env` value or the $1.00 default. The documented re-record command (`docs/process/testing.md` says "under `LLM_RUN_BUDGET_USD`") and the Build log's command both pass the budget that way. | `LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.05 uv run pytest … -k test_record_cassettes` → `budget.limit == 1.00` (with no value in `.env`), not 0.05. Fix: also keep `LLM_RUN_BUDGET_USD` when recording. | |
| 5 | minor | `modules/llm/port.py:82,88-89` vs `supabase/migrations/20261201165423_llm_calls.sql:55-66` | `LLMRequest.model`, `purpose` and `prompt_version` have no maximum length, while `llm_calls` limits each to 1..128 characters. A request the port accepts produces a row the database refuses (23514). The row is lost and only the sink's ERROR line remains, so the cost is never persisted. | `LLMRequest(..., purpose="p"*500, ...)` is accepted (verified). With the database sink, the insert fails the check and no row is written. Fix: `max_length=128` on those fields (and on `model`), so the port refuses the request when it is built. | |
| 6 | minor | `modules/llm/_claude.py:94-97` | `build_params(...)` runs inside the `try` that translates SDK errors. A local bug, such as `transform_schema` raising on an unsupported schema or a `TypeError` in translation, is reported as `ProviderUnavailable` with outcome `unavailable`. That looks like a provider outage and invites a retry. | A tool whose `input_schema` makes `transform_schema` raise → outcome `unavailable`, but no request was sent. Fix: build the params before the `try`; the runner then records the failure as `internal_error`. | |
| 7 | minor | `modules/llm/_claude.py:82-88` | The adapter pins the key and base URL so the environment cannot change them, but leaves `open_telemetry` at `None`. In SDK 2.15, `ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE=content` then adds request and response content to spans (`anthropic/_tracing.py:203-206`), and `opentelemetry-api` is installed. That is an environment switch for content capture, which the brief rules out ("no switch to turn content logging on"). It only takes effect once a tracer provider is configured, and none is today. | Set that variable and configure a tracer provider → spans carry prompts. Fix: pass `open_telemetry=False` (or metadata-only) explicitly. Decide `ANTHROPIC_CUSTOM_HEADERS` (follow-up (e)) in the same place. | |
| 8 | minor | `docs/architecture/overview.md` §6.12, `.claude/rules/ai.md` | Invariant 12 ("Every LLM call has an `llm_calls` row") and the AI rule ("logged to `llm_calls`") no longer match the accepted design. Under Q3d, a call with no business gets a log line and no row, and no caller wires `DatabaseCallSink` until T105. CLAUDE.md says the task fixes a doc that disagrees with the code. | Read §6.12 against `_db_sink.py:49-50`. Fix: reword, for example "every model call has a log line; every call a business caused has an `llm_calls` row", with the orchestrator's ok, since this is an invariant. | |
| 9 | minor | `tests/tenant-isolation/test_job_isolation.py:46-51`, `tests/tenant-isolation/test_schema_self_check.py:113-131,150` | Scope: the brief allows "`tests/tenant-isolation/conftest.py` (REGISTRY entry only)" in stage 2. These two files are outside it, and the Build log records no sign-off for them. The edits are the ones the harness requires (`docs/process/testing.md`: "edits the literal on purpose"), so they look right. They need the orchestrator's acknowledgement on record. | n/a. Record the sign-off in the Build log. | |
| 10 | note | `tests/tenant-isolation/conftest.py:297-306` | `absent_on={"real"}` means the table must be absent there. CI's `make up` applies every migration, so on CI the `real` target has `llm_calls`, and `test_the_schema_self_check_finds_nothing` fails (the registered set leaves it out). The PR's CI will be red until the window commit removes the tolerance. S6 (zero skips) is not shown yet; the Build log shows 12 declared-absent skips. This follows the documented process; flagged so the window is done before green CI is expected. | CI run on the PR as committed. | |
| 11 | note | `modules/llm/_db_sink.py:57`, `calls.py:61-71` | `persisting_sinks` writes the log line, with `persisted: true`, before the database write. A failed write leaves a line that says `persisted: true` plus a separate ERROR line, so reconciliation has to join the two. Consider writing to the database first and logging the actual result. | Test #3 of `test_llm_calls.py` (B's scope) → `llm call` line with `persisted: true`, no row. | |
| 12 | note | `modules/llm/runner.py:62-64` | `Reply.usage` defaults to `Usage(10, 5)`, a convenience for the fake placed in the shared runtime type. A future backend that forgets to set usage would report a made-up cost instead of failing. | n/a. Consider no default, with the fake's tests passing usage, or a default only in `fake.py`. | |
| 13 | note | `modules/llm/recording.py:83,87` | NFC is applied to stored responses, SSE text included, as well as to the match key. Replay can therefore serve text the provider never sent, because NFC reorders Hebrew combining points. The brief asks for NFC cassettes, so this is not a defect against the brief. Consider normalising only the match key. | n/a | |

**What I checked, beyond the table.** Every AC against the code and tests. Ran: `pytest apps/api/tests/llm` (89 passed, 1 skipped), `make llm-replay` (27 passed, 1 skipped), `make imports` (17 kept), `ruff check`/`format --check`, and `mypy` on the Python trees (clean). Not run: integration and tenant-isolation suites (shared-DB hold). For stage 2 I read the migration and the tests.

The specific points asked about:
- **Budget under concurrency:** correct for in-process interleaving. `reserve` is a synchronous check-and-add with no `await` inside, and it holds a lock. The 10-call `gather` test uses a backend that sleeps, so the calls really overlap. It checks the high-water mark, the refused calls sending nothing, `reserved == 0` afterwards, and spent equal to the sum of costs. The only hole is cancellation (#1).
- **Module boundary:** holds. In `src`, only `_claude.py` and `recording.py` import `anthropic`/`httpx2`. AC 14's test passes, and its planted-import cases fail as they should.
- **Stage 2 sink:** it writes in its own transaction through a scope the caller supplies. It cannot name the service role, and the tests bind `user_session_scope`. A sink failure still returns the result (or the call's own error) and adds an ERROR line with the record fields and no content; this is tested. The migration grants only SELECT and a column INSERT, with no `aibos_job` grant, and PostgREST is off (`supabase/config.jsonc`).
- **No sampling params or forced tool choice:** confirmed.

Verdict: **changes needed** (blocker #1).

### Evals — `eval-engineer`

Static review plus `make llm-replay` (27 passed, 1 skipped, the opt-in recording test). No real
call, no eval run, no prompts or eval cases in scope (T108 owns them). Two throwaway probes
against the committed code (scratchpad, not committed) back findings E1 and E5-E7.

Checked and fine: cost arithmetic against `docs/references/claude-api.md` (Haiku 5.5 $0.10 /
$0.125 / $0.01 / $0.50, above 100K prompt tokens, cache reads included, $0.50 / $0.625 / $0.05 /
$2.50, whole request, `Decimal`, exactly 100K stays standard, each pinned by a test); the four
recorded costs recompute by hand (34.0, 47.9, 83.6, 7.6 micro-dollars, sum $0.0001731);
structured output is `output_config.format` json_schema through `transform_schema`, tools are
`strict: true`, and the committed request bodies hold no `temperature`, `top_p`, `top_k` or
`tool_choice`; the replay match is host-independent (path only), so base URL differences do not
matter; a changed prompt fails loudly as `recording_missing`, never a stale answer; the replay
stage cannot pass vacuously (a cassette with no entries, an unreplayed extra cassette and a
moved file all fail). No blockers.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | major | `_claude.py` `build_claude_port` default `max_retries=2`; `recording.py` `ReplayTransport`; the replay helper `claude_port` lives only in `apps/api/tests/llm/wire.py` | Replay is only safe with `max_retries=0` (the brief says so), but nothing enforces it and the helper that sets it is private to `tests/llm`. A port built with the default retries over a `ReplayTransport` retries `RecordingMissing` (an `APIConnectionError` to the SDK): one missing request counts 3 hits. Worse, a recorded 429 or 5xx entry is retried by the SDK and consumes the next entries, so T105/T107 tests that replay an error path get wrong answers. The SDK also honours `x-should-retry`, which the cassette drops (see E5). | Probe: `claude_port(ReplayTransport(plain_hebrew.json), max_retries=2)`, one unrecorded request: `RecordingMissing`, `requests_seen == 3`. | open |
| E2 | major | `runner.py` `LLMResponse`/`LLMCallRecord`; no collecting sink in `src` | What T108 needs per case is on the call record (latency_ms, cost, tokens, model reported, prompt_version, stop reason, outcome, request id), but the caller of `complete()` cannot get it: `LLMResponse` has `usage`, `cost_usd`, `model`, `stop_reason`, `request_id` but no `latency_ms` and no `prompt_version`; the typed errors carry no usage or cost (`InvalidOutput`, `ModelRefused`, `OutputTruncated` consumed tokens and money); the only way to see them is a `CallSink`, and the only collecting sink (`ListSink`) is in `tests/llm/support.py`. T108 will reinvent one and decide ad hoc how a record maps to a case id (only `purpose` and `conversation_id` exist). Cheapest fix: ship a small `CollectingSink` in the module and say in the docstring that the eval harness sets `purpose="eval:<case id>"` (or add `latency_ms` to `LLMResponse`). | Read `LLMResponse` and `errors.py`: no latency, no cost on an `InvalidOutput`. | open |
| E3 | minor | `test_llm_replay.py` `stream_probe`, `cassettes/stream_probe.json` | The streamed probe proves the happy path only: the SDK's `messages.stream` parses a recorded SSE body through `ReplayTransport` and `text_stream` equals the final message text (I confirmed it arrives as 2 chunks, but no test asserts more than one chunk, so "incremental" is not pinned). It does not prove: a mid-stream `error` event under HTTP 200 (`claude-api.md` Gotchas says the SDK does not retry it), a streamed `tool_use` (`input_json_delta`), a streamed 4xx/5xx, or timing (`RecordTransport` buffers the body with `aread()`, replay returns it in one read, so TTFT and chunk pacing cannot be replayed or recorded). The streamed call also bypasses the port, so cost, budget and the call record of a streamed call are untested; the test settles the budget by hand. T105/T107 can reuse the replay tool for SSE text, but should expect to hand-build the error-event and tool-stream cassettes and to add `stream()` to the port with its own record path. Say this in the Build log instead of "proven for T105/T107". | n/a (coverage gap) | open |
| E4 | minor | `recording.py` `_nfc` applied to stored responses (`_entry_response`) | Responses are NFC-normalised before being written, so a cassette is not what the model returned for Hebrew with niqqud or cantillation. The recorded stream already holds niqqud (`שָׁלוֹם`, split across two deltas). NFC reorders combining marks, so a cassette can differ from the wire. Normalise only the match key (request side), and store responses verbatim. Low risk today (only the probe has niqqud), but replayed text is what T108 will assert on. | `unicodedata.normalize("NFC", "שָׁ") != "שָׁ"` (shin dot and qamats swap). | open |
| E5 | minor | `recording.py` `ALLOWED_RESPONSE_HEADERS = ("content-type", "request-id")` | A recorded error replays with different behaviour: `retry-after` and `x-should-retry` are dropped, so a recorded 429 gives `RateLimited.retry_after_seconds` of `None` on replay and `3.0` live. The test `test_an_error_status_is_recorded...` records `retry-after: 3` and asserts only the status, so it does not see this. Add `retry-after` and `x-should-retry` to the allowlist (neither is a secret; `anthropic-ratelimit-*` are also safe and useful for T105 back-off tests). | Probe: record a 429 with `retry-after: 3` through `RecordTransport`, replay it: `retry_after_seconds` is `None`. | open |
| E6 | minor | `recording.py` `request_key`, `test_llm_replay.py` | The miss message gives the cassette name and a key hash only, which is right for secrecy but gives the developer no way to tell why a request changed (system text, messages, tool schema, `max_tokens`, or an SDK upgrade changing `transform_schema` output). When T105 bumps a prompt version every receptionist cassette goes stale at once. Add to the error the top-level body field names that differ from the closest entry (names only, never values). The key also ignores request headers, so a later `anthropic-version` or `anthropic-beta` change would go unnoticed; consider including those two in the key (they are not secrets). | Probe: change the system text; the message holds `key 88b06a86` only. | open |
| E7 | minor | `test_llm_replay.py` `test_record_cassettes`, `cases.py` | The re-record path is all-or-nothing: it rewrites all four cassettes from an empty file and asserts `calls == len(CASSETTE_NAMES)`, with a fixed `REQUESTS` dict. T105 and T108 need to add and refresh cassettes one at a time (a prompt bump, a new multi-turn case), at their own cost. Before they do, make the recorder take a cassette name filter (`-k` on a parametrised record test would do) and a per-cassette budget line. Not needed to ship T104. | n/a | open |
| E8 | minor | `port.py` `Usage`, `calls.py` `LLMCallRecord` | Cost is exact for what the adapter requests, but the port cannot notice when it stops being exact. `Usage` drops `output_tokens_details.thinking_tokens`, `cache_creation.ephemeral_1h_input_tokens`, `service_tier`, `speed` and `inference_geo`, all present in the recorded responses (`standard`, `global`). A 1-hour cache write ($0.20 vs $0.125 per MTok on Haiku), `inference_geo: "us"` (1.1x), fast mode or a non-standard tier would be under-charged silently. `Usage.input_tokens` is also described as the "uncached" input, which is correct for the SDK but worth one test with a cached request. Cheapest: have `_to_reply` raise or log a warning when `service_tier != standard`, `speed != standard`, or `ephemeral_1h_input_tokens > 0`. For eval reports, `thinking_tokens` is worth recording (Haiku 5.5 thinks by default; the four recordings show 0, so this is untested). | n/a | open |
| E9 | minor | `runner.py` `_interpret`, `port.py` `LLMResponse` docstring | `parsed` is "set exactly when `output_model` was requested", but the runner leaves it `None` when the reply holds a `tool_use` (no validation). That is a reasonable choice, but the docstring and the rule disagree; T105 will hit it when one request carries both. State it in the docstring and cover it with a test. | Read `_interpret`: `if request.output_model is not None and not reply.tool_calls`. | open |
| E10 | minor | `tasks/T104-llm-port.md` Build log | The brief asks the builder to re-open the pricing page and record the check in the Build log. The source comment in `budget.py` says 2026-12-01 and `claude-api.md` says "Last verified 2026-12-01", but the Build log has no line on it, and `claude-api.md` Cost section still shows its 2026-11-27 prices (they match). Add one line with the date and the three price rows checked. | grep "pricing" in the Build log: only the spend-limit note. | open |
| E11 | minor (test data) | `apps/api/tests/llm/cases.py` | Hebrew wording, for the owner: (a) the plain request's system text mixes a feminine singular and a plural imperative, "את עוזרת וירטואלית של סלון יופי. ענו בעברית" (should be "ענִי" or "את עוזרת ... תעני"); the stream prompt "אמור שלום" is masculine singular, a third register; (b) the structured case is a restaurant table, not a salon: `TableRequest`, `party_size`, "אנחנו 4 אנשים ונרצה להגיע בשעה 18:30", "חלצו את פרטי ההזמנה"; a salon version would be a service plus a time ("תור לגוניות ל-3 אנשים"); (c) the tool case says "תור לשלושה אנשים" with an English tool description, odd for a salon (people per appointment) but harmless; (d) none of the customer lines has a typo, an English service name or a mixed register, which is fine for adapter tests and is a reminder that T108's cases, not these, are the Hebrew-realism check. The cassettes keep whatever the model wrote, so the owner would have to approve a re-record to change them; I would not re-record for this. | n/a | open |

What T108's harness can already count on: per-call cost, usage (input, output, cache read, cache
creation), the model the provider reported, the stop reason, the provider request id, `prompt_version`
and `purpose` on the record, an injectable `Budget` (`build_claude_port(budget=Budget(EVAL_BUDGET_USD))`),
an `UnknownModelPrice` refusal that is also the guard for CLAUDE.md rule 7 (a larger model has no price
row until the owner says yes), and a scripted fake that shares the runner. What it will have to add or
decide: how a record maps to an eval case (E2), a way to read `EVAL_MODEL` (the module reads only
`LLM_DEFAULT_MODEL`; the request's `model` field overrides it), and repeated trials per case (there is
no `temperature` to lower, so pass rates will move between runs and a single sample per case is a noisy
signal; this is a T108 design point, not a T104 defect). Also note `LLM_RUN_BUDGET_USD` is `$1` per
process while `EVAL_BUDGET_USD` is `$2` in `.env.example`: the harness must pass its own `Budget`.

Transcripts for the owner to read (all from the one recording session, not new calls):
1. `cassettes/plain_hebrew.json`: the model answered a question about opening hours with "אני לא יודעת את שעות הפתיחה המדויקות של הסלון, מומלץ לפנות אליו ישירות כדי לוודא." with no snapshot in the prompt: abstention in a natural register; the owner can judge the Hebrew. The test only checks that Hebrew letters are present, so this is an observation, not a pinned behaviour.
2. `cassettes/stream_probe.json`: the one-word reply came back with niqqud (`שָׁלוֹם`), which the owner may want to know about before a voice or chat channel shows it (E4).
3. `cassettes/structured_output.json`: the model extracted the name and party size correctly from the Hebrew message (`דנה`, 4, `18:30`).

Verdict: no blocker. T104 is sound for its stated job: the port, the cost cap, the structured-output
and tool paths, and the non-streamed replay are real and correct, and the replay fails loudly on any
change. Fix E1 (cheap, and T105 will trip on it) and decide E2 (the T108 contract) in this pull request
or name the row that owns them; E3 to E11 can go to follow-up rows or be fixed along the way. Do not
describe streaming as proven for T105/T107 beyond happy-path SSE text (E3).

### QA — `qa-reviewer`

What I ran: `make llm-replay` (27 passed, 1 skipped = the opt-in recording test) and
`uv run --locked pytest apps/api/tests/llm` (89 passed, 1 skipped). I did not run
`tests/integration/test_llm_calls.py` or `make tenant-isolation` (they build a `t104_*` / `t009_*` database
in the shared cluster; my brief limited me to unit tests and `make llm-replay`); I read them against the
migration and trust the Build log's counts only as far as the review below. Mutations were applied to a
scratch edit of the working tree and reverted with `git checkout` (tree clean afterwards, apart from the
task file other reviewers are writing).

Checked and sound:
- **Stage 9 cannot pass vacuously.** `test_every_replay_case_has_a_cassette_with_entries` reads a
  hard-coded name list, so a missing cassette, an empty `entries`, or an unreplayed extra cassette fails;
  `test_committed_cassettes_hold_no_key_and_no_auth_header` asserts at least one cassette. A request body
  that changed since recording is `RecordingMissing` (match is method, path, canonical body), so a stale
  cassette fails loudly. The only skip is the opt-in recording test, and `verify.sh` runs the stage with no
  `SKIP` line. All four cassettes are `"source": "recorded"` with one entry each.
- **No key, no sockets.** `llm_hermetic` strips `ANTHROPIC_*` / `LLM_*` and installs the guard for every test
  in `apps/api/tests/llm`; I ran the guard in a scratch script against `httpx2.AsyncClient` and
  `socket.create_connection` and it raises `AssertionError` ("outbound name lookup blocked") on both.
  `make llm-replay` also strips the three variables. The replay path cannot reach the network in any case
  (the transport is in-process).
- **AC 5 error matrix** (12 cases, parametrised): each asserts the typed error, exactly one record with the
  outcome, `len(wire.requests) == 1`, `budget.reserved == 0`, `spent == record.cost`, no key text. Mutation
  M3 (adapter ignores `max_retries`, SDK default 2) turns the 429 case red. AC 8 (0 requests), AC 10 (one
  `llm call` line per call, 14 outcomes, correlation id), AC 12, AC 13 (each of the 4 patterns has a planted
  case on which only that pattern fires; the record-transport test), AC 14 (5 planted imports) are real.
- **AC 11.** Mutation M1 (drop `anthropic` from `core/logs._NOISY`) turns
  `test_no_sentinel_reaches_any_log_line_or_call_record_at_debug` red, so the test does see the SDK's DEBUG
  request-body logging.
- **Budget:** mutation B2 (reserve at the standard output rate) turns two tests red; the concurrent test is
  deterministic in outcome (3 pass, 7 refused, 3 requests sent).
- **Stage 2 (read, not run):** shape, forced RLS, policies, index, FK, exact `relacl`, column INSERT set,
  no UPDATE/DELETE/TRUNCATE (4 parametrised cases, rolled back), a held `id` gives the same 42501 as a fresh
  one, `created_at` cannot be backdated, 10 check-constraint cases, viewer inserts, A cannot read or write B,
  sink failure keeps the result and logs ERROR, no content in the row. The `REGISTRY` entry,
  `COLUMN_GRANT_TABLES` and the job matrix `TABLES` entries are present. Isolation is through
  `user_session_scope` (`aibos_api` with a user context), setup through `postgres` by business id.

| # | Severity | Where | What is missing or weak | Input that slips through | Status |
|---|---|---|---|---|---|
| Q1 | major | `apps/api/tests/llm/test_llm_port.py` (budget tests); `budget.py:136` | The hard cap across calls is not tested: no test refuses a call because **spent** (settled cost) plus the new reservation passes the limit. Every refusal test has `spent == 0` (one call, or ten reserved at once before any settles). AC 9 says "spent equals the sum" and "never hold more than X reserved plus spent", but nothing makes the first calls use up the limit and then shows the next one refused with no request. This is the property the cost cap exists for. | Mutation B1: `if self._reserved + amount > self._limit:` (drop `self._spent`). All 89 tests still pass; the cap then only limits concurrency, and a process can spend without bound sequentially. Add: budget of `0.006`, two calls of `max_tokens=1000` whose actual cost is about `0.0001`, then a call reserving `$0.0059` is refused (`spent + reserved + amount > limit` only through `spent`), 0 requests; and a variant through the real adapter on a mock transport. | open |
| Q2 | minor | `apps/api/tests/llm/support.py:50` `block_outbound_sockets` | The guard is claimed by AC 16, docs and `conftest.py`, but no test shows it fires. Mutation M2 (guard body replaced by `pass`) leaves 89 passed. It works today (my scratch script), but a refactor can disarm it silently. | Replace the body with `pass`: green. Add a test in the `llm` directory that calls `socket.create_connection(("192.0.2.1", 80))` and `socket.getaddrinfo("example.com", 80)` and expects the `AssertionError`, plus one that loopback is allowed. | open |
| Q3 | minor | `tests/integration/test_llm_calls.py:477` `test_a_call_without_a_business_writes_no_row...` | The "no business, no row" rule is not pinned: it asserts the log line says `persisted: false` and the table has no row, but not that the sink did not try. Removing `if record.business_id is None: return` in `_db_sink.py` makes the insert fail on `business_id not null`, the runner swallows it as a `llm call sink failed` ERROR line, and the test still passes (by reading; I did not run it). Every no-business call (recording, future system calls) would then log an ERROR. | Delete the `is None` guard: green. Assert that no `llm call sink failed` line is logged, or call `DatabaseCallSink.record` directly with a business-less record and expect no exception and no session opened. | open |
| Q4 | minor | `test_llm_calls.py:524` `test_the_row_survives_a_rolled_back_caller_transaction` (S5) | The test builds `own_scope` itself, a fresh `user_session_scope`, so any sink implementation that runs in the scope it is handed passes. The property "own short transaction" belongs to the caller's scope factory, which does not exist until T105 wires it; nothing in T104 enforces it (a caller that passes `lambda: nested_in_turn_session` loses the row on rollback). Say so in the Build log, and let T105's integration test, which builds the real wiring, repeat this one. | A sink handed the caller's own session context manager: the row rolls back with the turn. | open |
| Q5 | minor | `port.py:88-89`, migration checks, no test | Python and database limits can disagree and nothing checks it. `purpose`, `prompt_version` and the model name have `min_length=1` and no maximum, the table checks `char_length <= 128` (provider 64). A 129-character `purpose` passes `LLMRequest`, the model call is made and paid for, the row insert fails with 23514, the runner logs ERROR and the cost row is lost. Likewise no test that every `Outcome` literal matches `^[a-z][a-z_]*$` (they do today, nothing keeps them so). Add a `max_length` to the request fields (or a test that a long purpose is refused before the call) and a one-line test over `get_args(Outcome)`. | `make_request(purpose="x" * 129)` through `persisting_sinks`: result returned, no row, one ERROR line. | open |
| Q6 | minor | `_claude.py:208,214` status mapping; `test_llm_adapter.py` `ERROR_CASES` | Status codes the brief names or implies but no case covers: 403 (`status in (401, 403)`; mutation A1 to `== 401` stays green), 502/503/504 (`status >= 500`; mutation A2 to `== 500` stays green), 408/409/422 (fall into `RequestRejected`). Also no test pins the real default of two SDK retries (`DEFAULT_MAX_RETRIES`, `build_claude_port` default) or the 120 s timeout, which AC 5 deliberately turns off. | Mutations A1 and A2: 89 passed. Add 403 and 503 to `ERROR_CASES`; one test that `build_claude_port(...)` with no `max_retries` sends 3 requests for a 500 (this also documents E1). | open |
| Q7 | minor | `runner.py:116-121`; no test | Two branches of `complete` have no test: `except asyncio.CancelledError` (settles the reservation, writes no record) and `except Exception` (`internal_error`, a backend bug). Mutation K1 (drop the `_settle` on cancel) and I1 (`internal_error` recorded as `ok`) both leave 89 passed. K1 matters in the server: a client disconnect cancels the request task, and a leaked reservation shrinks the process-wide budget for good. Add: cancel a call parked in `_SlowBackend.send` with `task.cancel()` and assert `budget.reserved == 0`; a backend that raises `RuntimeError` gives an `internal_error` record and reserved 0. | Mutations K1 and I1. | open |
| Q8 | minor | `test_llm_port.py:456` `test_a_failing_sink_hides_neither...` | Only a single failing sink is tested. Mutation S1 (`return` after logging the first sink failure) stays green, so a second sink (the database sink behind a broken log sink, or the reverse order) silently loses the record. Add a `[_BrokenSink(), ListSink()]` case and assert the list sink got the record. | Mutation S1. | open |
| Q9 | minor | `test_llm_port.py:310` `_SlowBackend.send` | `await asyncio.sleep(0.02)` is how the ten calls are made to overlap; on a stalled CI box a task could finish before the next reserves and the count of 3 and 7 would move. Use an `asyncio.Event` the backend waits on, set after all ten tasks have reserved (check `budget.reserved`), so the test is ordering-based, not wall-clock. | Slow runner, 20 ms stall between task starts. | open |
| Q10 | minor | `test_llm_replay.py:172` `test_record_transport_stores_no_request_header_and_no_key`; `test_llm_boundaries.py:104` | (a) The inner mock never asserts it received the sentinel key, so "the cassette holds no key" would also pass if the adapter sent none. (b) `secret_findings` globs `*.json` under `cassettes/` only; the brief says every cassette under `apps/api/tests/llm/`, so a `.yaml`/`.yml`/`.jsonl` cassette or a JSON next to the tests is not scanned. (c) Nothing asserts `source == "recorded"`, so a hand-built stand-in could be committed again unnoticed. | (a) change the helper to send no key: green. (b) put `x-api-key` in `apps/api/tests/llm/cassettes/x.yaml`. (c) change a cassette to `"source": "handbuilt"`. | open |
| Q11 | note | `test_llm_replay.py:120` `test_replay_makes_no_request_without_a_key_in_the_environment` | Tautological: the autouse fixture deletes the variables itself, so the test cannot see whether `make llm-replay` strips them; removing `env -u ...` from the Makefile target stays green (it is redundant defence, not a gap in behaviour). Either drop the test or have it assert on `os.environ` of a subprocess started by the make target. | Remove `env -u` from the Makefile: green. | open |
| Q12 | note | S6 / AC 18 | The `make verify` output in the Build log (27 + 1 skipped, tenant isolation 222 + 12 declared-absent skips) is the builder's own; I did not re-run `make verify`. The 12 `real` skips are `absent_on={"real"}` and become real cases at the window; the window run must then show zero skips and delete the tolerance (the entry says so). | n/a | open |

Not findings, but unhappy paths I looked for and did not find missing: wrong user and wrong business
(sink and RLS, B refused, covered), retry of the same request (second identical request is
`RecordingMissing`; error statuses are one request with `max_retries=0`), a rolled-back caller
transaction (Q4), concurrency (AC 9), provider timeout (case `timeout`), oversize (413 case; the output
side is bounded by the reservation, the input side is not and the docstring says so). Time zones do not
apply to this task (only `created_at` from the server clock, tested as `now()` of the transaction).

Verdict: **changes needed.** One major (Q1, the cumulative cap has no test and a one-token mutation
removes it with everything green). Nine minors and two notes; Q2, Q7 and Q3 are the cheapest to add and the
most likely to matter later (a disarmed guard, a leaked reservation on cancel, a noisy ERROR per
business-less call).

### Security — `security-reviewer`

Static review of `git diff origin/main...HEAD` (T047's own changes ignored), plus these runs. No real
call, `.env` never read except through `load_llm_settings()` (counts only), no migration applied to the
shared database. Scratch probes are under the session scratchpad and are not committed.

Checked and sound:
- **Key handling.** `LLMSettings.anthropic_api_key` is `SecretStr | None`, `hide_input_in_errors=True`;
  blank is no key; the factory's error names the variable only. `AsyncAnthropic` gets `api_key`,
  `base_url`, `max_retries` explicitly; in SDK 2.15.0 an explicit `api_key` stops it reading
  `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, profiles and federation variables (`_client.py`
  `has_explicit_credential`), and the key goes out as `Authorization: Bearer`. The SDK's DEBUG
  "Request options" line holds `headers: {}` (auth headers are added later), so even when content does
  leak (S1) the key does not: 0 key hits in the probe.
- **Committed history.** The real key (and its last 8 characters), loaded via settings and compared by
  count: 0 in `git diff origin/main...HEAD`, 0 in `git log -p origin/main..HEAD`, 0 in all tracked
  files. Every `sk-ant-` string in the branch history is a test sentinel (8 distinct, all named
  `...SENTINEL...`, `...from-file`, `api03-abcdef`, `x`, etc.).
- **Cassettes.** All four: `source: recorded`, request keys exactly `method`/`path`/`body`, response
  headers exactly `content-type` and `request-id`; 0 hits for `x-api-key|authorization|sk-ant-|bearer
  |organization|workspace|cookie|anthropic-`. The scan test covers the four patterns (bare `Bearer `
  included) over every `*.json` under the cassettes directory, each with a planted case, and the
  record-transport test proves a sentinel key is not written.
- **Logging caps.** `core/logs.py` caps `httpx`, `httpcore`, `httpx2`, `httpcore2`, `anthropic` at
  WARNING; every logger the SDK and `httpx2`/`httpcore2` create is a child of those names (grep of
  `getLogger` in the installed packages), and none logs content at WARNING or above. AC 11's test
  passes at root DEBUG. Error messages are fixed text + status + provider request id; `str(error)`
  never holds the body (probe below).
- **`test_settings.py` guard.** Exempts exactly the three files for the word `anthropic` only, and a
  second assertion holds those three to the other forbidden words. No other source file mentions it.
- **Migration `20261201165423_llm_calls.sql`.** `business_id uuid not null` FK to `businesses` with a
  leading index; RLS enabled and forced; two policies `to authenticated` with `(select auth.uid())` and
  the ADR-019 membership subquery; `authenticated`: SELECT + column INSERT excluding `id` and
  `created_at`; no UPDATE/DELETE/TRUNCATE; nothing for `anon`, `aibos_job` or PUBLIC; no content column.
  PostgREST is off (`supabase/config.jsonc`), so no browser path writes it.
- **DB sink.** `DatabaseCallSink` opens nothing itself; every test builds its scope from
  `user_session_scope(sessions, UserContext(...))`; "the sink cannot write for another business" is
  tested (42501 by policy). REGISTRY entry, `COLUMN_GRANT_TABLES` and the job matrix `TABLES` literal
  follow T047's rules; `absent_on={"real"}` is documented for removal with the window.
- Runs: `uv run pytest apps/api/tests/llm apps/api/tests/test_settings.py` → 145 passed, 1 skipped;
  `uv run pytest tests/integration/test_llm_calls.py tests/tenant-isolation -k "llm or self_check or
  job"` → 202 passed, 12 skipped (all 12 are `llm_calls` declared absent on `real`; the throwaway
  target ran the full matrix with the table present).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/core/logs.py:64-65`; SDK `anthropic/_utils/_logs.py` `setup_logging()` | The cap is a logger level set once, but `import anthropic` runs `setup_logging()`, which sets the `anthropic` and `httpx2` loggers to DEBUG when `ANTHROPIC_LOG=debug`. If the llm module is imported after `configure_logging` (a lazy import in a handler, a job, a script), the cap is undone and the SDK's `Request options` line, with the full system prompt, customer messages and tool inputs, goes into the JSON log at any `LOG_LEVEL`. The brief says there is no switch to turn content logging on; this is one. Not attacker-reachable (operator env), but it puts customer PII in process logs. | Probe `probe_anthropic_log.py`: `configure_logging("INFO")`, then import `aibos_api.modules.llm`, `ANTHROPIC_LOG=debug`, one call over a `MockTransport` → 1 JSON line from `anthropic._base_client` holding `PROMPT-SENTINEL-customer-phone-...` (0 lines without the variable, 0 when imported before `configure_logging`). | |
| S1 fix | | | Add a handler-level filter on the `_aibos_json` handler that drops records below WARNING from those five logger trees whatever their level (same place/pattern as `install_library_record_policy`); extend AC 11's test with `ANTHROPIC_LOG=debug` and the import-after-configure order, asserting on stdout and stderr; strip `ANTHROPIC_LOG` in `make llm-replay` too. | | |
| S2 | minor | `apps/api/src/aibos_api/modules/llm/_claude.py:94-97` (`raise translate_error(error) from None`) | `from None` only hides the context from traceback printing; `error.__context__` still references the SDK's `BadRequestError`, whose `str()` holds the raw provider error body and whose `.response.request` holds the `Authorization: Bearer <key>` header. Any error reporter or log policy that walks `__context__` (the worker's own `LibraryRecordPolicy` walks `__cause__`/`__context__` without checking `__suppress_context__`) can reach the body and the key. | Probe `probe_context.py` (400 with `BODY-SENTINEL` in the body): `str(error)` clean, `format_exception` clean, but `"BODY-SENTINEL" in str(error.__context__)` is True and `error.__context__.response.request.headers` has `authorization`. | |
| S2 fix | | | Translate inside the `except`, raise outside it (`translated = translate_error(e)` then `raise translated` after the block), so neither `__cause__` nor `__context__` is set; same for `InvalidOutput` in `runner.py:216-224`. Add a test: every typed error from AC 5's matrix has `__cause__ is None and __context__ is None`. | | |
| S3 | minor | `apps/api/tests/llm/test_llm_replay.py:50,228`; `Makefile` `test` target (`pyproject.toml` `testpaths` includes `apps/api/tests`) | Only `make llm-replay` strips `LLM_RECORD`. With `LLM_RECORD=1` left exported in the shell after a recording session and a key in `.env`, `make test` (and so stage `test` of `make verify`) runs `test_record_cassettes`: real paid calls (bounded by $1) and all four cassettes rewritten from scratch, and the llm conftest also lifts the socket guard for every llm test. AC 18 ("no real call even when `.env` holds a key") holds only if the variable is unset. | Read: `RECORD = os.environ.get("LLM_RECORD") == "1"`; `make test` is `$(UV_RUN) pytest` with no `env -u`. (Not executed: it would spend money.) | |
| S3 fix | | | Strip `LLM_RECORD` in `make test` as in `llm-replay`, or have the record test refuse unless it is the only selected test (e.g. a second variable naming the session, or check `config.args`). | | |
| S4 | minor | `apps/api/src/aibos_api/modules/llm/port.py:88-89`, `calls.py:28-43` vs. the migration's checks | The DB checks cap `purpose`, `prompt_version`, `requested_model`, `reported_model`, `provider_request_id` at 128 and `stop_reason` at 64, but `LLMRequest`/`LLMCallRecord` have no `max_length` and the provider-reported strings are copied unchecked. A longer value makes the insert fail, the runner logs one ERROR and the cost row is silently gone: spend accounting can be dropped by data the provider or a caller controls. | `LLMRequest(purpose="x"*129, ...)` builds; the insert would hit `llm_calls_purpose_check`. | |
| S4 fix | | | Put the same bounds on `LLMRequest.purpose`/`prompt_version` (`max_length=128`) and clip or reject provider strings when building `LLMCallRecord`, with a test that a record always satisfies the table's checks. | | |
| N1 | note | `_claude.py:264-268` (one `Budget` per process) | Once T105 wires the public receptionist, any anonymous customer of any business can exhaust the process's `$1` and stop every tenant's receptionist until restart. Already Open question 2 / follow-up (c); T105 must not wire the public channel without a per-business limit. | n/a until wired | |
| N2 | note | `_db_sink.py` docstring, follow-up (b) | The sink needs a member's `user_session_scope`; a public customer chat has no member user. T105 will need a principal for it (like ADR-020's job principal), and must not reach for the service role or a superuser session to persist cost rows. Worth writing into follow-up (b). | n/a | |
| N3 | note | migration `conversation_id uuid` (no FK); insert policy | Any member, a viewer included, can insert cost rows with any `conversation_id` and any cost for their own business (accepted by Q3a; only API code can reach it since PostgREST is off). When `conversations` lands, add a composite FK `(business_id, conversation_id)` so a row cannot point at another business's conversation, and treat `llm_calls` as member-writable in any future spend report. | n/a | |
| N4 | note | `runner.py:119-121` | A non-`LLMError` from a backend (for example a Pydantic `ValidationError` in `_to_reply` if the SDK hands back a non-dict tool input) is re-raised raw; its `str()` would hold the model's output. Low likelihood with `strict` tools; consider wrapping it as `internal_error` with the type name only. | n/a | |

Verdict: **ready** from security: no blocker, no major. S1 and S2 are cheap and worth taking in
this fix pass (both are about content or the key reaching logs through a path the AC 11 test does
not cover); S3 and S4 may go to a follow-up row if the orchestrator prefers.

---

## Verification — written by `verifier`

Verified on merged head `56c53fc` (origin/main `8ad9166`, T070, merged cleanly), Node 24.22.3, local stack
already up, no `make up`/`down`, no real call, `LLM_RECORD` never set, no `.env` read. An earlier full run on
`97d2b1c` also passed; it was superseded by the T070 merge and re-run from the start.

```
$ make verify
doctor ok | lint ok | typecheck ok | imports ok (llm imports no other module: KEPT)
test            1034 passed, 1 skipped (api); api-contracts 5, ui 110, web 988 passed
secrets-guard   pass; secrets: 157 commits scanned, no leaks found
integration     769 passed, 1 skipped (includes tests/integration/test_llm_calls.py: 24 passed)
tenant-isolation 222 passed, 12 skipped (all 12: "public.llm_calls is not on the real (declared absent in the registry)")
contract-check  in sync
llm-replay      34 passed, 1 skipped (the opt-in recording test), no SKIP line for the stage
build           ok
RESULT: pass
```

No failure in `t047j_*`, `t047l_*`, `t019l_*` or the queue-clock job; no re-run needed. Nothing of T104's runs near
T068's 3 s statement / 5 s idle-in-transaction limits: the 24 `test_llm_calls.py` tests (own short transaction per
sink write) finish in 10.5 s in total, and passed under those limits in the full run.

After the run: `to_regclass('public.llm_calls') is null` on the shared DB = `t` (absent, as required); databases
named `t104*`: 0. The shared DB's last migration is `20261201144443`; the T104 migration was not applied.

| AC | Evidence | Result |
|---|---|---|
| 1 | `pytest apps/api/tests/llm -k request`: 17 passed (ValidationError on temperature/top_p/top_k/tool_choice, empty messages, max_tokens < 1) | pass |
| 2 | `-k fake`: 4 passed (e.g. `test_fake_raises_queued_errors_in_order_then_exhausts`) | pass |
| 3, 4 | `-k adapter`: 47 passed (request inspected on `httpx2.MockTransport`; key and base URL come from settings, not the environment) | pass |
| 5 | `-k error`: 30 passed (parametrized outcomes, one record each, one HTTP request at `max_retries=0`) | pass |
| 6 | `-k settings`: 11 passed | pass |
| 7 | `-k cost`: 9 passed (literal `Decimal` expectations, the 100K tier) | pass |
| 8 | `test_unknown_model_price_is_refused_before_anything_is_sent`, `test_error_unknown_model_sends_nothing` | pass |
| 9 | `-k budget`: 16 passed incl. `test_budget_ten_concurrent_calls_never_hold_more_than_the_limit` | pass |
| 10 | log-line field test in `apps/api/tests/llm` (inside the 146 passed of `pytest apps/api/tests/llm`: 146 passed, 1 skipped) | pass |
| 11 | `test_no_sentinel_reaches_any_log_line_or_call_record_at_debug` passes: no sentinel in any captured log output or record at DEBUG | pass |
| 12 | `test_sink_gets_the_record_the_log_line_shows`, `test_a_failing_sink_hides_neither_the_result_nor_the_error`, `test_a_failing_first_sink_still_lets_the_later_sinks_see_the_record` | pass |
| 13 | `test_committed_cassettes_hold_no_key_and_no_auth_header`, `test_the_secret_scan_catches_each_planted_secret`, `test_the_secret_scan_reads_every_data_file_not_only_json`, record-transport test. By hand, counts per cassette (all 4): `x-api-key` 0, `authorization` 0, `sk-ant-` 0, `Bearer ` 0, `"source": "recorded"` 1 | pass |
| 14 | `test_only_the_adapter_files_import_the_provider_sdk_or_httpx2` and `test_the_import_scan_finds_a_planted_import` pass. By hand: `grep -rnE '^\s*(import\|from)\s+(anthropic\|httpx2)' apps/api/src apps/workers/src` finds only `modules/llm/_claude.py` (anthropic, httpx2) and `modules/llm/recording.py` (httpx2) | pass |
| 15 | Build log "Record/replay probe (AC 15)" section present (line 526): candidate, commands, SDK version, streamed case, reason. Read for presence, not re-run (no real call) | pass |
| 16 | `env -u ANTHROPIC_API_KEY make llm-replay`: 34 passed, 1 skipped; guard tests (`test_the_guard_blocks_and_records_an_outside_connection`, `..._lets_loopback_through`, `..._fires_even_when_the_sdk_wraps_the_error`). Moved `plain_hebrew.json` away: `make llm-replay` gave `4 failed, 30 passed, 1 skipped` with `RecordingMissing: no recording in cassette 'plain_hebrew.json' for POST /v1/messages (key 87c8ce23)`; moved back, `git status` clean, 34 passed again | pass |
| 17 | Not re-run (no real call, by instruction). Checked against the Build log: the four cassettes are alone in commit `e637d1e` (4 files changed, nothing else); all four `"source": "recorded"`, model `claude-haiku-5-5`; request ids `req_011ChbPnfv59752XSdd2wGBC`, `req_011ChbPnkLECkKregv4uQ8du`, `req_011ChbPns3YnsmeAShCRVzBB` in the cassettes match the log table, plus `req_011ChbPo7u24L6biFpqeV9mm` (the streamed probe); the table's 4 calls total $0.0001731 (< $0.10). Secret counts above are 0; the stage passes with the key removed. The log lines themselves I did not see; I rely on the table | pass (documentary) |
| 18 | `make verify` ran `== llm-replay ==` for real, no SKIP line for it. The target is `env -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL -u ANTHROPIC_LOG -u LLM_RECORD ... pytest` and the autouse socket guard fails any non-loopback connect; the guard tests above prove it fires. Not proven by a call. Whether `.env` held a key I did not look (rule: no `.env` read) | pass |
| S1 | `test_llm_calls_shape_row_security_and_policies`, `..._grants_are_exact_and_the_job_role_holds_nothing`, `..._the_migration_holds_no_content_column`, `..._the_server_makes_id_and_created_at` in `tests/integration/test_llm_calls.py`: 24 passed on a throwaway database; migration `20261201165423_llm_calls.sql` not on the shared DB (confirmed above) | pass |
| S2 | `make tenant-isolation`: 222 passed, 12 skipped, the 12 are the declared `absent_on={"real"}` skips | pass on throwaway; real-DB run pending window |
| S3 | `test_the_sink_writes_one_row_matching_the_log_line`, `test_a_call_without_a_business_writes_no_row_and_the_line_says_so` | pass |
| S4 | `test_a_failing_database_keeps_the_result_and_logs_the_error` | pass |
| S5 | `test_a_row_written_in_its_own_scope_survives_the_callers_rollback`, `test_the_sink_cannot_write_for_another_business` | pass |
| S6 | `make verify` passes with the 12 llm_calls skips (above). The zero-skip run needs the migration applied and `absent_on` removed | pending window |

Beyond the brief: (1) moved a cassette away mid-suite: named `RecordingMissing` failure, restored cleanly (above);
(2) ran the llm suite on its own with the key unset: 146 passed, 1 skipped, and `make llm-replay` standalone: 34
passed, so the stage does not depend on the verify run. Nothing unexpected.

Criteria: 24 checked, 0 failed, 0 unverified. AC 17 is documentary (the real session is not repeatable by design);
S2 and S6 are only fully proven after the window (pending window).

Definition-of-done lines not met: none found for stage 1 and the stage 2 code. Not yet met until the window: the
migration is not on the shared DB, `make tenant-isolation` still skips 12 and `absent_on={"real"}` is still in the
registry (R10 in the Build log: the window commit must remove it, or CI fails
`test_the_schema_self_check_finds_nothing`). Follow-up rows T080 to T085 are proposed in the Build log, not created.

---

## Outcome — written by the orchestrator

*Draft by the T104 task session. The Lane B orchestrator owns the merge, `tasks/BOARD.md` and
`HANDOFF.md`, and fills "Merged as".*

- Merged as: #73 (1203121), squash, 2026-12-01. CI `verify` green on head d3a176f (https://github.com/giladmeidan/ai_recepcionist/actions/runs/46715038976); the orchestrator's own `make verify` on d3a176f: `RESULT: pass`, no SKIP stage (tenant-isolation 234 passed, llm-replay 34 passed + 1 opt-in skip). Window: the Lane B orchestrator applied `20261201165423_llm_calls.sql` with `supabase migration up` (a second run applied nothing), with lane A and T072 held. GitGuardian failed only on the known false positive 41732732 (T047's `test_job_role.py:377`). Rows T080–T085 added to the board.
- Board row: T104 → `done` once merged.
- Follow-up tasks created (proposed rows, numbered from T080 as the orchestrator assigned):

| ID | Task | Tags | Depends on | Status |
|---|---|---|---|---|
| T080 | Per-business model spend policy (T104 Q2): a limit per business and period on top of the per-process `LLM_RUN_BUDGET_USD`. **Needed before any public chat (T104 N1):** today one customer of one business can exhaust the process's $1 budget and stop every tenant's receptionist until restart | `ai` `owner` | T104 | todo |
| T081 | Job principal on `llm_calls`: a grant and policy for `aibos_job` so a job that calls a model can persist its cost row (writes need the owner's yes first, ADR-020); register it in the job matrix | `schema` `security` | T104 | todo |
| T082 | Wire the real `LLMPort` and the database sink into `app.py` and the worker with the first caller (T105). N2: a public customer chat has no member session, so the sink needs its own principal there, never the service role. N4: decide whether a non-`LLMError` from a backend is wrapped so its text cannot reach a caller. Check that under an anyio cancel scope the sink's write after a cancel is not itself cancelled (the budget and log line already are safe) | `ai` `security` | T104, T105 | todo |
| T083 | Streaming on the port (with T107): a `stream()` method with its own budget, cost and record path; replay coverage for a mid-stream error event, a streamed `tool_use` and a streamed 4xx/5xx (T104 E3) | `ai` | T104 | todo |
| T084 | Replay tooling v2: store responses verbatim and NFC-normalise only the match key (E4/R13; needs a re-record, owner's go); record one cassette at a time by name (E7); salon-domain Hebrew test data in one register (E11, or fold into T108) | `ai` | T104 | todo |
| T085 | `ANTHROPIC_CUSTOM_HEADERS`: the SDK reads it from the environment; decide whether the adapter refuses or ignores it | `ai` `security` | T104 | todo |

  Not a row: when the conversations table lands, its task adds a composite FK
  `(business_id, conversation_id)` on `llm_calls` (T104 N3). T108 owns the `purpose="eval:<case id>"`
  convention for mapping a call record to an eval case (T104 E2).

- Docs, rules or skills changed because of what we learned:
  - `docs/architecture/overview.md` invariant 12 and `.claude/rules/ai.md`: "every model call goes
    through `LLMPort` and writes one log record; a call made for a business also writes an
    `llm_calls` row" (R8, orchestrator's wording).
  - `docs/references/claude-api.md`, `docs/references/llm-testing-and-evals.md`: SDK 2.15 sends the
    key as `Authorization: Bearer`; the SDK ships on `httpx2`, and Starlette's TestClient follows it.
  - `docs/process/testing.md` stage 9, `CLAUDE.md`, `README.md`: `make llm-replay` is a real stage.

- Proposed `HANDOFF.md` lines:
  - T104 merged: every model call goes through `aibos_api.modules.llm` (`LLMPort`): Claude adapter
    (Haiku 5.5 price table only; any other model is refused before sending), scripted fake,
    record/replay over the SDK's `http_client` (4 cassettes recorded once with `claude-haiku-5-5`,
    $0.0001731), a $1 per-process budget (`LLM_RUN_BUDGET_USD`), one JSON `llm call` log line per
    call with no content, and `public.llm_calls` (member-insertable, RLS) through a database sink.
  - Nothing calls the port yet; T105 is the first caller (T082 wires it). T080 must land before any
    public chat.
  - `make verify` stage 9 (`make llm-replay`) runs for real, needs no key, and blocks sockets.
    Re-recording is `LLM_RECORD=1` plus naming the record test, Haiku only, with the owner's go.
  - The `anthropic` dependency brings `httpx2`: Starlette's TestClient now returns `httpx2.Response`,
    and `core/logs.py` drops SDK and HTTP-client records below WARNING at the handler.
