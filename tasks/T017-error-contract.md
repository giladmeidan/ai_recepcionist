---
id: T017
title: Truthful error contract
group: phase-0
track:
tags:
depends: T012 (merged, pull request #10), T014 (merged, pull request #12)
touches:
status: done
lane:
branch: task/T017-error-contract
pr: 21
done: 2026-11-28
waits:
spend:
---
# T017 — Truthful error contract and readable operation IDs

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — (none; see "Owner approval") |
| Depends on | T012 (merged, pull request #10), T014 (merged, pull request #12) |
| Branch | `task/T017-error-contract` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
The exported OpenAPI spec tells the truth about errors. Every operation declares the one
`ErrorEnvelope` the API actually returns. FastAPI's default `422 HTTPValidationError`, which the
API never returns, can no longer appear in the spec. Operation IDs become readable (the handler
function's name, so `/health` is `health`) and are guaranteed unique. Then `make contracts`
regenerates `packages/api-contracts`.

Why now: T102 and T107 are the first routes with parameters and bodies, and the first consumers
of the generated types. Without this task, the spec those types come from would describe a 422
body that does not exist, would give no type for any other error, and would key `operations` by
names like `health_health_get`. This is T012's Open question 1. It serves the Phase 0 exit
criterion "`make verify` passes": the contract check must check a contract that is true.

Conventions: commands run from the worktree root. `uvr` is short for
`uv run --locked --all-packages`. `make contracts` and the TypeScript commands need Node 24
(`nvm use`).

**What I confirmed in the installed source (FastAPI 0.165.0, `.venv/.../fastapi/`) on
2026-11-28, by reading it and running probes:**
- `openapi/utils.py` (about line 509) adds the default `"422": HTTPValidationError` response, and
  the `ValidationError` and `HTTPValidationError` component schemas, only when the route has
  parameters or a body **and** none of `"422"`, `"4XX"` or `"default"` is already in the
  operation's responses.
- `FastAPI(responses=...)` reaches every route. Routes declared straight on the app get it through
  `APIRouter.add_api_route` (`{**self.responses, **responses}`, about line 3173). Routes in an
  included router get it through `_RouterIncludeContext` / `_EffectiveRouteContext`
  (`{**include_context.responses, **route.responses}`, about lines 1435 and 1560). The merge is
  **per status key and shallow**: a route that declares its own `"default"` replaces the app's
  `default` entirely. That is why AC 3 checks every operation of the real app.
- `FastAPI(generate_unique_id_function=f)` reaches included routers the same way: the route's
  own value, then the included router's, then the include context's (the app's), about line 1581.
- A duplicate operation ID only produces `warnings.warn("Duplicate Operation ID ...")` (about
  line 291). The spec is still built, with two operations sharing one ID. A route with two
  methods (`api_route(methods=["GET", "POST"])`) under a name-based scheme gives the same ID twice.
- Probe result: with `responses={"default": {"model": ErrorEnvelope, ...}}` on the app and
  `generate_unique_id_function=lambda r: r.name`, a query route, a path route, a body route in an
  included router, and a route on a prefixed router all got `default` → `ErrorEnvelope`. None had
  a `422` key, components had no `ValidationError` or `HTTPValidationError`, and the IDs were the
  function names. A runtime 422 from the query route had the envelope body. `openapi-typescript`
  7.13.0 renders `default` as
  `default: { content: { "application/json": components["schemas"]["ErrorEnvelope"] } }`
  and keys `operations` by the new ID (`operations["health"]`).

**Design decisions (settled here):**

1. **Mechanism: an app-level `responses` default plus `generate_unique_id_function`, both passed
   to `FastAPI(...)` in `create_app`.** Both values live in a new `aibos_api/core/openapi.py`.
   This is the simplest option FastAPI supports, and it reaches every route, direct or included.
   - Rejected: an `openapi()` post-processor. It patches the output after FastAPI builds it, so
     the spec and the routes' `responses` disagree. It also has to know FastAPI's internal
     component names to delete them.
   - Rejected: a custom `APIRoute` class. In 0.165 the effective route state is rebuilt per
     include context from the original route's `responses`, so mutating them in `__init__` is
     fragile. It is also more code than one keyword argument.
2. **What is truthful: one `default` response, `ErrorEnvelope`, on every operation. Routes keep
   their explicit statuses (`/health` keeps `503`), and an explicit error status must also be
   `ErrorEnvelope`.**
   - `default` is true for every route. Any route can return a 500 `internal_error`, and an
     `AppError` can carry any status. A route with input can also return a 422
     `validation_error`. All of them use the envelope.
   - `default` also stops FastAPI from adding `HTTPValidationError` (it checks for `"default"`).
     So it can never appear while the default is in place.
   - Pinned text: `{"default": {"model": ErrorEnvelope, "description": "Error. The body is the
     error envelope; error.code says which."}}`.
   - Rejected: an explicit `422: ErrorEnvelope` on the routes that take input. Telling those
     routes apart needs option 1's rejected post-processor or route class. `default` already
     describes the 422 body correctly, and `ErrorBody.details` is in the type either way.
   - Rejected: 422 on every route. That would claim a 422 on routes that cannot return one.
   - Module routes may still list a specific status (`404`, `409`, `503`) with
     `{"model": ErrorEnvelope}` to document it. They must never override `default`.
3. **Operation ID: the route's `name` (the handler function's name, snake_case), unique across
   the API, enforced by the contract pipeline.** `/health` becomes `health`, so the TypeScript
   side reads `operations["health"]`, not `operations["health_health_get"]`.
   - The scheme is readable and stable while the function keeps its name. Renaming a handler
     changes the ID, and `make contract-check` shows that as drift.
   - Names like `create_proposal` and `get_brain` are naturally unique, and a collision fails
     loudly (below). It is fixed by renaming or by an explicit `operation_id=`.
   - Rejected: tag-prefixed IDs (`<tag>-<name>`), as in the FastAPI client-generation docs. No
     route has tags today, so `/health` would need one invented, and every ID gets longer
     (`health-health`) to guard against a collision the check already catches.
   - Uniqueness is enforced in `packages/api-contracts/scripts/contracts.py`. After
     `app.openapi()`, it collects every `operationId`. If one repeats, it raises `ContractError`,
     naming the ID and each `METHOD path` that uses it. So `make contracts` fails and leaves the
     files untouched, and `make contract-check` fails with "could not generate" and never prints
     "in sync".
     - This adds nothing to the output and patches nothing; it refuses output that
       `openapi-typescript` cannot key correctly, so it belongs to the pipeline.
     - Rejected: turning FastAPI's warning into an error. That depends on FastAPI's warning text,
       and a filter would also catch unrelated warnings.
4. **No ADR.** The ID scheme and the `default` response are easy to reverse: one argument and
   one regeneration. Nothing consumes `operations` yet.

### In scope
- New `apps/api/src/aibos_api/core/openapi.py`, about 25 lines:
  - `ERROR_RESPONSES`, the `default` entry above, typed `dict[int | str, dict[str, Any]]`.
  - `operation_id(route: APIRoute) -> str`, which returns `route.name`.
  - A docstring that states the two rules for module authors: never override `default`, and an
    explicit error status uses `ErrorEnvelope`.
- `apps/api/src/aibos_api/app.py`: pass `responses=ERROR_RESPONSES` and
  `generate_unique_id_function=operation_id` to `FastAPI(...)`. Correct the stale comment
  ("/health is the only route for now" can stay; the export is T012's and exists).
- `packages/api-contracts/scripts/contracts.py`: the duplicate operation ID check (decision 3),
  in `render_spec` or a helper it calls, so `generate` and `check` both go through it.
- `make contracts`, and commit the regenerated `openapi.json` and `src/schema.ts`. Expected
  diff: `/health` gets `operationId: "health"` and a `default` response; `schema.ts` gets
  `operations["health"]` and its `default`. No other change.
- Tests (Test plan): new `apps/api/tests/test_openapi.py`, plus changes to
  `packages/api-contracts/tests/test_contracts.py` and `packages/api-contracts/src/index.test.ts`.
- Docs this makes untrue (one line or short paragraph each):
  - `packages/api-contracts/README.md`, "What the spec contains today". Rewrite it: every
    operation has a `default` `ErrorEnvelope`, `HTTPValidationError` never appears, IDs are
    handler names and must be unique (a duplicate fails `make contracts`). Update the "Use the
    types" example if it shows an operation.
  - `apps/api/README.md`:
    - Add a short "OpenAPI" note under "Error envelope" with the two author rules from
      `core/openapi.py`, and "operation ID = handler name, unique; one method per route".
    - In "Routes", change "(the schema will be exported offline)" to say it is exported by
      `make contracts` into `packages/api-contracts`.
  - `docs/references/python-api-stack.md`:
    - Line 65 ("Default operationIds are ugly"): say what we did and where.
    - Add one verified fact: the 422 suppression rule (`"422"`, `"4XX"` or `"default"`) and the
      shallow per-key merge, both seen in FastAPI 0.165.0 source.
    - Line 40: mark `generate_unique_id_function` as done.
    - Update "Last verified".
  - `.claude/rules/api.md`, the line "Return the standard error envelope with a stable code".
    Add: "do not override the `default` error response; operation IDs are handler names and
    must be unique".

### Out of scope
- Any change to runtime error behaviour. `core/errors.py` and `core/health.py` stay
  byte-for-byte. The handlers already return the envelope for `AppError`, 404, 405, other
  `HTTPException`, 422 and 500, and `test_errors.py` proves it.
- Serving the spec: `openapi_url`, `docs_url` and `redoc_url` stay `None`.
- Adding tags, summaries or descriptions to routes. Renaming `health()`.
- A typed `ErrorCode` per route (which codes a route can return). That is a later refinement,
  for when modules have their own codes.
- Runtime conformance testing against the spec (Schemathesis or similar), as in T012.
- `apps/web`, an API client, and a dependency on `@aibos/api-contracts`. The first consumer
  (T013, T102 or T107) adds those.
- **Owned by tasks in flight. Do not touch:**
  - `apps/api/src/aibos_api/modules/identity/**` and `apps/api/src/aibos_api/core/db.py` (T006)
  - `apps/api/src/aibos_api/core/jobs/**`
  - `pyproject.toml`, `apps/api/pyproject.toml`, `uv.lock` and `scripts/verify.sh` (T016)
  - `.github/`, `Makefile`
  - `tasks/BOARD.md`, `HANDOFF.md`, and other tasks' files, including T012's Open question 1
    and Outcome (the orchestrator records that this closes it)
- No new dependency, Python or npm. In particular, no `jsonschema`: Pydantic round-trips are
  enough (Test plan).

### Acceptance criteria
Run after `make setup`, with Node 24. Only AC 9 needs the stack (`make up`). Scratch edits
(mutations) are reverted, and each such AC ends with `git status --porcelain` showing only the
branch's intended changes.

1. **The committed spec declares the envelope on `/health` and has readable IDs.**
   ```sh
   uvr python -c 'import json;d=json.load(open("packages/api-contracts/openapi.json"));op=d["paths"]["/health"]["get"];print(op["operationId"]);print(sorted(op["responses"]));print({k:v["content"]["application/json"]["schema"]["$ref"] for k,v in op["responses"].items() if k!="200"});print(sorted(d["components"]["schemas"]))'
   ```
   It prints `health`, then `['200', '503', 'default']`, then both `503` and `default` →
   `#/components/schemas/ErrorEnvelope`, then
   `['ErrorBody', 'ErrorCode', 'ErrorDetail', 'ErrorEnvelope', 'HealthResponse']`.
   `git grep -n "HTTPValidationError\|ValidationError\|health_health_get" -- packages/api-contracts/openapi.json packages/api-contracts/src/schema.ts`
   prints nothing.
2. **The committed files are fresh.** On a clean tree, `make contracts && git status --porcelain`
   prints nothing, and `make contract-check` prints
   `contract-check: in sync (openapi.json, src/schema.ts)`.
3. **Every operation of the real app satisfies the error contract.**
   `uvr pytest apps/api/tests/test_openapi.py -v` passes. A test builds `create_app(...)` and runs
   a checker over `app.openapi()`. For every operation, the checker requires:
   - `default` references `#/components/schemas/ErrorEnvelope`;
   - every explicit status ≥ 400 references `ErrorEnvelope`;
   - no operation has an `HTTPValidationError` response;
   - components have neither `ValidationError` nor `HTTPValidationError`;
   - operation IDs are unique.
4. **Routes with input get the envelope, not `HTTPValidationError` (the probe).** In
   `test_openapi.py`, a probe app is `create_app(...)` plus:
   - an `APIRouter(prefix="/v1/_probe")`, included with `app.include_router`, holding
     `GET /items/{item_id}` (path `int` and query `limit: int`) and `POST /items` (a Pydantic
     body);
   - one route added straight on the app with a query parameter.

   The checker from AC 3 reports no problems for all three. None of them has a `"422"` key. Each
   ID equals its function name (for example `probe_get_item`).
   **Unhappy paths, which prove the checker can fail:**
   - a plain `FastAPI()` (no `ERROR_RESPONSES`) with the same probe router: the checker reports
     `HTTPValidationError` and the missing `default`;
   - the real app plus a route that declares `responses={"default": {"description": "x"}}`: the
     checker names that route;
   - the real app plus a route that declares `responses={404: {"description": "x"}}` with no
     model: the checker names that route and status.

   Mutation, recorded in the build log: removing `responses=ERROR_RESPONSES` from `create_app`
   makes AC 3's and AC 4's main tests fail. Revert it.
5. **What the API returns at runtime matches what the spec declares.** In `test_openapi.py`,
   using the probe app with `TestClient(app, raise_server_exceptions=False)` and the `app`
   fixture's database override. Each request:
   - a bad query value (`limit=abc`) gives 422;
   - a body missing a field gives 422;
   - a route raising `AppError(ErrorCode.HTTP_ERROR, 409, ...)` gives 409;
   - a route raising `RuntimeError` gives 500.

   For each, the response body satisfies
   `ErrorEnvelope.model_validate(body).model_dump(mode="json", exclude_none=True) == body` (no
   extra keys, right types). The spec's entry for that operation, the explicit status if
   present, otherwise `default`, references `ErrorEnvelope`. The 422 bodies have
   `error.code == "validation_error"` and a non-empty `details`.
6. **A duplicate operation ID fails the pipeline and changes nothing.** In `test_contracts.py`:
   - **Two routers:** a factory adds two functions named the same in two included routers
     (different paths).
     - `contracts.check(committed_copy, dup_app)` returns 1. Its output contains
       `Duplicate operation ID`, the ID, and both `GET <path>` entries. It never prints
       `in sync`.
     - `contracts.generate(committed_copy, dup_app)` raises `ContractError`, and
       `committed_copy`'s bytes are unchanged.
   - **Two methods:** a `methods=["GET", "POST"]` route fails the same way.
   - Mutation: deleting the check makes these tests fail. Revert it.
7. **The TypeScript types follow.** `pnpm --filter @aibos/api-contracts typecheck` and
   `pnpm --filter @aibos/api-contracts test` pass. `src/index.test.ts` asserts:
   - `operations["health"]["responses"]["default"]["content"]["application/json"]` and the
     same path for `"503"` equal `components["schemas"]["ErrorEnvelope"]`;
   - `ErrorEnvelope["error"]["code"]` equals `components["schemas"]["ErrorCode"]`;
   - `// @ts-expect-error` on `operations["health_health_get"]`.

   The pipeline test P6 in `test_contracts.py` is rewritten to use an input probe (query plus
   body) instead of the explicit `422` probe. It asserts that the generated `openapi.json` and
   `schema.ts` contain `ErrorEnvelope` and no `HTTPValidationError` anywhere, and that `schema.ts`
   has the probe's function name as an `operations` key.
8. **No runtime change and no scope creep.**
   - `git diff --stat origin/main -- apps/api/src/aibos_api/core/errors.py apps/api/src/aibos_api/core/health.py apps/api/tests/test_errors.py apps/api/tests/test_health.py`
     prints nothing, and those tests pass unchanged.
   - `git diff --name-only origin/main` lists only paths from "Files likely touched", plus this
     task file.
9. **The gate.** `make up` then `make verify` ends with `RESULT: pass` and exit 0. The output
   includes `contract-check: in sync (openapi.json, src/schema.ts)`. `make typecheck` (mypy
   strict) covers the new module.
10. **Docs.**
    - `git grep -n "follow-up to T012\|will appear as soon as a route has parameters" -- packages/api-contracts/README.md`
      prints nothing.
    - `git grep -n "Default operationIds are ugly" -- docs/references/python-api-stack.md` prints
      nothing, or prints a line that now says what was done.
    - `git grep -n "default" -- .claude/rules/api.md` shows the new rule.

### Files likely touched
- `apps/api/src/aibos_api/core/openapi.py` (new)
- `apps/api/src/aibos_api/app.py`
- `apps/api/tests/test_openapi.py` (new)
- `packages/api-contracts/scripts/contracts.py`
- `packages/api-contracts/tests/test_contracts.py`
- `packages/api-contracts/src/index.test.ts`
- `packages/api-contracts/openapi.json` (generated by `make contracts`, never by hand)
- `packages/api-contracts/src/schema.ts` (generated by `make contracts`, never by hand)
- `packages/api-contracts/README.md`
- `apps/api/README.md`
- `docs/references/python-api-stack.md`
- `.claude/rules/api.md`
- `tasks/T017-error-contract.md` (Build log only)

Not touched: `pyproject.toml`, `apps/api/pyproject.toml`, `uv.lock` and `scripts/verify.sh`
(T016's), `Makefile`, `.github/`, `core/db.py`, `core/jobs/`, `modules/identity/`.

Estimated size: about 30 lines of source, 20 in `contracts.py`, 200 of tests and 40 of docs,
plus about 30 generated lines. Well under 400.

### Test plan
- **Unit (`apps/api/tests/test_openapi.py`).** Layer: unit (no database, hermetic; use the
  existing `make_app` / `app` fixtures). Cases:
  - the real app's spec passes the checker (AC 3);
  - the probe routes, direct and included, pass, with no `422` and IDs equal to function names
    (AC 4);
  - the three checker-fails cases (AC 4);
  - the runtime 422 (query), 422 (body), 409 and 500 round-trips against the declared schema
    (AC 5).

  Write the checker as a plain function in the test module that returns a list of problems, so
  the unhappy cases can assert on its output.
- **Contract (`packages/api-contracts/tests/test_contracts.py`).** Layer: contract. Cases:
  - P6 rewritten with an input probe (AC 7);
  - the new duplicate-ID cases for `check` and `generate`, all or nothing (AC 6).

  P1 to P5 and P7 to P9 stay as they are. The `probe_app` drift test still works: its
  `/contract-probe` path appears in both files.
- **Types (`packages/api-contracts/src/index.test.ts`).** vitest `expectTypeOf`, checked by
  `tsc` (AC 7).
- No integration, tenant-isolation, replay, e2e or eval cases: nothing here touches the
  database, RLS, the model or the web app.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel").

- `reviewer`: the brief is met, the design stays as small as decided, runtime error behaviour
  does not change, and the generated diff is only what decision 3 predicts.
- No specialist is required by the table:
  - no `security`, `schema`, `ai` or `ui` tag;
  - the diff touches no auth, RLS, secret, crawling, upload, tool execution, webhook or public
    endpoint (the spec is not served; `openapi_url` stays `None`);
  - no new test layer or `make verify` stage.
- `qa-reviewer` (added by the orchestrator, required): the new checker is what guarantees this
  contract. QA reads whether AC 3 to AC 6, the three unhappy checker cases in particular, would
  fail if the guarantee broke.

Boundary note: `core/openapi.py` is in `core`, so it imports no module (ADR-001). T016's
import-linter contract checks this once it lands.

### Risks and invariants at stake
- **Invariant "Validate input with Pydantic at the edge. Return the standard error envelope"
  (`.claude/rules/api.md`).** This task makes the contract say what the handlers already do. The
  risk is the reverse: a later route overrides `default`, or declares an error status with
  another model. AC 3's checker runs over every operation of the real app, so a future route
  that breaks the rule fails `make test`.
- **FastAPI upgrades.** The 422 suppression depends on FastAPI checking for `"default"`, and the
  propagation on the shallow merge. Both are pinned by AC 3 and AC 4, not by memory. A FastAPI
  upgrade that changes either fails those tests.
- **Operation ID churn.** Renaming a handler renames its ID and its `operations` key. That is
  visible drift (`make contract-check`) and intended. A collision between two modules' handler
  names fails `make contracts` with both routes named. Fix it by renaming one, or with
  `operation_id=` on one route.
- **Merge order with T006.** If T006 adds a route before this merges (it is a spike in
  `identity`), whoever merges second runs `make setup`, then `make contracts`, and commits the
  two generated files (README "After merging `main`"). If a T006 route's name collides, AC 6's
  check says so.
- **"Hebrew first, no hard-coded user-facing strings."** The `default` description is
  developer-facing spec text, never shown to a user. The web app still translates by
  `error.code`.
- **"Every external provider sits behind a port."** Not affected.

### Read first
- `CLAUDE.md`; `.claude/rules/api.md`
- `tasks/T012-contract-pipeline.md`: Out of scope (about line 160), Open question 1 (about
  line 507), Build log fix pass, Outcome (about line 1507)
- `tasks/T003-api-skeleton.md`, the error envelope spec (about line 94)
- `apps/api/src/aibos_api/app.py`, `core/errors.py`, `core/health.py`; `apps/api/README.md`
  ("Error envelope", "Routes")
- `apps/api/tests/conftest.py` (the `make_app` / `app` fixtures and the database override),
  `apps/api/tests/test_errors.py` (the existing envelope tests; do not duplicate them)
- `packages/api-contracts/README.md`, `scripts/contracts.py`, `tests/test_contracts.py`,
  `tests/conftest.py`, `src/index.test.ts`
- The installed FastAPI source, not memory:
  - `.venv/lib/python3.12/site-packages/fastapi/openapi/utils.py`: about line 509 (the default
    422) and about line 280 (operation IDs and the duplicate warning);
  - `fastapi/routing.py`: about lines 1405 to 1600 (how include contexts merge `responses` and
    `generate_unique_id_function`).
- `docs/references/python-api-stack.md` (lines 40 and 65)
- `docs/process/testing.md` (layers), `docs/process/definition_of_done.md`

### Open questions
None for the owner. Nothing is paid, and no scope, account, secret or dependency is involved.
Work can start now. For the orchestrator:

1. **T012's Open question 1 and the T012 Outcome line naming T017** are not mine to edit
   (another stage's section). When this merges, record there, or in this task's Outcome, that
   it is closed.
2. **None of `pyproject.toml`, `uv.lock` or `scripts/verify.sh` is needed.** The duplicate check
   lives in `contracts.py`, which `make contract-check` already runs. The new tests sit under
   paths pytest already collects (`apps/api/tests`, `packages/api-contracts/tests`).

### Owner approval
Needed? No. No `schema`, `security`, `paid` or `owner` tag, no scope change, and no account,
money, secret or dependency. `schema` means database migrations and the Brain shape; this
changes only OpenAPI metadata. · Given on: —

---

## Build log — written by `builder`

### What was built
- `apps/api/src/aibos_api/core/openapi.py` (new): `ERROR_RESPONSES` (the pinned `default` ->
  `ErrorEnvelope` entry) and `operation_id(route)` (the route's name), with the two author rules
  in the docstring. It imports nothing from `aibos_api.modules`.
- `apps/api/src/aibos_api/app.py`: `create_app` passes `responses=ERROR_RESPONSES` and
  `generate_unique_id_function=operation_id` to `FastAPI(...)`. Nothing else changed.
- `packages/api-contracts/scripts/contracts.py`: `check_operation_ids(spec)` raises
  `ContractError` ("Duplicate operation ID 'x': GET /a, GET /b") and `render_spec` calls it, so
  `generate` and `check` both refuse a duplicate; `generate` writes nothing and `check` prints
  "could not generate" and returns 1.
- `apps/api/tests/test_openapi.py` (new, 10 tests): the `problems(spec)` checker; the real app
  (AC 3); probe routes direct and in an included router, no `422`, IDs equal function names
  (AC 4); the three checker-fails cases plus a duplicate-ID case; runtime 422 (query), 422
  (body), 409 and 500 bodies round-tripped through `ErrorEnvelope` and matched to the spec (AC 5).
- `packages/api-contracts/tests/test_contracts.py`: P6 rewritten with an input probe (query plus
  body); new duplicate-ID tests for two routers and for two methods, each checking `check`
  and `generate` and that the committed copy's bytes are unchanged (AC 6, AC 7).
- `packages/api-contracts/src/index.test.ts`: the `operations["health"]` default and `503`
  bodies equal `ErrorEnvelope`; `error.code` equals `ErrorCode`; `@ts-expect-error` on
  `operations["health_health_get"]`.
- `make contracts`: `openapi.json` and `src/schema.ts` regenerated. The diff is exactly the
  predicted one (`operationId: "health"`, a `default` response, `operations["health"]`).
- Docs: `packages/api-contracts/README.md`, `apps/api/README.md` (OpenAPI note, Routes line),
  `docs/references/python-api-stack.md` (lines 40 and 65, one verified fact, Last verified),
  `.claude/rules/api.md`.

### Decisions and deviations from the brief
- No deviation from the design decisions. `core/errors.py`, `core/health.py`, `test_errors.py`
  and `test_health.py` are unchanged (`git diff --stat 5260e39` on them prints nothing).
- In the unit tests the duplicate-ID case builds two routers from one factory function, so both
  handlers really are named `same` (no patching of route names).
- `make format` and prettier reformatted nothing beyond my own files; shortened a few docstring
  lines for ruff E501.
- Mutation, AC 4 (removed `responses=ERROR_RESPONSES` from `create_app`):
  `pytest apps/api/tests/test_openapi.py` -> `9 failed, 1 passed` (the real-app test, the probe
  test, the override, untyped-status and duplicate-ID tests, and all four runtime tests fail;
  only the plain-FastAPI checker test passes, as it should). Reverted.
- Mutation, AC 6 (replaced `check_operation_ids(spec)` in `render_spec` with `pass`):
  `pytest packages/api-contracts/tests -k p6` -> `2 failed, 1 passed`
  (`test_p6_a_duplicate_operation_id_fails_check_and_generate[two-routers]` and `[two-methods]`
  fail; the P6 envelope test passes). Reverted.
- AC 1 command output: `health`, `['200', '503', 'default']`, both `503` and `default` ->
  `#/components/schemas/ErrorEnvelope`, schemas `['ErrorBody', 'ErrorCode', 'ErrorDetail',
  'ErrorEnvelope', 'HealthResponse']`; the `git grep` for `HTTPValidationError|ValidationError|
  health_health_get` in the two generated files prints nothing.

### `make verify` output
Tail of the final run (from `contract-check`; all stages before it passed: doctor, lint,
typecheck, imports `16 kept, 0 broken`, test `272 passed`, secrets, integration `114 passed`):
```
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
... (next build, 4 static pages)
RESULT: pass
```

### Fix pass
Review findings, each with what changed (all in one fix commit; Review tables untouched):
- QA #1 / Code #1 (major): `problems()` in `test_openapi.py` now treats `4XX` and `5XX` as
  error statuses (`_is_error_status`). New parametrized unhappy test: `404`, `4XX` and `5XX`
  with no model are each named. Mutation: removing the range-key rule fails the `4XX` and `5XX`
  cases.
- QA #2: the checker inspects every content type of an error response (`_refs_of`), and an error
  response with no content also fails. New test: a `404` with `ErrorEnvelope` plus a `text/html`
  entry is named. `/health` still passes.
- QA #3: new parametrized test for an override of `default` in an included router, route-level
  and router-level `responses=`; both are named.
- QA #4: removed the redundant explicit-422 branch from the checker. The plain-FastAPI test now
  asserts exact strings: both routes lack `default`, both `422`s are not `ErrorEnvelope`, and
  components has `ValidationError` and `HTTPValidationError`.
- QA #5: the 409 probe route declares `responses={409: {"model": ErrorEnvelope}}`, so that
  runtime case checks a declared explicit status, not the `default` fallback. Note: response
  bodies are validated with the same Pydantic model (`ErrorEnvelope`) the schema is generated
  from, so a body that matches the model matches the spec; a hand-edited `openapi.json` is
  caught by `make contract-check`, not here.
- QA #6: the 500 runtime test asserts `boom-sentinel` is absent from the response text.
- Code #2: one short paragraph in `core/openapi.py`, `apps/api/README.md` and
  `.claude/rules/api.md`: a non-JSON route (SSE) is not covered yet; the first streaming task
  decides its error declaration and updates the checker. No mechanism change.
- Code #3: the duplicate-ID tests assert the quoted ID (`'same'`, `'both'`) separately from the
  `METHOD path` entries, and `generate`'s `match=` includes it. Mutation: dropping the ID from
  the message fails both cases.
- QA #7: no change.

### Not done / open questions
- Nothing from the brief is left undone. The two SKIP stages (T009, T104) are not passes.
- For the orchestrator: T012's Open question 1 and Outcome are not edited here, as the brief says.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — reviewer

Reviewed `git diff 5260e39 8a917d7`. Checked and found nothing wrong: AC 1 (generated diff is exactly
`operationId: "health"`, a `default` on `/health`, `operations["health"]`; no `HTTPValidationError`,
`ValidationError` or `health_health_get`); AC 2 (`make contract-check` prints `in sync`); AC 8 (the
four runtime files have no diff against `origin/main`; `git diff --name-only origin/main` lists only
"Files likely touched" plus this file); AC 10 greps; ADR-001 (`core/openapi.py` imports only
`core.errors` and FastAPI; `make imports` 16 kept, 0 broken); `make typecheck` (mypy strict covers the
new module), `make lint`, `pnpm --filter @aibos/api-contracts test` (5 passed); `pytest` on
`test_openapi.py`, `packages/api-contracts/tests`, `test_errors.py`, `test_health.py` (68 passed).
`generate` writes nothing on a duplicate (`render_spec` runs inside `_generate_into`, before any copy).
I re-ran the mutations without editing code (pytest plugins in the scratchpad that patch the imported
names): `ERROR_RESPONSES = {}` in `aibos_api.app` -> 10 fail; `check_operation_ids` made a no-op -> the
two duplicate-ID cases fail; FastAPI's default `generate_unique_id` instead of `operation_id` -> 5 fail.
Not run: `make verify` (I did not start or restart the stack).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/api/tests/test_openapi.py:48-50` (`problems`) | A status counts as an error only if `status.isdigit()`, so the OpenAPI range keys `"4XX"` / `"5XX"` are never checked. A route that declares an error range with no model passes the checker that AC 3 relies on, and the TS type for that range is untyped. This is the same issue as QA #1; I rate it minor because no route can get there without writing `"4XX"` itself, but the fix is the same. | On `create_app(...)` add `@app.get("/x", responses={"4XX": {"description": "x"}})`, then `problems(app.openapi())` returns `[]` (I ran this as a scratch probe). Fix: treat `[45]XX` as an error status and add an unhappy case. | fixed in a2fe914 |
| 2 | minor | `apps/api/src/aibos_api/core/openapi.py:6-9`, `apps/api/README.md:131`, `.claude/rules/api.md:15` | FastAPI places the app-level `default` under the route's own media type. A route with a non-JSON `response_class` ends up declaring `default` → `ErrorEnvelope` under `text/event-stream` (or `text/html`), while the error handlers always return `application/json`. The checker rightly fails such a route. But the only fix is a route-level `default` with explicit `application/json` content, and the new rule ("never override `default`") forbids exactly that. SSE through `fastapi.sse.EventSourceResponse` is the planned streaming mechanism (`docs/references/python-api-stack.md`), so the receptionist's first streaming route will hit a rule it cannot follow. | Scratch probe: on `create_app(...)` add `@app.get("/sse", response_class=EventSourceResponse) async def sse(q: int): yield "x"`. The spec has `"default": {"content": {"text/event-stream": {"schema": {"$ref": ".../ErrorEnvelope"}}}}`, and `problems()` reports `GET /sse: default is not ErrorEnvelope`. Fix: one sentence in the docstring, the README and the rule that names the allowed exception for non-JSON routes, i.e. the exact `default` shape with `application/json` content. Alternatively, record it as an open question for the first streaming task. Do not change the mechanism. | fixed in a2fe914 (documented exception; first streaming task decides) |
| 3 | minor | `packages/api-contracts/tests/test_contracts.py:199-200` | AC 6 requires the output to contain the ID, but the test never asserts the ID on its own. It checks `"Duplicate operation ID"` and the `METHOD path` strings, and those strings already contain the ID (`/a/same`, `/both`). So a message that drops the ID still passes. | Change `contracts.py:128` to `f"Duplicate operation ID: {', '.join(where)}"`. Both parametrized cases stay green (checked: the assertion is true for `"Duplicate operation ID: GET /a/same, GET /b/same"`). Fix: assert `"'same'"` / `"'both'"` (the `!r` form), e.g. add the ID to the parametrize tuple. | fixed in a2fe914 |

Verdict: ready for verification. No blocker or major from this review. The three minors are small and
the builder can fix them in the fix pass. QA's major (#1, the same root cause as my #1) is for the
orchestrator to weigh.

### QA — qa-reviewer

Checked: ran `test_openapi.py` and `packages/api-contracts/tests` (51 passed), `pnpm` typecheck and vitest
(pass). Mutations (all reverted, `git status` clean): (a) dropped `generate_unique_id_function` from
`create_app` -> 5 fail (real-app, probe IDs, duplicate-ID, P6 envelope, two-routers); (b) cut
`HTTP_METHODS` in `check_operation_ids` to `("get",)` -> the two-methods test fails; the builder's two
logged mutations are consistent with this. Probed the checker with a scratch script (not committed):
it catches an overridden `default` on an app route, in an included router and in a router-level
`responses`, a `404`/`422` without model, a `text/plain` 404, and an explicit duplicate `operation_id=`.
Runtime tests do go red if the envelope handlers or the extra-key/type shape break (exact round-trip
through `ErrorEnvelope`). Right layer: unit and contract, no DB needed, no sleeps, no network.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/api/tests/test_openapi.py:48-52` (`problems`) | The checker only treats a status as an error when `status.isdigit()`. Range keys `"4XX"` and `"5XX"` are explicit error responses (AC 3: "every explicit status >= 400") but are never checked. A route declaring `responses={"4XX": {"description": "x"}}` passes, and the generated TS type for that status is untyped. `default` is still present from the app, so nothing else flags it. The brief's own risk list names `4XX` as a FastAPI special key. | Scratch: `@app.get("/x", responses={"4XX": {"description": "x"}, "5XX": {"description": "y"}})` on `create_app(...)`; `problems(app.openapi())` returns `[]`. Fix: treat `re.fullmatch(r"[45]XX", status)` as an error status too, and add an unhappy-path test for it. | fixed in a2fe914 |
| 2 | minor | `test_openapi.py:28-31` (`_ref_of`) | Only `application/json` is inspected. A response with `{"model": ErrorEnvelope, "content": {"text/html": {}}}` passes, and the checker cannot tell a route that adds a second, non-envelope media type. Low likelihood, but no test pins the intended rule (JSON only, extra types allowed or not). | Scratch: `responses={404: {"model": ErrorEnvelope, "content": {"text/html": {}}}}`; `problems()` returns `[]`. | fixed in a2fe914 |
| 3 | minor | `test_openapi.py:140-155` | The two "override" unhappy-path tests put the bad route straight on the app. The brief's reason for AC 3 is the shallow merge in *included* routers, and the checker catching an override there (or via router-level `responses=`) has no test. It does work (verified by scratch script), but a refactor that only looked at app-level routes would pass the suite. | Scratch: router with `responses={"default": {"description": "x"}}` (or a route-level one) included in the app; `problems()` names the route. Add the same as a parametrized case. | fixed in a2fe914 |
| 4 | minor | `test_openapi.py:53-54` and `132-137` | Lines 53-54 (explicit `422` containing `HTTPValidationError`) are redundant with the >= 400 check one block above, and no test targets them. The plain-FastAPI test uses two loose `any(...)`, and `HTTPValidationError` is satisfied by the `components has HTTPValidationError` line alone, so it does not prove the 422 response branch. Dead branch or a missing assertion; either way the AC 4 "reports HTTPValidationError" claim is weaker than it reads. | Delete lines 53-54: the whole suite stays green. | fixed in a2fe914 |
| 5 | minor | `test_openapi.py:186-189, 250` (AC 5) | `declared()` falls back to `default` for 409 and 500, so for those two the "spec entry is `ErrorEnvelope`" assertion only restates the AC 3 check. The runtime body is validated against the Python `ErrorEnvelope`, not the schema read from the spec, so the spec's schema content is compared by name only. This is sound while both come from the same model, but nothing would notice if the spec's `ErrorEnvelope` schema stopped matching (for example a hand-edited `openapi.json`). `make contract-check` does cover the committed file's freshness, so this is a note on the design, not a hole. | n/a (design note) | fixed in a2fe914 (explicit 409 declared; design note kept) |
| 6 | note | `test_openapi.py:243-250` | The 500 case does not assert the exception text (`boom-sentinel`) is absent from the body. `test_errors.py` covers the leak for its own routes, so the runtime guarantee exists elsewhere; here it is only the shape. | n/a | fixed in a2fe914 |
| 7 | note | `packages/api-contracts/tests/test_contracts.py` (two-methods) | The two-methods case also fails under FastAPI's default IDs (a multi-method route gets one ID for both methods), so it does not depend on `operation_id`. Fine: it proves `check_operation_ids` rejects it. | Dropping `generate_unique_id_function` leaves this case green; the two-routers case goes red. | no change needed (note) |

Not found wrong: AC 1, 2, 7 (TS asserts are type-level and run under `tsc`), AC 6 (all-or-nothing bytes
check, `in sync` never printed, ID and both `METHOD path` asserted), AC 8-10 are the verifier's. The two
new test files are collected (`testpaths` in `pyproject.toml`). No fixtures touch a real DB or the root
`.env`. I did not run `make verify` (needs the stack); I ran the narrower pytest, vitest and tsc.

Verdict: changes needed. One major (#1: `4XX`/`5XX` slip through the checker that is this task's guarantee);
the rest are minor or notes. Everything else would fail if broken.

Orchestrator, after the fix pass: read `git diff 8a917d7 a2fe914` against every finding above. The
major (#1) and all minors are addressed, and the Status column records each one. There is no second
review round (workflow.md).

---

## Verification — written by `verifier`

Verified on branch `task/T017-error-contract`, head d183fa0, Node v24.22.3, local Supabase stack up. Tree was clean before and after (`git status --porcelain` empty). Result: 10 of 10 criteria passed, 0 failed, 0 unverified.

**`make verify`** (full run, exit 0). Stage lines: doctor ok; lint `All checks passed!`; typecheck `Success: no issues found in 47 source files`; imports `Contracts: 16 kept, 0 broken.`; test `277 passed, 1 warning`, web/ui/api-contracts vitest `5 passed` (api-contracts), `7 passed` (ui), `125 passed` (web); secrets ran; integration `114 passed, 1 warning`; `SKIP tenant isolation - not implemented yet, delivered by T009` (SKIP, not a pass); `contract-check: in sync (openapi.json, src/schema.ts)`; `SKIP LLM replay - not implemented yet, delivered by T104` (SKIP, not a pass); build `Generating static pages ... (4/4)`. Last line: `RESULT: pass`.

1. **AC 1 pass.** The brief's command printed `health`, `['200', '503', 'default']`, `{'503': '#/components/schemas/ErrorEnvelope', 'default': '#/components/schemas/ErrorEnvelope'}`, `['ErrorBody', 'ErrorCode', 'ErrorDetail', 'ErrorEnvelope', 'HealthResponse']`. `git grep -n "HTTPValidationError\|ValidationError\|health_health_get" -- packages/api-contracts/openapi.json packages/api-contracts/src/schema.ts` printed nothing (exit 1).
2. **AC 2 pass.** On a clean tree `make contracts` printed `contracts: wrote openapi.json, src/schema.ts in packages/api-contracts`; `git status --porcelain` afterwards printed nothing. `make contract-check` printed `contract-check: in sync (openapi.json, src/schema.ts)`.
3. **AC 3 pass.** `uv run --locked --all-packages pytest apps/api/tests/test_openapi.py -v`: `15 passed, 1 warning`, including `test_every_operation_of_the_real_app_satisfies_the_error_contract PASSED`.
4. **AC 4 pass.** Probe test `test_probe_routes_get_the_envelope_and_readable_ids PASSED`; unhappy cases PASSED: plain FastAPI (`test_a_plain_fastapi_app_fails_the_checker`), default override (direct, and included router route-level and router-level), explicit error status without model (`404`, `4XX`, `5XX`), second media type, duplicate ID. Mutation: deleted line 41 `responses=ERROR_RESPONSES,` in `apps/api/src/aibos_api/app.py` (diff showed `-        responses=ERROR_RESPONSES,`); `pytest apps/api/tests/test_openapi.py -q` gave `14 failed, 1 passed` (the one pass is the plain-FastAPI checker test, as expected; the real-app test and the probe test both FAILED). Reverted with `git checkout -- apps/api/src/aibos_api/app.py`; `git status --porcelain` printed nothing.
5. **AC 5 pass.** `test_runtime_error_bodies_match_the_declared_schema[query-422]`, `[body-422]`, `[app-error-409]`, `[unhandled-500]` all PASSED (part of the 15 passed above).
6. **AC 6 pass.** `test_p6_a_duplicate_operation_id_fails_check_and_generate[two-routers]` and `[two-methods]` PASSED (`packages/api-contracts/tests`: `41 passed`). Mutation: replaced line 147 `check_operation_ids(spec)` with `pass` in `packages/api-contracts/scripts/contracts.py`; with Node 24, `pytest packages/api-contracts/tests -q` gave `2 failed, 39 passed`, the two failures being exactly those two duplicate-ID cases. Reverted with `git checkout --`; `git status --porcelain` printed nothing; afterwards `pytest apps/api/tests/test_openapi.py packages/api-contracts/tests -q` gave `56 passed`. (My first mutation run lacked `nvm use 24`, so pnpm failed and produced unrelated errors; I discarded that run and repeated it with Node 24 as above. No edit was left behind.)
7. **AC 7 pass.** `pnpm --filter @aibos/api-contracts typecheck` printed `$ tsc --noEmit` with no errors; `pnpm --filter @aibos/api-contracts test`: `Test Files 1 passed (1), Tests 5 passed (5)`. `test_p6_the_error_envelope_is_carried_through PASSED`.
8. **AC 8 pass.** `git diff --stat origin/main -- apps/api/src/aibos_api/core/errors.py apps/api/src/aibos_api/core/health.py apps/api/tests/test_errors.py apps/api/tests/test_health.py` printed nothing. `pytest apps/api/tests/test_errors.py apps/api/tests/test_health.py -q`: `17 passed`. `git diff --name-only origin/main` printed exactly: `.claude/rules/api.md`, `apps/api/README.md`, `apps/api/src/aibos_api/app.py`, `apps/api/src/aibos_api/core/openapi.py`, `apps/api/tests/test_openapi.py`, `docs/references/python-api-stack.md`, `packages/api-contracts/README.md`, `packages/api-contracts/openapi.json`, `packages/api-contracts/scripts/contracts.py`, `packages/api-contracts/src/index.test.ts`, `packages/api-contracts/src/schema.ts`, `packages/api-contracts/tests/test_contracts.py`, `tasks/T017-error-contract.md`. All are in "Files likely touched".
9. **AC 9 pass.** `make verify` ended `RESULT: pass`, exit 0, with the `in sync` line above. `make typecheck`: `Success: no issues found in 47 source files` (mypy strict, includes `core/openapi.py`).
10. **AC 10 pass.** The `follow-up to T012|will appear as soon as...` grep on `packages/api-contracts/README.md` printed nothing. The `Default operationIds are ugly` grep printed `docs/references/python-api-stack.md:65:- Default operationIds are ugly (`createItemItemsPost`). Done in T017: ...` (a line that now says what was done, allowed by the AC). `git grep -n "default" -- .claude/rules/api.md` printed line 15 with the new rule ("do not override the `default` error response ... Non-JSON routes (SSE) are not covered yet").

**Two things the brief did not list** (scratch script outside the repo, real `create_app()` plus one included router with a required header parameter, `TestClient(raise_server_exceptions=False)`):
- Unknown path, wrong method, missing required header. `GET /nope` gave 404 `{'error': {'code': 'not_found', 'message': 'Not Found', 'request_id': ...}}`; `POST /health` gave 405 `{'error': {'code': 'method_not_allowed', ...}}`; `GET /h` without the header gave 422 `{'error': {'code': 'validation_error', 'message': 'Request validation failed.', ..., 'details': [{'loc': ['header', 'x-tok'], ...}]}}`. All three are the envelope; no FastAPI `{"detail": ...}` body. Observation, not a failure: the 404 and 405 are not declared as explicit statuses in the spec, they are covered only by `default`, which is by design.
- Header-parameter route in the spec: `sorted(responses) == ['200', 'default']`, `operationId == 'with_header'`, and `"HTTPValidationError" in json.dumps(openapi)` is `False`.

**Definition-of-done lines not met** (`docs/process/definition_of_done.md`, "Every task"; no tags apply):
- Not met yet, not the builder's to close: "Pull request merged with green CI ... board row moved to `done`; task file has its Outcome section." No PR or Outcome exists yet (orchestrator's step).
- Not mine to tick: "review panel ran its one round, no open blocker or major". The Review section's Status cells all read `fixed in a2fe914` (code #1-#3, QA #1-#6) or `no change needed` (QA #7); the QA major (#1) is fixed, and I confirmed its fix by the `[4XX]` and `[5XX]` cases passing. The reviewers' verdict lines still say "changes needed" for QA from before the fix pass; I did not re-review.
- Met by evidence above: every AC shown working; `make verify` passes (two SKIP stages, T009 and T104, are not passes and belong to other tasks); new behaviour has tests; scope limited to the brief (AC 8); docs updated (AC 10). No secrets or commented-out code seen in the diff file list (not a full secret scan beyond the `secrets` stage of `make verify`).

---

## Outcome — written by the orchestrator

Draft by the T017 task session. The orchestrator owns `tasks/BOARD.md` and `HANDOFF.md`
(workflow.md "One orchestrator, several task sessions"). The changes proposed for them are below;
none of them is applied.

- Merged as: pull request #21, squash-merged by the orchestrator with `make verify` and a green
  `pull_request` run on the final head. `main` was already in the branch through `5260e39`.
  Orchestrator applied:
  - the SSE note on row T105;
  - closed T012 Open question 1;
  - the HANDOFF lines.
- What now works:
  - Every operation in the exported spec declares a `default` response, `ErrorEnvelope`, the body
    the API really returns. Explicit error statuses such as `/health`'s 503 use it too.
  - FastAPI's 422 `HTTPValidationError` cannot appear, even for routes with path, query, header
    or body input, on the app or in included routers.
  - Operation IDs are handler names, so `/health` is `health`. The TypeScript side reads
    `operations["health"]`.
  - `make contracts` and `make contract-check` fail on a duplicate operation ID and write nothing.
  - `apps/api/tests/test_openapi.py` checks every operation of the real app against this contract.
    It covers `default`, explicit statuses, `4XX` and `5XX`, every media type, missing content and
    unique IDs, and proves with unhappy cases that the checker can fail.
  - Runtime 422, 409 and 500 bodies round-trip through `ErrorEnvelope`.
  - Runtime error handling is unchanged: `errors.py`, `health.py` and their tests have no diff.
- Review: one round, `reviewer` and `qa-reviewer`.
  - QA rated one finding major: the `4XX` and `5XX` range keys were not checked. It was fixed in
    `a2fe914`, as were all 7 minors.
  - QA #7 needed no change.
- Not done or not verified:
  - Non-JSON routes (SSE, `EventSourceResponse`) are not covered. FastAPI puts the app `default`
    under the route's own media type. This is documented in `core/openapi.py`, `apps/api/README.md`
    and `.claude/rules/api.md`, and the first streaming route has to decide.
  - The `make verify` stages for tenant isolation (T009) and LLM replay (T104) still `SKIP`.
- Proposed board changes:
  - T017 row: Status `done`.
  - Addition to the first task that adds a streaming (SSE) route, the receptionist chat (T105 or
    T107, the orchestrator's choice): "decide the error declaration for non-JSON routes: FastAPI
    puts the app-level `default` ErrorEnvelope under the route's media type, so
    `apps/api/tests/test_openapi.py` fails it. Declare the JSON error body explicitly and update the
    checker and `.claude/rules/api.md` (T017 Code #2)."
  - T012: close Open question 1 ("Done in T017"). This is the orchestrator's step at merge.
- Proposed HANDOFF lines: "T017 merged: the spec declares `ErrorEnvelope` as every route's
  `default` and has handler-name operation IDs (`operations["health"]`). A duplicate ID fails
  `make contracts`. SSE routes still need an error declaration (first streaming task)."
- Docs, rules or skills changed because of what we learned:
  - `.claude/rules/api.md`: never override `default`, explicit error statuses use `ErrorEnvelope`,
    the non-JSON exception.
  - `apps/api/README.md` and `packages/api-contracts/README.md`.
  - `docs/references/python-api-stack.md`: the operationId lines say "Done in T017".
