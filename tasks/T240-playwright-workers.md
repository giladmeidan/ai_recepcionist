---
id: T240
title: Faster CI: Playwright runs spec files on 3 workers (`E2E_WORKERS` overrides; files keep their order, no retries), shared e2e state audited and documented, two specs now write SQL where the API reads it; Playwright 5.8 → 2.8 min on CI, `e2e` leg 7.7 → 5.0 min, CI 7.9 → 6.8 min
group: upgrades
track: fast
tags:
depends: T238 (#146), T239 (#147), both merged
touches:
status: done
lane:
branch: task/T240-playwright-workers
pr: 148
done: 2026-12-14
waits:
spend:
---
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
- Built: `workers: e2eWorkers()` in `playwright.config.ts`, default 3, `E2E_WORKERS=<n>` overrides (checked: a whole number
  ≥ 1, else the config throws); `fullyParallel` stays false, `retries` 0, no `serial` block added. No Makefile change (the
  variable passes through `make e2e`). Docs: testing.md (new "Files side by side" item; the stale sign-up count), playwright.md.
- Local runs (all on a throwaway database, `throwaway_run.py`, see deviation): workers 1 (baseline, unchanged config):
  84 passed 5 skipped, Playwright 5.8m, 371 s with the build. Workers 2: 84 passed 5 skipped, 3.2m (208 s). Workers 3:
  84 passed 5 skipped, 2.5m (166 s), and again on the committed head 2.5m (167 s). Every run: `e2e cleanup: ... removed 54
  users ..., 0 left`. Chose 3: fastest and green twice locally; CI (4 vCPU, 7 servers) is criterion 2, the orchestrator's.
- Shared-state audit (criterion 3):
  - Users: every `emailOf` name (direct, `newBusiness`, the files' `newOwner`, `recept${role}`) is used by one spec only;
    tag per run, set in globalSetup and seen by workers (playwright.md). No change.
  - Businesses: all reads/writes by business id or by the test user; `businessCountOf` by one email; no "latest"/global
    count (sign-in-code counts one address in auth.users). Same business name across specs is harmless (per-user lists).
  - Mailpit: by one address, `recovery`/`codeuser`/`codeghost` each in one spec. No change.
  - Cleanup: globalSetup sweeps only `e2e-` users older than 1 h; teardown only this run's tag; both run once (not per worker).
  - `chat_api.py` `_Script._slot`: per process, but only `playground` books, and its file is on one worker. `_failed`:
    keyed by text; the four "תקלה" texts differ per spec. No change; documented as "safe while one spec uses it".
  - API's one in-memory `FakeCalendar` (all businesses without Google): only `playground` books on it; `FakeGoogle` only
    `integrations`. No change, documented.
  - `e2e_worker.py`: concurrency 1 (`WORKER_CONCURRENCY`), so a documents/websites/simulation job can wait behind another
    file's; waits are 60–150 s and runs stayed green. `_Receptionist._invented` (first parking answer wrong) is used only by
    `simulation` (`publish` uses `simulate_draft.py`, no worker). No change, documented.
  - Two web servers on one API, stub, v2 API: per-request, no state. Auth rate limit `sign_in_sign_ups` 30/5 min: 54 sign-ups
    in 2.5 min never hit it (nor in 5.8 min serial); not explained, noted in testing.md.
  - Found and fixed: `publish` and `receptionist-settings` wrote SQL with `runAdminSql` to the stack's database, not the
    API's (`E2E_BUSINESS_DATABASE`). New `runBusinessSql`; identical on CI. Not a parallel race.
- Deviation: the owner's `make start` (API 8010, `aibos_workers`, web 3000, started 16:34) was running with a key in the
  main `.env`; on the shared queue its worker would take e2e jobs and call the real model. Not stopped; every local run
  used `throwaway_run.py` (own database, own queue) instead of bare `make e2e`. Bare `make e2e` not run locally.
- Commands: `make lint` 0, `make typecheck` 0, `make imports` "24 kept, 0 broken"; e2e runs above. `make test` not run
  (no unit code changed). Nothing pushed; CI two-run measurement is open.

## Review — reviewer
No blocker, no major. Two minors. Checked (static; `make e2e` not run, `pnpm exec tsc -p tests/e2e` exit 0):
- Config: default 3; `E2E_WORKERS` unset/empty gives 3, "0", "-1", "1.5", "abc" throw with a plain line, "2" works. `fullyParallel: false` plus `workers: n` distributes whole files and runs a file's tests in order on one worker (Playwright's documented behaviour); `documents`, `websites` (`describe.configure serial`) and `setup-v2` (`describe.serial`) are serial inside, as the brief says. `retries: 0` kept, no serial block added.
- `chat_api.py`: `_Script._slot`/`_failed` live in the API process, so they are shared by every worker. Only `playground.spec.ts` sends "לקבוע תור"/"קוראים לי"/"כן, לקבוע" (grep over all specs), so `_slot` has one user. `_failed` is keyed by text: "תקלה בבדיקה" (playground), "תקלה: תספורת נשים 130" (setup, a different API process from v2 but same one as others; text unique), "תקלה, אני רוצה מזכירה..." (receptionist-settings); `documents.spec.ts:180` "תקלה-קבועה" is a file body read by the worker's own model, not this one. No text is used by two files. The v2 API is a separate process.
- Calendar: only `playground` books on the in-memory `FakeCalendar`; `FakeGoogle` only `integrations`. Right.
- Users: `emailOf` names are one-spec-each (list checked across all specs, including `newOwner` helpers and `recept${role}`); run tag set once in globalSetup and inherited by workers; `sweepStale` only touches `e2e-` users older than 1 h, `cleanRun` only this tag; both run once. Mailpit reads search `to:"<address>"` only. No spec counts rows globally.
- `e2e_worker.py`: concurrency 1; each extract model call sleeps 3 s (`READING_SECONDS`). `_Receptionist._invented` is used by the simulation file only. Queue delay is bounded by the other two running files' own pending jobs (each file waits on its own jobs, mostly one at a time), so tens of seconds at worst against 60-150 s waits.
- `runBusinessSql`: `businessDatabase()` is `E2E_BUSINESS_DATABASE ?? "postgres"`; `runAdminSql`'s default database is `"postgres"`. CI does not set the variable (grep of `.github` and `Makefile`), so the SQL is the same on CI; only `throwaway_run.py` changes it. The two call sites are the only edits in the specs.

### Findings
1. minor, `tests/e2e/support/e2e_worker.py:157` with `documents.spec.ts:165,182,189,260` (60 s waits): every document read costs 3 s of the one worker, and with three files the queue is shared with websites and with simulation's scenario burst. The margin on CI's slower runner is not measured; the local 2.5 min runs say nothing about it. If criterion 2's CI runs show a `status.done` timeout in documents/websites, raise those waits to 90 s (as websites already has) rather than lowering the workers. No change needed now.
2. minor, `docs/process/testing.md` (the sign-up rate-limit sentence): it says 30 per 5 min per IP "yet never met it (why was not looked into)". Three files signing up at once concentrate the burst, and CI's Auth may behave differently from the laptop's. Not a defect in the diff; if the first CI run fails at sign-up with a 429, this is the cause, and the fix is `auth.rate_limit.sign_in_sign_ups` for the e2e stack, not retries.

Not verified: CI timing and green twice (criterion 2, open); a bare `make e2e` against the default database (the builder used `throwaway_run.py`; the only difference found is `E2E_BUSINESS_DATABASE`).

## Outcome (10 lines at most)
Merged as pull request #148. Playwright runs spec files on 3 workers (`E2E_WORKERS=<n>` overrides); each file keeps its order,
`retries` 0, no serial block added. Shared state audited (users, Mailpit, cleanup, scripted model, calendars, worker queue):
nothing to fix for parallel files; documented in testing.md. Fixed: `publish` and `receptionist-settings` wrote SQL to the
stack's database, not the API's (`runBusinessSql`; identical on CI).
CI run 49341388806: 84 passed, 5 skipped in 2.8 min (5.8 before); `e2e` leg 7.7 → 5.0 min; whole run 7.9 → 6.8 min. Longest leg
is now `integration-rest` (6.6 min). Watch: document waits (60 s) behind the one-job worker, and Auth's 30/5 min sign-up limit.
Review: ready (0 blocker, 0 major, 2 minor). Open: CI two-run measurement.
