---
id: T328
title: A booking's Google Calendar event shows the customer's phone: `טלפון: 050-123-4567` in its description (the title stays service and name; no phone, no line); the "חיבורים" calendar card and ADR-030 say so
group: phase-3
track: full
tags: security
depends: T303 (merged)
touches:
status: done
lane:
branch: task/T328-calendar-phone
pr: 176
done: 2026-12-17
waits:
spend:
---
# T328 — The customer's phone on the booking's Google Calendar event

| | |
|---|---|
| Phase | 3 |
| Track | `full` (customer data written to a third-party system) |
| Tags | `security` |
| Depends on | T303 (merged) |
| Branch | `task/T328-calendar-phone` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The event a booking creates in the owner's Google Calendar carries the customer's phone in its description
(`טלפון: 050-123-4567`), so the owner can call her from the calendar. The title stays service and name. Serves the
Phase 3 exit criterion "a booking appears in the real Google Calendar" (owner's request, 2026-12-17).

### In scope
- `CalendarPort.create_event` takes an optional `description: str | None = None`; `CalendarEvent` gains
  `description: str = ""` (defaults keep every caller valid). `MAX_DESCRIPTION_CHARS = 500` beside `MAX_SUMMARY_CHARS`;
  longer is `BAD_REQUEST` before any call. **A port constant, not a setting**, on purpose against the 2026-12-16 limits
  rule: a contract bound on the port's input (like `MAX_SUMMARY_CHARS`, the id's 5–1024), not a behaviour threshold; the
  text is code-built, about 25 characters, so there is nothing to tune.
- Every implementation passes it on: `google_calendar.py` sends it as the event's `description` field only when non-empty
  (absent, never `""`) and reads it back in `_event`; `fake_calendar.py` (so `DemoCalendar`, `EvalCalendar` and the
  simulation calendar) stores it; `fake_google.py` stores it and returns it in its event JSON; `calendars.py`
  `FollowingCalendar` forwards it. `scripts/whatsapp_evals.py` seeds events without one: no change.
- `tools/booking.py` `_confirm`: description = the phone line of `plan.phone`, none when it is empty (`resolve_phone`
  always yields one for `create_booking` today, so "no phone" is tested at the builder function and the adapter).
- The line's words (`טלפון: {phone}`) go in a new `modules/tools/texts.py`, counterpart of `receptionist/texts.py`
  (code-written sentences in one file, DRAFTS the owner reviews; `tools` may not import `receptionist`). Hebrew only: a
  business's first language is always `he` (`brain/models.py`); next-intl is for `apps/web` (overview §6, 14).
- Phone format: a pure function beside `normalize_phone` in `tools/validation.py`. An Israeli E.164 number is written as
  the owner dials it: a 9-digit national number `0NN-NNN-NNNN` (`+972501234567` → `050-123-4567`), an 8-digit one
  `0N-NNN-NNNN` (`+97231234567` → `03-123-4567`); any other number as stored (`+14155550123`). Rejected simpler option:
  E.164 as stored everywhere (the owner asked for `050-…`; an Israeli owner reads and dials the local form).
- `_same_event` stays times only, description **not** compared: the id (from the booking key) already says whose event
  it is; an owner's edit in Google must not turn a retry into `calendar_unavailable`; seeded demo events have none.
- Docs: a dated note (17 December 2026) under ADR-030's "Bad" bullet on the event summary; the "חיבורים" card's
  disclosure (`Integrations.calendar.events` in `apps/web/messages/he.json` and `en.json`, values only); steps 6 and the
  owner-check step 4 of `docs/runbooks/connect-google-calendar.md`. Draft, the owner words it: he `כל תור נרשם ביומן
  עם שם השירות ושם הלקוח, ובתיאור האירוע מספר הטלפון של הלקוח.` en: "…and the customer's phone number in the description."

### Out of scope
- The title, the event's `visibility`, attendees, reminders, colours; any other field in the description.
- `integrations-calendar-card.tsx` itself: another session is adding logos to it. Its header comment (line ~20, "each
  event carries the service and the customer's name") is left; the build log names it for a follow-up after that merges.
- Restarted demo events' description; updating or deleting events; `docs/legal/privacy-policy.md` (Questions); any prompt,
  tool schema or tool result the model sees.

### Acceptance criteria
1. A playground booking on the fake Google: the insert body has `"description": "טלפון: 050-123-4567"` for a customer who
   wrote `0501234567`, `summary` unchanged (`<service> · <name>`), still `sendUpdates=none`, no attendees, `problems == []`.
2. A chat with a verified contact phone (WhatsApp) where the model passed another number: the description holds the
   contact's number in local form, and the `bookings.phone` row matches it.
3. A refused booking (`phone_missing`, `phone_invalid`, `phone_unverified`, `not_confirmed`) makes no `create_event` call:
   the fake Google's `inserts` is empty.
4. The adapter with no description, or `""`: the insert body has no `description` key. Over `MAX_DESCRIPTION_CHARS`:
   `CalendarError(BAD_REQUEST)` and no HTTP request. The same bound and the stored description on `FakeCalendar`.
5. A `create_event` that times out after storing (`timeout_after`) is still read back and booked (one row, one event);
   and an event found on retry whose description differs (the owner edited it) is still the booking's own.
6. The formatter: `+972501234567` → `050-123-4567`, `+97231234567` → `03-123-4567`, `+14155550123` unchanged; the
   description builder with `""` → none.
7. No phone in: audit events of the booking, log records, `CalendarError`, the tool result the model reads. `make
   llm-replay` and every committed cassette pass unchanged (no new recording).
8. A simulation chat handed the Google calendar is still refused and Google sees no insert (existing test stays green).
9. `make test`, `make integration INTEGRATION_GROUP=receptionist`, lint, typecheck, imports, contract-check green.
10. Owner-visible (owner runs it, after the verifier): with Google connected (`docs/runbooks/connect-google-calendar.md`),
    `make start`, book in "שיחת ניסיון" with `050-…` and once from `make whatsapp-sim`: each Google event keeps its title
    and shows `טלפון: 05X-XXX-XXXX` in its description. The verifier (no Google account) shows 1 from the test output
    and the card's new Hebrew text on "חיבורים".

### Files likely touched
- `apps/api/src/aibos_api/modules/integrations/{calendar_port,google_calendar,fake_calendar,fake_google,calendars}.py`
- `apps/api/src/aibos_api/modules/tools/{booking,validation}.py`, new `apps/api/src/aibos_api/modules/tools/texts.py`
- `apps/api/tests/{test_calendar,test_google_calendar,test_tools_validation}.py`
- `tests/integration/{test_booking_tools,test_google_booking}.py`
- `apps/web/messages/{he,en}.json` (one value each)
- `docs/decisions/ADR-030-booking-configuration-and-calendar-write.md`, `docs/runbooks/connect-google-calendar.md`

### Tests
- Unit: formatter and builder (6); adapter body with, without, over the bound (4); the fake (4); `FollowingCalendar` forwards.
- Integration: 1, 2, 3, 5 on the fake Google and fake calendar, extending the existing files; 7 asserted in them.
- LLM replay unchanged, as proof the model sees nothing new. No eval, no real model call.

### Review panel
- `reviewer`: brief met, scope (card file untouched), the constant-vs-setting decision, simplicity.
- `security-reviewer`: tag `security`; a customer's phone goes to a third party; only code-built text (Google renders
  HTML), nothing in logs or audit, simulation still cannot write to Google.
- `qa-reviewer`: tag `security`; each criterion and unhappy path has a test that would fail.
- No `ux-reviewer` (not `ui`, one message value; `reviewer` checks the Hebrew); no `eval-engineer` (model sees nothing new).

### Risks, invariants and what to read first
- Invariants (overview §6): model output never reaches the event (the phone is `resolve_phone`'s, verified or written by
  the customer); customer text is data (only digits and a fixed label go in); every provider behind a port with a fake;
  success only after the calendar confirmed (the read-back must not start comparing the description).
- A crash after create, then a retry with another phone: first phone on the event, second in the row; accepted, say so
  in the ADR note. A non-Israeli `+…` may show its `+` on the wrong side in Hebrew; the owner's check uses `050-…`.
- Read: ADR-030 (6–8, "Bad"), ADR-034, ADR-037 (1), `docs/references/google-calendar.md`, Google's `events` resource
  (description: "Can contain HTML. Optional", no stated limit), `receptionist/texts.py`.

### Questions for the owner
1. Should booking events stay at the calendar's default visibility, so people the calendar is shared with in full see
   the phone (as they see the name)? Default if unanswered: yes, unchanged. Work can start.
2. `docs/legal/privacy-policy.md` says a booking is written to the business's calendar; add "with your name and phone
   number"? Default: left as is (a public page, the owner's words). Work can start.

### Owner approval
Needed: yes (`security`) · Given on: 2026-12-17, in the owner's request relayed by the orchestrator session (the goal and the design, title unchanged and the phone in the description, are the owner's choice); the brief adds nothing beyond it

---

## Build log — written by `builder`

Built: `CalendarPort.create_event(..., description=None)`, `CalendarEvent.description = ""`, `MAX_DESCRIPTION_CHARS = 500`
(a port constant, as the brief says). Passed on by `google_calendar.py` (key sent only when non-empty, read back in
`_event`), `fake_calendar.py`, `fake_google.py` (stores it, returns it in its JSON) and `FollowingCalendar`. Phone shown
by `display_phone` (`tools/validation.py`); the label is `EVENT_PHONE_LINE_HE` in the new `tools/texts.py`; the builder
`event_description(phone)` is in `tools/booking.py` and `_confirm` passes it. `_same_event` is untouched (times only).
Docs: ADR-030 dated note, runbook steps 6 and check 4, the card's disclosure in `he.json` and `en.json` (values only).

Decisions: the builder sits in `booking.py` (next to its only caller), not in `texts.py`, which holds sentences only.
`booked_events` (demo restart seeding) gives no description, as out of scope. No new test file: the cases extend
`test_calendar.py`, `test_google_calendar.py`, `test_tools_validation.py`, `test_booking_tools.py`, `test_google_booking.py`.
Criterion 3 is proven for all four refusals in `test_google_booking.py` (fake Google `inserts == []`) and in the fake
calendar's refused list (`phone_invalid` and `not_confirmed` added there). Criterion 5: the existing 409 test now has an
owner-edited description on the found event and still books one row; the `timeout_after` test asserts the description.
Criterion 7: the phone in both forms is added to the secrets of the audit/log tests; `make llm-replay` unchanged.

Deviations: none from the brief. `make setup` and `make up` were run in this worktree (it had no `.env` or modules).

Follow-up done by the orchestrator (bcbc9e72, after T329 merged): the header comment of
`apps/web/src/components/integrations-calendar-card.tsx` now names the phone in the description.

Commands: see the report to the orchestrator; results are in the PR's CI run.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `calendar_port.py:51-54`; `docs/process/definition_of_done.md:19` | The constant is the right call: it bounds the port's input, like `MAX_SUMMARY_CHARS` and the id's 5–1024, and the text is built by code. A setting would let an operator set it below the ~25-character line and break every booking. But the DoD line has no exception ("every limit, threshold, window or cap is a bounded setting"), so the verifier's checklist ticks a box this diff does not meet. Only the brief and the ADR-030 note record the exception. | Read DoD line 19 beside `MAX_DESCRIPTION_CHARS = 500`: as written, the DoD item fails. Fix: the owner's approval of this brief names the exception. Or, with the owner's yes, DoD line 19 gains "a bound on a port's input that mirrors the provider's contract stays a port constant". | |
| R2 | minor | task file, Build log "Follow-up"; `integrations-calendar-card.tsx:20` | The build log says the card's header comment is "not done", but bcbc9e72 did it, so the record is now false. The rewritten comment line is 177 characters; its neighbours wrap at about 120. | `awk 'length>125' integrations-calendar-card.tsx` lists line 20. The build log contradicts `git show bcbc9e72`. Fix: update the build log line and rewrap the comment. | |

Checked, no finding:
- Each criterion has a test.
  - 1: `test_a_booking_is_one_row_and_one_event_under_the_keys_id` checks the insert body's description and summary, `sendUpdates`, no attendees and `problems`.
  - 2: the contact's number wins over the model's `052-9999999`, and `bookings.phone` holds it.
  - 3: four refusals send no Google insert, and the fake-calendar list gains `phone_invalid` and `not_confirmed`. The refused count 6→8 is consistent.
  - 4: no key for `None` or `""`; over the bound gives `BAD_REQUEST` with `calls == []`; the fake has the same bound and stores the description.
  - 5: `timeout_after` is read back, and the 409 path has an owner-edited description. That test would fail if `_same_event` began comparing descriptions.
  - 6, 7 and 8 are covered, and the existing simulation test is untouched.
  - I ran the unit tests for phone and description myself: 46 passed.
- Invariants:
  - The phone comes only from `resolve_phone`: the contact's phone (DB check `^\+[1-9][0-9]{6,14}$`) or `normalize_phone`'s E.164. No model text and no HTML reaches the event.
  - `CalendarEvent` is never logged or put in a tool result. `contact_bookings` reads only start and end. `_send` logs no body. `CalendarError` carries only a code.
  - Every implementation of the port forwards the description: Google, fake, fake Google, `FollowingCalendar`. `DemoCalendar` and the simulation calendar inherit from the fake.
- Scope: no new dependency, env var, migration, prompt or tool schema. The card comment was in scope once T329 merged.
- Simplicity: `display_phone` has no extra branches, and `event_description` sits beside its only caller.
- Hebrew:
  - `טלפון: 050-123-4567` stays one LTR run in RTL text, because the hyphen between digits resolves to a number.
  - The card text is the brief's draft, which the owner words.
  - A foreign `+…` number may show its `+` on the right. The brief already accepted this.

Verdict: ready (0 blockers, 0 majors, 2 minors).

### QA — `qa-reviewer`

Counts: 0 blockers, 0 majors, 3 minors, 1 note. Verdict: ready.

Checked: ran the three unit files (127 passed) and the new integration tests that touch Google and the booking tool
(8 passed, fake stack). Walked each mutation in my head against the tests: `_confirm` passing no description or the
model's phone (criterion 2's test sends `052-9999999` and a verified `+972521112233`, row and event must both match);
the adapter sending `""` (the parametrised None/"" test); `FollowingCalendar` dropping the argument; `fake_google` not
storing or returning it; `_same_event` comparing the description (the 409 test puts an owner-edited description on the
found event and would go red); a refusal reaching `create_event` (`world.calendar.calls == []` and Google `inserts == []`
for all four codes); the refused-invocation count `len(cases) + 8 + 1` is right (only the second list grew by two). The
files are existing ones, so `make verify` collects them; no `SKIP` stage is involved. No sleeps, no real provider, tenants
made by the fixtures.

| # | Severity | Where | What is weak | Input that slips through |
|---|---|---|---|---|
| 1 | minor | `apps/api/tests/test_google_calendar.py` (over-bound test) | The adapter is tested at 501 only. The exact 500 is accepted only on `FakeCalendar` (`test_calendar.py`). | `google_calendar.py` changed to `>= MAX_DESCRIPTION_CHARS` refuses a 500-character description; every test stays green. |
| 2 | minor | `tests/integration/test_google_booking.py:~1121` | The owner-edited description is proven only on the 409 path (event appears between the re-read and the insert). The realistic one, a customer's retry that finds the event at step 1 (`own`, `booking.py:~514`) after the owner edited it, is untested; the `timeout_after` read-back compares an unedited description. | The step-1 and `_read_back` paths share `_same_event`, so a comparison added there is caught by the 409 test; a copy of the comparison added only at step 1 is not. |
| 3 | minor | `tests/integration/test_booking_tools.py` (new test, `not in outcome.content`) | "The model never reads the phone" is asserted for the local form only, on `FakeCalendar` only. Criterion 7's `CalendarError` clause has no test (it holds only a code, so it is true by construction). | A tool result that echoed `+972501234567` or `0501234567`, or the Google path's result, would pass. Assert the three forms on both paths. |
| 4 | note | `apps/api/tests/test_google_calendar.py::test_an_insert_that_timed_out_after_it_was_made_is_found_by_its_id` | Build log says the `timeout_after` test "asserts the description"; the adapter-level one does not (the integration one asserts it on the fake's stored event, not on what the read-back returned). No user harm: the unit test of the sent body and the `get_event` equality test cover the same code. | none |

### Security — `security-reviewer`

Counts: 0 blockers, 0 majors, 0 minors, 2 notes. Verdict: ready.

What was checked, at bcbc9e72:
- **Only code-built text reaches the event.** `event_description` (`booking.py:494`) formats `EVENT_PHONE_LINE_HE` with
  `display_phone(plan.phone)`. `plan.phone` comes only from `resolve_phone` (`pinned.py:106`): the verified contact phone
  first (`Contact.phone`, pattern `^\+[1-9][0-9]{6,14}$`, also checked in the DB by `contacts_phone_check`), otherwise
  `normalize_phone` of the model's string, which must equal `_E164` and appear in the customer's own texts. Probed
  `normalize_phone` with `050<b>1234567`, `0501234567\n<a>`, Arabic-Indic and full-width digits: all `None`. Probed
  `Contact(phone=…)` with a trailing `\n` and with `<a>`: both refused. So the description is a fixed label plus ASCII
  digits, `-` and `+`. No HTML or instruction can get in, and model text never reaches it. The summary (name) is unchanged
  and is not rendered as HTML.
- **Verified contact wins.** `test_the_event_carries_the_customers_phone_in_local_form_and_the_title_stays` books with
  `contact_phone=+972521112233` while the model passes `052-9999999`. The event gets `052-111-2233` and the row gets
  `+972521112233`.
- **Nothing new in logs, audit, errors or the model's view.** `CalendarError` holds only a code. The single `_log` call in
  `google_calendar.py` logs an exception type. The description read back in `_event` goes only into the
  `CalendarEvent` object. `_read_back` and `_write_booking` use the event's id and times only, and `BookedResult` has no
  phone. Both log/audit tests now list the phone in every form as secrets: `test_booking_tools.py` covers audit,
  invocations and logs, and `test_google_booking.py:1338` covers caplog at DEBUG and audit. No prompt or tool schema
  changed.
- **Simulation still cannot write to Google.** The guard (`booking.py:224`, `CalendarCapabilities.simulated`) is
  unchanged. `test_a_simulation_chat_handed_google_is_refused_and_google_sees_nothing` is unchanged.
- **Refusals send nothing.** `test_a_refused_booking_makes_no_insert_in_google` covers four codes: `inserts == []`.
- **Tenant isolation.** No SQL, migration, route or RLS change. The event id is still derived from the booking key.
- **Disclosure.** The card's he/en `events` text matches what is sent (title = service and name; description = phone)
  and is accurate for both the playground and WhatsApp.
- Ran: `uv run pytest tests/test_tools_validation.py tests/test_google_calendar.py tests/test_calendar.py -k
  "description or display or phone"`: 46 passed.

| # | Severity | Where | What | Fix direction |
|---|---|---|---|---|
| 1 | note | `apps/api/src/aibos_api/modules/tools/booking.py:537` | The phone is now copied into a third-party system that the platform cannot erase. A customer's deletion request cannot reach the event, and `docs/legal/privacy-policy.md` does not name the phone (brief Question 2, default "left as is"). | The owner answers Question 2 before the pilot. If the answer is "add it", name the phone in the policy and the deletion runbook. |
| 2 | note | `google_calendar.py:229` (body has no `visibility`) | Anyone the owner shared the calendar with at "see all event details" (or a public calendar shared that way) now sees phones as well as names (brief Question 1). | Owner decision. If it is wanted, `visibility: "private"` hides details from read-only sharers. |

### Fix pass — orchestrator
No blocker or major from any reviewer. Tiny minors done in the fix commit: R2 fixed (build log line, comment rewrapped);
QA 1 fixed (`test_a_description_at_the_bound_is_sent` at exactly 500 on the adapter). Left as minors: R1 (the DoD line
has no exception for a port-input bound; recorded in the brief and ADR-030), QA 2 and 3. Security notes 1–2 are the
brief's owner Questions 1–2, defaults stand.

---

## Verification — written by `verifier`

Commit 93f8efd0, local stack up (`make status`: STACK: up). No real model call made.

| # | Result | Evidence |
|---|---|---|
| 1 | pass | `pytest tests/integration/test_google_booking.py tests/integration/test_booking_tools.py` (100 passed, 18s). Includes `test_a_retry_after_a_timeout_or_a_409_is_read_back_one_event_one_row` and `test_the_event_carries_the_customers_phone_in_local_form_and_the_title_stays` (insert body description, summary, `sendUpdates`, no attendees, `problems == []`). |
| 2 | pass | Same test: contact `+972521112233`, model passed `052-9999999`; event `052-111-2233`, `bookings.phone` the contact's. PASSED. |
| 3 | pass | `test_a_refused_booking_makes_no_insert_in_google[phone_missing / phone_invalid / phone_unverified / not_confirmed]` four PASSED (`inserts == []`). |
| 4 | pass | `test_no_description_is_no_key_never_an_empty_string`, `test_a_description_over_the_bound_is_refused_before_any_request`, `test_a_description_at_the_bound_is_sent`, `test_fake_keeps_the_description_and_refuses_one_over_the_bound`: `pytest apps/api/tests/test_tools_validation.py test_google_calendar.py test_calendar.py` = 128 passed. |
| 5 | pass | `test_fake_a_timeout_after_the_effect_leaves_the_event_to_read_back` and `test_a_retry_after_a_timeout_or_a_409_is_read_back_one_event_one_row` (owner-edited description on found event) PASSED. The step-1 retry path with an edited description is untested (QA minor 2, known). |
| 6 | pass | `test_a_phone_is_shown_as_the_owner_dials_it`: `+972501234567`->`050-123-4567`, `+97231234567`->`03-123-4567`, `+14155550123` unchanged, all PASSED. By hand: `event_description('+972501234567')` = `'טלפון: 050-123-4567'`, `event_description('')` = `None`. |
| 7 | pass | `test_no_name_phone_or_note_is_in_the_audit_the_invocations_or_the_logs` PASSED. `make llm-replay`: 35 passed, 1 skipped (the opt-in `LLM_RECORD=1` recording test, not a stage SKIP); no cassette changed. |
| 8 | pass | `test_a_simulation_chat_handed_google_is_refused_and_google_sees_nothing` PASSED. |
| 9 | pass | `make test` exit 0; `make integration INTEGRATION_GROUP=receptionist`: 607 passed, 3 skipped; `make lint` (eslint, prettier clean), `make typecheck`, `make imports` (Contracts: 26 kept, 0 broken), `make contract-check` (in sync) all green. |
| 10 | owner's, partly shown | Card text (not a live Google run). Ports 3000 and 8010 are held by another checkout's `make start` (left alone), so the page was not rendered from this worktree. Instead: `apps/web/messages/he.json:2038` `"events": "כל תור נרשם ביומן עם שם השירות ושם הלקוח, ובתיאור האירוע מספר הטלפון של הלקוח."` (en.json:2038 "...and the customer's phone number in the description."), rendered by `integrations-calendar-card.tsx:296` `{t("events")}`; `vitest run src/components/integrations-calendar-card.test.tsx` 88 passed (the connected-state test asserts the events line). A playground booking with the demo calendar was not done: no `ANTHROPIC_API_KEY` in this worktree's `.env` and the ports are taken; the stored description is proven by the tests of 1 and 2 on the fake Google and fake calendar. Unverified: the real Google event, the card on screen. |

Unlisted things tried: `display_phone` on odd stored values (`+9725012345`, `+972`, empty) returns them unchanged and never raises; `event_description('')` gives no description (booking would carry none).

Definition of done: met for tests, lint, typecheck, imports, contracts, no secrets/logging of the phone, docs (ADR-030 note, runbook, card text). Not met as written: line 19 (limits are settings) for `MAX_DESCRIPTION_CHARS = 500`, a port constant by the brief's decision (review R1, owner to accept or amend the DoD). UI states/RTL screenshots not taken (task is not tagged `ui`; one message value).

Totals: 9 passed, 0 failed, 1 owner-only (partly shown, real Google unverified).

---

## Outcome — written by the orchestrator

- Pull request: #176 (squash-merged once `verify` is green on the last push).
- What works: a booking's Google event (and the fake/demo calendars') carries `טלפון: 050-123-4567` in its description;
  title unchanged; no phone, no description; the retry read-back compares times only. Criteria 1–9 verified; 10 is the
  owner's phone/Google run (board, "Waiting on the owner").
- Added to `BEFORE_PILOT.md`: under "Deleted details in old versions", the phone in the business's calendar is beyond our
  deletion; privacy policy wording and event visibility to decide then.
- Docs, rules or skills changed because of what we learned: ADR-030 note, runbook, card text and comment. R1 (DoD line 19
  has no exception for a port-input bound) left for the owner to accept or amend.
