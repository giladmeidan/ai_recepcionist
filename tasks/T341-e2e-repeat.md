---
id: T341
title: The browser tests can be repeated in one run (`--repeat-each`), so a flaky one can be caught
group: upgrades
track: fast
tags: tests
depends:
touches: tests/e2e
status: done
lane: app
branch: task/T341-e2e-repeat
pr: 198
done: 2026-12-30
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

Built: each round of `--repeat-each` has its own users. The round goes into the name part of the address (`recovery`,
then `recoveryzzb`, `recoveryzzc`), so no shape check widens; `emailOf` refuses a name holding `zz`. The teardown deletes
the mail of every round, the count read from `config.projects[].repeatEach` (the mail count below shows it holds the CLI
value). The WhatsApp number id of `integrations.spec.ts` moves on by the round (unique across businesses).
Decision: business names are unchanged; each is seen only by its own user. `runTag()` stays the run's tag.

- Red, unchanged code: `--repeat-each 2 journey.spec.ts`: 1 failed, 1 passed (stayed on `/sign-up`, Auth 500).
- Red, pure tests first: `mailpit-guard.spec.ts`: 2 failed, 8 passed. Red with the addresses fixed and the number id not:
  `--repeat-each 2 integrations.spec.ts mailpit-guard.spec.ts`: 2 failed (both WhatsApp tests, `not_connected`), 26 passed.
- AC1, `--repeat-each 2 journey recovery sign-in-code integrations business-limit`: `18 passed (46.2s)`;
  `e2e cleanup: run c9251414: removed 20 users and 30 businesses and 4 mail messages, 0 left`.
- AC3: 4 mails = recovery + codeuser, times 2 rounds (codeghost gets none). A Mailpit search after the run for
  `recovery`, `codeuser`, `codeghost`, each plain and `zzb`: 0 messages for all six.
- AC4: the pure tests in `mailpit-guard.spec.ts`; the guard also refuses a digit round and an `@gmail.com` address.
- AC5, one-off: with the teardown made to return early (not committed), `--repeat-each 2 business-limit.spec.ts` left
  `limit` and `limitzzb` with 10 businesses each (run f9c76c36). Aged those two rows by 2 hours, ran the next
  `make e2e` (guard spec): its `sweepStale` removed both; users 0, orphaned `Limit` businesses 0.
- `make lint`, `make typecheck`, `make imports`: pass.
- AC2, `make e2e` on the shared queue: `2 failed, 5 skipped, 1 did not run, 110 passed` (`simulation`, `websites`). A
  `make start` from the main checkout (begun 16:16) had its worker on the same queue; the website row showed 16
  suggestions where the script finds 2, so a real model likely read it (spend on that checkout's key, not measured).
- AC2 again, `throwaway_run.py ""` (same suite, its own database and queue): `113 passed, 5 skipped`, 0 left.
- Beyond the ACs, whole suite `"--repeat-each 2"` before the fix pass: `222 passed, 10 skipped, 4 failed`.
- Fix pass (review 1 and 2), `tests/e2e/support` only: failed texts, offered time, calendar and parking answer are
  now by business. `throwaway_run.py`: the five tests x2 `10 passed`; `playground:440` x6 `6 passed`; whole suite x2
  `226 passed, 10 skipped` (Google off), 132 users and 4 mails removed, 0 left. `make lint`, `make typecheck`: pass.
Not done: plain `make e2e` was not green here and not re-run (the other worker); CI's `e2e` leg decides AC2.
`docs/process/testing.md`, "Files side by side", is now out of date (outside this task).

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/e2e/playground.spec.ts:440`, `tests/e2e/support/chat_api.py:459,645` | A fifth test cannot be repeated, and the build log's list of four misses it. Rounds of one file run at the same time on different workers, and the booking test's rounds share one `_slot` and one `FakeCalendar` in the API process, so rounds offered the same time clash and one is not booked. It reads as a flake of the product, which is what this task is meant to expose. Keep both per business, or name it in the Outcome with the workaround `E2E_WORKERS=1`. | `throwaway_run.py "--repeat-each 2 playground.spec.ts -g 'a.booking.and.a.lead'"`: 1 failed, 1 passed; with 6 rounds: 4 failed, 2 passed (line 464, the booked line is not found). `E2E_WORKERS=1` with 3 rounds: 3 passed. | fixed in 0ef0da8a |
| 2 | minor | `tests/e2e/support/chat_api.py:541,551,564`, `tests/e2e/support/e2e_worker.py:221` | The four tests the build log names (`playground:194`, `setup:71`, `receptionist-settings:733`, `simulation:23`) always fail in all rounds but one, because the scripted failure happens once per text per process. The goal ("a spec can be repeated until its flake shows") is not met for them. For the three `chat_api.py` ones, a round in the failing text the spec sends would be enough; otherwise the Outcome must list them. | Read, not run by me: the second round sends the same text, which is already in `_failed`, so it gets an answer and no failure. The build log's full repeated run has these 4 failures. | fixed in 0ef0da8a |

---

## Outcome (written by the orchestrator)

Every browser test can be repeated: `make e2e E2E_ARGS='--repeat-each 5 -g journey'`. The whole suite repeated twice was green on a queue
of its own (226 passed), so no flake showed. Both review minors were fixed, in `tests/e2e/support` only; the reviewer did not run again.
- No limit of the local Auth was met by 132 sign-ups in 6.5 minutes. Nothing was raised.
- **Real model calls, not measured.** One plain `make e2e` ran while the main checkout's `make start` had its worker, with a real key, on the
  shared queue; that worker took a website reading and probably the simulation. The rows went with the test's businesses, so `spend` is
  empty. By T306's recorded run it is a few cents of Haiku at most. `testing.md` already forbids the two together; nothing enforces it.
- For the coordinator (`docs/process/` was out of scope): in `testing.md`, "Files side by side" still says the booking slot, the parking
  answer and the calendar are per process, and "What it starts" says "fails once for one text". All are per business now.
