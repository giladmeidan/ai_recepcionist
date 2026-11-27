# Handoff

**Updated:** 28 November 2026 · **Phase:** 0 — Foundation (T001, T002 done; T003 and T004 next)

## Where things stand

- Product plan v1.1, agent process, dev plan, ADRs 001–015, architecture, references, agents,
  skills and rules are on `main`.
- GitHub: private repository `giladmeidan/ai_recepcionist`, default branch `main`. No CI yet (T005).
- **T001 (repo tooling), pull request #2.** After a clean clone, `make setup` then `make verify`
  passes: doctor, lint (ruff, eslint, prettier), typecheck (mypy strict, tsc), unit tests (pytest,
  vitest), gitleaks, then `SKIP` lines for integration (T003), tenant isolation (T009), contract
  (T012) and LLM replay (T104). `make e2e`/`eval`/`demo` exit 2 until their tasks.
- **T002 (local stack), pull request #3.** `make up` starts local Supabase (Postgres 17, Auth,
  Storage, Mailpit, Studio; Realtime, Edge runtime, Analytics off), prints a health line per
  service ending `STACK: up`, and writes `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`,
  `SUPABASE_SECRET_KEY`, `DATABASE_URL` into the root `.env` without touching other lines.
  `make status` checks health; `make down` stops it, data kept. Supabase CLI 3.4.0 is pinned in
  `package.json` (config is `supabase/config.jsonc`). `make verify` does not need the stack yet.
- Python: uv workspace, packages `aibos_api` (`apps/api`) and `aibos_workers` (`apps/workers`,
  depends on api). JS: pnpm workspace, `apps/web` is a placeholder T004 replaces.
- Policy merged in pull request #1: real Claude API calls for testing use `claude-haiku-5-5`;
  larger models need the owner's yes per run (`CLAUDE.md` rule 7).
- Process (merged in pull request #3): one review round per task for `reviewer`,
  `security-reviewer` and `eval-engineer`; the orchestrator checks the builder's fixes against
  each blocker and major instead of re-running reviewers. That round is now a
  review panel sized to the task (code, security, QA, UI/UX, evals, other specialists): see
  workflow.md "The review panel"; new agents `qa-reviewer` and `ux-reviewer`.

## Next

1. **T003 (API skeleton) and T004 (web skeleton), in parallel.** The owner starts each in its own
   chat: `continue-from-handoff`, then `next-task T003` (or `T004`). Each builder works in its own
   git worktree on `task/T003-…` / `task/T004-…`.
   - Which shared root files each task owns is written under the Phase 0 table in `tasks/BOARD.md`.
     Both orchestrators edit `tasks/BOARD.md` and `HANDOFF.md`; whoever merges second rebases and
     keeps both rows.
   - Both share the one local Supabase stack. Never `make down` while the other task may be testing.
   - A new worktree has no `.env`; its first `make up` creates one with the Supabase values only.
   - Carried-over notes: the T003 and T004 board rows, and the Outcome sections of T001 and T002
     (T003: pydantic mypy plugin, import-boundary check, read the root `.env`; T004: replace the
     `apps/web` placeholder, eslint for Next and `.jsx`, read the root `.env`).
2. T005 (CI) is tagged `owner`: confirm with the owner before it starts. It depends on T003 and T004.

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
