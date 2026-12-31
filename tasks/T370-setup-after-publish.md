---
id: T370
title: The setup agent stays useful after publishing: tell it what changed, and see which details it did not record
group: upgrades
track: full
tags: ai, ui
depends: T364, T365
touches: `apps/api` (onboarding), `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T370

Number 11 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** "From next month we close at 18:00" is one message to the setup agent, at any time.

**In scope**
- A message box in "סוכן הקמה" also after the first publish
- Changes arrive as they do today: recorded or suggested, and live only after publishing
- Details that were not recorded are listed by name, with a way to add them

**Out of scope**
- Changing the live version from a chat

**Files likely touched:** `setup-screen.tsx`, `modules/onboarding/`

**Needs from the owner:** Their yes if the prompts change: paid Haiku runs on the Mac.

**Waits for:** T364 and T365: one setup task at a time.
