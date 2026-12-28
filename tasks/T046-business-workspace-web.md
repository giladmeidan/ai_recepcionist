---
id: T046
title: Business workspace web, part A: the businesses list and the read-only dashboard
group: phase-0
track:
tags: ui, security
depends: T008 (done: `POST/GET /v1/businesses`, `GET /v1/businesses/{id}`), T028 (done: `requireUser`, `next`), T031 (done: sign-up), T063 (done: dark tokens, `Button`/`Input`/`Label`, `auth-card.tsx`)
touches:
status: done
lane:
branch: task/T046-business-workspace-web
pr: 68
done: 2026-12-01
waits:
spend:
---
# T046 — Business workspace web: businesses list, create-business page, dashboard, app-shell sidebar and a shared `Card`

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` `security` |
| Depends on | T008 (done: `POST/GET /v1/businesses`, `GET /v1/businesses/{id}`), T028 (done: `requireUser`, `next`), T031 (done: sign-up), T063 (done: dark tokens, `Button`/`Input`/`Label`, `auth-card.tsx`) |
| Branch | `task/T046-business-workspace-web` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row (with the T063 note folded in) is too big for one builder session (workflow.md
"Sizing and slicing": about 400 changed lines, not counting generated files and fixtures).
Estimate, from the existing code patterns (`account/`, `sign-in-form.tsx`, `actions.ts`, `api/me.ts`):

| Part | What | Code lines (estimate) | Tests (estimate) |
|---|---|---|---|
| **A** | Shared `Card` in `packages/ui`, `auth-card.tsx` onto it, sign-in's default landing `/businesses` (W-Q2), API client for list and get, the businesses list page (empty, list, loading, error), the dashboard page (found, not-found, error), messages | about 350 (+ about 70 lines of messages) | about 350 |
| **B** | The create-business page: form (name, time zone, category), server action with the input checks, create call, error mapping, pending, the list's "create" call to action, messages | about 330 (+ about 40 lines of messages) | about 300 |
| **C** | The app-shell sidebar on the dashboard, and moving the header out of the root layout so the dashboard can have the sidebar instead, messages | about 200 (+ about 15 lines of messages) | about 150 |

Together that is about 880 lines of code and 800 of tests, over twice the limit.

**Recommended:** three rows, built one after the other (all three are `apps/web`):

- **T046 = Part A.** Draft criteria A1–A18 below.
- **New row (Part B), "Create-business page"**, `ui` `security`, depends on T046. Criteria B1–B12.
  T013 depends on it (the e2e journey creates a business).
- **New row (Part C), "App-shell sidebar"**, `ui`, depends on T046. Criteria C1–C9. It does not
  block T013 (the exit criterion is "sees the dashboard", not the sidebar). It touches only
  `apps/web`, so it may run in parallel with T013 (`tests/e2e`), but an e2e selector that reads the
  header on the dashboard would need a change when C lands; build C before T013 if you prefer one
  e2e pass.

Each part is a vertical slice that leaves `main` working: after A, a signed-in owner lands on
`/businesses`, sees their businesses (made through the API) and opens a dashboard; after B, they can
create one from the page; after C, the dashboard sits in the design's shell.

**If the orchestrator keeps one row,** this brief stands as written and the builder builds A, B
and C in that order, with one `make verify` and one pull request; expect about 880 lines of code.
**If the split is accepted,** the builder of this task builds Part A only, and the orchestrator
copies the Part B and Part C sections (scope, criteria, files, tests, copy rows) into the new task
files. The orchestrator records the choice under "Owner approval" before the build starts.

Everything below is written per part so that either choice works.

### Goal

A signed-in salon owner lands on their businesses page, creates a business with a name, an explicit
time zone and a category, and sees that business's dashboard, in Hebrew right-to-left by default
and in English, on a phone and a desktop. Another user who opens that dashboard's URL gets the same
not-found page as for an id that does not exist. This is the screen half of the Phase 0 exit
criterion "the owner signs up, creates a business and sees the dashboard in Hebrew, right-to-left"
(T008 built the API half; T013 automates it) and the web side of product plan WS-2 (create and
switch between workspaces) and WS-4 (name, category, time zone only).

### Owner decisions this brief builds on (do not re-ask)

- Category codes (T008, owner 2026-11-28): `hair_salon`, `barbershop`, `nail_studio`,
  `beauty_salon`, `other`; required, no default. Owner's English names: "Hair salon", "Barbershop",
  "Nail studio", "Beauty / cosmetics", plus "Other".
- **W-Q1** (2026-12-01): the time-zone field preselects `Asia/Jerusalem`; the owner still sees it
  and can change it.
- **W-Q2** (2026-12-01): sign-in with no `next` lands on `/businesses` (the empty state or the list).
- **W-Q3** (2026-12-01): "the drafted Hebrew wording is approved as written, including the five
  category labels". **No Hebrew text existed when this was answered** (T008 listed key names only).
  The wording is drafted in "Copy for the owner" below; the build proceeds with it, and the owner
  confirms it from the screenshots (Open question 3).
- No idempotency key on create (T008 Q3): the button is disabled while pending.

### API facts the web must match (read from the code on `main`, 352df20)

- `GET /v1/businesses` → 200 `{"businesses": [BusinessView, ...]}` ordered by `created_at`, then
  `id`; 401; 503.
- `GET /v1/businesses/{business_id}` → 200 `BusinessView`; 404 `not_found` for another user's
  business and for a UUID that does not exist (same body apart from `request_id`); 422 for a
  malformed id; 401; 503.
- `POST /v1/businesses` → 201 `BusinessView`; 422 `validation_error` with `details[].loc` such as
  `["body", "name"]`, `["body", "time_zone"]`, `["body", "category"]` (no input echoed); 401; 503.
  Extra fields are refused (422).
- `BusinessView`: `id` (UUID), `name`, `time_zone`, `category` (the five codes), `role` (`owner`,
  `administrator`, `operator`, `viewer`), `created_at`. **No city, address or location field.**
- The API's name rule (`apps/api/src/aibos_api/modules/identity/businesses.py`, `_clean_name`):
  refuse any character in Unicode categories `Cc`, `Cs`, `Cf`, `Zl`, `Zp` (checked before trimming);
  trim; 1 to 120 characters (code points); at least one letter or digit.
- The API's time-zone rule (`_known_zone`): an exact, case-sensitive member of the `tzdata`
  package's zone list, and either `UTC` or a name with a `/`, and not `Etc/*` other than `Etc/UTC`.
- Types: `paths` and `components` from `@aibos/api-contracts` (`BusinessList`, `BusinessView`,
  `Category`, `Role`, `CreateBusinessRequest`, `ErrorEnvelope`). No change to the contract.

### In scope

**Part A — list, dashboard, `Card`, default landing**

1. **`Card` in `packages/ui`** (`src/components/card.tsx`, exported from `src/index.ts`): a `div`
   with `data-slot="card"`, the design's card (`rounded-xl` = 12 px, `border border-border`,
   `bg-card`, padding `p-5` = 20 px by default), `className` merged with `cn` so a caller's padding
   wins. No text, no subcomponents (rejected: shadcn's full `Card`/`CardHeader`/`CardTitle`/
   `CardContent` family; no screen needs them yet, and each is one class). README line in
   `packages/ui/README.md`.
2. **`auth-card.tsx` on `Card`**: it renders `<Card className="mx-auto w-full max-w-110 sm:p-8">`
   (or the equivalent) and its comment drops "T046 adds a shared `Card`". Sign-in and sign-up look
   exactly as before.
3. **Default landing** (W-Q2): `DEFAULT_NEXT_PATH` in `apps/web/src/auth/next-path.ts` becomes
   `/businesses`. It is shared, so sign-up with no `next` lands there too (Open question 2), and a
   refused `next` falls back to it. The path rules of `safeNextPath` do not change.
4. **API client** `apps/web/src/api/businesses.ts` (`server-only`), in the style of `api/me.ts`:
   `listBusinesses(token)` and `getBusiness(token, id)`, each returning a result union (never
   throwing): `ok` with the typed value, `unauthenticated` (401), `not_found` (404, get only),
   `error` (anything else: 5xx, network failure, the 8 s timeout, non-JSON, a body not in the
   contract's shape). `cache: "no-store"`, bearer token, `accept: application/json`. The shape guard
   checks every field of `BusinessView`, including that `category` and `role` are known codes and
   `id` is a UUID. A shared request helper with `me.ts` is allowed but not required; if `me.ts` is
   changed, its tests pass unchanged.
5. **Businesses list** `/[locale]/businesses` (Hebrew `/businesses`, English `/en/businesses`), in
   the existing header frame: `requireUser` on the server before the loading state streams (the
   `account/layout.tsx` pattern), then `GET /v1/businesses`. States: empty, list, loading, error (see
   criteria). Each business is a link (a `Card`-styled row) to its dashboard showing its name in
   `<bdi>`, its category label and the caller's role label. In Part A the empty state has no "create"
   button (the page arrives in Part B); if the split is rejected, it has it from the start.
6. **Dashboard** `/[locale]/businesses/[id]`, in the existing header frame (Part C moves it into the
   sidebar shell): the `id` is checked as a UUID first; then `requireUser`; then
   `GET /v1/businesses/{id}`, called once per request (layout and page share it through React
   `cache`). Shows the page title "סקירה · <name>" (design, Overview screen), and a `Card` with the
   time zone (`dir="ltr"`), the category label and the caller's role label. Not-found and error as
   in the criteria. The decision that gives 404 runs in the segment's `layout.tsx`, above any loading
   boundary (see Risks: a loading boundary turns `notFound()` into a 200).
7. **Messages** for Part A (see "Copy for the owner"), a `T046_KEYS` list in `messages.test.ts`
   like `IDENTITY_KEYS`, and `apps/web/README.md` (routes, the default landing, the API client).

**Part B — create business** (Onboarding screen, the parts that exist in the API)

8. **Page** `/[locale]/businesses/new`, header frame, `requireUser` before anything streams.
   Title (design's h1, "בואו נכיר את העסק שלכם"), then one `Card` holding the form:
   - **Name**: `Label` + `Input`, `name="name"`, `required`, `maxLength={120}`,
     `autoComplete="organization"`, `dir="auto"` (a name may be Hebrew or Latin).
   - **Time zone**: `Label` + a native `<select name="time_zone">` styled like `Input` (44 px, 8 px
     radius, page-ground fill), `dir="ltr"`, the option text is the IANA name, `Asia/Jerusalem`
     selected by default (W-Q1). The list: `Intl.supportedValuesOf("timeZone")` filtered by the
     API's policy (`UTC`, or contains `/` and is not `Etc/*` other than `Etc/UTC`), sorted, from one
     function that both the page and the action use. Localized zone names are not in scope.
   - **Category**: a `<fieldset>` with a `<legend>` and five native `<input type="radio"
     name="category">`, each with its localized label, drawn as the design's segmented toggle
     (36 px, 8 px radius, `bg-card` + `border-border`; checked: `bg-accent` soft fill and
     `border-accent-border`, the design's "selected toggle"). None checked at first (the API has no
     default). Rejected: the design's `aria-pressed` buttons, which would need client state and a
     hidden input for what a radio group does natively (arrow keys, one choice, form value); and a
     `<select>`, which does not look like the design.
   - **Submit**: `SubmitButton` with the submit and pending labels.
   - `noValidate` on the form (T028 pattern): the page's own messages show, the server checks all.
9. **Server action** `createBusinessAction` (`"use server"`, `useActionState`): `requireUser(locale,
   "/businesses/new")` first; then the same input rules as the API (above) on the trimmed name,
   the time zone against the same list, the category against the five codes; a problem returns a
   field error without calling the API. Otherwise `POST /v1/businesses` with exactly
   `{name, time_zone, category}` built from those checked values (never the raw `FormData`), then
   `redirect` to `/businesses/{id}` in the form's locale, `id` taken from a response that passed the
   shape guard. Error mapping as in the criteria. The returned state carries the typed name, the
   chosen time zone and the chosen category, so React 19's form reset after an action puts them back
   (the `defaultValue`/`defaultChecked` pattern of `sign-in-form.tsx`).
10. **API client**: `createBusiness(token, body)` in `api/businesses.ts`, results `ok`,
    `invalid` (422, with the fields named in `details[].loc[1]` among `name`, `time_zone`,
    `category`), `unauthenticated`, `unavailable` (503, network failure, timeout), `error`.
11. The list's empty state and list state get the "create a business" link to `/businesses/new`.
12. Messages for Part B, keys added to `T046_KEYS`, README.

**Part C — app-shell sidebar** (Overview screen's `<nav>`)

13. **`AppSidebar`** (`apps/web/src/components/app-sidebar.tsx`), used only on the dashboard
    (`/businesses/[id]`, when the business was found). Top to bottom:
    - the product mark (24 px emerald, `aria-hidden`) and the product name (`Header.productName`,
      `lang="en"` as in `app-shell.tsx`);
    - a business block (the design's bordered 10 px box): the business name in `<bdi>`, and under it
      in secondary text **the category label, in place of the design's city** (the API has no city;
      address belongs to `business_locations`, T101; follow-up below);
    - the group label "תפעול יומי" and one item, "סקירה", linking to this dashboard, with
      `aria-current="page"` and the design's active style (`bg-accent-faint`, weight 500, 40 px,
      8 px radius, a 16 px stroke icon is optional);
    - a link "כל העסקים" to `/businesses` (WS-2: the way to switch business);
    - the language switch (`LocaleSwitch`), at the bottom where the design has the receptionist
      status.
    Nothing else from the design's sidebar: no שיחות, סוכן הקמה, מוח עסקי, הגדרות מזכירה, חיבורים,
    סימולציה, פרסום, no "הקמה והגדרות" group, no count badge, no receptionist status, and none of
    them drawn disabled (design README).
14. **Layout**: from the `md` breakpoint (768 px) the sidebar is a 232 px column on the start side
    with `border-e`, padding 20 px × 14 px, full height; the content column beside it follows the
    Overview `main` (padding about 28/32 px). Below `md` it stacks above the content, full width,
    with its border on the block-end side; no drawer or menu button (rejected: a toggle and drawer
    need client state and focus handling for one nav item; the design's own markup wraps, it does
    not hide).
15. **Frame change**: the dashboard shows the sidebar **instead of** the top header (the sidebar
    carries the mark and name). Today `[locale]/layout.tsx` wraps every page in `AppShell`'s header,
    and a nested layout cannot remove it, so the header moves out of the root layout into the
    layouts of the pages that keep it (home `(shell)`, `account`, `sign-in`, `sign-up`, the businesses
    list, `businesses/new`) and into `[locale]/not-found.tsx` and `[locale]/error.tsx`, which render
    directly inside the root layout. Suggested: one `HeaderFrame` server component (today's
    `AppShell` + `LocaleSwitch` + the product name) used by each. Moving the pages into one route
    group with one layout is an equally valid choice; either way every existing page must look and
    answer exactly as before (criteria C3, C4). `global-not-found.tsx` and `global-error.tsx` already
    build their own frame and do not change.
16. `docs/design/README.md` "Layout" paragraph "Built so far (T063)" updated to say what the shell
    has now. Messages for Part C.

### Out of scope

- Any change to `apps/api`, `supabase/`, `packages/api-contracts`, `apps/workers`, `tests/`
  (`integration`, `tenant-isolation`, `support`, `e2e`), `apps/api/src/aibos_api/core/jobs`. No
  migration, no new route, no contract change. If one seems needed, stop and write it under Open
  questions.
- Shared root files (`Makefile`, `scripts/`, root `package.json`, lockfiles, `.env.example`): none
  needed. No new dependency in `apps/web` or `packages/ui`.
- Playwright and any e2e test (T013). Visual-regression baselines.
- From the Onboarding design: the step progress, address, website, languages, the "what happens
  now" column, "start the setup interview", "save as draft". The Onboarding header's step counter.
- From the Overview design: KPIs, Brain health, recent calls, improvement queue, the date and call
  count line, the header buttons. The dashboard shows only what `BusinessView` holds.
- Sidebar items and parts listed as left out in Part C; a city or address; a business switcher
  menu beyond the "all businesses" link; an account or sign-out entry in the sidebar or header
  (Open question 7).
- Editing, renaming, deleting a business; members and invites (WS-6, M4); localized time-zone names;
  showing `created_at`; pagination; a light theme.
- An idempotency key on create (T008 Q3). A per-user cap on businesses (T051).
- `tasks/BOARD.md`, `HANDOFF.md` (the orchestrator's).

### Acceptance criteria

"Real stack" means the shared local Supabase plus an API and a `next start` the verifier runs
itself on its own ports (T063's pattern), never stopping anything shared. "Screens" means
screenshots in `tasks/evidence/T046/`, named `<screen>-<state>-<locale>-<width>.jpg`, at 390 px and
1280 px. Users for the real stack are made with SQL as `psql -U postgres` in the db container
(HANDOFF, T028 note) with the prefix `t046-`, and deleted afterwards: their businesses first,
`delete from public.businesses where created_by in (...)` (memberships and audit rows cascade),
then the users.

**Part A**

A1. **`Card`.** `packages/ui` exports `Card`; a unit test renders it and finds `data-slot="card"`,
    `rounded-xl`, `border-border`, `bg-card`, `p-5`, the children, and that `className="p-8"` replaces
    `p-5` (not both). `pnpm --filter @aibos/ui test` passes.
A2. **No visual regression on sign-in and sign-up.** `auth-card.tsx` renders `Card`. On `main` and
    on the branch, at 390 and 1280 px in `he` and `en`, the card's computed `border-radius` (12px),
    `border-top-width` (1px), `border-top-color`, `background-color`, `padding-top` (20px at 390,
    32px at 1280) and `width` are recorded and are identical; the branch's screenshots of both pages
    match `tasks/evidence/T063/sign-in-*` and `sign-up-*` by eye. Existing sign-in and sign-up tests
    pass with only the default-`next` assertions changed (A3).
A3. **Default landing.** A unit test: `safeNextPath(undefined)`, `""`, `"//evil.example"`,
    `"/.//evil.example"`, `"https://evil.example"` give `/businesses`; `"/account"` gives
    `/account`. The sign-in and sign-up pages render `name="next" value="/businesses"` with no
    `next`. Real stack: signing in with no `next` ends on `/businesses` (he) and `/en/businesses`
    (en); signing in from `/sign-in?next=%2Faccount` still ends on `/account`. `DEFAULT_NEXT_PATH`
    stays shared (orchestrator, 2026-12-01, Open question 2), so **sign-up with no `next` also
    lands on `/businesses`**: the sign-up page renders `name="next" value="/businesses"`, and on the
    real stack a new sign-up with no `next` ends on `/businesses` (he).
A4. **List, signed out.** `curl -sI http://127.0.0.1:<port>/businesses` and `/en/businesses` with
    no cookie: `307` with `location` `/sign-in?next=%2Fbusinesses` and
    `/en/sign-in?next=%2Fbusinesses` (a real redirect, not a 200 with a meta refresh). A unit test:
    with `requireUser` throwing `AuthUnavailableError`, the page shows the error state and the API is
    not called.
A5. **List, API call.** A unit test with a fake `fetch`: one `GET {API_BASE_URL}/v1/businesses`
    with `authorization: Bearer <token>` and `cache: "no-store"`; an API 401 redirects to
    `/sign-in?next=%2Fbusinesses` (`/en/...` in English). `grep -n "paths\[\|components\[" apps/web/src/api/businesses.ts`
    shows the response types come from `@aibos/api-contracts`; no hand-written interface of the
    business fields exists in `apps/web/src`.
A6. **List states** (component tests in `he` and `en`, and screens):
    - empty (`{"businesses": []}`): the title and the empty text;
    - list (two businesses, one with a Hebrew name and one with a Latin name): one link per business
      in the API's order, the name inside `<bdi>`, its category label and role label from the
      catalogue, `href` `/businesses/<id>` (he) and `/en/businesses/<id>` (en);
    - error, for each of: 503, 500, a network failure, the timeout, non-JSON, a body without
      `businesses`, an item with an unknown `category`, an unknown `role`, an `id` that is not a
      UUID: the load-error text in a `role="alert"` element, a retry link (plain `<a>` to the same
      page) and the sign-out button; no redirect;
    - loading: `loading.tsx` shows `Loading.label` with `role="status"`.
A7. **Logs.** On each failure in A6, one `console.error` line with the status, `error.code` and
    `request_id` (or the error class name for a network failure); a test asserts the token and a
    business name from the fake body appear in no logged argument.
A8. **Dashboard, found.** A unit test with A's view: the `h1` reads "סקירה · <name>" (en
    "Overview · <name>") with the name in `<bdi>`; a `Card` holds the time zone in a `dir="ltr"`
    element, the category label and the role label. `getBusiness` is called once per render of
    layout plus page (a counted fake). A business with each of the four roles shows that role's
    label.
A9. **Dashboard, not found, indistinguishable.** For (a) another user's business (API 404), (b) a
    random UUID (API 404) and (c) a malformed id (`not-a-uuid`, `123`, a UUID without hyphens, a
    UUID with one extra character, `%20`), the response is the `[locale]` not-found page with HTTP
    404 (`curl -s -o body -w "%{http_code}"`, real stack, signed in as B). For (c) the API is not
    called (unit test: `fetch` never called; real stack: no matching line in the API log). The
    three bodies are identical after replacing the requested id with a placeholder (`sed` then
    `diff`, output pasted); if Next puts any other per-request value in the page, the verifier lists
    it and shows it does not depend on the business.
A10. **Dashboard, signed out.** For a valid UUID, `307` to `/sign-in?next=%2Fbusinesses%2F<id>`
    (and `/en/...`), where `<id>` is the validated id in lower case, built by the code, never the
    raw request path. An API 401 gives the same redirect. A malformed id while signed out is 404
    (the id check runs first and reveals nothing about any business).
A11. **Dashboard, API failure.** 503, 500, timeout, network failure or a bad body: the dashboard
    load-error text (`role="alert"`), retry and sign-out, no business name anywhere in the page,
    no redirect.
A12. **No loading boundary above the 404 decision.** A unit test reads `apps/web/src/app` and fails
    if a `loading.tsx` exists in `[locale]/`, `[locale]/businesses/` or `[locale]/businesses/[id]/`
    (the segments whose boundary would wrap the `[id]` layout); the list's `loading.tsx` lives in a
    route group that holds only the list page (for example `businesses/(list)/`). Mutation check:
    adding `businesses/loading.tsx` turns the test red, and on the real stack turns A9's status
    into 200 (verifier, once, then reverted).
A13. **Messages.** Every new key is in `he.json` and `en.json` (the catalogue test passes); the
    keys of this part are in `T046_KEYS`; `make lint` passes (no hard-coded text).
A14. **Design rules.** `physical-classes.test.ts` and `design-rules.test.ts` pass: logical classes
    only, no hex value, weights 400 and 500 only, no focus ring removed.
A15. **Screens and widths.** `he` and `en`, 390 and 1280 px: list empty, list with two businesses,
    list error, list loading (taken with `API_BASE_URL` pointing at a stub that delays its answer, a
    scratchpad script, not committed), dashboard, dashboard not-found, dashboard error. At 375 px
    `document.documentElement.scrollWidth === clientWidth` on each, including a 120-character
    business name (it wraps).
A16. **Keyboard.** Tab reaches every business link, the retry link and the sign-out button in
    order, each with the visible 2 px emerald ring (one screenshot per stop on the list at 1280 px,
    `he`); each link's accessible name contains the business name.
A17. **Real stack, Part A.** Users `t046-a-…@example.com` and `t046-b-…@example.com`. A makes a
    business with `curl -X POST /v1/businesses` and A's token (the page arrives in Part B; if the
    split is rejected, through the page as in B11). A signs in with no `next` and lands on
    `/businesses` with the business listed; opens it and sees its dashboard. B, signed in, opens A's
    dashboard URL: 404 (A9). With the web pointed at a closed API port (a second `next start`, as
    T063 did), the list shows the error state; the same browser then opens the normal server's
    `/businesses` and sees the list without signing in again (the session survived).
A18. **Gate and boundary.** `make verify` ends `RESULT: pass` (only `SKIP LLM replay`).
    `git diff --stat origin/main...HEAD -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml`
    prints nothing.

**Part B**

B1. **Signed out.** `/businesses/new` and `/en/businesses/new`: `307` to
    `/sign-in?next=%2Fbusinesses%2Fnew` (curl). Auth unavailable: the page's error state, no
    redirect.
B2. **Form.** A component test in `he` and `en`: a labelled name input (`required`,
    `maxlength="120"`, `dir="auto"`); a labelled `<select name="time_zone">` with `Asia/Jerusalem`
    selected and `dir="ltr"`; a `<fieldset>` whose `<legend>` is the category label and which holds
    five radios with values exactly the five codes, each with its catalogue label, none checked; a
    submit button; `noValidate`. A unit test: the time-zone list contains `Asia/Jerusalem` and `UTC`
    or `Etc/UTC`, is sorted, and contains no name without `/` other than `UTC`, no `Etc/GMT+2` and
    no `Factory`.
B3. **The action checks input before any call.** Unit tests (fake `requireUser`, counted fake
    API): `requireUser` is called first, with `(locale, "/businesses/new")`; each of these returns
    the named field error and calls the API zero times: name `""`, `"   "`, 121 characters,
    `"a\nb"`, `"‮bad"` (Cf), `"a​b"` (Cf), `"a b"` (Zl), `"!!!"` (no letter or
    digit), a `File` instead of a string; time zone `""`, `"asia/jerusalem"`, `"Etc/GMT+2"`,
    `"Factory"`, `"Mars/Base"`; category missing, `""`, `"Hair_Salon"`, `"clinic"`. A 120-character
    Hebrew name and `"  סלון Dana  "` pass (sent trimmed).
B4. **Success.** The POST body is exactly `{"name", "time_zone", "category"}` with the checked
    values (form fields `id`, `role`, `created_by`, `business_id` sent by a test are not forwarded);
    a 201 with a valid view redirects to `/businesses/<id>` (he) or `/en/businesses/<id>` (en); a
    201 whose body fails the shape guard gives the generic error, no redirect.
B5. **API errors.** 422 with `loc` `["body","name"]` → the name error on the name field;
    `["body","time_zone"]` → the time-zone error; `["body","category"]` → the category error; 422
    with no known field → the generic error; 401 → redirect to `/sign-in?next=%2Fbusinesses%2Fnew`;
    503, a network failure, the timeout, or `AuthUnavailableError` from `requireUser` → the
    unavailable error; any other status → the generic error. In every case the returned state holds
    the typed name, the chosen time zone and the chosen category, and the re-rendered form shows
    them.
B6. **Error presentation.** A field error: `aria-invalid` on that field, `aria-describedby` to its
    message, the message in an always-present `role="alert"` region under the field (empty until
    there is an error, the T031/T063 pattern). A non-field error sits in a region above the submit
    button. After any error, focus moves to the first invalid field, or to the name field for a
    non-field error (T063 U6 pattern; a test like `focus-after-error.test.tsx`).
B7. **Pending.** While the action runs, the button is disabled and shows the pending label (the
    `SubmitButton` pattern), and a `role="status"` line says so for screen readers. Real stack: a
    double click on submit creates one business (count before and after with `psql`).
B8. **Logs.** On a failed create, one line with the status, `error.code` and `request_id`; a test
    asserts neither the token nor the business name is in any logged argument.
B9. **Call to action.** The list's empty state and list state have a link to `/businesses/new`
    (`/en/businesses/new`) with the "create a business" label.
B10. **Screens.** `he` and `en`, 390 and 1280 px: the fresh form, a name error, a category error,
    the unavailable error (web pointed at a closed API port), the pending state (a delaying stub
    API), and the dashboard reached after success. No horizontal scroll at 375 px; the five
    category toggles wrap.
B11. **Real stack, Part B (the rest of T008's B8).** A signs in, opens `/businesses/new`, creates
    "סלון Dana" with `Asia/Jerusalem` preselected and `hair_salon`, and lands on its dashboard;
    `psql` shows one new business with A's `created_by`, `time_zone` `Asia/Jerusalem`, `category`
    `hair_salon`. The same in English with `Europe/London` chosen.
B12. **Gate and boundary.** As A18, plus A13 and A14 for this part's keys and files.

**Part C**

C1. **Sidebar content.** A component test in `he` and `en`: a `<nav>` whose `aria-label` is the
    catalogue's nav label, holding, in order: the mark (`aria-hidden`) and product name; the business
    name in `<bdi>` with the category label under it; the group label; one link to this dashboard
    with `aria-current="page"`; a link to `/businesses` (`/en/businesses`); the language switch.
    No other link, and none of the design's other item labels appear.
C2. **Desktop layout.** At 1280 px in `he` the sidebar's `getBoundingClientRect()` has width 232
    and `right` equal to the viewport width, its `border-inline-end` is 1 px in the border colour,
    and the content is beside it; in `en` its `left` is 0. Numbers pasted.
C3. **Phone layout.** At 390 and 375 px the sidebar is full width above the content, its border on
    the block-end side, and `scrollWidth === clientWidth`. No toggle button exists.
C4. **The dashboard has no top header**; every other page keeps it unchanged: home, sign-in,
    sign-up, account, the list, the create page, the not-found page (`/no-such-page`, and A9's
    three cases), the error page. Screens of each at 1280 px `he` compared with Part A's and T063's
    evidence; the existing `states.test.tsx`, account layout and page tests pass.
C5. **Statuses unchanged.** A4, A9, A10 and B1 re-run with curl after the frame change give the
    same status codes and locations; `/en//sign-in` and `/en/sign-in%20` still behave as T024
    pinned (their existing tests pass).
C6. **Not-found and error frames.** A9's not-found page and A11's error state render in the header
    frame with the language switch, not in the sidebar.
C7. **Keyboard.** In `he` at 1280 px, Tab goes: overview link, all-businesses link, language switch,
    then the page content, each with the visible ring (screenshots per stop).
C8. **Screens.** The dashboard with the sidebar in `he` and `en`, 390 and 1280 px.
C9. **Gate and boundary.** As A18, plus A13 and A14 for this part.

### Files likely touched

**Part A**
- `packages/ui/src/components/card.tsx` (new), `packages/ui/src/components/card.test.tsx` (new),
  `packages/ui/src/index.ts`, `packages/ui/README.md`
- `apps/web/src/components/auth-card.tsx`
- `apps/web/src/auth/next-path.ts`, `apps/web/src/auth/next-path.test.ts`,
  `apps/web/src/app/[locale]/sign-in/page.test.tsx`, `apps/web/src/app/[locale]/sign-up/page.test.tsx`
  (default `next` assertions only)
- `apps/web/src/api/businesses.ts`, `apps/web/src/api/businesses.test.ts` (new); `apps/web/src/api/me.ts`
  only if a request helper is shared
- `apps/web/src/app/[locale]/businesses/(list)/layout.tsx`, `page.tsx`, `loading.tsx`, `page.test.tsx`
  (new; the group name is a suggestion)
- `apps/web/src/app/[locale]/businesses/[id]/layout.tsx`, `page.tsx`, tests (new)
- `apps/web/src/components/businesses-view.tsx`, `business-dashboard.tsx` (new), with tests
- `apps/web/src/app/route-boundaries.test.ts` (new, A12) or a case in an existing structure test
- `apps/web/messages/he.json`, `apps/web/messages/en.json`, `apps/web/src/messages.test.ts`
- `apps/web/README.md`
- `tasks/T046-business-workspace-web.md`, `tasks/evidence/T046/`

**Part B**
- `apps/web/src/app/[locale]/businesses/new/layout.tsx` (if needed for the 307), `page.tsx`, tests
- `apps/web/src/components/create-business-form.tsx` (new, client) and its test
- `apps/web/src/business/actions.ts` (new, `"use server"`), `apps/web/src/business/rules.ts` (new:
  name check, time-zone list, category codes; not in the `"use server"` file, which may export only
  async functions), tests
- `apps/web/src/api/businesses.ts` (create), `apps/web/src/components/businesses-view.tsx` (the
  call to action), messages, `messages.test.ts`, `apps/web/README.md`

**Part C**
- `apps/web/src/components/app-sidebar.tsx` (new) and test; `apps/web/src/components/app-shell.tsx`
  (and a `header-frame.tsx` if used)
- `apps/web/src/app/[locale]/layout.tsx`, `not-found.tsx`, `error.tsx`; new or changed `layout.tsx`
  in `(shell)/`, `account/`, `sign-in/`, `sign-up/`, `businesses/(list)/`, `businesses/new/`,
  `businesses/[id]/`; `apps/web/src/app/[locale]/states.test.tsx` and the layout tests
- messages, `messages.test.ts`, `apps/web/README.md`, `docs/design/README.md` ("Layout")

**Must not touch:** `apps/api/**` (including `core/jobs`), `apps/workers/**`, `supabase/**`,
`tests/**`, `packages/api-contracts/**`, `Makefile`, `scripts/**`, root `package.json`,
`pnpm-lock.yaml`, `pyproject.toml`, `uv.lock`, `.env.example`, `tasks/BOARD.md`, `HANDOFF.md`.
Lane A (T047, T049) owns `core/jobs`, `supabase/migrations`, `tests/*` and `apps/api/tests`.

### Test plan

Layers from `docs/process/testing.md` that apply: **unit/component** (vitest, `environment: node`,
`renderToStaticMarkup` inside `NextIntlClientProvider`, as `account/page.test.tsx` does) and the
**contract** layer only through `tsc` (types from `@aibos/api-contracts`; `make contract-check`
must stay green with no change). No integration or tenant-isolation tests: the API and its isolation
are T008's and T009's and do not change. **No Playwright** (T013 builds that layer; it does not
exist yet). The `ui` verification is the verifier running the app (testing.md "Verifying
user-facing work"): curl for statuses, headless Chrome over the DevTools protocol from a scratchpad
script (not committed; T063's method) for screenshots, computed styles and Tab stops.

- **`packages/ui`**: `Card` classes and override (A1).
- **API client** (`api/businesses.test.ts`, fake `fetch` and env): request shape and headers; each
  result for 200, 201, 401, 404, 422 (with and without known `loc`), 500, 503, network failure,
  timeout (`AbortSignal.timeout`, use a fake that rejects with `TimeoutError`), non-JSON, and each
  shape-guard failure (A5–A7, B4, B5, B8); log arguments hold no token and no name.
- **Pages** (mock `requireUser` and the API client, as the account tests do): the session-first
  order; redirects through `redirectTarget` from `auth/test-support.ts`; every state in `he` and
  `en` (A4, A6, A8–A11, B1).
- **Id check**: the UUID check's table (A9 (c), A10), the lower-cased `next`.
- **Action** (`business/actions.test.ts`): the input table (B3), body allowlist (B4), mapping (B5),
  state round-trip, `requireUser` first; the redirect target through `redirectTarget`.
- **Form** (`create-business-form.test.tsx`): structure (B2), error wiring (B6), pending (B7, the
  `pending-and-wiring.test.tsx` pattern), focus after error (the `focus-after-error.test.tsx`
  pattern).
- **Rules**: the time-zone list (B2), the name check against the API's cases (B3).
- **Structure**: no loading boundary above the `[id]` layout (A12).
- **Sidebar and frames**: C1 component test; the existing state and layout tests for C4–C6.
- **Catalogues**: `T046_KEYS` in `messages.test.ts`; existing physical-class and design-rule scans.
- **Mutation checks** the builder runs and reports (red, then restored): drop the UUID check
  (A9 (c) unit red: the API is called); add `businesses/loading.tsx` (A12 red); log the name in the
  API client (A7/B8 red); forward `formData` entries to the POST body (B4 red); call the API before
  `requireUser` in the action (B3 red); remove `<bdi>` from the list item (A6 red).
- No real Claude API calls.

### Review panel

One round, all in parallel.

- `reviewer` — always.
- `security-reviewer` — tagged `security`: the server-side session check on each page and in the
  action, the `next` built from a validated id, the not-found answer that must not reveal whether
  another user's business exists, a server action that posts to the API (body allowlist, Origin
  check, no client-chosen id), and logs that must hold no token or business name.
- `ux-reviewer` — tagged `ui`: new screens in Hebrew RTL and English, empty, loading and error
  states, form errors and focus, phone and desktop widths, the sidebar against the Overview design,
  `Card` against the design, and the no-regression check on the auth card.
- `qa-reviewer` — tagged `security`: every criterion and unhappy path above needs a test that would
  fail at the right layer, including the structure test that stands in for an e2e status check
  (A12) and the mutation checks.

### Risks and invariants at stake

- **Invariant 2 (no cross-tenant access by changing an id)** and **3 (no bypass role)**: the web
  decides nothing about access; it forwards the user's own token and shows what the API answers. It
  must never use a service-role key (`grep -rn "SERVICE_ROLE\|service_role" apps/web/src` prints
  nothing). The not-found page for another user's business, a random UUID and a malformed id must
  be the same page with the same status (A9).
- **Invariant 14 (no hard-coded strings; he and en)**: every label, including category and role
  labels, comes from the catalogues. Category and role labels are looked up by code from a fixed
  map in code (never the raw code shown as text).
- **A loading boundary turns `notFound()` into a 200** (measured by T018/T024 on Next 16.4.6; see
  the comment in `(shell)/loading.tsx`). A `loading.tsx` in `businesses/` would wrap the `[id]`
  layout. A12 guards it; the list's loading state lives in a route group of its own.
- **`dynamicParams = false` in `[locale]/layout.tsx`** applies to the whole `[locale]` tree (the
  comment there). Reading `next/dist/build/templates/app-page-runtime.js` (16.4.6), the "not found"
  fallback applies only to prerendered routes, and the dashboard is dynamic (it reads cookies), so
  `/businesses/<uuid>` should render. Not yet proven: the builder's first step is a `next build` and
  `next start` with a stub `[id]` page that prints the id, and A17's "A opens their dashboard" is
  the proof on the real stack. Never add `generateStaticParams` to `[id]`. If it 404s every id,
  stop and report; do not change the root layout's `dynamicParams` (T024's decision) without the
  orchestrator.
- **Open redirect**: `next` for the dashboard is built from the validated, lower-cased id;
  `safeNextPath` is unchanged apart from its default.
- **User content in the page**: business names are rendered as React text (never
  `dangerouslySetInnerHTML`), isolated with `<bdi>`. The API already refuses bidi controls and
  invisible characters, and the action refuses them too, so a name cannot reorder the text around it.
- **Server action**: Next refuses a cross-origin post (Origin vs Host). The action builds the POST
  body from checked values only and takes no business id from the client. A retried or double post
  can make two businesses (T008 Q3, accepted); the disabled button stops the common case.
- **Caching**: every API call is `no-store` and every page reads cookies, so one user's page is
  never served to another.
- **Time-zone lists differ**: the web's list comes from Node's ICU, the API's from the `tzdata`
  package. A name the API refuses comes back as a 422 on `time_zone` and shows the time-zone error
  (Open question 6). Accepted by the orchestrator (2026-12-01): the owner keeps the typed name and
  category, sees `CreateBusiness.errorTimeZone` on the time-zone field and picks another zone; a
  zone the API knows but Node's ICU lacks is simply not offered. An API endpoint that lists the
  accepted zones is a follow-up only if a real mismatch shows up.
- **React 19 resets a form after its action**: values survive only through the returned state
  (`defaultValue`, `defaultChecked`, `select` `defaultValue`). The verifier checks it in the
  browser (B5), not only in markup.
- **Part C frame change** can move every existing page: statuses (307 versus 200), the not-found and
  error frames, and the T024 path cases. C4 to C6 re-check them.
- **Contract drift**: the shape guard turns an unexpected body into the error state rather than a
  crash or a wrong label.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §2 (`apps/web` row) and §6
- `docs/product/product_plan.md` WS-1 to WS-5; `docs/plan/mvp_dev_plan.md` Phase 0 exit criteria
- `docs/design/README.md` (all of it); `docs/design/screens/Onboarding.dc.html` (create business,
  Part B) and `docs/design/screens/Overview.dc.html` (the sidebar `<nav>` and the page header, Parts
  A and C). The businesses list has no design: build it from the tokens and patterns, and the owner
  reviews the screenshots.
- `.claude/rules/web.md`; `apps/web/README.md`; `packages/ui/README.md`
- `docs/references/web-i18n-rtl.md`
- `tasks/T008-businesses.md`: "Proposed split: T046" (draft criteria B1–B8, which this brief's A and
  B criteria replace), "Owner approval", "Owner answers (2026-12-01)"
- `tasks/T028-identity-web.md` (session check, `next`, server actions), `tasks/T031-sign-up.md`
  (form patterns), `tasks/T063-design-tokens.md` (tokens, auth card, the verifier's screenshot
  method, D1 on the sidebar)
- Code: `apps/web/src/app/[locale]/account/` (layout before loading, page, tests),
  `apps/web/src/api/me.ts` and test, `apps/web/src/auth/` (`session.ts`, `next-path.ts`,
  `actions.ts`, `test-support.ts`), `apps/web/src/components/` (`sign-in-form.tsx`,
  `submit-button.tsx`, `auth-card.tsx`, `app-shell.tsx`, `account-view.tsx`, `locale-switch.tsx`),
  `apps/web/src/app/[locale]/layout.tsx`, `(shell)/loading.tsx`, `not-found.tsx`, `error.tsx`,
  `apps/web/src/messages.test.ts`, `physical-classes.test.ts`, `design-rules.test.ts`
- API side, read only: `apps/api/src/aibos_api/modules/identity/businesses.py` (`_clean_name`,
  `_known_zone`), `packages/api-contracts/src/schema.ts`

### Process notes (stop rule)

This task runs as a task session started by an orchestrator (workflow.md "One orchestrator, several
task sessions"): **build → one review round → verify → open the pull request**, then stop and
report the pull request URL and the evidence. Proposed follow-up rows and handoff lines go in the
Outcome draft in this file. No agent in this session merges `main` into the branch, merges the
pull request, edits `tasks/BOARD.md` or `HANDOFF.md`, archives sessions or removes worktrees. The
shared stack is used read-only apart from the `t046-` test users and their businesses, which are
deleted afterwards; never `make down`, `supabase db reset` or `migration up`. If lane A's
orchestrator announces a merge window, hold shared-stack runs until "window closed".

### Copy for the owner

**Proposed, pending owner confirmation.** The build uses these keys and this wording. W-Q3 approved
"the drafted Hebrew wording", but the T008 draft listed key names only, so this is the first time
the text exists; the owner confirms or changes it from the screenshots (Open question 3). "Source"
says whether the key is in T008's draft list or new in this brief. Reused existing keys (not
listed): `Loading.label`, `NotFound.*`, `Error.*`, `Account.signOut`, `Account.signingOut`,
`Header.productName`, `LocaleSwitch.names.*`.

| Part | Key | Proposed Hebrew | Proposed English | Source |
|---|---|---|---|---|
| A | `Businesses.pageTitle` | העסקים שלי – AI Business OS | My businesses – AI Business OS | T008 draft |
| A | `Businesses.title` | העסקים שלי | My businesses | new |
| A | `Businesses.empty` | עדיין אין לכם עסק במערכת. מתחילים ביצירת העסק הראשון. | You don't have a business here yet. Start by creating your first one. | T008 draft |
| B | `Businesses.createCta` | יצירת עסק חדש | Create a business | T008 draft |
| A | `Businesses.roleOwner` | בעלים | Owner | T008 draft |
| A | `Businesses.roleAdministrator` | מנהל/ת | Administrator | T008 draft |
| A | `Businesses.roleOperator` | צוות | Operator | T008 draft |
| A | `Businesses.roleViewer` | צפייה בלבד | Viewer | T008 draft |
| A | `Businesses.loadError` | לא הצלחנו לטעון את רשימת העסקים. | We couldn't load your businesses. | T008 draft |
| A | `Businesses.retry` | נסו שוב | Try again | new |
| A | `Categories.hair_salon` | סלון שיער | Hair salon | new (owner's English) |
| A | `Categories.barbershop` | מספרת גברים | Barbershop | new (owner's English; Hebrew changed by the owner 2026-12-01) |
| A | `Categories.nail_studio` | סטודיו לציפורניים | Nail studio | new (owner's English) |
| A | `Categories.beauty_salon` | קוסמטיקה וטיפוח | Beauty / cosmetics | new (owner's English) |
| A | `Categories.other` | אחר | Other | new (owner's English) |
| A | `Dashboard.pageTitle` | סקירה – AI Business OS | Overview – AI Business OS | T008 draft |
| A | `Dashboard.title` | סקירה · <name></name> | Overview · <name></name> | new (design's Overview title; `<name>` is a rich-text tag the code fills with the name in `<bdi>`) |
| A | `Dashboard.timeZone` | אזור זמן | Time zone | T008 draft |
| A | `Dashboard.category` | תחום העסק | Business type | new |
| A | `Dashboard.role` | התפקיד שלכם | Your role | T008 draft |
| A | `Dashboard.loadError` | לא הצלחנו לטעון את פרטי העסק. | We couldn't load this business. | new |
| A | `Dashboard.errorTitle` | סקירה | Overview | new (added after review, ux-reviewer UX-3: the dashboard error state's `h1`, names no business; owner approved 2026-12-01) |
| B | `CreateBusiness.pageTitle` | עסק חדש – AI Business OS | New business – AI Business OS | T008 draft |
| B | `CreateBusiness.title` | בואו נכיר את העסק שלכם | Tell us about your business | new (design's Onboarding title) |
| B | `CreateBusiness.nameLabel` | שם העסק | Business name | T008 draft (design's label) |
| B | `CreateBusiness.timeZoneLabel` | אזור זמן | Time zone | T008 draft (design's label) |
| B | `CreateBusiness.categoryLabel` | תחום העסק | Business type | new (design says "תחום") |
| B | `CreateBusiness.submit` | יצירת העסק | Create business | T008 draft |
| B | `CreateBusiness.pending` | יוצרים את העסק… | Creating the business… | T008 draft |
| B | `CreateBusiness.errorNameRequired` | צריך להזין את שם העסק. | Enter the business name. | new |
| B | `CreateBusiness.errorName` | השם יכול להכיל עד {max} תווים, ולפחות אות או ספרה אחת. | The name can have up to {max} characters and needs at least one letter or digit. | T008 draft |
| B | `CreateBusiness.errorTimeZone` | צריך לבחור אזור זמן מהרשימה. | Choose a time zone from the list. | T008 draft |
| B | `CreateBusiness.errorCategory` | צריך לבחור את תחום העסק. | Choose the business type. | new |
| B | `CreateBusiness.errorUnavailable` | השירות לא זמין כרגע. הפרטים שמילאתם נשמרו, נסו שוב בעוד רגע. | The service is unavailable right now. Your details are still here; try again in a moment. | T008 draft |
| B | `CreateBusiness.errorGeneric` | לא הצלחנו ליצור את העסק. נסו שוב. | We couldn't create the business. Try again. | T008 draft |
| C | `Sidebar.navLabel` | ניווט ראשי | Main navigation | new (design's `aria-label`) |
| C | `Sidebar.groupDaily` | תפעול יומי | Daily operations | new (design's group) |
| C | `Sidebar.overview` | סקירה | Overview | new (design's item) |
| C | `Sidebar.allBusinesses` | כל העסקים | All businesses | new |

Count: 38 keys, 20 from the T008 draft list (all of it) and 18 new. Per part: A 20 (10 draft,
10 new), B 14 (10 draft, 4 new; `Businesses.createCta` is a draft key first used in B), C 4 (all
new). The form uses the A `Categories.*` labels too. Notes for the owner: role labels avoid gendered forms where Hebrew
allows it ("צוות", "צפייה בלבד"); "מנהל/ת" uses the slash form. "ברברשופ" was drafted; the owner chose
"מספרת גברים" (2026-12-01).

### Open questions

Work can start on the recommendations; 1 and 3 are the owner's (scope and wording).

1. **Owner: accept the three-way split** (Part A = T046, Part B and Part C as new rows, T013 depends
   on Part B)? *Recommended: yes* (size, above). If not, this brief is built whole.
2. **Sign-up's landing.** `DEFAULT_NEXT_PATH` is shared, so sign-up with no `next` also lands on
   `/businesses` (the empty state), which is the Phase 0 journey "sign up → create business".
   W-Q2 named sign-in only. *Recommended: yes, both.* Orchestrator.
3. **Owner: the Hebrew wording** in "Copy for the owner" was written now, after W-Q3. *Recommended:
   build with it; the owner confirms or edits from the screenshots before the merge, and any edit is
   a change to the message files only.*
4. **Sidebar shows the category where the design shows a city** (the API has no city; address is
   `business_locations`, T101). *Recommended: category now; follow-up row "sidebar shows the
   business's city when the Brain has an address (after T101)".* Orchestrator; no API change here.
5. **Dashboard loading state.** The dashboard's 404 must be a real 404, so its data is fetched in
   the layout before anything streams, and it has no streamed loading screen (a loading boundary
   would make every not-found a 200). The list and the create page have their loading and pending
   states. *Recommended: accept; the ux-reviewer checks it.* Orchestrator.
6. **Time-zone source.** The web lists Node's ICU zones filtered by the API's policy; the API checks
   against `tzdata`. A mismatch shows the time-zone error. *Recommended: accept; an API endpoint
   that lists the accepted zones is a follow-up only if a real mismatch shows up.* Orchestrator.
7. **No visible account or sign-out entry** on the list or the dashboard (neither the design's
   sidebar nor today's header has one; sign-out is on `/account` and in the error states).
   *Recommended: leave it out here; follow-up row "account menu: account page and sign-out from
   the shell", `ui`.* Owner if it should be in this task.

No shared root file (`Makefile`, `scripts/`, `package.json`, lockfiles) needs a change.

**Orchestrator decisions (2026-12-01):** Q2 yes, `DEFAULT_NEXT_PATH` stays shared and sign-up with
no `next` lands on `/businesses` too (in A3). Q4 yes, the sidebar shows the category where the
design shows the city; follow-up row T074. Q5 accepted, no streamed loading screen on the dashboard,
and A12's structure test stays. Q6 accepted, with the mismatch behaviour recorded under "Risks". Q7:
follow-up row T075. The `dynamicParams` risk is proved first; any change to the root layout's
`dynamicParams` goes to the orchestrator before it is made. Q1 (split) and Q3 (copy) are with the
owner.

### Owner approval

Needed: **yes**. Tagged `security` (and `ui`); it proposes splitting the board row into three (a
scope change); and the Hebrew wording is new (Open question 3). W-Q1–W-Q3 answered 2026-12-01
(T008 file).

Given on 2026-12-01, typed by the owner in the orchestrator session:

- **Split decision:** yes, A/B/C. Part A stays **T046** (this file, this pull request). Part B
  (create-business page) is **T072**, `ui` `security`, depends on T046; T013 depends on T072. Part C
  (app-shell sidebar) is **T073**, `ui`, depends on T046; T013 does not depend on it. Each is built
  later on its own branch and pull request; the Part B and Part C sections below are the draft for
  those briefs. The Q4 follow-up (sidebar city) is T074 and the Q7 follow-up (account and sign-out
  in the shell) is T075.
- **Copy:** all 38 strings in "Copy for the owner" approved as drafted, final, with one change:
  `Categories.barbershop` in Hebrew is **מספרת גברים** (English stays "Barbershop"). Any further
  new text goes to the orchestrator.
- Brief approved on: 2026-12-01 (Part A built in this task).
- **New key after review** (2026-12-01, typed by the owner in the orchestrator session):
  `Dashboard.errorTitle`, he "סקירה", en "Overview", the `h1` of the dashboard's error state
  (ux-reviewer UX-3). Approved; added in the fix pass.
- **Empty state before T072** (2026-12-01, orchestrator, owner's option (a)): between T046's
  merge and T072's, a new sign-up's `/businesses` empty state says to create a first business but
  has no create button (that is T072's `Businesses.createCta`). Accepted: local only, no real
  users, T072 starts right after T046 merges. Don't hold the merge.

---

## Build log — written by `builder`

Part A only (criteria A1–A18), as the owner's split decision says. Part B is T072, Part C is T073.

### What was built

Commits on `task/T046-business-workspace-web` (after `905b0aa`): `065b9f8` Card, `e917f18` default landing and
auth card, `260ea76` list, dashboard, API client, messages, structure test, `169aff9` a test type fix, `10e6f46` list
name wrapping and README. (Merge commit from `origin/main`, if any: see the end of this log.)

- `packages/ui/src/components/card.tsx` (+ test, `index.ts`, `README.md`): the design's card, `data-slot="card"`,
  `rounded-xl border border-border bg-card p-5`, `cn`-merged (A1).
- `apps/web/src/components/auth-card.tsx`: `<Card className="mx-auto w-full max-w-110 sm:p-8">` (A2).
- `apps/web/src/auth/next-path.ts`: `DEFAULT_NEXT_PATH = "/businesses"` (A3), with the tests that asserted the old
  default (`next-path.test.ts`, the two page tests, `auth/actions.test.ts`).
- `apps/web/src/business/id.ts`: `parseBusinessId` (canonical hyphenated UUID, returned lower case) and `UUID_PATTERN`.
- `apps/web/src/api/businesses.ts`: `listBusinesses`, `getBusiness` (result unions, `no-store`, bearer token, 8 s timeout,
  shape guard on every `BusinessView` field, log line with status, `error.code`, `request_id`, the route with the id
  replaced, never the token or a name). Types come from `@aibos/api-contracts` (`paths[...]`, `components[...]`).
- `apps/web/src/business/load.ts` (`loadBusiness`, React `cache`), `business/labels.ts` (role label key map).
- `apps/web/src/app/[locale]/businesses/(list)/` `layout.tsx` (session check above `loading.tsx`), `page.tsx`,
  `loading.tsx`; `businesses/[id]/` `layout.tsx` (id check, session, API, not-found, error state) and `page.tsx`.
- `apps/web/src/components/businesses-view.tsx` (list, empty, error), `business-dashboard.tsx` (dashboard, error).
- `apps/web/messages/he.json`, `en.json`: the 20 Part A keys, wording exactly as approved (`Categories.barbershop` =
  "מספרת גברים"); `messages.test.ts` has `T046_KEYS`.
- `apps/web/src/route-boundaries.test.ts` (A12), `apps/web/src/test-support/businesses.tsx` (test helper), `apps/web/README.md`.

How each criterion is proved (unit tests: `pnpm --filter @aibos/web test`, 914 passed; real stack = a `next build` +
`next start` on 3146 and an API on 8146, headless Chrome over CDP from a scratchpad script, not committed):

| # | Result | Proof |
|---|---|---|
| A1 | pass | `card.test.tsx` (classes, `p-8` replaces `p-5`, attributes); `pnpm --filter @aibos/ui test` 110 passed. |
| A2 | pass | Computed styles of the auth card at 390 and 1280 px, he and en, sign-in and sign-up, recorded before the change (Card unused, same as `main`) and after: `diff` identical (radius 12px, border-top 1px rgb(44, 48, 47), background rgb(31, 34, 35), padding-top 20px at 390 and 32px at 1280, width 358 and 440). Screenshots `sign-in-*`, `sign-up-*` in `tasks/evidence/T046/` match `tasks/evidence/T063/` by eye (compared sign-in he 1280). |
| A3 | pass | `next-path.test.ts`, page tests (`value="/businesses"` for none, `//evil.example`, `/.//evil.example`, `https://evil.example`, empty; `/account` stays). Real stack: sign-in with no `next` ends on `/businesses` (he) and `/en/businesses` (en); `/sign-in?next=%2Faccount` ends on `/account`; sign-up with no `next` ends on `/businesses` (he) and `/en/businesses` (en). |
| A4 | pass | `curl -s -o /dev/null -w "%{http_code} %{redirect_url}"`: `/businesses` 307 `/sign-in?next=%2Fbusinesses`; `/en/businesses` 307 `/en/sign-in?next=%2Fbusinesses`. Unit: Auth unavailable gives the error state and zero API calls (page and layout). |
| A5 | pass | `api/businesses.test.ts`: one GET to `{API_BASE_URL}/v1/businesses`, `authorization: Bearer`, `accept`, `cache: "no-store"`, a timeout signal; page tests: an API 401 redirects to `/sign-in?next=%2Fbusinesses` (`/en/...`). Types: `grep -n "paths\[\|components\[" apps/web/src/api/businesses.ts` lists the `paths[...]` and `components["schemas"]` lines; no hand-written business interface. |
| A6 | pass | Component/page tests in he and en for empty, list (two businesses, Hebrew and Latin names, API order, `<bdi>`, labels, `href` `/businesses/<id>` and `/en/businesses/<id>`), error (alert, retry `<a>`, sign-out button, no redirect) and `loading.test.tsx` (`role="status"`). The error causes (503, 500, network failure, timeout, non-JSON, no `businesses`, unknown category, unknown role, non-UUID id) are `api/businesses.test.ts` cases that give `{status:"error"}`, which the page maps to that state. |
| A7 | pass | `api/businesses.test.ts`: one `console.error` per failure with `status=`, `code=`, `request_id=` (or the error class name); the token, `Bearer` and the business name are in no logged argument. Mutation: logging the token and the error object turns it red. |
| A8 | pass | `dashboard.test.tsx`: `h1` "סקירה · <bdi>name</bdi>" (en "Overview · ..."), a `Card` with `<bdi dir="ltr">` time zone, category and role labels for all four roles; the name is escaped text; layout plus page of one request make one API call and one session check (a per-request `cache` stand-in in the test). |
| A9 | pass | Real stack, signed in as B, `fetch` with B's cookie: A's business, a random UUID, `not-a-uuid`, `123`, a UUID without hyphens, a UUID plus one character, `%20`, in he and en: all HTTP 404, the `[locale]` not-found page. After replacing the requested id with `<ID>` the A's-business and random-UUID bodies are byte-identical. The malformed ones differ only in the position of two flight lines (`a:E{digest NEXT_HTTP_ERROR_FALLBACK;404}`, `c:E{...}`; they resolve without waiting for an API call) and `%2520` for the encoded `%20`; with those two lines removed and `%2520` normalised all 14 bodies are equal. Nothing else per-request (the build id `b` is the same for all). Unit: malformed ids never call the session check or the API (`dashboard.test.tsx`). API log: see "Real-stack log check" below. |
| A10 | pass | curl signed out: `/businesses/0a1b...3c4d` 307 `/sign-in?next=%2Fbusinesses%2F0a1b2c3d-...`; the upper-case last character gave the lower-case `next` (`.../3c4d`); `/en/` likewise. Unit: an API 401 gives the same redirect; a malformed id while signed out is 404 (curl `not-a-uuid`, `123`, `%20` signed out: 404). |
| A11 | pass | Real stack, web pointed at a closed API port (3147): dashboard error state (alert, retry, sign-out, no business name), HTTP 200, no redirect (screenshots `dashboard-error-*`). Unit for every failure kind via the client tests and the page tests. |
| A12 | pass (unit); real-stack mutation left to the verifier | `route-boundaries.test.ts`; mutation (copying `loading.tsx` to `businesses/`) turned two tests red, then reverted. |
| A13 | pass | `messages.test.ts` (same keys, `T046_KEYS`, one `<name></name>` tag, barbershop wording); `make lint` pass. |
| A14 | pass | `physical-classes.test.ts` and `design-rules.test.ts` are in the 914 passing. |
| A15 | pass | Screenshots, he and en, 390 and 1280: `list-empty-*`, `list-two-*`, `list-error-*`, `list-loading-*` (a delaying stub API on a third port: the list showed "טוען…" with `role="status"` for 5 s), `dashboard-*`, `dashboard-not-found-*`, `dashboard-error-*`, `dashboard-long-name-he-390`. At 375 px `scrollWidth === clientWidth` (375, 375) on list (empty, list with a 120-character name, error), dashboard (with the 120-character name, error) and not-found, in he and en. A first run found the list at 1241 px wide with that name (a grid track grows to its content); fixed in `10e6f46` (flex column, `wrap-anywhere`) and re-measured. |
| A16 | pass | List, he, 1280: Tab stops are the language switch, business 1, business 2 (screenshots `focus-list-tab1..3-he-1280.jpg`), each `outline: solid 2px rgb(63, 185, 132)`, offset 2px, `:focus-visible` true; the link text of each contains the business name. Error state: switch, retry link, sign-out button (`focus-list-error-tab2..3-he-1280.jpg`), same outline. |
| A17 | pass (list, dashboard, A9, error, session survival); test data cleaned up | Users `t046a_...`, `t046b_...` made by sign-up through the page. A's two businesses made with `curl`-style POST and A's token. A signed in with no `next`: `/businesses` listing both; opened the dashboard (name, time zone, category, role). B (signed in) opening A's dashboard: 404 (A9). With the web on a closed API port, the list showed the error state; the same browser then opened the normal server's `/businesses` and saw the list without signing in again. |
| A18 | pass | `make verify` ends `RESULT: pass` (below); the boundary `git diff --stat` prints nothing. |

Mutation checks run (each red, then restored with `git checkout`): drop the UUID check (10 tests red); add
`businesses/loading.tsx` (2 red); log the token and the error in the API client (2 red); remove `<bdi>` from the list item
(2 red). Not run: "forward `formData` to the POST body" and "call the API before `requireUser` in the action" (Part B, no
action in Part A).

### Decisions and deviations from the brief

- **dynamicParams: proved first, no change.** With a stub `[id]/page.tsx` that reads `cookies()`, `next build` lists
  `ƒ /[locale]/businesses/[id]` (dynamic) and `next start` answers `/businesses/<uuid>` and `/en/businesses/<uuid>` with
  200 and the id in the HTML, and `/nothing` with 404. The root layout's `dynamicParams` is untouched.
- `apps/web/src/auth/actions.test.ts` also asserted the default landing (`/account`); its fallback assertions changed to
  `/businesses` (the safe-`next` ones are unchanged). It is not in the brief's "Files likely touched" but is in `apps/web`
  and is part of "default `next` assertions".
- The sign-in and sign-up page tests that match the card markup now expect `data-slot="card"` (the `Card` adds it); they
  also gained a "carries `/account`, which is no longer the default" case.
- The dashboard's error state first had **no `h1`** (the approved copy had no title key that avoids naming the business);
  after the review the owner approved `Dashboard.errorTitle` and the fix pass added it as the `h1`.
- The dashboard error state's retry uses `Businesses.retry` (same wording as `Account.retry`), and the list and dashboard
  error states use `Account.signOut` / `Account.signingOut`, as the brief says.
- A test helper `src/test-support/businesses.tsx` (shared fixtures and `esc()` for React's `&#x27;`).
- `Businesses.createCta` (Part B) is not added; the empty state and the list have no create link.
- Screenshots are viewport-sized JPEGs (`captureBeyondViewport` shifted the layout in headless Chrome, so it is off). They
  were taken against throw-away users created through the sign-up page.

### Fix pass (review round, minors only)

Done in three commits after `e1eefdf`: `9286829` (API client: S-1, S-2, S-3, QA-3, QA-4), `04f377e` (components,
messages and their tests: UX-1, UX-2, UX-3, CR-4, QA-2, QA-7, QA-8, QA-11), `65596d0` (QA-1, QA-5, CR-1 and the
README). Then `f53a543` merged `origin/main` (T047, T049; no conflict).

| Finding | Commit | What |
|---|---|---|
| UX-1 | `04f377e` | The list item's name is `<span class="block ... wrap-anywhere"><bdi>name</bdi></span>`: the block inherits the page direction (a Latin name in Hebrew aligns to the start), the `<bdi>` is inline with no class or `dir`. Guard in `(list)/page.test.tsx`. |
| UX-2 | `04f377e` | Dashboard `dl` is `grid gap-4`; each pair is a `div` (`grid gap-1`, `sm:grid-cols-[9rem_1fr] sm:gap-x-8`). Asserted in `dashboard.test.tsx`. |
| UX-3 | `04f377e` | `Dashboard.errorTitle` (he "סקירה", en "Overview") is the `h1` of the dashboard error state; in both catalogues, `T046_KEYS` and the copy table; tested in he and en. |
| CR-1 | `65596d0` | README: sign-up lands on `/businesses` (the "try it locally" text too); the new directories, files and `api/envelope.ts` are in the file table. |
| CR-3 | this log | Test users created, all prefixes: `t046a_1796142596063@example.com`, `t046b_1796142596063@example.com` (nothing else; both deleted, see below). |
| CR-4 | `04f377e` | `RoleLabelKey` and the re-exported `Category`/`Role` removed from `business/labels.ts`. |
| S-1 | `9286829` | **Allowlist**, not control-character stripping: `api/envelope.ts` `describeEnvelope` logs `error.code` and `request_id` only if they match `^[A-Za-z0-9._-]{1,64}$`, else `-`. One helper shared by `api/businesses.ts` and `api/me.ts` (`me.ts` lost its own copy; its tests pass unchanged). Tests: `envelope.test.ts` (newline, CR, control, space, escape, U+2028, non-ASCII, empty, 65 characters) and a newline in the code in `businesses.test.ts`. |
| S-2 (QA-10) | `9286829` | `getBusiness` treats a 200 whose `id` differs from the requested (checked, lower-case) id as an error (logged, no name). Test. |
| S-3 | `9286829` | `redirect: "manual"` on the API fetches (`businesses.ts` and `me.ts`), and any 3xx is the error result (logged as `status=3xx redirect refused`, no location). It was a few lines, so no follow-up row (T077 is not needed). Tests for 301, 302, 303, 307, 308. |
| QA-1 | `65596d0` | `components/auth-card.test.tsx`: `mx-auto`, `w-full`, `max-w-110`, `sm:p-8` plus the card's own classes. |
| QA-2 | `04f377e` | `messages.test.ts` pins all 21 keys' he and en values to the literal approved text (and checks the table covers exactly `T046_KEYS`). |
| QA-3 | `9286829` | `constructor`, `toString`, `__proto__`, `hasOwnProperty`, `valueOf` as category and as role are refused, for the list and for one business. |
| QA-4 | `9286829` | Every log line names `/v1/businesses/{id}` (the id never appears); a body with no envelope logs `code=- request_id=-` (exact line asserted); the guard returns a copy with exactly the six fields (extra `created_by`, `secret` dropped), for the list and for one business. |
| QA-5 | `65596d0` | `route-boundaries.test.ts` also fails on a `<Suspense>` that contains `{children}` in the layouts above `[id]` and in the `[id]` layout and page, and on any `not-found.*` under `businesses/`. Sound with one care: the language switch has its own `<Suspense>` (`locale-switch.tsx`, for `useSearchParams`) that does not wrap the page, so the check is for a Suspense around `{children}`, not for any Suspense. Mutations (a Suspense around `{children}` in `[locale]/layout.tsx`; a `businesses/not-found.tsx`) each turned one test red, then reverted. |
| QA-7 | `04f377e` | The API-order test uses three businesses unsorted by id, name and `created_at` (ascending or descending). |
| QA-8 | `04f377e` | Guard for `flex flex-col` (no `grid`) on the list, `min-w-0` on each item and `wrap-anywhere` on the name block. |
| QA-11 | `04f377e` | The error-state test makes the client result carry a business named `LEAKED-NAME-XYZ` (and a `Mars/Base` time zone) and asserts neither appears, and that no `<bdi>` is in the page. |

Not changed, and why: nothing was refused. CR-2, QA-6, QA-9, CR-5 and the A12 real-stack mutation are the verifier's.
The one observation on A9 from my side (CR-5): the real-stack bodies for another user's business and a random UUID were
byte-identical after replacing the id; the malformed ids differed only in the position of two RSC flight lines and
`%2520`, which is in "How each criterion is proved" above.

Results after the fix pass, under Node 24 (before the merge): `pnpm --filter @aibos/web test` 38 files, 988 passed;
`pnpm --filter @aibos/ui test` 5 files, 110 passed; `make lint` pass; `make typecheck` pass; `make imports` 17 kept, 0
broken.

Merge of `origin/main` (T047 `f8d7ef5`, T049 `edea212`): merge commit `f53a543`, no conflict.

Test data cleanup (psql as `postgres` in the db container): before, 2 users (`t046a_1796142596063@example.com`,
`t046b_1796142596063@example.com`) and 3 businesses (the two named ones and the 120-character one); deleted 3 businesses
(`created_by` first), then 2 users; after: 0 users matching `%t046%`, 0 businesses with those names.

### `make verify` output

Run on `f53a543` (with the merge), after `make up` (`STACK: up`):

```
$ make verify
== doctor ==  ... == lint ==  All checks passed!   == typecheck ==  Success: no issues found in 67 source files
== imports ==  Contracts: 17 kept, 0 broken.
== test ==  875 passed, 1 warning (api);  packages/api-contracts 5 passed;  packages/ui 5 files, 110 passed;
            apps/web 38 files, 988 passed
== secrets-guard ==  == secrets ==
== integration ==  740 passed, 1 skipped, 3 warnings in 247.70s
== tenant-isolation ==  210 passed, 1 warning in 51.94s
== contract-check ==  contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  Route (app): ... ƒ /[locale]/businesses  ƒ /[locale]/businesses/[id] ...
RESULT: pass
```

The only SKIP is `LLM replay`. The one skipped integration test is the existing skip (not from this task).

### Not done / open questions

- Proposed new copy: none. `Dashboard.errorTitle` (he "סקירה", en "Overview"), which I proposed for the dashboard error
  state's `h1`, was approved by the owner and is built in the fix pass (UX-3). The earlier "no `h1`" deviation no longer
  applies.
- Not run by me (the verifier's): the real-stack API log counts for A8/A9 (CR-2, QA-6, QA-9) and the A12 real-stack mutation
  (404 becoming 200 with `businesses/loading.tsx`). The real-stack checks in the table above were run before the fix pass
  and the merge; after it only unit tests, lint, typecheck, imports and `make verify` were re-run.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Method: read the brief (Part A, A1–A18), `CLAUDE.md`, the architecture overview, then `git diff 905b0aa..4645eef`
(code reviewed at HEAD `4645eef` with `git show`, because other panel agents were running mutation checks in this
worktree at the same time), then the build log last. Ran, under Node 24: `pnpm --filter web test` (36 files, 914
passed), `pnpm --filter @aibos/ui test` (5 files, 110 passed), `make lint` (pass), `make typecheck` (pass), `make imports`
(17 kept, 0 broken). The stack is held, so nothing touched it: no `make verify`, no `next build`, no API.
`git diff --stat 905b0aa..4645eef -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml`
prints nothing; no new dependency; no service-role use in `apps/web/src`.

Checked and found right (no finding): the id check runs before the session check and the API in both the `[id]`
layout and the page (they render in parallel, so both checks are needed); `next` is built from the validated, lower-cased
id; the API 404 for another user's business and for an unknown UUID give one `notFound()`; `loadBusiness` and
`requireUser` are React-`cache`d with primitive arguments, so a thrown `notFound`/redirect is shared too; the shape guard
checks every `BusinessView` field with `Object.hasOwn` (no prototype keys such as `toString` or `__proto__` pass); the
log lines hold a status, a code and a request id, and mask the business id in the route; a body-read timeout becomes
the error state; no `loading.tsx` above the `[id]` layout, and a later move of `businesses/` into a route group makes
`route-boundaries.test.ts` fail loudly (ENOENT) rather than pass silently; `Card` plus `sm:p-8` gives the same class set
as the old auth card; `getPathname` gives `/businesses...` in Hebrew and `/en/businesses...` in English; names are React
text in `<bdi>`; no hard-coded strings; tests would fail on the mutations the brief names (checked by reading the
assertions: `<bdi>` regex, `not.toHaveBeenCalled` on malformed ids, the counted per-request memo, the log scan).

| ID | Severity | file:line | Finding | Evidence or reproduction | Suggested fix | Status |
|---|---|---|---|---|---|---|
| CR-1 | minor | `apps/web/README.md:162`; `:39`, `:41` | The README still says sign-up lands on the account page. The file table was not updated for the new files: the `src/app/[locale]/` row does not mention `businesses/`, and the `src/components/` row does not list `businesses-view` or `business-dashboard`. No row covers `src/business/` (`id.ts`, `labels.ts`, `load.ts`) or `src/test-support/`. The new "Businesses list and dashboard" section is correct, but CLAUDE.md says a doc that disagrees with the code is fixed in the same task. | `sed -n 160,163p apps/web/README.md`: "You land on the account page, signed in." With no `next`, sign-up now redirects to `/businesses` (`auth/actions.test.ts`, "sends %j to the businesses page in both languages"). | Change line 162 to "You land on your businesses page (`/businesses`), signed in." Add the new components to the `src/components/` row and `businesses/` to the `[locale]` row. Add one row for `src/business/` and `src/test-support/`. | |
| CR-2 | minor | Task file, Build log, A9 row ("API log: see 'Real-stack log check' below") | The build log points to a "Real-stack log check" section that does not exist. So two claims have no real-stack evidence. (1) A9 (c): the API is not called for a malformed id ("no matching line in the API log"). (2) A8: layout plus page make one `GET /v1/businesses/{id}` per request. The unit test proves (2) only through a stand-in for `react.cache` (`dashboard.test.tsx:13-24`). It does not prove that Next's RSC render shares the cache between a layout and a page that render in parallel. | `grep -n "Real-stack log check" tasks/T046-business-workspace-web.md` finds only the reference in the A9 row. | Verifier, when the window opens: one dashboard request has exactly one `GET /v1/businesses/<id>` line in the API log; `not-a-uuid`, `123` and `%20` have none. Paste the counts. No code change, unless the count is 2. | |
| CR-3 | minor | Task file, Build log, A17 row and "Decisions" (screenshots) | Test users on the shared stack do not follow the brief, and their cleanup is "pending". The brief says users are made with `psql` under the prefix `t046-` (`t046-a-…@example.com`) and deleted afterwards. The build log says they were made by sign-up through the page as `t046a_…`/`t046b_…`, and that the screenshots used more "throw-away users created through the sign-up page". No email is recorded. A cleanup that filters on `t046-` matches none of them. | Build log A17: "Users `t046a_...`, `t046b_...` made by sign-up through the page … cleanup pending". | Before the PR: list every email the build created in the build log. Delete their businesses first, then the users, as the brief says, and paste the `delete` row counts. | |
| CR-4 | minor | `apps/web/src/business/labels.ts:13-14` | Dead exports. Nothing imports `RoleLabelKey` or the re-exported `Category`/`Role` types. The only importer (`businesses-view.tsx:4`, `business-dashboard.tsx:4`) takes `ROLE_LABEL_KEY`. | `grep -rnE 'RoleLabelKey\|business/labels' apps/web/src` returns only the definition and the two `ROLE_LABEL_KEY` imports. | Delete lines 13-14. The `import type { Category, Role }` stays only if it is used: `Role` is (in `satisfies`), `Category` is not. | |
| CR-5 | minor | A9 criterion; Build log A9 row | A9 says the bodies of (a) another user's business, (b) a random UUID and (c) a malformed id are identical once the id is replaced. The builder found (c) differs from (a)/(b) in the order of two flight lines (`a:E{digest NEXT_HTTP_ERROR_FALLBACK;404}`, `c:E{...}`), because (c) resolves without the API call. (a) and (b), the pair that matters for not revealing a business, are byte-identical. The difference depends only on the form of the id, not on any business. The criterion's last sentence allows this, but only once the verifier lists the difference and shows it is not about the business. | Build log A9 row. | No code change. The verifier records this difference under A9's last sentence. Making (c) identical would mean calling the API for a malformed id, which A9 forbids. | |

Not code findings, for the verifier: A12's real-stack mutation (status 200 with `businesses/loading.tsx`), A17's
cleanup and A18 (`make verify`) are pending in the build log because the stack is held. The copy points (no heading on
the dashboard error state, an empty-state sentence that asks for an action with no button until T072) are already
UX-3 and UX-4; I agree with both and do not repeat them.

Verdict: **ready for verification.** No blockers, no majors, 5 minors (CR-1 to CR-4 are small fixes; CR-5 needs no code
change).

### Security — `security-reviewer`

Scope: `git diff 905b0aa..4645eef`, Part A only. Method: read the code at `4645eef`. Ran the unit tests
(`vitest run src/api src/business src/auth src/route-boundaries.test.ts` plus the businesses, sign-in and sign-up
route tests, Node 24): 15 files, 461 passed, on a clean tree. An earlier run failed for a while because another
reviewer's mutation edits to `businesses.ts` were in the shared worktree; the code at `4645eef` was unchanged.
Wrote throw-away probes against `api/businesses.ts` in the scratchpad (not committed), including one with two
local `http` servers. Did not touch the shared stack, so A9 and A10 on the real stack rest on the builder's
evidence. **No blocker, no major, no minor.** Three notes. Each one is hardening with no attacker path today.

| # | Severity | Where | What is wrong | How to see it fail | Suggested fix | Status |
|---|---|---|---|---|---|---|
| S-1 | note | `apps/web/src/api/businesses.ts:79-84` (`describeEnvelope`; the same code is in `api/me.ts`) | `error.code` and `request_id` from the API body go into the log line unescaped, cut at 64 characters. A CR or LF in them would forge a second `[web]` line. Nobody can exploit this today: the API's codes are constants, and `resolve_request_id` (`apps/api/.../core/correlation.py:32`) only accepts `[A-Za-z0-9._-]{1,64}`. The web also never forwards a client header to the API. | Probe: a fake 500 with `code: "x\n[web] forged line"` logged `"...code=x\n[web] forged line request_id=r\r\nz"` as one argument with real newlines in it. | Keep a value only if it matches `^[A-Za-z0-9._-]{1,64}$`; otherwise log `-`. Do it once, in a helper shared with `me.ts`. Can wait for a later task. | |
| S-2 | note | `apps/web/src/api/businesses.ts:157-159` (`getBusiness`, 200 branch) | The shape guard does not check that the returned `id` equals the requested `id`. A 200 for a different business is shown under this URL. The API is trusted and answers by `business_id` under RLS, so nobody can exploit this. It would only matter if the API had a routing or caching bug. | Probe: `getBusiness(token, ID)` with a fake 200 whose `id` is another UUID returned `{status:"ok", business:{id:"ffffffff-…"}}`. | Return `error` (and log it) when `business.id !== id`. It is one line and one test. | |
| S-3 | note | `apps/web/src/api/businesses.ts:97-101` (`apiGet`) | `fetch` follows redirects (the default). The token is safe: undici drops `authorization` on a redirect to another origin. But a redirected answer would be accepted as the API's own answer. On a same-origin redirect the token goes along, which is expected. | Probe with two local servers: the "API" answered `307` to `http://localhost:<other>/steal`. The other server got `authorization: undefined`, and the client returned `{status:"ok", businesses:[]}` with that server's body. | Add `redirect: "error"` (the API has no redirecting routes the web uses), so a redirect becomes the error state. Optional. | |

What I tested and found sound (no finding):

- **Session check and redirects.** Both the list layout and the list page call `requireUser(locale, "/businesses")`, which is cached for the request. The `[id]` layout and page run the UUID check first, then `requireUser`, then the API. The `next` path is always `/businesses/<parseBusinessId(raw)>`: canonical, lower case, and it passes `safeNextPath`'s segment rule. It is never the request path. A 401 from the API with a valid Supabase session does not loop: the sign-in page shows the form to a signed-in user and does not redirect them. Changing `DEFAULT_NEXT_PATH` to `/businesses` leaves the path rules alone. `next-path.test.ts` still refuses `//evil.example`, `/.//evil.example` and `https://evil.example`.
- **Token and caching.** The token is only in the `authorization` header of a server-only module (`import "server-only"`). Requests use `cache: "no-store"`. Every page reads cookies, so each render is per user (the builder's `next build` lists `ƒ /[locale]/businesses/[id]`). No logged argument ever holds the token or a business name: the 200-with-bad-shape lines are fixed text, and the route is logged with `{id}`. The tests cover this, and the builder's mutation test showed they catch a token being logged. Session-check code from earlier tasks (T028), which this diff does not change, logs only a description of the error.
- **Shape guards.** `toBusinessView` checks every field, uses `Object.hasOwn` to look up the category and role tables (so `__proto__` or `constructor` do not pass), requires `id` to be a UUID, and returns a copy holding only the known fields. `toBusinessList` refuses the whole list if one item is bad. Links and `href`s use only the id once it has passed the guard.
- **Indistinguishable 404s.** "Not yours" and "does not exist" both reach `notFound()` through the same `not_found` result. A malformed id reaches `notFound()` in both the layout and the page before the session check or any `fetch`, so the page is safe even if Next renders it alongside the layout. The unit tests (`dashboard.test.tsx` MALFORMED) cover this. In the builder's A9 bodies, A's business and a random UUID are byte-identical. The malformed bodies differ only in the order of the flight lines, and that difference reveals nothing about any business. A signed-out user with a malformed id gets a 404, which only reveals the id format.
- **No loading boundary above the decision.** `route-boundaries.test.ts` walks `app/`, `[locale]/`, `businesses/` and everything under `businesses/` (including `[id]/`). The only `loading.tsx` in that tree is `(list)/loading.tsx`, which wraps the list page only, below its own session-check layout.
- **No service-role key.** Grepping `apps/web/src` for `service_role`, `SERVICE_ROLE` and `SECRET_KEY` outside tests finds nothing. The web decides no access: it forwards the user's own token and shows the API's answer.
- **Untrusted names.** Names are rendered only as React text: inside `<bdi>` in the list, and through `t.rich("title", { name: () => <bdi>{name}</bdi> })` on the dashboard. The name is a child of a chunk function, never part of the ICU message, so ICU syntax in a name is not parsed. There is no `dangerouslySetInnerHTML` in `apps/web/src` or `packages/ui/src`. The page title holds no name. The guard does not refuse bidi or control characters. A probe returned `ok` for `"‮abc\u0000"`. This is acceptable: the API's `_clean_name` refuses them on write, and `<bdi>` plus React escaping contain them on output.
- **Dashboard error state.** It holds only `Dashboard.loadError`, a retry `<a>` to `/businesses/<validated id>`, and sign-out. It has no name and no API detail, and the page title is the generic one. The error state is the same whether the business is yours or not: it appears only when Auth or the API is down, and the API's 404 for a business that is not yours comes first. The `[locale]/error.tsx` boundary does not render `error.message`.

Verdict: **ready** from security. 0 blockers, 0 majors, 0 minors, 3 notes (S-1 to S-3, optional hardening).

### QA — `qa-reviewer`

Method: read the brief's test plan and Part A criteria, the diff `905b0aa..4645eef`, every new test file, and the build log last.
Ran `apps/web` vitest (36 files, 914 tests) and `packages/ui` vitest (5 files, 110 tests): both green, same counts as the build log.
Did not run `make verify`, `make lint`, `next build` or anything that touches the stack (held). Ran about 60 mutation checks on the
sources and the message files, each restored with `git checkout -- <file>`; `git status` after them shows only this task file
(edited by the other panel agents). Layers match `testing.md` and the brief: unit/component plus the structure test; no database
rule or tenant-isolation test is needed (no API or SQL change); no Playwright (T013).

**Mutations that went red (the tests are real):** UUID check dropped in layout and in page (10 red each), raw id instead of the
validated one (13), API 404 turned into the error state (2), API 401 not redirecting in `loadBusiness` and in the list page (4, 2),
`AuthUnavailableError` rethrown (2), session path not lower-cased (12), `cache` removed from `loadBusiness` (2: the "one API
call" test), locale check dropped (1), the layout ignoring the error result (4), list layout without `requireUser` (7), list `PATH`
changed (3), body or token or raw error message added to a log line (2 each, in both calls), a field dropped from the shape guard
(`created_at`, `time_zone`: 1 each), `no-store` or the timeout signal removed (2 each), 404 mapping removed (1), id guard in
`getBusiness` removed (1), `bdi` removed or time zone not `dir="ltr"` (8), role label wrong (8), retry `href` wrong (1 to 2), sign-out
removed (2), `role="alert"` or `role="status"` removed (2 each), `Card` padding changed (1), `Dashboard.title` losing `<name>` (5), an
empty message (2). A12: `loading.tsx` added in `app/`, `[locale]/`, `businesses/`, `[id]/` (also as `.js`) goes red each time
(1 to 2 tests); moving `businesses` out of `[locale]` makes `readdirSync` throw, also red.

**Judgement on the points asked:**

- **A6 (client layer for each failure cause, page for `{status:"error"}` only): enough.** The client test is `describe.each` over
  both calls, so the list and the get each get 500, 503, 422, refused connection, timeout, non-JSON, `API_BASE_URL` not an origin, and
  the shape cases (list: no `businesses`, null, not a list, unknown category, unknown role, non-UUID id, missing name, wrong-type name,
  missing time zone, missing `created_at`, one bad item among good ones, a non-object item; get: null, a list body, unknown category,
  unknown role, non-UUID id). The page maps the typed `error` result to the alert state in he and en, and both unions are closed
  by `tsc`, so a cause cannot reach the page in some other shape. Two small holes are in QA-3 and QA-4. A test that runs the real
  client against a fake `fetch` inside a page test would be neater, but would not catch anything the two halves miss.
- **A9 (indistinguishable not-found): the unit layer is right, the byte comparison is real-stack only, as the brief says.**
  `dashboard.test.tsx` proves, for layout and page, that the malformed table (8 values, including `%20`, `" "` and a trailing `\n`)
  gives the 404 digest with zero session and API calls, that an API 404 gives the same digest, and that a bad locale does too.
  Both routes end in `notFound()` from the same layout, so they share the one `[locale]/not-found.tsx`. The byte equality (14 bodies,
  with two flight lines moved for the malformed ids) rests on the builder's real-stack run; the verifier must repeat it (QA-6).
- **A12 (structure test): sound for what it names.** It covers `app/`, `[locale]/`, `businesses/`, `[id]/` and recurses under
  `businesses/`, accepts only `(list)/loading.tsx`, and fails closed when a directory is missing. The builder's mutation is
  confirmed (I ran four variants). Residual: QA-5.
- **A7 (no token, no name in logs): sound.** The "never logs" case runs three failures per call (500 with a name and a list in the
  body, a 200 with a bad shape that carries a name, a network error whose message holds `Bearer <token>` and a name) and asserts
  `SECRET-SIGNATURE`, `Bearer` and `SECRET-NAME` are in none of `log.mock.calls`. All three log-the-secret mutations went red. Residual: QA-4.
- **A13 (`T046_KEYS`): complete and correct, but weak on content.** The 20 keys equal the 20 added in both catalogues
  (Businesses 9, Categories 5, Dashboard 6). It checks presence only. See QA-2.
- **A2 (Card adoption): unit-level coverage is thin; evidence is real-stack.** See QA-1.
- **A3 and A17 real-stack only:** matches the brief's test plan (A3 has the unit half: `next-path.test.ts`, both page tests, and
  `auth/actions.test.ts` for sign-in and sign-up in both languages; the real-stack half is "ends on `/businesses`", which a unit
  cannot show). A17 is real-stack by definition. The build log says A17 cleanup is pending: the verifier must confirm no `t046` user
  or business is left.
- **Build log's mutation checks:** four of the six listed ones were run; the two skipped (`formData` forwarding, API before
  `requireUser` in an action) are Part B and have no code to mutate, which is correct. Their result lines match what I saw
  (UUID check: 10 red; `loading.tsx`: 2 red; log token: 2 red; remove `bdi`: 2 red here, 2 in the log).

| ID | Severity | file:line | Finding | Evidence | Suggested test | Status |
|---|---|---|---|---|---|---|
| QA-1 | minor | `apps/web/src/components/auth-card.tsx:8` | A2 has no unit guard for the classes the task changed. `AuthCard` now relies on `cn` merging `p-5` and `sm:p-8`, `mx-auto`, `w-full`, `max-w-110`; the sign-in and sign-up page tests only look for `bg-card`, `border`, `rounded-xl` and `data-slot="card"`. The only proof the padding, width and centring are unchanged is the builder's one-time computed-style diff (values listed in the build log, the diff output itself not pasted). | Removing ` sm:p-8`, ` max-w-110`, `mx-auto ` or ` w-full` from `AuthCard`: 914 of 914 tests still pass. (Changing `Card`'s `p-5` is caught by `card.test.tsx`.) | In `sign-in/page.test.tsx` (and sign-up), extend the card case: the class list contains `mx-auto`, `w-full`, `max-w-110`, `p-5` and `sm:p-8`. Verifier: re-run the computed-style table on `main` and on the branch, paste both. | |
| QA-2 | minor | `apps/web/src/messages.test.ts:129-160` | The approved Hebrew copy is not pinned, and the page tests compare the page against the catalogue itself, so they cannot notice a wrong string. `T046_KEYS` checks that keys exist, and only `Categories.barbershop` is pinned. The owner approved the text and will check it from screenshots, but a later edit that puts English or the wrong word in `he.json` passes. | `he.json` `Businesses.title` set to "My businesses": all 914 pass. `Categories.other` set to "סלון שיער": all 914 pass. (An empty value and a missing `<name>` tag are caught.) | One loop over `T046_KEYS`: the Hebrew value contains a Hebrew letter (except the product name inside `pageTitle`), the English value has none, and the two differ. Pinning the exact owner-approved strings is stricter but fights the "edit the message files only" rule; the loop does not. | |
| QA-3 | minor | `apps/web/src/api/businesses.ts:49-50`, `businesses.test.ts:151-161` | The shape guard's "known code" check is only tested with `clinic` and `admin`. An inherited property name passes if the own-property check is weakened. | `isOwn` changed to `key in table`: all 914 pass (`category: "constructor"`, `"toString"` or `"__proto__"` would then be accepted and rendered as a missing message). | Add `["a prototype key as category", { businesses: [view({ category: "constructor" })] }]` and `["... as role", ... "toString"]` to the list and get tables. | |
| QA-4 | minor | `apps/web/src/api/businesses.test.ts:116-131`, `:166-176` | Three small log and guard holes. (a) The "never logs" case does not assert the business id stays out of the log; `logRoute` replaces it on purpose, nothing pins that. (b) The guard returns a copy of the six fields, but no test sends an extra field and checks it is dropped; `toEqual(view())` cannot tell a copy from the original. (c) The `code=-` / `request_id=-` fallback (a 502 with an HTML body or a JSON body without an envelope) and the 200 non-JSON log line content are not asserted: only the count of 1. | `logRoute` returning the full route: 914 pass. `return value as BusinessView;` in `toBusinessView`: 914 pass. | (a) `expect(logged()).not.toContain(ID)` in the "never logs" case; (b) a 200 body with `created_by: "u1"` and `email`, expect the result to equal `view()`; (c) a 502 with `<html>` returns `error` and one line containing `status=502 code=- request_id=-`. | |
| QA-5 | minor | `apps/web/src/route-boundaries.test.ts:25-35` | A12 guards the file `loading.*`, not the thing that causes the 200. A `<Suspense>` in `[locale]/layout.tsx` or in a layout above `[id]` (or a loading file in a route group that a later task wraps around `businesses/`) starts the response before `notFound()` runs, with the same effect and no red test. The builder's note that "real-stack mutation pending" is the verifier's job; until it is run the 404 status has no automated guard other than this file. | Not run (a mutation here needs `next start`). By reading: the test lists only files named `loading.*` in four directories and under `businesses/`. | Add a scan: no `Suspense` import or `<Suspense` in `app/[locale]/layout.tsx`, `businesses/[id]/layout.tsx` or their parents; and a check that no `not-found.*` exists under `businesses/` (a dashboard-specific not-found page would make the three cases of A9 differ). T013 should carry the real status check (`/businesses/<random uuid>` is 404) as the brief says. Verifier: run the A12 real-stack mutation once and paste the 200. | |
| QA-6 | minor | task file, Build log A9 row | The A9 row ends "API log: see 'Real-stack log check' below", and no such section exists in the build log. The brief's A9 (c) asks for "no matching line in the API log" for the malformed ids on the real stack; the build log has only the unit half of that. The byte comparison also departs from the brief's "three bodies identical": the malformed ids differ in the position of two flight lines, which the builder normalised away. The explanation is plausible (they resolve without waiting for an API call) and does not depend on the business, but it is the builder's word. | `grep -n "Real-stack log check" tasks/T046-business-workspace-web.md` finds only the pointer. | Verifier: for `not-a-uuid`, `123`, the hyphenless id, `%20`, curl as B, then show the API log has no `GET /v1/businesses/<that>` line; repeat the `sed`+`diff` and paste the output, listing the two flight lines as the only difference. | |
| QA-7 | minor | `apps/web/src/app/[locale]/businesses/(list)/page.test.tsx:95-118` | "In the API's order" is weaker than it reads. The two businesses have ids `0a1b…` and `1111…` (ascending) and the same `created_at`, so a component that sorts by id, or by `created_at`, passes. A name sort fails only because the Hebrew name is first. | `businesses-view.tsx`: `[...businesses].sort((a, b) => a.id.localeCompare(b.id)).map(...)` and the same sorted by `created_at` descending: 914 pass. | Give the first business the larger id and the later `created_at`, so id order and time order both disagree with the API order. | |
| QA-8 | minor | `businesses-view.tsx:25,28`, `business-dashboard.tsx:20` | The 120-character name fix (`wrap-anywhere`, `min-w-0`), which the builder found failing on the real stack (list 1241 px wide), has no unit guard. A15's check is real-stack only and runs once. | Removing `wrap-anywhere` from the list name, or from the dashboard `h1`, or `min-w-0` from the `li`: 914 pass. | A render test with a 120-character name asserting those classes are on the elements that hold it (cheap; the real measurement stays as the brief's). | |
| QA-9 | note | `apps/web/src/business/load.ts:23`, `dashboard.test.tsx:12-27` | The "one API call per request" test uses a stand-in for React `cache` (a Map reset per test). It proves `loadBusiness` is the only caller and that its arguments are primitives; it cannot prove that Next shares the cache between a layout and a page. The build log has no real-stack count. | Removing `cache` is red (good), but the real-stack behaviour is assumed. | Verifier: one dashboard request, then count `GET /v1/businesses/<id>` lines in the API log: expect 1. | |
| QA-10 | note | `apps/web/src/api/businesses.ts:63` | The client never checks that the returned `id` equals the requested one (A9 relies on the API for isolation, which is correct). A defensive `business.id === id` would turn an API bug into the error state rather than showing another business. Not required by the brief. | By reading; no test covers a 200 with a different id. | Optional: `getBusiness` returns `error` when the body's id differs from the requested id; one table row. | |
| QA-11 | note | `dashboard.test.tsx:196` | The "no business name anywhere" assertion on the error state is vacuous: the mocked result is `{status:"error"}`, which carries no name, so `not.toContain("סלון דנה")` cannot fail. The real guarantee is the component taking no business. | By reading. | Optional: make the mocked session or load return a business first and then an error, or assert the error component's props type. | |
| QA-12 | note | Build log A18, "make verify output" | `make verify` is not run yet ("pending: waits for the orchestrator's window closed"), so A18 (gate, `RESULT: pass`, boundary diff) and the stage list are unproven. `make lint` for A13 is also only claimed. The new test files are inside the `include` globs (`apps/web/src/**/*.test.{ts,tsx}`, `packages/ui`) and ran in my runs, so collection is fine. | I ran the two vitest suites only. | Verifier: `make verify` after the window, with the stage list; confirm only `SKIP LLM replay` is skipped and that the boundary `git diff --stat` prints nothing. | |

Not found, checked: the 401, 404, 422 and 500 mappings; the id check order (before the session check and the API) in layout and page;
`next` built from the lower-cased id; the Auth-unavailable state with no redirect and no API call in the list and the dashboard; the
four roles and five categories each shown by label and never as a code; names as text (a `<img onerror>` name stays escaped); no
service-role key in `apps/web/src`; no real network or model call in any new test (`fetch` is always a fake, the timeout is a rejected
`TimeoutError`, no sleeps, no wall-clock dependence, no database); tests are independent (mocks reset in `beforeEach`).

Verdict: ready. 0 blockers, 0 majors, 8 minors (QA-1 to QA-8), 4 notes (QA-9 to QA-12). The tests are real: every behaviour mutation
that matters to a criterion went red. The minors are cheap hardening and verifier hand-offs; none is needed to merge, and QA-6 and
QA-12 are evidence the verifier must produce.

### UI/UX — `ux-reviewer`

Method: reviewed the diff, the builder's screenshots (he and en, 390 and 1280 px, every state) and the design
(`docs/design/README.md`). Did not run the app (the shared stack is held); nothing was started, so there is nothing to clean up.
No blockers and no majors. RTL, logical CSS, i18n parity, `<bdi>`, the LTR time zone, alerts, landmarks, the focus ring and
the 44 px controls all check out in the screenshots and the code.

| ID | Severity | Screen and state | Finding | Evidence | Suggested fix |
|---|---|---|---|---|---|
| UX-1 | minor | List, Hebrew page with a Latin name (and English page with a Hebrew name) | The name is `<bdi className="block">`. A block `bdi` takes its own direction from its first strong character, so `text-align: start` resolves against that direction. In Hebrew, "Dana Nails" sits at the left edge of its card while "סלון דנה" and the category line below it sit at the right. In English the mirror happens. The two cards in one list line up differently, and the name does not line up with its own category line. | `tasks/evidence/T046/list-two-he-1280.jpg`, `list-two-he-390.jpg`, `list-two-en-1280.jpg`; `apps/web/src/components/businesses-view.tsx:28` | Keep `<bdi>` inline and put it inside a block that inherits the page direction, for example `<span className="block text-base font-medium wrap-anywhere"><bdi>{name}</bdi></span>`. Then every name starts at the page's start edge. Add a test that the block is not the `bdi`. |
| UX-2 | minor | Dashboard, found state, 390 px | The details card is a `dl` with one uniform `gap-y-4` (16 px) between label and value and between one pair and the next. Stacked on a phone, "Time zone / Europe/London / Business type / Nail studio / Your role / Owner" is six evenly spaced lines. The label-value pairing is not visible. | `tasks/evidence/T046/dashboard-en-390.jpg`, `dashboard-he-390.jpg`; `apps/web/src/components/business-dashboard.tsx:24` | Wrap each `dt`/`dd` pair in a `div`: about 4 px between label and value, 16 px between pairs. Use `sm:grid-cols-[max-content_1fr]` with `display: contents` on the pair divs, or a subgrid, to keep the two-column layout from 640 px. |
| UX-3 | minor | Dashboard, error state | No `h1`. It is the only error state of the three (list error, dashboard error, not-found) with no heading; a screen-reader user who navigates by headings finds none, and visually the page opens on an orphan sentence while the list error opens on a title. Judgement below: a heading is needed. | `tasks/evidence/T046/dashboard-error-he-390.jpg` against `list-error-he-390.jpg`; `business-dashboard.tsx:48-52` | Add `Dashboard.errorTitle` (he "סקירה", en "Overview"), once the owner approves it, as an `h1` above the alert, same classes as the list error. |
| UX-4 | minor | List, empty state | The text says "start by creating your first one", but there is nothing to press: no button or link (the create form is T072, by design). A salon owner who signs up for the first time lands here and is told to act with no way to act. The same page is the default landing for every new user. | `tasks/evidence/T046/list-empty-he-390.jpg`; `businesses-view.tsx:20` | No code change needed in this PR if T072 lands before the owner tries it. Otherwise merge T072 first, or tell the owner this empty state is a dead end until then. Raise it in the Outcome. |
| UX-5 | minor | Dashboard, all found states | There is no way back to the list. The header has the product name and the language switch only, and the dashboard has no link. The 404 and the error state do not link back either: the not-found button goes to the home page, and the error state offers retry and sign-out. Until the T073 sidebar lands, the only way back is the browser Back button. | `tasks/evidence/T046/dashboard-he-1280.jpg`, `dashboard-error-he-390.jpg` | Accept for this PR and record that T073 closes it, or add a "my businesses" link as a new owner-approved key. Not a requirement. |

Observations for the owner (wording and content, not requirements):
- The dashboard shows the time zone as a raw identifier (`Asia/Jerusalem`, `Europe/London`). A salon owner may prefer a friendly
  name ("ישראל"), but that is a content decision; the build is correct for what the API returns.
- The Hebrew role label "צוות" for `operator` is a broad word; "מפעיל/ה" would be literal. Owner's call (copy is approved, no change requested).
- The loading state is one grey line at the top of an otherwise empty page, with no skeleton and no heading. It is fine for a
  server-rendered page that answers fast; no finding.

Verdict: ready, with five minors the owner can accept or send back. Judgement on the open copy point: a heading is
needed (UX-3). Recommended wording `Dashboard.errorTitle`: he "סקירה", en "Overview". It matches the prefix of `Dashboard.title`
and the page title, names no business (A11), and gives the state the same shape as the list error.

### Fix pass check (task-session orchestrator, 2026-12-01)

One review round; no blocker or major from any panel agent. Every minor and note went to the
builder in one fix pass. I read the fix diff (`e1eefdf..65596d0`) against each finding:

| Finding | Result |
|---|---|
| UX-1 list name alignment | fixed in `04f377e` (block inherits page direction, inline `<bdi>` inside) |
| UX-2 dashboard pairs | fixed in `04f377e` (one `div` per pair, `gap-1` inside, `gap-4` between) |
| UX-3 dashboard error `h1` | fixed in `04f377e` (`Dashboard.errorTitle`, owner-approved he "סקירה" / en "Overview") |
| UX-4 empty state with no create button | accepted by the owner (option (a)); recorded under Owner approval and in the Outcome draft |
| UX-5 no way back from the dashboard | accepted until T073; recorded in the Outcome draft |
| CR-1 README | fixed in `65596d0` |
| CR-2 real-stack API call counts (A8, A9) | verifier |
| CR-3 test-user emails and cleanup | fixed in `380ef12` (Build log lists both emails; cleanup counts pasted) |
| CR-4 unused exports | fixed in `04f377e` |
| CR-5 malformed-id body difference | verifier records it under A9 |
| S-1 log injection | fixed in `9286829` (`api/envelope.ts` allowlist `^[A-Za-z0-9._-]{1,64}$`, else `-`; shared with `me.ts`) |
| S-2 / QA-10 answer for another id | fixed in `9286829` (`business.id === id` or error) |
| S-3 redirects | fixed in `9286829` (`redirect: "manual"`, any 3xx is the error result, tested 301/302/303/307/308); no follow-up row needed |
| QA-1 AuthCard classes | fixed in `65596d0` |
| QA-2 copy pinned | fixed in `04f377e` (`messages.test.ts` compares all 21 keys to the approved text) |
| QA-3 prototype keys | fixed in `9286829` |
| QA-4 log route, copy of six fields, `code=-` | fixed in `9286829` |
| QA-5 Suspense / not-found above `[id]` | fixed in `65596d0` (structure test, mutation-checked) |
| QA-6 / QA-9 real-stack evidence | verifier |
| QA-7 API order | fixed in `04f377e` |
| QA-8 wrap guard | fixed in `04f377e` |
| QA-11 non-vacuous leak check | fixed in `04f377e` |
| QA-12 `make verify` | builder ran it on the merge `f53a543`: `RESULT: pass`; the verifier re-runs it |

---

## Verification — written by `verifier`

Part A only (A1–A18). Head `9fa2a04` (includes the merge of `origin/main` at `f53a543`). Node 24.22.3. Real stack: shared
Supabase (`make up`, `STACK: up`), an API on 127.0.0.1:8156 (`uvicorn --factory aibos_api.app:create_app`, log kept), the
web as `next start` on 3156 (API at 8156) and a second `next start` on 3157 pointing at closed port 8157. Users
`t046v_a_*`, `t046v_b_*`, `t046v_c_*` made through the sign-up page; headless Chrome over CDP from scratchpad scripts (not
committed). Raw outputs of the real-stack runs: `tasks/evidence/T046/verifier-real-stack.txt`.

### `make verify` (on `9fa2a04`, after `make up`)

```
$ make verify
== doctor ==  == lint ==  All checks passed!  == typecheck ==  == imports ==
== test ==  875 passed, 1 warning (api);  packages/api-contracts 5 passed;  packages/ui 5 files, 110 passed;
            apps/web 38 files, 988 passed
== secrets-guard ==  == secrets ==
== integration ==  740 passed, 1 skipped, 3 warnings in 239.51s
== tenant-isolation ==  210 passed, 1 warning in 53.97s
== contract-check ==
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

Only SKIP is `LLM replay`. No stage failed, no re-run was needed.

### Criteria

| # | Result | Evidence |
|---|---|---|
| A1 | PASS | `make verify` test stage: `packages/ui` 5 files, 110 passed (includes `card.test.tsx`). |
| A2 | PASS (baseline note) | Branch card, `main > div`, `data-slot="card"`, at 390 and 1280 in he and en, sign-in and sign-up (8 captures): radius 12px, border-top 1px `rgb(44, 48, 47)`, background `rgb(31, 34, 35)`, padding-top 20px (390) and 32px (1280), width 358 and 440. Identical to the builder's pre-change capture (`auth-before.json`, Card unused, same as `main`): script printed "identical ... : true, keys 8". I did not build `main` separately; the baseline is the builder's capture. Screenshots `sign-in-*`, `sign-up-*` unchanged. Auth page and action tests are in the 988 passing. |
| A3 | PASS | Unit: in the 988 passing. Real stack: sign-up page he, sign-up page en, sign-in he, sign-in en each render `<input type="hidden" name="next" value="/businesses">`; sign-up he (no next) ended `/businesses`; sign-up en ended `/en/businesses`; sign-in he no next `/businesses`; sign-in en no next `/en/businesses`; `/sign-in?next=%2Faccount` renders `value="/account"` and ended `/account`. |
| A4 | PASS | `curl -s -o /dev/null -w '%{http_code} location=%{redirect_url}'`: `/businesses` `307 /sign-in?next=%2Fbusinesses`; `/en/businesses` `307 /en/sign-in?next=%2Fbusinesses`. The auth-unavailable unit case is in the passing suite. |
| A5 | PASS | Unit in the passing suite. `grep -n "paths\[\|components\[" apps/web/src/api/businesses.ts` gives lines 10, 12, 13, 14 (`paths["/v1/businesses"]...`, `paths["/v1/businesses/{business_id}"]...`, `components["schemas"]["Category"]`, `["Role"]`). |
| A6 | PASS | Unit in the passing suite. Screens on the real stack, text read from the page: empty he "העסקים שלי / עדיין אין לכם עסק במערכת. מתחילים ביצירת העסק הראשון." and en "My businesses / You don't have a business here yet. Start by creating your first one."; list he/en with the Hebrew and Latin names in API order, `<bdi>` in each link, hrefs `/businesses/<id>` and `/en/businesses/<id>`, labels "סלון שיער · בעלים", "סטודיו לציפורניים · בעלים" / "Hair salon · Owner", "Nail studio · Owner"; error (API closed) `role="alert"` "לא הצלחנו לטעון את רשימת העסקים." / "We couldn't load your businesses.", a plain `<a href="/businesses">` "נסו שוב" / "Try again", sign-out button "התנתקות" / "Sign out", HTTP 200, URL unchanged. Loading: the builder's `list-loading-*` screenshots, not re-shot (`loading.tsx` was not touched by the fix pass). |
| A7 | PASS (unit only) | In the passing suite (`api/businesses.test.ts`, `envelope.test.ts`). Not re-observed on the real stack. |
| A8 | PASS | Real stack as A, one full page load per dashboard, `GET /v1/businesses/<id>` lines in the API log: 1 each for the Hebrew, Latin and 119-character business in he and en (6 loads, 6 lines, all `200`). Page text he "סקירה · Dana Nails", time zone in a `dir=ltr` element "Europe/London", "תחום העסק / סטודיו לציפורניים", "התפקיד שלכם / בעלים"; en "Overview · Dana Nails", "Time zone", "Business type / Nail studio", "Your role / Owner". `h1` innerHTML `סקירה · <bdi>Dana Nails</bdi>`. Four roles: unit tests in the suite. |
| A9 | PASS, with one recorded difference | Signed in as B, he and en: A's business, a random UUID, `not-a-uuid`, `123`, UUID without hyphens, UUID plus one character, `%20`: all `404`, `text/html`, title "הדף לא נמצא – AI Business OS" / "Page not found", `noindex`. API log during the 14 requests: exactly 4 `GET /v1/businesses/<id>` lines (A's id and the random id, in each locale, all 404) and none for the five malformed ids. Bodies with the requested id replaced by `<ID>`: A's business vs random UUID byte-identical in he (sha256 24656cf0...) and en (43177d54...). The five malformed bodies have the same length as A's and equal A's **after removing two RSC flight lines** (`a:E{"digest":"NEXT_HTTP_ERROR_FALLBACK;404"}` and `c:E{...}`) from both; the only difference is where those two lines sit: at character 6790 (he) / 6800 (en) in the malformed bodies and at 12550 / 12872 in A's and the random UUID's (there the 404 resolves after the API call). The lines carry no business data. This is the CR-5 order difference; the effect is that a body can tell "id is well-formed" from "not", never whether a business exists. Full diff output in `verifier-real-stack.txt`. |
| A10 | PASS | curl signed out: `/businesses/0a1b2c3d-4e5f-6789-abcd-ef0123456789` `307 /sign-in?next=%2Fbusinesses%2F0a1b2c3d-...-ef0123456789`; `/en/...` `307 /en/sign-in?next=...`; upper-case `0A1B...EF012345678F` gave `next=%2Fbusinesses%2F0a1b2c3d-4e5f-6789-abcd-ef012345678f` (raw header `location: /sign-in?next=%2Fbusinesses%2F0a1b...678f`, lower case); `not-a-uuid`, `/en/123`, `%20`, `/en/%20` signed out: `404`. The API 401 case is a unit test. |
| A11 | PASS (real stack: network failure only) | Web with API at a closed port, signed in as C: dashboard he/en `role="alert"` "לא הצלחנו לטעון את פרטי העסק." / "We couldn't load this business.", retry `<a href="/businesses/<id>">`, sign-out button, one `h1` "סקירה" / "Overview" (fix pass UX-3), title "סקירה – AI Business OS", page contains neither "סלון דנה" nor "Dana", HTTP 200, URL unchanged. 503, 500, timeout, bad body: unit only, not re-run on the real stack. |
| A12 | PASS | Unit in the suite. Mutation on the real stack: added `apps/web/src/app/[locale]/businesses/loading.tsx` (copy of the list's), `next build`, `next start`: B signed in, A's business, random UUID, `not-a-uuid`, and `/en/` A's business all became **HTTP 200** (the 404 page text, with the `role="status"` loading label in the body), and signed-out `/businesses/<uuid>` became `200` instead of `307`. `vitest run src/route-boundaries.test.ts` with it present: `13 tests | 2 failed` ("has no loading file directly in app/[locale]/businesses/", "keeps the list's loading state in a group of its own"). Reverted (`rm`), rebuilt, restarted: the same four requests give `404` x4 and signed-out gives `307`. `git status` shows no source change. |
| A13 | PASS | `make lint` (in `make verify`) passed; `messages.test.ts` in the 988 passing. Copy check: the strings read from the screens match the Copy table exactly: `Businesses.title`, `empty`, `roleOwner`, `loadError`, `retry`, `Categories.hair_salon`, `nail_studio`, `Dashboard.title` ("סקירה · <name>"), `timeZone`, `category`, `role`, `loadError`, `errorTitle`, `pageTitle` (he and en). The other keys (roleAdministrator, roleOperator, roleViewer, barbershop, beauty_salon, other) are pinned by `messages.test.ts` (QA-2), not seen on a screen. |
| A14 | PASS | `physical-classes.test.ts` and `design-rules.test.ts` are in the web suite, 38 files 988 passed. |
| A15 | PASS | Fresh screenshots (this pass): `list-empty-*`, `list-two-*`, `list-error-*`, `dashboard-*`, `dashboard-error-*`, `dashboard-not-found-*` for he/en at 390 and 1280; `dashboard-long-name-he-390`, `dashboard-long-name-en-390`, `list-long-name-he-390`. `list-loading-*` is the builder's (state unchanged). At 375 px `scrollWidth === clientWidth` (375, 375) on: list empty (he, en), list with two (he, en), list with the 119-character name (he, en), list error (he, en), dashboard (he, en), dashboard with the 119-character name (he, en), dashboard error (he, en), dashboard not-found (he, en). |
| A16 | PASS | He, 1280, list of three: Tab stops are the language switch, then the three business links in order; each `outline: solid 2px rgb(63, 185, 132)`, offset 2px, `:focus-visible` true; link text contains the name ("סלון דנה | סלון שיער | · | בעלים", "Dana Nails | ...", "שם ארוך מאוד ..."). Screenshots `focus-list-tab1..3-he-1280.jpg` (= business 1, 2, 3; re-shot, so the numbering differs from the builder's, which began at the language switch). The error-state stops (retry, sign-out): the builder's `focus-list-error-tab2..3-he-1280.jpg`, not re-shot. |
| A17 | PASS | A (made with `POST /v1/businesses`, three businesses) signed in with no `next`: landed `/businesses`; list shows them; opened each dashboard (200). B signed in opening A's dashboard: 404 (A9). The error and session-survival step was done with C (same flow, two businesses): the web on the closed API port showed the list error state; the same browser then opened the normal server's `/businesses` and saw the two businesses without signing in again. |
| A18 | PASS | `make verify` `RESULT: pass`, only `SKIP LLM replay`. `git diff --stat origin/main...HEAD -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml` prints nothing (origin/main is now `71e0aa4`; the three-dot diff is from merge-base `58f7bcf`). |

Passed 18, failed 0, not verified 0. Qualifiers: A2's baseline is the builder's capture; A7 and the 503, 500, timeout and bad-body cases of A11 are unit-only.

### CR-2 / QA-6 / QA-9 API-log counts

From the API server log (`GET /v1/businesses/<id>` lines): per full dashboard request, 1 (6 loads of existing businesses as A, 1 line each; the 4 requests with valid UUIDs in the A9 pass as B, 1 line each, 404). For the malformed ids `not-a-uuid`, `123`, `%20` (he and en, as A and as B), the UUID without hyphens and the UUID plus one character (as B): 0 lines, status 404 each time.

### Two things not in the brief

1. Own business with an upper-case id and with a trailing slash, signed in: `/businesses/F7823348-5A73-...` showed the dashboard (200, "סקירה · Dana Nails") and stayed at the upper-case URL (no redirect to the canonical lower-case URL); `/businesses/<id>/` ended at the URL without the slash and showed the dashboard (200). Neither is a defect against the brief; the upper-case case is a note.
2. Sign-out from the list error state: with the web on the closed API port, clicking "התנתקות" went to `/sign-in`, and `/businesses` on the normal server then gave `/sign-in?next=%2Fbusinesses`. Works.

### Cleanup

Servers on 8156, 3156, 3157 stopped (0 listeners); `apps/web/.next` removed; `git status` clean apart from this section and the evidence files. Test data deleted with `psql -U postgres` (businesses first):

```
before: users=3 businesses=5
DELETE 5
DELETE 3
after: users=0 businesses(created_by t046v)=0 my-test-names-left=0
```

Definition-of-done lines not met (Part A, `ui`): none that the verifier owns. Not yet true because they belong to later stages: the pull request, green CI and the Outcome section. Known and accepted, not mine to fail: the empty state has no create button until T072 (owner option (a)), and there is no way back from the dashboard to the list until T073 (UX-5).

---

## Outcome — written by the orchestrator

- Merged as: #68 (1df4b09), squash, 2026-12-01. CI `verify` green on head 1add18c (https://github.com/giladmeidan/ai_recepcionist/actions/runs/46702052225); the orchestrator's own `make verify` on 1add18c: `RESULT: pass`, only `SKIP LLM replay` (T104). GitGuardian flagged a "Generic Password" at `tests/integration/test_job_role.py:377` (T047's file, carried in by the merge of `main`): a false positive (`"postgres"` is a database name, the password is `secrets.token_hex`); GitGuardian is not a required check. Rows T072–T075 added to the board as proposed below.
- Follow-up tasks created (proposed, for the orchestrator to add to the board). The split rows,
  numbered by the orchestrator (2026-12-01), take their brief from this file's Part B and Part C
  sections:
  - T072 | Create-business page (split from T046, Part B): form with name, time zone
    (`Asia/Jerusalem` preselected) and category, server action repeating the API's checks, error
    mapping, pending, the list's create call to action (`Businesses.createCta`); criteria B1–B12 and
    copy rows B in `tasks/T046-business-workspace-web.md` | `ui` `security` | T046 | `apps/web` | todo
  - T073 | App-shell sidebar (split from T046, Part C): 232 px on the start side, end border,
    stacked at phone widths; product mark and name, business name and category, "תפעול יומי" /
    "סקירה", "כל העסקים"; the header moves out of the root layout; criteria C1–C9 and copy rows C in
    `tasks/T046-business-workspace-web.md`. Also gives the dashboard a way back to the list
    (ux-reviewer UX-5) | `ui` | T046 | `apps/web` | todo
  - T013 gains T072 in "Depends on" (not T073).
  - T074 | Sidebar shows the business's city once the Brain has an address (after T101); until
    then it shows the category (T046 Q4) | `ui` | T101, T073 | `apps/web` | todo
  - T075 | Account and sign-out entry in the app shell (account page link and sign-out from the
    sidebar or header; today sign-out is only on `/account` and in error states) (T046 Q7) | `ui` |
    T046 | `apps/web` | todo
- Known gap accepted (owner, 2026-12-01, option (a)): until T072 merges, the `/businesses` empty
  state (the default landing of every new sign-up) has no create button; T072 starts right after
  T046 merges. Also until T073: no way back from a dashboard to the list except the browser
  (ux-reviewer UX-5).
- Owner observations from the ux-reviewer, no row proposed: the dashboard shows the raw IANA zone
  (`Asia/Jerusalem`), and a friendly name is a content call; "צוות" for `operator` is broad. A
  verifier note, not a defect against the brief: an own business opened with an upper-case id
  shows the dashboard at that URL with no canonical redirect (the API answers lower case; `next`
  is lower-cased).
- Proposed HANDOFF lines:
  - T046 (Part A) merged: signed-in users land on `/businesses` (sign-in and sign-up with no
    `next`), see their businesses, and open `/businesses/<id>`, a read-only overview (time zone,
    category, role). Another user's id, a random UUID and a malformed id give the same 404 page.
    Shared `Card` in `packages/ui`; the auth card uses it.
  - Until T072: no create button on the empty state; make a business through the API
    (`POST /v1/businesses`) to try the list and dashboard. Until T073: no sidebar, and no way back
    from a dashboard except the browser.
  - The dashboard must never get a `loading.tsx` or a `<Suspense>` around `{children}` above
    `[id]`: it turns every 404 into a 200 (`route-boundaries.test.ts` guards it, and the verifier
    proved the 200 on the real stack).
  - API errors are logged through `apps/web/src/api/envelope.ts` (an allowlisted `code` and
    `request_id`); API fetches use `redirect: "manual"`, and a 3xx is the error state.
- Docs, rules or skills changed because of what we learned: `apps/web/README.md` (routes, files,
  the sign-up landing); `packages/ui/README.md` (`Card`).
