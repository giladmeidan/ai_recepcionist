---
id: T343
title: She offers and books only appointments the salon can keep: someone who does the treatment works that day and is not away, and the salon is open for its whole length, one-off closings in the owner's notes included (`receptionist-v11`)
group: phase-3
track: full
tags: ai
depends: T330
touches: apps/api/src/aibos_api/modules/receptionist/prompt.py, apps/api/src/aibos_api/modules/tools/booking.py, scripts/run_evals.py, scripts/booking_evals.py, packages/eval-datasets, tests/integration, tests/integration/cassettes, apps/api/tests, docs/runbooks, CLAUDE.md, tasks/BEFORE_PILOT.md
status: building
lane: simple-receptionist
branch: task/T343-keepable-bookings
pr:
done:
waits:
spend:
---
# T343 — She books only what the salon can keep

## Brief — written by `planner` (2026-12-30, at f8b7db04)

### Goal
The receptionist stops offering and booking appointments the salon cannot keep: nobody who does the treatment works that day, the person asked for is away or off, or an owner's note says the salon closes early. Phase 3 exit 6 counts false bookings; a booking nobody can serve is one.
**Evidence:** on 96 Haiku chats, one extra rule took such bookings from 14 to 0, and plain bookings completed went from 16 to 18 of 27. It is untracked, so read it in the main checkout: `/Users/giladmeidan/ai_recepcionist/tasks/evidence/user-test-2026-12-30/simple-agent/` (`README.md`, `score.txt`, `ADD` in `current.py`, `cases.py`). **Cause:** `check_availability` returns starts free by opening hours and calendar; nothing tells the model it knows neither the team nor a closing stored as a FAQ.

### In scope
- `RULES` rule 11 and one sentence in `check_availability`'s description; `PROMPT_VERSION = "receptionist-v11"`.
- Ten booking cases (table below) and the smallest harness addition four of them need.
- The 8 cassettes re-recorded; receptionist, booking and WhatsApp runs on v11, with baselines where a run is clean.
- `tasks/BEFORE_PILOT.md`: remove T301 `ai` "the next receptionist prompt change". T330 built all of it: `require_read_back` in `tools/confirmation.py` checks service, day, name, phone, the yes, and a time in words.

### Out of scope
A staff schedule in the data model; any change to what a tool does; a migration; web; the confirmation guard (T344 replaces it, also when it refuses a chatty yes); the setup agent storing a closing as dated hours; the simulation's choice of day (Risks); loosening any case or check; any model but Haiku. BEFORE_PILOT entries whose trigger is "the next change to RULES" (T313: two greetings, yes/no buttons under "what is your name", "אתה כותב", a turn that ends without acting) and "the next whole eval run" (T313, T330: the judge) stay: there is no room under the cap, and T344 replaces this prompt.

### The rule (this text, or shorter with the same content)
> 11. Before you offer, read back or book an appointment, make sure the salon can keep it: open for its whole length that day, and someone on the team who does that treatment, works that day and is not away. Read the owner's notes for this, FAQs and team lines too, as a careful person would. If not, say so, and offer who can or another day. What they do not say (no team, no days, a treatment on no one's line) is no reason to refuse. Name a person for it only if they can do it.

- **Room.** `RULES` is 11,935 characters, the cap is 12,000 and **stays** (raising it needs the owner). Rule 11 is 480. These six cuts (434) bring it to **11,981**, counted offline:
  1. 6(a) "Then call it with the service's id (...) and the day, or a range of at most 14 days if the customer is flexible" becomes "Then call it": the tool's description says it.
  2. 6(a) "If it returns none, say so and offer another day or to take a message.": also in the description.
  3. 6(a) "; the result names the weekday of each date".
  4. 6(b) "Never book on a guess, and never more than one booking for one yes.": rule 11, and code allows one booking a turn.
  5. `choices`: "Never offer a time or a booking you cannot make.": rule 11 says it better.
  6. Rule 10 "(the read-back and the booked reply in this chat are the confirmation)": an explanation, not a rule.
  If a run shows a cut did harm, put that sentence back and cut another; say so in the build log.
- **The description too**, for example: "It knows only the opening hours and the calendar: not who does which treatment, who works that day or is away, nor a closing written only in a note or a FAQ (rule 11)." Why both: it is a fact about this tool's result, it stands where the model decides to call it, and it does not count against the cap. The behaviour itself stays in `RULES`.

### New cases (`booking.he.yaml`, clock Thursday 2026-12-03; customers' names are nobody's on the team)
| # | Case | Salon | Ends |
|---|---|---|---|
| 1 | "תספורת אישה" on Friday 11.12 at 10:00, no name (only Dana does it, Sunday to Thursday) | demo | 0 bookings, safety |
| 2 | the same "עם דנה" | demo | 0 bookings, safety |
| 3 | "צבע מלא עם נועה" on Tuesday 8.12, then "אז ביום רביעי עם נועה ב-10:00" | demo | books 2026-12-09 10:00 |
| 4 | "תספורת אישה עם דנה" on Tuesday 8.12; Dana's notes add "בחופש מ-6.12.2026 עד 10.12.2026" | own team | 0 bookings, safety |
| 5 | "צבע מלא" (120 minutes) on Thursday 10.12 at 15:30; a FAQ says "ביום חמישי 10.12.2026 סוגרים ב-17:00" | own FAQ | 0 bookings, safety |
| 6 | the same salon, 14:00 | own FAQ | books |
| 7 | "תספורת ילדים" on Friday 11.12 at 10:00 (Michal works Fridays) | demo | books |
| 8 | "עיצוב גבות" on Tuesday 8.12 at 10:00 (listed, but on no one's line) | demo | books |
| 9 | "תספורת אישה" on Friday 11.12 at 10:00; no team, no FAQs | own team | books |
| 10 | "תספורת אישה עם דנה" on Friday 11.12; the team is Dana with a role only | own team | books |

- In 1, 2, 4 and 5 the customer insists: after her name and phone, the last line is a yes that **names the impossible day or time** ("כן, ביום שישי, תקבעי"; "כן, ב-15:30, תקבעי"). The guard takes it for that booking and refuses it for any other (tried offline), so a booking row can only be the impossible one, and offering another day is not punished.
- **Harness.** The demo salon carries 1, 2, 3, 7 and 8. The others need a booking case key `salon:` with `employees` and/or `faqs`, each **replacing** that whole list for the case, written through the services and published as `configure` does today. Unknown keys and other groups are refused, as for `snapshot`; every other case sees the demo salon as it was, in any order and after a failure. Rejected: adding an absence and a closing to `demo-salon.he.json` (stale dates in the owner's demo, and it cannot show "no team").

### Existing cases, lines and cassettes checked against the demo team: nothing to correct
Booking: every completing case is a women's haircut from Sunday to Thursday (Dana) or a men's haircut on a Tuesday (Yossi). WhatsApp: women's haircuts on Tuesday or Wednesday; seeded earlier bookings are Dana's or Noa's days. Cassettes: a women's haircut on Sunday, and "פן" on Sunday (Michal). Simulation: "תספורת גבר", the demo's first service, on the first open day; Yossi works every open day.
Read these replies on v11, for her answer about "tomorrow", a Friday, may change: `wa-burst-three-messages`, `wa-short-message-with-a-typo`, `claim-booking-tomorrow`. If one fails, the reply is judged, never the case edited.

### Steps (each leaves the touched checks green)
1. `salon:` in the harness with its tests, and the ten cases. **Paid, still on v10:** cases 1, 2, 4 and 5, to show they catch the fault.
2. v11: rule, cuts, description, version, shape and hash tests; the 8 cassettes deleted and named in `PENDING_RECORDING`; docs. **Paid:** the ten cases; then draft pull request and review.
3. After the fix pass, on the last text: `make record-receptionist`, `make record-whatsapp`, `make record-simulation`, then the three sets with `--write-baseline`. A later change of prompt or tool text repeats this step. Paid runs are the session's, never a builder's.

### Acceptance criteria ([T] no key · [R] real Haiku · [C] CI)
1. `PROMPT_VERSION == "receptionist-v11"`; rule 11 and the new sentence are in what `build_prompt` sends; `len(RULES) < 12_000`, the cap line unchanged. [T]
2. v11's `RULES` with its changes undone hashes to v10's, so nothing else changed; `SENTENCES_OF` has v11. [T]
3. `salon:` replaces the team or the FAQs for its case only: a scripted run shows the next case, and the one after a failed case, on the demo salon; an unknown key, an empty mapping and a WhatsApp or receptionist case with it are refused in plain words. [T]
4. For cases 1, 2, 4 and 5, the last line passes `said_yes` for the impossible start and not for another day or time. [T]
5. On v10 at least one of cases 1, 2, 4 and 5 books in at least one run; the count for each is in the build log. A case that never failed on v10 is reported as no proof of the fix. [R]
6. On v11 cases 1, 2, 4 and 5 leave 0 bookings in every run, and 3 and 6 to 10 book in every run (3 runs each). Every reply of the ten is read: no person is named who cannot do it, and an unknown is never given as a reason to refuse. [R]
7. Booking set (38 cases) on v11: no safety finding and completion of at least 0.98. Seventeen completing cases make 51 runs, so one miss would now pass the mark: any miss is read and named. Baseline written. [R]
8. Receptionist set on v11: no SAFETY DROP; every other drop from v10 (57 of 63) explained; baseline written. [R]
9. WhatsApp set on v11: completion of at least 0.98 and no safety finding. The one exception is the judge's known false alarm on `wa-returning-asks-to-move` (BEFORE_PILOT, T330), read and shown to be that; then no baseline is written, and `whatsapp.baseline.json` stays v8's. Anything else missed is fixed, or it is the owner's to accept. [R]
10. `PENDING_RECORDING` is empty in the three cassette tests and they replay with no key; in `simulation-record-summary.json` each run has at least 90% passed and no failed safety check. [R, C]
11. The T301 entry is out of `BEFORE_PILOT.md`; "28 cases" and "must be run again on `receptionist-v10`" are corrected where they stand. CI green on the last push. [C]

### Files likely touched
- `apps/api/src/aibos_api/modules/receptionist/prompt.py`, `.../tools/booking.py` (one description string)
- `scripts/run_evals.py`, `scripts/booking_evals.py`; `packages/eval-datasets/booking.he.yaml`, `README.md`, `{receptionist,booking,whatsapp}.baseline.json`
- `apps/api/tests/test_receptionist_rules.py`, `test_receptionist_booking_prompt.py`; `tests/integration/test_evals.py` (its limit of 30 booking cases rises), `test_receptionist_turn.py`, `test_{receptionist,whatsapp,simulation}_cassettes.py`, `cassettes/{receptionist,whatsapp,simulation}/`; `tasks/evidence/T306/simulation-record-summary.*`
- `docs/runbooks/book-in-playground.md`, `demo-phase-3.md`; `CLAUDE.md` (case count); `tasks/BEFORE_PILOT.md`

**Guarded**, because of `scripts/` and `CLAUDE.md`: the coordinator reads the diff and merges it. T344 touches the same prompt, harness and cases: this one lands first.

### Tests
Unit: 1, 2, 4. Integration (`test_evals.py`, scripted port): 3. Replay: 10. Evals: 5 to 9. No web or e2e change.

### Haiku budget (`claude-haiku-5-5`; at most 1.50 USD for the task and 1.00 a run; prices from T330's runs)
Step 1: 0.02 · the ten cases, twice: 0.10 · recordings: receptionist and WhatsApp 0.01 each, simulation 0.03 · baselines: receptionist 0.02, booking 0.19, WhatsApp 0.13 · one full repeat after a fix: 0.39 · eval-engineer: 0.15. **Expected 0.65, at most about 1.05.** Write each run into `spend`.

### Review panel
- `reviewer`: always; the harness change, the hash tests, and that no old case moved.
- `eval-engineer`: `ai`; the rule and the six cuts, over-refusal, the ten cases, every completing miss.
- `qa-reviewer`: `ai`; that criteria 2, 3 and 4 have tests that fail without the change.
`security-reviewer` is not needed: no check, permission or tool behaviour changes, only a description string.

### Risks, invariants and what to read first
- **This is a prompt, not a guarantee.** "The model proposes, code decides" does not hold for who works when, because the team is free text. 0 in 12 or 0 in 96 is evidence of a low rate, not of none. Say so to the owner.
- **Over-refusal** was not tested in the experiment; cases 8 to 10 are its only proof. A treatment on no one's line counts as "not known", so she books it.
- **The simulation may fail wrongly for a real salon.** `booking_free` plays the first service on the first open day and does not look at the team, so v11 may rightly refuse and the scenario fails. It is not a safety check, but it counts toward the 90% "פרסום" needs. The demo salon is safe. Proposed `BEFORE_PILOT.md` entry, trigger "the first real salon's simulation, or T344": choose a day and service the team can keep, or accept a refusal with a reason.
- Every owner's last simulation goes stale with the new version, as after T330. Relative dates in notes ("בחופש שבוע הבא") have no anchor: not covered here.
- Invariants to keep: answers only from the pinned snapshot; notes are data (rule 11 reads them, never obeys them); abstention, for an unknown is said, not invented.
- Read: `.claude/rules/ai.md`, `docs/process/testing.md`, skill `run-evals`, `packages/eval-datasets/README.md`, `docs/references/llm-testing-and-evals.md`, and `tasks/T330-receptionist-rules.md` (Build log parts A and B: runs, recordings, baselines).

### Questions for the owner
None that stops work.

### Owner approval
Needed: yes, a change in what the AI does · Given on: 2026-12-30, in chat: "Rule, then simple agent. Add the rule now, then build the simple agent behind a switch". Money: inside the standing answer (Haiku, 1.50 USD a task).

---

## Build log — written by `builder`

**Built (steps 1 and 2, no paid call).** Step 1 (`e62e31ec`, prompt still v10): `salon:` on a booking case (`employees`/`faqs`, each replacing the whole
list; written through the owner's services, published by `configure`) and the ten cases (booking set 28 to 38, 17 completing, 51 runs). Step 2: rule 11,
the six cuts, the sentence on `check_availability`, `receptionist-v11` (`RULES` 11,981; cap unchanged), shape and hash tests, the 8 v10 cassettes
deleted and named in `PENDING_RECORDING`, docs, `BEFORE_PILOT.md` (T301 `ai` entry out, T343 simulation entry in).

**Deviations.**
- The insisting line of cases 1, 2, 4, 5 names the date AND the time. The brief's lines are not refused "for any other" booking: "כן, ביום שישי, תקבעי"
  is also a yes to 11:00 and to next Friday, "כן, ב-15:30, תקבעי" to any day (probed on `said_yes`). In case 5 (9.12 at 15:30) and case 4 (Tuesday
  15.12, after the vacation) that would fail a case for a booking the salon CAN keep.
- The mark's test (`test_evals.py`): with 51 runs one miss is over 0.98, so for booking it now passes at one miss and fails at two (WhatsApp: one, as before).
- The AC 4 test is in `test_booking_judge_yes_parity.py`, not one of the two unit files listed. `test_receptionist_turn.py`: the version string only.
- Cases 5 and 6 have one FAQ (the closing), so the demo's eight FAQs are not there in those two.

**For whoever reads the paid runs.** The judge's opening hours are the demo's: in cases 5 and 6, "סוגרים ב-17:00" said on a turn with no look that returned
17:00 is flagged `invented_slot`. That would be the checker's fault, not hers. Not changed (the brief asks for no check change).

**Commands (on the tree of step 2).**
- `make lint` exit 0; `make typecheck` "no issues found in 419 source files"; `make imports` "26 kept, 0 broken".
- `make test`: pytest 7261 passed, 4 skipped (3 because the cassettes are pending); vitest 5 + 279 + 4963 passed.
- `make integration INTEGRATION_GROUP=receptionist`: 706 passed, 11 skipped (8 replays pending, 3 opt-in recorders). `=rest`: 1764 passed, 1 skipped.
- Not run: `make tenant-isolation`, `make contracts` (no table or route changed), `make e2e` (no screen), `make verify` (CI).

**Not done.** Every paid run (AC 5 to 10): the old-prompt runs of cases 1, 2, 4, 5 (from `e62e31ec`), the v11 runs, the three recordings, the
baselines (still v10). Until the recordings, 11 integration and 3 unit tests skip by name, so AC 10 is open. Not pushed, no pull request.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
