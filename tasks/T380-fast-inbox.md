---
id: T380
title: "שיחות", its waiting badge and "סקירה" stay fast in a salon with thousands of customers
group: upgrades
track: full
tags: schema, security, ui
depends:
touches: `apps/api/src/aibos_api/modules/channels` (`inbox_reads.py`, `inbox_routes.py`), a migration of five indexes, `packages/api-contracts`, `apps/web` (the badge)
status: done
lane: project thread
branch: task/T380-fast-inbox
pr: 240
done: 2027-01-01
waits:
spend:
---
# T380: "שיחות", its waiting badge and "סקירה" stay fast in a salon with thousands of customers

## Brief (the plan as the owner approved it, 2027-01-01; what was built differently is in the Build log)

From the production review (owner, 2027-01-01). No hosting vendor is assumed.

### Goal
The screens open as fast with 10,000 customers as with 100, and a big salon does not slow another. Measured on a cloud machine with invented data, one API process, 4 cores:

| Customers (chats, messages) | The list, one read | Many at once | "סקירה" |
|---|---|---|---|
| 500 (1,000, 16,000) | 135 ms | 30 of 30 answered | 38 ms |
| 2,500 (5,000, 80,000) | 541 ms | 12 of 30 failed | 82 ms |
| 10,000 (20,000, 320,000) | 2,040 ms | 15 of 15 failed | 283 ms |

Cause: each read of the list, and each refresh of the badge on any page, counts all the salon's chats, twice (`inbox_reads.py`, `_PAGE` and `_TOTALS`).

### In scope
1. The time of a customer's last message is kept on the contact, written in the same transaction that stores the message. The list finds its page with it and counts only the customers on that page.
2. The numbers over the tabs come from small indexed counts.
3. The badge, and the waiting card of "סקירה", get a small read of their own: a number and nothing else.
4. A browser tab nobody looks at stops asking, and asks at once when it is looked at again.
5. One migration: a column on `contacts`, filled for the contacts that exist, and three indexes (contacts by last message, unanswered replies, incoming messages by time). It deletes nothing and gives no new right.

Tried on invented data and rolled back, with the access rules on: page rows with counts and cost 12 ms, the tab counts 2 and 9 ms, the week's customers 5 ms, at 10,000 customers. The names,
the outcome and waiting chats were not part of that try.

### Out of scope
What the screens show, their order, filters, search rules and roles. Searching reads every customer by design: it is measured and may not get slower. A limit on searches per user (`BEFORE_PILOT.md`).
The dashboard's web files (`overview-load.ts`, `overview-today.tsx`), which T373 changes.

### Steps (each leaves the checks green)
1. A test that keeps today's answers: old and new read must agree on varied data (paused, answered, blocked, several chats, none). 2. The migration. 3. The list and the tab counts.
4. The badge's read and the hidden tab. 5. "סקירה". 6. Measure again with the sizes above.

### Acceptance criteria
1. With 10,000 customers and 320,000 messages on the same kind of machine: the list within 300 ms, the badge within 50 ms, "סקירה" within 200 ms.
2. 30 lists at once all answer, and a small request of another salon stays under 300 ms meanwhile.
3. Old and new give the same rows, order, pages, outcomes and numbers, also when a message arrives between two pages.
4. A new message puts its customer on top at once; a repeated delivery and an older message that arrives late do not move them wrongly.
5. A customer who waits shows in the badge within its usual 30 s, or at once when the tab is looked at again.
6. Another business's member reads nothing through the new read, and a viewer reads what they read today; no number or message text is in the badge's answer.
7. Hebrew and English screens are unchanged at 375 and 1440 px.

### Risks
- **A wrong order** if the kept time and the messages disagree: one writer, one transaction, and a check that compares them.
- **The migration** stops writes to these tables for a moment. Fine now, with no real customers; T384 is about doing it later.
- T373 reads the same dashboard: whoever lands second brings main in. T353, T368 and T369 do not change these files today.

### Needs the Mac
The migration and the merge (standing yes). No paid test.

### What the migration touches
Creates five indexes, on `channel_messages`, `conversation_events` (two), `tool_invocations` and `conversations`. No table, column, type, function, policy, grant or role
is created or changed. T353 (`diary_appointments`), T378 (`knowledge_sources`) and T379 (the queue) touch none of these.

### Review panel
`reviewer`; `security-reviewer` (customers' data, a new route); `qa-reviewer` (tags `schema`, `security`); `ux-reviewer` (the badge's behaviour). Then `verifier`.

### Questions for the owner, with the recommendation
1. May a tab nobody looks at stop refreshing the badge? **Yes**; the number is fresh as soon as the tab is opened.
2. May the search stay slower than the list in a very big salon for now? **Yes**; it is used now and then, the list all day.

### Owner approval
Needed: yes (`schema`, `security`). Given on: 2027-01-01, 08:36 UTC, "Yes, build it" on the card for this plan, with its recommendations (project thread "Find parts not ready for production").

## Build log

Built by the thread's own session, not by a `builder` agent; the panel and the verifier start with a fresh context.
- **Deviation: no kept time on the contact.** The list walks the messages from the newest through an index, so the order is always the messages' own. Keeping a time
  would have needed a new update right for the worker on `contacts` (the plan says no new right), a backfill and a second truth. So: five indexes, no column,
  no row written, and no change to how a message is stored. The plan's three indexes became five: the refused tool calls and the chats' start also had none.
- `inbox_reads.py`: one statement gives the page and the numbers over the tabs. Who waits is found from the chats with something in the last day, as only they can be paused.
- New `GET /v1/businesses/{id}/conversations/waiting/count` gives `{"waiting": n}`. The badge, the open "שיחות"'s poll and the menu's route use it. The waiting card of
  "סקירה" still reads the (now fast) waiting customers, as it shows three of them. The badge is then a read of its own: for a moment the two may differ by one.
- `poller.ts`: the option `whileHidden` is gone; no tab asks while hidden, and it asks at once when seen.
- `overview_reads.py` needed no change: the indexes were enough.
- Found: with tool calls in the data (20,000 chats), the old list did not answer within the 3 s limit at all, for the small salon too: each count of refused calls read every business's.
- Measured on a cloud machine, one API process, 10,000 customers, 20,000 chats, 320,000 messages (invented), medians: list 34 ms, its second page 33, unanswered 70, waiting 30,
  blocked 31, search 264, "סקירה" 29, badge 9. 30 lists at once: all answered, slowest 428 ms; the other salon's small request meanwhile at most 267 ms (six rounds).
- The old statements are kept in `tests/support/inbox_before_t380/` and `test_conversations_same_answers.py` compares old and new over 90 varied customers, every filter and five
  searches; four deliberate mistakes in the new SQL each made it fail. They can go once the new read has served for a while.
- Run: the inbox, search, overview, block and same-answer tests 134 passed; tenant isolation 2,295 passed; web unit tests, lint, typecheck, imports (27 kept), contracts in sync.
- After the verifier's run: **one user reads three pages of the list at once, more wait their turn** (`inbox_gate.py`, the search too; 503 after 5 s or behind 40). 30 lists at once used every
  core and connection, and the other salon's small request went over 300 ms in 1 of the verifier's 13 rounds and in 6 of 12 on a busier machine. With the limit, the same 12 rounds:
  at most 62 ms in 11 of them and 264 ms in one; all lists answered, slowest 711 ms. It is per user, so a stranger cannot fill a salon's places, and per API process (T383).
- Not run here: e2e and the other integration groups (CI runs them). The migration is not applied to the shared database.

---

## Review — one round

On 31ab455 (CI red there by Q1). The fixes were checked against each finding by the orchestrator; each new test was seen to fail on the mistake it is for.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `inbox_reads.py` `_page_binds` | A hand-made cursor with an offset Postgres refuses is a 500 with a traceback (the old code bound a datetime) | A cursor with `+23:00` | fixed in 8f79f39 |
| C2 | minor | `test_conversations_same_answers.py` | Criterion 4: a repeated delivery and a late older message have no test here | Order by `provider_timestamp` first: nothing fails | fixed in 8f79f39 |
| C3 | minor | `docs/design/README.md`, ADR-042 | They do not say that a hidden tab does not ask, nor how the list finds its page now | Read them beside `poller.ts`, `_find` | fixed in 8f79f39 |
| C4 | minor | `tasks/BOARD.md`, T379 to T384 | Other tasks' rows are in this diff | `git diff origin/main --stat -- tasks` | dropped (#239 landed; nothing of it is in this diff now) |

560 more comparisons of old and new on random data: no difference. Verdict: ready.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `decode_cursor` | C1, by any member, also in the search; it fills the error log, nothing leaks | As C1 | fixed in 8f79f39 |
| S2 | note | `_FIND_ALL` | One customer who floods a salon slows that salon's list: 80,000 extra messages, 370 ms; blocking her ends it | Insert them and time the list | not fixed (no change asked) |
| S3 | note | the count route | No limit per user, as the other inbox reads; cheaper than what it replaces | Read the route | not fixed (no change asked) |

Every statement with another business's id gives nothing, by the access rules and by its own condition. Verdict: ready.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `test_conversations_same_answers.py` | An unused `type: ignore` stops all six integration legs before a test runs | `mypy tests/integration` | fixed in 8f79f39 |
| Q2 | major | `_newest_message` | Nothing pins two messages of one delivery, nor a late older one | Drop `provider_timestamp` from the order: all pass | fixed in 8f79f39 |
| Q3 | major | the index test | It depends on the planner's statistics and can go red at random | Analyze filled tables, empty them, run it | fixed in 8f79f39 |
| Q4 | minor | `_TOTALS` | No test of a member of two businesses, where only the statement keeps them apart | Drop `c.business_id = :b` | fixed in 8f79f39 |
| Q5 | minor | `_page_sql` | Nothing guards that only the page's customers are counted | Drop that condition: all pass | fixed in 8f79f39 |
| Q6 | minor | `load.ts` `loadWaitingChats` | No test that the number reaches the badge at the first draw | Return null | fixed in 8f79f39 |

A late older message counts as new, as before T380: the order is by arrival. Pinned by a test. Verdict: changes needed, made.

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | note | `poller.ts` | A tab in the background also stops updating the "(N)" in its title; it is right within 0.6 s of looking at it | Hide the tab, make a customer wait | not fixed (follows from the owner's yes to question 1; told to the owner with the result) |
| U2 | minor | `docs/design/README.md` | C3 | As C3 | fixed in 8f79f39 |

`main` and the branch side by side: the same text on "סקירה" and the four filters, Hebrew and English, 375 and 1440 px; 62 customers over 3 pages and 9 searches the same.
Pictures (invented data): `tasks/evidence/T380/`. Verdict: ready.

### The list gate, added after the verifier's first run — `security-reviewer`, that change only, on 2729537

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| G1 | minor | `inbox_gate.py` | How many wait is not bounded, only how long: one account can park many large searches in memory | 40 searches of 261 KB behind three held reads | fixed in d0771a5 |
| G2 | minor | `inbox_gate.py`, the contract | The wait (10 s) is longer than the web's (8 s); the contract does not name `unavailable` | Compare the constants | fixed in d0771a5 |
| G3 | note | the key | Per user is right, but five users of one salon can still fill 15 connections | Arithmetic | fixed in d0771a5 |
| G4 | note | `_places` | Per API process | Read it | not fixed (T383) |

No way found to lose a place (errors, cancelled requests, 400 rounds of release against timeout). Verdict: ready.

---

## Verification — `verifier`

AC 1 and 2 at 2729537 (after the gate), the rest at 13d5435. One API process, 10,000 customers, 320,000 messages.
- AC 1: pass. Medians of 10: list 40 ms (max 61), badge 11 ms (max 14), "סקירה" 36 ms (max 38).
- AC 2: pass. 12 rounds of 30 lists at once: all 200, the slowest list of a round 352 to 553 ms; the other salon's small request at most 172 ms (11 of 12 rounds at most 56).
  The first run, at 13d5435, is why the gate exists: one small request of 13 rounds took 350 ms (Build log).
- AC 3: pass. `test_conversations_same_answers.py`: 13 passed.
- AC 4: pass. The same file (a new message on top; the order by arrival) and `test_whatsapp_webhook.py -k same_delivery`: passed.
- AC 5: pass. In the browser: a customer who starts to wait was in the badge after 28.4 s; hidden for 70 s: 0 requests; seen again: right after 0.3 s. "Hidden" was simulated.
- AC 6: pass. Isolation matrix, `waiting or inbox`: 20 passed. Live: a member of A 200 `{"waiting":12}`, a member of B only 404, no token 401.
- AC 7: pass. "שיחות" and "סקירה", Hebrew and English, 375 and 1440 px, two salons, 16 draws: all 200, no sideways scroll, no console error; compared with `main` by the UX reviewer.

The migration on the shared database is not verified here: that is the step on the Mac. A fresh database gets it in CI.

---

## Outcome — written by the orchestrator

- Pull request: #240. Not merged from the cloud: the migration goes first, on the owner's Mac (`land`, step 6).
- Added to `BEFORE_PILOT.md`: T380 (search, several users at once); removed: T366's indexes, T360's count-only read.
- Docs changed: `docs/architecture/overview.md`, `docs/design/README.md`, ADR-042 (note).
