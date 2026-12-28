---
id: T217
title: The signed-out pages in the new look: sign-in, sign-up, recovery and home in AuthFrame (editorial headline, panel after the mockup, an SVG tower), segmented sign-in ways, field icons, the eye in the field, a chevron on submit, the 404
group: upgrades
track: fast
tags: ui
depends: T216 (merged, #107)
touches:
status: done
lane:
branch: task/T217-auth-screens
pr: 111
done: 2026-12-08
waits:
spend:
---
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

**Built.** `AuthFrame` is self-contained and wraps sign-in, sign-up, forgot, `(shell)` and both reset branches. The
panel comes first in the DOM, then the editorial. From `xl` there are 3 columns, a tower and an arc (mirrored in RTL).
In the panel: `AuthHeading` (BrandMark and `h1`; `AuthCard` deleted), a `SegmentedControl`, fields with icons, the eye
in the field (sr-only name, re-hides on submit), and full-width submits with a chevron (`SubmitButton endIcon`).
Links are cobalt and the notices are kit `Alert`s with their roles. `NotFoundView` and `global-not-found` are restyled.
**Decisions.** Field errors stay the reserved `<p role="alert">` (`FieldError` breaks the empty-region guard).
`error.tsx` is unchanged. Google keeps `border-muted-foreground` (3:1). The tower width uses `--frame`, because a nested
`min()` crashed lightningcss. The "סיסמה" radio shares the field's name, so the e2e scopes the field to `form`.

**Fix pass.**
- Code #1: §13 says the tower stops 6rem behind the panel's end edge, so the panel overlaps it by 6rem.
- Code #2: the reset form, reached through a Mailpit recovery link as `recovery.spec` does, has 0 px overflow at
  390, 768 and 1440, he and en. The Auth-down branch was checked with `SUPABASE_URL` empty. Shots are `reset-*`.
- UX #2: the floor plates are clipped to the glass's outline (`clipPath`), so none ends in the air.
- UX #3: the chevron is in each label layer, so the shown label and the chevron are centred. Without `endIcon` the
  markup is the same (the test is extended).
- UX #4: the `xl` editorial track is 28rem, and the `lg` padding and gap are tighter. The he headline is two lines
  at 1024, 1280, 1440 and 1920.

**Commands (last).** eslint: exit 0. prettier: clean. typecheck and `tsc -p tests/e2e`: exit 0. vitest: 120 files,
3474 passed. Guards: 53/53. imports: 21 kept. e2e sign-in-code, recovery and journey: 4 passed. The first full e2e had
53 passed and 1 failed: `documents.spec:173`, because a main-checkout worker shares the local queue. Not this diff.

**For the owner (new Hebrew, AuthEditorial):** "העסק שלכם." / "מונע בבינה מלאכותית." / "ניהול, אוטומציה וצמיחה לעסק — הכול במקום אחד."
**Open.** The headline wording needs the owner's approval. At 390 the code step's address breaks mid-word
(`break-all`, from before T217). UX #1 (the eye's side in RTL) is `packages/ui` and goes to T221.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `docs/design-system.md` §13 "From `xl`" | The doc says the tower runs "from the window's edge to past the panel's start". The code (`auth-frame.tsx` comment and width) stops it 6rem behind the panel's end edge. The doc and the code disagree. | At 1440 he, the tower's box is 0 to 515 px and the panel is 420 to 898 px (`sign-in-he-1440.png`), so it overlaps the panel by 6rem and does not reach the panel's start. || fixed in e4bd19c |
| 2 | minor | AC 1, build log "Production overflow script" | Neither reset branch (the form, and Auth down) has evidence at 390, 768 or 1440. Without a recovery session `/reset-password` redirects to forgot, so a pass over "all signed-out pages" never draws either branch. Unit tests prove the frame but not the overflow. | The build log and `tasks/evidence/T217/` show no reset render. Check with a recovery link from `recovery.spec` at the three widths, or say plainly that it is not verified. || fixed in 82c72a5 |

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
| 1 | minor | sign-in, sign-up, reset; `password-field.tsx:12,45-46` | In Hebrew the eye is at the field's right, the start, under the label, and the lock is at the left. The mockup puts the eye at the field's left, the end in RTL, where a trailing action goes. Cause: the whole field box is `dir="ltr"`, so its slots do not mirror. | he, any width: sign-in, password field (`review/he-1440-password-eye-start.png` beside `T216/reference-sign-in.webp`). || dropped here: kit `Input` keeps the box `dir="ltr"` (packages/ui); for T221 |
| 2 | minor | sign-in frame, xl; `auth-frame.tsx:67-127` | The floor plates read as loose ribs, not floors. They run past the glass onto the white facade and stop in mid-air with round caps. In the mockup the plates are the facade's own curved edges. The brief asked to improve the drawing. | en or he, 1440: the end edge (`review/en-1440-drawing-floor-plates.png`). || fixed in e4bd19c |
| 3 | minor | every full-width submit; `submit-button.tsx:55-73` | The label and chevron are off-centre, with a wide gap before the chevron, because the invisible busy label keeps its width. This is the most visible control on each page. The builder listed it as open. | en 1440, "Sign in": the space between "Sign in" and the chevron is wider than the 8 px gap. The busy state looks right (`review/en-1440-busy-chevron.png`). || fixed in 2e5f4fe |
| 4 | minor | sign-in frame, xl at about 1280; `auth-frame.tsx:33,38` | The `1.4fr` start track is narrow at common laptop widths. The Hebrew headline breaks into three lines ("מונע בבינה / מלאכותית.") and the lead into two, while the drawing keeps a wide column. The mockup's headline is two lines. The same happens at `lg` (1024). | he, 1280×800, `/sign-in` (`review/he-1280-headline-wrap.png`). At 1440 it is two lines. || fixed in e4bd19c |
| 5 | minor (owner) | `messages/he.json:84` | Wording note for the owner, not a requirement: without vowels, "מונע בבינה מלאכותית." can be read as מונֵעַ ("prevents"), not מוּנָע ("powered"). | he, any page in the frame, the cobalt line. || owner (wording) |

Verdict: ready. No blocker or major. Checked in a production build (`next start`) against the local stack, he and en at
390, 768, 1024, 1280 and 1440:
- Pages: sign-in (Google on, and off through a settings stub), the code way's request and code steps, sign-up, forgot,
  reset in its Auth-down branch (`review/he-390-reset-auth-down.png`), home, `[locale]` 404 and `global-not-found`.
  The reset form needs a recovery session and was not drawn. On every page: no horizontal scroll, one `main`, one `h1`,
  and `dir` and `lang` correct.
- States: empty submit, bad email, wrong password, wrong code, a short sign-up password, `?error=google`,
  `?error=link`, forgot sent, busy (fields and buttons disabled, `aria-busy`). The password re-hides on submit.
- Keyboard: Tab order is the switch, Google, the radio group (arrows move the choice, and the email is kept), email,
  password, eye, submit, then the links. The focus ring is visible on each. Targets are 44 px; links get theirs from
  `::after`.
- Contrast on sign-in is at least 5.2:1: muted text 5.88, the unchosen segment 5.24, links 5.84.
- Mirroring: the chevron, the drawing and the arc mirror; the logo does not.
- Seen before T217 and left alone: at 390 the code step's address breaks mid-word.

---

## Outcome — written by the orchestrator (draft; the orchestrator applies board, BEFORE_PILOT and handoff lines)

- Pull request: #111 (draft opened at 745b61c; fix pass 2e5f4fe..82c72a5). Not merged: the orchestrator merges.
- Board (proposed Done row): T217 | The signed-out pages in the new look: sign-in, sign-up, recovery and home in AuthFrame
  (editorial headline, panel after the mockup, SVG tower), segmented ways, field icons, eye in the field, chevron submit,
  404 in the new look | 2026-12-08, pull request #111
- `BEFORE_PILOT.md`: none. For T221: the password eye sits at the field's start in RTL (kit `Input` keeps a `dir="ltr"`
  box); the code step's address breaks mid-word at 390 (`break-all`, older than T217).
- Owner: approve `AuthEditorial` Hebrew ("העסק שלכם." / "מונע בבינה מלאכותית." / "ניהול, אוטומציה וצמיחה לעסק — הכול
  במקום אחד."); "מונע" can be read as "prevents" without vowels.
- Handoff line: T217 in review (#111); signed-out pages use `AuthFrame`; `SubmitButton` has an optional `endIcon`.
- Local e2e: all green but `documents.spec.ts:173`, taken by a stray main-checkout worker sharing the queue (not this diff).

