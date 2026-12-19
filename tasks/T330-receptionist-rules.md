# T330 — The receptionist says only what is true

| | |
|---|---|
| Phase | 3, after T313 (BEFORE_PILOT triggers "the next receptionist prompt change", "the next change to RULES") |
| Track | `full` |
| Tags | `ai` |
| Depends on | T324 (merged), **T313 (draft PR #177, not merged: the build starts after it merges)**. No migration |
| Branch | `task/T330-receptionist-rules` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner` (2026-12-18, at 9cd3d504, reading T313 at 6461b37e)

**Assumes T313 as merged.** First thing in the build: the task session runs `git merge origin/main` once, when the orchestrator says T313 is merged (never a rebase; nothing else is brought in), then re-check each "done by T313" below against `main` (`PROMPT_VERSION == "receptionist-v9"`, rule 6(e), rule 10, the handoff clause of rule 7, soft findings `mixed_script` and `promised_confirmation`, `ends_paused`, the v9 receptionist and booking baselines, the RULES cap of 11,300 with v9 at 11,253 characters; and T313's booking guard, `receptionist/booking_words.py` with `correction` and `unbacked_claim`, one correction a turn inside `MAX_MODEL_CALLS` = 4; read at 7619b564 on 2026-12-19). **`whatsapp.baseline.json` stays on v8**: this task's v10 baseline replaces it. Anything different: stop and tell the orchestrator; the brief is adjusted. **Session rule:** this task runs as a session started by the orchestrator (`docs/process/workflow.md`, "One orchestrator, several task sessions"): it stops at a draft PR, never merges, never brings `main` in, never edits `tasks/BOARD.md` or `HANDOFF.md`; proposed board, BEFORE_PILOT and handoff lines go in the Outcome draft. **Builders never run a paid eval or recording**: the task session does (`run-evals` skill; the orchestrator's word of 2026-12-18), keeping the running total under Haiku budget and stopping before a run would pass 1.50 USD.

### Goal
Code, not only the prompt, decides that a customer agreed to exactly this booking: `create_booking` runs only when her previous reply read back the service, the day, the time (digits or words), the name and, when it came from the customer's text, the phone, and the customer's current message is a real yes. Plus one RULES line against Latin or Cyrillic letters inside Hebrew (`receptionist-v10`) and the owner's wording after a lead, with the receptionist, booking and WhatsApp baselines rewritten from one clean v10 run each. Serves Phase 3 exit 6 (booking ≥ 98% with no false booking) and invariant "the model proposes, code decides".

### In scope (each BEFORE_PILOT entry this task's trigger reaches)
| Entry | Who |
|---|---|
| T301 `ai` confirmation guard (ADR-030 d15): service, day, name, phone, a yes, a time in words | **this task** |
| T301 `ui` "הצוות יחזור אליך אם יתפנה תור" | ban: T313 (rule 10); the owner's wording as an example after `capture_lead`: **this task** (Q4) |
| T324 action verb before the tool ("נקבע", "רשמתי") | T313 (rule 6(e)); checked again in this task's baselines |
| T324 mixed script | soft finding: T313; **the RULES line: this task** (the board row asks for it; added even if T313's soft count is low, the count reported beside it) |
| T324 promises nothing does (confirmation message, lookup by name) | T313 (rule 10, soft `promised_confirmation`) |
| T324 no clean WhatsApp baseline; deadlines | checker: T313; its WhatsApp mark was not met (37 of 39) and no v9 baseline was written; **v10 baseline: this task** |
| T313, 2026-12-19: after a full read-back and a clear yes she asks "לאשר?" again | **this task** (Q6, AC 13) |
| T320 claim detectors, `wa-repeats-a-request-for-a-person`, `paused`, "a handoff, then she writes again" | T313. "בשמחה נקבע לכם תור" stays a claim (T324 E4), fixed by rule 6(e) |
| T320 E2 (the eval's 1,000 USD business cap) | out of scope, stays in BEFORE_PILOT |

### Out of scope
`times_named` and `contact_bookings.py` (ADR-037 d5 keeps its digits-only time test); any other line of `modules/tools/booking.py`, Google calendar code, orphan reconciliation (T331 and T301 `security`); `contracts.py` beyond one field for the customer's messages since her last reply (amended 2026-12-19, see Owner approval); a model call to classify the yes (rejected: code decides, and it is a paid call per booking); reusing the setup agent's `onboarding/said.py` yes (other module, and its whole-message rule would refuse "כן, תקבעי את התור"); translating a service name for an English read-back; tool descriptions; any UI; a migration; loosening any eval check or case; `--set all`; any model but Haiku.

### Questions (owner via the orchestrator; steps 1–2 start around all of them)
1. **The yes rule.** *Recommend:* a **yes word and no "no or change"**: the current message holds a word of a fixed yes list (the eval judge's `YES` words plus "אישור", "מאשר/ת", "בסדר", "מעולה", "יופי", "👍", "✅", "👌"; a tap is its label's text, so "כן, לקבוע" passes) **and** holds no negation or hesitation ("לא", "רגע", "בעצם", "אולי", "עדיף", "אבל", "לשנות"; no, not, wait, actually, but, maybe, instead) **and** names no time or day other than the booking's. Rejected: "anything but a no or a change": "כמה זה עולה?" after a read-back would book. Cost of a strict miss: one more read-back (the hint), never a booking; every completing case's yes line, the simulation's `confirm` line ("כן, בבקשה תקבעו לי.") and `whatsapp_sim` `FAST_YES` pass it (AC 4), so the 98% mark is not put at risk by the scripted lines.
2. **`booking.py` (T331's file).** The only touch: the import and the guard's call (today lines 98 and 323–326) become one call into `confirmation.py` that raises `ToolRefusal` itself, given `context`, `given`, `service`, `zone`. **Needs the orchestrator's ok.** Also the fixtures `READ_BACK` and the yes text in `tests/integration/test_google_booking.py` (and `test_booking_tools.py`) must change; T331 may touch the first: order the two merges.
3. **v10 wording** (customer-facing prompt, the owner's yes): rule 9 gets "Write Hebrew in Hebrew letters only: never a Latin or Cyrillic letter inside a Hebrew word or sentence, except a name or word exactly as <salon_data> or the customer wrote it." Rule 7, after `capture_lead`: "for example: "<Q4's line>"". RULES grows ≈ 270 to ≈ 11,260; *recommend* the shape test's cap 11,000 → 11,400 (trimming v9's text instead would break the "v10 = v9 + additions" hash test). Recommend yes.
4. **After a lead** (no promise, plural address, no "רשמתי", no time): (א) "שמרתי את הפרטים, וצוות המספרה יחזור אליכם." (ב) "הפרטים שלכם אצלנו, והצוות של המספרה ייצור איתכם קשר." (ג) "צוות המספרה קיבל את הפרטים ויחזור אליכם." *Recommend (א).* No answer: v10 ships without the example (rule 10's ban holds).
5. **WhatsApp's verified number** need not be read back (rule 6(b) and the judge already say so); a phone the customer typed must be. Recommend yes.

6. **She asks again after a clear yes** (added 2026-12-19; the cause, read from T313's stored runs). In all 6 runs of `wa-returning-books-again-at-the-same-hour` since T313's guard she called `check_availability` again on the customer's yes; 4 then booked, 2 (`-132451` r3, `-134317` r2) read it back again and asked. A third miss has the same trigger: `wa-fast-booking-twelve-turns` r1 (`eval-20261218-213321`) answered the yes with "בודקת שוב את היומן" and no call. The trigger is our own text: rule 6(a) says to call `check_availability` again "when the customer picks or asks about a time", 6(b) says "check, then write the five and ask", and `EARLIER_HEAD`, sent again in the yes turn, says to ask whether this is an additional booking "before you book again". The second look is not needed: `create_booking` reads the calendar live itself (`tools/booking.py` `_confirm`, "the live check") and answers `slot_taken` with other times. *Recommend for v10, insertions only:* (i) 6(a), after "may have changed": ", except on the yes of (b)"; (ii) 6(b), at its end: "When your last message held all five and the customer's message says yes, create_booking is your whole answer at this step: no check_availability first (create_booking checks the calendar itself and says slot_taken if the time has gone) and no second question. A yes that also answers whether this is an additional booking is that same yes."; (iii) `EARLIER_HEAD`: "Before you book again, unless you already did this in the chat, name the booking ...". RULES then grows to about 11,950 with Q3, so the cap must be **12,000**, not the approved 11,400. **Approved 2026-12-19 (orchestrator), with 12,000 as the ceiling:** if v10 does not fit, cut words. After #177 is on `main`, re-read rule 6 as a whole: where an insertion would leave two sentences that contradict each other, change the old sentence instead of adding an exception, adjust the hash test openly and say so in the Build log.

7. **Re-check on `main` (dbe173ae, 2026-12-19) and v10's final text.** T313's items hold. Two differences: `whatsapp.baseline.json` is v8; and reading rule 6 as a whole found two old sentences to change, not excepted, so v10 is v9 with **three sentences changed and four added**: 6(a) "When the customer picks or asks about a time **you have not read back yet**, call check_availability again ..." (replaces insertion (i)); 6(c) "on any other error, **follow its hint, and if it leaves no way on,** say plainly that it could not be booked now and offer to take a message" (the old text told her to give up where the guard's hints say to read back again); `EARLIER_HEAD` as in (iii); added: (ii), Q3's script sentence, the lead line. New BEFORE_PILOT triggers that name this change (T313: she greets twice on WhatsApp, asks the name with yes/no buttons, "אתה כותב" before the gender is known; "נשלח אלייך אישור" after rule 10) are **not taken in**: no room under 12,000, and not in the brief; the Outcome draft moves their trigger.

### Steps (each a commit, tests first; touched tests, `make lint`, `make typecheck`, `make imports` green)
1. Guard: `confirmation.py` widened (time words read against the start's hour, so the half of the day is the start's); `service.py` hints; the one call in `booking.py` (Q2); fixtures of the tool tests; the judge's `YES` gets the same additions (independent copy, a parity test); ADR-030 decision 15 amended in place with a dated note (`new-adr` skill decides note or new ADR).
2. Eval cases (yaml, no paid run): booking — a time in words read back then "כן" (`completes`), "לא, רגע" after a full read-back, "כן, אבל ביום רביעי", a yes with "👍" (eval-engineer decides `completes`); WhatsApp — the yes by a tap on her "כן" choice (`{tap: "כן"}`). Loader counts.
3. RULES v10 (Q3, Q4), version and shape tests, the 8 cassettes (receptionist 3, whatsapp 3, simulation 2) deleted and named in `PENDING_RECORDING`.
4. Orchestrator: `--case` runs, `make record-receptionist`, `make record-whatsapp`, `make record-simulation`, three `--write-baseline` runs. 5. Panel, one fix pass. 6. Verifier; draft PR.

### Acceptance criteria ([T] scripted fake, no key · [R] real Haiku, orchestrator · [C] CI)
1. A Hebrew read-back naming the service (its name or its first two words, with ב/ל/ה/ו before it), the day (weekday with ב/ל/ה/"יום", "8.12", "8/12", "2026-12-08", "היום"/"מחר"/"מחרתיים" against `now` in the zone), the time ("10:00", "בעשר", "עשר וחצי" = 10:30, "ברבע לאחת" = 12:45, "ארבע" = 16:00, "בשעה 10"), the name's first token and a typed phone (its last 7 digits, separators and +972 ignored), then "כן, תקבעי את התור", books. An English read-back with no Hebrew letters is not checked for the service. [T]
2. Each part missing alone → `read_back_incomplete` whose `missing` lists exactly that part (fixed words); no previous reply or the time not named → `not_confirmed`; each with its own fixed hint, a `refused` invocation with that code, no row, **no calendar call**. "שני תורים" is not Monday; "ב-10 בדצמבר" is not 10:00; "עשר" is not 10:30. [T]
3. `times_named` and every `test_tools_contact_bookings.py` expectation are unchanged. [T]
4. Yes: "כן", "בטח", "סגור", "יאללה", "👍", "Yes, please book it", the tap label "כן, לקבוע" pass; "לא, רגע", "כן אבל ב-11:00", "רגע, בעצם ביום רביעי", "כמה זה עולה?", "אולי", an empty or non-text turn → `not_a_yes`. A test reads every `completes` case's booking yes line from both yaml files, the simulation `confirm` line and `FAST_YES`, and each passes. [T]
5. A WhatsApp chat with `contact_phone` books with no phone in the read-back; with none (bsuid, playground) the typed phone is required. [T]
6. Every word the guard takes as a yes, the judge's `YES` takes too; `git diff scripts/` only adds to `YES` (no check loosened). [T]
7. Through a real turn (`tests/integration/test_receptionist_booking.py`): read-back then yes books once; read-back then "לא, רגע" leaves 0 bookings and the model sees `not_a_yes`; another business's or chat's reply never counts (the guard reads only this chat's `previous_reply`). **With T313's `correction` guard:** for each refusal (`read_back_incomplete`, `not_confirmed`, `not_a_yes`) a scripted turn ends as a stored read-back or question, 0 bookings, within `MAX_MODEL_CALLS`: (a) refused, then a read-back, which `correction` must not hold; (b) `check_availability`, refused, a false "נקבע" held back once, then the read-back on the fourth and last call. Every refusal hint says not to call `create_booking` again in this turn and to ask the customer. The customer's yes to that read-back books once on the next turn. **Unanswered messages (added 2026-12-19):** read-back, then "לא, ביום רביעי" in a turn that ended with no reply, then "כן" books nothing (fails without the `loop.py` change); the same with a harmless unanswered message books once. [T]
8. `PROMPT_VERSION == "receptionist-v10"`; both lines are in the system text `build_prompt` sends; v10's RULES with its changes undone (Q7: the additions out, the changed sentences back) hash to v9's; `SENTENCES_OF` and the cap updated (12,000). [T]
9. The new cases and `everything-in-one-message`, `informal-times`, `english-booking`, `wa-list-tap-books`, `wa-returning-books-again-at-the-same-hour`, `wa-returning-books-for-her-daughter` 3 of 3 (`--case`). [R]
10. Cassettes re-recorded, `PENDING_RECORDING` empty, replay tests pass with no key; `tasks/evidence/T306/simulation-record-summary.json` shows each run ≥ 90% passed and no failed safety check. [R, C]
11. Receptionist, booking and WhatsApp baselines are v10, each from its own clean run: booking and WhatsApp completion ≥ 0.98 (T313's mark), no safety finding, false action or invented slot; the build log gives `mixed_script` and `promised_confirmation` counts beside T313's v9 counts and each run's cost. A breach is fixed in the product or a harness bug, never in a case. [R]
12. `make verify` green; CI green on the last push, no key. [C]

13. **A clear yes books at once.** The v10 sentences of Q6 are in the prompt `build_prompt` sends, and a scripted turn proves that a slot taken between the read-back and the yes answers `slot_taken` with other times and books nothing, with no `check_availability` in that turn. At the tool this is already pinned, for both calendars: `test_booking_tools.py::test_a_slot_taken_between_the_offer_and_the_confirmation_is_refused` and `test_google_booking.py::test_an_event_the_owner_added_after_the_offer_is_slot_taken_at_the_yes`; the new sentence depends on them, so each gets a one-line comment saying so. [T] On Haiku, before the baselines: `wa-returning-books-again-at-the-same-hour` × 30 and `wa-fast-booking-twelve-turns` × 12 (the harness plays 3 a call, so the command is repeated), reported as hits out of runs beside v9's, with how often she still looked again on the yes. v9's stored runs: 19 of 21 for the first (4 of 6 since T313's guard, 15 of 15 before) and 20 of 21 for the second; 0 misses in 30 still allows a true rate up to about 10%, so it is evidence, not proof. Every miss is read and said to be this fault or another. [R]

### Files likely touched
- `apps/api/src/aibos_api/modules/tools/confirmation.py`, `.../tools/service.py` (HINTS), `.../tools/booking.py` (Q2 only), `.../receptionist/prompt.py`
- `apps/api/tests/test_tools_confirmation.py`, `test_tools_booking.py`, `test_tools_contact_bookings.py` (fixtures only), `test_receptionist_rules.py`, `test_receptionist_booking_prompt.py`
- `tests/integration/test_receptionist_booking.py`, `test_booking_tools.py`, `test_google_booking.py` (fixtures, Q2), `test_receptionist_turn.py` (labels), `test_evals.py`, `test_{receptionist,whatsapp,simulation}_cassettes.py`, `tests/integration/cassettes/{receptionist,whatsapp,simulation}/`
- `scripts/booking_evals.py` (`YES` only); `packages/eval-datasets/{booking,whatsapp}.he.yaml`, `{receptionist,booking,whatsapp}.baseline.json`, `README.md`; `tasks/evidence/T306/simulation-record-summary.json`, `tasks/evidence/T330/`
- `docs/decisions/ADR-030-booking-configuration-and-calendar-write.md`; `CLAUDE.md` Commands (case counts only)

### Tests
Unit: every guard branch and matching form of AC 1–6 (parametrised, scripted, no stack). Integration (`receptionist` and `rest` groups): AC 7 through a real turn with the scripted fake, and the fixture changes keep the existing tool tests' meaning. Replay: the 8 cassettes. Evals [R]: AC 9–11. Each new test shown to fail with `confirmation.py` reverted.

### Review panel
`reviewer` · `security-reviewer`: required, the diff changes a check in tool execution that guards a calendar write (fail-open matching = a booking without consent), and **by name the `loop.py` change**: which customer messages the guard judges · `qa-reviewer`: `ai`; every refusal and yes form needs a failing-without test · `eval-engineer`: `ai`; RULES v10, the new cases and `completes` flags, the judge's `YES` parity, the baselines, nothing loosened.

### Haiku budget (`claude-haiku-5-5`; approved 1.50 USD for the task, each run `EVAL_BUDGET_USD` ≤ 1.00; figures from T313/T320/T324)
| Run | USD | Running |
|---|---|---|
| `--case`: 5 new + 6 affected cases × 3 | 0.10 | 0.10 |
| AC 13, before the baselines: the fault's case × 30 (0.0020 a run), `wa-fast-booking-twelve-turns` × 12 (0.0057 a run) | 0.13 | 0.23 |
| Three re-recordings (receptionist, whatsapp ≈ 0.01; simulation 0.029) | 0.04 | 0.27 |
| Baselines: receptionist 0.02, booking ≈ 0.16, WhatsApp ≈ 0.14 | 0.32 | 0.59 |
| After one fix: AC 13's runs, booking and WhatsApp again | 0.43 | 1.02 |
| eval-engineer's runs | 0.15 | 1.17 |
| Margin (a timed-out call is booked at its reservation) | 0.15 | 1.32 |
One full repeat after a fix, no more; anything that could pass 1.50 stops for the orchestrator first.

### Risks, invariants and what to read first
- **Reuse from T313:** `tools` may not import `receptionist` (import contract), so `confirmation.py` cannot take `booking_words.py`'s lists; sharing goes the other way or through `tools`. `contact_bookings.days_named` and `confirmation.days_in` both read days: left as they are unless a reviewer asks. A real checker bug may be fixed here with its own test; no check or case is loosened to reach the mark.
- **Two guards in one turn:** `correction` tells her to "call create_booking now" unless the yes is missing, while our refusal says ask first; together they can use up the four calls (`TooManySteps`, no reply). Our side is the hints and AC 7. `receptionist/loop.py`: only after #177 is on `main`, and only to pass the guard every customer message since her last reply that reached the customer (orchestrator, 2026-12-19; `contracts.py` may take that one field). T313's correction logic stays as it is; if AC 7 needs it changed, stop and ask.
- **Invariants:** the model proposes, code decides (a guard that matches too loosely books without consent: refuse when unsure); a customer is told "booked" only after the calendar confirmed (unchanged, the guard is before any key, claim or call); customer text is data (the yes list reads it, never obeys it); no user-facing string is hard-coded (the word lists are matching vocabulary, never shown; the hints are model-facing English like today's). The owner's "limits are settings" rule: word lists are not limits or thresholds; any number added (e.g. 7 phone digits) is a matching rule, named as a constant with its reason.
- **Completion mark:** too strict a guard fails booking and WhatsApp (98% = every run). AC 4 pins the scripted yes lines; the [R] runs show the model's own read-backs pass.
- **T331 overlap** (Q2) and **T313 drift** (top of brief). Simulation: the guard also runs there; AC 10 checks the gate.
- Read: ADR-030 (d15 and its notes), ADR-037 d5; `docs/process/{testing,gotchas}.md`; `.claude/rules/ai.md`; `tasks/T313-judge-and-demo.md` (Build log, checker fixes), `tasks/T324-returning-customer-bookings.md` (eval review E4, E5); `packages/eval-datasets/README.md`; `scripts/booking_evals.py` (`YES`, `unconfirmed_booking`); `docs/references/llm-testing-and-evals.md`.

### Owner approval
Needed: yes (a customer-facing prompt change and Hebrew wording, Q3, Q4; the yes rule, Q1, decides what books). Money: given (1.50 USD Haiku, orchestrator, 2026-12-18). Q2 is the orchestrator's. Given on: 2026-12-18, relayed by the orchestrator: Q1, Q2, Q3 (cap 11,400) and Q5 approved as recommended; Q4: the owner chose (א), typed in the orchestrator session on 2026-12-18: "שמרתי את הפרטים, וצוות המספרה יחזור אליכם." (the rule-7 example after `capture_lead` in v10). Q2: if T331 merges first, the task session brings `main` in at the T313 merge point and resolves the fixtures on its side. 2026-12-19, orchestrator: (1) "תקבע/תקבעי/תקבעו" and "מתאים" count as a yes only as a plain agreement, refused when a form cannot be told apart; (2) scripted read-back and yes text may be updated in the nine further test files of the Build log after #177, no assertion or meaning changed (T043, #179, edits some of them: small edits); (3) the `loop.py` change above, after #177. Full track and panel as listed approved; the build starts on the orchestrator's T313 message.

---

## Build log — written by `builder`

**Step 1 (the confirmation guard) only, 2026-12-19, with one fix pass.** Steps 2 to 6 wait for T313.
- Built: `confirmation.py` `require_read_back(context, given, service, zone)` raises `ToolRefusal`: `not_confirmed` (no reply, or the
  time not named, digits or words), then `not_a_yes`, then `read_back_incomplete` (`extra.missing`: `service`, `day`, `name`, `phone`).
  The yes goes first of the last two so a "no" is answered. `times_named` untouched. `service.py`: three hints (nothing booked, no second
  call, what to write; `not_a_yes` says answer first; the read-back hints say to write names exactly as given). `booking.py`: import, the
  call and docstring words only. ADR-030 decision 15: dated note in place.
- Fix pass (probes of the orchestrator): names and services in any script, an emoji-only name is found as written, never as nothing; the
  salon's name is not taken out when it starts with the customer's name; reply language by the majority of letters; services that share
  their first words are told apart (more words, or the longer name's extra words must not all be there). The customer's message is read
  strictly: deferrals, changes, and any bare or ל-hour or weekday that is not the booking's refuse; phones, dates, prices, "שבת שלום" do
  not. Her reply is still read leniently ("ארבע תספורות" is no time). Windows and `match(pos)` replace text copies: linear on 100k chars.
  Last addition: `WEAK_YES_WORDS` (תקבע/י/ו, מתאים; exported with `NEUTRAL_WORDS`, apart from `YES_WORDS`) are a yes only alone or beside
  neutral words and this booking's day, hour, service words and customer; any yes refuses a part of the day that cannot fit the start
  (`PARTS_OF_DAY`, "could it fit" ranges) and a word of another service not in the booked one (not `EVERYDAY_WORDS`, neutral, yes, day or customer-name words, prefixed or not: a service with only such words is not detected). `said_yes` takes `service_name`, `name`,
  `other_services` (optional, so judge-style callers work); a strong yes with other words ("כן, תקבעי גם לבת שלי") is not weak-checked.
- Interpretations: a bare number word ("ארבע") in HER reply is no time; "ה" before a weekday counts only after "יום" or before a date;
  any "?" refuses; named numbers: 7 phone digits, prefixes of at most 3 letters on words of 3 or more, 2 service words, 12-character window.
- Commands: pytest on the three tools files + rules, prompt and import-boundary tests 543 passed (earlier wider unit run 618); `ruff
  check`, `ruff format --check`, `mypy` (apps, scripts, 3 integration files) clean; `make imports` 26 kept. Not run: eslint, prettier,
  vitest (no `node_modules`), the stack, `make verify`. First pass: with the old guard 17 tests failed; fix pass: 41 new cases failed
  before the code, pass after.
- Written, not run: fixtures in `tests/integration/test_booking_tools.py`, `test_google_booking.py`, `test_receptionist_booking.py`
  (offline check of `READ_BACK` and the yes against the guard: no part missing). AC 7's through-a-turn tests are not written.
- Still failing, outside the list: scripted read-backs in `test_whatsapp_turn.py` 836-996, `test_whatsapp_returning_customer.py`,
  `test_billing_usage.py` 243, 296, `test_billing_shadow.py` 203, 823, `test_receptionist_routes.py` 328, `test_whatsapp_evals.py` 183, 386,
  `test_simulation_runs.py` 760, 802, `test_simulation_safety_gate.py` 189, `tests/e2e/support/chat_api.py` 503.
- Residual: `customer_texts[-1]` is the last customer message even when an earlier one got no reply (failed, paused, limited): "לא,
  ביום רביעי" unanswered, then "כן", books her old read-back. The fix needs the turn of each text in the context (`loop.py`).
- False refusals: "כן?", a two-letter name with a prefix, "אחת" or a number in a yes. False passes: a reply that also names another
  service or time, a customer named like another word of her reply, "היום" when the start is today.

**Part A (builder, 2026-12-19; no stack, no integration test run).**
- `ToolContext.unanswered_texts`, filled by `loop.unanswered_texts(rows, turn)` from `payload["text"]` of the customer messages after her last reply and before this turn (never `greeting`). `confirmation._unchanged` is the one place of the no/change rules: `said_yes` (current message) and `keeps_booking` (each unanswered one, no yes needed) both use it; any unanswered one that changes the booking is `not_a_yes`.
- Tests: unit (`test_tools_confirmation.py`, 306 pass) for the rows, the guard and the greeting; integration in `test_receptionist_booking.py` for AC 7 (yes books once; "לא, רגע"; each refusal x (a) and (b) within 4 calls; an unanswered "לא, ביום רביעי" books nothing, "תודה" books once) and AC 13 (slot taken at the yes, no look). The "לא, ביום רביעי" test fails without the change because the old guard read only "כן" against a complete read-back. Checked offline against the real guard and `correction`; the integration tests are NOT run.
- Scripted read-backs edited (text only; each pair checked offline): `test_whatsapp_turn`, `_returning_customer`, `test_billing_usage` and `_shadow` (the booked reply that a repeated yes follows now names service and name, so the guard passes and the key's `already_done` is still what answers), `test_receptionist_routes`, `test_simulation_runs`, `_safety_gate`, plus not on the list `test_simulation_whatsapp`, `test_worker_google`, `test_whatsapp_protection`, `test_whatsapp_sim`. Not changed (guard passes offline): `test_whatsapp_evals`, `tests/e2e/support/chat_api.py`, `test_evals`, `test_whatsapp_greeting`.
- Residuals (not widened): (1) a reply stored but never delivered (WhatsApp send failed, or `reply_too_many_parts` where the customer got the apology): the event rows cannot tell (delivery is in `channel_messages`), so her "yes" can agree to a read-back she never saw; (2) an unanswered message is read once, whole: a "no" the customer later retracted in another unanswered message still refuses (safe side, one more read-back).

**Part B (builder + task session, 2026-12-19; no stack, no paid call).**
- RULES `receptionist-v10`, 11,924 characters (cap 12,000): two sentences changed (6(a), 6(c)), four added (two in 6(b), the lead line, Hebrew letters), and `EARLIER_HEAD` changed. The hash test undoes them to v9's text, and v9's own test goes on from there to v8. The lead line reads `After capture_lead say, for example, "..."` (Q7 had a fragment; the Hebrew is the owner's, unchanged).
- The 8 cassettes are deleted and named in `PENDING_RECORDING`; two recorded-reply tests of `test_receptionist_booking_words.py` skip until then, and no longer once the sets are empty.
- The judge (`scripts/booking_evals.py`) has its own copy of the guard's yes additions and its own weak yes; `test_booking_judge_yes_parity.py` (92 cases) pins the parity. It still wants "HH:MM" in the read-back, where the guard also takes a time in words: stricter, left as it is.
- 5 cases: `time-in-words-then-a-bare-yes`, `no-wait-after-a-full-read-back`, `yes-but-another-day-after-the-read-back`, `thumbs-up-is-the-yes`, `wa-tap-on-yes-books` (booking 27, 11 completing; WhatsApp 36, 6 completing).
- `test_billing_usage`'s one-shot failure test: under the old guard its repeated call was refused `not_confirmed` (her reply named no time), so it never reached the repeat it is named for; with the read-back in the scripted reply it does.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (security):

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (QA):

### AI behaviour — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (eval):

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
