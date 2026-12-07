# T216 — Design foundation: tokens, type, logo, kit, frames

| | |
|---|---|
| Phase | Upgrades and additions (owner, 2026-12-08: product-wide redesign, T216 to T221) |
| Track | `fast` (visual only; `ux-reviewer` beside `reviewer` because the look is the task) |
| Tags | `ui` |
| Depends on | nothing; T217 to T220 start after this merges |
| Branch | `task/T216-design-foundation` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
Every screen turns from the dark charcoal-and-emerald look to the owner's light, premium navy-and-cobalt identity (mockup: `tasks/evidence/T216/reference-sign-in.webp`, added by docs PR #106; on `origin/main`, read with `git show origin/main:<path>`), through central tokens, fonts, a logo, a completed kit and the frames, so T217-T220 restyle screens with only what this task delivers. Plan and owner decisions 1-6: `docs/plan/redesign-plan.md` (on `origin/main`, merged in PR #106).

### In scope
1. **Tokens**, `packages/ui/src/styles/globals.css` (still the only file with hex), `color-scheme: light`, shadcn names kept so screens re-colour without edits. Starting values (contrast-checked): background `#F7F8FA`, card/popover `#FFFFFF`, secondary `#F0F2F5`, muted `#E8EBF0`, border `#E4E7EC`, input `#878FA0` (3:1 on card and background: a control's edge), foreground `#101828`, muted-foreground `#5B6577` (4.9:1 on muted, the StatusPill pair; `#667085` fails there), subtle-foreground `#98A2B3` (disabled only). **primary** navy `#14284B`, primary-hover `#1E3A6B`, primary-active `#0B1A33`, primary-foreground white. **brand** cobalt `#245BDB` (links, focus ring = `ring`, active nav, brand), brand-hover `#1D4BB8`, brand-light `#4679E8` (logo facet, decorative only), brand-foreground white. accent `#EAF0FD` (soft fill), accent-foreground `#1D4BB8`, accent-border (cobalt tint), accent-faint `#F4F7FE`. **success** = cobalt pair (`#1D4BB8` on `#EAF0FD`; no green, decision 5), info the same, warning `#B54708`/`#FFFAEB`, destructive `#B42318`/`#FEF3F2` (text on soft fill, never white on a solid fill). Also: type scale `text-display` (700, the only 700), `text-h1/h2/h3` (600), body, `text-small` (kept), caption, overline; Hebrew body line height ~1.6; radius (controls `rounded-lg` 10 px, panels `rounded-xl` 12 px, auth panel 16-20 px); shadows xs/sm/md/lg, cool-tinted, subtle; motion durations and easing, all off under `prefers-reduced-motion`; z-index layers; an overlay scrim. No gradients as default styling. `tokens.test.ts` pins every value and every text/fill contrast pair (4.5:1 text, 3:1 ring and input edge).
2. **Fonts**, `apps/web/src/app/fonts.ts`: Inter (latin) and Heebo (hebrew+latin) by `next/font/google`, IBM Plex Mono kept; weights 400/500/600, 700 for the display only. `--font-sans` order such that Latin is Inter and Hebrew Heebo (check how next/font handles variable fonts with a weight list; `docs/references/web-i18n-rtl.md` first). No new npm dependency. Update `fonts.test.ts`, the font lines of `docs/references/web-i18n-rtl.md` and `docs/process/gotchas.md`.
3. **Guards**, `apps/web/src/design-rules.test.ts`: allow `font-semibold`; `font-bold` and heavier stay refused (700 comes only through `text-display`); keep the no-hex, focus-ring and transition rules; add a scan refusing `emerald`/`green` classes and tokens.
4. **Logo**: `BrandMark` (two slanted rounded facets, navy + cobalt, by token classes, not hex) and `BrandLogo` (mark + the product name passed in, `lang="en"`) in `packages/ui`, `tone` light (default) and dark-surface; never mirrored in RTL; replaces `ProductMark` in `app-shell.tsx`. Favicon `apps/web/src/app/icon.svg` (a static asset: hex allowed there, say so in the doc). Product name unchanged.
5. **Kit** (`packages/ui`, audit `apps/web/src/components` first for hand-drawn repeats such as `status-pill.tsx`, banners, tabs, the publish warning): Button (primary, secondary, outline, ghost, destructive, link, icon size, `loading` with a spinner and `aria-busy`), Input (start/end icon slot), Select, Textarea, Checkbox, Radio, Switch, Label, FieldHint/FieldError; Card; Badge/StatusPill (neutral, brand, success, warning, danger); Alert (info, success, warning, danger); Tabs (links, `aria-current`) and SegmentedControl; Dialog + confirm variant (native `<dialog>`); EmptyState; Skeleton; PageHeader (title, description, actions at the end). Each: hover, active, disabled, focus-visible by the global outline, logical properties only, 44 px targets, no text of its own, a test beside it. Keep every existing export and variant name working (screens use `variant="default"`, `"link"`, `"outline"`); retire none a screen uses. Toast, drawer, tooltip, pagination, date/time inputs: documented only.
6. **Frames**: `AppSidebar` (+ `sidebar-items.tsx`), `HeaderFrame`, `AppShell`, `LocaleSwitch`, `[locale]/layout.tsx`, `businesses/[id]/layout.tsx`, `error-view.tsx`, `business-load-error.tsx`, `submit-button.tsx`, `global-error.tsx`. White sidebar with a 1 px end border, grouped nav, active item navy text on soft fill with a cobalt start-edge indicator, business identity block, account and language at the bottom; the phone menu reworked (not just shrunk), keeping its button, `aria-expanded` and order. Same links, information architecture and behaviour. New **`AuthFrame`** (`apps/web/src/components/auth-frame.tsx`): brand at top start, editorial column (headline, line, short rule) from props, panel column (white, 16-20 px radius, shadow lg), an architectural visual in SVG/CSS; one column on phones. T217 wires the auth pages into it; this task does not.
7. **Docs**: `docs/design-system.md` (what is built: philosophy, palette with values and roles, type, spacing, radius, shadows, motion, z-index, breakpoints, each component with variants and states, RTL/LTR, responsive, when a card and when an open list/table); `docs/design/README.md` "Visual style" points to it (the canvas keeps layout and patterns, not look); `packages/ui/README.md`; ADR-029 (decisions 1-4 of the plan).
8. **Look**: `make start`, the main routes in `he` and `en` at 390 and 1440 px, screenshots in `tasks/evidence/T216/`.

### Out of scope
Restyling the screens' own components (T217-T220); any API, auth, routing, validation, state or business-rule change; `tasks/BOARD.md`, `HANDOFF.md` (proposed lines go in the Outcome draft); merging `main` in, merging, cleaning up (this is a task session started by an orchestrator: stop after the pull request). Messages: new keys only under a new `Brand` or `Frame` namespace or the existing frame namespaces (`Header`, `Sidebar`, `LocaleSwitch`), each new Hebrew string marked for the owner (`.claude/rules/web.md`).

### Acceptance criteria
1. `pnpm --filter @aibos/ui test` and `typecheck` pass; `tokens.test.ts` pins the light values and every pair passes.
2. `design-rules.test.ts`, `physical-classes.test.ts`, `frames.test.ts`, `messages.test.ts` pass; no hex outside the token file (and `icon.svg`), no emerald/green.
3. `make lint`, `make typecheck`, `make test`, `make build`, `make e2e` pass (a spec changes only where a role or text this task changed is asserted).
4. Every route renders light in `he` (RTL) and `en` at 390 and 1440 px: no dark surface, no horizontal scroll, focus ring visible; screenshots in `tasks/evidence/T216/`.
5. The kit exports every component listed with its variants; the docs describe exactly what is built.

### Files likely touched
`packages/ui/**`; `apps/web/src/app/{fonts.ts,fonts.test.ts,globals.css,icon.svg,global-error.tsx}`, `apps/web/src/app/[locale]/layout.tsx`, `apps/web/src/app/[locale]/businesses/[id]/layout.tsx`; `apps/web/src/components/{app-shell,app-sidebar,sidebar-items,header-frame,locale-switch,error-view,business-load-error,submit-button,auth-frame}.tsx` and their tests; `apps/web/src/{design-rules,frames}.test.ts`; `apps/web/messages/{he,en}.json` (frame namespaces only); `tests/e2e/*` (only asserted roles/text); `docs/design-system.md`, `docs/design/README.md`, `docs/decisions/ADR-029-*.md`, `docs/references/web-i18n-rtl.md`, `docs/process/gotchas.md`, `tasks/evidence/T216/`. A screen file only where a kit change breaks its test (minimal call-site fix).

### Tests
Unit beside each kit component (variants, states, logical classes, 44 px, no focus removal); tokens and contrast; fonts; design-rules scans (with a "catches what it should" case for the green scan); sidebar test for the indicator and the menu; e2e unchanged journeys.

### Risks and what to read first
`docs/design/README.md`, `packages/ui/README.md`, `.claude/rules/` for web, `docs/process/gotchas.md`. `text-primary` links become navy until their screen task (acceptable). Changing `--radius-lg` re-shapes every control: intended. Keep server components server-safe (only Dialog, SegmentedControl and the sidebar need `"use client"`).

### Questions for the owner
None: decisions 1-6 of the plan cover it. The input edge at 3:1 is heavier than the mockup's; `ux-reviewer` judges it.

---

## Build log — written by `builder`

### Step 1 — tokens, fonts, guards, logo (builder, 2026-12-08)

- **What:** light tokens in `globals.css` at the brief's values (none refined; every pair passed), plus brand, success (cobalt), popover, `--overlay`, type scale `text-display`/`h1`/`h2`/`h3`/`body`/`small`/`caption`/`overline` (700 only on display), radius lg 10 / xl 12 / 2xl 16 / `panel` 20 (`tile` kept), shadows xs-lg, `--duration-*` (classes `duration-fast|base|slow`), `ease-standard|enter|exit`, `--z-*` (classes `z-sticky` ... `z-toast`), reduced motion off globally. `cn()` knows the new steps. Inter + Heebo + Plex Mono. design-rules: semibold allowed, bold+ refused, no emerald/green. `BrandMark`/`BrandLogo` replace `ProductMark`; `app/icon.svg`.
- **Decisions:** accent-border `#BFD0F7` (brief gave none; selection colour). Contrast lowest: muted-foreground on muted 4.92, warning on background 5.11, brand on accent 5.11, input on background 3.06.
- **Finding:** Turbopack ignores `adjustFontFallback: false` and still adds "Inter Fallback" (local Arial, no unicode-range: it would draw Hebrew in Arial, not Heebo). `fallback: []` stops it; checked in a built CSS (`--font-inter:"Inter"`). Recorded in `docs/references/web-i18n-rtl.md` with the favicon finding: Next links `icon.svg` on pages and `global-not-found`, not on the client `global-error`, which now links it itself.
- **Outside the list (minimal):** `apps/web/src/test-support/next-font-google.ts` (font stand-in), `apps/web/README.md` and `docs/design/README.md` font lines, `states.test.tsx` (pinned the old mark).
- **Left for the screen tasks:** "emerald" in comments/test names only, in `auth-link.tsx`, `all-businesses-link.test.tsx`, `sign-up/page.test.tsx`.
- **Ran:** `pnpm --filter @aibos/ui test` 201 passed; `typecheck` ok; web vitest all 119 files, 3451 passed; `make lint` exit 0; `make typecheck` exit 0; `make build` passed (twice, for the font check).

### Step 2 — the kit (builder, 2026-12-08)

- **What:** Button restyled (`primary` alias of `default`, `link` cobalt, `destructive` red text on no fill, weight 500, `loading` with spinner + `aria-busy`, `size="icon"` typed to need a name, `sm` gets a 44 px tap layer); Input `startIcon`/`endIcon`/`endAction`, white box shared with Select (chevron at the logical end) and Textarea; Label 13 px foreground 500; FieldHint/FieldError; Checkbox, Radio, Switch; Card `variant="panel"`; Badge = StatusPill; Alert; TabsList/TabLink; SegmentedControl; Dialog/ConfirmDialog (`"use client"`); EmptyState; Skeleton; PageHeader. README rewritten.
- **Decisions:** selection is navy (`accent-primary`, switch on, chosen segment), cobalt stays for links/focus/active tab. Badge corners `rounded-md` (soft rectangles like the controls). Switch thumb moves by `inset-inline-start`, not translate: no `rtl:` variant. Segment radios are `appearance-none` and cover the segment, so the global outline rings it; chosen also semibold (not colour alone). A busy button keeps full colour (`aria-busy:opacity-100`, aria variants sort after `disabled`).
- **Not tested here:** Dialog's `showModal`, Escape, focus return (no DOM in node); the first screen using it proves them in e2e.
- **Call site touched:** `create-business-form.test.tsx` counted every svg; the Select's chevron is one more, so it now skips `pointer-events-none` svgs. Card's `data-variant` attribute dropped because screen tests pin `data-slot="card" class=`.
- **Ran:** `pnpm --filter @aibos/ui test` 16 files, 255 passed; `typecheck` ok; web vitest 119 files, 3451 passed; `make lint` exit 0; `make typecheck` exit 0; `make build` passed (barrel with a client Dialog; new classes in the built CSS).

### Step 3 — the frames (builder, 2026-12-08)

- **What:** sidebar white, sticky full height from md, overline groups, items 40 px (44 on a phone), current item navy on `bg-accent` with a 3 px cobalt `before:` bar at its start, a letter tile for the business, account row under a hairline, waiting count in the kit Badge; phone: logo + menu button, business under them, the menu a white panel over the page, **Escape closes it and refocuses the button** (journey spec). Header white with a hairline; switch ghost with a globe; current account link on `bg-accent`. Business column max 1200 px. Error view retry primary; business load error in the danger Alert (live `<p role="alert">` kept); SubmitButton `aria-busy` while pending. New `AuthFrame` (+ test), not wired; `frames.test.ts` counts it as a frame.
- **Decisions:** editorial column hidden below lg (form first on a phone; the panel holds the h1, the headline is a `<p>`). Active fill `bg-accent`, not `accent-faint` (1.06:1 on white, invisible). Titles kept at `text-2xl font-medium`, the same as `not-found-view` (outside the list) and pinned by the dashboard test: the screen tasks move them. No new messages.
- **Tests changed (markup I changed):** `header-frame.test.tsx` (header string, switch, current colours), `app-sidebar.test.tsx` (heights, fill, indicator, badge, hairline).
- **Not done:** `global-not-found.tsx` keeps its own secondary switch (outside the list).
- **Ran:** web vitest 120 files, 3458 passed; `make lint` 0; `make typecheck` 0; `make imports` 21 kept; `make build` passed (twice, in `make e2e`). `make e2e`: 53 passed, 5 skipped, 1 failed (`documents.spec.ts:92`); rerun of documents + journey: journey passed, documents failed at another step. Cause: the main checkout's `make start` job worker (`python -m aibos_workers`, pid 36837) runs on the same local database and takes the e2e's document jobs (the row was "read" with a suggestion instead of the scripted refusal). Not a frame change; needs a run with that worker stopped (or CI).

### Step 4 — docs and the look check (builder, 2026-12-08)

- **Docs:** new `docs/design-system.md` (philosophy, palette with roles and the measured ratios from `tokens.test.ts`, type, spacing, radius, shadows, motion, layers, breakpoints, RTL, logo, every kit component, the frames, usage rules, the five documented-only components, how to add a token or component and the guards). `docs/design/README.md`: "Visual style" now points to it (the canvas keeps layout, not look), header/segmented/readiness lines no longer say emerald. `packages/ui/README.md` links it. `.claude/rules/web.md` (line 1: the canvas gives layout, the design system the look) and `.claude/agents/ux-reviewer.md` (inputs, check 6: the same split): factual look lines only. No change needed in `apps/web/README.md` or `docs/architecture/overview.md`. `CLAUDE.md`'s table row "How screens look" still points only to `docs/design/README.md` (left for the orchestrator).
- **Look check:** a production build of this branch on :3100 against the running API, `make demo-salon`, a Playwright script (scratchpad): sign-in, businesses, dashboard, Brain, setup, playground, account, 404, unknown business, he and en, 390 and 1440, plus the phone menu open. All 38 pages: `dir`/`lang` right, body `rgb(247, 248, 250)`, no element with a dark fill larger than 120x60, `scrollWidth == innerWidth`. Focus ring on the submit by Tab: solid 2 px `rgb(36, 91, 219)`, offset 2 px. 20 PNGs in `tasks/evidence/T216/`.
- **Seen, not fixed (other owners):** the 404 (`global-not-found.tsx`) keeps its own outlined language switch, not the ghost-with-globe of every other header; page titles still `text-2xl font-medium`; Brain list mixes Hebrew names into English lines ("suggestion 1 of 2, צבע שורש") (T220). The sidebar's phone menu has no scrim, so the page shows under its edge (ux-reviewer to judge). A full-page capture shows the sticky sidebar only one window tall; scrolled to the end it still covers the window (`nav` top 0, bottom 900).
- **Ran:** `pnpm --filter @aibos/web run build` passed; `make lint` exit 0; no code changed in this step, so no unit suite.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `packages/ui/src/components/select.tsx:25` | The wrapper does not take the select's `dir`, unlike `Input`'s wrapper (`input.tsx:53`). A `dir="ltr"` select on a Hebrew page puts its `pe-10` room for the chevron on the right (the select's LTR end) while the chevron sits at the wrapper's RTL end, on the left (`end-3`), over the 12 px `ps-3` side. One screen already has this case: the time-zone select in `create-business-form.tsx:93` (`dir="ltr"`, `rtl:text-end`). | `/he/businesses/new`: "Asia/Jerusalem" sits 40 px in from the right edge, and the chevron at the left has no padding of its own. A long zone name (`America/Argentina/ComodRivadavia`, 16 px at 390 px) runs under the chevron. Fix: `dir={props.dir}` on the `select-group` div, plus a test like Input's. | |
| R2 | minor | `packages/ui/src/components/dialog.tsx:44-63` | The only stateful logic in the kit is untested: `showModal`, Escape calling `onClose`, an `open={false}` close not calling it, and focus going back to the opener. `dialog.test.tsx` only renders the closed markup, and no screen uses the component yet, so e2e does not cover it. | Delete `if (wanted.current) onClose();` (line 62). Escape then closes the dialog without telling its owner, `open` stays `true`, and the dialog can never open again. Every test still passes. Ask: the first screen task that uses Dialog/ConfirmDialog (T217-T220) adds a Playwright check of Escape, focus return and the prop close. Record it in the Outcome so it is not lost. | |
| R3 | minor | `packages/ui/src/components/dialog.tsx:116-131` | `ConfirmDialog loading` disables both buttons, but Escape still closes the dialog and calls `onCancel` while the confirmed action runs. The test "neither can be pressed" (`dialog.test.tsx:90`) says otherwise. The pressed confirm also becomes `disabled`, so focus drops out of it. | Open a destructive ConfirmDialog, confirm, and press Escape before the action ends: the dialog closes as if cancelled, but the delete still happens. Fix: an `onCancel` on the `<dialog>` that calls `event.preventDefault()` while `loading` (Dialog would need to accept it). | |
| R4 | minor | `packages/ui/src/styles/tokens.test.ts:276-324` | `TEXT_PAIRS` lacks two pairs the kit draws: `foreground` on `warning-soft` and on `destructive-soft` (the body text of a warning and a danger `Alert`, `alert.tsx:62`, now used by `business-load-error.tsx`). Today they pass easily, but the brief asks for every text/fill pair to be pinned. | Change `--warning-soft` to a darker amber: the warning Alert's body text loses contrast and no test fails. Add the two pairs. | |

Verdict: changes needed (1 major: R1). Flagged, not findings. (a) The sidebar's new Escape handler (`app-sidebar.tsx:65`) and its 4 e2e lines (`journey.spec.ts:137-141`) are the one behaviour addition. It is in scope (the phone menu was reworked into an overlay, and an overlay needs Escape) and it is tested. (b) `SubmitButton` gains `aria-busy` while pending (`submit-button.tsx:48`), an attribute only. No API, auth, routing, validation, data-loading or message change. Checked and sound: Button loading and disabled, the icon-only type (`@ts-expect-error` is type-checked), Input slots and `dir`, Switch `inset-inline-start`, SegmentedControl native radios (controlled and uncontrolled), Tabs `aria-current`, FieldHint/FieldError ids, the `"use client"` boundary through the barrel, the contrast pairs of Badge, sidebar, segment, tab and Button, the green guard and its catch cases, fonts (`fallback: []`, Heebo after Inter), the `global-error` head, AuthFrame (props only, `aria-hidden`, no hex or gradient), edited tests (updated, not weakened), and the docs' values against the code. Ran: `pnpm --filter @aibos/ui test` (255 passed) and `typecheck`, plus the web tests for design-rules, app-sidebar, header-frame, auth-frame, create-business-form and fonts (150 passed).

### UI — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
