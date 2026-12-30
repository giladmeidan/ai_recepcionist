---
id: T350
title: Start booking from a ready template and adjust it ("הגדרת התורים")
group: later
track: fast
tags: ui
depends: T349
touches: packages/domain-schemas/, apps/api/src/aibos_api/modules/diary/, apps/api/tests/, tests/integration/test_diary.py, packages/api-contracts/, apps/web/, tests/e2e/diary-settings.spec.ts, docs/design/README.md
status: building
lane: diary-screens
branch: task/T350-booking-templates
pr:
done:
waits:
spend:
---
# T350: Templates and booking settings

## Brief (written by the orchestrator)

### Goal
A salon picks a ready template close to its kind of work and changes what it needs, instead of filling in every booking rule. Third screen of the booking
diary add-on (`docs/plan/booking-service-plan.md` sections 3 and 4; ADR-046). Built on T349's branch; it merges after T347, T348 and T349.

### In scope
1. **Four templates as data**: `packages/domain-schemas/booking-templates.v1.json` and its JSON Schema, read and checked by `modules/diary/templates.py`. Each holds an id, the rules of
   plan section 4 (as `Rules`), at most three questions (Hebrew), `suits` (business categories, only to mark a card as fitting) and common treatments with a suggested length. No price.
2. **A route that lists them**, for a signed-in user. It is fixed data: it reads nothing of a business.
3. **"הגדרת התורים"** at `/businesses/<id>/diary/settings` (sidebar as "צוות", mode `own` only). With no template chosen: the four cards, and "start without a template". After that: the
   settings form with "change template".
4. **Applying**: first a review that says what will change (old and new), what stays because the owner set it, and which treatments without a length get a suggestion (each editable, each can
   be left out). Nothing is saved before the owner confirms. A rule counts as set by the owner when it differs both from the default and from the value of the template chosen before.
   The rules go through `PUT /diary/settings`; lengths through the Brain's own route for a service, only for a treatment that still has none. After: what was changed and what failed.
5. **The form**: who picks the person, approval, up to three questions, notice, days ahead, gap, step, cancel until. A note not to ask about health. Fixed rules are said, not shown as switches
   (section 4, "Always fixed"). Beside it a preview: a short example chat made by code from the form's values, marked as an example.
6. The screen says that the receptionist does not use these settings yet (T352, T353): today only the owner's own diary uses the gap and the step.

### Out of scope
The setup agent filling this in (T351); the receptionist using it (T352); approval of bookings (T353); a template editor; new rules; any schema change.

### Acceptance criteria
1. Applying never changes a rule or question the owner set, nor a length that exists, and says what it changed. Applying the same template twice changes nothing. If the settings changed since the
   review, nothing is saved and a new review is shown.
2. No template holds a price; no code branches on the template's id or the business's category (`suits` is only compared).
3. Every template passes the API's own `Rules`; a bad file (unknown field, a fourth question, a value outside the limits) is refused when it loads.
4. A value outside the limits is refused by the API (422), and the screen says it at the field and keeps what was typed.
5. At most three questions; the note about health is always visible beside them.
6. Owner and administrator change; operator and viewer only read. 403, 429, a lost answer and a load error have words. A partly saved apply (rules saved, one length refused) says exactly that.
7. Hebrew right to left at 390 and 1280 px, keyboard only, all strings in `he` and `en`. The preview follows the form without saving.

### Files likely touched
- `packages/domain-schemas/booking-templates.v1.json`, its schema and the README row; `modules/diary/templates.py`, `router.py`; `packages/api-contracts/**` (`make contracts`)
- `apps/web/src/app/[locale]/businesses/[id]/diary/settings/page.tsx`, new `components/diary-settings-*.tsx`, `src/api/diary.ts`, `src/business/diary-*.ts`, `sidebar-items.tsx`, `messages/{he,en}.json`
- `apps/api/tests/test_diary_templates.py`, `tests/integration/test_diary.py`, web tests, `tests/e2e/diary-settings.spec.ts`, `docs/design/README.md`

### Tests
Failing first. API unit: the file, each template against `Rules`, each kind of bad file, the schema is fresh. Integration: the route (signed in, signed out). Web unit: what a template changes and keeps,
the length suggestions, the changed-since-review case, a partly saved apply, roles. One browser test: pick, review, apply, change a rule, reload.

### Risks and what to read first
`.claude/rules/{web,api}.md`, `modules/billing/catalog.py` (the pattern for a data file), T348's and T349's Reviews. Demo screens: `tasks/evidence/T350/demo-*.png` (layout only).
**No guarded file** (`conftest.py`, `pyproject.toml`, `Makefile`, `scripts/`, `docs/process/`): if a check demands one, stop and report. T344 owns the receptionist's code.

### Questions for the owner
None that stop the work. The template values are the plan's (its question 6: start with them); the lengths are my own draft (T350-1), and the Hebrew is a draft (T350-2).

## Build log

**Built.** Four templates as data with a schema (`diary/templates.py`), `GET /v1/diary/templates` (templates and the default rules), and "הגדרת התורים" at
`/businesses/<id>/diary/settings`: cards, a review before applying, one form for every rule with an example chat beside it, a sidebar entry with mode `own`.
No schema change; no new dependency. What a template changes, keeps and suggests is one pure module, `apps/web/src/business/diary-settings.ts`.

**Decisions.** "No template chosen" (cards shown) means `template` is null and every rule is the default, so rules saved without a template are not hidden
behind the cards. Re-applying the current template leaves its suggested lengths unticked, so confirming changes nothing. A suggestion needs whole words (a
leading ה, ו or ל is allowed, "+" reads as "ו"); the longest phrase wins, a tie goes to the longer appointment. I added spelling variants to the listed
words (נשים, צביעת שורש, שעוה, ...). Operator and viewer get the form switched off, not the cards. Apply re-reads settings and Brain, then writes rules, then lengths.
**Outside "Files likely touched".** `app.py` (include the new router), `.prettierignore` (the generated schema, as for the other two), `business/load.ts`,
`business/sections.ts`, `diary-staff-status.tsx` (its status line takes any state), the domain-schemas README, `docs/architecture/overview.md` (diary row).
**Limits.** `PUT /diary/settings` has no version: a change made between the apply's re-read and its write is overwritten, and the form's own "שמירה"
replaces all rules without a check. The template values and lengths are drafts no salon was asked about; the Hebrew is a draft (T350-2).

**Found in the browser.** `t.rich` drops a function given for a `{value}` placeholder: three texts were blank (now tags, with assertions).

**Commands (final code).** `make lint`, `make typecheck`, `make imports`: exit 0, 27 contracts kept. `make contract-check`: in sync.
`pytest` diary free, templates, user routes: 56 passed. `tests/integration/test_diary.py`: 39 passed. Tenant isolation, route-walk tests only: 15 passed.
`pnpm vitest run` (apps/web): 185 files, 5311 passed. `make e2e E2E_ARGS='--trace off diary-settings.spec.ts diary.spec.ts'`: 2 passed (the last commit
before this log). Screenshots `tasks/evidence/T350/settings-*.png`.
**Not verified.** `make verify` and the other stages (CI); the screen in English or as a viewer in a browser (render tests only); a screen reader.

