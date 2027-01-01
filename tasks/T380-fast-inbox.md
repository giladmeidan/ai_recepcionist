---
id: T380
title: "שיחות", its waiting badge and "סקירה" stay fast in a salon with thousands of customers
group: upgrades
track: full
tags: schema, security, ui
depends:
touches: `apps/api/src/aibos_api/modules/channels` (`inbox_reads.py`, `inbox_routes.py`), a migration of five indexes, `packages/api-contracts`, `apps/web` (the badge)
status: review
lane: project thread
branch: task/T380-fast-inbox
pr:
done:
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
- Not run here: e2e and the other integration groups (CI runs them). The migration is not applied to the shared database.

---
