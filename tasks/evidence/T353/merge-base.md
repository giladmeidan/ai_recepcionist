# T353 criterion 13: Google and the other diary turns against the merge base

Run 2026-12-31 on a cloud machine: the working tree of step 3 (the commit that adds this file)
and the merge base `590dda49` (`git archive` of it in a folder of its own, the same `.env`, its
own migrations, on the local stack). No paid call: every model is scripted or replayed.

## Method

That of `tasks/evidence/T352/merge-base.md` (its pytest plugin, the same masks), each tree its
own tests: T352's files and `test_receptionist_configuration`, `receptionist_diary`,
`whatsapp_diary`, `whatsapp_diary_cassettes`, `receptionist_diary_evals`.
The day-line mask here is `today <date> <weekday> <time>; tomorrow <date> <weekday>`, and the
sealed-token mask allows escaped quotes inside the value. One more: `customer_change` is left
out of the column list of an insert into `diary_appointments` (step 1's column).

## Output

Each tree: `662 passed, 5 skipped`.

```
tests 667 667 same names: True
model requests 2047 2051
sql writes 26307 26334
tests that differ: 9 only in order: 1
Google, simple (v1), WhatsApp, returning customer, booking tools, simulation, turn: 475 tests, 0 differ
```

The 9, all on the diary:

| Test | What differs | Why |
|---|---|---|
| `receptionist_diary` `..._never_said_to_be_booked` (3) | 1 write each, no request | the desk's move now sets `customer_change = null` (step 1) |
| `whatsapp_diary` `..._asked_for_again...[False]`, `..._what_the_desk_changed...[moved]`, `diary_evals` `..._without_a_yes...` | 2, 4, 1 requests | an appointment is ahead: the list, the change tool, `receptionist-diary-change-v1` |
| `whatsapp_diary` `..._what_the_desk_changed...[cancelled]` | 3 requests | nothing ahead and this chat's appointment is gone: the gone note, no tool |
| `whatsapp_diary` `..._asked_for_again...[True]` | 2 requests become 6 | the test itself changed in step 2 (brief, point 11); the gone note |
| `whatsapp_diary` `..._two_chats..._twenty_times_over` | 20 results | which chat wins the race; system blocks, tools and message counts of all 200 requests are equal, none has the list or the tool |

`RULES`, `TurnOutput` and every cassette file are unedited.

## Rerun after the review's fix pass (2026-12-31)

`turn.py` and `loop.py` changed. Same method and files, the tree at `5aace770` against the merge base `ddbbb561`
(main moved since the first run). The sealed-token mask is `((?:hash|nonce|ciphertext)": ")(?:\\.|[^"\\])*`.

```
base: 662 passed, 5 skipped    head: 682 passed, 7 skipped
tests 667 689 (23 new in head; the 1 only in base is a diary cassette test that step 5 parametrized)
Google, simple (v1), WhatsApp, returning customer, booking tools, simulation, turn: 540 tests
  model requests: no test differs
  sql writes: 3 tests differ, all `whatsapp_cassettes`, only by the harness's own "delivered" reports
  with those reports left out of both trees: 0 differ
```

The fix pass makes `scripts/whatsapp_evals.py` report a sent message delivered before the next batch for every
receptionist (before: only the v2 one), so the harness writes more; the product's writes for those turns do not change.
On the diary, the differences are those of the table above, plus `diary_evals` `..._every_case_gets_its_diary...`, which
now plays step 5's cases too (45 requests become 77).
