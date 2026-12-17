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
Needed: yes (`security`) · Given on: —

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

Follow-up (not done, by the brief): the header comment of `apps/web/src/components/integrations-calendar-card.tsx`
(~line 20) still says each event carries only the service and the customer's name. Update it after the logos change merges.

Commands: see the report to the orchestrator; results are in the PR's CI run.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
