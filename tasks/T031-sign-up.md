---
id: T031
title: Sign-up (WS-1)
group: phase-0
track:
tags: security, ui
depends: T028 (done: sign-in, sign-out, session refresh, account page)
touches:
status: done
lane:
branch: task/T031-sign-up
pr: 49
done: 2026-11-29
waits:
spend:
---
# T031 — Sign-up: page and server action with email and password, links between sign-in and sign-up

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` `ui` |
| Depends on | T028 (done: sign-in, sign-out, session refresh, account page) |
| Branch | `task/T031-sign-up` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

A new owner can create an account with email and password at `/sign-up` (Hebrew, RTL) or
`/en/sign-up`. They are signed in at once and land on the account page. The page says plainly
when the email is taken or the password is too short. This is the first step of the Phase 0
exit criterion "the owner signs up, creates a business and sees the dashboard in Hebrew,
right-to-left", and T013's e2e journey starts here (exit path T031 → T046 → T013).

Size: about 150 to 200 lines of app code, plus tests and two message files. It reuses T028's form,
actions module, error mapping, timeouts and `next` check.

### Facts this brief relies on (checked 2026-11-29)

- **`supabase/config.jsonc` (read only):**
  - `auth.enable_signup` is `true`.
  - `auth.email.enable_confirmations` is `false`.
  - `auth.minimum_password_length` is `8` (T020; Auth checks it only when a password is set).
  - `auth.password_requirements` is `""`.
  - `auth.rate_limit.sign_in_sign_ups` is `30` per 5 minutes per IP.
  - The web's 8 agrees with the config, so there is no config question.
- **auth-js 2.119.2 `signUp`** (`node_modules/.pnpm/@supabase+auth-js@2.119.2/.../src/GoTrueClient.ts:1035`):
  - It posts to `/signup`. An error comes back as `{ data: { user: null, session: null }, error }`.
  - On success with a session, it saves the session (`_saveSession`) and fires `SIGNED_IN`, so
    `@supabase/ssr` writes the session cookie through `setAll`.
  - With confirmations off, the response holds a session (`docs/references/supabase-local.md`, the
    T007 sign-up note). With confirmations on, it would return a user and `session: null`.
- **PKCE verifier cookies.** `@supabase/ssr` 0.12.7 `createServerClient` forces
  `flowType: "pkce"`. So `signUp` first stores a code verifier through the cookie storage
  (`storePKCEVerifier`) and does not remove it on success. A successful sign-up therefore also
  writes these three cookies, with our cookie options:
  - `sb-127-auth-token-flow-<id>-code-verifier`
  - `sb-127-auth-token-flows-code-verifier`
  - `sb-127-auth-token-code-verifier`

  On an error, `removePKCEVerifier` runs. See Risks.
- **Error codes** (auth-js `lib/error-codes.ts` and
  https://supabase.com/docs/guides/auth/debugging/error-codes):
  - `email_exists`: "Email address already exists in the system."
  - `user_already_exists`: "User with this information … cannot be created again as it already
    exists."
  - `weak_password`: thrown as `AuthWeakPasswordError` with `reasons`.
  - `signup_disabled`, `email_address_invalid`, `over_request_rate_limit`,
    `over_email_send_rate_limit`, `validation_failed`.
  - The page maps no code to a status. Which code local Auth sends for a taken email is checked
    on the real stack (criterion 4).
- **Next.js:** a `"use server"` file may export only async functions (types are fine). So the
  minimum-length constant cannot live in `src/auth/actions.ts`, because the client form must
  import it.
- **Kong does not check `apikey` on `/auth/v1/signup`** (`supabase-local.md` F7). Anyone who can
  reach Auth can already ask it whether an email is taken. This matters for the U2 decision.

### In scope

- **`signUpAction`** in `src/auth/actions.ts`, next to `signInAction`. It has the same shape:
  `useActionState`, it returns `{ email, error }` and it never returns the password.
  1. Input check. Use T028's `checkInput`, extended with an optional minimum length:
     - email trimmed, non-empty, one `@` with text on both sides, at most 254 characters;
     - password not trimmed and non-empty;
     - a non-string value is invalid.
  2. Sign-up only: `password.length < MIN_PASSWORD_LENGTH` gives `weakPassword` with **no Auth
     call**. `.length` counts UTF-16 code units, the same unit the browser's `minLength` uses.
  3. `createSupabaseServerClient()`. If there is no client, or `authKnownDown()`, the answer is
     "unavailable" (T028's header from the proxy).
  4. `supabase.auth.signUp({ email, password })`. Pass no `options`: no `emailRedirectTo`, no
     `data`. `user_metadata` stays empty.
  5. Success with `data.session`: redirect to `safeNextPath(formData.get("next"))` in the form's
     locale (default `/account`). The redirect goes outside the `try`, as in sign-in.
  6. Success with `data.session === null` (only if confirmations were turned on): the sign-up
     generic error, and a log line `sign-up returned no session`. No "check your email" screen
     (out of scope).
- **Sign-up error mapping.** It maps to message keys, never text:

  | Auth answer | Key |
  |---|---|
  | `user_already_exists`, `email_exists` | `emailTaken` |
  | `weak_password` (any `reasons`) | `weakPassword` |
  | `email_address_invalid` | `emailInvalid` |
  | `over_request_rate_limit`, `over_email_send_rate_limit`, or status 429 | `rateLimited` |
  | `isAuthOutage(error)` (retryable fetch error, status 500 or more, `AuthTimeoutError`) | `signUpUnavailable` |
  | Anything else (`signup_disabled`, `validation_failed`, unknown, a non-Auth throw) | `signUpGeneric` |

  - Log `describeAuthError` (name, code, status) for `signUpGeneric` and `signUpUnavailable`.
    Never log the email, the password or Auth's message.
  - Sign-in's mapping does not change. Sign-in still sends `weak_password` to `generic` and has no
    minimum length.
- **`src/auth/password-rules.ts`** (new): `export const MIN_PASSWORD_LENGTH = 8`, with a comment
  that it must match `auth.minimum_password_length` in `supabase/config.jsonc`. The action and the
  form both import it.
- **The form.** Generalize `src/components/sign-in-form.tsx` into one component with a `kind`
  prop (`"sign-in" | "sign-up"`). Export `SignInForm` and `SignUpForm` as thin wrappers, so T028's
  tests keep their imports.
  - Sign-up differences:
    - the action is `signUpAction`;
    - the password field has `autoComplete="new-password"` and `minLength={MIN_PASSWORD_LENGTH}`;
    - a visible hint under the password field (`SignUp.passwordHint`, `{min}`), tied to the field
      with `aria-describedby` (plus the error id when there is an error);
    - the submit and pending labels come from `SignUp`.
  - The email and password labels are reused from `SignIn`.
  - `weakPassword` marks the password field `aria-invalid`, and focus goes back to it.
    `emailTaken` and `emailInvalid` do the same for the email field.
  - The error text is `errors(key, { min: MIN_PASSWORD_LENGTH })`.
  - T028's `noValidate` stays. Because of it, the browser does **not** block a short password on
    submit: `minLength` is there for password managers and the `:invalid` state. The check that
    counts is the server action's, and it runs before any Auth call (see "Note to the
    orchestrator").
- **Sign-up page** `src/app/[locale]/sign-up/page.tsx`. It is a copy of the sign-in page's
  pattern:
  - `generateMetadata` uses `SignUp.pageTitle`;
  - an unknown locale is `notFound()`;
  - `next` comes from `searchParams` through `safeNextPath`;
  - an `h1` with `SignUp.title`, then the form.
  - It adds no `generateStaticParams` (the `[locale]` layout has `dynamicParams = false`).
  - A signed-in user who opens it sees the form. Signing up replaces the session, as on sign-in.
- **Links.** Each uses the locale-aware `Link` from `src/i18n/navigation.ts`.
  - On sign-in, under the form: `SignIn.noAccount`, for example "No account yet? Sign up". It
    links to `/sign-up`.
  - On sign-up: `SignUp.haveAccount`, for example "Already have an account? Sign in". It links to
    `/sign-in`.
  - Both are one message with a `<link>` tag, rendered with next-intl `t.rich`.
  - Each link carries `?next=<value>` only when the page's safe `next` is not the default
    `/account`.
  - Home page (`(shell)/page.tsx`): a `Home.signUp` link next to the existing sign-in button, with
    `buttonVariants({ variant: "outline" })`. The sign-in button stays as it is.
- **Messages:** the keys in "Open questions" 1, in `messages/he.json` and `messages/en.json`, with
  the drafted text. `src/messages.test.ts` gains them in its key list.
- **`apps/web/README.md`:**
  - the files table gains the sign-up page and `password-rules.ts`;
  - "how to try" gains sign-up;
  - add one line that `MIN_PASSWORD_LENGTH` must match `supabase/config.jsonc`.

### Out of scope

- Any change to `supabase/config.jsonc`, `scripts/`, `apps/api`, `packages/*`, `tests/`,
  `Makefile`, `docs/` (proposed doc lines go in the Outcome draft), `tasks/BOARD.md`,
  `HANDOFF.md`.
- Email confirmation and a "check your email" screen (off locally, T007 Q6). Password recovery
  and "forgot password" (T029).
- Name, phone, terms or marketing checkboxes, `user_metadata`. The product plan asks only for
  sign-up through Supabase Auth (WS-1, product plan line 100).
- A password strength meter, a show-password toggle, a confirm-password field, a maximum length.
- Sending a signed-in user away from sign-up. Changing where sign-in or sign-up lands (T046
  W-Q2 decides that).
- Removing the PKCE verifier cookies after sign-up (Risks). Captcha. Forwarding the client IP
  for Auth's rate limit (M4, as in T028).
- Playwright (T013), `frame-ancestors` (T038).

### Acceptance criteria

Unit and component tests are vitest in `apps/web`, in the existing style:
- `@supabase/ssr` is mocked with `src/auth/test-support.ts` (add a `signUp` stub);
- `next/headers` is mocked;
- the "real library" tests stub only `fetch`.

"Real stack" means `make up`, the API on `127.0.0.1:8031` with `API_BASE_URL=http://127.0.0.1:8031`
for the web, and `next start` on `127.0.0.1:3031`. Never stop a stack container: other worktrees
share it. Test emails are `t031-<run>-…@example.com`.

**Sign-up works**

1. **U1, success.** Real stack, each in a fresh cookie jar:
   - signing up at `/sign-up` with a new email and a 12-character password lands on `/account`,
     which shows that email and the id from `select id from auth.users where email = …`;
   - the same at `/en/sign-up` lands on `/en/account`.

   Unit: `signUpAction` calls `signUp` once with `{ email: <trimmed>, password: <untrimmed> }` and
   no `options`, then redirects to `/en/account` (`en`) or `/account` (`he`).
2. **Session cookie.**
   - Unit (real library, stubbed `fetch` answering `/signup` with a session): every cookie written
     has `httpOnly: true`, `sameSite: "lax"`, `path: "/"`, and `sb-127-auth-token` (or `.0`) starts
     with `base64-`. The written names are the session cookie plus only the three PKCE verifier
     names in "Facts"; the test lists them.
   - Real stack: the sign-up response's `set-cookie` lines all have `HttpOnly`, `SameSite=Lax` and
     `Path=/`.
   - `grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src` prints nothing.
3. **`next`.** Unit, and real stack for one case:
   - `next=/account` and `next=/a/b` are followed;
   - `//evil.example`, `https://evil.example`, `/.//evil.example`, `/%2F%2Fevil.example`,
     `/\evil.example` and `javascript:alert(1)` give `/account` in both locales.

   It is the same `safeNextPath`, with no second copy of the rule.

**Unhappy paths**

4. **U2, email taken.**
   - Real stack: signing up again with the account from criterion 1 (or one made with SQL) shows
     `AuthErrors.emailTaken` in `he` and in `en`. The email stays in the field, the password field
     is empty, and no session cookie is set. The build log records the code local Auth returned.
   - Unit: both `user_already_exists` and `email_exists` give `emailTaken`.
   - The "Already have an account? Sign in" link is on the same screen.
5. **U3, short or weak password.**
   - Unit: a 7-character password gives `weakPassword` with the `signUp` stub's call count at
     **0**. An 8-character one calls it, and so does `" 1234567"` (the space counts: the password
     is not trimmed).
     An Auth `weak_password` answer (an `AuthWeakPasswordError`, and in the real-library test a
     422 body with `error_code: "weak_password"`) gives `weakPassword`.
   - Component: the field has `minLength="8"` and `autocomplete="new-password"`. The hint shows
     the number 8 in both locales and is in the field's `aria-describedby`.
   - Real stack: a 7-character password shows the message naming 8, and no `auth.users` row exists
     for that email afterwards (`select count(*)` gives 0).
6. **U4, the same checks as sign-in** (unit, with the stub's call count 0 for the input cases):

   | Case | Result |
   |---|---|
   | Empty email, malformed email (`a`, `a@`, `@b`, two `@`), 255-character email, a `File` in place of either value, empty password | The field message, and no Auth call |
   | `email_address_invalid` | `emailInvalid` |
   | `over_request_rate_limit`, `over_email_send_rate_limit`, any 429 | `rateLimited` |
   | `AuthRetryableFetchError`, status 503, `AuthTimeoutError`, `x-aibos-auth-down: 1` on the request, or no Supabase config | `signUpUnavailable`. With the header or no config there is no Auth call |
   | `signup_disabled`, `validation_failed`, an unknown code, a thrown plain `Error`, success with `session: null` | `signUpGeneric`, and one log line with name, code and status only |

   On every error:
   - the email is returned;
   - the password is never returned;
   - no cookie is written (stub store `set` not called, except for the PKCE cleanup that
     `removePKCEVerifier` does in the real-library case, which the test allows by name);
   - a captured log line never contains the email or the password.

   Real stack: a web started with `SUPABASE_URL=http://127.0.0.1:1` shows the unavailable message
   in under 5 s.
7. **Another origin.** Real stack: the sign-up action posted with `Origin: http://evil.example`
   and its real `Next-Action` id creates no user (`select count(*) from auth.users where email =
   …` gives 0) and sets no cookie. The same post with the page's own origin creates the user.
8. **Wrong user.** Real stack: in a jar already signed in as user A (from criterion 1), signing up
   as a new user B lands on the account page showing B's email and id. A's id is not in the page.
9. **Sign-in unchanged.**
   - A 6-character password at sign-in still reaches `signInWithPassword` (T028 criterion 9).
   - A `weak_password` answer at sign-in still gives `generic`.
   - T028's existing tests pass unchanged, with their imports untouched.

**Screens**

10. **U5, links.** Component tests in `he` and `en`:
    - sign-in renders a link to `/sign-up` (`/en/sign-up`);
    - sign-up renders a link to `/sign-in` (`/en/sign-in`);
    - with a non-default safe `next`, both links carry it;
    - with a hostile `next`, neither link has a `next`;
    - the home page renders both the sign-in and the sign-up link.

    Real stack: clicking each link reaches the other page in the same locale.
11. **U6, `ui`.** The sign-up page renders under `[locale]` with `dir="rtl"` (`he`) and
    `dir="ltr"` (`en`). Screenshots in `tasks/evidence/T031/`, at 390 px and 1280 px, in `he` and
    `en`:
    - empty;
    - email taken;
    - short password;
    - a field error (empty email);
    - unavailable;
    - pending, if it can be caught; otherwise the existing component test covers it.

    Also:
    - every field has a visible label;
    - the hint is visible before any error;
    - email and password read left-to-right inside the Hebrew page;
    - Tab reaches email, password, submit, then the sign-in link, with a visible focus ring;
    - the error is in the `role="alert"` region;
    - the home page with both buttons, at both widths, in `he`.
12. **Copy.** Every new key is in both catalogues with the drafted text (`messages.test.ts` passes).
    The hard-coded-string lint rule and the physical-class test pass. The Hebrew is marked as
    pending the owner until the Owner approval line below is filled in.
13. **`make verify` passes** with only the LLM-replay stage (T104) as `SKIP`. The output is pasted
    in the Build log.

### Files likely touched

Only `apps/web` and this task's files. `apps/web` is shared with T046 and T038, so they must not
run in parallel with this task.

- `apps/web/src/auth/actions.ts`, `apps/web/src/auth/actions.test.ts`
- `apps/web/src/auth/password-rules.ts` (new)
- `apps/web/src/auth/test-support.ts` (`signUp` stub)
- `apps/web/src/auth/real-library.test.ts` (sign-up cookie, `weak_password` and taken-email
  answers)
- `apps/web/src/components/sign-in-form.tsx` (shared form; `SignInForm`, `SignUpForm`)
- `apps/web/src/components/auth-screens.test.tsx`,
  `apps/web/src/components/pending-and-wiring.test.tsx`
- `apps/web/src/app/[locale]/sign-up/page.tsx`, `apps/web/src/app/[locale]/sign-up/page.test.tsx`
  (new)
- `apps/web/src/app/[locale]/sign-in/page.tsx`, `apps/web/src/app/[locale]/sign-in/page.test.tsx`
  (the link)
- `apps/web/src/app/[locale]/(shell)/page.tsx` (the home link), and its test if one renders it
- `apps/web/messages/he.json`, `apps/web/messages/en.json`, `apps/web/src/messages.test.ts`
- `apps/web/README.md`
- `tasks/T031-sign-up.md`, `tasks/evidence/T031/*.png`

### Test plan

- **Unit and component (vitest, `apps/web`), most of the evidence:**
  - Action: criteria 1, 3, 4, 5, 6, 9. Real library: criteria 2 and 5 (the 422 `weak_password`
    body) and a `user_already_exists` body.
  - Form, links, page: criteria 5 (attributes and hint), 10, 11 (labels, `dir`, alert region).
    Messages: criterion 12.
  - "Would it fail?" checks, each run once and written in the Build log with the result:
    - remove the length check (criterion 5's call count 0 fails);
    - trim the password;
    - call `safeNextPath` on nothing (raw `next`);
    - map `user_already_exists` to `signUpGeneric`;
    - drop `authKnownDown()`;
    - let the sign-in path use the minimum (criterion 9 fails).
- **Real stack (builder where possible, then the verifier):** criteria 1, 2, 3 (one hostile
  case), 4, 5, 6 (unavailable), 7, 8, 10, 11, on ports 3031 and 8031.
  - Accounts are made by the sign-up itself.
  - Any account needed beforehand is made with SQL as `psql -U postgres` in the
    `supabase_db_ai_recepcionist` container, with the `t031-<run>-` prefix and a generated
    password kept in the scratchpad.
  - Afterwards, delete every test user: `delete from auth.users where email like 't031-%'`. Then
    show `select count(*) from auth.users where email like 't031-%'` giving `0`.
  - Never read or print values from `.env`. The web and API load it themselves.
  - Mind Auth's shared limit of 30 sign-ins and sign-ups per 5 minutes per IP. Plan the runs, and
    if `rateLimited` appears, wait instead of retrying in a loop. That screen is itself the
    rate-limit screenshot if it happens.
  - Optional: a 7-character `POST /auth/v1/signup` straight to Auth (no key needed, F7) shows the
    code the mapping relies on. Delete the user if one is created.
- **Screenshots:** headless Chrome or the browser pane, at 390 and 1280. T028 found headless
  Chrome clips 390 px: use a device-metrics override or the browser pane, and say which.
- **E2E:** none. Playwright is T013, and its journey starts at this page.
- **Integration, tenant isolation, contract, replay, eval:** none. There is no table, no API
  change and no model call. "Wrong business" does not apply. "Wrong user" is criterion 8.

### Review panel

- `reviewer`: always. Brief met; scope (nothing outside `apps/web`); the form stays one
  component rather than a copy; the `"use server"` export rule.
- `security-reviewer`: tagged `security`. The account-enumeration decision (U2); the password
  never returned or logged; the minimum checked before Auth; `next` open redirect; server-action
  `Origin`; cookie attributes and the leftover PKCE cookies; no browser client or `NEXT_PUBLIC_*`.
- `qa-reviewer`: tagged `security`. Each unhappy path has a test that fails when its guard goes
  (the "would it fail" list); the stub call count of 0 is really asserted; the real-library test
  covers the cookie writes.
- `ux-reviewer`: tagged `ui`. Hebrew RTL form, LTR fields, hint and error placement, focus after
  an error, the links' wording and position, phone and desktop widths, the home page's two
  buttons, the drafted Hebrew.

### Risks and invariants at stake

- **"The web holds no provider secrets, decides no permissions"** (overview §2, §6.3). The
  sign-up runs on the server with the publishable key only. It never uses the secret key (to
  "check" an email, for example) and never reads `user_metadata`.
- **No hard-coded strings, Hebrew RTL default** (§6.14). The mapping lives in a `.ts` file, which
  the lint rule does not read, so it must return keys only.
- **Account enumeration** (U2). The sign-up page says "an account with this email already
  exists". This is acceptable only because:
  - confirmations are off;
  - Auth answers the same to any direct `POST /auth/v1/signup`, which Kong does not gate;
  - the shared rate limit applies.

  If confirmations are turned on later (Phase 5), Auth stops saying it, and this message becomes
  unreachable rather than wrong. The owner can object (Open question 3).
- **Leftover PKCE verifier cookies.** Every successful sign-up leaves three `HttpOnly` verifier
  cookies with a 400-day `maxAge`. They hold a random verifier that is useless without an emailed
  code, and none is sent locally. Removing them is extra code against the library's own storage
  layout, so the brief accepts them. T029, which uses PKCE for real, may revisit. T028's
  no-config sign-out regex does not clear them; that is harmless.
- **The minimum in two places.** `MIN_PASSWORD_LENGTH` and `auth.minimum_password_length` can
  drift:
  - If Auth is stricter, Auth's `weak_password` still maps to the same message, but with the web's
    number in it.
  - If the web is stricter, only the web's rule shows.

  The comment and README line point at the config.
- **`"use server"` exports.** Exporting the constant or a non-async helper from `actions.ts`
  breaks `next build`, not the unit tests. `make build` inside `make verify` catches it.
- **Auth timeouts.** Every call already has 3 s (`createTimeoutFetch`). `signUp` must use the
  same server client, never a new one without `global.fetch`.
- **Shared stack and rate limit.** Never `make down`. Watch the 30 per 5 minutes limit.

### Read first

- `tasks/T028-identity-web.md`:
  - the In scope list;
  - criteria 8 to 11 and 15;
  - Build log Decisions 1, 6 and 7;
  - the "Proposed split" (U1 to U6).
- `apps/web/src/auth/actions.ts`, `actions.test.ts`, `real-library.test.ts`, `test-support.ts`,
  `supabase-client.ts`, `supabase-server.ts`, `auth-timeout.ts`, `next-path.ts`.
- `apps/web/src/components/sign-in-form.tsx`, `submit-button.tsx`,
  `apps/web/src/app/[locale]/sign-in/page.tsx`, `apps/web/src/app/[locale]/(shell)/page.tsx`,
  `apps/web/messages/*.json`, `apps/web/src/messages.test.ts`.
- `apps/web/README.md` (lint rules, `dynamicParams`, how to try sign-in).
- `.claude/rules/web.md`; `docs/process/definition_of_done.md` (`security`, `ui`);
  `docs/process/testing.md` ("Verifying user-facing work", "Evidence format").
- `docs/references/supabase-local.md` (T007 sign-up note, F7); `docs/references/web-i18n-rtl.md`
  (Supabase SSR lines).
- auth-js 2.119.2 `GoTrueClient.ts` `signUp`, `lib/helpers.ts` `storePKCEVerifier` and
  `removePKCEVerifier`, `lib/errors.ts` `AuthWeakPasswordError`; next-intl rich text
  (https://next-intl.dev/docs/usage/messages#rich-text).

### Note to the orchestrator

The fixed requirement says "both browser `minLength` and the server re-check". T028's form has
`noValidate`, kept so that the browser's own messages, in the browser's language, never show.
With it, `minLength` is on the field but does not stop the submit. The 8-character check that
blocks the Auth call is the server action's.

A client-side check before submit would add a second validation path for little gain, since the
round trip is local. The brief does not add one. If the orchestrator wants the browser to block
the submit, the cheapest way is an `onSubmit` length check that sets the same `weakPassword`
state. Say so before the build.

### Open questions

Work can start around all three with the recommended answers. The builder ships the drafted
text. **The merge waits for the owner's answer on question 1**: the Hebrew is the owner's to
approve. An edit is a copy-only change to the two JSON files.

1. **Copy (pending owner approval).** Plural imperative, as in the approved strings. `<link>`
   marks the linked words (`t.rich`).

   | Key | `he` (draft) | `en` (draft) |
   |---|---|---|
   | `Home.signUp` | הרשמה | Sign up |
   | `SignUp.pageTitle` | הרשמה – AI Business OS | Sign up – AI Business OS |
   | `SignUp.title` | יצירת חשבון | Create your account |
   | `SignUp.submit` | יצירת חשבון | Create account |
   | `SignUp.submitting` | יוצרים חשבון… | Creating account… |
   | `SignUp.passwordHint` | לפחות {min} תווים. | At least {min} characters. |
   | `SignUp.haveAccount` | כבר יש לכם חשבון? <link>התחברות</link> | Already have an account? <link>Sign in</link> |
   | `SignIn.noAccount` | אין לכם עדיין חשבון? <link>הרשמה</link> | No account yet? <link>Sign up</link> |
   | `AuthErrors.emailTaken` | כבר קיים חשבון עם האימייל הזה. | An account with this email already exists. |
   | `AuthErrors.weakPassword` | הסיסמה צריכה להכיל לפחות {min} תווים. | Your password must be at least {min} characters. |
   | `AuthErrors.signUpUnavailable` | ההרשמה לא זמינה כרגע. נסו שוב בעוד רגע. | Sign-up is unavailable right now. Try again in a moment. |
   | `AuthErrors.signUpGeneric` | לא הצלחנו ליצור את החשבון. נסו שוב. | We could not create your account. Try again. |

   Word choices to confirm:
   - "הרשמה" for the link and the home button;
   - "יצירת חשבון" for the title and the button;
   - "תווים" for characters.
2. **Two keys beyond T028's draft list:** `AuthErrors.signUpUnavailable` and
   `AuthErrors.signUpGeneric`. The approved `unavailable` ("ההתחברות לא זמינה…") and `generic`
   ("לא הצלחנו להתחבר…") say "sign-in", which would be wrong on the sign-up page.
   *Recommended: add the two keys.* The alternative is to reword the two approved strings to
   neutral text, which changes approved copy on the sign-in page.
3. **Saying that an email is taken (U2).** *Recommended: accept*, for the reasons under Risks.
   The alternative, one vague message, gains nothing while Auth itself answers the question.
   It would also leave an owner who already has an account with no clear next step.

Decisions this brief makes, so the owner can object:
- Sign-up signs in at once and lands on `/account`.
- The home page gets a second, outline button.
- The taken-email error has no link inside it; the "Already have an account? Sign in" link is
  right under the form. That is simpler than a link inside the alert region.
- The leftover PKCE verifier cookies are accepted.

### Owner approval

Needed: yes. The task is tagged `security` and `ui`, and question 1 is Hebrew copy. Questions 2
and 3 are small decisions with a recommendation. · Given on: 2026-11-29, in the T031 task
session: "Approve as drafted" — scope, criteria, the copy table in question 1 as drafted, and the
recommended answers to questions 2 (add the two keys) and 3 (say that an email is taken). No
client-side length check (the server check before Auth is the one that counts).

Added after review (finding C1), 2026-11-29: the owner asked to "add a specific message for
too-long passwords" (relayed by the orchestrator session) and approved its copy, "Approve as
drafted" (owner's words in the orchestrator session, relayed quoted), and confirmed by the owner
in the T031 task session with the same words, "Approve as drafted":

| Key | `he` (approved) | `en` (approved) |
|---|---|---|
| `AuthErrors.passwordTooLong` | הסיסמה ארוכה מדי. נסו סיסמה קצרה יותר. | Your password is too long. Try a shorter one. |

The check is more than 72 UTF-8 bytes (`MAX_PASSWORD_BYTES`), before any Auth call, plus Auth's
own 400 `validation_failed` "longer than" answer mapped to the same key. Sign-in has no maximum.

No design exists for sign-up (`docs/design/README.md`, "Screens not drawn yet"): it is built in
the V1 style from the README's tokens and patterns so the owner can review the look; the dark
palette, fonts and shared-component restyle are row T063.

---

## Build log — written by `builder`

### What was built

Commits on `task/T031-sign-up`: `c4886db` (the build), `caa648f` (link colour and focus ring from the
owner's design tokens). Everything is in `apps/web`, plus this file.

- `src/auth/actions.ts`: `signUpAction`, `signUpErrorKey` (the mapping table of the brief), the
  `SignUpErrorKey`, `SignUpState` and `AuthFormState` types. `checkInput` is unchanged for sign-in;
  sign-up adds its length check right after it (see Decisions 1).
- `src/auth/password-rules.ts` (new): `MIN_PASSWORD_LENGTH = 8`, with the pointer to `supabase/config.jsonc`.
- `src/components/sign-in-form.tsx`: one `AuthForm` with `kind`; `SignInForm` and `SignUpForm` are thin
  wrappers. Sign-up adds `autoComplete="new-password"`, `minLength`, the hint tied by `aria-describedby`
  (plus the error id for a password error), `SignUp` submit and pending texts, `aria-invalid` and focus for
  `emailTaken` and `weakPassword`.
- `src/components/auth-link.tsx` (new): the locale-aware link used inside the `<link>` tag of the sentence;
  it keeps a non-default safe `next`.
- `src/app/[locale]/sign-up/page.tsx` (new), the sign-in page (link under the form), the home page (outline
  sign-up button next to the sign-in one).
- `messages/he.json`, `messages/en.json`: the 12 keys, text exactly as the owner approved.
- `README.md` of the web app: files table, a Sign-up section, how to try it, the line about `MIN_PASSWORD_LENGTH`.
- Tests: `actions.test.ts` (sign-up success, length, input checks, Auth answers, logs), `real-library.test.ts`
  (cookie writes, 422 bodies, request body), `auth-screens.test.tsx`, `pending-and-wiring.test.tsx`,
  the sign-in and new sign-up page tests, a new home page test, `messages.test.ts`; `test-support.ts` has the
  `signUp` stub. No T028 test body was changed or removed. The import lines of `actions.test.ts`,
  `real-library.test.ts`, `auth-screens.test.tsx` and `pending-and-wiring.test.tsx` gained new names, and the
  `vi.mock` factory in `pending-and-wiring` also lists `signUpAction` (the old tests pass without it).

No design exists for sign-up; built in the V1 style from the README's tokens and patterns so the owner can review
the look. Token classes only (`text-primary` for the links with `hover:text-primary/80` and a 2 px
`ring-ring` focus ring, `text-muted-foreground`, `text-destructive`); no hex or arbitrary value
(grep checked). Controls are the shared 44 px (`h-11`) ones. No edit to `packages/ui` or `globals.css`, and no new
token was needed (`--primary-hover` was not used: hover is `primary/80`).

### Decisions and deviations from the brief

1. **Length check outside `checkInput`.** The brief said to extend `checkInput` with an optional minimum.
   I kept `checkInput` identical for both paths and made `signUpAction` check `password.length` right after it.
   Same behaviour and order (email, empty password, then length); sign-in cannot be reached by the minimum by
   construction (the sixth "would it fail" check proves the tests catch it anyway).
2. **Taken email on a failed sign-up leaves one PKCE cookie.** Real library and real stack agree: on an error
   `removePKCEVerifier` clears `...-flow-<id>-code-verifier` and `...-flows-code-verifier` (Max-Age=0) but not the
   legacy `sb-127-auth-token-code-verifier`, which stays (HttpOnly, 400 days, random value, useless without an
   emailed code). No session cookie is ever set on an error. The brief assumed the cleanup was complete; I pinned
   the actual behaviour in `real-library.test.ts` (a library upgrade that changes it turns the test red). Not removed:
   same reasoning as the brief's Risks.
3. **`user_metadata` is not empty at Auth.** With no `options.data` the web sends `data: {}` (auth-js default), but
   local Auth itself fills `raw_user_meta_data` with `email`, `email_verified`, `sub` and `phone_verified`. The web
   adds nothing and reads nothing from it.
4. **Cookie attribute case.** Next writes `SameSite=lax` (lowercase); same attribute, the brief's `Lax` wording
   is case-insensitive.
5. **The Hebrew copy** is the owner-approved table (approval line above), so no "pending owner" marker is left.
6. No client-side length check, as the owner decided.
7. The brief's "page title then one-line description" pattern from the design README was not applied: it would need new
   copy, and the design does not change the approved copy.

### Real-stack checks I ran (API on 8031, web `next start` on 3031; browser pane for the JS path)

Test users `t031-r1-*@example.com`, all deleted: `select count(*) from auth.users where email like 't031-%'` gave 8
before the delete and **0** after. I stopped my API and web processes (no listener on 8031, 3031, 3032) and removed the
worktree's temporary `.env` (a copy of the root one without the `ANTHROPIC_API_KEY` line; values never printed).
Auth rate limit was not reached (about 20 calls in 3 minutes).

| Criterion | Result |
|---|---|
| 1 U1 | `/sign-up` with a new email: 303 to `/account`; `/account` shows the email and the id equal to `auth.users.id` (he, `dir="rtl"`). `/en/sign-up`: 303 to `/en/account`, `lang="en" dir="ltr"`, id matches. Also done with JavaScript in the browser pane: a 7-character password first, then a valid one; landed on `/account` with the email and id. |
| 2 cookies | Sign-up response `set-cookie` lines: the session cookie plus the three `-code-verifier` cookies, all `Path=/; HttpOnly; SameSite=lax`. `document.cookie` in the page lists no `sb-` cookie. `grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src` prints nothing. |
| 3 `next` | `?next=/a/b` followed (`/en/a/b` in English); `?next=//evil.example` gives `/account`. Other cases are unit tests. |
| 4 U2 | A second sign-up with a taken email shows the taken message in he and en, the email stays in the field, the password field has no value, no session cookie (only verifier cookies: two cleared, the legacy one left). **Local Auth answers a taken email with HTTP 422 `user_already_exists` ("User already registered")**, checked with a direct `POST /auth/v1/signup`. The sign-in link is on the page. |
| 5 U3 | 7 characters at `/sign-up` and `/en/sign-up`: the message naming 8; `select count(*)` for that email gives 0; no cookie at all (no Auth call). Direct 7-character post to Auth: 422 `weak_password`, `reasons: ["length"]`, no user created (the body in the real-library test has the same shape). |
| 6 unavailable | A web with `SUPABASE_URL=http://127.0.0.1:1` (port 3032, stopped afterwards) shows the unavailable message in he and en in 0.04 to 0.22 s. The log line is `[web] sign-up failed: AuthRetryableFetchError code=- status=0`. |
| 7 other origin | `Origin: http://evil.example` with the real `Next-Action` id (a multipart post of the client format; the id is the one in the page): 500, 0 users, no `set-cookie`. The same post with `Origin: http://127.0.0.1:3031`: 200 with `x-action-redirect: /account` and the cookies; 1 user. The no-JavaScript form post from the evil origin is also 500 with 0 users. (Next only warns when there is no `Origin` header at all, as for any non-browser client.) |
| 8 wrong user | A jar signed in as A (A's id on `/account`), then signing up B: 303 to `/account`, which shows B's email and id; A's id is not in the page. |
| 9 | Sign-in with the sign-up's account: 303 to `/account`. A 6-character sign-in password reaches Auth (invalid credentials message). |
| 10 links | HTML of `/`, `/en`: sign-in and sign-up links. `/sign-in` and `/en/sign-in` link to the sign-up page of the same locale, and the reverse. In the browser pane `/en/sign-in?next=/a/b` has `href="/en/sign-up?next=%2Fa%2Fb"`; clicking it reached the sign-up page, whose sign-in link keeps `next`. |
| 11 partial | Tab from email: password, submit, then the sign-in link, with a visible ring (checked in the pane). Pending state caught in the pane: fields disabled, button shows the pending text. Focus returned to the password field after the weak-password error. Screenshots at 390 and 1280 px are the verifier's job and are not in `tasks/evidence/T031/`. |

### "Would it fail?" checks (each applied once, tests run, then reverted; tree clean after)

| Change | Result |
|---|---|
| Remove the length check | 5 tests fail (4 in `actions.test.ts`, 1 in `real-library.test.ts`) |
| Trim the password | 5 fail (`actions.test.ts`) |
| Raw `next` in `signUpAction` (no `safeNextPath`) | 7 fail (`actions.test.ts`) |
| `user_already_exists` no longer `emailTaken` | 3 fail (2 in `actions.test.ts`, 1 in `real-library.test.ts`) |
| Drop `authKnownDown()` in sign-up | 1 fails (`actions.test.ts`) |
| Sign-in path uses a minimum of 8 | 17 fail (`actions.test.ts`, including T028's) |

### Fix pass (after the review)

`046474c` is the review panel's edits, committed as they were.

| Finding | What | Commit |
|---|---|---|
| U1, U2 | `auth-link.tsx`: `ring-offset-2 ring-offset-background`, `outline-hidden` instead of `outline-none` (a transparent outline that forced-colours mode draws), `inline-flex min-h-11 items-center`; a page test pins the classes. No `packages/ui` change: `--background` already exists as the offset colour. | `e103f57` |
| Q1 | `focus-after-error.test.tsx`: runs the form's focus effect with fake elements (no DOM environment and no new dependency: `Input` hands out spies, `useEffect` is collected). Email errors focus the email, the others the password, no error focuses nothing. Removing the focus line fails 14 of 16 tests, "always the password" fails 5. | `08a0a58` |
| Q2 | Removed the two vacuous "no cookie" assertions on the mocked library. The real-library file now checks "only verifier names, no session cookie" for Auth unreachable and for a user with no session (confirmations on). | `1b35268` |
| Q3 | `password-rules.test.ts` reads `supabase/config.jsonc` (read only) and compares `auth.minimum_password_length` with `MIN_PASSWORD_LENGTH`. | `a9eb64f` |
| Q4 | `over_request_rate_limit` and `over_email_send_rate_limit` with status 400 are pinned (removing the `case` line fails 1 test). | `1b35268` |
| C2 | README line and the two test comments now say the web sends no metadata and reads none (local Auth fills some on its own). | `1b35268` |
| C3 | The request-body test is renamed and asserts the exact key set auth-js sends (`code_challenge`, `code_challenge_method`, `data`, `email`, `gotrue_meta_security`, `password`). | `1b35268` |
| C6 | The "What was built" wording about T028's test files (above). | the commit of this log |
| C1, Q5 (owner decision, added during the fix pass) | `AuthErrors.passwordTooLong` (he "הסיסמה ארוכה מדי. נסו סיסמה קצרה יותר." / en "Your password is too long. Try a shorter one."; **approved by the owner, see Owner approval**). `MAX_PASSWORD_BYTES = 72` in `password-rules.ts`. `signUpAction` refuses more than 72 UTF-8 bytes after the minimum check and before any Auth client. Backstop: Auth's 400 `validation_failed` with a message matching `/password.*longer/i` (checked on local Auth: `{"code":400,"error_code":"validation_failed","msg":"Password cannot be longer than 72 characters"}`); any other `validation_failed` stays `signUpGeneric`. The form marks the password field invalid and focuses it; no `maxLength` (counts characters). Sign-in has no maximum. Tests: 72 ASCII and 36 Hebrew letters reach Auth; 73 ASCII, 37 Hebrew letters (74 bytes), 36 Hebrew plus one ASCII and 100 000 characters do not (call count 0); backstop in `actions.test.ts` and `real-library.test.ts`; sign-in with 100 bytes still reaches `signInWithPassword`; key in both catalogues. "Would it fail": removing the byte check fails 5 tests. Real stack: 73 ASCII and 37 Hebrew letters show the new message with 0 users and no cookie; 36 Hebrew letters (72 bytes) signs up. | `4a58aba` |

Not taken, as agreed: U3 to U7, S1 to S4, C4, C5, Q6 to Q8.

### `make verify` output

Run on `4a58aba` (after the fix pass; the stack was up; the worktree had a temporary `.env`, since removed):

```
== doctor ==  ... ok
== lint ==  ruff: All checks passed!, eslint and prettier clean
== typecheck ==  ok
== imports ==  ok
== test ==  python 745 passed, 1 warning
            packages/api-contracts 5 passed; packages/ui 12 passed; apps/web 28 files, 699 passed
== secrets ==  ok
== integration ==  428 passed, 1 skipped, 1 warning
== tenant-isolation ==  107 passed, 1 warning
== contract-check ==  ok
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build: /[locale]/sign-up is in the route list
RESULT: pass
```

(The log is in my scratchpad: `.../scratchpad/verify3.log`.) Only the LLM-replay stage is `SKIP`.

### Not done / open questions

- Screenshots (390 and 1280 px, he and en, the listed states) are not taken: the verifier's job per the run rules.
- The leftover legacy PKCE cookie after an error (Decisions 2) and the three after a success are accepted, as in the brief. T029 may revisit.
- The design README's "title plus one-line description" and the dark palette are not applied (new copy, and T063).
- Proposed line for `docs/references/supabase-local.md`: "local Auth answers a taken email with 422 `user_already_exists`
  and a 7-character password with 422 `weak_password` (`reasons: ["length"]`); `signUp` through `@supabase/ssr` leaves three
  `-code-verifier` cookies after a success and one after an error".

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `apps/web/src/auth/actions.ts:139-147` (mapping), brief "Out of scope" (no maximum length) | A password longer than 72 bytes is refused by Auth as `validation_failed` ("Password cannot be longer than 72 characters"), which maps to `signUpGeneric` ("We could not create your account. Try again."). The person is told to retry something that can never succeed. Auth counts bytes, so about 37 Hebrew letters is already too long. The code does what the brief's table says, so this is a gap in the brief, not a deviation by the builder. The orchestrator decides: accept it, or add a follow-up (a `passwordTooLong` key, or a client/server maximum of 72 bytes). | Reproduced on local Auth: `POST /auth/v1/signup` with an 80-character password gives `400 {"error_code":"validation_failed","msg":"Password cannot be longer than 72 characters"}` (no user created, count 0). In the app, the same password at `/en/sign-up` shows `AuthErrors.signUpGeneric`. |  fixed in 4a58aba (owner chose a specific message) |
| C2 | minor | `apps/web/README.md:122`, `apps/web/src/auth/real-library.test.ts:356`, `apps/web/src/auth/actions.test.ts:260` | The docs and comments say `user_metadata` "stays empty". Build log Decision 3 found the opposite on the real stack: local Auth fills `raw_user_meta_data` with `email`, `email_verified`, `sub` and `phone_verified`. The true statement is "the web sends no metadata and reads none". CLAUDE.md: when a doc and the code disagree, fix the doc. | `select raw_user_meta_data from auth.users` for a fresh sign-up is not `{}`. |  fixed in 1b35268 |
| C3 | minor | `apps/web/src/auth/real-library.test.ts:345-355` | The test is named "posts the email and the password to /signup, with nothing else", but `toEqual(expect.arrayContaining(["email", "password"]))` passes with any extra keys, so it does not check "nothing else". Only `data` and the captcha token are checked separately. The unit test in `actions.test.ts:263` does pin `signUp`'s argument keys, so the behaviour is covered. The fix is to rename the test or assert the exact key set. | Make the action pass `options: { emailRedirectTo: "x" }`. This test still passes; only the `actions.test.ts` key check fails. |  fixed in 1b35268 |
| C4 | note | Criterion 6, "no cookie is written … except the PKCE cleanup"; `real-library.test.ts:443-452` | After a failed sign-up that reached Auth (taken email, weak password, 503), the legacy verifier cookie `sb-127-auth-token-code-verifier` stays set (a random value, `HttpOnly`, 400 days). This is a cookie write beyond "cleanup", so it differs from the letter of criterion 6. The builder recorded it (Decision 2) and pinned it in a test. Recorded here for the orchestrator's acceptance; security-reviewer owns the judgement. | Real-library refusal cases: `notCleared` equals `["sb-127-auth-token-code-verifier"]`. |  accepted (brief Risks; S3) |
| C5 | note | Criterion 11; `tasks/evidence/T031/` | There are no screenshots yet. The build log hands them to the verifier, so the `ui` definition-of-done line is not met until verification. | `ls tasks/evidence/T031` shows nothing. |  verifier (screenshots) |
| C6 | note | Build log "What was built", last bullet | The build log says T028's tests were unchanged "except the `vi.mock` factory". In fact the import lines of `actions.test.ts`, `real-library.test.ts`, `auth-screens.test.tsx` and `pending-and-wiring.test.tsx` also gained new names. Nothing was removed and no T028 test body changed, so criterion 9 holds in substance. Only the log's wording is off. | `git diff cc387a5..3d289cc -- 'apps/web/src/**/*.test.ts*' \| grep '^-[^-]'` shows only import lines being extended. |  fixed in c6df1ce |

What I checked, beyond the findings:
- **Scope.** All T031 commits (`c4886db`, `caa648f`, `3d289cc`) touch only `apps/web` and this task file. `CLAUDE.md`, `tasks/BOARD.md` and `docs/` come only from merge `5fdb930`. No new dependency, no new env var. `auth-link.tsx` is a new file outside the brief's list, but it has two users and is 24 lines, so it is acceptable.
- **One form.** `sign-in-form.tsx` is one `AuthForm` with a `kind` prop. `SignInForm` and `SignUpForm` are thin wrappers. The `kind` differences match the brief: the action, `new-password`, `minLength`, a hint with `aria-describedby` (hint id plus error id), the `SignUp` submit and pending labels, `aria-invalid` and focus for `emailTaken`, `emailInvalid` and `weakPassword`, and `errors(key, { min })`. `noValidate` is kept. The two pages are near copies, which the brief asks for.
- **`"use server"`.** `actions.ts` exports only async functions (`signInAction`, `signUpAction`, `signOutAction`) and types. `MIN_PASSWORD_LENGTH` is in `password-rules.ts`. `signUpErrorKey` and `AUTH_COOKIE` are not exported.
- **Action order and logic.** The order is input check, then length (no client created), then client or `authKnownDown`, then `signUp({ email, password })` with no options, then error mapping or a no-session error, then the redirect outside the `try` through the same `safeNextPath`. The mapping matches the brief's table row by row. Only `signUpGeneric` and `signUpUnavailable` are logged, through `describeAuthError`. Sign-in's mapping and its lack of a minimum are unchanged. `signUp` uses the same server client with the timeout fetch.
- **Length unit.** Auth counts bytes and the web counts UTF-16 units. Bytes are always at least units, so no password passes the web's 8 and then fails Auth's 8.
- **Invariants §6.** No service-role key: it is the same server client with the publishable key (3). No hard-coded user-facing strings, and `he` and `en` both render (14). The others do not apply (no table, no model, no tool).
- **Copy.** The 12 keys in `he.json` and `en.json` match the approved table exactly.
- **Commands run.** `vitest run` in `apps/web`: 26 files, 660 passed. `tsc --noEmit`: clean. `eslint --max-warnings 0 apps/web`: clean. `prettier --check apps/web tasks/T031-sign-up.md`: clean. One direct 80-character probe to local Auth (C1). It created no user: `select count(*) … like 't031-rev-%'` gives 0.

Verdict: **ready for verification**. There are no blockers and no majors. C1 to C3 are minor fixes or decisions for the orchestrator; C4 to C6 are notes.

### Security — `security-reviewer`

Reviewed at 3d289cc (`git diff cc387a5..3d289cc -- apps/web`). Real-stack probes ran on the existing build: `next start` on
127.0.0.1:3033, with a temporary worktree `.env` that held only the web's allowlisted keys (values never printed). No API
was started. The probes used the real `Next-Action` id of `signUpAction` from `.next/server/server-reference-manifest.json`
and the client's multipart reply format (FormData fields `_1_*` before the root field `0`). I made 6 Auth calls. Test
users were `t031-sec-*`. `delete` removed 3 rows, then `select count(*) … like 't031-sec-%'` gave **0**. I stopped the web
and the helper server (no listener on 3033 or 8034) and removed the temporary `.env`.

What I tested and found sound:
- **Foreign `Origin` is refused by Next before the action runs.** `Origin: http://evil.example` and `Origin: null` each gave
  `500`. The body is only `1:E{"digest":"1206162277"}`, there is no `set-cookie`, and 0 users were created. The server log
  shows Next's own refusal: "`x-forwarded-host` header with value `127.0.0.1:3033` does not match `origin` header with value
  `evil.example` … Aborting the action. ⨯ Error: Invalid Server Actions request." (`next/dist/server/app-render/action-handler.js:423-460`;
  `null` is compared as the string `null`). The log does not contain the email or the password (grep count 0). The same post
  with `Origin: http://127.0.0.1:3033` gave `200`, `x-action-redirect: /account;push` and 1 user, so the refusal is not an
  artefact of a malformed request. That control post carried `next=//evil.example`, and the redirect is still `/account`.
- **The password is never echoed.** It appears 0 times in the success response or the error responses (headers and RSC
  body). The error state is `{"email":…,"error":"emailTaken"}` or `"signUpGeneric"`. The success body has no
  `access_token`, `refresh_token`, `eyJ`, `base64-`, verifier, or `sb_publishable`/`sb_secret` string. Logs carry only
  `describeAuthError` (for example `AuthApiError code=validation_failed status=400`).
- **Enumeration stays where the owner accepted it.** The sign-in mapping (`errorKey`, `SAME_AS_WRONG_PASSWORD`) is
  byte-for-byte unchanged, and sign-in has no minimum. The only new signal is `emailTaken` on sign-up, which is what Auth
  itself answers on `/auth/v1/signup`. The length check runs before Auth and does not depend on the account, so it leaks
  nothing. Auth's weak-password and over-72-byte checks run before its user lookup.
- **8-character minimum before Auth.** The check comes after `checkInput` and before `createSupabaseServerClient()`. The
  unit and real-library tests assert 0 `signUp` calls and 0 `fetch` calls for 7 characters.
- **Over-72-byte passwords are refused, not truncated.** I sent 73 ASCII characters, and separately 37 Hebrew letters
  (74 bytes). Each gave `validation_failed`, then `signUpGeneric`, and no user was created. So there is no silent bcrypt
  truncation. The UX side is C1 and Q5; this review adds no new row for it.
- **`next`.** Both pages and both actions use the single `safeNextPath`. `AuthLink` only gets the already-checked value
  and sends it as a query object (encoded by the router). An array `next` gives the default.
- **Cookies.** The success response sets `sb-127-auth-token`, the `-flow-<id>-`, `-flows-` and legacy `-code-verifier`
  cookies. All are `Path=/; HttpOnly; SameSite=lax` with `Max-Age=34560000`. No `Secure` flag: plain HTTP locally, and
  T028 defers it to Phase 5. `grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src` prints nothing.
- **3 s timeout covers `signUp`.** supabase-js passes `global.fetch` to the auth client (`SupabaseClient.ts:350-353`).
  On the real build, pointed at a TCP server that accepts and never answers (`SUPABASE_URL=http://127.0.0.1:8034`),
  `signUpAction` answered in **3.03 s** with `signUpUnavailable`. The log was `AuthRetryableFetchError code=- status=0`.
- **Session replacement A to B.** In one cookie jar, A signed up, and the session cookie decoded to A's email. Then B
  signed up, and the session cookie decoded to B's email (one `sb-127-auth-token`, no stale chunk). `signUp` does not call
  `_removeSession`, so a failed sign-up leaves an existing session alone. That is fail-safe: nothing is granted.
- **Server-only decisions.** The sign-up page makes no auth decision, and the account page still decides with
  `getClaims()` (T028, unchanged). `server-reference-manifest.json` lists exactly three actions: `signInAction`,
  `signUpAction` and `signOutAction`. `signUpErrorKey` is not exported, so it is not a public endpoint. The `locale`
  hidden field goes through `hasLocale`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/web/src/auth/actions.ts:154-190` (new unauthenticated endpoint); `supabase/config.jsonc` `auth.rate_limit.sign_in_sign_ups` | Every Auth call reaches Auth from the web server's own address, because no client IP is forwarded. So the "30 per 5 minutes per IP" limit is one bucket shared by every visitor. One attacker who posts 30 sign-ups (each creates an `auth.users` row, with no captcha) locks every real owner out of sign-up **and** sign-in for 5 minutes, and can repeat it. The brief cites "the shared rate limit applies" as part of the case for U2, but the limit is global, not per attacker. The issue was known since T028 ("at M4 the client IP must be forwarded"), but that note lives only in `tasks/T028-identity-web.md` Risks. Nothing in `docs/`, `BOARD.md` or `HANDOFF.md` tracks it, and T031 doubles the surface. Harmless locally; a real risk once hosted. | Reasoned from the code and config; not hammered, to protect the shared stack's limit. The web posts to Auth with no `X-Forwarded-For`, and `grep -rn "client IP\|X-Forwarded-For" docs tasks/BOARD.md` prints nothing. With a hosted web, 30 posts of the sign-up action from one machine make every other visitor's sign-in show `rateLimited`. **Fix direction:** no code change in T031. Record a durable follow-up (an M4 or hosting task, or a line in `docs/security/README.md`): forward the real client IP to Auth from a trusted hop and rate-limit the sign-up and sign-in actions per client IP at the web or edge. Optionally add a captcha before hosting. |  follow-up (Outcome draft) |
| S2 | note | `apps/web/src/auth/actions.ts:126-145` (U2) | The taken-email message is an enumeration oracle, accepted by the owner (Open question 3). I confirmed it adds nothing beyond Auth's own `/auth/v1/signup` answer (422 `user_already_exists`, Kong does not gate it, F7) and that sign-in did not change. When confirmations are turned on, Auth returns an obfuscated user instead, so `emailTaken` becomes unreachable and the no-session branch gives `signUpGeneric`. Before hosting, recheck whether Kong or the edge should gate `/auth/v1/signup` directly: until it does, hiding the message in the web would not help. | `POST /sign-up` (action) with a taken email gives `{"error":"emailTaken"}`, as Auth does. |  accepted (owner, Open question 3); hosting check in follow-up |
| S3 | note | `@supabase/ssr` PKCE storage (Decision 2, C4) | The leftover verifier cookies are acceptable. They hold a random verifier, are `HttpOnly`, and are worthless without an emailed code, and local Auth sends none. Two facts extend the build log. First, each **successful** sign-up adds another `-flow-<id>-code-verifier` cookie: after A then B in one jar there were two. The library caps them at 5 (`PKCE_MAX_CONCURRENT_FLOWS`), so cookie growth is bounded. Second, the legacy `-code-verifier` cookie is rewritten with a fresh 400-day value on every failed attempt. auth-js `signOut` calls `removeAllPKCEVerifiers`, so the client path of sign-out clears them; only T028's no-config fallback regex skips them. For T029: auth-js only reads the legacy key when an exchange has no flow id, so a stale verifier cannot be used against a flow that carries its id. Keep the flow id on T029's redirect URL. | The A-then-B jar above lists two `-flow-…-code-verifier` cookies, plus `-flows-` and the legacy one. |  accepted |
| S4 | note | Next server-action CSRF check | Unchanged from T028 note 6, now covering three actions. A request with no `Origin` runs the action (a non-browser client, so not CSRF). Next trusts `x-forwarded-host` (`next start` sets it from `Host`). At hosting, the edge proxy must overwrite `x-forwarded-host` and never pass a client's value through. | Shown above: foreign and `null` Origin refused. |  follow-up note for hosting (Outcome draft) |

Verdict: **ready**. 0 blockers, 0 majors, 1 minor (S1: track the shared Auth rate-limit bucket durably; no T031 code
change), 3 notes.

### UI/UX — `ux-reviewer`

Reviewed at 3d289cc: `next start` on 127.0.0.1:3034 from the existing build (built 17:11, after the last
code commit), built-in browser at 390 and 1280 px, `he` and `en`. No `.env` was loaded, so Auth was not
reachable; the empty-email, 7-character-password and keyboard paths ran in the page. The taken-email,
unavailable and pending states were judged from code and tests (the verifier screenshots them). Palette,
fonts and the shared `button`/`input`/`label` are T063 and are not findings here.

Checked and fine: `lang`/`dir` (`he`/`rtl`, `en`/`ltr`); email and password `dir="ltr"` with `text-align: start`;
no horizontal scroll at 390 (scrollWidth 390); inputs and buttons 44 px (the home page's two buttons too, 79 and
68 px wide, side by side, sign-in first at the start side); Tab order language switcher, email, password, submit,
sign-in link, each with a visible ring; `role="alert"` region present from load and filled on error; focus goes to
email on an email error and to password on a password error; `aria-invalid` and `aria-describedby` (hint id, plus
error id on a password error) correct; `?next=` kept on the cross link in `en`; locale keys in both files, ICU
`{min}` and `<link>` fine; token classes and logical classes only (grep clean).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | `src/components/auth-link.tsx:20` | The link's focus ring is `ring-2 ring-ring` with no offset; the design README says "2 px emerald outline, 2 px offset". The ring sits flush against the text and underline (it reads as a box hugging the word). Also `outline-none` removes the outline in forced-colours mode and the ring is a box-shadow, so in Windows high-contrast the focus is invisible (Tailwind's `outline-hidden` keeps a transparent outline for that mode). | `/sign-up` at 390 px: Tab four times to the link and zoom; computed `box-shadow` is `0 0 0 2px`, no offset. Windows high-contrast: no ring. |  fixed in e103f57 |
| U2 | minor | `src/components/auth-link.tsx:20`, `sign-up/page.tsx:34`, `sign-in/page.tsx` | The inline link is the only way to reach the other page and on a phone it is 16.5 px tall by about 53 px wide (the design asks for 44 px controls; the WCAG 2.5.8 inline-text exemption applies, so this is not a failure). A salon owner on a phone with a thumb can miss it. | `/sign-up` at 390 px: `getBoundingClientRect()` of the link gives height 16.5. Could add vertical padding (for example `py-2 -my-2`) or put the sentence in a taller row. |  fixed in e103f57 |
| U3 | minor | `src/components/sign-in-form.tsx:134-146` | One error line sits after the password field and its hint, for both fields. For an email error (empty, malformed, taken) the message appears below the password field, about 150 px from the email field it describes, with the password field and its hint between them; on a phone the person has to read down past an unrelated field. Focus and `aria-describedby` are right, so assistive tech is fine; the visual link is weak. | `/sign-up` at 390 px, submit empty: the message "צריך להזין אימייל." is under the password hint, the red border is on the email field above. |  deferred to T063 (form layout) |
| U4 | minor | `src/components/sign-in-form.tsx:134-146` | The reserved error line (`min-h-5`) plus two `gap-4` leaves about 56 px of empty space between the password hint and the button before any error. It looks like a missing element. A long error (rate-limited, unavailable) that wraps to two lines still shifts the button, so the reservation is not complete. | `/sign-up` at 390 px, fresh page: gap between "לפחות 8 תווים." and the button. With an error that wraps at 320 px, the button moves. |  deferred to T063 (form layout) |
| U5 | note | `src/components/sign-in-form.tsx:92-96`, `messages/*.json` | After a too-short password the hint ("לפחות 8 תווים.") and the error ("הסיסמה צריכה להכיל לפחות 8 תווים.") say the same thing one under the other. Not wrong, but the page repeats itself. Wording is the owner's call. | Submit a 7-character password. |  accepted (owner-approved copy) |
| U6 | note | `sign-in-form.tsx:117-125` | After a non-field error (unavailable, rate-limited, generic) focus moves to the password field, which is empty, although no field is at fault; the email is kept. Acceptable (the person retypes the password), but a screen-reader user hears the alert and then lands in a field that is not described by it. | Needs the Auth call to fail (the tests cover the focus); not shown in the pane. |  deferred to T063 |
| U7 | note | for T063 | Page is light with the V1 dark palette not applied, the h1 is `font-semibold` (design: 500, never bold, 26 px), no 12 px card/panel around the form and no `--accent`/`--primary-hover` use. All are T063 items, listed so the owner knows what the restyle must cover for the auth pages. | `/sign-up` at 1280 px: the form is a bare column at the start edge of a wide empty page. |  T063 |

Hebrew copy: no defect found (keys exist in both locales, the {min} and `<link>` markup render, sentence order
reads right in RTL with the link inside the sentence). Owner's note only: the link text "התחברות" in "כבר יש לכם חשבון?
התחברות" is a noun where a verb ("להתחבר") would be a call to action; the owner approved the draft, so this is not a
requirement.

Verdict: ready — no blocker or major; U1 to U4 are minor polish and may be taken in T063 if the owner prefers.

### QA — `qa-reviewer`

Reviewed at 3d289cc. `pnpm --filter web test` (Node 24): 26 files, 660 passed, the same count as the
build log. New test files are collected by `include: src/**/*.test.{ts,tsx}` (the home page test and the
sign-up page test are among the 26). I did not run `make verify` or touch the stack.

What I checked and found sound:
- **Mutations, each applied once and reverted (tree clean, `git status` shows only this task file).** Every
  one went red except the two listed below. Length `<` to `<=` (5 fail); drop `email_exists` (2); drop the
  `weak_password` case (6); drop the 429-status line (2); drop `email_address_invalid` (2); drop the no-session
  check (1); stop trimming the email (4); log the email next to the error name (7); pass `options` to `signUp`
  (5); run the length check before the empty-password check (3); drop the log line (9); drop `authKnownDown()`
  (1); wire `SignUpForm` to `signInAction` (2); drop `minLength` (2); untie the hint from `aria-describedby` (6);
  remove `noValidate` (4); drop `{min}` from the error text (4); sign-in pending text on sign-up (2); raw `next`
  on the page (14); sign-up page links to itself (14); the link always carries `next` (24) or never (4);
  `MIN_PASSWORD_LENGTH = 9` (12); home button loses `variant: "outline"` (2). The builder's six-row table is
  consistent with what I saw.
- **Call count 0 is really asserted**: the 7-character and input-check cases assert `ssr.signUp` not called and
  also `ssr.createServerClient` not called; the real-library 7-character test asserts `fetch` got no call and
  `set` was never called. The 8-character boundary, `" 1234567"`, `"1234567 "`, 8 spaces and 4 emoji
  (UTF-16 units) are all asserted to reach Auth, so an off-by-one or a trim goes red.
- **Real-library test covers the cookie writes and the bodies**: success names are the session cookie plus
  exactly three verifier names, every write is `httpOnly`, `sameSite: "lax"`, `path: "/"`, the first session
  chunk starts `base64-`; 422 `user_already_exists`, `email_exists`, `weak_password` (with and without
  `reasons`), `email_address_invalid`, 429, `signup_disabled` and a 503 each give the right key, with only
  verifier names written and the leftover legacy cookie pinned by name. The posted body is checked (no
  `options`, empty `data`).
- **Logs**: the mapping logs only `describeAuthError`; the tests check a log line shape by regex, and that a
  thrown `Error` whose message holds the email and the password leaves neither in `console.error`.
- **T028's tests are unchanged**: the only removed lines in test files are import lines and the `vi.mock`
  factory in `pending-and-wiring.test.tsx` (one entry added); one pure addition to the T028 "success" test
  (`signUp` not called). Sign-in's 6-character test and `weak_password` to `generic` still exist, the latter
  also against the real library.
- **Copy**: the twelve strings in both catalogues equal the owner-approved table.
- **Shared-stack safety and reliability**: all unit tests, no database, no sleeps, no wall-clock reliance beyond
  `now()` for JWT expiry (an hour of margin), `fetch` stubbed, no real provider calls.
- Criteria 7 (Origin) and 8 (wrong user) are real-stack only. That is the right layer (they test Next's
  server-action origin check and the cookie jar); the build log has the output. Criterion 11's screenshots are
  not in `tasks/evidence/T031/` (build log says the verifier takes them).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `src/components/sign-in-form.tsx:117-125` (no test) | The brief and criterion 11 say focus goes back to the field at fault after an error. The `useEffect` that does it has no test: the form tests use `renderToStaticMarkup`, which never runs effects, and the build log's evidence is a manual browser-pane check. Both focus mutations survive all 660 tests. | Delete the line `if (state.error) (problems.email ? emailRef : passwordRef).current?.focus();`, or change it to always focus the password. `pnpm --filter web test` stays green. Fix: move the choice into a pure helper (error key to `"email"`, `"password"`) and unit-test it, or add a jsdom component test; or record the manual check in the Verification section. |  fixed in 08a0a58 |
| Q2 | minor | `src/auth/actions.test.ts:419-476` (the "writes no cookie" assertions) | `cookieSet()` and `store.current.set` are asserted not called, but `@supabase/ssr` is mocked here, so nothing could ever call them. The assertion cannot fail and reads as if it proves the brief's "no cookie on error". The real proof is in `real-library.test.ts` (refusal cases and the 7-character case), which is good, but the real-library file has no cookie assertion for the "Auth cannot be reached" case (`gives signUpUnavailable when Auth cannot be reached`) or for success with `session: null`. | Make `signUpAction` write a cookie on any error path through the stub: no unit test goes red. In the real-library file, remove the `removePKCEVerifier` handling for a fetch failure: the unreachable test stays green because it only checks the returned state. Fix: add the same "only verifier names, no session cookie" check to the unreachable case, and drop or rename the vacuous unit assertions. |  fixed in 1b35268 |
| Q3 | minor | `src/auth/password-rules.ts:9`, `src/auth/actions.test.ts:304` | The brief's own risk is that `MIN_PASSWORD_LENGTH` and `auth.minimum_password_length` drift. The test only says `toBe(8)`, a second copy of the number. Changing `supabase/config.jsonc` to 10 (or the constant to 10 with the test) leaves everything green; only a comment and a README line guard it. | Set `minimum_password_length` to 10 in `supabase/config.jsonc`: no web test fails. A one-line test that reads `../../supabase/config.jsonc` and compares (vitest runs in `apps/web`, so the path is `../../supabase/config.jsonc`) would close it. Optional; the brief accepts the comment as the guard. |  fixed in a9eb64f |
| Q4 | minor | `src/auth/actions.ts:156-157` (mapping, tests `actions.test.ts:~385`) | `case "over_request_rate_limit":` is not pinned by any test: every rate-limit test uses status 429, so the status line catches it. Removing the case leaves 660 green. Equivalent in practice (Auth always sends 429 for it), so it only matters if someone later removes the status fallback. | Delete the `case "over_request_rate_limit":` line: all tests pass. Add `new AuthApiError("x", 400, "over_request_rate_limit")` to the rate-limit table. |  fixed in 1b35268 |
| Q5 | minor | `src/auth/actions.test.ts` and `real-library.test.ts` (missing case) | Oversized password is not tested. Email has a 254 limit and a 255 case, but a very long password (for example 100 000 characters, or over bcrypt's 72 bytes, which Auth refuses) goes straight to Auth. The brief excludes a maximum length, but the unhappy path "oversized input" has no test that says what the user sees: an Auth answer for it would land on `signUpGeneric` or on `weakPassword` ("at least 8 characters", which would be wrong text). | Post a 100 000-character password to the real stack and read the screen; no test pins it. Suggested: one real-library test with a 422 `weak_password` whose `reasons` is empty is already there; add the observed Auth answer for a 73-byte password to the build log, or note it as accepted. |  fixed in 4a58aba |
| Q6 | note | `src/messages.test.ts:85-125` | The test checks the twelve keys exist and that `{min}` and `<link>` appear, but not the approved text. A typo in the Hebrew would survive. I compared the strings by hand against the owner's table: all match. | Change `יצירת חשבון` to any other text in `he.json`: the suite stays green (page tests read the same catalogue, so they agree with the edit). |  accepted |
| Q7 | note | `src/auth/real-library.test.ts:`refusals` block | The refusal test pins that the legacy `sb-127-auth-token-code-verifier` is left behind (`notCleared` equals that one name). That is intended (build log Decision 2) and will go red on a `@supabase/ssr` upgrade that cleans it up; the message in the test says so. Mentioned only so a future red there is read as "update the pin", not as a regression. | Upgrade `@supabase/ssr` past the version that clears all three names. |  accepted (intended tripwire on upgrade) |
| Q8 | note | `src/auth/actions.test.ts` (log checks) | Only `console.error` is spied. A change that logged the email through `console.warn`, `console.info` or `console.log` would not be seen. The code has no such call today. | Add `console.log(email)` to `signUpAction`: no test fails. |  accepted |

Verdict: ready — no blocker or major. Q1 to Q5 are minor and may be taken or accepted; none leaves a
guard from the brief's "would it fail" list unprotected (every item in that list went red when I broke it).

---

## Verification — written by `verifier`

Run on commit `6ef967a`, Node 24.22.3, shared stack already up (`make status` ended `STACK: up`; no container
was started, stopped or restarted). Real stack: API `127.0.0.1:8035`, web `next start` on `127.0.0.1:3035`
with `API_BASE_URL=http://127.0.0.1:8035`, a second web on `3036` with `SUPABASE_URL=http://127.0.0.1:1`.
The worktree had no `.env`; I used a temporary copy of the root one without `ANTHROPIC_API_KEY` (never
printed) and removed it afterwards. Test users `t031-ver-v1-*@example.com`, made by the sign-up itself.
Browser-driven shots: headless Google Chrome driven over the DevTools protocol with
`Emulation.setDeviceMetricsOverride` (width 390 with `mobile: true`, and 1280), not the browser pane, because
the pane's screenshots cannot be saved to a file. Form posts for the non-screenshot checks are plain `curl`
(the no-JavaScript form post) plus one real client-format Server Action post.

**Verdict: 13 of 13 criteria pass, plus the fix-pass too-long password. 0 failed, 0 unverified.
Findings: two notes, no blocker.**

### AC13 `make verify`

```
$ make verify        (log: scratchpad/verify.log; lines below are `grep -nE` of it)
2:== doctor ==
14:== lint ==
16:All checks passed!
24:== typecheck ==
38:== imports ==
67:== test ==
116:================== 745 passed, 1 warning in 61.95s (0:01:01) ===================
128:packages/api-contracts test:  Test Files  1 passed (1)
129:packages/api-contracts test:       Tests  5 passed (5)
135:packages/ui test:  Test Files  3 passed (3)
136:packages/ui test:       Tests  12 passed (12)
146:apps/web test:  Test Files  28 passed (28)
147:apps/web test:       Tests  699 passed (699)
156:== secrets ==
162:== integration ==
197:============= 428 passed, 1 skipped, 1 warning in 72.35s (0:01:12) =============
199:== tenant-isolation ==
219:======================= 107 passed, 1 warning in 19.64s ========================
225:== LLM replay ==
226:SKIP LLM replay - not implemented yet, delivered by T104
228:== build ==
264:RESULT: pass
```

`contract-check` printed `contract-check: in sync (openapi.json, src/schema.ts)`. The build route list has
`ƒ /[locale]/sign-up`. Only LLM replay is `SKIP`. Same counts as the builder's run: PASS.

### AC1 U1, success (real stack, fresh jar each)

```
$ POST form at /sign-up, email t031-ver-v1-a@example.com, 13-char password
HTTP/1.1 303 See Other
Location: /account
$ curl -b jar /account   ->  <html lang="he" dir="rtl">, email t031-ver-v1-a@example.com, id f788077a-b266-401d-97a2-7319004a90f6
$ select id,email from auth.users where email='t031-ver-v1-a@example.com'
f788077a-b266-401d-97a2-7319004a90f6|t031-ver-v1-a@example.com
$ POST form at /en/sign-up, t031-ver-v1-b@example.com
Location: /en/account
$ curl -b jar /en/account -> <html lang="en" dir="ltr">, id 4d229559-fa7d-418b-bb7b-2e98f54920f2
$ select ...: 4d229559-fa7d-418b-bb7b-2e98f54920f2|t031-ver-v1-b@example.com
```

Unit: `src/auth/actions.test.ts > signUpAction: success > signs up once with the trimmed email and the untrimmed
password and no options, then redirects` passed (full web run: 699 passed). PASS.

### AC2 session cookie

```
Set-Cookie: sb-127-auth-token-flow-aca1bf55...-code-verifier=<val>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
Set-Cookie: sb-127-auth-token-flows-code-verifier=<val>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
Set-Cookie: sb-127-auth-token-code-verifier=<val>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
Set-Cookie: sb-127-auth-token=<val>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
$ grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src ; echo grep-exit=$?
grep-exit=1            (no output)
```

All four have `HttpOnly`, `Path=/`, `SameSite=lax` (lowercase, same attribute as the brief's `Lax`: build log
Decision 4). Unit: `real-library.test.ts > sign-up with the real library > signs up and writes the session
cookie and only the PKCE verifier cookies, all HttpOnly, SameSite=Lax, Path=/` passed. PASS.

### AC3 `next`

Real stack, a fresh sign-up at each locale, `?next=<value>`, the `Location` header:

```
next=/account            /sign-up -> /account          /en/sign-up -> /en/account
next=/a/b                /sign-up -> /a/b              /en/sign-up -> /en/a/b
next=//evil.example      /sign-up -> /account          /en/sign-up -> /en/account
next=https://evil.example         -> /account                      -> /en/account
next=/.//evil.example             -> /account                      -> /en/account
next=/%2F%2Fevil.example          -> /account                      -> /en/account
next=/\evil.example (re-run with printf; the first run's echo had eaten the backslash)
                                  -> /account                      -> /en/account
next=javascript:alert(1)          -> /account                      -> /en/account
```

Unit: `actions.test.ts > signUpAction: success > sends "<value>" to the account page in both languages` for
`//evil.example`, `https://evil.example`, `/%2F%2Fevil.example`, `/\\evil.example`, `/.//evil.example`: passed.
PASS.

### AC4 U2, email taken

```
$ sign up again as t031-ver-v1-a@example.com at /sign-up
HTTP 200
Set-Cookie: sb-127-auth-token-flow-97809f...-code-verifier=; Max-Age=0 ...
Set-Cookie: sb-127-auth-token-flows-code-verifier=; Max-Age=0 ...
Set-Cookie: sb-127-auth-token-code-verifier=<val>; Max-Age=34560000; HttpOnly   (legacy verifier, build log Decision 2)
ALERT: כבר קיים חשבון עם האימייל הזה.
  email input: value="t031-ver-v1-a@example.com";  password input has no value attribute;
  jar has no sb-127-auth-token session cookie (grep -c 0);  sign-in link href="/sign-in"
$ same at /en/sign-up
ALERT: An account with this email already exists.      sign-in link href="/en/sign-in"
```

The code local Auth returns (build log, direct `POST /auth/v1/signup`): 422 `user_already_exists`. Unit:
`maps user_already_exists to emailTaken` and `maps email_exists to emailTaken` passed. Screenshots:
`signup-he-390-email-taken.png` and the other three. PASS.

### AC5 U3, short or weak password

```
$ 7 chars '1234567' at /sign-up       ALERT: הסיסמה צריכה להכיל לפחות 8 תווים.   select count(*) ... = 0
$ 7 chars '1234567' at /en/sign-up    ALERT: Your password must be at least 8 characters.   count = 0
$ 8 chars '12345678' at /sign-up      Location: /account
$ ' 1234567' at /en/sign-up           Location: /en/account   (the space counts)
```

Unit (names from `vitest --reporter=verbose`): `refuses "1234567" (under 8) with no Auth call`; `sends "12345678" (8
characters, spaces count) to Auth`; `sends " 1234567" ...`; `maps a weak_password API error to weakPassword`;
`real-library.test.ts > a weak password (422 weak_password with reasons) / (without reasons)`; `sends a
7-character password nowhere`. Component: hint with 8 and `aria-describedby` and `minLength="8"` /
`autocomplete="new-password"` are asserted in `auth-screens.test.tsx` (passed in the 699); in the shot
`signup-en-1280-short-password.png` the hint "At least 8 characters." is visible under the field. PASS.

### AC6 U4, same checks as sign-in

Unit: the whole table is covered by `actions.test.ts` and `real-library.test.ts` (passed in the 699). Real
stack: unavailable.

```
$ web on :3036 (SUPABASE_URL=http://127.0.0.1:1), sign-up post at /sign-up
ALERT: ההרשמה לא זמינה כרגע. נסו שוב בעוד רגע.     total time 0.107 s (curl, whole script incl. page fetch)
web2.log: [web] sign-up failed: AuthRetryableFetchError code=- status=0
$ grep -c -E 'example\.com|passw0rd|spaced' web1.log web2.log api.log   -> 0, 0, 0   (no email or password in any log)
```

Same in `en` in the shots. PASS (under 5 s by a wide margin; logs hold no email or password).

### AC7 another origin

```
$ no-JS form post, Origin: http://evil.example   HTTP 500, no Set-Cookie, select count(*) for t031-ver-v1-evil@... = 0
$ same post, Origin: http://127.0.0.1:3035        Location: /account, count(*) = 1
$ client-format Server Action post (Next-Action: 60ab1a3e..., id read from the page's JS chunk; body fields
  _1_email, _1_password, _1_locale, _1_next, and 0=[{...},"$K1"], the shape I captured from a real browser submit)
  Origin: http://evil.example   HTTP/1.1 500, no Set-Cookie, count(*) for t031-ver-v1-evil2@... = 0
  Origin: http://127.0.0.1:3035 HTTP/1.1 200, x-action-redirect: /account;push, 4 Set-Cookie, user created (t031-ver-v1-good2)
```

(My first two attempts at the client format used the wrong field prefix and order and answered
`emailRequired`; that was my script, not the app.) PASS.

### AC8 wrong user

```
$ jar signed in as A (t031-ver-v1-a, id f788077a-...): page shows only t031-ver-v1-a@example.com
$ sign up B (t031-ver-v1-wrongB) in the same jar: Location: /account
$ curl -b jar /account: emails t031-ver-v1-wrongb@example.com, ids d024fe61-728d-4869-a815-936ff7b8ed64, A's id present: 0
$ select ...: d024fe61-728d-4869-a815-936ff7b8ed64|t031-ver-v1-wrongb@example.com
```

PASS.

### AC9 sign-in unchanged

```
$ sign-in with the sign-up's account (t031-ver-v1-a, correct password): 303 -> /account
$ sign-in with 6-char password 'abcdef': HTTP 200, ALERT: האימייל או הסיסמה לא נכונים.   (reached Auth, no input refusal)
$ git diff main...HEAD on the four T028 test files, removed lines only:
-import { AuthApiError, AuthRetryableFetchError, AuthUnknownError } from "@supabase/supabase-js";   (and 6 other import/vi.mock lines)
```

The removed lines are the import lines and the one `vi.mock` factory, no test body. Unit: `real-library.test.ts >
sign-in still sends weak_password to the generic message`; the sign-in 100-byte case and T028's tests passed in
the 699. PASS.

### AC10 U5, links

Real stack, `href`s on the page (the language switcher's link also appears and is not counted):

```
/            href="/sign-in" href="/sign-up"        /en   href="/en/sign-in" href="/en/sign-up"
/sign-in     href="/sign-up"                        /en/sign-in   href="/en/sign-up"
/sign-up     href="/sign-in"                        /en/sign-up   href="/en/sign-in"
/sign-in?next=/a/b      -> href="/sign-up?next=%2Fa%2Fb"
/en/sign-up?next=/a/b   -> href="/en/sign-in?next=%2Fa%2Fb"
/sign-in?next=//evil.example       -> cross link href="/sign-up"   (no next)
/en/sign-up?next=https://evil.example -> cross link href="/en/sign-in" (no next)
```

Component/page tests: `sign-in page > the link to sign-up in he/en > carries no next for "//evil.example"` and
the two siblings, the same for the sign-up page, and the home page test: passed. The shots show the links on the
screen (`signup-he-390-email-taken.png`, `signin-he-390-sign-up-link.png`, `home-he-390.png`). PASS.

### AC11 U6, `ui`

All state shots below are 390 and 1280 px, `he` and `en`; every one reports `scrollWidth == clientWidth`
(no horizontal scroll), `dir="rtl" lang="he"` or `dir="ltr" lang="en"`, and the alert text in the `role="alert"`
node (printed by the script):

```
signup-he-390-email-taken   he/rtl alert "כבר קיים חשבון עם האימייל הזה."   sw=390 cw=390
signup-en-1280-unavailable  en/ltr alert "Sign-up is unavailable right now. Try again in a moment."  sw=1280 cw=1280
... 24 lines, one per file; every he line rtl/he, every en line ltr/en, sw == cw in all 24.
```

Screens looked at (read back as images): empty, email taken (email field ringed red, password empty, hint
visible, error, sign-in link under the form), short password (focus on the password field), too long,
unavailable, pending, home, sign-in, focus ring. Visible labels on both fields; the hint "לפחות 8 תווים." is
shown before any error (`signup-*-empty.png`). The email stays left-to-right inside the Hebrew page. Tab order,
measured with real Tab key events: `A:/en/sign-up (language switcher), email, password, BUTTON, A:/sign-in`: email,
password, submit, then the sign-in link, with a visible ring (`signup-he-390-focus-ring-sign-in-link.png`,
`signup-he-1280-focus-ring-sign-in-link.png`). Pending was caught by delaying the page's `fetch` by 8 s: fields
disabled, button text "יוצרים חשבון…" greyed (`signup-he-390-pending.png`, `signup-en-1280-pending.png`); that
run sent nothing to Auth (0 users). Home page with both buttons in `he` at both widths: `home-he-390.png`,
`home-he-1280.png`. PASS.

Screenshots in `tasks/evidence/T031/` (31 PNG, 732 KB):
- `signup-{he,en}-{390,1280}-{empty,email-taken,short-password,password-too-long,field-error-empty-email,unavailable}.png` (24)
- `signup-he-390-pending.png`, `signup-en-1280-pending.png`
- `signup-he-390-focus-ring-sign-in-link.png`, `signup-he-1280-focus-ring-sign-in-link.png`
- `home-he-390.png`, `home-he-1280.png`, `signin-he-390-sign-up-link.png`

### AC12 copy

`make verify` ran `messages.test.ts`, the hard-coded-string lint rule and the physical-class test: pass. I also
compared all 12 approved keys plus `AuthErrors.passwordTooLong` in `he.json` and `en.json` against the Owner
approval tables, character for character (printed with a script): all 13 match, and no "pending owner" marker
is left. PASS.

### Fix pass: too-long password (`AuthErrors.passwordTooLong`, `MAX_PASSWORD_BYTES = 72`)

Real stack, both locales, jar fresh each; "users" is `select count(*)` of that email, "cookie" counts `sb-127`
lines in the jar:

```
72 ASCII ('a' x 72)          /sign-up -> /account       /en/sign-up -> /en/account      user created, 4 cookies
36 Hebrew letters (72 bytes) /sign-up -> /account       /en/sign-up -> /en/account      user created, 4 cookies
73 ASCII                     he: ALERT הסיסמה ארוכה מדי. נסו סיסמה קצרה יותר.   en: ALERT Your password is too long. Try a shorter one.   users 0, cookies 0
37 Hebrew letters (74 bytes) same two alerts, users 0, cookies 0
36 Hebrew + 1 ASCII (73 B)   same two alerts, users 0, cookies 0
```

(The test emails with `A`/`H` in them are lowercased by Auth; I checked with `select email ... like
't031-ver-v1-long%'`: the four created are `longa72*` and `longh36*` for both locales, none for 73/37.)
Unit: `refuses 73 ASCII characters with no Auth call`, `refuses 37 Hebrew letters (74 bytes) with no Auth call`,
`sends 72 ASCII characters to Auth`, `sends 36 Hebrew letters (72 bytes, a letter counts 2) to Auth`, `counts
bytes, not characters ...`, `maps Auth's own too-long answer ... to passwordTooLong`, `does not take a too-long
message under another code for passwordTooLong`, `real-library ... a password over 72 bytes (400
validation_failed)`, `focus ... passwordTooLong puts focus on the password field`: all passed. Shots:
`signup-*-password-too-long.png`. PASS.

### Two things the brief did not list

1. **Same email in other case, `T031-VER-V1-A@Example.COM`** at `/en/sign-up`: HTTP 200, "An account with this
   email already exists." No second user. Good.
2. **Padded email and padded password.** Email `  t031-ver-v1-padded@example.com  `: signed up, row is
   `t031-ver-v1-padded@example.com` (trimmed). Password `  spaced pw  ` (leading and trailing spaces): sign-up
   303 to `/en/account`, then sign-in with the same padded string 303 to `/en/account`, so the untrimmed password is
   kept consistently on both sides.

### Notes (not failures)

- N1: the language switcher on a sign-in or sign-up page keeps a hostile `next` in its own href
  (`/sign-in?next=//evil.example` has a switcher `href="/en/sign-in?next=%2F%2Fevil.example"`). This is the
  switcher, not T031's cross link; the receiving page re-checks `next` with `safeNextPath`, so it lands on
  `/account`. I did not compare it with `main`; it looks like T028 behaviour. Not in T031's criteria.
- N2: after a taken-email error the legacy `sb-127-auth-token-code-verifier` cookie (random, HttpOnly, 400 days)
  stays, as the build log's Decision 2 says; no session cookie is set. Accepted in the brief's Risks.

### Cleanup

```
$ kill listeners on 8035, 3035, 3036; Chrome (user-data dir t031chrome-*) killed
$ lsof -nP -iTCP:8035 -iTCP:3035 -iTCP:3036 -iTCP:9335 -sTCP:LISTEN | wc -l      -> 0
$ select count(*) from auth.users where email like 't031-%'        (before delete)  -> 31
$ delete from auth.users where email like 't031-ver-%'             -> DELETE 31
$ select count(*) from auth.users where email like 't031-%'        (after)          -> 0
```

The temporary `.env` in the worktree was removed. `git status` showed only `tasks/evidence/T031/` before this
section was written.

Definition-of-done lines not met: none that the verifier owns. Lines still open by design and not mine:
"Pull request merged with green CI" and the Outcome section (the orchestrator's, after the merge). `ui`: "Matches
its screen in docs/design" is met by the task file stating that no design exists for sign-up (Brief, Owner
approval); the dark palette and fonts are row T063. "Every blocker or major closed": the Review section lists
no blocker or major, and the minor findings are fixed or accepted as marked there. "Docs the change made untrue":
`apps/web/README.md` was updated in the diff.

---

## Outcome — written by the orchestrator

Draft by the T031 task session. The orchestrator owns merging, `tasks/BOARD.md` and `HANDOFF.md`;
these are proposed lines for it.

- Merged as: 270e3c4 (squash), 2026-11-29, https://github.com/giladmeidan/ai_recepcionist/pull/49
- Pull request #49. Orchestrator check: merged `origin/main` in (848c5f2, brings T023's gate); `make verify` on the
  laptop (Node 24, `CI` unset) ended `RESULT: pass` with only `SKIP LLM replay`; CI `verify` green on 848c5f2,
  https://github.com/giladmeidan/ai_recepcionist/actions/runs/46280210412. Read two screenshots
  (`signup-he-390-password-too-long`, `signup-he-1280-empty`): RTL, approved copy, light palette until T063.
- Board, as done by the orchestrator: T031 `done`; S1/S2/S4 became row T065 (hardening, before hosting);
  the layout notes went to T063, the PKCE cookies to T029, N1 to T038; the reference line went to
  `docs/references/supabase-local.md`. The noun-vs-verb link wording note was passed to the owner.
- Follow-up tasks created: none on the board (proposed below).
- Docs, rules or skills changed because of what we learned: none in this pull request (proposed
  doc line below).
- `packages/ui` / `globals.css` edits for T063 to reconcile: **none**. T031 uses existing token
  classes only (`text-primary`, `ring-ring`, `ring-offset-background`, `text-muted-foreground`,
  `buttonVariants({ variant: "outline" })`); no token was added.
- `main` was merged in once, by orchestrator-approved exception (5fdb930, docs-only #45 design
  sync).

Proposed board row change:
- T031 → `done`: "sign-up at `/sign-up` and `/en/sign-up`, signed in at once; taken-email,
  8-character minimum and 72-byte maximum messages; links between sign-in, sign-up and home".

Proposed follow-ups (new rows or additions to open rows):
- **Rate limit per client (S1, `security`, before hosting / M4):** the web calls Auth from its
  own address and forwards no client IP, so Auth's 30 sign-ins and sign-ups per 5 minutes per IP
  is one global bucket: one client can lock every owner out of sign-up and sign-in for 5 minutes,
  repeatedly, and create accounts with no captcha. Forward the real client IP to Auth (trusted
  proxy header), limit sign-up and sign-in per client, consider a captcha. Also check whether the
  gateway (Kong) or the hosting proxy should guard `/auth/v1/signup` directly (S2), and that the
  hosting proxy overwrites `x-forwarded-host` (S4, as T028 note 6). Natural home: a pre-hosting
  security row; nothing on the board tracks this today.
- **To T063 (form layout, add to its row):** U3 the one error line sits below the password hint,
  far from the email field on an email error; U4 about 56 px of reserved empty space above the
  submit button; U6 after a non-field error (unavailable, rate-limited, generic) focus lands in
  the empty password field; U7 dark palette, 500-weight 26 px title, card/panel.
- **To T029 (password recovery, add to its row):** the PKCE verifier cookies `@supabase/ssr`
  leaves (three after a successful sign-up, the legacy one refreshed after a failed attempt; C4,
  S3, N2) — keep the flow id on the redirect URL; remove leftovers if T029 touches that code.
- **To T013 or T038 (verifier note N1):** the language-switch link keeps a hostile `?next=` in its
  own href (the next page re-checks it and lands on `/account`; T028 behaviour, not a redirect).
  Decide whether the switcher should carry only a safe `next`.
- **Owner copy note (ux-reviewer, optional):** the link text "התחברות"/"הרשמה" is a noun; a verb
  ("התחברו"/"הירשמו") reads more as a call to action. The owner approved the nouns; raise only if
  the owner wants to revisit.

Proposed `HANDOFF.md` line:
- "T031 done: an owner can sign up in Hebrew or English at `/sign-up` and lands signed in on the
  account page; next on the exit path is T046. Open from T031: per-client Auth rate limit before
  hosting (proposed row)."

Proposed `docs/references/supabase-local.md` line (owned outside this task):
- "`signUp` through `@supabase/ssr` (PKCE forced) leaves three `-code-verifier` cookies after a
  successful sign-up and refreshes the legacy one after a failed attempt. Local Auth answers a
  taken email with 422 `user_already_exists` ("User already registered"), a short password with
  422 `weak_password` (`reasons: ["length"]`), and a password over 72 bytes with 400
  `validation_failed` ("Password cannot be longer than 72 characters"); it fills
  `raw_user_meta_data` with `email`, `email_verified`, `sub`, `phone_verified` on its own."
