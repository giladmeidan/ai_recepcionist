---
id: T369
title: A small change goes live faster, with the checks the owner chooses for it
group: upgrades
track: full
tags: owner, ai, ui
depends: T363, T368
touches: `apps/api` (snapshots, simulation), `apps/web`, `docs/decisions`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T369

Number 10 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** Changing one price or one day's hours takes a minute, and the owner understands what was checked.

**In scope**
- Options for the owner, each with its cost and its risk, before anything is built
- What they choose, with an ADR note
- Each result of a simulation links to the detail it is about

**Out of scope**
- Removing a safety check without the owner's own words

**Files likely touched:** `modules/snapshots/gates.py`, `modules/simulation/`, `publish-*.tsx`, `simulation-screen.tsx`

**Needs from the owner:** Their yes, and how strict the check for a small change is. Perhaps paid Haiku runs on the Mac.

**Waits for:** T363 and T368.
