---
id: T379
title: Customers' WhatsApp replies never wait behind a file reading
group: upgrades
track: full
tags: schema, ai
depends:
touches: `apps/workers`, `apps/api/src/aibos_api/core/jobs`, job definitions of `channels` and `simulation`, a migration in the `procrastinate` schema, `scripts/start.sh`, runbook, an ADR
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T379

Number 1 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** before the first real salon.

**Goal.** A customer of one salon gets an answer at the usual speed while another salon reads a file, plays a simulation or has a busy hour.

**In scope**
- Customers' messages and other background work run side by side, each with its own limit
- One salon cannot take all the places
- The order of one customer's messages and replies stays as it is

**Out of scope**
- How a file is stored and read (T378); what the receptionist says

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** The owner's yes (`schema`). Built together with T378: how many readings run at once belongs here, the reading itself there.
