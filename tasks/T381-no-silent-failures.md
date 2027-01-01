---
id: T381
title: Somebody is told when the receptionist stops working
group: later
track: full
tags: ai, security, ui
depends: T379
touches: `apps/workers`, `apps/api` (channels), `apps/web` ("חיבורים"), health checks, runbook
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T381

Number 3 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** before the first real salon.

**Goal.** A fault that leaves customers without an answer is seen in minutes, by us or by the salon's owner, and not when a customer complains.

**In scope**
- A sign of life for the worker, and how long the oldest customer message has waited
- A connection that stopped working is shown as such without pressing a check
- What happens to a message that could not be answered because the model was down
- Errors and alerts in a form any monitoring service can read

**Out of scope**
- Choosing or paying for a monitoring service; messages to owners outside the app (T407)

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** The owner's yes to the scope, and a choice: where an alert arrives. Takes in the core of T403.
