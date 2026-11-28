# api-contracts

`@aibos/api-contracts`: the API's OpenAPI document and the TypeScript types generated from it.
Types only; there is no client and no runtime code here.

| File | What it is |
|---|---|
| `openapi.json` | What `app.openapi()` returns for the FastAPI app, as canonical JSON (sorted keys, 2-space indent, UTF-8, LF, one final newline). Generated. |
| `src/schema.ts` | The types `openapi-typescript` (pinned, 7.13.0) generates from `openapi.json`: `paths`, `components`, `operations`. Generated. It is `.ts`, not `.d.ts`, so `tsc` checks it (the base config sets `skipLibCheck`). |
| `src/index.ts` | Hand-written. Re-exports the types of `schema.ts`; adds nothing else. |
| `scripts/contracts.py` | The generator and the drift check. |

**Never edit `openapi.json` or `src/schema.ts` by hand.** The next regeneration overwrites the
edit, and `make contract-check` fails until the committed files match what the API produces.

## Regenerate

```sh
make contracts
```

It needs no database, no local stack and no `.env`: it builds the app in a fixed environment of
its own, never starts a server, and opens no socket. It does need the toolchain: Node 24
(`nvm use`) and the installed dependencies (`make setup`, which installs the pinned
`openapi-typescript`). Run `make setup` first after pulling or merging `main`, because a stale
`node_modules` makes the generator fail. It rewrites only `openapi.json` and `src/schema.ts` in
this folder, and only when both were generated: if anything fails, it exits non-zero and leaves
both files as they were. Its output depends only on the API's routes and models, not on
the machine, the path or the time. A route or model change in `apps/api` is committed together
with its regenerated output, in the same change.

## Check for drift

```sh
make contract-check
```

This is the `contract-check` stage of `make verify`. It generates both files into a temporary
folder and compares them byte for byte with the committed ones; it never writes here. When they
differ, it prints a unified diff per file (or `missing: <path>`), then
`Contract drift. Run make contracts and commit the result.`, and exits 1. If generating itself
fails, it exits non-zero and never prints "in sync".

After merging `main`: `make setup` (Node 24), then `make contracts`, and commit only the two
generated files.

## Use the types

```ts
import type { operations, paths } from "@aibos/api-contracts";

type Health = paths["/health"]["get"]["responses"]["200"]["content"]["application/json"];
type HealthError = operations["health"]["responses"]["default"]["content"]["application/json"];
```

`apps/web` depends on this package (`"@aibos/api-contracts": "workspace:*"`) and imports the types
with `import type` only, so nothing from it reaches the browser bundle: see `apps/web/src/api/me.ts`
(T028), which types `GET /v1/me` with `paths["/v1/me"]["get"]`. There is no generated client; a
`fetch` call with these types is enough until there are more routes.

## What the spec contains today

Only what `app.openapi()` returns: `GET /health` and its `HealthResponse`, and `GET /v1/me` and its
`MeResponse` (T007). The docs routes and `/openapi.json` itself are switched off in the API, so they
are not in it.

- **Every operation has a `default` response whose body is `ErrorEnvelope`**, the one error body
  the API returns (`error.code` says which error). It comes from `core/openapi.py`, passed to
  `FastAPI(...)`, so it reaches every route. A route may also list a specific error status
  (`/health` lists `503`); that status uses `ErrorEnvelope` too.
- **`HTTPValidationError` never appears.** FastAPI's default `422` is added only to a route with
  input and no `default`, `4XX` or `422` response, so the `default` suppresses it. A 422 from
  this API is an `ErrorEnvelope` with `error.code = "validation_error"`.
- **An operation ID is the handler function's name** (`/health` is `health`, so
  `operations["health"]` in TypeScript). It must be unique across the API: a duplicate (two
  handlers with one name, or one route with two methods) fails `make contracts` and
  `make contract-check`, naming the ID and each `METHOD path`, and writes nothing. Rename a
  handler, give a route one method, or pass `operation_id=`.

The exporter adds and patches nothing except that duplicate-ID refusal. The tests that keep this
true are `apps/api/tests/test_openapi.py` (every operation of the real app) and
`tests/test_contracts.py` (the pipeline).

## Tests

```sh
uv run --locked --all-packages pytest packages/api-contracts/tests   # the generator and the check
pnpm --filter @aibos/api-contracts test                              # type assertions (vitest)
pnpm --filter @aibos/api-contracts typecheck                         # tsc, including schema.ts
```
