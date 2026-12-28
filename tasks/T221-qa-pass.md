---
id: T221
title: The redesign checked: every route in Hebrew and English at phone, tablet and desktop; one primary per view, kit errors and cues everywhere, a full-height sidebar, the eye at the field's end, folded sources in setup, two-column setup from `lg`, an open create form, wrapping Brain tabs, shared icons in the kit
group: upgrades
track: fast
tags: ui
depends: T216, T217, T218, T219, T220 (all merged)
touches:
status: done
lane:
branch: task/T221-qa-pass
pr: 112
done: 2026-12-08
waits:
spend:
---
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

Evidence `tasks/evidence/T221/` (Playwright on this worktree's dev server, 3021; `audit/` is the ux-reviewer's).
Step 1, known items:
1. Sidebar: the nav stretches to the page; a window-tall `md:sticky` box inside holds its content.
2. Eye: kit `Input` with `endAction` keeps its slots in the page's direction (input `dir="ltr"`, `px-11`).
3. E-mail on the code step and account: inline `[overflow-wrap:anywhere]` instead of `break-all`.
4. Setup מקורות folds its list (`SourcesPanel foldList`); the Brain's tab keeps it open. `documents`/`websites` e2e
   open the fold first.
5. Kit `icons.tsx` has the shared stroke icons (`StrokeIcon`, chevrons, globe, envelope, lock, eyes, chat, flask).
6. Scan: no stray hex or dark fill; `back-link.ts` was navy, now cobalt (also covers review minor j).
Step 2, ux-review findings, all fixed:
- MAJOR 1 playground: one primary (the chat's button is secondary/outline once a chat is open); picker and button
  stack under `sm`. MAJOR 2: the sign-in pages' field errors are the kit `FieldError` (Google's too).
- a: one sent cue (`status-cue.tsx`, `CueIcon`) on forgot, reset, publish and the code step's sent line.
- b: setup's empty problem region takes back its gap (`empty:-mt-5`); its problem is an `Alert`. g: chat boxes `Alert`.
- c: kit `TabsList wrap` (a tab that does not fit goes to the next line, whole); the Brain uses it; `CurrentInView`
  had no other user and is gone. Doc Tabs and RTL updated.
- d: `FactsTable head={false}` for a one-entry unnamed section; widths moved to a `<colgroup>`.
- e: kit `EmptyState` for no recent changes. h: setup two columns from `lg`. i: `(shell)/loading.tsx` skeletons.
- f: create business is open on the page ground (doc §14): form section with its heading and lead, then what next.
Deviations: screenshots by a Playwright script, not the browser pane. `auth-screens.test.tsx` now allows a plain
`gap-*` on a field's parent. The playground shot shows the start state: I did not open a chat (writes to the shared
demo). No new Hebrew wording.
Results (once, at the end): `make lint` and `make typecheck` pass; `make imports` 21 kept, 0 broken; vitest web
3,577 passed (126 files), kit 277 passed (17 files). Local `make e2e` for documents/websites: 2 failures caused by the
main checkout's running worker taking the shared queue's jobs; the changed setup steps passed. CI is the judge.
For T209: `waiting-list.tsx` draws its own down chevron (kit has `ChevronDownIcon`).

## Review — `reviewer`

Verdict: **ready**. 0 blockers, 0 majors, 5 minors. No behaviour, route, data, id or ARIA change found.

| # | Severity | file:line | What is wrong | How to see it fail |
|---|---|---|---|---|
| 1 | minor | `chat-parts.tsx:106` with `alert.tsx:85` | `retry !== null && …` gives `false`, and `Alert` only checks `actions != null`, so a failure with no retry draws an empty actions `<div>`. On a phone (`flex-col gap-3`) that adds 12 px under the text. | Render `<ChatProblem retry={null}>` and the markup ends `<div class="flex shrink-0 flex-wrap gap-2"></div>`. Seen: the playground's last failure when it cannot be retried, at 390 px. Fix: `retry === null ? undefined : …`. |
| 2 | minor | `facts-table.tsx:51`, `brain-facts.tsx:193,218` | `head={false}` removes the whole `<thead>`. A one-entry row has no `th scope="row"` either (`named` is false), so the table has no headers at all and the source cell is never named "source" to a screen reader. | Brain, facts, contact, in a screen reader's table mode: the value and the source are read with no column name. Keep the head as `sr-only` instead of dropping it. |
| 3 | minor | `password-field.tsx:45`, `input.tsx:59` | The brief asked to move the eye. The lock moved too: in Hebrew the email's envelope is at the left and the password's lock at the right, so two stacked fields start their icons on opposite sides. The mockup (`T216/reference-sign-in.webp`) has no lock in the password field. | `evidence/T221/sign-in-error-he-390-after.png`: envelope at the left, lock at the right. A design call for the owner: keep it, or drop the lock as the mockup does. |
| 4 | minor | AC 1; `evidence/T221/playground-he-390-after.png` | The fix to the playground (one primary and a stacked picker) applies when a chat is open, but the only after-shot shows the start state. No screenshot shows the fixed state. | Open a chat at 390 px and screenshot it. The unit test covers the variant, and e2e `playground.spec` checks `composer` is in the viewport. |
| 5 | minor | `packages/ui/src/index.ts:20`; `docs/design-system.md:433`; `packages/ui/README.md` | `InfoIcon` is now exported from the kit and used by `status-cue.tsx` on four screens, but neither shared-icon list names it. | Compare the index exports with the doc's "Shared" list: `InfoIcon` is missing. |

Notes (no action needed):
- **Field errors.** `FieldError` keeps each `id` and `role="alert"` on sign-in, code (both steps and resend), forgot, reset and Google. `aria-describedby` and `aria-invalid` are unchanged. The tests match the new attribute order and their regexes still fail on missing ids. `focus-after-error`, `auth-screens`, `sources-panel` and `chat-parts` were run: 162 passed.
- **Guard.** The `reservesSpaceOrHides` guard now allows a plain `gap-*`. That is sound: an empty region has no children to space.
- **Setup region.** It uses `empty:-mt-5` against `main gap-5` in both of its places, and the live region is still in the page from the start.
- **Folded sources list.** The list mounts closed. The setup step loses the list's `<h2>`, and the rows' "review" and "read again" sit behind the fold. The brief allows this ("collapse"), and the announcements live outside the fold. The e2e `unfold` runs only after a remount (reload, goto, back), so a second click cannot close it again.
- **Brain tabs.** `TabsList wrap` replaces the phone grid and `CurrentInView`, which has no other user and is removed. `details.spec` uses the tabs by role only.
- **Sidebar.** The content box is sticky inside a nav that stretches. The body is `min-h-dvh` and the row is `flex-1`, so the nav is never shorter than the window. The phone menu still hangs from the `relative` nav.
- **Scope.** No file on T209's off-limits list was touched. `docs/process/workflow.md` (the owner's one-CI-run rule) is outside the brief. It was added in the orchestrator's bookkeeping commit.
- **Old look.** `rg -i "emerald|green"` finds only comments. No physical sides and no hard-coded strings were added.

## Outcome — written by the orchestrator

- Pull request: #112. Audit (ux-reviewer, every route, he/en, 390/768/1440): 0 blockers, 2 majors and 10 minors for
  T221, all fixed in step 2; 4 notes sent to T209 (its files). Review: 0 blockers or majors; minors 1, 2 and 5 fixed
  by the orchestrator (no empty actions box under a chat error, the one-entry table's heads kept for screen readers,
  `InfoIcon` in the docs); 4 is covered by a unit test and `playground.spec`.
- For the owner (board, "Waiting on the owner"): the new wording, the signed-in home page, and review minor 3 (the
  lock icon in the password field, which the mockup does not have).
- `BEFORE_PILOT.md`: none new; the T216 dialog entry still waits for the first task that uses `Dialog`.
- Docs: `docs/design-system.md`, `packages/ui/README.md`, `docs/process/workflow.md` (one CI run per parallel PR).
