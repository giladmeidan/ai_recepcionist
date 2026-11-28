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

Done: T001, T002, T003, T004, T012, T014, T015.

In flight: T005 (CI).

Last updated: 2026-11-28.

## Current Work

**T005: CI.** GitHub Actions runs `make setup`, then `make up`, then `make verify` on every pull
request to `main` and on manual dispatch. It also adds a `build` stage (`next build`) to `make verify`.
- **Where it is:** [pull request #13](https://github.com/giladmeidan/ai_recepcionist/pull/13),
  branch `task/T005-ci`, still a draft at head `1962a80`. The `verify` check is green and the PR
  can merge cleanly. The task session is doing the fix pass after its review round and proving
  that a broken branch turns CI red. It made a temporary remote branch `t005-ci-failcheck` and a
  local worktree under the T005 session's scratchpad for those runs; both should be deleted when
  the task is done.
- **The owner approved the brief on 2026-11-28 with four answers:**
  1. Build it.
  2. The GitHub account has no payment method.
  3. No push-to-`main` runs, to save minutes.
  4. `DO_NOT_TRACK=1` in CI only.
- **The repository is now public** (the owner's decision, 2026-11-28), so standard runners are free.
  The first green run took about 1.5 minutes. While the repository was private, a billing block on
  the account stopped every run.
- **Merging it is the orchestrator's job:**
  1. Bring `origin/main` into the branch (it has moved since: T015).
  2. Apply the proposed process-doc text from T005's Outcome draft (Ship gate becomes "CI green";
     drop "until T005" in workflow.md, definition_of_done.md, the next-task and verify skills).
  3. Do the board and handoff bookkeeping.
  4. Confirm a green `pull_request` run at the final head.
  5. Squash-merge, then clean up: the remote branch, the failcheck branch, the session and the
     worktree.

## Completed

- [x] Product plan v1.1, dev plan, ADRs 001–015, architecture, references, agents, skills, rules.
- [x] T001 repo tooling, pull request #2. One gate, `make verify`.
- [x] T002 local stack, pull request #3. `make up`, `make status` and `make down`; writes the
  Supabase keys and `DATABASE_URL` into the root `.env`.
- [x] T004 web skeleton, pull request #6. Hebrew RTL shell, localized error, loading and not-found
  states, with Hebrew wording approved by the owner.
- [x] T003 API skeleton, pull request #7: app factory, settings, `/health`, the error envelope,
  request IDs and JSON logs.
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
- [x] Process: pull requests #9 and #11 (orchestrator runs task sessions, verifies, merges and cleans up).

## Next Steps

1. Finish T005 as described under Current Work.
2. After T005 merges, turn on branch protection on `main`. The owner said yes on 2026-11-28; it
   is possible now that the repository is public.
   - Require the `verify` status check and an up-to-date branch, and apply the rule to admins too.
     Use `gh api` and paste the resulting protection JSON as evidence.
   - Then add it to workflow.md "Git rules" in a docs pull request.
3. Start the next tasks only when the owner asks. They are unblocked on the board:
   - T016: import-boundary check, split from T014.
   - T006: RLS spike, tagged `security` and `schema`, so the owner approves its brief.
   - T011: job queue spike.
   - T017: truthful error contract, which depends on T012 and T014.
   - T018: two web leftovers from T015.

   T016 and T017 both touch `apps/api`, so run them one after the other or split their files. T006
   and T011 can run in parallel (`apps/api/identity` and `supabase/` against `apps/workers`), but
   only one of them may write a migration.

## Architecture

- **API:** `apps/api/src/aibos_api/app.py`, built by a factory, run with
  `uvicorn --factory aibos_api.app:create_app`.
  - `core/` has settings from the root `.env`, the error envelope, logs, the DB session and health.
  - Modules live under `modules/<name>`, and other modules call only their service interface
    (ADR-001; T016 adds the enforced check).
  - `/docs` and `/openapi.json` are switched off; the contract comes from `app.openapi()`.
- **Web:** `apps/web`. The proxy is `src/proxy.ts`, with next-intl plus early returns for
  malformed and static-file paths. Strings are in `apps/web/messages/{he,en}.json`.
- **Contracts:** a route or model change runs `make contracts` and commits the output in the
  same pull request.
- **DB:** `DATABASE_URL` is still the local `postgres` superuser until T006 adds the app role and
  RLS context per transaction (ADR-003). No migrations exist yet.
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

- **The orchestrator owns merging and the process** (owner rule, PR #11). It merges without
  asking the owner once the evidence meets the brief and the definition of done.
  - Task sessions run plan, build, review and verify, open the pull request, report and stop.
  - They never merge, never bring in `main`, and never edit `tasks/BOARD.md` or `HANDOFF.md`;
    they propose those lines in their Outcome draft.
  - The orchestrator runs `make verify` itself on the head it merges. It also merges `main` into
    a task branch, resolves shared lines, regenerates contracts, and does the bookkeeping.
- **After a merge,** delete the remote branch, archive the task session, and remove the worktree
  and the local branch.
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

- Pre-deployment items (M4), no board row yet:
  - `HEAD /health` returns 405.
  - Trust a client `X-Request-ID` only from the web app or a proxy.
  - uvicorn `--no-server-header` and `nosniff`.
  - Allow-list `DATABASE_URL` query keys.
  - Require `sslmode=verify-full` outside `APP_ENV=local`.
  - Rate-limit `/health`, or keep its database check off the public edge.
- `apps/web/next.config.ts` relies on two Next 16.4.6 workarounds: `experimental.globalNotFound`
  and `skipProxyUrlNormalize`. Revisit them on any Next upgrade.
- `dynamicParams = false` in `[locale]/layout.tsx` covers the whole `[locale]` tree and is
  incompatible with `cacheComponents`.
- The proxy runs twice for one-segment static-file paths, so anything added there must be safe
  to run twice.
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
  - `make verify`: the gate. Stages: doctor, lint, typecheck, test, secrets, integration, then
    tenant isolation (SKIP until T009), contract-check, LLM replay (SKIP until T104), and build
    (once T005 merges).
  - `make contracts`: regenerate the API types.
  - `make integration`: run the integration tests on their own.
- Run the API: `uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host
  127.0.0.1 --port 8010`.
- Run the web: `pnpm --filter @aibos/web dev`, then open http://127.0.0.1:3000.
- Required environment variables (names only): `APP_ENV`, `LOG_LEVEL`, `DATABASE_URL`,
  `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`. `ANTHROPIC_API_KEY` is
  needed from T104.
- The root `.env` holds the owner's real `ANTHROPIC_API_KEY`. Agents never read, print or copy
  values from it.
- Dependencies newer than pnpm's release-age cooldown are pinned back, not excepted.
- `docs/references/` came through a summarising tool; confirm any detail you rely on.
- Open question for the owner: the Anthropic API key and a monthly spend limit, needed from T104.

## Session History

- **2026-11-28 (orchestrator session).** Ran T014 and T012 in parallel as linked sessions, then
  T015 and T005.
  - Merged #10 (T012), #12 (T014) and #14 (T015). T014 was split, creating T016. T012's
    follow-up was renumbered to T017, and T018 was added from T015.
  - Wrote the owner's orchestration rules into the process docs (#9, #11).
  - The repository went public to unblock Actions billing.
  - The owner approved T005's brief and branch protection after T005.
- **2026-11-27/28.** T001–T004 merged, along with the process docs on the review panel and
  worktrees.
