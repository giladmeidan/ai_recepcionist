# Handoff

**Updated:** 27 November 2026 · **Phase:** 0 — Foundation (not started)

## Where things stand

- The product plan was reviewed; 14 fixes were accepted and v1.1 is the baseline
  (`docs/product/product_plan.md`; the record is `docs/product/plan_review_v1.0.md`).
- The agent process, dev plan, ADRs 001–015, architecture overview, reference library, agents,
  skills and rules are written.
- **No application code exists.** `apps/*` and `packages/*` hold one-line READMEs only.
  There is no Makefile, no `supabase/` folder, no dependencies installed.
- Everything above is in the first commit on `main`. There is no remote yet.

## Next

1. Owner: create a private GitHub repository and push `main`.
2. Run the `next-task` skill → T001 (repo tooling), then follow `tasks/BOARD.md`.

## Open questions for the owner

- None blocking T001–T004. T005 (CI) needs the GitHub repository.
- Phase 1 needs an Anthropic API key with a monthly spend limit.

## Things a new session should know

- `make verify`, `make up` and the other targets do not exist until T001 is merged.
- The reference library in `docs/references/` was gathered through a summarising tool on
  27 November 2026. Confirm a load-bearing detail before relying on it; each file lists what
  could not be verified.
- Spikes T006 (RLS from FastAPI) and T011 (job queue) may change ADR-003 and ADR-006.
