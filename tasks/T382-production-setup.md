---
id: T382
title: The whole app runs on a real server, and can be restored from a backup
group: later
track: full
tags: owner, paid, security
depends: T379
touches: container files, `scripts`, `.github`, settings, runbooks, ADRs
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T382

Number 4 of 6 from the production review (owner, 2027-01-01: "Firstly put them in board / Then start planning only"). A row for the queue, not yet
a brief: whoever takes it writes the brief from [TEMPLATE.md](TEMPLATE.md) and reads the code first.

**When:** before the first real salon.

**Goal.** The app runs outside the Mac, on any host that runs containers, with a repeatable release and a restore that was really tried.

**In scope**
- Standard containers for the web app, the API and the worker, tried locally first
- Settings and secrets handed in from outside, for a non-local database too
- Staging, release, going back, and database changes in the right order
- Backups of the database and of the stored files, and a restore drill

**Out of scope**
- Choosing a vendor inside the code

**No vendor is assumed** (owner, 2027-01-01: "build the base not for a specific vendor").

**Needs from the owner:** Accounts, secrets and money, each with its own yes. The local part (containers, no account) can be planned apart. Takes in T401, T402 and the backup part of T404.
