---
id: T350
title: Start booking from a ready template and adjust it ("הגדרת התורים")
group: later
track: fast
tags: ui
depends: T349
touches: packages/domain-schemas/, apps/api/src/aibos_api/modules/diary/, apps/api/tests/, tests/integration/test_diary.py, packages/api-contracts/, apps/web/, tests/e2e/diary-settings.spec.ts, docs/design/README.md
status: done
lane: diary-screens
branch: task/T350-booking-templates
pr: 209
done: 2026-12-31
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
   be left out). Nothing is saved before the owner confirms. A rule counts as set by the owner when it differs from the value of the template chosen before; with none chosen, from the default.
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
leading ה, ו or ל is allowed, "+" reads as "ו"); a phrase inside or across a longer one is dropped, then the longer appointment wins. I added spelling variants to the listed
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
**Fix pass (findings 1-6).** Each had a failing test first. The example now says "tomorrow" for any notice up to a day, the default 2 hours too.
`make lint`, `make typecheck`: exit 0. `pnpm vitest run`: 185 files, 5323 passed. `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off diary-settings.spec.ts'`: 1 passed; screenshots retaken.

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/business/diary-settings.ts:116` | Criterion 1 fails for a rule the owner set back to the default. After a template, a value that differs from the template's can only be the owner's, but `planOf` also asks that it differ from the default. The code follows the brief's sentence in scope 4; that sentence contradicts criterion 1, so correct both. Fix: with a known template before, compare with that template only; with none, with the default. Add the test, none covers it. | Apply "סלון שיער", remove its question, save, pick the same template again: the review puts the question under "מה ישתנה", not "נשאר כמו שקבעתם", and confirming brings it back. The same for gap 0 after "ציפורניים" and approval "never" after "קוסמטיקה" (run on `planOf`: all three are `changes`, `kept` is empty). `applied.retry` sends an owner whose length failed down this path. | fixed in f8861c7 |
| 2 | minor | `apps/web/src/business/diary-settings.ts:69` | A treatment made of two listed ones gets the length of the longer phrase, not of the longer appointment, and it is ticked by default. The diary uses it at once. Fix: drop only a match that lies inside or overlaps a longer one, then take the most minutes. | `suggestedMinutes`: "מילוי והסרת לק" gives 30 (מילוי alone is 90), "הסרת לק ובנייה" 30 (120), "גוונים ותספורת גבר" 30 (150). | fixed in 33df0c1 |
| 3 | minor | `apps/web/src/components/diary-settings-screen.tsx:155` | "החלפת תבנית" drops what is typed and not saved, with no word, and the review is made from the stored rules. | Type gap 20, do not save, press "החלפת תבנית", then "חזרה להגדרות": the gap is the stored one. | fixed in a95ac83 |
| 4 | minor | `apps/web/src/components/diary-settings-preview.tsx:22` | The example's day is rounded down, so it offers a time the notice forbids. | Notice 47 hours: "יש מקום מחר ב-16:00" above "לפחות 47 שעות מראש". Notice 23 hours: "היום". | fixed in edef524 |
| 5 | minor | `apps/web/src/business/diary-settings-actions.ts:150` | A ticked treatment deleted since the review is skipped with `continue`: it is in none of `saved`, `failed`, `skipped`, and the note is the plain success "נשמר." (criterion 6). | Open a review, delete the service in another tab, confirm: nothing says its length was not saved. | fixed in 7a4a6a6 |
| 6 | minor | `apps/web/src/business/diary-settings.ts:45` | The range that strips vowel points, U+0591 to U+05C7, holds the Hebrew hyphen (maqaf, U+05BE), so two words become one and get no suggestion. | `suggestedMinutes` of "תספורת־גבר" in the hair salon is null; with a space it is 30. | fixed in 63f084c |

Checked, no finding: the plan's values against the file; the schema and bad-file tests; the route (signed-in only, no business data); no branch on id or category; 422, 403, 429, lost
answer, load error; the changed-since-review case; the service PUT carries every field; roles; strings in both files; Hebrew screenshots at 390 and 1280 (review, form) and 1280 (cards). Fast track holds.
Not run: test suites, `make e2e`, a screen reader. CI on pull request 209 was still running.

Verdict: changes needed (1 major, 5 minor)

---

## Outcome — written by the orchestrator

- Pull request: #209, 2026-12-31. Works now, when the business books in our diary: "הגדרת התורים", four ready templates with a review of what changes and what
  stays before anything is saved, suggested lengths for treatments that have none, and one form for every rule beside an example chat.
- New route: `GET /v1/diary/templates`, fixed data for a signed-in user. No model call, nothing spent.
- Not done: the receptionist does not use these settings (T352, T353; the screen says so). Two people who save at the same moment: the last one wins.
- To answer when convenient: T350-1 (the suggested lengths), T350-2 (the Hebrew). Docs changed: `docs/design/README.md`, `docs/architecture/overview.md`,
  `packages/domain-schemas/README.md`.
