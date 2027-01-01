---
id: T383
title: The server can run as two copies with the same limits
group: later
track: full
tags: security
depends: T379, T382
touches: `apps/api/src/aibos_api/core` (`rate_limit.py`, `turns.py`, `db.py`), settings, perhaps a migration
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T383

Number 5 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** later: before a second copy of the API, or public sign-up.

**Goal.** More traffic is met by starting another copy, with no limit becoming looser.

**In scope**
- Limits and one-at-a-time rules that hold for all copies together (`BEFORE_PILOT.md`, T051 and T323)
- Database connections as a setting, with a known total for all processes

**Out of scope**
- New limits

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** The owner's yes (`security`).
