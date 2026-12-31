---
id: T362
title: "שיחות" on a phone: the list or one chat at a time, with a way back, and only what the owner needs on each row
group: upgrades
track: fast
tags: ui
depends: T360
touches: `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T362

Number 3 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The owner answers one customer after another on a phone, with no long scrolling.

**In scope**
- Below the desktop width: the list with no chat chosen, only the chat when one is, with a link back to the list
- The reply box stays in reach at the bottom
- Model cost leaves the inbox; it stays where the owner tests ("סימולציה", "שיחת ניסיון")

**Out of scope**
- Search and phone numbers (T367)

**Files likely touched:** `conversations-screen.tsx`, `conversations-parts.tsx`, `conversations-details.tsx`

**Needs from the owner:** None.

**Waits for:** T360: both change the inbox.
