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
import type { paths } from "@aibos/api-contracts";

type Health = paths["/health"]["get"]["responses"]["200"]["content"]["application/json"];
```

`apps/web` does not depend on this package yet; the first screen that calls the API adds the
dependency and a client.

## What the spec contains today

Only what `app.openapi()` returns: `GET /health` and its `HealthResponse`. The docs routes and
`/openapi.json` itself are switched off in the API, so they are not in it.

`ErrorEnvelope` (the error body every error response actually uses) is **not** in the spec,
because no route declares it in `responses` yet. FastAPI's default `422 HTTPValidationError`
will appear as soon as a route has parameters, even though the API never returns it. The
exporter adds and patches nothing; the fix is in `apps/api` (declare `ErrorEnvelope` on routes,
replace the default 422, set readable operation IDs) and is a follow-up to T012. The pipeline
already carries a declared envelope through; `tests/test_contracts.py` (case P6) proves it.

## Tests

```sh
uv run --locked --all-packages pytest packages/api-contracts/tests   # the generator and the check
pnpm --filter @aibos/api-contracts test                              # type assertions (vitest)
pnpm --filter @aibos/api-contracts typecheck                         # tsc, including schema.ts
```
