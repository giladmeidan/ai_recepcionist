---
id: T368
title: "שיחת ניסיון" can talk to the draft, so the owner tries a change before customers get it
group: upgrades
track: full
tags: owner, ai, ui
depends: T352
touches: `apps/api` (receptionist, snapshots), `apps/web`, `docs/decisions`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T368

Number 9 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The owner changes a price, asks her about it, and only then publishes.

**In scope**
- "טיוטה" as a choice beside the versions in "שיחת ניסיון", also before the first publish
- The chat pins a stored draft, as a simulation does; no customer channel can ever use it
- An ADR note: this changes ADR-036, decision 1

**Out of scope**
- The publish conditions (T369)

**Files likely touched:** `playground.tsx`, `modules/receptionist/`, `modules/snapshots/`, ADR-036

**Needs from the owner:** Their yes: it changes a decision they approved.

**Waits for:** T352 (#211): both change the receptionist's code.
