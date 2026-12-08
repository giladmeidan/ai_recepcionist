# T220 — Keep the Brain in the new look

| | |
|---|---|
| Phase | Upgrades and additions (redesign, `docs/plan/redesign-plan.md`) |
| Track | `fast` (screens only; `reviewer` and `ux-reviewer`) |
| Tags | `ui` |
| Depends on | T216 |
| Branch | `task/T220-brain-screens` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator (fast)

### Goal
"מוח עסקי" and its section, entry, new-entry and suggestion pages read as serious business software in the light
navy-and-cobalt look of `docs/design-system.md` (ADR-029), with the right density, in he and en, phone to desktop.

### In scope
- The overview (`details/page.tsx`, `details-overview`): the version bar with publish and the draft banner (kit
  `Alert tone="warning"`, no role); the three counters; the tabs as kit `TabsList`/`TabLink` (still `?view=` links).
- Waiting (`waiting-suggestions`, `waiting-list`, `suggestion-content`, `source-line`): conflicts first as
  side-by-side cards; groups folded; each suggestion a line that opens; the sticky bulk bar (`z-sticky`, `shadow-lg`).
- Facts (`brain-facts`, `facts-table`, `fact-search`, `entry-value`, `link-row`, `scroll-row`): one section at a time
  as a real table on one card with hairlines between rows (source, quote, search); on a phone it scrolls inside its
  own box, never the page.
- Recent changes and undo (`changes-card`, `undo`).
- The section, entry ("new" too) and suggestion pages and their forms (`details-section`, `details-form`,
  `details-fields`, `form-fields`, `day-fields`, `suggestion-form`, `suggestion-view`, `details-load-error`): kit
  `Label`, `Input`, `Select`, `Textarea`, `FieldHint`, `FieldError`, `PageHeader`; day/hours fields aligned.
- `status-pill.tsx`: becomes a thin wrapper over the kit `Badge` (same props `tone` approved/neutral/warning/danger;
  approved → `success` with `check`). `status-cue.ts` and `STATUS_CUE`: the kit's cobalt soft look.
- The publish warning box (`publish-form`): stays an inline box under the button (not `Dialog`: the heading takes
  the focus and the box lives in the form, which `setup.spec.ts`, T219's, asserts), restyled as the kit warning look.
  Its props, text, focus and submit behaviour do not change. Links move from `text-primary` to cobalt (`text-brand`).
- Unit tests and e2e specs (`details`, `details-refusals`, `suggestions`, `statuses`) updated only where an asserted
  role, class or text changed. New Hebrew strings (if any) marked for the owner in the Build log.

### Out of scope
- `apps/web/src/business/**` logic, server actions, proposals, publish/undo behaviour, routing, data loading.
- `sources-panel`, `website-form`, setup, playground, frames, `packages/ui` (a missing token or kit part: ask the
  orchestrator, never add it). `tasks/BOARD.md`, `HANDOFF.md`, `tasks/BEFORE_PILOT.md` (proposed lines go in Outcome).
- No merge, no merge of `main`, no clean-up: this task session stops at the pull request.

### Acceptance criteria
1. Every Brain page and tab renders in the new look in he (RTL) and en at 390, 768 and 1440 px, in the empty,
   waiting, conflict, error and saved/undo states; no horizontal page scroll at 390 (the facts table scrolls in its box).
2. No hand-drawn pill, banner or tab is left in the owned files: `Badge`, `Alert`, `Tabs`, fields, `Button` from the kit.
3. `publish-form`, `entry-value`, `status-pill` keep their props and behaviour (setup and sources still render them).
4. `pnpm --filter web lint`, `typecheck` and unit tests pass; `design-rules`, `physical-classes`, `frames` guards pass.
5. The affected e2e specs pass locally if the stack runs (CI is the judge).
6. Screenshots in `tasks/evidence/T220/` (from `make demo-salon` + `make demo-proposals`): overview he 1440 and 390,
   waiting with a conflict, facts table on a phone, an entry form with an error, en 1440.

### Files likely touched
Routes `apps/web/src/app/[locale]/businesses/[id]/details/**`; the components listed above and their tests;
`tests/e2e/{details,details-refusals,suggestions,statuses}.spec.ts`; `apps/web/messages/{he,en}.json` (only the
namespaces these components already use).

### Tests
Existing unit tests kept green; add a test that `StatusPill` maps each tone onto the `Badge` (approved has the check).

### Risks, invariants and what to read first
`docs/design-system.md` (all), ADR-029, `.claude/rules/web.md`, `docs/design/README.md` ("Recurring patterns" and
the Knowledge row), `docs/design/screens/Knowledge.dc.html` and `Publish.dc.html` (layout only), `tasks/evidence/T213/`.
T219 restyles the setup screen in parallel: keep shared components' DOM roles and text stable.

### Questions for the owner
None.

### Owner approval
Not needed (fast, `ui`, no scope change).

---

## Build log — written by `builder`

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome — written by the orchestrator (draft; the orchestrator session applies it)

- Pull request:
- Proposed board line (Done):
- Proposed `BEFORE_PILOT.md` lines:
- Proposed `HANDOFF.md` lines:
