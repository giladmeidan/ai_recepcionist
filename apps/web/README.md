# web

Next.js 16 (App Router) + React 19 + TypeScript + Tailwind 4 + next-intl. Hebrew, right-to-left,
is the default; English, left-to-right, is at `/en`. The shared components come from
[`@aibos/ui`](../../packages/ui/README.md).

T004 delivered the shell: a header (product name, language switch), one heading and one line, plus
the not-found, error and loading states. T028 adds sign-in, sign-out, the session refresh in the
proxy, the server-side session check and an account page. Sign-up is T031; password recovery is T029 (asking for the link) and T092 (using it);
the businesses list and a dashboard (T046); the create-business page is T072; the dashboard's sidebar is
T073, which also moved the header out of the root layout (see "The frame of a page"); the account link
and sign-out in that frame, and the create form that survives a language switch, are T075.

## Run it

From the repo root, with Node 24 (`nvm use`):

```sh
pnpm --filter @aibos/web dev      # http://127.0.0.1:3000 (Hebrew), http://127.0.0.1:3000/en
pnpm --filter @aibos/web build    # production build (downloads Inter, Heebo and IBM Plex Mono from Google Fonts: needs network)
pnpm --filter @aibos/web start    # serve the build on 127.0.0.1:3000
```

Next.js telemetry is off (owner decision, 2026-11-28): every `next` script in `package.json` starts with `NEXT_TELEMETRY_DISABLED=1`, a test fails if one loses it, and `next.config.ts` sets it as a fallback for `build` and `dev` when you run `pnpm exec next ...` directly. `pnpm exec next telemetry status` run directly still says Enabled; run it as `NEXT_TELEMETRY_DISABLED=1 pnpm exec next telemetry status`.

The server listens on the loopback address only, so nobody else on the network can reach it.
`make verify` runs lint, `tsc` and the unit tests for this package, and its last stage, `build`, runs `next build` (`make build`).

`next build` downloads the three font families (Inter, Heebo, IBM Plex Mono; `src/app/fonts.ts`) from `fonts.googleapis.com` and
`fonts.gstatic.com` once and serves them from our own host, so the browser never calls Google. A
build with no network fails; `next dev` falls back to a local font after 3 s.

## How it is put together

| Path                                                                                                         | What it is                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/i18n/routing.ts`                                                                                        | The locales (`he` default, `en`), as-needed prefix (`/` is Hebrew, `/en` is English), browser language ignored, no locale cookie.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `src/i18n/request.ts`, `navigation.ts`, `direction.ts`, `locale.ts`, `messages.ts`                           | Locale per request, locale-aware `Link` helpers, `dir` for a locale, locale from a header or a path (for files outside the provider), and the catalogues imported directly.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `src/proxy.ts`, `proxy-paths.ts`, `proxy-session.ts`                                                         | The proxy (Next 16 calls `middleware` `proxy`): malformed-URL rewrite, static-file early return, the recovery and Google callbacks (next-intl's routing only, no refresh: T092, T215), then the session refresh and next-intl's routing. `proxy-paths.ts` holds the pure path logic; `proxy-session.ts` the refresh and the cookie copy.                                                                                                                                                                                                                                                                                                                                                                                     |
| `messages/he.json`, `messages/en.json`                                                                       | Every user-facing string. Same keys in both; a test fails otherwise. `src/global.d.ts` types the keys, so an unknown key is a `tsc` error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `src/app/[locale]/`                                                                                          | Layout (`<html lang dir>`, no header), the shell page and `loading.tsx` under `(shell)/`, `not-found.tsx`, `error.tsx`. A `layout.tsx` beside a page that only returns `HeaderFrame` is the page's frame (T073).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `src/app/global-not-found.tsx`, `global-error.tsx`                                                           | Render outside the layout, with their own `<html lang dir>`: the 404 for a URL no route matches, and the failure of the layout itself.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `src/components/`                                                                                            | `app-shell` (header with the mark and name, and a centred column), `header-frame` (the same with the language switch, and from T075 the account link and sign-out when the caller passes `account`: the frame of every page but the dashboard), `app-sidebar` (the dashboard's frame) and `all-businesses-link` (the way back to the list where there is no sidebar) (T073), `auth-card`, `locale-switch`, `not-found-view`, `error-view`; `sign-in-form` (the sign-in and sign-up forms, one component), `forgot-password-form` (T029) and `reset-password-form` (T092), `sign-in-ways`, `code-sign-in-form`, `password-field` and `auth-heading` (T214), `google-button` and `google-notice` (T215), `status-cue`, `auth-link`, `submit-button`, `sign-out-button` (T075: drawn by the two frames only), `account-view` (T028, T031). |
| `src/config/root-env.ts`, `server-env.ts`                                                                    | Reads the repo-root `.env` and copies only allowlisted keys (`APP_ENV`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `API_BASE_URL`) into the process; `server-env.ts` reads and checks them at request time.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `src/auth/`                                                                                                  | `supabase-client.ts` (the server client and the cookie options), `supabase-server.ts` (over `next/headers`), `session.ts` (`requireUser`, `requireRecoverySession`), `actions.ts` (sign-in, sign-up, sign-out), `recovery-actions.ts` and `recovery.ts` (the password-reset request, T029; the new password and the callback's pure parts, T092), `form-input.ts` (the email check and the form's locale), `password-rules.ts` (`MIN_PASSWORD_LENGTH`), `code.ts`, `code-answers.ts` and `code-actions.ts` (the emailed code, T214), `google.ts`, `google-actions.ts` and `auth-settings.ts` (Continue with Google, T215), `next-path.ts`, `test-support.ts` (test helpers only).                                                                                                                                                                                             |
| `src/api/me.ts`, `businesses.ts`, `brain.ts`, `request.ts`, `envelope.ts`                                                              | `GET /v1/me`; `GET /v1/businesses` and `GET /v1/businesses/{id}` (T046) and `POST /v1/businesses` (`createBusiness`, T072), typed by `@aibos/api-contracts`; `brain.ts` is the Business Brain and publishing (T102). Both go through `request.ts`, whose log line hides every id; `envelope.ts` is the one place an API error code and request id are made safe to log (a plain token or `-`).                                                                                                                                                                                                                                                                                                                                                                                                  |
| `src/app/[locale]/sign-in/`, `sign-up/`, `forgot-password/`, `reset-password/`, `auth/recovery/`, `auth/google/`, `account/` | The sign-in, sign-up, forgot-password and reset-password pages; the recovery callback (`route.ts`, T092); the account page, its `layout.tsx` (the session check that runs before `loading.tsx`) and `loading.tsx`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `src/app/[locale]/businesses/`                                                                               | T046: `(list)/` (the list page, its `layout.tsx` session check, `loading.tsx`) and `[id]/` (the dashboard: `layout.tsx` makes the id, session, 404 and error decisions, `page.tsx` shows it).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `src/business/`                                                                                              | T046: `id.ts` (`parseBusinessId`, the UUID check), `load.ts` (`loadBusiness`, one cached API call per request), `labels.ts` (role label keys). T072: `rules.ts` (category codes, `checkName`, the time-zone list), `actions.ts` (`createBusinessAction`). T075: `create-draft.ts` (the create form's values, kept in browser memory across the language switch).                                                                                                                                                                                                                                                                                                                                           |
| `src/components/businesses-view.tsx`, `business-dashboard.tsx`                                               | T046: the list (empty, list, error) and the dashboard (found, error). T072: the list's link to the create page.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `src/components/create-business-form.tsx`                                                                    | T072: the create-business form (client component), shown by `app/[locale]/businesses/new/page.tsx`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `src/route-boundaries.test.ts`, `src/frames.test.ts`, `src/test-support/`                                    | The guard against a loading boundary or `<Suspense>` above the dashboard, the guard against a page with no frame or two (T073), `src/account-entries.test.ts` (the guard that every signed-in page's frame has the account entries and no other page does, T075), and shared test fixtures.                                                                                                                                                                                                                                                                                                                                                                                                                |

## Rules these files rely on

- No hard-coded text in components: ESLint fails on it (`eslint.config.mjs`). Put the string in
  both message files and use `t("key")`.
  - **Caught:** JSX text with a letter; `{"text"}` and template literals; strings in the branches of
    `a ? "x" : "y"`, `a && "x"`, `"x" + y`; string values of `alt`, `title`, `placeholder`, `label`,
    `aria-*` text attributes, a list of common text props on our own components (`heading`,
    `description`, `message`, `text`, `caption`, `tooltip`, `hint`...), and `value` on `input` and
    `button`; `title` and `description` in `export const metadata` and in what `generateMetadata`
    returns directly.
  - **Not caught:** a string held in a variable and rendered as `{text}`; a text prop whose name is not
    on that list; strings in `.ts` files (the rule only reads `.tsx` and `.jsx`); text with no letter.
    Review for these.
- No physical direction classes (`ml-`, `pr-`, `left-`, `text-left`, `float-left`, `rounded-l`,
  `border-r`, `scroll-ml-`...) and no physical properties (`margin-left`, `left:`, `marginLeft`...):
  `src/physical-classes.test.ts` fails on them in `apps/web/src` and `packages/ui/src`. Use `ms-`,
  `pe-`, `inset-s-`, `text-start`, `rounded-s`, `border-e`, `float-start`. A class assembled from
  pieces at run time, and `style={{ left: 0 }}`, are not caught.
- No `apps/web/.env*` file: there is one `.env` at the repo root, and only allowlisted keys reach
  this app. To expose a new variable, add it to `ROOT_ENV_ALLOWLIST` in `src/config/root-env.ts`.

## Sign-in, sessions and the account page (T028)

- **No browser Supabase client.** Sign-in, sign-out and the session check run on the server
  (`createServerClient` from `@supabase/ssr`; there is no `createBrowserClient` and no
  `NEXT_PUBLIC_*` variable), so no Supabase value is in the browser bundle and the session cookie
  (`sb-127-auth-token`, chunked `.0`, `.1` when long) is `HttpOnly`, `SameSite=Lax`, `Path=/`.
- **The proxy refreshes, `requireUser` decides.** `requireUser(locale, path)` in `src/auth/session.ts`
  calls `getClaims()` (the token's signature is checked; never `getSession()`'s unverified cookie) and
  redirects to the sign-in page of the locale with `next=<path>` when there is no valid session. It
  fails closed (any other exception counts as "not signed in"), but an Auth outage (a failed fetch or
  a 5xx) throws `AuthUnavailableError`, which the page shows as its error state: an outage must not
  look like a sign-out. It then reads the access token with `getSession()` (the one call in the app)
  to forward to the API, which checks it again. The web decides no permissions: do not add role or
  business checks here, and do not read `user_metadata`.
- **The redirect must come from a layout.** A redirect thrown in a page under `loading.tsx` is sent
  after the loading shell, as a 200 with a `<meta http-equiv="refresh">`. So `account/layout.tsx`
  calls `requireUser` (a real 307) and the page calls it too (it needs the token; `requireUser` is
  wrapped in React `cache`, so it checks once per request). A new protected page goes under a layout
  that does the same, or has no `loading.tsx`.
- **Auth deadlines.** Without them a hung or unreachable Auth made every request of a user whose
  session had expired wait about 25 seconds in the proxy (auth-js retries a failed refresh) and again
  in the page. `src/auth/auth-timeout.ts`: each call to Auth aborts after 3 s (`global.fetch` of the
  client), `getClaims()` gives up after 4 s, and the proxy sets a request header
  (`x-aibos-auth-down`, deleted from every incoming request first, so only the proxy sets it) so the
  page and the sign-in action say "unavailable" at once instead of waiting again. Both are well under
  the API call's 8 s.
- **Only ES256 with a `kid` counts as signed in.** `getClaims()` checks a token with no `kid`, or
  with an HS algorithm, by asking Auth (`getUser()`), and local Auth still accepts HS256 tokens
  signed with the CLI's public secret. `requireUser` refuses them, as the API does, so `claims` is
  never a forged identity.
- **`server-only`.** The modules that hold Supabase code, keys or server settings import
  `server-only`, so a client component that imports one fails the build.
- **Sign-in** is a server action (`signInAction`) used with `useActionState`; it works without
  JavaScript too (a plain POST). It re-checks its input, maps Auth error codes to message keys
  (`AuthErrors.*`; one message for every code that would reveal whether an email has an account),
  keeps the typed email and never returns the password. There is no minimum password length at
  sign-in. `next` is accepted only as a plain local path (`src/auth/next-path.ts`): every segment
  must be a real name (no empty segment, no `.` or `..`), else `/businesses` (T046: the default landing was `/account`). In Hebrew there is no
  locale prefix, so `/.//evil.example` would otherwise be sent as it is and read by the browser as
  `//evil.example`. The form is `noValidate` (the page's own messages show, not the browser's) and its
  fields are disabled while it runs.
  Next refuses a server action posted from another origin ("Invalid Server Actions request", 500).
- **Sign-out** is a server action in a POST form (no GET route), with `scope: "local"`, so it works
  while Auth is down, and it ends at the locale's `/sign-in`. Since T075 the button is in the page's
  frame, never in a page's body (see "The frame of a page"): on the dashboard it is in the sidebar, on
  every other page that has passed `requireUser` it is in the header, before the language switch, and it
  is there in the error states too. `SignOutButton` is the one place that draws it.
- **Account page** calls `GET {API_BASE_URL}/v1/me` with the access token (8 s timeout, no cache)
  and shows the email and id left to right, under the link "כל העסקים" back to the list (T075). Any API
  failure is an inline error state with a reload link; a 401 redirects to sign-in. Both states have the
  header's account link (marked as the current page) and sign-out, drawn by `account/layout.tsx`. The
  account page is reached from the "החשבון שלי" link in the header and in the dashboard's sidebar.
- **Missing configuration.** `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` unset or invalid: the
  server logs the variable name once (never a value), the proxy skips the refresh, sign-in says
  "unavailable" and `/account` shows its error state. `/` and `/en` do not depend on them.
  `API_BASE_URL` defaults to `http://127.0.0.1:8010`. `next build` needs no `.env`.

## Sign-up (T031)

- **`signUpAction`** (`src/auth/actions.ts`) is a server action like `signInAction`: same form
  component (`sign-in-form.tsx`, `kind="sign-up"`), same input checks, same `next` rule, same
  deadlines. With email confirmations off (the local setting) Auth answers with a session, so the new
  owner is signed in at once and lands on `next` (default `/businesses`, T046). It calls `signUp` with the
  email and the password only: no `options`, so no redirect URL. The web sends no metadata and reads none (local Auth fills
  `raw_user_meta_data` with `email`, `email_verified`, `sub` and `phone_verified` on its own).
- **Minimum password length.** `MIN_PASSWORD_LENGTH` (`src/auth/password-rules.ts`, 8) **must match
  `auth.minimum_password_length` in `supabase/config.jsonc`**. The sign-up form has `minLength` and a
  visible hint, and the action refuses a shorter password before it calls Auth. The form is
  `noValidate`, so the browser does not block the submit: the action's check is the one that counts.
  The maximum is `MAX_PASSWORD_BYTES` (72, Auth's bcrypt limit, counted in UTF-8 bytes, so a Hebrew letter
  counts 2): the action refuses a longer password before it calls Auth (`passwordTooLong`), and maps Auth's
  own 400 `validation_failed` "Password cannot be longer than…" the same way; any other `validation_failed`
  stays generic. There is no `maxLength` on the field (it counts characters). Sign-in has no minimum and
  no maximum. The constant is in its own file because a `"use server"` file may export
  only async functions.
- **Errors** (`AuthErrors.*`, keys only): `emailTaken` (`user_already_exists`, `email_exists`),
  `weakPassword` (`weak_password`), `emailInvalid`, `rateLimited`, `signUpUnavailable` (an outage) and
  `signUpGeneric` (anything else, and a success with no session, which only happens if confirmations
  are turned on). A taken email is said plainly: Auth answers the same to anyone who posts to
  `/auth/v1/signup`. The log line names the error, its code and status, never the email, the password
  or Auth's message.
- **Cookies.** `@supabase/ssr` forces the PKCE flow, so `signUp` also writes `-code-verifier`
  cookies (`HttpOnly` like the rest). A successful sign-up leaves three of them; an error leaves the
  legacy-named one. They hold a random value that is useless without an emailed code. `real-library.test.ts`
  pins this.
- **Links.** The sign-in page links to sign-up and the sign-up page to sign-in (one message with a
  `<link>` tag, `t.rich`); both keep a non-default `next`. The home page has both buttons.

### Try sign-up and sign-in locally

Start the stack (`make up`), the API and the web app:

```sh
make up
uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010
pnpm --filter @aibos/web dev
```

Open `http://127.0.0.1:3000/sign-up` (Hebrew) or `/en/sign-up`, use your own email and a password of
at least 8 characters. You land on your businesses page (empty at first), signed in; `/account` is the account page (the "החשבון שלי" link in the header). Sign out (the header's button), then use `/sign-in` or
`/en/sign-in` to sign in again. (Sign-up sends no email and needs no confirmation.)

## Password recovery (T029 part A: asking for the link; T092: using it)

The whole flow, in the order a person meets it:

1. **Sign-in links to it.** "Forgot your password?" on `/sign-in` goes to `/forgot-password`, on its
   own line under the form. It carries no `next`: there is none in this flow.
2. **`/forgot-password`** (`/en/forgot-password`): one email field. `requestPasswordResetAction`
   (`src/auth/recovery-actions.ts`) asks Auth to email a reset link with `resetPasswordForEmail`. The
   page reads one thing from the query, `error`: `?error=link` shows `ForgotPassword.linkInvalid` and
   `?error=unavailable` shows `AuthErrors.resetUnavailable`, above the form, until the first answer
   (then it would contradict the sent message). Any other value, or a repeated parameter, shows nothing.
3. **The emailed link** is Auth's `/auth/v1/verify?token=...`, which redirects to the callback below.
   It works only in the browser that asked, because the PKCE verifier cookie is there, **and only for
   5 minutes from asking**: Auth measures a recovery flow from its creation and answers
   `flow_state_expired` after 300 s (Auth v2.198.0; 300 s is the default and the minimum, and the
   Supabase CLI 3.4.0 has no setting for it), although the token in the email lives 3600 s. A link used
   later shows `linkInvalid`, and the person asks again. `ForgotPassword.sent` says "within 5 minutes".
   The full fix is T095's `token_hash` link, which does not depend on the flow; it has to land before
   real owners use recovery.
4. **The callback**, `GET /auth/recovery` (`/en/auth/recovery`; `src/app/[locale]/auth/recovery/route.ts`),
   exchanges the one-time `code` and the `sb_flow_id` of the flow that asked
   (`exchangeCodeForSession(code, { flowId })`, never without a flow id: the library would fall back to
   the legacy verifier). It answers 307 with a relative `Location` and `Cache-Control: private,
no-store`, never an absolute URL (for `-H 127.0.0.1` Next names `localhost` in `request.url`, which
   would put the cookies on the wrong host). Success goes to `/reset-password`. Anything it cannot use
   goes to `/forgot-password?error=link` (no code, an empty or repeated parameter, a flow id of another
   shape, no verifier in this browser, any 4xx from Auth) or `?error=unavailable` (Auth unreachable, a
   5xx, the 3 s deadline, a 429, anything thrown, no configuration). It reads no `next` and no
   `redirect_to`. Every `Location` ends in `#` (an empty fragment), so the browser drops a fragment that
   Auth's own redirect carried (`#error=...`, or `#access_token=...` if someone called Auth's `/recover`
   without a code challenge). `HEAD` answers 405 and never exchanges (Next would otherwise run `GET`, and
   a link preview would spend the code); the route exports only `GET` and `HEAD`. `next dev` does not
   log this request (`logging.incomingRequests.ignore` in `next.config.ts`), because its query holds the
   code. A failure logs one line: name, code and status.
5. **After a successful exchange the jar holds one session, the new one** (`createExchangeClient`,
   `src/auth/supabase-server.ts`). The exchange's client does not see the session cookie, so nothing is
   refreshed or cleared whoever is signed in (an expired session whose refresh Auth refuses would make
   auth-js remove every verifier cookie in the middle of the exchange). The library removes old chunks
   only for names it can see, so afterwards the handler deletes every session cookie of the request that
   the exchange did not write (another user's unsplit cookie beside the new split one would win the next
   read), and every `-code-verifier` cookie (the flow's, the legacy one, other pending flows' and the
   index). A failed exchange touches no session cookie.
6. **The proxy does not refresh the session on the callback** (`isRecoveryCallbackPath` in
   `src/proxy-paths.ts`, one branch in `src/proxy.ts`). Otherwise the refresh of an expired, refused
   session would remove the verifier from the request before the handler runs, and a good link would show
   "no longer works". next-intl still routes the request. Accepted: signing out, or a refused refresh on
   some other page, between asking and opening the link also drops the verifier; the person sees
   `linkInvalid` and asks again.
7. **`/reset-password`** (`src/app/[locale]/reset-password/page.tsx`, `reset-password-form.tsx`): the
   form is shown only to a fresh recovery session. `requireRecoverySession` (`src/auth/session.ts`)
   shares its reading part with `requireUser` and adds one check: the verified claims must hold an `amr`
   entry with `method: "recovery"` and a numeric `timestamp` no more than 3600 s old, counted from the exchange, that is from the moment
   the callback made the session, not from the email (`hasFreshRecovery`,
   `src/auth/recovery.ts`). Anything else, a normal sign-in included, redirects to
   `/forgot-password?error=link`. This is a stricter gate in front of Auth, not tenant authorization:
   Auth still decides whether the password changes. When Auth cannot be asked the page shows the card with
   an alert instead of a redirect; a reload works once Auth is back. The page shows the account's email,
   from the verified claims, so the person sees whose password this is.
8. **`updatePasswordAction`** (`src/auth/recovery-actions.ts`) checks the same gate first, then that the
   form's hidden `account` (the verified `sub` the page was shown for) is exactly the session's own `sub`
   (two tabs opened from two people's links share one jar, and the last link wins: without this a save in
   the first tab would change the second person's password; a different, missing or repeated `account`
   redirects to the forgot page and Auth is never asked; the field only narrows, it never chooses the
   account), then the password (8 characters at least, 72 bytes at most, never trimmed), then calls
   `updateUser({ password })` once, bounded by the 4 s deadline. `resetFailure` maps every Auth answer
   to one message: `same_password`, `weak_password`, the rate limit, Auth unavailable, a lost session
   (a redirect to the forgot page), anything else (`resetGeneric`, one log line). The password is in no
   returned state. After a change Auth ends every other session of the account (a refresh there fails)
   and sends no extra email; this session stays signed in, and "Continue" goes to `/businesses`.
   **A save that times out may still have gone through:** the person sees "unavailable", tries again and
   gets `samePassword`. Accepted.

- **The asking does not depend on whether the email has an account**: the same "sent" text, the same
  cookies and the same time. Only outcomes that cannot depend on the account get their own message
  (a malformed email, the IP limit, Auth unreachable, no usable `Origin`); the account-level limit (one
  recovery email per account per second), a 500, a timeout and any other code all show "sent". Every
  answer that reached Auth takes at least 1.5 s (`RESET_FLOOR_MS`), because Auth answers an unknown
  email in about a millisecond and a known one in tens (it sends the mail inside the request). The
  pure parts are in `src/auth/recovery.ts`.
- **Cookies of the request**: auth-js stores a PKCE verifier (three `-code-verifier` cookies) before it
  posts, and removes it after an error answer. The request action's client (`createRecoveryClient`) drops
  cookie writes made after the request left, so every answer sets the same three cookies, and it does
  not see the session cookie either. A verifier left behind matches no email.
- **Where the link returns**: `<Origin>/auth/recovery?sb_flow_id=<id>` (`/en/auth/recovery` in English).
  `<Origin>` is the server action's `Origin` header, checked to be a bare http(s) origin (Next has
  already compared it with `Host`); with no usable `Origin` the action does not call Auth. The shared
  client sets `experimental.appendPkceFlowIdToRedirects` so auth-js adds `sb_flow_id`.
- **Auth's allow-list**: `auth.additional_redirect_urls` in `supabase/config.jsonc` is
  `http://localhost:3000/**` and nothing else (a test pins it, and fails on any wildcard before the first
  `/`). gotrue matches the entries as globs with only `.` and `/` as separators, so a `*` in the host or
  port slot also matches userinfo (`http://localhost:1@evil/x`) and would let a caller pick the host that
  receives the recovery code. There is no `127.0.0.1` entry: Auth already accepts any loopback host with
  any port on its own, and `site_url` is `http://127.0.0.1:3000`. `localhost` needs the entry, which takes
  effect when the local stack is restarted; until then a request from `localhost` gets an email whose link
  goes to `site_url`.
- **Auth's email** is its built-in English one (a Hebrew or custom email, real SMTP and a link that works
  on another device are T095).
- **Accepted** (T029's approved design): opening the link signs the person in even if they never save a
  password, and the form can be used again for up to an hour (counted from the exchange) in that browser. Another device's access
  token keeps working until it expires, up to an hour, although its refresh token is revoked.
- **Tests**: unit and component tests next to each file; `recovery-callback-real-library.test.ts` and
  `recovery-update-real-library.test.ts` run the real `@supabase/ssr` and auth-js with only `fetch` and
  `next/headers` replaced and read the jar back with a new client; `tests/e2e/recovery.spec.ts` is the
  whole loop through Mailpit (`make e2e`).

### Try it locally

Start the stack (`make up`) and the web app, then open `http://127.0.0.1:3000/sign-in` and use "Forgot
your password?" (Hebrew), or `/en/forgot-password`. Use an email you signed up with (`/sign-up`). The
mail lands in Mailpit, the local mail catcher, at `http://127.0.0.1:54324` (subject "Reset your
password"); open its link **in the same browser**, choose a new password and press "Continue". Local
Auth sends no mail anywhere else. An email with no account shows the same "sent" message and sends
nothing. (Use `127.0.0.1` or `localhost:3000`: only those origins are on Auth's list.)

## Sign in with an emailed code (T214)

`/sign-in` has two ways in, chosen with a segmented toggle (`sign-in-ways.tsx`): the password (the
default, so the e2e helpers keep working) and "קוד במייל". The address typed in one way is handed to
the other. The look of the four auth pages (`sign-in`, `sign-up`, `forgot-password`, `reset-password`)
is T214's: `auth-heading` (title and one line), a ruled line before the link to the other page, and a
"show password" button in the password label's row (`password-field.tsx`).

- **Two steps, one component** (`code-sign-in-form.tsx`). The address step calls `requestCodeAction`
  (`src/auth/code-actions.ts`): `signInWithOtp` with `shouldCreateUser: false` and no redirect URL. A
  code **signs in only, it never makes an account**: an address with no account gets Auth's 422
  `otp_disabled`, no mail and no `auth.users` row, and the person sees the same "sent" state. That state,
  the same cookies (none are written, the session cookie is hidden: `createCodeRequestClient`) and a
  time of at least `RESET_FLOOR_MS` are the rules of the password-reset request. The per-account send
  limit and a failed mail are also "sent"; the IP limit is "rateLimited"; Auth unreachable or not
  configured is "unavailable". A call that hits the 3 s deadline is "sent" (with real SMTP only an
  existing account is slow).
- **The code step** takes the code (`verifyCodeAction`: `verifyOtp`, type `email`). The code is cleaned
  of spaces, dashes and invisible direction marks and must then be exactly 6 ASCII digits, else a
  message and no request. Auth answers every refusal alike (403 `otp_expired`: wrong, used, replaced,
  another address's code, no account, expired), so there is one message, worded "expired" when the code
  step's `sentAt` (a hidden field, only a wording hint) is more than 10 minutes old. A refusal waits the
  same floor. Success leaves exactly the new session in the jar and no verifier cookie, whoever was
  signed in before (`createExchangeClient`), and goes to the checked `next`. "Send again" is disabled
  for 60 s with the count shown (not a live region); "another address" returns to the first step.
- **Config that goes with it** (`supabase/config.jsonc`, `auth.email`): `otp_expiry` 600,
  `otp_length` 6, `max_frequency` "60s", and `template.magic_link` →
  `supabase/templates/magic_link.html` (Hebrew, then English, the code, no link). They equal the
  constants in `src/auth/code.ts`; `otp-config.test.ts` fails if they drift. **Auth's default mail holds
  only a link and no code**, so a stack still on the old config cannot sign in by code: the owner
  restarts it (`make down`, `make up`) after this change.
- **Tests**: `code.test.ts`, `code-actions.test.ts` (units), `code-real-library.test.ts` (the real
  `@supabase/ssr` and auth-js, only `fetch` and `next/headers` replaced; the jar is read back with a new
  client), the component tests next to the components, and `tests/e2e/sign-in-code.spec.ts` (through
  Mailpit; it reads the code from the mail and never prints it).

### Try it locally

After the stack runs the new config, open `http://127.0.0.1:3000/sign-in`, choose "קוד במייל", type the
address of an account you made at `/sign-up` and press "שליחת קוד". The mail lands in Mailpit
(`http://127.0.0.1:54324`, subject "קוד הכניסה שלכם | Your sign-in code"); type its 6 digits (with or
without a space in the middle) and press "כניסה".

## Continue with Google (T215)

A button above the email form on `/sign-in` and `/sign-up` (`components/google-button.tsx`, the mark is the file
`public/google-g.svg`, then an "או" divider), shown only when Auth says Google is on: the page asks
`isGoogleEnabled()` (`src/auth/auth-settings.ts`: `GET /auth/v1/settings`, 3 s deadline, a good answer kept 30 s, an
unreadable one 5 s; off or unreadable is "no button"). The design is ADR-028; the owner's steps are
`docs/runbooks/google-sign-in.md`.

- **Start** (`google-actions.ts`, `startGoogleAction`): checks `Origin` (`requestOrigin`), the proxy's "Auth down" flag
  and Auth's settings, then `signInWithOAuth` (provider `google`, `prompt=select_account`, default scopes, `next`
  checked by `safeNextPath`) through `createOAuthStartClient` (it writes the PKCE verifier cookie and hides the session
  cookie, so it never refreshes or clears a session), and `redirect`s only to Auth's own `/authorize`. Anything else
  is the "not available" notice, never Auth's raw JSON. The button is disabled while the action runs.
- **Return** (`src/app/[locale]/auth/google/route.ts`): built on the recovery callback's helpers (`callbackParams`,
  `callbackFailure`, `createExchangeClient`). GET only (HEAD 405); exactly one `code` and one `sb_flow_id`; the exchange
  with the flow id; exactly the new session is left and every verifier cookie expired; a 307 to the checked `next`
  (read again from this request) ending in `#`, `no-store`. Every failure goes to `/sign-in?error=google` (cancelled,
  refused, used, expired, no verifier) or `?error=unavailable` (Auth down, slow or limiting); the page shows a notice
  above the form until the first form is submitted (`google-notice.tsx`). Auth's `error_description` is never read.
  The proxy skips the session refresh on this path (`isGoogleCallbackPath`), as on the recovery callback.
- **Tests**: `google.test.ts`, `auth-settings.test.ts`, `route.test.ts` and the component and page tests;
  `google-real-library.test.ts` and `google-callback-real-library.test.ts` run the real `@supabase/ssr` and auth-js
  with only `fetch` and `next/headers` replaced; `tests/e2e/google.spec.ts` runs with Google off (as CI does).

## The frame of a page (T073)

The root layout draws no header, because a layout below it could not remove one and the dashboard has
the design's sidebar instead. **A new page must bring its own frame**, exactly one, somewhere between
itself and `[locale]`:

- `HeaderFrame` (`header-frame.tsx`): the header with the product and the language switch, and the
  centred column. Put it in a `layout.tsx` beside the page that does nothing else (`sign-in/layout.tsx`),
  or around every state the page returns where `route-boundaries.test.ts` allows no layout
  (`businesses/new/`, `reset-password/`). It must not read a cookie or a header: who the person is is the page's or its layout's question.
- `AppSidebar` (`app-sidebar.tsx`): for a page of one business. `businesses/[id]/layout.tsx` draws it from
  the business it has loaded, so a page under `[id]/` adds nothing. The layout's error state has no
  business, so it uses `HeaderFrame`. Its items are the one list in
  `sidebar-items.tsx` (T102): **a new page under `[id]/` is one entry there** and a label in `Sidebar.*`.
  The current item comes from the path: the longest one the page is at or under, the overview when there is
  none. Links between pages of one business are plain `<a>`, not `Link`: a client-side link fetches the page
  but not the layout, so an old sidebar would stay around a new answer. Under the name is the city from the
  Brain, or the category while there is none or the Brain cannot be read. Below `md` only the mark, the
  business and the "תפריט" button show (139 px tall at 375 px); the rest opens under them, and needs JavaScript.

**The account entries (T075).** `HeaderFrame` takes one optional prop, `account`. With `"link"` the end of
the header holds, in this order, the link "החשבון שלי" to `/account`, the sign-out button and the language
switch; with `"current"` (on `/account` itself) the link also has `aria-current="page"`. Without it the
header is what T073 drew. The caller decides, the frame never looks: it reads no cookie and calls no
`getClaims()`. So only a layout or page that has passed
`requireUser` passes it: `(list)/layout.tsx`, `account/layout.tsx`, `businesses/new/page.tsx` and the
error branch of `businesses/[id]/layout.tsx` (the dashboard itself has the sidebar, which has both).
**Pass it on every branch that builds its own frame**, error states included, or the owner on that
screen cannot leave: `src/account-entries.test.ts` lists who passes it, and each file's own test checks
each branch. Home, sign-in, sign-up, forgot and reset password, the not-found and error pages and the
global pages have no entries, whatever the browser holds (a signed-in person on a 404 sees none). The two
buttons are the kit's quiet (`ghost`) button, 44 px; the language switch stays `secondary`. The three
are one group in the markup: at 390 px it does not fit beside the product name, so the header's row wraps
and the whole group goes to a second row, in the same order (no `order-*`, so Tab follows what is seen).
The header's row wraps only when it has the group (`AppShell`'s `wrapHeaderEnd`), so the signed-out
headers and the two global pages are unchanged. In the sidebar the account link is an item like "כל
העסקים", sign-out is the quiet button lined up with the items, and in the phone's open menu the link, the
button and the switch share one wrapping row.
No design draws these entries; they are built from the tokens.

**`/` and `/en` are for a visitor (T228).** `(shell)/layout.tsx` asks `currentSession()` and sends a
signed-in person to `/businesses` in the same language, with a real 307: the check is above
`(shell)/loading.tsx`, which would otherwise have answered 200 first. Signed out, a session Auth refuses, or
one that cannot be checked (`AuthUnavailableError`, and only that) shows the welcome page. Both pages are
rendered per request and never stored by a shared cache (they were prerendered before T228). It is not a
gate: `/businesses` checks the session for itself.

`[locale]/not-found.tsx` and `error.tsx` render directly inside the root layout and wrap themselves.
`global-not-found.tsx` and `global-error.tsx` build their own document with `AppShell`.
`src/frames.test.ts` fails on a page with no frame, on one with two, and on a frame in the root layout.

## Businesses list and dashboard (T046)

- **Routes:** `/businesses` (Hebrew) and `/en/businesses` list the businesses the API says the signed-in
  user belongs to (empty state, list, error; its `loading.tsx` shows `Loading.label`). `/businesses/<id>`
  is one business's dashboard: its name, time zone, category and the caller's role (the design's KPIs
  come later). The create page is T072 (below).
- **Way back (T073):** the dashboard has the sidebar, whose "כל העסקים" link goes to the list. The
  dashboard's error state, the create page and `/account` (T075) have no sidebar and show the same link
  above their title.
- **Account and sign-out (T075):** every state of the list, and the dashboard's error state, has them in
  the header (the dashboard in its sidebar). The states' own bodies hold only their retry link: the
  button that used to sit beside it is the frame's now.
- **Default landing:** `DEFAULT_NEXT_PATH` (`src/auth/next-path.ts`) is `/businesses`, for sign-in and
  sign-up alike, and for a refused `next`.
- **API client** (`src/api/businesses.ts`, `server-only`): `listBusinesses(token)`,
  `getBusiness(token, id)` and, from T072, `createBusiness(token, body)` all go through one request helper
  (`apiRequest`: GET or POST with a JSON body, bearer token, `redirect: "manual"`). They return a result (`ok`,
  `unauthenticated`, `not_found` for one business, `error`; and for the create also `invalid` with the
  fields a 422 names, read from `error.details[].loc`, and `unavailable` for a 503, no answer or the
  timeout), never throw, use `cache: "no-store"`, an 8 s timeout and the user's own token. A shape guard
  checks every field of `BusinessView` (known `category` and `role` codes, `id` a UUID); anything else is
  the error state. The log line holds a status, an error code and a request id, never the token or a name.
- **The 404 and the sign-in redirect come from a layout.** `businesses/[id]/layout.tsx` checks the id
  as a canonical UUID first (`src/business/id.ts`: a malformed id is a 404 before any session check or API
  call), then the session, then `GET /v1/businesses/{id}` through `loadBusiness` (`src/business/load.ts`,
  React `cache`: layout and page make one call). The API's 404 for another user's business and for an id
  that does not exist is one not-found page. The `next` of a sign-in redirect is built from the validated,
  lower-case id. **No `loading.tsx` may sit above that layout** (it would turn every `notFound()` into a
  200): `src/route-boundaries.test.ts` fails if one appears in `app/`, `[locale]/`, `businesses/` or
  `[id]/`, so the dashboard has no streamed loading screen, and the list's loading state lives in the
  `businesses/(list)/` group, which holds only the list page. Never add `generateStaticParams` to `[id]`:
  `dynamicParams = false` at the root would 404 every id it did not list. Measured on Next 16.4.6 with
  `next build` and `next start`: a dynamic `/businesses/<uuid>` renders under the root's
  `dynamicParams = false`.
- Category and role labels come from the catalogues by code (`Categories.*`, `Businesses.role*`), never
  the raw code. Business names are text inside `<bdi>`, and wrap (`wrap-anywhere`).

## Create a business (T072)

- **Route:** `/businesses/new` (Hebrew) and `/en/businesses/new`. It sits beside `(list)/` and `[id]/`,
  not inside `(list)/` (that group's layout and `loading.tsx` would wrap it), and has no `loading.tsx`
  and no layout, so the redirect `requireUser` throws is a real 307 and the static `new` segment wins
  over `[id]`. The list links to it (`Businesses.createCta`): in the page header when there are
  businesses, under the empty text when there are none. A signed-in owner enters a name, keeps Israel's
  time zone or asks for another one, picks one of five categories (required, no default) and lands on the
  new business's setup screen.
- **The action** (`src/business/actions.ts`, `createBusinessAction`, a server action, so Next refuses a
  request from another origin) runs in this order: `requireUser` first; then every field is checked again
  with `src/business/rules.ts` and every problem is returned together without calling the API; then
  `POST /v1/businesses` through `createBusiness` (`src/api/businesses.ts`) with a body built from the
  three checked values only (the rest of the `FormData` is never read, so `id`, `role` or Next's own
  fields cannot be forwarded); then a redirect to `/businesses/<id>` with the id the API made. A 401 goes
  to sign-in; 422 on a field, 503 / no answer / timeout, and anything else become a message key in the
  returned state, never text. The typed name, the chosen zone and the chosen category come back in the
  state, because React 19 resets the form when the action ends. No idempotency key: the button is
  disabled while the request runs (T008 Q3).
- **Rules** (`rules.ts`, a plain module, so the client form can import the category codes) mirror the
  API's: the name must have no control, surrogate, format (`Cf`: bidi marks, zero-width characters),
  line or paragraph separator character (checked before trimming, so a pasted RLM is refused), 1 to 120
  code points after trimming (not UTF-16 units) and at least one letter or digit; the category is an own
  key of `CATEGORY_CODES`; the zone is an exact member of `timeZoneOptions()`. If the API's rule changes,
  change this file; the API still checks last and a refusal comes back as a 422 on that field.
- **Time zones:** `timeZoneOptions()` is `Intl.supportedValuesOf("timeZone")` of the **server** (never the
  browser: its ICU can differ, and the action checks against the server's list), filtered by the API's
  policy (`UTC` or an `Area/Location` name; no `Etc/*` other than `Etc/UTC`; no `Factory`, `EST`), plus
  `UTC`, which Node's list does not have (neither `UTC` nor `Etc/UTC`) and the API accepts. It uses ICU's
  older names (`Asia/Calcutta`, `Europe/Kiev`), which the API accepts. The page computes it and passes
  it to the form as a prop. If the API ever refuses a zone Node lists, the owner sees the time-zone
  message and keeps what they typed.
  **The list is not shown until it is needed (T361):** the form says "Israel time" and sends
  `Asia/Jerusalem` in a hidden field; "Another time zone" puts the select in its place and moves the focus
  to it in the same step (`flushSync`). The select is there from the start when the returned state or the
  language switch's draft holds another zone, or the zone has an error; once shown it stays.
- **Form** (`create-business-form.tsx`, like `sign-in-form.tsx`): each field has an always-present
  `role="alert"` region, empty until there is an error; a field in error is `aria-invalid` and described
  by its region (for the category, the radios carry `aria-invalid` and the fieldset `aria-describedby`);
  an error about no field is in the region above the button; focus goes to the first field in error.
  The category is a radio group drawn as the design's segmented toggle: the radio is `sr-only`, so the
  **label draws the focus ring** (`has-focus-visible:`) and the checked fill (`has-checked:`). Do not drop
  those classes: the global `:focus-visible` outline would land on an invisible input.
- **The language switch keeps what was typed (T075).** The switch on this page goes to the same form in
  the other language, and the name, the time zone and the category come along, both ways, with no
  question. It is one value in browser memory (`src/business/create-draft.ts`), handed over once: the
  form registers a reader of its own three fields while it is mounted; `LocaleSwitch` calls `keepDraft()`
  in its `Link`'s `onNavigate`, which Next runs only for a client-side navigation (not for a cmd-click
  that opens a tab), and that stores what the reader returns; the next create form takes it as its first
  state and clears it after it mounts (never while rendering, which React may do twice), and the form
  that stored it clears it when it unmounts. Going from `/businesses/new` to `/en/businesses/new` is a
  client-side navigation (the `[locale]` segment changes but the root layout does not), so the memory
  survives it. Only the create form registers; the auth forms never do. What is kept is checked like any
  other value (a zone not in the list or an unknown category gives the field's normal start; the
  server action checks everything again). Nothing is kept while the form is being sent (its fields are
  disabled, so there is no `name`), and error messages are not carried over. So a draft exists only
  between the tap and the next form: "כל העסקים", a reload, Back, a sign-out or a closed tab leave
  nothing, and nothing is written to the URL, a cookie, `localStorage` or `sessionStorage`. The module is
  also loaded on the server, where only event handlers and effects may write to it. Without
  JavaScript, or before hydration, the switch is a plain link and the values are lost, as before.
- **Logs:** the API client logs `POST /v1/businesses`, a status or error class, and the error code and
  request id (`describeEnvelope`); never the token, the name, the zone or the API's `details`.

## The Business Brain and publishing (T102, T201)

- **Routes:** `/businesses/<id>/details` is the first page, "המוח העסקי" (`details-overview.tsx`): the draft
  banner, the publish panel, what waits for a decision (`waiting-suggestions.tsx`), every fact by section
  (`brain-facts.tsx`) and the last changes (`changes-card.tsx`). One suggestion with its form is at
  `/details/suggestions/<id>`. The sections (`src/business/sections.ts`) are at `/details/<section>`.
- **An entry in words:** by kind, as the API names it (`src/business/entries.ts`): `EntryValue` and
  `useEntryName` (`entry-value.tsx`), `SourceName`, `SourceDetails` and `FactSource` (`source-line.tsx`),
  `StatusPill`. What came from a page or a file is text in its own direction, and an address is never a link.
- **Reading:** a page calls `businessParams(params)` (locale and checked id, or 404), then
  `loadDetails(locale, id)` (`src/business/load.ts`): the business, its Brain and the live version, each one
  API call per request, shared with the layout. An `error` is `DetailsLoadError` with the page's own title and
  a retry of that page. When the business itself cannot be read, the layout shows `BusinessLoadError`, which
  takes both from the path. Two reads are of what a page can do without, so a failure is null and not the error
  state: `loadWaitingCount`, the sidebar's badge (2 seconds at most, owner and administrator only), and
  `loadReview`, the suggestions, origins and last changes. Null is "could not be read", and the page says so.
- **Undo:** the answer of a save does not name its change. `withChange` (`src/business/saved-change.ts`) reads the
  last changes before and after the save and takes the one that is new, this person's and of what was saved; when
  that is none or more than one, nothing is offered. A form that stays gets it in its state. A list's entry ends on
  a redirect, so its change goes in the cookie `saved-change`, of that one address, which `SavedNotice` deletes when
  it is shown. `undoAction` is the one undo, and what came of it is a message that takes the focus (`undo.tsx`).
- **Suggestions:** `src/business/suggestions.ts` groups them (those that differ are one set) and says their status;
  what may be approved with others is the API's `blocks`, never decided here. The words of one are
  `suggestion-content.tsx`, made on the server; choosing and deciding is `waiting-list.tsx`. One decision runs at a
  time, and its message takes the focus where the suggestion is or was. An approval sends back `updated_at` of the
  entry it was shown as text: a `Date` loses its microseconds, and the API would say that the entry changed. After a
  decision, and after a refusal that has something new to show, the action calls `refresh()`.
- **A suggestion's own form** (`suggestion-form.tsx`): `src/business/suggestion-forms.ts` reuses the forms below, and has
  one of a single day and of a single policy. An approval there ends on the first page, with the one-page cookie
  `approved-suggestion` for its message. The API has no read of one suggestion, only of what waits, so any id that is
  not in that list is "not waiting any more", a 200 (or "not among the ones shown", when there are more than the API
  gives); only an address that is no id is a 404. The form holds the whole entry, so it also sends what it started with
  (`started`): after any refusal only what the person changed is kept (`changedValues`; a price, and the hours of a day,
  change as one), and the rest is the entry as it is then. The card beside it has every field as it is now.
- **Writing:** a server action starts with `openAction(formData, pathOf)` (`src/business/action-context.ts`:
  the hidden `locale` and `business` fields and the session) and sends one `saveBrain` or `publishBrain`
  (`src/api/brain.ts`; the undo and the decisions are in `src/api/proposals.ts`, what they share in `src/api/call.ts`). Every
  answer of the API is one status: `ok`, `invalid` (`fields` are paths such as `name`, `days.2.opens_at`, and
  `""` for a rule between fields), `duplicate` (`field`), `limit`,
  `forbidden`, `not_found`, `unauthenticated`, `unavailable`, `error`, and for a publish `refused` with its
  reasons. The API's own text is never read. After a save that worked, call `refresh()`.
- **Sections** (`/details/[section]`, `/new` and `/[entry]` under those with a list): one table of forms,
  `src/business/details-forms.ts`, says for each form its fields, the body it sends and the field an API path
  belongs to; `details-actions.ts` is the one save and the one delete. Every value is text and the web checks
  none: empty is `null`, "not known", and the API refuses the rest. The page is drawn by
  `details-section.tsx` (frame, list, rows), the form by `details-form.tsx` (what was typed, errors at their
  field, focus, pending) around the fields of `details-fields.tsx` and `day-fields.tsx`. A new field is one
  name in the table, one in its body and one `TextField`; a test fails when a form does not draw a field it
  sends. The same fields are text for a role that may not edit.
- **Hidden, not removed:** the hours of a closed day and the amount of a price that has none stay in the form,
  so changing the choice back finds them; they are not sent. What shows follows the select itself
  (`useChoice`), because the browser and a person can both change it before React runs.
- **A call that fails in the browser** (no network) must not replace the page: a form of these pages gives
  `useActionState` its action through `orUnavailable` (`src/business/or-unavailable.ts`).
- **Roles:** `canEdit` and `canPublish` (`src/business/labels.ts`) choose what is drawn. The API decides, and
  a role that changed behind the page's back is its 403.
- **Publishing** is the owner's button. A second click cannot send it (the button is disabled), and a second
  post would only find that nothing changed. The panel does not say whether there are unpublished changes:
  nothing tells us that before a publish.

## Routing details worth knowing

- The proxy skips only `/api/`, `/trpc/`, `/_next/` and `/_vercel/` (the matcher in `src/proxy.ts`).
  Those paths get no locale: an unknown `/api/x` is answered by `global-not-found` in Hebrew. For
  everything else the proxy function runs, in this order:
  1. A path that cannot be decoded (`/%ZZ`, `/en/%ZZ`, `/%ZZ.txt`), that decodes to a control
     character (`/%00`, `/%0A`, `/a%09b`), to U+2028 or U+2029 anywhere, or that ends in a space
     (`/%20`, `/en/sign-in%20`, with or without slashes after it), is rewritten to a path no route
     matches (`/he/%25ZZ`, `/en/%25ZZ`, `/he/%2500`, `/en/sign-in%2520`), so it shows the not-found
     page with status 404, in English under `/en` and in Hebrew otherwise. Without this next-intl
     hands an undecodable path to Next, which answers 400 in dev and a plain-text 500 under
     `next start`. For the others, next-intl or the URL parser would drop the character and serve
     the path without it, so two URLs would give one page: next-intl removes tab, LF and CR from
     the decoded path (`/a%09b` would be served as `/ab`); the URL parser in its `new URL(...)`
     strips C0 controls and spaces at the ends (`/%00` would be served as the home page,
     `/en/sign-in%20` as `/en/sign-in`); and next-intl's `getNormalizedPathname` matches the path
     with `(.*)`, which stops at U+2028 and U+2029, so the rest of the path is lost
     (`/en/sign-in%E2%80%A8` would be served as `/en/sign-in`). A space that is not at the end, and
     whitespace that nothing strips (NBSP, U+3000, BOM), are different URLs and are left alone.
     The rewrite is not a redirect, and its target always starts with `/he/` or `/en/` on the same
     origin. It is built from the raw request URL, not from `request.nextUrl`, which names
     `localhost` under `-H 127.0.0.1` and would make Next fetch the target from "another host".
     Repeated slashes and backslashes (`//en`, `/en//sign-in`, `/\x`) never reach the proxy: Next
     answers them with a 308 to the collapsed path first (measured on Next 16.4.6 under `next dev`
     and `next start`, T024). The proxy relies on that; check it again on a Next upgrade.
  2. A path that ends in a static-file extension (`.ico`, `.png`, `.txt`, `.json`... see
     `src/proxy-paths.ts`) goes straight through: a file in `public/` is served, and a missing one
     (`/foo.txt`, `/en/x.json`) gets the same not-found page as any other unknown URL. Add an
     extension to `proxy-paths.ts` when a new kind of file goes into `public/`. Other dotted paths
     (`/users/jane.doe`) are not files and are handled in step 3. The session refresh is not done
     for them.
  3. Everything else: the session is refreshed (`proxy-session.ts`: a Supabase client over the
     request's cookies, `getClaims()`, errors caught and logged by name only), then next-intl routes
     the request, then the refreshed cookies and the three cache headers are copied onto whatever
     next-intl returned (a rewrite, a `next` or a redirect). The refresh comes first so the request
     next-intl forwards already carries the new cookie and the page sees the new session.
- **The language of the proxy's own 404s (T038)** is read from the raw path the way next-intl reads
  it for a page: the first segment decoded with `decodeURI`, compared without regard to case
  (`localeFromRawPath` in `src/proxy-paths.ts`). So `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ`
  and `/EN/x.json` get the English 404; `/en%2Fx`, `/%2565n/x` and `/eng/x` are Hebrew. The rewrite
  target keeps the raw path under the canonical prefix (`/en/%2565n/sign-in%2520`). `global-error`
  keeps `localeFromPathname` (no decoding, case-sensitive) on purpose.
- **Dot segments are resolved before the proxy runs, and that is the intended behaviour (T038, owner
  decision).** `request.nextUrl` is built with the WHATWG URL parser, which resolves `.`, `..`, `%2e`,
  `.%2E` and `%2e%2e`, and so does Next's routing. `/en/%2e%2e/sign-in` is `/sign-in` (Hebrew:
  `..` removes `en`), `/en/x/../sign-in` is `/en/sign-in`. Browsers resolve them before they send,
  and the proxy never sees the raw path, so there is no redirect and no 404 for them, nor for
  `/%65n/sign-in` (200, English) and `/EN/sign-in` (next-intl's 307 to `/en/sign-in`).
  `src/proxy.test.ts` pins what next-intl receives; re-check it on a Next upgrade.
- **No page can be framed (T038).** `next.config.ts` `headers()` puts `Content-Security-Policy:
  frame-ancestors 'none'` and `X-Frame-Options: DENY` on `/:path*`. Next sets them on every response
  it serves, including the proxy's rewrite, `next` and redirect, `public/` files, `/_next/` assets,
  `/api/` and the 404s; the proxy cannot do that (it does not run for `/_next/` and `/api/`). Next's
  own internal 308s return before the header routes and carry neither header: the repeated-slash one
  (`/en//sign-in`) and the trailing-slash ones (`/en/sign-in/`, `/en/sign-in/.`, `/api/x/`). They
  have a short text body (the target path) and `Refresh: 0;url=<target>`; the target has both
  headers and a framed navigation follows the redirect to it, so the page is never shown in a frame
  (measured on Next 16.4.6, `next start`). A page that must be embedded later needs its own rule there. Chromium shows an error page inside a frame (`ERR_BLOCKED_BY_RESPONSE`).
- **The language switch drops an unsafe `next` (T038).** `switchHref` (`src/i18n/switch-href.ts`)
  keeps a `next` only when there is exactly one and `safeNextPath(value) === value`; otherwise every
  `next` is dropped and the page uses its default (`/businesses`). Other parameters are kept, in order.
- `export const dynamicParams = false` in `[locale]/layout.tsx` makes `he` and `en` the only valid
  first segments. A one-segment path the proxy lets through, such as `/robots.txt`, would otherwise
  match `[locale]` and hit the layout's `notFound()`, which gives the empty error shell described
  below; now it gets `global-not-found` like any other unknown URL. It is not available with
  `cacheComponents`: turning that on brings the empty shell back for those paths. In Next 16.4.6 it
  applies to the whole `[locale]` route tree (`next/dist/build/static-paths/app.js:708-711`): a future
  child page with its own `generateStaticParams` will 404 every param it did not generate, and its own
  `dynamicParams = true` cannot undo it.
  **It no longer covers `/[locale]` itself (T228):** Next applies it only to a route it could prerender, and
  the home page now reads the session. A missing one-segment file (`/robots.txt`, `/favicon.ico`) would get
  Next's bare 404, so an `afterFiles` rewrite in `next.config.ts` sends it where no route matches, which is
  `global-not-found`. Files in `public/` are served before it. `urls.spec.ts` checks it.
- For such a one-segment static-file path (`/robots.txt`) Next runs the proxy twice per request, under
  `next start` as well as `next dev`. Anything added to the proxy must be safe to run twice and
  must go after the early returns (the session refresh does; a test runs the proxy twice on one
  request). The session refresh is a convenience, not the auth gate: the proxy never redirects, and
  protected pages and server actions check the session on the server with `requireUser`.
  `request.nextUrl.pathname` is the raw path (`/%65n/account` is not `/en/account` there): the proxy
  uses it only for the malformed-path and static-file steps, and a later branch on the path must use
  next-intl's decoded path or the rewrite target. Only the warning is dev-only: in
  `next dev` such a request logs a `MaxListenersExceededWarning` from Next's dev error render; it is
  harmless.
- The language switch keeps the query string (`?x=1`), not the `#hash`, and on the create page it also
  keeps the form's values (see "Create a business"). It reads `useSearchParams`,
  which in a prerendered page needs a `<Suspense>` boundary or `next build` fails. The fallback is the
  same link without the query; a page rendered per request (`/` and `/en` since T228) has the query in
  its server HTML.
- A URL no route matches (`/anything`, `/en/anything`) gets `global-not-found`: status 404, `lang`,
  `dir`, title and text in the server HTML. This needs `experimental.globalNotFound` in
  `next.config.ts`.
- A page that calls `notFound()` itself shows `[locale]/not-found.tsx`. In Next 16.4.6 the server
  HTML of that response is an empty error shell (`<html id="__next_error__">`) and the browser
  renders the page after loading the script; without JavaScript it is blank. A page under `(shell)/`
  that calls `notFound()` answers 200 instead of 404 because `loading.tsx` wraps it. Keep
  `notFound()` for rare cases, or show a "not found" state in the page itself.
- `next.config.ts` sets `skipProxyUrlNormalize` because, with `-H 127.0.0.1`, Next otherwise sees
  next-intl's rewrite from `/` to `/he` as a request to another host and redirects `/` to itself.
  See `docs/references/web-i18n-rtl.md`.
- When Next is upgraded, revisit `experimental.globalNotFound` and `skipProxyUrlNormalize`: check
  whether each is still needed and still behaves the same.
