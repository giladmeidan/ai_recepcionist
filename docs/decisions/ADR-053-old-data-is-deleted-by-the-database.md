# ADR-053: Old data is deleted by bounded database functions, behind a switch in the database

## Status

Accepted, 1 January 2027 (approved with the T384 plan; the owner's yes: "build it, deletion stays off"). Turning the
switch on, for any data, needs a new yes of the owner. Replaces point 7 of ADR-018 ("No `CONCURRENTLY`"), and narrows
ADR-018's test with it.

## Context

Chats, names, numbers and uploaded files were kept for ever. Deleting them is not reversible, and it reaches rows of
many modules that must go together. No role of ours holds DELETE on a tenant table, and a job's writes are the boundary
that ADR-020 and ADR-044 guard. Customers write at all hours, so deleting may not hold a salon up. And a plain
`create index` on a large table stops its writes, while a test forbade the other form.

## Decision

1. **The switch is a row, `private.retention_switch`; no row is off.** Only the database's owner can write it
   (`scripts/retention.py on`, after the numbers and the typed host and database). Each function that deletes for the
   daily clean-up refuses without it. So no environment line, and no copied one, turns deletion on. Off, the clean-up
   only counts.
2. **What is due is said once for each kind**, by an owner-only function that the count and the deletion both read. So
   a report can never promise less than what goes. When in doubt a row stays.
3. **The periods are settings of the worker** (`RETENTION_*_DAYS`), passed in by each call; the database refuses one
   under 30 or over 3,650 days, whoever asks.
4. **No role gets DELETE.** A salon's rows: `SECURITY DEFINER` functions for the job role alone, the salon only from
   the job's own business, never an argument. Across salons (which are due a look; the queue's finished jobs): the
   worker's login alone. Everything else: nobody but the owner.
5. **Erasing one customer is its own function, for the owner only.** It is the one path below 30 days, and it works
   with the switch off: a request cannot wait, and needing the daily deletion for it would delete far more. It refuses
   while she has an appointment to come, or is blocked. Nothing tells us that an event in Google Calendar was
   cancelled, so the owner may say that it was; not for our own diary. What she booked with another number goes. What
   was left under that number in another chat stays, because the number may be her daughter's; the owner is told how
   many there are. It writes one audit row with counts, as SQL: the second exception to "only `record` writes
   `audit_events`".
6. **The clean-up waits for nobody.** It locks with `skip locked`, looks again after the lock, and only tries the app's
   advisory locks (a contact's identity, the Brain's writes, publish, and the new `snapshots.drafts`, which whoever
   pins a snapshot takes shared). What is in use goes another day.
7. **A kept row may outlive what it points at:** a booking and a model call lose their chat's id. Bills, usage, the
   audit log and `llm_calls` lose no row.
8. **A migration may hold `create index concurrently` or `drop index concurrently` as its only statement.** The
   Supabase CLI (3.4.0) runs such a file without a transaction, also when other statements stand beside it; a failure
   then leaves the first ones in place and the file unrecorded. One statement in the file is what keeps "all or
   nothing".
9. **What the publish gate reads stays.** The full run a short test builds on, and its version, are kept for each
   prompt version, whatever their age. The SQL repeats the rule of `_BASE` in `simulation/service.py`.
10. **A member cannot make a file due.** UPDATE on `knowledge_sources` is by column, for what the app writes as a user.
    A file is old only when the day it was sent, which they cannot write, is old too.

## Consequences

Good:

- A mistake in a setting, or code on any login of ours, cannot turn deletion on or delete a young row.
- 300,000 old messages of one salon go in 46 s, and storing a new message and reading the inbox get no slower
  (`tasks/evidence/T384/`).

Bad:

- Much of the rule lives in SQL, beyond "no business rules in functions": a new table with a customer's data must be
  added there, and only a test that reads every column for her name says when it was forgotten.
- A booking and its row in our diary are matched by number and time, not by a key. The key is a SHA-1, which PostgreSQL
  has only in an extension that our migrations do not make.
- Once on, the worker can delete a salon's rows older than 30 days by passing short periods. The switch and the floor
  are the limits, not the settings.
- Erasing needs the owner at a terminal. There is no screen for it.
- Not reached: what somebody else wrote about her in another chat, the salon's own Google Calendar, backups. A one-way
  code of a booking stays in the usage ledger.
- An interrupted concurrent build leaves a broken index: `scripts/check_indexes.py` must be run after each.

## Alternatives considered

- **A DELETE grant and policy for the job role.** A handler's mistake could then delete anything of a salon, of any
  age.
- **An environment setting as the switch.** One copied `.env` would delete a database.
- **Cascades from the contact or the chat.** Short, but any delete then reaches rows nobody listed, bills among them.
- **Partitions by month.** Fast to drop, but a chat's rows do not share an age, and the isolation tests refuse
  partitioned tables today.
- **Blanking names and numbers instead of deleting.** The free text of a chat holds them too.
- **Two new indexes for the deletion.** Measured: 41 s with them, 45 s without; not worth their cost on every write.

## Revisit when

A hosted database is chosen (backups and who its owner is), a salon must erase a customer from a screen, or one salon's
run no longer ends within a day.

## Note, 2027-01-02 (T354: a salon that switched calendars)

- A booking and a row of our diary that a switch joined (`diary_copies`, by the event's id) are one appointment for certain.
  The match by number and time stays for a booking that was never copied, and never for one that is known.
- While the salon books in Google, the owner's word that an appointment was cancelled there also covers the row our diary
  still holds: nobody can cancel it here. While it books in our diary, only the diary's word counts, as decided.

## Note, 2027-01-02 (T394: a deletion that does not wait for the switch)

- **A waiting request that is over is deleted with the switch on or off** (the owner's yes, T394-1). The switch and the
  floor of 30 days protect data that is still of use; a request whose days passed is of none, and holds a name and a number.
- `private.waitlist_clean()` takes no argument, so no setting and no caller can widen it: it deletes, in the job's own salon,
  requests whose last day passed by the salon's own midnight, and those for any time whose visit came since. A time zone the
  database does not know counts as the latest one on earth.
- It is the first step of `retention.clean`, in a transaction of its own, and is in neither the counts nor the log of old data.
- `private.erase_customer` is in a new version: her number's requests go, and the count is `waitlist`.
