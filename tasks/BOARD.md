# Task board

Live status of every task. Only the orchestrator edits the Status column.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why)
Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 0 — Foundation** · **In progress:** none · **Next up (owner picks):** T009 (tenant-isolation harness; T008 done), T010 (audit; migration), T046 (business web, Hebrew copy to the owner), T034 (runnable worker), T031 (sign-up, Hebrew copy to the owner), T047 (job tenant principal; migration)

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| GitHub repository, push `main` (first commit is made); made public 2026-11-28 so Actions runners are free | T005 (CI), pull requests | done 2026-11-27 |
| Anthropic API key in root `.env` as `ANTHROPIC_API_KEY`, and a monthly spend limit | T104 onward (Phase 1) | open |
| Product plan line 221 says "confirmed in ADR-006"; it is now ADR-016 (T011). Edit at the next product plan revision | product plan accuracy | open |

## Phase 0 — Foundation

| ID | Task | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|
| T001 | Repo tooling: uv + pnpm workspaces, Makefile, linters, type checkers, pre-commit, `.env.example` | — | — | root, `apps/*` config | done |
| T002 | Local stack: Supabase CLI project, `make up` with health output | — | T001 | `supabase/`, Makefile | done |
| T003 | API skeleton: app factory, settings from the root `.env`, `/health`, error envelope, correlation IDs, JSON logs, pydantic mypy plugin (split: DB session, module convention, boundary check → T014) | — | T002 | `apps/api` | done |
| T004 | Web skeleton: Next.js, Tailwind, shadcn/ui, next-intl, Hebrew RTL shell | `ui` | T001 | `apps/web`, `packages/ui` | done |
| T005 | CI: GitHub Actions runs `make verify` on pull requests; install gitleaks, `fetch-depth: 0`, prettier-check `.github/` (T001 review); `make setup` + `make up` is the first Linux run of `scripts/stack.sh` (T002); add `next build` to `make verify` (T004) | `owner` | T002, T003, T004 | `.github/` | done |
| T006 | Spike: RLS from FastAPI — auth context per transaction, DB role, pooling; update ADR-003 (now ADR-017); `DATABASE_URL` as the app role (split: stack access surface → T020) | `spike` `security` `schema` | T014 | `apps/api/identity`, `supabase/`, `docs/decisions` | done |
| T007 | Identity API: JWT verification against the local JWKS (ES256 only), `UserContext` from the verified JWT, `UserSessionDep` so user routes are served only through `identity.user_session_scope`, `GET /v1/me`; from T006: the API refuses to start when `DATABASE_URL` connects as a superuser or a BYPASSRLS role (S2) (split: web → T028, password recovery → T029) | `security` | T006 | `apps/api`, `tests/integration`, `packages/api-contracts` | done |
| T008 | Business workspace: businesses, members and roles, create-business flow with time zone, RLS; from T006: a statement timeout for user transactions (`set_config('statement_timeout', ..., true)` in the context statement), since `authenticated`'s 8 s role default does not apply after SET ROLE (S7); from T007 (S6): never authorize on `auth.jwt() ->> 'email'` or `phone` (local email confirmation is off, so anyone can sign up as any address; an invite matched by email could be taken over); from T030: a `statement_timeout` (57014) on a user route answers 503 `database_unavailable` | `schema` `security` | T007, T028 | `apps/api/identity`, `supabase/`, `apps/web` | done |
| T009 | Tenant-isolation harness with schema self-check; from T006: move the T006 auth-context tests onto real tenant tables, drop the `rls_probe` schema in a new migration, and assert `pg_db_role_setting` has no `aibos_api` row (S6); from T011: the `procrastinate` schema holds tables with no `business_id` column (the id is in the JSON `args`), so the self-check must neither mistake it for tenant data nor ignore it; from T007 (S7): assert every tenant table has `FORCE ROW LEVEL SECURITY` and is not owned by a login role, since an owner bypasses RLS without it ; from T019 (AC 8): assert the `procrastinate` schema's ACLs match T019's allowlist; from T008: `businesses` is the tenant root and has `id`, not `business_id`, so the self-check names it explicitly; the new `private` schema holds one `SECURITY DEFINER` function (`private.is_business_member`, ADR-019) that the function inventory must expect; the isolation cases in `tests/integration/test_businesses.py` may move here; the throwaway-database fixture's cluster check only detects role changes after the fact (T008 Security S4): prevent them | `security` | T008 | `tests/tenant-isolation` | todo |
| T010 | Audit module: append-only `audit_events`; from T008: `identity.businesses.create_business` makes its first audit call (business created, owner membership) | `schema` | T008 | `apps/api/audit`, `supabase/` | todo |
| T011 | Job queue: confirm library, worker, sample job, fake; update ADR-006 | `spike` | T014 | `apps/workers`, `apps/api` ports | done |
| T012 | Contract pipeline: OpenAPI export → generated TypeScript types, drift check | — | T003, T004 | `packages/api-contracts`, Makefile | done |
| T013 | E2E harness: Playwright; sign up → create business → Hebrew RTL dashboard; prettier-check `tests/`; from T015: language switch shows a visible focus ring on Tab; from T018: decide whether the Hebrew not-found page's Tab order (language switch, visually left, before Home, visually right) is acceptable in RTL; from T024: `/en//sign-in` redirects to `/en/sign-in`, `/en/sign-in%20` and `/en/sign-in%E2%80%A8` are the localized 404 (`lang` en), `//evil.example` is a 308 to `/evil.example` ending at the Hebrew 404 | `ui` | T008, T012, T031, T046 | `tests/e2e` | todo |
| T014 | API database session, `/health` DB check, `make verify` integration stage, module packages (split: import-boundary check → T016; from T003, its [B] criteria are in `tasks/T003-api-skeleton.md` "Split to T014") | — | T003 | `apps/api`, `scripts/verify.sh` | done |
| T015 | Web edge cases: `/%ZZ` → 500, Next's empty 404 page on proxy-skipped paths, locale switch keeps the query string, vitest timeZone warning | `ui` | T004 | `apps/web` | done |
| T016 | API import-boundary check: import-linter contracts (ADR-001) and their verify wiring; split from T014, criteria in `tasks/T014-api-db-session.md` "Split to T016" | — | T014 | `apps/api` config, `pyproject.toml`, `uv.lock`, `scripts/verify.sh` | done |
| T017 | Truthful error contract: declare `ErrorEnvelope` as every route's error response (drop FastAPI's default 422 `HTTPValidationError`), `generate_unique_id_function` for readable operation IDs, then `make contracts` (T012 Open question 1) | — | T012, T014 | `apps/api`, `packages/api-contracts` | done |
| T018 | Web follow-ups from T015: `/%00` (NUL) serves the Hebrew home with 200, decide 404; `global-not-found.tsx` imports `LOCALE_HEADER` from `proxy-paths.ts` instead of the literal | `ui` | T015 | `apps/web` | done |
| T019 | Job queue in the dev database (split from T011; split again: business scope → T033, runnable worker → T034): a migration that installs the pinned Procrastinate 3.12 `schema.sql` into schema `procrastinate`, with no grants to `anon`, `authenticated` or `PUBLIC`; **never grant the queue tables to `authenticated`** (no RLS, so any user context could reach every business's jobs). Enqueue under the app role goes outside the user transaction, through a narrow `SECURITY DEFINER` function (outside `public`, `search_path = ''` per `.claude/rules/database.md`, `business_id` from the claims, not an argument), or through a separate worker role; the API login role gets at most EXECUTE on that function. Explicit `GRANT EXECUTE` and schema `USAGE` for the role that runs jobs (T006 revokes PUBLIC EXECUTE). A narrow worker queue role per ADR-017. How pending migrations reach the shared local database without a reset (`CREATE INDEX CONCURRENTLY` cannot run in a transaction). `python -m aibos_workers` with startup checks, signal handling and graceful shutdown; `make worker` runs `sample.ping`; runbook line. `job_status()` stays ops-only. `BusinessScope` yields the scoped session handlers receive (T011 Code #11 / S5). Concurrency tests: two workers on one job, a hung handler (T011 QA #11). The brief restates product plan §9.1 for the owner; from T007 (S3, C5): the worker's queue pool on `DATABASE_URL` runs the same bypass-role check as the API engine (`bypass_refusal` on each new connection and at startup) | `schema` `security` | T011, T006 | `supabase/migrations`, `apps/workers`, `Makefile`, docs | done |
| T020 | Stack access surface: PostgREST off and `auto_expose_new_tables = false`, Studio and pg_meta off unless asked for, per-machine `auth.jwt_secret` and API keys generated locally (never committed), the `aibos_api` local password per-machine (owner Q5), `supabase_admin`'s default privileges in `public` (S3), `app.settings.jwt_secret` readable by every role (S10), `ALTER ROLE ... PASSWORD` written to the Postgres log by `log_statement=ddl` (S8); `stack.sh` health lines follow; needs an orchestrator-scheduled restart (from T002 via T006) | `security` | T006 | `supabase/config.jsonc`, `scripts/stack.sh`, `docs/references` | done |
| T021 | Secret scan fails on a shallow clone: the `secrets` stage (or a CI step) fails when `git rev-parse --is-shallow-repository` prints `true`, so a dropped `fetch-depth: 0` cannot turn the scan into a one-commit pass (T005 QA Q2) | — | T005 | Makefile `secrets` line or `.github/workflows/ci.yml` | done |
| T022 | Fix flaky `test_correlation_hostile_header_is_replaced_and_never_logged[abc\n]`: the random 32-hex request ID can contain `abc` (T005, run 46138544654 attempt 1) | — | T014 | `apps/api/tests` | done |
| T023 | Pin uv for laptops: `required-version` in `pyproject.toml` and a doctor version check, so laptop and CI cannot drift (T005 open question 1) | — | T005 | `pyproject.toml`, `scripts/doctor.sh` | todo |
| T024 | Web: one URL, one page — a decoded path that ends in a space (`/en/%20` serves the English home, `/en/%20?x=1` is 404) and repeated slashes collapsed by next-intl (`/en//a` → `/en/a`; check first whether Next's own 308 already covers it) get the localized 404 like control characters (T018 Security #1) | `ui` | T018 | `apps/web` | done |
| T025 | Job queue cleanups from T011 review: rename `aibos_api.core.db._KEEPALIVE_ARGS` to a public name (Code #7); keep the worker pool password as `SecretStr` via callable kwargs (S7); port-conformity tests check behaviour, not only types and docstrings (QA #9; the `unscoped` half is done by T033 AC 16); not in parallel with T047 or T048 (both edit `core/jobs` and `test_jobs.py`); from T019 (O1): make `_ROLE_QUERY` public in `core/db.py` and switch the queue pool's import to it | — | T011 | `apps/api/src/aibos_api/core`, `apps/api/tests` | todo |
| T026 | Worker import boundary: `root_packages = ["aibos_api", "aibos_workers"]` and a contract that `aibos_api` does not import `aibos_workers`, so the worker reaches modules only through their services (ADR-001; T016 Outcome) | — | T016 | root `pyproject.toml`, `apps/api/tests/test_import_boundaries.py` | todo |
| T027 | Enforce the overview §3 "(read)" and "(status)" qualifiers and `router.py` imported only by `app.py`: forbidden contracts with `as_packages = false` on the named files and a `protected` contract (T016 Outcome; needs brain, sources and snapshots to have real files, Phase 1) | — | T016 | root `pyproject.toml`, `apps/api/tests/test_import_boundaries.py` | todo |
| T028 | Identity web: sign-in and sign-out with email and password through Supabase Auth (`@supabase/ssr`), session refresh in the proxy, account page from `GET /v1/me` (split: sign-up → T031, minimum password length 8 → T020); from T015: the session refresh goes after the proxy's early returns, is safe to run twice, and is not the auth gate (pages and route handlers check the session on the server); from T018: any path-based decision in the proxy uses next-intl's decoded and sanitized form (or the rewrite target), never the raw `request.nextUrl.pathname` (`/%65n/orders` is served as `/en/orders`); draft criteria W1–W12 in `tasks/T007-identity.md` "Proposed split" | `security` `ui` | T007, T004 | `apps/web` | done |
| T029 | Password recovery (WS-1): forgot-password form, emailed link (local Mailpit), callback route handler, set-new-password page; the same answer whether or not the email exists; fix `auth.additional_redirect_urls` (`https://127.0.0.1:3000`); needs an orchestrator-scheduled stack restart | `security` `ui` | T028 | `apps/web`, `supabase/config.jsonc` | todo |
| T030 | Identity API resilience (T007 Build log): a database outage on a user route answers 503 `database_unavailable`, not 500 `internal_error`; decide whether known keys may be served past `KEY_LIFETIME_SECONDS` while Auth is down (today a key copy older than 5 minutes gives 503 for everyone until Auth is back); a test for the Q8 clock-skew message | `security` | T007 | `apps/api/src/aibos_api/modules/identity`, `core`, `apps/api/tests` | done |
| T031 | Sign-up (WS-1), split from T028: sign-up page and server action with email and password, reusing T028's form, actions and error mapping; messages for email taken and weak password; links between sign-in and sign-up; the form checks the 8-character minimum before calling Auth; draft criteria U1–U6 and draft keys in `tasks/T028-identity-web.md` "Proposed split"; the Hebrew copy goes to the owner | `security` `ui` | T028 | `apps/web` | todo |
| T032 | Scripted regression check for the `secrets` shallow guard (T021 QA 2, QA 3): make a `--depth 1` clone and a non-repository directory, assert `make secrets` exits non-zero and gitleaks did not run; wire it into `make verify` or `make test`, replacing T021's one-time command evidence | — | T021 | a new script under `scripts/` or `tests/`, one `make verify` stage line | todo |
| T035 | Evidence files are unedited command output: `docs/process/testing.md` and `definition_of_done.md` say evidence is trimmed by whole lines or `grep`, never rewritten (T022: test IDs in an evidence file were shortened by hand; the verifier caught it) | — | — | `docs/process` | todo |
| T036 | User-transaction deadline (T030 open question 2): a wall-clock bound on a user transaction, so a connection that goes silent mid-statement answers 503 `database_unavailable` within about 5 s, like `/health`'s 4 s check (today only TCP keepalive, about a minute, notices it; T008's `statement_timeout` is server-side and does not help on a silent network) | `security` | T030 | `apps/api/src/aibos_api/modules/identity`, `core/db.py`, `apps/api/tests` | todo |
| T037 | Re-decide the stale-key cap before hosted Auth (T030 Security S3): `KEY_MAX_STALE_SECONDS = 3600` was accepted only because Auth is on loopback before Phase 5; whoever holds a stolen key has a reason to cause the outage. Decide the hosted value, or turn stale-serving off, before the hosted JWKS goes live (M4 / Phase 5) | `security` | T030 | `apps/api/src/aibos_api/modules/identity/_jwt.py`, `apps/api/README.md` | todo |
| T038 | App-wide framing protection (T028 security note): `Content-Security-Policy: frame-ancestors 'none'` (and `X-Frame-Options: DENY`) on every web response, so the sign-in page cannot be framed; tested on the proxy's rewrite, `next`, redirect and early-return responses | `security` | T028 | `apps/web` (`next.config.ts` or the proxy) | todo |
| T039 | Stack hardening as `supabase_admin` (split from T020): S3 (`supabase_admin` default privileges in `public`), S10 (`app.settings.jwt_secret` readable by every role; on a fresh volume it holds the per-machine secret, so this is high priority), the `db` health line, T020 criteria 10 and 11 with 2 tests; working statements in commit c00e169 | `security` | T020 | `scripts/stack.sh`, `tests/integration` | done |
| T040 | Per-machine `postgres` password (T020 Q1, owner accepted the residual): CLI 3.4.0 health-checks as postgres/postgres; re-check on the next Supabase CLI upgrade or try `pg_hba`; cover `supabase_admin` and the service roles that also accept `postgres` from the host | `security` | T020 | `supabase/config.jsonc`, `scripts/stack.sh` | todo |
| T041 | `supabase_admin`'s grants to `anon`, `authenticated` and `service_role` in `graphql`, `graphql_public` and `supabase_functions`, on existing and future objects (default privileges), plus `supabase_functions.hooks` and `.migrations` writable by `authenticated` (T020 Q5, from a T006 note). `aibos_api` reaches all of them through `SET ROLE authenticated`, not only through PostgREST (T039 S1; owner decision 2026-11-28, "Residual + widen T041"). Revoke, with tests | `security` | T020, T039 | `scripts/stack.sh` or `supabase/migrations` | todo |
| T042 | `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused` reads the per-machine JWT secret instead of skipping, so the default-secret closure has an automated test | `security` | T020 | `tests/integration` | todo |
| T033 | Job business scope (split from T019): `BusinessScope` yields the `AsyncSession` handlers receive, in one transaction that begins with `apply_job_business` (owner decision 2026-11-28; T011 Code #11 / S5); draft criteria S1–S7 in `tasks/T019-queue-worker.md` | `security` | T019 | `apps/api/src/aibos_api/core/jobs`, `apps/workers/src`, tests | done |
| T034 | Runnable worker (split from T019): `python -m aibos_workers` with startup checks, signals and a bounded graceful shutdown, `make worker` running `sample.ping`, the runbook line, concurrency tests (two workers on one job, a hung handler; T011 QA #11); draft criteria W1–W10 in `tasks/T019-queue-worker.md`; from T033 (O4): build `business_scope(create_engine(settings))` in the process, pass the engine itself (not an `execution_options` copy), and add `aibos_workers/__main__.py` to the handler-import walker's root-path exemption | — | T019, T033 | `apps/workers`, Makefile `worker` target, `docs/runbooks/job-queue.md` | todo |
| T043 | Worker's own login (T019 owner Q2): the worker logs in with its own role, not `aibos_api`, removing the `aibos_api` → `aibos_queue` membership and with it ADR-018 Decision 3's residual (code running as `aibos_api` can read, write and forge jobs for any business); before M4 | `security` | T020, T034 | `scripts/stack.sh`, `supabase/migrations`, `apps/workers`, ADR | todo |
| T044 | API engine bypass check on `session_user` (T019 review S4): `refuse_bypass_role` in `core/db.py` tests `current_user`, so a superuser login with `?options=-c role=aibos_api` passes it; refuse `session_user <> current_user` too, as the queue pool does | `security` | T019 | `apps/api/src/aibos_api/core/db.py`, `apps/api/tests` | todo |
| T045 | Optional, defence in depth (T019 review S6): `procrastinate.aibos_enqueue_v1` refuses a task name with a `procrastinate.` prefix | `security` | T019 | `supabase/migrations`, tests | todo |
| T047 | Job tenant principal (from T033 Q1, owner 2026-11-28; ADR-017 Decision 8): a NOLOGIN job role reached with `set_config('role', ..., true)` inside `business_scope`; tenant policies `to <job role>` that read the job's business together with its marker (`aibos.job_xact`); tenant-isolation cases for a job of business A against B's rows. Must land before the first job that reads tenant data | `schema` `security` | T008, T033 | `apps/api/src/aibos_api/core/jobs`, `supabase/migrations`, tests | todo |
| T048 | Handler session misuse (T033 verifier probes): a handler that calls `session.commit()` and then raises keeps its row while the job ends `failed`; a wrapper session that refuses `commit`, `rollback` and `close` would close it. Also re-check the accepted ADR-018 Decision 5 residual (a handler that sets `aibos.job_business_id` itself) | `security` | T033 | `apps/api/src/aibos_api/core/jobs`, tests | todo |
| T049 | `test_ports_are_read_from_the_config` in `tests/integration` hard-codes the API port, so `make verify` fails on any probe stack whose ports differ (T039 verifier): read the port from the config | — | T039 | `tests/integration` | todo |
| T046 | Business workspace web (split from T008): create-business page with name, time zone and category (the five codes from T008, each with a localized label), the signed-in user's businesses list (WS-2), the business dashboard page from `GET /v1/businesses/{id}` in Hebrew RTL; draft criteria B1–B8, draft keys and owner questions W-Q1–W-Q3 (preselect `Asia/Jerusalem`? where sign-in lands? Hebrew wording, including the category labels) in `tasks/T008-businesses.md` "Proposed split"; the Hebrew copy goes to the owner. Not in parallel with T031, T024 or T038 (`apps/web`) | `ui` `security` | T008, T028 | `apps/web` | todo |
| T050 | Declare `tzdata` as a dependency of `aibos_api` (T008 review Q8): the time-zone check uses `zoneinfo.available_timezones()`, which reads the system database when `tzdata` is absent, so laptop and CI can accept different zone sets | — | T008 | `apps/api/pyproject.toml`, `uv.lock` | todo |
| T051 | Limit business creation per user (T008 Security S5): `POST /v1/businesses` has no per-user cap or rate limit, so one account can create unbounded workspaces; decide a cap (for example 10) or a rate limit, before M4 | `security` | T008 | `apps/api/src/aibos_api/modules/identity`, tests | todo |
| T054 | Web: dot segments are a second spelling (T024): `/en/%2e%2e/sign-in`, `/he/%2e%2e/sign-in` and `/%2e%2e/sign-in` give 200 Hebrew sign-in with no redirect, while `/en/x/../sign-in` gives 200 English; decide a redirect or the localized 404 for a decoded path with a `.`/`..` segment, with its own source reading of Next and next-intl, together with T028's "path checks use the decoded form" rule (also `/%65n/...`, and the raw-path 404 locale for `/%65n/sign-in%20` and `/EN/sign-in%20`, T024 security note 1); evidence in `tasks/evidence/T024/curl-*.txt` | `ui` | T024 | `apps/web` | todo |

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
| T105 | Conversation core v0; from T017: if it adds the first streaming (SSE) route, decide that route's error declaration. FastAPI puts the app-level `default` `ErrorEnvelope` under the route's own media type, so `apps/api/tests/test_openapi.py` fails it: declare the JSON error body explicitly and update the checker and `.claude/rules/api.md` (T017 Code #2) | `ai` `schema` | T103, T104 | todo |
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
| T005 | CI | 2026-11-28, pull request #13 |
| T018 | Web follow-ups from T015 | 2026-11-28, pull request #16 |
| T011 | Job queue spike | 2026-11-28, pull request #18 |
| T006 | Spike: RLS from FastAPI | 2026-11-28, pull request #19 |
| T016 | API import-boundary check | 2026-11-28, pull request #20 |
| T017 | Truthful error contract | 2026-11-28, pull request #21 |
| T007 | Identity API | 2026-11-28, pull request #23 |
| T021 | Secret scan fails on a shallow clone | 2026-11-28, pull request #25 |
| T022 | Flaky correlation-ID test | 2026-11-28, pull request #26 |
| T030 | Identity API resilience | 2026-11-28, pull request #27 |
| T028 | Identity web | 2026-11-28, pull request #28 |
| T020 | Stack access surface | 2026-11-28, pull request #29 |
| T019 | Job queue in the dev database | 2026-11-28, pull request #30 |
| T033 | Job business scope | 2026-11-28, pull request #33 |
| T039 | Stack hardening as `supabase_admin` | 2026-11-28, pull request #32 |
| T008 | Business workspace (migration and API) | 2026-11-28, pull request #34 |
