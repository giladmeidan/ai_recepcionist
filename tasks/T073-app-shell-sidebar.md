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
`281c61d` is the evidence; nothing after it changes code.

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
- **C3** 390 and 375 px, both locales: sidebar full width, 0 to 333 px, border at the bottom only; `scrollWidth` = `clientWidth`; no button in it; the `h1` is at 373 to 405 px.
- **C4** `c4-measurements.txt`: 11 pages x 2 locales x 2 widths = 44 rows. `header` is equal in all. `main` is equal in 40, and those 40 full-page screenshots are **byte-identical**
  to the base's. The four create-page rows differ only in the height of `main`, by 35.5 px (the new line). One `header` on each; none on the dashboard (C2).
- **C5** `c5-statuses.txt`: 56 curl rows, all as in the table, and the same on the base. "Not yours" and "does not exist" give the same text and the same screenshot in a browser.
  One `GET /v1/businesses/<id>` in the API log per load (curl, and a browser, where links prefetch). The route list of `next build` is identical to the base's.
- **C6** Another user's business in a browser: 404 page, one header with the switch, no sidebar (`dashboard-not-found-he-1280.jpg`). `error.tsx` and `not-found.tsx`: `states.test.tsx`.
  API stopped (nothing on :8073): header, no sidebar, the name nowhere in the document, "כל העסקים", retry and sign-out (`dashboard-error-he-*.jpg`; unit: `dashboard.test.tsx`).
- **C7** `focus-dashboard-tab1..3-he-1280.jpg` ("סקירה", "כל העסקים", "English"), `focus-create-tab1..3-he-1280.jpg` ("English", "כל העסקים", the name field), each with
  `2px solid rgb(63, 185, 132)`, offset 2 px. The dashboard's content has nothing focusable today, so the fourth Tab leaves the page.
- **C8** `dashboard-found-{he,en}-{390,1280}.jpg`, `create-form-{he,en}-{390,1280}.jpg`, `dashboard-error-he-{390,1280}.jpg`. (The dark red line in the last four pixel
  rows of the 390 x 844 pictures is most likely the JPEG encoder: in a PNG of the home page at the same size those rows are the page ground, `rgb(23, 25, 26)`. I did not repeat the PNG check on each page.)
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

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, UI/UX, QA), each with its own table and verdict. The orchestrator
fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
