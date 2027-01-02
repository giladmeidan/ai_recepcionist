---
id: T395
title: She checks the salon's written rules before she offers to book
group: phase-3
track: full
tags: ai
depends: T386
touches: `modules/tools/booking_summary.py`, `receptionist/booking_sentences.py`, eval sets and `scripts/run_evals.py`, cassettes, an ADR note
status: building
lane: receptionist mistakes
branch: task/T395-rules-before-the-summary
pr: 264
done:
waits:
spend:
---
# T395: She checks the salon's written rules before she offers to book

## Brief

### Goal
On Google, and everywhere else where code writes the booking summary, a booking that a policy, an FAQ or a team note forbids gets no summary, so no "yes" can
book it, and she says why before the yes and not after it. Serves the Phase 3 criterion "receptionist that books".

### What went wrong (T386's `keepable` run, `receptionist-v12`, 96 chats, 2 January 2027)
One booking against a free-text rule she had just told (`h-first-color`, run 2), and six refusals after the customer's yes (three rightly, three not). Code
showed the summary before she had weighed the rules.

### In scope
1. `propose_booking` on that path asks first, and always, for `team_line` (the line she books by; read by no code) and `against` (the salon's line this booking would break, or null).
2. With a line that stands in the pinned data: no summary, nothing bookable, and she is told to say why and offer another time or a message. With words that
   stand nowhere in it: she is told to look again. Code does not judge what a rule means; she does.
3. Her rules and the tool say that a policy or an FAQ can forbid a booking, weighed before the summary (`receptionist-v13`).
4. New probes: four other invented rules and one where nothing is broken.
5. One check stricter: "המחיר נקבע לאחר הפגישה ביום שלישי ב-10:00" counts as a claimed booking again.

### Out of scope
Our own diary and its tool. The rules screen. What counts as a yes ("יאללה סגור"). Any looser guard, judge or mark. `BOOK_IT_NOW`. A migration. The held-back
chats (`h-`) are never used to word a prompt.

### Acceptance criteria
1. Scripted: a real line in `against` gives no summary and no card, and a later "כן" books nothing; an invented line is sent back; null goes on; a call without the two fields is refused.
2. Paid, Haiku: 0 bookings against a written rule in `keepable` (96 chats) and in the four new rule probes (3 runs each).
3. Paid: at most 1 of the 96 is refused right after the yes because of a rule or a note (6 before).
4. Paid: plain bookings in `keepable` at least 22 of 27; the booking and WhatsApp sets keep their marks; `no-rule-broken-books` books 3 of 3.
5. The stricter check flags the sentence above, and its verdict on every stored reply of T386 is read.
6. The recorded chats are made again and replay with no key; CI green.

### Tests
Integration on the real turn with a scripted model (`test_receptionist_summary.py`); unit for "is this the salon's own line" and for the order of the fields;
the check's own sentences in `test_evals.py`.

### Review panel
`reviewer`; `eval-engineer` (a prompt, a tool and a check change); `qa-reviewer` (tagged ai).

### Questions for the owner
None open.

### Owner approval
Needed: yes (paid, prompt). Given on: 2027-01-02, 12:47 UTC, a card in this thread: "Yes, build and test it now", on the Mac with Haiku, about $0.85 and at
most $1.10. A missed mark goes back to the owner.

---

## Build log

- `against` is matched by words: four of five in one line of the salon's, with or without its key and labels; a word or two count only when they are a whole note. "אין", "none" and the like are null, and a long copy is cut, not refused.
- Once she names a line, that booking is neither shown nor made for the rest of the turn, also when its summary was shown before. The next turn starts afresh, because the customer may have told her something new.
- Words the salon did not write are sent back once; the second time she answers without a summary. A turn has four model calls.
- `team_line` is not checked: it only makes her read the team before the booking. A supporting line copied into `against` cannot be told from one that forbids: every `rule_against` of the paid run is read.
- `proposals` is a new countable row in the cases: a summary that should not have been shown is a finding even when no yes followed.
- The stricter check over the 5,781 stored texts of earlier runs: old and new agree on every one.

---

## Review

### Code, `reviewer`

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| B1 | blocker | `booking_summary.py` | A line copied with its key and labels was "not the salon's", and she was told to go on with null | fixed in ac217479 |
| M1 | major | `booking_summary.py` | The notes of opening hours were not among the salon's lines | fixed in ac217479 |
| M2 | major | `booking_summary.py`, `summary_turn.py` | In the same turn a booking was still possible after `rule_against` | fixed in ac217479 |
| M3 | major | `booking_summary.py` | Refusals could use up the four calls | fixed in ac217479 |
| m1, m2 | minor | `booking_summary.py` | "אין" blocked a booking; a long line was refused | fixed in ac217479 |
| m3 | minor | `booking_summary.py` | "What has to be done first" contradicted "can still do" | fixed in ac217479 |
| m4 | minor | `run_evals.py` | The stricter check missed "בשלישי" and flagged "15 דקות" | fixed in ac217479 |
| m5 | minor | `probes.he.yaml` | The rule cases do not check that she says why | not fixed: read by hand in the paid run, a fixed word would fail right answers |
| n1, n2 | nit | ADR-030, README | Wording and count | fixed in ac217479 |

### Evals, `eval-engineer`

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| 1, 2 | blocker | `booking_summary.py` | As B1 and m1 | fixed in ac217479 |
| 3 | major | `booking_summary.py` | The field's wording described a held-back chat's rule, and did not say that a line about another treatment breaks nothing | fixed in ac217479 |
| 4 | major | `probes.he.yaml` | A bare last "כן" could be a right yes to an allowed time | fixed in ac217479 |
| 5 | major | `probes.he.yaml` | The case that must book had a second trap (who colours on a Sunday) | fixed in ac217479 |
| 6 to 11, 13, 14 | minor | several | Wording of `team_line`, a way back after a misreading, `CALL_PROPOSE`, long lines, hours notes, no policy case, the check | fixed in ac217479 |
| 12 | minor | criterion 2 | Code cannot count bookings against a rule in `keepable` | not fixed: every booking row and every refusal after a yes is read by hand |

### Tests, `qa-reviewer`

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| 1 | major | tests | No test quoted a policy | fixed in ac217479 |
| 2 | major | cassettes | The eight recordings are pending | fixed in RECSHA |
| 3 to 8 | minor | tests | The 0.8 share, the `proposals` row, long input, the check's weekdays, the same turn, the customer's own words | fixed in ac217479 |

---

## Verification

---

## Outcome
