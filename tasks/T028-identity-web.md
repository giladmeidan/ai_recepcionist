# T028 — Identity web: sign-in, sign-out, session refresh in the proxy, account page from `GET /v1/me`

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` `ui` |
| Depends on | T007 (done, `GET /v1/me` in `packages/api-contracts`), T004 (done) |
| Branch | `task/T028-identity-web` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row (sign-up, sign-in, sign-out, session refresh, account page) is about 600 lines of
code before tests (estimate below), against the limit of about 400 (workflow.md "Sizing and
slicing"). **This brief covers sign-in, sign-out, the session refresh, the server-side session
check and the account page.** Every requirement inherited from T015 and T018 is in it, because
they are all about the proxy and the session check. **Sign-up moves to a new row, proposed as
T031** ("Proposed split", at the end). T031 reuses this task's form, actions module and error
mapping, so it is small. If the orchestrator or the owner rejects the split, T031's draft criteria
(U1–U6) join this brief unchanged and the estimate becomes about 600 lines.

Until T031 merges, a test user for this task is made with one `curl` to local Auth (Test plan).

| Part | Code lines (estimate) |
|---|---|
| Server env, root-env allowlist | 40 |
| Supabase server client (server components and actions), cookie options | 40 |
| Proxy session refresh and cookie merge | 70 |
| Session check (`requireUser`), `next` path check | 60 |
| Sign-in and sign-out actions, Auth error mapping | 90 |
| Sign-in page and form, submit button | 90 |
| Account page, its loading state, `GET /v1/me` call | 90 |
| `Input` and `Label` in `packages/ui` | 40 |
| **Total (tests and message files not counted)** | **about 520** |

That is still above 400. The rest cannot be split further without leaving a half that cannot be
shown working: the session check needs a page to protect and a way to sign in. Tests add about
450 lines.

### Goal

An owner with an account can sign in with email and password in Hebrew (RTL) or English, land on
an account page that shows who the API says they are (`GET /v1/me`), and sign out. The session
stays fresh through the proxy, but the account page checks the session on the server, so a
missing, forged or expired session never reaches it. This serves the Phase 0 exit criterion "the
owner signs up, creates a business and sees the dashboard in Hebrew, right-to-left": T008's
create-business screen needs this sign-in and this session check, and T031 adds sign-up on top.

### In scope

- **Dependencies** in `apps/web/package.json`, pinned exactly: `@supabase/ssr` `0.12.7`
  (published 2026-09-08) and `@supabase/supabase-js` `2.119.2` (published 2026-11-19; its
  sub-packages `auth-js`, `postgrest-js`, `realtime-js`, `storage-js`, `functions-js` are pinned
  inside it to `2.119.2`, published the same day). `@supabase/ssr` 0.12.7 needs
  `@supabase/supabase-js` `^2.114.0` and `cookie` `^1.0.2`. Both are older than pnpm's release-age
  cooldown. The repo sets no cooldown of its own (`pnpm config list` shows no
  `minimumReleaseAge`), so pnpm 12's built-in default applies: 1440 minutes, non-strict
  (pnpm.io/settings/dependency-resolution, read 2026-11-28). Also `"@aibos/api-contracts":
  "workspace:*"`, types only (`import type`).
- **Server-only Supabase.** One helper builds a server client per request with `createServerClient`
  from `@supabase/ssr`, using the `getAll` and `setAll` cookie methods (the `get`/`set`/`remove`
  methods are deprecated in 0.12.7). Cookie options: `httpOnly: true`, `sameSite: "lax"`,
  `path: "/"` (the library defaults are `httpOnly: false`, `sameSite: "lax"`, `path: "/"`,
  `maxAge` 400 days; `cookieOptions` is merged over them). There is **no browser client**
  (`createBrowserClient`) and no `NEXT_PUBLIC_*` variable, so no Supabase value is put into the
  browser bundle and scripts in the page cannot read the session cookie. In server components
  `setAll` is wrapped in `try`/`catch` (cookies cannot be set there; the proxy does it).
- **Environment.** `ROOT_ENV_ALLOWLIST` in `src/config/root-env.ts` gains exactly
  `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `API_BASE_URL`. A small server-env module reads
  them at request time, never at build time:
  - `SUPABASE_URL` and `API_BASE_URL` must be bare `http`/`https` origins.
  - `API_BASE_URL` defaults to `http://127.0.0.1:8010` (the documented API port) when unset, so a
    `.env` made before this task still works.
  - A missing or invalid value is logged once, naming the variable and never the value.
- **Session refresh in `src/proxy.ts`**, after the malformed-path rewrite and the static-file early
  return, and **before** `intlProxy(request)`:
  1. Build the client over `request.cookies`. In `setAll`, write each cookie to `request.cookies`
     (which rewrites the request's `cookie` header) and remember it with the cache headers that
     `setAll` passes as its second argument.
  2. `await supabase.auth.getClaims()`. Catch every error: log it without any token or cookie
     value, and carry on. The proxy never redirects, rewrites or answers on the session's account.
  3. Call `intlProxy(request)`. next-intl copies the request headers into its rewrite and `next`
     responses, so the page rendered in this same request sees the refreshed cookies.
  4. Copy the remembered cookies (`response.cookies.set`) and the cache headers (`Cache-Control`,
     `Expires`, `Pragma`) onto whatever next-intl returned: rewrite (`/` to `/he`), `next`, or
     redirect (`/he/account` to `/account`).
  The order "refresh, then next-intl" is the design: see "Simpler options considered and
  rejected".
- **Server-side session check** (`requireUser`), used by every page and server action that acts
  for a signed-in user. It calls `getClaims()`, never `getSession()`, to decide. Outcomes:
  - No session, or a token that fails the check (bad signature, unknown key, `alg` `none` or
    HS256, garbage cookie, expired and not refreshable): redirect to the sign-in page of the same
    locale, with `next` set to the page's own fixed path (for example `/account`).
  - Auth unreachable (`AuthRetryableFetchError`, or an Auth 5xx): the page's localized error
    state, not a redirect, so an outage does not look like a sign-out.
  - Any other exception from `getClaims()` counts as "no session" (fail closed). In auth-js
    2.119.2, `getAlgorithm` throws a plain `Error` (not an `AuthError`) for an `alg` other than
    RS256 or ES256 when the `kid` matches a real key, and `getClaims()` rethrows it.
  - On success it returns the claims and the access token. The token is read with
    `getSession()` after `getClaims()` has passed, only to forward to the API, which checks it
    again. This is the one `getSession()` call in `apps/web/src`.
- **Sign-in** at `/[locale]/sign-in` (Hebrew `/sign-in`, English `/en/sign-in`), as a server
  action with `signInWithPassword`:
  - The form uses React's `useActionState`, so the typed email survives an error.
  - Fields: email (`type="email"`, `autocomplete="email"`, `dir="ltr"`) and password
    (`autocomplete="current-password"`, `dir="ltr"`). Both have labels and `required`.
  - The server checks the input again: email trimmed, non-empty, at most 254 characters, one `@`;
    password non-empty and never trimmed; a non-string form value is invalid.
  - **No minimum length at sign-in**, so an account made under the current 6-character rule can
    still sign in after the rule changes (Open question 1).
  - Errors are shown by Auth error code, in `he` and `en`:
    - `invalid_credentials` (and any code that would tell whether the email exists, such as
      `email_not_confirmed`): one message that never says which field is wrong.
    - `over_request_rate_limit`: try again later.
    - Retryable fetch error, or an Auth 5xx: Auth is unavailable.
    - Anything else: a generic failure.
  - The error is in a `role="alert"` region, and the form gets `aria-describedby`.
  - Pending state: the button is disabled and shows the pending label.
  - On success, redirect to `next` if it passes the path check below, else `/account`, in the
    form's locale.
- **`next` path check** (pure function): accepted only if it matches
  `^/(?!/)[A-Za-z0-9._~/-]*$` and contains no `..` segment. Anything else gives `/account`: `//x`,
  `/\x`, any scheme, `%`, query, fragment, control characters, empty.
- **Sign-out**: a server action from a button on the account page (POST only, no GET route).
  `signOut({ scope: "local" })`, then redirect to the sign-in page of the same locale. In auth-js
  2.119.2 `local` removes this browser's session before calling Auth, so sign-out works while
  Auth is down. The default `global` "returns an error and keeps the user signed in" when offline.
- **Account page** at `/[locale]/account`, plus its `loading.tsx`:
  - It calls `requireUser`, then `GET {API_BASE_URL}/v1/me` on the server with
    `Authorization: Bearer <access token>`, `cache: "no-store"` and an 8 s timeout. The response
    is typed by `paths["/v1/me"]["get"]` from `@aibos/api-contracts`; no hand-written response
    type.
  - It shows the email (in `<bdi dir="ltr">`) and the user id (in `dir="ltr"`). It shows a "no
    email" text when `email` is `null` (the contract allows it): that is the page's empty state.
  - It has the sign-out button.
  - API 401: redirect to sign-in with `next=/account`.
  - API 503, 500, any other status, a body that is not the contract's shape, a timeout or a
    refused connection: an inline localized error state with a link that reloads the page. The
    server log gets the status and the API's `error.code` and `request_id`, never the token.
- **Home page** (`(shell)/page.tsx`): one link to the sign-in page. The header stays as it is:
  the layout does not read cookies, so `/` and `/en` stay prerendered.
- `src/i18n/navigation.ts` exports next-intl's `redirect` too.
- `Input` and `Label` in `packages/ui`, written as shadcn/ui components with logical classes
  only. `Label` is a plain `<label>`, with no new dependency.
- Message keys in `messages/he.json` and `messages/en.json` (Open question 2), with the drafted
  Hebrew marked for the owner.
- Docs:
  - `apps/web/README.md`: the files table, the proxy steps, and how to try sign-in locally.
  - The root `README.md`, "Web app" section only: run the API and the web together.
  - `.env.example`: `API_BASE_URL`, and which keys the web reads.
  - `docs/references/web-i18n-rtl.md`: the Supabase SSR facts this brief checked, and the "Not
    verified" item about the proxy code sample.
  - Comments in `proxy.ts` and `root-env.ts` that still say "T007".

### Out of scope

- **Sign-up**: the page, the action, the `email_exists`/`user_already_exists` and `weak_password`
  messages, and the link between the two pages. Proposed as T031.
- **Password recovery**: T029.
- **Changing `supabase/config.jsonc`**, the minimum password length included (Open question 1),
  and any stack restart. This task touches nothing under `supabase/` or `scripts/`.
- Magic link, OAuth, phone, MFA, passkeys (T007 Q2: email and password only).
- Email confirmation (off locally, T007 Q6).
- A user profile table or a display name (T007 Q4).
- An auth-aware header (account link, sign-out in the header). It would make the layout read
  cookies and every page dynamic; T008 decides the dashboard's frame.
- Sending a signed-in user away from the sign-in page. With an API 401 it could loop between
  the two pages. A signed-in user who opens sign-in sees the form; signing in again replaces the
  session.
- A dashboard or business pages (T008); Playwright and screenshot baselines (T013).
- Forwarding the browser's IP address to Auth for its rate limit. Locally every sign-in comes
  from the web server's own address. Listed under Risks for M4.
- `Secure` cookies and HTTPS (Phase 5 hosting).
- Any change to `apps/api`, `packages/api-contracts`, `tests/`, `Makefile`, `scripts/`,
  `supabase/`.

### Acceptance criteria

Unit tests are vitest in `apps/web` unless the criterion says otherwise. "Real stack" checks run
against `make up`, the API on `127.0.0.1:8028` and `next start` on `127.0.0.1:3028`, with
`API_BASE_URL=http://127.0.0.1:8028`. These ports avoid parallel tasks' servers on 3000 and 8010.
Never stop a stack container: other worktrees share the stack.

**Inherited from T015 and T018**

1. **Refresh after the early returns (T015).** A request for `/x.png`, `/robots.txt`,
   `/en/x.json`, `/en/account/x.json`, `/%ZZ` or `/%00` that carries a session cookie creates no
   Supabase client, makes no Auth call and sets no cookie. A unit test of `src/proxy.ts` mocks
   `@supabase/ssr` with a stub that counts `createServerClient` and `getClaims` calls, and asserts
   0 calls and no `set-cookie` header. The same test asserts exactly one call for `/en/account`.
   Moving the refresh above the early returns makes the test fail.
2. **Safe to run twice (T015).** Running the proxy twice on the same request leaves one valid
   session and signs nobody out. Next runs the proxy twice for one-segment static-file paths
   (`apps/web/README.md`).
   - Unit test: the stub returns a near-expiry session that refreshes to a new one. Two proxy
     runs on two copies of the same request each give a response with the complete new cookie
     set. Neither response deletes or empties the auth cookie, and the second run adds no
     cookies.
   - Real stack, recorded in the Verification section: two parallel requests to `/en/account`
     with the same cookie, whose session has `expires_at` set in the past (the real refresh token
     is kept), both answer 200 with the account page. Each response's `set-cookie`, sent again,
     still opens `/en/account`. The test notes Auth's `refresh_token_reuse_interval` of 10 s
     (`supabase/config.jsonc`), which is what lets the second refresh with the same token
     succeed.
3. **Not the auth gate (T015).**
   - (a) The proxy makes no allow-or-deny decision. In a unit test where the stub's `getClaims`
     returns no session, an error, or throws, `/en/account` gets exactly next-intl's response
     (no redirect to sign-in, status not 500). `grep -nE "redirect|sign-in" apps/web/src/proxy*.ts`
     shows no auth redirect.
   - (b) `requireUser` decides without the proxy. A unit test calls it directly (mocked
     `next/headers` cookies, stubbed client) and asserts these outcomes:

     | Case | Outcome |
     |---|---|
     | No cookie | Redirect to `/en/sign-in?next=%2Faccount` (locale `en`) and `/sign-in?next=%2Faccount` (`he`) |
     | `getClaims` returns an `AuthError` | Same redirect |
     | `getClaims` throws a plain `Error` (`alg` none) | Same redirect |
     | `getClaims` returns `AuthRetryableFetchError` | Throws to the error state, no redirect |
     | Valid claims | Returns claims and token |

     Removing the call from the account page makes the page test fail.
   - (c) Real stack, with `curl -s -o /dev/null -w '%{http_code} %{redirect_url}'`: `/en/account`
     and `/account` redirect to the sign-in page of their locale in each of these cases:
     - no cookie;
     - a garbage `sb-127-auth-token` cookie;
     - a cookie whose access token is re-signed with a key of our own and the real `kid`;
     - a cookie whose access token has `alg` `none`;
     - a cookie whose access token is an HS256 token;
     - a cookie with an expired access token and a made-up refresh token.

     No case gives a 500.
   - (d) Every server action and route handler that acts for a signed-in user calls
     `requireUser`. This task adds no route handler (`find apps/web/src/app -name 'route.ts'`
     prints nothing). Sign-out needs no session and works without one.
4. **Decoded path (T018).**
   - `curl -sI http://127.0.0.1:3028/%65n/account` with no session redirects to
     `/en/sign-in?next=%2Faccount`, exactly like `/en/account`.
   - The proxy has no path-based branch for auth. A unit test feeds `/%65n/account` and
     `/en/account` to the proxy with the counting stub and gets the same result: one refresh,
     same response kind.
   - `grep -n "nextUrl.pathname" apps/web/src/proxy.ts` shows it used only to compute the
     malformed-path and static-file steps. Any later path-based branch must take next-intl's
     decoded path or the rewrite target; the comment in `proxy.ts` says so.

**Session and cookies**

5. **Cookies survive next-intl.** A unit test with the real next-intl middleware and a stub
   whose refresh calls `setAll` with two cookies and the three cache headers covers three paths:
   - `/` (rewrite to `/he`), `/en/account` (`next`) and `/he/account` (redirect to `/account`):
     each response carries both `set-cookie` values, and `cache-control`, `expires` and `pragma`
     equal to what the stub passed.
   - For `/` and `/en/account`: `x-middleware-request-cookie` holds the refreshed value, so the
     page in the same request sees the new session.
   - For all three: `x-middleware-request-x-next-intl-locale` is still set (the T004 and T015
     behaviour is kept).
6. **Cookie attributes.** Real stack, after a sign-in: every `set-cookie` for `sb-127-auth-token`
   (and its `.0`, `.1` chunks if any) has `HttpOnly`, `SameSite=Lax` and `Path=/`. The account
   page answers with `cache-control` containing `no-store`.
   `grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src` prints nothing.
7. **Refresh failure is harmless.** In a unit test, a stub `getClaims` that rejects, or returns
   `AuthRetryableFetchError`, gives next-intl's normal response with no cookie deleted. A
   captured log line holds neither the cookie value nor the token string.

**Sign-in, sign-out, account**

8. **Sign-in works, real stack.** A user made with the Auth API (Test plan) signs in at `/sign-in`
   (Hebrew) and at `/en/sign-in`. Each lands on the account page of its locale, which shows that
   user's email and id.
   - With `?next=/account`, the user lands on `/account`.
   - With `?next=//evil.example`, `?next=https://evil.example`, `?next=/%2F%2Fevil.example`,
     `?next=/\evil.example` or `?next=javascript:alert(1)`, the user lands on `/account`.
   - Unit tests of the path check cover these cases, plus empty, `..` and control characters.
9. **Sign-in errors** (unit tests of the action with a stubbed client, plus real stack where it
   can be reached):

   | Case | Result |
   |---|---|
   | Wrong password for a real email | The same message, in `he` and `en`, as an email that has no account (real stack: compare the two responses' visible text) |
   | Empty email, empty password, malformed email, a `File` in place of a string | A field message, and no Auth call (stub call count 0) |
   | `over_request_rate_limit` | The "too many attempts" message |
   | Auth unreachable | The "unavailable" message. Real stack: start the web with `SUPABASE_URL=http://127.0.0.1:1` (a real environment variable wins over `.env`) |
   | Any other code | The generic message |

   On every error:
   - the email is still in the field and the password field is empty;
   - the message is in a `role="alert"` region;
   - no cookie is set.

   A 6-character password is not refused by the web before Auth sees it.
10. **Sign-in is refused from another origin.** Real stack: the sign-in action posted with
    `Origin: http://evil.example` (and its real `Next-Action` id) sets no auth cookie and signs
    nobody in. With the page's own origin, the same request signs in. Next.js compares the
    `Origin` host with `x-forwarded-host` or `host` for server actions (Next docs, serverActions,
    read 2026-11-28).
11. **Sign-out.** Real stack: after sign-out the browser is on the sign-in page of the same locale,
    the response clears the auth cookies (`Max-Age=0` or an empty value), and `/en/account`
    redirects to sign-in again.
    - With Auth unreachable (`SUPABASE_URL=http://127.0.0.1:1` for the web process), sign-out
      still clears the cookies; a unit test asserts `scope: "local"`.
    - Sign-out is not reachable by GET: it exists only as a server action (no `route.ts`, no
      sign-out page), and a GET of `/en/account` or `/en/sign-in` with a valid cookie never
      answers with a `set-cookie` that clears it.
12. **Account page, wrong user and failures.** Real stack, two users A and B in two cookie jars:
    - each sees only their own email and id;
    - A's id never appears in B's page.
    - API stopped (nothing on 8028): the account page shows the localized error state with the
      reload link, status 200, no stack trace, and the server log names the failure without the
      token.
    - API answering 401: redirect to sign-in with `next=%2Faccount`. Unit test only, with a
      stubbed `fetch`: on the real stack, a token the web accepts is also accepted by the API.
    - A unit test also covers 503 `auth_unavailable`, 500 `internal_error`, a 200 with a body
      missing `id`, and a timeout: each gives the error state.
    - `email: null` gives the "no email" text.

**Configuration and build**

13. **Allowlist and secrets.**
    - `ROOT_ENV_ALLOWLIST` equals `["APP_ENV", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY",
      "API_BASE_URL"]`.
    - A test asserts that `SUPABASE_SECRET_KEY`, `DATABASE_URL`, `ANTHROPIC_API_KEY` and
      `JWT_SECRET` are not on it.
    - After `make build`: `grep -rl sb_secret_ apps/web/.next` prints nothing, and
      `grep -rl sb_publishable_ apps/web/.next/static` prints nothing.
14. **Missing configuration.**
    - `next build` passes with no `.env`: run it from a copy of the worktree, or with the file
      moved aside and put back, and show both outputs.
    - With `SUPABASE_URL` unset for the web process:
      - `/` and `/en` still render;
      - `/en/account` shows the error state;
      - sign-in shows the "unavailable" message;
      - the log names `SUPABASE_URL` once and prints no value.
    - Unit tests cover the server-env module: missing value, non-origin value
      (`http://x/path`, `ftp://x`) and the `API_BASE_URL` default.
15. **Pages, states and accessibility (`ui`).** Sign-in and account render under `[locale]`
    (layout keeps `dynamicParams = false`) in `he` (`dir="rtl"`) and `en` (`dir="ltr"`), at 390 px
    and 1280 px wide. Screenshots in the task file:
    - sign-in: empty, error, pending;
    - account: data, no email (if it can be reached; else the unit test), error, loading.
    Also:
    - Every field has a visible label.
    - Tab reaches email, password, submit (and on the account page, sign-out) in a logical
      order, with a visible focus ring.
    - Email and id read left-to-right inside the Hebrew page.
    - `pnpm --filter @aibos/web test` passes the hard-coded-string lint rule and the
      physical-class test, and the message-catalogue test passes with the new keys.
16. **Dependencies.** `apps/web/package.json` has `"@supabase/ssr": "0.12.7"` and
    `"@supabase/supabase-js": "2.119.2"` (no `^` or `~`). `pnpm install --frozen-lockfile` (inside
    `make setup`) passes with no `minimumReleaseAge` exclusion added. `pnpm why cookie` shows a
    1.x version.
17. **`make verify` passes**, `next build` included, and the CI `verify` job is green on the pull
    request (`gh pr checks`, run URL in the task file). Two `SKIP` stages (T009, T104) are not
    passes.

### Files likely touched

T028 owns `apps/web` and `packages/ui` for its duration. Outside them it touches only the root
files listed here, and of `README.md` only the "Web app" section.

- `apps/web/package.json`
- `apps/web/README.md`
- `apps/web/messages/he.json`, `apps/web/messages/en.json`
- `apps/web/src/proxy.ts`, `apps/web/src/proxy.test.ts`
- `apps/web/src/proxy-session.ts` (new: refresh and cookie merge),
  `apps/web/src/proxy-session.test.ts` (new)
- `apps/web/src/config/root-env.ts`, `apps/web/src/config/root-env.test.ts`
- `apps/web/src/config/server-env.ts`, `apps/web/src/config/server-env.test.ts` (new)
- `apps/web/src/auth/supabase-server.ts` (new: client for server components and actions)
- `apps/web/src/auth/session.ts`, `apps/web/src/auth/session.test.ts` (new: `requireUser`)
- `apps/web/src/auth/next-path.ts`, `apps/web/src/auth/next-path.test.ts` (new)
- `apps/web/src/auth/actions.ts`, `apps/web/src/auth/actions.test.ts` (new: sign-in, sign-out,
  error mapping)
- `apps/web/src/api/me.ts`, `apps/web/src/api/me.test.ts` (new: `GET /v1/me`)
- `apps/web/src/app/[locale]/sign-in/page.tsx` (new)
- `apps/web/src/app/[locale]/account/page.tsx`, `apps/web/src/app/[locale]/account/loading.tsx`
  (new), plus a page test if the guard wiring is tested there
- `apps/web/src/app/[locale]/(shell)/page.tsx` (sign-in link)
- `apps/web/src/components/sign-in-form.tsx`, `apps/web/src/components/submit-button.tsx`,
  `apps/web/src/components/sign-out-button.tsx` (new)
- `apps/web/src/i18n/navigation.ts` (export `redirect`)
- `packages/ui/src/components/input.tsx`, `packages/ui/src/components/label.tsx` (new),
  `packages/ui/src/index.ts`, and a test next to them
- Root, shared: `pnpm-lock.yaml` (the two Supabase packages and the workspace link),
  `.env.example` (one `API_BASE_URL` line and a comment, in a new "Web (T028)" block),
  `README.md` ("Web app" section only)
- Docs: `docs/references/web-i18n-rtl.md` (Supabase SSR facts only),
  `tasks/T028-identity-web.md`

Not touched: `supabase/` (T020, T029), `scripts/` (T020), `Makefile` (T019, T021),
`apps/api/**` (T022, T030), `apps/workers` (T019), `packages/api-contracts` (read only; T030 may
regenerate it), `tests/`, `docs/references/supabase-local.md` (T020). T028 runs in parallel with
T019, T020, T021, T022 and T030 if only one of them edits `pnpm-lock.yaml`, `.env.example` and
`README.md`. None of those rows lists them today; T019's "runbook line" goes in `docs/runbooks`.
If T030 regenerates `packages/api-contracts` with a changed `/v1/me` response list, T028's code
still compiles: it handles every non-200 status the same way.

### Test plan

- **Unit (vitest, `apps/web`), the bulk of the evidence:**
  - Proxy: criteria 1, 2, 3a, 4, 5 and 7. `@supabase/ssr` is mocked at the module boundary, the
    one port this task has to Auth. Criterion 5 uses the real next-intl middleware (the existing
    `proxy.test.ts` mocks it; a new file can use the real one).
  - `requireUser` (3b), `next` path check (8), sign-in and sign-out actions (9, 11), the
    `GET /v1/me` call with a stubbed `fetch` (12), server env (14), allowlist (13).
  - Each guard has a "would it fail?" check written in the build log, as T007 did: put the
    refresh above the early returns (criterion 1 fails); drop `requireUser` from the account page
    (3b fails); use `request.nextUrl.pathname` for a path branch (criterion 4 fails); remove the
    cookie copy onto the redirect (criterion 5 fails); use `scope: "global"` (criterion 11 fails).
- **Real stack (verifier, by hand, commands and output in the Verification section):** criteria
  2, 3c, 4, 6, 8–12, 14 and 15. Test users:
  - Made by `curl -s -X POST "$SUPABASE_URL/auth/v1/signup" -H "apikey: $SUPABASE_PUBLISHABLE_KEY"
    -H 'content-type: application/json' -d '{"email":"t028-a-<run>@example.com","password":"<random>"}'`,
    reading the two values from `.env` without printing them.
  - Deleted afterwards, as `tests/integration/conftest.py` does: `delete from auth.users where
    email like 't028-%'` through the admin SQL path. Show the count is 0.
  - Cookies for 2 and 3c are built from a real sign-in response. The format is the
    `sb-127-auth-token` cookie, `base64-` plus the base64url of the session JSON, chunked as
    `.0`/`.1` when long. The builder writes the exact recipe into the Build log, so the verifier
    does not have to reverse-engineer it.
- **Contract:** `make contract-check` stays green. No regeneration is expected.
- **Integration, tenant isolation, replay, eval:** none. There is no new table and no model call.
  "Wrong business" has no table until T008. The "wrong user" case is criterion 12.
- **E2E:** none. Playwright is T013, which covers this sign-in through T031's sign-up.

### Review panel

One round, all in parallel (`docs/process/workflow.md`, "The review panel").

- `reviewer`: always. Brief met, scope (no sign-up, nothing under `supabase/`), simplicity of the
  proxy merge.
- `security-reviewer`: tagged `security`. Session cookies and their attributes; the server-side
  check (`getClaims` and its fallbacks); open redirect through `next`; server-action CSRF; secrets
  in the bundle; logs.
- `qa-reviewer`: tagged `security`. The proxy, session-check and action tests must fail when the
  guard they cover is removed, and the unhappy paths (forged tokens, Auth down, API down) must be
  covered at the right layer.
- `ux-reviewer`: tagged `ui`. Hebrew RTL forms; LTR email and id inside RTL; empty, loading and
  error states; phone and desktop widths; labels, focus and the keyboard path; consistency with
  `packages/ui`; the drafted Hebrew copy.

### Risks and invariants at stake

- **Invariant "no user request uses the service-role key" and "the web holds no provider
  secrets"** (overview §2, §6.3).
  - The allowlist keeps `SUPABASE_SECRET_KEY` out of the web process; criterion 13 checks both
    the list and the build output.
  - A builder could be tempted to use the secret key to read a user. Do not.
- **"The web decides no permissions"** (overview §2). `requireUser` only answers "is someone
  signed in" for page flow. The API decides access, and it checks the token again (T007).
  - Do not add role or business checks to the web.
  - Do not read `user_metadata`, which the user can edit.
  - T008 S6: never authorize on the email claim.
- **The proxy as a gate by accident.** The proxy must not redirect. A dotted path such as
  `/en/account/x.json` skips the refresh (T015 review #2), which is fine only because the page
  checks for itself.
- **Lost refresh in a server component.** If the proxy did not refresh, `getClaims()` in a server
  component may refresh and fail to save the cookie. The browser then keeps a refresh token that
  is already used, and after the 10 s reuse interval the user is signed out. This is why the proxy
  forwards the refreshed cookie into the same request (criterion 5). The degraded path (proxy
  skipped) stays secure; it only signs the user out sooner.
- **Open redirect** through `next` (criterion 8) and **login CSRF** through the server action
  (criterion 10). Next skips its `Origin` check when the request has no `Origin` header. Browsers
  send `Origin` on cross-site POSTs, and `SameSite=Lax` keeps cookies off them.
- **`getClaims()` fallbacks** in auth-js 2.119.2:
  - A token with no `kid`, an HS algorithm, or a `kid` the JWKS lacks is checked by `getUser()`, a
    network call to Auth.
  - An unknown `kid` forces a JWKS fetch, with no cooldown (the JWKS is otherwise kept 10 minutes).
  - So a forged cookie costs one local Auth call per request. Acceptable locally; noted for M4.
- **Shared rate limit.** Auth limits sign-ins to 30 per 5 minutes per IP (`rate_limit.
  sign_in_sign_ups`). Every web sign-in comes from the web server's address, so the limit is
  shared by all users. Harmless locally; at M4 the client IP must be forwarded or the limit
  enforced elsewhere.
- **Sessions last long.** Auth's refresh tokens have no time box locally, and the cookie's
  `maxAge` is 400 days. Kept for M0, with T007 Q5 (tokens after sign-out live until `exp`, 3600 s).
- **Hebrew, RTL, no hard-coded strings** (overview §6.14). The ESLint rule misses strings held in
  variables and in `.ts` files (`apps/web/README.md`). The Auth error mapping lives in a `.ts`
  file, so it must map to message *keys*, never text.
- **`dynamicParams = false`** applies to the whole `[locale]` tree (Next 16.4.6). The new pages
  must not add `generateStaticParams` of their own.
- **Parallel tasks share the stack.** Never `make down` or stop a container while testing. Use
  the ports from the criteria.

### Read first

- `apps/web/README.md`: the proxy steps, the double run for static-file paths, `dynamicParams`,
  `skipProxyUrlNormalize`, the lint rules and the root `.env` allowlist.
- `apps/web/src/proxy.ts`, `apps/web/src/proxy-paths.ts`, `apps/web/src/proxy.test.ts`,
  `apps/web/src/config/root-env.ts`, `apps/web/src/i18n/*`, `apps/web/messages/*`.
- `docs/references/web-i18n-rtl.md`: "Supabase" lines, the next-intl composition line, and the
  gotchas on redirects losing cookies.
- `docs/references/supabase-local.md`: "A real local user access token" (cookie and token facts,
  `iss`, ES256, `kid`).
- `packages/api-contracts/README.md` ("Use the types") and `src/schema.ts` (`get_me`,
  `MeResponse`, `ErrorEnvelope`).
- `tasks/T007-identity.md`: Open questions 2, 4, 5, 6 (owner answers), and the API's 401/503
  behaviour.
- `tasks/T015-web-edge-cases.md` and `tasks/T018-web-followups.md`: why the early returns and the
  decoded path matter.
- `.claude/rules/web.md`; `docs/process/definition_of_done.md` (`security` and `ui` lines).
- Sources checked for this brief (2026-11-28):
  - The `@supabase/ssr` 0.12.7 package: `dist/main/createServerClient.d.ts`, `types.d.ts`
    (`setAll(cookies, headers)`), `src/utils/constants.ts` (cookie defaults) and README
    ("Concurrent requests with the same expired session").
  - The `@supabase/auth-js` 2.119.2 package: `getClaims`, `fetchJwk` (`JWKS_TTL` 10 min),
    `_signOut` (scope), `getAlgorithm`, `lib/error-codes`.
  - https://supabase.com/docs/guides/auth/server-side/creating-a-client?framework=nextjs (return
    the response `setAll` built, or copy cookies and the three cache headers).
  - https://nextjs.org/docs/app/api-reference/config/next-config-js/serverActions (`Origin`
    check).
  - https://pnpm.io/settings/dependency-resolution (`minimumReleaseAge` default 1440).
  - The npm registry for publish times.
  - next-intl 4.16.2 `middleware.js` (copies `request.headers` into its rewrite and `next`
    responses).
  - Next 16.4.6 `RequestCookies.set` (rewrites the request's `cookie` header).

### Open questions for the owner

Work can start around all of these with the recommended answers once the owner approves the
brief. Question 1 does not change this task's code.

1. **Minimum password length 6 → 8 (W12 from T007).** Supabase's own comment in
   `supabase/config.jsonc` says "Minimum 6, recommended 8 or more". The change needs a stack
   restart. T020 owns `supabase/config.jsonc` and `scripts/stack.sh` and already needs an
   orchestrator-scheduled restart; T029 edits the same file later.
   *Recommended: fold it into T020* (one more line in its config change, the same restart), and
   keep T028 out of `supabase/`.
   - Sign-in deliberately enforces no minimum (criterion 9), so nothing in T028 depends on when
     T020 lands.
   - Sign-up (T031) shows "at least 8 characters" and checks it before calling Auth, so the rule
     holds in the UI even if T031 merges before T020's restart.
   - Existing local accounts with 6 or 7 characters keep working: Auth checks the length only when
     a password is set.
2. **User-facing copy.** Every new key, with drafted text. The Hebrew uses the plural imperative,
   as the existing strings do ("נסו שוב"). *Recommended: approve as drafted, or edit any line.*
   The builder ships exactly the approved text.

   | Key | `he` (draft) | `en` (draft) |
   |---|---|---|
   | `Home.signIn` | התחברות | Sign in |
   | `SignIn.pageTitle` | התחברות – AI Business OS | Sign in – AI Business OS |
   | `SignIn.title` | התחברות לחשבון | Sign in to your account |
   | `SignIn.email` | אימייל | Email |
   | `SignIn.password` | סיסמה | Password |
   | `SignIn.submit` | התחברות | Sign in |
   | `SignIn.submitting` | מתחברים… | Signing in… |
   | `AuthErrors.invalidCredentials` | האימייל או הסיסמה לא נכונים. | The email or password is not correct. |
   | `AuthErrors.emailRequired` | צריך להזין אימייל. | Enter your email. |
   | `AuthErrors.emailInvalid` | האימייל הזה לא תקין. | This email address is not valid. |
   | `AuthErrors.passwordRequired` | צריך להזין סיסמה. | Enter your password. |
   | `AuthErrors.rateLimited` | יותר מדי ניסיונות. נסו שוב בעוד כמה דקות. | Too many attempts. Try again in a few minutes. |
   | `AuthErrors.unavailable` | ההתחברות לא זמינה כרגע. נסו שוב בעוד רגע. | Sign-in is unavailable right now. Try again in a moment. |
   | `AuthErrors.generic` | לא הצלחנו להתחבר. נסו שוב. | We could not sign you in. Try again. |
   | `Account.pageTitle` | החשבון שלי – AI Business OS | My account – AI Business OS |
   | `Account.title` | החשבון שלי | My account |
   | `Account.email` | אימייל | Email |
   | `Account.noEmail` | אין אימייל בחשבון | No email on this account |
   | `Account.userId` | מזהה משתמש | User ID |
   | `Account.signOut` | התנתקות | Sign out |
   | `Account.signingOut` | מתנתקים… | Signing out… |
   | `Account.loadError` | לא הצלחנו לטעון את פרטי החשבון. | We could not load your account details. |
   | `Account.retry` | נסו שוב | Try again |

   The loading state reuses `Loading.label` ("טוען…"). Word choices to confirm:
   - "התחברות / התנתקות" rather than "כניסה / יציאה";
   - "אימייל" rather than "דוא״ל".
3. **The split (orchestrator, then owner).** T028 as narrowed here, and sign-up as a new row T031
   (draft below), depending on T028. T013's sign-up journey would then depend on T031 too.
   *Recommended: accept.* The alternative is one pull request of about 600 code lines plus tests.

Nothing in this task is paid or needs an account. It needs no secret beyond the local test values
`make up` writes.

Decisions this brief makes, so the owner can object:
- Sign-in and sign-out run on the server only. There is no browser Supabase client, and the
  session cookie is `HttpOnly`.
- Sign-out is for this browser only (`scope: "local"`), not every device. It always works, even
  with Auth down.
- An Auth outage shows an "unavailable" state, never a silent sign-out.
- A signed-in user who opens the sign-in page sees the form (no automatic redirect).
- `API_BASE_URL` defaults to `http://127.0.0.1:8010`.
- Session lifetime stays at Supabase's defaults for M0.

### Simpler options considered and rejected

- **Supabase's stock order: next-intl first, then the refresh, copying cookies onto next-intl's
  response** (`web-i18n-rtl.md`, "Recommended approach"). It is equally short. But next-intl has
  already copied the request headers by then, so a page in the same request would see the old,
  expired cookie and refresh again where it cannot save the result (Risks, "Lost refresh").
  Refreshing first, after the early returns, costs nothing more.
- **Plain HTML forms that redirect with `?error=<code>`**: no client component at all. It loses
  the typed email on every error and puts state in the URL. `useActionState` is one small client
  component.
- **A browser client (`createBrowserClient`) for sign-in.** It needs `NEXT_PUBLIC_*` values in the
  bundle and non-`HttpOnly` cookies. Server actions do the same work with fewer moving parts.
- **`openapi-fetch` for the API call.** It is a new dependency, subject to the cooldown, for one
  `GET`. `fetch` with the generated `paths` types is enough until there are more routes.
- **Throwing API errors to `[locale]/error.tsx`.** It needs no new code, but its retry (`reset`)
  does not re-run a server component, and the text cannot say what failed. The inline state is
  a few lines.
- **A required `API_BASE_URL` with no default.** It is stricter, but every `.env` made before
  this task would break the account page until the owner edits it by hand, because `make up` does
  not add lines.

### Owner approval

Needed: yes. The task is tagged `security` and `ui`, and the brief proposes a split that adds a
board row. · Given on: 2026-11-28, by the owner in the orchestrator session: "Approve as
recommended". That covers:
- Q1: the minimum password length goes to 8 in T020, not in T028, and T028 stays out of `supabase/`.
- Q2: all 23 strings exactly as drafted, with התחברות / התנתקות and אימייל.
- Q3: the split is accepted, and sign-up becomes T031.
- The decisions listed under the open questions stand.

### Proposed split (for the orchestrator; not this task's work)

- **T031** (number is the orchestrator's to assign; it is the next free one): "Sign-up (WS-1):
  sign-up page and server action with email and password, reusing T028's form, actions and error
  mapping; messages for email taken and weak password; links between sign-in and sign-up; the
  sign-up form checks the minimum password length (8 if the owner accepts T028 Q1) before calling
  Auth" | `security` `ui` | T028 | `apps/web` | todo.
  - T013 depends on T031 as well.
  - Panel: `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`.
- Draft criteria for T031 (they join T028 if the split is rejected):
  - U1: `/sign-up` and `/en/sign-up` create an account with `signUp` (server action), and sign the
    user in directly, since email confirmation is off locally (T007 Q6). The user lands on the
    account page.
  - U2: `email_exists` or `user_already_exists` shows "an account with this email already exists"
    with a link to sign-in. The sign-up page is the one place that may say an email exists:
    confirmation is off, and Auth itself answers so.
  - U3: `weak_password`, or a password shorter than the minimum, shows a message that names the
    minimum, with an ICU `{min}` argument, and makes no Auth call when the web's own check fails.
    `autocomplete="new-password"`, `minLength` on the field.
  - U4: the same input checks, rate-limit, unavailable and generic errors as T028 criterion 9; the
    same `next` rule as T028 criterion 8; the same `Origin` refusal as criterion 10.
  - U5: links "no account? sign up" on sign-in and "have an account? sign in" on sign-up, in both
    locales; the home page gains a sign-up link.
  - U6: the `ui` criteria of T028 criterion 15 for the sign-up page; copy drafted for the owner.
  - Draft keys: `SignUp.pageTitle`, `SignUp.title`, `SignUp.submit`, `SignUp.submitting`,
    `SignUp.passwordHint`, `SignUp.haveAccount`, `SignIn.noAccount`, `AuthErrors.emailTaken`,
    `AuthErrors.weakPassword`, `Home.signUp`.

---

## Build log — written by `builder`

### What was built

Branch `task/T028-identity-web`, 8 commits after the brief. About 820 lines of app code and 1250
lines of tests (`git diff --stat origin/main...HEAD`: 52 files, 3040 insertions, 118 deletions,
the brief itself and docs included).

- **Dependencies.** `@supabase/ssr` 0.12.7, `@supabase/supabase-js` 2.119.2 (exact), and the
  `@aibos/api-contracts` workspace link in `apps/web/package.json`; `pnpm-lock.yaml`. `pnpm why
  cookie` gives 1.1.1.
- **Config.** `src/config/root-env.ts` allowlist is exactly `APP_ENV`, `SUPABASE_URL`,
  `SUPABASE_PUBLISHABLE_KEY`, `API_BASE_URL`. New `src/config/server-env.ts`: `getSupabaseConfig()`
  and `getApiBaseUrl()` read `process.env` at call time; bare-origin check; the `API_BASE_URL`
  default; a missing or invalid value is logged by name once per process.
- **Server client.** `src/auth/supabase-client.ts` (`createSessionClient`, cookie options
  `httpOnly`, `sameSite: lax`, `path: /`; `describeAuthError`), `src/auth/supabase-server.ts`
  (over `next/headers`, `setAll` in `try`/`catch`). No browser client, no `NEXT_PUBLIC_*`.
- **Proxy.** `src/proxy-session.ts` (`refreshSession`: client over `request.cookies`, `getClaims()`,
  every error caught and logged by name; returns a function that copies the remembered cookies and
  the three cache headers onto a response). `src/proxy.ts` is now `async`: malformed rewrite,
  static-file return, then refresh, `intlProxy(request)`, copy.
- **Session check.** `src/auth/session.ts`: `requireUser(locale, path)` (`getClaims`, fail closed,
  outage gives `AuthUnavailableError`, then the one `getSession()` for the token), `redirectToSignIn`,
  wrapped in React `cache`. `src/auth/next-path.ts`: `safeNextPath`.
- **Actions.** `src/auth/actions.ts`: `signInAction` (input re-check, error-code to message-key
  mapping, safe `next`, locale from a hidden field), `signOutAction` (`scope: "local"`).
- **API call.** `src/api/me.ts`: `fetchMe(token)` typed by `paths["/v1/me"]`, 8 s timeout,
  `no-store`, every failure a result, log line with status, `error.code` and `request_id`.
- **Pages.** `[locale]/sign-in/page.tsx`; `[locale]/account/{page,layout,loading}.tsx`; the home
  page gained a sign-in link. Components: `sign-in-form`, `submit-button`, `sign-out-button`,
  `account-view` (`AccountDetails`, `AccountLoadError`). `i18n/navigation.ts` exports `redirect`.
- **UI kit.** `packages/ui`: `Input`, `Label` (plain `<label>`), exported, with a test.
- **Messages.** The 23 strings of the brief's table, exactly as approved, in `he` and `en`.
  A test asserts the 23 keys exist.
- **Docs.** `apps/web/README.md`, root `README.md` ("Web app" section), `.env.example` ("Web (T028)"
  block), `docs/references/web-i18n-rtl.md` (Supabase SSR facts, and the "Not verified" line about
  the proxy sample), `packages/ui/README.md`.
- **Tests.** `proxy.test.ts` (counting stub: criteria 1, 3a, 4), `proxy-session.test.ts` (real
  next-intl: criteria 2, 5, 7), `session.test.ts` (3b), `next-path.test.ts` (8), `actions.test.ts`
  (9, 11), `me.test.ts` (12), `server-env.test.ts`, `root-env.test.ts` (13, 14), `account/page.test.tsx`,
  `account/layout.test.tsx`, `auth-screens.test.tsx` (15), `messages.test.ts`, `input.test.tsx`.

**Guards fail when removed** (each run, then reverted):

| Mutation | Result |
|---|---|
| refresh moved above the early returns (`proxy.ts`) | 6 failures in `proxy.test.ts` (criterion 1) |
| `requireUser` removed from the account page | 5 failures in `account/page.test.tsx` |
| `requireUser` removed from the account layout | 3 failures in `account/layout.test.tsx` |
| a path branch on the raw path (`startsWith("/en/")`) around the refresh | `/%65n/account` test fails (criterion 4) |
| cookie copy skipped on a redirect | `/he/account` test in `proxy-session.test.ts` fails (criterion 5) |
| `scope: "global"` | the sign-out test fails (criterion 11) |
| `getSession()` instead of `getClaims()` in `requireUser` | 3 failures per locale |
| a plain `Error` from `getClaims()` let through | the fail-closed test fails |

**Real stack (ports 3028 and 8028, `next start` of the production build; servers stopped after).**
Done, without any user account:

| Criterion | What I ran | Result |
|---|---|---|
| 3c, 4 | `curl -s -o /dev/null -w '%{http_code} %{redirect_url}'` on `/en/account`, `/account`, `/%65n/account` with no cookie, with `sb-127-auth-token=garbage`, and with four forged cookies (access token re-signed with an ES256 key of my own and the real `kid`; `alg` `none`; HS256; expired token with `alg` none and a made-up refresh token) | every one `307` to `/en/sign-in?next=%2Faccount` or `/sign-in?next=%2Faccount`; no 500. The log has `bad_jwt`, `invalid_jwt`, `validation_failed` and plain-`Error` lines by name, no token or cookie text (`grep -c 'made-up-refresh-token\|eyJ\|base64-'` on the log gives 0) |
| 9 (partly), 10 | The sign-in form posted as multipart with its real `$ACTION_*` fields: `Origin: http://evil.example` gives `500` and Next logs "Invalid Server Actions request" (the action does not run); the page's own origin gives `200` with "The email or password is not correct.", the typed email in the field, no password in the HTML and no `set-cookie` | as described |
| 9 (unavailable) | web with `SUPABASE_URL=http://127.0.0.1:1`, then a sign-in post | "Sign-in is unavailable right now. Try again in a moment.", no `set-cookie`; `/en` 200; `/en/account` with no cookie 307 |
| 14 | web with `SUPABASE_URL=` (empty) | `/` and `/en` 200; sign-in says "unavailable"; `/en/account` 200 with the error state; the log names `SUPABASE_URL` (see Decisions, 5) |
| 14 | `make build` with `.env` moved aside, then put back | passes |
| 13 | after `make build`: `grep -rl sb_publishable_ apps/web/.next/static` prints nothing; `grep -rho 'sb_(secret\|publishable)_[A-Za-z0-9_-]{6,}' apps/web/.next` prints nothing; `grep -rl sb_secret_ apps/web/.next` lists server chunks (see Decisions, 4) | no key value in the build |
| 6, 3d, 3a, 4, 16 | `grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src`: nothing; `find apps/web/src/app -name route.ts`: nothing; `grep -nE "redirect\|sign-in" apps/web/src/proxy*.ts`: comments only; `grep -n nextUrl.pathname apps/web/src/proxy.ts`: a comment (the code destructures `pathname` for steps 1 and 2); `package.json` has both exact versions | as described |
| 15 | Browser pane at 390 px, Hebrew: sign-in empty, then a wrong password: red alert above the form, email kept, password empty, focus in the password field; the phone layout is RTL with the button at the start | looked right; headless Chrome images of the empty form at 1280 in `tasks/evidence/T028/` (the 390 px ones were clipped by Chrome's minimum window width, so I removed them) |

**Not done on the real stack (blocked).** Everything that needs a signed-in user: criteria 2
(refresh race), 6 (cookie attributes after sign-in), 8 (sign-in success, `next` handling), 9 (wrong
password for a real email), 11 (sign-out), 12 (users A and B), and the account page with data (15).
Making a test user needs the publishable key from `.env` in a `curl` header. The permission system
denied my command that read the two values from `.env`, and your instruction says never to read
values from `.env`, so I did not retry another way. The unit tests cover all of these with the stub;
the verifier should run them by hand. Recipe for the cookie, so nobody has to reverse-engineer it:
name `sb-127-auth-token` (the first label of the host, `127`); value `base64-` followed by the
base64url (no padding) of the session JSON `{"access_token","token_type":"bearer","expires_in",
"expires_at","refresh_token","user":{...}}`; chunks `.0`, `.1` when the value passes about 3180
characters. My forging script is a 25-line node file (not committed) that signs a JWT with
`node:crypto` and prints that cookie value.

### Decisions and deviations from the brief

1. **A session check in `account/layout.tsx` (not in the brief).** The first real-stack run showed
   that a redirect thrown by the account page, which sits under `loading.tsx`, reaches `curl` as `200`
   with `<meta http-equiv="refresh" content="1;url=/en/sign-in?next=%2Faccount"/>`, so criterion 3c
   (`curl` shows a redirect) could not hold. A redirect thrown by a layout (which runs above the
   loading boundary) is a real `307` (shown above). The layout calls `requireUser`; the page still
   calls it (it needs the token, and a layout is not re-rendered on a client-side navigation).
   `requireUser` is wrapped in React `cache`, so the pair checks once per request. When Auth is
   unavailable the layout shows the page's error state. An API 401 is thrown inside the page, so it
   is still a meta refresh (unit test only, as the brief said). The brief's file list gains
   `account/layout.tsx` and its test.
2. **Four files the brief did not list**, all inside `apps/web`: `src/auth/supabase-client.ts`
   (the proxy needs a client factory that does not import `next/headers`), `src/auth/test-support.ts`
   (the stub for `@supabase/ssr` and a redirect helper, shared by five test files),
   `src/components/account-view.tsx` (the page's two views, so the page file holds only the guard
   and the fetch), `src/app/[locale]/account/layout.tsx`.
3. **Criterion 5, redirect.** The brief asks for `x-middleware-request-x-next-intl-locale` on all
   three responses. A next-intl redirect has only a `location` header (no request-header overrides:
   it renders no page), so the test asserts the header on the rewrite and `next` responses and its
   absence on the redirect, which is what T004 and T015 had. The refresh does not change it.
4. **Criterion 13, first grep.** `grep -rl sb_secret_ apps/web/.next` cannot print nothing: supabase-js
   contains `a.startsWith("sb_secret_")` (a check that refuses a secret key in a browser), which ends
   up in the server chunks (same kind of finding as T002 R13). No key value is in the build (second
   grep above), and nothing is in `.next/static`.
5. **"Logs `SUPABASE_URL` once".** Next bundles the proxy and the pages separately, so each had its
   own copy of the module and the first run logged the name twice. The reported set now lives on
   `globalThis`, so a variable is reported once per process. I re-ran the real server before this
   change, not after; the unit test covers "once".
6. **Sign-out with no Supabase configuration** clears the `sb-*-auth-token` cookies by name (there
   is no client to remove the session). With a client, the library removes the session.
7. **Error mapping.** `invalid_credentials`, `email_not_confirmed`, `user_not_found` and `user_banned`
   share one message (the brief said "any code that would tell whether the email exists"; the list
   is mine). `over_request_rate_limit` and any 429 give "too many attempts". A retryable fetch error
   or a status of 500 or more gives "unavailable". `weak_password` and everything else give the
   generic message (the weak-password text is T031's). An email is valid when it has exactly one `@`
   with something on each side and at most 254 characters.
8. **`<bdi dir="ltr">` for the user id too** (the brief says `dir="ltr"` for the id): in a right-to-left
   grid a block `dd dir="ltr"` would right-align the label and left-align the value; the isolate
   keeps both at the start edge.
9. **Lockfile.** `pnpm add` re-resolved some peers: `pnpm-lock.yaml` lost the `@babel/core` peer
   variants of `next`, `next-intl` and `styled-jsx` (the `(@babel/core@...)` suffixes) besides adding
   the Supabase packages. `pnpm install --frozen-lockfile` and `make build` pass. Whoever merges the
   other task that edits this file should expect a conflict there.
10. **`packages/api-contracts/README.md`** still says "`apps/web` does not depend on this package
    yet". It does now. That file is outside my ownership, so the line is stale until someone edits it.
11. **Nothing under `supabase/`, `scripts/`, `Makefile`, `apps/api`, `apps/workers`, `tests/`,
    `packages/api-contracts`**, `docs/references/supabase-local.md`, `tasks/BOARD.md`, `HANDOFF.md`.
12. A vitest gotcha for reviewers: `beforeEach(() => mock.mockReset())` returns the mock, and vitest
    calls a function returned from `beforeEach` after the test; it threw the test's redirect. The
    tests use braces.

### `make verify` output

`make verify` does **not** pass here. It stops at the integration stage, and the failure is not in
code this task touched. Output (stages before it; `RESULT` line last):

```
== doctor == ... ok
== lint ==  ruff: All checks passed!  eslint --max-warnings 0 . and prettier --check .: pass
== typecheck ==  mypy: Success: no issues found in 53 source files; pnpm -r run typecheck: pass
== imports ==  import-linter: pass
== test ==  pytest: 415 passed;  api-contracts 5 passed;  ui 12 passed (3 files);  web 291 passed (20 files)
== secrets ==  gitleaks: no leaks found
== integration ==  mypy tests/integration: Success;  pytest: 1 failed, 126 passed, 1 skipped
  FAILED tests/integration/test_auth_context.py::test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says
  assert [tuple(m) for m in members] == [("authenticated", True, False, False)]
  Left contains one more item: ('aibos_queue', True, False, False)
RESULT: fail at integration
```

Cause: the local stack is shared. Another worktree (T019, the queue worker) applied a migration that
makes `aibos_api` a member of `aibos_queue`; this branch's `supabase/migrations` has no such file
and its `tests/integration` still expects the app role to have one membership. I expect it to fail the
same way on any branch that lacks that migration (I did not run another branch), and it cannot be fixed from `apps/web`. I ran the two
stages after it by hand: `make contract-check` prints `contract-check: in sync (openapi.json,
src/schema.ts)`, and `make build` passes (route table: `/[locale]` he and en prerendered, `/[locale]/account`
and `/[locale]/sign-in` dynamic, `Proxy`). The two `SKIP` stages (T009, T104) are not run before the
failure and are not passes.

### Not done / open questions

- `make verify` does not end in `RESULT: pass` (above). It will once the shared database and this
  branch agree (T019 merged into the branch, or the stack state reset by the orchestrator).
- The real-stack checks that need a signed-in user (above) are not done; the verifier should do them.
  Order of value: 2 (refresh race, two parallel requests with an expired `expires_at`), 6, 8, 11, 12.
- The account page with data, the no-email state, the loading state and the pending state of the
  button have no screenshots. Their markup is covered by unit tests (`auth-screens.test.tsx`).
- No Playwright (T013). Keyboard order was not tried by hand; the DOM order is email, password,
  submit, and on the account page the sign-out button.
- Hebrew copy: shipped exactly as the owner approved it (no changes).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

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
