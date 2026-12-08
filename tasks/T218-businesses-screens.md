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
