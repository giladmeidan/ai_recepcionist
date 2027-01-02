---
id: T384
title: Old data is deleted on time, and big tables can change without a pause
group: upgrades
track: full
tags: owner, schema, security
depends: T378, T381
touches: `supabase/migrations`, `apps/workers` (a clean-up job), `apps/api/src/aibos_api/core`, `scripts/retention.py`, `tests/integration/test_queue_schema.py`, `tests/support/throwaway_db.py`, `.claude/rules/database.md`, `docs/legal`
status: done
lane: project thread
branch: task/T384-large-tables-and-keeping-data
pr: 254
done: 2027-01-01
waits: #249 (T383), then #250 (T373) merge first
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

---

## Brief: the design (2027-01-01, written by the orchestrator after the owner's yes; the plan above stays the scope)

### The links, mapped on the schema at T381 (`pg_constraint`)
- **A chat** (`conversations`): `conversation_events`, `tool_invocations`, `messages_taken`, `handoffs`, `leads`, `staff_replies`, `conversation_resumes`, `channel_messages`
  that carry its id, and her inbound `channel_messages`, which carry **no** chat id: the chat's `customer_message` events name them (`payload -> 'sources'` holds `provider_message_id`).
  Also `bookings` (kept longer), `llm_calls` (kept) and `simulation_results`.
- **A simulation run**: `simulation_results`, their chats (`channel = 'simulation'`), those chats' `bookings` (`simulated`). **A snapshot**: `active_snapshots`, `conversations`, `simulation_runs`.
- **A contact**: `contact_identities`, `contact_blocks`, `channel_messages`, `conversations`, `bookings.contact_id`; by phone only: `diary_appointments`, `bookings.phone`; no key: `private.watch_pickups`.
- An appointment of ours (`diary_appointments`) has no link. Bills, `usage_events` (ids), `audit_events` (ids, codes), `llm_calls` (numbers) hold no name, number or text.

### Decisions
1. **One switch, in the database.** The table `private.retention_switch` (no row: off). No role of ours may write it, only the database's owner, through `scripts/retention.py on`
   (shows the counts, asks for a typed confirmation) and `off`. Every function that deletes refuses (55000) without it. So no `.env` line can turn it on, and a copied setting turns nothing on.
2. **The periods are settings** in a class of their own, `core/retention_settings.py` (as `core/storage_settings.py`; `core/settings.py` is in T373 and T383): `RETENTION_CHATS_DAYS` 365,
   `_APPOINTMENTS_DAYS` 730, `_PRACTICE_DAYS` 90, `_FILES_DAYS` 90, `_SUGGESTIONS_DAYS` 365, `_VERSIONS_DAYS` 365, `_JOBS_DAYS` 30; 30 to 3650 each. Every function refuses a period outside that (22023).
3. **Due**, one owner-only helper function for each kind, used by the count and by the deletion, so they cannot disagree:
   - *WhatsApp chat*: nothing of it (events, staff replies, sent messages; else its start) is newer than the period, and no booking made in it has still to end. It goes whole in one
     transaction, with the inbound messages its events name unless a kept chat names them too. `llm_calls.conversation_id` and a kept `bookings.conversation_id` become null
     (the column becomes nullable). An inbound message older than the period that no kept chat names goes too. A chat that "waits" (the app's rule: handed off, active in the last day) is never that old.
   - *Practice chat* (`playground`): the same with its own period. *Simulation run* with everything of it, once run and newest result are older; kept, for each full or short kind and prompt
     version: the newest finished run on the live version's content, and the newest run that finished or has a failure (`simulation/service.py` `_BASE`: a failed full test must not be forgotten).
     *Draft* (`version is null`): older, and no chat or run uses it.
   - *Appointment*: `bookings` (not simulated) and `diary_appointments` (any status) whose end is older.
   - *Contact*: created before the chats period; no chat, message, booking (by contact or phone) or diary appointment (by phone) left; no open block. With it: identities, closed blocks, pick-ups.
   - *Suggestion*: `rejected`, decided before the period. *Deleted fact*: every decided `proposals` row of an entry that is no longer in its Brain table and whose newest row is older.
     Undo of an old group then puts back only what the screen still shows of it.
   - *Published version*: not live, not the highest number (the next one is `max + 1`), no chat or run uses it, and replaced before the period. Replaced = the first publish or rollback
     (`audit_events`) after it last went live, by either. Not known: kept.
   - *File*: a `done` file source, `finished_at` older. The worker deletes it through `StoragePort` (its key may), then marks `knowledge_sources.file_deleted_at` (new column;
     `storage_path` is generated). Delete first, mark after: a stop in between repeats safely. A reading never fetches a marked file.
   - *Finished job*: `succeeded`, `failed`, `cancelled`, `aborted`, last event older. Never `todo` or `doing`. Across salons.
4. **Who may call.** Everything of one salon: `SECURITY DEFINER`, EXECUTE for `aibos_job` alone, the salon only from `private.job_business_id()`. The two cross-salon ones (which salons are due a run; finished
   jobs): `aibos_worker` alone. Helpers, the switch, erasing: nobody. No table gets a DELETE grant or policy.
5. **The job** `retention.clean` (background lane, priority 0, one attempt), queued by a tick of the background worker for each salon not looked at in 23 hours (`private.retention_runs`: one row a salon, times, mode and counts
   by kind, nothing else; also the report). Off: it counts and writes the row. On: it deletes in the order chats, practice, simulations and drafts, appointments, contacts, versions, suggestions, files, in short side
   transactions of few units each, for at most 60 s; what is left goes on at the next tick. Row locks with a second look after the lock; `skip locked`. One log line of counts.
   The tick also counts, or deletes, finished jobs.
6. **Erasing one customer**: `private.erase_customer(business, contact, phone)` and its count, for the database's owner only, through `scripts/retention.py erase`. It is the one path below 30 days, because a request cannot wait;
   no role of ours can call it. It refuses while she has an appointment still to come (cancel it first) or an open block (unblock first). It takes all her chats, messages, bookings and diary appointments by phone, and
   leads and messages left with her phone in another chat, and writes one `audit_events` row `customer.erased` (target: the business, counts only, no actor). Not reached, and said: free text in somebody else's chat,
   the salon's Google Calendar, backups.
7. `scripts/retention.py report|on|off|erase`: report prints counts by salon id and kind. Local stack by default; any other database only from `RETENTION_ADMIN_DATABASE_URL`, its host shown before the confirmation. Prints no name or number.
8. **Large tables.** A migration may hold `concurrently` only as its single statement: `create index concurrently <name> on ...` or `drop index concurrently <name>` (the test, narrowed). `throwaway_db` applies such a file outside a
   transaction. `scripts/check_indexes.py` names every index of our schemas that is not valid (exit 1), run by a test on the real stack; runbook `docs/runbooks/large-tables.md`.
9. ADR-053. `docs/runbooks/keeping-data.md`. `docs/legal/privacy-policy.md` gives the periods and says plainly that automatic deletion is not on yet. `.claude/rules/database.md`: the second exception to "nothing else writes `audit_events`".

### Steps
A (one builder): 1. migration `20270101190000_retention.sql` and its refusals. 2. store, settings, count, job, tick. 3. script (report, on, off, erase). 4. load check. B (another, other files): decision 8 and the two notes. Then docs (orchestrator).

### Where each criterion is proved (plan above; all on throwaway databases)
1, 2, 4, 6, 7: `tests/integration/test_retention*.py` (two salons, each kind one day too young and one too old; counts equal to what then goes; a run cut after any step ends the same; billing, ledger, log and the
"סקירה" and cap reads unchanged). 3: self-check pins and attacks in `tests/tenant-isolation/test_retention.py`. 5, 9: `tests/load/` scripts, 300,000 rows, output in `tasks/evidence/T384/`; a small version of 9 as a test.
8: every column of every table of `public`, `private` and `procrastinate` cast to text holds none of her name, number or words.

### Review panel
`reviewer`; `security-reviewer` (definer functions, deletion); `qa-reviewer` (schema). Then `verifier`. Guarded (the index test, `.claude/`, `scripts/`): another thread reads and merges, on the Mac.

### Shared with other branches
`tests/tenant-isolation/test_schema_self_check.py` (own entries only), `throwaway_db.py` (T383 adds other lines), `audit/service.py` (one enum line; T373 too). Nothing of T386's.

### Questions for the owner
None new.

## Build log

**Part A (steps A1 to A4).** Everything of old data and of one customer is decided and done in `20270101190000_retention.sql`; `core/retention_store.py` only calls it, `aibos_workers/retention.py` chooses order, step size and when to stop, `scripts/retention.py` is the owner's.
- **Due is said once** for each kind and read by both the count and the deletion, so a test can demand that what goes is what was counted. 25 functions: 5 for the job role, 2 for the worker's login, 18 for nobody.
- **Less is deleted than the brief allows, on purpose:** a chat also waits until the appointments booked in it ended a whole period ago; a simulation run waits for every older run, so a failed full test never goes while an older one that passed stays; a booking in our own
  diary waits for the diary's row if it was moved (matched by number and the minute it was made: no key joins them).
- **More than the brief:** a simulation's chat that no result names (its job died) goes as practice.
- **Erasing works with the switch off.** Decision 6 says a request cannot wait, and needing daily deletion for it would delete more. No count function: the script runs it, shows the numbers and takes it back, and runs it again after the typed word.
- **A draft cannot go under a new chat:** whoever pins a snapshot takes a shared lock (`hold_snapshots` in `store_draft` and in `start_conversation` by number); the clean-up only tries it.
- **A run stops after 15 s**, not 60: a stopping worker waits 20 s, and the run holds the salon's one background place.
- **No new index.** Measured: 41 s with one on each of `tool_invocations` and `simulation_results`, 45 s without, for 300,000 messages.
- Found by the tests: a wrong period was not refused when nothing was there to delete; it is now checked first.
- Outside the list: the pins that name every job, grant and deleting migration (`test_job_role`, `test_worker_login`, `test_worker_lanes`, `test_flow`, `test_job_wiring`, `test_lanes`, `test_sample_job`, `test_extract_binding`).
- **Run** (final tree): new and touched files: integration 143 and 141 passed, self-check and attacks 222, unit 652; `make lint`, `typecheck`, `imports` (27 kept), `contract-check` clean. Just before the last small edits: `make integration INTEGRATION_GROUP=rest` 2,420 passed, 1 skipped;
  all unit tests of api and workers 10,155 passed, 6 failed: five old expectations, since fixed, and one timing test that passes alone. The other integration groups and the web's tests were not run whole: CI.
- **Criterion 5:** 300,000 messages in 10,000 chats of one salon deleted in 46 s; a message stored 95% under 17.8 ms (20.9 without), the inbox 24.7 ms (29.6 without). `tasks/evidence/T384/a4-delete-300000-beside-the-salon.txt`.
- **Not done or not verified:** the migration is on throwaway databases only (until it is on the shared stack the background worker logs one warning each 15 minutes); real storage was not used, only the port's fake; `land` calls the file Red ("deletes rows") and will ask for the owner's answered decision.
- **Limits:** "סקירה" stops comparing with the week before in a salon whose only chats older than two weeks were all deleted; a rejected suggestion that is forgotten may be suggested again; a one-way code of a booking stays in the usage ledger.

**Part B (decision 8).** `test_queue_schema.py`: the word is allowed only as the single, named, schema-qualified `create index concurrently` or `drop index concurrently` of its file (renamed `test_concurrently_is_only_ever_a_migration_of_its_own`);
`throwaway_db` applies such a file outside a transaction; `scripts/check_indexes.py` names broken indexes, run by a test on the real stack.
- **Found:** the CLI (3.4.0) already runs a file with that form without a transaction, whatever stands beside it, so a failed mixed file keeps its first statements and is not recorded. ADR-018 point 7 was wrong about the CLI; ADR-053 replaces it.
- **Criterion 9:** 300,000 rows: a write waits up to 191 ms beside a plain build, 14 ms beside a concurrent one (`tasks/evidence/T384/index.txt`).
- **Run:** 33 and 111 tests, lint, types. Not verified: a fresh `supabase start` or `db reset` with such a file (none exists yet).

**Main taken in after #248** (the squash equals the branch this stood on): 542 affected tests pass, lint and types clean. Docs: ADR-053, two runbooks, the privacy page, rules, overview, `BEFORE_PILOT.md`.

## Review — one round

On 9d10cd9. Nothing found that lets the daily clean-up delete another salon's row, a row too young, or one in use; the switch, the grants and the salon boundary held against every attack.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `erase_customer` | A customer who changed number: her old appointments in our diary keep her name and old number, and the last link to them is deleted | ran: erase by the new number, `diary_appointments` still holds both | fixed in c79e32b |
| C2 | major | `erase_customer` | "Cancel it first" cannot be followed for a Google booking: nothing ever changes its row, so erasing refuses until the date passes | ran: a `google` booking in 20 days, 55000 | fixed in c79e32b |
| C3 | major | `retention_snapshots`, `retention_simulations` | The full test a short test builds on, and its version, go though the publish gate still reads them (fails safe: a full test is asked for again) | ran: v1 with a full run, v2 live 390 days by a short one; `_base()` says `no_full_pass` after | fixed in c79e32b |
| C4 | minor | `tools/usage_reads.py`, `channels/usage_reads.py` | With a period shorter than the billing period, the close compares the ledger with sources partly deleted and still says reconciled | ran the reader: parts 2 to 0. Bills do not change | fixed in d7ab26d |
| C5 | minor | `retention_appointments` `moved`, `erase_customer` | The diary row is found by a guess (number, within an hour) though `request_key` is made from the booking's `event_id` | read | not fixed |
| C6 | nit | `keeping-data.md` | Two warnings every 15 minutes before the migration, not one | read | fixed in d7ab26d |

Verdict: changes needed.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `erase_customer`, `NOT_REACHED`, the privacy page | As C1, and also a customer without a number (`--contact`) who booked with another one | ran both | fixed in c79e32b |
| S2 | minor | `knowledge_sources` grants | Any member can write `finished_at` and `file_deleted_at` of their own salon, so a young file can be made due, or an old one hidden | ran as a viewer over the API login | fixed in c79e32b |
| S3 | minor | `scripts/retention.py on` | The typed host does not tell two databases on one host apart | ran `owner_of` on two addresses | fixed in d59fffc |
| S4 | minor | `scripts/check_indexes.py` | Query parts of the address and `PGHOSTADDR` can send it elsewhere while it says "the local database" | ran | fixed in d59fffc |
| S5 | nit | `privacy-policy.md` | Does not say that a blocked customer, or one with an appointment to come, is refused | read | fixed in d7ab26d |

Verdict: changes needed.

### Tests — `qa-reviewer` (103 mutants, 70 killed)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `test_worker_process.py:525`, `test_job_queue.py:949`, this file | CI red: two lists of handlers lack `retention.clean`; `pr: #254` is not a number | CI on 9d10cd9 | fixed in 952640e |
| Q2 | major | `retention_suggestions` | No test for the history of live hours, employees and FAQs, nor for an old waiting suggestion of a gone fact | 4 mutants survive | fixed in c79e32b |
| Q3 | major | `retention_snapshots` | No test of a version that went live twice | first for last: survives | fixed in c79e32b |
| Q4 | major | `retention_delete` | No test of the second look after a lock, for any kind | 4 mutants survive | fixed in c79e32b |
| Q5 | major | `erase_customer` | No test of a booking with her number and no contact | mutant survives | fixed in c79e32b |
| Q6 | minor | `retention_delete`, `erase_customer` | "Waits for nobody" is not tested for rows in use | 5 mutants survive | fixed in c79e32b |
| Q7 | minor | `retention_delete` simulations | "All or none" is not tested | mutant survives | fixed in c79e32b |
| Q8 | minor | `retention_finished_jobs` | The test gives all events of a job one date | `max` to `min` survives | fixed in c79e32b |
| Q9 | minor | `test_retention.py` | No bill or charge is seeded for "bills do not change" | read | fixed in c79e32b |
| Q10 | minor | `retention_appointments` | `not b.simulated` is not tested | mutant survives | fixed in c79e32b |
| Q11 | nit | versions, `start_conversation` | The publish lock and the hold by version number are not tested | mutants survive; foreign keys stop harm | fixed in c79e32b |

Verdict: changes needed.

### The fix pass (one builder; each fix read by the orchestrator)

Every named mutant now dies (39 tried). **C5 kept as a match:** the key is a SHA-1, which PostgreSQL has only in an extension that no migration of ours makes. The match is stricter now (only rows the receptionist made, and for erasing
only the booking nearest in time). Left of S2: a member can still delay a file's deletion, and a file sent over 90 days ago and read again lately can be due. GitGuardian's finding is an invented password in `test_retention_script.py`, not a secret.

## Verification

Run by the verifier at d24bd6a, 2027-01-01, with invented data on throwaway databases: `scripts/retention.py` by its owner's address, and the real worker process (`python -m aibos_workers --lane background`). Outputs: `tasks/evidence/T384/verify-*.txt`.

AC 1: pass: `report`, then a worker's pass with the switch off, over three salons (6,005 old chats, 180,012 messages): every table the same but two (the billing tick wrote that my invented bill could not be closed; no row went), its counts equal the report's. `on` with "yes" and with another database's name: "It was not turned on", exit 1. After the right answer the counts of what went equal the report's in both salons that ran whole (chats 2, files 1, drafts 2, contacts 3, messages 5, ...).
AC 2: pass: 11 kinds, each one day too old and one day too young: every old one went, every young one stayed (`left 0`, `missing 0`); the old file was gone from the real storage (`StorageMissing`), the young one there (`10 bytes`), and only the old one's row was marked.
AC 3: pass: while one salon was cleaned, another with the same old data kept all 56 tables the same. As the job of X: X's rows went, Y's did not. Periods of 1, 29 and 29.99 days: `22023` for all nine kinds. Of 27 functions the job role may call 5, the worker's login 2, every other role 0; erase, switch and a plain delete: `42501` for each login.
AC 4: pass: the worker was killed (SIGKILL) with 1,600 of 6,000 chats gone: 4,400 left, 0 half deleted. Started again, it went on after 66 s. `off` during the run: 3,000 left, the same 4 s later, 0 half deleted. `on` again: 0 chats, messages, events and customers left.
AC 5: pass: `python -m tests.load.retention`, 300,000 old messages deleted in 46 s: a message stored 95% under 17.9 ms (20.9 without), the inbox opened 95% under 24.2 ms (30.5 without).
AC 6: pass: before and after a worker's deletion: billing tables, usage and log `changed tables = []`; model calls keep ids, costs and times; "סקירה", the waiting count and the spend of 24 hours are the same.
AC 7: pass: stayed with a chat 800 days old: a customer with a coming Google booking, one with a coming diary appointment, a chat whose last word was 3 hours ago; also a blocked customer.
AC 8: pass: `erase`, then a search of all 644 columns of 66 tables for name, number (also as she wrote it), words and WhatsApp id: `NOTHING`, for a past customer, a coming diary appointment (refused until cancelled, also with `--calendar-cancelled`), a coming Google booking (refused, then with the flag), a changed number (erased again with the old one), no number (`--contact`). The same number at another salon stayed. The log: `nobody|customer.erased|business` and counts.
AC 9: pass: `python -m tests.load.large_index`, 300,000 rows: a write waited up to 247 ms beside a plain build, 4 ms beside a concurrent one. A build whose connection was cut: `check_indexes.py` named it, exit 1; after the runbook's repair exit 0. The narrowed test passes a lone statement and fails four other uses.
Also tried: a period of 7 or 29 days stops the worker and the script with a clear line; `report` on the shared stack says the migration is missing and changes nothing.
Limits: a killed run is counted as a failed job and raises the `job_failed` alert; the migration has been on throwaway databases only, and a fresh `supabase db reset` with a `concurrently` file was not tried, as none exists.

## Outcome — written by the orchestrator

- Pull request: #254. After the verification: a missing type in one test (it stopped six CI legs), and an empty `RETENTION_ADMIN_DATABASE_URL` is now refused.
- Deletion is off. Turning it on, for any database, needs a new yes of the owner.
- Added to `BEFORE_PILOT.md`: turning it on, a real file storage, a screen for erasing, yearly billing against 365 days.
- Docs, rules or skills changed because of what we learned: ADR-053 (replaces ADR-018 point 7), `.claude/rules/database.md`, the `db-migration` skill, `large-tables.md`, `keeping-data.md`.
