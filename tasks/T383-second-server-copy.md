---
id: T383
title: The server can run as two copies with the same limits
group: upgrades
track: full
tags: schema, security
depends: T378, T379
touches: `apps/api/src/aibos_api/core` (`rate_limit.py`, `turns.py`, `db.py`), `modules/identity/limits.py`, `modules/llm/platform_cap.py`, `modules/channels/door.py`, `modules/onboarding`, `app.py`, settings, a migration, `tests/load`
status: planned
lane: project thread
branch: task/T383-second-server-copy
pr:
done:
waits: T378 merges first
spend:
---
# T383: The server can run as two copies with the same limits

## Proposed plan (2027-01-01; planning only, nothing is built; the full brief and its review panel follow the owner's yes)

From the production review (owner, 2027-01-01). No hosting vendor is assumed: copies are plain processes behind any load balancer.

### Goal
When one copy of the server is not enough, or stops, a second one takes requests too, and no limit becomes looser because of it. A restart forgets no limit either.

### What counts per copy today (read in the code at 10b5737)
| What | Today with two copies | Plan |
|---|---|---|
| Changes to the Brain, changes to the diary, publishing, practice chats on the draft, per user (`core/rate_limit.py`) | Twice as many, and a restart starts from zero | Counted in the database |
| 5 practice or setup answers at once per salon (`core/turns.py`) | 10 | Counted in the database |
| One suggestion of preferences at a time per salon (`onboarding/preferences.py`) | 2 | The same count |
| 20 answers at once per copy (`core/turns.py`); 3 inbox lists at once per user (`channels/inbox_gate.py`) | Each copy has its own | Stays: they protect one copy, and its connections bound what reaches the database |
| The platform's daily AI cap (`llm/platform_cap.py`) | Spent money is read from the database, so it is shared. Only calls running in the other copy are not seen | Stays, with the bound in ADR-039 and a test (question 1) |
| One reading of the team's notes at a time for the diary's draft (`diary/draft.py`) | Two presses at once may ask the model twice; one draft is kept | Stays: a daily cap of its own bounds it |
| The demo calendar | Follows the stored bookings | Local only |

Businesses per account, WhatsApp's limits per contact, daily spend per salon, one answer at a time per chat and WhatsApp's repeated deliveries are already decided by the database. The brief checks each again with two copies.

### In scope
1. One small table and its functions, which keep only a user's or a salon's id, the kind and the time. Nobody can read or change it except through the functions, and a user can only use up their own allowance. Old rows go as new ones come.
2. The limits marked "in the database" use it, with the numbers, messages and settings of today. A refused request still counts for nothing. If the count cannot be read, the change is refused (503), never let through.
3. A place held by a copy that died frees itself after the longest time an answer may take.
4. The API's database connections become settings, sized from what it does. Today up to 45 a copy, and the whole system may use 94 of 97. The runbook gets one table with the sum for any number of copies and workers.
5. A load test with two copies behind a small local balancer. An ADR.

### Out of scope
- New limits, also on the routes that have none today, and spend per account (`BEFORE_PILOT.md`, T051 (2) and (3)).
- Containers, the balancer, rolling updates and web copies of different versions (T382; Next.js wants a deployment id and one key for all copies, its self-hosting guide). Web copies of one build keep nothing in memory that a user needs, as far as read; the load test tries it.
- A connection pooler in front of the database.

### Steps (each leaves the checks green)
1. The migration, with its refusals tested. 2. The four per-user limits. 3. The places per salon. 4. The connections, measured first. 5. Two copies under load, the ADR, the runbook.

### Acceptance criteria
All on the local stack, scripted model, no paid call.
1. With two copies and requests spread over both, a user gets exactly the allowed number of changes, publishes and practice starts, and then 429 with a true waiting time.
2. Restarting a copy, or both, gives nobody a new allowance.
3. Six answers of one salon started at the same moment on two copies: five run and one is refused as busy. A copy killed in the middle of an answer frees its place within the time limit of an answer.
4. One user's requests never use up another's allowance, and no role can read, add or remove counts directly (isolation tests).
5. A change to the Brain takes at most 10 ms longer (median) than today.
6. Two copies and both workers at full work stay under the database's limit, with the peak measured and at least 10 connections free, and no request fails for want of one.
7. Killing one of two copies: new requests are answered by the other, and a stored chat can be read there at once.
8. The platform's AI cap with two copies is passed by no more than ADR-039 says.
9. With one copy, everything behaves as before; the existing limit tests pass unchanged except for where the count is kept.

### Risks
- **One more database write per change.** Measured in criterion 5; reading screens is not touched.
- **Smaller pools can make requests wait.** So they are measured before they are cut.
- **A count that fails closed** refuses changes when the database is unwell; those changes would fail then anyway.
- T378 changes `app.py` and the upload limits, T381 and T373 may touch settings: T383 starts after T378 merges.

### Needs the Mac
The migration and the merge (standing yes). No paid test.

### Questions for the owner, with the recommendation
1. May the platform's daily AI cap be passed by the answers already running in the other copy? **Yes**; it is money of a few calls, and an exact cap needs two more database writes for every AI call.
2. If a limit cannot be checked, refuse the change? **Yes**; letting it through would switch the limit off exactly when the system is unwell.

### Owner approval
Needed: yes (`schema`, `security`). Given on: 2027-01-01, 13:15 UTC, "Yes, build it" on the card for this plan, with its recommendations (project thread "Find parts not ready for production").
