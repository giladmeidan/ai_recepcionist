# T217 — Sign-in, sign-up and recovery in the new look

| | |
|---|---|
| Phase | Upgrades and additions (redesign, `docs/plan/redesign-plan.md`) |
| Track | `fast` (screens only; a change to auth logic stops it and makes it full) |
| Tags | `ui` |
| Depends on | T216 (merged, #107) |
| Branch | `task/T217-auth-screens` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator (fast)

### Goal
The signed-out pages become the product's first impression, after the owner's mockup
(`tasks/evidence/T216/reference-sign-in.webp`): T216's `AuthFrame` wired around sign-in, sign-up, forgot and reset
password and home, with the refined panel, an editorial headline and an SVG/CSS architectural drawing.

### In scope
- **Frame.** `AuthFrame` becomes self-contained like `HeaderFrame` (reads `Header.productName`, the new
  `AuthEditorial` namespace and puts `LocaleSwitch` at the end; `useTranslations`, no cookie or header read, so home
  stays static). Used by the `sign-in`, `sign-up`, `forgot-password` and `(shell)` layouts and by the reset page's two
  branches, in place of `HeaderFrame`. Exactly one `<main>` per page; the panel holds the page's only `h1`.
  DOM order: panel, then editorial (`lg:` grid puts the editorial in the start column), so the `h1` is read first.
- **Layout.** ≥ `lg`: brand top start; editorial (display headline "Your Business." + cobalt "Powered by AI.", one line
  of muted copy, 48×2 cobalt rule) at start; panel at end; the drawing at `xl` (improve it: sweeping curves / facade
  lines, the mockup's soft arc at the bottom start is welcome; tokens only, `aria-hidden`, mirrored in RTL).
  Phone (390): one column, panel first, then a condensed headline (smaller step, no rule needed). Tablet (768): a
  considered one column (panel centred ≤ 480 px, condensed editorial under it; no horizontal scroll).
- **Panel** (mockup): `BrandMark` above a centred title and sub-line; Google button (`secondary`, full width) then
  the "או" divider; the password / emailed-code choice as the kit's `SegmentedControl` with a lock and an envelope
  icon (replaces the `aria-pressed` buttons; controlled, same state logic in `SignInWays`); fields with leading icons
  (`Input startIcon`: envelope for email, lock for password); "show password" as an eye `endAction` in the field (a
  44 px icon button whose accessible name stays `AuthLook.showPassword` / `hidePassword`); full-width navy primary
  button with a chevron that points forward (`rtl:-scale-x-100`); the sign-up / sign-in sentence at the foot.
  Code flow steps, forgot and reset forms get the same field and button treatment. Notices and errors keep their
  roles; use the kit's `Alert` / `FieldError` where it fits without changing what is announced.
- `AuthCard` / `AuthHeading` reshaped to the panel content (no card inside the panel card). `AuthLink` and other
  links: `text-brand` / `hover:text-brand-hover`. `NotFoundView` in the new look (still in `HeaderFrame`);
  `global-not-found.tsx`'s language link looks like `LocaleSwitch` (ghost + globe). `error.tsx` look only.
- Icons: a local `apps/web/src/components/auth-icons.tsx` (decorative inline SVG, 16 px grid, 1.5 stroke,
  `currentColor`), as `locale-switch.tsx` does. The chevron needs an optional `endIcon` on `submit-button.tsx`
  (asked of the orchestrator; additive only).
- Messages: new namespace `AuthEditorial` (`headline`, `headlineAccent`, `description`) in he and en; any new string
  only in namespaces these components already use. Every new Hebrew string listed for the owner in the build log.

### Out of scope
- `apps/web/src/auth/**`, server actions, proxy, cookies, redirects, form field names, validation, `next` handling.
  Needing to change one → stop and tell the orchestrator (full track).
- New tokens or kit components in `packages/ui` (ask the orchestrator). `ErrorView`, `HeaderFrame`, `AppShell`.
- `BOARD.md`, `HANDOFF.md`, `BEFORE_PILOT.md` (proposals go in the Outcome draft). No `Dialog`. No merge.

### Acceptance criteria
1. Sign-in, sign-up, forgot, reset (form and Auth-down branch) and home render in `AuthFrame`, Hebrew RTL and English
   LTR, at 390, 768 and 1440 px, no horizontal scroll; `frames.test.ts` passes.
2. Sign-in shows Google on and off, both ways (radio group, keyboard arrows), the code flow's request and code steps,
   field errors, busy buttons, the Google notices; focus visible on every control (global ring, never removed).
3. Show/hide password works by mouse and keyboard and re-hides on submit (existing behaviour kept).
4. No hex, no physical classes, weights 400–600 (700 only `text-display`), no `green`: the design guards pass.
5. `pnpm --filter web lint`, `typecheck` and unit tests pass; affected e2e specs (`sign-in-code`, `journey`,
   `keyboard`, `google`, `recovery`, `urls` as needed) updated for changed roles and pass locally if the stack runs.
6. Screenshots in `tasks/evidence/T217/`: sign-in he + en at 1440 and 390, sign-in he at 768, code step, sign-up,
   forgot, home and 404 (he), an error state.

### Files likely touched
The routes and components named above and their tests, `submit-button.tsx`, `messages/{he,en}.json`, the e2e specs
whose roles change, `tasks/evidence/T217/`.

### Tests
- Unit: `AuthFrame` (one `main`, panel before editorial, headline a `<p>`, locale switch); `SignInWays` (radio group,
  switching keeps the email); `PasswordField` (eye name toggles, re-hides on submit); pages render in `AuthFrame`.
- e2e: `sign-in-code.spec.ts` uses `radio` + `toBeChecked`; any other spec whose role or text changed.

### Risks and what to read first
Read `docs/design-system.md` (all), ADR-029, `.claude/rules/web.md`, the mockup. The reset page keeps no `loading.tsx`
(`route-boundaries.test.ts`); home stays static; Tab order = visual order. Owner: none blocking; new Hebrew marked.

---

## Build log — written by `builder`

**Built.** `AuthFrame` is self-contained. It wraps the sign-in, sign-up, forgot and `(shell)` layouts and both branches of the reset page. Its parts:
- The panel comes first in the DOM, then the editorial: a `<p>` headline, the cobalt line, a lead and the rule.
- From `xl` it has three columns with an SVG tower and a soft arc, both mirrored in RTL.
- Below `lg`, the editorial is condensed under the panel.

The panel content changed as follows:
- `AuthHeading` is a `BrandMark` above the `h1`. `AuthCard` is deleted, because the frame's panel is the card.
- The ways are a `SegmentedControl` and the fields have leading icons.
- The eye is an icon button inside the field. It is named by sr-only text, and it still re-hides on submit.
- Submits are full width with a forward chevron, using the new `SubmitButton endIcon` (tested).
- Links are cobalt. The forgot notice, the Google notice and reset's Auth-down notice are kit `Alert`s, with their roles unchanged.

`NotFoundView` has a compass tile, and `global-not-found`'s language link is ghost plus globe. The design system's §13 describes what was built.

**Decisions.**
- Field errors stay as the existing reserved `<p role="alert">`. `FieldError`'s flex box breaks the empty-region guard, and it would change what is announced.
- `error.tsx` is unchanged: `ErrorView` already has the T216 look, and it is out of scope.
- The Google button keeps `border-muted-foreground`, for the 3:1 contrast its comment requires.
- The tower's width uses `[--frame:min(100%,90rem)]`. A nested `min()` inside the arbitrary `calc()` made lightningcss segfault, and the dev server died silently.
- e2e changes, needed because the "סיסמה" radio now shares its name with the field label:
  - `support/auth.ts` and `sign-in-code.spec.ts` scope the password field to `form` with `exact`.
  - `sign-in-code.spec.ts` uses radios with `toBeChecked`, plus the arrow-key check.

**Deviations.** None from the brief. `apps/web/src/auth/**`, actions, proxy, `packages/ui` and field names are untouched. The diff shows no change there.

**Commands.**
- `eslint --max-warnings 0 apps/web tests/e2e` exited 0.
- `prettier --check .`: "All matched files use Prettier code style!"
- web `typecheck` exited 0, and `tsc -p tests/e2e` exited 0.
- `vitest run` (web): 120 files, 3474 tests passed. The design guards (frames, design-rules, physical-classes, route-boundaries) passed 53/53.
- `make imports`: 21 kept, 0 broken.
- `make e2e`: 53 passed, 5 skipped, 1 failed. The failure is `documents.spec.ts:173`, where `refused.txt` was read instead of refused, and the same thing happened when re-run alone.
  - Cause: a `python -m aibos_workers` from the main checkout (started 7 Dec 23:24) polls the same local queue and took the job. Only the e2e worker's fake refuses "תקלה-קבועה".
  - My diff touches nothing in documents. CI's isolated stack should settle it.
- Overflow script on the production build: every signed-out page and 404 at 390, 768 and 1440, in he and en, has 0 px overflow, one `main` and one `h1`.

**Evidence.** `tasks/evidence/T217/` has 13 PNGs from the production build, about 1 MB in all.

**For the owner (new Hebrew, AuthEditorial):** "העסק שלכם." / "מונע בבינה מלאכותית." / "ניהול, אוטומציה וצמיחה לעסק — הכול במקום אחד."

**Open.**
- The Hebrew headline wording needs the owner's approval.
- In submit buttons the chevron sits a little off-centre, because the hidden busy label keeps the width.
- On a phone the code step's email breaks mid-address (`break-all`, from before T217).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome — written by the orchestrator (draft; the orchestrator applies board, BEFORE_PILOT and handoff lines)
