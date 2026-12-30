---
id: T340
title: Setup Agent v2: a reply that breaks off after its first sentence, and salon words inside the prompt builders, each have a test that fails when they break
group: upgrades
track: fast
tags: tests
depends: T233, T236
touches: apps/api/tests/test_engine_has_no_salon_words.py, apps/api/tests/test_interview_v2_turn.py, apps/api/tests/test_brain_catalog.py, tests/integration/test_interview_v2.py, apps/api/src/aibos_api/modules/brain/catalog.py
status: done
lane: project
branch: task/T340-setup-v2-test-gaps
pr: 199
done: 2026-12-30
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

Built: `Catalog.group_of_kind` removed (R3; its uses in tests read `kind_group`); the salon-word check reads the v2 functions
of `prompts.py` (Q5); one integration case cuts the reply off after its first sentence (Q4). No prompt, behaviour or v1 change.
Today's behaviour, now pinned: the answer stays, `replied` with `model_overloaded` and no reply text (the hint replaces what
was heard), one call, its `llm_calls` row `overloaded` with no tokens and a non-zero cost. No bug found.

Decisions and deviations:
- `part_mark` is read too: it is v2's and `reply_request` calls it (the brief did not list it).
- A listed name gone from the file, or a function of the file used by a read one and not read, is a finding. Exempt, as v1
  shares them: `_block`, `escape`, `render_brain`. Not followed: other modules' functions, and constants outside `V2_CONSTANTS`.
- The constants test lost its "assigned in the file" lines: the "not in the file" finding covers every listed name.
- The integration case allows the retry again (the autouse fixture turns it off), so a retried provider error would show.

Commands: `pytest test_engine_has_no_salon_words.py test_interview_v2_turn.py test_brain_catalog.py`: 138 passed;
`pytest tests/integration/test_interview_v2.py`: 42 passed; `make lint`, `make typecheck`, `make imports`: exit 0 (26 contracts
kept); `grep -rn group_of_kind apps tests scripts`: nothing. Not run here: the whole stages (CI).

Red when broken (criterion 3; each edit uncommitted, then reverted, `git diff` empty):
- `reply.py` never sends the released sentence: `[] == ['נרשם: תספורת נשים 120.']`.
- `agent._reply` retries any error, not only a refusal: `'model_error' != 'model_overloaded'`.
- the fallback ending built from a fresh `V2Done()`: `len(turn.changes)` 0, not 1.
- `runner.py` does not charge a begun stream that failed: `['0:0:false'] != ['0:0:true']`.
Planted on a copy of `prompts.py` (criterion 1, by hand): a salon word in `extract_request_v2`, `reply_request`, `panel_note`,
`part_mark`, `_noun`, `extract_rules_v9` or `reply_rules_v2` is one finding each; unchanged file and a word in `ask_request`:
`[]`; `panel_note` renamed: `"panel_note" is not in the file`.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/api/tests/test_engine_has_no_salon_words.py:124` | "Used but not read" looks only at `FunctionDef`. A module constant outside `V2_CONSTANTS`, or an `async def` helper, that a read v2 builder uses passes in silence, although `_top_level` already lists both. Moving a builder's inline text into a new constant is enough to lose the check. Fix: read the statement of any top-level constant a read function uses, and count `AsyncFunctionDef`. | On a copy of `prompts.py`: add `_LEAD = "the hair salon asks"` and use `listed or _LEAD` in `reply_request`: `findings(...)` is `[]`. Same with `async def _h(): return "salon"`. | fixed in 21f0442 |
| 2 | minor | `tests/integration/test_interview_v2.py:707` | The new case puts `SECRET` in the provider's error, but takes no `caplog` and never checks it, so it only looks as if the leak is covered. The two sibling tests (v2 `:688`, v1's `cut` case) assert it is not in the logs. | Log `str(error)` in the turn's fallback: this test stays green. Fix: the siblings' `caplog` lines (also that the heard sentence is not logged), or drop `SECRET`. | fixed in 21f0442 |

---

## Outcome (written by the orchestrator)

- A salon word in the text of a v2 prompt builder, in a function it calls or in a constant it uses now fails a test. A reply that breaks off after
  its first sentence has its own integration case: the recorded answer stays and the fallback names the cause.
- `Catalog.group_of_kind` is gone. Both review minors were fixed by the orchestrator, with a planted case for the first; no bug was found in the product.
- `BEFORE_PILOT.md`: nothing added. The entry with R3, Q4 and Q5 is still there for the coordinator to take out.
- No model call, no cassette, no prompt change.
