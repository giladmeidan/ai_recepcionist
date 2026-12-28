---
id: T063
title: Design tokens and app shell (dark only)
group: phase-0
track:
tags: ui
depends: T004 (done)
touches:
status: done
lane:
branch: task/T063-design-tokens
pr: 56
done: 2026-11-29
waits:
spend:
---
# T063 — Design tokens and app shell from the owner's design

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | `ui` |
| Depends on | T004 (done) |
| Branch | `task/T063-design-tokens` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
The web app looks like the owner's design ("V1 soft charcoal", dark only): the shared tokens,
the IBM Plex fonts, the 2 px emerald focus ring and the restyled `button`, `input` and `label`
live in `packages/ui`, and every existing screen picks them up with no copy change. The sign-in
and sign-up form also gets T031's deferred layout fixes (U3, U4, U6, U7). T046 and every later
screen build on these tokens instead of hex values. This serves the Phase 0 exit path
(T046 → T013): the dashboard T046 builds must follow the design.

### Decisions in this brief (the owner can object to any of them)
- **D1, "app shell" means the frame that exists today, not a sidebar.** T063 restyles the root
  layout (fonts, page ground, `color-scheme: dark`; `lang`/`dir` stay as they are) and the
  existing `app-shell.tsx` header, following the design's onboarding header: a 24 px emerald
  mark (`rounded-md`, decorative, `aria-hidden`), then the product name at 16 px weight 500, and
  the language switch at the end. No sidebar: its links go to screens that do not exist yet
  (T046 and later). Drawing it with dead or disabled links goes against the design README
  ("leave the rest out rather than drawing it disabled"). The sidebar comes with the first
  screen that sits inside it (proposed row in the Outcome draft).
- **D2, page title 24 px, not 26.** All eight app artboards set `h1` to 24 px weight 500
  (onboarding 32). In the canvas, 26 px is only the size of the KPI numbers. The README line
  "page title 26 px" is wrong, and the canvas wins on look. So `h1` is `text-2xl` (24 px)
  `font-medium`, and this task corrects the README line. See open question 1.
- **D3, fonts through `next/font/google`, no new dependency.** Next 16.4.6's font data has all
  three families: IBM Plex Sans Hebrew (weights 100–700, not variable; subsets `cyrillic-ext`,
  `hebrew`, `latin`, `latin-ext`), IBM Plex Sans, and IBM Plex Mono (checked in
  `node_modules/.../next/dist/compiled/@next/font/dist/google/font-data.json` today). Fonts are
  self-hosted at build time, so the browser never calls Google. **Fact checked in
  `.../font/dist/google/loader.js` and `fetch-resource.js`:** `next build` downloads the CSS and
  font files from `fonts.googleapis.com` and `fonts.gstatic.com`. In a production build a failed
  download is rethrown, so the build fails, and there is no timeout. `next dev` falls back to a
  local font after 3 s. CI has network, and so does a normal laptop. An offline laptop cannot
  run `make build`. Rejected: vendoring the woff2 files, or `@fontsource/*` packages with
  `next/font/local`. Either works offline, but it adds binary files or three new dependencies
  (release-age check, licence files) for a case nobody has hit. See open question 4.
- **D4, one global focus rule.** `packages/ui/src/styles/globals.css` gets
  `:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px }` in `@layer base`.
  Components stop removing it: no `outline-none`, `outline-hidden` or `focus-visible:ring-*`. An
  outline, unlike a box-shadow ring, shows in forced-colours mode, and its offset is transparent,
  so it looks the same on the page ground and on a card. (`AuthLink`'s `ring-offset-background`
  draws a band in the wrong colour on a card.) One exception stays: `ErrorView`'s heading
  (`tabIndex={-1}`, focused by script, not in the Tab order) keeps `outline-none`. Rejected:
  per-component `focus-visible:outline-*` classes. They repeat the same rule, and an element
  someone forgets has no ring.
- **D5, U6: after a non-field error, focus goes to the password field, and that field is now
  described by the error.** Non-field errors are `invalidCredentials`, `rateLimited`,
  `unavailable`, `generic`, `signUpUnavailable` and `signUpGeneric`. The action always empties
  the password, so every retry starts by typing it, and the email is kept. Today the field is
  focused but not described. Fixing that answers U6's actual complaint ("lands in a field that
  is not described by it"). The field does **not** get `aria-invalid`, because it is not at
  fault. Rejected: (a) focusing the alert with `tabIndex={-1}`: the next Tab goes to the button,
  and a retry needs a Shift+Tab back to the empty password; (b) the email field: it is already
  right.
- **D6, U3 + U4: two error regions, no reserved space.**
  - The email error region sits directly under the email input.
  - The second region sits under the password field (and its hint on sign-up), just above the
    button. It holds the password errors and the non-field errors.
  - Both regions are always in the page as `role="alert"`, empty until there is an error (an
    existing live region is announced reliably, T028).
  - An empty region takes **no** height: no `min-h-*`, no margin, and no flex gap of its own. A
    region that is hidden with `display: none` would leave the accessibility tree, so neither
    region is hidden that way.
  - When an error appears the button moves down once. That is expected: nothing is reserved, so
    nothing is "broken".
  - Rejected: three regions (a separate form-level one). It sits in the same place as the
    password region, so it adds an element for no visible difference.
- **D7, the auth screens get a card.** No design exists for them, so the owner reviews the look
  from the screenshots.
  - Sign-in and sign-up put the title, the form and the cross-link sentence in one card: `bg-card`,
    1 px `border`, `rounded-xl` (12 px), about 20 px padding on phones and 32 px from `sm` (the
    onboarding form's padding).
  - The card is centred in the content column, at most about 440 px wide.
  - Fields follow the onboarding form: label 13 px `muted-foreground` weight 400, 6 px between the
    label and the input, about 18 px between fields.
- **D8, button variants map to the design.**
  - `default`: primary, 44 px, 18 px inline padding, 14 px, weight 500, 1 px primary border,
    hover `bg-primary-hover`.
  - `secondary`: the design's secondary button, `bg-card` with a 1 px `border`.
  - `outline`: transparent with a border, like the design's 36 px toggles.
  - `ghost`: transparent, `muted-foreground`, no border.
  - `destructive`: `text-destructive` on a transparent fill with a `border`, like the canvas.
  - `link`: `text-primary`, hover `text-primary-hover`.
  - Sizes: `default` 44 px, `sm` 32 px (12 px padding, 13 px text; the canvas's header buttons),
    and `icon` 44 × 44. `xs`, `lg`, `icon-xs`, `icon-sm` and `icon-lg` are removed: nothing uses
    them.
  - 44 px at **every** width: the `sm:h-8` compaction goes, because the design says controls are
    44 px tall.
  - Every caller that uses `outline` for a secondary action today switches to `secondary`: the
    home sign-up link, the language switch (both copies), account retry, sign-out, the 404 home
    link, and the error page's retry and home.

### In scope
- **Tokens** in `packages/ui/src/styles/globals.css`, replacing the neutral light ones. They keep
  the shadcn names, take the values from the design README's colour table (hex is allowed in this
  file only), and each one is mapped in `@theme inline` as `--color-*`:
  - `--background #17191A`, `--foreground #E9EEEB`, `--card #1F2223`,
    `--card-foreground #E9EEEB`;
  - `--secondary #262A2B`, `--secondary-foreground #E9EEEB`, `--muted #2A2E2D`,
    `--muted-foreground #8E9692`, `--subtle-foreground #5B6460`;
  - `--primary #3FB984`, `--primary-hover #5FD3A0`, `--primary-foreground #0D1F17`;
  - `--accent #1C3027`, `--accent-foreground #3FB984` (the selected toggle's text in the
    canvas), `--accent-border #2E7D5B`, `--accent-faint #23302A`;
  - `--destructive #E07A7A`, `--destructive-soft #352020`, `--warning #D9A54A`,
    `--warning-soft #33291A`, `--info #79A9E0`, `--info-soft #1D2838`;
  - `--border #2C302F`, `--input #2C302F`, `--ring #3FB984`.
- **Radius tokens** replace the `--radius` arithmetic: `--radius-sm 4px`, `--radius-md 6px`
  (pills and chips), `--radius-lg 8px` (controls), `--radius-tile 10px` (icon tiles, which gives a
  `rounded-tile` class), `--radius-xl 12px` (cards).
- **Base styles:**
  - `:root { color-scheme: dark }`; no `.dark` class and no `prefers-color-scheme` (dark only,
    owner decision 2026-11-29);
  - `body` uses `bg-background text-foreground font-sans`, line height about 1.6;
  - `::selection` is `accent-border` with `foreground` text;
  - the global `:focus-visible` rule (D4).
- **Type scale:** one 13 px step in `@theme`, for labels, hints and errors. The builder names it
  (for example `--text-small`) and uses it instead of a repeated arbitrary value.
- **Fonts** (D3), in a new `apps/web/src/app/fonts.ts`:
  - `IBM_Plex_Sans_Hebrew` (`subsets: ["hebrew", "latin"]`), `IBM_Plex_Sans`
    (`subsets: ["latin"]`) and `IBM_Plex_Mono` (`subsets: ["latin"]`);
  - each one has `weight: ["400", "500"]`, `display: "swap"` and a `variable`;
  - the three variables go on `<html>` in `[locale]/layout.tsx`, `global-not-found.tsx` and
    `global-error.tsx`;
  - `@theme inline` maps `--font-sans` to Plex Sans Hebrew, then Plex Sans, then the system
    sans-serif (the canvas's order), and `--font-mono` to Plex Mono, then `monospace`.
  - Vitest gets an alias or a mock for `next/font/google`: it is an empty module outside the Next
    compiler, and `states.test.tsx` imports `global-error.tsx`.
- **Components** in `packages/ui`:
  - `button`: D8.
  - `input`: 44 px at every width, `rounded-lg`, `border-input`, `bg-background` (the design's
    input fill on a card), 12 px inline padding; text 16 px on phones (iOS zoom, already there)
    and 14 px from `sm`; `aria-invalid:border-destructive` with no ring; no `outline-none`;
    placeholder `text-muted-foreground` (see open question 2).
  - `label`: 13 px, `text-muted-foreground`, weight 400.
  - Update the source comments that say "compact above sm" and "3:1 against white".
- **Screens:**
  - Every `h1` (home, sign-in, sign-up, account and its load error, the 404, the error page)
    becomes `text-2xl font-medium` (D2).
  - The app-shell product name becomes `font-medium`; `font-semibold` and `font-bold` go
    everywhere.
  - Sign-in and sign-up get the card (D7).
  - `AuthLink`: `outline-hidden` and the ring classes go, hover is `text-primary-hover`, and
    `min-h-11` stays.
- **Form fixes** in `apps/web/src/components/sign-in-form.tsx`: U3/U4 (D6) and U6 (D5).
  - `aria-describedby` for the email: the email region's id when the email is at fault.
  - `aria-describedby` for the password: the hint on sign-up, then the lower region's id when
    the password is at fault **or** there is a non-field error.
  - The form's own `aria-describedby` points at whichever region is showing.
  - Focus: the email on an email error, else the password. This is the same rule as today.
- **Docs that disagree with the code after this task:**
  - `docs/design/README.md`: the page title is 24 px (D2); the tokens are now in `globals.css`;
    the soft-fill token names; `subtle-foreground` is for disabled text only (open question 2).
  - `packages/ui/README.md` line 13 ("neutral colours").
  - `docs/references/web-i18n-rtl.md`: the font advice becomes IBM Plex through `next/font/google`
    (it recommends Heebo today), plus the D3 facts (Plex Hebrew's subsets and weights; the build
    needs network and fails offline; dev falls back after 3 s), with today's date.
  - `apps/web/README.md`: one line saying `next build` downloads the fonts.

### Out of scope
- A sidebar, nav links, a business name or a receptionist status in the shell (D1). Page-header
  actions and the draft banner.
- A light theme, a theme switch, `prefers-color-scheme` (owner decision 2026-11-29).
- Any change to `apps/web/messages/*.json`: no new, changed or removed text. If a fix seems to
  need text, stop and write it under Open questions.
- New `packages/ui` components (card, badge or pill, toggle, segmented control). The auth card is
  token classes in a small `apps/web` component. T046 adds a shared `Card` when its dashboard
  needs one.
- Icons, status pills, progress bars, the onboarding layout. Card layout for the account page
  (it gets tokens and the title weight only).
- `src/auth/*`, `src/proxy*.ts`, `src/api/*`, `next.config.ts`; `apps/api`, `apps/workers`,
  `supabase`, `tests/`, `Makefile`, `scripts/`, CI. No dependency change in any `package.json`
  or `pnpm-lock.yaml`.
- Playwright or visual regression baselines (T013). The Tab-order question for the 404 page
  (T013).
- `tasks/BOARD.md`, `HANDOFF.md`.

### Acceptance criteria
Unit and component tests are vitest, in the existing `renderToStaticMarkup` style. "Real stack"
means `make up`, the API and `next start` on `127.0.0.1` as in T031. Never stop a shared stack
container. Test emails are `t063-<run>-…@example.com`.

**Tokens, type, focus**

1. **Tokens.** A new `packages/ui/src/styles/tokens.test.ts` reads `globals.css` and asserts:
   - every token in "In scope" has exactly the listed value;
   - every token has a `--color-<name>` entry in `@theme inline`;
   - the radius tokens are 4, 6, 8, 10 and 12 px;
   - `:root` has `color-scheme: dark`;
   - the file has no `.dark` selector and no `prefers-color-scheme`.
   Show it fails: change `--primary` to `#3FB985`, and the test fails.
2. **Contrast.** The same test computes the WCAG contrast ratio from the file's values. It
   asserts at least **4.5:1** for these text pairs:
   - `foreground` on `background`, `card`, `secondary` and `accent-faint`;
   - `muted-foreground` on `background`, `card` and `muted`;
   - `primary` on `background` and `card`;
   - `primary-hover` on `background` and `card`;
   - `primary-foreground` on `primary` and on `primary-hover`;
   - `accent-foreground` on `accent`;
   - `destructive` on `background`, `card` and `destructive-soft`;
   - `warning` on `warning-soft`;
   - `info` on `info-soft`.
   It asserts at least **3:1** for `ring` on `background` and on `card`. The build log lists the
   ratios. Planner's check, for reference: `foreground`/`background` 15.03, `muted-foreground`/
   `muted` 4.54 (the closest), `destructive`/`destructive-soft` 5.25, `primary-foreground`/
   `primary` 6.92, `ring`/`card` 6.47. Pairs below 4.5 are not used for readable text:
   `subtle-foreground` on `background` is 2.89 and on `card` 2.62.
3. **Weights 400 and 500 only.**
   `grep -rnE "font-(thin|extralight|light|semibold|bold|extrabold|black)\b" apps/web/src packages/ui/src`
   prints nothing. `fonts.test.ts` (with `next/font/google` mocked) asserts that each of the three
   families is loaded with `weight` exactly `["400", "500"]`, a `variable`, and the subsets in
   "In scope".
4. **No hex outside the token file.** A test (or an extension of `physical-classes.test.ts`)
   fails on a `#rgb` or `#rrggbb` colour in any `.ts`, `.tsx` or `.css` file under
   `apps/web/src` and `packages/ui/src` other than `packages/ui/src/styles/globals.css`.
5. **Focus ring.**
   - `tokens.test.ts` asserts the `:focus-visible` rule: 2 px solid `var(--ring)`, offset 2 px.
   - A source test fails on `outline-none`, `outline-hidden` or `focus-visible:ring` anywhere in
     `apps/web/src` and `packages/ui/src`, except `error-view.tsx`'s heading.
   - In the browser (real `next start`, `he`, 1280 px), Tab through the home page, the sign-in
     page and the 404. Every focusable element shows a 2 px emerald outline with a gap: the
     language switch, the buttons, both inputs and the cross link (on the card). One screenshot
     per element kind goes into `tasks/evidence/T063/`.
6. **Fonts load, self-hosted.**
   - `make build` passes.
   - `ls apps/web/.next/static/media/*.woff2` lists files.
   - `grep -rl "fonts.googleapis.com\|fonts.gstatic.com" apps/web/.next/static` prints nothing.
   - In the browser, the computed `font-family` of `body` starts with the next/font name for
     IBM Plex Sans Hebrew, in `he` and in `en`.
   - The account id's computed `font-family` is the IBM Plex Mono one.
   - Any `next/font` warning in the build output is quoted in the build log.
7. **Dark only.** On every screen, `getComputedStyle(document.documentElement).colorScheme` is
   `dark` and the body background is `rgb(23, 25, 26)`.

**Components**

8. **Button** (`button.test.tsx`, updated):
   - `default` has `h-11`, `bg-primary`, `text-primary-foreground`, `border-primary` and
     `hover:bg-primary-hover`, and no `sm:h-` class;
   - `secondary` has `bg-card` and `border-border`;
   - `sm` has `h-8`, and `icon` has `size-11`;
   - no variant contains `outline-none` or `ring-`;
   - the removed sizes are gone from the type: a `// @ts-expect-error` on `size="lg"` compiles.
9. **Input and Label** (`input.test.tsx`, updated):
   - the input has `h-11` at every width (no `sm:h-`), `rounded-lg`, `bg-background`,
     `border-input` and `aria-invalid:border-destructive`, and no `outline-none` or `ring-`;
   - a class passed in still wins;
   - the label has the 13 px class and `text-muted-foreground`, and no `font-medium`.

**Screens and the form**

10. **No copy change.** `git diff --exit-code main -- apps/web/messages` exits 0. The existing
    tests that compare page text with the catalogues still pass.
11. **U3, the error under its field.** `auth-screens.test.tsx`, in `he` and `en`, for both forms:
    - for `emailRequired`, `emailInvalid` and (sign-up) `emailTaken`, the message is in the
      region that comes after the email input and before the password label in the markup;
    - the email input's `aria-describedby` is that region's id, and the input is
      `aria-invalid="true"`;
    - for `passwordRequired`, `weakPassword` and `passwordTooLong`, the message is in the region
      after the password input (after the hint on sign-up). The password's `aria-describedby` is
      the hint, then the region, in that order on sign-up. The email input has no
      `aria-describedby`.
    - Screenshot, real stack, `he` at 390 px: sign-up submitted empty, with the message under the
      email field.
12. **U4, no reserved gap.**
    - Before any error, both regions are empty, carry `role="alert"`, and have no `min-h-`, `mt-`
      or `my-` class that applies when empty.
    - In the browser, `he` at 390 px, on a fresh sign-in and a fresh sign-up page: the vertical
      gap from the bottom of the last field (the input, or the hint on sign-up) to the top of the
      button is the form's normal field gap (about 18–24 px). The build log has the
      `getBoundingClientRect()` numbers and a screenshot.
    - The `unavailable` text at 320 px wraps onto two lines without overlapping the button
      (screenshot or the numbers).
13. **U6, focus after a non-field error.**
    - `focus-after-error.test.tsx` still passes (email errors focus the email; everything else
      focuses the password).
    - New cases: for `invalidCredentials`, `rateLimited`, `unavailable`, `generic`,
      `signUpUnavailable` and `signUpGeneric`, the password input's `aria-describedby` contains
      the lower region's id, the password is **not** `aria-invalid`, and the email has no
      `aria-describedby`.
    - Real stack: a wrong password at `/sign-in` and at `/en/sign-in` shows the message under the
      password, focus is in the password field (`document.activeElement.id === "password"`), and
      the field's description is the message (accessibility tree or the attribute).
14. **U7, card and title.**
    - The sign-in and sign-up pages render the `h1`, the form and the cross link inside one
      element with `bg-card`, `border` and `rounded-xl`.
    - Every page's `h1` has `text-2xl font-medium`.
    - The page tests pin both.
15. **Shell** (D1): the header has the decorative mark (`aria-hidden="true"`) and the product name
    with `font-medium`. `lang` and `dir` on `<html>` are unchanged in `he` (`rtl`) and `en`
    (`ltr`), and the existing layout tests and `states.test.tsx` pass.
16. **Screenshots.** Into `tasks/evidence/T063/`, real stack, `he` and `en`, at 390 px and
    1280 px: home, sign-in, sign-up, account (signed in, with an email), the account load error
    (API stopped by not starting it, not by stopping a shared container), the 404
    (`/no-such-page` and `/en/no-such-page`) and the error page. The error page needs a temporary
    `throw`, not committed, and the build log says so. `global-error` is covered by its component
    test only. Each file name says the screen, the locale and the width. The build log has the
    list.
17. **Nothing else moved.**
    - `git diff --stat main -- apps/web/src/auth apps/web/src/api 'apps/web/src/proxy*' apps/web/next.config.ts apps/api apps/workers supabase tests Makefile scripts .github pnpm-lock.yaml '*package.json'`
      prints nothing.
    - `grep -rn "rounded-\[min(" packages/ui/src` prints nothing.
18. **Gate.** `make verify` passes, with `SKIP` only for LLM replay. The output is in the build
    log, and CI is green on the pull request.

### Files likely touched
- `packages/ui/src/styles/globals.css`, `packages/ui/src/styles/tokens.test.ts` (new)
- `packages/ui/src/components/button.tsx`, `button.test.tsx`, `input.tsx`, `input.test.tsx`,
  `label.tsx`
- `packages/ui/README.md`
- `apps/web/src/app/fonts.ts` (new), `apps/web/src/app/fonts.test.ts` (new),
  `apps/web/vitest.config.ts` (the `next/font/google` alias, if the builder chooses an alias over
  `vi.mock`)
- `apps/web/src/app/[locale]/layout.tsx`, `apps/web/src/app/global-not-found.tsx`,
  `apps/web/src/app/global-error.tsx`, `apps/web/src/app/globals.css` (only if needed)
- `apps/web/src/components/app-shell.tsx`, `sign-in-form.tsx`, `auth-link.tsx`, `account-view.tsx`,
  `not-found-view.tsx`, `error-view.tsx`, `locale-switch.tsx`, `sign-out-button.tsx`,
  `auth-card.tsx` (new, D7)
- `apps/web/src/app/[locale]/(shell)/page.tsx`, `sign-in/page.tsx`, `sign-up/page.tsx`
- Tests: `apps/web/src/components/auth-screens.test.tsx`, `focus-after-error.test.tsx`,
  `pending-and-wiring.test.tsx` (if classes change), `apps/web/src/app/[locale]/(shell)/page.test.tsx`,
  `sign-in/page.test.tsx`, `sign-up/page.test.tsx`, `states.test.tsx`,
  `apps/web/src/physical-classes.test.ts` or a new `apps/web/src/design-rules.test.ts` (AC 4, 5)
- Docs: `docs/design/README.md`, `docs/references/web-i18n-rtl.md`, `apps/web/README.md`
- `tasks/T063-design-tokens.md`, `tasks/evidence/T063/`

Not in parallel with any other task that touches `apps/web` or `packages/ui` (T046, T038).

Size: about 400 changed lines, not counting screenshots. If the build runs well past that, stop
after the tokens, fonts and components (AC 1–10, 14–18) and propose the form fixes (AC 11–13) as
their own row. Do not squeeze them in.

### Test plan
- **Unit (vitest, `packages/ui`):**
  - `tokens.test.ts`: values, the `@theme` mapping, radii, `color-scheme`, the focus rule and
    the contrast pairs (AC 1, 2, 5).
  - `button.test.tsx` and `input.test.tsx`: variants, heights, no ring or `outline-none`
    (AC 8, 9).
- **Component (vitest, `apps/web`):**
  - `fonts.test.ts` (AC 3).
  - `auth-screens.test.tsx`: the error region by DOM position, `aria-describedby` and
    `aria-invalid` for every error key in both forms and both locales, and the empty regions
    with no reserved-space class (AC 11, 12).
  - `focus-after-error.test.tsx`: the existing focus cases, plus the new describedby cases for
    non-field errors (AC 13).
  - Page tests: the card and `h1` classes (AC 14), and the header mark (AC 15).
  - A source scan for hex colours, forbidden weights and outline removal (AC 3–5).
- **Production build:** `make build` and the `.next/static` checks (AC 6).
- **Manual in the browser** (`next start`, real stack): the focus ring, computed fonts, color
  scheme, gap numbers, the focus target after a wrong password, and all the screenshots
  (AC 5–7, 11–13, 16).
- Not used: integration, tenant isolation, contract (no API change), replay, eval, e2e (T013).

### Review panel
- `reviewer`: always.
- `ux-reviewer`: tagged `ui`; the change is the look of every screen, focus, contrast, RTL and
  the form's accessibility.
- No `security-reviewer`: the diff does not touch `src/auth`, actions, cookies, the proxy or the
  API (AC 17 checks this). The form change is layout and ARIA only. The orchestrator adds one if
  the diff turns out otherwise.
- No `qa-reviewer`: no new test layer or `make verify` stage.

### Risks and invariants at stake
- **Hebrew RTL is the default; no hard-coded strings** (overview §6, 14). The restyle must not
  touch `lang`/`dir` or add text. The decorative mark has no text, and the product name still
  comes from the catalogue. Logical classes only (`physical-classes.test.ts`).
- **`make verify` on a laptop** (hard rule 5): `next build` now needs network to Google Fonts
  (D3). An agent session whose sandbox blocks those hosts will fail `make build`. Say so plainly
  in the build log; do not work around it by turning `next/font` off.
- **Live regions:** moving the error into two regions must keep both in the DOM from the first
  render, or screen readers may not announce the first error (T028's reason for the reserved
  region). Hiding an empty region with `display: none` breaks this.
- **Focus ring removed by accident:** Tailwind utilities beat `@layer base`, so any
  `outline-none` or `outline-hidden` left on a component hides the global ring. AC 5's scan
  catches it.
- **Autofill and native controls:** with `color-scheme: dark` Chrome paints autofilled inputs
  with its own dark fill. Check the sign-in email after an autofill and report what it looks
  like; do not restyle autofill in this task.
- **Contrast the palette does not meet** (open questions 2 and 3): no existing text may use
  `subtle-foreground`.
- **`next/font` in a client file:** `global-error.tsx` is `"use client"` and imports
  `fonts.ts`. `make build` proves it compiles; if it does not, give the variables to
  `global-error` another way and say how.

### Read first
- `docs/design/README.md`, the whole "Visual style" and "Layout" sections. For exact values,
  `docs/design/screens/Onboarding.dc.html` (form fields, buttons, header) and
  `docs/design/screens/Overview.dc.html` (`h1`, small buttons). **No design exists for the
  sign-in, sign-up, account, 404 or error screens.** They are built from the tokens and patterns,
  and the owner reviews the look. Left out of this task: the sidebar (D1), the page-header
  actions, the draft banner, status pills, icons and the onboarding step progress.
- `.claude/rules/web.md`; `docs/references/web-i18n-rtl.md` (`next/font`, Tailwind logical
  classes).
- `tasks/T031-sign-up.md`, Review, UI/UX table: findings U3, U4, U6 and U7.
- `tasks/T028-identity-web.md`, for why the error region always exists and how focus returns
  after an error.
- Next font API: <https://nextjs.org/docs/app/api-reference/components/font>.

### Open questions
None of these blocks the start; the brief's default applies until the owner answers.

1. **Page title size.** The canvas uses 24 px for every `h1` (onboarding 32), and the README says
   26. Default: 24 px, and the README line is corrected. If the owner wants 26, it is a one-class
   change.
2. **`subtle-foreground` (`#5B6460`) is 2.89:1 on the page ground and 2.62:1 on a card**, below
   4.5:1. The README lists it for "disabled text, placeholders". Default: disabled text only (that
   is exempt), and placeholders use `muted-foreground` (5.82:1). The current screens have no
   placeholders. Should the owner lighten the token in the canvas instead?
3. **The 1 px border (`#2C302F`) is 1.32:1 against the page ground and 1.20:1 against a card**,
   below WCAG 1.4.11's 3:1 for the outline of a field. Each field has a visible label above it,
   and the focus ring is 7:1. Default: keep the owner's palette and leave the borders unchanged.
   Should the input border be lighter than the card borders?
4. **Build-time network for fonts (D3).** `make build` cannot pass offline from now on. It is
   free, needs no account, and makes no runtime request. Default: accept. If offline builds
   matter, vendoring the fonts is a follow-up row (Outcome draft).
5. **Auth card look (D7) and the shell header mark (D1)** have no design: the owner reviews the
   screenshots.

No user-facing wording is needed, so nothing is proposed in Hebrew or English.

### Owner approval
Needed? No: tag `ui` only, no scope change. The decisions above (D1, D2, D3) are open to the
owner's objection, and the owner reviews the auth screens' look after merge (no design exists).
· Given on: —

---

## Build log — written by `builder`

### What was built
Branch `task/T063-design-tokens`, four commits on top of the brief (62dac21, d15afb1, 42ade23,
26014a5).

- **Tokens** (`packages/ui/src/styles/globals.css`): the dark palette, radius tokens, the 13 px
  `--text-small` step, `--font-sans` and `--font-mono`, `color-scheme: dark`, `body` styles,
  `::selection` and the one global `:focus-visible` rule (2 px solid `var(--ring)`, offset 2 px).
  No `.dark`, no `prefers-color-scheme`. `tokens.test.ts` (new) pins every value, the `@theme`
  mapping, the radii, the focus rule and the contrast pairs.
- **Components**: `button.tsx` (D8: six variants, sizes `default` 44 px, `sm` 32 px, `icon` 44 px, no
  focus classes), `input.tsx` (44 px at every width, `bg-background`, `rounded-lg`, no ring),
  `label.tsx` (13 px, `text-muted-foreground`, weight 400). `lib/utils.ts`: `cn` now knows
  `text-small` and `rounded-tile` (see Decisions).
- **Fonts**: `apps/web/src/app/fonts.ts` (three families, weights 400 and 500, `swap`, a `variable`
  each); the variables go on `<html>` in `[locale]/layout.tsx`, `global-not-found.tsx` and
  `global-error.tsx`. `fonts.test.ts`; `vitest.config.ts` aliases `next/font/google` to
  `src/test-support/next-font-google.ts`.
- **Shell and screens**: `app-shell.tsx` (24 px emerald `aria-hidden` mark, name `font-medium`);
  every `h1` is `text-2xl font-medium`; secondary actions use `variant="secondary"` (home sign-up
  link, both language switches, account retry, sign-out, 404 home, error retry and home);
  `auth-card.tsx` (new) wraps title, form and cross link on sign-in and sign-up; `auth-link.tsx`
  lost its ring classes.
- **Form fixes** (`sign-in-form.tsx`): U3/U4 (two always-present `role="alert"` regions, email's under
  the email input, the rest under the password and its hint, nothing reserved while empty) and U6
  (a non-field error now describes the focused password field, which is not `aria-invalid`).
- **Tests**: `design-rules.test.ts` (new: no hex outside the token file, weights, no removed or
  faked focus ring, one exception for `error-view.tsx`'s heading), `button.test.tsx`,
  `input.test.tsx`, `auth-screens.test.tsx`, `focus-after-error.test.tsx`, the page tests and
  `states.test.tsx`.
- **Docs**: `docs/design/README.md` (24 px title, tokens live, `subtle-foreground` for disabled text
  only, soft-fill token names, what the shell is today), `docs/references/web-i18n-rtl.md` (IBM Plex
  facts, dated 2026-11-29), `packages/ui/README.md`, `apps/web/README.md`.

### Decisions and deviations from the brief
- **Block form, not a flex column with a gap (D6).** A flex or grid gap is drawn around an empty
  region too, so the form is a plain block: the password field has `mt-4.5`, the button wrapper
  `mt-5`, and each region gets its margin only with a message (`not-empty:mt-1.5`, which is not
  `display: none`). The test asserts the form has no `flex`, `grid` or `gap-` class and the empty
  regions have no height, margin or padding class.
- **`SubmitButton` lost `self-start`** on the sign-in and sign-up forms (the form is a block now); the
  button sits in a `mt-5` wrapper and keeps its natural width at the start side. Same look as before.
- **`cn()` change (not in the brief's file list, inside `packages/ui`).** tailwind-merge reads
  `text-small` as a text colour and silently dropped one of `text-small` and
  `text-muted-foreground` on the label. `lib/utils.ts` now uses `extendTailwindMerge` with the
  `small` font size and the `tile` radius, with a test.
- **Hover on the `default` button also sets `hover:border-primary-hover`**, so the 1 px border does
  not stay darker than the fill. The brief only says `hover:bg-primary-hover`.
- **`link` variant keeps `underline` on hover**; `disabled:opacity-50` stays for every variant (the
  brief does not ask for `subtle-foreground` on disabled buttons).
- **Mark and shell**: the language switch stays the 44 px default size (not `sm`) in the header, so
  the tap target does not shrink; it is `secondary`.
- **Fonts** `font-family` of `body` computes to `"IBM Plex Sans Hebrew", "IBM Plex Sans Hebrew
  Fallback", "IBM Plex Sans", ...` in this Next version (the family name, not a `__...` hash).
- **AC 17 `git diff main`**: local `main` and `origin/main` are at 060d85c, ahead of the branch's base
  5a04099 (the worker and procrastinate changes of other tasks landed since). `git diff main` therefore
  lists those; against the branch base (`git diff --stat HEAD -- <same paths>` before my commits, and
  `git diff --stat 5a04099 HEAD -- <same paths>` after) it prints nothing. `main` was not merged in.
- Not done in this build (left for the verifier, per the orchestrator): the full screenshot set (AC 16,
  `tasks/evidence/T063/`), the Tab-through screenshots (AC 5), computed-style checks on every screen
  (AC 7), the 320 px `unavailable` wrap (AC 12), and the sign-up empty-submit screenshot (AC 11).

**Contrast ratios** (from `tokens.test.ts`, WCAG 2.x; text pairs need 4.5, ring 3):

| Pair | Ratio |
|---|---|
| foreground / background, card, secondary, accent-faint | 15.03, 13.65, 12.35, 11.71 |
| muted-foreground / background, card, muted | 5.82, 5.28, 4.54 |
| primary / background, card | 7.13, 6.47 |
| primary-hover / background, card | 9.50, 8.63 |
| primary-foreground / primary, primary-hover | 6.92, 9.23 |
| accent-foreground / accent | 5.65 |
| destructive / background, card, destructive-soft | 6.08, 5.52, 5.25 |
| warning / warning-soft | 6.40 |
| info / info-soft | 6.06 |
| ring / background, card (3:1) | 7.13, 6.47 |

**Evidence I gathered myself**
- Test fails when it should: with `--primary: #3fb985` the token test failed (`--primary is #3FB984`
  and the pinned-values check); restored.
- `make build` (network available in this sandbox): passes, no `next/font` warning in the output.
  `ls apps/web/.next/static/media/*.woff2 | wc -l` is 26; `grep -rl "fonts.googleapis.com\|fonts.gstatic.com"
  apps/web/.next/static` prints nothing (exit 1).
- `next start` on 127.0.0.1:3063 (port 3000 was taken by another session), `he`, 390 px, `/sign-in`:
  `colorScheme` `dark`, body background `rgb(23, 25, 26)`, `lang="he" dir="rtl"`, body font starts with
  IBM Plex Sans Hebrew; fresh form: both regions 0 px high; password input bottom 343 to button top
  363 = 20 px; email input 44 px, button 44 px.
- Same page after a wrong password (real local Auth, test email `t063-1-nobody@example.com`): the
  message "האימייל או הסיסמה לא נכונים." is in the lower region (19.5 px), `document.activeElement.id`
  is `password`, the password's `aria-describedby` is the lower region's id, `aria-invalid` is absent,
  the email has no `aria-describedby`, the focus outline is `rgb(63, 185, 132) solid 2px`.
  I did not repeat it at `/en/sign-in`.
- Not tried: autofill (Chrome's dark autofill fill), the account page with a signed-in user (the API
  was not running), the error page.

### `make verify` output
Run from the branch tip (26014a5), `env -u CI make verify`, Node 24, shared stack up, network available:

```
$ make verify
== doctor ==  ok
== lint ==  ruff, eslint --max-warnings 0, prettier --check: pass
== typecheck ==  mypy, tsc (ui, api-contracts, web): pass
== imports ==  pass
== test ==  pytest 757 passed, 1 warning
            packages/api-contracts 5 passed; packages/ui 4 files, 105 passed;
            apps/web 30 files, 742 passed
== secrets-guard ==  pass
== secrets ==  pass
== integration ==  540 passed, 1 skipped, 1 warning
== tenant-isolation ==  109 passed, 1 warning
== contract-check ==  in sync
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build (Turbopack): compiled, 10 static pages, no next/font warning
RESULT: pass
```

(The 1 skipped integration test and the warnings were there before this task.) The log was committed
after this run, so the log commit itself is not part of the run.

### Fix pass (review minors R1 to R5, U1, U2)
Commit 9c59510. Allowed files only; no text, dependency or `main` change.
- **R1**: `design-rules.test.ts` skips only the `outline-none` inside the `<h1 ref={heading} ...>`
  class (`ERROR_HEADING`); every other `outline-none` in `error-view.tsx` fails. The exception test
  counts matches with comments stripped and expects exactly one. The comment in `error-view.tsx` no
  longer spells the class. Shown: adding `className="outline-none"` to the retry `Button` made both
  tests fail; reverted.
- **R2**: `auth-screens.test.tsx` uses `reservesSpaceOrHides()` for both forms: it rejects `hidden`,
  `invisible`, `collapse`, `sr-only`, `opacity-0` and any height, margin, padding, gap or size utility
  behind any variant (`empty:hidden`, `empty:min-h-5`, `sm:mt-2`, `*:min-h-5`), and allows only
  `not-empty:mt-*`. It has its own cases. Shown: putting `empty:hidden` on the regions in
  `sign-in-form.tsx` made 4 tests fail; reverted.
- **R3**: `states.test.tsx` pins the `NotFoundView` `h1` to `text-2xl font-medium`.
- **R4**: `FOCUS_REMOVED` also catches `outline-0`, `outline-transparent` and
  `[outline:none]`, `[outline:0]`, `[outline-style:none]` (with any variant prefix), with positive and
  negative cases.
- **R5**: the comment in `tokens.test.ts` now says the ratios come from `TOKENS` and the first test of
  the contrast block pins the file to `TOKENS`.
- **U1**: `button.tsx` and `input.tsx` use `transition-[color,background-color,border-color]`. No other
  source file has a transition class. `design-rules.test.ts` fails on `transition-colors`,
  `transition-all` and a bare `transition` anywhere in `apps/web/src` and `packages/ui/src`; the button
  and input tests assert the explicit list. Browser: computed `transition-property` of the submit
  button, email and password is `color, background-color, border-color`.
- **U2**: `AuthLink` is now inline (`relative mx-1`), so the global outline hugs the word, with the 44 px
  tap target as an invisible `::after` (`after:-inset-y-3.5 after:-inset-x-1`). Browser, `he`, 1280 px:
  the link is 17 px high, the `::after` box 45 x 50 px, the focused outline is `rgb(63, 185, 132) solid
  2px`, offset 2 px, and the ring has a gap from the "?" (screenshot
  `tasks/evidence/T063/ux/sign-in-he-1280-cross-link-focus-fixed.jpg`). The `sign-up` page test now
  pins the inline classes and the `::after` target in place of `min-h-11`. I did not check the target
  with a finger or at 320 px.
- **`make verify`** (`env -u CI`, Node 24, run on 9c59510): doctor, lint, typecheck, imports pass;
  pytest 757 passed; `packages/ui` 107 passed; `apps/web` 746 passed; secrets-guard and secrets pass;
  integration 540 passed, 1 skipped; tenant-isolation 109 passed; contract-check in sync;
  `SKIP LLM replay` (T104); `make build` pass. `RESULT: pass`.

### Not done / open questions
- AC 16 screenshots, AC 5 Tab screenshots, AC 7 on every screen, AC 11 and 12 screenshots, AC 13 at
  `/en/sign-in`, and AC 18's "CI is green on the pull request" are for the verifier and the pull request.
- The brief's open questions 1 to 5 stand with their defaults (24 px titles; `subtle-foreground`
  for disabled text only, 2.89:1; borders unchanged at 1.32:1 and 1.20:1; fonts need network at build
  time; auth card and shell mark have no design, the owner reviews screenshots). A thing I noticed:
  the 1 px border on the `bg-background` input inside a `bg-card` card is about 1.2:1 to the card, so
  the field edge is faint; the fill difference (`#17191A` on `#1F2223`) carries it. That is open
  question 3 again, not a new decision.
- No user-facing text was added or changed; `apps/web/messages/*.json` is untouched.

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `apps/web/src/design-rules.test.ts:64`, `:71` | The `error-view.tsx` exception covers the whole file, not the heading. The skip lets every `outline-none` in that file through, and the "one allowed exception" test counts raw text with `toBeGreaterThanOrEqual(1)`, because the new comment at `error-view.tsx:25` also says `outline-none`. A second one in that file is never caught, though the brief allows only the heading (D4, AC 5). | Add `outline-none` to the retry `<Button>` or the home `<a>` in `error-view.tsx`. `pnpm --filter @aibos/web test` still passes, and those two Tab-order controls lose the ring. Fix: count matches in `withoutComments(text)` and expect exactly 1, or skip only the match on the `<h1 ref={heading}` line. | fixed in 9c59510 |
| R2 | minor | `apps/web/src/components/auth-screens.test.tsx:78`, `:215` | The empty-region guard only rejects bare `min-h-`/`h-`/`m*-`/`p*-`/`gap-`, anchored on whitespace. It misses the risk the brief names: a region hidden when empty (`hidden`, `empty:hidden`) leaves the accessibility tree (D6, T028). It also misses reserved space behind a variant (`empty:min-h-5`, `sm:mt-2`). | Change both regions' class in `sign-in-form.tsx:97`/`:126` to `empty:hidden text-small …` or `empty:min-h-5 …`. All tests pass. Fix: reject any class whose last segment is `hidden` or a size/spacing utility, unless its only variant is `not-empty:`. | fixed in 9c59510 |
| R3 | minor | `apps/web/src/app/[locale]/states.test.tsx:58-71` | AC 14 says every page's `h1` is `text-2xl font-medium` and the page tests pin it. The 404's `h1` (`NotFoundView`, used by `[locale]/not-found` and `global-not-found`) is not pinned. Only the semibold/bold weight scan touches it. | In `not-found-view.tsx:19`, change the `h1` to `text-3xl` or drop `font-medium`. All tests pass. | fixed in 9c59510 |
| R4 | note | `apps/web/src/design-rules.test.ts:20-21` | `FOCUS_REMOVED` catches `outline-none`, `outline-hidden` and `ring*`, as the brief lists. It does not catch the other ways to hide the outline: `outline-0`, `focus-visible:outline-0`, `outline-transparent`, `[outline:none]`. | Put `focus-visible:outline-0` on `AuthLink`. The scan passes and the ring is 0 px wide. Optional to widen. | fixed in 9c59510 |
| R5 | note | `packages/ui/src/styles/tokens.test.ts:571-574` | The comment says the ratios are computed from the file's values, not from `TOKENS`, but `ratio()` reads `TOKENS`. `fromFile` is only used by the equality check. The result is right only because that check pins file = `TOKENS`. The comment should say so, or `ratio()` should use `fromFile`. | — (no wrong result today) | fixed in 9c59510 |
| R6 | note | build output, `apps/web/.next/static/chunks/*.css` | Tailwind's `@source` scans the `apps/web/src` test files and comments. The shipped CSS therefore has unused `.focus-visible\:ring-2`, `.focus-visible\:ring-ring` and `.outline-hidden` rules, generated from strings in `design-rules.test.ts` and `sign-up/page.test.tsx`. No element uses them. This is dead CSS, not a behaviour bug. | `grep -o '\.focus-visible\\\\:ring-2' apps/web/.next/static/chunks/*.css` after `make build` | |
| R7 | note | build log, "Not done" | These criteria still have no evidence and are left to the verifier: AC 5 Tab screenshots, AC 7 on every screen, AC 11 and AC 12 screenshots and the 320 px wrap, AC 13 at `/en/sign-in`, AC 16 screenshot set, AC 18 CI. This is not a code defect, and the criteria are not met until those are done. | — | |

What I checked:
- **Scope.** `git diff --stat 5a04099 f7e0e65` over `apps/web/messages`, `src/auth`, `src/api`, `proxy*`, `next.config.ts`, `apps/api`, `apps/workers`, `supabase`, `tests`, `Makefile`, `scripts`, `.github`, `pnpm-lock.yaml` and every `package.json` prints nothing. The `cn()` change is inside `packages/ui`.
- **Strings and CSS.** No hard-coded strings: the mark is an empty `aria-hidden` span. Logical classes only (`physical-classes.test.ts` passes). Dark only, with no `.dark` and no `prefers-color-scheme` in the source.
- **Token values.** Every token, radius and mapping matches the brief. I recomputed the contrast ratios from the hex values.
- **`sign-in-form.tsx`, every error key in both forms.**
  - Email errors fill the email region, set `aria-invalid` on the email and describe it.
  - Password errors fill the lower region, set `aria-invalid` on the password and describe it after the hint.
  - Non-field errors describe the password without `aria-invalid`.
  - The form's `aria-describedby` follows the region that is showing, and focus follows the unchanged rule.
  - Both regions are always rendered. `not-empty:mt-1.5` compiles to `:not(:empty)` in the built CSS.
- **Tests that would fail.**
  - The `next/font/google` alias exists, and `fonts.test.ts` mocks over it.
  - `@ts-expect-error` on the removed sizes is checked by `tsc`, because `packages/ui/tsconfig.json` includes `src`. `tsc --noEmit` passes.
  - tailwind-merge 3.7.1 `extendTailwindMerge` groups are right, and the `utils.test.ts` cases cover them.
- **Test runs.** `pnpm --filter @aibos/ui test`: 105 passed. `pnpm --filter @aibos/web test`: 742 passed (Node 24, my run).
- **Docs.** The docs match the code.

Verdict: **ready for verification**. There are no blockers and no majors. R1 to R3 are minor test gaps the builder should close in the fix pass. They do not block the merge.

### UI/UX — `ux-reviewer`

Method: the real app (`next build` output at the branch head, `next start` on 127.0.0.1, local Auth), the
built-in browser at 390 px, 320 px, 1024 px and 1280 px, `he` and `en`. Screenshots are in
`tasks/evidence/T063/ux/`. A test account `t063-ux-review1@example.com` was created in the shared local
Auth to reach `/account` (test data, left in place).

Checked and fine: dark ground `rgb(23, 25, 26)` and `color-scheme: dark` on home, sign-in, sign-up, both
404s and `/account`; `lang`/`dir` right in both locales; body font starts with IBM Plex Sans Hebrew and the
account id is monospace; `h1` is 24 px weight 500 everywhere; no horizontal scroll at 320, 390, 1280;
every button, input and link is 44 px high; the 2 px emerald outline with a 2 px offset shows on the
language switch, both inputs, the primary button, the secondary buttons (account), the sign-out button and
the cross link; the fresh sign-in/sign-up form has both alert regions at 0 px and 20 px from the last field
to the button; U3: an empty submit puts the email message right under the email (email focused,
`aria-invalid`, described by the region); a 7-character password on sign-up puts the message under the hint
and under the password (password focused, invalid, described by hint then message); a wrong password on
sign-in puts the message under the password, password focused, described by the message, not invalid, email
kept and not described; a long message at 320 px (the longest English one, injected) wraps to two lines
with 20 px to the button and no overlap; the error text is `destructive` 13 px weight 500 (5.5:1 on the card).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | `packages/ui/src/components/button.tsx:17`, `input.tsx:18` | `transition-colors` also animates `outline-color`. An unfocused element's outline colour is `currentcolor`, so on focus the 2 px ring fades in over 150 ms from the text colour to emerald: from near-black `#0D1F17` on the primary button (nearly invisible on the dark page) and from near-white on the inputs. It settles on `rgb(63, 185, 132)` but flashes a wrong-coloured ring first. | Any width, `he` or `en`. Tab onto the primary button or an input and read `getComputedStyle(document.activeElement).outlineColor` straight away: `rgb(13, 31, 23)` (button) or `rgb(233, 238, 235)` (input), then emerald after the transition. | fixed in 9c59510 |
| U2 | minor | `apps/web/src/components/auth-link.tsx:20` (cross link on the auth card) | The focus ring follows the 44 px tall `min-h-11` box, so it is a tall rectangle around a 14 px word and touches the "?" of the sentence before it; the underline sits inside the box. Reads as a lopsided ring, not a ring around the link. The 44 px tap target is right. | `he`, 1280 px, `/sign-in`, Tab to the last link. Screenshot `sign-in-he-1280-cross-link-focus.jpg`. | fixed in 9c59510 |
| U3 | note | `apps/web/src/components/account-view.tsx:54` (`AccountLoadError`) | The load-error message is `text-muted-foreground`, the same grey as the helper line on other pages, so it does not look like an error (the design uses the danger colour for failures). The retry and sign-out buttons are clear, so the next step is clear. Not new in this task and the brief leaves the account page at tokens and title weight, so the owner decides. | Run `next start` with `API_BASE_URL` pointing at a closed port, sign in, open `/account`. Screenshot `account-load-error-he-390.jpg`. | open (owner) |
| U4 | note | `apps/web/src/components/auth-card.tsx:10`, `app-shell.tsx` | At 1280 px the auth card is centred at 440 px inside the 768 px content column, while the header mark and name, and the home and account `h1`, sit on the column's start edge. The card's edge does not line up with anything above it. This is D7 (no design exists), so it is for the owner's look. | 1280 px, `/sign-in` and `/en/sign-in`. Screenshot `sign-in-en-1280.jpg`. | open (owner) |
| U5 | note | the input fields on the card | The input border `#2C302F` on the `#1F2223` card is about 1.2:1 and the fill is `#17191A`, so the fields read as dark wells with a faint edge. They are usable (label above, fill difference, red border on error, emerald ring on focus). This is the brief's open question 3. | 390 px, `/sign-in`. Screenshot `sign-in-he-390-fresh.jpg`. | open (owner) |
| U6 | note | wording, sign-up password | With a short password the hint "לפחות 8 תווים." and the error "הסיסמה צריכה להכיל לפחות 8 תווים." are stacked under the field and say the same thing. Wording is the owner's call, and the brief forbids a text change here. | `he`, `/sign-up`, 7-character password. Screenshot `sign-up-he-390-short-password.jpg`. | open (owner) |
| U7 | note | not covered by this review | The error page (needs a temporary `throw`) and `global-error` were not rendered; the autofill background and forced-colours mode were not checked; the language switch is 44 px high in the header (the design's header buttons are 32 px; the build log records the choice, so no action). Tab order on the home page is the switch first, then the two page buttons, which is DOM order and fine. | n/a | open |

No `blocker` and no `major` found. U1 and U2 are small fixes in classes only; neither changes text.

Verdict: `ready` (0 blocker, 0 major, 2 minor, 5 note).

---

## Verification — written by `verifier`

Verified by `verifier` on head 722f94c (code at 9c59510), Node 24, shared local Supabase stack untouched
(nothing stopped or restarted). Own processes, all stopped afterwards: API `127.0.0.1:8263`, three
`next start` (3263 normal; 3264 with `API_BASE_URL=http://127.0.0.1:8269`, a closed port; 3265 with
`SUPABASE_URL=http://127.0.0.1:1`), a fourth (3266) for the error page, and a headless Chrome driven over
the DevTools protocol by a throw-away Node script (in the scratchpad, not committed) so screenshots could
be saved as files. I did not use the browser-pane tools: the pane tools return images but cannot save them to
`tasks/evidence/`. Test account: `t063-verify-1@example.com`, created through the sign-up page (left in the
shared local Auth). Screenshots are in `tasks/evidence/T063/` (the `ux/` subfolder is the reviewer's).

**Result: 18 criteria. 16 pass, 0 fail, 2 pass with a caveat (AC 12 Hebrew wrap, AC 18 CI). 0 unverified.**
AC 18's "CI is green on the pull request" cannot be checked yet: no pull request exists (not opened, as instructed).

### `make verify` (`env -u CI /usr/bin/make verify`, Node 24, on 722f94c)
```
== doctor ==  ok
== lint ==  ruff "All checks passed!", eslint --max-warnings 0, prettier: pass
== typecheck ==  pass
== imports ==  pass
== test ==  757 passed, 1 warning (pytest)
            packages/api-contracts  Tests 5 passed (5)
            packages/ui             Test Files 4 passed, Tests 107 passed (107)
            apps/web                Test Files 30 passed, Tests 746 passed (746)
== secrets-guard ==  pass
== secrets ==  pass
== integration ==  540 passed, 1 skipped, 1 warning
== tenant-isolation ==  109 passed, 1 warning
== contract-check ==  in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build (Turbopack): Compiled successfully, 10 static pages
RESULT: pass            (exit 0)
```
The only SKIP is LLM replay. The build ran from a warm Turbopack cache ("Compiled successfully in 309ms").
I rebuilt cleanly after my temporary-throw build (see AC 16): `ls apps/web/.next/static/media/*.woff2 | wc -l` is 26.

### Per criterion

| AC | Result | Command or steps, and what I saw |
|---|---|---|
| 1 Tokens | pass | `pnpm --filter @aibos/ui exec vitest run src/styles/tokens.test.ts`: 1 file, 87 tests passed. Failure shown: `sed` changed `--primary: #3fb984` to `#3FB985` in `globals.css`; the run printed `× --primary is #3FB984` and `× the file's values equal the pinned ones...`, `AssertionError: expected '#3FB985' to be '#3FB984'`, `Tests 2 failed \| 85 passed`. Then `git checkout packages/ui/src/styles/globals.css`; `git status` clean. |
| 2 Contrast | pass | Same file, same 87 passing tests (the contrast block is part of it). Ratios in the build log table (foreground/background 15.03 ... muted-foreground/muted 4.54, ring/card 6.47). The pin test above proves the ratios are computed from the shipped values. I did not recompute them by hand. |
| 3 Weights, fonts | pass with a note | `grep -rnE "font-(thin\|extralight\|light\|semibold\|bold\|extrabold\|black)\b" apps/web/src packages/ui/src` prints one line: `apps/web/src/design-rules.test.ts:107: for (const bad of ["font-semibold", "font-bold", "font-light", "text-sm font-black"])`. That is the negative-case fixture of the rule's own test, not a usage; no component or page has one. So the brief's "prints nothing" is not literally true; the substance holds. `fonts.test.ts` is in the 209-test web run: `Test Files 11 passed, Tests 209 passed`. |
| 4 No hex outside tokens | pass | `grep -rnE "#[0-9a-fA-F]{3,8}\b" apps/web/src packages/ui/src --include='*.ts' --include='*.tsx' --include='*.css' \| grep -v packages/ui/src/styles/globals.css`: hits only in `design-rules.test.ts:101-102` (the rule's own cases) and `tokens.test.ts` (the pinned values). No component, page or css file. `design-rules.test.ts` passes. |
| 5 Focus ring | pass | Tests: `tokens.test.ts` (87 passed) and `design-rules.test.ts` (in the 209 passed). Browser, `he`, 1280 px, real `next start`, CDP `Tab` key events. Every stop: `outline` `2px solid rgb(63, 185, 132)`, `outline-offset` `2px`, `:focus-visible` true. Home: English switch, sign-in link, sign-up link (3 stops, then the browser UI). Sign-in: switch, `#email`, `#password`, submit button, cross link (the link is 17 px high with the ring hugging the word; the next Tab wraps to the switch). 404: switch, home link. Screenshots: `focus-home-tab1..3-link-he-1280.jpg`, `focus-sign-in-tab1-link`, `tab2-input-email`, `tab3-input-password`, `tab4-button`, `tab5-link`, `focus-404-tab1-link`, `tab2-link`. (The `link` in a name covers the `a` styled as a button and the cross link.) |
| 6 Fonts | pass | `make build` pass (above); `ls apps/web/.next/static/media/*.woff2 \| wc -l` = 26; `grep -rl "fonts.googleapis.com\|fonts.gstatic.com" apps/web/.next/static` prints nothing (exit 1). No `next/font` warning in the verify build output (`grep -i font` on it: no lines). Browser, `body` computed `font-family`: `"IBM Plex Sans Hebrew", "IBM Plex Sans Hebrew Fallback", "IB...` in `he` and in `en` (all screens below). Account id `d013817f-...` computed `"IBM Plex Mono", "IBM Plex M...` in `he` and `en`, and it is the only leaf element with the Mono family. The family name is the real name, not a `__hash`, as the build log said. |
| 7 Dark only | pass | On `home`, `sign-in`, `sign-up`, `404` (he and en, 390 and 1280), `account` (he, en, 390, 1280), `account-load-error` (4) and the error page (4): `colorScheme` `dark`, body background `rgb(23, 25, 26)`, `lang`/`dir` `he`/`rtl` and `en`/`ltr`, `scrollWidth == clientWidth` everywhere (no horizontal scroll). All 28 page loads (16 + 4 + 4 + 4) reported the same. |
| 8 Button | pass | `packages/ui` suite 107 passed, which includes the updated `button.test.tsx`; `tsc` (verify typecheck) passes with the `@ts-expect-error` on `size="lg"`. Browser: submit button 44 px, `sm`-height controls not present on screens. |
| 9 Input and Label | pass | `input.test.tsx` in the same 107. Browser: both inputs 44 px at 390 and 1280. |
| 10 No copy change | pass | `git diff --exit-code 5a04099 -- apps/web/messages` exit 0. Also against `main`: exit 0 (messages did not move on `main` either). Base 5a04099 is `git merge-base HEAD main`; local `main` is ahead with other tasks, so every diff below is against 5a04099. `main` not merged in. |
| 11 U3 | pass | Tests: `auth-screens.test.tsx` in the 209 passed. Real stack, sign-up submitted empty, `he`, 390: focus `#email`, alerts `["צריך להזין אימייל." (20 px), "" (0 px)]`, email `aria-invalid="true"`, email `aria-describedby` = the region holding the message. Screenshot `sign-up-he-390-empty-submit.jpg` (message under the email field, red border). Extra, taken email on sign-up (he): the message "כבר קיים חשבון עם האימייל הזה." is in the email region, email invalid, described by it. |
| 12 U4 | pass with a caveat | Tests: in the 209 (R2 guard). Browser, `he`, 390, fresh pages, `getBoundingClientRect()`: sign-in alert heights `[0, 0]`, password bottom 343, button top 363, gap 20 px; sign-in email input 44, button 44. Sign-up: alerts `[0, 0]`, email bottom 255.5 to password label top 273.5 = 18 px, password input bottom 343, hint bottom 368.5, button top 388.5 = 20 px. Both regions `role="alert"`, `display: block`, class `text-small font-medium text-destructive not-empty:mt-1.5` (no min-h, no hiding). Screenshots `sign-in-he-390-fresh.jpg`, `sign-up-he-390-fresh.jpg`. `unavailable` at 320 px (a `next start` with a dead Auth URL, 3265): `en`, text "Sign-in is unavailable right now. Try again in a moment.", 2 lines (39 px, line height 19.5), 20 px to the button, no overlap, `scrollWidth 320`. **Caveat:** in `he` the same message ("ההתחברות לא זמינה כרגע. נסו שוב בעוד רגע.") fits on ONE line at 320 px (20 px high, 20 px to the button). The brief says it wraps onto two lines; true for `en` only. No overlap in either. Screenshots `sign-in-en-320-unavailable.jpg`, `sign-in-he-320-unavailable.jpg`. |
| 13 U6 | pass | `focus-after-error.test.tsx` is in the 209 passed. Real stack, wrong password: `/sign-in`: url `/sign-in`, `document.activeElement.id` `password`, password `aria-describedby` = the alert region (text "האימייל או הסיסמה לא נכונים.", after the password input in the DOM), password `aria-invalid` null, email `aria-describedby` null, email value kept, password emptied, focus outline `rgb(63, 185, 132) solid 2px`. `/en/sign-in`: same, text "The email or password is not correct.". Screenshots `sign-in-he-390-wrong-password.jpg`, `sign-in-en-390-wrong-password.jpg`. The six non-field keys are covered by the unit test; `unavailable` also seen live (3265): it renders under the password. |
| 14 U7 | pass | Page tests in the 209 passed. Browser `h1`: `24px/500` on home, sign-in, sign-up, 404, account, account load error and the error page, in both locales. Screenshots show the title, form and cross link in one card on sign-in and sign-up (`sign-in-*`, `sign-up-*`). |
| 15 Shell | pass | `app-shell.tsx` read: `<span aria-hidden="true" className="size-6 ... rounded-md bg-primary">`, name `text-base font-medium`. `lang`/`dir` `he`/`rtl`, `en`/`ltr` (AC 7 list). `states.test.tsx` is in the 209 passed. |
| 16 Screenshots | pass | See the list below. Account signed in with an email, load error from a second `next start` whose `API_BASE_URL` points at closed port 8269 (nothing shared was stopped). **Error page:** I temporarily added `if (rawNext === "boom") throw new Error(...)` to `apps/web/src/app/[locale]/sign-in/page.tsx`, ran `next build`, served it on 3266 and opened `/sign-in?next=boom` and `/en/sign-in?next=boom`: HTTP 500 with the error view ("משהו השתבש" / "Something went wrong", retry and home buttons 44 px). **The throw was reverted with `git checkout` and never committed**; `git status` shows no change to that file, `grep -rl "T063 temporary" apps/web/.next` is empty after a clean rebuild. A first attempt, a bare `throw` at the top of the page, failed `next build` (type error, then a prerender error) and was reverted too. |
| 17 Nothing moved | pass | `git diff --stat 5a04099 HEAD -- apps/web/src/auth apps/web/src/api 'apps/web/src/proxy*' apps/web/next.config.ts apps/api apps/workers supabase tests Makefile scripts .github pnpm-lock.yaml '*package.json'` prints nothing (exit 0). Against `main` it would list other tasks' changes, so I used the base 5a04099. `grep -rn "rounded-\[min(" packages/ui/src`: one hit, `button.test.tsx:82`, the test asserting `not.toContain("rounded-[min(")`; no component uses it. |
| 18 Gate | pass with a caveat | `make verify`: `RESULT: pass` with only `SKIP LLM replay` (output above). CI on the pull request: not verifiable, no pull request yet. |

**Screenshot files** (`tasks/evidence/T063/`, jpeg, name = screen-locale-width):
- `home-{he,en}-{390,1280}.jpg`, `sign-in-{he,en}-{390,1280}.jpg`, `sign-up-{he,en}-{390,1280}.jpg`
- `account-{he,en}-{390,1280}.jpg` (signed in), `account-load-error-{he,en}-{390,1280}.jpg`
- `404-{he,en}-{390,1280}.jpg` (`/no-such-page`, `/en/no-such-page`), `error-{he,en}-{390,1280}.jpg`
- AC 5: `focus-home-tab1-link-he-1280.jpg`, `focus-home-tab2-link-he-1280.jpg`, `focus-home-tab3-link-he-1280.jpg`, `focus-sign-in-tab1-link-he-1280.jpg`, `focus-sign-in-tab2-input-email-he-1280.jpg`, `focus-sign-in-tab3-input-password-he-1280.jpg`, `focus-sign-in-tab4-button-he-1280.jpg`, `focus-sign-in-tab5-link-he-1280.jpg`, `focus-404-tab1-link-he-1280.jpg`, `focus-404-tab2-link-he-1280.jpg`
- AC 11/12/13: `sign-up-he-390-empty-submit.jpg`, `sign-in-he-390-fresh.jpg`, `sign-up-he-390-fresh.jpg`, `sign-in-{he,en}-390-wrong-password.jpg`, `sign-in-{he,en}-320-unavailable.jpg`
- The 390 px shots are 900 px tall or the page's height if taller; 1280 px shots likewise.

### Two things the brief did not list
1. **Signed-out `/account`.** `/account` with no session redirects to `/sign-in?next=%2Faccount`. Fine.
2. **Sign-up with an email that exists, and a very long email at 320 px.** The taken-email message lands under the email field (AC 11 row). An 80-character email in the sign-in field at 320 px: `scrollWidth 320 / clientWidth 320`, no page overflow.

### Not verified, and notes
- Autofill (Chrome's dark autofill fill) was not tested: the headless Chrome had no saved credentials to autofill; the build log said the same. Forced-colours mode not tested.
- A real finger or touch target at 320 px for the cross link (the `::after` area) was not tried; only the 44 px boxes of buttons and inputs were measured. I did measure the cross link: 17 px high, ring hugging the word.
- Focus screenshots are of keyboard `Tab` through CDP key events in headless Chrome, not a hand-held keyboard.
- Not a defect, noted for the orchestrator: R6 (dead `.focus-visible\:ring-2` CSS from test strings) is untouched; the ux-reviewer's open owner notes U3-U7 stand.

Definition-of-done lines not met:
- "Pull request merged with green CI ... board row moved to `done`; task file has its Outcome section": not met yet. No pull request, the Outcome section is empty. That is the orchestrator's step.
- "No open blocker or major finding": met (0 blocker, 0 major; R1-R5, U1, U2 fixed; R6, R7, U3-U7 are notes, U3-U6 for the owner).
- All other applicable lines (evidence in the task file, `make verify` pasted, tests for new behaviour, scope, no secrets, docs updated, `ui` lines: RTL and English, both widths, no hard-coded strings, empty/loading/error states, keyboard reachable with labelled fields) are met. "Matches its screen in `docs/design/`": the task file states no design exists for the auth, account, 404 and error screens; the tokens, fonts, header and buttons follow the design.

---

## Outcome — written by the orchestrator

- Merged as: c7bcd7d (squash), 2026-11-29, https://github.com/giladmeidan/ai_recepcionist/pull/56.
- The Lane B orchestrator merged `origin/main` (T053, #54/#55) into the branch as 8b32a4d, ran
  `make setup` and `env -u CI make verify` there (Node 24): `RESULT: pass` with only `SKIP LLM
  replay` (web 746, ui 107, integration `561 passed, 1 skipped`, tenant-isolation 109). CI `verify`
  green on 8b32a4d: https://github.com/giladmeidan/ai_recepcionist/actions/runs/46289552028.
  The orchestrator read the diff summary, `fonts.ts`, the layout change and screenshots
  (`sign-in-he-390-wrong-password.jpg`, `home-he-1280.jpg`).
- Follow-up tasks created: none. The sidebar and the shared `Card` component are a note on T046.
  The offline font build becomes a row only if the owner wants offline builds.
- For the owner (HANDOFF "Waiting on the owner"): the brief's open questions 1–5 stand at their
  defaults, and ux notes U3, U4, U6, until the owner reviews the screenshots.
- Docs, rules or skills changed because of what we learned: HANDOFF Known Issues records that
  `make build` needs network for Google Fonts.

**Planner's draft of proposed rows (for the orchestrator to accept, change or drop):**
- **App shell sidebar** (`ui`, after T063; best folded into T046, whose dashboard is the first
  screen inside it). The design's 232 px sidebar on the start side, with a border on its end
  side, collapsing at phone widths: the product mark and name, the business name and city, and
  only the nav items whose screens exist. The groups, the count badge and the receptionist
  status come with their screens. Copy goes to the owner.
- **Shared `Card` (and later pill and toggle) components in `packages/ui`** (`ui`): when T046
  first needs them. T063's `auth-card.tsx` moves onto `Card` then.
- **Offline font build** (only if the owner answers open question 4 "yes, offline matters"):
  vendor the IBM Plex woff2 files (OFL) and switch to `next/font/local`, or use pinned
  `@fontsource` packages that pass the pnpm release-age rule.

**Task session's Outcome draft (for the Lane B orchestrator; BOARD.md and HANDOFF.md not edited):**
- Review: one round. `reviewer` 0 blocker, 0 major, 3 minor (R1–R3) and 2 notes (R4, R5) fixed in
  9c59510; R6 (unused focus-ring CSS generated from test strings) and R7 (evidence, done by the
  verifier) stay notes. `ux-reviewer` 0 blocker, 0 major, 2 minor (U1, U2) fixed in 9c59510;
  U3–U7 stay notes for the owner (below).
- Fold into existing rows rather than new ones:
  - T046: the app shell sidebar (planner's first row above) and the shared `Card` component
    (second row), since T046 builds the first screen inside the shell.
- For the owner (no row until they answer): the brief's open questions 1–5 stand with their
  defaults: `h1` 24 px (the README said 26; corrected to the canvas); `subtle-foreground` used for
  disabled text only (2.89:1); the 1 px input border is about 1.2:1 on a card (question 3, also
  ux U5); `make build` needs network for Google Fonts at build time (an offline font row only if
  the owner wants it); the auth card and the header mark have no design, so the owner reviews the
  screenshots in `tasks/evidence/T063/`. ux notes: the account load error shows its message in
  muted text rather than the error colour (U3); at 1280 px the auth card is centred while other
  page titles sit at the column's start edge (U4); on sign-up a short password shows the hint and
  an error that say the same thing (U6, wording, carried from T031 U5).
- Test data left in the shared local Auth: `t063-ux-review1@example.com`,
  `t063-verify-1@example.com`.
- Proposed HANDOFF lines: "T063 merged: the dark V1 tokens, IBM Plex fonts (next/font/google,
  build-time download), the global 2 px emerald focus rule and the restyled Button/Input/Label are
  in `packages/ui`; T046 builds on them and adds `Card` and the sidebar. `apps/web` is free for the
  next owner (T046, T038, T029)." and "`make build` needs network to fonts.googleapis.com and
  fonts.gstatic.com."
