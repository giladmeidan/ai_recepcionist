# Task board

Live status of every task. Only the orchestrator edits the Status column.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why)
Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 0 — Foundation** · **In progress:** T006 (RLS spike, brief approved 2026-11-28), T011 (job queue spike) · **Next up:** T016 (import-boundary check, after T005), T017 after T016 · Numbers reserved by in-flight Outcome drafts: T019 (from T011), T020 (from T006)

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| GitHub repository, push `main` (first commit is made); made public 2026-11-28 so Actions runners are free | T005 (CI), pull requests | done 2026-11-27 |
| Anthropic API key in root `.env` as `ANTHROPIC_API_KEY`, and a monthly spend limit | T104 onward (Phase 1) | open |

## Phase 0 — Foundation

| ID | Task | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|
| T001 | Repo tooling: uv + pnpm workspaces, Makefile, linters, type checkers, pre-commit, `.env.example` | — | — | root, `apps/*` config | done |
| T002 | Local stack: Supabase CLI project, `make up` with health output | — | T001 | `supabase/`, Makefile | done |
| T003 | API skeleton: app factory, settings from the root `.env`, `/health`, error envelope, correlation IDs, JSON logs, pydantic mypy plugin (split: DB session, module convention, boundary check → T014) | — | T002 | `apps/api` | done |
| T004 | Web skeleton: Next.js, Tailwind, shadcn/ui, next-intl, Hebrew RTL shell | `ui` | T001 | `apps/web`, `packages/ui` | done |
| T005 | CI: GitHub Actions runs `make verify` on pull requests; install gitleaks, `fetch-depth: 0`, prettier-check `.github/` (T001 review); `make setup` + `make up` is the first Linux run of `scripts/stack.sh` (T002); add `next build` to `make verify` (T004) | `owner` | T002, T003, T004 | `.github/` | done |
| T006 | Spike: RLS from FastAPI — auth context per transaction, DB role, pooling; update ADR-003; from T002: Studio/pg_meta off when unused, per-machine JWT secret and keys, PostgREST off + `auto_expose_new_tables = false`, `DATABASE_URL` as the app role | `spike` `security` `schema` | T014 | `apps/api/identity`, `supabase/`, `docs/decisions` | building |
| T007 | Identity: sign-up, login, JWT verification in the API, user profile; from T015: session refresh goes after the proxy's early returns, is safe to run twice, and is not the auth gate (pages and route handlers check the session on the server); from T018: any path-based decision in the proxy uses next-intl's decoded and sanitized form (or the rewrite target), never the raw `request.nextUrl.pathname` (`/%65n/orders` is served as `/en/orders`) | `security` `ui` | T004, T006 | `apps/api/identity`, `apps/web` | todo |
| T008 | Business workspace: businesses, members and roles, create-business flow with time zone, RLS | `schema` `security` | T007 | `apps/api/identity`, `supabase/`, `apps/web` | todo |
| T009 | Tenant-isolation harness with schema self-check | `security` | T008 | `tests/tenant-isolation` | todo |
| T010 | Audit module: append-only `audit_events` | `schema` | T008 | `apps/api/audit`, `supabase/` | todo |
| T011 | Job queue: confirm library, worker, sample job, fake; update ADR-006 | `spike` | T014 | `apps/workers`, `apps/api` ports | building |
| T012 | Contract pipeline: OpenAPI export → generated TypeScript types, drift check | — | T003, T004 | `packages/api-contracts`, Makefile | done |
| T013 | E2E harness: Playwright; sign up → create business → Hebrew RTL dashboard; prettier-check `tests/`; from T015: language switch shows a visible focus ring on Tab; from T018: decide whether the Hebrew not-found page's Tab order (language switch, visually left, before Home, visually right) is acceptable in RTL | `ui` | T008, T012 | `tests/e2e` | todo |
| T014 | API database session, `/health` DB check, `make verify` integration stage, module packages (split: import-boundary check → T016; from T003, its [B] criteria are in `tasks/T003-api-skeleton.md` "Split to T014") | — | T003 | `apps/api`, `scripts/verify.sh` | done |
| T015 | Web edge cases: `/%ZZ` → 500, Next's empty 404 page on proxy-skipped paths, locale switch keeps the query string, vitest timeZone warning | `ui` | T004 | `apps/web` | done |
| T016 | API import-boundary check: import-linter contracts (ADR-001) and their verify wiring; split from T014, criteria in `tasks/T014-api-db-session.md` "Split to T016" | — | T014 | `apps/api` config, `pyproject.toml`, `uv.lock`, `scripts/verify.sh` | todo |
| T017 | Truthful error contract: declare `ErrorEnvelope` as every route's error response (drop FastAPI's default 422 `HTTPValidationError`), `generate_unique_id_function` for readable operation IDs, then `make contracts` (T012 Open question 1) | — | T012, T014 | `apps/api`, `packages/api-contracts` | todo |
| T018 | Web follow-ups from T015: `/%00` (NUL) serves the Hebrew home with 200, decide 404; `global-not-found.tsx` imports `LOCALE_HEADER` from `proxy-paths.ts` instead of the literal | `ui` | T015 | `apps/web` | done |
| T021 | Secret scan fails on a shallow clone: the `secrets` stage (or a CI step) fails when `git rev-parse --is-shallow-repository` prints `true`, so a dropped `fetch-depth: 0` cannot turn the scan into a one-commit pass (T005 QA Q2) | — | T005 | Makefile `secrets` line or `.github/workflows/ci.yml` | todo |
| T022 | Fix flaky `test_correlation_hostile_header_is_replaced_and_never_logged[abc\n]`: the random 32-hex request ID can contain `abc` (T005, run 46138544654 attempt 1) | — | T014 | `apps/api/tests` | todo |
| T023 | Pin uv for laptops: `required-version` in `pyproject.toml` and a doctor version check, so laptop and CI cannot drift (T005 open question 1) | — | T005 | `pyproject.toml`, `scripts/doctor.sh` | todo |
| T024 | Web: one URL, one page — a decoded path that ends in a space (`/en/%20` serves the English home, `/en/%20?x=1` is 404) and repeated slashes collapsed by next-intl (`/en//a` → `/en/a`; check first whether Next's own 308 already covers it) get the localized 404 like control characters (T018 Security #1) | `ui` | T018 | `apps/web` | todo |

Parallel groups: {T003, T004} · {T010, T011, T012} — only one of T008 and T010 writes a migration at a time.

T003 ∥ T004 split of shared files (workflow "Working in parallel"): T003 owns `pyproject.toml`,
`uv.lock`, `apps/api/`, and `scripts/verify.sh` (its integration stage). T004 owns `package.json`,
`pnpm-lock.yaml`, `eslint.config.mjs`, `.prettierignore`, `.pre-commit-config.yaml` (adding `jsx`
back), `apps/web/` and `packages/ui/`. Both may need `.env.example` and `README.md`: each adds only
its own clearly separate section, and whichever merges second merges `main` in (no rebase). Neither touches `Makefile`
targets the other owns.

## Phase 1 — Walking skeleton

| ID | Task | Tags | Depends on | Status |
|---|---|---|---|---|
| T101 | Brain schema v0 + RLS + demo-salon seed | `schema` `security` | T009 | todo |
| T102 | Brain API and plain edit forms | `ui` | T101, T012 | todo |
| T103 | Snapshots: compile, publish, roll back | `schema` | T101 | todo |
| T104 | `LLMPort`: Claude adapter, fake, record/replay, `llm_calls`, cost cap | `ai` `owner` | T003 | todo |
| T105 | Conversation core v0 | `ai` `schema` | T103, T104 | todo |
| T106 | Tool framework v0: `take_message`, `handoff_to_human` | `ai` `security` | T105, T010 | todo |
| T107 | Chat playground | `ui` | T105, T012 | todo |
| T108 | Eval harness v0 and about 30 Hebrew salon cases | `ai` | T106 | todo |
| T109 | Skeleton demo and schema retro | `owner` | T107, T108 | todo |
| T110 | Optional: free-tier voice sanity check | `spike` `owner` | T105 | todo |

## Later phases

Phases 2–5 are sketched in the dev plan and get their rows here when each phase starts
(`plan-phase` skill).

## Done

| ID | Task | Merged |
|---|---|---|
| T001 | Repo tooling | 2026-11-27, pull request #2 |
| T002 | Local stack | 2026-11-28, pull request #3 |
| T004 | Web skeleton | 2026-11-28, pull request #6 |
| T003 | API skeleton | 2026-11-28, pull request #7 |
| T012 | Contract pipeline | 2026-11-28, pull request #10 |
| T014 | API database session | 2026-11-28, pull request #12 |
| T015 | Web edge cases | 2026-11-28, pull request #14 |
