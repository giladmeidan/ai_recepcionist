---
id: T384
title: Old data is deleted on time, and big tables can change without a pause
group: upgrades
track: full
tags: owner, schema, security
depends: T378, T381
touches: `supabase/migrations`, `tests/integration/test_queue_schema.py`, a clean-up job, `docs/legal`
status: planned
lane: project thread
branch: task/T384-large-tables-and-keeping-data
pr:
done:
waits: T378 and T381 merge first
spend:
---
# T384: Old data is deleted on time, and big tables can change without a pause

## Proposed plan (2027-01-01; planning only, nothing is built and nothing is deleted; the full brief and its review panel follow the owner's yes)

From the production review (owner, 2027-01-01). No hosting vendor is assumed.

### Goal
Customers' chats, names and numbers are not kept longer than the owner decided, and a database change does not stop a busy salon.

### What is so today (read and measured at 10b5737 on a cloud machine)
- Nothing that a customer wrote is ever deleted, nor are finished jobs, practice chats, old versions or rejected suggestions. Most tables have no right to delete at all, on purpose.
- Size is not the urgent part. 320,000 invented messages took about 430 MB with their costs, about 1.4 KB a message: a salon with 500 messages a day adds about a quarter of a GB a year.
  Privacy is the reason, so this comes before the first real customer.
- Adding an index to 320,000 rows took 0.12 s, and writing to that table waits meanwhile. It matters at many millions of rows. Our notes say a migration cannot build an index while the app
  writes (`concurrently`), and a test forbids it. **With the command line tool we use now (3.4.0) it worked**, twice, on a scratch file removed afterwards. So the note is out of date.

### What would be deleted, and when: for the owner to decide
Nothing in this table is decided. The periods are suggestions, not legal advice; the lawyer's review (T405) may change them, so each is a setting.

| What | Suggested | Notes |
|---|---|---|
| WhatsApp chats: messages, staff replies, messages taken, handoffs | 12 months after the chat's last message | The chat goes as a whole |
| A customer's name and number | When no chat and no appointment of theirs is left | A blocked number stays as long as it is blocked |
| Appointments | 24 months after the appointment | The gift for regular customers (T373) looks back 12 months for its suggestion and counts visits since the last gift: its rule is checked in the brief |
| Practice chats, simulations and the drafts made for them | 90 days | The newest simulation of the live version stays |
| The uploaded file itself | 90 days after it was read | Nothing reads it again. The text taken from it stays until the owner deletes the document (T378, step 2) |
| Rejected suggestions, and the text of deleted facts | 12 months | |
| Old published versions | 12 months after they were replaced | Never the live one, nor one that a kept chat used |
| Finished background jobs | 30 days | They hold ids, no text |
| Bills, charges, usage counts, the log of who did what, AI costs | **Not deleted by this task** | The accountant and the lawyer decide. They hold no message text, as far as read; the brief checks it |

### In scope
1. A daily clean-up job in the background worker, last in its order, in small steps, one salon at a time.
2. **Off by default.** First it only counts: a report of how many rows of each kind would go, with no names or text. Turning it on for any database with real data needs the owner's own yes, each time.
3. The database enforces the floor: the clean-up calls narrow functions that refuse anything younger than 30 days, whatever the settings say. No other role gets a right to delete.
4. Erasing one customer on request, with the same functions: a command for us, with the count first and a typed confirmation (question 3).
5. Large tables: the test that forbids `concurrently` becomes a narrower rule (such an index only in a migration file of its own, and a check that it was finished), with a runbook page. The note in `docs/references/job-queue.md` is corrected.
6. The privacy policy says the periods, once they are decided.

### Out of scope
- Legal advice (T405). A screen where each salon picks its own period (product plan, PP-3). Closing a whole business.
- Backups: a deleted chat stays in a backup until the backup expires (T382). The salon's own Google Calendar, which is theirs.
- Splitting tables into parts by month: nothing here needs it at this size.

### Steps (each leaves the checks green)
1. The functions and their refusals, in a migration. 2. The report that only counts. 3. The clean-up, off. 4. Erasing one customer. 5. The rule for large tables. 6. The docs and the decision record.

### Acceptance criteria
All on throwaway databases with invented data.
1. With the clean-up off, the default, no row is ever deleted; the report's counts equal what the clean-up then deletes.
2. For each kind, something one day too young stays and something one day too old goes, with everything that belongs to it, and nothing is left half deleted.
3. Another salon's data never changes, and no role can call the functions for another salon or below the 30-day floor (isolation tests).
4. Killed in the middle and run again, it ends in the same state.
5. While 300,000 old messages are deleted, a customer's message is stored and the inbox opens as fast as without it (within 100 ms).
6. Bills, usage counts and the log are the same before and after, and today's spending limits and "סקירה" show the same numbers.
7. A returning customer with a coming appointment is never deleted, nor is a chat that waits for an answer.
8. Erasing one customer leaves their name, number and text in no table of ours that the brief lists; the log says that it happened, without who it was.
9. An index built on a 300,000-row table does not hold up writing to it; one that was interrupted is found by the check.

### Risks
- **Deletion cannot be undone.** Hence off by default, the report first, the floor in the database, and the owner's yes before it is turned on.
- **Other tables point at chats** (bookings, simulations). The brief maps every link before anything is written.
- **Narrowing a test is a looser check.** The owner approves it with this plan; another thread reads it.

### Needs the Mac
The migration and the merge (standing yes). No paid test. The clean-up stays off there.

### Questions for the owner, with the recommendation
1. Are the periods in the table right for a start? **Yes**, as settings, until the lawyer has read them.
2. May a migration build an index without stopping the app, under the narrower rule? **Yes.**
3. Include erasing one customer on request, as a command? **Yes**: customers will ask, and it uses the same functions.

### Owner approval
Needed: yes (`owner`, `schema`, `security`). Turning the deletion on is not part of it. Given on: 2027-01-01, 13:15 UTC, "Yes, build it, deletion stays off" on the card for this plan, with its periods and recommendations (project thread "Find parts not ready for production").
