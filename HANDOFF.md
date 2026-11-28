# Handoff

**Updated:** 28 November 2026 · **Phase:** 0 — Foundation (T001–T004 done; T014 and T012 next)

## Where things stand

- Product plan v1.1, agent process, dev plan, ADRs 001–015, architecture, references, agents,
  skills and rules are on `main`.
- GitHub: private repository `giladmeidan/ai_recepcionist`, default branch `main`. No CI yet (T005).
- **T001 (repo tooling), pull request #2.** After a clean clone, `make setup` then `make verify`
  passes: doctor, lint (ruff, eslint, prettier), typecheck (mypy strict, tsc), unit tests (pytest,
  vitest), gitleaks, then `SKIP` lines for integration (T014), tenant isolation (T009), contract
  (T012) and LLM replay (T104). `make e2e`/`eval`/`demo` exit 2 until their tasks.
- **T002 (local stack), pull request #3.** `make up` starts local Supabase (Postgres 17, Auth,
  Storage, Mailpit, Studio; Realtime, Edge runtime, Analytics off), prints a health line per
  service ending `STACK: up`, and writes `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`,
  `SUPABASE_SECRET_KEY`, `DATABASE_URL` into the root `.env` without touching other lines.
  `make status` checks health; `make down` stops it, data kept. Supabase CLI 3.4.0 is pinned in
  `package.json` (config is `supabase/config.jsonc`). `make verify` does not need the stack yet.
- **T004 (web skeleton), pull request #6.** `apps/web` is a Next.js 16 App Router app.
  - Run it with `source ~/.nvm/nvm.sh && nvm use 24 && pnpm --filter @aibos/web dev`. Hebrew,
    right-to-left, is at http://127.0.0.1:3000 and English at `/en`. It listens on loopback only.
  - The page has a header with a language switch, and there are localized not-found, error and
    loading states. The Hebrew wording was approved by the owner on 2026-11-28; the product name
    stays Latin, "AI Business OS".
  - Tailwind v4 and the shadcn Button come from `packages/ui` (`@aibos/ui`). Strings are in
    `apps/web/messages/{he,en}.json`.
  - `make verify` lints, type-checks and unit-tests both packages. Its guards fail on hard-coded
    JSX text, missing or empty catalogue keys, unknown keys (`tsc`) and left/right-specific
    classes. `next build` is not in the gate yet; T005 adds it.
  - The web reads only allowlisted keys from the root `.env` (`APP_ENV` for now).
  - Next.js telemetry is off by owner decision.
- **T003 (API skeleton), pull request #7.** `apps/api` is a FastAPI app built by a factory.
  - Run it from the repo root: `uv run --locked --all-packages uvicorn --factory
    aibos_api.app:create_app --host 127.0.0.1 --port 8010`, then
    `curl -si http://127.0.0.1:8010/health` gives 200 `{"status":"ok"}` and an `x-request-id`.
    Port 8010 because 8000 is often taken.
  - Settings come from the root `.env` (real environment variables win; other apps' keys are
    ignored; no secret fields). `LOG_LEVEL` and `APP_ENV` only for now.
  - One error envelope `{"error":{"code","message","request_id"}}` with stable codes; JSON log
    lines with one access line per request (no query strings, headers or bodies); `X-Request-ID`
    allow-listed and echoed on every response. `/docs` and `/openapi.json` are off;
    `app.openapi()` still works for T012. Details in `apps/api/README.md`.
  - Split: the DB session, `/health` DB check, `make verify` integration stage, the 12 module
    packages and the import-boundary check are T014 (criteria in `tasks/T003-api-skeleton.md`,
    "Split to T014").
- **T012 (contract pipeline).** `packages/api-contracts` (`@aibos/api-contracts`) holds the
  committed `openapi.json` and `src/schema.ts`, generated from `create_app()` + `app.openapi()`
  by `openapi-typescript` 7.13.0. `make contracts` regenerates both (all or nothing; needs Node 24
  and `make setup`, no stack, no `.env`, no network); the `contract-check` stage of `make verify`
  fails with a diff on any drift. A route or model change commits its regenerated output in the
  same change. If `apps/api` adds a required setting, extend `EXPORT_ENV` in
  `packages/api-contracts/scripts/contracts.py`. Details in `packages/api-contracts/README.md`.
- Python: uv workspace, packages `aibos_api` (`apps/api`) and `aibos_workers` (`apps/workers`,
  depends on api). JS: pnpm workspace, `apps/web` (Next.js) and `packages/ui`.
- Policy merged in pull request #1: real Claude API calls for testing use `claude-haiku-5-5`;
  larger models need the owner's yes per run (`CLAUDE.md` rule 7).
- Process (merged in pull request #3): one review round per task for `reviewer`,
  `security-reviewer` and `eval-engineer`; the orchestrator checks the builder's fixes against
  each blocker and major instead of re-running reviewers. That round is now a
  review panel sized to the task (code, security, QA, UI/UX, evals, other specialists): see
  workflow.md "The review panel"; new agents `qa-reviewer` and `ux-reviewer`.
- Git process (owner rule): every task is built on its own `task/T###-slug` branch in its own
  worktree, never in the main checkout. A pushed branch is never rebased or force-pushed; bring
  in `main` with `git merge origin/main`. See workflow.md "One task, one branch, one worktree".

## Next

1. **T014 (API database session, integration stage, module packages, boundary check) and T012
   (contract pipeline)** can run in parallel, each in its own worktree on `task/T0xx-…`.
   - Files: T014 owns `apps/api` and the `integration` line of `scripts/verify.sh`; T012 owns
     `packages/api-contracts`, its Makefile target and the `contract check` line of
     `scripts/verify.sh`. Whoever merges second brings `main` in with `git merge origin/main` (never rebase or force-push) and keeps both sides of `tasks/BOARD.md` and `HANDOFF.md`.
   - T014 starts from the "Split to T014" section of `tasks/T003-api-skeleton.md`, which also
     carries T003's review items for it (S6, S1 follow-through, QA 10).
   - From T014, `make verify` needs `make up` first (the integration stage uses the local stack).
   - Both share the one local Supabase stack. Never `make down` while another task may be testing.
2. T016 (truthful error contract and operation IDs in `apps/api`) after T012 and T014, before
   T102/T107 consume error types.
3. T005 (CI) after T014. It is tagged `owner`: confirm with the owner before it starts.

## Open questions for the owner

- Anthropic API key: goes in `/Users/giladmeidan/ai_recepcionist/.env` as `ANTHROPIC_API_KEY=`
  (git-ignored), with a monthly spend limit. Needed from T104.

## Things a new session should know

- Node 24 is required (`.nvmrc`); it is the owner's nvm default. Agent shells may start on Node 20:
  run `source ~/.nvm/nvm.sh && nvm use 24` first. Commits run the pre-commit hook, which calls
  pnpm, so commit from a Node 24 shell.
- Use `/usr/bin/make` (3.81). Never run the gate with `make -i`; trust the `RESULT:` line.
- Docker Desktop must be running for `make up`. The owner's Docker Desktop has Port binding
  behavior "Localhost by default", so the stack is reachable only from the laptop. On another
  machine without that setting, `make up` prints `WARN exposed`; see README "Local network exposure".
- The root `.env` holds the owner's real `ANTHROPIC_API_KEY`. Agents never read, print or copy
  values from it; key-name greps and hashes only.
- Supabase CLI telemetry is on by the owner's choice; `DO_NOT_TRACK=1` in a shell opts out.
- Dependencies newer than pnpm's release-age cooldown are pinned back, not excepted, unless the
  owner says yes (eslint 10.15.0, eslint-config-prettier 10.1.8 for this reason).
- Accepted ADRs are never edited; supersede them. One root `.env` is the config file for all apps.
- Evidence is pasted, never reconstructed or hand-edited.
- The reference library in `docs/references/` came through a summarising tool; confirm a
  load-bearing detail before relying on it.
- Spikes T006 (RLS from FastAPI) and T011 (job queue) may change ADR-003 and ADR-006.
- API items to settle before deployment (M4), no row yet: `HEAD /health` returns 405, trust a
  client `X-Request-ID` only from the web app or a proxy, uvicorn `--no-server-header` and
  `nosniff` (T003 Outcome).
- The web app (T004) depends on two Next 16.4.6 workarounds in `apps/web/next.config.ts`:
  `experimental.globalNotFound` (server-rendered 404) and `skipProxyUrlNormalize` (needed for
  `-H 127.0.0.1`). Revisit both whenever Next is upgraded; see `apps/web/README.md`.
