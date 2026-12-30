---
id: T347
title: Our own diary underneath: staff, hours, appointments and free times per person, with no screen yet
group: later
track: full
tags: schema, security
depends:
touches: supabase/migrations/20261230210000_diary.sql, apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/app.py, apps/api/src/aibos_api/core/errors.py, apps/api/src/aibos_api/modules/audit/service.py, apps/api/src/aibos_api/core/rate_limit.py, apps/api/src/aibos_api/modules/identity/limits.py, apps/web/src/chat/, packages/api-contracts/, pyproject.toml, docs/architecture/overview.md, docs/plan/booking-service-plan.md, tests/tenant-isolation/, tests/integration/test_diary.py, apps/api/tests/
status: review
lane: project
branch: task/T347-diary-foundation
pr: 205
done:
waits:
spend:
---
# T347: The diary's foundation

## Brief (written by the orchestrator from the approved plan)

Plan: `docs/plan/booking-service-plan.md`, section 3. Decision: ADR-046.

### Goal
The app can store a salon's staff, hours and appointments, and say when each person is free, ready for the diary screens (T348 to T350).

### In scope
- Six new tables with RLS; the module `diary` with its routes and generated contracts.
- Free times per person. Add, block, move, cancel and no-show, each with an audit event.
- Mode `own` is refused unless `APP_ENV=local` was given.

### Out of scope
Screens, the receptionist, Google, templates, price, reminders, approving a booking, messages to customers, anything the worker writes.

### Acceptance criteria
1. Two appointments of one person never overlap, also when two requests arrive together.
2. Three people can each have an appointment at the same hour.
3. Free times respect hours, breaks, time off, who does the treatment, its length, notice, days ahead, the gap, and the days the clock changes.
4. A move is one step: a refused new time keeps the old one.
5. Adding time off returns the appointments it affects and moves none.
6. No table can be read or changed from another business.
7. Owner, administrator and operator change appointments; only owner and administrator change staff, hours, time off, rules and mode; viewers read.
8. A repeated add with the same key makes one appointment.
9. No customer name or phone is in an audit event or a log.
10. A new business is on `google`, and the existing booking tests pass with their files unchanged.
11. The migration only adds; CI is green.

### Files likely touched
See `touches`. `overview.md` is the one file T344's brief also lists (another row of the table).

### Tests
Pure free times and phones: `apps/api/tests/test_diary_free.py`. Everything else on a throwaway database: `tests/integration/test_diary.py`. The matrix and the self-check: `tests/tenant-isolation/`.

### Review panel
`reviewer`; `security-reviewer` (RLS, roles, customer data); `qa-reviewer` (schema).

### Risks, invariants and what to read first
ADR-046, ADR-017, ADR-019, ADR-022. The shared database: another session (T344) runs tests on it; the migration is applied only by `land` step 6, on the owner's Mac.

### Questions for the owner
None open.

### Owner approval
Needed: yes (`schema`, `security`, scope). Given on 2026-12-30, 22:48 Israel time: the owner typed "approved by me to the 4.sections you have" in this task's project thread, in answer to a list with this goal, scope and "done when" and three questions (scope, order, building on an unmerged branch).

---

## Build log (written by the session that built it)

- Six tables in one migration. The exclusion constraint covers `booked` rows; every write also takes one lock per business, so the gap and the time off hold when two people save together.
- Free times reuse `integrations/availability.py`, so the clock-change rules are the ones Google booking has. A date the Brain marks closed closes everyone; the Brain's weekly hours are not read.
- Deviations from the plan's table list: `contact_id`, `source`, `event_id` and the status `pending` are left to T352 and T353, which need them and a migration for the worker's grants anyway. Nothing here would use them.
- Added to the brief: `outside_rules`, so the desk can write a late appointment; it never overrides an overlap or an inactive person.
- `diary/phones.py` repeats `tools`' phone rule, because `tools` will import `diary`; a test runs both on the same numbers.

---

## Review: one round

Panel: `reviewer`, `security-reviewer`, `qa-reviewer`, all on `2a0a5fe`. No leak between businesses, no double booking and no clock-change fault was found. The same finding from two reviewers is one row.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | blocker | `test_isolation_matrix.py` | The 16 diary routes and their 12 id fields had no wrong-business case, so criterion 6 was unproven over HTTP | `-k "place_an_id or planted"`: 14 failed | fixed in `4e479b8` |
| 2 | blocker | `test_schema_self_check.py:540` | A type error stopped both isolation legs before a test ran | `mypy tests/tenant-isolation` | fixed in `6e28579` |
| 3 | blocker | `test_audit.py` | The pinned audit actions lacked the diary's | run the file | fixed in `6e28579` |
| 4 | blocker | `web/src/chat/failure.ts` | No words for the five new error codes | web typecheck | fixed in `6e28579` |
| 5 | blocker | `test_diary.py`, two requests at once | Flaky: two of its four times do not overlap | 20 runs: 4 failed | fixed in `4e479b8` |
| 6 | major | `diary/staff.py` | A person whose Brain employee was deleted could not be saved as shown | PUT what GET returned: 422 | fixed in `4e479b8` |
| 7 | major | `diary/free.py`, `staff.py` | One account could hold the process: 50 people and 2,000 short times off took 19.6 s. Now 1.2 s in a thread, at most 500 times off, and 120 writes a minute | one 14-day GET `/free-times` | fixed in `4e479b8` |
| 8 | major | `appointments.py`, treatment and gap | No test refused the wrong person or a time in the gap, on an add or a move | `if False:` there: all green | fixed in `4e479b8` |
| 9 | major | `appointments.py`, time off | No test that one person's time off leaves the others free | drop the filter: all green | fixed in `4e479b8` |
| 10 | minor | `appointments.py`, `request_key` | A used key with other details answered with the old booking; now refused (`key_used`) | POST twice, another hour | fixed in `4e479b8` |
| 11 | minor | `diary/staff.py`, time off | A double click stored it twice | POST twice | fixed in `4e479b8` |
| 12 | minor | `test_diary.py` | Not tested: `APP_ENV` not given, five audit events, the `staff_id` filters, another time zone; `765` could match a random id | mutations in the QA report | fixed in `4e479b8` |
| 13 | minor | migration header, `overview.md`, contract `routers` | A wrong test file name (`6e28579`), 14 modules, the diary's router unlisted | read | fixed in `4e479b8` |

---

## Verification

---

## Outcome
