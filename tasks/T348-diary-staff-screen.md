---
id: T348
title: Say who works, when, and what each person does ("צוות"), with days off
group: later
track: fast
tags: ui
depends: T347
touches: apps/web/, tests/e2e/diary-staff.spec.ts, docs/design/README.md
status: building
lane: diary-screens
branch: task/T348-diary-staff-screen
pr:
done:
waits:
spend:
---
# T348: The staff screen of our own diary

## Brief (written by the orchestrator)

### Goal
The owner says who works, on which days and hours, and which treatments each person does. First screen of the booking diary add-on
(`docs/plan/booking-service-plan.md` section 3; ADR-046). Built on T347's branch (owner's yes, tonight only); it merges after T347.

### In scope
1. **"צוות"** at `/businesses/<id>/diary/staff`: a person picker (name, and a short line of their treatments; inactive ones last and marked), then the
   chosen person's weekly hours with the break, treatments with their length, and time off. Sunday first; the business's time zone.
2. **Add and edit** a person in one form: name, treatments, each day's hours with at most one break. The API replaces treatments and hours as a
   whole, so the form sends all of them, and keeps `employee_id` and `is_active` as they were. A treatment with no length is
   marked "cannot be booked until it has a length", with a link to the services section. No treatments in the Brain: say so and link there.
3. **Make inactive / active again.** Inactive asks first, says how many upcoming appointments stay (`upcoming_appointments`), and deletes nothing.
4. **Time off**, whole local days, first to last day included, for this person or for everyone. Before saving, a review step lists the booked
   appointments in it (`GET /appointments`, status `booked`); after saving, the API's own `affected` list is what is said. The screen says that they
   stay, and that the customers were not told. Remove a time off, with a confirm. Everyone's time off shows on every person, marked so.
5. **Sidebar**: "צוות" in "הקמה והגדרות", shown only when the mode is `own` (read in the layout with the short timeout; not read = not shown).
6. **The switch**, only where the web server has `APP_ENV=local`: a card on "חיבורים" for owner and administrator, Google or our diary, saying that it
   is for this local setup and that no appointment is moved or cancelled. A link from it to "צוות" (staff can be prepared before switching).

### Out of scope
The diary itself, moving or cancelling (T349); templates and rules (T350); linking a person to the Brain's employee; reasons for time off; part-day blocks; any API,
schema, Makefile or `scripts/` change.

### Acceptance criteria
1. Three people, with hours, a break and treatments, can be added and are there after a reload, at 390 and 1280 px, right to left, no sideways scroll.
2. A day off, for one and for all, shows the affected appointments before it is saved; saving moves none. It covers whole local days, also over a clock change.
3. Making a person with upcoming appointments inactive says how many first; the person, their hours and appointments remain and it can be undone.
4. An operator and a viewer see the page with no control that changes anything; the API's 403 also has its own words.
5. Loading of the action, empty (nobody yet), load error with a retry, and lost connection (503 or no answer: what was typed stays, and it is said that it may or may
   not have been saved) all exist; so do the full list (409), too many requests (429) and a refused field (422, at the field, focus moved there).
6. The sidebar entry and the page's place in it: shown with `own`, absent with `google` and when it cannot be read; the page itself opens in both.
7. The switch is not drawn when `APP_ENV` is not `local`; the API's refusal (`diary_mode_refused`) is said in words.
8. Every string is in `he` and `en`; keyboard only works, dialogs give focus back; no customer name or phone in a log.

### Files likely touched
- `apps/web/src/app/[locale]/businesses/[id]/diary/staff/page.tsx`, new `components/diary-staff-*.tsx`, `src/api/diary.ts`, `src/business/diary-*.ts`, `business/load.ts`,
  `business/sections.ts`, `api/call.ts` (a refusal and 429, without changing the others), `[id]/layout.tsx`, `app-sidebar.tsx`, `sidebar-items.tsx`, the integrations page and screen
- `apps/web/messages/{he,en}.json`, tests beside the files, `tests/e2e/diary-staff.spec.ts`, `docs/design/README.md` (one row)

### Tests
Failing first. Unit: local day to instant over both Israeli clock changes; form to request (whole replacement, `employee_id` kept); each failure state; roles;
sidebar by mode; switch by `APP_ENV`. One browser test for 1, 2 and 3 with a real API; appointments are made through the API (mode `own`).

### Risks and what to read first
`.claude/rules/web.md`, `docs/design-system.md`, `docs/process/gotchas.md` (no `loading.tsx` here), `modules/diary/{router,models,staff}.py`. Follow the patterns of
`integrations-calendar-card.tsx` (actions, dialogs, focus) and `day-fields.tsx`. Demo screen 6 is `tasks/evidence/T348/demo-staff.png`: layout only, its look comes from the kit.
Ranges are at most 62 days a call: read the coming year in several calls. A single form of the name in Hebrew must not assume a person's gender. T349 reuses the
time helpers and the API client, so keep them apart from the components. T344 owns the receptionist's code: do not touch it.

### Questions for the owner
None that stop the work: the local-only switch and "the customer was not told" were agreed on 2026-12-30. The Hebrew is a draft (T348-1).

## Build log

**Built.** "צוות" at `/businesses/<id>/diary/staff` (picker, week, treatments, time off with review, add/edit form, inactive and back), the sidebar entry
with mode `own`, the switch card on "חיבורים" with `APP_ENV=local`, `api/diary.ts` and `business/diary-time.ts` for T349. No API or schema change.

**Decisions.**
- `api/call.ts`: a 429 is `error` with a `tooMany` mark only the diary reads, so no other screen changes.
- A time off can be chosen from today to 364 days ahead, the span the page reads; the list shows what overlaps that span.
- Making inactive/active re-reads the person and sends them as stored, with only the state changed.
- Customer phones are not sent to the browser.
- The switch card also says the receptionist does not book in our diary yet: true until T352, which must remove that sentence.

**Outside "Files likely touched".** `business-dashboard.tsx` (the overview's links leave out diary pages), `config/server-env.ts` (`isLocalSetup`).

**Commands** (cloud machine, T347's migration applied).
- `make lint`, `make typecheck`, `make imports`: exit 0; import contracts 27 kept, 0 broken.
- `vitest run` in `apps/web`: 175 files, 5123 passed, and then the new staff page test (10 cases). In `packages/ui`: 17 files, 279 passed.
- `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off diary-staff.spec.ts integrations.spec.ts'`: 5 passed.
- Not run: `make integration`, `make tenant-isolation` (no Python changed), the other browser specs (CI).

**Not verified.** The API's 409 `entry_limit_reached`, 429 and 403 are shown by unit tests only, not against the real API. The Hebrew is a draft (T348-1).
Screenshots: `tasks/evidence/T348/staff-{list,edit,time-off-review,empty}-he-{390,1280}.png` (time fields show AM/PM: the test browser's locale).

**For T347's author.** `employee_id` has no foreign key: a person linked to a Brain employee who is later deleted gets 422 `employee_id` on every save,
also when only made inactive. This screen never links one.
