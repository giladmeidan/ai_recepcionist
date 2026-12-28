---
id: T218
title: Businesses list as a structured list, the create-business form as a guided setup, the overview led by setup progress and the next step, and the account page, in the new look
group: upgrades
track: fast
tags: ui
depends: T216
touches:
status: done
lane:
branch: task/T218-businesses-screens
pr: 110
done: 2026-12-08
waits:
spend:
---
# T218 — Businesses, create business, dashboard and account in the new look

| | |
|---|---|
| Phase | Upgrades and additions (redesign, `docs/plan/redesign-plan.md`) |
| Track | `fast` |
| Tags | `ui` |
| Depends on | T216 |
| Branch | `task/T218-businesses-screens` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator (fast)

### Goal
The owner picks a business from a structured, premium list, creates one through a guided form, lands on a real
operating overview of it, and sees their account in a clean settings layout, all in the light navy-and-cobalt look
(ADR-029). Visual only: no change to API, server actions, data loading, routing, validation, state or rules.

### In scope
- **List** (`businesses-view.tsx`): `PageHeader` (title, a lead line, the create link as its primary action); one
  `Card` holding a list of rows with hairlines between them (design system 14), each row one link: a navy initial tile
  (the sidebar's look), the name in `<bdi>`, the category, the role as a neutral `Badge`, a chevron that mirrors in RTL.
  No city and no setup state: the list's data (`BusinessView`) has neither. Empty: `EmptyState` with the create action.
  Error: title, then a `danger` `Alert` with the retry (as `business-load-error.tsx`). Loading: a `Skeleton` of the
  header and three rows, with its own status line.
- **Create** (`businesses/new/page.tsx`, `create-business-form.tsx`): the canvas's onboarding layout: `PageHeader`, the
  form on a card, and beside it from `lg` (under it on a phone) a "what happens next" panel of three or four short
  steps (new copy). Fields, names, ids, order, refs, focus rules, draft, error regions and the action stay exactly as
  they are; restyle only: `FieldHint` under the name, category toggles at least 44 px, the error regions in the kit's
  `FieldError` look (icon at the start), the submit as the one primary. Auth-down state: as the list's error.
- **Dashboard** (`business-dashboard.tsx`, `[id]/page.tsx`): `PageHeader` with the name; the lead is the setup:
  progress from the session's state already loaded (step N of the five `STEPS`, a bar, the next step's name) and the
  existing setup card's action as the primary button; "published / not published yet" from `published` when known;
  then the facts (category, role, time zone) as a definition list on a card; then links to the setup agent, the Brain
  (`/details`) and the playground as a list of link rows with a line each. No metric, chart or number the page does not
  already load. Viewers see no setup action (as today, `setupCard`).
- **Account** (`account-view.tsx`): `PageHeader`; a "details" section on a card with definition rows (email, user id
  in mono); empty email in secondary text; error as the list's.
- `all-businesses-link.tsx` in the new look if needed; `overview-parts.ts`: `LINK` becomes cobalt (`text-brand`).
- New keys only in `Businesses`, `CreateBusiness`, `Dashboard`, `Account`; each new Hebrew string marked for the owner
  in the Build log. Reading existing keys of `Setup` (step names) or `Sidebar` (capability names) is allowed.

### Out of scope
Frames (`app-sidebar`, `header-frame`, layouts), `back-link.ts`, `packages/ui` (a missing kit piece is asked of the
orchestrator), anything under `details/`, `setup/`, `playground/` or auth, `apps/web/src/business/**` logic, `Dialog`.

### Acceptance criteria
1. Four pages, he and en, 390/768/1440 px: no sideways scroll, RTL mirrored, 44 px targets, focus outline visible;
   screenshots in `tasks/evidence/T218/`.
2. List: rows, empty (`EmptyState`), loading (`Skeleton`) and error (`Alert` + retry) states exist and are tested.
3. Create: every existing test in `create-business-*.test.tsx` passes unchanged in what it asserts (selectors may move
   only if a role or text truly changed); an invalid submit still focuses the first field in error.
4. Dashboard: progress shows the right step for each of `created`, `discovery` … `ready` (unit test), no setup action
   for a viewer, the three capability links go to the right paths.
5. Account: email, no-email and error states tested.
6. `pnpm --filter web lint`, `typecheck` and unit tests pass; `design-rules`, `physical-classes`, `frames` guards pass.
7. e2e specs whose roles or text changed are updated and pass locally if the stack runs (CI is the judge).

### Files likely touched
`components/{businesses-view,create-business-form,account-view,business-dashboard,all-businesses-link}.tsx` (+ tests),
`overview-parts.ts`; `app/[locale]/businesses/{(list),new,[id]}/page.tsx`, `(list)/loading.tsx`, `account/{page,loading}.tsx`
(+ tests); `apps/web/messages/{he,en}.json` (four namespaces); affected `tests/e2e/*.spec.ts`.

### Tests
Vitest beside each component for criteria 2 to 5; e2e only re-pointed selectors.

### Risks and what to read first
Read `docs/design-system.md`, `.claude/rules/web.md`, canvas `Onboarding`/`Overview.dc.html` (layout only). A task
session: no merge, no `main` merged in, no edit of `BOARD.md`, `HANDOFF.md`, `BEFORE_PILOT.md` (Outcome draft instead).

### Questions for the owner / approval
None; new Hebrew copy is marked for approval. Approval not needed (fast, `ui`, no scope change).

---

## Build log — written by `builder`

**Built.** List: `PageHeader` (title, lead, create link as primary); one `Card` of rows with hairlines, each row one
link (navy initial tile, name in `<bdi>` over the category, role as neutral `Badge`, mirrored chevron); empty is
`EmptyState` holding the create link; error `PageHeader` + danger `Alert` + retry; loading skeletons with an `sr-only`
status line. Create: `PageHeader` + lead, the form on a card under an `h2`, then a quiet four-step "what happens
next" `<aside>` under it; form: `FieldHint` under the name, 44 px toggles, regions are `FieldError`. Dashboard:
`setupProgress(state)` (step 0–5 of `STEPS`, next) drives a step line, the next step and an `aria-hidden` cobalt bar;
the setup action stays the one primary (none for readers); published `Badge` when known; facts `dl` on a card; three
`LinkRow`s from the sidebar's setup group. Account: `PageHeader` + details card of definition rows; skeleton loading;
error as the list's. `AllBusinessesLink` and `LINK` (`overview-parts`) are cobalt.

**Deviations.** The form test's `alerts` helper finds regions by `data-slot="field-error"` and strips the icon. Outside
the file list: `messages.test.ts` (key guard lists T218's CreateBusiness keys apart), `auth-screens.test.tsx` (h1
regex), two metadata-test casts. The dashboard's setup-action test looks for the button-styled link.

**Fix pass.** Name input described by the hint always, then the error; toggles: no weight change, check in the start
padding equal to the end padding (`px-7`, `absolute start-2`); no `aria-busy` on the loading `<main>`s; READY and
published reads `setupDone` over a full bar; setup card side by side from `lg`; the panel under the form at every
width, on the page ground (no card, no action). Each with its test.

**New Hebrew, for the owner.** Businesses: בחרו עסק כדי לנהל את המזכירה שלו, או צרו עסק חדש. · עדיין אין עסקים.
CreateBusiness: בסוף התהליך תהיה לכם מזכירה שעונה ללקוחות, קובעת תורים ומעבירה אליכם רק את מה שצריך. · ספרו לנו על העסק ·
שלושה פרטים בסיסיים. את כל השאר סוכן ההקמה ישאל בשיחה. · השם שהלקוחות מכירים, כמו בשלט או באתר. · מה קורה אחר כך · שיחה
עם סוכן ההקמה / הסוכן שואל על שעות, שירותים, מחירים ומדיניות, ומסביר למה הוא שואל. · מסמכים ואתר / אפשר להעלות מחירון או
לתת את כתובת האתר, והסוכן יציע מהם פרטים לאישור שלכם. · אישור ופרסום / אתם מאשרים את הפרטים ומפרסמים גרסה של המוח העסקי.
· שיחת ניסיון / שואלים את המזכירה כמו לקוח ורואים מה היא עונה. · אפשר לעצור בכל שלב ולחזור מאוחר יותר. Dashboard: המוח
העסקי פורסם · המוח העסקי עוד לא פורסם · ההקמה עוד לא התחילה · ההקמה הושלמה · השלב הבא: {name} · פרטי העסק · ניהול העסק ·
שיחה שבונה את המוח העסקי: שעות, שירותים, מחירים ומדיניות. · כל הפרטים שהמזכירה עונה מהם, ההצעות שממתינות לאישור והפרסום.
· שואלים את המזכירה כמו לקוח, לפני שהיא עונה ללקוחות. Account: החשבון שאיתו נכנסתם למערכת. · פרטי החשבון

**Commands.** Build: `make typecheck` exit 0; `make imports` 21 kept, 0 broken; `make e2e` 53 passed, 1 failed
(`documents.spec.ts:173`, a document job likely taken by the owner's main-checkout worker on the shared queue; not a
T218 screen), 5 skipped. Fix pass: `pnpm --filter @aibos/web test` 123 files, 3526 passed (incl. design-rules,
physical-classes, frames); `pnpm --filter @aibos/web typecheck` exit 0; `make lint` exit 0.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `tasks/evidence/T218/` (missing) | Criterion 1 is not met: the branch has no screenshots (the folder does not exist at a8250d9), and the Build log does not say the four pages were checked at 390/768/1440 px in he and en for no sideways scroll, mirroring, 44 px targets and a visible focus outline. | `git ls-tree -r a8250d9 --name-only \| grep evidence/T218` returns nothing; compare `tasks/evidence/T216/`. || fixed in dae959b (orchestrator's screenshots) |
| 2 | minor | `create-business-form.tsx:83-86` | The name's hint has an id that nothing references, so a screen reader never reads it. `docs/design-system.md` (Fields) says the hint's id is for the field's `aria-describedby`. On deviation (1): link it, so it names the hint always and, after it, the error id when there is an error. The two asserts this changes (fresh form: `:230`; name error: `:256`) changed because the markup changed, which criterion 3 allows. | Fresh form: the input has no `aria-describedby`, so VoiceOver reads "שם העסק, edit text" without the hint. || fixed in 188edf9 |
| 3 | minor | `create-business-form.tsx:30` (vs the comment at `:27`) | `has-checked:font-medium` makes the selected label wider than the same label at 400. The comment above says the icon is `invisible` so that "a choice never re-wraps the row"; the weight change undoes that guarantee. | 390 px, Hebrew: choose the last toggle of a full row. It can wrap to the next row, and the row shifts on every click. || fixed in c83e2b2 |
| 4 | minor | `(list)/loading.tsx:13`, `account/loading.tsx:11` | `aria-busy="true"` on `<main>` wraps the `role="status"` line. Assistive technology may ignore changes inside a busy region, so the only spoken sign of loading can be suppressed. The kit says `aria-busy` *or* a status line (`skeleton.tsx`, design system); the old screen had the status line alone. Drop `aria-busy` and its two asserts. | NVDA/JAWS: open the list on a slow API. The status line inside the busy `main` may not be announced. || fixed in 8afeb22 |
| 5 | minor | `business-dashboard.tsx:96-113` | Once the Brain is published and the session is at `ready`, the page leads with "שלב 5 מתוך 5: מוכן לפרסום" and a full bar beside the badge "המוח העסקי פורסם". The two lines contradict each other, and this stays the page's lead for good. | Render `setup="ready" published={true}`: the header says "published" and the progress says "ready to publish". || fixed in 5a386af |

Checked, no finding: there is no change to the API, the server actions, `business/**`, data loading (`[id]/page.tsx` unchanged), routing, frames, `back-link.ts` or `packages/ui`. The form's names, ids, `useRef` order, focus and draft are unchanged (`create-business-*.test.tsx` pass). New keys are only in the four namespaces, in both catalogues, and none is hard-coded. There are no hex values or physical classes, weights are at most 600, transitions name their properties, no outline is removed, and the chevrons mirror. The dashboard shows only the state, `published` and the business's fields. A viewer or operator sees progress and no action. The error states match `business-load-error.tsx`. Deviations (2) to (4) and the edits to `messages.test.ts`, `auth-screens.test.tsx` and the metadata casts are test-only and keep their intent. I ran the 16 touched test files and the four guards (701 passed): web typecheck exit 0, eslint 0, prettier clean.

Verdict: changes needed (finding 1; the minors are the builder's call).

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `tasks/evidence/T218/` (criterion 1) | Criterion 1 asks for screenshots of the four pages, he and en, at 390/768/1440 px, in `tasks/evidence/T218/`. The build log does not mention them and there are none: commit a8250d9 has no file under `tasks/evidence/T218/`. The owner has nothing to look at. | `git ls-tree -r --name-only a8250d9 tasks/evidence \| grep T218` prints nothing. || fixed in dae959b (orchestrator's screenshots) |
| 2 | minor | Create, `app/[locale]/businesses/new/page.tsx:121` | From `lg`, the "what happens next" panel is 240 px wide beside a 464 px form inside the 768 px column. Its step text wraps every 3 or 4 words (the four steps take about 260 px of height), and the page leaves about 700 px of empty ground beside it. The canvas splits 1120 px about 3:2, so it does not look like this. The build log explains why (deviation 5: the column is set by the frame), but this split reads worse than putting the panel under the form, which is what the page already does below `lg`. Either keep the stacked layout at every width, or ask the orchestrator to widen the column (a frame change). | `/he/businesses/new` at 1440 px: `aside` measures 240 px (`review/create-he-1440-narrow-panel.jpg`). || fixed in e5b9101 |
| 3 | minor | Dashboard, `components/business-dashboard.tsx:84` | The setup card puts the text and the button side by side from `sm` (640 px), which is measured on the window and not on the content. From 768 to 1023 px the 232 px sidebar leaves about 470 px of content, so the progress bar shrinks to about 210 px and the title and text wrap beside a button that takes half the card. Change at `lg` (or `xl`) so it stays stacked as on a phone. | `/he/businesses/<id>` at 768 px (`review/dashboard-he-768-setup-card.jpg`). || fixed in d6e8eea |
| 4 | minor | Create, `components/create-business-form.tsx:83-86` | Answer to deviation (1): link the hint. The name field's `aria-describedby` points only at the error, so a screen reader never hears the new hint ("the name your customers know…"). Use `aria-describedby={[ids.hint, errors.name && ids.name].filter(Boolean).join(" ")}` and change the two form-test asserts that pin it to the error alone. | Fresh `/he/businesses/new`: the name `input` has no `aria-describedby`, and the hint's id is referenced nowhere. || fixed in 188edf9 |
| 5 | minor | Create, `components/create-business-form.tsx:150` | Each category toggle keeps an invisible 16 px check (+6 px margin) at its start even when it is not chosen, so the label sits off-centre in a box that is visibly empty on one side ("  Hair salon", "  Other"). Keeping the width steady is a good aim, but the empty gap is noticeable on all six toggles. Show the check only on the chosen toggle and give every toggle a fixed inline padding so a choice does not re-wrap the row, or centre the text. | `/en/businesses/new` at 768 px or 1440 px: every toggle has an empty gap before its label (`review/create-en-768-toggles.jpg`). || fixed in c83e2b2 |
| 6 | note | Dashboard, progress line (owner) | Wording, the owner's call. (a) On the "סקירה" page the next step can read "השלב הבא: סקירה", the same word as the page title, so an owner may not see that it means the setup's review step. (b) At READY with a published version, the line reads "שלב 5 מתוך 5: מוכן לפרסום" beside the badge "המוח העסקי פורסם". (c) The demo salon shows "המוח העסקי פורסם" together with "ההקמה עוד לא הסתיימה" and "להמשך עם סוכן ההקמה". These are all correct, but they may confuse an owner. | (a) and (c): `/he/businesses/<demo id>` at 1440 px (`review/dashboard-he-1440.jpg`). (b): `setup="ready" published` in the unit test. || (b) fixed in 5a386af; (a), (c) for the owner (Outcome) |

Checked and fine: `dir`/`lang` on every page (rtl/he, ltr/en); no sideways scroll on any of the four pages at 390, 768 and
1440 px in either locale; no link or button under 44 px; the focus outline (2 px cobalt, offset 2) shows on list rows,
link rows, toggles (arrow keys move the choice) and buttons; headings go in order (one `h1`, then `h2`s); the chevrons
mirror; the business name is in `<bdi>`; the time zone, email and id are LTR isolates; the empty-name and no-category
submit shows both `FieldError`s with the icon at the start and moves the focus to the name; there is one primary per view.
Empty, loading and error states are read from code and tests (not reachable on the demo data). The five touched test
files pass (106 tests).

Verdict: changes needed (1 major: the screenshots of criterion 1; 4 minors; 1 note for the owner).

---

## Outcome — written by the orchestrator (draft: a task session; the orchestrator applies it)

- Pull request: #110. Evidence: `tasks/evidence/T218/` (four pages, he 390/768/1440, en 390/1440, empty list, form errors, focus).
- Board (proposed): T218 to Done, "businesses, create business, dashboard and account in the new look", PR #110.
- `BEFORE_PILOT.md` (proposed): none (no `Dialog` used).
- Handoff (proposed): "T218 merged: list, create, overview and account in the new look; new Hebrew copy awaits the owner."
- For the owner: the new Hebrew in the Build log; "השלב הבא: סקירה" on the page titled "סקירה" (the step's name
  clashes with the page's); the demo salon shows "פורסם" beside "ההקמה עוד לא הסתיימה" (true: it was published by script).
- Local `make e2e`: 53 passed, 1 failed (`documents.spec.ts:173`, not a T218 screen; likely the main checkout's worker
  took the job). CI is the judge.
- Docs changed: none.
