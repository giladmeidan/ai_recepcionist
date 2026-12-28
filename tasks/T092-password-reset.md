---
id: T092
title: Password recovery, part B: link callback, new password, sign-in link, e2e journey
group: phase-0
track:
tags: security, ui
depends: T029 part A (done, #81), T013 (done, #80)
touches:
status: done
lane:
branch: task/T092-password-reset
pr: 82
done: 2026-12-02
waits:
spend:
---
# T092 — Password recovery part 2: callback, set-new-password page, sign-in link, e2e journey

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` `ui` |
| Depends on | T029 part A (done, #81), T013 (done, #80) |
| Branch | `task/T092-password-reset` (cut from `beb7bdc`) |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

The emailed link from `/forgot-password` works: it opens a page where the owner chooses a new
password of at least 8 characters, stays signed in and continues to their businesses. Sign-in links
to the flow. A Playwright journey proves the whole loop through Mailpit.

This finishes product plan WS-1 (password recovery, M0). It is not on the Phase 0 exit path. It
closes a hole on `main`: today nothing links to `/forgot-password` and the emailed link is a 404.

### How this brief relates to T029

`tasks/T029-password-recovery.md` planned both parts. This file stands on its own for what to build
and how it is checked. Facts F2–F12 and decisions D1, D8, D9, D10 there still hold, with the changes
listed under "Changed from T029". Where the two differ, **this file wins**. Numbers B1–B9 and C1–C5
keep their meaning; B10–B12 and E1–E2 are new.

### Constraints for every agent on this task

- **Owned files:** `apps/web/**`, `tests/e2e/**`, `tasks/T092-password-reset.md`,
  `tasks/evidence/T092/`, and `docs/process/testing.md` (only its "End-to-end" section, for E1). Nothing else.
  A line for any other file goes into the Outcome draft.
- **No** new dependency, migration, `supabase/config.jsonc` change or email template.
- **The shared stack.** It already runs T029's config, so nothing needs a restart. Never `make down`,
  never stop or restart a container. `make status` is fine.
- **Ports.** The owner's own `make start` holds 3000 and 8010. Never stop it, nor any process you did
  not start. Use `127.0.0.1:3092` (web) and `127.0.0.1:8092` (API), or any free port: Auth accepts
  every port on a loopback IP. Use `127.0.0.1`, not `localhost` (only `localhost:3000` is allowed).
- **Test users** are `t092-<run>-…@example.com`, `<run>` unique to your run. Delete them with
  `delete from auth.users where email like 't092-<run>-%'` (`psql -U postgres` in
  `supabase_db_ai_recepcionist`), never `t092-%`. The Playwright journey uses the harness's own
  `e2e-<name>-<run>@example.com` instead.
- **Mailpit** (`http://127.0.0.1:54324`) is shared. Delete only through
  `DELETE /api/v1/search?query=to:"<your own address or run prefix>"`. **Never call
  `DELETE /api/v1/messages` without IDs: it deletes everybody's mail.**
- **No secrets in output or evidence:** no token, code, flow id, cookie value or key. Mask as
  `<token>`, `<code>`, `<id>`, `<value>`.
- **Auth's limits are per IP and shared** with every session and the integration tests, per 5 minutes:
  about 30 sign-ups and sign-ins together, 30 `/recover`, 30 `/verify`. On `rateLimited`, wait; do
  not loop.
- **`make e2e`, `make build` and `make verify` never at the same time in this worktree:** they share
  `apps/web/.next`. The same holds for your own `next start`.
- **Copy.** Any new or changed Hebrew or English beyond the approved keys below goes to the
  orchestrator through the task session as a he/en line, before it is built in.
- **Orchestrator's work, not yours:** merging, bringing `main` in, pushing, `tasks/BOARD.md`,
  `HANDOFF.md`. Follow-ups and handoff lines go in the Outcome draft.
- No Claude API call is made by this task.

### What part A left, and the new facts

Read on `beb7bdc`. Facts marked **live** were run by the planner on the shared stack on 2026-12-02
(own user, deleted after). Facts marked **library** were run against the installed `@supabase/ssr`
0.12.7 and auth-js 2.119.2 with a stubbed `fetch`.

- **P1. Ready to use.** `recovery.ts` (`recoveryRedirectUrl`, `waitUntil`), `form-input.ts`
  (`localeOf`), `supabase-server.ts` (`cookieMethods(store, accept, hideSession)`, not exported),
  `isAuthOutage`, `describeAuthError`. The flow-id flag is already on the shared client. The
  `test-support.ts` stubs for `exchangeCodeForSession` and `updateUser` were removed in T029's fix
  pass: add them back.
- **P2. The emailed link (live).**
  - `GET /auth/v1/verify?token=…` answers 303 to the `redirect_to`, with `code` and `sb_flow_id` in the query.
  - The same link again answers 303 with `error=access_denied`, `error_code=otp_expired`,
    `error_description`, and no `code`.
  - Both the HTML and the text of the email hold the link; in the HTML its `&` is `&amp;`.
- **P3. The recovery session (live; confirms T029's F10 and F9).**
  - `amr` is `[{"method":"recovery","timestamp":<seconds>}]`, and a refresh keeps it unchanged.
  - The access token lives 3600 s.
  - `PUT /user` with the current password gives 422 `same_password`. After a change, another session
    of the same user gets 400 `refresh_token_not_found` on refresh. Auth sends no extra email.
- **P4. The session cookie is close to the split size (live).** `@supabase/ssr` splits a value over
  3180 characters into `sb-127-auth-token.0`, `.1`. A recovery session for a 32-character email is
  already 2947. So one browser can hold one form and receive the other. The reader takes the
  unsplit cookie **first**.
- **P5. A refused refresh wipes the verifiers (library).** When an auth-js client reads an expired
  session and the refresh is refused, it removes the session **and every `-code-verifier` cookie**.
  P3 makes that state ordinary: a password change on one device leaves it on the others.
- **P6. The same hazard at the callback, in three places:**
  1. **The proxy runs first (library).** `refreshSession` calls `getClaims()` on every page path,
     `/auth/recovery` included. With an expired and refused session it wipes the verifier from the
     request, and the handler then finds none: a good link shows "no longer works". Hiding the
     session inside the handler does not help, because the damage is done before it runs.
  2. **The exchange's own client (library).** `createServerClient` subscribes to auth events, which
     reads the session and starts a refresh **at the same time** as the exchange. In every order
     the planner tried the exchange still won, but it is a race, and it spends the other session's
     refresh token.
  3. **Hiding the session alone is not enough (library).** The library removes old chunks only for
     names it can see. With the session hidden, user A's unsplit cookie in the jar and B's new
     session split in two, the browser keeps both, and **the next read returns A**. With A split and
     B unsplit, A's chunks are left behind.

### Design decided here

- **D1. The callback** is a route handler, `GET` only, at
  `src/app/[locale]/auth/recovery/route.ts`. It calls `exchangeCodeForSession(code, { flowId })`
  with the `sb_flow_id` from the URL. Never call it with a missing flow id: the library would fall
  back to the legacy verifier.
- **D2. The exchange's client does not see the session cookie** (`hideSession`, as
  `createRecoveryClient`). Nothing is refreshed or cleared, whoever is signed in.
- **D3. After a successful exchange the jar holds one session, the new one.** The handler deletes:
  - every request cookie that is a session cookie (`SESSION_COOKIE`) and was not just written;
  - every request cookie whose name starts with `sb-` and ends with `-code-verifier` (T031's sign-up
    leftovers included).

  After a failed exchange it touches no session cookie: whoever was signed in stays signed in.
- **D4. The proxy does not refresh the session on the callback path.** A pure helper in
  `proxy-paths.ts` names the path, with and without a locale prefix, and the branch sits just before
  `refreshSession`. next-intl still routes the request.
  - A spelling it misses (`/%61uth/recovery`) only brings back the refresh, so the raw path is
    enough; say so in the comment, because `proxy.ts` warns about branches on the raw path.
  - So `x-aibos-auth-down` is never set on this path. The exchange has its own 3 s deadline.
  - **Rejected:** making the proxy drop verifier removals on every path. It is wider, and it still
    leaves a pointless refresh of the old session racing the new one.
  - **Accepted:** signing out, or a refused refresh on some other page, between asking for the link
    and opening it still drops the verifier. The person sees `linkInvalid` and asks again.
- **D5. The handler answers with a relative `Location`** (`/reset-password`, `/en/reset-password`),
  built with `getPathname`, and `Cache-Control: private, no-store`. Do not build an absolute URL from
  `request.url`: with `-H 127.0.0.1` Next names `localhost` there (see `proxy.ts`), and the cookies
  would be on the wrong host. There is no `next` anywhere in this flow.
- **D6. Only a fresh recovery session may set a password without the old one** (T029 D8, Q3). The
  page and the action both check:
  - everything `session.ts` checks today (`getClaims`, ES256 with a `kid`, fail closed);
  - an `amr` entry that is an object with `method: "recovery"` and a finite numeric `timestamp` no
    more than 3600 s old.

  Otherwise redirect to `/forgot-password?error=link`. Split `checkSession` in `session.ts` so that
  `requireUser` and the new check share the reading part; do not copy it. `requireUser` behaves
  exactly as before. Comment: this is a stricter gate in front of Auth, not tenant authorization.

  Add no `loading.tsx` above or beside the page: the redirect would arrive after a 200
  (`route-boundaries.test.ts` explains it), and B4 needs a real 307.
- **D7. Auth down on the reset page is not a redirect.** The page shows the card with
  `ResetPassword.title` and `AuthErrors.resetUnavailable` in a `role="alert"` (existing copy); a
  reload works once Auth is back. In the action, `AuthUnavailableError` becomes the state
  `resetUnavailable` and is never thrown to the browser.
- **D8. After saving,** the form is replaced by `ResetPassword.done` and a primary link "Continue"
  to `/businesses`. Focus moves to the message, as part A does for "sent". The person stays signed in.
- **D9. The forgot page's notice** (`?error=link`, `?error=unavailable`) is passed to
  `ForgotPasswordForm` and shown above the form **until the first answer**. Left on the page, "this
  link no longer works" would stand above "we've sent it a link".
- **D10. The sent state gets its visual cue (U3: in).** Classes only, on the existing `role="status"`
  region: the design's accent border and faint accent fill, `not-empty:` so the empty region stays
  invisible. No icon, no new copy. `done` uses the same classes. `muted-foreground` on `accent-faint`
  measures 4.53:1, which passes; on `accent` it is 4.61:1.
- **D11. U4 needs no new copy.** The approved `linkInvalid` names "opened in a different browser"
  and says to request a new link, and the approved `sent` text says "Open the link in this browser"
  at the moment it matters. In a mail app's own browser, asking again there also works.
- **D12. The sign-in link** is its own line between the form and the "No account yet?" sentence, so
  the Tab order is email, password, submit, forgot, sign-up. Reuse `AuthLink` (add
  `/forgot-password` to its `to` type; pass `DEFAULT_NEXT_PATH` so no `next` is added). Its invisible
  tap area reaches 14 px above and below the text: leave enough space that the two do not overlap.

### In scope

- The route handler (D1–D3, D5) and the proxy branch (D4).
- `/reset-password`: page, form, `updatePasswordAction` (D6–D8).
- The notice on `/forgot-password` (D9) and the cue (D10).
- The link on sign-in (D12).
- The 12 approved keys, in both catalogues.
- The e2e journey and its Mailpit helper and cleanup; the matching lines in `docs/process/testing.md`.
- `apps/web/README.md`: the recovery section describes the whole flow. It says today that nothing
  links here and the link is a 404; that becomes untrue.

### Out of scope

- Hebrew or custom auth emails, real SMTP, a link that works on another device (T095).
- A "change password" page for a signed-in owner; "sign out everywhere".
- Captcha, per-client limits, forwarding the client IP, `Secure` cookies (T065 and hosting).
- Anything in part A's behaviour: the request action, its floor, its cookies, its copy.
- `packages/ui`, the API, `supabase/`, the `Makefile`, CI.
- Sweeping old Mailpit messages of killed e2e runs.

### Acceptance criteria

**Layers.** *Unit/component:* vitest, `@supabase/ssr` mocked through `test-support.ts`. *Real
library:* the real `@supabase/ssr` and auth-js, only `fetch` and `next/headers` replaced. *Real stack:*
your own `next start` on 3092 and API on 8092, Mailpit, curl with cookie jars or a browser (say
which). *E2E:* `make e2e`.

**Using the link**

- **B1. The callback succeeds.** `GET /auth/recovery?code=<code>&sb_flow_id=<id>` (and `/en/…`) in a
  jar that holds the flow's verifier:
  - calls `exchangeCodeForSession(code, { flowId: id })` once;
  - answers 307 with `Location` exactly `/reset-password` (`/en/reset-password`) and
    `Cache-Control` containing `no-store`;
  - sets the session cookie with `HttpOnly`, `SameSite=Lax`, `Path=/`;
  - expires (`Max-Age=0` or a past `Expires`, `Path=/`) every `sb-…-code-verifier` cookie in the
    request, three planted sign-up leftovers and a second pending flow included.
  - *Unit, real library, real stack* (follow the Mailpit link in the jar that asked).
- **B2. The callback fails safely.**

  | Case | Answer (307) | Auth called |
  |---|---|---|
  | No `code`, including Auth's redirect `?error=access_denied&error_code=otp_expired&…` | `/forgot-password?error=link` | no |
  | `code` or `sb_flow_id` empty or repeated; `sb_flow_id` missing or not a valid id, with a legacy verifier in the jar | same | no |
  | A flow id whose verifier is not in the jar (another browser) | same | no |
  | 4xx from the exchange: `flow_state_not_found`, `bad_code_verifier`, `flow_state_expired`, an unknown code | same | yes |
  | Connection refused, 5xx, our 3 s timeout, 429, a thrown non-Auth error | `/forgot-password?error=unavailable` | yes |
  | No Supabase configuration | same | no |

  - `/en/…` goes to `/en/forgot-password?…`. In every case no session cookie is set or removed.
  - `next=//evil.example`, `next=/.//evil.example`, `next=https://evil.example` and
    `redirect_to=https://evil.example` change no `Location`, on success or failure.
  - *Unit and real library* for the table. *Real stack:* the link a second time gives `error=link`;
    a link opened in a second jar gives `error=link`, and the first jar's later attempt too (it is
    used up); an older link after a newer request gives `error=link`.
- **B3. The notices.** *Component, `he` and `en`:*
  - `?error=link` shows `ForgotPassword.linkInvalid`; `?error=unavailable` shows
    `AuthErrors.resetUnavailable`; both above the form, which stays usable.
  - Any other value, or a repeated parameter, shows nothing.
  - After the first answer (sent, or an error) the notice is gone (D9).
- **B4. Only a fresh recovery session gets the form (D6).** *Unit, for the page and for the action:*
  - These redirect to `/forgot-password?error=link` in the page's locale, with 0 `updateUser` calls:
    - no session;
    - `amr` method `password`;
    - a recovery entry 3601 s old;
    - `amr` missing, or a list of strings;
    - an entry whose `timestamp` is missing or not a number;
    - an HS256 token with a recovery `amr`.
  - A recovery entry 10 s old gets the form.
  - Auth unavailable: the page shows D7's card, with no redirect and no form; the action returns
    `resetUnavailable`.
  - *Real library:* one real ES256 token with a recovery `amr` is accepted, and the same token with
    `password` is refused. *Real stack:* a jar signed in normally gets a 307 on
    `GET /reset-password`; the action posted with that jar leaves the password unchanged (the old one
    still signs in).
- **B5. The form.** *Component, `he` and `en`:*
  - the title, and `ResetPassword.forAccount` with the email from the **verified claims** in
    `<bdi dir="ltr">`, with part A's classes so a long address does not overflow. It is
    `<email>{email}</email>` again: see part A's deviation 3 for how to render it;
  - a "New password" field with a visible label: `type="password"`, `autocomplete="new-password"`,
    `minLength="8"`, `dir="ltr"`;
  - the hint `SignUp.passwordHint` naming 8, in the field's `aria-describedby`, with the error
    region added after an error;
  - the submit button. While pending: the field is disabled and `ResetPassword.submitting` shows.
- **B6. Saving works.**
  - *Unit:* a valid password calls `updateUser({ password })` once, untrimmed. The state is "done";
    the form is gone; the page shows `ResetPassword.done` with focus on it, and "Continue" to
    `/businesses` (`/en/businesses`).
  - *E2E:* E1 covers signing in with the new password and the refusal of the old one.
  - *Real stack:* a second jar signed in as the same user before the reset can no longer refresh
    (expected 400 `refresh_token_not_found`, P3). If it still can, stop and report to the orchestrator.
- **B7. Saving fails safely.** *Unit.* Match the code first, then the status.

  | Case | Result |
  |---|---|
  | Empty, or a `File` in place of the password | `passwordRequired`, 0 calls |
  | 7 characters | `weakPassword` naming 8, 0 calls. `" 1234567"` is 8 characters and does call |
  | Over 72 bytes (37 Hebrew letters) | `passwordTooLong`, 0 calls |
  | `same_password` | `samePassword` |
  | `weak_password` | `weakPassword` |
  | `over_request_rate_limit`, any 429 | `rateLimited` |
  | Retryable error, 5xx, timeout, `x-aibos-auth-down: 1`, no configuration | `resetUnavailable` |
  | `session_not_found`, `AuthSessionMissingError`, `bad_jwt`, any other 401 or 403 | redirect to `/forgot-password?error=link` |
  | `reauthentication_needed`, an unknown code, a thrown `Error` | `resetGeneric`, one log line |

  - The password is in no returned state, and focus returns to the field after an error.
  - *Real stack:* the current password shows `samePassword`; 7 characters shows the message naming 8.
- **B8. Wrong user: someone else is already signed in.** The jar of the browser that asked also holds
  a session of user A; the link is user B's.
  - *Real library,* one case per state of A's session: none; valid; expired with a refresh that would
    work; expired with a refresh that is refused; split into `.0` and `.1` with B's unsplit; unsplit with
    B's split. Each time:
    1. the only call to Auth is `POST /token?grant_type=pkce`, with no refresh;
    2. a **new** client reading the resulting jar returns B's session;
    3. no cookie of A's and no verifier is left.
  - *Real library:* with A signed in and an exchange that fails, A's session cookies are unchanged.
  - *Real stack:*
    - A signed in normally: the page shows B's email. Saving changes B's password only, and A
      still signs in with A's own.
    - The same with A's session made expired and refused: in the jar, decode the cookie, set
      `expires_at` to the past and `refresh_token` to a made-up value. The link still lands on the
      form with B's email. (This is the case that fails without B10.)
- **B9. The way in.** *Component, `he` and `en`:* sign-in has the "Forgot your password?" link to
  `/forgot-password` (`/en/forgot-password`), after the form and before the sign-up sentence. It
  carries no `next`, even when sign-in has a safe non-default one, and the sign-up link still does.
  *E2E:* E1 clicks it.
- **B10. The proxy leaves the callback alone (D4).** *Unit:*
  - for `/auth/recovery`, `/en/auth/recovery` and `/he/auth/recovery`, with a session cookie in the
    request, `getClaims` is called 0 times, the request's cookies reach the page unchanged, the
    response sets no `sb-` cookie, and next-intl still routes it (`/he/…` is its usual redirect, query kept);
  - a client-sent `x-aibos-auth-down` is still removed there;
  - `/reset-password`, `/forgot-password` and `/auth/recovery-x` still refresh.
- **B11. Logs.** *Unit, captured console:* each failure logs at most one line, with name, code and
  status only. No line from the handler or the action holds the email, password, code, flow id,
  token or a cookie value, and Auth's `error_description` from the URL is never logged or shown.
- **B12. No service-role key.**
  `grep -rn "SUPABASE_SECRET_KEY\|SERVICE_ROLE\|sb_secret" apps/web/src tests/e2e` prints nothing new
  outside test files and the harness's existing unset list.

**End to end**

- **E1. The recovery journey.** New `tests/e2e/recovery.spec.ts`, one test in Hebrew, in one browser:
  1. sign up as `emailOf("recovery")` with a password the test knows, then sign out with the
     page's button;
  2. on sign-in, click "Forgot your password?", ask for the link, and see the sent message with the
     address;
  3. find the email in Mailpit and open its link in the same browser: the URL is `/reset-password`
     and the page shows the address;
  4. save a new password, see the confirmation, and "Continue" lands on `/businesses`;
  5. sign out. The old password gives `AuthErrors.invalidCredentials`, the new one lands on
     `/businesses`;
  6. open the used link again: `/forgot-password?error=link`, with `linkInvalid` showing.

  How it works:
  - **Copy** only through `he(...)`; no invented text. No fixed sleeps.
  - **Its own message.** A helper (`tests/e2e/support/mailpit.ts`) searches `to:"<the full address>"`
    and polls for up to 15 s until there is **exactly one** message. The address holds the run's random tag,
    so parallel runs never see each other's mail. The helper refuses an address that is not the shape
    `emailOf` makes, so an empty query can never be sent.
  - **The link** is the `/auth/v1/verify` URL in that message, `&amp;` decoded. Before opening it, assert
    that its host is `127.0.0.1` and that its `redirect_to` is on this run's `webUrl` at
    `/auth/recovery`.
  - **No token in output.** A failing navigation to the link must not print the URL (Playwright's own
    message does): catch it and throw one without it. A failed run's trace holds the link; it
    stays in the git-ignored `test-results/`, and CI uploads nothing.
  - **Mailpit's port** comes from `local_smtp.port` in `supabase/config.jsonc`, read as
    `admin-sql.ts` reads `project_id`. No new variable.
  - **Clean up in the global teardown**, so a failed test cleans up too: the user goes with the run's other
    users (already there), and the messages by a search for that one address. Then assert 0 are left, for
    both, even if the first step threw. A killed run leaves one message behind; that is accepted.
  - **CI** needs nothing new: `make up` starts Mailpit and applies the config on the fresh stack, and
    `make e2e` is already a step. No Makefile or workflow change.
  - **Limits:** the suite now makes 3 sign-ups, 2 sign-ins, 1 `/recover` and 2 `/verify` per run.
- **E2. `make e2e` passes, before review** (definition of done, `ui`), output pasted, with the
  cleanup line.
  - The planner read T013's specs: none needs an edit. `keyboard.spec.ts` uses the home page and
    the 404; `urls.spec.ts` reads only the sign-in title; the other two use sign-up, which does not
    change. `support/auth.ts` `signUp` gets an optional password argument (today it makes one and
    throws it away); its callers stay as they are.
  - Run it twice in a row: the second run is green and finds no leftovers.
  - `docs/process/testing.md`, "End-to-end (T013)": the journey in "What it covers", the new counts,
    the Mailpit cleanup and the cleanup line as printed.

**All of it**

- **C1. Screens (`ui`).** No design exists for these screens (`docs/design/README.md`, "Screens not
  drawn yet"): build them in the sign-in style; the owner reviews the look.
  - Screenshots in `tasks/evidence/T092/`, 390 and 1280 px, `he` and `en`: the forgot page with the
    `link` notice, and with its sent state (D10); the reset form empty with the hint, `weakPassword`,
    `samePassword`, and done; the sign-in page with the new link. Also the reset page with Auth
    unavailable, and pending if it can be caught.
  - Tab order with a visible focus ring: reset (language switch, password, submit); sign-in as in D12;
    done ("Continue").
  - No horizontal overflow. Emails and passwords read left to right inside Hebrew. The done message
    is a live region that exists before it is filled.
  - `design-rules.test.ts` and `physical-classes.test.ts` pass, unchanged.
- **C2. Copy.** The 12 keys below are in both catalogues exactly as written, pinned in
  `messages.test.ts` like part A's 9. No hard-coded user-facing string.
- **C3. `make verify` passes.** Output pasted in the Build log; any `SKIP` named.
- **C4. Ownership.** `git diff --stat origin/main...HEAD` lists only the owned files.
- **C5. Clean up.** 0 users and 0 Mailpit messages are left for each of your own run prefixes, and no
  process you started is running. The owner's server on 3000 still answers.

### Approved i18n keys (12)

The owner approved these as written on 2026-12-02. Copied exactly from T029; do not edit.
`<email>` renders as `<bdi dir="ltr">`.

| Key | he | en |
|---|---|---|
| `SignIn.forgotPassword` | שכחתם את הסיסמה? | Forgot your password? |
| `ForgotPassword.linkInvalid` | הקישור הזה כבר לא תקף. ייתכן שפג תוקפו, שכבר השתמשו בו או שנפתח בדפדפן אחר. בקשו קישור חדש. | This link no longer works. It may have expired, been used already, or been opened in a different browser. Request a new one. |
| `ResetPassword.pageTitle` | סיסמה חדשה – AI Business OS | New password – AI Business OS |
| `ResetPassword.title` | בחירת סיסמה חדשה | Choose a new password |
| `ResetPassword.forAccount` | לחשבון <email>{email}</email> | For <email>{email}</email> |
| `ResetPassword.newPassword` | סיסמה חדשה | New password |
| `ResetPassword.submit` | שמירת הסיסמה | Save password |
| `ResetPassword.submitting` | שומרים… | Saving… |
| `ResetPassword.done` | הסיסמה עודכנה. | Your password has been changed. |
| `ResetPassword.continue` | המשך | Continue |
| `AuthErrors.samePassword` | הסיסמה החדשה צריכה להיות שונה מהקודמת. | Your new password must be different from the old one. |
| `AuthErrors.resetGeneric` | לא הצלחנו לשמור את הסיסמה. נסו שוב. | We could not save your password. Try again. |

Reused, unchanged: `SignUp.passwordHint` and, from `AuthErrors`, `passwordRequired`, `weakPassword`,
`passwordTooLong`, `rateLimited`, `resetUnavailable`.

### Changed from T029

| Where | Change | Why |
|---|---|---|
| B1, D7 | Also deletes session cookies the exchange did not write; `Location` is relative; `no-store` | P4, P6.3; the `localhost` trap in `proxy.ts` |
| B2 | `x-aibos-auth-down` is no longer a callback case. Empty and repeated parameters, a legacy verifier without a flow id and a thrown error are added | The proxy never sets that header here (D4); the library falls back to the legacy verifier when no flow id is passed |
| B3 | The notice goes away after the first answer | It would contradict the sent message |
| B4 | `amr` missing and a bad `timestamp` added. Auth down is D7's card on the page and a state in the action | Fail closed; the action must not throw at the browser |
| B6, B7 | F9 and F10 are confirmed, so no "confirm first" step. Missing-session errors, a `File` and the outage header added | P3; auth-js raises its own class for `session_not_found` |
| B8 | Was one real-stack case; now six library cases and two on the stack | P6: the hazard part A found exists here too |
| "Out of scope: the proxy" | The proxy gets one branch (B10) | P6.1: nothing in the handler can fix it |
| "E2E: none" | E1, E2 | T013 is merged |
| A7, A8 | Carried over as B11 and B12 | They named "the route handler", which is built here |

### Files likely touched

`apps/web` and `tests/e2e` have one owner at a time: nothing else that touches them may run in parallel.

- `apps/web/src/app/[locale]/auth/recovery/route.ts`, `route.test.ts` (new)
- `apps/web/src/app/[locale]/reset-password/page.tsx`, `page.test.tsx` (new)
- `apps/web/src/components/reset-password-form.tsx`, `reset-password-form.test.tsx` (new)
- `apps/web/src/auth/recovery.ts`, `recovery-actions.ts` and their tests (`updatePasswordAction`, its
  error mapping, the `amr` check)
- `apps/web/src/auth/supabase-server.ts` (the exchange's client and D3), `session.ts`, `session.test.ts`
- `apps/web/src/auth/recovery-callback-real-library.test.ts` (new), `test-support.ts` (the two stubs;
  a cookie store that really deletes on `Max-Age=0`)
- `apps/web/src/proxy.ts`, `proxy-paths.ts`, `proxy-session.test.ts`, `proxy-paths.test.ts`
- `apps/web/src/app/[locale]/forgot-password/page.tsx`, `components/forgot-password-form.tsx` and
  their tests (D9, D10)
- `apps/web/src/app/[locale]/sign-in/page.tsx`, `page.test.tsx`, `components/auth-link.tsx`
- `apps/web/messages/he.json`, `en.json`, `src/messages.test.ts`, `apps/web/README.md`
- `tests/e2e/recovery.spec.ts`, `tests/e2e/support/mailpit.ts` (new), `support/auth.ts`,
  `support/global-teardown.ts`
- `docs/process/testing.md`, `tasks/T092-password-reset.md`, `tasks/evidence/T092/`

### Test plan

- **Unit and component:** B1–B7, B9–B11, C2.
- **Real library:** B1, B2, B4, B8. Assert on the final jar as a new client reads it, not on the list
  of writes: that is what catches P6.3.
- **Real stack:** the parts named in B1, B2, B4, B6–B8, C1 (builder where possible, then the verifier).
- **E2E:** E1, E2.
- **The clock (T029's CI failure, `d112c82` in #81).** Real WebCrypto runs in real time, outside a
  fake clock.
  - Prefer **no fake clock**: make `amr` ages by setting `timestamp` relative to now, and make a timeout by
    letting the `fetch` stub throw a `TimeoutError`.
  - If a real-library test must use one, advance it only while `vi.getTimerCount() > 0` (see `run()` in
    `recovery-real-library.test.ts`). That is **not enough around the session check**: `withDeadline` keeps
    a 4 s timer pending while the token's signature is really being verified, so the clock would run
    through it. Fake only `Date` there.
  - Run every new real-library file once with `crypto.subtle.digest` (and `verify`, where a token is
    checked) slowed by about 40 ms, and record that it passes.
- **"Would it fail?"** Run each once, record the red test's name, and revert:

  | Change | Must turn red |
  |---|---|
  | Drop the callback's flow-id requirement | B2 |
  | Skip the verifier cleanup | B1 |
  | Skip the stale-session cleanup | B8 (A unsplit, B split) |
  | Let the exchange's client see the session | B8 (no refresh call) |
  | Remove the proxy branch | B10 |
  | Honour `next` on the callback | B2 |
  | Drop the `amr` check; then only its age check | B4, page and action |
  | Trim the new password | B7 |
  | Keep the notice after an answer | B3 |
  | Make the action answer "done" without calling `updateUser` | E1 and B6 |

- **Integration, tenant isolation, contract, replay, eval:** none. No table, API or model call. "Wrong
  business" does not apply; "wrong user" is B4 and B8.

### Review panel

One round, all in parallel, after `make verify` and `make e2e` pass.

- `reviewer`: scope kept (no `next`, no change-password page), `session.ts` extended and not copied, simple code.
- `security-reviewer`: tagged `security`, an auth flow. Login CSRF and the flow id, the recovery gate, whose
  session is in the jar after the callback, the proxy branch, redirects, caching, logs.
- `qa-reviewer`: tagged `security`. Every unhappy path has a test that would fail, at the right layer; the
  clock rule; the e2e cleanup.
- `ux-reviewer`: tagged `ui`. A new screen, a notice, a cue and a link with no design: Hebrew RTL, focus, live
  regions, tap targets, 390 and 1280 px.

### Risks and invariants at stake

- **Invariants** (overview §6): no service-role key on a user path (B12); no hard-coded strings, `he` and
  `en` (C2); the web makes no tenant authorization decision (D6 is a gate in front of Auth).
- **The wrong account's password gets changed.** If A's cookie survived and A also had a recovery session less
  than an hour old, the page would show and change A's. B8 is the guard, and B5 shows whose password it is.
- **Open redirect** (T028's blocker): fixed paths only, relative `Location` (B2).
- **The proxy runs on every page.** The new branch must be exact, or a page stops refreshing (B10).
- **Accepted, from T029's approved design:** opening the link signs the person in even if they never save a
  password, and the form can be used again for up to an hour in that browser (Q3). Another device's access
  token works until it expires, up to an hour (F9).
- **A save that times out may have gone through.** The person sees `resetUnavailable`, tries again and gets
  `samePassword`. Accepted; note it in the README.
- **Rate limits in CI.** `make e2e` runs after the integration tests on the same IP bucket. If it trips, report it;
  do not add retries or raise limits.

### Read first

- `tasks/T029-password-recovery.md`: Facts F2–F12, D8–D10, Build log "Decisions and deviations" and "Fix pass", Review.
- The code: everything in `apps/web/src/auth/`, `apps/web/src/proxy.ts`, `proxy-session.ts`, `proxy-paths.ts`,
  `components/forgot-password-form.tsx`, `sign-in-form.tsx`, `auth-link.tsx`, `app/[locale]/account/page.tsx`
  (how a page handles `AuthUnavailableError`).
- `tests/e2e/` and `docs/process/testing.md` "End-to-end (T013)"; `docs/references/playwright.md`.
- `docs/references/supabase-local.md`, the T029 section. `.claude/rules/web.md`.
- `docs/design/README.md` (tokens, "Screens not drawn yet"). There is no screen file for these pages.
- `docs/process/definition_of_done.md` (`security`, `ui`).

### Open questions

None for the owner. Scope, Q1–Q3 and all copy were approved, and nothing here adds scope or text.

**Size.** About 450 lines of app code with comments (part A was about 440 and fit one session), about 130 for
the e2e journey, plus unit tests. That is at the limit. If the builder runs out of room, the clean cut is
E1 as its own row (`tests/e2e` and `testing.md` only), which is the orchestrator's decision. Do not cut
the callback from the page: `main` would hold a link that ends in a 404.

### Owner approval

Needed for the `security` tag and the Hebrew copy. · Given on: 2026-12-02. The owner typed "Approve all" in the
orchestrator session ("Phase 0 original tasks"), for T029's scope, Q1–Q3 and all 21 keys, part B's 12 included.

---

## Build log — written by `builder`

### What was built

Branch `task/T092-password-reset` (cut from `beb7bdc`). Commits: `624e6dc` (callback, proxy branch, recovery gate, 12 keys), `9748d26` (reset page and action, notice, cue, sign-in link), `3bd3e5c` (e2e journey, Mailpit helper, real-library tests for the gate and update), `837e112` (README, testing.md, real-stack and screenshot evidence), and the commit that fills this log.

- `apps/web/src/app/[locale]/auth/recovery/route.ts` (new): the callback. `GET` only; reads only `code` and `sb_flow_id` (`callbackParams`); `exchangeCodeForSession(code, { flowId })`; relative 307, `Cache-Control: private, no-store`; failure table of B2; one log line (name, code, status).
- `apps/web/src/auth/supabase-server.ts`: `createExchangeClient()` (session cookie hidden from the exchange's client; after success `leaveOnlyTheNewSession()` deletes every request session cookie the exchange did not write and every `sb-*-code-verifier` cookie).
- `apps/web/src/proxy-paths.ts`, `proxy.ts`: `isRecoveryCallbackPath` and one branch before `refreshSession` (next-intl routes, no refresh).
- `apps/web/src/auth/recovery.ts`: `callbackParams`, `callbackFailure`, `hasFreshRecovery`, `resetFailure`, `ResetPasswordState`, `ResetErrorKey`.
- `apps/web/src/auth/session.ts`: `checkSession` split into `openClient` + `readSession` (shared) and `requireRecoverySession` (+ `redirectToForgotPassword`). `requireUser` behaves as before (its tests pass unchanged).
- `apps/web/src/auth/recovery-actions.ts`: `updatePasswordAction`.
- `apps/web/src/app/[locale]/reset-password/page.tsx`, `components/reset-password-form.tsx` (new), `components/status-cue.ts` (new, the D10 classes, shared by the forgot and reset forms).
- `forgot-password/page.tsx`, `components/forgot-password-form.tsx`: `?error` notice until the first answer (D9); the sent region uses `STATUS_CUE` (D10).
- `sign-in/page.tsx`, `components/auth-link.tsx`: the "Forgot your password?" link on its own line, no `next`, 32 px above the sign-up sentence (D12).
- `messages/he.json`, `en.json`: the 12 approved keys exactly; `messages.test.ts` pins them literally.
- Tests: `route.test.ts`, `recovery-callback-real-library.test.ts`, `recovery-update-real-library.test.ts`, `update-password-action.test.ts`, `reset-password-form.test.tsx`, `reset-password/page.test.tsx`, additions to `recovery.test.ts`, `session.test.ts`, `proxy-paths.test.ts`, `proxy-session.test.ts`, `forgot-password-form.test.tsx`, `forgot-password/page.test.tsx`, `sign-in/page.test.tsx`, `messages.test.ts`; `test-support.ts` got the `exchangeCodeForSession` and `updateUser` stubs and a cookie store that really deletes on `Max-Age=0` or a past `Expires`.
- `tests/e2e/recovery.spec.ts`, `support/mailpit.ts` (new), `support/auth.ts` (`signUp` takes an optional password, new `signIn`), `support/global-teardown.ts` (mail cleanup).
- `apps/web/README.md` (the whole flow), `docs/process/testing.md` ("End-to-end").
- Evidence, `tasks/evidence/T092/`: `real-stack-b1-b2-b4-b6-b8.txt` (55 checks), `tools/real_stack.py`, `tools/screenshots.mjs`, 46 screenshots (`reset-*`, `forgot-*`, `signin-*`; corrected from "70" in the fix pass, R7), `tab-order.txt`, `screens-log.txt` (no horizontal overflow in any shot), `mutations.txt`, `slow-crypto.txt`, `b12-service-role-grep.txt`, `make-e2e-run1.txt`, `make-e2e-run2.txt`.

No dependency, migration, `supabase/config.jsonc` change or Makefile/CI change. The shared stack was not restarted or stopped; the owner's `make start` on 3000/8010 was never touched and still answers.

### Criteria status

| Criterion | Status | Evidence |
|---|---|---|
| B1 callback succeeds | pass | unit `route.test.ts` (B1); real library `recovery-callback-real-library.test.ts` (B1, he and en, three planted leftovers and two more pending flows); real stack: 307 to `/reset-password` and `/en/reset-password`, no-store, session cookie `HttpOnly; SameSite=lax; Path=/`, all 4 distinct verifier cookies expired (`real-stack-...txt`) |
| B2 fails safely | pass | unit table; real library table; real stack: second use, second jar, the first jar's later attempt, older link after a newer request, direct requests with `next` and `redirect_to`, `/en`, POST refused (405) |
| B3 notices | pass | `forgot-password-form.test.tsx`, `forgot-password/page.test.tsx` (he, en) |
| B4 fresh recovery only | pass | `session.test.ts`, `update-password-action.test.ts`, `reset-password/page.test.tsx`; real library with a real ES256 token (accepted with recovery, refused with password, too old, no amr, other key, HS256); real stack: a normal jar gets 307 on `/reset-password` and `/en/reset-password`, the action posted with it redirects and the old password still signs in |
| B5 form | pass | `reset-password-form.test.tsx`, `reset-password/page.test.tsx` |
| B6 saving works | pass | unit; real library (`PUT /user` body untrimmed); E1; real stack: another session of the same user refreshes with **400 `refresh_token_not_found`** after the reset (P3 confirmed), and the person stays signed in |
| B7 fails safely | pass | `recovery.test.ts` (`resetFailure`), `update-password-action.test.ts`, `recovery-update-real-library.test.ts` (real auth-js error classes); real stack: current password gives `samePassword`, 7 characters names 8 |
| B8 wrong user | pass | real library: none, valid, expired+works, expired+refused, A split/B unsplit, A unsplit/B split (only call `POST /token?grant_type=pkce`, a new client reads B, nothing of A's or any verifier left) and a failing exchange leaves A's cookies as they were; real stack: A signed in normally, and A expired+refused (cookie edited after asking), the page shows B's email, B's password changes, A signs in with A's own |
| B9 way in | pass | `sign-in/page.test.tsx`; E1 clicks it |
| B10 proxy | pass | `proxy-session.test.ts`, `proxy-paths.test.ts` |
| B11 logs | pass | log tests in `route.test.ts`, `update-password-action.test.ts`, both real-library files |
| B12 no service-role key | pass | `b12-service-role-grep.txt`: the same three hits as on `beb7bdc` (two in `root-env.test.ts`, the existing unset list) |
| E1 journey | pass | `tests/e2e/recovery.spec.ts` |
| E2 `make e2e` | pass twice in a row, see below | `make-e2e-run1.txt`, `make-e2e-run2.txt` |
| C1 screens | pass for the screenshots, tab orders, overflow and live regions; the look is the owner's to review | `tasks/evidence/T092/*.png`, `tab-order.txt`, `screens-log.txt`; not captured as screenshots: nothing missing from the brief's list (forgot with the link notice and the sent state, reset empty, `weakPassword`, `samePassword`, done, pending, Auth unavailable, sign-in with the link), all at 390 and 1280 in he and en, plus `unavailable` notice and focus-ring shots |
| C2 copy | pass | `messages.test.ts` (12 keys, literal) |
| C3 `make verify` | see below | |
| C4 ownership | pass | every changed file is under `apps/web/`, `tests/e2e/`, `tasks/T092-password-reset.md`, `tasks/evidence/T092/` or is `docs/process/testing.md` (`git diff --name-only beb7bdc...HEAD`, filtered, is empty) |
| C5 clean up | pass | 0 users and 0 Mailpit messages for each of my run prefixes (each script prints its `CLEANUP:` line); no process I started is running; the owner's server on 3000 still answers |

### "Would it fail?" checks (`mutations.txt`; each reverted afterwards)

| Change | Red tests (first one) |
|---|---|
| Drop the callback's flow-id requirement | 14 tests: `route.test.ts` "a code and no flow id: link, and Auth is not called ..."; `recovery-callback-real-library` "no flow id, with the legacy verifier in the jar"; `recovery.test.ts` `callbackParams` |
| Skip the verifier cleanup | 3: `route.test.ts` "expires every verifier cookie of the request ..."; real library B1 he and en |
| Skip the stale-session cleanup | 3: real library "A in one cookie, B's session split into .0 and .1: A's cookie is gone", "A split into .0 and .1, B's session in one cookie"; `route.test.ts` "leaves one session, the new one" |
| Let the exchange's client see the session | 4: real library "an expired session whose refresh would work / is refused: B's session, and nothing of A's"; `route.test.ts` "hides the session cookie from the exchange's client" |
| Remove the proxy branch | 3: `proxy-session.test.ts` "the recovery callback (T092 B10) ..." (three cases) |
| Honour `next` on the callback | 4: `route.test.ts` "next=//evil.example ... change no Location" and the three others |
| Drop the `amr` check | 33 tests in 4 files, page and action included (e.g. `page.test.tsx` "amr method password: redirects ...", `update-password-action.test.ts` "a password session: redirects ...") |
| Then only its age check | 7 tests in 5 files (e.g. `page.test.tsx` "a recovery entry 3601 s old", `update-password-action.test.ts` "a recovery entry 3601 s old") |
| Trim the new password | 3: `update-password-action.test.ts` "7 characters: weakPassword ... ' 1234567' ... untrimmed", "saving works"; real library "sends PUT /user with the password exactly as typed" |
| Keep the notice after an answer | 8: `forgot-password-form.test.tsx` "the notice ... is gone after the first answer: sent" and the rest |
| Answer "done" without calling `updateUser` | 40 unit tests, and E1 (`recovery.spec.ts`, fails at step 5: the old password is not refused) |

### The clock

No new test uses a fake clock for real WebCrypto: `amr` ages are set relative to now, and a timeout is a `fetch` stub throwing `TimeoutError`. The two unit tests that need the 4 s deadline fake only timers around a promise that never settles. `slow-crypto.txt`: both new real-library files passed with `crypto.subtle.digest` and `verify` slowed by 40 ms each (26 and 33 slowed calls).

### Decisions and deviations from the brief

1. **The action checks the gate before the password.** D6 says both the page and the action check; order was not fixed. A lost session redirects at once instead of telling the person their password is too short first.
2. **`requireRecoverySession` returns `{ claims, supabase }`** and the action calls `updateUser` on that same client, so there is one client and one session read per request.
3. **Existing tests of part A changed, on purpose.** `forgot-password/page.test.tsx` had "takes no searchParams ... `ForgotPasswordPage.length` is 1"; the page now reads `error` (B3, D9), so it was replaced by the notice tests and a test that nothing but `error` is read. `fakeCookieStore.set` now honours `Max-Age=0`; all part A tests pass unchanged.
4. **A failed exchange still applies the library's own verifier removal** (the used flow's verifier is removed by auth-js after the call, also on error). The brief says a failed exchange touches no *session* cookie, which holds (tests). The consequence is that a used or refused link burns that flow's verifier, which is what Auth's single-use code means anyway.
5. **Auth's refusal redirect for a used link carries its details in the query and the browser keeps a fragment through our 307.** In Chromium the forgot page URL ends `?error=link#error=access_denied&...`. The server never sees the fragment, nothing reads it, and `?error=link` is what the page uses. E1 compares the URL without the fragment. Not a design change.
6. **E1 signs out through `/account`**, because the empty businesses list has no sign-out button (only the account page, the dashboard and the load-error state have one). Follow-up below.
7. **`components/status-cue.ts` is a new small file** (the D10 classes in one place for the sent and done regions). Inside `apps/web`.
8. **The forgot page's notice is a plain `<p>`**, not a live region: it is page content at load, read in order after the intro. Style: the same red as the error lines. The UX review may want a role.
9. **`MAIL_RECIPIENTS = ["recovery"]` in the teardown** lists the e2e addresses that receive mail; a later spec that sends mail adds its name there.
10. **B8's "fails without B10" case was not run on the real stack without the proxy branch**: that would need a rebuild with the branch removed under the shared `.next`. The unit B10 mutation and the real-library B8 mutation (exchange client sees the session) cover both halves.
11. **Real stack with curl-level jars (Python) for B1, B2, B4, B6, B7, B8; a real Chromium (Playwright) for E1 and the screenshots.** The Python client posts the form's own hidden fields (the no-JS submit). Only `127.0.0.1` origins were used; `localhost:3000` (the other allowed origin) was not exercised.
12. **No new or changed he/en text** beyond the 12 approved keys.

### `make e2e` output (twice in a row, never together with `make build` or `make verify`)

Run 1 (`make-e2e-run1.txt`): `14 passed (11.4s)`, `e2e cleanup: run 5f1cf321: removed 3 users and 1 businesses and 1 mail messages, 0 left`.
Run 2 (`make-e2e-run2.txt`): `14 passed (11.6s)`, `e2e cleanup: run 7f893b34: removed 3 users and 1 businesses and 1 mail messages, 0 left`. After it: 0 Mailpit messages and 0 users for `e2e-recovery-%`. No skipped test.

### `make verify` output

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
== test ==
================== 1032 passed, 1 skipped in 89.48s (0:01:29) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  56 passed (56)
apps/web test:       Tests  1805 passed (1805)
== secrets-guard ==
== secrets ==
== integration ==
============ 753 passed, 1 skipped, 1 warning in 252.03s (0:04:12) =============
== tenant-isolation ==
============================= 234 passed in 57.65s =============================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.21s =========================
== build ==
RESULT: pass
```

No stage printed `SKIP`. The skipped test in `llm-replay` is the opt-in real-call test (`LLM_RECORD=1`); the skipped integration test is the repo's existing one. `make e2e` is not part of the gate; it was run separately, twice (above).

### Not done / open questions

- **Not verified:** the look (no design exists; the owner reviews the screenshots, in particular the accent cue on the sent and done messages and the red notice on the forgot page); a screen reader; a physical device; `localhost:3000` as the origin; B8's "expired and refused" case on the real stack with the proxy branch removed (see decision 10); the new e2e test in CI (nothing was pushed).
- **Everything in the brief's "In scope" is built.** E1 is in.
- Nothing needed the orchestrator's decision: no fact of the brief proved false in a way that changes the design (P3's 400 on the other session was confirmed; decision 5 is a detail of Auth's refusal redirect), and no he/en line beyond the 12 keys was needed.

### Fix pass (the review's one round)

Commits: `9a387f1` (account binding and the UX minors), `b9b4c40` (callback hardening), `f3396cd` (the 5-minute link, copy, comments), `8d71b1a` (e2e and the real-stack tools), and the commit that adds this section and the evidence. Gate results: `make e2e` twice, 20 passed each (`make-e2e-run1.txt`, `make-e2e-run2.txt`, the full output, cleanup line "removed 3 users and 1 businesses and 1 mail messages, 0 left" each time); `make verify` in `make-verify-fix-pass.txt`.

| Finding | Done in | What changed |
|---|---|---|
| R1, S2 (must-fix) | `9a387f1` | The page puts the verified `claims.sub` in a hidden `account` field. `updatePasswordAction` compares it with `requireRecoverySession`'s `claims.sub` right after the gate and before it reads the password: missing, repeated, empty, a `File`, different, or a session with no `sub` goes to `redirectToForgotPassword(locale)` with 0 `updateUser` calls. The field only narrows; `updateUser` still acts on the session's user. Tests: 9 unit cases (`update-password-action.test.ts`), real library (B's jar, A's form: redirect and no `PUT /user`; B's jar with a form for B goes through), page and form tests. Real stack (`real-stack-...txt`, "R1" and "S2" lines): tab 1 shows B's form, tab 2 opens C's link in the same jar, saving in tab 1 is refused (303 to the forgot page), the new password signs in as neither, both old passwords still work. Red without the check: `mutations.txt` 11 (`R1, S2: the form is bound to the account it was shown for a different account: ...` and 8 more in `update-password-action.test.ts`, and `saving with the real library (B6, B7) B's jar and a form that was shown for A (two tabs): ...`). |
| S1 (major) | `f3396cd`, `b9b4c40` | The `recovery.ts` comment no longer calls the `amr` limit the link's window: 3600 s counts from the exchange; the link works 5 minutes from asking. Same correction in the `session.ts`, `recovery-actions.ts` and route comments and in `apps/web/README.md` (which states the limit, the evidence and that T095 must fix it). `flow_state_expired` giving `error=link` is covered in `route.test.ts`, `recovery.test.ts` and `recovery-callback-real-library.test.ts`. The limit itself is not changeable here. Copy: see below. |
| S3, U7 | `b9b4c40`, `8d71b1a` | Every `Location` of the callback ends in `#`. B1 and B2 tests (unit and real library) and the real-stack script expect it; `methods (R3, Q8) every Location ends in an empty fragment` pins it. Real stack: Next sent the header as written. E1's used-link step asserts, on booleans, that the address bar has no fragment, no `error_description` and no `access_token`. Red without it: `mutations.txt` 14 (60 tests). |
| S4 | `b9b4c40` | `logging.incomingRequests.ignore` in `next.config.ts` (the option exists in the installed Next 16.4.6: `IncomingRequestLoggingConfig`, matched against the request URL). `next-config.test.ts` pins the pattern. A real `next dev` on 3094 with a made-up code and flow id logged the forgot page request and not the callback requests, and the made-up values appear nowhere (`s4-next-dev-log.txt`). |
| R2 | `b9b4c40` | `route-boundaries.test.ts`: `reset-password/` has no `loading`, `layout` or `template` file. |
| R3, Q8 | `b9b4c40` | The route exports `GET` and `HEAD`. `HEAD` answers 405 and never exchanges. A test pins `Object.keys(route)` to those two, and that HEAD makes no exchange and creates no client. Real stack: HEAD answers 405 and the GET after it still works. Red without the export: `mutations.txt` 13. |
| R4 | `b9b4c40` | The `proxy.ts` comment says what the raw path is used for now (steps 1, 2 and 3) and why step 3 is safe on it. |
| R5 | `f3396cd` | `requireRecoverySession(locale)` has no `nowMs`; `callbackFailure` and `resetFailure` use `isAuthOutage`. |
| R6 | `9a387f1` | The header comment of `update-password-action.test.ts` says what it fakes (timers, not `Date`'s crypto). |
| R7 | this commit | The Build log says 46 screenshots. `make-e2e-run1.txt` and `make-e2e-run2.txt` are now the full `make e2e` output (every test line, the recovery one included). |
| Q1 | `8d71b1a` | E1, after the link opens, reads `context.cookies()`: one session (one unsplit cookie, or only chunks `.0`, `.1`, ... in a row, never both), HttpOnly, SameSite Lax, Path `/`, no `-code-verifier` cookie. Booleans only, so a failure prints no value. |
| Q2 | `b9b4c40` | `recovery-callback-real-library.test.ts`: the real `proxy()` (real next-intl, real library) runs with A expired and refused, then the handler runs over the cookies the way Next carries them (`x-middleware-request-cookie`, else the original header); the result is B's session, one call to Auth (the exchange). Red without the proxy branch: `mutations.txt` 12 (`Q2: the proxy, then the callback, with A expired and refused he/en`, plus the three B10 tests). |
| Q3 | `8d71b1a` | `tests/e2e/mailpit-guard.spec.ts`: the five bad addresses are refused by `queryFor`, `countMessagesTo`, `deleteMessagesTo` and `recoveryLinkTo`; a good address builds its one-address query. `recoveryLinkTo` now checks the address before it polls. Red with the guard relaxed to `/.*/`: `mutations.txt` 15 (all five). |
| Q4 | `8d71b1a` | `recoveryLinkTo` asserts on the message count, not on the list. |
| Q5 | `9a387f1` | The test asserts `createServerClient` was called once. |
| Q6 | `b9b4c40` | The unused `keys` and the two vacuous asserts are gone; they now assert that three different flows were pending and that another flow's link leaves this browser's own verifier alone. |
| Q7 | `f3396cd` | `recovery.test.ts` pins that a future `timestamp` counts as fresh. |
| Q9 | not done | As instructed. |
| U1 | `9a387f1` | A visually hidden (`sr-only`), read-only `username` input with `autoComplete="username"`, the verified email as its value, `tabIndex={-1}` and `aria-hidden="true"`, before the password field. The action ignores it (a test posts a different one). The Tab order is unchanged (`tab-order.txt`). |
| U2 | `9a387f1` | The Auth-unavailable card has the existing `ForgotPassword.backToSignIn` link (`AuthLink`, no `next`). `reset-*-unavailable.png`. |
| U3 | no change | The page has no intro line about choosing: it is the h1, the account line and the form. Nothing to hide, and the account line stays because it says whose password changed. The h1 is unchanged. |
| U4 | `9a387f1` | While pending the alert region is empty, the field is not `aria-invalid` and its description is the hint only. `reset-*-pending.png` (the script waits 400 ms so the 150 ms border transition has finished). |
| U5 | `9a387f1` | `not-empty:text-sm` in `STATUS_CUE`. All sent and done screenshots were retaken. |
| U6 | not done | As instructed. |

**`make verify` after the fix pass** (full output in `make-verify-fix-pass.txt`): `1032 passed, 1 skipped` (Python), web `57 files, 1850 tests passed`, integration `753 passed, 1 skipped, 1 warning`, tenant-isolation `234 passed`, contract check, llm-replay `34 passed, 1 skipped`, build, `RESULT: pass`. No stage printed `SKIP`; the skipped tests are the opt-in real-call test in llm-replay and the repo's existing skipped ones. The real-stack run (`real-stack-b1-b2-b4-b6-b8.txt`) is now 64 checks, 0 failed, with 0 users and 0 mail left.

**Copy change (orchestrator-chosen under owner delegation, 2026-12-02).** `ForgotPassword.sent`, last sentence only: he `פתחו את הקישור בדפדפן הזה.` became `פתחו את הקישור בדפדפן הזה בתוך 5 דקות.`; en `Open the link in this browser.` became `Open the link in this browser within 5 minutes.` The rest of the string and its `<email>{email}</email>` are as T029 approved. `linkInvalid` and every other key are unchanged. Pinned in `messages.test.ts` (`ForgotPassword.sent (T092 fix pass)`); no other test held the old text. The sent screenshots were re-shot in he and en at 390 and 1280 px.

**What was wrong in the briefs, and what is true.**
- T029's brief (D8, and the config table with `email.otp_expiry = 3600`) and this task's brief (D6, "Accepted" in the risks, Q3) treated the emailed link as good for the token's lifetime, one hour, and called the `amr` age check "the `otp_expiry`". That is wrong in two ways. (1) The link works for 5 minutes from the request, not an hour: Auth v2.198.0 measures a recovery PKCE flow from its creation and refuses the exchange with `flow_state_expired` after 300 s (the default and the minimum). The Supabase CLI 3.4.0 has no setting for it (`GOTRUE_EXTERNAL_FLOW_STATE_EXPIRY_DURATION` is not exposed). The email token itself does live 3600 s, but the code the link yields does not. (2) The `amr` limit of 3600 s is not the link's window and is not `otp_expiry`: it counts from the exchange, that is, how long the form can be used in that browser after the link was opened. That part (up to an hour in that browser) is true as the brief accepted it.
- T092 brief, P2: a used link's refusal redirect carries `error=access_denied&error_code=otp_expired&...` in the query (as stated) and also in a fragment, which the browser carried through our 307 (S3). Fixed by the empty fragment.
- T092 brief B8's wording "this is the case that fails without B10" holds; it is now an automated test (Q2).

**Other deviations in the fix pass.**
1. `STATUS_CUE` uses `text-sm` (14 px), not the 13 px `text-small` token, as asked; it stays behind `not-empty:`.
2. `aria-hidden` sits on an input that can still take script focus (`tabIndex={-1}`); the coordinator asked for exactly this, and it is out of the Tab order.
3. Q2 simulates Next's carry-over of the proxy's request cookies by the `x-middleware-request-cookie` header; it is not a Next server. The real-stack runs (the "A expired and refused" cases) cover the real thing.
4. During the Q3 mutation run I had written `mailpit-guard.spec.ts` so that its first assertion is `expect(() => queryFor(address)).toThrow(...)`, before any call that reaches Mailpit. That order is what kept the mutated run from sending an empty `to:` query (a delete with it would have emptied the shared mailbox): the first assertion failed at once, 3 ms, and nothing was sent. Mailpit still held 0 messages afterwards. Keep that order.
5. I tried one `pkill -f next-server` to stop my own dev server; the permission system refused it, rightly (it could have matched the owner's server). Nothing ran; I stopped my processes by PID. The owner's server on 3000 answered throughout and after.
6. `make e2e` now has 20 tests (14 plus the 6 of `mailpit-guard.spec.ts`); the limits per run are unchanged (the guard spec sends nothing).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

Panel: `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`, all on `9aa9a84`, in parallel, one
round. They returned findings by message, so that four agents did not edit this file at once; the task
session recorded them here.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `recovery-actions.ts:82-106`, `reset-password-form.tsx:139` | The save goes to whichever recovery session is in the jar, not the account the page names (same as S2) | Open B's link in tab 1, C's in tab 2, save in tab 1: C's password changes | fixed in 9a387f1 (checked: `account` compared with the session's `sub` before the password is read; 10 tests red without it) |
| R2 | minor | `route-boundaries.test.ts:25-34` | Nothing guards "no `loading.tsx` beside the reset page" (D6) | Adding one leaves all 1805 tests green | fixed in b9b4c40 |
| R3 | nit | `auth/recovery/route.ts:15` | Next answers `HEAD` by calling `GET`, so a HEAD spends the code; the comment says GET only | `methods.HEAD === route.GET` | fixed in b9b4c40 |
| R4 | nit | `proxy.ts:41-44` | The comment says the raw path is used only for steps 1 and 2 | — | fixed in b9b4c40 |
| R5 | nit | `session.ts:90`; `recovery.ts:111,177` | Unused `nowMs` parameter; two copies of `isAuthOutage` | — | fixed in f3396cd |
| R6 | nit | `update-password-action.test.ts:2-3` | Header comment says no fake clock; the file uses one | — | fixed in 9a387f1 |
| R7 | nit | Build log, `make-e2e-run*.txt` | "70 screenshots" is 46; the e2e output files hold only tests 10–14, not the recovery line | — | fixed in bd7abc7 |

Verdict: ready for verification; fix both minors.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | **major** | `auth/recovery/route.ts:47-58`, `recovery.ts:117-119`, `apps/web/README.md` | The link works only 5 minutes after asking: Auth measures a recovery PKCE flow from its creation, 300 s (default and minimum), while the email token lives 3600 s. The comment claims an hour. The CLI cannot set the limit (checked: no such string in the 3.4.0 binary), so the full fix is T095's `token_hash` link | First use of a link after 310 s: `?error=link`, log `flow_state_expired` (real stack) | limit accepted until T095 (orchestrator, 2026-12-02: T095 must land before real owners use recovery). Fixed in f3396cd: the sent copy says 5 minutes (orchestrator-chosen under owner delegation, 2026-12-02), comments and README corrected |
| S2 | minor | as R1, and `reset-password/page.tsx:72` | The form is not bound to the account it names. Proved on the real stack: tab 1 ("For A") changed B's password and said "done" | as R1 | fixed in 9a387f1, as R1; must-fix by the orchestrator |
| S3 | nit | `auth/recovery/route.ts:37` | The 307 keeps the incoming fragment. If someone calls Auth's `/recover` for a victim without a `code_challenge`, the victim's own address bar ends with live tokens in `#access_token=…` | Proved in Chromium | fixed in b9b4c40, E1 assertion in 8d71b1a |
| S4 | nit | `apps/web/next.config.ts` | `next dev` logs the callback URL with its code and flow id (local, single use, useless without the verifier) | dev request log | fixed in b9b4c40 |

Verdict: changes needed. Checked and sound: login CSRF and fixation, the recovery gate and `amr`, the action
reached directly, path spellings, redirects, caching, production logs, e2e output and cleanup.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `test-support.ts:80-102`, E1 | What a browser keeps after the callback is proved only against a fake jar and a one-off script | A wrong `Path` on a delete stays green | fixed in 8d71b1a |
| Q2 | minor | `proxy-session.test.ts`, `recovery-callback-real-library.test.ts` | No automated test runs the proxy and then the callback with A expired and refused (P6.1) | A matcher change stays green | fixed in b9b4c40 (red without the proxy branch) |
| Q3 | minor | `tests/e2e/support/mailpit.ts:22-25` | The address-shape guard has no test | Relaxing it to `/.*/` stays green | fixed in 8d71b1a |
| Q4 | minor | `tests/e2e/support/mailpit.ts:62` | A failed count prints Mailpit's summaries, `Snippet` included; a longer snippet could hold the link | — | fixed in 8d71b1a |
| Q5 | minor | `update-password-action.test.ts:70` | Titled "no extra Auth client" but asserts no client count | A second client stays green | fixed in 9a387f1 |
| Q6 | nit | `recovery-callback-real-library.test.ts:198,226,236,242` | Vacuous or unused asserts | — | fixed in b9b4c40 |
| Q7 | nit | `recovery.test.ts` | A future `timestamp` counts as fresh, documented but not pinned | `Math.abs` stays green | fixed in f3396cd |
| Q8 | nit | `route.test.ts` | "GET only" is not pinned | `export const POST = GET` stays green | fixed in b9b4c40 |
| Q9 | nit | `global-teardown.ts:11`; B12; `recovery.spec.ts` | Hand-kept recipient list; B12 is a one-off grep; no explicit test timeout | — | not fixed (nits: the list has a comment, B12 is checked per task, the suite is far under the default timeout) |

Verdict: ready, with minors.

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | `reset-password-form.tsx` | No username field, so a password manager cannot attach the new password to an account | DOM | fixed in 9a387f1 |
| U2 | minor | `reset-password/page.tsx:36-45` | The Auth-unavailable card has no way out | `reset-he-390-unavailable.png` | fixed in 9a387f1 (existing copy) |
| U3 | minor | `reset-password-form.tsx:105-114` | After saving, the h1 "Choose a new password" and the "For …" line stay above "changed" | live, he and en | not changed: there is no intro line; the account line stays because it says whose password changed; a done title would need new copy |
| U4 | minor | `reset-password-form.tsx:48-60` | The previous error stays visible while the next save is pending | `reset-en-1280-pending.png` | fixed in 9a387f1 |
| U5 | minor | `components/status-cue.ts` | Sent and done messages are 16 px; every other line is 13 px and the design's body is 14 px | computed style | fixed in 9a387f1 |
| U6 | nit | cue, `auth-link.tsx:28`, long email, hint and error, no autofocus | Focus ring around the cue looks like a double frame; 4 px inset of the link; layout of a very long address; the hint repeats the error; no autofocus | — | not fixed (nits; same look as the other auth pages) |
| U7 | nit | address bar | Auth's English `#error=…` fragment stays (same fix as S3) | live | fixed in b9b4c40 |

Verdict: ready. The forgot page's link notice stays a plain paragraph (it is there at load, so a live region
adds nothing).

Fix pass checked by the task session against every major and minor (`c3f370b..bd7abc7`): each is addressed as
its Status says. S1's limit itself remains until T095, by the orchestrator's decision.

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Verified on `e7b147c` by the verifier, 2026-12-02. Evidence is in `tasks/evidence/T092/verifier/` (called `V/` below).
Gates ran one at a time (they share `apps/web/.next`): `make verify`, `make e2e` twice, then my own `next start` on
127.0.0.1:3092 (API 8092, a second `next start` on 3094 whose Supabase URL is unreachable, a Mailpit link redirector on
3093 so no token appears in a command). Real browser: the Claude Browser pane (one profile, two tabs) for the flows, and
Chromium through Playwright (`V/screens.mjs`, `V/keyboard.mjs`) for the screens. Test users `t092-v<run>-…`. No application
code or test was changed.

**Result: 19 of 19 criteria pass (B1–B12, E1, E2, C1–C5), none fail, none unverified in full.** C1's look is the owner's
to review (no design exists). Two findings to know about are listed at the end; neither fails a criterion.

### The gates

| Gate | Command | Result | Evidence |
|---|---|---|---|
| `make verify` | `make verify` | `RESULT: pass`, exit 0. Python `1032 passed, 1 skipped`; web `57 files, 1850 tests passed`; ui 110; api-contracts 5; integration `753 passed, 1 skipped, 1 warning`; tenant-isolation `234 passed`; contract-check ok; llm-replay `34 passed, 1 skipped`; build ok. **No stage printed `SKIP`.** Skipped tests: `apps/api/tests/llm/test_llm_replay.py:377` (opt-in, `LLM_RECORD=1` makes real calls), and one integration test that was already skipped on `main` | `V/make-verify.txt` |
| `make e2e`, run 1 | `make e2e` | `20 passed (10.5s)`, `e2e cleanup: run 33495c3e: removed 3 users and 1 businesses and 1 mail messages, 0 left`. No skipped test | `V/make-e2e-run1.txt` |
| `make e2e`, run 2 (right after) | `make e2e` | `20 passed (10.1s)`, `e2e cleanup: run eef7c8e2: removed 3 users and 1 businesses and 1 mail messages, 0 left` | `V/make-e2e-run2.txt` |
| Unit and component, verbose | `pnpm --filter @aibos/web exec vitest run --reporter=verbose src/app src/auth src/components src/proxy-*.test.ts src/messages.test.ts src/next-config.test.ts` | `40 files, 1424 tests passed`, none failed or skipped | `V/vitest-verbose.txt` |
| Builder's real-stack script, run by me against my server | `python3 real_stack_v.py --web 127.0.0.1:3092 --run b7e2c9d4` (the builder's `tools/real_stack.py` with my user prefix) | `SUMMARY: 64 passed, 0 failed`, `CLEANUP: users left 0, mail left 0` | `V/real-stack-script.txt`, `V/tools/real_stack_v.py` |

### The six items you asked to see

1. **Two accounts in two tabs (R1, S2): shown.** One browser. Tab 1 showed A's form; tab 2 showed B's form after B's link
   (the jar then held B's session). Saving in tab 1 was **refused**: it went to `/forgot-password?error=link` with the
   `linkInvalid` notice (`V/shots/twotabs-1-tab1-save-refused-he.jpg`). Sign-in checks after that:
   `a old SIGNS IN`, `a new refused`, `b old SIGNS IN`, `b new refused`. Saving in tab 2 gave "הסיסמה עודכנה." and then:
   `a old SIGNS IN`, `a new refused`, `b old refused`, `b new SIGNS IN`: **only B's password changed**
   (`V/twotabs-checks.txt`, `V/shots/twotabs-2-tab2-save-done-he.jpg`, `V/browser-session-log.txt` part 1).
   See finding F1 for the order the links had to be requested in.
2. **Someone else signed in (B8): shown, both cases.** (a) C signed in through the form, D's link asked in the same browser:
   before the link the jar held `sb-127-auth-token` plus three verifier cookies; after it, `sb-127-auth-token` only. The page
   named D; saving changed D only (`c old SIGNS IN, c new refused, d old refused, d new SIGNS IN`, `V/b8-normal-checks.txt`).
   (b) E signed in, F's link asked, then E's cookie edited (`expires_at` an hour in the past, `refresh_token` made up; the helper
   answered `session cookie edited: expires_at in the past, refresh_token made up`). The link still landed on F's form, one session
   cookie was left, saving changed F only (`e old SIGNS IN, e new refused, f old refused, f new SIGNS IN`, `V/b8-expired-checks.txt`).
3. **The whole flow in Hebrew and in English: shown.** Hebrew (user h): sign-in, click "שכחתם את הסיסמה?", request, sent text with
   the address, emailed link, reset page for h, 7 characters refused naming 8, new password, "הסיסמה עודכנה." and "המשך" to
   `/businesses`, sign out, old password "האימייל או הסיסמה לא נכונים.", new password lands on `/businesses`. English (user g)
   the same, with "Forgot your password?", the old password again giving "Your new password must be different from the old one.",
   "Your password has been changed.", "Continue" to `/en/businesses`, old password refused, new accepted
   (`V/browser-session-log.txt` part 3).
4. **The 5-minute limit (S1): shown, twice.** The link was requested at 12:47:11 and first used at 12:52:22, after **311 s**.
   The callback answered `307 Location: /forgot-password?error=link#` (the notice `linkInvalid`), and my own web server's log
   holds the one line `[web] password recovery callback: AuthApiError code=flow_state_expired status=422`
   (`V/five-minute-link-run2.txt`, `V/own-next-start-3092.log`). Run 2 lists every `Set-Cookie` of that answer: only two
   verifier deletions (`Max-Age=0`), 0 session cookies set or removed. Run 1 (12:41:49, 311 s) gave the same status line and
   code; its "session cookies set: YES" line is a flaw in my first script (its pattern also matched the verifier deletions),
   noted in the file (`V/five-minute-link-run1.txt`).
5. **After a used link the address bar holds no fragment: shown.** Opening h's already used link in the browser, then reading
   the page's location: `{"href":"http://127.0.0.1:3092/forgot-password?error=link","hash":"","hashLen":0,"hasErrDesc":false,...}`
   with the notice showing. Also in `V/screens-log.txt`: `reset-<tag>: URL after the link is … (no fragment: true)` for all four
   (locale, width) pairs, and E1 asserts it on a used link.
6. **Screens at 390 and 1280 px, he and en: shown.** 40 screenshots in `V/shots/` (10 per locale and width, plus 2 browser captures of the two-tab case) (`signin-`, `forgot-…-link-notice`,
   `forgot-…-unavailable-notice`, `forgot-…-sent`, `reset-…-empty`, `-weak-password`, `-same-password`, `-pending`, `-done`,
   `-unavailable`), taken by `V/screens.mjs` against a fresh recovery flow for each of the four pairs. `V/screens-log.txt`: every
   shot has `dir=rtl lang=he` or `dir=ltr lang=en` and `overflow=false` (scrollWidth equal to innerWidth). The sent state carries
   "…בתוך 5 דקות." and "…within 5 minutes." (`forgot-he-390-sent.png`, checked by eye and by `sent text has "5": true`), and the
   Auth-unavailable card shows the title, the `resetUnavailable` alert and the "Back to sign in" link (`reset-en-390-unavailable.png`;
   `back-to-sign-in link count=1` in all four). Pending was caught (`reset-he-1280-pending.png`: field filled, "שומרים…").

### Criteria

| # | Result | How I saw it | Evidence |
|---|---|---|---|
| B1 callback succeeds | pass | Unit and real-library tests named `B1…` (he and en, three planted leftovers) are in the 1850 and the 1424. Real stack, both locales: `B1 he/en: callback answers 307 to the relative /reset-password#` (and `/en/…`), `Cache-Control: no-store`, session cookie `sb-127-auth-token ; Path=/; Max-Age=…; HttpOnly; SameSite=lax`, every verifier cookie expired. In the browser every emailed link landed on `/reset-password` (`/en/reset-password`) with no fragment. The `#` the brief's older wording did not have is the fix pass's S3, correct | `V/real-stack-script.txt`, `V/vitest-verbose.txt`, `V/screens-log.txt` |
| B2 fails safely | pass | Script: used link a second time, link in a second jar, the first jar's later attempt, an older link after a newer one, direct requests with `next=//evil.example`, `next=/.//evil.example`, `next=https://evil.example`, `redirect_to=https://evil.example`, `/en`, POST 405, HEAD 405 then GET still works: all PASS. Browser: used link gives `?error=link` (item 5); 311 s gives `error=link` with 422 `flow_state_expired` (item 4). Unit/real-library table in the 1850 | `V/real-stack-script.txt`, `V/five-minute-link-run2.txt` |
| B3 notices | pass | `B3` tests (14 lines, he and en). Screens: `forgot-{he,en}-{390,1280}-link-notice.png` and `-unavailable-notice.png` show the notice above a usable form; the sent state shows no notice (`-sent.png`, only the sent text) | `V/vitest-verbose.txt`, `V/shots/` |
| B4 fresh recovery only | pass | `B4` tests (37 lines, page and action). Real stack: a normal jar gets 307 on `/reset-password` and `/en/reset-password`, the action posted with it leaves the old password signing in (script). Browser, my own: G signed in normally, `/en/reset-password` went to `/en/forgot-password?error=link` | `V/real-stack-script.txt`, `V/browser-session-log.txt` U1 |
| B5 form | pass | `B5`-covering component and page tests pass. In the browser and the screens: h1, "לחשבון <address>" in the LTR run, a labelled password field, hint "לפחות 8 תווים." / "At least 8 characters.", the button; the field is filled and the button reads "שומרים…" while pending. Tab order `a -> input#password[type=password] -> button[type=submit]` | `V/shots/reset-*-empty.png`, `-pending.png`, `V/keyboard-log.txt` |
| B6 saving works | pass | Browser: saved, "הסיסמה עודכנה." in a status region with focus on it (`focus on role=status`), "המשך" to `/businesses`; the person stays signed in (Continue landed on `/businesses`). Script: `B6: another session of the same user can no longer refresh (400 refresh_token_not_found)`. E1 green twice | `V/real-stack-script.txt`, `V/keyboard-log.txt`, `V/make-e2e-run*.txt` |
| B7 fails safely | pass | Unit: `B7` 63 lines. Real stack and browser: current password gives `samePassword` (en, in the browser and `reset-*-same-password.png`), 7 characters gives the message naming 8 (he, browser and `-weak-password.png`), 73 characters gives `passwordTooLong` in he and en with focus back in the field (`V/keyboard-log.txt`) | as listed |
| B8 wrong user | pass | Items 1 and 2 above (A normal, A expired and refused, and the two-tab case), plus the six real-library cases and the proxy-then-callback test (`Q2`) in the suite, and the script's B8 lines | `V/b8-*.txt`, `V/browser-session-log.txt`, `V/vitest-verbose.txt` |
| B9 the way in | pass | Browser: the "שכחתם את הסיסמה?" link (`href="/forgot-password"`, `/en/forgot-password`) sits after the submit and before the sign-up sentence; Tab order `a(lang) -> email -> password -> submit -> a(forgot) -> a(sign-up)` with a ring each. E1 clicks it | `V/keyboard-log.txt`, `V/shots/signin-*.png` |
| B10 proxy | pass | `B10` unit tests (8 lines) pass. The case that fails without the branch, A expired and refused, was run for real in item 2b and landed on the form | `V/vitest-verbose.txt`, `V/b8-expired-checks.txt` |
| B11 logs | pass | `B11` tests pass. My own server's whole log holds only lines of the form `[web] password recovery callback: <Name> code=<code> status=<status>` (`pkce_code_verifier_not_found` 400 and `flow_state_expired` 422), nothing else; it was written while the script, the browser flows and two five-minute runs went through | `V/own-next-start-3092.log` |
| B12 no service-role key | pass | `grep -rn "SUPABASE_SECRET_KEY\|SERVICE_ROLE\|sb_secret" apps/web/src tests/e2e` prints three lines: `root-env.test.ts:33`, `root-env.test.ts:44` (a test) and `playwright.config.ts:21` (the harness's existing unset list) | `V/b12-grep.txt` |
| E1 journey | pass | `recovery: forgot the password, use the emailed link, choose a new one (4.5s)` passed in both `make e2e` runs | `V/make-e2e-run1.txt`, `run2.txt` |
| E2 `make e2e` twice | pass | 20 passed twice in a row, cleanup lines `… 0 left` each time, no skipped test | `V/make-e2e-run*.txt` |
| C1 screens | pass | Item 6. Tab order with a visible ring: sign-in as D12; reset `language link -> password -> submit`; done: focus on the status region, one Tab reaches "Continue" (`V/keyboard-log.txt`). No horizontal overflow. `design-rules.test.ts` and `physical-classes.test.ts` are in the 1850 and pass. The look is the owner's to review | `V/shots/`, `V/screens-log.txt`, `V/keyboard-log.txt` |
| C2 copy | pass | `messages.test.ts` passes (12 keys pinned, plus `ForgotPassword.sent`). The strings I saw on screen are the approved ones, and the sent sentence ends "בתוך 5 דקות." / "within 5 minutes." | `V/vitest-verbose.txt` |
| C3 `make verify` | pass | above, no `SKIP` stage | `V/make-verify.txt` |
| C4 ownership | pass | `git diff --name-only origin/main...HEAD` filtered to everything outside `apps/web/`, `tests/e2e/`, this task file, `tasks/evidence/T092/`, `docs/process/testing.md` prints 0 files (merge base is still `beb7bdc`; `main` has not moved) | `V/c4-outside-owned.txt` |
| C5 clean up | pass | 0 users for each of my prefixes (`vc0ffee12`, `va5f1ee01`, `va5f1ee02`, `vb7e2c9d4`, `v5c4ee115`, `v4b1d0e77`, `v4b1d0e78`; deleted by the exact prefix), 0 Mailpit messages for each address (searched per address; no `DELETE /api/v1/messages`) and 0 matching `t092-v`; my four servers (PIDs from my own start, killed by PID) are gone; ports 3092, 3093, 3094, 8092 have no listener. The owner's server answers (3000 `200`, 8010 `{"status":"ok","database":"ok"}`, the same PID 23828) and `make status` says `STACK: up` | `V/cleanup.txt` |

### Two things the brief did not list, tried as a user would

- A signed-in owner opens `/en/reset-password` by hand: bounced to `/en/forgot-password?error=link`, not shown a form (B4 in a browser).
- A typo or unknown address on the forgot form: the same "If there is an account for …" text as a real address, and Mailpit holds 0
  messages for it (no account enumeration).
- Also: the keyboard only (Enter submits both forms; a 73-character password gives the too-long message; focus returns to the field).

### Findings (nothing failed; for the orchestrator)

- **F1. A second pending link dies when the first is used.** In one browser, asking for A's and B's links first and then opening A's
  link makes B's link answer `?error=link` (B's verifier cookie was removed with the rest at A's callback; `D3`/`B1`, "a second
  pending flow included"). Two accounts in two tabs therefore works only if B's link is asked for after A's has been opened, which is
  how I ran it (B asked in tab 2, then opened). It is the designed behaviour, covered by `linkInvalid`; recorded so the
  literal order "A's link in tab 1, then B's link in tab 2" is not read as a defect.
- **F2. S1 stays open by decision.** The link works 5 minutes from the request (item 4); the stopgap is the sent sentence, and
  T095 is the fix. Until then the Review's S1 (major) is "accepted", not "fixed".

### Not verified

A screen reader; a physical device; `localhost:3000` as the origin (only `127.0.0.1` used); the new e2e test in CI (nothing pushed);
the builder's "would it fail" mutations and the slow-crypto run were not re-run by me (their evidence is `mutations.txt`,
`slow-crypto.txt`); B8's expired-and-refused case on the real stack with the proxy branch removed (the unit B10 mutation and my
item 2b with the branch present are what covers it). The hidden `account` field and the `username` field were not inspected in
the DOM by me beyond the behaviour above (the tab order skips the username field; the two-tab refusal shows the account binding).

Definition-of-done lines not met:

- **"No open blocker or major finding from any panel agent; minor findings are fixed or turned into board rows."** Not fully met:
  S1 (major) is accepted, not fixed (T095 follows; the Outcome lists it). U3 (minor, "not changed") and Q9, U6 (nits) are not fixed and
  not written as board rows; the Outcome draft lists four follow-ups, none of them U3.
- **"Docs that the change made untrue are updated in the same pull request."** Done for `apps/web/README.md` and
  `docs/process/testing.md`. The `docs/references/supabase-local.md` facts (the 300 s `flow_state_expired` limit and the rest) and a
  line in `docs/references/playwright.md` are proposed in the Outcome but outside the owned files, so not yet in the PR.
- **"Pull request merged with green CI … task file has its Outcome section"**: not yet (the orchestrator's step; the Outcome is a draft).
- Every other applicable line is met: acceptance criteria shown (above), `make verify` passes, new behaviour has tests, no secrets in
  the files I scanned (the only `sb_flow_id=` strings in my evidence are made-up fixture values from the tests), `security-reviewer`
  and `ux-reviewer` ran and their findings are marked, authorization is checked server-side with wrong-user tests (B4, B8, R1/S2), no hard-coded strings and both
  locale files updated (C2), the empty, loading (pending) and error states exist, the screens are keyboard reachable with labels, and
  `make e2e` passes. `docs/design/` has no screen for these pages, and the task file says so.

---

## Outcome — written by the orchestrator

(Draft by the builder; the orchestrator edits.)

- Merged as: pull request #82 (squash), 2026-12-02. The orchestrator's `make verify` and `make e2e` on the
  merged head are in a comment on the pull request.
- Settled by the orchestrator: T095's row now says it must land before any real owner uses recovery; U3's
  done heading joined T094; no T073 row change (T075 already brings sign-out into the shell); the
  reference lines below are in `supabase-local.md` and `playwright.md`. GitGuardian's 6 hits on this pull
  request are false positives (variable names, a message key, a password made with `randomBytes`).
- Follow-up tasks created (proposed):
  - **Sign-out on the empty businesses list.** The list has no sign-out button while it is empty, so an owner who just signed up must go to `/account` to sign out (E1 does). T073 (sidebar) is the natural home.
  - **T095 must land before any real owner uses password recovery.** Today the emailed link works for only 5 minutes from the request: on the first use of a link after 310 s the callback gets `flow_state_expired` from Auth (Auth v2.198.0 measures a recovery PKCE flow from its creation; 300 s is the default and the minimum; the Supabase CLI 3.4.0 has no setting for it), and the person sees `linkInvalid`, although the token in the email lives 3600 s. The fix is T095's `token_hash` link (verify the token hash on our own server instead of the PKCE exchange), together with the Hebrew or custom email, real SMTP and a link that works on another device. `ForgotPassword.sent` now says "within 5 minutes" as a stopgap.
  - **Owner's look at the new screens**: the accent cue on the sent and done messages (`components/status-cue.ts`), the red notice above the forgot form, the link on sign-in. A one-class change each.
  - **The forgot notice's role**: it is a plain paragraph; if the UX review wants it announced, `role="status"` is one attribute (`forgot-password-form.tsx`).
- Docs, rules or skills changed because of what we learned:
  - Done in this PR: `apps/web/README.md` (the whole flow), `docs/process/testing.md` (e2e journey, counts, Mailpit rules, cleanup line).
  - Proposed, outside the owned files, as its own line: `docs/references/supabase-local.md` (T029 section) gets this fact: **Auth v2.198.0 refuses the PKCE exchange of a recovery flow 300 s after the flow was created (`flow_state_expired`, status 422 in the security review's live run); 300 s is the default and the minimum of `GOTRUE_EXTERNAL_FLOW_STATE_EXPIRY_DURATION`, which Supabase CLI 3.4.0 does not expose, so `email.otp_expiry = 3600` is not the link's window.**
  - Proposed, outside the owned files: `docs/references/supabase-local.md` (T029 section) also gets these facts: the verify link answers 303 with `code` and `sb_flow_id`; a used link's refusal redirect carries `error=access_denied&error_code=otp_expired` in the query and a fragment, and the browser keeps the fragment through our redirect; the recovery session's `amr` is `[{"method":"recovery","timestamp":<s>}]`; a password change ends the account's other sessions (refresh fails with 400 `refresh_token_not_found`); the library removes every verifier cookie when a client reads an expired, refused session (why the proxy skips the refresh on the callback and the exchange's client hides the session). `docs/references/playwright.md` gets a line on the Mailpit helper and the one-address rule. A `.claude/rules/web.md` line is not needed.
- Handoff lines (for `HANDOFF.md`): T092 is built and green (`make verify` pass, `make e2e` twice); it adds a route handler under `[locale]/auth/recovery`, so any future change to the proxy or to the session cookie names must keep `isRecoveryCallbackPath`, `createExchangeClient` and `requireRecoverySession` in view; the e2e teardown's `MAIL_RECIPIENTS` lists the addresses that receive mail.
- Task session's additions to the draft (2026-12-02):
  - **Corrects the first follow-up above:** it needs no row of its own. Add it to T073's row: a sign-out control that is also there while the businesses list is empty.
  - **U3, for the owner's look at the screens:** after saving, the heading still says "Choose a new password" above "Your password has been changed." A done heading needs one new he/en key. Join it to the next `apps/web` row rather than a new one.
  - **The forgot notice's role is settled:** the UX review says to keep the plain paragraph. No follow-up.
  - **Known behaviour (verifier F1), by design D3:** opening one link removes every pending verifier in that browser, so a second link asked for earlier in the same browser then shows `linkInvalid`. T095's link does not depend on verifiers.
  - **S1's definition-of-done line:** the major is accepted, not fixed, by the orchestrator's decision of 2026-12-02 (recovery runs only locally before the pilot; T095 before real owners).
  - **Lane B (session "Tasks 073-079") asked for one line when this merges:** T073 and T075 wait for it. `/reset-password` uses the root layout's header, which T073 moves.

