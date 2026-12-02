# Project Handoff

## Project Overview

AI Business OS is a Hebrew-first platform. A setup agent interviews a business owner and reads their
website and files to build an approved **Business Brain**. An AI **receptionist** then answers
customers from a published snapshot of it and performs typed actions such as booking. The first
vertical is salons. One owner builds it by directing AI agents.

Stack:
- **Web:** Next.js 16 App Router, TypeScript, Tailwind v4, shadcn/ui, next-intl (Hebrew RTL
  default, English at `/en`).
- **API:** FastAPI on Python 3.12 with uv, Pydantic v2, SQLAlchemy 2 async and psycopg 3.
- **Data:** local Supabase through the Supabase CLI, in Docker.
- **Workspaces:** pnpm for JS (`apps/web`, `packages/ui`, `packages/api-contracts`). uv for Python
  (`aibos_api` in `apps/api`, `aibos_workers` in `apps/workers`).

Scope lives in `docs/product/product_plan.md`, build order in `docs/plan/mvp_dev_plan.md`, and
every task's status in `tasks/BOARD.md`. This file points to those; it does not copy them.

## Current Status

Overall: IN_PROGRESS. Phase 0 (Foundation).

Done: T001–T012, T014–T024, T028, T030, T031, T033–T036, T039, T044, T047, T049, T050, T052,
T053, T063, T067, T068, T070, T076, T013 (#80), T029 (#81), T092 (#82), T073 (#83) and T075 (#84), all 2026-12-02. Lane A's 2026-12-01 batches merged T049 (#64, edea212), T047
(#65, f8d7ef5), T068 (#69, 919faf6), T070 (#71, 8ad9166) and T076 (#76).
`main` passes `make verify` with no SKIP stage: LLM replay runs since T104 (#73).

In flight: the batch of 2026-12-02 (orchestrator session "Phase 0 original tasks", lane A numbering) is done: T013, T029, T092; nothing of it is left running. Lane B (orchestrator session "Tasks 073-079"): T073 (#83) and T075 (#84) merged; nothing in flight, and `apps/web` and `tests/e2e` are free. Lane B merged T046 part A (#68, 1df4b09), T104 (#73, 1203121) and T072 (#77, f5a4852).

The shared DB carries every merged migration up to T047's three
(`20261201144440_job_role`, `…442_job_principal`, `…443_procrastinate_enqueue_task_prefix`, applied
in lane A's window, 2026-12-01). **Every checkout must bring `main` in before its next
`make verify` on the shared stack:** older code fails the exact-membership tests, since `aibos_api`
now has a third membership (`aibos_job`).

**Shared stack restarted 2026-12-02 with T029's config** (redirect allow-list `http://localhost:3000/**`).
A checkout without T029 must bring `main` in before `make up`, `make down` or `make verify`: an old
`make up` with a container stopped puts the old list back.

Phase 0 exit path: every row of the dev plan's Phase 0 table is done since 2026-12-02 (T013 #80, T029 #81,
T092 #82); the `phase-demo` skill checks the exit criteria, when the owner says go. T046 was split on 2026-12-01 (owner): part A merged as #68, part B
is T072 (create-business page), part C is T073 (app-shell sidebar). The Hebrew for all three is
owner-approved (38 strings plus `Dashboard.errorTitle`; barbershop = מספרת גברים).

**Plan change, 2026-12-01 (owner):** the MVP's customer channel is WhatsApp, not voice. Product plan
v1.2, dev plan v1.1, ADR-021 and `docs/references/whatsapp-cloud-api.md` say what changed: M3 is now
the Pilot and M4 Voice (Phases 4 and 5); T110 is dropped; T101, T105 and T106 carry channel-neutral
notes; Phase 3 gains T314–T319. No code changed. Open owner question on the board: keep the web chat
link (T308) beside WhatsApp?

Last updated: 2026-12-02, after T013 (#80), T029 (#81), T092 (#82), T073 (#83) and T075 (#84); earlier, 2026-12-01, lane B's T072 (#77); earlier T076 (#76), T104 (#73), T046
part A (#68) and the WhatsApp-first plan change (#75).

## Current Work

Two orchestrator chats may now run at the same time (owner request, 2026-11-29). Each runs its
own **lane** of task sessions under workflow.md "One orchestrator, several task sessions": it
starts the sessions, verifies, merges and cleans up its own tasks only.

**Lane A — second batch of 2026-12-01 (owner's pick):** done: T068 (#69), T070 (#71) and T076
(#76). Nothing in flight; the owner picks the next batch (`core/jobs` is free: T025 may start). Lane A's new rows
start at T090 (T072–T089 are lane B's). First batch: T049 (#64) and T047 (#65). The migration slot passed to
lane B (T104's `llm_calls`) after T047's window.
File split: T047 owns `core/jobs`, `supabase/migrations`, `tests/tenant-isolation`, `tests/support`;
T049 owns `tests/integration` and `apps/api/tests`. T053 merged earlier as #54.

**Lane B — the second chat, batch of 2026-12-01:** T046 part A merged (#68). T104 (`LLMPort`,
owner yes 2026-12-01) merged (#73); lane B applied `20261201165423_llm_calls.sql` to the shared DB in
its window (zero-skip tenant-isolation, 234 passed), and the migration slot is free. T072 (create-business
page) merged (#77). Batch of 2026-12-02 (owner's pick: T073 and T075): T073 (#83) and T075 (#84)
merged. T077, T078 and T079 were not picked and have no brief. Lane B's rows: T072–T075 and T077–T086 used;
lane A's from T090.

Not now: T025 and T049 (`core/jobs`, free now that T053 merged; check them against lane B's files), T047 (migration; the slot is free since T010), T041 (if it takes the
migration route; `tests/integration` overlaps).

**Rules between the two lanes:**
- `tasks/BOARD.md` and `HANDOFF.md`: each lane edits only its own tasks' rows and lines, by a
  docs pull request from its own worktree, after `git merge origin/main`. Never rewrite the other
  lane's rows.
- Migrations: one at a time. T010's window is closed; the slot is free, and the next migration task
  takes it with the owner's pick.
- **Merge window:** before applying a migration to the shared DB, Lane B tells every running task
  session (T053's included; `ListAgents` shows them) to hold shared-stack runs, waits for each to
  confirm, runs the T052 window steps (Completed, T052), merges, then sends "window closed" and
  tells each session to `git merge origin/main` before its next `make verify`.
- `main` is protected: whoever merges second merges `origin/main` into its branch and waits for a
  fresh green CI run. Regenerate `packages/api-contracts` if a route changed.
- Nobody works in the main checkout (`/Users/giladmeidan/ai_recepcionist`); it stays on `main`.
  Orchestrator `docs/…` branches get their own worktree too.
- A worktree has no `.env` until `make up` runs in it; `make verify` fails at `integration` without
  it. Use Node 24 (`nvm use`) for `make verify` and commits.

The T009 task session could not be archived earlier (the app kept it as in use); archive it from
the sidebar. Its worktree and branch are already removed.

## Completed

- [x] Product plan v1.1, dev plan, ADRs 001–015, architecture, references, agents, skills, rules.
- [x] T001 repo tooling, pull request #2. One gate, `make verify`.
- [x] T002 local stack, pull request #3. `make up`, `make status` and `make down`; writes the
  Supabase keys and `DATABASE_URL` into the root `.env`.
- [x] T004 web skeleton, pull request #6. Hebrew RTL shell, localized error, loading and not-found
  states, with Hebrew wording approved by the owner.
- [x] T003 API skeleton, pull request #7: app factory, settings, `/health`, the error envelope,
  request IDs and JSON logs.
- [x] T005 CI, pull request #13. `.github/workflows/ci.yml` runs `make setup`, `make up` and
  `make verify` on every pull request to `main` and on `workflow_dispatch` (no push runs).
  - `make verify` ends with a `build` stage (`next build`).
  - The repository is public, so standard runners are free, and the account has no payment
    method. A run takes about 2 to 2.5 minutes.
  - The Ship gate is now "CI green on the pull request".
- [x] T018 web follow-ups, pull request #16. A URL whose path decodes to a control character
  (`/%00`, `/%0A`, `/a%09b`, DEL, C1) gets the localized not-found page (404, right `lang` and
  `dir`) instead of the home page with 200 or a different page. `global-not-found.tsx` reads the
  locale header through `LOCALE_HEADER`. Still open: trailing-space and repeated-slash aliasing
  (T024).
- [x] T006 RLS spike, pull request #19. The API logs in as `aibos_api`, which has no bypass.
  `identity.user_session_scope` runs each transaction as the caller, about +0.6 ms per
  transaction.
  - A path without the context gets "permission denied", and nothing leaks across a pooled
    connection.
  - Three migrations; ADR-017 supersedes ADR-003.
  - The stack-config items split to T020. The worker and anonymous principals are deferred, with
    their shape recorded in the ADR.
- [x] T017 truthful error contract, pull request #21. The spec declares `ErrorEnvelope` as every
  route's `default` response, so FastAPI's 422 `HTTPValidationError` can't appear. Operation IDs
  are handler names (`operations["health"]`). A duplicate ID fails `make contracts`.
  `test_openapi.py` checks every operation. SSE routes still need an error declaration; that is
  a note on T105.
- [x] T016 import-boundary check, pull request #20. `make imports`, a `make verify` stage between
  typecheck and test, runs import-linter contracts derived from the overview §3 table (17 since T023:
  the worker, `aibos_workers`, is analysed too, and `aibos_api` never imports it). A
  cross-module import the table doesn't allow ends the gate with `RESULT: fail at imports`.
  `test_import_boundaries.py` fails if the contracts, the table and the module folders drift
  apart.
- [x] T011 job queue spike, pull request #18. Procrastinate 3.12 is confirmed behind
  `JobQueuePort` (ADR-016 supersedes ADR-006). The port, the in-memory fake and the adapter are
  in `aibos_api.core.jobs`, and `sample.ping` is in `apps/workers`.
  - Every job carries a required `business_id`. It is checked when the job is enqueued and again
    before it runs, inside a `BusinessScope` seam that is a no-op until T019.
  - Integration tests install the library schema into a throwaway `aibos_jobs_test_<hex>` schema
    and drop it afterwards.
  - There is no persistent queue schema and no runnable worker yet (T019, after T006).
- [x] T012 contract pipeline, pull request #10. `packages/api-contracts` holds `openapi.json` and
  `src/schema.ts` generated from the API. `make contracts` regenerates them, and the
  `contract-check` stage fails on drift.
- [x] T014 API database session, pull request #12: one async engine, and `session_scope` and
  `SessionDep` (which commits before the response). `/health` checks the database and returns
  503 `database_unavailable` within about 4 s. The `integration` stage needs `make up`. The 12
  module packages exist, empty, under `aibos_api.modules`.
- [x] T015 web edge cases, pull request #14:
  - Malformed and proxy-skipped paths get the localized 404.
  - The language switch keeps the query string.
  - Web tests fail on any next-intl warning.
- [x] Branch protection on `main`, turned on right after T005 merged (owner yes, 2026-11-28). It
  requires the `verify` check from GitHub Actions on an up-to-date branch, and applies to admins.
  The rule is in workflow.md "Git rules". T005 AC 14, the dispatch run on `main` at 52313e4, is
  green: https://github.com/giladmeidan/ai_recepcionist/actions/runs/46140545484.
- [x] T021 shallow-clone secret-scan guard, pull request #25. `make secrets` now fails closed on a
  shallow clone (fix: `git fetch --unshallow`, or keep `fetch-depth: 0` in CI). It also fails when
  it cannot confirm a full history (not a repository, git failed, or git older than 2.15), so the
  gitleaks scan can no longer pass on one commit. A scripted check of the guard is T032.
- [x] T022 flaky correlation-ID test, pull request #26. The hostile-header test no longer searches
  for a needle that a random 32-hex ID could contain. Hex-only pieces must not equal a whole log
  string. A forced-`abc` test guards the old flake. Pattern for log-leak tests: assert up front that
  every substring needle has a non-hex character.
- [x] T030 identity API resilience, pull request #27. A database outage on a user route answers
  503 `database_unavailable` (`core.db.is_database_unavailable`; 42501 stays 500). While Auth is down,
  a known signing key is served stale for up to 1 hour, never an unknown `kid`, so a revocation can
  take up to 60 minutes to reach the API during that outage. That is re-decided before hosted Auth
  (T037). A `statement_timeout` on a user route is also a 503 (note for T008).
- [x] T028 identity web, pull request #28. Sign-in and sign-out with email and password (Supabase
  Auth through `@supabase/ssr`, server only, `HttpOnly` cookie) in `he` and `en`, and an account page
  from `GET /v1/me`. The proxy refreshes the session after its early returns. Pages decide on the
  server with `getClaims()` plus ES256-with-`kid`. Auth calls have a 3 s timeout and a 4 s deadline.
  `next` accepts only plain local paths: an open redirect through `/.//evil.example` in Hebrew was the
  review's blocker. Sign-up is T031. Make test users with SQL as `psql -U postgres` in the db
  container, with a unique prefix, and delete them afterwards.
- [x] T020 stack access surface, pull request #29. The shared stack runs the T020 config since
  2026-11-28. The restart was `make down`, then `make up` from the T020 worktree, with no wipe.
  - Per-machine JWT secret, signing key, API keys and `aibos_api` password live in
    `~/.config/aibos/stack-ai_recepcionist.env` and `-signing-keys.json`. Only `make up` makes them,
    never overwriting.
  - PostgREST, Studio, pg_meta and Storage's S3 protocol are off. The minimum password length is 8.
  - Never start the stack with a bare `supabase start`. Use `make up`, because `env()` needs the
    per-machine values.
  - A pre-T020 checkout's `make up` with a container stopped puts the old config back (the demo
    key trusted, PostgREST on).
  - Residual (owner accepted): `postgres`, `supabase_admin` and the service roles still accept
    `postgres` from the host. T020 closes the HTTP paths, not local processes. Docker's ports are
    localhost-only (T040).
  - S10 is still open (T039, high priority).
- [x] T019 job queue in the dev database, pull request #30. Procrastinate 3.12 is in schema
  `procrastinate`, applied to the shared DB.
  - The NOLOGIN `aibos_queue` role runs jobs. `aibos_api` can only call
    `procrastinate.aibos_enqueue_v1`, and `aibos_api` is now a member of `aibos_queue` (ADR-018).
  - The job's business is in the transaction-local `aibos.job_business_id`, trusted only with this
    transaction's marker.
  - The worker pool checks for a bypass role on every connection, then switches to `SET ROLE
    aibos_queue`. That is the one guard-test exemption, which the owner approved.
  - The runnable worker came with T034 (see its entry below).
  - Tests that need the real queue schema skip locally when it is absent, and fail in CI and under
    `REQUIRE_QUEUE_SCHEMA=1`.
  - A test never grants anything to `aibos_api` on the shared stack, because roles are
    cluster-wide. Use throwaway, uniquely named roles.
  - See ADR-018 and `docs/runbooks/job-queue.md`.
- [x] T033 job business scope, pull request #33. A job handler reaches the database only through
  `JobContext.session` from `business_scope(engine)` (`aibos_api.core.jobs.business`): one
  transaction that refuses a switched role, starts with `apply_job_business`, refuses to commit an
  aborted transaction, commits on return and rolls back on raise.
  - `run_worker` and `worker.run` have no scope default; `unscoped` lives only in `fake.py`.
  - A static walker (`apps/workers/tests/test_handler_imports.py`) keeps handler modules away from
    `core.db`, identity, session makers and dynamic imports. `test_user_routes.py`'s `UserContext`
    scan also covers `apps/workers/src`; its session scan (`business_scope(` outside
    `core/jobs/business.py`) covers `apps/api/src` only (checked in T034).
  - A job has its business but no RLS principal, so it fails closed on tenant tables until T047.
- [x] T039 stack hardening as `supabase_admin`, pull request #32. No database role can read a JWT
  secret from SQL any more: `make up` resets `app.settings.jwt_secret` and revokes
  `supabase_admin`'s default grants in `public` to anon, authenticated and service_role. It does
  this over the container socket as `supabase_admin`, only when `db` is the only failing health
  line.
  - `make status` has a `db` line. `make status` only reports; `make up` fixes.
  - The shared stack was hardened live with the Apply plan on 2026-11-28, with no restart.
  - A new volume (a new machine, CI, a wipe) is hardened by its first `make up`, which prints
    `note  hardened the database: …`. On a volume created after T020, restart the API and the
    worker after that first `make up`, because pooled sessions keep the old setting until they
    reconnect.
  - Residuals (`docs/references/supabase-local.md`): PUBLIC EXECUTE on functions that
    `supabase_admin` creates. `supabase_admin`'s defaults in `graphql`, `graphql_public` and
    `supabase_functions` are reachable through `SET ROLE authenticated`; they are T041 (widened).
- [x] T008 business workspace, migration and API, pull request #34 (web split to T046). Tables
  `public.businesses` (name, IANA `time_zone`, `category` in `hair_salon`, `barbershop`,
  `nail_studio`, `beauty_salon`, `other`; owner decision) and `public.business_members` (roles
  owner, administrator, operator, viewer), with RLS forced and SELECT and INSERT for
  `authenticated` only.
  - Routes: `POST /v1/businesses`, `GET /v1/businesses` and `GET /v1/businesses/{id}`.
    `require_role` gives 404 to a non-member and 403 `forbidden` to a member without an allowed
    role.
  - One `SECURITY DEFINER` function, `private.is_business_member`, cuts a 42P17 policy cycle. It
    reads claims through `pg_catalog` only, because calling `auth.uid()` inside a definer let a
    planted `pg_temp` type run as `postgres` (the review blocker). See ADR-019 and the rule in
    `.claude/rules/database.md`.
  - User transactions have an 8 s `statement_timeout` again; 57014 answers 503.
  - Migration tests run on a throwaway database (`t008_*`); `real` cases need
    `REQUIRE_BUSINESS_SCHEMA=1` or CI to fail instead of skip.
- [x] T024 one URL, one page, pull request #35. A URL that ends in a space (`/en/sign-in%20`,
  with or without trailing slashes) or contains U+2028/U+2029 anywhere gets the localized 404:
  next-intl's `new URL(...)` strips a trailing space and its `(.*)` stops at a line terminator, so
  those spellings served a page under a second URL. Repeated slashes and backslashes already get
  Next's own 308 (measured, no code). Dot segments are T054.
- [x] T044 API engine bypass check on `session_user`, pull request #37. The engine's connect
  guard refuses a login whose `session_user` differs from `current_user` (a role option in
  `DATABASE_URL`, `PGOPTIONS` or a role setting), before the bypass-role check. The queue pool had
  this since T019; sharing one check, plus ADMIN OPTION on a bypass role, is T055.
- [x] T034 runnable worker, pull request #38 (shutdown and concurrency split to T053).
  `python -m aibos_workers` checks at startup that Postgres answers, that its login cannot bypass
  RLS and that the queue is installed (one line each, exit 1, no secret). It builds
  `open_business_scope(settings)` and stops on SIGINT/SIGTERM with exit 0 (20 s bound,
  concurrency 1).
  - `make worker` enqueues and runs one `sample.ping` for `DEV_SAMPLE_BUSINESS_ID` until Ctrl-C.
    Each run leaves one `succeeded` row in the shared `procrastinate` schema (accepted).
  - The shutdown bound is wired and spy-tested, **not yet shown against a hung handler** (T053).
  - Guards only tightened: `EXEMPT` is still `{"worker.py"}`. `apps/workers/tests/test_entrypoint.py`
    limits `open_business_scope` to `worker.py`, and `__main__.py` must stay one call.
- [x] T009 tenant-isolation harness (Part A), pull request #39 (Part B split to T052). `make
  verify` runs a real `tenant-isolation` stage (107 tests, about 19 s, zero skips). It fails when a
  business-data table breaks the tenant rules, when anything in our schemas or the Supabase-managed
  ones is unaccounted for (queue tables and T019's ACL allowlist included), or when user B reaches
  business A's rows through the API's database path or a route.
  - **A task that adds a tenant table must register it in `REGISTRY` in
    `tests/tenant-isolation/conftest.py`**, or `make verify` goes red (T010, T047, T101).
  - Residual: `authenticated` can choose `businesses.id` on insert, so a duplicate id gives 23505,
    an existence oracle. It is pinned by a test that goes red when T057 closes it.
  - On the laptop, run it with `CI` unset: under `CI=true` the `real` self-check fails while other
    worktrees' `aibos_jobs_test_*` schemas are live (by design; T059 looks into them).
  - Run it alone with `make tenant-isolation` (T023).
- [x] T050 tzdata declared, pull request #36. Business time-zone names are checked against the
  declared `tzdata` package's own `zones` list (`known_time_zones()` in
  `modules/identity/businesses.py`), never `zoneinfo.available_timezones()`, which adds the
  machine's zone files. `ZoneInfo()` rules still come from the system `TZPATH` first; a
  tzdata-backed loader is T061, before scheduling code.
- [x] T023 tooling and gate hardening, pull request #47.
  - `make doctor` fails unless uv is exactly the version pinned in `pyproject.toml`
    (`required-version`, the same as CI's `0.12.16`). Do not `brew upgrade uv` until a task bumps
    the pin in `pyproject.toml` and `ci.yml` together.
  - `make secrets-guard`, a `make verify` stage that runs before `secrets`, proves the
    shallow-clone guard still fails closed (shallow clone, not a repository, git that cannot answer).
  - `make imports` analyses the worker; `aibos_api` must not import `aibos_workers`.
  - `make tenant-isolation` runs that stage alone. Follow-ups are row T064.
- [x] T031 sign-up, pull request #49. An owner signs up in Hebrew or English at `/sign-up` and lands
  signed in on the account page. Messages for a taken email, the 8-character minimum and the
  72-byte maximum (checked in bytes before Auth is called). Links between sign-in, sign-up and home.
  Per-client Auth rate limit before hosting is row T065.
- [x] T052 drop `rls_probe`, fixture hardening and the `businesses.id` oracle, pull request #51
  (with T057). `rls_probe` is gone. `businesses.id` defaults to `gen_random_uuid()`, `authenticated`'s
  INSERT grant is column-level without `id`, and the API reads the id back with `RETURNING`; naming
  an id gives 42501 whether or not it exists.
  - The throwaway-database fixture is `tests/support/throwaway_db.py`. Before it creates a database it
    refuses cluster-wide statements outside `CLUSTER_WIDE_PINS`, so a migration that creates or alters
    a role (T047) pins its file by name and SHA-256. The window gate is
    `tests/support/migration_window.py`.
  - Merge window pattern: the orchestrator holds other sessions' shared-stack runs, applies the
    migration, runs the `REQUIRE_*` zero-skip suite (export `JWT_SECRET` from
    `~/.config/aibos/stack-ai_recepcionist.env`, never printed), runs `make verify`, merges, then
    tells sessions to bring `main` in.
- [x] T053 worker shutdown, concurrency and runtime failure, pull request #54. Proven with real
  processes and signals: one signal finishes the running job; at the 20 s bound it is cancelled
  and rolled back; a second Ctrl-C keeps the wait then exits 130; a second SIGTERM or SIGKILL
  leaves the job `doing` (nothing retries it yet: row T066). Two workers never run one job twice.
  - A failure while the worker runs (a side task, the database gone, a login refused at its next
    new connection) exits 1 with one line, never "stopped, exit 0".
  - The worker's library log lines carry an exception's class name and `task[id]`, never exception
    text, a traceback or job arguments (`LibraryRecordPolicy`).
  - The preflight hangs up a silent server at the 8 s bound. `tests/integration/test_worker_process.py`
    takes about 50 s (38 tests).
- [x] T063 design tokens and app shell, pull request #56. The dark V1 palette (shadcn names plus
  `subtle-foreground`, `primary-hover`, `accent-*`, `warning`, `info`), radii, IBM Plex Sans Hebrew /
  Sans / Mono through `next/font/google`, the global 2 px emerald focus rule, and restyled `Button`,
  `Input`, `Label` live in `packages/ui`. Every existing screen picks them up with no copy change;
  T031's form notes U3, U4, U6, U7 are fixed (error next to its field, focus to the first field on a
  non-field error). T046 builds on it and adds `Card` and the sidebar (board note). Test users left
  in local Auth: `t063-ux-review1@example.com`, `t063-verify-1@example.com`.
- [x] T010 audit module, pull request #58. Append-only `public.audit_events`: RLS forced, SELECT for
  members, a five-column INSERT grant (`id`, `actor_user_id`, `created_at` are server-made), no
  UPDATE, DELETE or TRUNCATE grant, `on delete cascade` from `businesses` (owner, revisit at M4).
  `aibos_api.modules.audit.record(session, ...)` is the one writer; `create_business` writes
  `business.created` and `business_member.added` in the same transaction. Identity may import audit
  (overview §3). Self-check rule T4r is a literal map of tables allowed column grants
  (`COLUMN_GRANT_TABLES`: `businesses`, `audit_events`).
  - Window (Lane B, 2026-11-29): applied `20261129165422_audit_events.sql`; the zero-skip run passed,
    but plain `make verify` then failed: the registry's `absent_on={"real"}` tolerance means "must
    be absent". Fixed on the branch before merge (2d96155). Rule in `.claude/rules/database.md`.
- [x] T047 job tenant security (with T045, T048), pull request #65 (ADR-020). Jobs have a tenant
  principal: the NOLOGIN role `aibos_job` (granted to `aibos_api` with SET only), switched to per
  transaction inside `business_scope`; `private.job_business_id()` returns the job's business only
  with this transaction's marker (`aibos.job_xact`). Grants today: SELECT on its own `businesses` row,
  and USAGE on `procrastinate` with EXECUTE on `aibos_enqueue_v1` (Q5). No audit events from jobs.
  - A handler's session refuses `commit`, `rollback` and `close`; an end-of-attempt check fails and
    rolls back a job that leaves its role, business, marker or transaction changed. It does not catch
    a handler that tampers and restores (accepted residual until T043, ADR-020 Decision 6).
  - `aibos_enqueue_v1` refuses a `procrastinate.`-prefixed task name (T045).
  - The role file is pinned in `CLUSTER_WIDE_PINS` and `PINNED_ROLES`; the fixture tests it under
    throwaway names until the role exists (mode B). Cleanup drops only a run's own names.
  - T076 (#76): `business_scope` requires `job_role` (keyword-only, no default; `None` is a
    `ValueError`), so no handler transaction runs as the login. The queue tests run as a throwaway
    `t047j_` job role (`create_job_role` / `drop_job_role` / `job_grants_sql` in
    `tests/integration/test_job_queue.py`, `SchemaPool(job_role=...)`).
- [x] T076 job principal everywhere, pull request #76. `business_scope`'s `job_role=None` mode is
  deleted: `job_role` is required, so every handler transaction runs as the job role and gets the
  end-of-attempt check. ADR-020 Decisions 4 and 5 amended.
- [x] T070 queue retry clock, pull request #71. A retry with no wait is stamped 1970-01-01, so a
  drained worker retries it at once whatever the Docker VM clock says; the adapter takes an injected
  `clock=` for waited retries. T049's `queue clock skew` guard and `test_queue_clock.py` are removed.
  A Procrastinate upgrade must re-check that the fetch still orders by `priority, id` (runbook §2
  step 7, pinned by a test).
- [x] T068 server-side bounds behind the user-transaction deadline, pull request #69. The context
  statement now also sets, transaction-local, `statement_timeout` 3 s (was 8 s; under the 4 s client
  deadline) and `idle_in_transaction_session_timeout` 5 s (`modules/identity/_auth_context.py`).
  - A single slow statement answers 503 at about 3.0 s and its pooled connection is kept (same
    backend, clean context); before, the 4 s cancel cost a cancel connection and a discarded one.
  - A backend whose client gave up at the deadline is ended by the server and frees its locks about
    5.1 s after its last statement (measured on a frozen connection); before, until TCP keepalive.
  - Limit: Postgres resets transaction-local settings at a statement error, so a backend left in an
    aborted transaction holds no lock but keeps a connection slot until keepalive (T090). A 57014
    inside `enqueue` would answer 500, not 503 (T091).
  - New tests must keep statements under 3 s in user transactions; T036's healthy-network tests now
    run two shorter sleeps.
- [x] T049 shared-stack test reliability (with T059, T062), pull request #64. The port test reads
  the API port from the config. Each run tags its `aibos_jobs_test_*` schemas and drops its own at
  teardown, including after a Ctrl-C (7 of 7 interrupted runs left none); a SIGKILL or second Ctrl-C
  still leaks, and interrupted runs leave their `t019q_`/`t019l_` roles (T071). The T062 retry flake
  was a clock skew (adapter stamps no-wait retries with laptop time minus 5 s; a Docker VM clock
  behind that never fetches them): fixed in T070 (no-wait retries stamped at the epoch; the
  guard removed). `FreezableProxy.freeze()` waits until quiescent. `install_queue_schema`,
  `maintenance_queue_schema` and `SchemaPool` take a `run_tag` argument.
- [x] T036 user-transaction deadline, pull request #60. Every user transaction (`UserSessionDep`)
  ends within about 4.5 s: `core.db.transaction_deadline` cancels at 4 s, then again every 0.25 s
  until the block exits (psycopg closes the connection on the second interrupt). A silent database
  answers 503 `database_unavailable` in 4.03–4.50 s, measured through `FreezableProxy` on a real
  frozen connection; the old code took 14.5 s or hit the 25 s test stop. A connection interrupted
  in a driver wait is invalidated, never pooled with a user's context; one that expires outside a
  statement on a healthy network is rolled back and reused clean (tested). `TransactionDeadlineExceeded`
  maps to 503; a bare `TimeoutError` does not. psycopg's `query cancellation failed` warning is
  filtered so it names no host. Follow-ups: T068 (server-side bounds), T069 (ambiguous commit), a
  note on T049. A deadline during COMMIT leaves the outcome unknown until T069.
- [x] T067 `make start`, pull request #62 (owner request): `make up`, then the API on 8010 and the web dev server on
  3000 in one terminal; Ctrl-C stops both, the stack keeps running (`scripts/start.sh`).
- [x] T046 business workspace web, part A, pull request #68 (lane B). Sign-in and sign-up with no
  `next` land on `/businesses`; the list (empty, list, error states) and `/businesses/<id>`, a
  read-only overview (time zone, category, role). Another user's id, a random UUID and a malformed
  id give the same 404. Shared `Card` in `packages/ui`. Until T072 the empty state has no create
  button (make a business with `POST /v1/businesses`); until T073 no sidebar and no way back from a
  dashboard (owner accepted). Never put a `loading.tsx` or `<Suspense>` above `[id]`: every 404
  becomes 200 (`route-boundaries.test.ts`). Follow-ups T072–T075.
- [x] T072 create-business page, pull request #77 (lane B). `/businesses/new` creates a business
  (name; time zone with `Asia/Jerusalem` preselected and `UTC` offered; one of five categories)
  through a server action that checks the session first and every input again with the API's
  rules, then lands on the new dashboard. The list has a "יצירת עסק חדש" button in its empty and
  list states. The Phase 0 journey sign up → create business → dashboard now works by hand; T013
  automates it. No way back from the create page until T073; double submits are stopped only by the
  disabled button until T069's idempotency key (the form must send it then). Never add
  `serverActions.allowedOrigins`. Follow-ups T077–T079.
- [x] T104 `LLMPort`, pull request #73 (lane B). Every model call goes through
  `aibos_api.modules.llm`: Claude adapter (Haiku 5.5 price table only; any other model is refused
  before sending), scripted fake, record/replay over the SDK's `http_client` (4 cassettes recorded
  once with `claude-haiku-5-5`, $0.0001731), a $1 per-process budget (`LLM_RUN_BUDGET_USD`), one
  JSON `llm call` log line per call with no content, and `public.llm_calls` (member-insertable,
  RLS) through a database sink. A cancelled call settles its full reservation and records
  `cancelled`. Nothing calls the port yet: T105 is the first caller (T082 wires it); T080 must land
  before any public chat. `anthropic` brings `httpx2`: Starlette's TestClient returns
  `httpx2.Response`, and `core/logs.py` drops SDK and HTTP-client records below WARNING at the
  handler (also with `ANTHROPIC_LOG=debug`). Follow-ups T080–T085.
- [x] T013 E2E harness, pull request #80 (2026-12-02). `make e2e` builds the web app, starts its
  own API, web, a second web and a 503 stub on free ports, and runs 13 Playwright Chromium tests:
  the journey sign up → create business → Hebrew RTL dashboard, the create error round trip (503
  keeps name, zone and category), focus ring and 404 Tab order, and the T024 URL cases. It creates
  and deletes its own `e2e-…@example.com` users (a killed run's users go at the next run's one-hour
  sweep). Not a `make verify` stage; CI runs it in the `verify` job after `make verify` (the job is
  about 11 min now). `make setup` installs Chromium. One `make e2e` per worktree at a time (it
  shares `apps/web/.next` with `make build`). DoD `ui` now asks for `make e2e`. Follow-ups T093, T094.
- [x] T029 password recovery, part A, pull request #81 (2026-12-02). `/forgot-password` (he, en) sends a
  recovery email to local Mailpit with the same answer, cookies and time (at least 1.5 s) whether or not
  the account exists. The link returns to the page's own origin with a flow id; there is no `next`.
  The allow-list is exactly `http://localhost:3000/**`: a wildcard in the host or port would let a
  recovery code go to another host (the review's major; a test guards it). Part B is
  T092. Follow-up T095.
- [x] T092 password recovery, part B, pull request #82 (2026-12-02). The emailed link opens
  `/auth/recovery` (PKCE exchange, `GET` only), then `/reset-password`: only a recovery session less than
  an hour old may use it, and the form is refused when the signed-in account is not the one it was shown
  for (two links in two tabs). Saving ends the account's other sessions. Sign-in links to the flow, and
  `make e2e` runs the whole loop through Mailpit (20 tests).
  - **The link works for 5 minutes from the request** (an Auth limit with no CLI setting; the page says so).
    **T095 must land before any real owner uses recovery.**
  - A change to the proxy or to the session cookie names must keep `isRecoveryCallbackPath`,
    `createExchangeClient` and `requireRecoverySession` working.
  - The screens have no canvas design; the owner reviews the look (`tasks/evidence/T092/verifier/shots/`).
- [x] T073 app-shell sidebar, pull request #83 (lane B, 2026-12-02). A business's dashboard has the design's
  232 px sidebar (product, business name and category, "סקירה", "כל העסקים", language switch), stacked above
  the page on a phone. The create page and the dashboard's error state have a "כל העסקים" link.
  - The root layout has no header any more. **A new page puts `HeaderFrame` or `AppSidebar` around itself**, or
    `frames.test.ts` goes red. `businesses/new/` and `reset-password/` do it in `page.tsx`, because
    `route-boundaries.test.ts` allows no layout there.
  - "סקירה" is a plain anchor on purpose: a client-side link to the same page does not run the layout again, so
    an error would show inside the sidebar. T102 decides this for a second page under `[id]/`.
  - Not tried: a screen reader, and browsers other than Chromium.
- [x] T075 account and sign-out in the frame, pull request #84 (lane B, 2026-12-02). Every signed-in page, error
  states included, has "החשבון שלי" and "התנתקות": in the sidebar on a business's dashboard, in the header
  elsewhere. `/account` has a way back to the list. The language switch keeps the create form's three values.
  - The entries are the frame's, never a page body's. **A new signed-in page that uses `HeaderFrame` must pass
    `account`**, or `account-entries.test.ts` goes red.
  - The kept values live in browser memory only (`business/create-draft.ts`); render may read them, never write.
  - `signOutAction` calls `refresh()` first, so Back after sign-out shows no private page, also when another tab
    signed out before. The rest of that gap (a late prefetch answer signs the browser in again) is T086.
  - The recovery callback's bare `#` stays in the address bar until Next's router starts; e2e waits for it to go.
  - No canvas design exists for the entries; the owner reviews the look (`tasks/evidence/T075/`). `error.tsx` was
    not forced in a browser.
- [x] Process: pull requests #9 and #11 (orchestrator runs task sessions, verifies, merges and cleans up).

## Next Steps

**Lane B** (2026-12-02): T073 and T075 are merged; nothing is in flight. Next: the Phase 0 demo, or the owner
picks from T077, T078, T079, T086, T093 and T094 (all but T079 touch `apps/web` or `tests/e2e`).

1. **Lane A:** T068 (#69), T070 (#71) and T076 (#76) merged. The owner picks the next batch. Free
   now: T025 (`core/db.py` and `core/jobs`). T064 is free now that T104 merged (`Makefile`,
   `scripts/verify.sh`). One-time cleanup when no pytest runs anywhere: 48 `t019q_`/`t019l_`
   role pairs and 77 `aibos_jobs_test_` schemas under 14 dead run tags (counted by T076 on
   2026-12-01; queries in `tasks/T049-…md` Outcome; T071 automates it).
2. **Waiting on the owner** (none of these is an orchestrator's to decide):
   - GitGuardian incident 42404184, the `postgres:postgres` test URL in `test_auth_context.py`: mark
     it as a test credential / false positive in the GitGuardian dashboard.
   - GitGuardian incidents 42549701 to 42549704 (T092, #82): variable names, a message key and a password
     made with `randomBytes` in test tools, no real secret; mark them as false positives.
   - GitGuardian incident 41732732, "Generic Password" at `tests/integration/test_job_role.py:377`
     (T047's test; `"postgres"` is a database name, the password is random): mark it as a false
     positive. It shows on every pull request that carries the line; not a required check.
   - Anthropic: the key is in the root `.env` (2026-12-01). A monthly spend limit in the Anthropic
     console is still the owner's to set; T104's runs are capped at $1 each in code.
   - uv 0.13: the pin stays at 0.12.16 until the owner wants a bump (a task changes
     `pyproject.toml` and `ci.yml` together).
   - T063's look (`tasks/evidence/T063/`): the auth card, header mark, account, 404 and error
     screens have no canvas design, so the owner reviews the screenshots. Open defaults: `h1` 24 px
     (canvas) not 26; `subtle-foreground` only for disabled text (2.89:1); the 1 px input border is
     about 1.2:1 on a card. ux notes U3 (account load error in muted text), U4 (auth card centred
     at 1280 px), U6 (short-password hint and error say the same thing; wording).
   - Offline font build: `make build` downloads IBM Plex from Google Fonts. If offline builds
     matter, a row vendors the OFL woff2 files with `next/font/local`.
   - Optional wording: T024's `NotFound.description` addresses the reader in the plural
     (שביקשתם); T031's sign-in/sign-up links are nouns (התחברות/הרשמה), a reviewer suggested verbs.
3. After pulling `main`: `make setup`, `make up` (it writes `.env` and `supabase/.env.local`), then
   restart any dev server.
4. File rules for parallel work:
   - Migrations go one at a time (the slot is free since T104; T041 if it takes the migration route), and
     no unmerged migration goes on the shared DB.
   - A task that adds a tenant table registers it in `tests/tenant-isolation/conftest.py`
     `REGISTRY`, and a role migration pins itself in `CLUSTER_WIDE_PINS`
     (`tests/support/throwaway_db.py`), or `make verify` goes red.
   - `apps/web` is one owner at a time (T038, T077, T078, T086, T094).
   - `core/db.py` is one owner at a time (T025, T068).
   - `core/jobs` is one owner at a time (T025, T066, T070, T076).
   - `scripts/stack.sh`: T041. `Makefile`, `scripts/verify.sh`, root `pyproject.toml`, `uv.lock`:
     T064 (later hardening).

## Architecture

- **API:** `apps/api/src/aibos_api/app.py`, built by a factory, run with
  `uvicorn --factory aibos_api.app:create_app`.
  - `core/` has settings from the root `.env`, the error envelope, logs, the DB session and health.
  - Modules live under `modules/<name>`, and other modules call only their service interface
    (ADR-001; enforced by `make imports` since T016).
  - `/docs` and `/openapi.json` are switched off; the contract comes from `app.openapi()`.
- **Web:** `apps/web`. The proxy is `src/proxy.ts`, with next-intl plus early returns for
  malformed and static-file paths. Strings are in `apps/web/messages/{he,en}.json`.
- **Contracts:** a route or model change runs `make contracts` and commits the output in the
  same pull request.
- **DB:** `DATABASE_URL` is the `aibos_api` login role (ADR-017). It cannot bypass RLS, owns
  nothing and cannot create anything; its memberships are `authenticated` (SET, no inherit) and
  `aibos_queue` (ADR-018). The engine refuses, on every new connection, a login that can bypass
  RLS or runs as another role than it logged in as (T007, T044).
  - User data goes through `identity.user_session_scope`. Its first statement sets
    `role = authenticated` and the claims, all transaction-local. `session_scope` alone has no
    privilege on tenant tables.
  - Migrations in place: T006's three (the role with default-privilege revokes in `public`; the
    test-only `rls_probe` schema, dropped by T052; the global revoke of PUBLIC EXECUTE on
    functions `postgres` creates), T019's queue schema and `aibos_queue`, and T008's `businesses`
    and `business_members` with `private.is_business_member`, and T052's drop of `rls_probe` with
    the column-level INSERT grant on `businesses` (no `id`), and T010's `audit_events`
    (`20261129165422`).
  - Tenant tables are checked by `make verify`'s tenant-isolation stage (T009): register each in
    `tests/tenant-isolation/conftest.py` `REGISTRY`.
  - Every new table and function grants explicitly (`.claude/rules/database.md`).
  - Integration tests reach owner-level setup only through the `admin_sql` fixture (`psql -U
    postgres` in the db container).
- **Jobs:** `aibos_api.core.jobs` has `JobQueuePort`, the fake and the Procrastinate adapter
  (ADR-016, ADR-018), queue schema `procrastinate` (T019). Handlers reach the database only through
  `JobContext.session` from `business_scope` (T033). The process is `python -m aibos_workers` /
  `make worker` (T034), which builds `open_business_scope(settings)`. Since T047 every job
  transaction switches to the NOLOGIN role `aibos_job`; a tenant table is reachable only through a
  `to aibos_job` policy on `private.job_business_id()` and a grant its task asks for (ADR-020).
- **CI** (from T005): `.github/workflows/ci.yml`, one job on `ubuntu-24.04` with
  `contents: read`, no secrets, and actions pinned by SHA.

## Important Files

- `CLAUDE.md`: hard rules, invariants, commands.
- `tasks/BOARD.md`: status of every task. Only the orchestrator edits it.
- `docs/process/workflow.md`: the loop, the review panel, parallel work, "One orchestrator,
  several task sessions", the Git rules.
- `docs/process/definition_of_done.md`: what must be true before a merge.
- `.claude/skills/next-task/SKILL.md`: how a task runs. A task session stops at an open pull
  request.
- `scripts/verify.sh`: the stages of `make verify`.
- `tasks/T0xx-*.md`: each task's brief, build log, review, evidence and Outcome.

## Important Decisions

- **Docs-only pull requests skip the full gate** (owner decision, 2026-11-29, PR #42).
  `scripts/docs-only.sh` decides; CI then runs only the secret scan, and nobody runs `make
  verify` locally. `docs/architecture/**` and `docs/runbooks/**` still get the full run, because
  tests read them. Rule in workflow.md "Git rules".
- **The orchestrator owns merging and the process** (owner rule, PR #11). It merges without
  asking the owner once the evidence meets the brief and the definition of done.
  - Task sessions run plan, build, review and verify, open the pull request, report and stop.
  - They never merge, never bring in `main`, and never edit `tasks/BOARD.md` or `HANDOFF.md`;
    they propose those lines in their Outcome draft.
  - The orchestrator runs `make verify` itself on the head it merges. It also merges `main` into
    a task branch, resolves shared lines, regenerates contracts, and does the bookkeeping.
- **After a merge,** delete the remote branch, archive the task session, and remove the worktree
  and the local branch.
- **`main` is protected** (2026-11-28). Every merge needs a green `verify` run on a branch that
  is up to date with `main`, admins included. After each merge, the orchestrator merges
  `origin/main` into the next branch and waits for its new run.
- **One task, one `task/T###-slug` branch, one worktree** under `.claude/worktrees/`. Never
  rebase or force-push a pushed branch; bring in `main` with `git merge origin/main`.
- **One review round per task,** by a panel sized to the task. The orchestrator checks each
  blocker and major fix against its finding.
- **A task over about 400 changed lines is split.** T014 → T016 was the smaller cut: the module
  packages stayed in T014 so T006 and T011 have their homes.
- **Parallel tasks split shared files explicitly.** Whoever merges second regenerates
  `packages/api-contracts`.
- **The repository is public** (2026-11-28) so Actions are free. Commit author emails and local
  paths in task files are public as a result. There is no LICENSE.
- **Next.js telemetry is off.** Supabase CLI telemetry is on locally and off in CI.
- **One root `.env`** for all apps. Accepted ADRs are never edited, only superseded.

## Constraints

- Nothing paid, no new accounts, no real secrets without the owner's explicit yes. Only LLM
  API usage before Phase 4.
- Real Claude API calls in tests use `claude-haiku-5-5`. Larger models need the owner's yes per
  run.
- Subagents run on Opus or Sonnet at medium or high effort.
- Bring to the owner only what is theirs to decide:
  - scope changes
  - anything paid
  - secrets or new accounts
  - disputed blockers or majors
  - Hebrew wording
  - anything a permission check blocks

  Don't start tasks tagged `owner` without a yes.
- Owner process rules that aren't written yet go into the process docs by pull request.
- Hebrew RTL is the default; no hard-coded user-facing strings.
- Evidence is pasted, never reconstructed.

## Known Issues

- `make build` (and so `make verify` and CI) needs network to fonts.googleapis.com and
  fonts.gstatic.com: `next/font/google` downloads IBM Plex at build time and self-hosts it, so the
  browser never calls Google (T063).
- GitHub auto-merge is turned off for this repository ("Auto merge is not allowed"), so "merge
  when green" needs a second look at CI after it finishes. Turning it on is the owner's call
  (Settings → General → Pull Requests → Allow auto-merge).
- `supabase status` fails inside a `.claude/worktrees/` checkout: the CLI derives the project id
  from the folder name. Use `make status`, or run it from the main checkout.
- The API reads `SUPABASE_URL` and matches the token issuer exactly, so it must be the value
  `make up` writes (`http://127.0.0.1:54321`), not `localhost`.
- **GitGuardian** (a third-party check, not required by branch protection) fails on every pull
  request whose diff touches T006's local test value, the `postgres:postgres` URL in
  `test_auth_context.py` (incident 42404184, a false positive). The owner marks it in the
  GitGuardian dashboard. Until then, ignore that hit and read any other.
- Adding a module, or changing the overview §3 may-import table, means changing the contracts in
  the root `pyproject.toml` in the same pull request; the parity test fails otherwise.
  `importlib` dynamic imports are not seen.
- Pre-deployment items (M4), no board row yet:
  - A general rule in `core/logs.py` for third-party library logs that may name a host or port
    (T036 filters only psycopg's cancel warning; T036 security S2).
  - Before the Data API is enabled anywhere, or audit text reaches a screen or a model prompt:
    a role clause on the `audit_events` insert policy, or writes through a definer function (T010 S2).
  - Retention and deletion: granting DELETE on `businesses` would let an owner erase the whole
    audit history through the cascade; decide with the cascade question (T010 S3, owner Q2).
  - `HEAD /health` returns 405.
  - Trust a client `X-Request-ID` only from the web app or a proxy.
  - uvicorn `--no-server-header` and `nosniff`.
  - Allow-list `DATABASE_URL` query keys.
  - Require `sslmode=verify-full` outside `APP_ENV=local`.
  - Rate-limit `/health`, or keep its database check off the public edge.
  - A transaction-mode pooler (hosted Supavisor) would bypass the once-per-connection role guard
    (T044 review S3): record it in ADR-017's residuals when a hosted pooler is introduced.
- `apps/web/next.config.ts` relies on two Next 16.4.6 workarounds: `experimental.globalNotFound`
  and `skipProxyUrlNormalize`. Revisit them on any Next upgrade.
- The proxy relies on Next 16.4.6's 308 for `//` and `\` (it runs before the proxy, in
  `resolve-routes.js` and `base-server.js`); recheck with `curl --path-as-is` on any Next upgrade
  (T024 evidence).
- `dynamicParams = false` in `[locale]/layout.tsx` covers the whole `[locale]` tree and is
  incompatible with `cacheComponents`.
- The proxy runs twice for one-segment static-file paths, so anything added there must be safe
  to run twice.
- A retry with no wait is stamped at the epoch (T070), so the Docker VM clock no longer affects the
  job-queue retry tests; a waited retry still follows the worker's clock. A Docker VM clock drift now
  shows only in the token check (`clock skew: the token was issued ...` in tests that sign up):
  restart Docker Desktop (`make down`, `make up`). Leaked queue test schemas: the query in
  `docs/process/testing.md` (T049).
- Under `CI=true` on the laptop, the tenant-isolation `real` self-check fails while other
  worktrees' `aibos_jobs_test_*` schemas exist (by design, T009 Q7; T059).
- Starlette prints a deprecation warning about `httpx` in the test client. It is harmless for now.

## Environment & Commands

- Node 24 is required; agent shells may start on 20. Run `source ~/.nvm/nvm.sh && nvm use 24`
  before pnpm or a commit, because the pre-commit hook calls pnpm.
- Use `/usr/bin/make`, version 3.81. Never run `make -i`; trust the `RESULT:` line.
- Docker Desktop must be running.
- Commands:
  - `make setup`: install dependencies and the hook. Run it again after another task changes them.
  - `make up`: start the stack and write `.env`. A new worktree needs it before `make verify`.
  - `make status`: health of the stack, starts nothing.
  - `make down`: stop the stack, data kept. Never run it while another task may be testing.
  - `make verify`: the gate. Stages: doctor, lint, typecheck, imports, test, secrets, integration,
    tenant-isolation (T009, run from `scripts/verify.sh` until T058), contract-check, LLM replay
    (`make llm-replay`, T104: recorded responses through the real adapter, no key, sockets blocked), and build (`next build`). CI runs the same gate on every pull request.
  - `make worker`: run the job worker with one `sample.ping` (needs `make up`; Ctrl-C stops it).
  - `make contracts`: regenerate the API types.
  - `make imports`: the import-boundary contracts (ADR-001, overview §3). It needs no stack or
    `.env`.
  - `make integration`: run the integration tests on their own.
  - `make e2e`: Playwright browser tests (T013); needs `make up` and `make setup`; `E2E_ARGS='-g journey'` runs one.
- Run the API: `uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host
  127.0.0.1 --port 8010`.
- Run the web: `pnpm --filter @aibos/web dev`, then open http://127.0.0.1:3000.
- Required environment variables (names only): `APP_ENV`, `LOG_LEVEL`, `DATABASE_URL`,
  `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`. `ANTHROPIC_API_KEY` only to re-record
  cassettes (`LLM_RECORD=1`, Haiku only, the owner's go); `LLM_RUN_BUDGET_USD` (default 1).
- The root `.env` holds the owner's real `ANTHROPIC_API_KEY`. Agents never read, print or copy
  values from it; the one exception was the orchestrator copying that one line into T104's worktree
  on the owner's typed word (2026-12-01), never printed.
- Dependencies newer than pnpm's release-age cooldown are pinned back, not excepted.
- `docs/references/` came through a summarising tool; confirm any detail you rely on.
- Open question for the owner: a monthly spend limit in the Anthropic console (the key is in place).

## Session History

- **2026-12-02 (orchestrator session "Phase 0 original tasks").** The owner asked for two of the original
  Phase 0 tasks: T013 (#80) and T029. T029 was over the size limit, so it was split: part A (#81) and T092
  (#82). The owner approved the scope and 21 strings ("Approve all"), then delegated merging and, for
  this batch, Hebrew wording. Two orchestrator-chosen items: T018's Tab order stays, and the "sent" text
  says "within 5 minutes". The shared stack was restarted once (12 s, data kept) for the redirect
  allow-list. CI caught timing tests that depended on machine speed; the fix is in #81. New rows T092 to T095.

- **2026-11-29 (orchestrator session 6).** Ran T052, T031, T023 and T053 as parallel task
  sessions on the owner's pick. Merged T023 (#47), T031 (#49) and T052 (#51, with its migration
  window on the shared DB; T053 held its runs). Merged the owner's design sync (#45) from another
  chat and recorded "dark only" for T063 (#46). The owner approved T031's scope, copy and a
  specific too-long-password message. New rows T064 (gate self-checks) and T065 (per-client Auth
  limit, before hosting). At the end the owner asked for a second chat to run other tasks: the
  handoff now splits the work into Lane A (T053) and Lane B (T010, T063, T036).

- **2026-11-29 (orchestrator session 5).** The owner asked why Phase 0 had so many small rows.
  The orchestrator checked each open row against the code and the dev plan's exit criteria, and,
  on the owner's yes, consolidated the board (#43): 7 merged rows, 7 rows moved out of Phase 0,
  T035 done as a docs rule. New rule in workflow.md "Sizing and slicing": a small finding is fixed
  in the same pull request or joins an open row; a new row only if task-sized or with a different
  deadline. A second chat in the main checkout merged #42 and #44 meanwhile; the branch switch
  under this chat led to the worktree rule for orchestrator branches.

- **2026-11-29 (orchestrator session 4).** Ran T009, T034, T024, T044 and T050 in parallel as
  linked sessions under the owner's standing approval for that batch; all five merged (#35–#39).
  - The orchestrator approved every brief and decided the open questions (each recorded in the
    task file). It split T009 (Part B → T052) and T034 (shutdown and concurrency → T053).
  - T034's board row asked for a guard-test exemption; the orchestrator refused it under the
    owner's rule, and T034 found a design that needed none (guards only tightened).
  - T024's before-fix measurement found a second alias (U+2028/U+2029 truncate next-intl's path);
    the rule was widened.
  - T009's first CI run failed on `supabase_migrations.seed_files`, which only a fresh stack has;
    fixed by naming the CLI's two tables and checking that list against the installed CLI.
  - New rows: T052–T062. No migration, no stack restart, nothing granted to `aibos_api`.
  - T052 is not started: the app refuses to start a session from an automated turn.
- **2026-11-28 (orchestrator session 3).** Ran T019, T020, T021, T022 and T030 as linked sessions,
  and T028 in the orchestrator session itself. All six merged (#25–#30), plus docs PR #24.
  - The owner approved the T028, T019 and T020 briefs, and the splits that created T031, T033 and
    T034.
  - T019's migration, applied to the shared DB mid-build, broke `make verify` on every branch. It
    was reverted, and T019 then tested on throwaway roles with a window before its merge. The rule
    is now in HANDOFF.
  - T020 restarted the shared stack in an orchestrator window, with no wipe.
  - T019's guard-test exemption was refused by T019's own permission check. The owner approved it
    in the orchestrator session, and the orchestrator applied it.
- **2026-11-28 (orchestrator session).** Ran T014 and T012 in parallel as linked sessions, then
  T015 and T005.
  - Merged #10 (T012), #12 (T014) and #14 (T015). T014 was split, creating T016. T012's
    follow-up was renumbered to T017, and T018 was added from T015.
  - Wrote the owner's orchestration rules into the process docs (#9, #11).
  - The repository went public to unblock Actions billing.
  - The owner approved T005's brief and branch protection after T005.
- **2026-11-28 (orchestrator session 2).** Took over T005 and merged it (#13), then T018 (#16), T011 (#18) T006 (#19), T016 (#20) and T017 (#21); started T016 and T017 at the owner's word. Started T018, T011
  and T006 as linked sessions. The owner approved T006's brief and its T020 split. T011 split off
  T019 and T006 took the migration slot. T016 and T017 stay held.
- **2026-11-27/28.** T001–T004 merged, along with the process docs on the review panel and
  worktrees.
