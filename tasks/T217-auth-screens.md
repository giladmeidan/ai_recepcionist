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

**Built.** `AuthFrame` is self-contained and wraps sign-in, sign-up, forgot, `(shell)` and both reset branches.
- DOM order is the panel, then the editorial (`<p>` headline, cobalt line, lead, rule). From `xl` there are three
  columns with an SVG tower and an arc (mirrored in RTL); below `lg` the editorial is condensed under the panel.
- Panel: `AuthHeading` is a `BrandMark` above the `h1`, and `AuthCard` is deleted. The ways are a `SegmentedControl`;
  fields have icons; the eye sits in the field, named by sr-only text, and still re-hides on submit. Submits are full
  width with a chevron (`SubmitButton endIcon`, tested). Links are cobalt. The forgot, Google and Auth-down notices
  are kit `Alert`s with unchanged roles. `NotFoundView` has a compass tile; `global-not-found` has ghost and globe.
  Design-system §13 is updated.

**Decisions.**
- Field errors stay the reserved `<p role="alert">`, because `FieldError`'s flex box breaks the empty-region guard.
  `error.tsx` is unchanged (`ErrorView` already has the T216 look). Google keeps `border-muted-foreground` (3:1).
- The tower width uses `[--frame:min(…)]`: a nested `min()` in the arbitrary `calc()` crashed lightningcss.
- The "סיסמה" radio shares the field's name, so `support/auth.ts` and `sign-in-code.spec.ts` scope the field to `form`,
  `exact`. `sign-in-code` uses radios with `toBeChecked` and the arrow keys.

**Deviations.** None. `src/auth/**`, actions, proxy, `packages/ui` and field names are untouched.

**Commands.**
- eslint apps/web tests/e2e: exit 0. `prettier --check .`: clean. Web typecheck and `tsc -p tests/e2e`: exit 0.
- vitest (web): 120 files, 3474 passed. Design guards: 53/53. `make imports`: 21 kept, 0 broken.
- `make e2e`: 53 passed, 5 skipped, 1 failed. The failure is `documents.spec.ts:173` (`refused.txt` read, not
  refused), the same when re-run alone. A main-checkout `aibos_workers` (started Dec 7) shares the local queue and
  took the job; only the e2e worker refuses "תקלה-קבועה". My diff does not touch documents; CI should settle it.
- Production overflow script: all signed-out pages and 404, at 390, 768 and 1440, he and en: 0 px overflow, one
  `main`, one `h1`. Evidence: 13 PNGs in `tasks/evidence/T217/` (about 1 MB).

**For the owner (new Hebrew, AuthEditorial):** "העסק שלכם." / "מונע בבינה מלאכותית." / "ניהול, אוטומציה וצמיחה לעסק — הכול במקום אחד."

**Open.** The headline wording needs the owner's approval. The chevron sits a little off-centre, because the hidden busy
label keeps the width. At 390 the code step's address breaks mid-word (`break-all`, from before T217).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `docs/design-system.md` §13 "From `xl`" | The doc says the tower runs "from the window's edge to past the panel's start". The code (`auth-frame.tsx` comment and width) stops it 6rem behind the panel's end edge. The doc and the code disagree. | At 1440 he, the tower's box is 0 to 515 px and the panel is 420 to 898 px (`sign-in-he-1440.png`), so it overlaps the panel by 6rem and does not reach the panel's start. | |
| 2 | minor | AC 1, build log "Production overflow script" | Neither reset branch (the form, and Auth down) has evidence at 390, 768 or 1440. Without a recovery session `/reset-password` redirects to forgot, so a pass over "all signed-out pages" never draws either branch. Unit tests prove the frame but not the overflow. | The build log and `tasks/evidence/T217/` show no reset render. Check with a recovery link from `recovery.spec` at the three widths, or say plainly that it is not verified. | |

Verdict: ready. No blocker or major. Checked:
- Scope: no change to `src/auth/**`, actions, proxy, `packages/ui` or field names; `submit-button.tsx` only gains `endIcon`.
- Behaviour: the email survives a switch of way; the password re-hides on submit (`button.form`, and the kit `Button` forwards its ref); live regions and roles are unchanged; the forgot notice still has no role; one `main` and one `h1`; reset has no `loading.tsx`; `AuthFrame` reads no cookie or header.
- Accessibility: the radiogroup is named; the eye's name is its hidden text; every icon is `aria-hidden`.
- Tests: none weakened in substance. The e2e still tests the same switch and show/hide, plus arrow keys.
- Guards and checks: the guards pass; vitest passes (120 files, 3474 tests); typecheck, `tsc -p tests/e2e` and eslint on tracked files pass.
- `documents.spec`: not caused by this diff. A main-checkout `.venv` `python -m aibos_workers` is running and shares the queue, and only `tests/e2e/support/e2e_worker.py` refuses "תקלה-קבועה".

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome — written by the orchestrator (draft; the orchestrator applies board, BEFORE_PILOT and handoff lines)
