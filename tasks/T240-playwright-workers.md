# T240 — Faster CI: Playwright runs its spec files side by side

| | |
|---|---|
| Phase | 3 (Upgrades and additions) |
| Track | `fast` (test runner config only; no product code, migration, route, prompt or secret) |
| Tags | — |
| Depends on | T238 (#146), T239 (#147), both merged |
| Branch | `task/T240-playwright-workers` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
`e2e` is now CI's slowest leg (7.7 min on T239's last run 49333789975; Playwright 84 tests in ~5.8 min, `workers: 1`).
Run spec files in parallel so the leg drops to about 4–5 min, with every test still run and none made flaky. Audit fix S5,
`tasks/evidence/test-audit-2026-12-13/REPORT.md`. Owner: "Yes, start S5" and "merge it when CI is green" (2026-12-14).

### In scope
- `tests/e2e/playwright.config.ts`: `workers` > 1 (files in parallel; `fullyParallel` stays false, so tests inside a file
  keep their order; `documents`, `websites` and `setup-v2` stay serial inside). Pick the number by measuring on CI's runner
  (`ubuntu-24.04`, 4 vCPU, 16 GB; seven servers already run there): try 2 and 3, choose the fastest that is green twice.
  Locally the default may differ (`process.env.CI` or an `E2E_WORKERS` override in `make e2e`); document it.
- Find and fix shared state that breaks under parallel files, before turning it on. Look at least at: the scripted model in
  `support/chat_api.py` (any per-process state, e.g. `__init__` at ~L455 and ~L629), the job worker `support/e2e_worker.py`
  (does one file's job wait behind another's? timeouts), Mailpit reads (`support/mailpit.ts`: by address only?),
  `support/admin-sql.ts` and `global-setup/teardown` (run tags, cleanups that could delete another file's data), fixed
  names/emails/business names, Supabase Auth's sign-up rate limit, the two web servers sharing one API, and any test that
  counts rows or reads "the latest" anything across the whole database. Fix with per-test unique data, not with retries.
- `retries` stays 0. No `test.describe.serial` added just to hide a race (say so if one is truly needed, and why).
- Docs: `docs/process/testing.md` (the e2e section), `CLAUDE.md` only if the `make e2e` line changes.

### Out of scope
Product code, test bodies beyond what a found race needs, S3/S4/S6, sharding e2e across CI legs.

### Acceptance criteria
1. Locally `make e2e` green with the chosen workers (needs `make up`); the run time before and after in the build log.
2. CI: all 10 legs green on two consecutive runs of the final head (re-run the `e2e` leg once with `gh run rerun --job`),
   84 tests passed each time, `e2e` leg time against 7.7 min.
3. Every shared-state finding listed in the build log with what was done about it.

### Files likely touched
`tests/e2e/playwright.config.ts`, `tests/e2e/support/*`, a spec only if it holds a race, `Makefile` (e2e line, if an
override is added), `docs/process/testing.md`, this file.

## Build log — builder (30 lines at most)

## Review — reviewer

## Outcome (10 lines at most)
