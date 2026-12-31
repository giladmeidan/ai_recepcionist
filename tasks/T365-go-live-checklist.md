---
id: T365
title: The setup ends at a live receptionist: one checklist with booking, the calendar, WhatsApp, the simulation and publishing
group: upgrades
track: fast
tags: ui
depends: T351, T364
touches: `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T365

Number 6 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** A new owner always sees what is left until customers get answers, and goes there in one tap.

**In scope**
- One checklist in the setup's last chapter, and on "סקירה" until the first publish
- It asks whether she should book, and shows only the steps that apply
- It reads the server's own publish conditions and connections, and repeats no rule
- "סקירה" and the setup show the same progress

**Out of scope**
- Any change to the conditions (T369)

**Files likely touched:** `setup-screen.tsx`, `setup-chapter-parts.tsx`, `business-dashboard.tsx`, `src/setup/`

**Needs from the owner:** None. New Hebrew is a draft in the inbox.

**Waits for:** T351 (#213) and T364: one setup task at a time.
