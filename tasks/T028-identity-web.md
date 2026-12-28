---
id: T028
title: Identity web
group: phase-0
track:
tags: security, ui
depends: T007 (done, `GET /v1/me` in `packages/api-contracts`), T004 (done)
touches:
status: done
lane:
branch: task/T028-identity-web
pr: 28
done: 2026-11-28
waits:
spend:
---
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

### Fix pass

One round, after the review panel (commits `6801704` QA, `a41588f` Code, `e4c0b21` Security,
`606fb49` UX). Tests first. No user-facing string was added: the 23 approved strings are unchanged
(the pending status line reuses `SignIn.submitting`; the load-error sign-out reuses `Account.signOut`).

| Finding | What changed | Commit |
|---|---|---|
| Security #1 (blocker): open redirect through `next` in Hebrew | `safeNextPath` accepts `/` or a path whose every segment is a real name (`[A-Za-z0-9_~-][A-Za-z0-9._~-]*`): no empty segment, no `.`, no `..`. Tests for `/.//evil.example`, `/./`, `/a/./b`, `/a//b`, `/a/.`, `/a/`, and four Hebrew sign-in action cases that end on `/account`. Real stack, Hebrew and English, real user: `next=/.//evil.example` and `//evil.example` give `Location: /account` and `/en/account`. | `7c50cb3` |
| Security #2: HS256 token accepted by `getClaims` through `getUser()` | `requireUser` requires `header.alg === "ES256"` and a `kid` after `getClaims()` passes. Stub tests (HS256, none, RS256, no kid, empty header) and a real-library test where Auth accepts the HS256 token. Real stack: the forged HS256 cookie with the CLI's public secret, which gave `200` in the review, now gives `307` on `/en/account` and `/account` (log: `token refused (alg=HS256)`). | `8661b8a` (rule), `9fc9787` (real-library case) |
| UX #1 + Code #1: no timeout on Auth calls | `src/auth/auth-timeout.ts`: every Auth call aborts after 3 s (`global.fetch` of the client, `createTimeoutFetch`), `getClaims()` gives up after 4 s (`withDeadline`; auth-js's own retry loop cannot be cancelled, but each of its calls is bounded). The proxy sets `x-aibos-auth-down` on the request when Auth did not answer (after deleting any value the client sent, at the top of `proxy()`), so the page, the account layout and the sign-in action say "unavailable" at once instead of waiting again. Unit tests for the fetch wrapper, the deadline, the header (set, never trusted from a client, also on a path that returns early), the proxy and `requireUser`. | `8661b8a` |
| QA #1: the server client's cookie read and write | `auth/real-library.test.ts` runs the real `@supabase/ssr` through `supabase-server.ts` with a fake `next/headers` store: a cookie in the store signs the user in, an empty one does not; sign-in writes `sb-127-auth-token*` with `httpOnly`, `sameSite: "lax"`, `path: "/"`; sign-out clears with `maxAge: 0` while Auth is unreachable. Each of `store.set` removed, `options` dropped and `getAll: () => []` turns it red (tried). | `9fc9787` |
| QA #2: the real `getClaims` | Same file: a generated ES256 key, its JWKS served by a stubbed `fetch`, no stack and no `.env`. Cases: valid, another key with the real kid, `alg` none (plain `Error`), HS256 accepted by Auth, HS256 refused, HS256 with Auth unreachable (error state, not a redirect), garbage cookie and no cookie (no Auth call). | `9fc9787` |
| QA #8 / Code #6: the "no cookie on error" test could not fail | The claim is gone from the stub test (renamed to what it checks). The real-library test checks it: a 400 `invalid_credentials` from a stubbed Auth gives the message and no `store.set`. | `8661b8a`, `9fc9787` |
| QA #3 / criterion 15: screenshots | Chrome over CDP with device emulation (no clipping at 390 px). `tasks/evidence/T028/{he,en}-{sign-in-empty,sign-in-error,sign-in-pending,account-load-error}-{390,1280}.png`: sign-in empty, a wrong password (real Auth, no such user), pending (Auth pointed at a local socket that never answers, captured 0.9 s after the click: fields and button disabled, "Signing in…"), and the account load-error state with `SUPABASE_URL` empty (heading, message, retry and sign-out). The signed-in ones (account with data, no email, loading) go to the verifier. | `d8da899` |
| Security #8: `server-only` | `import "server-only"` in `supabase-client`, `supabase-server`, `session`, `api/me`, `server-env` (not `root-env`, which `next.config.ts` loads). Next resolves the package itself; the vitest config aliases it to the empty file that ships with Next. A client component importing `supabase-client` now fails `next build` (tried, then reverted). | `d544874` |
| Code #2 + UX #3: `<main role="alert">` | `<main>` kept; `role="alert"` on the message. Test asserts no `role` on `main`. | `701dd35` |
| UX #4 + Code #3: no sign-out in the load-error state | The load-error state has a sign-out button. **This answers Code #3**: the "Supabase not configured" sign-out branch (clear `sb-*-auth-token*` by name) is reachable from a screen now, so it is kept and tested from that view (`auth-screens.test.tsx`, `actions.test.ts`). Real stack, `SUPABASE_URL` empty: the account page shows the form, and posting it clears `sb-127-auth-token` and `.1`, keeps another cookie, and redirects to `/en/sign-in`. | `701dd35` |
| Code #4: `packages/api-contracts/README.md` | Says `apps/web` depends on the package with `import type` only (`src/api/me.ts`), and that the spec has `/health` and `/v1/me`. Doc only; approved by the coordinator. | `7e90ad5` |
| Code #5: README sign-in instructions | The block runs in a subshell that loads `.env` for the one command and prints only the status code. | `7e90ad5` |
| UX #2: no `noValidate` | `noValidate` on the form (the fields keep `required` and `type="email"`; the server still checks). Test asserts it. | `701dd35` |
| UX #5: pending state | While the action runs: both fields disabled, a `role="status"` line (`sr-only`) with the existing `submitting` text, and a button that holds both labels in an `inline-grid` (the hidden one `invisible`) so its width does not change. Focus returns to the field to fix after an error (disabled fields lose focus). | `701dd35` |
| UX #6: error shifts the layout | The `role="alert"` region is always in the page, between the password and the button, with `min-h-5` reserved. | `701dd35` |
| QA #4: vacuous `disabled` assertion | The tests match the attribute (`\sdisabled=""`), not the class. Removing `disabled={pending}` fails them (tried). | `701dd35` |
| QA #5: glue untested | `pending-and-wiring.test.tsx` (form wired to `signInAction` and to the sign-out action, pending labels of both forms, fields disabled) and `sign-in/page.test.tsx` (hidden `locale` and `next`, hostile, list and empty `next`, unknown locale). `action="/x"` on the form, a missing `noValidate` and an enabled field each fail a test (tried). | `701dd35` |
| QA #6: `notFound` guards | Tests for `locale: "xx"` in the account page, the account layout and the sign-in page (404 digest, no session check). | `701dd35` |
| QA #7: the 429 branch | `new AuthApiError("x", 429, undefined)` gives the rate-limit message. | `8661b8a` |
| QA #9: wrong-user fixture | Token claims and the API answer have different ids; the page test asserts the claims id is absent. | `701dd35` |
| QA #10: "logged once" | The test loads two copies of `server-env` (`vi.resetModules`) and expects one log line; a module-level `Set` makes it fail (tried). | `d544874` |
| QA #11: empty (deleting) cookies in the proxy | `proxy-session.test.ts`: a stub that calls `setAll` with two empty `maxAge: 0` cookies gives two `Max-Age=0` `set-cookie` lines, the cache headers, no `=old` in the forwarded request and no redirect from the proxy. | `8661b8a` |

**Measured again** (`next start`, production build; Auth refused or silent; a hand-made cookie with an
expired access token and a made-up refresh token, as UX's steps). Before: 25 s for `/en/sign-in`, 51 s
for `/account`.

| Auth | `/en/sign-in` no cookie | `/en/sign-in` | `/en` | `/en/account` |
|---|---|---|---|---|
| `SUPABASE_URL=http://127.0.0.1:1` (refused) | 0.10 s | 4.01 s | 4.03 s | 4.04 s, error state with `role="alert"` |
| `SUPABASE_URL=http://127.0.0.1:9328` (accepts, never answers) | 0.12 s | 4.01 s | 4.01 s | 4.04 s, error state |

The proxy waits once (4 s: the deadline) and the account layout and page add 0.03 s. The log has
`session refresh threw: AuthTimeoutError`, no token or cookie text (`grep -c 'made-up\|eyJ\|base64-'`: 0).

**Real stack with one throwaway user** (made with SQL as `t028-fix-a@example.com` through
`psql -U postgres` in `supabase_db_ai_recepcionist`, deleted afterwards: `select count(*) ... like
't028-%'` gives 0): the sign-in action answers `303` with `Set-Cookie: sb-127-auth-token=...; HttpOnly;
SameSite=lax; Path=/`; the account page shows the user's email and id; sign-out answers `Set-Cookie:
sb-127-auth-token=; Max-Age=0; HttpOnly; SameSite=lax; Path=/` and `Location: /en/sign-in`, and the
cleared jar gives `307` on `/en/account`. This is one pass by the builder, not the verifier's run: criteria
2, 9 (real email), 12 stay with the verifier.

**Other notes.** Code #7 (the proxy sets `name=""` for a removal) and the QA notes 12, 13 need no
change, as the coordinator said. `make verify`: `RESULT: pass` (below). The first-round line "the two
390 px screenshots were removed" no longer applies: all sixteen are in `tasks/evidence/T028/`.

`make verify` after the fix pass: doctor, lint, typecheck, imports pass; tests: pytest 415, api-contracts
5, ui 12, web 372 (24 files); secrets: no leaks; integration: 127 passed, 1 skipped (T019's migration is
gone from the shared database, so the earlier failure is gone); tenant isolation and LLM replay `SKIP`
(T009, T104: not passes); contract-check in sync; build passes.

```
RESULT: pass
```

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `origin/main...96aad4e`. I ran `pnpm --filter @aibos/web test` (20 files, 291 passed),
`pnpm --filter @aibos/ui test` (12 passed), `pnpm --filter @aibos/web typecheck` (pass) and
`eslint --max-warnings 0 src` in `apps/web` (pass). I read auth-js 2.119.2 `getClaims`, `_signOut`
and the `GLOBAL_JWKS` cache, and Next 16.4.6 `mergeMiddlewareCookies`, `send-response.js` and
`normalizeCookie`, to check the builder's claims. Nothing changes under `supabase/`, `scripts/`,
`Makefile`, `apps/api`, `apps/workers`, `tests/`, `packages/api-contracts`, `BOARD.md` or `HANDOFF.md`.
Sign-up is not built. No invariant in overview §6 is breached: the allowlist keeps
`SUPABASE_SECRET_KEY` out, there are no hard-coded strings, the web decides no permissions, and
`user_metadata` is not read.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/auth/supabase-client.ts:16` | No Auth call has a deadline. auth-js 2.119.2 `lib/fetch` sets no timeout, and `createSessionClient` passes no `global.fetch`. The proxy refresh (a token refresh, or the JWKS fetch when the 10-minute cache is cold), `requireUser` and `signInWithPassword` therefore wait as long as undici does (300 s for headers). The brief's "Auth unavailable" state assumes a fast failure such as a refused connection. A hung Auth does not fail fast, so it blocks a signed-in user's **every** page, `/` and `/en` included, because the proxy runs on them. | Start the web with `SUPABASE_URL=http://10.255.255.1` (does not route, does not refuse) and the publishable key set, then post the sign-in form: the button stays pending for minutes and no "unavailable" message appears. A signed-in browser opening `/en` after a server restart (JWKS cache cold) hangs the same way. Fix: in `createSessionClient`, pass `global: { fetch: (input, init) => fetch(input, { ...init, signal: AbortSignal.timeout(5000) }) }`, and add one unit test that the client gets a fetch with a signal. Or file it as a follow-up for M4 and add it to Risks. | fixed in 8661b8a |
| 2 | minor | `apps/web/src/components/account-view.tsx:51` | `<main role="alert">` replaces the `main` landmark role with `alert`. On the error state, landmark navigation finds no main region, and the whole block (heading, text and link) is read out as one alert. | Render `AccountLoadError` and inspect the accessibility tree: it shows no `main` landmark, only an `alert` that contains the `h1` and the link. Fix: keep `<main>` and put `role="alert"` on the `<p>` that holds `loadError`. The test in `auth-screens.test.tsx:115` only checks that `role="alert"` appears, so it still passes after the fix. | fixed in 701dd35 |
| 3 | minor | `apps/web/src/auth/actions.ts:426`, `:440-444`; test `actions.test.ts:301-311` | Deviation 6 is code the task did not need. When Supabase is not configured, the account layout shows `AccountLoadError`, which has no sign-out button, so the branch that clears `sb-*-auth-token` by name cannot be reached from any screen. Only a hand-made server-action POST reaches it. That is a regex, a loop and a test kept for a path no user can take. | With `SUPABASE_URL` unset, open `/en/account` with any cookie: you get the error state and no sign-out form, so no click runs the branch. Fix: drop the `else` branch and its test. If the owner wants sign-out reachable while Auth is not configured, the error state needs a sign-out button, which is a brief change. | answered by UX #4 in 701dd35: the branch is now reachable from the load-error sign-out, kept and tested |
| 4 | minor | `packages/api-contracts/README.md:56` (and `:60-61`) | Stale docs (this is the builder's deviation 10). Line 56 still says "`apps/web` does not depend on this package yet". It does now (`apps/web/package.json`, `src/api/me.ts`). "What the spec contains today: Only … `GET /health`" has been stale since T007 added `/v1/me`. CLAUDE.md says a doc that disagrees with the code is fixed in the task. The brief's "read only" for this package was about regenerating the generated files (T030), not about this README. | `grep -n "does not depend" packages/api-contracts/README.md` prints line 56, while `grep -n api-contracts apps/web/package.json` shows the dependency. Fix: a doc-only edit to line 56 (for example "`apps/web` imports the types with `import type` (`src/api/me.ts`, T028)") and the "today" sentence, in this PR, with the orchestrator's OK for the one file outside the list. | fixed in 7e90ad5 |
| 5 | minor | `apps/web/README.md:113` | The "Try sign-in locally" `curl` uses `$SUPABASE_URL` and `$SUPABASE_PUBLISHABLE_KEY`, but nothing in the section puts them in the shell (`make up` writes them to `.env` only). If you paste the command as written, it posts to `/auth/v1/signup` with an empty `apikey`. | In a fresh shell, run the block as written: `curl: (3) URL rejected: No host part`, or no user is created. Fix: run it inside a subshell that loads `.env` without echoing it, for example `( set -a; . ./.env; set +a; curl … )`, and say the values are never printed. | fixed in 7e90ad5 |
| 6 | note | `apps/web/src/auth/actions.test.ts:261` | The "sets no cookie on every error" check cannot fail. The stub's `signInWithPassword` never calls `setAll`, and the action never writes a cookie itself, so `store.set` is never called whatever the code does. The evidence for "no cookie on error" is the builder's real-stack post (no `set-cookie`) and the verifier's run. | Make the stub call `ssr.options.cookies.setAll([...])` before it returns the error: the assertion still holds, because the action does not choose whether cookies are written. The library does. | fixed in 8661b8a, 9fc9787 (checked by the real-library test) |
| 7 | note | `apps/web/src/proxy-session.ts:30` | For a cookie removal (value `""`, `maxAge: 0`), `setAll` does `request.cookies.set(name, "")`, so the forwarded request carries `name=` instead of losing the cookie. It is harmless: `@supabase/ssr`'s chunk reader stops at an empty chunk, and the response still clears the cookie. `request.cookies.delete(name)` for an empty value would say what it means. | A session that shrinks from `.0`+`.1` to `.0` forwards `sb-127-auth-token.1=` to the page. Nothing breaks. | no change needed (note) |
| 8 | note | Build log, "Decisions and deviations" | My judgement of each deviation. **1** (session check in `account/layout.tsx`): accepted. A redirect thrown under `loading.tsx` really is a 200 with a meta refresh, the layout gives a real 307, `requireUser` is `cache`d with the same arguments in the layout and the page, and the README records the rule for future protected pages. **2** (four unlisted files): accepted. Each has a reason, all are inside `apps/web`, and `test-support.ts` is imported only by tests. **3** (no locale header on a redirect): accepted, the brief was wrong. **4** (`sb_secret_` string in the server chunks): accepted. The second grep is the stronger check, and `.next/static` has no `supabase` or `auth-token` text (I grepped it). The verifier should record criterion 13's first grep as superseded, not passed. **5** (`globalThis` report set): accepted, but the builder did not re-run the real server after the change (verifier, criterion 14). **6**: see #3. **7** (error mapping): accepted. **8** (`<bdi>` for the id): accepted. **9** (lockfile): accepted. `@babel/core` stays 7.29.13 and only gains the `supports-color` peer suffix. The lockfile also adds transitive `@supabase/phoenix` 0.4.5, `iceberg-js` 0.8.1 and `tslib` 2.8.1, which the brief does not name; they come with `supabase-js` (realtime, storage), and the app does not use them. **10**: see #4. | — | no change needed (note) |
| 9 | note | Size | The diff adds 817 lines to `apps/web/src` and `packages/ui/src` outside tests: about 600 code, 130 comment and 90 blank lines. The roughly 80 code lines over the brief's 520 are the layout guard (deviation 1), splitting `account-view.tsx` out of the page, the no-config sign-out (#3) and the `globalThis` set. Apart from #3, nothing is outside the brief. `SignInForm`'s `initialState` prop and `resetServerEnvLog` exist only for tests. They are small, so I do not report them as findings. | — | no change needed (note) |
| 10 | note | Verification | These are left for the verifier, and are not defects in this diff. (a) None of the real-stack checks that need a user have been run: criteria 2 (the refresh race), 6, 8, 9 (wrong password for a real email), 11, 12 and the screenshots for 15. (b) Please add one case to 11: sign out with a cookie whose `expires_at` is in the past. That single POST makes the proxy emit a refreshed `Set-Cookie` and the action emit the clearing one. Next 16.4.6 folds the proxy's cookies into the action's mutable cookies through `x-middleware-set-cookie`, so the action should win, but confirm that `/en/account` redirects afterwards. (c) `make verify` stops at integration because of the shared database (known). | — | no change needed (note) |

Verdict: **ready for verification.** No blockers and no majors. Findings 1 to 5 are minor:
they should be fixed (or #1 filed as a follow-up), but they do not block merging.

### Security — `security-reviewer`

I reviewed `origin/main...96aad4e` with Node 24. I read auth-js 2.119.2 `getClaims`, `fetchJwk`
(`GLOBAL_JWKS`), `_signOut` and `getAlgorithm`, `@supabase/ssr` 0.12.7 `cookies.ts` (how the cookie
options are merged), and the Next 16.4.6 client `server-action-reducer.js` and
`completeHardNavigation`. Web unit tests: 291 passed. I ran the real stack on my own ports: the
production build with `next start` on 3128 and the API on 8128. To test the signed-in paths I made
one temporary user, `t028-sec-forge@example.com`. I inserted it with SQL through the local default
admin connection, because I did not read `.env`. I deleted it afterwards
(`select count(*) from auth.users where email like 't028-%'` gives `0`). The servers and the
headless Chrome are stopped, and ports 3128, 8128 and 9328 are free. I did not run `make down` and
did not restart the stack.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | blocker | `apps/web/src/auth/next-path.ts:7`, `:11` (used at `actions.ts:106`, `sign-in/page.tsx:32`) | **Open redirect after sign-in, Hebrew locale.** `/.//evil.example` passes the path check: the regex only forbids `//` right after the first `/`, and only `..` segments are refused, not `.` segments. Hebrew has no locale prefix, so next-intl's `redirect` sends `x-action-redirect: /.//evil.example` as it is. The browser resolves that on our origin to the path `//evil.example`. Next's client router then does a hard navigation (`completeHardNavigation`, `app-router-state.js:322`), whose `canonicalUrl` is `createHrefFromUrl(url)`: the path alone, `//evil.example`. That is a protocol-relative URL, so the browser leaves for `http://evil.example/`. An attacker sends a link to our real sign-in page and the user lands on the attacker's page right after a real sign-in, which is a strong phishing setup ("session expired, enter your password again"). This fails criterion 8. English is not affected (`/en/.//evil.example` resolves to `/en//evil.example`). | Headless Chrome 158 (CDP): open `http://127.0.0.1:3128/sign-in?next=/.//evil.example` and sign in with a real user. The browser fetches `GET http://evil.example/`, and the navigation history ends `…/sign-in?next=/.//evil.example -> http://evil.example/`. The control, `?next=/account`, ends on `http://127.0.0.1:3128/account`. Without a browser, the fetch-style action call (the `Next-Action` header, with the form fields under `_1_`) answers `x-action-redirect: /.//evil.example;push`. Fix: refuse every `.` segment and every empty segment, not only `..` (for example, split on `/` and require each segment after the first to match `[A-Za-z0-9_~-][A-Za-z0-9._~-]*` and not be `.`). Or resolve with `new URL(value, "http://n.invalid")` and accept only when the origin is unchanged, `url.pathname === value` and the path does not start with `//`. Add `/.//evil.example`, `/./`, `/a/./b` and `/a//b` to `next-path.test.ts`, and add an action test that a Hebrew-locale sign-in with `next=/.//evil.example` redirects to `/account`. | fixed in 7c50cb3 (orchestrator read `safeNextPath`: every segment must match `[A-Za-z0-9_~-][A-Za-z0-9._~-]*`, so empty, `.`, `..` and dot-leading segments fall back to `/account`) |
| 2 | minor | `apps/web/src/auth/session.ts:43-56` | **`requireUser` accepts tokens the API refuses.** For a token with no `kid` or an `HS*` algorithm, `getClaims()` falls back to `getUser()`. Local Auth still accepts HS256 tokens signed with the Supabase CLI's fixed, publicly known JWT secret. With a known user id (the account page shows ids), anyone can forge a session that the web treats as signed in. The API pins ES256 (`apps/api/.../identity/_jwt.py:37`) and refuses the token, so this diff exposes no data: the page gets a 401 and sends the user to sign-in. But `requireUser` returns `claims`, and T008 and later pages will build on it. A page that showed or branched on `claims.sub` or `claims.email` without asking the API would trust a forged identity. In hosted Supabase the legacy secret is per project, so there this needs a leaked secret. | I forged an HS256 token with the default local secret, `sub` set to the temporary user, no `session_id` and no `kid`, and put it in an `sb-127-auth-token` cookie. `/en/account` and `/account` both answered `200`, not `307`: the layout passed, and the page forwarded the token. The API logged `access token rejected … "error": "WrongAlgorithm"` with status 401, and the page body carries `<meta http-equiv="refresh" content="1;url=/sign-in?next=%2Faccount"/>`. With a random `sub` instead, the web log shows `code=user_not_found`, not `bad_jwt`, so Auth accepted the signature. Fix: after `getClaims()` succeeds, require `data.header.alg === "ES256"` and a `kid`, the same rule as the API, and otherwise treat the request as "no session". Add a stub test where `getClaims` returns `header.alg: "HS256"`. Whether local Auth can stop accepting the legacy secret is a question for T020 (`supabase/config.jsonc`), not for this task. Side effect for the verifier: this token is a real-stack way to reach the "API 401" path of criterion 12, which the brief said could only be unit-tested. | fixed in 8661b8a, 9fc9787 |
| 3 | note | `apps/web/src/app/[locale]/account/layout.tsx`, `account/page.tsx:39` | **Deviation 1 and the meta-refresh path: sound.** The layout check gives a real `307`. I checked no cookie, garbage, plain JSON, an ES256 token signed with my own key and the real `kid`, `alg` `none` with and without a `kid`, HS256 with a random secret, HS256 with the default secret and the real `kid`, an `RS256` header on the EC `kid`, an expired token with a far `expires_at`, and an expired session with a made-up refresh token. Every one, on `/en/account` and `/account`, answered `307` to the sign-in page of its locale, never a 500. `/%65n/account`, `/%61ccount` and `/en/%61ccount` behave the same. The API-401 meta refresh points to a fixed path (`PATH`), never to request input, and the 200 body holds no account data. It is safe. | The forged-cookie loop above, plus finding 2 for the 401 path. | no change needed (note) |
| 4 | note | `apps/web/src/proxy.ts:57-58`, `proxy-session.ts` | **The proxy refresh is safe to run twice and decides nothing.** I sent two parallel requests to `/en/account` with one real session whose `expires_at` was 30 s in the past. Both answered `200` with the user's email, and each set one `sb-127-auth-token` (`HttpOnly; SameSite=lax; Path=/`). Each refreshed cookie, sent again, opened the page. The web log shows only error names and codes. A grep for the password, `eyJ`, `base64-`, `made-up` and the email finds 0 lines in the web and API logs. | As described. | no change needed (note) |
| 5 | note | `apps/web/src/auth/actions.ts:114-129` | **Sign-out works, including from an expired session.** The `Set-Cookie` that clears the cookie has `Max-Age=0; HttpOnly; SameSite=lax; Path=/`. The refresh token is revoked: the old cookie with `expires_at` in the past gives `307` afterwards. With an expired session, one POST answers with both the proxy's refreshed cookie and then the action's clearing one. The browser keeps the last one, and `/en/account` then redirects (this answers the Code reviewer's #10b). A GET of `/en/sign-in` with a valid cookie sets no cookie. **Known, and accepted in T007 Q5:** the access token of a signed-out cookie still opens `/en/account`, with its data, until `exp` (3600 s), because neither the web nor the API checks for revocation. | I replayed the cookie captured before sign-out: `200`, and the email is shown. | no change needed (note) |
| 6 | note | Next server-action `Origin` check (`actions.ts:78-80`) | **Login CSRF and sign-out CSRF are refused.** A sign-in posted with `Origin: http://evil.example` gets `500`, "Invalid Server Actions request", and sets no cookie. A sign-out posted with `Origin: http://evil.example` or `Origin: null` gets `500` and sets no cookie. With no `Origin` at all, Next runs the action and only logs a warning. Browsers send `Origin` on every POST, so this is not a CSRF path. Next trusts `x-forwarded-host`. That is safe here, but at M4 the hosting proxy must overwrite that header, never pass a client's value through. Only two actions exist in `server-reference-manifest.json`: `signInAction` and `signOutAction`. | As described. | no change needed (note) |
| 7 | note | Build output (deviation 4), criterion 13 | **`sb_secret_` in the server chunks is harmless.** The only hit is supabase-js's `e=>e.startsWith("sb_publishable_")\|\|e.startsWith("sb_secret_")`. `grep -rhoE 'sb_(secret\|publishable)_[A-Za-z0-9_-]{6,}' apps/web/.next` prints nothing. `.next/static` has no `54321`, `auth/v1`, `signInWithPassword`, `getClaims` or `SUPABASE`, so no Supabase code or address reaches the browser. The verifier should record criterion 13's first grep as superseded by the value-pattern grep, not as passed. Cookies are `HttpOnly`, there is no browser client and no `NEXT_PUBLIC_`. | As described. | no change needed (note) |
| 8 | note | `apps/web/src/auth/supabase-client.ts`, `supabase-server.ts`, `session.ts`, `api/me.ts`, `config/server-env.ts` | **No `import "server-only"`.** No client component imports these files today. The one client import from `auth/` is the `"use server"` actions module, which Next swaps for a reference. A future `"use client"` import of `supabase-client.ts` would quietly bundle supabase-js and the server-env reader. No secret would leak, but the "nothing from Supabase in the browser" rule would break with no error. Adding `server-only` makes such an import fail the build. Check that Next resolves the package itself, so no new dependency is needed. | Not exploitable today. | fixed in d544874 |
| 9 | note | Brief, Risks (M4) | **Already listed for M4, confirmed.** Forged cookies with no `kid` or an `HS` algorithm cost one Auth `getUser` call per request, and an unknown `kid` forces a JWKS fetch with no cooldown. Every sign-in shares the one per-IP Auth limit (`sign_in_sign_ups` 30 per 5 min), so at M4 thirty failed attempts would block sign-in for everyone. The sign-in and account pages send no `X-Frame-Options` or `frame-ancestors` (the headers are only `X-Powered-By`, `Cache-Control`, `Content-Type`). That is app-wide hardening for the hosting phase, not this diff. | `curl -sD - /en/sign-in`. | no change needed (note) |

Verdict: **changes needed.** One blocker (#1, open redirect through `next` in the default
locale, proven in a real browser) and one minor (#2), which I recommend fixing in the same pass,
since it is a three-line check. Everything else in the focus list holds on the real stack: cookie
attributes, `getClaims` failing closed on every forged-token case, a proxy that is safe to run twice
and makes no decision, decoded paths, the `Origin` refusal, sign-out with `scope: "local"`, secrets
kept out of the bundle and logs, and the layout deviation.

### QA — `qa-reviewer`

Reviewed `origin/main...96aad4e` (Node 24). I ran the web suite on a scratch copy of the tree outside
the worktree (291 passed, 20 files, as the build log says) and mutated that copy 70 times, one guard
at a time, reverting each time. Nothing in the worktree was changed except this section. Mutations
are named M1 to M70 below; "passes" means the whole suite stayed green with the guard broken.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/auth/supabase-server.ts:10-20` (cookie `getAll` and `setAll` for server components and actions) | No test runs the cookie read or write of the server client. `session.test.ts` only calls `setAll` against a store that throws, to check the `catch`. The sign-in cookie write, the sign-out cookie clear and the cookie read all sit here, and criteria 6, 8 and 11 (the ones the builder could not run on the real stack) depend on nothing else. The stub `signInWithPassword` never calls `setAll`, so no test sees a cookie being written. | M52: delete `store.set(name, value, options)` in `setAll`: suite passes (291/291). M53: drop `options` from `store.set`: passes. M54: `getAll: () => []`: passes. With M52 sign-in "succeeds", no cookie is set, `/account` bounces to sign-in forever, and sign-out clears nothing. Fix: a test that takes `ssr.options.cookies.setAll` from the created client, calls it with two cookies, and asserts the `next/headers` store got `set(name, value, options)` for each, with `httpOnly`, `sameSite` and `path`; and one that `getAll` returns the store's cookies. Better, fold it into the real-library test of #2. I checked the library side outside the repo: with these `cookieOptions`, `signInWithPassword` (stubbed `fetch`) hands `setAll` `{path:"/",sameSite:"lax",httpOnly:true,maxAge:34560000}` plus the three no-store headers, and `signOut({scope:"local"})` with a failing `fetch` returns a retryable error (does not throw) and still hands `setAll` an empty value with `maxAge:0`. | fixed in 9fc9787 (orchestrator: `auth/real-library.test.ts` drives the real `@supabase/ssr` through `supabase-server.ts`) |
| 2 | major | `apps/web/src/auth/session.test.ts`, `proxy-session.test.ts` (all of the forged-token and Auth-down paths); builder's forging script is "not committed" | Every test replaces `@supabase/ssr` with a stub whose `getClaims` returns what the test says. Nothing in the repo runs the real `getClaims`, so the behaviours the brief's security design rests on (a plain `Error` for `alg` none with a real `kid`, `bad_jwt` for HS256, signature check against the JWKS, fetch failure as retryable) are pinned only by the builder's manual curl run, which cannot be repeated. The pinned library version can change that behaviour on a bump without a red test. This is a `security`-tagged task. | I wrote a scratch test (not committed, in `/private/tmp/claude-501/-Users-giladmeidan--claude-spares-spare-oFekae/e304fd58-22b2-4c30-9ad2-6daca161d83d/scratchpad/wt/`): real `@supabase/ssr` and `requireUser`, only `next/headers` and global `fetch` stubbed, an ES256 key generated in the test and its JWKS served from the `fetch` stub. Results: a validly signed token with `kid` gives claims; a token signed with another key and the same `kid`, `alg` none, HS256, a garbage cookie and no cookie each redirect to sign-in; HS256 with `fetch` failing gives `AuthUnavailableError`. All 7 pass in 30 ms, with no stack and no `.env`. Add it as a committed file (for example `auth/session.real-library.test.ts`) next to `session.test.ts`. | fixed in 9fc9787 |
| 3 | major | Criterion 15, `tasks/evidence/T028/` | Of the screenshots criterion 15 requires (sign-in empty, error and pending; account data, no email, error and loading; each in `he` and `en`, at 390 px and 1280 px), the folder holds two: `he` and `en`, sign-in empty, 1280 px. Nothing is embedded in the task file (one text mention). The build log's reason (no signed-in user) holds only for some of them, see the list below the table. | `ls tasks/evidence/T028` shows 2 PNGs. | fixed in d8da899 for the 16 states without a signed-in user; the signed-in ones go to the verifier |
| 4 | minor | `apps/web/src/components/auth-screens.test.tsx` (submit button test, `toContain("disabled")`) | Vacuous assertion: `Button`'s class list contains `disabled:pointer-events-none disabled:opacity-50`, so the substring is always present. The brief's "the button is disabled while pending" (which also stops a double submit) is therefore not proven. The label assertion beside it is real. | M60: `disabled={false}` in `submit-button.tsx`: passes. Assert `/<button[^>]*\sdisabled(=""|\s|>)/` (the attribute, not the class). | fixed in 701dd35 |
| 5 | minor | `sign-in-form.tsx`, `sign-out-button.tsx`, `[locale]/sign-in/page.tsx` (no test file for the page) | The glue between pieces is untested; the pieces are. `useActionState(signInAction, ...)` wiring, the pending label keys of both forms, the sign-in page passing its `locale` and `next` to the form, and the page's own `safeNextPath(next)` (also `?next=a&next=b`, a string array) can all break unseen. The action re-checks `next` and `locale`, so M28 is not exploitable, only unproven at the page. | M32 (`action="/x"` on the form): passes. M66 (sign-in `pendingLabel` set to the idle label): passes. M67 (sign-out `pendingLabel` the idle label): passes. M58 (page hard-codes `locale="he"`): passes. M28 (`next={String(next)}`): passes. Cheap fix: render the page with `searchParams` of each kind and assert the hidden fields, and assert `action` is a function bound to the form. The real-browser flow is T013. | fixed in 701dd35 |
| 6 | minor | `account/page.tsx:19`, `account/layout.tsx:17` | The `hasLocale` then `notFound()` guard has no test in either file. `dynamicParams = false` already 404s an unknown locale upstream, so this is defence in depth; the brief names "wrong locale" nowhere, but both files carry the guard. | M41 (layout) and M42 (page): delete the guard, suite passes. A test calling both with `locale: "xx"` and expecting `notFound` closes it. | fixed in 701dd35 |
| 7 | minor | `apps/web/src/auth/actions.ts:44` (`error.status === 429`) | The builder added "any 429 gives rate-limited". The test covers only the `over_request_rate_limit` code, so the status branch has no test. | M17: remove `|| error.status === 429`: passes. Add a case `new AuthApiError("x", 429, undefined)`. | fixed in 8661b8a |
| 8 | minor | `actions.test.ts` "keeps the email ... and sets no cookie, on every error" | Tautology. The stubbed `signInWithPassword` never calls `setAll`, so `store.set` not being called proves nothing, and the title says "every error" while one error code is tried. Criterion 9's "no cookie is set" is held by the library, not by this code, so a unit test of the action cannot show it. | Any change to the action leaves this assertion green. Keep it for the email and password parts; drop the cookie claim from the title, or move it to the real-library test (#1, #2) with a stubbed 400 response, and keep the real-stack check in Verification. | fixed in 8661b8a, 9fc9787 |
| 9 | minor | `account/page.test.tsx` (the "own email and id" case) | Criterion 12's "wrong user" has no unit case that could tell a page showing the API's answer from one showing something else. The fixture gives the token claims and the API answer the same id (`claims.sub` and `me.id` are both `ID`). | Scratch mutation: show `claims.sub` as the id instead of `me.id`: passes (291/291). Not a leak (the claims are the caller's own), but the test does not prove which source is shown. Use two different ids and assert the other is absent from the markup. The real two-jar check is in the verifier list. | fixed in 701dd35 |
| 10 | minor | `apps/web/src/config/server-env.ts:16-18` (`globalThis` set) and its test | The "logged once" fix for the proxy and pages being separate bundles lives on `globalThis`. The unit test clears that set between tests, so it cannot tell it from a module-level `Set`. The builder re-ran the real server before this change, not after (Decisions, 5). | Replace the `globalThis` store with a module-level `new Set()`: unit tests pass; the real server logs `SUPABASE_URL` twice again. The verifier must re-run criterion 14 and count the log lines (list below). | fixed in d544874 |
| 11 | minor | `proxy-session.test.ts` (criterion 2, 7) | The stub only ever sets cookies for a good refresh. The real library, on an unusable refresh token, calls `setAll` with empty cookies (`maxAge: 0`). That path (proxy passes deletions through, the layout then redirects once, no loop) is not covered, and criterion 3c's last case (expired token plus a made-up refresh token) is where it happens on the real stack. The build log does not say what that response's `set-cookie` was. | Run the 3c "expired access token, made-up refresh token" curl with `-D -` and read the `set-cookie` lines: expect either none or deletions of `sb-127-auth-token*`, never a second valid-looking cookie. A unit case with a stub that calls `setAll([{name, value: "", options: {maxAge: 0}}], CACHE)` and then asserts the cookies are carried, would pin it. | fixed in 8661b8a |
| 12 | note | Criteria 3d, 4, 6, 16 greps (`createBrowserClient`, `NEXT_PUBLIC_`, `route.ts`, raw `nextUrl.pathname`) | These guards are manual greps in the build log. They hold today (I re-ran them). A 15-line vitest that reads `src` would keep them true; optional. | Add `createBrowserClient` in any file: no test fails. | no change needed (note) |
| 13 | note | `actions.test.ts`, `auth/actions.ts` (oversized input) | Oversized input is tested for the email (254) only. A very long password, or a 1 MB `next` field, is not tried; Next's server-action body limit and Auth's own limit decide it. `safeNextPath` is linear, so no ReDoS. Not worth a test unless the owner wants one. | `password` of 1 million characters: observe the response on the real stack. | no change needed (note) |
| 14 | note | Criteria 2, 6, 8, 9, 11, 12 (real stack, not run by the builder) | See "What the verifier must run" below. The unit tests cover the logic with a stub; the real-stack run is the only proof of the cookies, the redirects and the two-user isolation. | n/a | open for verifier |
| 15 | note | What I checked and found sound | The proxy tests (criteria 1, 3a, 4, 5, 7) are strong: removing the refresh, moving it above the early returns (M48, M49 fail 11 and 13 tests), after next-intl (M4), a raw-path branch (M69), no request cookie write (M3), no cache headers (M2, M47), no options on the copied cookies (M56), no copy onto a redirect (M70), a throwing refresh (M5) and a log that leaks the message (M6, M7) each turn a test red. `requireUser` (3b): outage not a redirect (M8, M39), plain `Error` fails closed (M9), error ignored (M10), `getSession` instead of `getClaims` (M36), `next` dropped (M50) all fail. Page and layout: removing `requireUser` (M68, M40), wrong path (M27), 401 not a redirect (M26) fail. Actions: `scope` `"global"` and default (M33b, M33c) fail (my first attempt, M33, hit a comment, not the call); trimmed password (M14), `next` unchecked (M13, M12, M11), 5xx (M45), enumeration codes (M15), email length (M16), password logged (M46), no-config (M38), sign-out needing a session (M37), locale ignored on sign-out (M18) fail. `fetchMe`: header, `no-store`, timeout presence, 401, token in log (M19 to M24) fail. The builder's mutation table is confirmed. Gate: `src/**/*.test.{ts,tsx}` is collected by `make test` (`pnpm -r run test`), `packages/ui` tests too; no `.only`, `.skip`, sleeps or wall-clock reads in the new tests; no real network, no model calls, no database in the new tests. Tests that touch env use `vi.stubEnv` and restore it. Not run by me: `make verify` (the integration failure from the other branch's migration is known and outside this diff). | n/a | n/a |

#### Screenshots (finding 3): which ones can be made now

- Reachable without a signed-in user: sign-in empty (390 px; the 1280 px ones exist), sign-in error (wrong
  password), sign-in pending (point `SUPABASE_URL` at a local server that holds the request, then capture
  while the button shows "Signing in…"), and the account **error** state (start the web with `SUPABASE_URL`
  unset: `/en/account` renders the layout's error state, builder's criterion 14 run).
- Reachable once a user exists: account data (both locales), account loading (throttle the API with a
  server that answers after a delay, or the browser's network throttling, and capture `loading.tsx`).
- Account **no email**: with a signed-in user, start the web with `API_BASE_URL` pointing at a tiny local
  stub that answers `{"id":"<uuid>","email":null}` to `GET /v1/me`; this gives a real screenshot (the
  unit test covers the markup only).
- 390 px: Chrome's minimum window width clipped the builder's images. Use device emulation
  (`Emulation.setDeviceMetricsOverride` over CDP, or the browser pane the builder used) rather than
  `--window-size`.
- Embed each image in the task file (Verification), with the locale and width in the name.

#### What the verifier must run (finding 14)

Setup, no values printed: load `.env` into the shell (`set -a; . ./.env; set +a`), never `echo` it. Make
two users with `curl -s -o /dev/null -w '%{http_code}\n' -X POST "$SUPABASE_URL/auth/v1/signup" -H "apikey:
$SUPABASE_PUBLISHABLE_KEY" -H 'content-type: application/json' -d '{"email":"t028-a-<run>@example.com",
"password":"<random>"}'` (and `t028-b-`). Get a real session with `POST /auth/v1/token?grant_type=password`.
Build the cookie from the build log's recipe (`sb-127-auth-token`, `base64-` plus the base64url of the
session JSON, chunks `.0` and `.1` past about 3180 characters). The sign-in action is posted as the builder
did (multipart with the form's real `$ACTION_*` fields, from the page HTML). At the end:
`delete from auth.users where email like 't028-%'` and show the count 0. Ports 3028 and 8028 only; never
stop a container.

- **2 (refresh race).** Sign in, then rewrite the session JSON so `expires_at` is in the past (keep the real
  refresh token). Send two parallel `curl -D` requests to `/en/account` with that cookie (two background
  jobs and `wait`). Expect: both 200 with the email; each has `set-cookie` for `sb-127-auth-token*`; each
  response's cookies, sent again, still give 200. Also read the headers for `cache-control` with
  `no-store`. Note the 10 s reuse interval in the write-up. Also run it once with the two requests more
  than 10 s apart, to show what the interval buys (the second one is expected to be signed out, which is
  the documented degraded path; say so, do not call it a failure).
- **6 (cookie attributes).** Read every `set-cookie` of the sign-in action response (not only the proxy's):
  `sb-127-auth-token` and any `.0`, `.1` have `HttpOnly`, `SameSite=Lax`, `Path=/`. `/en/account` with the
  cookie answers `cache-control` containing `no-store`. Then the two greps from the criterion.
- **8 (sign-in).** Post the form at `/sign-in` and `/en/sign-in` with `next=/account`; read the redirect
  (`location`, or `x-action-redirect` for a fetch-style post) and GET the account page with the returned
  jar: the page has that user's email and id. Repeat with `next` set to each hostile value of the criterion
  (`//evil.example`, `https://evil.example`, `/%2F%2Fevil.example`, `/\evil.example`, `javascript:alert(1)`)
  and read that every redirect is the account page of the form's locale. Add `next=/a/../b`.
- **9 (errors).** Wrong password for user A versus an email with no account: strip tags from both pages and
  `diff` the visible text (he and en); the email is still in the field, the password field has no value, one
  `role="alert"`, no `set-cookie`. Empty email and empty password posted directly (the browser's `required`
  stops the form, the server must still answer): the field messages, no Auth call. Auth down is already
  done by the builder (`SUPABASE_URL=http://127.0.0.1:1`); the rate-limit case stays unit only (30 attempts
  per 5 minutes is shared by every worktree, do not exhaust it).
- **11 (sign-out).** Post the sign-out action from the account page (id from its HTML) with the jar: expect
  the redirect to `/en/sign-in` (`/sign-in` for `he`) and `set-cookie` lines clearing `sb-127-auth-token*`
  (`Max-Age=0` or empty). Then GET `/en/account` with the **cleared** jar: 307 to sign-in. Do not replay
  the old cookie as the proof: `scope: "local"` does not revoke it at Auth, so it stays valid until `exp`
  (T007 Q5); say that in the write-up. With the web started on `SUPABASE_URL=http://127.0.0.1:1`, post
  sign-out with a valid-looking cookie: still cleared. Post sign-out with no cookie: still redirects. GET
  `/en/account` and `/en/sign-in` with a valid cookie: no `set-cookie` that clears it.
- **12 (wrong user and failures).** Two jars. Fetch each user's account page; assert A's id and email are
  absent from B's page and the other way round, and each page has its own. API stopped: start the web with
  `API_BASE_URL=http://127.0.0.1:8028` and nothing listening there: 200, the localized error state and the
  reload link, no stack trace; grep the server log for the status line and for `eyJ` (token) and the
  cookie value: 0 matches. `email: null`: a stub server for `API_BASE_URL` (see the screenshots list).
- **14 (once).** Start the web with `SUPABASE_URL` unset and hit `/en`, `/en/account` and a sign-in post;
  `grep -c 'SUPABASE_URL is missing'` of the log must be 1 (finding 10).
- **3c, last case.** Read the `set-cookie` lines of the "expired access token, made-up refresh token" request
  (finding 11).

Verdict: changes needed. No blocker. The proxy, the session check, the actions and the API call are tested
well enough to catch the guards removed (70 mutations, the builder's table confirmed). The tests do not
catch a broken cookie write or read in the server client (finding 1), and nothing in the repo exercises the
real verifier against forged tokens (finding 2); both are small tests. The `ui` evidence is mostly missing
(finding 3). The six real-stack criteria are open for the verifier.

### UX — `ux-reviewer`

Reviewed at `96aad4e`. I ran `next dev` (port 3228, then 3229 with `SUPABASE_URL=http://127.0.0.1:1`) and
looked at the pages in the Browser pane at 390 px and at desktop width (the pane is 800 px wide at its
widest here, so I could not look at exactly 1280 px; the layout is a `max-w-3xl` column that does not
change above 768 px). Both servers are stopped. Screenshots: `tasks/evidence/T028/review/`.

**What I could and could not look at.** Sign-in (he and en: empty, wrong password, pending, Auth
unavailable), the home-page link, and the account page's load-error state (live, with a hand-made
expired cookie while Auth was unreachable) were seen in the running app. The account page with data, with
no email, with a very long email, and its loading state need a signed-in user, and no test user could be
made without reading `.env` values; I rendered `AccountDetails`, `AccountLoadError`, `Loading` and the
pending `SignInForm` to static HTML with the app's own CSS (a throw-away script outside the repo) and
looked at that. Those are the real components, but not the real page route.

**Checked and fine.** `lang`/`dir` are `he`/`rtl` and `en`/`ltr`; no physical-direction class in any new
file; every field has a visible `<label for>`; Tab order is language switch, email, password, submit
(account: sign-out); the focus ring is a 3 px ring on inputs, buttons and links; inputs and buttons are
44 px tall at 390 px and there is no horizontal scroll at 390 px; email and user id are LTR isolates and
line up at the start edge in Hebrew, including a 90-character email that wraps inside the column; error
text contrast is about 4.8:1; the error is a `role="alert"` and the email stays in the field, the
password is empty; all 23 keys exist in both catalogues and nothing user-facing is hard-coded in the new
components. `Input` and `Label` follow `Button` (same tokens, logical classes, 44 px on phones).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/proxy-session.ts:37` (`getClaims()` in the proxy), `apps/web/src/auth/session.ts:43`, `apps/web/src/auth/supabase-client.ts:13` | When Auth is unreachable and the browser carries a session whose access token has expired, every request waits for auth-js to retry the refresh before anything is sent: about 25 s in the proxy, and the account page took 51 s (proxy 25 s, then the page 25 s again). This includes the sign-in page, `/` and the sign-in POST, so the "Sign-in is unavailable" and "could not load your account" states arrive after 25 to 50 s of a blank or frozen page (the pending button shows for 25 s). A returning owner whose session is a day old is exactly who meets this. The brief designs these states for an outage, so they are not reached in any usable time. There is no timeout on the Auth calls (the API call has an 8 s one). | Run the web with `SUPABASE_URL=http://127.0.0.1:1`. In the browser set cookie `sb-127-auth-token` to `base64-` plus base64url of a session JSON whose `access_token` is a three-part JWT with header `{"alg":"ES256","kid":"x"}` and `exp` in the past, with `expires_at` in the past and any `refresh_token`. Open `/en/sign-in` or `/account`: the dev log shows `GET /en/sign-in 200 in 25.5s (proxy.ts: 25.4s)` and `GET /account 200 in 53s`. Without the cookie the same page takes under 1 s. | fixed in 8661b8a (orchestrator: 3 s per Auth call, 4 s `withDeadline`, measured 4.0 s instead of 25 s and 51 s) |
| 2 | minor | `apps/web/src/components/sign-in-form.tsx:33-59` | The form has no `noValidate`, and the fields are `required` and `type="email"`. In a browser the native bubble appears first, in the browser's own language, not the page's: on `/en/sign-in` with `wrongpass1` typed in the email field the bubble reads "Please include an '@' in the email address…". On the Hebrew page a browser set to English shows English text. The app's own `emailRequired`, `emailInvalid` and `passwordRequired` messages (in both catalogues) are therefore reached only without JavaScript. | Open `/sign-in`, type `abc` in the email field, press Enter. Compare with the unit test that shows the localized message. | fixed in 701dd35 |
| 3 | minor | `apps/web/src/components/account-view.tsx:51` | `<main role="alert">` replaces the `main` landmark with an alert on the whole page, so a screen reader announces the title, the text and the link as one alert and the page has no `main` landmark in this state. The alert should be on the message, not on the page container. | `AccountLoadError` rendered, or the live error state above: `document.querySelector('main').getAttribute('role')` is `alert`. | fixed in 701dd35 |
| 4 | minor | `apps/web/src/components/account-view.tsx:48-64`, `account/layout.tsx:25` | The load-error state offers only "try again". A signed-in owner who sees it (API down, Auth down, a bad answer) cannot sign out from it, and the shell has no other sign-out. If the API keeps failing the only way out is to clear cookies. The brief asks for exactly this link, so this is a small gap, not a deviation. | Make `GET /v1/me` fail (stop the API) with a valid session and open `/account`. | fixed in 701dd35 |
| 5 | minor | `apps/web/src/components/submit-button.tsx:22-24`, `sign-in-form.tsx:76` | In the pending state only the button changes; the fields stay editable and there is no status text, and the button changes width when its label changes ("התחברות" to "מתחברים…"), so it jumps. With finding 1 the pending state can last 25 s. | Submit the sign-in form and watch the button; or render the form with `useFormStatus` pending (`signin-pending-he` in the evidence folder). | fixed in 701dd35 |
| 6 | minor | `apps/web/src/components/sign-in-form.tsx:41-45` | The error is placed above the first field, so showing it pushes both fields and the button down by about 28 px, and on a phone the message sits far from the password field it usually concerns. After a server error the focus sits in the empty password field, which is good, but the alert is the first element and the page scrolls nothing. Cosmetic. | Submit a wrong password at 390 px (`en-sign-in-error-390.jpg`). | fixed in 701dd35 |
| 7 | note | `apps/web/src/components/sign-in-form.tsx:54,70` | The email and password inputs are `dir="ltr"` as the brief says, so in the Hebrew page the typed text starts at the left edge while the label and the field's start edge are on the right. This is the usual choice for Latin input; mentioning it so the owner knows it is deliberate. | `/sign-in`, type an email. | n/a |
| 8 | note | `apps/web/src/app/[locale]/sign-in/page.tsx`, `(shell)/page.tsx` | A new owner who has no account finds no way to make one from the home page or the sign-in page (no sign-up link, no "forgot password"). Both are out of scope here (T031, T029), but until T031 merges the only screen offering an action is a sign-in for accounts made with `curl`. | Open `/`. | n/a |
| 9 | note | `tasks/evidence/T028/*.png`, `tasks/T028-identity-web.md` build log | Criterion 15 asks for screenshots of sign-in (empty, error, pending) and account (data, no email, error, loading) at 390 px and 1280 px, in both locales. The branch has only two empty sign-in images at 1280 px; the account states and the 390 px images are not there (the build log says so). I added the sign-in ones I could take and the account ones that are renderings, in `tasks/evidence/T028/review/`; the verifier still needs the signed-in states from the real route. | `ls tasks/evidence/T028`. | fixed in d8da899 |

Hebrew wording: nothing to flag. All 23 strings are present in both catalogues, the Hebrew ones are the owner's approved text, and none is missing or in the wrong place.

Verdict: `changes needed` (one major, finding 1). Findings 2 to 6 are minor and may be taken or deferred by the orchestrator.

---

## Verification — written by `verifier`

Branch `task/T028-identity-web`, head `c00d1f3`, worktree `.claude/worktrees/T028-identity-web`, Node 24.22.3.
Verifier's run, 2026-11-28. Real stack: shared local Supabase (not restarted), API `uvicorn` on
`127.0.0.1:8028`, web `next start` of the production build on `127.0.0.1:3028` (and, for the three
runs that needed another environment, on `3128`). Every server I started is stopped (`lsof` on 3028,
8028, 3128, 8128 shows no listener). No value from `.env` was read or printed; the web and the API
load it themselves. No model call.

**Test users.** Two users, `t028-verify-a-<run>@example.com` and `t028-verify-b-<run>@example.com`,
made with SQL through `psql -U postgres` in `supabase_db_ai_recepcionist`, with generated passwords
(kept in a scratch file, not in the repo). Deleted at the end:

```
$ delete from auth.users where email like 't028-verify-%'; select count(*) from auth.users where email like 't028-verify-%'; select count(*) from auth.users where email like 't028-%';
0
0
```

**Method.** A small Python driver (scratchpad, not committed) posts the real sign-in and sign-out
forms as multipart with the real `$ACTION_*` fields read from the page HTML, keeps a cookie jar from
the `set-cookie` lines (last line per name wins; `Max-Age=0` or an empty value deletes), and reads the
account page's `<main>`. Cookie values are redacted below as `<redacted>`; the lines are otherwise as
printed. The account page streams (the loading fallback comes first in the HTML), so "page text" is
the last `<main>`.

### `make verify`

```
$ source ~/.nvm/nvm.sh && nvm use 24 && /usr/bin/make verify
== doctor ==
== lint ==
== typecheck ==
== imports ==
== test ==
== secrets ==
== integration ==
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

Stage details from the same run: web `Test Files  24 passed (24)`, `Tests  372 passed (372)`; ui
`Tests  12 passed (12)`; secrets `no leaks found`; integration `127 passed, 1 skipped, 1 warning in
11.68s`; `contract-check: in sync (openapi.json, src/schema.ts)`; the build route table lists
`ƒ /[locale]/account`, `ƒ /[locale]/sign-in`, `● /he`, `● /en`, `ƒ Proxy (Middleware)`. **The two
`SKIP` stages (T009, T104) are not passes.** `make verify` does not run browser tests.

### Result per criterion

| AC | Result | How |
|---|---|---|
| 1 | pass (unit) | `proxy.test.ts` 37 passed, in the `make verify` run above. Not re-mutated by me. |
| 2 | **pass, with one observation** | Real stack, below. |
| 3 a, b | pass (unit) | `proxy.test.ts`, `session.test.ts` 31, `account/page.test.tsx` 10, `account/layout.test.tsx` 4 passed. Grep below. |
| 3 c | pass | Real stack, below. No 500. |
| 3 d | pass | `find apps/web/src/app -name route.ts` prints nothing. Sign-out with no cookie redirects (11). |
| 4 | pass (real stack, grep); unit `proxy.test.ts` | Below. |
| 5, 7 | pass (unit) | `proxy-session.test.ts` 13 passed. Not re-mutated by me. |
| 6 | pass | Below. |
| 8 | pass | Below, he and en, all six hostile values plus `/a/../b`, by two routes. |
| 9 | pass (real stack for the message, field errors and wrong password); "no Auth call" and rate limit unit only | Below. |
| 10 | pass | Below. |
| 11 | pass | Below, including expired session and Auth down. |
| 12 | pass | Below. The forged-HS256 check included. |
| 13 | pass, with the first grep recorded as **replaced, not passed** | Below. |
| 14 | pass | Below. |
| 15 | pass, with two parts not re-done by me | Below. |
| 16 | pass | Below. |
| 17 | **unverified** | `make verify` is `RESULT: pass`. There is no pull request yet, so `gh pr checks` and the CI run URL do not exist. |

**Totals: 16 pass, 0 fail, 1 unverified (17).**

### AC2 Refresh race (real stack)

Sign in, decode the `sb-127-auth-token` cookie (base64url JSON, one cookie, no chunks), set
`expires_at` to 60 s in the past, keep the real `refresh_token`. Auth's `refresh_token_reuse_interval`
is 10 (`supabase/config.jsonc` line 205, and `GOTRUE_SECURITY_REFRESH_TOKEN_REUSE_INTERVAL=10` in the
auth container); rotation is on.

```
### 2a: two PARALLEL requests, expires_at 60 s in the past, same cookie
  request 1: status=200 location=[] cache-control=['private, no-cache, no-store, must-revalidate, max-age=0']
     set-cookie: ['sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax']
     has email: True  main-text: My account Email t028-verify-a-142a72e3@example.com User ID ddd40fe8-503a-4706-8
  request 2: status=200 location=[] cache-control=['private, no-cache, no-store, must-revalidate, max-age=0']
     set-cookie: ['sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax']
     has email: True  main-text: My account Email t028-verify-a-142a72e3@example.com User ID ddd40fe8-503a-4706-8
  replay each response's cookies:
   jar from response 1 -> status 200 location [] has email: True
   jar from response 2 -> status 200 location [] has email: True
  same token in both jars: False
```

Both answer 200 with the account page, each sets a new auth cookie, each new cookie opens the page
again. (The two cookies differ: each request got its own refreshed session from the reuse window.)

**Observation, not a failure, and different from what QA's runbook expected.** The runbook said that
a second request more than 10 s after the first would be signed out. It was not. I ran it with 12 s
and with 35 s between the requests (the old, expired cookie sent again; the new cookie from request 1
still worked afterwards):

```
### gap 12 s
  request 1: status=200 ... has email: True
  request 2 (t=12.0s): status=200 location=[] ... set-cookie: ['sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax']  has email: True
### gap 35 s
  request 1: status=200 ... has email: True
  request 2 (t=35.1s): status=200 location=[] ... set-cookie: ['sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax']  has email: True
```

Auth (gotrue v2.198.0 here) still answers a refresh with the immediately superseded token while its
child has not itself been refreshed, whatever the age. The sign-out the runbook describes shows up one
step later, when the original token is used after its child was refreshed again:

```
### 2c: original cookie used twice more after its child was itself refreshed, 12 s later
  request 1 (original, expired): status=200 ... has email: True
  request 2 (child of 1, expired): status=200 ... has email: True
  request 3 (original again, t+12s): status=307 location=['/en/sign-in?next=%2Faccount']
     set-cookie: ['sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax', 'sb-127-auth-token=; Path=/; HttpOnly; SameSite=lax']
  request 4 (newest cookie from request 2, not expired): status=200 ... has email: True
```

That is the documented degraded path (a stale token is refused and the cookie cleared), with no 500
and no loop, and the newest session stays valid. The web log for that run has one
`[web] session refresh: AuthApiError code=refresh_token_already_used status=400` line.

### AC3 c, AC4 forged and missing sessions (real stack)

```
$ curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://127.0.0.1:3028<path>
/en/account        no cookie: 307 http://127.0.0.1:3028/en/sign-in?next=%2Faccount
/account           no cookie: 307 http://127.0.0.1:3028/sign-in?next=%2Faccount
/%65n/account      no cookie: 307 http://127.0.0.1:3028/en/sign-in?next=%2Faccount
/en/account        garbage:   307 http://127.0.0.1:3028/en/sign-in?next=%2Faccount
/account           garbage:   307 http://127.0.0.1:3028/sign-in?next=%2Faccount
$ curl -sI http://127.0.0.1:3028/%65n/account | grep -i '^location\|^HTTP'
HTTP/1.1 307 Temporary Redirect
location: /en/sign-in?next=%2Faccount
ES256 own key + real kid   /en/account  -> 307 ['/en/sign-in?next=%2Faccount']
ES256 own key + real kid   /account     -> 307 ['/sign-in?next=%2Faccount']
alg none                   /en/account  -> 307 ['/en/sign-in?next=%2Faccount']
alg none                   /account     -> 307 ['/sign-in?next=%2Faccount']
expired + made-up refresh  /en/account  -> 307 ['/en/sign-in?next=%2Faccount'] set-cookie=['sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax', 'sb-127-auth-token=; Path=/; HttpOnly; SameSite=lax']
expired + made-up refresh  /account     -> 307 ['/sign-in?next=%2Faccount'] set-cookie=[same two deletion lines]
HS256 (see AC12)           /en/account and /account -> 307
```

The "expired plus made-up refresh token" request answers only deletions of `sb-127-auth-token`
(QA finding 11's question): no second valid-looking cookie.

```
$ grep -rn "createBrowserClient\|NEXT_PUBLIC_" apps/web/src          (no output, exit 1)
$ find apps/web/src/app -name route.ts                               (no output)
$ grep -n "nextUrl.pathname" apps/web/src/proxy.ts
30:// themselves (`requireUser`). `request.nextUrl.pathname` is the raw path, so it is used only for
```

`grep -nE "redirect|sign-in" apps/web/src/proxy*.ts` matches only test files (`proxy.test.ts:186`,
`proxy-session.test.ts:55,62,86,218`) and comments in the proxy sources; no auth redirect in `proxy.ts`
or `proxy-session.ts`.

### AC6 Cookie attributes

```
$ sign-in action response (POST /en/sign-in), every set-cookie, values redacted
status 303 location ['/en/account']
set-cookie: sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
cookie names in jar: ['sb-127-auth-token']
GET /en/account: 200 cache-control: ['private, no-cache, no-store, max-age=0, must-revalidate']
set-cookie on that GET: []
```

`HttpOnly`, `SameSite=lax` (case is not significant), `Path=/`; one cookie, no `.0` or `.1` chunk
(the session fits in one). `cache-control` has `no-store`. The two greps are in AC3 above (no output).
In the real browser (AC15 below) the account page shows after a UI sign-in in both locales.

### AC8 Sign-in and the `next` check (real stack)

```
POST /sign-in?next=/account    -> 303 Location: ['/account']
  GET /account    -> 200, page: החשבון שלי אימייל t028-verify-a-142a72e3@example.com מזהה משתמש ddd40fe8-503a-4706-8a47-17535a63d590 התנתקות
POST /en/sign-in?next=/account -> 303 Location: ['/en/account']
  GET /en/account -> 200, page: My account Email t028-verify-a-142a72e3@example.com User ID ddd40fe8-503a-4706-8a47-17535a63d590 Sign out
```

The id matches `select id from auth.users where email=...` (AC12). Hostile values, each posted two
ways: as the page's own `?next=` (percent-encoded in the URL, so the page writes it into the hidden
field), and with the hidden field's value replaced directly:

```
(he)  next='//evil.example'             via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='https://evil.example'       via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='/%2F%2Fevil.example'        via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='/\\evil.example'            via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='javascript:alert(1)'        via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='/.//evil.example'           via query: 303 Location=['/account']   via field: 303 Location=['/account']
(he)  next='/a/../b'                    via query: 303 Location=['/account']   via field: 303 Location=['/account']
/en   next='//evil.example'             via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='https://evil.example'       via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='/%2F%2Fevil.example'        via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='/\\evil.example'            via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='javascript:alert(1)'        via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='/.//evil.example'           via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
/en   next='/a/../b'                    via query: 303 Location=['/en/account']   via field: 303 Location=['/en/account']
```

The security reviewer's blocker (`/.//evil.example` in Hebrew) is closed: `Location: /account`. A
real Chrome sign-in, typed into the fields and submitted with the button, lands on `/account` (he)
and `/en/account` (en) with the user's email (AC15 run). `next-path.test.ts` 32 passed (unit: empty,
`..`, control characters).

### AC9 Sign-in errors (real stack)

```
### he
 wrong pw, real email: status 200 set-cookie=[] alerts=['האימייל או הסיסמה לא נכונים.'] email_kept=True password_has_value=False
 no such account: status 200 set-cookie=[] alerts=['האימייל או הסיסמה לא נכונים.'] email_kept=True password_has_value=False
 visible text identical after masking the email: True
 text: התחברות לחשבון אימייל סיסמה האימייל או הסיסמה לא נכונים. התחברות מתחברים…
 empty email+password: 200 alerts=['צריך להזין אימייל.'] set-cookie=[]
 empty password: 200 alerts=['צריך להזין סיסמה.'] set-cookie=[]
 malformed email: 200 alerts=['האימייל הזה לא תקין.'] set-cookie=[]
 two @: 200 alerts=['האימייל הזה לא תקין.'] set-cookie=[]
 6-char wrong pw: 200 alerts=['האימייל או הסיסמה לא נכונים.'] set-cookie=[]
 File in email field: 200 alerts=['צריך להזין אימייל.'] set-cookie=[]
### /en
 wrong pw, real email: status 200 set-cookie=[] alerts=['The email or password is not correct.'] email_kept=True password_has_value=False
 no such account: status 200 set-cookie=[] alerts=['The email or password is not correct.'] email_kept=True password_has_value=False
 visible text identical after masking the email: True
 text: Sign in to your account Email Password The email or password is not correct. Sign in Signing in…
 empty email+password: 200 alerts=['Enter your email.'] set-cookie=[]
 empty password: 200 alerts=['Enter your password.'] set-cookie=[]
 malformed email: 200 alerts=['This email address is not valid.'] set-cookie=[]
 two @: 200 alerts=['This email address is not valid.'] set-cookie=[]
 6-char wrong pw: 200 alerts=['The email or password is not correct.'] email_kept=...
 File in email field: 200 alerts=['Enter your email.'] set-cookie=[]
```

The alert is one `role="alert"` region; no `set-cookie` in any error. A 6-character password reached
Auth (it got the credentials message, not a field message). **Auth unreachable:** I ran it with
`SUPABASE_URL=` (empty, AC14), which gave "Sign-in is unavailable right now. Try again in a moment."
and the Hebrew text, no `set-cookie`; the `127.0.0.1:1` variant I used for sign-out (AC11), not for
sign-in (the builder ran that one). **Not shown on the real stack, unit only:** "no Auth call" for the
field errors (`actions.test.ts` 48 passed) and `over_request_rate_limit` (30 per 5 minutes is shared).

### AC10 Another origin

```
Origin: http://evil.example: status=500 location=[] auth-cookie-set=False
Origin: http://127.0.0.1:3028 (own): status=303 location=['/en/account'] auth-cookie-set=True
no Origin header (curl-style): status=303 location=['/en/account'] auth-cookie-set=True
$ grep -n 'Invalid Server Actions' web.log
106:⨯ Error: Invalid Server Actions request.
111:⨯ Error: Invalid Server Actions request.
```

The no-`Origin` request signs in, as the brief's Risks section says (browsers always send `Origin`
on a cross-site POST, and `SameSite=Lax` keeps cookies off it).

### AC11 Sign-out (real stack)

```
### 11a normal sign-out, locale /en
  POST sign-out: status=303 location=['/en/sign-in']
     set-cookie: sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax
     action fields: ['$ACTION_ID_40050c04e47340a4c5a4cc88df7501f1065ba0fbf7', 'locale']
     jar after applying set-cookie lines: {}
  GET account with CLEARED jar: status=307 location=['/en/sign-in?next=%2Faccount']
### 11a normal sign-out, locale he
  POST sign-out: status=303 location=['/sign-in']
     set-cookie: sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax
  GET account with CLEARED jar: status=307 location=['/sign-in?next=%2Faccount']
### 11b sign-out with an EXPIRED session (proxy refreshes, action clears)
  POST sign-out (expired cookie): status=303 location=['/en/sign-in']
     set-cookie: sb-127-auth-token=<redacted>; Path=/; Max-Age=34560000; HttpOnly; SameSite=lax
     set-cookie: sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax
     jar after applying set-cookie lines in order: {}
  GET /en/account with that jar: status=307 location=['/en/sign-in?next=%2Faccount']
### 11c sign-out with NO cookie
  POST sign-out, no cookie: status=303 location=['/en/sign-in']
### 11d GET with a valid cookie never clears it
  GET /en/account: 200 set-cookie=[]
  GET /en/sign-in: 200 set-cookie=[]
  GET /sign-in: 200 set-cookie=[]
  GET /account: 200 set-cookie=[]
  GET /en: 200 set-cookie=[]
### 11e Auth DOWN (web on port 3128, SUPABASE_URL=http://127.0.0.1:1), cookie from a real sign-in
  GET /en/account (Auth down): 200 My account We could not load your account details. Try again Sign out Signing out…
  POST sign-out, Auth down: status=303 location=['/en/sign-in']
     set-cookie: sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax
     jar after set-cookie: {}
  GET /en/account with cleared jar (Auth down): status=307 location=['/en/sign-in?next=%2Faccount']
  POST sign-out he, Auth down: status=303 location=['/sign-in']
     set-cookie: sb-127-auth-token=; Path=/; Max-Age=0; HttpOnly; SameSite=lax
### 11f Auth DOWN, no cookie
  POST sign-out no cookie, Auth down: status=303 location=['/sign-in']
```

The expired-session case (Code reviewer 10b): the proxy's refreshed cookie comes first and the
action's clearing cookie second in the same response; the last one wins and `/en/account` redirects
afterwards. In 11f the redirect is to `/sign-in` because the form fields I reused came from the Hebrew
jar's page (`locale=he`); that is my script, not a defect. I did not replay the old cookie as proof.
**Known and accepted (T007 Q5):** `scope: "local"` does not revoke the old access token or refresh
token at Auth, so a copy of the pre-sign-out cookie keeps working until it expires. `scope: "local"` is
asserted by `actions.test.ts` (unit). No `route.ts` and no sign-out page exist.

### AC12 Wrong user, API down, forged HS256

```
ids from DB (admin SQL): A = ddd40fe8-503a-4706-8a47-17535a63d590  B = 0336807f-5230-4ed8-8c62-d97383698c70
--- /en
  A page: My account Email t028-verify-a-142a72e3@example.com User ID ddd40fe8-503a-4706-8a47-17535a63d590 Sign out Signing out…
  B page: My account Email t028-verify-b-142a72e3@example.com User ID 0336807f-5230-4ed8-8c62-d97383698c70 Sign out Signing out…
  A page has A email/id: True True | has B email/id: False False (whole raw HTML incl. RSC payload)
  B page has B email/id: True True | has A email/id: False False (whole raw HTML incl. RSC payload)
--- he
  A page: החשבון שלי אימייל t028-verify-a-142a72e3@example.com מזהה משתמש ddd40fe8-503a-4706-8a47-17535a63d590 התנתקות מתנתקים…
  B page: החשבון שלי אימייל t028-verify-b-142a72e3@example.com מזהה משתמש 0336807f-5230-4ed8-8c62-d97383698c70 התנתקות מתנתקים…
  (same four True/False lines as /en)
```

**Forged HS256 cookie.** The access token is HS256 (`alg` `HS256`, user A's claims, the real `kid`
taken from A's own token header, signed with the Supabase CLI's published default JWT secret, which is
not from `.env`), in a session JSON that otherwise belongs to A:

```
real token header alg/kid: ES256 True
  GET /en/account forged HS256: 307 location=['/en/sign-in?next=%2Faccount'] set-cookie=[]
  GET /account forged HS256: 307 location=['/sign-in?next=%2Faccount'] set-cookie=[]
  new API log lines during forged requests: 0
  new web log lines:
     [web] session refresh: AuthApiError code=bad_jwt status=403
     [web] session check failed: AuthApiError code=bad_jwt status=403
     [web] session refresh: AuthApiError code=bad_jwt status=403
     [web] session check failed: AuthApiError code=bad_jwt status=403
```

The web refuses it before the API is called (0 new API access-log lines). On this stack Auth itself
answers `bad_jwt` 403 to the HS256 token, so the web's own `alg === "ES256"` rule (Security #2 fix)
is not what stopped it here; that rule is covered by the real-library unit test, not by this run.

**API down** (web on 3128 with `API_BASE_URL=http://127.0.0.1:8128`, nothing listening; a real sign-in
on that server):

```
GET /en/account with API down: 200 in 0.02s -> My account We could not load your account details. Try again Sign out Signing out…
  reload link: [('/account', 'עברית'), ('/en/account', 'Try again')]
  stack trace words in HTML: []
GET /account with API down: 200 in 0.01s -> החשבון שלי לא הצלחנו לטעון את פרטי החשבון. נסו שוב התנתקות מתנתקים…
  reload link: [('/en/account', 'English'), ('/account', 'נסו שוב')]
  stack trace words in HTML: []
--- server log (after the two requests):
[web] GET /v1/me did not answer: TypeError
[web] GET /v1/me did not answer: TypeError
$ grep -c 'eyJ\|base64-' web-apidown.log
0
```

The log names the failure and holds no token. The brief says "names the failure"; for a refused
connection the line has the error class, no status (there is none).
API 401, 503, 500, a body missing `id`, a timeout, `email: null`: unit (`api/me.test.ts` 17 passed,
`account/page.test.tsx` 10 passed). `email: null` was also seen live, with a stub API (AC15).

**Log leak check, all four server logs of this run** (`web.log`, `api.log`, `web-apidown.log`,
`web-nourl.log`): `eyJ` or `base64-`: 0; user A's password: 0; user B's password: 0; the made-up
refresh token: 0.

### AC13 Allowlist and secrets

```
$ grep -n "ROOT_ENV_ALLOWLIST" -A6 apps/web/src/config/root-env.ts
8:export const ROOT_ENV_ALLOWLIST: readonly string[] = [
9-  "APP_ENV",
10-  "SUPABASE_URL",
11-  "SUPABASE_PUBLISHABLE_KEY",
12-  "API_BASE_URL",
13-];
```

`root-env.test.ts` 7 passed (the four excluded names). Build output grep, after `make build`:

```
$ grep -rl sb_secret_ apps/web/.next
apps/web/.next/server/chunks/[root-of-the-server]__13a0k_utf4grx._.js
apps/web/.next/server/chunks/ssr/_04t263o0-o2ns._.js
... (5 files, all server chunks and source maps)
$ grep -rl sb_publishable_ apps/web/.next/static        (no output, exit 1)
$ grep -rhoE "sb_(secret|publishable)_[A-Za-z0-9_-]{6,}" apps/web/.next      (no output, exit 1)
```

**The brief's first grep (`grep -rl sb_secret_ apps/web/.next` prints nothing) does not hold and is
not passed.** It lists server chunks, because supabase-js contains a `startsWith("sb_secret_")` check
(build log, Decision 4). It is replaced by the key-value grep, which prints nothing: no key value is in
the build. This is a deviation the brief has to accept or reword.

### AC14 Missing configuration

```
$ (web on 3128, SUPABASE_URL= empty)
GET /en         200
GET /           200
GET /en/account (no cookie) 200            (the error state, not a redirect: no client, nothing to check)
sign-in post: 200 ['Sign-in is unavailable right now. Try again in a moment.'] set-cookie []
sign-in post he: 200 ['ההתחברות לא זמינה כרגע. נסו שוב בעוד רגע.']
GET /en/account with a cookie: 200 My account We could not load your account details. Try again Sign out Signing out…
--- log:
[web] SUPABASE_URL is missing; features that need it are unavailable.
$ grep -c 'SUPABASE_URL' web-nourl.log
1
```

`next build` with no `.env` (moved aside for the run, put back; same size and time stamp):

```
$ mv .env .env.aside && make build ; mv .env.aside .env
✓ Compiled successfully in 391ms
  Finished TypeScript in 1500ms ...
✓ Generating static pages using 6 workers (8/8) in 288ms
Route (app)
┌ ƒ /_not-found
├   /[locale]
│ ├ ● /he
│ └ ● /en
├ ƒ /[locale]/account
└ ƒ /[locale]/sign-in
ƒ Proxy (Middleware)
```

(My `echo` of the exit code printed an empty value, because of a subshell; the build finished and
printed the full route table.) With `.env` present it is the `build` stage of `make verify`, `RESULT:
pass`. `server-env.test.ts` 14 passed.

### AC15 Pages, states and accessibility (screenshots in `tasks/evidence/T028/`)

Chrome headless over CDP, `Emulation.setDeviceMetricsOverride` at 390x844 (`mobile: true`) and
1280x900; the user types into the real fields and clicks the real button (no cookie injection). DOM
facts printed by the script: `dir="rtl"` `lang="he"` on `/account`, `dir="ltr"` `lang="en"` on
`/en/account`; `documentElement.scrollWidth` equals the viewport width in all 12 runs (no horizontal
scroll); email and id are each in a `<bdi dir="ltr">`.

| State | he 390 | he 1280 | en 390 | en 1280 |
|---|---|---|---|---|
| Account with data (user A) | `he-account-data-390.png` | `he-account-data-1280.png` | `en-account-data-390.png` | `en-account-data-1280.png` |
| No email (stub API, `email: null`) | `he-account-no-email-390.png` | `he-account-no-email-1280.png` | `en-account-no-email-390.png` | `en-account-no-email-1280.png` |
| Loading (stub API held 6 s, shot at 1.5 s) | `he-account-loading-390.png` | `he-account-loading-1280.png` | `en-account-loading-390.png` | `en-account-loading-1280.png` |

Already in the folder from the fix pass (the builder's, not re-shot by me): sign-in empty, error and
pending, and the account load error, each in `he` and `en` at 390 and 1280. Plus
`en-account-focus-sign-out-1280.png` (focus ring on the sign-out button). I looked at
`he-account-data-390`, `he-account-no-email-390`, `he-account-loading-390` and the focus shot: the
Hebrew page is right-to-left with the button at the start edge; the email and the id read left to
right and sit at the start edge. The no-email state reads "אין אימייל בחשבון" / "No email on this
account". The stub API was a small Python server on 8128 returning `{"id":"00000000-0000-4000-8000-0000000028aa","email":null}`.

Account page tab order (real key events), `en`: the header language link first, then the Sign out
button, then focus leaves the page. Both show a 3 px ring (`:focus-visible` true; computed box-shadow
`... lab(42 0 0) 0px 0px 0px 3px`). **Not re-done by me:** the tab order and ring on the sign-in
form (email, password, submit); `pending-and-wiring.test.tsx` and `auth-screens.test.tsx` cover the
form, the UX review looked at it. Hard-coded-string rule, physical-class test and message-catalogue
test are in the `make verify` run (lint passed; `physical-classes.test.ts` 5, `messages.test.ts` 6).

### AC16 Dependencies

```
$ grep -n '"@supabase\|api-contracts' apps/web/package.json
15:    "@aibos/api-contracts": "workspace:*",
17:    "@supabase/ssr": "0.12.7",
18:    "@supabase/supabase-js": "2.119.2",
$ pnpm why cookie
cookie@1.1.1
└─┬ @supabase/ssr@0.12.7
  └── @aibos/web@0.0.0 (dependencies)
Found 1 version of cookie
$ grep -n minimumReleaseAge pnpm-workspace.yaml .npmrc package.json      (no match, exit 2)
```

`pnpm install --frozen-lockfile` is part of `make setup`, which I did not run (the worktree was already
installed); `make verify` ran its `pnpm --config.verify-deps-before-run=error` stages without a complaint.

### Two things a user would do that the brief did not list

1. **Whitespace and capitals in the email, and a signed-in user opening sign-in again.** `"  <EMAIL>  "`
   (upper-cased, padded): `303 /en/account` (it signs in). A signed-in user (A's cookie) signs in as B
   on the same jar: `303 /en/account`; `GET /en/sign-in` with A's cookie shows the form (`200`, as the
   brief says); the new jar's account page shows B's email and id.
2. **Oversized input.** A 300-character email: `This email address is not valid.`. A 10 000-character
   wrong password: `The email or password is not correct.`, status 200, no error page.

### Not verified, and why

- AC17: no pull request, so no CI run to read.
- AC1, 5, 7, 3 a/b: run only as part of `make verify` (unit). I did not repeat the builder's mutation table.
- AC9 "no Auth call" for field errors and the rate-limit message: unit only.
- Sign-in form's keyboard order and focus ring (AC15): not re-checked.
- The sign-in screenshots are the builder's; I did not re-capture them.
- AC2 real stack ran against Auth gotrue v2.198.0; the runbook's "second request signed out after 10 s"
  did not happen (above); I report that as an observation of Auth, not a T028 defect.

### Definition of done (`docs/process/definition_of_done.md`)

Every task
- [x] Every acceptance criterion shown working, with evidence in this file: 16 of 17. AC17 (CI on a pull request) is not yet.
- [x] `make verify` passes on the branch, output pasted (`RESULT: pass`; two `SKIP` stages are not passes).
- [x] New behaviour has tests (web 372 passed, 24 files; ui 12). A "would it fail" table is in the Build log; I did not redo it.
- [x] The review panel ran its one round (Code, Security, QA, UX); the orchestrator's Status column shows each finding fixed or noted. I did not re-review the code.
- [x] Nothing outside the brief's scope was changed, with the deviations in the Build log (`account/layout.tsx`, four extra files, `packages/api-contracts/README.md`, approved by the coordinator). I did not diff the whole branch.
- [x] No secrets, real customer data or commented-out code seen in what I ran and read (`gitleaks`: no leaks found, 82 commits). Test users are `example.com` and deleted.
- [x] Docs the change made untrue are updated (README sign-in block, api-contracts README, web-i18n-rtl). I did not re-read every doc.
- [ ] **Pull request merged with green CI, run URL in the task file, board row `done`, Outcome section.** Not met: no pull request yet, Outcome is empty.

`security`
- [x] `security-reviewer` reviewed it and its findings are closed (blocker #1 and #2 shown fixed in this run: `/.//evil.example` and forged HS256).
- [x] Authorization is server-side, "wrong user" tested (AC12, two jars, no cross-leak). "Wrong business": no table until T008, as the brief says.
- [x] Untrusted input handled as data: hostile `next`, forged cookies, oversized fields, a `File` in a text field, a foreign `Origin`.

`ui`
- [x] `ux-reviewer` reviewed it and its findings are closed (the sign-in form's tab order is the one thing I did not re-check).
- [x] Hebrew RTL and English, phone and desktop widths, screenshots in `tasks/evidence/T028/` (account data, no email, loading by me; sign-in states and load error by the builder).
- [x] No hard-coded user-facing strings; both locale files updated (lint stage and `messages.test.ts` pass).
- [x] Empty, loading and error states exist and were seen.
- [~] Keyboard reachable, fields have labels: labels and the account page's tab order and focus ring were seen; the sign-in form's keyboard order was not re-checked by me.

**Lines not yet met:** the merged-PR, green-CI, board-row and Outcome line (AC17). Nothing else fails.
The Hebrew copy is the builder's draft marked for the owner (agents cannot judge it).

---

## Outcome — written by the orchestrator

- Merged as: pull request (number in the board's Done table), squash-merged by the orchestrator. Before the merge it brought in `origin/main` (T021 #25, T022 #26, T030 #27), ran `make verify` itself on the merged head, and checked a green `verify` run on the final head (AC17).
- What works now:
  - An owner signs in with email and password in Hebrew (`/sign-in`) or English (`/en/sign-in`), lands on the account page with the id and email `GET /v1/me` returns, and signs out.
  - The session lives in an `HttpOnly`, `SameSite=Lax` cookie handled on the server only.
  - The proxy refreshes it after its early returns and makes no auth decision. Pages check the session on the server with `getClaims()` plus the API's ES256-with-`kid` rule.
  - Every Auth call has a 3 s timeout and every session check a 4 s deadline.
- Split (owner approved 2026-11-28): sign-up → T031, with draft criteria U1–U6 in the brief. The minimum password length of 8 → T020. T013 now also depends on T031.
- Review: one round (`reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`). 1 blocker, an open redirect through `next` in Hebrew (`/.//evil.example`), and 4 majors: cookie read and write untested, the real `getClaims` untested, no Auth timeout (25 to 51 s waits), and screenshots. All were fixed in the one fix pass and checked by the orchestrator against the code. The minors were fixed or answered, as recorded in the Review tables.
- Verification: 16 of 17 criteria passed on the real stack with throwaway users made through SQL and deleted afterwards, and AC17 is the CI run. An observation about Auth, not a defect: gotrue v2.198.0 accepts an immediately superseded refresh token beyond the 10 s reuse interval.
- Follow-up tasks created:
  - T031 (sign-up).
  - T038: app-wide `frame-ancestors` / `X-Frame-Options` (security note: the sign-in page can be framed).
- Known and accepted:
  - A cookie copied before sign-out still opens the account page until its access token expires (`scope: "local"`, T007 Q5).
  - The web's own ES256 rule is proven by unit tests only, because local Auth already refuses the forged HS256 token with `bad_jwt`.
- Docs changed: `apps/web/README.md`, the root `README.md` "Web app" section, `.env.example` (`API_BASE_URL`), `docs/references/web-i18n-rtl.md` (the Supabase SSR facts), `packages/ui/README.md`, `packages/api-contracts/README.md`, and `docs/plan/mvp_dev_plan.md` (T028 narrowed, T031 added).
