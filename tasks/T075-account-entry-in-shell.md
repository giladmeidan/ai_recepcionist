---
id: T075
title: Account and sign-out on every signed-in page; the language switch keeps the create form
group: phase-0
track:
tags: ui
depends: T073 (must be merged first: `HeaderFrame`, `AppSidebar`, `AllBusinessesLink`), T072 (done), T092 (merged before T073)
touches:
status: done
lane:
branch: task/T075-account-entry-in-shell
pr: 84
done: 2026-12-02
waits:
spend:
---
# T075 — Account and sign-out in the app shell, and a language switch that keeps a half-filled create form

| | |
|---|---|
| Phase | 0 — Foundation (M0); not on the exit path |
| Tags | `ui` |
| Depends on | T073 (must be merged first: `HeaderFrame`, `AppSidebar`, `AllBusinessesLink`), T072 (done), T092 (merged before T073) |
| Branch | `task/T075-account-entry-in-shell` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

From every signed-in page the owner can open their account and sign out. Today sign-out is only on `/account`, which nothing links
to, and in error states. And switching language on the create page keeps what was typed; today it is lost without a warning.

It serves product plan WS-1 (sessions) and WS-2, and makes the Phase 0 demo usable by hand: an owner can leave. No exit criterion needs it.

### Where it comes from

- T046 Q7 (2026-12-01): "account and sign-out entry in the shell", because the design's sidebar and today's header have neither.
- T072 UX-9 (2026-12-01): the language switch is a plain link to the same path in the other locale, so a half-filled create form
  (name, time zone, category) is gone after a mistaken tap on "English".

### Constraints for every agent on this task

- **Start only after T073 is merged** and the orchestrator has brought `main` into this branch. This brief was written against **T073's brief**
  (`tasks/T073-app-shell-sidebar.md`), not its code. First step: check that `HeaderFrame`, `AppSidebar` and `AllBusinessesLink` exist as described
  there and that `HeaderFrame` is used by the layouts in its D3 table. If a name or a place differs, follow the code and say so in the build log.
  If the shape differs so much that a criterion below makes no sense, stop and report.
- **Owned files:** the list under "Files likely touched". `apps/web` and `tests/e2e` have one owner at a time.
- **The shared stack:** never `make down`, `supabase db reset`, or stop a container.
- **Ports:** the owner's `make start` holds 3000 and 8010; never stop it. Use `127.0.0.1:3075` and `127.0.0.1:8075`, or any free port.
- **Test users** are `t075-<run>-…@example.com`. Delete your run's businesses first, then the users, as `psql -U postgres` in `supabase_db_ai_recepcionist`. Never `t075-%`.
- **`make e2e`, `make build`, `make verify` and your own `next start` never at the same time** in this worktree (shared `apps/web/.next`).
- No new dependency, no API, contract, migration, `Makefile`, `scripts/` or CI change. No Claude API call.
- The orchestrator merges, pushes and edits `tasks/BOARD.md` and `HANDOFF.md`. Follow-ups go in the Outcome draft.

### Part 1, account and sign-out: design decided here

- **D1. Both entries are always visible: a link "החשבון שלי" to `/account` and a button "התנתקות".** In the sidebar they sit at the bottom, above the
  language switch. In the header they sit at its end, before the language switch.
  **Rejected:** an account menu (avatar or "⋮" that opens a list). It hides two items behind a tap, and needs client state, focus
  handling, Escape and outside-click rules, and a new label.
- **D2. Which pages.** Those that have passed `requireUser`, and their error states:

  | Page | Frame | Entries |
  |---|---|---|
  | Dashboard, found | sidebar | account link, sign-out |
  | Dashboard, error | header | account link, sign-out |
  | Businesses list, create page (all their states) | header | account link, sign-out |
  | `/account` (all states) | header | account link with `aria-current="page"`, sign-out |
  | Home, sign-in, sign-up, forgot-password, reset-password, not-found, error, global pages | header | none |

- **D3. The caller says so; the frame never looks.** `HeaderFrame` gets one prop, for example `account?: "link" | "current"`; without it there are no entries. `(list)/layout.tsx`,
  `account/layout.tsx`, `businesses/new/page.tsx` and the error branch of `[id]/layout.tsx` pass it. `HeaderFrame` must not read a cookie or call `getClaims()`: that would make the
  home page dynamic and put a session check in every page's frame. So a signed-in person who opens `/` or a 404 still sees no entries; accepted.
- **D4. Sign-out lives in the shell only.** The button now inside the page body goes away from its five places: the account page, and the
  error states of account, list, dashboard and create. Otherwise each of them would show the same button twice, with one name. Their retry links stay. (Open question 1.)
  Sign-out itself does not change: `SignOutButton`, a POST form to `signOutAction`, `scope: "local"`, works while Auth is down, ends at the locale's `/sign-in`. It only gains a
  `variant` prop.
- **D5. `/account` gets a way back.** It becomes reachable from the shell, so it needs one: T073's `AllBusinessesLink` ("כל העסקים") above its `h1`, in the normal and the error state.
- **D6. Look.** No design exists for these entries (the canvas has none); build from the tokens and say so in the Outcome.
  - *Header:* both `ghost` (the kit's quiet button, 44 px), the language switch stays `secondary`. When the end group does not fit beside the name (390 px), it wraps as one group
    to a second row of the header, in the same order; no `order-*` classes, so Tab follows what is seen. Signed-out pages keep today's one-row header.
  - *Sidebar:* the account link is an inactive nav item like "כל העסקים"; sign-out is the `ghost` button, aligned with the items. At phone widths the link, the button and the language switch share one wrapping row, so the stacked sidebar
    grows by nothing or by one row, not by three.

### Part 2, the language switch: design decided here

- **D7. The values are carried over, without a question.** After the switch the create form in the other language shows the same name, zone and category. Error messages are not carried over; submitting again brings them back.
  **Rejected:** a "you will lose your details" dialog (new copy and a step, for something we can simply keep); the values in the URL (a business name in history and logs); `sessionStorage` (it stays after sign-out, on a shared
  computer, until the tab closes); a controlled form with a context above the locale (the `[locale]` segment changes, so everything under it is mounted again).
- **D8. How: one value in browser memory, handed over once.** A module of about 30 lines (suggested: `src/business/create-draft.ts`):
  - the create form registers a reader while it is mounted (it reads its own three fields with `FormData`) and unregisters on unmount;
  - `LocaleSwitch` calls `keepDraft()` in its `Link`'s **`onNavigate`**, which Next runs only for a client-side navigation (not for a cmd-click that opens a tab). It stores what the reader returns, or nothing when no form is registered;
  - the new form reads the stored value for its first state and **clears it in an effect after mounting**. Do not clear while rendering: React may render twice before it commits.

  So a draft exists only between the tap and the next form. Leaving by "כל העסקים" and coming back shows an empty form, as today, and nothing is left for the next person to sign in.
- **D9. Only the create form takes part.** Sign-in, sign-up, forgot and reset forms hold an email or a password and never register.
- **D10. What is kept is checked like any other value:** the zone only if it is in the form's `timeZones`, the category only if `isCategory`, otherwise the field's normal start (`Asia/Jerusalem`; none chosen). The server action still checks everything.
- **D11. Nothing is kept while the form is being sent.** Its fields are disabled then, so `FormData` has no `name`: store nothing. (A create may have gone through; a refilled form would invite a duplicate.)

**Facts, read in the installed Next 16.4.6 on 2026-12-02:**
- Going from `/businesses/new` to `/en/businesses/new` is a client-side navigation, not a page load, so module memory survives it. The router compares the root layout's dynamic segment by parameter name and type and ignores its value
  (`dist/client/components/router-reducer/is-navigating-to-new-root-layout.js`). **Read, not yet run: prove it in a browser before building the rest.** If it is a full load, stop and report; do not fall back to storage.
- `Link` has `onNavigate`, called only for client-side navigations (`dist/docs/01-app/03-api-reference/02-components/link.md`).
- Without JavaScript, or before hydration, the switch is a plain link and the values are lost, as today. Accepted.

### In scope

Parts 1 and 2 above; the tests; the journey's added steps; `apps/web/README.md` (account, sign-out, frame and create sections); `docs/design/README.md` "Layout" ("Built so far": the two entries, not in the canvas);
`docs/process/testing.md` "What it covers" (one phrase).

### Out of scope

- An account menu, avatar, the person's email or role in the shell; changing a password or email; "sign out everywhere".
- A signed-in version of the home page; entries on 404 pages.
- Keeping a form on reload, Back, "כל העסקים", an expired session or a closed tab; a warning before leaving; keeping the email on the auth forms.
- City in the sidebar (T074). The readable look of disabled buttons (T079). The time-zone picker (T078). A per-client limit or anything else in `signOutAction`.
- `packages/ui`, `apps/api`, `supabase/`, `packages/api-contracts`.

### Acceptance criteria

*Real stack* means your own `next start` and API. *Screens* are `tasks/evidence/T075/<screen>-<state>-<locale>-<width>.jpg`.

**Account and sign-out**

- **A1. Sidebar.** Component test, `he` and `en`: after "כל העסקים" come, in order, a link `Account.title` to `/account` (`/en/account`), a form with the hidden `locale` and a submit button `Account.signOut`, and the language switch.
  The order of T073's items does not change.
- **A2. Header.** Component test, `he` and `en`: with `account="link"` the header holds the link, the form and the switch, in that order; with `"current"` the link also has `aria-current="page"`; without the prop it holds only the switch,
  with markup identical to T073's.
- **A3. The right pages.** Unit tests per layout or page, for every row of D2, the Auth-down and API-down states included. Real stack: the signed-out pages and the 404s have neither entry, also when the browser holds a session.
- **A4. Once per page.** On every page of D2 that has entries there is exactly one link to `/account` and exactly one sign-out form, in the normal and the error states (unit, and in the browser for the list, create, account and dashboard).
- **A5. Sign-out works from the shell.** Real stack, from the dashboard, the list, the create page and `/account`, `he` and `en`: one press ends at `/sign-in` (`/en/sign-in`); then `/businesses` answers 307 to sign-in, and the session cookie is gone from the jar.
  From the list's error state with the API stopped: the same. It stays a POST: `grep` shows no GET route that signs out.
- **A6. `/account` has the way back.** The "כל העסקים" link is above the `h1` in both states and goes to `/businesses` in the page's locale. The page still shows the email, the id and its retry link as before.
- **A7. Widths.** 1280, 390 and 375 px, `he` and `en`: `scrollWidth === clientWidth` on the list, create, account and dashboard. At 1280 the header is one row. At 390 its second row holds the three controls, all 44 px high and not overlapping. On the dashboard at 390 × 844 the `h1` is visible without
  scrolling. The sidebar is still 232 px at 1280. Signed-out pages' `header` has the same `getBoundingClientRect()` as on the base commit.
- **A8. Keyboard.** `he`, 1280 px. Dashboard: overview, all businesses, account, sign-out, switch, content. Create page: account, sign-out, switch, "כל העסקים", name. Each stop has the visible 2 px ring; Enter on sign-out signs out. Screenshot per new stop.
- **A9. Nothing else moves.** The statuses of T073's C5 table give the same answers. `next build` still lists home as static. T073's frame test and `route-boundaries.test.ts` pass unedited.

**Language switch**

- **B1. The values come along.** Real browser (e2e): on `/businesses/new`, a typed name, a zone that is not the default and a category that is not the first; press the switch: the URL is `/en/businesses/new`, `lang="en"`, and the three values are there; press it again: back in Hebrew with the same three values. Then submit: the business has them.
- **B2. A partial form.** Only a category, or only a name, comes along; the other fields have their normal start. Nothing typed: the form is the fresh one.
- **B3. Only the switch does it.** Browser: type a name, leave by "כל העסקים", open the create page again: empty, also after switching language on the list in between. Type, switch, then reload: empty. Type, switch, then sign out and sign in as another user: the create page is empty in both languages.
- **B4. Memory only.** After B1: `localStorage` and `sessionStorage` are empty, the URL has no query, no cookie holds a typed value, and `grep -rnE "localStorage|sessionStorage" apps/web/src` finds nothing outside tests.
- **B5. Bad or missing values.** Unit: an unknown zone or category in the draft gives the field's normal start; a reader with no `name` (a form being sent) stores nothing; with no registered form, `keepDraft()` does nothing and clears nothing it should keep; a cmd-click stores nothing (`onNavigate`, not `onClick`).
- **B6. The first render matches the server's.** A hard load of either language shows the fresh form with no hydration warning in the browser console (`next dev`), and the focus does not move on mount, with or without a draft.
- **B7. The other switches work as before:** the query is kept (`keyboard.spec.ts`, unedited), and `/`, sign-in and the dashboard switch language.

**Gate**

- **G1.** `make verify` gives `RESULT: pass` and `make e2e` passes, output pasted with its cleanup line; before review. `git diff origin/main...HEAD -- apps/web/messages` is empty (no copy changes). `git diff --stat` shows only files on the list below.
- **G2.** Screens, `he` and `en`, 390 and 1280 px: the list, the create page (form), `/account`, the dashboard; `he` only: the list's and the dashboard's error states.

### Copy — no new strings

Every text is an approved key that exists today (owner: T028 for `Account.*`, T046 for `Sidebar.*`):

| Where | Key | Hebrew | English |
|---|---|---|---|
| Account link, header and sidebar | `Account.title` | החשבון שלי | My account |
| Sign-out button | `Account.signOut` | התנתקות | Sign out |
| Sign-out while it runs | `Account.signingOut` | מתנתקים… | Signing out… |
| Way back on `/account` | `Sidebar.allBusinesses` (T073) | כל העסקים | All businesses |

The language switch needs none (D7). Any other text goes to the orchestrator, as a he/en line, before it is built in.

### Files likely touched

- `apps/web/src/components/`: `header-frame.tsx`, `app-sidebar.tsx`, `app-shell.tsx` (the wrapping header row), `sign-out-button.tsx`, `locale-switch.tsx`, `create-business-form.tsx`, `account-view.tsx`, `businesses-view.tsx`, `business-dashboard.tsx`; a small `account-entry.tsx` (new) if the two places share it; their tests
- `apps/web/src/business/create-draft.ts`, `create-draft.test.ts` (new)
- `apps/web/src/app/[locale]/`: `account/layout.tsx`, `businesses/(list)/layout.tsx`, `businesses/[id]/layout.tsx`, `businesses/new/page.tsx` and their tests
- `apps/web/README.md`, `docs/design/README.md`, `docs/process/testing.md`
- `tests/e2e/journey.spec.ts`
- `tasks/T075-account-entry-in-shell.md`, `tasks/evidence/T075/`

**Not in parallel with** any other `apps/web` or `tests/e2e` task (T073, T077, T078, T093, T094, T038).

**Size:** about 170 lines of app code (five deletions included), about 200 of unit tests, 40 of e2e. One session. If it must be cut, the clean cut is Part 2 (B1–B7) as its own row; the orchestrator decides.

### What breaks in existing tests

- **`tests/e2e`:**
  - `recovery.spec.ts` (T092; not written when this brief was) signs out "with the page's button". It must find exactly **one** button named `Account.signOut`; two would fail Playwright's strict mode, which is one more reason for D4. If it goes to `/account` only to sign out, it
    still passes; leave it alone unless it fails.
  - `journey`, `create-error`, `keyboard`, `urls`: none by reading them on `beb7bdc`. The keyboard specs use the home page and `global-not-found`, which get no entries.
- **Unit tests whose meaning changes:** "the one form" counts and sign-out assertions in `businesses/new/page.test.tsx` (the create page now has two forms: sign-out in the header and the create form); sign-out assertions in the error cases of
  `(list)/page.test.tsx`, `[id]/dashboard.test.tsx` and in the account screens of `auth-screens.test.tsx` (the last one is named "lets a signed-in owner sign out from the load error"). **Move each assertion to the layout or page that now carries the button; do not delete it.**
- **`create-business-focus.test.tsx` relies on the order of the form's four `useRef` calls** and on mocked React hooks; `create-business-select-key.test.tsx` mocks `useActionState`. Add new hooks after those four, and keep `useActionState` the source of what is shown.

### Test plan

- **Unit and component:** A1–A4, A6, B2, B5. The memory module is plain TypeScript and is tested with a fake reader; the vitest environment is `node`, so there is no DOM: the real hand-over is proved by e2e.
- **E2E** (`journey.spec.ts`, same user, no extra sign-up): B1 on the create page between the empty-name check and the submit; after the dashboard, the sidebar's account link, `/account`'s "כל העסקים", and sign-out from the shell ending at `/sign-in`.
- **Real stack and browser:** A3, A5, A7–A9, B3, B4, B6.
- **"Would it fail?"** Run each once, name the red test, revert: `onClick` in place of `onNavigate` (B5); clear while rendering, or never clear (B3: name which layer catches it); drop the zone check (B5); pass `account` from `sign-in/layout.tsx` (A3); leave the old button on `/account` (A4); drop the hidden `locale` (A1).
- **Integration, tenant isolation, contract, replay, eval:** none. No table, API or model call changes.

### Review panel

One round, all in parallel, after `make verify` and `make e2e` pass.

- `reviewer`: always. The draft module stays small and client-only; no second copy of sign-out.
- `ux-reviewer`: tagged `ui`. Two new entries with no design, the wrapped phone header, the stacked sidebar's height, Tab order, the switch that keeps the form.
- `security-reviewer`: the diff touches auth screens (the table in `workflow.md`): sign-out leaves five places and must remain reachable and POST-only; typed data is held in memory across a navigation and must not reach the next person or the server's shared memory.

No `qa-reviewer`: no `schema`, `security` or `ai` tag and no new test layer; the orchestrator may add one.

### Risks and invariants at stake

- **Server memory is shared by all users.** `create-draft.ts` is also loaded on the server (the form is server-rendered). Only event handlers and effects may write to it, and those never run there; a write during render would show one owner's business name to another. Say so in the file's comment.
  This is the one way this task could break **invariant 2** in spirit.
- **Invariant 14:** no hard-coded strings; both locales.
- **An owner who cannot leave.** Today every error state has sign-out. After D4 it comes only from the frame, so a forgotten prop removes it; A3 and A4 are the guard.
- **Statuses.** The layouts keep the order "check, then render". No `<Suspense>` or `loading.tsx` above a page (`route-boundaries.test.ts`).
- **Home stays static** (D3, A9).
- **A server action's redirect is a client-side navigation:** after sign-out the same JavaScript memory is still there for the next person in the tab. B3 tests it.
- **Accepted:** pressing "Account", "Sign out" or "כל העסקים" on a half-filled create form loses it, as any link does.

### Read first

- `CLAUDE.md`; `.claude/rules/web.md`; `apps/web/README.md` ("Sign-in, sessions and the account page", "Create a business", "Routing details": the language switch)
- `tasks/T073-app-shell-sidebar.md` (Brief and Build log); `tasks/T072-create-business-page.md` (UX-9); `tasks/T046-business-workspace-web.md` (Open question 7)
- `docs/design/README.md` ("Layout", "Screens not drawn yet"); `docs/design/screens/Overview.dc.html`, the `<nav>` only: the sidebar this task adds to. Left out of it: everything T073 left out. No design exists for the account entry, the header entries or `/account`.
- `docs/references/web-i18n-rtl.md`; `docs/process/testing.md` "End-to-end (T013)"; `docs/process/definition_of_done.md` (`ui`)
- The code: `components/` listed above, `auth/actions.ts` (`signOutAction`), `auth/session.ts`, `business/rules.ts`, `business/actions.ts` (`echo`, `CreateBusinessState`), `i18n/switch-href.ts`, `route-boundaries.test.ts`

### Open questions

1. **Owner: sign-out moves from the page body to the shell.** The button disappears from the middle of the account page and from the error screens, because it is now always in the header or the sidebar. *Recommended: yes* (the alternative is the same button twice on one screen).
   The build can start on the recommendation; a "no" restores five lines.

**Orchestrator notes for step 2 (2026-12-02, from T073's merge, #83, e9e2a8b):**
- `HeaderFrame`, `AppSidebar` and `AllBusinessesLink` are on this branch. Read "The frame of a page" in `apps/web/README.md`.
- In the sidebar, "כל העסקים" is the `<nav>`'s own child after the daily group (T073 UX-1), and "סקירה" is a plain anchor on purpose. Keep both.
- Home must stay static, and no test says so yet (T073 Q7): add one if a small source or unit test can do it; otherwise A9's `next build` check stands.
- T073 UX-3 (the create page's "כל העסקים" link drops a half-filled form) is settled: accepted, as this brief says. Only the language switch keeps it.

### Owner approval

Needed? Not for a tag (`ui` only) and not for copy (no new string). Open question 1 is a visible change the board row does not spell out; the owner's answer goes here. · Given on: 2026-12-02, typed by the owner in the orchestrator session: **yes, remove them** (the sign-out buttons in the account page's body and on the error screens; D4 stands).

---

## Build log — written by `builder`

### Step 1: Part 2 (language switch)

Part 1 (account link, sign-out) is not started; it waits for T073. This step builds D7-D11 only.

#### What was built

- `apps/web/src/business/create-draft.ts` (new): the browser-memory hand-over. `registerDraftReader(read)`
  sets the reader, clears any draft and returns a cleanup that, only if the reader is still its own,
  removes it and clears the draft. `keepDraft()` stores what the reader returns (nothing with no
  reader). `peekDraft()` reads and never clears. `draftFromForm(FormData)` gives `null` without a
  `name` entry (D11). `startState(draft, timeZones)` is the form's first state (D10: zone only if in
  `timeZones`, category only if `isCategory`). `START` moved here from the form.
- `components/locale-switch.tsx`: `onNavigate={keepDraft}` on the link (not `onClick`).
- `components/create-business-form.tsx`: a lazy `useState` reads the draft while rendering and feeds
  `useActionState` as its initial state; a second effect, after the focus effect, registers a reader
  of the form's own `FormData`. The focus effect is unchanged.
- Tests: `create-draft.test.ts` (new), and additions to `create-business-form.test.tsx` and
  `create-business-focus.test.tsx`. `create-business-select-key.test.tsx` is unchanged.

#### Decisions and deviations from the brief

- **Strengthening, decided by the task session: the draft is also cleared when the form that stored it
  unmounts.** D8 clears it only after the new form mounts. If the navigation never reaches a create
  form (expired session, redirect to sign-in) the draft would wait for the next person who signs in in
  that tab. Safe because the new form has already read the draft while rendering, before the old
  form's cleanup runs. Both clears are one function, `registerDraftReader`.
- The old form's late cleanup clears the draft only when its reader is still the registered one, so it
  can neither remove the new form's reader nor a draft stored for it.
- One new hook sits before the four `useRef` calls: the lazy `useState` (it must come before
  `useActionState`, which takes its value). No `useRef` was added before them; the new form `useRef`
  and the second `useEffect` come after the focus effect, so `create-business-focus.test.tsx` still
  finds its refs and effect at the same places.
- `create-business-focus.test.tsx` changes: it asserted exactly one effect; it now asserts two
  (`dom.deps` has length 2) and still asserts that the first one's dependency array is exactly
  `[state]`. In that file's helper the second effect finds no form element (its ref stays `null`), so
  running all effects twice registers nothing. New tests at its end stand in `FormData` and prove the
  wiring: the form registers a reader of its fields, unmounting removes it and clears the draft,
  mounting clears a waiting draft, and a form without a `name` entry keeps nothing.
- Nothing typed is not special-cased: the draft is `{name: "", timeZone: "Asia/Jerusalem", category: ""}`
  or similar, and gives the same markup as the fresh form (tested).
- The server render with no draft was also compared by hand against the form at the base commit
  `d863f01` (a throwaway test, not kept): the two `renderToStaticMarkup` outputs are identical.

#### Would it fail? (each mutation run once on the whole web unit suite, then reverted)

| Mutation | First red tests |
|---|---|
| `onClick` for `onNavigate` | `create-draft.test.ts`: the language link starts the hand-over on a client-side navigation, not on any click |
| clear while rendering (`peekDraft` clears) | `create-draft.test.ts`: reading never clears; a late cleanup of an old form does not remove the new form's reader or draft. `create-business-form.test.tsx`: rendering twice shows the draft both times |
| never clear on mount | `create-draft.test.ts`: the form that mounts after the switch clears the draft by registering. `create-business-focus.test.tsx`: mounting clears a draft that was waiting |
| never clear on unmount | `create-draft.test.ts`: the form that stored the draft clears it when it unmounts. `create-business-focus.test.tsx`: registers while mounted, and unmounting removes the reader and clears the draft |
| drop the zone check | `create-draft.test.ts`: four unknown zones (`Mars/Base`, `__proto__`, `constructor`, `toString`) and a bad zone does not cost the name or the category. `create-business-form.test.tsx`: an unknown zone or category gives the field's normal start |
| drop the category check | `create-draft.test.ts`: four unknown categories (`spa`, `__proto__`, `constructor`, `toString`) |
| store although `name` is missing | `create-draft.test.ts`: no name entry gives nothing. `create-business-focus.test.tsx`: a form being sent keeps nothing |

#### `make verify` output

Run on the two code commits of this step (`02c8365` and the evidence commit before it); the task
file edit came after. No stage printed `SKIP`; the two skips below are tests inside suites, not stages.

```
$ make verify
== doctor ==        ok
== lint ==          ruff, eslint --max-warnings 0, prettier: all passed
== typecheck ==     api, packages, apps/web (tsc), tests/e2e: done
== imports ==       ok
== test ==          api: 1032 passed, 1 skipped
                    api-contracts: 5 passed; ui: 110 passed; apps/web: 58 files, 1888 passed
== secrets-guard == / == secrets ==   ok
== integration ==   753 passed, 1 skipped, 1 warning
== tenant-isolation ==   234 passed
== contract-check == ok
== llm-replay ==    34 passed, 1 skipped (opt-in LLM_RECORD=1, real calls)
== build ==         next build ok
RESULT: pass
```

#### Browser checks (run by the task session, not by the builder)

- Before the build, on `d863f01`: the switch is a client-side navigation, so memory survives it. One document
  request in all, and the same `performance.timeOrigin` and in-memory marker in both directions
  (`tasks/evidence/T075/switch-is-client-side.txt`).
- After the build, Chromium against `next start` and a real API
  (`tasks/evidence/T075/language-switch-browser.txt`, all checks ok): the three values come along both ways; a
  partial form; nothing in storage, the query or a cookie; fresh after a reload, after Back, and after leaving and
  switching on the list; a cmd-click keeps nothing; a switch while the form is being sent does not refill it. A second
  user who signs in with the same JavaScript memory, after a sign-out and after a session that expired before the
  switch, gets a fresh form in both languages.
- `next dev`: no console error or warning on a hard load of either language, and focus never moves into the form.
- Not checked in a browser in this step: the submit at the end of B1, and B7 (home, sign-in, dashboard).

#### Not done / open questions

- The e2e journey steps (B1 with its submit) and the `verifier`'s own pass over B1-B7 are for step 2.
- Part 1 (A1-A9) and its docs (`apps/web/README.md`, `docs/design/README.md`, `docs/process/testing.md`)
  are not started. The README and design docs for Part 2 (the create section's "values are kept across
  the switch" and the locale-switch comment in "Routing details") are not updated in this step either.

### Step 2: Part 1 (account and sign-out in the shell)

Commits: `3d53489` (code and unit tests), `81b8e4b` (e2e), `a18a968` (docs), the fix `T075: align the sidebar's sign-out label`,
then this log and the evidence. Part 2 was not touched.

#### What was built

- `components/header-frame.tsx`: one optional prop, `account?: "link" | "current"`. With it the header's end is one group: a ghost link
  `Account.title` to `/account` (`aria-current="page"` for `"current"`), `SignOutButton`, the language switch, in that DOM order, no `order-*`.
  Without it the end is the bare `<LocaleSwitch />` as before. It reads no cookie and checks no session (a test greps for that).
- `components/app-shell.tsx`: `wrapHeaderEnd` (default false) adds `flex-wrap` to the header row, only for a frame that has the group. The markup
  without the prop is T073's, character for character (A2 test builds the expected string). `global-not-found` and `global-error` are untouched.
- `components/app-sidebar.tsx`: after "כל העסקים" (still the `<nav>`'s own child; "סקירה" still a plain anchor) a row: account link (an inactive item),
  the ghost sign-out button (`h-10`, `px-[11px]` for the 1 px transparent border, `text-start`), the switch. One wrapping row on a phone,
  `md:flex-col` stacked at the bottom (`mt-auto`) from `md`.
- `components/sign-out-button.tsx`: `variant` (default `ghost`) and `className`. Still a POST form to `signOutAction` with the hidden `locale`.
- The five body buttons are gone: `account-view.tsx` (details and load error), `businesses-view.tsx`, `business-dashboard.tsx`,
  `businesses/new/page.tsx`; their retry links stay. Comments that said the button is in the page are fixed (`account-view`, `businesses-view`,
  `business-dashboard`, `new/page`, `[id]/layout`, `README`, the recovery e2e helper).
- D5: `AllBusinessesLink` above the `h1` in `AccountDetails` and `AccountLoadError`. `AccountDetails` lost its unused `locale` prop.
- Who passes the prop: `account/layout.tsx` (`"current"`, both branches), `(list)/layout.tsx` (`"link"`, both), `businesses/new/page.tsx` (both), the error
  branch of `businesses/[id]/layout.tsx`. No other file does; `src/account-entries.test.ts` lists them.
- Tests: `header-frame.test.tsx`, `app-sidebar.test.tsx`, `account/layout.test.tsx`, `account/page.test.tsx`, `(list)/page.test.tsx`, `new/page.test.tsx`,
  `[id]/dashboard.test.tsx`, `auth-screens.test.tsx` and the new `account-entries.test.ts`; helpers `expectHeaderAccountEntries`,
  `expectSidebarAccountEntries`, `expectNoAccountEntries` in `test-support/businesses.tsx` (`expectHeaderFrame` unchanged). Each sign-out assertion that
  was in a page body moved to the layout or page that now carries the button; none was deleted.
- e2e: `journey.spec.ts` has B1 between the empty-name check and the submit (switch to English, URL, `lang`, name, zone, category; back; same; then the
  dashboard proves the business has them) and, at the end, dashboard sidebar to `/account` (current page, email, one sign-out button), "כל העסקים",
  sign-out from the list's header ending at `/sign-in`, and `/businesses` redirecting to `/sign-in?next=%2Fbusinesses`. `urls.spec.ts` has the home check
  (below). `recovery.spec.ts`, `keyboard.spec.ts`, `frames.test.ts`, `route-boundaries.test.ts` pass unedited (recovery: one comment line).
- Docs: `apps/web/README.md` (intro, sign-out and account bullets, "The frame of a page", list, "Create a business" with the language switch (Part 2), routing),
  `docs/design/README.md` Layout "Built so far", `docs/process/testing.md` "What it covers".

#### Decisions and deviations

- **Home stays static, now tested.** `tests/e2e/urls.spec.ts`: `/` and `/en` answer 200 with `x-nextjs-prerender: 1` and `cache-control: s-maxage=...`;
  `/sign-in` has no `x-nextjs-prerender` and is `no-store`. Measured on `next start` first.
- **"Exactly one link to `/account`" is counted by name** (`Account.title`). `/account`'s own error state has a reload link to the same address
  (`Account.retry`); it is not an entry.
- `SignOutButton` also gained `className` (the brief said only `variant`): the sidebar needs the alignment classes.
- `AccountDetails` no longer takes `locale` (nothing used it any more).
- The sidebar's sign-out label was centred by the browser's button default and sat 6 px off the items' start edge; found in the screenshot, fixed with
  `text-start`, screenshots retaken, `make verify` run again on the final commit.
- The base for A7's signed-out headers is T073's own C4 (`0 0 W 69`, base `f32f665` equal to the T073 branch; T073's fix pass touched only the sidebar). No base worktree was
  built. The unit test also pins the signed-out header markup to T073's.
- No design exists for these entries; built from the tokens (ghost buttons, an item like "כל העסקים"). The owner should look at the screens.

#### Would it fail? (each mutation run once on the whole web unit suite, then reverted)

| Mutation | First red tests |
|---|---|
| `account="link"` in `sign-in/layout.tsx` | `account-entries.test.ts`: is exactly the layouts and pages that have passed requireUser; `header-frame.test.tsx`: the sign-in layout has neither entry (he, en) |
| the old `SignOutButton` left in `AccountDetails` | `account/page.test.tsx`: the details: the header has both entries once, and the body has neither (he, en); `auth-screens.test.tsx`: shows the email and the id left-to-right; the retry link as a secondary button |
| drop the hidden `locale` | 36 tests, among them `account/layout.test.tsx` (header has the account link and the sign-out form), `account/page.test.tsx`, the sidebar's and the header's order tests |
| `(list)/layout.tsx`, error branch without the prop | `(list)/page.test.tsx`: error: Auth unavailable shows the same state from the page and from the layout (he, en) |
| `account/layout.tsx`, error branch without the prop | `account/layout.test.tsx` and `account/page.test.tsx`: Auth unavailable: the error state still has the account link and the sign-out form |
| `new/page.tsx`, unavailable branch without the prop | `new/page.test.tsx`: Auth unavailable: in the header frame; Auth unavailable: the error state, with no create form |
| `[id]/layout.tsx`, error branch without the prop | `account-entries.test.ts` (the list of files); `dashboard.test.tsx`: shows the error state, with no redirect, when Auth is unavailable; the error state's header has the account link and the sign-out form |
| `await cookies()` in `(shell)/layout.tsx` | `make e2e E2E_ARGS=urls.spec.ts`: `urls: / is a prerendered page` and `urls: /en is a prerendered page` red (`x-nextjs-prerender` undefined), 9 others pass; reverted |

#### `make verify` output (final commit, `T075: align the sidebar's sign-out label`; no stage printed `SKIP`)

```
$ make verify
== doctor ==        ok
== lint ==          ruff, eslint --max-warnings 0, prettier: all passed
== typecheck ==     api, packages, apps/web (tsc), tests/e2e: done
== imports ==       ok
== test ==          api: 1032 passed, 1 skipped
                    api-contracts: 5 passed; ui: 110 passed; apps/web: 63 files, 1991 passed
== secrets-guard == / == secrets ==   ok
== integration ==   753 passed, 1 skipped, 1 warning
== tenant-isolation ==   234 passed
== contract-check == ok
== llm-replay ==    34 passed, 1 skipped (opt-in LLM_RECORD=1, real calls)
== build ==         next build ok
RESULT: pass
```

#### `make e2e` output (same code as the final commit)

```
Running 23 tests using 1 worker
  ✓ 2 journey: sign up, create a business, see the dashboard in Hebrew RTL (1.9s)
  ✓ 21 urls: / is a prerendered page, not rendered per request
  ✓ 22 urls: /en is a prerendered page, not rendered per request
  ✓ 23 urls: a page that checks the session is rendered per request, so the check above can fail
  (all 23 passed; keyboard, recovery and create-error unedited)
e2e cleanup: run 09b9ac62: removed 3 users and 1 businesses and 1 mail messages, 0 left
  23 passed (10.2s)
```

`git diff origin/main...HEAD -- apps/web/messages` is empty (checked before this commit; the step touches no catalogue).

#### Evidence per criterion (real stack: `next start` 3075, API 8075; full output `tasks/evidence/T075/part1-browser.txt`)

- **A1, A2** unit (he, en): sidebar order and the header group, `aria-current`, header markup identical to T073's without the prop.
- **A3** 109 `ok` lines: home, sign-in, sign-up, forgot, reset (redirect), unknown url, not-a-uuid, `/api/x`, random uuid, another user's id, he and en, with and
  without a session in the browser: 0 account links, 0 sign-out buttons or forms. Unit tests per layout and page, Auth-down states included.
  Not run in a browser: `error.tsx` (no way to force it); the source test says it passes no prop.
- **A4** list, create, account, dashboard, he and en: 1 account link, 1 sign-out form, both in the header (the dashboard's in the `<nav>`); `aria-current` only on `/account`.
  Error states: API stopped (list, account, dashboard) and Auth unreachable (a second server with a dead `SUPABASE_URL`: list, create, account, dashboard): the same, both entries in the
  header, none in `<main>`.
- **A5** dashboard, list, create, account in he and en: one press ends at `/sign-in` (`/en/sign-in`), the `sb-*` cookie is gone, `/businesses` then answers 307 to
  `/sign-in?next=%2Fbusinesses`. From the list's error state with the API stopped: the same (he, en). From the create page's Auth-down state: the same (he).
  Back after sign-out: the browser asks the server again and lands on `/sign-in?next=<the private page>`; the sign-in form shows, no private content (8 cases). Grep:
  the only `signOut` call is in `auth/actions.ts`, the only route handler is `auth/recovery/route.ts` (a GET for the recovery link, does not sign out).
- **A6** unit: the link above the `h1` in both states, to `/businesses` or `/en/businesses`; email, id and retry link still there.
- **A7** `scrollWidth == clientWidth` on list, create, account, dashboard at 1280, 390, 375, he and en. 1280: header 0 0 1280 69 (one row, the three controls at y 12). 390 and 375: header
  height 109, the three controls on one second row (top 52), all 44 px, no overlap, inside the viewport. Dashboard sidebar 232 px at 1280; at 390 and 375 it is 351 px high, the three
  share one row, the `h1` ends at y 423 of 844. Signed-out home, sign-in, forgot-password headers: `0 0 W 69` at 1280, 390, 375, he and en.
- **A8** he, 1280. Dashboard: overview, all businesses, account, sign-out, switch, then nothing (the dashboard's content has no control; the next Tab leaves the page).
  Create: account, sign-out, switch, "כל העסקים", the name field. Every stop has the 2 px solid ring with a 2 px offset in the `--ring` colour and `:focus-visible`. Enter on sign-out: `/sign-in`,
  `/businesses` 307. Screenshots `focus-dashboard-*`, `focus-create-*`.
- **A9** the T073 C5 table, 56 rows, all as before (`part1-browser.txt`); `next build` lists `/he` and `/en` as `●` (static); the urls e2e proves it at runtime. `frames.test.ts`,
  `route-boundaries.test.ts` and `keyboard.spec.ts` unedited and green.
- **B1** e2e (journey) and by hand: after the switch there and back, submitting gives a dashboard with the name, `Europe/London` and the category. **B7** home, sign-in (query kept), dashboard switch both ways;
  `/?x=1` to `/en?x=1`. **B6** `next dev`: no console error or warning on the eight pages of list, create, account and dashboard in both languages; `hydrate.mjs` ok. Part 2's `check.mjs` run again on the new
  shell, unedited: ALL OK.
- **G2** `tasks/evidence/T075/{list-found,create-form,account-details,dashboard-found}-{he,en}-{1280,390}.jpg`, `{list-error,dashboard-error}-he-{1280,390}.jpg`, `focus-*.jpg`. Dark theme (the system's). I looked at the
  phone dashboard, phone list, phone account (en), desktop dashboard, both error screens and the create focus.

#### Cleanup

Servers on 3075 and 3076 and the API on 8075 stopped (no listener on any of the three). Deleted by exact id: 3 businesses, then the 2 users
(`364e0e8d-ba8a-44d7-aa91-a71d7e9f4e4d`, `e9ca2cbc-86ec-4b1c-8db5-e55834a1fac4`): `businesses deleted 3`, `users deleted 2`, `left: 0 businesses, 0 users`. Ports 3000 and 8010 were not touched.

#### Not done

- `error.tsx` was not forced in a browser. The e2e does not check sign-out from the Auth-down create page (the browser script did).
- The review panel and the `verifier`'s own pass have not run.
- The look of the new entries has no design; the owner has not seen it.

### Fix pass (after the review of `00091cb`)

Commits: `c7f9c1b` (S1, with its journey step and evidence), `d8f52aa` (R1), `031b404` (R2, R3, R4, UX-1, UX-2), then this log.
Not touched, as asked: `proxy-session.ts` (S2), R5, UX-3 to UX-8, S3.

| Finding | What was done |
|---|---|
| R1 | `account-entries.test.ts` derives the signed-in files: they call `requireUser(` or `loadBusiness(` and use `<HeaderFrame`. Every `<HeaderFrame` tag in each must have `account=` (a test per file), no other file may pass it, and the derived set must be the four known ones. `reset-password` uses `requireRecoverySession(`, so the rule does not match it and no exclusion by name was needed. Red proof: a temporary `[locale]/zz/page.tsx` that calls `requireUser` and returns a plain `<HeaderFrame>` made three tests red (`finds the files...`, `zz/page.tsx: every <HeaderFrame> passes account`, `is never a file that has not passed a session check`) while `frames.test.ts` stayed green; the file was removed. |
| R2 | `SignOutButton` has no `variant` prop (it draws `variant="ghost"`); `className` stays. Note: the brief's D4 said the button "only gains a `variant` prop"; in the end it gained only `className`, because both callers want `ghost`. |
| R3 | The test could not be true: with no reader registered `draft` is always null (whatever removes the reader clears it), so "no form registered and a draft waiting" cannot be reached through the module. The existing "keepDraft with no form registered does nothing" (no throw, nothing stored) stays. The misnamed test was replaced by "pressing the switch twice keeps the same values", which is what it checked. |
| R4 | README rows: `header-frame` (the `account` prop), `sign-out-button`, `src/business/` (`create-draft.ts`), the guards row (`account-entries.test.ts`); the `AllBusinessesLink` comment names `/account`; the dashboard test's title no longer promises "sign-out". |
| R6 | Files outside "Files likely touched": `account/page.tsx` (one line, the dropped `locale` prop), `src/account-entries.test.ts` (the guard), `src/test-support/businesses.tsx` (shared helpers), `components/all-businesses-link.tsx` (a comment), `tests/e2e/urls.spec.ts` (the home check the orchestrator's step 2 notes asked for), `tests/e2e/recovery.spec.ts` (one stale comment), and, for S1, `auth/actions.ts`, `auth/actions.test.ts`, `auth/real-library.test.ts`. G1's "only files on the list" is therefore not met as written; each file serves the task. |
| UX-1 | The sidebar's sign-out has `font-normal` (items are 400). The sidebar test asserts it; removing the class turns it red. |
| UX-2 | With `account="current"` the header link has `bg-accent-faint text-foreground hover:bg-accent-faint` (the sidebar's current-item tokens); the box classes are identical to the other pages (the A2 test compares them). Removing the classes turns the test red. The screens show it. |
| S1 | **Orchestrator's decision** (`workflow.md` "Small findings do not become rows"), an exception to the brief's "Out of scope" line for `signOutAction`; not an owner approval. `refresh()` from `next/cache` is the first statement of `signOutAction`, with a comment (read first in the installed Next 16.4.6 docs: `functions/refresh.md`; it only works inside a Server Action and marks the client router's cache as revalidated, dynamic data only). Scope `local`, the POST, the redirect and the Auth-down behaviour are unchanged. Unit tests (`actions.test.ts`, with `next/cache` mocked because `refresh()` throws outside an action): called with a session, with the cookie already gone, when Auth throws or answers an error, when Supabase is not configured, and before Auth is called; removing the line turns four of them red. Browser proof below. |

**S1 in Chromium on the production build** (`tasks/evidence/T075/s1-back-after-sign-out.txt`). The router's memory is filled by client-side links only (list, account, list, dashboard, then back to the start page). Case 1: a second page in the same context signs out first (cookies left 0), then the first tab presses its sign-out and Back is pressed there. Case 3 uses the second server on 3076 with `SUPABASE_URL=http://127.0.0.1:9`: with Auth down every private page is its error state, which has the header's button, so `/account` is hard-loaded there and the list's error state is reached by client-side links.

| Case | Before (build without the line) | After |
|---|---|---|
| 1, from `/account` | Back shows `/account` with the email and the user id | Back lands on `/sign-in?next=%2Faccount`, nothing private |
| 1, from the list | Back shows `/businesses` with the business name | `/sign-in?next=%2Fbusinesses` |
| 1, from the dashboard | Back shows the dashboard with the business name | `/sign-in?next=%2Fbusinesses%2F<id>` |
| 2, normal sign-out (`/account`, dashboard) | green already: sign-in page, no leak | the same |
| 3, Auth down (list's error state) | green already: `/sign-in?next=%2Fbusinesses` | the same |

Journey: `journey.spec.ts` got case 1 (a second page signs out first, then the existing sign-out, then `page.goBack()` must land on `/sign-in?next=%2Fbusinesses` with no business link). It adds about ten lines and no sign-up or sign-in. With the `refresh()` line commented out, `make e2e E2E_ARGS=journey.spec.ts` fails there (`Expected .../sign-in?next=%2Fbusinesses`, `Received .../businesses`); with it, green.

**Outputs, final code (commits above):**

```
$ (cd apps/web && pnpm exec vitest run)     63 files, 2002 passed
$ make e2e                                  23 passed (11.1s)
e2e cleanup: run 5daceeb0: removed 3 users and 1 businesses and 1 mail messages, 0 left
$ make verify                               doctor, lint, typecheck, imports, secrets-guard, secrets ok;
  api 1032 passed 1 skipped; api-contracts 5; ui 110; apps/web 2002; integration 753 passed 1 skipped;
  tenant-isolation 234 passed; contract-check ok; llm-replay 34 passed 1 skipped; build ok
RESULT: pass        (no stage printed SKIP)
```

Screens retaken on the final build (`account-details-*`, `dashboard-found-*`, `focus-dashboard-*`; look at: account he 390, account en 1280, dashboard en 390, focus sign-out he 1280) with `fixpass-browser.txt` (131 ok, 0 FAIL): the account link has the current-page fill in the header, and "Sign out" has the weight of "My account" in the sidebar. The other screens are unchanged and were not retaken.
Cleanup: servers on 3075, 3076, 8075 stopped; deleted by exact id the business `0414a1c5-1bd7-44c6-906e-cde118150ddc`, then the user `56bf443f-2717-47d6-8875-636980dba6fa` (`left: 0 businesses, 0 users`).

### After the pull request: a race in `recovery.spec.ts` (CI run 46898131670)

CI on `7aee177`: `make verify` passed, `make e2e` was 22 passed and 1 failed, at `recovery.spec.ts:126` "the address bar has a fragment". It is a race in T092's test, not a product bug
(cause found by the orchestrator): the callback's `Location` ends in an empty `#` on purpose, and the browser shows it until Next's router starts and rewrites the URL. The test read the URL
once. Test only, written by the task session: the check now waits (`expect.poll`, booleans only, no fixed sleep, no `retries`), and the comment at the top says when the `#` goes.

Proved with temporary edits, none committed, each run with `make e2e E2E_ARGS=recovery.spec.ts`:

| Temporary edit | Assertion | Result |
|---|---|---|
| A. the page's scripts delayed by 800 ms, and the used link's `goto` returns at `commit` | old | red: `the address bar has a fragment`, expected false, received true |
| B. the same as A | new | green; the bare `#` was there at commit (its hash was empty) and gone 861 ms later |
| C. the callback's `Location` without its `#` | new | red after the 5 s wait, the same message: it still guards T092 S3 |

The delay alone did not turn the old assertion red: `goto` waits for `load`, which waits for the delayed scripts. So A and B also return at `commit`.

```
$ make e2e        (the change as committed)
e2e cleanup: run e5957b25: removed 3 users and 1 businesses and 1 mail messages, 0 left
  23 passed (11.3s)
```

`make lint` and `make typecheck` exit 0. The rest of `make verify` was not run again: the only code file changed is this spec.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, UI/UX, Security), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

Reviewed commit: `00091cb`.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `apps/web/src/account-entries.test.ts:32` | The guard works one way only. It is named "is exactly the layouts and pages that have passed requireUser", but it never reads `requireUser`: it compares the files with `account=` to a fixed list. It catches a page that should not have the entries, not a new signed-in page that forgets them, which is this task's named risk ("an owner who cannot leave"; before T075 each body had its own button). Derive the expected files: those that call `requireUser(` or `loadBusiness(` and use `<HeaderFrame` (`reset-password` uses `requireRecoverySession`, so it stays out). | In a copy: a new `app/[locale]/zz/page.tsx` that calls `requireUser` and returns `<HeaderFrame><main /></HeaderFrame>`. The whole web suite stays green (1992 passed, `frames.test.ts` included), and that page has no sign-out. | fixed in `d8f52aa` |
| R2 | minor | `apps/web/src/components/sign-out-button.tsx:13,17` | The `variant` prop has no caller. The default became `ghost`, and both users (`header-frame.tsx:50`, `app-sidebar.tsx:90`) rely on it. Remove the prop, its type and the `Button` type import; write `variant="ghost"`. `className` is used and stays. | `grep -rn -A3 "<SignOutButton" apps/web/src`: nobody passes `variant`. With the prop removed in a copy, all 1991 tests pass. | fixed in `031b404` |
| R3 | minor | `apps/web/src/business/create-draft.test.ts:144` | "keepDraft with no form registered leaves a draft that is waiting alone" (B5) does not test that: a form is registered during both calls, so the second call just reads it again. The state in the name cannot happen through the module (`draft` is cleared whenever `reader` is removed). Delete the test, or rename it to what it checks (pressing the switch twice keeps the values). | In a copy, `keepDraft` as `draft = reader ? reader() : null`, which does clear with no form: all 1991 tests pass. | fixed in `031b404`: the state is unreachable, so the test now covers a second tap |
| R4 | minor | `apps/web/README.md:43,49,52`; `apps/web/src/components/all-businesses-link.tsx:4`; `apps/web/src/app/[locale]/businesses/[id]/dashboard.test.tsx:237` | Text that is no longer true or complete. The README's file table does not list `create-draft.ts` (`src/business/` row) or `account-entries.test.ts` (the row of guards), and describes `header-frame` as only "the same with the language switch". The comment on `AllBusinessesLink` says it is for the create page and the dashboard's error state; `/account` has it now. The dashboard test's title still promises "sign-out" in the error state, while its assertion now says the body has none. | Read the lines; `grep -n "create-draft\|account-entries" apps/web/README.md` finds them only in the prose further down. | fixed in `031b404` |
| R5 | note | `apps/web/src/components/locale-switch.tsx:28` | The values are read once, at the tap. Text typed between the tap and the arrival of the other page is lost without a sign. This follows D8 and the window is one server render, so no change is asked; the README's "keeps what was typed" could say "up to the tap". By reading, not run in a browser. | Slow network: type "Noa", press "English", type " Cohen" before the page changes: the English form has "Noa". | no change (D8) |
| R6 | note | `git diff --stat` (G1) | Five files are outside the brief's list: `account/page.tsx` (one line, a dropped prop), `src/account-entries.test.ts`, `src/test-support/businesses.tsx`, `tests/e2e/urls.spec.ts` (asked for in the orchestrator's step 2 notes) and one comment in `tests/e2e/recovery.spec.ts`. All serve the task, but G1 as written is not met and the log's deviations do not say so. | `git diff origin/main...HEAD --stat` against "Files likely touched". | fixed in `628617b` (Build log) |

What was checked:

- **One sign-out:** one component (`SignOutButton`), one call of `signOutAction`, used by the two frames only; the five body buttons are gone; POST form, no GET route.
- **Draft module:** 76 lines (the brief suggested about 30), about a third comments. `reader` and `draft` are written only by `registerDraftReader` (an effect) and `keepDraft` (`onNavigate`); render only reads, so the server's copy is never written. No storage. Cleared on mount and on unmount, and a late cleanup cannot touch the new form.
- **Every branch that builds a frame**, the Auth-down and API-down ones included, has the prop. `HeaderFrame` reads no session; `/` on 3075 answers `x-nextjs-prerender: 1`.
- **Sign-out assertions were moved, not lost:** list, create, dashboard and account, each in its layout or page test; the hidden `locale` value is now asserted in the header's, the sidebar's and the button's own tests.
- **Tests:** web unit suite run here, 1991 passed. 19 changes tried in a copy. Red as they should be: no `action` on the form, a wrong `locale` in the header or the sidebar, the prop missing on the main branch of list and create, `"link"` for `"current"`, the prop on reset, not-found and error, always wrapping the header, a wrong way-back link, draft not used, no unmount cleanup, `aria-current` in the sidebar. Dropping the form's `ref` is green in the unit suite (no DOM) and is held by the journey's B1 steps, by reading. Green and reported: R1, R2, R3. Green and not reported: dropping `md:items-stretch` in the sidebar (layout only; the browser's job).
- **Criteria:** A1 to A4, A6, B2, B5 have unit tests; B1, A5 (he, from the list) and "home is static" have e2e; A7, A8, B3, B4, B6 and the rest of A5 rest on the browser evidence, as the brief planned. I read that evidence; I did not repeat it.
- No new dependency, env var, copy or API change; no invariant broken. `make verify` and `make e2e` were not run by me.

Verdict: `ready for verification`. 0 blockers, 0 majors, 4 minors, 2 notes.

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| UX-1 | minor | `apps/web/src/components/app-sidebar.tsx:90-93` (the `SignOutButton` className) | The brief wanted sign-out "aligned with the items". The position and the start edge are, but the type is not: the `Button` brings `font-medium`, so "התנתקות" / "Sign out" is weight 500 while "כל העסקים" and "החשבון שלי" (the items it sits between) are 400. Visible in English at 320, where "Sign out" is bolder than "My account" beside it. Add `font-normal` to the className. | `/en/businesses/<id>`, 1280 or 320 px: `getComputedStyle` of `nav a[href="/en/account"]` gives 400, of the sign-out button 500 (`dash-en-320.png`, `dash-he-1280.png`). | fixed in `031b404` |
| UX-2 | minor | `apps/web/src/components/header-frame.tsx:45-46` | On `/account` the header link is `aria-current="page"` but looks exactly like on the other pages (the same ghost grey), so a sighted owner gets no sign of "you are here". The sidebar marks its current item (`bg-accent-faint`, foreground text). Screen readers do hear it. A one-class style on `[aria-current=page]` (for instance `text-foreground`) would do; or accept, since the page's `h1` says the same. | `/account` at 390 or 1280, he or en: "החשבון שלי" in the header is the same grey as "התנתקות" (`account-he-1280.png`). | fixed in `031b404` |
| UX-3 | minor | `apps/web/src/components/app-sidebar.tsx:84,92` | In the sidebar the account link and sign-out are 40 px high (`ITEM` and `h-10`). The header's two entries are the kit's 44 px, and the language switch next to them in the same row is 44. On a phone these are the two controls in the sidebar the owner taps without a nav item's context, with 8 px between them. 40 px is the design's item height, so this follows the design; if the owner wants phone tap targets at 44, the phone row can use `h-11` and `md:h-10`. Reported because the 44 px rule in `web.md`'s kit note is for "every width". | `/businesses/<id>` at 390: account link, sign-out 91 x 40, switch 85 x 44, all on y 286-328 (`dash-he-390.png`). | not fixed: D6 makes the sidebar entries like its 40 px items |
| UX-4 | note | `app-shell.tsx` / `header-frame.tsx` at 320 px | At 320 px the group splits into two rows, so the header is three rows and 161 px tall (account link and sign-out, then the switch alone); the dashboard's stacked sidebar in English is 395 px (+44 px: the switch wraps below the other two). No horizontal scroll, nothing clipped, Tab order still matches the reading order (account, sign-out, switch) in he and en. 375 and 390 behave as the brief says: header 109 px, three 44 px controls on one second row, `scrollWidth == clientWidth` on the four pages in he and en; `h1` visible without scrolling at 390 x 844 (dashboard `h1` ends at y 423). 320 was not in the criteria, so only a note. | `/en/businesses` at 320 px (`account-en-320.png`, `dash-en-320.png`). | no change |
| UX-5 | note | `sign-out-button.tsx` / `submit-button.tsx` (pending) | While signing out the button keeps its width and height (checked: he and en, header and sidebar, 390 and 320: same box before and during, no wrap, no shift of its neighbours) and shows the pending label. Two things, both from the shared `SubmitButton` and so not new, but now in the frame of every page: the pending label is 50 % opacity of an already muted text (about 2.6:1, T079 covers the look of disabled buttons); and a disabled button drops keyboard focus to `<body>`, with no live region, so a screen-reader user who pressed it hears nothing until the sign-in page loads. No change asked here. | Delay the POST of the sign-out form by 4 s (a Playwright `route`), press it: `document.activeElement` is `BODY`; `pending-header-he-390.png`, `pending-sidebar-en-320.png`. | no change here (T079) |
| UX-6 | note | what a screen reader hears | Header pages: a `banner` with "AI Business OS", link "החשבון שלי", button "התנתקות", link "English" (with `lang="en"`), then `main` with one `h1`; the order is the same as the visual order. Dashboard: one `navigation` "ניווט ראשי" holding the product, the business, "סקירה", "כל העסקים", "החשבון שלי", the button "התנתקות" and the switch, then `main` with one `h1`; no duplicate account link. Fine. One thing to know: in the sidebar the sign-out action is inside the `navigation` landmark (the switch already was). The header pages have no `navigation` at all. Not a defect; the owner may prefer to keep it. Tab order, 2 px ring and `:focus-visible` are right at every stop: dashboard (overview, all, account, sign-out, switch), create (account, sign-out, switch, "כל העסקים", name), he and en, 1280 / 390 / 320; the ring is not clipped by the sidebar edge. | Tab through the pages at the widths above. | no change |
| UX-7 | note | no design for the entries | Judged on the tokens only, as the brief says. The entries are two quiet grey ghost items next to the boxed language switch; on a phone the three read as one tidy row and the switch, a `secondary` button, is the heaviest of them; the owner should say whether that weighting is wanted. Nothing in them reads wrong: no hex value, no `left`/`right`, no new string (`apps/web/messages` has no diff), `px-[11px]` in the sidebar is the one one-off value and is explained in its comment. Not a finding: no light theme exists (dark only by the owner's decision), so there is nothing to check there. Also by design: a signed-in owner on `/`, sign-in or a 404 sees no entries; and a half-filled create form is lost on "החשבון שלי", "התנתקות" and "כל העסקים". | `list-he-390.png`, `create-he-390.png`, `dash-he-1280.png`. | no change |
| UX-8 | note | language switch that keeps the create form (`locale-switch.tsx:28`) | Works as the brief says in the browser at 390 px, by mouse and by keyboard (Enter on the switch): a name with Hebrew and Latin ("Salon ברק 123", order kept), `Europe/London` and "Barbershop" come across to `/en/businesses/new` and back; `lang` and `dir` flip; no console error or warning; the page is not scrolled. After an error the message is not carried (as decided, D7): the name field was empty and "Enter the business name." disappeared on the switch back, the other two values stayed. Keyboard focus is on `<body>` after the switch, so the next Tab starts at the top of the header; a full page load did the same before, so nothing got worse. | `sw-before-he-390.png`, `sw-after-en-390.png`, `sw-error-en-390.png`, `sw-after-he-390.png`. | no change |

Verdict: ready. No blocker or major. Counts: 0 blocker, 0 major, 3 minor (UX-1, UX-2, UX-3), 5 note. Checked in a browser on the production build (3075/8075): he and en, 1280 / 390 / 375 / 320, the list, create, account and dashboard; the wrapped header, the stacked sidebar, Tab order, the pending sign-out, the accessibility tree, and the language switch with the create form. Not checked: the API-down and Auth-down error states (the servers must not be stopped; the build log has them), `error.tsx`, and a light theme (none exists). The Hebrew text of the two entries is the owner's earlier approved copy (`Account.title`, `Account.signOut`); nothing new to approve. Test user made for this review: `t075-552ab390-ux@example.com`, with one business `a6b5c56f-6fcc-4102-836c-b94c627a30a6` ("סלון בדיקה UX"). A first sign-up of mine, whose script failed before the address was saved, left one more user `t075-<8 hex>-ux@example.com` with no business; find it by that pattern, created at about 13:20 UTC on 2026-12-02. Screens: `tasks/evidence/T075/review/`.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/web/src/auth/actions.ts:191` (`signOutAction`), now reached from every signed-in page | When the session cookie is already gone (the person signed out in another tab first), pressing sign-out ends at `/sign-in` but does not empty the router's memory, and Back shows the private pages again: the account's email and id, the business's name, the list. Next empties it only when the action changed a cookie or asked for it, and here there is no cookie left to delete. On a shared computer, a person who signed out in both tabs leaves their data one Back away. The action is as before T075, when it was on `/account` and in the error states only; now any two open tabs are enough. Fix: call `refresh()` from `next/cache` at the start of the action (it marks the answer as revalidated whatever the cookies were; called first, a cookie deletion after it still sets the stronger mark it sets today), and add the case to a test. | Open `/businesses`, then the account through the header. In a second tab press "התנתקות". In the first tab press "התנתקות", then Back: `/account` with the email. The action's answer has no `x-action-revalidated` header. With that header (`2`, what `refresh()` sends) added to the same answer on its way to the browser, Back asks the server and ends at `/sign-in?next=%2Faccount`. The same from the list and the dashboard. | fixed in `c7f9c1b` (the orchestrator's decision, an exception to "Out of scope") |
| S2 | minor | `apps/web/src/proxy-session.ts:38` (not changed here), with the links beside sign-out in `header-frame.tsx:44` and `app-sidebar.tsx:84` | Sign-out can be undone by a late prefetch. With an access token that has expired (a page left open for an hour), the proxy refreshes the session on a prefetch too, and that answer sets a new session cookie. If it arrives after sign-out's answer, the browser is signed in again, until that access token expires (the web and the API check it without asking Auth). It needs the answers to arrive in the wrong order, so it is rare and a follow-up is enough. Older than T075, but the account link and the language switch now sit on both sides of the button, and moving the mouse over them sends exactly these requests. Fix direction: sign-out leaves a short-lived `HttpOnly` cookie with the signed-out `session_id`, and the proxy and `readSession` treat a session with that id as none. Do not just skip the refresh on prefetches: the page would then use up the refresh token and could not store the new one. | A proxy that holds prefetch answers for 2.5 s, an expired `expires_at` in the cookie, then sign-out: 0 session cookies after `/sign-in`, 1 after the late answers, and `/businesses` shows the business. With natural timing, after the page was idle for an hour, moving to the button sent two `GET /account` and two `GET /en/businesses` prefetches before the POST; that one run ended signed out, as it should. | not fixed here: proposed as a row in the Outcome |
| S3 | note | `apps/web/src/business/create-draft.ts:43` | The draft is not tied to an account. If B signs out and A signs in in another tab of the same browser, B's old tab still shows B's typed name, and the switch there carries it into a form that runs as A. It reveals nothing new (the text was already on that screen, and submitting it there as A was possible before), so no change is asked. The same old tab also shows B's list on Back, as before T075. | Two tabs, one browser: B types a name in tab 1; in tab 2 sign out and sign in as A; press the switch in tab 1: the English form has B's name. | no change |

What was tested (production build on 3075; own users; my own delaying proxy in front of it where an order of events was needed):

- **The draft cannot outlive the form that stored it.** By reading: `draft` is set only while a `reader` is registered, and whatever removes or replaces that reader also clears the draft. So the unmount clear (the addition to D8) is sound, and a late cleanup cannot touch a newer form. In the browser: switch then Back before the answer, switch overtaken by "כל העסקים", a double press, Back and Forward after a switch, a 500, a dropped connection and a broken answer during the switch. No draft came back in a later form, and only the form the switch was pressed for ever had the values. `error.tsx` itself was not forced; React runs the same cleanup when a boundary replaces the form.
- **Sign-out pressed on a half-filled create form and overtaken** by the switch, "כל העסקים" or the account link, with sign-out's request or its answer delayed: all six end at sign-in with no session cookie, Back asks the server, and the next user who signs in in that tab (the two switch cases) gets an empty form.
- **Server memory:** only an effect and `onNavigate` write to the module; rendering reads. No typed name in the server's log.
- **Sign-out itself:** the action is unchanged, `scope: "local"`. POST only: a GET with the action's id answers the page and the session stays. `Origin: https://evil.example` and `Origin: null` are refused (500, no cookie set). Nine `locale` values (`//evil.example`, a full URL, `en/../x`, a file, two values, none, ...) end only at `/sign-in` or `/en/sign-in`. With an expired access token, with JavaScript and without it, the cookie is gone afterwards: the deletion comes after the proxy's refresh.
- **Reachable:** every branch after `requireUser` or `loadBusiness` has the entries, the error branches too (by reading, and the builder's browser runs with the API and Auth down, which I did not repeat). `error.tsx`, the 404s, home and the recovery page have none, as D2 accepts; they had none before.
- **Frame and home:** `HeaderFrame` reads no cookie or session. Signed-in pages answer `private, no-store`.
- No table, API route, secret, token or model call is touched.

Verdict: changes needed (no blocker, no major). Fix S1 here: it is one line, and T075 is what puts this button on every page. S2 can be a follow-up task. S3 needs nothing.

Fix pass checked by the task session against each finding, by reading `614bf8f..628617b`: every "fixed" above is addressed. No agent of the panel ran again.

---

## Verification — written by `verifier`

Verified on commit `cad7f1f`, 2026-12-02, by `verifier`. Real stack: `next start` on 127.0.0.1:3075, API on 8075, a second web server
on 3076 with `SUPABASE_URL=http://127.0.0.1:9` (Auth down), Chromium by Playwright, scripts from the session scratchpad (copied, my own
users `t075-<hex>-va|vb|vc@example.com`). Long output: `tasks/evidence/T075/verify-*.txt`.

### Gate

| | Steps and output | Result |
|---|---|---|
| G1 `make verify` | `make verify` (full output `verify-make-verify.txt`): doctor, lint, typecheck, imports, secrets-guard, secrets ok; api `1032 passed, 1 skipped`; api-contracts 5; ui 110; apps/web `63 files, 2002 passed`; integration `753 passed, 1 skipped, 1 warning`; tenant-isolation `234 passed`; contract-check ok; llm-replay `34 passed, 1 skipped`; build ok. Last line `RESULT: pass`. No stage printed `SKIP` | pass |
| G1 `make e2e` | `make e2e` (`verify-make-e2e.txt`): `23 passed (12.0s)`, then `e2e cleanup: run 0e059421: removed 3 users and 1 businesses and 1 mail messages, 0 left` | pass |
| G1 no copy change | `git diff origin/main...HEAD --stat -- apps/web/messages` prints nothing | pass |
| G1 files on the list | `git diff origin/main...HEAD --stat`: 105 files. Outside "Files likely touched": `account/page.tsx`, `src/account-entries.test.ts`, `src/test-support/businesses.tsx`, `all-businesses-link.tsx`, `tests/e2e/urls.spec.ts`, `tests/e2e/recovery.spec.ts`, `auth/actions.ts`, `auth/actions.test.ts`, `auth/real-library.test.ts` (the Build log's R6 and S1 rows say so) | not met as written; accepted deviation, the orchestrator decides |
| G2 screens | I re-ran the screen script (A7) into my own folder and compared with the committed `tasks/evidence/T075/*.jpg`: the 12 found-state screens and 4 error screens exist at the right sizes; I looked at 6 pairs (dashboard he 390, account en 1280, create en 390, dashboard error he 390, list he 1280 and, via A7, the others by their measurements). All match the running app; the only difference is the data (my list has two businesses). None is out of date. Not retaken: the `focus-*` shots (A8's numbers re-run, below) | pass |

### Part 1

| | Steps and output | Result |
|---|---|---|
| A1, A2 | Unit tests (in `make verify`, apps/web 2002 passed): `app-sidebar.test.tsx`, `header-frame.test.tsx`. I did not run them alone or mutate them. In the browser the DOM order is link, form button, switch (A4, A7, A8 below) | pass (unit within the gate) |
| A3 | `p1-a3.mjs` (`verify-a3-a4-a9.txt`): 109 `ok`, 0 `FAIL`: home, sign-in, sign-up, forgot, reset, unknown url, not-a-uuid, `/api/x`, random uuid, another user's id, he and en, with no session and with a session: 0 account links, 0 sign-out buttons or forms, no sign-out text. Auth-down and API-down states: `verify-error-*.txt` (A4). `error.tsx` not forced in a browser | pass |
| A4 | Same file: list, create, account, dashboard, he and en: `[1,1,1]` and both in the header (the dashboard's in the `nav`), `aria-current="page"` only on `/account`. Error states: `verify-error-api-down.txt` (API stopped: list, account, dashboard, he and en) 20 `ok`; `verify-error-auth-down.txt` (3076: list, create, account, dashboard) 18 `ok`: each shows its error message, one link, one form, both in the header, none in `<main>` | pass |
| A5 | `p1-a5.mjs` (`verify-a5.txt`): dashboard, list, create, account in he and en: ends on `/sign-in` or `/en/sign-in`, `sb-*` cookies `[1, 0]`, `/businesses` 307 to `/sign-in?next=%2Fbusinesses` (8 `ok`). Error state with the API stopped: he and en, same result. Auth down (3076) create page: same. Back after sign-out: lands on `/sign-in?next=...`, nothing private (8 cases). `grep signOut apps/web/src` outside tests: only `auth/actions.ts` and the form in `sign-out-button.tsx` (`<form action={signOutAction}>`); the only route file is `auth/recovery/route.ts` (GET for the emailed link, does not sign out) | pass |
| A6 | Unit tests (in the gate). In the browser: `/account` screenshots show "All businesses" above the h1 with email and id below; the link went to `/businesses` and `/en/businesses` in A3/A8 runs. Error state: `verify-error-api-down.txt` shows the account error state. I did not click the way-back link in the error state | pass (unit in the gate, normal state seen; error-state link by unit only) |
| A7 | `p1-a7.mjs` (`verify-a7.txt`): 124 `ok`, 0 `FAIL`. 1280, 390, 375, he and en: `scrollWidth == clientWidth` on list, create, account, dashboard; 1280 header one row; 390 and 375 a second row with three 44 px controls, no overlap; dashboard sidebar 232 px at 1280; the three share a row at 390/375 and the h1 ends above 844; signed-out home, sign-in, forgot-password headers `0 0 W 69` (compared to T073's recorded numbers, not to a base-commit build: I did not build the base) | pass (signed-out comparison is against recorded T073 numbers) |
| A8 | `p1-a8.mjs` (`verify-a8.txt`), he, 1280: dashboard Tab order `סקירה, כל העסקים, החשבון שלי, התנתקות, English`; create `החשבון שלי, התנתקות, English, כל העסקים`, then the name input; every stop has the 2 px solid ring with 2 px offset in the `--ring` colour and `:focus-visible`; Enter on sign-out ends at `/sign-in`, `/businesses` 307. Screenshots are the builder's committed `focus-*.jpg` (not retaken by me) | pass |
| A9 | `p1-a3.mjs`: `ok A9 rows 56, not as in T073's table 0` (the 56-row C5 table gives the same statuses and locations). `make verify` build output lists `● /he`, `● /en` (static) and every private page `ƒ`. `urls.spec.ts` home checks in `make e2e` pass. `frames.test.ts`, `route-boundaries.test.ts`, `keyboard.spec.ts` unedited (git diff shows no change to the first two, `keyboard.spec.ts` not in the diff) and green | pass |

### Part 2

| | Steps and output | Result |
|---|---|---|
| B1 | `check.mjs` (`verify-b1-b6-check.txt`): name `סלון Dana & בניו`, `Europe/London`, `barbershop`; switch: URL `/en/businesses/new`, values kept; back: `/businesses/new`, values kept. `p1-b.mjs` (`verify-b1-submit-b7.txt`): after a switch there and back, submit gives the dashboard `סקירה · מספרת מעבר T075` with `Europe/London` and the category. The `lang="en"` attribute is waited on by the script's `waitForFunction` | pass |
| B2 | Same run: only a category `["","Asia/Jerusalem","other"]`; only a name `["x","Asia/Jerusalem",null]`; nothing typed `["","Asia/Jerusalem",null]` | pass |
| B3 | Same run: reload fresh; leave by Back, switch on the list, come back: fresh; Back after a switch: fresh; session expired before the switch then another user: fresh in en and he; signed out then another user, same JavaScript memory (marker 1): fresh in en and he. I did not test "leave by the כל העסקים link" separately; the script leaves by `goBack` | pass |
| B4 | Same run: `localStorage` 0, `sessionStorage` 0, no query, no cookie (httpOnly too) holds a value. `grep -rnE "localStorage|sessionStorage" apps/web/src` outside tests: no output | pass |
| B5 | Unit tests in the gate (create-draft, form, focus). Browser: cmd-click opens a fresh tab and the original keeps its values; a switch pressed while the create is sent does not refill the form | pass |
| B6 | `hydrate.mjs` and `p1-dev.mjs` on `next dev` (`verify-b6-dev-hydrate.txt`): hard load of both locales gives the fresh form with focus outside it; after typing and switching both ways the values stay and focus is outside the form; 0 console errors or warnings on the 8 pages (list, create, account, dashboard, he and en) | pass |
| B7 | `verify-b7-dashboard.txt`: dashboard he to en and back works. `verify-b1-submit-b7.txt`: home both ways, `/?x=1` to `/en?x=1`, sign-in with the query kept: ok. Its last two lines are `FAIL` because that script clears the cookies and then re-reads the same context's state (empty), a bug in the script: the separate dashboard script above, run afterwards, passes. `keyboard.spec.ts` (query kept) is green in `make e2e` | pass |

### S1 (Back after sign-out, production build; `verify-s1.txt`)

Steps: client-side links fill the router's memory (list, account, list, dashboard, then the start page); press sign-out; press Back; look for the account email, the user id and the business name in the page text. The check can see data: a fresh sign-in on `/account` shows the email and id and the list shows the business name (sanity lines at the end of the file; my first sanity run printed `false` because it read the text before the page had loaded, the rerun with waits is `true`).

| Case | Result |
|---|---|
| 1, session cookie already gone (a second tab signed out first, `sb-*` cookies 0), then sign-out in the first tab, Back: from `/account`, the list, the dashboard | each ends on `/sign-in?next=%2Faccount`, `%2Fbusinesses`, `%2Fbusinesses%2F<id>`; sign-in form only; leaks `[]` x 3. pass |
| 2, normal sign-out from `/account` and the dashboard, Back | `/sign-in?next=...`, leaks `[]` x 2. pass |
| 3, Auth down (3076): `/account` hard-loaded (its error state), client-side to the list's error state and back, sign-out there, Back | `sb-*` cookies 0, Back `/sign-in?next=%2Fbusinesses`, leaks `[]`. pass, with a limit: on 3076 no private page ever shows the email or name, so the leak check cannot fail there; what is proven is that sign-out works with Auth down and Back lands on sign-in. I did not run "before the fix" builds; the fix's red proof is the builder's |

### Two cases the brief did not list (`verify-extra-cases.txt`)

1. Double-click on sign-out on `/account`: ends once on `/sign-in`, no sb cookie, no error text. My script counted 3 `role=alert` elements and flagged it; they are the sign-in form's two empty live regions and Next's route announcer, the same three as on a plain visit to `/sign-in` (printed in the file). pass.
2. `/account` in Hebrew, switch to English (client-side), sign out: the link has `aria-current="page"`, one sign-out button, ends on `/en/sign-in`; typing `/account` afterwards redirects to `/sign-in?next=%2Faccount`. pass.

### Odd things

- `make e2e` and `next dev` write to the same `.next`; after `next dev` the production `next start` still ran (I re-ran A7 and the API-down screens afterwards, all green).
- With the API stopped, the first run of `MODE=auth` was with the API down as well; I re-ran it with the API up (the file holds that run).
- `session("vc")`'s saved state stopped working for page loads after the S1 run (it showed the sign-in page); every script that needs a session after sign-out uses a fresh sign-in. No product issue found: each sign-out in S1 uses its own sign-in.

Cleanup: servers on 3075, 3076, 8075 stopped (no listener on any); ports 3000 and 8010 untouched. Deleted by exact id (`verify-cleanup.txt`): `businesses deleted|4`, `users deleted|3` (`9bb73ea8-1af7-4885-b1ed-2498911604d8`, `858f586c-fb91-42a9-84f5-2987418130c0`, `48483dfa-fc17-4960-ac53-c93a4554e511`), `left|0|0`.

Definition-of-done lines not met:

- "Nothing outside the brief's scope was changed" and G1's file list: 9 files outside the list (named above), explained in the Build log (R6, S1). Needs the orchestrator's acceptance.
- "Matches its screen in docs/design (or the task file says no design exists)": met, the Build log says no design exists; the owner has not yet seen the entries (Build log "Not done").
- "Pull request merged with green CI", "board row moved to done", "task file has its Outcome section": not yet, the orchestrator's step.
- "`ux-reviewer` findings closed": UX-3 is "not fixed" by decision (D6); UX-4 to UX-8 are notes. Minor findings are to be fixed or turned into rows (S2 is proposed as a row, not yet on the board; UX-3 and UX-5 point at T079). Not verified by me.
- Empty and loading states: the create form's loading (sending) state was seen only through D11; no empty-list screen of the list page was looked at by me (my user's list always had a business).

### Two gaps closed by the task session after this section

Both on `dfcd54d` (the code is `cad7f1f`'s), production build, with an own user that is deleted again.

- **S1, case 3, in a form that can fail** (`tasks/evidence/T075/s1-auth-goes-down.txt`): the web server reached Auth through a forwarder. The
  list, the new business and `/account` with its email were opened with Auth up, then the forwarder was killed, then sign-out was pressed. It
  ended at `/sign-in`, no session cookie was left, and Back twice gave `/sign-in?next=...` with no email and no business name. pass
- **B3 by the "כל העסקים" link itself** (`tasks/evidence/T075/b3-all-businesses-link.txt`): type, leave by the link, open the create page again: fresh.
  The same with a language switch on the list in between, and after a real hand-over. No document request, so the same JavaScript memory. pass

---

## Outcome — written by the orchestrator

*Drafted by the task session, settled by the orchestrator on 2026-12-02.*

- Merged as: pull request #84 (squash)
- Orchestrator's checks: read the code diff, every finding's status and the verification. GitGuardian fails on #84 for incidents 42549701 to 42549704 only:
  T092's test values already on `main`, no real secret; not a required check. CI was red once, on a race in T092's e2e test, reproduced against the real build
  and fixed in `8fcdafa` (test only).
- What works now: every signed-in page has "החשבון שלי" and "התנתקות", in the sidebar on a business's dashboard and in the header everywhere else, error states
  included. `/account` has a way back to the list. The language switch on the create page keeps the name, the time zone and the category. After sign-out, Back no
  longer shows private pages, also when the session was already ended in another tab.
- Accepted by the orchestrator (both):
  - **G1's file list is not met as written.** Nine files are outside "Files likely touched": `account/page.tsx`, `account-entries.test.ts`,
    `test-support/businesses.tsx`, `all-businesses-link.tsx` (a comment), `urls.spec.ts` (home stays static, your note), `recovery.spec.ts` (a comment), and for S1
    `auth/actions.ts`, `auth/actions.test.ts`, `auth/real-library.test.ts`. The Build log says why for each.
  - **S1 changed `signOutAction`**, which the brief had out of scope: your decision of 2026-12-02, not an owner approval.
- For the owner to look at: no design exists for the account and sign-out entries. They are built from the tokens (`dashboard-found-he-*.jpg`, `list-found-he-*.jpg`,
  `account-details-he-*.jpg` in `tasks/evidence/T075/`).
- Not verified: `error.tsx` was not forced in a browser; a source test says it has no entries.
- Follow-up tasks, on the board (T086 is new; T102 and T079 got a note):
  - **T086 (S2), sign-out can be undone by a late prefetch** (`security`; `apps/web/src/proxy-session.ts`; older than T075). With an expired access token, the proxy also refreshes the
    session on a prefetch, and that answer sets a new session cookie. If it arrives after sign-out's answer, the browser is signed in again until that access token
    expires. *Reproduce:* put a proxy in front of the web server that holds prefetch answers for 2.5 s, set an expired `expires_at` in the session cookie, move the mouse over the
    account link, then sign out: 0 session cookies at `/sign-in`, 1 after the late answers, and `/businesses` shows the business. *How likely:* rare. It needs a page
    left open for about an hour and answers in the wrong order; the one run with natural timing ended signed out. *Direction* (from the security review): a short-lived
    `HttpOnly` cookie with the signed-out `session_id`, which the proxy and `readSession` treat as no session. Skipping the refresh on prefetches is not a fix: the page would use up
    the refresh token and could not store the new one.
  - **T102** (UX-4): the stacked sidebar is still 351 px high on a phone. At 320 px the English one is 395 px and the header takes three rows (161 px); nothing is clipped.
  - **T079** (UX-5): the pending sign-out label has low contrast, like every disabled button.
- Proposed handoff line: T075 done: account link and sign-out are in the frame (`HeaderFrame account="link"`, `AppSidebar`), never in a page's body. A new signed-in page
  that uses `HeaderFrame` must pass `account`, or `account-entries.test.ts` fails. The create form's values cross the language switch in browser memory
  (`business/create-draft.ts`).
- Docs, rules or skills changed because of what we learned: `apps/web/README.md`, `docs/design/README.md` "Layout", `docs/process/testing.md`. No ADR: nothing here is
  expensive to reverse.
