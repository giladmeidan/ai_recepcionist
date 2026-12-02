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

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, UI/UX, Security), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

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
