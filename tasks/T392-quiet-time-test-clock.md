---
id: T392
title: The WhatsApp quiet-time test no longer fails on a slow machine
group: phase-3
track: fast
tags:
depends:
touches: tests/integration/test_whatsapp_turn.py
status: done
lane: cloud
branch: task/T392-quiet-time-test-clock
pr: 259
done: 2027-01-02
waits:
spend:
---
# T392 — The WhatsApp quiet-time test no longer fails on a slow machine

## Brief — written by the orchestrator (fast)

### Goal
A pull request is not turned red by a busy GitHub machine in
`test_she_waits_until_the_customer_is_quiet_and_takes_what_came_meanwhile`. Seen on #258 (run 53283561538): the test allowed
100 ms between storing a message and the turn reading its age, and the machine took 102 ms (`1.9 < 1.897985`).

### In scope
- The expected wait comes from the same clock the turn reads, the database's, just before and just after the turn.

### Out of scope
- The quiet gap itself and any application code. Other tests with time limits.

### Acceptance criteria
1. The test passes when 0.4 s pass between storing the message and the turn; the old one fails there.
2. A wait that is wrong by more than the time the turn itself takes fails it, in either direction. On a normal run that is closer than
   the old 100 ms; on a slow one it is wider, where the old test failed although the app was right.

### Files likely touched
- `tests/integration/test_whatsapp_turn.py`

### Tests
- The test itself, run slowed down and against a planted fault.

### Risks, invariants and what to read first
- The database's `now()` is the start of the turn's transaction, so it lies between the two readings.

### Questions for the owner
None.

### Owner approval
Needed? No. Asked for by the coordinator on 2 January 2027.

---

## Build log — written by the orchestrator

`Chat.quiet_left()` reads how much of the 3 seconds is left by `clock_timestamp()`. The test reads it before and after the turn and asks for
a wait between the two, and for at most 2.0 before. The old lower limit of 1.9 is replaced by the second reading, so the slack is the time
this run took and not a fixed 100 ms.

| Run | Old test | New test |
|---|---|---|
| as it is | passed | passed |
| 0.4 s added before the turn | failed (`1.9 < 1.543033`) | passed |
| the app's wait made 50 ms too short | passed | failed (`1.93744 <= 1.902342`) |

The whole file: 34 passed. ruff and `mypy tests/integration` are clean. The planted changes were removed.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | criterion 2, build log | The slack is the time the run takes, so "50 ms wrong fails it" holds only on a fast run. No code change needed | 0.4 s added before the turn and a wait 50 ms too long: passes | fixed in the task file |

Verdict: ready.

---

## Outcome — written by the orchestrator

- Pull request: #259
- Added to `BEFORE_PILOT.md`: nothing
- Docs, rules or skills changed because of what we learned: none
