# T221 — Check it all: the redesign's QA pass

| | |
|---|---|
| Phase | Upgrades and additions (redesign, `docs/plan/redesign-plan.md`) |
| Track | `fast` |
| Tags | `ui` |
| Depends on | T216, T217, T218, T219, T220 (all merged) |
| Branch | `task/T221-qa-pass` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The whole product reads as one design system: every route in the new look (ADR-029, `docs/design-system.md`), in
Hebrew and English, at 390, 768 and 1440 px, with no leftover of the dark or green look, and the doc matches the code.

### In scope
- A `ux-reviewer` audit of every route (list in `docs/plan/redesign-plan.md`, "Audit"), he and en, 390/768/1440:
  consistency between screens (headings, spacing, buttons, links, badges, empty/loading/error states), keyboard and
  focus, contrast, reduced motion, RTL mirroring of icons and fields.
- Fixes for what the audit finds, plus these known items:
  1. Sidebar: its white column and end border stop at the viewport height on long pages (setup, Brain); the column
     must run the full page height (sticky content inside it).
  2. Password field: the eye toggle sits at the field's start in Hebrew (kit `Input` end slot inside a `dir="ltr"` box);
     it belongs at the field's end in both directions, as in the owner's mockup.
  3. The sign-in code step's e-mail address breaks mid-word at 390 px (`break-all`).
  4. Setup on a phone: in the מקורות step the chat sits ~1,600 px down; bring the step's own action and the chat
     closer (collapse or reorder the sources list), keeping behaviour.
  5. Icon sets: local `auth-icons.tsx` and others drawn per screen; move repeated stroke icons into the kit
     `icons.tsx` where two or more screens use them.
  6. `status-cue.ts` corner (changed by T220) on the recovery pages: check it looks right there.
- A scan for any colour, class or text left from the old look (`emerald`, `green`, dark fills, hex outside the token
  file, `font-medium` page headings) and a check that `docs/design-system.md` describes what is built.

### Out of scope
- No behaviour, API, auth, routing, validation or data change. No new Hebrew wording decisions (list them for the owner).
- **Off limits (T209 is building them now):** `apps/web/src/api/proposals.ts`; `apps/web/src/business/suggestions.ts`,
  `suggestion-actions.ts`; components `waiting-suggestions`, `waiting-list`, `suggestion-content`, `suggestion-view`,
  `suggestion-form`, `source-line`, `conflict-card`; `app/[locale]/businesses/[id]/details/suggestions.test.tsx`;
  `test-support/proposals.ts`; `tests/e2e/conflicts.spec.ts`, `tests/e2e/suggestions.spec.ts`; `docs/design/README.md`;
  the `Conflicts` block of the messages files. A finding in these goes to the build log for T209, unfixed.

### Acceptance criteria
1. Every route seen in he and en at 390 and 1440 (768 for the frames and the three densest screens), screenshots of the
   fixed items in `tasks/evidence/T221/`.
2. Known items 1–6 fixed or, for 6, confirmed fine.
3. `rg -i "emerald|green" apps/web/src packages/ui/src` finds no style use; the design guards pass.
4. Web lint, typecheck and unit tests pass; the e2e specs touched pass in CI.

### Files likely touched
`packages/ui/src/**` (kit fixes, icons), frames (`app-sidebar`, `header-frame`, layouts), any screen component outside
the off-limits list, `docs/design-system.md`, `tasks/T221-qa-pass.md`, `tasks/evidence/T221/`.

### Tests
Unit tests beside each changed component (the eye's position by direction, the sidebar column class); existing guards.

### Risks, invariants and what to read first
`docs/design-system.md`, ADR-029, `.claude/rules/web.md`, `docs/process/gotchas.md`. The shared local stack: never
`make down`; another session (T209) may be using it.

### Questions for the owner
None blocking. Wording items collected for the owner go in the Outcome.

### Owner approval
Not needed (fast, `ui`).

---

## Build log — written by `builder`

## Review — `reviewer`

## Outcome — written by the orchestrator
