---
id: T073
title: App-shell sidebar, and the way back to the businesses list
group: phase-0
track:
tags: ui
depends: T046 (done), T072 (done), T092 (must be merged first: it owns `apps/web` and `tests/e2e`, and adds a page this task must frame)
touches:
status: done
lane:
branch: task/T073-app-shell-sidebar
pr: 83
done: 2026-12-02
waits:
spend:
---
# T073 — App-shell sidebar on the dashboard, and a way back to the businesses list

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` |
| Depends on | T046 (done), T072 (done), T092 (must be merged first: it owns `apps/web` and `tests/e2e`, and adds a page this task must frame) |
| Branch | `task/T073-app-shell-sidebar` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

The dashboard of a business sits in the design's app shell: a 232 px sidebar on the start side with
the product, the business, "סקירה" and "כל העסקים". From the dashboard and from the create page, one
tap goes back to the businesses list; today only the browser's Back button does.

It serves product plan WS-2 (switch between workspaces) and the Phase 0 demo ("sees the dashboard in
Hebrew, right-to-left"). The exit criterion itself does not depend on it.

### How this brief relates to T046

The draft is Part C of `tasks/T046-business-workspace-web.md` (items 13–16, C1–C9, copy rows C).
**This file stands on its own and wins where they differ.** C1–C9 keep their subject; C10–C12 are
new. Changed since the draft:

| Draft | Now | Why |
|---|---|---|
| "Used only on the dashboard"; nothing about the create page | The create page gets the link, not the sidebar (D1) | Board row, T072 Q3 |
| Frames listed for home, account, sign-in, sign-up, list, create | Also `forgot-password` (T029) and `reset-password` (T092) | Pages added since |
| "New or changed `layout.tsx` in `businesses/new/`" | `page.tsx` wraps itself there | `route-boundaries.test.ts` (T072) forbids a layout in `new/` |
| A route group or a layout per page: either is fine | A layout per page, decided (D3) | Moving pages renames files and rewrites relative imports for no gain |
| No e2e | Three steps added to the journey; `make e2e` before review | T013 is merged |
| Dashboard error state: header frame only | Also gets the "כל העסקים" link (D2) | T046 UX-5 names the error state too |

### Constraints for every agent on this task

- **Start only after T092 is merged** and the orchestrator has brought `main` into this branch. This
  brief was written from `beb7bdc` plus T092's brief and its branch at `624e6dc`. First step: run
  `find "apps/web/src/app/[locale]" -name page.tsx` and compare with the table in D3. A page that is
  not in the table gets the header frame too; say so in the build log.
- **Owned files:** the list under "Files likely touched". `apps/web` and `tests/e2e` have one owner at
  a time.
- **The shared stack:** never `make down`, `supabase db reset`, or stop a container. `make status` is fine.
- **Ports:** the owner's `make start` holds 3000 and 8010; never stop it. Use `127.0.0.1:3073` (web)
  and `127.0.0.1:8073` (API), or any free port.
- **Test users** are `t073-<run>-…@example.com`. Delete your run's businesses first
  (`delete from public.businesses where created_by in (…)`), then the users, as `psql -U postgres` in
  `supabase_db_ai_recepcionist`. Never `t073-%`.
- **`make e2e`, `make build`, `make verify` and your own `next start` never at the same time** in this
  worktree: they share `apps/web/.next`.
- No new dependency, no API, contract, migration, `Makefile`, `scripts/` or CI change. No Claude API call.
- The orchestrator merges, pushes and edits `tasks/BOARD.md` and `HANDOFF.md`. Follow-ups go in the
  Outcome draft.

### Design decided here

- **D1. The create page keeps the header frame and gets a link, not the sidebar.**
  - The design says so: "App shell (every screen except onboarding)" and "Onboarding has no sidebar"
    (`docs/design/README.md`, "Layout"). The create page is the Onboarding screen.
  - A sidebar there would have no business to name and no "סקירה" to open, so it would hold one link.
  - T072 Q3 asked for the same thing a person sees: "כל העסקים" on the create page. The text is the
    same approved key, `Sidebar.allBusinesses`. **No new copy.**
  - It sits inside `<main>`, above the `h1`, in both states of the page (the form, and the Auth-down error).
- **D2. One small component for that link,** `components/all-businesses-link.tsx`, used on the create page
  and in the dashboard's error state (`BusinessLoadError`), which has no sidebar because the business was
  not loaded. Look: the app's inline text link (`AuthLink`'s colours, underline and invisible 44 px tap
  area), no icon. T075 will use it on `/account`.
- **D3. The header moves out of the root layout,** because a nested layout cannot remove it. New
  `components/header-frame.tsx`, `HeaderFrame`: today's `AppShell` + `LocaleSwitch` + `Header.productName`.
  It uses `useTranslations` (not `getTranslations`), because `error.tsx` is a client component and uses
  it too. `[locale]/layout.tsx` renders `{children}` directly inside the provider and keeps `<html>`,
  `<body className="flex min-h-dvh flex-col">`, the fonts, `dynamicParams` and the metadata as they are.

  | Page | Where `HeaderFrame` goes |
  |---|---|
  | `(shell)/` (home), `sign-in/`, `sign-up/`, `forgot-password/` | a new `layout.tsx` beside the page that does nothing else |
  | `account/`, `businesses/(list)/` | their existing `layout.tsx`, around both what it returns on success and its Auth-down error |
  | `businesses/new/`, `reset-password/` (T092) | `page.tsx`, around every state it returns (`route-boundaries.test.ts` forbids a `layout.tsx` in both folders) |
  | `businesses/[id]/` | its existing `layout.tsx`: found → sidebar; error → `HeaderFrame` around `BusinessLoadError` |
  | `[locale]/not-found.tsx`, `[locale]/error.tsx` | in the file itself: both render directly inside the root layout |
  | `global-not-found.tsx`, `global-error.tsx` | no change: they build their own document with `AppShell` |

  **Rejected:** one route group holding every framed page, with one layout. It is fewer files, but it
  moves about ten pages and tests and rewrites their relative imports. C10's structure test gives the one thing
  the group would give for free: a new page cannot ship without a frame.
- **D4. No `<Suspense>`, no `loading.tsx` and no new `await` is added around or above a page.** The layouts still
  run the session check, the id check and the API call in the same order as today and only wrap
  what they return. That order is what makes the 307s and 404s real (`route-boundaries.test.ts`).
- **D5. The sidebar is rendered by `businesses/[id]/layout.tsx`,** from the business that layout already loads
  (`loadBusiness`, one API call per request). `aria-current="page"` is fixed on "סקירה", since it is the only
  page under `[id]`; leave a one-line comment that the first second page (T102) must compute it.
- **D6. The whole sidebar is one `<nav>`,** as in the design and the approved draft, the language switch
  included. It has no heading, so the page keeps one `h1`.

### In scope

1. **`AppSidebar`** (`components/app-sidebar.tsx`), top to bottom, from `Overview.dc.html`'s `<nav>`:
   - the product mark and name, shared with `AppShell` (extract the small piece; the markup that
     `states.test.tsx` pins does not change);
   - the business block (1 px border, 10 px radius, 10 × 12 px padding): the name in a `<bdi>` inside a block
     that inherits the page's direction (T046 UX-1), 14 px weight 500, wrapping (`wrap-anywhere`); under it,
     12 px secondary text, the **category label** where the design has the city (T074 changes it later);
   - the group label `Sidebar.groupDaily`, 12 px secondary, and one item, `Sidebar.overview`, linking to this
     dashboard: `aria-current="page"`, 40 px, 8 px radius, `bg-accent-faint`, weight 500, and the
     design's 16 px four-squares icon in the accent colour (`aria-hidden`; it is symmetrical, so it needs no mirroring);
   - `Sidebar.allBusinesses`, linking to `/businesses`, as an inactive item (same box, secondary text
     colour, no fill, no icon);
   - the language switch at the bottom, where the design has the receptionist status.
2. **Layout.** From `md` (768 px): the sidebar is exactly 232 px wide (border included), on the start side, full
   height, `border-e`, padding 20 × 14 px, gaps of 20 px; the content column beside it is fluid (the design's
   `main`), `min-w-0`, padding 28 px top, 32 px sides, 40 px bottom. Below `md`: stacked above the content, full width,
   `border-b`, no `border-e`; the content keeps today's 16 px side padding. No drawer and no menu button
   (rejected: client state and focus handling for two links; the design's own markup wraps and does not hide).
3. `HeaderFrame`, the layouts and the two special files (D3); `AllBusinessesLink` on the create page and in the
   dashboard's error state (D1, D2).
4. The four keys below in both catalogues, pinned in `messages.test.ts` as T046 and T072 did.
5. The journey's three extra steps (C11). Docs: `docs/design/README.md` "Layout" ("Built so far"),
   `apps/web/README.md` (routes, components, the frame rule; it says in three places that the sidebar is T073),
   `docs/process/testing.md` "What it covers" (one phrase).

### Out of scope

- The rest of the design's sidebar: שיחות, סוכן הקמה, מוח עסקי, הגדרות מזכירה, חיבורים, סימולציה, פרסום, the
  group "הקמה והגדרות", the count badge, the receptionist status and versions. Not drawn disabled either.
- City or address (T074, blocked on T101). Account and sign-out in the shell, and the language switch losing a
  half-filled form (T075). A business-switcher menu. A sidebar on the list, create or account page.
- The rest of the Overview screen (KPIs, Brain health, calls, the header's date line and buttons); a friendlier
  time zone (T094).
- The 404 page's way out (it goes home, for everyone, signed in or not). A skip link.
- `packages/ui`, `apps/api`, `supabase/`, `packages/api-contracts`.

### Acceptance criteria

*Real stack* means your own `next start` and API on your ports. *Screens* are
`tasks/evidence/T073/<screen>-<state>-<locale>-<width>.jpg`.

- **C1. Sidebar content.** Component test, `he` and `en`: one `<nav aria-label>` with the catalogue's label,
  holding in this order: the mark (`aria-hidden`) and the product name (`lang="en"`); the name in `<bdi>` and the
  category label (never the raw code); the group label; a link to this dashboard with `aria-current="page"`; a link to
  `/businesses` (`/en/businesses`); the language switch. Exactly three links; none of the out-of-scope labels.
- **C2. Desktop.** Real stack, 1280 px. `he`: the sidebar's `getBoundingClientRect()` has width 232 and `right`
  equal to the viewport's client width; its inline-end border is 1 px in the border colour; `main` is beside it and does not overlap. `en`:
  `left` is 0. The sidebar is at least as tall as the viewport. Numbers pasted.
- **C3. Phone.** 390 and 375 px, both locales: the sidebar is full width above the content with its border at the bottom;
  `scrollWidth === clientWidth`; there is no toggle button; at 390 × 844 the dashboard's `h1` is visible without
  scrolling.
- **C4. Every other page looks the same.** Measure `header` and `main` (`getBoundingClientRect()`) on the base commit and on
  the branch, 1280 and 390 px, `he` and `en`: equal for home, sign-in, sign-up, forgot-password,
  reset-password, account, the list, and the 404 (`/no-such-page`, and `/businesses/<random uuid>` signed in). On the create page
  the header is equal, and `main` differs only by the new link. Each page has exactly one `header`; the dashboard (found)
  has none.
- **C5. Statuses do not change.** Curl on the real stack, `he` and `en` (locations with `/en`):

  | Request | Signed out | Signed in |
  |---|---|---|
  | `/`, `/sign-in`, `/sign-up`, `/forgot-password` | 200 | 200 |
  | `/account`, `/businesses`, `/businesses/new` | 307 to `/sign-in?next=<the path, encoded>` | 200 |
  | `/businesses/<own id>` | 307 to `/sign-in?next=%2Fbusinesses%2F<id>` | 200 |
  | `/businesses/<another user's id>`, `/businesses/<random uuid>` | 307, the same | 404, the same page for both |
  | `/businesses/not-a-uuid` | 404 | 404 |
  | `/reset-password` (no recovery session) | 307 to `/forgot-password?error=link` | 307, the same |
  | `/no-such-page`, `/en/sign-in%20` | 404 | 404 |

  The route list printed by `next build` marks the same pages static and dynamic as before (home stays static). One
  `GET /v1/businesses/<id>` in the API log per dashboard load.
- **C6. Not-found and error frames.** `[locale]/not-found.tsx` (another user's business, in a browser) and `[locale]/error.tsx`
  (unit test) show in the header frame with the language switch, never in the sidebar. The dashboard's error state (API down,
  unit and real stack with your API stopped) shows in the header frame, names no business, and has the
  "כל העסקים" link beside its existing retry and sign-out.
- **C7. Keyboard.** Dashboard, `he`, 1280 px: Tab goes "סקירה", "כל העסקים", the language switch, then the content, each with the
  visible 2 px ring. Create page: language switch, "כל העסקים", then the name field. Screenshot per stop.
- **C8. Screens.** Dashboard `he` and `en`, 390 and 1280 px; the create page (form) `he` and `en`, 390 and 1280 px; the dashboard's error state
  `he`, 390 and 1280 px.
- **C9. Long and mixed names.** Real stack: a business with a 120-character name without spaces, and a Latin name in the Hebrew page. The sidebar stays
  232 px at 1280, the page does not scroll sideways at 390, and the Latin name starts at the page's start edge.
- **C10. No page without a frame.** A source test (beside `route-boundaries.test.ts`, same style) walks every `page.tsx` under `app/[locale]`
  and asserts that, in the chain of the page and the layouts between it and `[locale]`, exactly one file uses `HeaderFrame` or
  `AppSidebar`; that `[locale]/layout.tsx` uses neither; and that `not-found.tsx` and `error.tsx` use `HeaderFrame`. It fails on a page
  with none and on a page with two (prove both once and revert). The existing `route-boundaries.test.ts` passes unedited.
- **C11. The journey.** `tests/e2e/journey.spec.ts`, after the dashboard assertions: the sidebar is there
  (`navigation` named `Sidebar.navLabel`) and its "כל העסקים" link goes to `/businesses`, which lists the new business;
  `Businesses.createCta`, then the create page's "כל העסקים" link, goes back to `/businesses`. No new user or sign-up. `make e2e` passes, output pasted with its cleanup line.
- **C12. Gate.** `make verify` gives `RESULT: pass`. `he.json` and `en.json` have the four keys with exactly the approved text. The design-rule and physical-class
  scans pass. `git diff --stat origin/main...HEAD` shows only files on the list below.

### Copy — approved, do not re-ask

Owner, 2026-12-01 (T046 "Owner approval": "all 38 strings … approved as drafted, final").

| Key | Hebrew | English |
|---|---|---|
| `Sidebar.navLabel` | ניווט ראשי | Main navigation |
| `Sidebar.groupDaily` | תפעול יומי | Daily operations |
| `Sidebar.overview` | סקירה | Overview |
| `Sidebar.allBusinesses` | כל העסקים | All businesses |

Reused: `Header.productName`, `LocaleSwitch.names.*`, `Categories.*`. Any other text goes to the orchestrator before it is built in.

### Files likely touched

- `apps/web/src/components/`: `app-sidebar.tsx`, `header-frame.tsx`, `all-businesses-link.tsx` (new) and their tests;
  `app-shell.tsx`, `business-dashboard.tsx` (the error state)
- `apps/web/src/app/[locale]/`: `layout.tsx`, `not-found.tsx`, `error.tsx`, `states.test.tsx`
- new `layout.tsx` in `(shell)/`, `sign-in/`, `sign-up/`, `forgot-password/`; `reset-password/page.tsx` and its test
- `account/layout.tsx`, `businesses/(list)/layout.tsx`, `businesses/[id]/layout.tsx`, `businesses/new/page.tsx` and their tests
- `apps/web/src/frames.test.ts` (new), `apps/web/src/test-support/`
- `apps/web/messages/he.json`, `en.json`, `apps/web/src/messages.test.ts`, `apps/web/README.md`
- `tests/e2e/journey.spec.ts`, `docs/process/testing.md`, `docs/design/README.md`
- `tasks/T073-app-shell-sidebar.md`, `tasks/evidence/T073/`

**Not in parallel with** any other `apps/web` or `tests/e2e` task (T075, T077, T078, T093, T094, T038).

**Size:** about 250 lines of app code (a third of it one-line layouts), about 250 of tests, 15 of e2e. One session.

### What the move breaks in existing tests

- **`tests/e2e`: nothing, by reading every spec on `beb7bdc`.**

  | Spec | Reads | Effect |
  |---|---|---|
  | `journey` | the dashboard, scoped to `main` (it repeats the category, which is now in the sidebar too, so the scope matters); `h1` by level | none: one `main`, one `h1` |
  | `create-error` | labels, radios and the alert on the create page | none |
  | `keyboard` | the switch on `/` and `/en?x=1`; the 404's Tab order | none: home keeps the header; the 404 is `global-not-found`, unchanged |
  | `urls` | titles and statuses | none |
  | `recovery` (T092, not written when this brief was) | read it on `main` first | expected none: those pages keep the header |

- **Unit tests that will go red and need a fixture, not a weaker assertion.** They render a layout or page
  that now contains `LocaleSwitch`:
  - the account layout test renders with no next-intl provider in its first case;
  - the layout cases in `(list)/page.test.tsx` and `[id]/dashboard.test.tsx`;
  - `businesses/new/page.test.tsx`, all rendering cases;
  - `ErrorPage` in `states.test.tsx`.

  Outside Next, `useSearchParams()` returns `null` and `LocaleSwitch` calls `.toString()` on it, so mock
  `usePathname` and `useSearchParams` of `next/navigation` (keep the rest of the module: the redirect helpers come from it) in one shared
  helper under `src/test-support/`. Do not make `LocaleSwitch` accept `null` only for tests.
- The comment in `app-shell.tsx` ("the design's sidebar is not here") becomes untrue.

### Test plan

- **Unit and component** (vitest, node environment, static markup): C1, C6, C10, C12, the create page's link in both states, and the
  layouts: found → sidebar and children; error → header frame and no children; not-found and redirect → thrown before anything renders.
- **E2E:** C11.
- **Real stack and browser:** C2–C9. The base numbers for C4 come from a build of the merge base taken **before** the change (a second checkout in the
  scratchpad, or before your first edit).
- **"Would it fail?"** Run each once, name the red test, revert: drop the frame from `sign-up/layout.tsx` (C10); add `HeaderFrame` back to the root layout (C10);
  remove `<bdi>` in the sidebar (C1); show the raw category code (C1); render the sidebar in the error branch (C6); remove the link from the create page (its unit test and C11).
- **Integration, tenant isolation, contract, replay, eval:** none. No table, API or model call changes.

### Review panel

One round, all in parallel, after `make verify` and `make e2e` pass.

- `reviewer`: always. Also that the layouts' order of checks did not change.
- `ux-reviewer`: tagged `ui`. The sidebar against the Overview screen in RTL and LTR, the stacked phone layout, the create page's link, and no visible change elsewhere.
- `qa-reviewer`: not required by the tag; added because the change touches the frame of every page, and the 307s and the "not yours = does not exist" 404 rest on C5 and on source tests.

No `security-reviewer`: no check, query, cookie or redirect changes. If the diff changes a condition in a layout that calls `requireUser` or `loadBusiness`, the orchestrator adds one.

### Risks and invariants at stake

- **Invariant 2** (another user's business): the web only shows what the API answers, but the 404 must stay a real 404 and the same page for "not yours" and "does not exist"
  (C5, `route-boundaries.test.ts`). The sidebar shows a business name, so it renders only for the `ok` result of this request, in a dynamic page.
- **Invariant 14:** every label from the catalogues, `he` RTL and `en`.
- **A boundary above a page turns its 307 or 404 into a 200** (D4). `LocaleSwitch` has its own `<Suspense>` around the link only; keep `{children}` out of it.
- **Home must stay static.** Nothing in `HeaderFrame` may read a cookie or a header (T075 will be tempted).
- **A page that calls `notFound()` is rendered in the browser** (an empty error shell from the server, known since T018): check C6 in a browser, not with curl.
- **User content:** the name is React text inside `<bdi>`, never HTML.

### Read first

- `CLAUDE.md`; `.claude/rules/web.md`; `apps/web/README.md` ("Businesses list and dashboard", "Create a business", "Routing details")
- `docs/design/README.md`; `docs/design/screens/Overview.dc.html` (the `<nav>` and `<main>`; everything under "Out of scope" is left out);
  `docs/design/screens/Onboarding.dc.html` (no sidebar; only for D1)
- `docs/references/web-i18n-rtl.md`; `docs/process/testing.md` "End-to-end (T013)"; `docs/process/definition_of_done.md` (`ui`)
- `tasks/T046-business-workspace-web.md`: Part C and the UI/UX review (UX-1, UX-5). `tasks/T072-create-business-page.md`: Open question 3, UX-7
- The code: `apps/web/src/app/[locale]/**`, `components/app-shell.tsx`, `locale-switch.tsx`, `auth-link.tsx`, `business-dashboard.tsx`, `business/load.ts`, `route-boundaries.test.ts`, `test-support/`

### Open questions

None for the owner. For the orchestrator: D1 reads your T072 Q3 decision ("the sidebar's כל העסקים link shows on the create page too") as the link with that text, without
the sidebar around it, because the design gives the create screen no sidebar. Say so before the build if you meant the sidebar itself.

**Orchestrator decision (2026-12-02):** D1 confirmed. The create page gets the link, without the sidebar.

**Orchestrator correction (2026-12-02, from T092's pull request #82):** `reset-password/` may hold no `layout`, `loading` or
`template` file (T092's new case in `route-boundaries.test.ts`, its redirect must stay a real 307), so the page wraps itself in
`HeaderFrame`, in both of its states: the form and the Auth-down message. D3 and the file list are changed. Sign-out on the
empty businesses list is T075 (its D2 covers every state of the list), not this task.

### Owner approval

Needed? No: tagged `ui` only, no scope beyond the board row. The split and the four strings were approved by the owner on 2026-12-01 (T046 "Owner approval").

---

## Build log — written by `builder`

Built on `f32f665` (T092 merged in). `find "apps/web/src/app/[locale]" -name page.tsx` gives the ten pages of the
D3 table and no other. Code commits: `bdcf805` (strings), `5cdead1` (a first builder's draft of the components, kept
after checking it against the brief and `Overview.dc.html`), `6468d50` (the frames and the layouts), `5402c4c` (journey, docs).
`281c61d` is the evidence. The review's fixes came after it: see "Fix pass" at the end of this log, which also has the newest gate output.

### What was built

| File | Change |
|---|---|
| `components/app-sidebar.tsx` (+test) | `AppSidebar`: one `<nav>` with the product, the business block, the group, "סקירה", "כל העסקים" and the language switch. 232 px from `md`, stacked below it. |
| `components/header-frame.tsx` (+test) | `HeaderFrame`: what the root layout drew (`AppShell`, `LocaleSwitch`, the product name), with `useTranslations`. |
| `components/all-businesses-link.tsx` (+test) | `AllBusinessesLink`, with `AuthLink`'s look; on the create page (both states) and in `BusinessLoadError`, above the `h1`. |
| `components/app-shell.tsx` | `ProductMark` extracted; the markup is the same. Its comment is now true. |
| `app/[locale]/layout.tsx` | Renders `{children}` directly in the provider. |
| `(shell)/`, `sign-in/`, `sign-up/`, `forgot-password/` `layout.tsx` (new) | Only `HeaderFrame`. |
| `account/layout.tsx`, `businesses/(list)/layout.tsx` | `HeaderFrame` around the page and around the Auth-down error. The checks and their order are as before. |
| `businesses/[id]/layout.tsx` | Found: the sidebar and the page's column. Error: `HeaderFrame`. Same calls, same order. |
| `businesses/new/page.tsx`, `reset-password/page.tsx` | Wrap themselves, in both states. |
| `[locale]/not-found.tsx`, `error.tsx` | Wrap themselves. |
| `src/frames.test.ts` (new) | C10. |
| `test-support/navigation.ts` (new), `businesses.tsx` | The shared `next/navigation` fixture; `expectHeaderFrame` (one header, with the switch in it, before `<main>`, no `<nav>`). |
| `tests/e2e/journey.spec.ts` | C11: the sidebar's link, the list with the new business, the create page's link. |
| `messages/*.json`, `messages.test.ts` | The four approved strings, pinned. |
| `apps/web/README.md`, `docs/design/README.md`, `docs/process/testing.md` | "The frame of a page"; the two frames built so far; what the journey covers. |

### Evidence per criterion

Real stack: `next start` of the branch on :3073, of the base `f32f665` on :3173 (a scratch worktree, since removed), one API on
:8073, headless Chromium through the repo's Playwright, scripts in the scratchpad (not committed). Files are in `tasks/evidence/T073/`.

- **C1** `app-sidebar.test.tsx`, `he` and `en`: the landmark, the order, `<bdi>`, the label and not the code, exactly three links, none of the design's other labels.
- **C2** `c2-c9-browser.txt`. 1280 x 800: `he` sidebar width 232, left 1048, right 1280 = client width, end border 1 px `rgb(44, 48, 47)` (the border token),
  `main` 32 to 1016; `en` left 0, right 232, `main` 264 to 1248. Height 800 = the viewport. Also 232 at 768 px and full width at 767 px.
- **C3** 390 and 375 px, both locales: sidebar full width, 0 to 351 px, border at the bottom only; `scrollWidth` = `clientWidth`; no button in it; the `h1` is at 391 to 423 px. (Numbers after the fix pass; 18 px lower than before UX-1.)
- **C4** `c4-measurements.txt`: 11 pages x 2 locales x 2 widths = 44 rows. `header` is equal in all. `main` is equal in 40, and those 40 full-page screenshots are **byte-identical**
  to the base's. The four create-page rows differ only in the height of `main`, by 35.5 px (the new line). One `header` on each; none on the dashboard (C2).
- **C5** `c5-statuses.txt`: 56 curl rows, all as in the table, and the same on the base. "Not yours" and "does not exist" give the same text and the same screenshot in a browser.
  One `GET /v1/businesses/<id>` in the API log per load (curl, and a browser, where links prefetch). The route list of `next build` is identical to the base's.
- **C6** Another user's business in a browser: 404 page, one header with the switch, no sidebar (`dashboard-not-found-he-1280.jpg`). `error.tsx` and `not-found.tsx`: `states.test.tsx`.
  API stopped (nothing on :8073): header, no sidebar, the name nowhere in the document, "כל העסקים", retry and sign-out (`dashboard-error-he-*.jpg`; unit: `dashboard.test.tsx`).
- **C7** `focus-dashboard-tab1..3-he-1280.jpg` ("סקירה", "כל העסקים", "English"), `focus-create-tab1..3-he-1280.jpg` ("English", "כל העסקים", the name field), each with
  `2px solid rgb(63, 185, 132)`, offset 2 px. The dashboard's content has nothing focusable today, so the fourth Tab leaves the page.
- **C8** `dashboard-found-{he,en}-{390,1280}.jpg`, `create-form-{he,en}-{390,1280}.jpg`, `dashboard-error-he-{390,1280}.jpg`.
  The dark red line I reported at the bottom of the 390 px pictures is not in the files: the ux-reviewer decoded them with three programs. It shows only in the agents' image viewer.
- **C9** A 120-letter name with no space: 8 lines in a 232 px sidebar, no sideways scroll at 390. "Dana Nails" in the Hebrew page ends at the right edge of its block (1253 = 1253).
  `dashboard-long-name-he-*.jpg`, `dashboard-latin-name-he-*.jpg`.
- **C10** `frames.test.ts`, proofs below. `route-boundaries.test.ts` is unedited and passes.
- **C11, C12** below.

**"Would it fail?"** Each change made once, the whole web suite run, then reverted:

| Change | Red |
|---|---|
| no frame in `sign-up/layout.tsx` | `frames.test.ts` › `sign-up/page.tsx` (1) |
| a second frame, in `sign-in/page.tsx` | `frames.test.ts` › `sign-in/page.tsx`, and the sign-in page's own tests (43) |
| `HeaderFrame` back in the root layout | `frames.test.ts` › "has no frame in the root layout" (1) |
| no `<bdi>` in the sidebar | `app-sidebar.test.tsx`, `dashboard.test.tsx` (6) |
| the raw category code in the sidebar | the same two files (6) |
| the sidebar in the error branch | `dashboard.test.tsx` › "never in the sidebar" and the two error-state tests (6) |
| no link on the create page | `new/page.test.tsx`, both states (4); and `make e2e E2E_ARGS=journey` fails at `waiting for getByRole('link', { name: 'כל העסקים' })` |
| no link in the dashboard's error state | `dashboard.test.tsx` (2) |

**Test data:** three users `t073-7e2620ed-{a,b,r}@example.com` and four businesses, deleted by id, businesses first: `DELETE 4`, `DELETE 3`, 0 left; the one recovery mail deleted. Servers stopped; 3073, 3074, 3173 and 8073 are free.

### Decisions and deviations from the brief

1. **Where the link sits in the dashboard's error state.** C6 says "beside its existing retry and sign-out". I read that as "as well as" and put it above the `h1`, where the create page has it: it is an inline text link, not a button, and one position is easier to find than two.
2. **The dashboard's side padding between 640 and 767 px is 24 px,** not 16: that is today's padding there (`sm:px-6`), which the brief asks to keep below `md`.
3. **Existing assertions changed.** `reset-password/page.test.tsx`: `/^<main><div data-slot="card"/` lost its `^`, because the header is now in front; `expectHeaderFrame` was added to the same test. In the layout tests the child is `<main>page body</main>` instead of `<p>`, so "the header comes before `<main>`" can be asserted. In `states.test.tsx` the global error page still gets a `null` pathname, as before.
4. `not-found.tsx` also has a unit test (the brief asks for a browser check only).

### `make verify` output

Run on `281c61d` (the last code commit is `5402c4c`; only evidence files were added after it). Stage headers and result lines, as printed:

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
Contracts: 17 kept, 0 broken.
== test ==
================== 1032 passed, 1 skipped in 89.75s (0:01:29) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  61 passed (61)
apps/web test:       Tests  1900 passed (1900)
== secrets-guard ==
== secrets ==
1:55PM INF no leaks found
== integration ==
============ 753 passed, 1 skipped, 1 warning in 254.25s (0:04:14) =============
== tenant-isolation ==
============================= 234 passed in 57.56s =============================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.25s =========================
== build ==
RESULT: pass
```

No stage printed `SKIP`. Pytest skipped two API tests, neither touched here: the LLM recording test (opt-in, `LLM_RECORD=1`; it is counted in both `test` and `llm-replay`) and one in `tests/integration/test_identity.py` that needs `JWT_SECRET`, which `make up` does not write to `.env`.

### `make e2e` output

Same commit, straight after:

```
$ make e2e
Running 20 tests using 1 worker

[WebServer] [web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub
  ✓   1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip: the API answers 503 and the form keeps everything (879ms)
  ✓   2 [chromium] › tests/e2e/journey.spec.ts:12:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (2.3s)
  ✓   3 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/) (138ms)
  ✓   4 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/en?x=1) (137ms)
  ✓   5 [chromium] › tests/e2e/keyboard.spec.ts:56:1 › keyboard: Tab order on the Hebrew 404 is the language switch, then Home (149ms)
  ✓   6 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "" (1ms)
  ✓   7 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "e2e-" (1ms)
  ✓   8 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "x@y.com" (0ms)
  ✓   9 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "e2e-recovery-ABCDEF12@example.com" (0ms)
  ✓  10 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "a@example.com" (0ms)
  ✓  11 [chromium] › tests/e2e/mailpit-guard.spec.ts:25:1 › mailpit guard: accepts the shape emailOf makes, and builds a query for that one address (0ms)
  ✓  12 [chromium] › tests/e2e/recovery.spec.ts:41:1 › recovery: forgot the password, use the emailed link, choose a new one (4.4s)
  ✓  13 [chromium] › tests/e2e/urls.spec.ts:9:1 › urls: /en//sign-in answers 308 to /en/sign-in (23ms)
  ✓  14 [chromium] › tests/e2e/urls.spec.ts:17:1 › urls: /en//sign-in ends at the English sign-in page (148ms)
  ✓  15 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a trailing space is the English 404 (141ms)
  ✓  16 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a line separator is the English 404 (130ms)
  ✓  17 [chromium] › tests/e2e/urls.spec.ts:39:1 › urls: //evil.example answers 308 to a path on this site (6ms)
  ✓  18 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: ///evil.example never redirects off this site (2ms)
  ✓  19 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: /\evil.example never redirects off this site (2ms)
  ✓  20 [chromium] › tests/e2e/urls.spec.ts:59:1 › urls: //evil.example stays on this site and ends at the Hebrew 404 (125ms)
e2e cleanup: run f1571409: removed 3 users and 1 businesses and 1 mail messages, 0 left

  20 passed (12.6s)
```

### Not done / open questions

- Nothing in scope is left out. Not run by me: a screen reader, and browsers other than Chromium.
- For T075: `HeaderFrame` is used by the static home page, so an account entry there must not read a cookie on the server.
- For T102: `aria-current="page"` is fixed on "סקירה" (D5); the comment is in `app-sidebar.tsx`.

### Fix pass

| Finding | Commit | What changed, and the proof |
|---|---|---|
| R1 | `98a66a4` | "סקירה" is a plain `<a>` with `getPathname`: a full load, so the layout runs again. Real browser, my API stopped after the dashboard was drawn, then the click, `he` and `en`: header 1, sidebar 0, the name nowhere, one "כל העסקים" (`dashboard-overview-click-api-down-he-1280.jpg`). Business renamed in the database by id, then the click: the new name in the `h1` and in the sidebar. The same script on a build with the `Link` put back shows both of the review's failures (sidebar 1, header 0, the old name, two "כל העסקים"; `h1` new and sidebar old). All in `r1-client-navigation.txt`. |
| Q1 | `98a66a4` | The journey sets a value on `window`, clicks "סקירה" and waits for it to be gone. With the old `Link`: red, `page.waitForFunction: Timeout 10000ms exceeded` at that line. |
| Q4 | `98a66a4` | In the journey, the open dashboard at 390 x 844: the link is in the viewport, the whole `h1` is in the viewport and below the sidebar, no sideways overflow; then the viewport is put back. Red with `hidden ... md:flex` on the `<nav>` ("element(s) not found") and with `flex-col` dropped from the layout ("the title is below the sidebar"). |
| UX-1 | `a0a0e34` | "כל העסקים" is the `<nav>`'s own child after the group, so the 20 px gap separates it. Same look and order. A unit test says the group has one item (red with the link back in it). C3 again: `h1` 391 to 423 px at 390 x 844 and at 375 x 812. C7 again: same order, same rings. |
| Q2 | `2a68346` | `frames.test.ts` counts `AppShell` as a frame. The root layout of `f32f665` put back: red, "has no frame directly in [locale]". `AppShell` around `HeaderFrame` in `sign-in/layout.tsx` is one file, so that test stays green; Q3's test goes red on it. |
| Q3 | `2a68346` | `header-frame.test.tsx` renders the four one-line layouts, `he` and `en`, with `expectHeaderFrame` and the page inside once. Red for each of the review's three changes (`{null}`, the frame twice, the dead branch). |
| Q6, first part | `2a68346` | The same root check covers `[locale]/template.tsx`. A framed one: red. |

Docs and evidence: `6820261`, `d51c945`. Retaken: `c2-c9-browser.txt` and every `dashboard-found`, `dashboard-long-name`, `dashboard-latin-name` and `focus-dashboard` picture. The create page, error and 404 pictures came out byte-identical.
C4 and C5 were not run again: the fix pass changes only the sidebar, which is on none of C4's pages, and no layout, page or check.

**The other client-side ways onto a dashboard** (`r1-client-navigation.txt`; none shows the error inside the sidebar, and the sidebar and the `h1` always name the same business):

| Step, after the page was drawn | API stopped | Business renamed |
|---|---|---|
| From the list, click the business (also when that dashboard was open before in the tab) | header frame with the error, no sidebar | the new name in both places |
| Language switch on the dashboard | header frame with the error, no sidebar | the new name in both places |
| Browser Back to the dashboard (from the list, and after the language switch) | the dashboard as it was drawn: sidebar and page, no error | the dashboard as it was drawn: the old name in both places |

Back shows the browser's copy of the page without asking the server, which is Next's normal behaviour; it is consistent with itself, and I built nothing for it.

**Test data:** two users `t073-896a29d9-{a,b}@example.com` and four businesses, deleted by id: `DELETE 4`, `DELETE 2`, 0 left. 3073 and 8073 are free.

**`make verify` and `make e2e`** on `d51c945` (last code commit `2a68346`; docs and evidence only after it). Stage headers and result lines, as printed:

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
Contracts: 17 kept, 0 broken.
== test ==
================== 1032 passed, 1 skipped in 83.63s (0:01:23) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  61 passed (61)
apps/web test:       Tests  1910 passed (1910)
== secrets-guard ==
== secrets ==
2:15PM INF no leaks found
== integration ==
============ 753 passed, 1 skipped, 1 warning in 246.35s (0:04:06) =============
== tenant-isolation ==
============================= 234 passed in 56.09s =============================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.21s =========================
== build ==
RESULT: pass

$ make e2e
Running 20 tests using 1 worker

[WebServer] [web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub
  ✓   1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip: the API answers 503 and the form keeps everything (1.1s)
  ✓   2 [chromium] › tests/e2e/journey.spec.ts:12:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (1.5s)
  ✓   3 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/) (135ms)
  ✓   4 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/en?x=1) (138ms)
  ✓   5 [chromium] › tests/e2e/keyboard.spec.ts:56:1 › keyboard: Tab order on the Hebrew 404 is the language switch, then Home (138ms)
  ✓   6 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "" (1ms)
  ✓   7 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "e2e-" (0ms)
  ✓   8 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "x@y.com" (0ms)
  ✓   9 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "e2e-recovery-ABCDEF12@example.com" (1ms)
  ✓  10 [chromium] › tests/e2e/mailpit-guard.spec.ts:17:3 › mailpit guard: refuses "a@example.com" (1ms)
  ✓  11 [chromium] › tests/e2e/mailpit-guard.spec.ts:25:1 › mailpit guard: accepts the shape emailOf makes, and builds a query for that one address (0ms)
  ✓  12 [chromium] › tests/e2e/recovery.spec.ts:41:1 › recovery: forgot the password, use the emailed link, choose a new one (4.0s)
  ✓  13 [chromium] › tests/e2e/urls.spec.ts:9:1 › urls: /en//sign-in answers 308 to /en/sign-in (30ms)
  ✓  14 [chromium] › tests/e2e/urls.spec.ts:17:1 › urls: /en//sign-in ends at the English sign-in page (139ms)
  ✓  15 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a trailing space is the English 404 (110ms)
  ✓  16 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a line separator is the English 404 (110ms)
  ✓  17 [chromium] › tests/e2e/urls.spec.ts:39:1 › urls: //evil.example answers 308 to a path on this site (3ms)
  ✓  18 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: ///evil.example never redirects off this site (2ms)
  ✓  19 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: /\evil.example never redirects off this site (2ms)
  ✓  20 [chromium] › tests/e2e/urls.spec.ts:59:1 › urls: //evil.example stays on this site and ends at the Hebrew 404 (114ms)
e2e cleanup: run b2bc5269: removed 3 users and 1 businesses and 1 mail messages, 0 left

  20 passed (10.3s)
```

No stage printed `SKIP`; the skipped API tests are the two named above.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, UI/UX, QA), each with its own table and verdict. The orchestrator
fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `components/app-sidebar.tsx:46` (the "סקירה" `Link`), with `businesses/[id]/layout.tsx` and `page.tsx:30` | "סקירה" is a client-side link to the page it is on. Next then fetches only the page; the `[id]` layout is not run again. So the sidebar stays as first drawn while the page gets a new answer. Two wrong results: **(a)** the API is down at that moment: the error state shows **inside the sidebar**, with the business named, no header, and "כל העסקים" twice. C6 says header frame, no name, and the comments in the layout ("only from this request's `ok` answer") and in `BusinessLoadError` ("with no business there is no sidebar") say it cannot happen. **(b)** the business was renamed: the `h1` has the new name, the sidebar the old one. Before this task the dashboard had no link to itself. Suggested fix: make it a plain `<a>` with `getPathname`, as the error state's retry link already is "so every check runs again", and test it (a browser test is the only one that sees (a)). | Own build of `07e0165`, real Auth, a stub API on a free port. Open the dashboard, make the API answer 503, click "סקירה": `h1` "סקירה", the alert, `nav` 1, `header` 0, the old name in the `nav`, links "סקירה, כל העסקים, English, כל העסקים, נסו שוב". Reload: `nav` 0, `header` 1 (correct). With a changed name instead of the 503: `h1` "סקירה · NEW NAME", `nav` "OLD NAME". C6 was measured with a full load only. | fixed in 98a66a4 |
| R2 | note | `businesses/[id]/layout.tsx`, for T102 | The same holds for every later link between pages under `[id]/`: the layout does not run again, so the sidebar keeps its first name and a page's own error state lands inside the sidebar. A plain anchor fixes R1 today; T102 has to decide this when there is a second page (and then the README line "a page under `[id]/` adds nothing" needs the error state's answer too). | As R1. | not fixed here: proposed for T102's row |

Checked, nothing found:

- **Order of checks.** In `account/`, `(list)/`, `[id]/layout.tsx`, `new/page.tsx` and `reset-password/page.tsx` the diff changes only what is returned: locale, id, session, API, in the same
  order and with the same conditions. No new `await`, `<Suspense>` or `loading.tsx`. `route-boundaries.test.ts` is unedited.
- **Unhappy paths in a browser** (same build): access lost and then "סקירה" clicked gives the 404 page in the header frame, no sidebar. One `GET /v1/businesses/<id>` per load with the sidebar's links
  prefetched and hovered. No console or hydration error.
- **Home stays static:** my own `next build` lists `/he` and `/en` as prerendered and the rest as dynamic.
- **Tests:** 1900 pass. Four more mutations than the build log's, in a scratch copy, all red: no frame on the Auth-down state of `account/` and of `(list)/`, none in `error.tsx`, no id check in the `[id]` layout.
  The one loosened assertion (`reset-password/page.test.tsx`, the `^`) is replaced by `expectHeaderFrame`.
- **Invariants, scope:** 2 and 14 hold (the name is React text in `<bdi>`, every string is from the catalogues, the four match the approved copy). Every changed file is on the brief's list; no dependency, env var, API or migration change.

Not run by me: `make verify`, `make e2e` (shared `.next`). Test user deleted, my servers stopped.

Verdict: changes needed (R1).

### UI/UX — `ux-reviewer`

Looked at the running app on `07e0165` (production build on :3073; a second server of the same build with its API address dead,
for the error state), headless Chromium, `he` and `en`, at 320, 375, 390, 640, 767, 768, 1024, 1280 and 1440 px, beside a render of `Overview.dc.html`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| UX-1 | minor | Dashboard sidebar, `components/app-sidebar.tsx:42-74` | "כל העסקים" sits inside the group "תפעול יומי": same box, 2 px under "סקירה", under the same label. Leaving this business is not one of its daily operations. The brief gives the group one item, and `docs/design/README.md` ("Layout") says the group has "סקירה" only. When "שיחות" joins the group, the link ends up between two groups with nothing to set it apart. Moving the link out of the group's `div`, so the sidebar's own 20 px gap separates it, is enough: no new copy or rule. It moves the phone's `h1` down by about 18 px, which still meets C3. | `/businesses/<id>`, any width: the label, "סקירה" and "כל העסקים" read as one list of two. | fixed in a0a0e34 |
| UX-2 | note | Dashboard below `md`, `components/app-sidebar.tsx:28`, `businesses/[id]/layout.tsx:48` | The stacked sidebar's side padding is 14 px and the page's is 16 px (24 px from 640), so the edges of the business block and of the card below it miss by 2 px on a phone and by 10 px at 640 to 767. Both values are the brief's; the design has the same kind of step. No change needed. | 375 px: business block 14 to 361, card 16 to 359. | no change (the brief's values) |
| UX-3 | note, for T075 | Create page, `components/all-businesses-link.tsx` | The new link drops a half-filled form without a word, as the language switch does (T072 UX-9); Back then shows an empty form. Three short fields, so not worth a dialog now. T075 should cover both links if it solves one. | `/businesses/new`: type a name, tap "כל העסקים", go Back: the name is empty. | not fixed here: proposed for T075 |
| UX-4 | note, for T102 | Dashboard on a phone | The stacked sidebar takes 333 px before the page's title. That is fine with two links: at 375 x 667 the title and almost all of the card show. Each 40 px item a later task adds pushes every page of the business down by 42 px, and the design's full list would fill the first screen. The task that adds the second page should decide how the sidebar collapses. | 375 x 667. | not fixed here: proposed for T102's row |

**The two questions**

- **The link above the `h1` in the dashboard's error state (deviation 1): right place, keep it.** It is the same spot as on the create page, so it is learned once. Retry and sign-out
  stay a pair of actions on the problem, and the link is a way out of the page. Tab order is switch, link, retry, sign-out. The word is 17 px tall; its measured tap area is 44 px
  and stops 4 px short of the title.
- **The dark red line at the bottom of the 390 px pictures: not on the page, and not in the files either.** In PNGs of the dashboard, the create page and the error state at 390 x 844
  the last rows are the page ground, `rgb(23, 25, 26)`, in every column. The builder's JPEGs, decoded with Chromium, ffmpeg and `sips`, are one even colour there too (about `rgb(23, 27, 30)`). The line shows
  only in the image viewer the agents use, and it shows there for my clean PNG as well. Nothing to fix.

**Checked, no finding**

- RTL and LTR: sidebar on the start side (right edge 1280 in `he`, left 0 in `en`), border on its end side, text and direction flip on the switch, which stays on the same business.
  Latin, mixed (`סטודיו Glow (תל אביב) 03-555`) and 120-letter names start at the start edge and wrap.
- Design: mark, business block, label, active item, inactive colour, 232 px and the page's padding match `Overview.dc.html`. What is missing is out of scope.
- Widths: no sideways scroll at any of the nine widths, nor with text at 200 % at 375 and 1280. 232 px at 768, full width at 767.
- Keyboard and structure: one `nav` with its name, one `main`, one `h1`; every stop has the 2 px ring, not clipped; the order is the brief's. Hover changes the inactive link's colour.
- Going between three businesses and the list by taps, and Back: the sidebar and the title always name the same business; one frame each time. No console errors.
- Home, list, account, 404: one header, no sidebar, look as before. I did not rebuild the base; for "identical" I rely on `c4-measurements.txt`.
- Not checked: a screen reader, and browsers other than Chromium.

Test data: one user `t073-ux-1f23ce5c-a@example.com` with four businesses, deleted by id, 0 left. Servers on 3073, 3074 and 8073 stopped.

Verdict: ready. 0 blockers, 0 majors, 1 minor (UX-1, a small move worth making in the fix pass), 3 notes.

### QA — `qa-reviewer`

"Green" below means: the change made in a throwaway checkout of `07e0165`, the whole web suite run, 1900 of 1900 still passed.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `businesses/[id]/dashboard.test.tsx` "the error state is in the header frame, never in the sidebar"; `journey.spec.ts` | The test side of the code reviewer's R1. C6 is tested by calling the layout alone, and measured with full page loads only. The other path, the page answering `error` under a layout that answered `ok` (`page.tsx:30`), has no test, and nothing clicks "סקירה". No static-markup test can see it: `Link` and `<a>` render the same HTML. If R1 is fixed with a plain anchor, pin it in the journey: on the dashboard set a value on `window`, click "סקירה", and wait for it to be gone (a full load happened). No failing API is needed. | R1's steps. I read the code for this and did not run it in a browser. | fixed in 98a66a4 |
| Q2 | minor | `src/frames.test.ts:16` (`isFrame`), `:52` | The guard knows two names, and the header is drawn by a third, `AppShell`. Put back the root layout **exactly as it was before this task** (a bad merge would do that) and every page has two headers, the dashboard a header and a sidebar: green. `AppShell` around `HeaderFrame` in `sign-in/layout.tsx`: green. The build log's proof used `HeaderFrame` in the root, not the old code. By reading, `keyboard.spec.ts` would fail on the root case (two `a[hreflang]`), by luck and not by name. Fix: count `AppShell` as a frame too. | `git show f32f665:"apps/web/src/app/[locale]/layout.tsx"` over the file, then `vitest run`. | fixed in 2a68346 |
| Q3 | minor | `(shell)/`, `sign-in/`, `sign-up/`, `forgot-password/` `layout.tsx` | `frames.test.ts` reads source and leaves "which branch has the frame" to "that file's own tests". These four new files have none; every other framed file has. Green: `{null}` instead of `{children}` in `sign-up` (a blank page; the journey would catch that one), the frame twice in `sign-in`, the frame only in a dead branch in `forgot-password` (no header; no e2e step looks for one). Fix: one `it.each` over the four that renders each around `<main>` and calls `expectHeaderFrame`, plus the child's text. | The three changes above. | fixed in 2a68346 |
| Q4 | minor | `app-sidebar.test.tsx` "… and stacked with a bottom border below"; `dashboard.test.tsx` (layout) | C3 (phone) rests on one manual measurement. The test named "stacked below" checks only the border classes. Green: `hidden … md:flex` on the `<nav>` (no way back to the list on a phone, which is this task's goal), and `flex-col` dropped from the layout (sidebar and page side by side at 390 px). The e2e runs only at 1280 x 720. Fix: in the journey, set 390 x 844 on the dashboard and assert that the "כל העסקים" link is visible, the `h1` is in the viewport and below the `nav`, and `scrollWidth` equals `clientWidth`. | The two changes above. | fixed in 98a66a4 |
| Q5 | minor | `src/route-boundaries.test.ts` (unedited, as C10 asks); C5 | The 307s and the "not yours" 404 have no automated status check: C5 is a one-time curl, and the source test can be walked around. Green: a `<Suspense>` around `{children}` in a new `businesses/template.tsx` or `[locale]/template.tsx`, `<React.Suspense>` in the root layout, and a Suspense inside a component that the root layout wraps around the page. By that file's own account each is a boundary above the decision, so a 200; I ran no server to confirm it. **Not this task:** T093 has the real checks. Ask: do T093 before T075 and T102 touch the frames, and add to its row `/account` and `/reset-password` signed out, `/businesses/not-a-uuid`, and one `/en` row. | The four changes above. | not fixed here: proposed for T093's row |
| Q6 | note | `src/frames.test.ts:21,25` | Smaller ways past it, all green: a `template.tsx` directly in `[locale]` with a frame (the chain stops below that folder); a `page.jsx` (only `page.tsx` is read); an `error.tsx` in `businesses/new/`, which would show without a header because that page frames itself. A frame inside a page's component is also not seen by this test. None exists today. The first is one more line in the test. | As written. | first part fixed in 2a68346; the rest left, none exists today |
| Q7 | note | `(shell)/layout.tsx`; for T075 | "Home must stay static" has no test. `await cookies()` in the home layout: green, and `next build` would only change a letter in its list. Checked by hand in C5 and by the code reviewer. T075 should bring a check with its account entry. | As written. | not fixed here: proposed for T075 |

**Can `frames.test.ts` be fooled?** Yes, see Q2, Q3 and Q6. It does what C10 literally asks, and it catches the likely mistake: a new `page.tsx` with no frame, or with a second `HeaderFrame` or `AppSidebar`.

**Would each criterion's test go red?**

| Criterion | Proof | Goes red? |
|---|---|---|
| C1 | component test, `he` and `en` | Yes. Mine: no switch; "סקירה" to another page. The build log's: no `<bdi>`, raw code |
| C2, C7, C8, C9 | manual, numbers and screenshots committed | No automated geometry or Tab order on the new pages. DOM order, 232 px, `<bdi>` and wrapping are pinned by class or order (nav after the content: red). `min-h-dvh` off the body: green |
| C3 | manual | No: Q4 |
| C4 | manual, 44 rows against the base, 40 byte-identical | A before-and-after comparison; right as a one-time check. `expectHeaderFrame` keeps the header, except on the four pages of Q3 |
| C5 | manual curl, 56 rows, plus unit tests and the source test | The decisions do: `not_found` drawn as an error, the layout not asking the API, the session check not awaited are all red. The real status does not: Q5 |
| C6 | unit, browser | Full load: yes. Click on "סקירה": no, Q1 |
| C10 | source test | Partly: Q2, Q3 |
| C11 | journey | Yes: the list must show this run's business, so an empty or wrong list fails. Build log: red without the create page's link. I read it and did not run it |
| C12 | `messages.test.ts` | Yes: literal text, and no extra `Sidebar` key |

More changes that went red, as they should: no frame in `not-found.tsx`, on the list's success, on `/account`'s Auth-down state, on the reset form; no switch in `HeaderFrame`; no link in the dashboard's error state; a second sidebar in the `[id]` page; a `loading.tsx` in `new/`.

Also checked: the changed assertions are not weaker (the dropped `^` in the reset test is replaced by `expectHeaderFrame`); `withNavigation` fakes two hooks only, so the redirect and not-found errors are Next's own; the new test files are collected by `make verify` (61 files); the journey adds no user, no sleep and no assumption of an empty database; the two skipped API tests are named and unrelated.

Not run by me: `make verify`, `make e2e`, any server or browser. The throwaway checkout is removed.

Verdict: changes needed (Q1, together with R1). Q2, Q3 and Q4 are a few lines each and belong in the same fix pass. Q5 goes to T093, Q7 to T075.

---

## Verification — written by `verifier`

Verified on `18b86c2` (last code commit `2a68346`; only docs and evidence after it), with my own scripts, not the builder's.
Real stack: `next start` of the branch on :3073, my own build of the base `f32f665` on :3173, one API on :8073, headless Chromium.
Files are in `tasks/evidence/T073/`, all starting `verify-`. `browser` = `verify-browser.txt`, `c4-c5` = `verify-c4-c5.txt`.

**Result: C1 to C12 pass. 0 failed.** Parts checked only by a unit test are named under "Not seen on the running app".

| # | Result | What I ran | What came out |
|---|---|---|---|
| C1 | pass | The sidebar read from the browser, `he` and `en` (`browser`, "C1"); `app-sidebar.test.tsx` | `he`: label "ניווט ראשי"; AI Business OS, מספרת אימות (in `bdi`), מספרת גברים, תפעול יומי, סקירה, כל העסקים, English. Three links: the dashboard (`aria-current="page"`), `/businesses`, the switch. `en` the same with `/en/…`. No console error |
| C2 | pass | `getBoundingClientRect()` at 1280 x 800 ("C2") | `he`: sidebar width 232, right 1280 = client width, height 800 = the viewport; end border 1 px `rgb(44, 48, 47)` = the border token; `main` 32 to 1016, so no overlap. `en`: left 0, right 232, `main` 264 to 1248 |
| C3 | pass | 390 x 844 and 375 x 812, both locales, after "כל העסקים" moved ("C3") | Sidebar 0 to 390 (375), height 351, border only at the bottom; `scrollWidth` = `clientWidth`; 0 buttons in it; `h1` at 391 to 423 px, visible without scrolling |
| C4 | pass | 11 pages x 2 locales x 2 widths, base and branch (`c4-c5`) | `rows 44, not as expected 0, pixel-identical 40`. One `header` on every page. The other 4 are the create page: `main` 35.5 px taller. With the link's `<p>` removed in the browser all 44 elements there have the base's boxes, and 8 to 42 pixels differ by 1 of 255 (rounding) |
| C5 | pass | curl, 28 addresses signed out and signed in, base and branch (`c4-c5`) | All 56 answers are the table's, `/en` locations included; `diff` with the base is empty. One `GET /v1/businesses/<own>` in the API log per curl and per browser load, both locales. The route lists of the two builds are identical; `/he` and `/en` are still prerendered |
| C6 | pass | Browser: another user's business and a random id; then my API really stopped ("C6", "C6/R1") | 404: header 1, sidebar 0, the switch in the header, the other business not named; same text and same pixels for both ids. API down (full load): header 1, sidebar 0, the name nowhere in the document, "כל העסקים", "נסו שוב", "התנתקות" |
| C6, R1 | pass | The dashboard drawn, the API stopped (`ECONNREFUSED`), then "סקירה" clicked; `he` and `en`, 1280 and 390 | See the lines below |
| C7 | pass | Tab, `he`, 1280 ("C7"; `verify-focus-he-1280.jpg`) | Dashboard: סקירה, כל העסקים, English, then out of the page (its content has nothing to focus). Create page: English, כל העסקים, the name field. Every stop `2px solid rgb(63, 185, 132) offset 2px`. Tab, Tab, Enter on the dashboard opens `/businesses` |
| C8 | pass | `verify-screens-desktop.jpg`, `verify-screens-phone.jpg`; I looked at each | Dashboard and create page `he` and `en`, error state `he`, all at 1280 and 390. Right to left and left to right are correct, nothing is cut |
| C9 | pass | A 120-letter name with no space, and "Maya Beauty Lab", `he` and `en` ("C9") | Sidebar 232 px at 1280; sideways overflow 0 at 1280 and 390. The Latin name in the Hebrew page ends at 1253, the right edge of its block (1253) |
| C10 | pass | `frames.test.ts`, `route-boundaries.test.ts` and 8 more files: 257 passed; then three changes in a scratch checkout | No frame in `sign-up/`: red, `sign-up/page.tsx`. A second one in `sign-in/`: red, `sign-in/page.tsx`. The base's root layout put back: red, "has no frame directly in [locale]…". `git diff f32f665 -- …/route-boundaries.test.ts` is empty |
| C11 | pass | `make e2e`, below | `journey` passes; cleanup `0 left` |
| C12 | pass | `make verify`, below; `git diff f32f665 -- apps/web/messages`; `git diff --name-only origin/main...HEAD` (`origin/main` = `f32f665`) | The four keys have exactly the approved text in both files. `design-rules.test.ts` and `physical-classes.test.ts` are in the web suite that passed. Every changed file is on the brief's list |

R1, from `verify-browser.txt` (whole lines; 390 px gives the same two):

```
API stopped: ECONNREFUSED
clicked Overview he 1280 {"path":"/businesses/<own>","header":1,"nav":0,"h1":"סקירה","alert":"לא הצלחנו לטעון את פרטי העסק.","nameInDocument":false,"links":["English","כל העסקים","נסו שוב","התנתקות"],"fullLoad":true}
clicked Overview en 1280 {"path":"/en/businesses/<own>","header":1,"nav":0,"h1":"Overview","alert":"We couldn't load this business.","nameInDocument":false,"links":["עברית","All businesses","Try again","Sign out"],"fullLoad":true}
API back, retry   {"path":"/businesses/<own>","header":0,"nav":1,"h1":"סקירה · מספרת אימות","nameInDocument":true,"links":["סקירה","כל העסקים","English"],"fullLoad":true}
```

**Things the brief does not list** (`verify-browser.txt`, "Extra"; all behaved well)

- On a phone: the language switch stays on the same business; then the list, another business, Back, the first one. The sidebar and the title named the same business each time.
- The session ends while the dashboard is open: "סקירה" goes to `/sign-in?next=%2Fbusinesses%2F<own>` and "כל העסקים" to `/sign-in?next=%2Fbusinesses`, each with one header and no sidebar.
- The business is renamed elsewhere, then "סקירה" is clicked: the new name is in the sidebar and in the title.

**`make verify`** on `18b86c2`, clean tree:

```
$ grep -E '^== [a-z-]+ ==$|^RESULT|[0-9] passed|^SKIP' verify.log
== doctor ==
== lint ==
== typecheck ==
== imports ==
== test ==
================== 1032 passed, 1 skipped in 85.42s (0:01:25) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  61 passed (61)
apps/web test:       Tests  1910 passed (1910)
== secrets-guard ==
== secrets ==
== integration ==
============ 753 passed, 1 skipped, 1 warning in 244.26s (0:04:04) =============
== tenant-isolation ==
============================= 234 passed in 55.89s =============================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.22s =========================
== build ==
RESULT: pass
```

No stage is a `SKIP`. The `SKIPPED` line is one pytest case (the opt-in recording test), and one integration test was skipped too.

**`make e2e`** on the same commit, after it:

```
$ grep -E '^Running|journey|recovery:|cleanup|[0-9] (passed|failed)|^exit' e2e.log
Running 20 tests using 1 worker
  ✓   2 [chromium] › tests/e2e/journey.spec.ts:12:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (1.5s)
  ✓  12 [chromium] › tests/e2e/recovery.spec.ts:41:1 › recovery: forgot the password, use the emailed link, choose a new one (4.1s)
e2e cleanup: run 172ed2c2: removed 3 users and 1 businesses and 1 mail messages, 0 left
  20 passed (10.2s)
exit 0
```

**Not seen on the running app**

- `[locale]/error.tsx`: unit test only (the brief asks for that).
- The Auth-down states of the create page, the reset page, the account and the list: unit tests only. Auth is in the shared stack, so I did not stop it.
- A screen reader, and browsers other than Chromium.

**Test data:** users `t073-vf-25408e63-{a,b,r}@example.com` and their four businesses, deleted by id, businesses first (4, then 3; 0 left), and two recovery mails (0 left).
My servers on 3073, 3173 and 8073 are stopped, the scratch checkout is removed; 3000 and 8010 were not touched.

Definition-of-done lines not met:

- "Pull request merged with green CI …; board row moved to `done`; task file has its Outcome section": not yet, it is the orchestrator's step.
- "minor findings are fixed or turned into board rows": Q5 (T093), the rest of Q6 and the notes R2, UX-3, UX-4 and Q7 are marked "proposed for" a row; I did not see them on the board. Also the orchestrator's.

Every other line for "every task" and `ui` is met. The dashboard has no loading state of its own, on purpose (a boundary there would turn its 404 into a 200); it had none before.

---

## Outcome — written by the orchestrator

*Drafted by the task session, settled by the orchestrator on 2026-12-02.*

- Merged as: pull request #83, squash commit e9e2a8b
- Orchestrator's checks: read the code diff and the fix for each finding (R1, Q1 fixed; minors fixed or on a row). GitGuardian fails on #83 for incidents
  42549701 to 42549704, which are T092's test values already on `main` (random passwords and a message key; they came in with the merge commit 239744a),
  not this task's lines; it is not a required check.
- Follow-up tasks created: no new row. Added to open rows (T093 stays after T075: T075's A9 checks the same statuses by hand):
  - **T093** (Q5): also check the real status of `/account` and `/reset-password` signed out, `/businesses/not-a-uuid`, and one `/en` address.
    The QA reviewer asks for T093 before T075 and T102 change the frames, because a boundary above a page can get past `route-boundaries.test.ts`.
    T075 is already running, so that order is the orchestrator's call.
  - **T075** (UX-3, Q7): the create page's "כל העסקים" link drops a half-filled form, as the language switch does, so one solution should cover both.
    **Settled: not added.** T075's brief accepts that a link away from the form drops it; only the language switch keeps it.
    `HeaderFrame` is on the static home page: an account entry there must not read a cookie on the server, and nothing tests that home stays static.
    `AllBusinessesLink` is ready for `/account`.
  - **T102** (R2, UX-4, D5): a client-side link between two pages under `[id]/` does not run the layout again, so the sidebar can show an old name and a page's
    error state would appear inside it. T102 also computes `aria-current`, and decides how the sidebar collapses on a phone when items are added (351 px tall today).
- Proposed handoff line: T073 done: a business's dashboard has the sidebar (product, business, "סקירה", "כל העסקים", language switch); the create page and the
  dashboard's error state have the "כל העסקים" link. A new page must put `HeaderFrame` or `AppSidebar` around itself (`frames.test.ts`).
- Docs, rules or skills changed because of what we learned: `apps/web/README.md` "The frame of a page" (the frame rule, and why "סקירה" is a plain anchor),
  `docs/design/README.md` "Layout", `docs/process/testing.md`. No ADR: nothing here is expensive to reverse.
