---
id: T340
title: Setup Agent v2: a reply that breaks off after its first sentence, and salon words inside the prompt builders, each have a test that fails when they break
group: upgrades
track: fast
tags: tests
depends: T233, T236
touches: apps/api/tests/test_engine_has_no_salon_words.py, apps/api/tests/test_interview_v2_turn.py, apps/api/tests/test_brain_catalog.py, tests/integration/test_interview_v2.py, apps/api/src/aibos_api/modules/brain/catalog.py
status: building
lane: project
branch: task/T340-setup-v2-test-gaps
pr:
done:
waits:
spend:
---
# T340: Two missing tests of setup agent v2

## Brief (written by the orchestrator)

### Goal
Close three review findings of T233 that wait in `tasks/BEFORE_PILOT.md` (R3, Q4, Q5), so that a break in either place turns a test red. It is
also the project's lane of `docs/plan/coordinator-trial.md`.

### In scope
1. **Q5.** `test_engine_has_no_salon_words.py` reads of `onboarding/prompts.py` only named constants. It also reads the v2 functions of that file:
   `extract_request_v2`, `reply_request`, `panel_note`, and what they call that is v2's (`extract_rules_v9`, `reply_rules_v2`, `_noun`). Docstrings
   and comments may still explain. v1's text in the same file stays out.
2. **Q4.** An integration test in `test_interview_v2.py`: the provider drops **after** the first sentence of the reply was sent to the owner. Assert what
   the turn does today: the recorded answer is kept, the fallback names the cause, what was heard is not repeated or lost, and the call is logged.
3. **R3.** `Catalog.group_of_kind` has no production caller: remove it. Its three uses in tests read `kind_group`.

### Out of scope
Any change to prompts, to the turn's behaviour, or to v1. A finding in the product code: stop, put it in the inbox; the task becomes full track.

### Acceptance criteria
1. A salon word put into the inline text of `extract_request_v2`, `reply_request` or `panel_note` fails the test; so does one in a function they call. Shown
   by a planted source in the test, as `PLANTED` does today, and once by hand on a copy.
2. The unchanged `prompts.py` passes, and a v1 function with a salon word (`ask_request`) is not reported.
3. The new integration test fails when the code that keeps the heard sentence or the recorded answer is broken (shown once by hand, on a copy or
   uncommitted), and passes on the real code.
4. `grep -rn group_of_kind apps tests scripts` finds nothing.
5. CI is green. No model call, no cassette changed.

### Tests
Unit: the checker's own planted cases. Integration: one case, on the scripted provider the file already uses (no key, no network).

### Risks, invariants and what to read first
- The checker must stay able to fail: a function name that no longer exists in `prompts.py` is an error, not a silent pass.
- Read: `tasks/T233-*.md` rows R3, Q4, Q5; `modules/onboarding/reply.py`; `tests/integration/test_interview_v2.py` from "a refused reply".

### Questions for the owner
None. The entry in `BEFORE_PILOT.md` is taken out by the coordinator.

---

## Build log (written by `builder`)

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome (written by the orchestrator)
