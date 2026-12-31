---
id: T367
title: Find a customer in "שיחות" by name or number across all chats, and call with one tap
group: upgrades
track: full
tags: security, ui
depends: T362
touches: `apps/api` (channels), `packages/api-contracts`, `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T367

Number 8 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The owner finds yesterday's customer in seconds and calls them back.

**In scope**
- The name the customer gave, on the list row
- Search on the server, by name or digits, over all of the business's chats
- The full number, on request, for the roles the owner approves, with a tap to call

**Out of scope**
- A customer list or notes about customers

**Files likely touched:** `modules/channels/inbox_reads.py`, its router, `conversations-*.tsx`

**Needs from the owner:** Their yes (customer data), and one choice: which roles may see a full number. Recommended: owner and administrator.

**Waits for:** T362: both change the inbox. If an index is needed it is also `schema`, with the Mac step.
