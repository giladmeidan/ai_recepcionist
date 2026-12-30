---
id: T347
title: Our own diary underneath: staff, hours, appointments and free times per person, with no screen yet
group: later
track: full
tags: schema, security
depends:
touches: supabase/migrations/20261230210000_diary.sql, apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/app.py, apps/api/src/aibos_api/core/errors.py, apps/api/src/aibos_api/modules/audit/service.py, apps/api/src/aibos_api/core/rate_limit.py, apps/api/src/aibos_api/core/settings.py, .env.example, apps/api/src/aibos_api/modules/identity/limits.py, apps/web/src/chat/, packages/api-contracts/, pyproject.toml, docs/architecture/overview.md, docs/plan/booking-service-plan.md, tests/tenant-isolation/, tests/integration/test_diary.py, apps/api/tests/
status: done
lane: project
branch: task/T347-diary-foundation
pr: 205
done: 2026-12-31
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

For `72d949f` (not pushed). Since `3a33d37` only the diary's limits changed: six became settings, `SERVICES_MAX` was dropped, one test added. Re-run on `72d949f` (2026-12-30): `test_diary.py` + `test_diary_free.py` + `test_settings.py` `172 passed`; `make contract-check` `in sync`; `make imports` 27 kept, 0 broken. AC 1-7, 9, 10, the review rows, time off, AC 8 and the two "beyond the brief" lines stand from `4bf8a84` and `3a33d37`. No paid call. The shared `postgres` had no diary table (count 0, at `3a33d37`).

AC 1: met. 20 rounds of 6 overlapping adds sent together: `{'409 time_taken': 100, '201': 20}`; 10 rounds of 2 moves + 1 add onto one time: one winner per clash; `overlapping booked pairs: ['0']`; gap 30, 10:00 and 11:00 together: 10 of 10 gave `201` + `409 time_not_free ['gap']`.
AC 2: met. Three adds at 10:00 sent together: `['201', '201', '201']`; rows `דנה 11 10:00`, `מיכל 11 10:00`, `נועה 11 10:00`.
AC 3: met. Break: `09-12, 14-17`; 150 min: `09:00 10:00 14:00 15:00`; no length: none; non-doer and inactive absent; 2h notice: first `10:00`, desk `09:00`; 3 days ahead: 13th 8 starts, 14th 0; gap 30 around 10:30-11:30: `09:00, 12:00, 14:00...`; time off, everyone's day off and a Brain closed date leave none; 2027-03-26: no `02:xx`, `01:30+02:00` then `03:00+03:00`; 2027-10-31: `01:30+03:00` then `02:00+02:00` (the second 01:00 hour is not offered; a desk add there gave 201).
AC 4: met. Moves onto a taken time (also with `outside_rules`), after closing, to an unknown or inactive person: 409/422, `row unchanged: True` each, 0 audit rows; a 15-minute move over its own old time: 200.
AC 5: met. `p1 10:30-14:00 affected` = its 10:00 and 12:00 (shown as `08:00`, `10:00` UTC); for everyone: 4 booked, the cancelled one left out; `appointments unchanged: True`, also after DELETE.
AC 6: met. B on A's address: 16 of 16 routes `404 not_found`; B with A's ids: 404 or 422 `unknown`, the list 0; SQL as B on six tables: select 0, update/delete 0 rows or 42501, insert 42501; `A's six tables unchanged: True`; anon, service_role, aibos_job hold 0 grants; RLS enabled and forced on six.
AC 7: met. 16 routes x 4 roles: every GET 200 for all; rules, mode, staff, time off: owner and administrator 200/201/204, operator and viewer 403; add, move, cancel, no-show: operator 200/201, viewer 403. SQL: viewer updates 0 appointments, operator 0 staff rows and `42501` on staff insert.
AC 8: met (re-run; `create_app` in process, throwaway database). First add with no `duration_minutes`, same key again: none `200`, 60 `200` (same id), 90/59/61 `409 appointment_state ['key_used']`. First add with 90: none `200`, 90 `200`, 60/59/61 `409 key_used`. `rows`: 2 booked, one per key. 3 at once, one `201`, two `200`, is in `test_diary.py`.
AC 9: met. 116 diary audit rows, matching name/phone/question: `['0']`; grep of the server log for them: no hit, including a forced database error (500, `SQL parameters hidden`) and seven refused bodies.
AC 10: met. New business: `google`, no settings row, add gives `409 diary_off`; `PUT own` with `APP_ENV` not given or `production`: `409 diary_mode_refused`. 19 booking, calendar and tool test files: `1708 passed`; `git diff --stat origin/main` of them: empty.
AC 11: met. The migration only adds (unchanged since `4bf8a84`; catalog diff then: `removed or changed: 0`). CI on `2efbe2c` (the code of `72d949f`; only this file differs; line updated by the builder, 2026-12-31): `verify`, the ten `gate` legs (with `e2e`) and GitGuardian all `success`, run 52853415903; the same on `3a33d37`. `gate (isolation-matrix)` log: `1288 passed in 90.93s`, none skipped, so `test_every_matrix_case_is_parametrized_from_the_registry`, which failed before, ran and passed. Here: `-k "parametrized_from_the_registry or diary"` on the matrix file: `72 passed, 71 skipped, 1145 deselected`; `test_diary.py` + `test_diary_free.py`: `70 passed`.

Review rows 1-13: fixed (the matrix failure row 1's fix brought is gone, AC 11). Row 1: `-k "place_an_id or planted"` 83 passed. 2-4: mypy, the audit tests, `tsc` and `failure.test.ts` pass. 5: 20 runs `20 passed`. 6: PUT what GET returned: 200. 8, 9: with each check removed in a copy, its test fails. 10: see AC 8. 11: twice, and 6 at once: one row. 12, 13: `test_diary.py` + `test_diary_free.py` 70 passed, imports 27 kept.
Row 7, over HTTP (50 people, 14 days, 5-minute steps), old `2a0a5fe` then now: 500 times off 1.98 s, `GET /settings` meanwhile 1.83 s -> 0.68 s, 0.11 s; 2000: `503` after 4.87 s, 4.73 s -> 0.79 s, 0.19 s. 5 at once: 2.34 s. The 501st: `409 entry_limit_reached`; 125 writes: 120 then 429.
Time off (re-run, clock at 10 Jan 08:00): ended at 07:00 `422 validation_error ['past']`; ending exactly now `422`; 06:00-09:00 `201`; ending 08:01 `201`; 1 Dec to 17 Jan `201`, `affected` 2. So row 7's leftover (ended rows accepted and not counted) is closed for new writes. With the two source files of `4bf8a84`, the new tests for the repeated key and ended time off fail (`2 failed`).
Tried beyond the brief: resending the add form after the appointment was moved gives `409 key_used`; after its treatment is deleted from the Brain a move needs `outside_rules` (cancel works). Appointment times come back in UTC, free times in the business's zone.
Definition of done, limits: met. `diary_staff_limit`, `diary_time_off_limit`, `diary_range_days`, `diary_free_days`, `diary_days_back`, `diary_days_ahead` are bounded settings with defaults 50, 500, 62, 14, 31, 366 in `core/settings.py` and `.env.example`. `test_every_limit_is_the_setting` runs all six at other values; in a copy, with each one put back as its old constant, it failed (6 of 6). `service_ids` has no cap of its own: each must be a treatment of the Brain, once. Other bounds in `diary/models.py` are input shape, most of them the database's checks; two are not database checks: one break a day (`SHIFTS_A_DAY`) and at least 5 minutes for a typed duration.
`spend` in the status block is empty: there was no paid run. `ui` and `ai` lines: not tagged.

---

## Outcome

Our own diary works underneath: staff with treatments and hours, time off, appointments (add, move, cancel, no-show) and free times per person, over the API. There is no screen yet (T348 to T350) and it is switched on only on a local machine; every business stays on Google.

After the verification, by the builder: the failure in AC 11 was a new test missing from the list `NOT_PER_TABLE`; it is listed now. The two gaps it named are closed with a test each: a used key with another length is refused (AC 8), and time off that has ended already is refused (row 7). AC 11 is met when CI is green on the last commit; the checks of pull request 205 are the evidence.

The limits of the diary are settings (`DIARY_*` in `.env.example`), as the rule of 2026-12-16 asks; they were constants until the second verification. Two shapes stay in the models: one break a day, and a typed length of at least 5 minutes.

Left as it is: an appointment whose treatment was deleted from the Brain moves only with `outside_rules`.
For T352: about 0.7 s for the free times of 50 people over 14 days, so ask for one treatment and few days.
