# T072 — Create-business page (split from T046, Part B)

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` `security` |
| Depends on | T046 (done, #68: `/businesses` list, `/businesses/[id]` dashboard, `api/businesses.ts`, `api/envelope.ts`, `Card`), T008 (done: `POST /v1/businesses`), T028 (done: `requireUser`), T031 (done: server-action form pattern), T063 (done: tokens, `Button`/`Input`/`Label`) |
| Branch | `task/T072-create-business-page` (cut from `origin/main` 1df4b09) |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

This brief carries over Part B of `tasks/T046-business-workspace-web.md`: its scope, criteria B1–B12,
files, test plan and the copy rows marked B. The owner approved all of that on 2026-12-01. Nothing here
re-plans it. What changed is the detail, now that Part A is on `main`. The brief names the real files,
helpers and tests that Part A built, and it fixes the three places where the T046 draft would not
work as written:

- Node's time-zone list has no `UTC` (B2).
- The `(list)` group cannot hold this page (In scope 1).
- The radio toggles need a focus ring drawn on the label (B13).

Two criteria are added, B13 (keyboard) and B14 (another origin). They only verify behaviour that the
definition of done already requires: no new behaviour and no new copy.

### Goal

A signed-in owner opens `/businesses/new` from their businesses page, enters a name, keeps or changes
the preselected `Asia/Jerusalem` time zone, picks one of the five categories, and lands on the new
business's dashboard. The page works in Hebrew right-to-left by default and in English, on a phone and
on a desktop. Every input is checked again on the server before the API is called. This is the missing
middle step of the Phase 0 exit criterion "the owner signs up, creates a business and sees the
dashboard in Hebrew, right-to-left" (T013 automates the journey and depends on this task). It is also
the web side of product plan WS-2 ("create … business workspaces") and WS-4, limited to name, category
and time zone.

### Owner decisions this brief builds on (do not re-ask)

- **W-Q1** (2026-12-01): the time-zone field preselects `Asia/Jerusalem`. The owner sees the field and
  can change it.
- **Category** (T008, 2026-11-28): required, no default. The codes are `hair_salon`, `barbershop`,
  `nail_studio`, `beauty_salon` and `other`. Each is labelled by the approved `Categories.*` key, which
  is already in both catalogues. `Categories.barbershop` is "מספרת גברים" in Hebrew.
- **No idempotency key** on create (T008 Q3): the button is disabled while the request is pending.
- **Copy:** the 14 rows marked B in T046's "Copy for the owner" are approved as written (below,
  "Copy (approved)"). Any other user-facing text is new and pending ("New copy for the owner").
- **Q6** (T046 Risks, accepted by the orchestrator 2026-12-01): the web lists Node's ICU zones,
  filtered by the API's policy. If the API refuses a zone, the reply is a 422 on `time_zone`, which shows
  `CreateBusiness.errorTimeZone`, and the owner keeps the name and category they entered. A zone that
  the API knows but Node lacks is simply not offered. An API endpoint that lists zones is a follow-up,
  and only if a real mismatch shows up. **Measured for this brief:** under Node 24.22.3,
  `Intl.supportedValuesOf("timeZone")` returns 418 names. All 418 pass the policy filter, and all 418
  are in the API's `tzdata` 2026.6 `zones` list, so there is no mismatch today. The list has **neither
  `UTC` nor `Etc/UTC`**, and it uses ICU's older canonical names (`Asia/Calcutta`, `Europe/Kiev`). The
  API accepts those names.

### API facts the web must match (read from `main` at 1df4b09; no change)

- `POST /v1/businesses` with a JSON body of exactly `{name, time_zone, category}`
  (`components["schemas"]["CreateBusinessRequest"]`). Extra fields are refused with a 422.
  - 201: a `BusinessView`.
  - 422 `validation_error`: `error.details[]` items of `{loc, msg, type}`, with `loc` such as
    `["body","name"]`, `["body","time_zone"]` or `["body","category"]`. No input is echoed.
  - 401 `unauthenticated`.
  - 503 `database_unavailable` or `auth_unavailable`.
  - default: the error envelope.
- The name rule (`modules/identity/businesses.py`, `_clean_name`), applied in this order:
  1. Refuse any character in the Unicode categories `Cc`, `Cs`, `Cf`, `Zl` or `Zp`. This is checked
     **before** trimming.
  2. Trim with `str.strip()`.
  3. Require 1 to 120 **code points**.
  4. Require at least one `isalnum()` character.
- The time-zone rule (`_known_zone`): an exact, case-sensitive member of `tzdata`'s `zones` list, and
  either `UTC` or a name that contains `/`. `Etc/*` is refused, except `Etc/UTC`.
- The create runs in one transaction under the user's RLS context and writes two audit events. The
  database makes the id, so the client cannot choose it.

### In scope

1. **Page** `/[locale]/businesses/new` at `apps/web/src/app/[locale]/businesses/new/page.tsx`. The Hebrew
   path is `/businesses/new` and the English path is `/en/businesses/new`.
   - **Where it lives.** It sits beside `(list)/` and `[id]/`, not inside `(list)/`. The `(list)` layout
     checks the session with `next=/businesses`, and its `loading.tsx` would wrap this page. The static
     segment `new` takes precedence over `[id]`.
   - **No `loading.tsx` and no layout.** The page only checks the session and renders the form. With no
     loading boundary above it, a redirect thrown in the page is a real 307. Today
     `route-boundaries.test.ts` already fails if any `loading.*` other than `(list)/loading.tsx` appears
     under `businesses/`, so that test needs no change.
   - **Order of work in the page:**
     1. Check the locale with `hasLocale`.
     2. Call `requireUser(locale, "/businesses/new")`. The path is a constant, never read from the
        request.
     3. On `AuthUnavailableError`, show the page's error state.
     4. Otherwise render the `h1` `CreateBusiness.title` and one `Card` holding the form.
   - **Page title:** `generateMetadata` returns `CreateBusiness.pageTitle`.
   - **Error state** (Auth unavailable), in the shape of `BusinessesLoadError`:
     - the `h1` `CreateBusiness.title`;
     - a `role="alert"` line with the text from "New copy for the owner" (or its fallback);
     - a plain `<a>` styled as a secondary button, labelled `Businesses.retry`, that reloads
       `/businesses/new` in the page's locale through `getPathname`;
     - the `SignOutButton`;
     - no form, and no redirect.
   - **Layout:** a centred column, with the `Card` at the onboarding form's padding (`sm:p-8`, as
     `auth-card.tsx` uses). Use the same `h1` classes as the other app pages (`text-2xl font-medium`).
     The design's 32 px onboarding title and its subtitle line are not built: no copy is approved for
     them.
2. **Form** `apps/web/src/components/create-business-form.tsx` (`"use client"`). It follows
   `sign-in-form.tsx`:
   - `useActionState(createBusinessAction, initialState)`.
   - A `Fields` child that reads `useFormStatus` and disables the fields while the action is pending.
   - Always-present `role="alert"` regions that stay empty until there is an error.
   - A `role="status"` `sr-only` line.
   - `SubmitButton`.
   - `noValidate`.
   - A hidden `locale` field, which the action checks again.

   The fields, in order:
   - **Name:** `Label` (`CreateBusiness.nameLabel`) and `Input` with `id`/`name="name"`, `required`,
     `maxLength={120}`, `autoComplete="organization"`, `dir="auto"` and `defaultValue` taken from the
     state.
   - **Time zone:** `Label` (`CreateBusiness.timeZoneLabel`) and a native `<select name="time_zone"
     dir="ltr">`.
     - The options are the zone list, which the server page passes in as a prop. **Never compute it in
       the browser:** the browser's ICU can differ from the server's, and the action checks against the
       server's list.
     - Each option's text is the IANA name.
     - `defaultValue` is the state's zone, or `Asia/Jerusalem`.
     - Style it like `Input` (44 px, 8 px radius, `bg-background`, `border-input`,
       `aria-invalid:border-destructive`). Copy the class list from `packages/ui/src/components/input.tsx`
       and add a comment that names that file as the source. Rejected as heavier: a new `NativeSelect`
       component in `packages/ui`. No second screen needs it yet. The builder may still choose it if it
       stays inside the size budget, but must then add a test and a README line in `packages/ui`.
   - **Category:** a `<fieldset>` whose `<legend>` is `CreateBusiness.categoryLabel`, holding five
     `<label>`s.
     - Each label wraps an `<input type="radio" name="category" value="<code>" className="sr-only">`
       and the label text `Categories.<code>`.
     - Draw them as the design's segmented toggle: 36 px tall, 14 px inline padding, 8 px radius,
       transparent fill with `border-border` when unchecked. When checked (`has-checked:`): the soft
       fill `bg-accent`, `border-accent-border` and `text-accent-foreground`.
     - **The label must draw the focus ring** when its radio has keyboard focus, for example
       `has-focus-visible:` outline utilities with a 2 px ring colour and a 2 px offset. The global
       `:focus-visible` outline lands on the visually hidden radio, where nobody can see it. The
       `design-rules.test.ts` scan forbids removing an outline, not adding one.
     - The toggles wrap (`flex flex-wrap gap-2`).
     - None is checked at first. After an action, `defaultChecked` follows the state.
     - Rejected: the design's `aria-pressed` buttons, which need client state and a hidden input, and a
       `<select>`, which does not look like the design. A radio group gives arrow keys, a single choice
       and the form value natively.
   - **Errors:**
     - Each field has its own always-present `role="alert"` region under it, empty until there is an
       error, with the `not-empty:mt-1.5` pattern.
     - The name `Input` and the `<select>` get `aria-invalid` and `aria-describedby` pointing to their
       region when they are in error. The `<fieldset>` gets `aria-describedby` to its region; ARIA 1.2
       does not support `aria-invalid` on `group`, so the builder may put it on the radios instead and
       says which in the build log.
     - A non-field error (unavailable or generic) goes in one more region, just above the submit button.
   - **Focus after an error:** focus goes to the first field in error, in the order name, time zone,
     category (for the category, the first radio). A non-field error focuses the name field. Use the
     `answered` ref and effect pattern from `sign-in-form.tsx`.
   - **Submit:** `SubmitButton` with `CreateBusiness.submit` and `CreateBusiness.pending`. The
     `role="status"` line reads `CreateBusiness.pending` while the action is pending.
3. **Rules** `apps/web/src/business/rules.ts`. This is a plain module: not `"use server"` and not
   `server-only`, so the client form can import the category codes.
   - `CATEGORY_CODES`, in the order hair salon, barbershop, nail studio, beauty, other. Keep it
     `satisfies` against `Category`, so that `tsc` fails if the contract gains a code. Builder's choice:
     the shape guard's `CATEGORY_CODES` in `api/businesses.ts` may move here, or import from here, so
     that there is one list.
   - `checkName(value: unknown)`, which returns either the trimmed name or a problem (`required` or
     `invalid`).
     - It mirrors `_clean_name`, in the same order: refuse
       `/[\p{Cc}\p{Cs}\p{Cf}\p{Zl}\p{Zp}]/u` before trimming, then `trim()`, then count **code points**
       (`[...s].length`, not `.length`) from 1 to 120, then require `/[\p{L}\p{N}]/u`.
     - A value that is not a string (a `File`), and an empty or whitespace-only value, give `required`.
       Everything else that fails gives `invalid`.
   - `timeZoneOptions()`: `Intl.supportedValuesOf("timeZone")` filtered by the API's policy, **plus
     `"UTC"`** (Node does not list it, and the API accepts it), with duplicates removed and the list
     sorted.
   - `isKnownTimeZone(value)`: an exact member of `timeZoneOptions()`.
   - `isCategory(value)`: an own key of `CATEGORY_CODES`.
4. **Server action** `createBusinessAction` in `apps/web/src/business/actions.ts` (`"use server"`, which
   exports only async functions).
   1. Read the locale from the hidden field. An unknown value means `he`, as `localeOf` does in
      `auth/actions.ts`. The builder may copy those three lines, or move them to `i18n/` and use them from
      both places.
   2. `requireUser(locale, "/businesses/new")` runs **first**, before any input check or call.
      `AuthUnavailableError` gives the unavailable error. A missing session is the redirect that
      `requireUser` throws.
   3. Check all three fields with the rules from 3. **Every** problem goes into the returned state
      (name, time zone and category can all be in error at once). Any problem returns the state without
      calling the API.
   4. Call `createBusiness(token, { name: trimmed, time_zone, category })`. The object is built from the
      checked values only. Never spread or iterate the `FormData`.
   5. On `ok`, call `redirect({ href: "/businesses/<id>", locale })` from `i18n/navigation`, outside any
      `try`. The `id` comes from a body that passed the shape guard.
   6. Otherwise map the result to the state, as in B5. A 401 from the API uses
      `redirectToSignIn(locale, "/businesses/new")`.

   The state is `{ name, timeZone, category, errors: { name, timeZone, category, form } }`. Each error is
   a message key or `null`. The values echo what was submitted: the raw name string, the submitted zone
   only if it is a member of the list, and the category only if it is a known code. Then the
   `defaultValue`/`defaultChecked` re-render after React 19's form reset shows the person's input
   again. Error keys are message keys, never text (the lint rule does not read `.ts` files).
5. **API client** `createBusiness(token, body)` in `apps/web/src/api/businesses.ts`.
   - Generalise `apiGet` into one request helper for GET and POST, with the same `server-only`,
     `cache: "no-store"`, bearer token, `accept: application/json`, `redirect: "manual"` (a 3xx is
     refused and logged with no location) and 8 s `AbortSignal.timeout`. POST adds
     `content-type: application/json` and `JSON.stringify(body)`.
   - The body type comes from `@aibos/api-contracts`: `paths["/v1/businesses"]["post"]["requestBody"]...`
     or `components["schemas"]["CreateBusinessRequest"]`. There is no hand-written interface.
   - Results:
     - `ok` (201, and the body passes `toBusinessView`);
     - `invalid` with `fields`, a subset of `name`, `time_zone` and `category` read from
       `error.details[].loc`, where `loc[0] === "body"` and `loc[1]` is one of the three. The envelope
       and `details` are shape-checked, and a missing, null or odd `details` gives an empty set;
     - `unauthenticated` (401);
     - `unavailable` (503, no answer, timeout);
     - `error` (anything else, including a 201 whose body fails the guard, a 3xx, a 500 or a 404).
   - Log lines name `POST /v1/businesses`, the status and `describeEnvelope(body)`. They never include
     `details`, the token, the name or the body.
   - `listBusinesses` and `getBusiness` behave exactly as before, and their tests pass unchanged.
6. **Call to action** in `apps/web/src/components/businesses-view.tsx`. It is a `Link` (next-intl) to
   `/businesses/new` with the label `Businesses.createCta`, styled with `buttonVariants()` (primary).
   - **List state:** the page header becomes a row with the `h1` at the start and the call to action at
     the end (the design's page header: actions at the end). It wraps under the title on a phone.
   - **Empty state:** the call to action sits under the empty text, which tells the owner to create
     their first business. It does not appear again in the header.
   - **Error state** (`BusinessesLoadError`): unchanged, with no call to action.
7. **Messages:** the 14 B keys (below) go in `he.json` and `en.json`. `messages.test.ts` gains a
   `T072_KEYS` list and a pinned `APPROVED_T072` map, with the same two tests as T046's ("covers exactly
   the T072 keys", and "is the approved text in he and en"). It also gets a check that
   `CreateBusiness.errorName` contains `{max}`. The T046 lists stay as they are. If the owner approves
   the new key below, it joins `T072_KEYS` with its approved text.
8. **`apps/web/README.md`:**
   - the route `/businesses/new`;
   - the action and its rules;
   - the time-zone source (and why `UTC` is appended);
   - the file table rows for `business/rules.ts`, `business/actions.ts` and
     `components/create-business-form.tsx`;
   - the line at the top that says the create page "is T072".

### Out of scope

- Any change to `apps/api` (including `core/jobs`), `supabase/` (no migration), `tests/`
  (`integration`, `tenant-isolation`, `support`, `e2e`), `apps/workers` or `packages/api-contracts`.
  No new route and no contract change. If one seems needed, stop and write it under Open questions.
- Shared root files (`Makefile`, `scripts/`, root `package.json`, `pnpm-lock.yaml`, `pyproject.toml`,
  `uv.lock`, `.env.example`). None needs a change. No new dependency in `apps/web` or `packages/ui`.
- Playwright and any e2e test (T013). Visual-regression baselines.
- From the Onboarding design:
  - the step progress and step counter;
  - the subtitle and the card's intro line ("ארבעה פרטים בסיסיים…");
  - address, website and languages;
  - the "what happens now" column;
  - "start the setup interview" and "save as draft";
  - the design's own category set (קליניקה, משרד עורכי דין, …). The five codes from T008 are used
    instead.
- A back or cancel link from the create page to the list (Open question 3). The app-shell sidebar
  (T073). An account menu (T075).
- Localized or friendly time-zone names, a searchable zone picker, or grouping zones by region
  (Open question 4).
- An idempotency key, or any other protection against a duplicate beyond the disabled button (T008 Q3;
  Open question 5). A per-user cap on businesses (T051).
- Stripping invisible or bidi marks from a pasted name. The API refuses them, and so does the web
  (Open question 2).
- Editing, renaming or deleting a business; members and invites.
- `tasks/BOARD.md` and `HANDOFF.md` (the orchestrator's).

### Acceptance criteria

The terms used in these criteria:

- **Real stack:** the shared local Supabase, plus an API and a `next start` that the verifier runs
  itself on its own ports (for example 8172 and 3172), never stopping anything shared.
- **Screens:** screenshots in `tasks/evidence/T072/`, named `<screen>-<state>-<locale>-<width>.jpg`, at
  390 px and 1280 px, from headless Chrome over CDP with a scratchpad script that is not committed
  (T046's method).
- **Test users:** emails with the prefix `t072_` (for example `t072_a_<ts>@example.com`). They are made
  through the sign-up page, or with SQL as `psql -U postgres` in the db container. They are deleted
  afterwards: their businesses first (`delete from public.businesses where created_by in (select id from
  auth.users where email like 't072\_%')`; memberships and audit rows cascade), then the users. Before
  and after counts are pasted, and every email made is listed in the build log and in Verification.

B1. **Signed out, Auth down, and the route.**
- `curl -s -o /dev/null -w "%{http_code} %{redirect_url}"` with no cookie: `/businesses/new` gives `307`
  to `/sign-in?next=%2Fbusinesses%2Fnew`, and `/en/businesses/new` gives `307` to
  `/en/sign-in?next=%2Fbusinesses%2Fnew`.
- Signed in on the real stack, both paths give `200` with the form, not the dashboard's 404 (the static
  `new` segment wins over `[id]`).
- Unit test: with `requireUser` throwing `AuthUnavailableError`, the page shows the error state (the
  `h1`, the `role="alert"` text, the retry `<a href="/businesses/new">` (`/en/...` in English), the
  sign-out button and no `<form>`), and nothing redirects.
- Unit test: `requireUser` is called with `(locale, "/businesses/new")`.

B2. **Form.** A component test in `he` and `en` finds:
- a labelled name input with `required`, `maxlength="120"`, `dir="auto"` and
  `autocomplete="organization"`;
- a labelled `<select name="time_zone" dir="ltr">` with `Asia/Jerusalem` selected;
- a `<fieldset>` whose `<legend>` is `CreateBusiness.categoryLabel`, holding exactly five radios named
  `category`, with values exactly the five codes in the order above, each with its `Categories.*` label,
  and none checked;
- the submit button;
- `noValidate` on the form;
- a hidden `locale` field.

A unit test on `timeZoneOptions()` finds that it:
- contains `Asia/Jerusalem`, `Europe/London` and `UTC`;
- is sorted and has no duplicates;
- contains no name without `/` other than `UTC`, no `Etc/*` other than `Etc/UTC`, no `Etc/GMT+2` and no
  `Factory`.

The test does not pin the length (ICU updates change it).

B3. **The action checks the session first, then every input, before any call.** These are unit tests
with a fake `requireUser` and a counted fake `createBusiness` (or a fake `fetch`).
- `requireUser` is called first, with `(locale, "/businesses/new")`. When it throws a redirect, nothing
  else is called.
- Each case below returns the named field error and calls the API **zero** times:

  | Field | Value | Error |
  |---|---|---|
  | name | a `File` | `errorNameRequired` |
  | name | missing | `errorNameRequired` |
  | name | `""` | `errorNameRequired` |
  | name | `"   "` | `errorNameRequired` |
  | name | 121 Hebrew letters | `errorName` |
  | name | `"a\nb"` | `errorName` |
  | name | `"‮bad"` (Cf) | `errorName` |
  | name | `"a​b"` (Cf) | `errorName` |
  | name | `"‏סלון"` (RLM, Cf) | `errorName` |
  | name | `"a b"` (Zl) | `errorName` |
  | name | `"a b"` (Zp) | `errorName` |
  | name | `"!!!"` | `errorName` |
  | time zone | missing | `errorTimeZone` |
  | time zone | `""` | `errorTimeZone` |
  | time zone | `"asia/jerusalem"` | `errorTimeZone` |
  | time zone | `"Etc/GMT+2"` | `errorTimeZone` |
  | time zone | `"Factory"` | `errorTimeZone` |
  | time zone | `"Mars/Base"` | `errorTimeZone` |
  | time zone | `"EST"` | `errorTimeZone` |
  | category | missing | `errorCategory` |
  | category | `""` | `errorCategory` |
  | category | `"Hair_Salon"` | `errorCategory` |
  | category | `"clinic"` | `errorCategory` |
  | category | `"constructor"` | `errorCategory` |
  | category | `"__proto__"` | `errorCategory` |

- A form with all three wrong returns all three field errors.
- These names reach the API: a 120-character Hebrew name; `"  סלון Dana  "`, sent as `"סלון Dana"`;
  and 119 Hebrew letters plus one emoji (120 code points, 121 UTF-16 units).
- `UTC` and `Europe/London` reach the API.

B4. **Body allowlist and success.**
- The POST body is exactly `{"name","time_zone","category"}`, holding the checked values. A test form
  that also carries `id`, `role`, `created_by`, `business_id` and `$ACTION_KEY`-style fields forwards
  none of them, and the parsed request body has exactly three keys.
- A 201 with a valid view redirects to `/businesses/<id>` (he) or `/en/businesses/<id>` (en), read
  through `redirectTarget` from `auth/test-support.ts`.
- A 201 whose body fails the shape guard (a missing field, an id that is not a UUID, an unknown
  category) gives `errorGeneric`, with no redirect.

B5. **API errors.** Each case gives the listed result:

| API answer | Result |
|---|---|
| 422 with `loc` `["body","name"]` | `errorName` on the name field |
| 422 with `loc` `["body","time_zone"]` | `errorTimeZone` on the time-zone field (Q6) |
| 422 with `loc` `["body","category"]` | `errorCategory` on the category field |
| 422 with two known `loc`s | both field errors |
| 422 with no known `loc` (`["body"]`, `["body","extra"]`, `details` null or missing, a non-JSON body) | `errorGeneric` |
| 401 | redirect to `/sign-in?next=%2Fbusinesses%2Fnew` (`/en/...` in English) |
| 503, a network failure (rejected `fetch`), the timeout (a rejected `TimeoutError`), or `AuthUnavailableError` from `requireUser` | `errorUnavailable` |
| 500, 404, 409, 301, 302, 307, 308 | `errorGeneric` |

In every error case, the returned state holds the typed name, the chosen time zone and the chosen
category. A component test renders the form from such a state and finds them as `value`, `selected` and
`checked`. The verifier also checks this in the browser (React 19 resets the form after an action).

B6. **Error presentation and focus.**
- A field error sets `aria-invalid="true"` on that field (name input, select; for the category, as
  In scope 2 says) and `aria-describedby` to its message. The message sits in that field's
  always-present `role="alert"` region, which is in the markup and empty on a fresh form.
- A non-field error sits in the region just above the submit button.
- Focus tests (the `focus-after-error.test.tsx` pattern: refs with a `focus` spy, collected effects):
  - a name error focuses the name;
  - a time-zone error alone focuses the select;
  - a category error alone focuses the first radio;
  - name plus category focuses the name;
  - `errorUnavailable` and `errorGeneric` focus the name;
  - no error focuses nothing.

B7. **Pending.**
- A test with `useFormStatus` pending (the `pending-and-wiring.test.tsx` pattern): the button is
  disabled and shows `CreateBusiness.pending`, the three fields are disabled, the `role="status"` line
  reads `CreateBusiness.pending`, and the form is wired to `createBusinessAction`.
- Real stack: a double click on submit creates **one** business (a `psql` count of A's businesses before
  and after).

B8. **Logs.** On each failed create (422, 401, 500, 503, 3xx, network failure, timeout, a 201 with a bad
body) there is one `console.error` line. It names `POST /v1/businesses`, the status (or the error class)
and `code=`/`request_id=` through `describeEnvelope`.
- A test asserts that the token, `Bearer`, the business name, the `details[].msg` text and the time zone
  appear in no logged argument.
- A `code` with a newline is logged as `-`.
- The action itself logs nothing more that holds input.

B9. **Call to action.**
- Component tests in `he` and `en`: the empty state and the list state each have exactly one link with
  the text `Businesses.createCta` and `href` `/businesses/new` (he) or `/en/businesses/new` (en). In
  the list state it is in the header row with the `h1`. The error state has none.
- The existing list tests pass, with only additive changes.

B10. **Screens**, in `he` and `en`, at 390 and 1280 px:
- the list empty and with businesses, showing the call to action;
- the fresh form;
- a name error;
- a category error;
- all three errors at once;
- the unavailable error (the web pointed at a closed API port, as in T046), with the typed values still
  there;
- the pending state (a delaying stub API on another port, from a scratchpad script);
- the dashboard reached after success.

Also:
- At 375 px, `document.documentElement.scrollWidth === clientWidth` on the form (fresh and with all
  three errors) and on the list with the call to action, in both locales.
- The five toggles wrap, and the select does not widen the page.
- Optional: the Auth-unavailable error state, if the verifier can start a `next start` with Supabase at
  a closed port. Otherwise that state is unit-only (B1).

B11. **Real stack (the rest of T008's B8, and the wrong user).** Users `t072_a_…` and `t072_b_…`.
- A signs in, opens `/businesses` (empty), follows the call to action, creates "סלון Dana" with
  `Asia/Jerusalem` preselected and `hair_salon`, and lands on its dashboard.
- `psql` shows one new business with A's `created_by`, `time_zone` `Asia/Jerusalem`, `category`
  `hair_salon` and name `סלון Dana`.
- The same in English, with `Europe/London` and `nail_studio` chosen.
- B, signed in, sees neither business on `/businesses`, and gets 404 on A's new dashboard URL.

B12. **Gate, copy and boundary.**
- `make verify` ends `RESULT: pass`, and the only `SKIP` is `LLM replay`.
- `messages.test.ts` passes with `T072_KEYS` and the pinned text, and `make lint` passes (no hard-coded
  text).
- `physical-classes.test.ts` and `design-rules.test.ts` pass (logical classes, no hex, weights 400 and
  500, no ring removed).
- `route-boundaries.test.ts` passes unchanged.
- `grep -rn "SERVICE_ROLE\|service_role" apps/web/src` prints nothing.
- `git diff --stat origin/main...HEAD -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml pyproject.toml uv.lock .env.example`
  prints nothing.

B13. **Keyboard** (added: the definition of done's "keyboard reachable", no new behaviour). In `he` at
1280 px:
- Tab goes language switch, name, time zone, the category group (one stop), then submit. Each stop shows
  the visible 2 px emerald ring, and on the category group the ring is on the toggle, not on a hidden
  input. There is one screenshot per stop.
- Arrow keys move the choice between toggles. In RTL, the left arrow moves to the next toggle in reading
  order, which is the browser's native behaviour.
- On the list, Tab reaches the call to action with the ring.

B14. **Another origin** (added: verifies Next's server-action origin check for this action, the T031 AC7
method). On the real stack, signed in as A, replay the create action's request (the real `Next-Action`
id taken from the page) with `Origin: http://evil.example`.
- Expected: Next refuses it (status 500, "Invalid Server Actions request" in the web log), and A's
  business count does not change.
- The same request with the page's own origin creates one business.

### Copy (approved, carried over from T046 "Copy for the owner", rows B)

Approved by the owner 2026-12-01, final. Pin these literally in `messages.test.ts`.

| Key | Hebrew | English |
|---|---|---|
| `Businesses.createCta` | יצירת עסק חדש | Create a business |
| `CreateBusiness.pageTitle` | עסק חדש – AI Business OS | New business – AI Business OS |
| `CreateBusiness.title` | בואו נכיר את העסק שלכם | Tell us about your business |
| `CreateBusiness.nameLabel` | שם העסק | Business name |
| `CreateBusiness.timeZoneLabel` | אזור זמן | Time zone |
| `CreateBusiness.categoryLabel` | תחום העסק | Business type |
| `CreateBusiness.submit` | יצירת העסק | Create business |
| `CreateBusiness.pending` | יוצרים את העסק… | Creating the business… |
| `CreateBusiness.errorNameRequired` | צריך להזין את שם העסק. | Enter the business name. |
| `CreateBusiness.errorName` | השם יכול להכיל עד {max} תווים, ולפחות אות או ספרה אחת. | The name can have up to {max} characters and needs at least one letter or digit. |
| `CreateBusiness.errorTimeZone` | צריך לבחור אזור זמן מהרשימה. | Choose a time zone from the list. |
| `CreateBusiness.errorCategory` | צריך לבחור את תחום העסק. | Choose the business type. |
| `CreateBusiness.errorUnavailable` | השירות לא זמין כרגע. הפרטים שמילאתם נשמרו, נסו שוב בעוד רגע. | The service is unavailable right now. Your details are still here; try again in a moment. |
| `CreateBusiness.errorGeneric` | לא הצלחנו ליצור את העסק. נסו שוב. | We couldn't create the business. Try again. |

`{max}` is 120 (one constant, shared with `maxLength` and `checkName`). The following existing keys are
reused and not re-listed: `Categories.*` (the five toggle labels), `Businesses.retry`, `Account.signOut`,
`Account.signingOut`, `Header.productName` and `LocaleSwitch.names.*`.

### New copy for the owner (pending, not approved)

| Key | Proposed Hebrew | Proposed English | Where |
|---|---|---|---|
| `CreateBusiness.loadError` | לא הצלחנו לטעון את הדף. נסו שוב בעוד רגע. | We couldn't load this page. Try again in a moment. | The `role="alert"` line of the page's error state when Auth is down on page load (B1). No approved row fits. `errorUnavailable` says "your details are still here", which is untrue before anything has been typed. |

**If the owner has not approved this key before the build starts,** the builder uses the existing,
approved `Error.description` ("אירעה שגיאה. אפשר לנסות שוב." / "An error occurred. You can try again.")
for that line and records it in the build log. Switching to the new key later is a change to the message
files and the line in the component only. The orchestrator records the owner's answer under "Owner
approval".

### Files likely touched

- `apps/web/src/app/[locale]/businesses/new/page.tsx` (new), `page.test.tsx` (new)
- `apps/web/src/components/create-business-form.tsx` (new, client), `create-business-form.test.tsx`
  (new: structure, state round-trip, error wiring, pending), and a focus test (new, or a case in
  `focus-after-error.test.tsx`)
- `apps/web/src/business/rules.ts` (new), `rules.test.ts` (new)
- `apps/web/src/business/actions.ts` (new, `"use server"`), `actions.test.ts` (new)
- `apps/web/src/api/businesses.ts` (`createBusiness`, the shared request helper), `businesses.test.ts`
- `apps/web/src/components/businesses-view.tsx` (call to action),
  `apps/web/src/app/[locale]/businesses/(list)/page.test.tsx`
- `apps/web/src/test-support/businesses.tsx` (shared fixtures, if useful)
- `apps/web/messages/he.json`, `apps/web/messages/en.json`, `apps/web/src/messages.test.ts`
- `apps/web/README.md`
- Only if the builder picks the `NativeSelect` option: `packages/ui/src/components/native-select.tsx`
  and its test, `packages/ui/src/index.ts`, `packages/ui/README.md`
- `tasks/T072-create-business-page.md`, `tasks/evidence/T072/`

**Must not touch:** `apps/api/**` (including `core/jobs`), `apps/workers/**`, `supabase/**`, `tests/**`,
`packages/api-contracts/**`, `Makefile`, `scripts/**`, root `package.json`, `pnpm-lock.yaml`,
`pyproject.toml`, `uv.lock`, `.env.example`, `tasks/BOARD.md`, `HANDOFF.md`.

**Not in parallel with** T073 (Part C, sidebar: it moves the header out of `[locale]/layout.tsx` and
touches `businesses/new/`) or with any other `apps/web` task. It may run beside lane A's `apps/api` and
`core/db.py` work (T068), and beside T013 only if T013 does not start its create-business step before
this merges.

### Size

The estimate is about 380–420 changed lines of code, not counting tests and the message files:

| Part | Lines |
|---|---|
| request helper plus `createBusiness` | about 70 |
| `rules.ts` | about 60 |
| `actions.ts` | about 90 |
| form | about 170 |
| page with its error state | about 50 |
| call to action | about 15 |
| README | about 20 |

Tests are about 450 lines. This fits one builder session, at the limit. If the build runs over, cut in
this order: keep the select in `apps/web` (no `packages/ui` component); keep the README to the route,
the action and the time-zone note. Do not split again: every part is needed for the one journey T013
tests.

### Test plan

These layers from `docs/process/testing.md` apply:

- **Unit/component**: vitest, `environment: node`, `renderToStaticMarkup` inside
  `NextIntlClientProvider`, mocking `requireUser` and the API client as the T046 page tests do, with
  `redirectTarget` for redirects.
- **Contract**: through `tsc` only. The types come from `@aibos/api-contracts`, and
  `make contract-check` stays green with no change.

These layers do not apply:

- **Integration and tenant isolation:** the API's create and its isolation are T008's and T009's, and
  they do not change.
- **Playwright:** T013 builds that layer.

The `ui` verification is the verifier running the app (testing.md "Verifying user-facing work"). The
cases:

- **Rules** (`rules.test.ts`):
  - the time-zone list (B2);
  - `checkName` against the B3 name table, including the code-point case and the order (a Cf character
    surrounded by spaces is refused, not trimmed away);
  - `isCategory` refuses prototype keys.
- **Action** (`actions.test.ts`):
  - `requireUser` first, and nothing after a redirect;
  - the full input table, with zero API calls (B3);
  - several errors at once;
  - the body allowlist and the exact keys (B4);
  - success redirects in both locales;
  - the mapping table (B5);
  - the state round-trip of the values;
  - the locale fallback for a forged `locale`.
- **API client** (`businesses.test.ts`, extended):
  - the POST shape (method, headers, `no-store`, `redirect: "manual"`, timeout signal, JSON body);
  - 201 valid and invalid;
  - 422 with each `loc`, with two, with none, with `details` null, and non-JSON;
  - 401, 503, 500, 3xx, a rejected `fetch`, `TimeoutError`;
  - the log content and what must never be logged (B8);
  - every existing GET test passes unchanged.
- **Form** (`create-business-form.test.tsx`):
  - structure (B2);
  - wiring to `createBusinessAction`;
  - rendering from an error state (values back, `aria-invalid`, `aria-describedby`, the regions present
    and empty on a fresh form) (B5, B6);
  - pending (B7);
  - focus after an error (B6).
- **Page** (`new/page.test.tsx`): session first, the path constant, the Auth-unavailable error state in
  both locales, the title, and the zone list passed to the form (B1).
- **List** (`(list)/page.test.tsx`): the call to action in the empty and list states and not in the error
  state, in both locales (B9).
- **Catalogues**: `T072_KEYS` and the pinned approved text, and `{max}` in `errorName` (B12).
- **Mutation checks**: the builder runs each one, reports it red, then restores it.

  | Mutation | Must turn red |
  |---|---|
  | forward `FormData` entries into the POST body | B4 |
  | call the API before `requireUser` | B3 |
  | drop the Cf/Zl/Zp check | B3 |
  | count `.length` instead of code points | B3, the emoji case |
  | drop the `UTC` append | B2 |
  | remove `redirect: "manual"` from the POST | B8/B5 |
  | log the name or the token | B8 |
  | drop `disabled` while pending | B7 |
  | remove the call to action | B9 |
  | change one approved Hebrew string | B12 |

- No real Claude API calls.

### Review panel

One round, all agents in parallel.

- `reviewer`: always.
- `security-reviewer`: tagged `security`. It checks:
  - a new server action that writes through the API: the session check comes first, the input is checked
    again on the server, the body is built from checked values with no `FormData` forwarding and no id
    chosen by the client, and `next` and redirect targets are constants or come from a guarded API id;
  - Next's server-action origin check (B14) and what it relies on (`x-forwarded-host`, T031 S4);
  - log lines (no token, name or `details`; `describeEnvelope` allowlisting);
  - the 3xx refusal and timeout on the POST;
  - the user name rendered as text.
- `qa-reviewer`: required by the panel table for `security`. The tests are central here: the action's
  input table must match the API's rules case for case (B3), the mapping table (B5), the focus and
  state round-trip tests that stand in for a browser, and the mutation checks.
- `ux-reviewer`: tagged `ui`. It checks:
  - the form in Hebrew RTL and English against the Onboarding design (card, labels, the segmented
    toggle, the 44 px select);
  - the field and non-field errors, and focus after an error;
  - the pending state;
  - the visible ring on the radio toggles;
  - the call to action's placement in the empty and list states;
  - phone and desktop widths;
  - the long time-zone select on a phone.

### Risks and invariants at stake

- **Invariant 2** (no cross-tenant access) and **invariant 3** (no bypass role): the web decides no
  access. It forwards the user's own token, and the API creates under RLS with a database-made id. The
  body allowlist (B4) means a forged form cannot send `id`, `created_by` or `role`, and the API's
  `extra="forbid"` refuses them anyway. There is no service-role key in `apps/web/src` (B12).
- **Invariant 14** (no hard-coded strings; he and en): every label, including the five category labels,
  comes from the catalogues. The IANA zone names are data, not copy. Error keys live in `.ts` as keys,
  never text.
- **CSRF:** Next compares `Origin` with `x-forwarded-host`/`host` for a server action, and refuses a
  mismatch before the action runs (`docs/references/web-i18n-rtl.md`, T028; T031 AC7). A request with no
  `Origin` runs, as it does for any non-browser client, which is not CSRF. B14 proves the check for this
  action. The hosting note from T031 S4 still holds: the edge must overwrite `x-forwarded-host`.
- **Parity of the name rule:** Python `unicodedata` and V8's `\p{…}` can differ by one Unicode version,
  at the edges. A name that the web accepts and the API refuses comes back as a 422 on `name`, which shows
  `errorName` (B5). That is safe, and not worth more code. Count code points, not UTF-16 units. The
  browser's `maxLength` counts units, so it is a little stricter than the server for astral characters,
  which is harmless.
- **Pasted invisible marks:** Hebrew text copied from other apps often carries RLM/LRM (`Cf`), and emoji
  sequences carry ZWJ (`Cf`). The API refuses both, so the web refuses them too. The person then sees
  `errorName` ("up to 120 characters and at least one letter or digit"), which does not name the cause
  (Open question 2).
- **Time-zone lists:** see Q6 above. Node lists no `UTC`, so `UTC` is appended. The list is computed
  only on the server and passed to the form. The action checks against the same function.
- **React 19 resets the form after its action:** values survive only through the returned state
  (`defaultValue`, `defaultChecked`, the select's `defaultValue`). Disabled-while-pending fields are
  read at submit time, so nothing is lost (T031's note). The verifier checks it in a browser (B5, B10).
- **Duplicates and ambiguous outcomes** (accepted, T008 Q3): the disabled button stops a double click
  (B7). A retry after an answer that hides a committed create makes a second business. These answers are:
  - a web timeout at 8 s;
  - a 503 from a deadline during COMMIT (T069);
  - a 201 whose body fails the guard.

  See Open question 5.
- **T068** (lane A) will lower the user `statement_timeout` to about 3 s, under the API's 4 s
  transaction deadline. A create is five short statements (two inserts, two audit inserts, one select)
  and normally takes milliseconds. If one of them hits the timeout, it is cancelled (`57014`), the
  transaction rolls back, and the API answers 503 `database_unavailable`, which this page already shows
  as `errorUnavailable` with the input kept (B5). T068 needs no change here, and T072 needs no change for
  T068. The only effect is that a slow database turns into the 503 path sooner. The web's 8 s timeout
  stays above the API's deadline, so the API normally answers before the web gives up.
- **Route precedence:** `new` must stay a static segment beside `[id]`, never under `(list)`, and with no
  `loading.tsx` (the 307 in B1, and `route-boundaries.test.ts`). Do not add `generateStaticParams`
  anywhere under `businesses/`, and do not touch `dynamicParams` in `[locale]/layout.tsx`.
- **User content:** the name only appears in the form's `value` and on the dashboard (T046: `<bdi>`,
  React text). It is never put through `dangerouslySetInnerHTML` and never part of an ICU message.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §2 (`apps/web` row) and §6
- `docs/product/product_plan.md` WS-2 and WS-4; `docs/plan/mvp_dev_plan.md` Phase 0 exit criteria
- `docs/design/README.md` ("Shape and spacing", "Segmented toggle", tokens `accent`, `accent-border`)
  and `docs/design/screens/Onboarding.dc.html`, the screen this task builds. Built from it: the title, the
  card, the name field, the category toggles and the time-zone field. Left out: see "Out of scope". The
  list's call to action has no design: follow the design's page header (actions at the end).
- `.claude/rules/web.md`; `apps/web/README.md`; `docs/references/web-i18n-rtl.md` (the server-action
  origin line, and the redirect-under-loading line)
- `tasks/T046-business-workspace-web.md`: Part B, the Build log, Review (S-1 to S-3, QA-2, QA-5) and
  Verification (the CDP screenshot method, cleanup counts)
- `tasks/T031-sign-up.md`: the form patterns, U6 focus, and AC7 (the Origin replay method)
- Code:
  - `apps/web/src/api/businesses.ts`, `envelope.ts` and their tests
  - `apps/web/src/auth/actions.ts`, `session.ts`, `test-support.ts`
  - `apps/web/src/components/sign-in-form.tsx`, `submit-button.tsx`, `businesses-view.tsx`,
    `business-dashboard.tsx`, `auth-card.tsx`
  - `focus-after-error.test.tsx`, `pending-and-wiring.test.tsx`
  - `apps/web/src/app/[locale]/businesses/(list)/` and `[id]/`
  - `apps/web/src/route-boundaries.test.ts`, `messages.test.ts`, `design-rules.test.ts`,
    `physical-classes.test.ts`
  - `packages/ui/src/components/input.tsx`
- API side, read only: `apps/api/src/aibos_api/modules/identity/businesses.py` (`_clean_name`,
  `_known_zone`, `CreateBusinessRequest`), `apps/api/src/aibos_api/core/errors.py`
  (`_validation_error`), `packages/api-contracts/src/schema.ts`

### Process notes (stop rule)

This task runs as a task session started by an orchestrator (workflow.md "One orchestrator, several task
sessions"). The order is **build → one review round → verify → open the pull request**. Then the session
stops and reports the pull request URL and the evidence.

- Proposed follow-up rows (candidates numbered T077–T079, see Open questions) and proposed HANDOFF lines
  go in this file's Outcome draft.
- No agent in this session merges `main` into the branch, merges the pull request, edits
  `tasks/BOARD.md` or `HANDOFF.md`, archives sessions or removes worktrees.
- The shared stack is used read-only, apart from the `t072_` test users and their businesses, which are
  deleted afterwards. Never run `make down`, `supabase db reset` or `migration up`.
- If lane A's orchestrator announces a merge window, hold shared-stack runs until "window closed".

### Open questions

Work can start now. None of these blocks the build: each one has a default the builder follows.

1. **Owner: the new key `CreateBusiness.loadError`** (above). *Recommended: approve as proposed.*
   Default until then: `Error.description`.
2. **Owner: pasted invisible marks in a name** (RLM/LRM from Hebrew text, ZWJ in emoji). The API refuses
   them, and the approved `errorName` does not say why. *Recommended: keep T072 as approved (refuse, same
   message).* Follow-up candidate **T077**, for the owner to choose between:
   - (a) a clearer message, which is new copy and web only;
   - (b) strip bidi and zero-width marks before checking, in the web and in the API, which is an API
     change (`ui` `security`, `apps/web`, `apps/api`).
3. **Orchestrator: no way back from the create page** to the list except the browser. Neither the
   approved copy nor the Onboarding design has a back or cancel link, and the T073 sidebar is on the
   dashboard only. *Recommended: leave it out here, and add "a way back to the businesses list from
   `/businesses/new`" to T075 (account and navigation in the shell) rather than a new row.* If the owner
   wants it in T072, it could reuse the approved `Businesses.title` ("העסקים שלי") as the link text, so
   no new copy would be needed.
4. **Information: the time-zone select is long and raw.** It has 419 IANA names, some under older ICU
   aliases (`Asia/Calcutta`, `Europe/Kiev`), and it is long on a phone. This is what W-Q1 and Q6 decided
   for now. Follow-up candidate **T078**: a friendlier zone picker (localized names, common zones first),
   `ui`, `apps/web`, once there is a reason.
5. **Orchestrator: ambiguous create outcomes** (a timeout, a 503 during COMMIT, a 201 with a bad body),
   where a retry can make a duplicate. T008 Q3 accepted this. Follow-up candidate **T079**: an
   idempotency key on `POST /v1/businesses`, after T069 (`schema` `security`, `apps/api`, `apps/web`).
   This is only if the owner wants it before real users arrive. No change in T072.
6. **Orchestrator: two criteria added for verification only:** B13 (keyboard, required by the definition
   of done) and B14 (foreign `Origin`, the T031 AC7 method applied to this action). There is no new
   behaviour and no new copy. *Recommended: keep.*

No API, contract, migration or shared-root-file change is needed.

### Owner approval

Needed: **yes**. The task is tagged `security`, and one copy key is new (Open question 1).

- Scope, criteria and the 14 B copy rows: approved by the owner 2026-12-01, as T046's Part B
  (`tasks/T046-business-workspace-web.md`, "Owner approval": the split decision, and "Copy: all 38
  strings … approved as drafted, final", with `Categories.barbershop` = "מספרת גברים"). W-Q1
  (`Asia/Jerusalem` preselected), a required category with no default, and no idempotency key were all
  approved on 2026-12-01.
- `CreateBusiness.loadError`: **approved as proposed** (he "לא הצלחנו לטעון את הדף. נסו שוב בעוד
  רגע." / en "We couldn't load this page. Try again in a moment."), typed by the owner in the
  orchestrator session, 2026-12-01. Used for the Auth-down alert instead of `Error.description`, and
  pinned in `T072_KEYS`.
- Open question 2 (owner, 2026-12-01, typed in the orchestrator session): follow-up row **T077**,
  quietly strip invisible format marks (RLM/LRM, ZWJ and similar) from names in both the web and the
  API, so a pasted name just works. T072 keeps today's rule and the approved error.
- Orchestrator decisions (2026-12-01): Q3, the way back to the list from the create page goes
  in **T073** (the sidebar's "כל העסקים" link shows on the create page too); T072 adds no link. Q4,
  follow-up row **T078**, a friendlier time-zone picker (copy to the owner then). Q5, no new row:
  **T069** (idempotency key for `POST /v1/businesses`) covers it, and the web form must send the key
  once T069 lands. Q6, B13 and B14 confirmed. `UTC` in the list is fine provided a create with `UTC`
  is proved to succeed (B11 or a unit test).

---

## Build log — written by `builder`

### What was built

Commits on `task/T072-create-business-page` (mine): `fcd5b46` (copy, rules, API client), `538f1be` (page, form, action, call to action), `64e9231` (approved `loadError`, select fix, README, evidence). Tests first for each part (the red run was seen before the code, except the form markup tests, written together with the form).

| File | Change |
|---|---|
| `apps/web/messages/he.json`, `en.json` | The 14 approved B rows, plus `CreateBusiness.loadError` (approved by the owner after the build started). |
| `apps/web/src/messages.test.ts` | `T072_KEYS` (15) and `APPROVED_T072`, with "covers exactly", "is the approved text", `{max}` in `errorName`, and "no other `CreateBusiness` key". |
| `apps/web/src/business/rules.ts` (+test) | `CATEGORY_CODES` (`satisfies Record<Category, true>`), `isCategory`, `NAME_MAX`, `checkName`, `timeZoneOptions`, `isKnownTimeZone`, `DEFAULT_TIME_ZONE`. |
| `apps/web/src/business/actions.ts` (+test) | `createBusinessAction`: locale, `requireUser` first, every field checked, body from the three checked values, redirect, mapping. |
| `apps/web/src/api/businesses.ts` (+test) | `apiGet` became `apiRequest(method, ...)`; `createBusiness`; `CATEGORY_CODES` now comes from `rules.ts` (one list). |
| `apps/web/src/components/create-business-form.tsx` (+tests: structure, `create-business-focus.test.tsx`) | The form. |
| `apps/web/src/app/[locale]/businesses/new/page.tsx` (+test) | The page and its Auth-unavailable state. No layout, no `loading.tsx`. |
| `apps/web/src/components/businesses-view.tsx`, `(list)/page.test.tsx` | The call to action (header row with businesses, under the empty text with none, absent in the error state). |
| `apps/web/README.md` | Route, action, rules, time-zone source and why `UTC` is appended, file rows, the top line. |
| `tasks/evidence/T072/` | 40 JPEGs (viewport-sized, quality 55). |

Criteria, and how each is proved (unit tests are in `apps/web`, run by `make verify`; real-stack runs were mine on API :8172, web :3172 (:3173 delaying stub API on :8173, :3174 closed API port :8179), headless Chrome over CDP from uncommitted scratchpad scripts):

- **B1** curl signed out: `/businesses/new` 307 to `/sign-in?next=%2Fbusinesses%2Fnew`; `/en/businesses/new` 307 to `/en/sign-in?next=%2Fbusinesses%2Fnew`. Signed in: both 200 with the form (`name="time_zone"` present), not the dashboard's 404. Unit: Auth-unavailable state (h1, `role="alert"` with `CreateBusiness.loadError`, retry `<a href="/businesses/new">` / `/en/...`, sign-out button, no create form, no redirect), and `requireUser` called with `(locale, "/businesses/new")` (`new/page.test.tsx`).
- **B2** `create-business-form.test.tsx` (he and en): labelled name input (`required`, `maxlength=120`, `dir=auto`, `autocomplete=organization`), labelled `<select name="time_zone" dir="ltr">` with `Asia/Jerusalem` selected, fieldset and legend with exactly five radios in order, none checked, submit, `noValidate`, hidden `locale`. `rules.test.ts` for `timeZoneOptions()` (contains `Asia/Jerusalem`, `Europe/London`, `UTC`; sorted, no duplicates; policy; length not pinned).
- **B3** `actions.test.ts`: session first (and a redirect stops everything), the 25-row input table with zero API calls (counted fake `fetch`), all three at once, the three accepted names (120 Hebrew letters; trimmed `"  סלון Dana  "`; 119 letters plus an emoji = 120 code points), `UTC` and `Europe/London` reach the API.
- **B4** body is exactly `name`, `time_zone`, `category`, with `id`, `role`, `created_by`, `business_id`, `$ACTION_KEY`, `next` in the form and none forwarded; a 201 redirects to `/businesses/<id>` / `/en/businesses/<id>` (`redirectTarget`); three bad 201 bodies give `errorGeneric`.
- **B5** the whole mapping table in `actions.test.ts` (422 by `loc`, two, none, `details` null/missing, non-JSON; 401 redirect; 503, rejected fetch, `TimeoutError`; 500/404/409/301/302/307/308), with the typed values in the returned state. Form test renders from such a state. In the browser (React 19 reset): see "Decisions", the select bug this found.
- **B6** `create-business-form.test.tsx` (`aria-invalid`, `aria-describedby`, always-present empty regions, non-field error above the button) and `create-business-focus.test.tsx` (name; time zone alone; category alone, first radio; name plus category; unavailable and generic go to the name; no error and the mount alone focus nothing). In the browser: the same focus targets and `aria-*` read back from the DOM, he and en, 1280 and 390.
- **B7** `create-business-form.test.tsx` pending case (button, name, select, five radios disabled; status line; label), wiring to `createBusinessAction`. Real stack: a back-to-back double click (two press/release pairs, no pause) on submit gave one business (A's count 1 before, 2 after).
- **B8** `businesses.test.ts`: one `console.error` per failed create (422, 401, 500, 503, 3xx, network, timeout, 201 with a bad body), exact line format, and across eight failures none of token, `Bearer`, name, zone, category or `details[].msg` appears; a code with a newline logs `-`. The action logs nothing of its own (`actions.test.ts`). Real logs: the web log showed only `[web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub-1` and `did not answer: TypeError`.
- **B9** `(list)/page.test.tsx`: empty (link under the empty text, only link on the page), list (link in the header row with the `h1`: `flex flex-wrap items-center justify-between`), error (no link); he and en; the other list tests pass (two assertions changed, see Deviations).
- **B10** 40 screenshots in `tasks/evidence/T072/`, `<screen>-<state>-<locale>-<width>.jpg`: `list-empty`, `list-two`, `form-fresh`, `form-name-error`, `form-category-error`, `form-all-errors` (he and en, 390 and 1280, all errors with an unknown zone injected), `form-unavailable` (web on :3174, closed API, typed values still there), `form-pending` (stub on :8173 answering after 6 s), `dashboard` (after success), plus keyboard shots (B13) and `dashboard-other-user-not-found-he-375`. `scrollWidth === clientWidth` (375): form fresh, form with all errors, form with a 120-letter name, list with the call to action, empty list, in he and en. The five toggles wrap; the 419-option select does not widen the page. The Auth-unavailable page state is unit-only.
- **B11** users A and B (below). A signed up, opened `/businesses` (empty), followed the call to action, created "סלון Dana" with the preselected `Asia/Jerusalem` and `hair_salon`, landed on `/businesses/760b7ac3-...`; `psql`: `סלון Dana|Asia/Jerusalem|hair_salon|owner`, `created_by` = A (true). English: "Dana Nails", `Europe/London`, `nail_studio`, same. B: empty list, neither business; GET of A's dashboard URL is 404 in he and en, and the 404 page shows none of A's names. **UTC (owner's second update):** a business created through the form with `UTC` and `other`: row `UTC Salon|UTC|other`. And `_known_zone("UTC")` in the API returns `UTC` (read with `uv run`, no change to the API).
- **B12** see `make verify` below; `grep -rn "SERVICE_ROLE\|service_role" apps/web/src` prints nothing; `git diff --stat origin/main...HEAD -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml pyproject.toml uv.lock .env.example` prints nothing (checked at the end); `route-boundaries.test.ts` and `physical-classes.test.ts`, `design-rules.test.ts` pass unchanged.
- **B13** (he, 1280): Tab order is language switch, name, time zone, the first toggle (the group is one stop), submit (`focus-form-tab1..5-he-1280.jpg`); each shows the 2 px emerald ring, and on the group the ring is on the toggle's label (computed: `outline: solid 2px`, offset 2px, with the checked fill `rgb(28,48,39)`). Arrow keys: from the first toggle (hair salon, visually rightmost) ArrowLeft goes to barbershop then nail studio, ArrowRight goes back (the choice moves with the focus). On the list, Tab 1 is the language switch and Tab 2 the call to action with the ring (`focus-list-tab1/2-he-1280.jpg`).
- **B14** on the real stack as A: the real submit (action id from the request, 42 characters) created one business (4 to 5); the same multipart request replayed with `Origin: http://evil.example` gave **500** and the count stayed 5, and the web log has `Error: Invalid Server Actions request.`; the same replay with the page's own origin gave 200 with `x-action-redirect: /businesses/<new id>;push` and the count went to 6.

Mutation checks (each applied, the full web suite run, then restored with the file back to its committed text; every one went red):

| Mutation | Red in |
|---|---|
| forward `FormData` into the POST body | `actions.test.ts` (1 test: the exact keys) |
| call the API before `requireUser` | `actions.test.ts` (57) |
| drop the Cf/Zl/Zp check | `rules.test.ts`, `actions.test.ts` (12) |
| `.length` instead of code points | `rules.test.ts`, `actions.test.ts` (2: the emoji case) |
| drop the `UTC` append | `rules.test.ts`, `actions.test.ts`, `new/page.test.tsx` (5) |
| remove `redirect: "manual"` from the POST | `businesses.test.ts` (2) |
| log the name (201 bad body line) / log the token (no-answer line) | `businesses.test.ts` (1 / 3) |
| drop `disabled` while pending (name; radios) | `create-business-form.test.tsx` (2 each) |
| remove the call to action (list; empty) | `(list)/page.test.tsx` (2 each) |
| change one approved Hebrew string | `messages.test.ts` (1) |

Test users (made through the sign-up page): `t072_a_1796147725@example.com` and `t072_b_1796147725@example.com`. Cleanup (as `psql -U postgres`, businesses first):

```
before: users=2 businesses=6        (t072_ users; A's six businesses, B none)
DELETE 6
DELETE 2
after:  users=0 businesses(t072_)=0 ; businesses in the stack: 0
```

Servers on 8172, 8173, 3172, 3173, 3174 and the Chrome debug ports 9372, 9373 were stopped (0 listeners). `apps/web/.next` is removed at the end.

### Decisions and deviations from the brief

- **Real-browser bug found and fixed.** After an error, the select showed `Asia/Jerusalem` again although the state held `Europe/London`: React does not move an uncontrolled `<select>` when its `defaultValue` changes. The select now has `key={state.timeZone}`, which mounts a new select with the returned zone. Re-run in the browser: he and en, 1280 and 390, name `סלון Dana` / `Dana Nails`, zone `Europe/London`, category `nail_studio` all come back after a 503 and after a closed API. The unit tests (`renderToStaticMarkup`) cannot see this; the browser check is what proves it.
- **Category invalid marker:** `aria-invalid="true"` is on the five radios, and the fieldset has `aria-describedby` (the brief's allowed option). The toggles turn their border red through `has-aria-invalid:`.
- **`loadError`:** approved after the build started; the page uses `CreateBusiness.loadError` (one line, `const loadError = t("loadError")`), pinned in `T072_KEYS` and `APPROVED_T072`.
- **Whitespace-only name:** `checkName` gives `required` for a value whose `trim()` is empty, before looking at characters, so `"\n"` or `"\t"` alone reads "Enter the business name" instead of the `Cc` refusal the API would give. A name with other control or `Cf` characters is `invalid`, in the API's order (`" ‏ "` is refused, not trimmed). Both are errors with no API call.
- **B1 "no `<form>`":** the error state has the sign-out `<form>` (sign-out is a form), so the test asserts exactly one form (sign-out) and none of the create fields.
- **B8 for a call with no answer:** the line is `did not answer: <ErrorClass>`, with no `code=`/`request_id=` (there is no envelope), as for GET. I kept the GET lines unchanged.
- **Existing list tests (B9 "only additive"):** two assertions had to change, both because the page now has the link by design: the empty-state test said "no `<a`" (now: exactly the one create link), and the list-order test collected every `<a>` (now it ignores the link to `/businesses/new`).
- **Shared code:** `localeOf` is copied (three lines) into `actions.ts`, not moved. `CATEGORY_CODES` moved to `rules.ts` and `api/businesses.ts` imports it. 422 with no known field, 3xx and other statuses all give `errorGeneric`; no `apps/web` file outside the brief's list was touched (`global.d.ts` needed no change).
- **Focus test mechanism:** `create-business-focus.test.tsx` replaces `useRef` to hand out ref objects in call order (name, zone, first toggle, then the "answered" flag), because the `<select>` and radios are native and `Input` cannot be mocked for them. The order of the three `useRef` calls in the form is commented as relied on.
- **Page layout:** `max-w-xl` centred column (576 px), not 440 px, so the five toggles take two rows instead of three at desktop width. No `NativeSelect` in `packages/ui`.
- The git diff of the guarded paths is empty. No dependency, environment variable or migration was added.

### `make verify` output

```
$ make verify   (make up first: STACK: up)
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
== test ==
================== 875 passed, 1 warning in 80.06s (0:01:20) ===================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  43 passed (43)
apps/web test:       Tests  1242 passed (1242)
== secrets-guard ==
== secrets ==
== integration ==
============ 740 passed, 1 skipped, 3 warnings in 225.80s (0:03:45) ============
== tenant-isolation ==
======================= 210 passed, 1 warning in 48.75s ========================
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

One `SKIP`: `LLM replay` (T104). No stage failed and none was re-run.

### Not done / open questions

- Nothing from B1-B14 is open. The Auth-unavailable page state is proved by unit test only (optional in B10).
- No new copy proposed: `CreateBusiness.loadError` is the only key beyond the 14 and it is approved.
- Open for the reviewers, not decided here: the select is 419 raw IANA names (Open question 4, T078); the double-click proof is a synthetic back-to-back double click, and the single-use guard is the disabled button only (T008 Q3).
- `Origin` replay used Node's `fetch` with the captured headers and cookie; a request with no `Origin` was not tried (the brief says it runs, as for any non-browser client).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and verdict. The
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
- Follow-up tasks created (proposed, for the orchestrator to add to the board):
  - T077 | Names pasted with invisible format marks just work: strip RLM/LRM, ZWJ and similar
    format characters quietly in both the web (create form) and the API (`_clean_name`), instead of
    refusing them (T072 Q2, owner 2026-12-01) | `security` | T072 | `apps/api`, `apps/web` | todo
  - T078 | Friendlier time-zone picker on the create-business page (today a native select of about
    419 raw IANA names); copy goes to the owner (T072 Q4) | `ui` | T072 | `apps/web` | todo
- Notes for existing rows:
  - T073: the sidebar's "כל העסקים" link must also show on the create page (`/businesses/new`),
    which today has no way back to the list except the browser (T072 Q3).
  - T069: once the idempotency key for `POST /v1/businesses` lands, the web create form must send it
    (T072 Q5; a timeout, a 503 during commit or a bad 201 can hide a create that succeeded).
- Docs, rules or skills changed because of what we learned:
