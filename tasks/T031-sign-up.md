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
  `signUp` stub. T028's tests were not changed except that the `vi.mock` factory in `pending-and-wiring` also lists
  `signUpAction` (the old tests pass without it).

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

### `make verify` output

Run on `caa648f` (the stack was up; the worktree had the temporary `.env` described above):

```
== doctor ==  ... ok
== lint ==  ruff: All checks passed!, eslint and prettier clean
== typecheck ==  ok
== imports ==  ok
== test ==  python 745 passed, 1 warning
            packages/api-contracts 5 passed; packages/ui 12 passed; apps/web 26 files, 660 passed
== secrets ==  ok
== integration ==  428 passed, 1 skipped, 1 warning
== tenant-isolation ==  107 passed, 1 warning
== contract-check ==  ok
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build: /[locale]/sign-up is in the route list
RESULT: pass
```

(The full log is in my scratchpad: `.../scratchpad/verify.log`.) Only the LLM-replay stage is `SKIP`.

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

Proposed lines (planner's draft, for the orchestrator to use or drop):
- Board row T031 → `done`, with: "sign-up at `/sign-up` and `/en/sign-up`, signed in at once;
  taken-email and 8-character messages; links between sign-in, sign-up and home".
- `HANDOFF.md`: "T031 done: an owner can sign up in Hebrew or English; next on the exit path is
  T046".
- `docs/references/supabase-local.md` (owned outside this task), one line: "`signUp` through
  `@supabase/ssr` (PKCE forced) leaves three `-code-verifier` cookies after a successful
  sign-up; local Auth answers a taken email with `<code seen in criterion 4>`".
- If the owner wants the verifier cookies removed, a small follow-up next to T029.
