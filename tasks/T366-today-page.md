---
id: T366
title: "סקירה" becomes the owner's day: who waits, today's bookings, whether she is live, and what is not published yet
group: upgrades
track: fast
tags: ui
depends: T352, T351, T360, T365
touches: `apps/web`, `apps/api` (reads), `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T366

Number 7 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** One page answers "is everything all right, and what do I do now?".

**In scope**
- Customers who wait, linked to "שיחות"
- Today's bookings, for a salon on Google Calendar and for one on our own diary
- The state of the live version, WhatsApp and the calendar
- Unpublished changes, linked to "פרסום"

**Out of scope**
- Statistics over time

**Files likely touched:** `business-dashboard.tsx`, the overview page, `src/business/load.ts`

**Needs from the owner:** None. If a new route has to read customer data, the task becomes full track with `security`, and the owner is asked first.

**Waits for:** T352 (#211), T351 (#213), T360 and T365.
