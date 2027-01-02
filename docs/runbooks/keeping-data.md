# Keeping and deleting data (T384)

**Deleting old data is off** in every database until its owner turns it on. Turning it on, for any data, needs the
owner's yes for that database. Why it is built so: ADR-053.

## What is kept, and for how long

| Setting (days) | Default | What goes |
|---|---|---|
| `RETENTION_CHATS_DAYS` | 365 | A WhatsApp chat with nothing new, its messages; then a customer with nothing left |
| `RETENTION_APPOINTMENTS_DAYS` | 730 | Appointments, from their end |
| `RETENTION_PRACTICE_DAYS` | 90 | Practice chats, simulation runs, drafts |
| `RETENTION_FILES_DAYS` | 90 | An uploaded file, from when it was sent and read. Its text stays |
| `RETENTION_SUGGESTIONS_DAYS` | 365 | Rejected suggestions, and the history of a deleted fact |
| `RETENTION_VERSIONS_DAYS` | 365 | Published versions that were replaced and that nothing uses |
| `RETENTION_JOBS_DAYS` | 30 | Finished background jobs |

**The waiting list of our diary keeps nothing old** (T394). A request goes as soon as it ends: a booking or a move that
answers it, "הסרה", or its last day, at the latest a day later. The worker's daily look deletes those whose days passed,
**with deletion off too**; it is not part of `on` and `off`, and no setting changes it. There is no undo and no history.

Between 30 and 3,650 days; the worker does not start with another number. Bills, usage and the log are never deleted.
These always stay: the live version, a blocked customer, the newest test results, and the full test a short test
builds on with its version. They decide whether a draft may be published.

**When billing is live**, keep chats and appointments at least as long as the longest billing cycle in use plus a
month: 62 days for a monthly one, 396 for a yearly one. The default of 365 days for chats is too short for a yearly
cycle. With less, the check that a closed period's usage is complete does not see what was deleted. Bills do not
change.

**The worker deletes by its own settings.** The script prints those of the computer it runs on. When they differ, the
script's numbers are not the worker's.

## The commands

```
uv run python scripts/retention.py report
```

Changes nothing. Says whether deletion is on, and how much is due in each salon (ids and numbers only).

```
uv run python scripts/retention.py on
uv run python scripts/retention.py off
```

`on` shows the same numbers and asks you to type `host/database`. From then on the background worker deletes what is
due in each salon once a day. It is for good: make a backup first. `off` works at once, and a run in progress stops at
its next step. What was deleted does not come back.

```
uv run python scripts/retention.py erase --business <salon id>
```

Erases one customer who asked for it. It asks for her number, shows how much is hers, and erases after you type
`erase`. It works with deletion off. For a customer whose number WhatsApp did not give, add `--contact <her id>`.

It refuses, and changes nothing, when:

- she has an appointment to come in our own diary, and the salon books there: cancel it first;
- she has one in Google Calendar: cancel it there, then run it again with `--calendar-cancelled`. Nobody tells this app
  that an event was cancelled there, so you say it. While the salon books in our own diary it does nothing for an
  appointment in that diary;
- the salon went back from our diary to Google, and our diary still holds an appointment of hers to come (T354). It can
  only be read there, so `--calendar-cancelled` covers it too: cancel it in Google first. If the salon went back without
  copying, it is not in Google: tell her, then use the same option;
- an appointment of hers was copied to Google, and was cancelled here after the salon came back to our diary (T354):
  its event may still stand there, and nobody can remove it for you once she is erased. Delete it in Google, then use
  the same option;
- she is blocked: unblock her first (the block is kept so that it holds);
- she is being answered at that moment: try again in a minute.

Her number's requests on the waiting list go too (`waitlist` in the counts).

It also erases what she booked with another number, and says how many such numbers there were. It does not say which.
Perhaps one was her daughter's, and perhaps one is her own old number. Ask her. If it is hers, run `erase` again with
it: a name and a message left under that number in another chat stay until then.

It does not reach what somebody else wrote about her in another chat, the salon's own Google Calendar, or backups made
before. Delete her from the calendar by hand, and erase her again after restoring an older backup.

**After a switch between Google and our diary** (T354) she may be in both. Moving to our diary deletes nothing in
Google. Going back copies every appointment ahead to the salon's Google, with the name, phone and treatment, also of
customers whom the staff typed in and who never wrote to us. So look for her in the calendar by name and by phone,
whichever diary the salon uses now. In our own tables an appointment that moved is found with its booking.

The commands use the local stack. For another database, put its owner's address in `RETENTION_ADMIN_DATABASE_URL` in
the shell, never in `.env`. The user, host, port and database are always shown first, and never the password.

## Good to know

- The worker looks at each salon once in 23 hours. A run stops after 15 seconds and goes on later, so a large first
  clean-up takes several rounds.
- What is in use at that moment stays until the next day.
- The log line is `old data looked at`, with the salon's id, `count` or `delete`, and numbers by kind.
- Waiting requests that were deleted are a line of their own, `waiting requests that were over are deleted`, with the
  salon's id and how many.
- Until the migration `20270101190000_retention.sql` is applied, the background worker logs two warnings every 15
  minutes (the salons, and the queue's finished jobs) and does nothing.
- After old chats are gone, "סקירה" has nothing to compare this week with in a salon that had no newer ones, and a
  suggestion that was rejected more than a year ago may be suggested again.
- A new table that holds a customer's data must be added to `private.retention_drop_chats` or
  `private.erase_customer` in the same migration.
