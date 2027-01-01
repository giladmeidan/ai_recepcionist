---
id: T384
title: Old data is deleted on time, and big tables can change without a pause
group: later
track: full
tags: owner, schema, security
depends: T382
touches: `supabase/migrations`, `tests/integration/test_queue_schema.py`, a clean-up job, `docs/legal`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T384

Number 6 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** the keeping rule before real customers, the rest later.

**Goal.** Customers' data is not kept longer than decided, and a database change does not stop a busy salon.

**In scope**
- How long chats, names, numbers, files and finished jobs are kept, and how they are deleted (`BEFORE_PILOT.md`, several entries)
- A safe way to add an index to a large table while the app runs

**Out of scope**
- Legal advice itself (T405)

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** A decision: how long each kind of data is kept. Deleting data always needs the owner's own yes.
