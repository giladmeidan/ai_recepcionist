---
id: T380
title: "שיחות", its waiting badge and "סקירה" stay fast in a salon with thousands of customers
group: upgrades
track: full
tags: schema, security, ui
depends:
touches: `apps/api/src/aibos_api/modules/channels` (`inbox_reads.py`, `overview_reads.py`, `store.py`), a migration, `packages/api-contracts`, `apps/web` (the badge)
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T380

Number 2 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** before the first real salon.

**Goal.** The screens open as fast with 10,000 customers as with 100, and a big salon does not slow another.

**In scope**
- The list counts only the customers it shows
- The badge has a small read of its own
- Indexes for the dashboard's week (`BEFORE_PILOT.md`, T360 and T366)

**Out of scope**
- Any change in what the screens show; the search's rules

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** The owner's yes (`schema`). T373 also changes the dashboard's web files: this task leaves those alone.
