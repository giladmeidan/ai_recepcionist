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
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### UI/UX — `ux-reviewer`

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
