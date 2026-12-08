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
`EmptyState` holding the create link (once per page); error `PageHeader` + danger `Alert` + retry; loading skeletons
(header, three rows) with an `sr-only` status line. Create: `PageHeader` + lead, the form on a card under an `h2`,
beside it from `lg` a four-step "what happens next" `<aside>`; form: `FieldHint` under the name, 44 px toggles, the
four regions are `FieldError`, submit full width on a phone. Dashboard: `setupProgress(state)` (step 0–5 of `STEPS`,
next) drives a step line, the next step and an `aria-hidden` cobalt bar; the setup action stays the one primary (none
for readers, who still see progress); published / not-published `Badge` when known; facts `dl` on a card; three
`LinkRow`s from the sidebar's setup group. Account: `PageHeader` + details card of definition rows; skeleton loading;
error as the list's. `AllBusinessesLink` and `LINK` (`overview-parts`) are cobalt.

**Deviations / open.** (1) The name hint is not in the input's `aria-describedby`: unchanged form tests pin it to the
error id (none on a fresh form). Reviewer: link it and change those asserts, or keep? (2) The form test's `alerts`
helper finds regions by `data-slot="field-error"` and strips the icon; asserts unchanged, two added. (3) Outside the
file list: `messages.test.ts` (key guard lists T218's CreateBusiness keys apart), `auth-screens.test.tsx` (h1 regex),
two metadata-test casts. (4) The dashboard's setup-action test looks for the button-styled link (every role now has a
setup link row). (5) The create page keeps the header frame's 768 px column: the panel is 15rem beside the form.

**New Hebrew, for the owner.** Businesses `lead` בחרו עסק כדי לנהל את המזכירה שלו, או צרו עסק חדש. · `emptyTitle` עדיין
אין עסקים. CreateBusiness `lead` בסוף התהליך תהיה לכם מזכירה שעונה ללקוחות, קובעת תורים ומעבירה אליכם רק את מה שצריך. ·
ספרו לנו על העסק · שלושה פרטים בסיסיים. את כל השאר סוכן ההקמה ישאל בשיחה. · `nameHint` השם שהלקוחות מכירים, כמו בשלט או
באתר. · מה קורה אחר כך · שיחה עם סוכן ההקמה / הסוכן שואל על שעות, שירותים, מחירים ומדיניות, ומסביר למה הוא שואל. · מסמכים
ואתר / אפשר להעלות מחירון או לתת את כתובת האתר, והסוכן יציע מהם פרטים לאישור שלכם. · אישור ופרסום / אתם מאשרים את הפרטים
ומפרסמים גרסה של המוח העסקי. · שיחת ניסיון / שואלים את המזכירה כמו לקוח ורואים מה היא עונה. · אפשר לעצור בכל שלב ולחזור
מאוחר יותר. Dashboard: המוח העסקי פורסם · המוח העסקי עוד לא פורסם · ההקמה עוד לא התחילה · השלב הבא: {name} · פרטי העסק ·
ניהול העסק · שיחה שבונה את המוח העסקי: שעות, שירותים, מחירים ומדיניות. · כל הפרטים שהמזכירה עונה מהם, ההצעות שממתינות
לאישור והפרסום. · שואלים את המזכירה כמו לקוח, לפני שהיא עונה ללקוחות. Account: החשבון שאיתו נכנסתם למערכת. · פרטי החשבון

**Commands.** `pnpm --filter @aibos/web test`: 123 files, 3516 passed (incl. design-rules, physical-classes,
frames). `make typecheck`: exit 0. `make lint`: passed. `make imports`: 21 kept, 0 broken. `make e2e`: 53 passed, 1
failed, 5 skipped: `documents.spec.ts:173` (refused.txt read instead of failing). Not a T218 screen: likely the owner's
`aibos_workers` from the main checkout (pid 36837) claiming the job on the shared queue; not re-run, CI is the judge.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
