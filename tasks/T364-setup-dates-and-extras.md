---
id: T364
title: The setup agent saves a one-off early closing as a special day, and an extra charge as part of its treatment
group: upgrades
track: full
tags: ai
depends: T351
touches: `apps/api` (onboarding), `packages/eval-datasets`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T364

Number 5 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** What the owner tells the setup agent about dates and extra charges is stored where booking and pricing read it.

**In scope**
- A dated closing or shorter day becomes a special day in the opening hours
- An extra charge is kept with the treatment it belongs to, or the agent asks
- Eval cases for both, in the interview set

**Out of scope**
- A new kind of price in the Brain (it would need a migration: a separate task)

**Files likely touched:** `modules/onboarding/prompts.py` and its extraction, `packages/eval-datasets`

**Needs from the owner:** Their yes for the paid Haiku runs, with the cap in the brief. The runs and the cassette need the Mac.

**Waits for:** T351 (#213): both change the setup. Also room in the weekly model budget.
