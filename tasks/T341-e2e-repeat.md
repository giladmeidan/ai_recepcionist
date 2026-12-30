---
id: T341
title: The browser tests can be repeated in one run (`--repeat-each`), so a flaky one can be caught
group: upgrades
track: fast
tags: tests
depends:
touches: tests/e2e
status: building
lane: app
branch: task/T341-e2e-repeat
pr:
done:
waits:
spend:
---
# T341: The browser tests can be repeated in one run

## Brief (written by the orchestrator)

### Goal
`make e2e E2E_ARGS='--repeat-each 2'` fails every spec on its second round, because a test's email is built from the one tag of the run, so the second
sign-up meets an existing account (T318's verifier, V1; `HANDOFF.md`, known issues). After this, a spec can be repeated until its flake
shows. It is also the app's lane of `docs/plan/coordinator-trial.md`.

### In scope
1. Every round of a test gets its own test users, and its own name wherever a spec needs a unique one (`runTag()` in business names, the numbers in
   `integrations.spec.ts`). Prefer one change in `support/` over a change in every spec.
2. The cleanup at the end removes the users, businesses and mail of **every** round, still by exact shape and this run's tag, never wider.

### Out of scope
Fixing a flaky test that this makes visible (write it in the Outcome), more workers, retries, `docs/process/`.

### Acceptance criteria
1. `make e2e E2E_ARGS='--repeat-each 2 journey.spec.ts recovery.spec.ts sign-in-code.spec.ts integrations.spec.ts business-limit.spec.ts'` is green, and the cleanup line says 0 left.
2. The whole suite with no arguments is as green as before (CI's `e2e` leg).
3. The mail of a second round is deleted too: Mailpit holds no message to this run's addresses afterwards.
4. A round's address still matches the shape that cleanup, `businessCountOf`, `addMember` and the Mailpit guard accept; one that does not is refused. A
   hand-made `e2e-...@gmail.com` account is never touched.
5. A run stopped half way is still swept by the next run's `sweepStale`.

### Tests
The suite itself, repeated; the pure part (the address of a round) next to `mailpit-guard.spec.ts`.

### Risks, invariants and what to read first
- The teardown runs outside any test and cannot ask Playwright for the round: it has to know the rounds another way.
- More sign-ups in one run may meet a limit of the local Auth or of the API: raise nothing in the product; say it in the Outcome.
- The stack is shared by every worktree of this Mac: use `make up`, never `make down`; the suite takes free ports of its own.
- Read: `tests/e2e/support/admin-sql.ts`, `global-setup.ts`, `global-teardown.ts`, `mailpit.ts`; `docs/process/testing.md`, the e2e part.

### Questions for the owner
None. The line in `HANDOFF.md` is taken out by the coordinator.

---

## Build log (written by `builder`)

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome (written by the orchestrator)
