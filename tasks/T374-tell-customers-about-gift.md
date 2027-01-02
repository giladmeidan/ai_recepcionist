---
id: T374
title: On WhatsApp the receptionist tells a customer that a gift is near or due
group: later
track: full
tags: ai, paid
depends: T373
touches: `apps/api` (receptionist, diary, tools), `packages/eval-datasets`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T374

A row for the queue, not yet a brief, and not approved to build. The owner, 2026-12-31, about the gift of T373: "no need to tell customers right now
but note it."

**Goal.** A customer who books hears that the next visit brings a gift, so the gift also brings people back.

**In scope**
- One fixed line, written by code, after a booking is confirmed: the visit's number and the gift
- An answer to "how many do I have left?", also written by code; the model never states a count
- Off by default; the owner turns it on

**Out of scope**
- Messages the customer did not start, joining, points, reminders (T356)

**Needs from the owner:** a yes, the wording, and paid test runs. One phone may serve a family, so the line may reach another person than the one
who came.

**Before a real customer sees it:** a lawyer says whether announcing the gift makes it a customers' club that needs months of notice before it changes
or ends (Consumer Protection Law, section 16A; read only in public summaries, not in the law itself).

**Waits for:** T373.
