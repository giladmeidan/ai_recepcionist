---
id: T371
title: The menu puts the day first, and moves between pages without a full reload
group: upgrades
track: fast
tags: ui
depends: T360, T366
touches: `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T371

Number 12 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The things an owner uses every day are on top, and pages open quickly.

**In scope**
- Groups for the day, the receptionist and the business
- Moving between pages keeps the frame and shows that the next page is loading; another business's address still answers 404
- Badges stay current

**Out of scope**
- Merging or removing screens

**Files likely touched:** `sidebar-items.tsx`, `app-sidebar.tsx`, the business layout, `loading.tsx` files

**Needs from the owner:** To approve the names of the groups.

**Waits for:** T360 and T366: the same frame and overview.
