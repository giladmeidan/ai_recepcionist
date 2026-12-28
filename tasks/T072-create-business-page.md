---
id: T072
title: Create-business page
group: phase-0
track:
tags: ui, security
depends: T046 (done, #68: `/businesses` list, `/businesses/[id]` dashboard, `api/businesses.ts`, `api/envelope.ts`, `Card`), T008 (done: `POST /v1/businesses`), T028 (done: `requireUser`), T031 (done: server-action form pattern), T063 (done: tokens, `Button`/`Input`/`Label`)
touches:
status: done
lane:
branch: task/T072-create-business-page
pr: 77
done: 2026-12-01
waits:
spend:
---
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

### Fix pass

One commit for all code and tests: `470159d`. Web unit tests 1260 passed (44 files; was 1242), ui 110 passed, `make lint`, `make typecheck` and `make imports` pass, `next build` passes, `apps/web/.next` removed. **`make verify` was not re-run**: the orchestrator's shared-stack hold (T104 migration window) came in during the pass, so the stack stages wait for "window closed". The stack-free stages above are the evidence for now.

| Finding | Done | How, and the check |
|---|---|---|
| QA-1 | yes | `create-business-select-key.test.tsx` wraps the JSX runtime, records the `select` element's `key` and asserts it equals the state's zone (and differs between two zones). Mutation: remove `key={state.timeZone}` is red (5 tests). Listed for T013: the whole round trip (503 stub, then `select.value`, `input.value`, checked radio) as a Playwright case. |
| QA-2 | yes | The mocked `useEffect` keeps its deps; `create-business-focus.test.tsx` asserts `deps` has one element that is the state object. Mutation `[state]` to `[]` is red (1). |
| QA-3 | yes | `allowedByPolicy` is exported and tested on a hand-made list; and `timeZoneOptions` is now `buildTimeZoneOptions(Intl.supportedValuesOf("timeZone"))`, a pure function tested with names Node never lists (so the filter and the `UTC` append are covered). Mutations: drop the filter and drop the append are red. (Changing only the call in `timeZoneOptions` was green with the reviewer's one-liner alone, hence the pure function.) |
| QA-5 | yes | Markup test: fields, `locale`, button, status line, five radios and four alert regions are inside `<form>…</form>`. Mutation (close the form before the fields) is red. |
| QA-6 | yes | `AbortSignal.timeout` is spied and called with 8000 for list, get and create; and a create whose signal is already timed out gives `unavailable` with the line `did not answer: TimeoutError` and no name. Mutation `8000` to `80000` is red. |
| QA-7 | yes | `route-boundaries.test.ts`: `businesses/new/page.tsx` exists, nothing at `(list)/new` or `[id]/new`, and `new/` has no layout, loading or template file. |
| QA-8 | yes | `(list)/page.test.tsx` asserts the link's markup holds `buttonVariants()` in the empty and list states (he, en). Mutation `className=""` is red (4). |
| QA-9 | yes | The 13 raw invisible characters in `actions.test.ts` and `rules.test.ts` are `\u` escapes now (`grep -P` finds none). |
| C-1 | yes | README: the file-table row and the API client bullet name `createBusiness`, `POST /v1/businesses`, the shared `apiRequest` helper and the `invalid` and `unavailable` results. |
| C-2 | yes | Removed the unused `initialState` prop (the tests use mocked `useActionState`, so nothing needed it). The form's start state is a local constant. |
| UX-1 | yes | An `aria-hidden` 16 px check icon (stroke, `currentColor`) at the start of each toggle, shown with `peer-checked:block` (the radio is a `peer`). Test: five icons, `aria-hidden`, `hidden` plus `peer-checked:block`, radios are `peer`. Side effect to look at in the screenshots: the chosen toggle is about 22 px wider than before, so a row can re-wrap when the choice changes. |
| UX-3 | yes | For an error that names no field, focus goes to the name with `focus({ preventScroll: true })` and the message region is `scrollIntoView({ block: "nearest" })`. Field errors focus as before (default scroll). Focus test: both calls for `errorUnavailable` and `errorGeneric`, and neither for a field error. Mutation (drop the scroll) is red (2). Not tried on a phone or the iOS Simulator. |
| UX-4 | yes | Each radio gets `aria-describedby` to the category region when it is in error (test). |
| UX-5 | yes | `required` on the five radios; the form keeps `noValidate`. Test, and a mutation (drop `required`) is red (2). |
| UX-6 | partly proved | The select keeps `dir="ltr"` and has `rtl:text-end rtl:[text-align-last:end]`. Test: the classes. The built CSS has both rules (`[dir=rtl] *`), and a select under `html[dir=rtl]` has its own direction `ltr`, so its end is the right side. **Not looked at in a browser** (the hold stopped the stack run), and not tried on iOS Safari, which may ignore `text-align-last` on a closed select: the verifier should retake `form-fresh-he-*` (UX-10). |
| UX-8 | yes | Toggle text is `text-small` (13 px) and the legend gap is `mb-2` (test). |

**Follow-up (verifier, UX-1 side effect):** the check icon was `hidden peer-checked:block`, so the chosen toggle grew about 22 px and the toggles re-wrapped at 390 px (a 44 px jump). It is now `invisible peer-checked:visible`, so every toggle keeps the icon's width and a choice changes no width. Test: the icon has `invisible` and `peer-checked:visible` and none of `hidden`, `peer-checked:block`, `peer-checked:hidden`; the old classes are red against it (2 tests). Web tests 1260 passed, `make lint` and `make typecheck` pass; not looked at in a browser (the verifier re-checks).

Not done in this pass, as instructed: UX-2 (T079), UX-7 (declined), UX-9 (T075), S-1 to S-4, QA-10 and QA-11 (notes), QA-4 and UX-10 (the verifier's). The screenshots in `tasks/evidence/T072/` are from before this pass (the toggles have no check icon and 14 px text in them).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff 31d44e1..34f057f` (code first, build log last). Re-ran it myself with Node 24:
`pnpm --filter @aibos/web test` (43 files, 1242 passed), `make lint` (pass), `make typecheck` (pass),
`make imports` (17 kept, 0 broken). No blockers or majors.

| ID | Severity | file:line | Finding | Evidence or reproduction | Suggested fix | Status |
|---|---|---|---|---|---|---|
| C-1 | minor | `apps/web/README.md:44`, `apps/web/README.md:178-182` | The README still describes `src/api/businesses.ts` as read-only. The file table row says "`GET /v1/me`; `GET /v1/businesses` and `GET /v1/businesses/{id}` (T046)". The "API client" bullet lists only `listBusinesses` and `getBusiness`, and their results. Neither mentions `createBusiness`, `POST /v1/businesses`, the `apiRequest` helper that both methods now share, or the `unavailable`/`invalid` results. The new T072 section mentions `createBusiness` only in passing. CLAUDE.md says to fix a doc that disagrees with the code. | `grep -n "businesses.ts" apps/web/README.md` gives line 44 (GET only) and line 178 (list and get only). | Add `POST /v1/businesses` (T072) to the line-44 row, and add `createBusiness(token, body)` and its five results to the "API client" bullet. Docs only. | |
| C-2 | minor | `apps/web/src/components/create-business-form.tsx:174,178` | `CreateBusinessForm` takes an `initialState` prop that nothing passes. The page renders it without one, and the form tests mock `useActionState` instead of passing it. It is a parameter with no user. (`sign-in-form.tsx` has the same prop, but `auth-screens.test.tsx` uses it there.) | `grep -rn "initialState" apps/web/src` matches only the prop's own declaration and use in `create-business-form.tsx`. | Remove the prop and pass `START` to `useActionState` directly. Alternatively, keep it and have one form test render through it instead of the mock. | |

Checked, no finding:
- **Brief criteria B1–B9 and B12** against the code and tests: order (locale, then `requireUser` with the constant path, then every field, then the API); the body built from the three checked values only; redirect outside any `try` with the guarded id; the full B3 input table and B5 mapping table, each with an API-call count; state round-trip; locale fallback; call to action in the empty and list states, none in the error state; `T072_KEYS` pinned.
- **Name parity with `_clean_name`** (read at `apps/api/.../identity/businesses.py:74-84`):
  - Cc/Cs/Cf/Zl/Zp are refused before the trim. After that check, JS `trim()` and Python `strip()` remove the same characters: the only differences are U+FEFF (Cf), U+0085 and U+001C–1F (Cc), which have already been refused.
  - Length is counted in code points on both sides.
  - `\p{L}\p{N}` matches `isalnum()` for practical input.
  - A whitespace-only value such as `"\t"` or `" "` gets `errorNameRequired` here, where the API would say invalid. The brief allows this ("whitespace-only gives required") and the build log discloses it. Either way the API is not called.
- **422 locations:** `AfterValidator` and the `Category` enum give `loc` `["body","name"\|"time_zone"\|"category"]`, which matches `invalidFields`.
- **API client:**
  - The GET paths behave as before.
  - The POST keeps `redirect: "manual"`, the 8 s timeout and `no-store`.
  - Log lines go only through `describeEnvelope`.
  - `details[].msg` is never read.
  - A missing `API_BASE_URL` gives `unavailable` and is logged once by `server-env`.
- **Form:**
  - `key={state.timeZone}` gives the select a new mount when the returned zone changes. When the zone is unchanged, the `defaultSelected` from the earlier mount still holds. When the zone is unknown, the key `""` falls back to `Asia/Jerusalem`.
  - React 19 updates `defaultValue`/`defaultChecked` on the name input and the radios before the form resets.
  - The focus targets and the first run on mount behave as the brief requires.
  - The `<select>` class list is the same as `packages/ui` `Input` minus `file:`/`placeholder:`.
- **Accepted risks (Q5/T069, not findings):** if the API never answers in time, the 8 s timeout can also fire while the 201 body is being read, so a create that succeeded shows `errorGeneric`. A timeout or a 503 during COMMIT can hide a create that succeeded in the same way.
- **Scope:** no file outside the brief's list; no dependency, env var, migration or `apps/api` change; no service-role use.

Verdict: **ready for verification**. Two minors, neither blocks the merge.

### Security — `security-reviewer`

Method: I read `git diff 31d44e1..34f057f`, `docs/architecture/overview.md` §6, ADR-003 and `docs/security/README.md`, and read Next 16.4.6's own server-action code (`next/dist/server/app-render/action-handler.js` and `csrf-protection.js`). With Node 24.22.3 I ran the T072 unit tests (6 files, 305 passed) and 21 probes of my own from the scratchpad: a vitest config outside the repo that imports the real `actions.ts` and `businesses.ts`, plus a local `http` server on a random port. I did not use the shared stack and did not run `next build`. No code was changed.

| ID | Severity | file:line | Finding | Evidence or reproduction | Suggested fix |
|---|---|---|---|---|---|
| S-1 | note | `next/dist/server/app-render/action-handler.js:423-441` (Next 16.4.6); `apps/web/src/business/actions.ts:85-86` | A server-action request with **no** `Origin` header runs the action; Next only logs a warning. This is not CSRF. Every browser sends `Origin` on a cross-origin POST. `Origin: null` (a sandboxed iframe, a `data:` page) is compared as the host `null` and refused. The session cookie is also explicitly `SameSite=Lax` (`auth/supabase-client.ts:11`), so a cross-site POST carries no session at all. A client with no `Origin` has to bring its own cookie, so it can only act as itself. | Code read: `originHeader === 'null' ? 'null' : new URL(originHeader).host`, then `if (!originHost) { warning = ... }` (runs), `else if (originHost !== host.value)` → `isCsrfOriginAllowed(...)` → otherwise `Invalid Server Actions request.` (500). The builder's B14 replay with `Origin: http://evil.example` gave 500 and no create. | None for T072. Keep the session cookie `SameSite=Lax` (or stricter): it is the second layer. |
| S-2 | note | `apps/web/next.config.ts:18-30`; `action-handler.js:345-366` | Next compares `Origin` with `x-forwarded-host` before `host`, so a request that carries both `x-forwarded-host: evil.example` and `Origin: http://evil.example` passes the check. A victim's browser cannot be made to send this. A cross-site HTML form cannot set headers. A cross-site `fetch` that sets `x-forwarded-host` (or `Next-Action`) needs a CORS preflight, and Next never grants one. The only case that matters is a hosting proxy that passes a client's `x-forwarded-host` through, which T065 (from T031 S4) already tracks. `serverActions.allowedOrigins` is unset, which `isCsrfOriginAllowed` treats as `[]`: no extra origin is allowed. That is the safest setting. | Code read: `parseHostHeader` picks the first comma-separated value of `x-forwarded-host`, otherwise `host`. `next.config.ts` has no `serverActions` key. | None for T072. Do not add `allowedOrigins`, especially not a wildcard. At hosting (T065), the edge overwrites `x-forwarded-host`. |
| S-3 | note | `apps/web/src/api/businesses.ts:126,136-137,236-242` | An ambiguous outcome can lead to a duplicate. If the API commits and sends 201 but the body stalls, the 8 s timeout aborts the body read. `.json().catch(() => null)` gives `null`, the shape guard fails, and the person sees `errorGeneric` for a business that exists, so a retry makes a second one. This is the opposite of a false success, and the brief already accepts it (T008 Q3; T069 adds the idempotency key). The timeout does bound the whole call, including the body. | Probe (local server: 201 headers, then a partial body that never ends): `createBusiness(...)` → `{"status":"error"}` after **8004 ms**. | None in T072. Once T069 lands, the form sends the idempotency key (the Outcome draft already has this). |
| S-4 | note | `apps/web/src/business/actions.ts:88-140` | A signed-in user can call the action directly in a loop and create unlimited businesses. The button's `disabled` only stops a double click. The API has no per-user cap. This is already T051 (`security`, before M4). | No probe needed: nothing in the action or the API limits the count. | None in T072 (T051). |

Checked, no finding (each one by a probe or test I ran, unless it says "read"):
- **Session first:** `requireUser(locale, "/businesses/new")` runs before any field check or API call. The only thing read before it is the `locale` field, which only picks the language of a redirect. If the second argument is not a `FormData` (a hand-made action call), the action throws `TypeError` with **0** `requireUser` calls and **0** fetches, so nothing runs. When Auth is down, the reply echoes only the person's own name; the zone `"<script>"` and the category `"constructor"` came back as `""`, with 0 fetches.
- **Body allowlist:** a form with duplicated `name`/`time_zone`/`category` (the second values `Mars/Base` and `clinic`), plus `id`, `created_by` and `__proto__`, sent exactly `{"name":"A","time_zone":"UTC","category":"other"}`. `FormData.get` takes the first value, and each value is checked. The client can choose no id. The previous state that the client sends (`_previous`) is never read.
- **Redirect target:** the target is built only from a 201 `id` that passes `UUID_PATTERN` (lower-case canonical). A 201 id of an upper-case UUID, `../../evil`, `//evil.example`, `https://evil.example/x`, `<uuid>/../x`, `" <uuid>"` or `"<uuid>\n"` gave `errorGeneric` and no redirect. A 201 body with an extra `__proto__` key and `"next":"//evil"` redirected only to `/en/businesses/<uuid>`, and `Object.prototype` was not polluted. Next's redirect fetch uses the server's own `initURL` origin, not `Host` (read: `action-handler.js:281-297`), so the old Host-header SSRF in server-action redirects does not apply.
- **Locale:** `__proto__`, `constructor`, `toString`, `EN`, `"en "`, `""` and a `File` all fall back to Hebrew (`/businesses/<id>`). The `next` of the sign-in redirect after a 401 is the constant `/en/sign-in?next=%2Fbusinesses%2Fnew`.
- **API client:** a real 307 from a local server pointing at `/stolen` was not followed: the server saw `/v1/businesses` only, and the result was `error`. The bearer token goes only to `API_BASE_URL`, which is a bare origin read from the environment (`config/server-env.ts`), never from the request. The request uses `no-store`, and `AbortSignal.timeout(8000)` covers the body too (S-3).
- **Logs:** I sent a 422 whose `code` was `סלון`, whose `request_id` contained `"a\nFORGED"`, and whose `details[].msg` was `SECRET-MSG input=סלון`. The only line logged was `[web] POST /v1/businesses failed: status=422 code=- request_id=-`, with no token, name, `msg` or forged line. The no-answer line logs the error class only. The 201 line with a bad body logs no body. The action itself logs nothing.
- **Error mapping:** the state holds message keys only. A 422 is read only for `loc[1]`, checked with `Object.hasOwn` against the three field names, and `msg` is never read. Nothing from the API's text reaches the page.
- **Time-zone options:** computed on the server from `Intl.supportedValuesOf`, with no request input, cached per process, and rendered as React text. The action checks the submitted zone against the same list (`isKnownTimeZone`, an exact `includes`). A forged option value gives `errorTimeZone`, which the B3 table covers. Nothing about it can be abused.
- **Output encoding:** the echoed name goes back only through React's `defaultValue`, never through `dangerouslySetInnerHTML` or an ICU message. The dashboard after the redirect re-reads the business with the user's own token, so another user gets a 404 (B11, the builder's run).
- **Tenancy:** the web makes no access decision; the API creates the business under the user's token and RLS, and the database makes the id. `grep -rn "SERVICE_ROLE\|service_role" apps/web/src` prints nothing.

Verdict: **ready**. 0 blockers, 0 majors, 0 minors, 4 notes (S-1, S-2: Next's origin check is sound as configured; S-3, S-4: risks already accepted and tracked in T069, T051 and T065).

### UI/UX — `ux-reviewer`

Method: read the diff and the Onboarding design (`docs/design/screens/Onboarding.dc.html`), looked at all
45 screenshots in `tasks/evidence/T072/` (he and en, 390 and 1280), and compared the CSS values with the
design. I did not run the app (no sign-in on the shared stack, per the constraints), so the findings below
come from the screenshots, the JSX and one small check of native radio behaviour in Chrome. No blocker and
no major was found. Everything below is minor.

| ID | Severity | Screen and state | Finding | Evidence | Suggested fix |
|---|---|---|---|---|---|
| UX-1 | minor | Form, every state (selected toggle) | A chosen category is shown only by colour: green text, a fill (`#1C3027`) that is almost the card colour (`#1F2223`), and a border `#2E7D5B` against `#2C302F`. Against the unselected toggles (near-white text) the difference is mostly hue. Someone with weak colour vision, or a phone in sunlight, can hardly tell which type is chosen, and this is the only cue on a required field. It follows the design's segmented toggle, so it is a gap in the design more than in the build. | `form-unavailable-en-1280.jpg` ("Nail studio" is the only chosen one), `form-unavailable-he-390.jpg`; `create-business-form.tsx:34` (`TOGGLE_CLASS`) | Add a second cue that is not colour, such as the design's 16 px stroke check icon (`aria-hidden`) at the start of the chosen toggle, shown with `has-checked:`. Or raise the chosen border to the accent colour. Ask the owner if the look may change. |
| UX-2 | minor | Form, pending (he and en) | While the action runs, the button, the name, the select and the five toggles all take the disabled style (`opacity-50`). Estimated from the tokens, the pending label `#0D1F17` on the faded green is about 2.6:1, and the typed name and the chosen toggle become hard to read. The pending label is the only visible sign that something is happening. The `sr-only` status line serves screen readers. This is the shared `Button`/`Input` disabled style, the same as sign-in, so it is not new here. | `form-pending-he-390.jpg`, `form-pending-en-1280.jpg`; `create-business-form.tsx:107,136,152`, `submit-button.tsx:23` | Keep the fields readable while pending: on the pending submit button, override the faded style (`disabled:opacity-100` with a muted fill) or put `aria-disabled` and `pointer-events-none` on it instead of `disabled`. Same fix could serve sign-in, so a shared change is better than a one-off. |
| UX-3 | minor | Form, error `unavailable` or `generic`, on a phone | The message sits just above the button, which is below the toggles. Focus goes to the name field (the brief's rule), and on a phone that opens the keyboard, which covers the lower part of the form. The owner sees the keyboard and a name field, and may not see why the form came back. The message is an alert, so screen readers do say it. | `form-unavailable-he-390.jpg` (the message is at y 540 of 800; with an on-screen keyboard that is hidden); `create-business-form.tsx:197-209` | For a non-field error, scroll the message into view (`scrollIntoView({block:"nearest"})`) after the focus, or focus the button instead of the name. Needs a real phone or the iOS Simulator to confirm. |
| UX-4 | minor | Form, three errors at once (screen reader) | All three field alerts are filled in the same render, and focus then moves to the name. A screen reader may read all three alerts and cut the first, or read the name field with the first alert only. Not a failure, but noisy. The category alert is only linked from the `<fieldset>`'s `aria-describedby`, not from the radios, so it is read on entering the group only in some readers. | `form-all-errors-he-390.jpg`; `create-business-form.tsx:88-98,143-152,174-177` | Optional: add `aria-describedby` on the first radio too, or keep only the first error as `role="alert"` and make the other two `role="status"`. Test with VoiceOver on the iOS Simulator before changing anything. |
| UX-5 | minor | Form, category required | The name input has `required`, but the category group does not say it is required to assistive technology (a radio group with no `required` or `aria-required`), and the select always has a value. With `noValidate` the browser says nothing either. A screen reader user learns that the category is required only after a failed submit. | `create-business-form.tsx:155-171` | Put `required` on the five radios (it is harmless with `noValidate`, and gives the group `aria-required` semantics). No visible change, no new copy. |
| UX-6 | minor | Form, Hebrew, time-zone select | The select has `dir="ltr"` (the brief), so the zone name is left-aligned and the chevron is on the right, the opposite of the Hebrew name field and of every label above it. The design aligns its Latin values (`text-align: right`) with the start side in the Hebrew form. In the Hebrew screenshots the select is the only control whose text starts on the other side. | `form-fresh-he-1280.jpg`, `form-fresh-he-390.jpg`; `create-business-form.tsx:108-122` | Keep `dir="ltr"` for the order of the slash and the letters, and add `text-align: end` (logical; Chrome and Safari honour `text-align`/`text-align-last` on a closed select). Check on iOS Safari first, it may ignore it. If it does, leave as is. |
| UX-7 | minor | Create page, desktop width | The create column is `max-w-xl` (576 px) but the header and the list column are 720 px (280 to 1000 at 1280). The title and the card therefore start 72 px inside the header's product mark and the list's title, so the page edge jumps between the list and the create page. The build log gives the reason (two rows of toggles instead of three), and the design's own onboarding column is 1120 px. | `form-fresh-he-1280.jpg` (title right edge at 928, mark at 1000) against `list-two-he-1280.jpg` (title right edge at 1000); `new/page.tsx:46,57` | Optional: use the same width as the list column for the title row and keep the card narrower, or accept it. It will matter more when T073 adds the sidebar. |
| UX-8 | minor | Form, toggles | The toggle text is `text-sm` (14 px); the design's toggle text is 13 px (`text-small`). The legend-to-toggles gap is 6 px (`mb-1.5`), the design's is 8 px. Also the toggles are 36 px high (as designed) with an 8 px gap, which is below the 44 px target the controls above use; the touch area is fine for a single tap, but a phone is the main device. | `create-business-form.tsx:34,141`; `Onboarding.dc.html` (toggle `font-size: 13px; height: 36px`) | `text-small` on the toggle and `mb-2` on the legend to match the design. Leave the 36 px height (it is the design's). |
| UX-9 | minor | Language switch while on the form | The switch is a plain link to the same path in the other locale, so a half-filled form (name, zone, category) is lost with no warning. A salon owner who taps "English" by mistake starts over. Not specific to this task, but this is the first page with typed input where it shows. | `locale-switch.tsx`; `form-fresh-he-390.jpg` (the switch is the first tab stop, before the name) | Probably leave to a later shell task (T075). Noted so the owner knows. |
| UX-10 | minor | Evidence (B10, B13) | (a) `list-empty-he-1280.jpg` is the loading frame ("...טוען" only), not the empty list with the call to action, so B10's "list empty, he, 1280" is not shown; the other three empty shots are right. (b) `focus-form-arrow-left1-he-1280.jpg` shows barbershop focused but with the unchecked look (white text, no green), while the build log says the choice moves with the focus. I checked in Chrome that a native radio group does check on arrow, so this is most likely the 150 ms colour transition caught mid-way. Either way the shot does not show the checked state. | the two files | Retake both for the verifier: wait for the page, and wait about 300 ms after the key before the screenshot. |

Seen and fine (no finding): `lang="he"`/`dir="rtl"` and the flip to `en` with no layout break; logical
classes only (`mt-4.5`, `not-empty:mt-1.5`, `has-*:` variants); the label/input pairs (`htmlFor`), the
`<fieldset>`/`<legend>`, always-present empty alert regions with no extra height, `aria-invalid` and
`aria-describedby`; the 2 px emerald ring on the name, the select, the toggle (drawn on the label), the
button and the list's call to action, in the Tab order language switch, name, zone, group (one stop),
submit; the five toggles wrapping with no horizontal scroll at 390 px, and the long zone select not
widening the page (native picker on a phone); the name and zone kept after an error; shared `Card`,
`Button`, `Input`, `Label` and `buttonVariants` used, with the select's class list copied from `Input`
with a comment (the brief's choice); the call to action at the end of the header row in the list state
(wrapping under the title on a phone) and under the empty text in the empty state, with none in the
error state; pending state with the button label swapped and the width kept; one `h1` per page.
Not seen: the Auth-unavailable state of the create page (unit-only; its markup is the same as
`BusinessesLoadError`).

Observations for the owner (wording; not requirements, no change made):

- The time-zone field shows raw names such as `Asia/Jerusalem` and `Europe/Kiev` with no hint of what
  they mean in Hebrew. The default is right for most salons, so most people will not open it. T078 is
  the planned fix; the owner may want a short hint under the field in the meantime.
- `errorName` ("עד 120 תווים, ולפחות אות או ספרה אחת") is what a person sees when a pasted name carries
  an invisible mark; it does not describe the cause. T077 covers it.
- The create page has no way back to the list (T073 will add the sidebar link). Until then a person who
  opened the page by mistake has only the browser's back button.

Counts: blocker 0, major 0, minor 10, note 0 (the three owner observations above are not rated).

Verdict: ready. None of the minors blocks the merge. UX-1, UX-2, UX-5 and UX-10 are cheap enough to do
in the fix pass; the rest can become a follow-up or be declined.

### QA — `qa-reviewer`

Method: read the brief's test plan and B1-B14, all test files in the diff (`actions.test.ts`,
`rules.test.ts`, `businesses.test.ts` additions, `create-business-form.test.tsx`,
`create-business-focus.test.tsx`, `new/page.test.tsx`, `(list)/page.test.tsx`, `messages.test.ts`), and the
API's `_clean_name`, `_known_zone` and `Category` read-only. I ran the whole web suite on Node 24.22.3
(`vitest run`: 43 files, 1242 tests passed, the same numbers as the build log; the new files are collected
by `include: ["src/**/*.test.{ts,tsx}"]`, and the web stage prints no `SKIP`). I did not run `make verify`
or touch the shared stack. I applied six mutations on a scratch basis, each restored with `git checkout --`
(the tree is clean apart from this section). I also compared the name rules exhaustively (below).

| ID | Severity | file:line | Finding | Evidence | Suggested test |
|---|---|---|---|---|---|
| QA-1 | major | `apps/web/src/components/create-business-form.tsx:97` | The one real-browser bug of this task (the select shows `Asia/Jerusalem` again after an error because React does not move an uncontrolled `<select>` when `defaultValue` changes) has no automated guard. The build log says `renderToStaticMarkup` "cannot see" it, and that is true of the markup, but a guard is possible one level up: `key` is on the element, not in the markup. | Mutation: delete the `key={state.timeZone}` line. Result: 24 files, 707 tests, all pass (green). Prototype (scratch file, deleted): with `useActionState`, `useRef`, `useEffect`, `useId`, `useFormStatus` and `useTranslations` mocked, call `CreateBusinessForm(...)` as a function, find the `Fields` element, call `Fields.type(props)`, walk the returned tree to the `select` element and `expect(select.key).toBe("Europe/London")`. It passes with the key and would read `null` without it. | Add to `create-business-form.test.tsx`: for states with `timeZone` `""`, `Europe/London` and `UTC`, the `select` element's `key` equals the state's zone (and differs between two states with different zones). Add a comment that this stands in for the browser check. Separately, the whole round trip (name, zone, category after an error and the form reset) is only proved by the builder's manual CDP run; list it for T013 so it becomes a Playwright case (a 503 stub, then read `select.value`, `input.value` and the checked radio). |
| QA-2 | major | `apps/web/src/components/create-business-form.tsx:209`, `create-business-focus.test.tsx:22` | The focus tests cannot tell whether the effect re-runs when the state changes. The mocked `useEffect` ignores its dependency array and the test calls the effect by hand, twice. So the `[state]` dependency, which is what makes focus move after each error, is unprotected. With a wrong array, B6's six focus cases stay green and focus never moves after an error in the browser. | Mutation: change `}, [state]);` to `}, []);`. Result: `src/components` 6 files, 161 tests, all pass (green). Real behaviour with `[]`: the effect runs only at mount, so no error ever focuses anything. | In the mock, capture the deps: `useEffect: (effect, deps) => dom.effects.push({ effect, deps })`, and assert that the form's effect has `deps` containing the exact `dom.state` object (`expect(deps).toEqual([dom.state])`, `toBe` on the element). Cheap and removes the blind spot; same change would help `focus-after-error.test.tsx`. |
| QA-3 | minor | `apps/web/src/business/rules.ts:59-61`, `rules.test.ts:66-71` | `allowedByPolicy` (the API's `UTC`-or-`/` and no-`Etc/*` rule) is not tested at all. Node's own list never contains `Etc/GMT+2`, `Factory` or `EST`, so the B2 assertions "no `Etc/*`, no `Etc/GMT+2`, no `Factory`" are true with or without the filter. The same holds for the action's zone rows `Etc/GMT+2`, `Factory`, `EST` and `isKnownTimeZone` rows: they pass because those names are not in the list, not because of the policy. If a later ICU adds an `Etc/GMT-14` or a link name with no slash, the form offers a zone the API refuses (a 422, `errorTimeZone`, input kept, so low impact). | Mutation: `filter(allowedByPolicy)` to `filter(() => true)`. Result: 24 files, 707 tests, all pass (green). | Export `allowedByPolicy` (or make `timeZoneOptions` take the raw list as an argument) and test it with `["UTC","Etc/UTC","Etc/GMT+2","Etc/GMT-14","Factory","EST","GMT","Israel","Asia/Jerusalem"]` expecting `["UTC","Etc/UTC","Asia/Jerusalem"]`. |
| QA-4 | minor | `tasks/T072-create-business-page.md` Build log, B1, B7, B11, B14, B13 | Real-stack evidence is prose, not the unedited command output that `testing.md` ("Evidence format") asks for: "`curl` ... 307 to ...", "count 1 before, 2 after", "`psql`: `סלון Dana\|Asia/Jerusalem\|hair_salon\|owner`", "gave 500 and the count stayed 5". What was done matches the brief's test plan (B7 double click with a `psql` count, B11 with A and B, B13 keyboard shots, B14 foreign `Origin` and own `Origin`), and the cleanup block is pasted, but the commands and their output are not. The B7 proof is a back-to-back synthetic double click from an uncommitted scratchpad script, so nobody can repeat it from the repo. The verifier must redo B1, B7, B11, B14 and paste raw output. | Build log lines 811, 817, 821, 824 against `testing.md` lines 315-330. | Verifier re-runs and pastes. For T013: automate the double click (two `click()` calls with no wait; assert one row) and the foreign-origin replay. |
| QA-5 | minor | `create-business-form.test.tsx:15-18,247-266` | The pending tests mock `useFormStatus`, so they cannot see whether `Fields` and the button are really children of the `<form>`, which is the only reason the real hook returns `pending`. If `Fields` were hoisted out of the form, the real button and fields would never disable (a double submit becomes possible, B7) and every unit test would stay green. Only the CDP double click and the `form-pending-*` screenshots cover it. | Structural, not mutated: the markup tests never assert containment. | Add one markup test: from the `<form ...>` to `</form>`, the substring holds `name="name"`, `name="time_zone"`, all five radios, `type="submit"` and the four alert regions (one regex on the real, unmocked markup). Keep it short, it is a stand-in for the browser. |
| QA-6 | minor | `apps/web/src/api/businesses.ts:58,126`, `businesses.test.ts:~380` | The POST test checks `init.signal instanceof AbortSignal`, never the 8 s value and never that the signal reaches `fetch` as a real timeout. The brief names "the 8 s `AbortSignal.timeout`" and B5 names the timeout row, but the timeout case is a fake `fetch` that rejects with a hand-made `TimeoutError`. The browser run used a stub that answered after 6 s (below 8 s), so no run, unit or real, has exercised the timeout path. | Mutation: `TIMEOUT_MS = 8000` to `80000`. Result: 24 files, 707 tests, all pass (green). | Spy `AbortSignal.timeout` and assert it is called with `8000`, for POST (and GET). Plus one test where the fake `fetch` rejects with `init.signal.reason` after `AbortSignal.timeout` is stubbed to an already aborted signal, expecting `{status:"unavailable"}` and the `did not answer: TimeoutError` line. |
| QA-7 | minor | `apps/web/src/route-boundaries.test.ts` (unchanged), `new/page.test.tsx` | Nothing pins where the page lives. B1's whole point (a real 307 and a 200 on the static `new` segment) depends on `new/` sitting beside `(list)` and `[id]`, with no `layout.tsx` and no `loading.tsx`. `route-boundaries.test.ts` forbids any `loading` file except `(list)/loading.tsx`, which does not stop the page being moved under `(list)` (the list's session layout and loading boundary would then wrap it). The 307 itself is only a `curl` in the build log. | Not mutated: moving `new/page.tsx` and its test into `(list)/new/` keeps every test green. | In `route-boundaries.test.ts`: `existsSync(businesses/new/page.tsx)` is true; `businesses/(list)/new` does not exist; `businesses/new/layout.tsx` does not exist. T013 covers the real status. |
| QA-8 | minor | `apps/web/src/components/businesses-view.tsx:12` | The call to action's look (the primary `buttonVariants()`) is not asserted; the tests check the text, `href`, count and place (header row or under the empty text). A call to action that lost its button styling still passes B9. | Mutation: `className={buttonVariants()}` to `className=""`. Result: `src/app` and `src/components` 17 files, 355 tests, all pass (green). | In `(list)/page.test.tsx`, assert the link's class contains `bg-primary` (or compare with `buttonVariants()` output) in both states. |
| QA-9 | note | `actions.test.ts:149-153`, `rules.test.ts:129-134,144-145` | The Cf, Zl and Zp name cases hold the real invisible characters (U+202E, U+200B, U+200F, U+200D, U+2028, U+2029), not `\u` escapes. A reviewer or an editor cannot see what the case is, and a formatter that normalises them would turn the case into an accepted name. That would fail (the API is called), so it is not silent, but it is hard to read. | `grep -nP` over the two files: the characters are at the lines listed. | Write them as `"‮bad"` etc. and keep the label in the case name. |
| QA-10 | note | `rules.ts:47-55`, `actions.test.ts:143-169`, `rules.test.ts:92-159` | The action's input table matches the brief's B3 table row for row (25 rows, plus a `File` for the zone) and matches the API's `_clean_name`, `_known_zone` and `Category` for every row. Beyond the sampled rows I compared the rules for every Unicode code point with a scratch script (Python 3.14, Unicode 16, `unicodedata`/`isalnum`/`strip` against Node 24, Unicode 17, `\p{Cc}\p{Cs}\p{Cf}\p{Zl}\p{Zp}`, `[\p{L}\p{N}]`, `trim`): the refused set has 0 differences; `isalnum` against `[\p{L}\p{N}]` has 0 differences for every character that is assigned in Python's Unicode (the 4,657 raw differences are all characters added in Unicode 17, which Python does not yet know: the version risk the brief accepts); `strip()` against `trim()` differs only for U+001C-U+001F, U+0085 and U+FEFF, all of which are refused first. Narrowings that are harmless and untested: the web refuses `Etc/UTC` and legacy link names such as `US/Pacific` (the API accepts them); a value of only U+FEFF or only a control mixed with spaces is `required` in the web and `invalid` in the API; both still stop the call. No change needed; a one-line comment in `rules.ts` could list them. | The scratch script and its output were run in the scratchpad (not committed). | Optional: add `"٣"`, `"①"`, `"½"`, `"一"` as accepted letters or digits and `"ְ"` (a combining mark alone) as refused, so the `\p{L}\p{N}` choice is pinned. |
| QA-11 | note | `actions.test.ts` (whole), build log "Not done" | Unhappy paths the brief asks for that stay at the real stack or are accepted gaps: (a) wrong user or business is B11 only (A creates, B sees nothing and gets 404); the isolation itself is T008/T009's layer, and this task adds no new data path, so the layer is right. (b) Retry of the same request: nothing documents that two identical submissions make two API calls (T008 Q3, T069 later). (c) An oversized name (say 1,000,000 characters) is refused by `checkName` and echoed back in the state; no test, and Next's own body limit is the first guard. (d) The list of zones is checked against the host's ICU only; there is no automated check that the web's list is inside the API's `tzdata` (the brief's 418 of 418 was measured once). A real mismatch gives a 422 and `errorTimeZone` with the input kept (Q6), which the mapping table covers. | See the file list. | (b) one test that sends the same form twice and expects two calls, with a comment pointing at T069, so the idempotency change shows up as a deliberate test edit. (c) one row: a 1,000,000-character name gives `errorName` with zero API calls. (d) leave to T078 or an API-side test. |

What was checked and is sound (no finding):

- **Brief coverage.** B1 (page: requireUser order, constant path, Auth-down state, 404 locale; curl is
  manual, see QA-4/QA-7), B2 (structure in he and en; zone list), B3 (full table, all at once, accepted
  names, `UTC` and `Europe/London`), B4 (exact three keys with `id`, `role`, `created_by`, `business_id`,
  `$ACTION_KEY`, `next` in the form; redirects in both locales; three bad 201 bodies), B5 (the whole table
  in the action through a counted fake `fetch`, so the real client is under test, not a mock of it; client
  tests for `loc` handling including `["query","name"]`, a prototype key, and odd `details`), B6 (aria and
  regions; focus cases, subject to QA-2), B7 (pending, subject to QA-5), B8 (exact line format, one line per
  failure, eight failures with nothing sensitive logged, a newline in `code` becomes `-`, and the action
  logs nothing itself), B9 (empty, list, error, he and en, subject to QA-8), B12 (pinned text for all 15
  keys, `{max}`, and no other `CreateBusiness` key). The builder's ten mutations are plausible against
  the code. Five mutations of mine survived (QA-1, QA-2, QA-3, QA-6, QA-8); they are listed above.
- **Mapping table** (422 per field, two fields, none, null or missing `details`, non-JSON; 401 redirect in
  both locales; 503; rejected `fetch`; timeout; Auth down; 500, 404, 409; 301, 302, 307, 308): every row has
  a test at the action level and the client level, with the typed values asserted in the returned state.
- **Layer.** Unit and component tests are the right layer for this task (testing.md: no new data path,
  integration and tenant isolation unchanged, e2e is T013). Tests create no tenant and use no shared data.
  There are no sleeps, no wall-clock reads and no real network or model calls (`fetch` is stubbed).
- **Gate.** All new test files are collected by `include`. The web suite has no skipped test. `make verify`
  was not rerun by me.
- **Real-stack-only items** (B7 double click, B11, B13, B14): the build log shows each one done as the brief
  says (counts, two users, shots per Tab stop, own and foreign `Origin`), with the evidence-format caveat in
  QA-4.

Counts: blocker 0, major 2, minor 6, note 3.

Verdict: changes needed. QA-1 and QA-2 are cheap (about 30 lines of test, no product change) and close the
two places where a one-line regression, the select `key` and the focus effect's dependency, leaves every
unit test green. The minors can be done in the same pass or recorded as follow-ups for T013.

### Fix pass check (task-session orchestrator, 2026-12-01)

One review round. Blockers: none. Majors: QA-1 and QA-2 (test gaps, no product bug). All of them
and the minors went to the builder in one fix pass. I read the fix diff (`ae7c8f8..470159d`)
against each finding:

| Finding | Result |
|---|---|
| QA-1 (major) select `key` unguarded | fixed in `470159d` (`create-business-select-key.test.tsx`; removing the key turns 5 tests red) |
| QA-2 (major) focus effect deps unguarded | fixed in `470159d` (the mocked `useEffect` keeps its deps, asserted `[state]`; `[]` is red) |
| QA-3 `allowedByPolicy` never exercised | fixed in `470159d` (exported; pure `buildTimeZoneOptions(raw)` tested on a hand-made list) |
| QA-4 real-stack evidence as prose | verifier: raw command output |
| QA-5 fields inside `<form>` | fixed in `470159d` |
| QA-6 8 s timeout unasserted | fixed in `470159d` (`AbortSignal.timeout(8000)` spied for list, get, create; timed-out create gives `unavailable`) |
| QA-7 `new/` placement unpinned | fixed in `470159d` (`route-boundaries.test.ts`) |
| QA-8 CTA styling unasserted | fixed in `470159d` |
| QA-9 raw invisible characters in tests | fixed in `470159d` (`\u` escapes) |
| QA-10, QA-11 notes | no change; QA-11's zone-list-inside-`tzdata` check would cross into `apps/api` (out of T072's files) |
| C-1 README | fixed in `470159d` |
| C-2 unused `initialState` | fixed in `470159d` (removed) |
| S-1 to S-4 notes | no change (S-3 is T069, S-4 is T051; never add `allowedOrigins`) |
| UX-1 choice by colour only | fixed in `470159d` (`aria-hidden` check icon, `peer-checked:block`); verifier checks it in a browser, including the toggle re-wrap |
| UX-2 disabled contrast (kit-wide) | follow-up row T079 (orchestrator 2026-12-01) |
| UX-3 no-field error hidden by the keyboard | fixed in `470159d` (focus the name with `preventScroll`, scroll the message into view); verifier checks at 390 px |
| UX-4 radios describedby | fixed in `470159d` |
| UX-5 radios `required` | fixed in `470159d` (`noValidate` kept) |
| UX-6 select alignment in he | fixed in `470159d` (`rtl:text-end rtl:[text-align-last:end]`, select keeps `dir="ltr"`); verifier checks in a browser (iOS Safari not available) |
| UX-7 column width | declined (the Onboarding design's narrower form column) |
| UX-8 toggle size and legend gap | fixed in `470159d` (`text-small`, `mb-2`) |
| UX-9 language switch drops input | T075 |
| UX-10 two stale screenshots | verifier retakes, together with the states changed by this pass |

---

## Verification — written by `verifier`

Head `887ebdb` (merge of origin/main `1203121` into `task/T072-create-business-page`), 2026-12-01; **recheck on head `0ce8715`** (check icon `invisible peer-checked:visible`) recorded in place below (B10, UX-1, `make verify`). Raw, unedited output
of every real-stack check, in order, is in `tasks/evidence/T072/verifier-real-stack.txt` (line numbers below are not
used; search for the quoted `$` command line). Real stack: shared Supabase (not restarted), API on :8182 (`uv run uvicorn`),
`next start` on :3182 (API :8182) and on :3183 (pointed at a closed port :8179, then a stub on :8184, then Supabase at a
closed port :9). Browser: headless Chrome over CDP from uncommitted scratchpad scripts. Test users
`t072v_a_1796150924@example.com` and `t072v_b_1796150924@example.com` (made through the sign-up page).

### `make verify`

```
$ make verify          (full output is the first block of verifier-real-stack.txt)
== doctor ==  ... doctor: all required tools present
== lint ==       ruff check: All checks passed!; ruff format: 118 files already formatted; eslint, prettier: clean
== typecheck ==, == imports ==   pass
== test ==       1034 passed, 1 skipped in 89.72s (python);  packages/ui 110 passed;  apps/web Test Files 44 passed (44), Tests 1260 passed (1260)
== secrets-guard ==, == secrets ==   pass
== integration ==       769 passed, 1 skipped, 2 warnings in 289.45s (0:04:49)
== tenant-isolation ==  234 passed in 66.91s (0:01:06)
== contract-check ==    pass
== llm-replay ==        34 passed, 1 skipped in 0.39s   (the skip is "opt-in: LLM_RECORD=1 makes real calls"; the stage ran, it is not a SKIP stage)
== build ==             next build ok
RESULT: pass
```

**Recheck on `0ce8715`, `make verify` run again** (second block of the raw file): `== test ==` python `1034 passed, 1 skipped in 86.99s`, ui `110 passed`, web `Test Files 44 passed (44)`, `Tests 1260 passed (1260)`; `== integration ==` `769 passed, 1 skipped, 2 warnings in 259.10s (0:04:19)`; `== tenant-isolation ==` `234 passed in 63.59s (0:01:03)`; `== llm-replay ==` `34 passed, 1 skipped in 0.61s`; `== build ==` ok; `RESULT: pass`. No SKIP stage.

No `SKIP` stage line is printed (LLM replay now runs, T104). First run passed; no re-run, no clock-skew or throwaway-object failure.

### Criteria

| # | Result | Evidence |
|---|---|---|
| B1 | PASS | `curl -s -o /dev/null -w "%{http_code} %{redirect_url}"` signed out: `/businesses/new` -> `307 http://127.0.0.1:3182/sign-in?next=%2Fbusinesses%2Fnew`; `/en/businesses/new` -> `307 http://127.0.0.1:3182/en/sign-in?next=%2Fbusinesses%2Fnew`. Signed in, both locales: h1 "בואו נכיר את העסק שלכם" / "Tell us about your business" with `select[name=time_zone]`, 419 options, not the dashboard 404. Auth down (web :3183 with `SUPABASE_URL=http://127.0.0.1:9`, A's cookie): `200`, h1, `role="alert"` "לא הצלחנו לטעון את הדף. נסו שוב בעוד רגע." / "We couldn't load this page. Try again in a moment.", retry link `/businesses/new` ("נסו שוב") and `/en/businesses/new` ("Try again"), sign-out button, no `name="time_zone"` (grep count 0), no redirect; screenshots `form-auth-unavailable-{he,en}-{1280,390}.jpg`. Unit parts (requireUser called with `(locale, "/businesses/new")`, error state without form) are in `new/page.test.tsx`, green in the 19-file vitest run and in `make verify`. |
| B2 | PASS | Browser DOM read (he): name input `required`, `maxlength=120`, `dir=auto`, `autocomplete=organization`; select `dir=ltr`, value `Asia/Jerusalem`, 419 options incl. `UTC` (`UTC option present in select: true`); legend "תחום העסק"; five radios in order hair_salon, barbershop, nail_studio, beauty_salon, other, none checked, labels from `Categories.*`; form `noValidate: true`; hidden `locale` = `he`; submit "יצירת העסק". Unit test of `timeZoneOptions` in `rules.test.ts` (green). |
| B3 | PASS | Unit tables green (`actions.test.ts`, in `make verify`). Real stack: empty submit in he/en at 1280 and 390 gave the name and category errors together, API access log `grep -c '"method": "POST"' api.log` = `0` after all validation-only submits. |
| B4 | PASS | Stub on :8184 printed the exact bodies it received: `POST /v1/businesses {"name":"סלון Dana","time_zone":"Europe/London","category":"nail_studio"}` (three keys, 8 times). Success redirects: he -> `/businesses/0bbf6982-...`, en -> `/en/businesses/f2de493a-...`. Unit allowlist and bad-201 cases in `actions.test.ts` (green). |
| B5 | PASS | Real browser, 4 paths, he and en, 1280 and 390, typed name + zone + category kept in each: (a) 503 from a stub: errorUnavailable; (b) API closed port (:8179): `השירות לא זמין כרגע. הפרטים שמילאתם נשמרו, נסו שוב בעוד רגע.` / `The service is unavailable right now. Your details are still here; try again in a moment.`, values after: `{"name":"סלון Dana","zone":"Europe/London","cat":"barbershop"}` (QA-1: the chosen zone is kept, not reset to Asia/Jerusalem; same in en with "Dana Salon"); (c) API 422 with `loc ["body","time_zone"]` from the stub: `צריך לבחור אזור זמן מהרשימה.` / `Choose a time zone from the list.`, name `סלון Dana 422`, zone `Europe/London`, `nail_studio` kept, focus on `business-time-zone`, `aria-invalid` on `time_zone` only; (d) name error with zone `Europe/London` + `nail_studio` chosen and an empty name: values after = `{"name":"","zone":"Europe/London","cat":"nail_studio"}`. A real 422 from the real API cannot be provoked from the page, because the web checks the same rules first, so (c) uses the stub. The remaining mapping rows (401, 3xx, 500, no known loc ...) are unit-only (`businesses.test.ts`, `actions.test.ts`). |
| B6 | PASS | Browser: all errors: `alerts ["צריך להזין את שם העסק.","","צריך לבחור את תחום העסק.",""]`, `aria-invalid` on `name` and the five radios, radios carry `aria-describedby` and `required`; focus after all-errors on `business-name`; category error alone -> focus `category` (first radio); time-zone error alone -> `business-time-zone`; unavailable -> `business-name`. Regions present and empty on a fresh form (`alerts ["","","",""]`). Unit focus tests green. |
| B7 | PASS | Pending in browser (stub delaying 6 s), he and en, 1280 and 390: `{"buttonDisabled":true,"buttonText":"יוצרים את העסק…","fieldsDisabled":true,"status":"יוצרים את העסק…"}` / `Creating the business…`. Double click (two mouse press/release pairs at the button): `count just before the double click: 0`, `count after the double click (expect before+1): 1`. |
| B8 | PASS | Web :3183 console lines, raw: `[web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub-1`, `... status=422 code=validation_error request_id=stub-1`, and for the closed port `[web] POST /v1/businesses did not answer: TypeError`. The typed names, the zones and the stub's message text `SECRET-MSG` appear in none of those lines. The rest (token, `Bearer`, newline in `code`, 3xx, timeout, bad 201) is unit-only (`businesses.test.ts`). |
| B9 | PASS | Browser, A with no business: one link `יצירת עסק חדש -> /businesses/new`; A with three: header-row link first, `CTA count = 1`, he and en (`Create a business -> /en/businesses/new`). B (empty): link present. Auth-down list error state has none (unit). |
| B10 | PASS (gap closed on `0ce8715`) | Screens retaken today in he and en at 390 and 1280: `list-empty`, `list-three`, `form-fresh`, `form-name-error`, `form-category-error`, `form-all-errors`, `form-unavailable`, `form-pending`, `dashboard`; extras listed below. `scrollWidth === clientWidth` at 375 px: he list-empty `{"sw":375,"cw":375}`, he fresh form, he and en all-errors form, he and en list with three businesses: all equal. **Recheck on `0ce8715`, 375 px:** en empty list `{"sw":375,"cw":375}`, en fresh form `{"sw":375,"cw":375}`, he fresh form `{"sw":375,"cw":375}`. Toggles wrap; the 419-option select does not widen the page. |
| B11 | PASS | A signed in, empty list, CTA, `Asia/Jerusalem` preselected, `hair_salon`: landed on `/businesses/0bbf6982-c3e2-459a-a690-c571e35a86b0` ("סקירה · סלון Dana"). en: `Europe/London` + `nail_studio` -> `/en/businesses/f2de493a-...` ("Overview · Dana Nails"). UTC: `UTC` + `other` -> `/businesses/e6959fda-...`. psql: `סלון Dana\|Asia/Jerusalem\|hair_salon\|created_by_is_a t\|owner`; `Dana Nails\|Europe/London\|nail_studio\|t\|owner`; `UTC Salon\|UTC\|other\|t\|owner` (full table in the raw file). B: `B business count 0`, list empty in he and en with no A name; `GET` of A's three dashboard URLs as B: `404` (fetch status) in he and en, 404 page shows no A name; no cookie: `307 .../sign-in?next=...`. |
| B12 | PASS | `make verify` RESULT: pass, no SKIP stage. `messages.test.ts`, `physical-classes.test.ts`, `design-rules.test.ts`, `route-boundaries.test.ts` in the 19-file vitest run: `Test Files 19 passed (19), Tests 653 passed (653)`; `make lint` inside verify passed. `grep -rn "SERVICE_ROLE\|service_role" apps/web/src` printed nothing (`grep exit 1`). `git diff --stat origin/main...HEAD -- apps/api apps/workers supabase tests packages/api-contracts Makefile scripts package.json pnpm-lock.yaml pyproject.toml uv.lock .env.example` printed nothing. Copy: a script compared the 14 approved rows and `CreateBusiness.loadError` in the brief with `he.json` and `en.json`: `15/15 keys match exactly`; the screens showed the same strings (errors, pending, unavailable, loadError). |
| B13 | PASS | he, 1280, fresh `/businesses/new`, raw stops: Tab 1 `English` link, 2 `business-name`, 3 `business-time-zone`, 4 the category group (one stop, on the first radio `hair_salon`, ring on the `LABEL`), 5 submit button; every stop `outline: solid 2px rgb(63, 185, 132) offset 2px`. Arrow keys in RTL (focus and checked together): Left -> `barbershop`, Left -> `nail_studio`, Right -> `barbershop`; ring and checked look (green fill, check icon) in `focus-form-arrow-left1-he-1280.jpg`. List: Tab 1 `English`, Tab 2 the CTA, same ring. Shots: `focus-form-tab1..5-he-1280.jpg`, `focus-form-arrow-left1-he-1280.jpg`, `focus-list-tab1/2-he-1280.jpg`. |
| B14 | PASS | Real `Next-Action` id `6025a15ab3c9b802f0063e674efb3d29fc6bd6329c` captured from the page's own action request, replayed with curl and A's cookie. Count before: `4`. `Origin: http://evil.example` -> `HTTP/1.1 500 Internal Server Error`, web log `⨯ Error: Invalid Server Actions request.`, count after: `4`. `Origin: http://127.0.0.1:3182` -> `HTTP/1.1 200 OK`, `x-action-redirect: /businesses/e165b1a6-...;push`, count after: `5`. |

Criteria: 14 PASS (B10 with the gap noted), 0 FAIL, 0 unverified.

### Fix-pass UX checks (real browser)

| Item | Result | What I saw |
|---|---|---|
| UX-1 check icon | PASS (recheck on `0ce8715`; first run on `887ebdb` re-wrapped) | Fresh `next build` + `next start` :3182, API :8182, new user `t072v_a_1796151923`. Icon `visibility` is `visible` only on the chosen toggle and `hidden` on the other four, he and en. 390 px, `[left, top, width]` per toggle, identical with none chosen and after choosing each of the five (all rects equal: true, widths equal: true, page `scrollHeight` 800 = unchanged, all 10 runs): he `[[248.8,389,104.2],[114.7,389,126.1],[210.6,433,142.4],[56.9,433,145.7],[277.6,477,75.4]]`; en `[[37,389,110.7],[155.7,389,120.2],[37,433,114.3],[159.3,433,163.4],[37,477,85.1]]`. 1280 px: rects equal to none-chosen for all five, both locales (raw lines `UX-1 he|en 390|1280 chosen ...`). Side effect to look at: every toggle now reserves the icon's width, so an unchosen toggle's text sits about 22 px in from its start edge with empty space beside it (`form-chosen-nail_studio-en-390.jpg`). |
| UX-3 message in view | PASS | web :3183 with the API at a closed port, viewport 390x360 (a phone with the keyboard up), page scrolled to the top, submit with Enter. Before: message region top 469 (below the 360 px fold), `scrollY 0`. After: `scrollY 166`, message `top 321 bottom 360`, `inViewport: true`, focus still on `business-name`; he and en. Shot `form-unavailable-short-{he,en}-390.jpg`. Not tried with a real iOS keyboard. |
| UX-6 select text in he | PASS (note) | `text-align: end` and `text-align-last: end` computed on the select, `dir=ltr`; the zone name sits on the right side like the name field's text and the labels (`form-fresh-filled-he-1280.jpg`). Its text ends next to the chevron, so it starts about 12 to 20 px further in than the name text. Chrome only; iOS Safari not available. |
| UX-8 sizes | PASS | `toggleFontSize: 13px`, `legendMarginBottom: 8px` (he and en); toggle height 36 px. |
| UX-10 stale shots | PASS | `list-empty-he-1280.jpg` is now the empty list with the call to action; the arrow-key shot shows `מספרת גברים` focused with ring, check icon and green fill. |

### Two things the brief did not list

1. A name pasted with a leading RLM (U+200F): refused, with `השם יכול להכיל עד 120 תווים, ולפחות אות או ספרה אחת.`, input still holds the name incl. U+200F, no business created (count 5 -> 5). Matches the brief's rule and T077 (owner wants this stripped later); the message does not tell the owner that an invisible character is the cause.
2. A 130-letter name pasted: the input keeps 120 (maxlength); submit creates a business with a stored name of length `120`. And Back after a successful create goes to `/businesses/new` with an empty form (`name ""`, zone `Asia/Jerusalem`, none checked), not a stale or resubmitting one. A whitespace-only name gives `צריך להזין את שם העסק.` and the input keeps the three spaces. All fine, no bug.

### Screenshots (`tasks/evidence/T072/`, JPEG, all retaken today; 1.1 MB total)

`list-empty-{he,en}-{390,1280}` (user B), `list-three-{he,en}-{390,1280}` (replace the old `list-two-*`, which are deleted), `form-fresh-{he,en}-{390,1280}`, `form-fresh-filled-he-1280`, `form-chosen-{barbershop,nail_studio,other}-{he,en}-{390,1280}` and `form-fresh-{he,en}-390` (all retaken on `0ce8715`), `form-name-error-*`, `form-category-error-*`, `form-all-errors-*`, `form-unavailable-*`, `form-unavailable-short-{he,en}-390`, `form-pending-*`, `form-timezone-error-api422-{he,en}-1280`, `form-auth-unavailable-{he,en}-{390,1280}`, `dashboard-{he,en}-{390,1280}`, `dashboard-other-user-not-found-he-375`, `focus-form-tab1..5-he-1280`, `focus-form-arrow-left1-he-1280`, `focus-list-tab1/2-he-1280`. (`*` = he and en at 390 and 1280.) No horizontal scroll at 375 px in any state measured, including the two measured in the recheck.

### Cleanup

```
counts before:  users 2 | businesses 6 | members 6
delete from public.businesses where created_by in (... 't072v\_%')   DELETE 6
delete from auth.users where email like 't072v\_%'                  DELETE 2
counts after:   users 0 | leftover_named_businesses 0 | orphan_members 0
```

Recheck cleanup: users 1, businesses 0 before; `DELETE 0` businesses, `DELETE 1` user; counts after users 0. Servers :3182 and :8182 stopped, `apps/web/.next` removed.

Stopped (first pass): API :8182, web :3182 and :3183, stub :8184, all Chrome instances (0 listeners left on those ports). `apps/web/.next` removed. Port notes: I used one extra port (:8184) for the stub, and `SUPABASE_URL` at :9 for the Auth-down state.

Definition-of-done lines not met (for the orchestrator, none is a code failure): the pull request, CI run URL, board row and Outcome section are not done yet; "No open blocker or major finding / minor findings fixed or turned into board rows": UX-2 (T079), UX-7 (declined), UX-9 (T075) are follow-ups, the orchestrator confirms; "Matches its screen in `docs/design/`" I did not compare against the design canvas (the ux-reviewer did). Everything else that applies is met: tests for new behaviour, copy in both locale files, empty/loading(pending)/error states, labels and keyboard, no hard-coded strings (`make lint`), no secrets (`make secrets` passed).

## Outcome — written by the orchestrator

- Merged as: #77 (f5a4852), squash, 2026-12-01. CI `verify` green on head aef8427 (https://github.com/giladmeidan/ai_recepcionist/actions/runs/46726126513); the orchestrator's own `make verify` on 027faa3 (aef8427 adds only #78's task-file line): `RESULT: pass`, no SKIP stage (web 1260, tenant-isolation 234). Rows T077–T079 added to the board; the notes below went into T013, T051, T069, T073 and T075.
- Follow-up tasks created (proposed, for the orchestrator to add to the board):
  - T077 | Names pasted with invisible format marks just work: strip RLM/LRM, ZWJ and similar
    format characters quietly in both the web (create form) and the API (`_clean_name`), instead of
    refusing them (T072 Q2, owner 2026-12-01) | `security` | T072 | `apps/api`, `apps/web` | todo
  - T078 | Friendlier time-zone picker on the create-business page (today a native select of about
    419 raw IANA names); copy goes to the owner (T072 Q4) | `ui` | T072 | `apps/web` | todo
  - T079 | Disabled and pending controls stay readable: the shared `Button`/`Input` disabled style
    (`opacity-50`) drops a pending button's label to about 2.6:1; raise it to at least 4.5:1 across
    the kit (sign-in, sign-up, create form) (T072 ux-reviewer UX-2; orchestrator 2026-12-01) | `ui` |
    T072 | `packages/ui` | todo
- Notes for existing rows:
  - T073: the sidebar's "כל העסקים" link must also show on the create page (`/businesses/new`),
    which today has no way back to the list except the browser (T072 Q3).
  - T069: once the idempotency key for `POST /v1/businesses` lands, the web create form must send it
    (T072 Q5; a timeout, a 503 during commit or a bad 201 can hide a create that succeeded).
  - T013: the e2e journey now has its create step. Add the full error round trip as a Playwright
    case (API 503 → name, chosen time zone and category all kept): the select-`key` bug it guards
    shows only in a real browser (T072 QA-1).
  - T075: the language switch is a plain link, so a half-filled create form is lost on switching
    (T072 UX-9).
  - T051: a signed-in user can call the create action in a loop; nothing limits the number of
    businesses (T072 S-4).
- Owner observations, no row proposed: every category toggle keeps room for the check mark (so a
  choice never re-wraps the row on a phone), which leaves about 22 px of empty space at the end of
  each unchosen toggle (`form-chosen-*-390.jpg`); the create column is narrower (576 px) than the
  list (720 px), as in the Onboarding design (UX-7, declined). Never add `serverActions.allowedOrigins`
  (security S-2).
- Proposed HANDOFF lines:
  - T072 merged: `/businesses/new` creates a business (name; time zone, `Asia/Jerusalem`
    preselected, `UTC` offered; one of five categories) through a server action that checks the
    session first and every input again with the API's rules, and lands on the new dashboard. The
    list has a "יצירת עסק חדש" call to action in its empty and list states. The Phase 0 journey
    sign up → create business → dashboard now works by hand; T013 automates it.
  - The create page has no way back to the list until T073; double submits are stopped only by the
    disabled button (T069 adds the idempotency key; the form must send it then).
- Docs, rules or skills changed because of what we learned: `apps/web/README.md` (create route,
  `createBusiness`, `api/envelope.ts` use, the shared request helper).
