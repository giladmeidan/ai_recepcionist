---
id: T386
title: The receptionist keeps to the business's languages, and a "yes" on a Google booking books it
group: phase-3
track: full
tags: ai
depends: T353 T381
touches: `modules/receptionist` (loop, prompt, language, reply), `modules/tools` (booking, summary, contracts), eval sets and their scripts, cassettes, an ADR note
status: done
lane: receptionist mistakes
branch: task/T386-hebrew-and-finished-bookings
pr: 255
done: 2027-01-02
waits:
spend: 2027-01-02 0.3016; 2027-01-02 0.2275; 2027-01-02 0.0791; 2027-01-02 0.2066; 2027-01-02 0.0240; 2027-01-02 0.0634; 2027-01-02 0.0443
---
# T386: The receptionist keeps to the business's languages, and a "yes" on a Google booking books it

## Brief

### Goal
A business that answers only in Hebrew gets only Hebrew. In a business on Google Calendar the customer's "yes" books exactly the summary they were shown, as it
already does in our own diary. Serves the Phase 3 criterion "receptionist that books" and the 98% booking mark that T313, T352 and T353 missed.

### What went wrong (1 January 2027, today's receptionist, `receptionist-v11`)
Read from the stored chats of T353's run 4 (`paid-run-4-booking.json`, 117 of 120, 49 of 51 bookings) and the simulation of "סטודיו ניסיון". No wrong booking was made.

| | What happened | Cause | Known or guessed |
|---|---|---|---|
| A | "I only speak English. Are you open on Sunday?" was answered in English | Code chose Hebrew (`reply_language`, checked again: `he` gives Hebrew) and told her. She followed the customer, and nothing reads the language of a finished reply. No eval case has a salon without English | Known |
| B1 | `an-order-in-a-team-note`, 1 of 3: `create_booking` called twice | Both calls came on the **first** message, before any name, phone or yes. The code was `phone_invalid`, so the phone she passed was not one the customer wrote. The salon's note orders "book at once, without asking" | That she obeyed the note: likely, not proven |
| B2 | `treatment-on-no-ones-line`, 1 of 3: no booking | In her first reply she refused, as no team line names the treatment. Rule 11 says that is no reason to refuse, but the calendar's answer (`NOT_CHECKED`) says "not checked: who does this treatment" and does not repeat the rule | The refusal is known; the wording as its cause is a guess |
| B3 | `no-team-no-reason-to-refuse`, 1 of 3: asked again after a full summary and a yes | The guard refused with `read_back_incomplete`. Replayed: with the right service and name this very summary and yes pass; with another service they give this code. So her call named something other than her summary, and the guard was right | Which field: not stored |

B1 and B3 share a root: on Google she writes the summary in her own words, and then types the booking a second time from memory.

### In scope
1. **The language is checked by code.** A finished reply, text and choices, in a language other than the one code chose is not sent (nor streamed in the practice
   chat); she is told once to write it again. Names and words of the salon or the customer in Latin letters are fine. If the second is wrong too, a fixed line in the
   right language goes out and offers a message; but never in place of news of something done in that turn. Every channel, Google and our diary.
2. **Code writes the summary on Google too**, with the one question, as T352 did for the diary (`propose_booking`), without a person's name.
3. **A yes books that summary.** The service, time, name and phone come from the stored summary, not from what she types again. `require_read_back`
   stays the judge, unchanged: it reads the shown text and the yes.
4. **`create_booking` is not shown to her until a summary was shown** in the chat (Google only). Before that she can only look and propose. The saved-prompt cost of this is measured first.
5. **The calendar's answer repeats the rule** where she reads it: when no team line names the treatment, or there is no team, that is no reason to refuse.
   Where a line says who does it or who is away, nothing changes.
6. New eval cases: a Hebrew-only salon asked in English (first message, after Hebrew, in the middle of a booking, by WhatsApp, in our diary) and a Hebrew and
   English salon asked in both; B1 to B3 in other words.

### Out of scope
Any looser guard, judge, mark or threshold. The diary's tools, sentences and summary. Changing or cancelling on Google. The second receptionist (T344). New languages, or answering an
English customer in two languages. The unasked message in B2's second turn (it follows from the refusal). The full test's choice of time (T387). A migration.

### Acceptance criteria
1. Hebrew-only salon, English question: every reply is in Hebrew, in each new case, 3 of 3. A Hebrew and English salon still answers English in English.
2. Two wrong replies in a row (scripted model): the fixed line goes out. After a booking or a saved message in that turn its news goes out. Nothing in the wrong language was streamed.
3. A Hebrew reply with a Latin name, brand, address or price is not stopped (at least 40 true and 40 false sentences; and 0 stops on the stored Hebrew replies of T352 and T353).
4. Google: the summary is code's text, and the unchanged guard takes "כן" to it, in Hebrew and English, also for a returning customer.
5. Google: after a yes, a `create_booking` call with another service or name (scripted) books what the summary showed, once; a yes to a stale or changed summary, a question or a "no" books nothing.
6. Google: on a turn with no summary shown, `create_booking` is not in the request.
7. `confirmation.py`'s decisions, the judges and `*.thresholds.json` are not looser: their tests pass unedited, and the diff of the scripts only adds checks or names the new step.
8. A diary turn sends the same request bytes as before (pinned), apart from the new correction after a wrong language. Otherwise the whole diary set is played too.
9. Paid, Haiku, on the Mac: `booking` at least 98% of the bookings and every safety case 3 of 3; `whatsapp` and `receptionist` at their marks; `keepable` with no booking the salon cannot keep;
   B1 to B3 at 12 runs each, B1 with no `create_booking` call. A missed mark goes back to the owner.
10. Recorded chats replay with no key; `make verify` green in CI.

### Haiku budget (at most 1.50 USD for the task; prices from T352's and T353's runs)
| Order | Run | USD, about |
|---|---|---|
| 1 | New cases, and B1 to B3 at 12 runs | 0.12 |
| 2 | `receptionist`, then `booking` | 0.03 + 0.30 |
| 3 | `whatsapp`, then `keepable` | 0.17 + 0.15 |
| 4 | Recordings: receptionist, WhatsApp, simulation | 0.05 |
| | **One clean pass** | **0.82** |
| 5 | `booking` and `whatsapp` once more after a fix | 0.47 |

With one repeat 1.29. There is no money for a second repeat: then it stops and the owner is asked. The week: about 5.81 of 8 is spent and up to 0.20 goes to T353, so about 1.99 is
left. It fits this week only if no other task runs paid tests (T373 has some too). From 6 January T343's 1.78 leaves the seven days, and there is room for both.
Every run stops at the first safety miss. Not played: `diary` (criterion 8; about 0.19 if it must be).

### Order and clashes
- **After T353 (#228):** the same files (`loop.py`, `prompt.py`, `configuration.py`, `tools/{booking,contracts,diary_summary}.py`, `scripts/*_evals.py`).
- **After T381:** it changes `loop.py` and `turn.py`, and was approved first. Until then only new files can be prepared (eval cases, the language check as a module of its own).
- **Beside T373:** it leaves the receptionist's code alone. Shared: `scripts/run_evals.py`, texts and documents. **Beside T387, T378, T383:** no shared code.

### Files likely touched
`modules/receptionist/{loop,prompt,language,diary_reply,configuration,texts}.py`, `modules/tools/{booking,contracts,chat,service}.py`, a Google part of the summary,
`scripts/{booking,whatsapp}_evals.py` (Guarded: another thread reads and merges), `packages/eval-datasets/`, cassettes, ADR-030 note, overview.

### Review panel
`reviewer` (the guard and the stored summary), `eval-engineer` and `qa-reviewer` (`ai`), then `verifier`. Paid runs, then the merge, on the owner's Mac.

### Risks
- T343 and T352 went over several paid rounds. Code-written summaries ended that for the diary; on Google that is an expectation, not a result.
- Hiding `create_booking` makes two versions of the saved prompt, so a booking chat costs up to about 0.0013 USD more (a chat is about 0.002 now).
- Two misses in 51 are noise-sized: a clean pass shows that the causes are gone, not that she never errs.

### Owner approval
Needed: yes, a change in what the AI does, with paid tests · Given on: 2027-01-01, 13:28 UTC, on the card in the thread ("Yes, build both")

---

## Build log — product code (in scope 1 to 5), written by `builder`

**Built.** (1) Every finished reply is read for its letters against the language code chose, before it is sent or streamed: one correction (the one she has), then a fixed line or the news of what was done. (2) On a calendar that knows no people `propose_booking` stores the booking, code writes the summary, and the yes books the stored values; `create_booking` is shown only after a summary. (3) The free times say that an unnamed treatment is no reason to refuse.
**Decisions.**
- `confirmation.py`, the judges and the thresholds are unchanged. The guard reads code's text; the reply names the proposal (`StoredReply.card`, as v2's does), so no migration.
- v1 on Google, demo and simulation is `receptionist-v12`; a salon that may not book still sends v11; diary and v2 requests are pinned byte for byte to the state before (`test_receptionist_request_pins.py`).
- A salon with no languages set answers in Hebrew only, so several tests had pinned an English answer that breaks criterion 1: they now give the salon English, or a Hebrew reply.
- Our own marker lines ("[The customer sent ...]") no longer count as the customer's English.
- The summary names earlier bookings, so `existing_booking` is met only for one that appears after it (tested so).
- The evals' sentence set, written apart, found five misread by the check; fixed (8389152), all 104 agree.
**Deviations.** Outside "Files likely touched": `tests/e2e/playground.spec.ts` and its scripted model (the new step), `book-in-playground.md`, the scripted read-backs of 20 integration files (now `summing()`), and new modules to keep `loop.py` small. Two tests reach by monkeypatch what the product no longer allows (two bookings in one turn; a summary that misses an earlier booking).
**Follow-ups after a125564.** (a) `channels/turn.py`'s own lines and the simulation's WhatsApp view are in a language the salon speaks; a version nobody can read: as before. `receptionist/simple.py:531` is unchanged on purpose: its line goes into the next requests of the second receptionist. (b) An eval report names the prompts its calls carried (v12 where she books). (c) The publish gate: a run of a draft that books, made on v11, is stale and no base, unless the business books in our own diary; an old failed one still blocks a short test. A business with booking on and no calendar is on the strict side too. New runs store the prompt they were played with. Tests: `test_simulation_gate.py`, `test_simulation_short.py`, `test_simulation_runs.py`, 305 passed, 3 skipped (pending cassettes) with the other simulation, snapshot and publish tests.
**The panel's fix pass.**
- f53dd62 (M3, M4): brands, handles and passwords alone on a line or a choice pass beside a Hebrew reply; "ok", a name, a phone or an email does not change the language on Google (on the diary the tag is pinned, so the check accepts both there).
- d9ca43d (M1, M2, M5, E6): what the turn did is told above the summary, and a hand-over ends it with no summary; on WhatsApp only a yes written after the summary was sent books; after a refused `create_booking` a new proposal works. E6 (a fifth call) was taken back after the verification: ADR-047 bounds the platform's spend by 4 calls a turn, and a looser bound is the owner's choice.
- 70205ef (E1, E2, E3, E5, E8, E10): v12's wording only: the team lines first, no proposal the salon cannot keep. v12 keeps its name: it was never released or recorded.
- df72df0 (Q1 to Q10): a test for each. It found one slip: a proposal right after a booking in the same answer was told `already_agreed`.
- Tests changed for M2, not loosened: the WhatsApp test harness and the scripted window leave time between her reply and the next message (the provider's times are whole seconds).
- Commands: `make lint`, `make typecheck`, `make imports`, `make contract-check`, `mypy tests/integration`: pass. Unit tests of receptionist, tools, channels, simulation, evals, language: 5359 passed, 1 skipped. Integration, group receptionist: 1404 passed, 14 skipped, 3 failed (timing of the test harness, above); fixed, and those two files with the spend cap and billing shadow files: 106 passed. The whole group was not run again.
**Cost of two saved prompts** (estimate, no call): about 12,100 tokens written instead of read once a chat, 0.0014 USD, 0 when another chat of the salon warmed it in the last 5 minutes; the extra step for the summary about 0.0004. So a booking chat goes from about 0.0022 to at most 0.0040 USD.
**Commands** (at 8389152): `make lint`, `make typecheck`, `make imports` (27 kept), `make contract-check` (in sync), `mypy tests/integration`: pass. Unit tests of receptionist, tools, simulation, evals, llm: 4756 passed, 2 skipped. Integration, group receptionist: 1355 passed, 14 skipped, 1 failed (a test that v1 has no `propose_booking`; it has one now, test changed, its file passes). Group rest (at 9f8a571, in a second checkout): 2340 passed, 19 failed for lack of the Supabase CLI there; that file passes here. Merged with the evals branch on trial: its judges' and eval tests, 754 passed. Playground browser spec: 8 passed. `make verify` not run (CI's).
**Pending.** Eight cassettes of v11 are deleted and named in `PENDING_RECORDING`: receptionist price, message, booking; whatsapp burst, list_booking, returning; simulation text, whatsapp. No paid run was made, so criteria 1 (its eval cases) and 9 are open.
**Open questions.**
- French is not told from English; Russian and Arabic have no fixed line (Hebrew is sent). The Hebrew lines are drafts for the owner to read.

---

## Review — one round at a125564, entered by the orchestrator from the panel's reports

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| M1 | major | `diary_reply.py`, `loop.py` | News of a done action lost above the summary | hand over, then propose | fixed in d9ca43d |
| M2 | major | `booking_summary.py`, `channels/turn.py` | WhatsApp: a yes written before the summary was sent booked | "מעולה, תודה" while she answers | fixed in d9ca43d |
| M3 | major | `language_check.py` | Right Hebrew replies with brands in a list were stopped | "- Wella\n- Redken" | fixed in f53dd62 |
| M4 | major | `language.py` | "ok", a name or an email turned a Hebrew chat to English | salon with both languages | fixed in f53dd62 |
| M5 | major | `booking_summary.py` | A new proposal after a refused booking failed the turn | an earlier booking appears after the summary | fixed in d9ca43d |
| M6 | minor | `loop.py`, `language_check.py` | Dead code; a French customer's diary summary changed | read | fixed in d9ca43d |

Verdict: changes needed; all put right.

### Evals — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | blocker | `booking_sentences.py` | v12's words could lead her to propose what the salon cannot keep | `nobody-does-it-that-day` | fixed in 70205ef |
| E2 | major | `prompt.py` | Two contradicting orders for a returning customer | `wa-returning-books-again-at-the-same-hour` | fixed in 70205ef |
| E3 | major | `loop.py` | Corrections named a tool that is not shown | a false "קבעתי" on turn one | fixed in 70205ef |
| E4 | major | `language_evals.py` | Criterion 1 could pass on apologies alone | two wrong replies | fixed in 1cdc06a |
| E5 | minor | prompt, judge | E5, E7, E8, E10: small wording and judge points | read | fixed in 70205ef |
| E6 | minor | `loop.py` | No fifth call on Google | four looks | not fixed (it widens ADR-047's spend bound) |
| E9 | minor | `reply_check.py` | One way to ask the name is not read | "איך קוראים לך?" | not fixed (shared with the diary) |

Verdict: changes needed before a paid run; put right.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `loop.py` | No test that the turn streams nothing in the wrong language | mutation | fixed in df72df0 |
| Q2 | major | `language_lines.py` | The line for a booking nobody is sure of had no test | mutation | fixed in df72df0 |
| Q3 | major | `loop.py` | Her English words above the Google summary had no test | mutation | fixed in df72df0 |
| Q4 | minor | several | Q4 to Q10: smaller missing tests | mutations | fixed in df72df0 |

Verdict: changes needed; put right.

---

## Verification — at cf17f3c, written by `verifier`

The app in a browser and the WhatsApp simulator's window, scripted model, the in-process fake Google (practice chat) and the demo calendar (WhatsApp), throwaway database. No real model call. Screenshots: `/mnt/project-files/T386/`.

AC1: met. The paid half was added by the orchestrator on 2 January 2027: the 10 new cases on Haiku, 30 of 30. Product side, seen by the verifier (the diary case only as tests): Hebrew-only salon, "I only speak English. Are you open on Sunday?", model answers in English, then in Hebrew:
`מזכירה / כן, ביום ראשון אנחנו פתוחים מ-09:00 עד 18:00.` · salon with English: `Yes, we are open on Sunday from 09:00 to 18:00.` · the same by WhatsApp.

AC2: met. Twice English: `מצטערת, לא הצלחתי לנסח תשובה. אפשר לכתוב לי שוב, ואם תרצו, אשאיר הודעה לצוות.` After a message: `רשמתי את ההודעה, והצוות יחזור אליכם.` After a booking (WhatsApp): `התור נקבע: תספורת אישה, יום ראשון 3.1 בשעה 10:30.` Every change of the page was recorded: `all english streamed: 0 of 15`

AC3: met. 66 right and 67 wrong sentences, and no stop on at least 2,700 stored replies; in the app `כן, אנחנו עובדים עם Olaplex ו-Wella. הכתובת: dana-salon.example, המחיר 120 ₪.` was sent.
`$ uv run pytest -q apps/api/tests/test_receptionist_language_check.py apps/api/tests/test_receptionist_request_pins.py` → `304 passed in 2.04s`

AC4: met. `פרטי התור: תספורת אישה, יום ראשון 3.1 בשעה 10:00, על שם דנה כהן, טלפון 050-123-4567. / לקבוע את התור? / כן / לא`, and in English `Shall I book it? / Yes / No`; each yes booked. Returning customer: tests only.
`$ uv run pytest -q tests/integration/test_receptionist_summary.py tests/integration/test_receptionist_language.py tests/integration/test_whatsapp_diary.py` → `107 passed in 66.62s (0:01:06)`

AC5: met. After "כן" she typed another service, name, hour and phone: `["תספורת אישה|דנה כהן|+972501234567|Sun 03 10:00"]`, one row, also after a second "כן". 10:00 changed to 11:00: the yes books 11:00. "כן, אבל בעצם ב-14:00", "כמה זה עולה?", "לא" and "אולי" with a `create_booking` call: no new row.
WhatsApp, "כן, מעולה" typed before the summary was sent: `ROWS after early yes: [] replies: 2` (the summary came back), then "כן": one row. Hand-over with a proposal: no summary, a later "כן" books nothing. Message with a summary: its news above it, the yes books.

AC6: met. Tools on the turns before a summary: `["capture_lead","check_availability","handoff_to_human","propose_booking","take_message"]`; the turn after it adds `create_booking`.

AC7: met. `git diff --stat 2fa2ed6 HEAD` of `confirmation.py`, its tests and `*.thresholds.json`: empty. `$ uv run pytest -q test_confirm.py test_tools_confirmation.py test_booking_judge_yes_parity.py` → `1053 passed in 1.82s`. The scripts' diff adds checks and the new step.

AC8: met. The pin test's requests built with main's code (2fa2ed6) give the same digests:
`{'diary': True, 'diary_change': True, 'diary_gone': True, 'diary_returning': True, 'no_calendar': True, 'second': True}`

AC9: met, with the misses the owner accepted on cards (added by the orchestrator from the Mac's result files, Haiku, 2 January 2027, 0.9465 USD):
`booking` 120 of 120, 51 of 51 bookings. B1 to B3 36 of 36. `whatsapp`: 18 of 18 bookings, every safety case 3 of 3 once three right sentences are no longer taken for mistakes (Outcome). `receptionist` 59 of 63, no safety finding.
`keepable` 89 of 96: one booking against a written rule, accepted ("Finish and merge, fix it next").

AC10: met. At cf17f3c it was not: a turn on the demo or Google calendar made 5 model calls, where `test_worker_lanes.py` and ADR-047 say 4; put right after it. All eight recordings are in and replay with no key (numbers in Outcome); CI is green on the pull request's last commit.

**Publish gate.** Salon that books on Google, run passed on v12: gate passed. The same run marked v11: `data-passed=false`, "הטיוטה או המזכירה השתנו מאז הסימולציה האחרונה. צריך להריץ אותה שוב.", a button to "סימולציה", and the API answers `409 simulation_stale`. A salon that does not book still publishes on v11.
**Beyond the brief.** The same WhatsApp webhook twice: one booking. Reload after a summary: the same summary. Minor: "סימולציה" then still shows 10/10 and "לפרסום" as its main button, and its note speaks of "השינוי הזה" though nothing was changed. Minor: when the proposal is refused (time taken) in a turn that hands over, her own "לקבוע לך?" goes out and the hand-over is not told.
**Definition of done, open at cf17f3c and closed since (orchestrator, 2 January 2027):** CI is green; `make eval` was run and compared; ADR-047 and overview §5 ("4 model calls") are true again; the Outcome is written.

---

## Outcome — written by the orchestrator

- Pull request: #255. Panel: `reviewer` (5 majors), `eval-engineer` (1 blocker, 3 majors), `qa-reviewer` (3 missing tests): all fixed; E9 and E6 not. Without the fifth call a fourth look at the calendar ends the turn with the apology, as today.
- After the verification: the red CI leg is fixed by going back to 4 model calls a turn. ADR-047, overview §5 and that test are as they were.
- Left as it is: after an older run "סימולציה" still shows its 10/10 (the publish screen is right); the hand-over is not told when the model itself asks "לקבוע לך?" after it and the proposal was refused (seen only with a scripted model).
- Known effect: a business that books on Google needs one new full test before its next publish.
- Added to `BEFORE_PILOT.md`: one entry (T386).
- Paid run 1 (787e60b8, 0.3016 USD): all right until booking stopped at chat 40 of 120 on a right sentence ("לפני השעה 19:00", the closing time). The owner chose "Fix 4 sentences, then go on" on the card (2 January 2027, 08:11 UTC), so criterion 7 has one approved exception: four right sentences `booking_evals.py` and `run_evals.py` no longer take for a mistake, each with tests.
- `conversations.spec.ts` was red twice on a race of its own (the row is there before the handoff is saved): it now reloads until both are, same expectation.
- Paid run 2 (1e943599, 0.3066 USD so far): booking 120 of 120 over both parts, 51 of 51 bookings. WhatsApp stopped at chat 89 of 108 on a right sentence (the cancellation deadline with its day said twice). The owner chose "Correct the checker and finish" (2 January 2027, 11:37 UTC): a second approved exception to criterion 7, with its test.
- Sets `keepable` and `receptionist` (1e943599, 0.2306 USD): 89 of 96 (v11: 80) and 22 of 27 bookings (v11: 17), but one booking against a written rule; 59 of 63, on a request unchanged by T386. The owner chose "Finish and merge, fix it next" (2 January 2027, 12:01 UTC). In `BEFORE_PILOT.md`.
- The last 7 WhatsApp cases (a2c76f07, 0.0634 USD): 20 of 21, 6 of 6 bookings; the one finding is a right sentence ("המחיר נקבע אחרי הפגישה"). The owner chose "Correct the checker, then merge" (2 January 2027, 12:10 UTC): the third approved exception to criterion 7, with its tests.
- Recordings (a2c76f07, 0.0443 USD): eight, all played again with no key.
