# Handoff

**Updated:** 27 November 2026 · **Phase:** 0 — Foundation (T001 done, T002 next)

## Where things stand

- Product plan v1.1, agent process, dev plan, ADRs 001–015, architecture, references, agents,
  skills and rules are on `main`.
- GitHub: private repository `giladmeidan/ai_recepcionist`, default branch `main`. No CI yet (T005).
- **T001 (repo tooling) is merged** (pull request #2). After a clean clone, `make setup` then
  `make verify` passes: doctor, lint (ruff, eslint, prettier), typecheck (mypy strict, tsc),
  unit tests (pytest, vitest), gitleaks secret scan, then `SKIP` lines for integration (T003),
  tenant isolation (T009), contract (T012) and LLM replay (T104). `make up`/`down`/`status` run the local
  Supabase stack (T002, on its branch, in review); `make e2e`/`eval`/`demo` exit 2 until their tasks.
- Python: uv workspace, packages `aibos_api` (`apps/api`) and `aibos_workers` (`apps/workers`,
  depends on api). JS: pnpm workspace, `apps/web` is a placeholder T004 replaces.
- Policy merged in pull request #1: real Claude API calls for testing use `claude-haiku-5-5`;
  larger models need the owner's yes per run (`CLAUDE.md` rule 7).

## Next

1. `next-task` → T002 (local Supabase stack, real `make up`/`make down`).
2. Then T003 and T004 can run in parallel; carried-over notes for them are in the board rows and
   in the Outcome section of `tasks/T001-repo-tooling.md`.

## Open questions for the owner

- Anthropic API key: goes in `/Users/giladmeidan/ai_recepcionist/.env` as `ANTHROPIC_API_KEY=`
  (git-ignored), with a monthly spend limit. Needed from T104.
- T005 (CI) is tagged `owner`: confirm before it starts.

## Things a new session should know

- Node 24 is required (`.nvmrc`); it is the owner's nvm default. Agent shells may start on Node 20:
  run `source ~/.nvm/nvm.sh && nvm use 24` first. Commits run the pre-commit hook, which calls
  pnpm, so commit from a Node 24 shell.
- Use `/usr/bin/make` (3.81). Never run the gate with `make -i`; trust the `RESULT:` line.
- Dependencies newer than pnpm's release-age cooldown are pinned back, not excepted, unless the
  owner says yes (eslint is held at 10.15.0, eslint-config-prettier at 10.1.8 for this reason).
- Accepted ADRs are never edited; supersede them. One root `.env` is the config file for all apps.
- The reference library in `docs/references/` came through a summarising tool; confirm a
  load-bearing detail before relying on it.
- Spikes T006 (RLS from FastAPI) and T011 (job queue) may change ADR-003 and ADR-006.
