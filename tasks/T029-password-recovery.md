---
id: T029
title: Password recovery, part A: request and emailed link
group: phase-0
track:
tags: security, ui
depends: T028 (done: sign-in, sign-out, session refresh, `next` guard), T031 (done: sign-up, password rules)
touches:
status: done
lane:
branch: task/T029-password-recovery
pr: 81
done: 2026-12-02
waits:
spend:
---
# T029 — Password recovery: forgot-password page, emailed link, callback, set-new-password page

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` `ui` |
| Depends on | T028 (done: sign-in, sign-out, session refresh, `next` guard), T031 (done: sign-up, password rules) |
| Branch | `task/T029-password-recovery` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

An owner who forgot their password can ask for a link at `/forgot-password` (Hebrew, RTL) or
`/en/forgot-password`. The link arrives by email (locally in Mailpit, `http://127.0.0.1:54324`).
Opening it in the same browser leads to a page where they choose a new password of at least 8
characters. They are then signed in and can continue to their businesses. The page gives the same
answer whether or not the email has an account.

This completes product plan WS-1 ("sign-up, login, password recovery and sessions through Supabase
Auth"), which is tagged M0. It is not on the Phase 0 exit path (T013), so it must not slow T013.

### Size and proposed split

The whole row is about 550 to 650 lines of app code, plus tests and two message files. That is
well over the 400-line guide (T031 was about 350 lines of app code). **Proposal: two pull
requests, split at the point where the email leaves.** Criteria are numbered `A…`, `B…` and `C…`
so they can move between rows without renumbering.

| Row | Takes | About | Restart |
|---|---|---|---|
| **T029** (this row) | Part A: the forgot-password page and its action (same answer, same cookies, time floor), the flow id on the redirect URL, the `additional_redirect_urls` fix, and the restart window. Criteria A1–A10, C1–C5 | 250 lines | yes, once |
| **New row** (orchestrator picks the ID; proposed text under "Proposed follow-ups") | Part B: the callback route handler (PKCE exchange with the flow id, verifier-cookie cleanup), the set-new-password page and action (recovery-session gate, 8-character minimum), and the sign-in page's "Forgot your password?" link. Criteria B1–B9, C1–C5. Depends on T029. `apps/web` only | 340 lines | no |

Why this split:
- Part A ships nothing a user can reach. The sign-in link arrives with part B, so `main` never has
  a link that leads to a 404.
- Part A holds the only config change, so there is one restart window.
- Part B needs no restart, because the callback works on `127.0.0.1` without an allow-list entry
  (see Facts, F7).

If the orchestrator keeps one row, the brief works as written: build A, then B, in one branch.

### Constraints for every agent on this task

- **File ownership.** This task owns `apps/web/**`, `supabase/config.jsonc`,
  `tasks/T029-password-recovery.md` and `tasks/evidence/T029/`. It may also add **one new file of
  its own** under `docs/references/`, for example `docs/references/supabase-auth-recovery.md`
  holding the Auth facts checked here.
- **Do not edit any of these:**
  - T013 owns them, and it runs in parallel: `tests/e2e`, `Makefile`, `scripts/`, the root
    `package.json`, `pnpm-lock.yaml`, `.github/workflows/ci.yml`, `.prettierignore`, the root
    `README.md`, `CLAUDE.md`, `docs/references/README.md`, `docs/references/playwright.md` and
    `docs/references/github-actions.md`.
  - Also: `packages/ui`, `supabase/migrations`, `supabase/templates`, `.env.example`, other
    `docs/` files, `tasks/BOARD.md` and `HANDOFF.md`.
  - A line T029 wants in one of those files goes into the **Outcome draft** for the orchestrator
    to add at merge. That includes the index line for a new `docs/references` file and any change
    to `docs/references/supabase-local.md`.
- **No new npm dependency.** Everything needed is in `@supabase/ssr` 0.12.7,
  `@supabase/supabase-js` 2.119.2, Next 16.4.6 and next-intl 4.16.2.
- **The Supabase stack is shared.**
  - Never run `make down`, `supabase stop`, `supabase start` or `make up` on it. Never restart it,
    and never stop a container. The orchestrator opens the restart window (criterion A10).
  - `make status` (read-only) is fine.
- **Test users.**
  - Emails are `t029-<run>-…@example.com`.
  - Any account needed beforehand is made by the sign-up page or with SQL as `psql -U postgres`
    in the `supabase_db_ai_recepcionist` container.
  - Afterwards: `delete from auth.users where email like 't029-%'`.
- **Mailpit.**
  - Delete only your own messages, with `DELETE /api/v1/search?query=to:"t029-<run>"`.
  - **Never call `DELETE /api/v1/messages` without IDs. It deletes every message on the shared
    stack.**
- **No secrets in output.**
  - Never print values from `.env`, a token, a recovery link's `token=`, a PKCE code, or a cookie
    value. In evidence, replace them with `<token>`, `<code>` and `<value>`.
  - `docker exec … printenv` reads one named variable only, never the whole environment.
- **Rate limits.** Mind Auth's shared limits: `/recover` allows about 30 per 5 minutes per IP, and
  the web is one IP (T065). Plan the real-stack runs. If `rateLimited` appears, wait; do not retry
  in a loop.
- **Orchestrator rules.** This is a task session under an orchestrator:
  - do not merge, and do not bring `main` in;
  - do not edit the board or `HANDOFF.md`;
  - proposed rows and handoff lines go in the Outcome draft.
- **Real Claude API.** None. This task makes no model call.

### Facts this brief relies on (checked 2026-12-02)

Read from the installed packages, `supabase/config.jsonc` and Supabase Auth's source at the tag
the local stack runs (gotrue `v2.198.0`, `docs/references/supabase-local.md`). Facts marked
**confirm** were read in source but not yet seen on the running stack. The builder confirms each
one first and records it.

- **F1. Config, read on 2026-12-02** (`auth` in `supabase/config.jsonc`):

  | Key | Value |
  |---|---|
  | `site_url` | `"http://127.0.0.1:3000"` |
  | `additional_redirect_urls` | `["https://127.0.0.1:3000"]` (wrong scheme, and no `localhost`) |
  | `email.enable_confirmations` | `false` |
  | `email.secure_password_change` | `false` |
  | `email.max_frequency` | `"1s"` |
  | `email.otp_expiry` | `3600` |
  | `minimum_password_length` | `8` |
  | `rate_limit.email_sent` | `2` |
  | `rate_limit.token_verifications` | `30` |

  There is no `email.template`, so Auth sends its built-in recovery email.
- **F2. `@supabase/ssr` 0.12.7 `createServerClient`.**
  - It forces `flowType: "pkce"`.
  - It spreads `options.auth` through to supabase-js, which passes `auth.experimental` on to
    auth-js.
  - It writes keys ending in `-code-verifier` through `setAll` at once.
- **F3. auth-js 2.119.2 `resetPasswordForEmail(email, { redirectTo })`**
  (`GoTrueClient.ts:4530`, `lib/helpers.ts:366–520`):
  - In PKCE mode it stores the verifier `"<verifier>/recovery"` under three keys **before** it
    posts to `/recover`:
    - `sb-127-auth-token-flow-<id>-code-verifier`
    - `sb-127-auth-token-flows-code-verifier` (an index of pending flow ids, at most 5)
    - the legacy `sb-127-auth-token-code-verifier`
  - It sends `code_challenge`, and `redirect_to` as a query parameter.
  - It adds `sb_flow_id=<id>` to `redirectTo` **only when `experimental.appendPkceFlowIdToRedirects`
    is `true`**. That is off by default.
  - On an error answer it calls `removePKCEVerifier(flowId)`. That clears the slot, and either
    rewrites the index (when other flows are pending) or clears it.
  - On success it removes nothing.
- **F4. auth-js `exchangeCodeForSession(code, { flowId })`** (`GoTrueClient.ts:1572`, `:2018`):
  - With a flow id it reads only that flow's slot. When the slot is missing it fails with
    `AuthPKCECodeVerifierMissingError` and **does not call Auth**.
  - Without a flow id it reads the legacy key.
  - It removes the slot after success or failure.
  - On success it saves the session (through `setAll`) and returns `redirectType: "recovery"`.
- **F5. Auth `POST /recover`** (`internal/api/recover.go`, `mail.go:398`, `:762`):
  - Before it looks the user up:
    - an IP limiter (`over_request_rate_limit`, 429);
    - input validation (`validation_failed`, `email_address_invalid`).
  - **Unknown email:** 200 `{}` at once. No flow state, no email.
  - **Known email:** it makes a flow state and sends the email. It answers 200 `{}`, or one of
    these errors, which **only a known email can produce**:
    - 429 `over_email_send_rate_limit`, when the last recovery email went out less than
      `max_frequency` (1 s) ago;
    - 429 for the hourly `email_sent` quota. Source applies that quota only when autoconfirm is
      off, and confirmations are off here, so it should not apply (**confirm**: more than 2
      emails in an hour arrive);
    - 500 when the mail or the database fails;
    - `email_address_not_authorized` (unused locally).
  - A known email also takes longer: the SMTP send to Mailpit happens inside the request.
- **F6. Auth answers anyone, directly.**
  - Kong does not check the key on `/auth/v1/*` (supabase-local F7), so `/recover` can be called
    without our web app.
  - T031 shows "an account with this email already exists" on sign-up, by an accepted decision.
  - So this page's neutral answer is defence in depth, not the only barrier. The residuals are in
    Risks.
- **F7. Auth's redirect check** (`internal/utilities/request.go`, `IsRedirectURLValid`). A
  `redirect_to` is accepted when any of these holds:
  - it has the same scheme and host as `site_url`, and the same port or a loopback host;
  - **its host is any loopback IP**, on any scheme and port, with no allow-list entry needed;
  - it matches an `additional_redirect_urls` glob. The glob is matched against the whole URL,
    query included, fragment excluded.

  So:
  - `http://127.0.0.1:<any port>/…` works today, before the restart;
  - `http://localhost:<port>/…` needs an allow-list entry. Without one, Auth falls back to the
    `Referer` and then to `site_url`.
- **F8. Auth `GET /verify` for a `pkce_` token** (`verify.go:120`, `:491`):
  - On success: a 303 to `redirect_to`, with `code=<auth code>` added and the existing query kept.
  - On failure (expired, used, unknown): a 303 to `redirect_to` with `error`, `error_code` and
    `error_description` in the query and the fragment, and no `code`.
  - The email link is `<SUPABASE_URL>/auth/v1/verify?token=pkce_…&type=recovery&redirect_to=…`.
  - The built-in template is English: "Reset your password" (**confirm** the text in Mailpit).
- **F9. Auth `PUT /user` with a password** (`user.go`, `models/user.go:497`):
  - 422 `same_password` for the current password.
  - 422 `weak_password` under 8 characters.
  - On success, `UpdatePassword` clears every recovery token, so older links die.
  - It **logs out every other session** (`LogoutAllExceptMe`): their refresh tokens stop working,
    but their access tokens stay valid until `exp` (at most 1 h).
  - `secure_password_change` is off, so no reauthentication is asked.
- **F10. The recovery session's `amr`.** A PKCE recovery exchange issues the session with the
  authentication method parsed from `type=recovery`, so the access token's `amr` should hold
  `{ method: "recovery", timestamp }` (**confirm** first, and record only the `amr` array).
- **F11. Mailpit API** (v1.31.3 swagger):
  - `GET /api/v1/search?query=to:"…"` lists messages.
  - `GET /api/v1/message/{ID}` returns `HTML` and `Text`.
  - `DELETE /api/v1/search?query=…` deletes the matches.
  - `DELETE /api/v1/messages` with no `IDs` deletes **all** messages. Never call it.
- **F12. Routing.**
  - Locales are `he` (no prefix) and `en` (`/en`) under `[locale]`, with `dynamicParams = false`.
  - A route handler at `src/app/[locale]/auth/recovery/route.ts` serves `/auth/recovery` and
    `/en/auth/recovery`.
  - The proxy (`src/proxy.ts`) needs no change.
  - Next checks that a server action's `Origin` header matches `Host` (or `x-forwarded-host`)
    before the action runs.

### Design decided here

- **D1. PKCE code exchange, with Auth's built-in email.** The callback route handler calls
  `exchangeCodeForSession(code, { flowId })`.
  - Why:
    - It needs no email template, so no file outside this task's ownership.
    - It is resistant to login CSRF: a link carrying an attacker's code fails in the victim's
      browser, which holds no verifier for it.
    - The whole flow can be verified on `127.0.0.1` before the restart (F7).
    - It is what the board row describes (the flow id on the redirect URL).
  - Cost: the link works only in the browser that asked for it (open question Q1). The page says
    so.
  - **Rejected:** `verifyOtp({ type: "recovery", token_hash })` with a custom template. It works
    on any device, but needs:
    - a `supabase/templates/recovery.html`;
    - email copy written by us;
    - a second confirm step against login CSRF;
    - and a restart before anything can be tested end to end.

    It belongs with real SMTP and Hebrew emails in Phase 4 (proposed row).
- **D2. Where the link returns.**
  - `redirectTo` is `<Origin>/auth/recovery` (`he`) or `<Origin>/en/auth/recovery` (`en`). Build
    it with next-intl's `getPathname` and the form's locale.
  - `<Origin>` is the server action's `Origin` header, as a bare http or https origin. Next has
    already checked it against `Host`.
  - Using the page's own origin keeps the verifier cookie and the callback on one origin, both on
    `localhost` and on `127.0.0.1`.
  - With no usable `Origin`, the action does not call Auth and answers `resetUnavailable`.
  - There is **no `next` anywhere in this flow**. The forgot page, the callback and the reset page
    ignore any `next`. The end of the flow is the fixed `/businesses` (`DEFAULT_NEXT_PATH`).
  - **Rejected:** a new `WEB_ORIGIN` setting. It needs `.env.example`, which this task does not
    own, and it breaks when the person uses `localhost` while the setting says `127.0.0.1`.
- **D3. The flow id travels.** Set `auth: { experimental: { appendPkceFlowIdToRedirects: true } }`
  on the shared client in `src/auth/supabase-client.ts`.
  - It changes nothing for sign-up, which sends no redirect URL.
  - The callback requires `sb_flow_id`.
- **D4. One answer for everything that may depend on the account.** Only outcomes that cannot
  depend on whether the account exists get their own message:

  | Outcome | Answer |
  |---|---|
  | input checks | the field message |
  | no Supabase config, `x-aibos-auth-down: 1`, no usable `Origin` | `resetUnavailable`, with no call to Auth |
  | `AuthRetryableFetchError` (connection failed, 502/503/504) | `resetUnavailable` |
  | `over_request_rate_limit` (the IP limiter, before the lookup) | `rateLimited` |
  | `validation_failed`, `email_address_invalid` (before the lookup) | `emailInvalid` |
  | everything else: 200, `over_email_send_rate_limit`, 500, a timeout after the request left, any other code | the **sent** answer |

  - The non-200 outcomes in the last row are logged, one line with name, code and status, as
    `describeAuthError` does.
  - This is the **rate-limit decision**: the account-level limit (1 s per account) is hidden
    behind the sent answer, because only an existing account can hit it. The IP limit is shown,
    because it is the same for every email.
- **D5. The same cookies every time.**
  - The forgot action's client gets a `fetch` wrapper that notes when the request to Auth leaves.
  - Cookie writes made after that point are dropped: the library's cleanup on an error (F3).
  - So every answer that reached Auth sets exactly the three verifier cookies, as a success does,
    and never `Max-Age=0`.
  - A dropped write leaves a verifier that no email matches. That is harmless (S3 in T031).
- **D6. The same time.**
  - Every path that called Auth answers no sooner than **1500 ms** after the action started.
  - Auth's own call stays bounded by the existing 3 s fetch timeout.
  - Paths that never call Auth answer at once.
  - The builder measures the known-email and unknown-email times on the stack (A4). If a
    known-email time exceeds 1000 ms, raise the floor and record why.
  - **Rejected:** answering at once and calling Auth in `after()`. The verifier cookie must be
    set in the response, and `after()` runs after it.
- **D7. Callback cleanup.**
  - After a successful exchange, the response also deletes (`Max-Age=0`, `Path=/`) every request
    cookie whose name starts with `sb-` and ends with `-code-verifier`. That covers this flow's
    leftovers, other pending flows, and T031's sign-up leftovers.
  - After a password change, every older recovery link is dead anyway (F9).
- **D8. Only a fresh recovery session may set a password without the old one.**
  - The page and the action accept a session only when:
    - it passes `session.ts`'s check (`getClaims`, ES256 with a `kid`, fail closed);
    - and its `amr` holds `method: "recovery"` with a timestamp within the last 3600 s (the
      `otp_expiry`).
  - Anything else redirects to `/forgot-password?error=link`.
  - Reuse `session.ts`, extending it a little if needed. Do not copy it.
  - **Rejected:** accepting any signed-in session. That would quietly add a "change password
    without the old one" page for every signed-in browser, which is not in scope.
- **D9. After saving,** the page shows a short confirmation and a primary link "Continue" to
  `/businesses` (`/en/businesses`). The person stays signed in with the recovery session.
  - **Rejected:** redirecting at once. The person would get no confirmation that the password
    changed.
- **D10. Forms.** Two small client forms, `ForgotPasswordForm` and `ResetPasswordForm`.
  - They reuse `AuthCard`, `SubmitButton`, `Input` and `Label`, and T028/T031's pattern:
    - error regions always present (`role="alert"`);
    - fields disabled while pending;
    - focus back on the field after an error;
    - `noValidate` with server checks;
    - a hidden `locale`.
  - They reuse `MIN_PASSWORD_LENGTH` and `MAX_PASSWORD_BYTES`.
  - `AuthForm` (sign-in and sign-up) keeps its behaviour. Extracting a shared piece is fine only
    if its tests pass unchanged.

### In scope

- **Part A:**
  - the `/forgot-password` page and form;
  - `requestPasswordResetAction`, with D2 to D6;
  - the flow-id flag (D3);
  - `auth.additional_redirect_urls` in `supabase/config.jsonc`;
  - a config test;
  - the messages for part A;
  - the `apps/web/README.md` "try it" lines, including Mailpit;
  - the restart-window script in this file.
- **Part B:**
  - the route handler `/auth/recovery` (D7);
  - the `/reset-password` page and form;
  - `updatePasswordAction` (D8, D9);
  - the "Forgot your password?" link on the sign-in page;
  - the messages for part B.
- Optional: one new `docs/references/supabase-auth-recovery.md` with the confirmed facts (F3–F11).

### Out of scope

- Hebrew or custom auth emails, a template file, real SMTP, and links that work on another
  device. Proposed Phase 4 row (Q1).
- Changing the password while signed in (without a recovery link), and "sign out everywhere"
  buttons.
- Captcha. Per-client limits and forwarding the client IP (T065).
- Changes to sign-up's leftover verifier cookies on the sign-up path itself. D7 cleans them only
  when the person goes through recovery.
- Any change to the proxy, `packages/ui`, the API, migrations, or `tests/e2e`. An e2e recovery
  journey is a proposed follow-up after T013.
- MFA, email change, magic links.

### Acceptance criteria

**Layers.**
- **Unit / component:** vitest in `apps/web`, in the existing style. `@supabase/ssr` is mocked
  through `src/auth/test-support.ts`: add stubs for `resetPasswordForEmail`,
  `exchangeCodeForSession` and `updateUser`. `next/headers` is mocked.
- **Real library:** the real `@supabase/ssr` and auth-js with only `fetch` stubbed, as in
  `src/auth/real-library.test.ts`.
- **Real stack:**
  - the shared stack;
  - the API on `127.0.0.1:8029`;
  - `next start` on `127.0.0.1:3029` with `API_BASE_URL=http://127.0.0.1:8029`;
  - Mailpit at `127.0.0.1:54324`;
  - curl with cookie jars, or a browser (the pane or headless Chrome), saying which.

**Part A — asking for a link**

- **A1. The page.**
  - Component, `he` and `en`: `/forgot-password` renders inside `AuthCard` with:
    - the title and the intro;
    - an email field with a visible label (`type="email"`, `autocomplete="email"`, `dir="ltr"`);
    - the submit button;
    - the "Back to sign in" link to `/sign-in` (`/en/sign-in`).
  - The page has `dir="rtl"` in `he` and `dir="ltr"` in `en`.
  - With `?next=//evil.example` in the URL, no link or hidden field carries a `next`.
  - Real stack: both URLs answer 200.
- **A2. The request goes out, with the flow id.**
  - Unit: a valid email calls `resetPasswordForEmail` once, with the trimmed email and
    `{ redirectTo: "<origin>/auth/recovery" }` (`he`) or `"<origin>/en/auth/recovery"` (`en`).
    `<origin>` is the request's `Origin`. The state is "sent", with the email. There is no
    redirect.
  - Real library: the POST to `/recover` has the email and a `code_challenge`. Its `redirect_to`
    query equals `<origin>/en/auth/recovery?sb_flow_id=<id>`, where `<id>` is the one in the
    `sb-127-auth-token-flow-<id>-code-verifier` cookie the same call wrote.
  - Real stack: for a test user, one email arrives in Mailpit within 5 s. Its link is
    `http://127.0.0.1:54321/auth/v1/verify?token=pkce_<token>&type=recovery&redirect_to=…`, and
    the decoded `redirect_to` is `http://127.0.0.1:3029/en/auth/recovery?sb_flow_id=<id>`.
    Evidence keeps the decoded URL with the token masked, and the email's subject and text.
- **A3. The same answer, whether or not the account exists.**
  - Real library: these cases each return the identical state (`{ email, sent }`):
    1. 200 for a known email;
    2. 200 for an unknown one;
    3. 429 `over_email_send_rate_limit`;
    4. 500 `unexpected_failure`;
    5. an `AuthTimeoutError` after the request left;
    6. a 400 with an unknown code.
  - Each case writes the same cookie names with the same attributes: the three verifier cookies,
    `HttpOnly`, `SameSite=Lax`, `Path=/`, none with `Max-Age=0`. Test this with no flow and with
    two flows already pending in the jar.
  - Cases 3 to 6 log one line with name, code and status.
  - Real stack:
    - the page shows the same text for the test user's email and for
      `t029-<run>-nobody@example.com`;
    - the two action responses list the same `Set-Cookie` names and attributes;
    - Mailpit has an email only for the first;
    - two requests for the known email less than 1 s apart both show the sent answer. Record the
      second one's log line (`over_email_send_rate_limit`).
- **A4. The same time.**
  - Unit (fake timers):
    - every case in A3, and the `AuthRetryableFetchError` and `over_request_rate_limit` cases in
      A5, resolve no sooner than the floor (1500 ms) after the action started;
    - the no-call cases in A5 resolve at once.
  - Real stack: 10 requests each for the known and the unknown email. Record the times (min,
    median, max). Every one is at least 1.5 s, and the two medians differ by less than 100 ms.
    Also record Auth's own `/recover` time for each kind: 3 direct curl calls each, no key needed
    (F6). That shows why the floor is needed.
- **A5. The answers that do not depend on the account.** Unit. "0 calls" means the
  `resetPasswordForEmail` stub was not called.

  | Input | Result |
  |---|---|
  | Empty email; malformed (`a`, `a@`, `@b`, two `@`); 255 characters; a `File` in place of the email | `emailRequired` or `emailInvalid` under the field, 0 calls |
  | No Supabase config; `x-aibos-auth-down: 1`; no `Origin`; `Origin: null`; an `Origin` with a path | `resetUnavailable`, 0 calls |
  | `AuthRetryableFetchError` (fetch failed, 502, 503, 504) | `resetUnavailable` |
  | `over_request_rate_limit` | `rateLimited` |
  | `validation_failed`, `email_address_invalid` | `emailInvalid` |

  - After any error the email stays in the field, and focus returns to it (component).
  - Real stack: a web started with `SUPABASE_URL=http://127.0.0.1:1` shows `resetUnavailable` in
    under 5 s.
- **A6. Another origin or host.** Real stack, each with the action's real `Next-Action` id:
  - Posted with `Origin: http://evil.example` and the page's `Host`: Next refuses it, and no email
    arrives.
  - Posted with both `Host` and `Origin` set to `evil.example`: either Next refuses it, or the
    email's `redirect_to` is the site URL `http://127.0.0.1:3000` (Auth's fallback, F7), never
    `evil.example`. Record which.
- **A7. Logs.** Unit, with a captured console: no log line from either action, or from the route
  handler, contains:
  - the email;
  - the password;
  - the token, the code or the flow id;
  - a cookie value.
- **A8. The service-role key is never used.**
  - `grep -rn "SUPABASE_SECRET_KEY\|SERVICE_ROLE\|sb_secret" apps/web/src` prints nothing outside
    test files.
  - The actions use the existing publishable-key client.
- **A9. Config, checked before the restart.**
  - `auth.additional_redirect_urls` in `supabase/config.jsonc` is
    `["http://127.0.0.1:*/**", "http://localhost:*/**"]`, with a comment:
    - 127.0.0.1 already passes Auth's loopback rule (F7), and the entry is explicit on purpose;
    - `localhost` needs the entry;
    - the query (`sb_flow_id`) is part of the match, hence `/**`;
    - T029 made the change.
  - `site_url` is unchanged.
  - A vitest test reads the file, as `password-rules.test.ts` does: the list equals those two
    entries, and no `https://` entry remains.
  - `make status` exits 0 (the CLI parses the edited config; read-only).
  - **"Before" evidence:** a request made from `http://localhost:3029/en/forgot-password` today
    sends an email whose `redirect_to` is `http://127.0.0.1:3000`, the site URL. That is the bug
    the restart fixes.
- **A10. Restart window** (run by the verifier or the orchestrator after the orchestrator
  restarts the stack, before merge). The builder writes the exact commands in the Build log so
  the window takes under 5 minutes:
  - **W1.** `docker exec supabase_auth_ai_recepcionist printenv GOTRUE_URI_ALLOW_LIST` prints both
    entries.
  - **W2.** A request from `http://localhost:3029/en/forgot-password` sends an email whose decoded
    `redirect_to` starts with `http://localhost:3029/en/auth/recovery?sb_flow_id=`. If the
    `localhost:*` glob does not match, the fallback entry is `http://localhost:3000/**`; then
    record it and use port 3000 only if it is free.
    - With part B merged or on the branch, following that link in the same jar ends on the reset
      page.
  - **W3.** A2's real-stack check passes again on `127.0.0.1` (regression).
  - **W4.** `make status` shows every service ok.

**Part B — using the link**

- **B1. The callback succeeds.**
  - `GET /auth/recovery?code=<code>&sb_flow_id=<id>` (and `/en/…`), in a jar holding that flow's
    verifier:
    - calls `exchangeCodeForSession(code, { flowId: id })` once;
    - answers 307 to `/reset-password` (`/en/reset-password`);
    - sets the session cookie (`HttpOnly`, `SameSite=Lax`, `Path=/`);
    - deletes (`Max-Age=0`) every `sb-…-code-verifier` cookie in the request (D7), including
      three sign-up leftovers planted in the jar.
  - Tested in unit, in real library (stubbed `POST /token?grant_type=pkce`), and on the real
    stack by following the Mailpit link in the jar that asked for it.
- **B2. The callback fails safely.**
  - These answer 307 to `/forgot-password?error=link` (`/en/…`), with no session cookie:

    | Case | Calls Auth |
    |---|---|
    | No `code`, including Auth's own error redirect (`?error=access_denied&error_code=otp_expired&…`) | no |
    | No `sb_flow_id`, or an invalid one | no |
    | A flow id whose verifier cookie is not in the jar (another browser) | no (F4) |
    | Auth 4xx on the exchange: `flow_state_not_found`, `bad_code_verifier`, `flow_state_expired`, an unknown code | yes |

  - These answer 307 to `/forgot-password?error=unavailable`: an outage (`AuthRetryableFetchError`,
    5xx, `AuthTimeoutError`, `x-aibos-auth-down: 1`, no config) and a 429.
  - `next=//evil.example`, `next=/.//evil.example`, `next=https://evil.example` and
    `redirect_to=…` on the callback do not change its `Location`.
  - Unit and real library for the table.
  - Real stack:
    - the same link opened a second time gives `error=link`;
    - a link opened in a second jar gives `error=link`. Record that the first jar's later attempt
      also fails (the link is used up);
    - an older link, after a newer request, gives `error=link`.
- **B3. The forgot page's notices.**
  - Component, `he` and `en`: `?error=link` shows `ForgotPassword.linkInvalid` above the form.
  - `?error=unavailable` shows `AuthErrors.resetUnavailable`.
  - Any other value, or a repeated parameter, shows no notice.
  - The form stays usable in every case.
- **B4. Only a fresh recovery session gets the form (D8).**
  - Unit, page and action: each of these redirects to `/forgot-password?error=link`, and
    `updateUser` is called 0 times:
    - no session;
    - a password session (`amr` method `password`);
    - a recovery session 3601 s old;
    - `amr` given as a list of strings;
    - an HS256 token.
  - A recovery session 10 s old gets the form.
  - Auth unavailable gives the error state (`AuthUnavailableError`), not a redirect.
  - Real stack:
    - the builder first confirms F10 and records the `amr` array only;
    - a jar signed in normally gets a 307 on `GET /reset-password`;
    - the action posted with that jar leaves the password unchanged: the old password still
      signs in.
- **B5. The form.** Component, `he` and `en`:
  - the title;
  - "For `<email>`", with the email from the verified claims, in `<bdi dir="ltr">`;
  - a "New password" field with a visible label (`type="password"`,
    `autocomplete="new-password"`, `minLength="8"`, `dir="ltr"`);
  - the hint `SignUp.passwordHint` naming 8, in the field's `aria-describedby`;
  - the submit button.
- **B6. Saving works.**
  - Unit: a valid password calls `updateUser({ password })` once, with the password untrimmed.
    The state becomes "done", and the page shows `ResetPassword.done` and a "Continue" link to
    `/businesses` (`/en/businesses`).
  - Real stack, after the full flow:
    - signing in with the new password lands on `/businesses`;
    - the old password gives `invalidCredentials`.
  - A second jar signed in as the same user before the reset can no longer refresh its session
    (a refresh-token grant gets a 4xx; record the code). This is Auth's F9, recorded. If it still
    refreshes, stop and report it to the orchestrator: the fix would be
    `signOut({ scope: "others" })`.
- **B7. Saving fails safely.** Unit. "0 calls" means the `updateUser` stub was not called.

  | Case | Result |
  |---|---|
  | Empty | `passwordRequired`, 0 calls |
  | 7 characters | `weakPassword` naming 8, 0 calls. `" 1234567"` is 8 characters and calls it |
  | Over 72 bytes | `passwordTooLong`, 0 calls |
  | `same_password` | `samePassword` |
  | `weak_password` | `weakPassword` |
  | `over_request_rate_limit`, any 429 | `rateLimited` |
  | `AuthRetryableFetchError`, 5xx, timeout | `resetUnavailable` |
  | `session_not_found`, 401, 403 `bad_jwt` | redirect to `/forgot-password?error=link` |
  | `reauthentication_needed`, an unknown code, a thrown `Error` | `resetGeneric`, one log line |

  - The password is never returned.
  - Focus returns to the password field.
  - Real stack: reusing the current password shows `samePassword`, and 7 characters shows the
    message naming 8.
- **B8. Wrong user.** Real stack:
  - In a jar signed in as user A, ask for and open user B's link.
  - The reset page shows B's email.
  - Saving changes B's password only: A still signs in with A's old password.
- **B9. The way in.**
  - Component, `he` and `en`: the sign-in page has a "Forgot your password?" link to
    `/forgot-password` (`/en/forgot-password`). It carries no `next`, even when sign-in has a
    safe non-default `next`.
  - Real stack: clicking it reaches the page in the same locale.

**Both parts**

- **C1. Screens (`ui`).**
  - No design exists for these screens (`docs/design/README.md`, "Screens not drawn yet"). Build
    them in the sign-in style, and the owner reviews the look.
  - Screenshots in `tasks/evidence/T029/`, at 390 and 1280 px, in `he` and `en`:
    - **A:** empty; field error; sent; unavailable.
    - **B:** the forgot page with the `link` notice; the reset form empty with the hint;
      `weakPassword`; `samePassword`; done.
  - Also:
    - pending, if it can be caught;
    - the sign-in page with the new link, in `he` at both widths.
  - Tab order:
    - forgot: email, submit, the sign-in link;
    - reset: password, submit;
    - each with a visible focus ring.
  - Emails and passwords read left-to-right inside Hebrew.
  - The sent and done messages are in a live region.
  - `design-rules.test.ts` and `physical-classes.test.ts` pass.
- **C2. Copy.**
  - Every new key in the table below is in both catalogues (`messages.test.ts` passes).
  - Add the T029 keys to a pinned list in `messages.test.ts`, as T028's are.
  - No hard-coded user-facing string.
  - The Hebrew is marked pending the owner until the Owner approval line below is filled in.
- **C3. `make verify` passes.** Output pasted in the Build log. Any `SKIP` is named.
- **C4. Ownership.** `git diff --stat origin/main...HEAD` lists only:
  - `apps/web/`;
  - `supabase/config.jsonc` (part A only);
  - `tasks/T029-password-recovery.md`;
  - `tasks/evidence/T029/`;
  - optionally the new `docs/references/supabase-auth-recovery.md`.
- **C5. Clean up.**
  - `select count(*) from auth.users where email like 't029-%'` gives `0`.
  - `GET /api/v1/search?query=to:"t029-"` gives 0 messages.

### New i18n keys (draft, the owner approves the Hebrew)

Reused, unchanged: `SignIn.email`, `SignUp.passwordHint`, and these `AuthErrors` keys:
`emailRequired`, `emailInvalid`, `passwordRequired`, `weakPassword`, `passwordTooLong` and
`rateLimited`.

`<email>` is a rich-text tag, rendered as `<bdi dir="ltr">`; `<link>` renders as the link.

| Part | Key | he (draft) | en (draft) |
|---|---|---|---|
| A | `ForgotPassword.pageTitle` | איפוס סיסמה – AI Business OS | Reset password – AI Business OS |
| A | `ForgotPassword.title` | איפוס סיסמה | Reset your password |
| A | `ForgotPassword.intro` | הזינו את האימייל של החשבון, ונשלח אליו קישור לבחירת סיסמה חדשה. | Enter your account's email and we'll send it a link to choose a new password. |
| A | `ForgotPassword.submit` | שליחת קישור | Send link |
| A | `ForgotPassword.submitting` | שולחים… | Sending… |
| A | `ForgotPassword.sent` | אם קיים חשבון עם האימייל <email>{email}</email>, שלחנו אליו קישור לאיפוס הסיסמה. פתחו את הקישור בדפדפן הזה. | If there is an account for <email>{email}</email>, we've sent it a link to reset the password. Open the link in this browser. |
| A | `ForgotPassword.sentHelp` | לא הגיע אימייל? בדקו בתיקיית הספאם, או נסו שוב בעוד כמה דקות. | No email? Check your spam folder, or try again in a few minutes. |
| A | `ForgotPassword.backToSignIn` | <link>חזרה להתחברות</link> | <link>Back to sign in</link> |
| A | `AuthErrors.resetUnavailable` | איפוס הסיסמה לא זמין כרגע. נסו שוב בעוד רגע. | Password reset is unavailable right now. Try again in a moment. |
| B | `SignIn.forgotPassword` | שכחתם את הסיסמה? | Forgot your password? |
| B | `ForgotPassword.linkInvalid` | הקישור הזה כבר לא תקף. ייתכן שפג תוקפו, שכבר השתמשו בו או שנפתח בדפדפן אחר. בקשו קישור חדש. | This link no longer works. It may have expired, been used already, or been opened in a different browser. Request a new one. |
| B | `ResetPassword.pageTitle` | סיסמה חדשה – AI Business OS | New password – AI Business OS |
| B | `ResetPassword.title` | בחירת סיסמה חדשה | Choose a new password |
| B | `ResetPassword.forAccount` | לחשבון <email>{email}</email> | For <email>{email}</email> |
| B | `ResetPassword.newPassword` | סיסמה חדשה | New password |
| B | `ResetPassword.submit` | שמירת הסיסמה | Save password |
| B | `ResetPassword.submitting` | שומרים… | Saving… |
| B | `ResetPassword.done` | הסיסמה עודכנה. | Your password has been changed. |
| B | `ResetPassword.continue` | המשך | Continue |
| B | `AuthErrors.samePassword` | הסיסמה החדשה צריכה להיות שונה מהקודמת. | Your new password must be different from the old one. |
| B | `AuthErrors.resetGeneric` | לא הצלחנו לשמור את הסיסמה. נסו שוב. | We could not save your password. Try again. |

That is 21 keys: 9 in part A and 12 in part B.

### Files likely touched

`apps/web` is one owner at a time. No other task may edit `apps/web` while this one is open.

- **Part A:**
  - `supabase/config.jsonc` (`auth.additional_redirect_urls` and its comment)
  - `apps/web/src/auth/supabase-client.ts` (D3; an optional `fetch` hook for D5)
  - `apps/web/src/auth/recovery-actions.ts` (new, `"use server"`: `requestPasswordResetAction`,
    later `updatePasswordAction`)
  - `apps/web/src/auth/recovery.ts` (new: redirect URL, D4 mapping, the floor, verifier-cookie
    names, later the D8 gate), and its tests
  - `apps/web/src/auth/test-support.ts`, `apps/web/src/auth/real-library.test.ts` (or a new
    `recovery-real-library.test.ts`)
  - `apps/web/src/auth/redirect-urls.test.ts` (new: the config check in A9)
  - `apps/web/src/app/[locale]/forgot-password/page.tsx`, `page.test.tsx` (new)
  - `apps/web/src/components/forgot-password-form.tsx` (new), and its component tests
  - `apps/web/messages/he.json`, `apps/web/messages/en.json`, `apps/web/src/messages.test.ts`
  - `apps/web/README.md`
- **Part B:**
  - `apps/web/src/app/[locale]/auth/recovery/route.ts`, `route.test.ts` (new)
  - `apps/web/src/app/[locale]/reset-password/page.tsx`, `page.test.tsx` (new)
  - `apps/web/src/components/reset-password-form.tsx` (new), and its tests
  - `apps/web/src/auth/session.ts` (only if D8 needs a small extension)
  - `apps/web/src/app/[locale]/sign-in/page.tsx`, `page.test.tsx` (the link)
  - the messages files again
- **Either part:**
  - `tasks/T029-password-recovery.md`, `tasks/evidence/T029/`
  - optional `docs/references/supabase-auth-recovery.md` (new)

### Test plan

- **Unit and component (vitest), most of the evidence:**
  - A1–A5, A7, A8, A9 (the config test), B1–B5, B7, B9, C2.
  - Fake timers for A4.
  - The real library for A2, A3, B1 and B2. The fetch stub answers `/recover` and
    `/token?grant_type=pkce` with the bodies from F5 and F8.
- **"Would it fail?" checks.** Run each once and record it in the Build log. Each must turn a
  named test red:
  - remove the floor (A4);
  - let post-request cookie writes through (A3);
  - map `over_email_send_rate_limit` to `rateLimited` (A3);
  - drop the flow-id flag, or the callback's flow-id requirement (A2, B2);
  - drop the `amr` check (B4);
  - honour `next` on the callback (B2);
  - skip the verifier cleanup (B1);
  - trim the new password (B6).
- **Real stack (builder where possible, then the verifier):** the real-stack parts of A2–A6, A9,
  B1, B2, B4, B6–B9 and C1, on ports 3029 and 8029.
  - Mailpit is read with the API in F11.
  - Plan for the 30-per-5-minutes IP limit.
- **Restart window:** A10, by the verifier or the orchestrator.
- **E2E:** none. T013 owns `tests/e2e`; a recovery journey is a proposed follow-up.
- **Integration, tenant isolation, contract, replay, eval:** none. There is no table, no API
  change and no model call.
  - "Wrong business" does not apply.
  - "Wrong user" is B8, and B4's normal-session case.

### Review panel

One round, all in parallel.

- `reviewer`: the brief is met, the scope is kept (no `next`, no change-password page), the split
  is respected, and the code is simple.
- `security-reviewer`: tagged `security`. It is an auth flow covering:
  - account enumeration (answer, cookies, time);
  - login CSRF and the PKCE flow id;
  - the open redirect guard and Origin/Host trust for `redirectTo`;
  - the recovery-session gate;
  - cookie hygiene;
  - the Auth allow-list config.
- `qa-reviewer`: tagged `security`. Each unhappy path in A3–A6, B2, B4 and B7 needs a test that
  would fail, and the real-library and timer tests must be at the right layer.
- `ux-reviewer`: tagged `ui`. Two new screens and a link with no design, covering:
  - Hebrew RTL and copy;
  - sent and done states and live regions;
  - focus after errors;
  - 390 and 1280 px.

### Risks and invariants at stake

- **Invariant 3: no service-role key on a user path.** The actions use the publishable-key client
  only (A8). Tests clean up with `psql`, never with the secret key from the web.
- **Invariant 14: no hard-coded strings, `he` and `en`** (C2). Auth's built-in email is English
  and outside next-intl. That is accepted only for Phase 0 (Q1).
- **"The web makes no authorization decisions."** D8 is a stricter gate in front of Auth, not
  tenant authorization. Auth still decides whether the password changes. Say so in a code comment.
- **Open redirect (T028's blocker).** There is no `next` in this flow (D2, B2), and `redirectTo`
  is built from the checked `Origin` and a fixed path only.
- **Account enumeration.** The residuals, stated plainly:
  - sign-up says an email is taken (T031);
  - Auth's `/recover` can be called directly and shows the 1 s per-account limit and the SMTP
    time (F6);
  - with a slow real SMTP server, a known email may pass the 1.5 s floor and hit the 3 s timeout;
  - another device's access token works until it expires (F9).

  These go to T065 and the hosting rows.
- **Host header.** A non-browser client can set both `Host` and `Origin`. Auth's allow-list is the
  guard (A6). Hosting must keep `site_url` and the allow-list to our domains, and its proxy must
  set `Host` itself (T065 S4).
- **Same browser only (D1).** Opening the link elsewhere uses it up. The copy says so (Q1).
- **Shared stack.** The config change takes effect only after the orchestrator's restart (A10).
  Part A's criteria before A10 do not depend on it (F7).
- **Shared `apps/web`.** T013 runs in parallel but owns only `tests/e2e` and the files listed in
  Constraints. A change to the sign-in page's markup (B9) may move T013's selectors. Name the
  change in the Outcome draft.

### Read first

- `tasks/T028-identity-web.md`:
  - security finding 1 (the `/.//evil.example` open redirect);
  - Risks;
  - `apps/web/src/auth/next-path.ts`.
- `tasks/T031-sign-up.md`:
  - Facts (the PKCE verifier cookies);
  - criteria 2 and 6;
  - Review S3 and C4;
  - Outcome.
- The code:
  - `apps/web/src/auth/actions.ts`, `supabase-client.ts`, `supabase-server.ts`, `session.ts`,
    `auth-timeout.ts`, `password-rules.ts`, `test-support.ts`, `real-library.test.ts`;
  - `apps/web/src/components/sign-in-form.tsx`, `auth-card.tsx`, `auth-link.tsx`,
    `submit-button.tsx`;
  - `apps/web/src/proxy.ts`.
- `docs/references/supabase-local.md`: F7 (Kong does not check the key on Auth routes), and the
  T031 section.
- `docs/design/README.md`: tokens, "Screens not drawn yet". There is no screen file for these
  pages.
- `docs/process/workflow.md` ("The review panel") and `docs/process/definition_of_done.md`
  (`security`, `ui`).
- Product plan §5.1 (WS-1) and architecture overview §6 (invariants 3 and 14).
- The auth-js source named in F3 and F4, under
  `node_modules/.pnpm/@supabase+auth-js@2.119.2/node_modules/@supabase/auth-js/src/`.

### Open questions

Work can start on the recommended answers once the owner approves the brief. Only Q4 can hold up
the merge, and only for the copy.

1. **Same browser, English email, for now.** With D1 the link works only in the browser that asked
   for it, and the email is Auth's built-in English one.
   - *Recommended:* accept both for Phase 0 (local, Mailpit). Add a Phase 4 row: Hebrew auth
     emails with real SMTP, and a recovery link that works on any device (a `token_hash`
     template plus a confirm step).
2. **The neutral answer, including rate limits (D4–D6).** The account-level limit (1 s between
   recovery emails for one account) is hidden behind the sent answer. The IP limit shows "too
   many attempts". Every answer that reached Auth takes at least 1.5 s.
   - *Recommended:* yes. Note that sign-up already says whether an email is taken (T031), so this
     is defence in depth.
3. **Recovery only, no "change password" page (D8).** Only a recovery link opened in the last hour
   leads to the new-password form. A signed-in owner cannot change their password without the old
   one, and there is no change-password screen.
   - *Recommended:* yes. A change-password screen would be a separate row if wanted.
4. **Hebrew copy.** Approve or edit the 21 drafts above.

### Proposed follow-ups (draft for the Outcome)

- **New row, part B** (if the orchestrator splits): "Password recovery part 2 (WS-1), split from
  T029: callback route handler `/auth/recovery` (PKCE exchange with `sb_flow_id`, verifier-cookie
  cleanup), set-new-password page and action (recovery-session gate on `amr`, 8-character minimum,
  `same_password`), 'Forgot your password?' link on sign-in. Criteria B1–B9, C1–C5 and part B
  keys in `tasks/T029-password-recovery.md`; the Hebrew copy goes to the owner. Tags `security`
  `ui`. Depends on T029. Touches `apps/web`."
- **Phase 4 row:** "Auth emails in Hebrew through real SMTP (recovery first), and a recovery link
  that works on any device: a `token_hash` template with a confirm step against login CSRF. Revisit
  the 1.5 s floor against the real SMTP time" (Q1).
- **To T065 (add to its row):**
  - `/recover` shares the web's one IP bucket;
  - `Host`/`Origin` trust for `redirectTo` at hosting;
  - Auth's `/recover` is reachable directly, with the per-account limit and timing visible there.
- **After T013:** an e2e recovery journey through Mailpit (sign up, forgot, link, new password,
  sign in).
- **For the orchestrator at merge** (files this task may not edit):
  - the index line in `docs/references/README.md` for `supabase-auth-recovery.md`, if the builder
    adds it;
  - any line for `docs/references/supabase-local.md`: Auth's loopback redirect rule (F7), and
    the `email_sent` quota not applying while confirmations are off;
  - the `HANDOFF.md` line.

### Owner approval

Needed: yes, for the `security` tag, open questions 1 to 3 and the Hebrew in Q4. · Given on:
2026-12-02. The owner typed "Approve all" in the orchestrator session ("Phase 0 original tasks"),
relayed to this session. It covers the scope, Q1–Q3 as recommended and all 21 keys as written
(part A and part B).

**Orchestrator decision (2026-12-02): split.** This row (T029) is **part A only**: criteria A1–A10
and C1–C5 as they apply to part A, and the 9 part A keys. Part B (B1–B9, the callback, the reset
page, the sign-in link, the 12 part B keys, already owner-approved) becomes **T092**, which depends
on T029 and needs no restart. The builder must not build part B in this branch.

---

## Build log — written by `builder`

### What was built

Part A only (the brief's split; part B is T092). Branch `task/T029-password-recovery`.

- `supabase/config.jsonc`: `auth.additional_redirect_urls` is now `["http://localhost:3000/**"]` (after the fix pass; the first build had two wildcard entries, see "Fix pass") with a comment (was the wrong-scheme `https://127.0.0.1:3000`). `site_url` unchanged.
- `apps/web/src/auth/supabase-client.ts`: the shared client sets `auth.experimental.appendPkceFlowIdToRedirects: true` (D3) and takes optional fetch hooks (`onRequest`, `onTimeout`).
- `apps/web/src/auth/supabase-server.ts`: `createRecoveryClient()` (D5): drops cookie writes made after the request to Auth left, and reports a deadline timeout. The cookie methods moved into one `cookieMethods` helper.
- `apps/web/src/auth/recovery.ts` (new): `RESET_FLOOR_MS` (1500), `requestOrigin`, `recoveryRedirectUrl` (next-intl `getPathname`), `answerFor` (the D4 table), `waitUntil`, the state type.
- `apps/web/src/auth/recovery-actions.ts` (new, `"use server"`): `requestPasswordResetAction`.
- `apps/web/src/auth/form-input.ts` (new): `checkEmail` and `localeOf`, moved out of `actions.ts` so both actions share them (`actions.ts` behaves as before; its tests pass unchanged).
- `apps/web/src/components/forgot-password-form.tsx`, `apps/web/src/app/[locale]/forgot-password/page.tsx` (new).
- `apps/web/messages/he.json`, `en.json`: the 9 part A keys, exactly as approved. `messages.test.ts` pins them.
- `apps/web/src/auth/test-support.ts`: stubs for `resetPasswordForEmail`, `exchangeCodeForSession`, `updateUser` (the last two for T092).
- `apps/web/README.md`: the "Password recovery, asking for the link" section and "Try it locally" (Mailpit). Prettier re-aligned the existing table columns, so the diff of that table looks larger than the change.
- Tests: `recovery.test.ts`, `recovery-actions.test.ts` (fake timers), `recovery-real-library.test.ts` (real `@supabase/ssr` and auth-js, only `fetch` stubbed), `redirect-urls.test.ts` (A9 config), `forgot-password-form.test.tsx`, `forgot-password/page.test.tsx`.
- Evidence in `tasks/evidence/T029/` (see the table), with `tools/` holding the helpers used for the real-stack runs and the A10 script.

Nothing of part B exists in this branch: no callback route, no reset page, no sign-in link, no part B keys.

### Criteria status (part A and C, as they apply to part A)

| Criterion | Status | Evidence |
|---|---|---|
| A1 page | pass. Component tests he/en (title, intro, labelled email field, submit, back link, no `next`). Real stack: `/forgot-password` and `/en/forgot-password` answer 200, `<html dir>` rtl / ltr, `?next=//evil.example` leaves no `next` in the page | `forgot-password/page.test.tsx`; curl output in this log |
| A2 request and flow id | pass. Unit, real library (redirect_to `<origin>/en/auth/recovery?sb_flow_id=<id>`, the id in the verifier cookie's name), real stack (email within 0 s, decoded redirect_to `http://127.0.0.1:3029/en/auth/recovery?sb_flow_id=<id>`) | `recovery-actions.test.ts`, `recovery-real-library.test.ts`, `a2-real-stack-email.txt` |
| A3 same answer | pass. Seven cases (the six plus `email_address_invalid`, see "Fix pass") x (0 and 2 pending flows, so below 5: auth-js evicts the oldest slot, with a removal, from the fifth pending flow on, independent of the account) in the real library: same state, same cookie names and attributes, never `Max-Age=0`, a log line for cases 3 to 6. Real stack: same text, same `Set-Cookie`, mail only for the known email, two simultaneous requests both "sent" with the second logging `over_email_send_rate_limit` | `real-stack-a3-a5-a6-a9.txt` |
| A4 same time | pass. Unit (fake timers): every call-to-Auth case waits at least 1500 ms, the no-call cases take 0. Real stack, 10 each: known min/median/max 1.507/1.508/1.515 s, unknown 1.508/1.510/1.518 s, medians differ by 2 ms. Auth's own `/recover`: known 58, 16, 16 ms; unknown 7, 3, 3 ms | `a4-timing.txt` |
| A5 account-independent answers | pass (unit table, real-library for the four Auth outcomes, real stack: `SUPABASE_URL=http://127.0.0.1:1` shows `resetUnavailable` in 1.6 s) | `recovery.test.ts`, `recovery-actions.test.ts`, `real-stack-a3-a5-a6-a9.txt` |
| A6 other origin or host | pass. `Origin: http://evil.example` with the page's `Host`: Next refuses, no email (3 before, 3 after). Both `Host` and `Origin` `evil.example`: Next did not refuse; the email's `redirect_to` is the site URL `http://127.0.0.1:3000`, never `evil.example` | `real-stack-a3-a5-a6-a9.txt` |
| A7 logs | pass. Unit and real library: the only line is `[web] password reset request: <name> code=<code> status=<status>`; no email, token, code, flow id, cookie value or origin. No route handler exists in part A | `recovery-actions.test.ts`, `recovery-real-library.test.ts` |
| A8 no service-role key | pass | `a8-service-role-grep.txt` |
| A9 config | pass before the restart (as amended in the fix pass): the list is exactly `["http://localhost:3000/**"]` (the brief wrote two wildcard entries; see "Fix pass"), no `https://`, no glob character before the first `/`, comment present, `site_url` unchanged (test); `make status` exits 0 with `STACK: up` after the edit; "before" evidence: from `localhost:3029` the email's `redirect_to` is `http://127.0.0.1:3000` | `redirect-urls.test.ts`, `real-stack-a3-a5-a6-a9.txt` |
| A10 restart window | NOT RUN (the orchestrator's). Script below | `tools/a10-restart-window.sh` |
| C1 screens | pass for part A: empty, field error (empty and malformed), sent, unavailable, pending, at 390 and 1280 px in `he` and `en` (the sign-in link screenshot is part B). Tab order: language switch, email, submit, sign-in link, each with a 2 px outline. Email reads left to right inside Hebrew (`<bdi dir="ltr">`). Sent text is in a `role="status"` region that is always in the page. `design-rules.test.ts` and `physical-classes.test.ts` pass. The owner reviews the look (no design exists) | `forgot-{he,en}-{390,1280}-{empty,field-error,field-error-invalid,sent,unavailable,pending}.png`, `tab-order.txt`, `forgot-*-1280-focus-ring-on-sign-in-link.png` |
| C2 copy | pass. The 9 keys are in both catalogues exactly as approved; pinned in `messages.test.ts`. No new or changed string | `messages.test.ts` |
| C3 make verify | see below | |
| C4 ownership | see "Ownership" below | |
| C5 clean up | pass (final check below) | |

Facts the brief marked **confirm**: F5 (the hourly quota does not apply: `GOTRUE_MAILER_AUTOCONFIRM=true`, 5 emails for one account arrived; the 1 s account limit gives 429 `over_email_send_rate_limit`) and F8 (the built-in email text) are confirmed in `tasks/evidence/T029/facts-confirmed.txt`. F10 is part B.

### "Would it fail?" checks (each turned the named tests red)

| Change | Red tests | Output |
|---|---|---|
| Remove the floor | `recovery-actions.test.ts` (every "takes the floor" case) | `mutation-1-floor.txt` |
| Let post-request cookie writes through | `recovery-real-library.test.ts` "every case gives one state and one set of cookies" (0 and 2 pending) | `mutation-2-cookies.txt` |
| Map `over_email_send_rate_limit` to `rateLimited` | `recovery.test.ts`, `recovery-actions.test.ts`, `recovery-real-library.test.ts` | `mutation-3-account-limit.txt` |
| Drop the flow id flag | `recovery-actions.test.ts` "makes the client with the flow id flag", `recovery-real-library.test.ts` A2 cases | `mutation-4-flowid.txt` |

The callback, `amr`, `next`, verifier-cleanup and trim checks belong to T092.

### Decisions and deviations from the brief

1. **A 500 is "retryable" in auth-js, so the D4 table needed one more rule.** auth-js 2.119.2 raises every 500, 501, 502, 503, 504 and 520 to 530 as `AuthRetryableFetchError`. A refused connection is the same class (status 0). The brief's table says retryable gives `resetUnavailable` but a 500 gives the sent answer. `answerFor` therefore treats a retryable error with **status 500** as the sent answer and every other retryable status (0, 502, 503, 504) as `resetUnavailable`. The first real-library run caught this (the unit stubs used `AuthApiError` for the 500).
2. **A timeout is also "retryable".** auth-js wraps a fetch that hit our 3 s deadline as `AuthRetryableFetchError` (status 0), so "a timeout after the request left gives the sent answer" cannot be told from a refused connection by the error alone. The client's fetch wrapper notes the `TimeoutError` before auth-js wraps it (`createRecoveryClient`, `timedOut()`). An `AuthTimeoutError` thrown by anything else also gives the sent answer. The real-library test makes `fetch` throw a `TimeoutError`.
3. **The approved `sent` message uses `<email>{email}</email>`.** The tag and the argument have the same name, so a rich-text value cannot be both. The tag's function ignores its content and renders the email itself in `<bdi dir="ltr">`. The message text is unchanged.
4. **`checkEmail` and `localeOf` moved** from `actions.ts` to the new `apps/web/src/auth/form-input.ts` (the `"use server"` file cannot export them). Same code; the existing action tests pass unchanged.
5. **Floor stays at 1500 ms.** The known-email time is 16 to 58 ms against Auth locally, well under the 1000 ms threshold in D6.
6. **No API on 8029.** The forgot page and its action make no API call, so the real-stack runs used only the web (`next start` on 3029, and 3039 for the outage run), Auth and Mailpit.
7. **Test users by SQL** (`tools/mkuser.sh`, `psql -U postgres` in the db container), as the brief allows. All deleted afterwards.
8. **Helpers in `tasks/evidence/T029/tools/`** (`post_forgot.py`, `mailcheck.py`, `mkuser.sh`, `a10-restart-window.sh`). They are inside the owned evidence folder and pass `ruff` (the repo lints every `.py` file). `post_forgot.py` posts the form's own hidden fields as multipart (the no-JavaScript submit), which is how the real action was driven with curl-level control of `Host`, `Origin` and cookie jars.
9. **Focus after "sent".** The field is disabled while the action runs, so after a successful send focus rests on `<body>` (the live region announces the result). The brief asks for focus back only after errors. The UX review may want it on the field.
10. **The Hebrew sent text can break the email across two lines** (the hyphen in an address is a break point inside the `bdi`). Seen in `forgot-he-390-sent.png`. Left as is.
11. **Optional `docs/references/supabase-auth-recovery.md` not added.** The confirmed facts are in `facts-confirmed.txt`; proposed doc lines are in the Outcome draft.

### A10: the restart window (for the orchestrator)

After the orchestrator restarts the stack (`make down && make up`; I did not touch it), from this worktree with Node 24:

```sh
bash tasks/evidence/T029/tools/a10-restart-window.sh
```

Rewritten in the fix pass. It takes under 5 minutes, prints PASS, FAIL or SKIP per check, then `RESULT: N passed, M failed, K skipped`, and exits 0 (all passed), 1 (a check failed) or 2 (it could not run). It always rebuilds the web app and fails loudly if the build fails; starts its own `next start` on `127.0.0.1:$WEB_PORT` (default **3000**, because only `localhost:3000` is allowed now) and kills only that process; aborts with a message if the port is busy, without touching the other server; uses `mktemp` for its files; creates `t029-w<time>-known@example.com` and deletes only users and Mailpit messages with that run's prefix (`t029-w<time>-`), never `DELETE /api/v1/messages`; cleans up through `trap cleanup EXIT INT TERM`. **Port 3000 must be free** (at the time of writing another session's server holds it). Checks:

- **W4** `make status` ends `STACK: up`.
- **W1** `docker exec supabase_auth_ai_recepcionist printenv GOTRUE_URI_ALLOW_LIST` is exactly `http://localhost:3000/**`.
- **W2** a direct call to Auth with `redirect_to=http://localhost:3000/en/auth/recovery?sb_flow_id=…` sends an email whose decoded `redirect_to` starts `http://localhost:3000/en/auth/recovery?sb_flow_id=` (the allow-list entry works).
- **W2-web** (only when `WEB_PORT=3000`) the same through the page: a request with `Host`/`Origin` `http://localhost:3000`. With part B on the branch, follow the link in the same cookie jar to the reset page (T092, not here).
- **W3** the A2 check on `127.0.0.1:$WEB_PORT`: the decoded `redirect_to` is `http://127.0.0.1:$WEB_PORT/en/auth/recovery?sb_flow_id=…` (Auth's loopback rule, no entry needed).
- **W5** a direct call with `redirect_to=http://localhost:1@0xc0000201/x` (userinfo, a hex host that browsers read as a public IPv4): the decoded `redirect_to` in the email must be the `site_url` `http://127.0.0.1:3000`, and must not contain `0xc0000201`. A wildcard in the host or port slot of an allow-list entry would let it through (S-M1).

Before the restart W1 and W2 are expected to FAIL (the stack still has the old entry and Auth falls back to `site_url`); W3, W4 and W5 pass. I ran the script before any restart with `WEB_PORT=3029` because another session holds 3000 (`tasks/evidence/T029/a10-dry-run-before-restart.txt`): **W4 PASS, W1 FAIL (expected), W2 FAIL (expected), W2-web SKIP (needs WEB_PORT=3000), W3 PASS, W5 PASS, `RESULT: 3 passed, 2 failed, 1 skipped`**, and its own cleanup left no user, mail or process. A default run with port 3000 busy aborts with exit 2 (also tried).

### `make verify` output

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
== test ==
================== 1032 passed, 1 skipped in 94.64s (0:01:34) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  50 passed (50)
apps/web test:       Tests  1391 passed (1391)
== secrets-guard ==
== secrets ==
== integration ==
============ 753 passed, 1 skipped, 1 warning in 281.99s (0:04:41) =============
== tenant-isolation ==
======================== 234 passed in 68.45s (0:01:08) ========================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.70s =========================
== build ==
✓ Compiled successfully in 1041ms
  Generating static pages using 7 workers (0/16) ...
  Generating static pages using 7 workers (4/16) 
  Generating static pages using 7 workers (8/16) 
  Generating static pages using 7 workers (12/16) 
✓ Generating static pages using 7 workers (16/16) in 231ms
RESULT: pass
```

No stage printed `SKIP`. The one skipped test in `llm-replay` is the opt-in real-call test (`LLM_RECORD=1`), and the one skipped integration test is the repo's existing one. `make e2e` is not part of `make verify` (T013) and was not run.

### Not done / open questions

- **A10** (restart window) is the orchestrator's: not run. B1 to B9 and the part B keys are T092.
- **Copy:** no new or changed he/en string was needed. The nine approved keys are used as written.
- Not verified: the pending and sent states with a screen reader; the Hebrew visual review is the owner's; a real browser with JavaScript was driven through headless Chrome (CDP), not a physical device.
- The emailed link ends at the site (a 404 or `site_url`) until T092 lands, so nothing in this branch links to `/forgot-password`.

### Fix pass (after the review panel's one round)

Commits: `7427f19` (code, tests, README, config, mutation evidence), `53d1613` (the A10 script and the evidence files), and the commit that adds this section. The review tables are untouched.

| Finding | Fixed in | What changed |
|---|---|---|
| S-M1 (major), R1 | `7427f19`; W5 in `53d1613` | `auth.additional_redirect_urls` is exactly `["http://localhost:3000/**"]`. No wildcard before the path, no `127.0.0.1` entry (Auth's loopback rule accepts it; `site_url` is `127.0.0.1:3000`). The config comment says why: gotrue globs use only `.` and `/` as separators, so a `*` in the host or port slot also matches userinfo. `redirect-urls.test.ts` pins the exact list, fails on any `* ? [ {` before the first `/` after `scheme://`, fails on a `127.0.0.1` entry, and asserts the comment (userinfo, separators, loopback, T029) is there (Q-n4 too). |
| R2, Q-m6, Q-n1, S-n1 | `53d1613` | The A10 script always rebuilds (fails loudly), checks the port first and aborts if busy, kills only its own PID, `trap cleanup EXIT INT TERM`, `mktemp`, and deletes and counts only `t029-$RUN-%`; aborts if the web never answers. W2 now uses `localhost:3000` (a direct call to Auth, so it needs no web on 3000; W2-web runs the page only with `WEB_PORT=3000`). New **W5**. Dry run before any restart: see "A10" above. |
| S-m1 | `7427f19` | `email_address_invalid` now gives the sent answer and is logged with name, code and status; only `validation_failed` maps to `emailInvalid`. Tests flipped (unit, action, real library). |
| Q-m4 | `7427f19` | The "request left" flag (and the timeout note) count only the `POST /recover`. A real-library case with an expired session cookie in the jar (refresh works, and refresh refused) asserts `/recover` still gets the same three verifier cookies as a signed-out browser and that the session cookie is left untouched. See deviation 3 for the root cause. |
| Q-m1, Q-m2 | `7427f19` | The real-library `run()` advances the fake clock in 10 ms steps until the action settles, and every "reached Auth" case asserts `1500 <= took < 1600` (`expectFloor`). A test pins `RESET_FLOOR_MS` at 1500. Proof in `tasks/evidence/T029/mutation-fix-pass.txt`: deleting the `waitUntil` line turns 8 real-library tests red (before, none); a floor of 1000 turns the pin red. |
| Q-m3 | `7427f19` | The log test is a table asserting the exact line for 500 (as `AuthRetryableFetchError` and as `AuthApiError`), a timeout, an unknown code, `over_email_send_rate_limit`, `email_address_invalid` and a thrown `Error`, and that none carries the email, token, code, cookie or origin. |
| Q-m5 | `53d1613` | `tasks/evidence/T029/a1-real-stack.txt`: 200 for both URLs (and with `?next=//evil.example`), `<html dir>` rtl and ltr, no `next` in the page. |
| U1 | `7427f19`; screenshots `53d1613` | The `<bdi>` around the email has `inline-block max-w-full [overflow-wrap:anywhere]`. `forgot-{he,en}-{390,1280}-sent.png` re-shot with `t029-fix-very-long-hyphenated-address-r6@example.com`. See observation below. |
| U2 | `7427f19` | The sent `role="status"` div has `tabIndex={-1}` and a ref, and is focused when `state.sent` turns true. Component test added; the real browser reports `document.activeElement` = `DIV` after "sent" (was `BODY`). See deviation 4. |
| R3 | `7427f19` | The `AuthTimeoutError` branch is commented as defensive. |
| R4 | `7427f19` | The part B stubs (`exchangeCodeForSession`, `updateUser`) are removed from `test-support.ts`. |
| R5 | `7427f19` | README sign-up line: "(Sign-up sends no email and needs no confirmation.)". |
| Q-n2 | `7427f19` | The `File` case asserts `took === 0`. |
| S-n2 | `7427f19` | The A3 claim now says "below 5 pending flows" (README comment, test comment, criteria table). |
| U3, Q-n3, U5 | not changed | As instructed. R6, the security notes and U4 (copy for T092) are recorded in the review and need no change here. |

**Fix pass deviations and notes**

1. **F5 and D4 were wrong about `email_address_invalid`.** The brief grouped it with `validation_failed` as "before the lookup". It is raised by the mail send, after the account is found, so showing it is an enumeration oracle wherever extended address validation is on (S-m1). It now gives the sent answer. Nothing local can produce it (the validation variables are unset), so the real stack could not confirm either way.
2. **The brief's A9, D and F7 wording on the allow-list is superseded.** The brief wrote `["http://127.0.0.1:*/**", "http://localhost:*/**"]`. A `*` in the host or port slot also matches userinfo (`http://localhost:1@0x4a7d2b0e/cb`), so the first build would have accepted a redirect to a host of an attacker's choice, and with it the recovery code (S-M1). The brief section is not rewritten; this is the record. A9's "request from `localhost:3029`" check is replaced by `localhost:3000` (W2, W2-web).
3. **Q-m4: the fix is bigger than the review proposed.** Restricting the flag to `/recover` is in, but a real-library case showed a second problem: with an expired session whose refresh is *refused*, auth-js clears the session and every verifier cookie *after* `resetPasswordForEmail` stored the new one, before `/recover` leaves, so the link would find no verifier (part B would answer "link invalid"). Awaiting `initialize()` first did not change the order. The recovery client therefore does not see the session cookie at all (`hideSession` in `supabase-server.ts`): a reset request needs no session, nothing is refreshed or cleared, and a signed-in session is left exactly as it was. The `/recover`-only flag stays as a defence.
4. **U2 without `focus:outline-none`.** `design-rules.test.ts` allows removing a focus ring in one place only (the error heading focused by script); a second needs a change to that rule, which I did not make. The ring is left to the global `:focus-visible` style: it shows after a keyboard submit, which is when a keyboard user needs to see where focus went, and not after a mouse click. If the owner wants no ring, the rule's exception needs extending (one line in `design-rules.test.ts` and one in this form).
5. **Observation on U1 (for the UX re-check).** With `inline-block`, an address too long for the line moves to its own lines and the comma that follows it can land alone at the start of the next line (", we've sent it a link", `forgot-en-390-sent.png`). The address no longer breaks mid-word except at its hyphens when it must. A shorter address is unaffected. Left as specified.
6. **No new or changed he/en string** in the fix pass.
7. **The shared Supabase stack was not restarted, stopped or `make up`/`make down`'d.** Port 3000 is held by another session's server (pid not mine), which the script's abort path left alone.

**`make verify` output (fix pass)**

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
== imports ==
== test ==
================== 1032 passed, 1 skipped in 83.77s (0:01:23) ==================
packages/api-contracts test:  Test Files  1 passed (1)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:  Test Files  5 passed (5)
packages/ui test:       Tests  110 passed (110)
apps/web test:  Test Files  50 passed (50)
apps/web test:       Tests  1405 passed (1405)
== secrets-guard ==
== secrets ==
== integration ==
============ 753 passed, 1 skipped, 1 warning in 254.70s (0:04:14) =============
== tenant-isolation ==
============================= 234 passed in 56.96s =============================
== contract-check ==
== llm-replay ==
SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
======================== 34 passed, 1 skipped in 0.22s =========================
== build ==
RESULT: pass
```

No stage printed `SKIP`. The one skipped `llm-replay` test is the opt-in real-call test (`LLM_RECORD=1`). `make e2e` is not part of the gate and was not run.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

Panel: `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`, all on head `271c6e3`,
in parallel, one round. The panel agents returned their findings by message (so four agents did
not write this file at once); the orchestrating task session recorded them here verbatim in
substance.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor (security) | `supabase/config.jsonc:207`, `redirect-urls.test.ts:17` | The `*` in the port slot also matches userinfo (`.` and `/` are the only glob separators), so a non-loopback host passes. The `127.0.0.1` entry adds nothing (Auth's loopback rule already accepts it). Same issue as S-M1. | `http://localhost:1@2130706433/x` matches the glob | fixed in 7427f19 (checked: list is `["http://localhost:3000/**"]`, guard test) |
| R2 | minor | `tasks/evidence/T029/tools/a10-restart-window.sh:24` | Builds only when `apps/web/.next` is missing, so the window would test a stale build | `.next` exists from `make verify` | fixed in 53d1613 |
| R3 | nit | `apps/web/src/auth/recovery.ts:58` | `AuthTimeoutError` branch cannot be reached in this path | — | fixed in 7427f19 |
| R4 | nit | `apps/web/src/auth/test-support.ts:20-21,33-34,51-52` | `exchangeCodeForSession`/`updateUser` stubs are part B scaffolding | — | fixed in 7427f19 |
| R5 | nit | `apps/web/README.md:168` | Sign-up text says local Auth sends no email; contradicts the new recovery section | — | fixed in 7427f19 |
| R6 | note | `apps/web/src/auth/recovery.ts:64-71` | A status-0 retryable error that is not our timeout (connection reset mid-SMTP, known email only) maps to `resetUnavailable`: an exotic enumeration residual, as D4 is written. Record with the residuals for T065 / Phase 4 | — | no change |

Verdict: ready for verification once R1 is settled before the restart window.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S-M1 | **major** | `supabase/config.jsonc:207`, `redirect-urls.test.ts:17` | gotrue compiles entries with `glob.MustCompile(uri, '.', '/')`; `*` matches `:` and `@`. `http://localhost:1@0x4a7d2b0e/cb` passes `IsRedirectURLValid` (hex host is not all digits, not an IP literal) and browsers resolve it to a public IPv4. Attack: direct `POST /auth/v1/recover` (no key, F6) with the victim's email, the attacker's `code_challenge` and that `redirect_to`; the victim's genuine link sends `code=` to the attacker, who exchanges it → account takeover. Local only today (Kong on loopback), but the pattern is what hosting would copy. The web path cannot produce it (`requestOrigin` refuses userinfo) | W5 in the restart window (below) | fixed in 7427f19, W5 in 53d1613 (checked: no wildcard before the path, no 127.0.0.1 entry, metacharacter guard test; W5 passes on the running stack, the live proof after the restart is A10) |
| S-m1 | minor | `apps/web/src/auth/recovery.ts:61`; tests `recovery.test.ts:44`, `recovery-actions.test.ts:202-206` | `email_address_invalid` comes only from `sendEmail` (after the user lookup, known users only; `mail.go:921-928`), so mapping it to `emailInvalid` is an enumeration oracle wherever extended email validation is on. F5/D4 are wrong on this point | not reachable locally (validation vars unset) | fixed in 7427f19 (checked: only `validation_failed` → `emailInvalid`) |
| S-n1 | nit | `a10-restart-window.sh:48,50` | Deletes and counts every `t029-%` user; use `t029-$RUN-%` and a temp dir it owns | — | fixed in 53d1613 |
| S-n2 | nit | A3 claim | "never `Max-Age=0`" holds only below 5 pending flows (auth-js evicts the oldest slot before the request leaves); account-independent, so wording only | — | fixed in 7427f19 |
| S-notes | note | — | (1) no per-client rate limit; the web is one IP to Auth (T065); (2) Next trusts `Host`/`X-Forwarded-Host` matching `Origin`, so Auth's allow-list is the only guard on `redirectTo`; hosting proxy must overwrite them (T065 S4); (3) Auth's built-in loopback rule is upstream; (4) verifier cookies lack `Secure` (hosting); (5) mapping 502/503/504 to unavailable is sound only while our 3 s deadline fires first: a line for the Phase 4 SMTP row | — | no change |

Verdict: changes needed (S-M1).

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q-m1 | minor | `recovery-real-library.test.ts` `run()` (~66-76) | Real-library timing asserts are tautological: the fake clock jumps 10 s before the floor timer is registered (`took` = 10000 in 45 of 46 runs) | deleting the `waitUntil` line leaves all 13 real-library tests green | fixed in 7427f19 (mutation proof `mutation-fix-pass.txt`) |
| Q-m2 | minor | `recovery-actions.test.ts` | No test pins the floor value; `RESET_FLOOR_MS = 1000` survives | mutation survives | fixed in 7427f19 |
| Q-m3 | minor | `recovery-actions.test.ts` log test | Log content asserted only for `over_email_send_rate_limit`; the 500, timeout and unknown-code lines only counted | — | fixed in 7427f19 |
| Q-m4 | minor | `createRecoveryClient` / `noteCalls` | With an expired session cookie, auth-js refreshes (`POST /token`) before `/recover`; `requestLeft` flips on that call, so the index and legacy verifier cookies are dropped and the part B link would likely fail | scratch real-library test with an expired `sb-127-auth-token` | fixed in 7427f19 (checked: the recovery client hides the session cookie; `requestLeft`/`timedOut` count only `/recover`) |
| Q-m5 | minor | Build log, A1 | A1 real-stack curl output claimed but not recorded | no file in `tasks/evidence/T029/` | fixed in 53d1613 (`a1-real-stack.txt`) |
| Q-m6 | minor | `a10-restart-window.sh` | Deletes `t029-%` (not its own run); never checks port 3029 is free and `pkill -f` could kill another server; reuses a stale build; build output to `/dev/null`, no failure on a failed build or start; no `trap` cleanup | — | fixed in 53d1613 |
| Q-n1 | nit | `a10-restart-window.sh` | Fixed `/tmp/t029-*` file names; use `mktemp` | — | fixed in 53d1613 |
| Q-n2 | nit | `recovery-actions.test.ts` | `File`-instead-of-email case does not assert `took === 0` | — | fixed in 7427f19 |
| Q-n3 | nit | — | `TimeoutError` classification tested only with a fabricated `DOMException` (real Node 24 behaviour confirmed by the reviewer) | — | not fixed (nit, skipped: real Node 24 behaviour confirmed by the reviewer) |
| Q-n4 | nit | `redirect-urls.test.ts` | A9 "config has a comment" verified by eye only | — | fixed in 7427f19 |

Verdict: ready, with minor and nit fixes.

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | `apps/web/src/components/forgot-password-form.tsx:97` | The email in the sent message breaks mid-address at `-` and `.` (he and en) | `forgot-en-390-sent.png`, `forgot-he-1280-sent.png` | fixed in 7427f19, screenshots 53d1613 (side effect: a trailing comma can start the next line; accepted) |
| U2 | minor | `forgot-password-form.tsx:84-90,94` | After "sent", focus falls to `<body>` (the field was disabled while pending; refocus only on error) | `document.activeElement` is `BODY` | fixed in 7427f19, without `focus:outline-none` (`design-rules.test.ts` allows one focus-ring removal; the global ring shows only on keyboard focus; accepted) |
| U3 | nit | form, sent state | No visual cue beyond the text that the link is on its way (intro, filled field and active button remain) | — | not fixed (nit, deferred: visual cue for the sent state, a T092 / design follow-up) |
| U4 | note | copy, part B | On a phone the link is often opened in another browser (mail app's in-app browser); T092's `linkInvalid` notice should say so plainly. Proposed he: "הקישור לא נפתח באותו דפדפן. בקשו קישור חדש ופתחו אותו בדפדפן שבו ביקשתם אותו." en: "The link was not opened in the same browser. Request a new link and open it in the browser where you asked for it." (for T092; the approved `linkInvalid` already names "a different browser") | — | to T092 |
| U5 | nit | `auth-link.tsx` | `mx-1` on the back link; same as sign-in/sign-up | — | no change |

Verdict: changes needed (minors only).

Fix pass checked by the task session against each blocker, major and minor (diff `78f12ac..439932f`): every one is addressed. No blocker or major is disputed.

---

## Verification — written by `verifier`

Verifier run on head `b79d80e`, part A only (part B is T092). I ran my own `next start` on 127.0.0.1:3049
(and 3059 with `SUPABASE_URL=http://127.0.0.1:1`, 3069 for the A10 dry run), all stopped afterwards. The shared stack
was not restarted. Users `t029-v1-*`, deleted. Evidence files are `tasks/evidence/T029/verify-*`; the full real-stack
transcript is `verify-real-stack.txt`. Values (tokens, codes, flow ids, cookie values) are masked. I did not trust the
builder's `post_forgot.py` "answer" flag (loose substring match); the text below was read from the `role="status"` region.

**`make verify` on this head: `RESULT: pass`** (`verify-make-verify.txt`). Stages: doctor, lint, typecheck, imports, test
(1032 passed, 1 skipped; web 1405 passed), secrets-guard, secrets, integration (753 passed, 1 skipped), tenant-isolation
(234 passed), contract-check, llm-replay (34 passed, 1 skipped: opt-in `LLM_RECORD=1`), build. No stage printed `SKIP`.

| Criterion | Result | What I ran and saw |
|---|---|---|
| A1 page | pass | `/forgot-password` 200 `<html lang=he dir=rtl>`; `/en/forgot-password` 200 `dir=ltr`; with `?next=//evil.example` 200 and no "evil" in the page. Browser: email input `dir=ltr`, labelled; back link to `/sign-in` (`/en/sign-in`) in the tab order. (`verify-real-stack.txt`, `verify-browser-base.json`) |
| A2 request + flow id | pass | Email in Mailpit 0.0 s after the response; subject "Reset your password"; link `http://127.0.0.1:54321/auth/v1/verify?token=pkce_<token>&type=recovery&redirect_to=...`; decoded `redirect_to` = `http://127.0.0.1:3049/en/auth/recovery?sb_flow_id=<id>` |
| A3 same answer | pass | Known vs unknown: identical status-region text (apart from the email), one identical `Set-Cookie` signature in all 20 runs (3 verifier cookies, `HttpOnly`, `SameSite=lax`, `Path=/`, none `Max-Age=0`), mail only for the known one (11 vs 0). Two simultaneous requests for the known email: both "sent", second logged `[web] password reset request: AuthApiError code=over_email_send_rate_limit status=429`. (The first pair did not collide, a second pair 0.3 s apart did.) |
| A4 same time | pass | 10 each, serial: known min/median/max 1.515/1.5195/1.529 s; unknown 1.508/1.5155/1.520 s; medians differ by 4 ms; all >= 1.5 s. Auth direct `/recover` (3 each, no key): known 11.7, 12.1, 15.5 ms; unknown 6.4, 5.5, 5.5 ms |
| A5 account-independent answers | pass (real-stack part) | `SUPABASE_URL=http://127.0.0.1:1`: alert "Password reset is unavailable right now. Try again in a moment." in 1.616 s (he and en in the browser, focus back on the email field). Unit table: covered by `make verify`. Also: 300-char address and `a@b@c.com` answer in 0.004 s with the field message and no call to Auth |
| A6 other origin/host | pass | `Origin: http://evil.example`, page's `Host`: HTTP 500 in 0.008 s (Next refuses), mailbox 22 -> 22. `Host` and `Origin` both `evil.example`: Next did not refuse (200); the email's `redirect_to` is `http://127.0.0.1:3000` (site_url), never `evil.example` |
| A7 logs | pass (unit, in `make verify`); the one line I saw live is name, code, status only | `verify-real-stack.txt` |
| A8 no service-role key | pass | `grep -rn "SUPABASE_SECRET_KEY\|SERVICE_ROLE\|sb_secret" apps/web/src` outside test files: no output (exit 1) |
| A9 config | pass (pre-restart) | `additional_redirect_urls` is exactly `["http://localhost:3000/**"]` with the comment; `site_url` unchanged; `redirect-urls.test.ts` runs in `make verify`; `make status` ends `STACK: up` (A10 W4). "Before": a request from `localhost:3049` gives an email with `redirect_to` = `http://127.0.0.1:3000`, and the running Auth shows `GOTRUE_URI_ALLOW_LIST=https://127.0.0.1:3000` |
| A10 restart window | NOT MINE, pre-restart dry run only | `WEB_PORT=3069 bash tasks/evidence/T029/tools/a10-restart-window.sh`: W4 PASS, W1 FAIL (expected), W2 FAIL (expected), W2-web SKIP, W3 PASS, W5 PASS, `RESULT: 3 passed, 2 failed, 1 skipped`, exit 1; its cleanup left no user, mail or process. Matches the builder's recorded result (`verify-a10-dry-run.txt`). W1, W2, W2-web must still be run after the orchestrator's restart; unverified here |
| C1 screens | pass for part A | Headless Chrome (CDP), he/en x 390/1280: empty, empty-submit error, malformed error, pending, sent, unavailable; screenshots `verify-{he,en}-{390,1280}-*.png`; no horizontal overflow anywhere; `dir` rtl in he, ltr in en. Focus: error -> email input, sent -> the `role="status"` div, pending -> body. Tab order he and en: language switch, email, submit, back link, each with a 2px solid outline. Email reads ltr inside Hebrew (`verify-he-390-sent.png`). The sign-in link screenshot is part B |
| C2 copy | pass | 9 keys in both catalogues, `messages.test.ts` in `make verify`; Hebrew seen in the screenshots; owner approved on 2026-12-02 |
| C3 make verify | pass | above |
| C4 ownership | pass | `git diff --name-only origin/main...HEAD` lists only `apps/web/`, `supabase/config.jsonc`, `tasks/T029-password-recovery.md`, `tasks/evidence/T029/` |
| C5 clean up | pass | After my cleanup: `select count(*) from auth.users where email like 't029-%'` = 0; Mailpit `to:"t029-"` = 0 (deleted with `DELETE /api/v1/search?query=...`, never `/messages`) |

Specific checks asked for:
- **(a) signed-in user.** A jar with a real session cookie (`sb-127-auth-token`, from a password grant) posted the forgot form:
  200, no `Set-Cookie` for `sb-*-auth-token` (only the three `...code-verifier` cookies, `HttpOnly`, `SameSite=lax`, `Path=/`),
  one email sent. Pass.
- **(b) known vs unknown.** Identical text and `Set-Cookie` names and attributes, medians 1.5195 vs 1.5155 s (all >= 1.5 s). Pass.

Two things the brief did not list:
1. A padded, mixed-case known address (`"  T029-V1-Known@Example.com  "`): sent answer showing the trimmed address, and the email arrived (Auth matches case-insensitively). No problem.
2. `<script>alert(1)</script>@x.com` passes the local check, reaches Auth (1.517 s, so it takes the floor) and gets "This email address is not valid." from Auth's `validation_failed`; the text is not rendered as markup. An invalid-format address that passes the local check therefore takes 1.5 s, whereas a locally rejected one answers at once. That is the same for any account, so no enumeration, just a timing difference between two kinds of malformed input. Observation only.

Observations (not failures): in the sent state the intro and the filled field remain on screen (U3, accepted in review); in the helper `post_forgot.py` the "answer" flag reports SENT even for the unavailable case (it matches text that is in the page payload), so it must not be used as evidence on its own.

Unverified: A10 W1, W2, W2-web (need the orchestrator's restart); screen reader behaviour; a physical device.

Definition-of-done lines not met (for the orchestrator to settle at merge): "Pull request merged with green CI ... board row moved to done ... Outcome section" (not yet, by design); the `security` line "findings are closed" holds as the fix pass is checked by the task session, but the live proof of S-M1's fix (W1, W2, W5 after restart) is A10. All other applicable lines are met.

---

### A10: the restart window — run by the orchestrator, 2026-12-02

`main` (c86bf33, T013) was merged into this branch first (90dc8ec). No test was running on the shared
stack. `make down`, then `make up` from this worktree: 10:58:39 to 10:58:51, `STACK: up`. Data kept: the
oldest user row is from 2026-11-29 and the owner's business from 2026-12-01 (no before-count was
taken; a shell quoting mistake). The owner's own `make start` held port 3000 and was not touched, so the
script ran with `WEB_PORT=3029`, and its skipped step W2-web was run separately: our `next start` on 3029,
asked with `Host` and `Origin` `localhost:3000` (`post_forgot.py --host localhost:3000 --connect
127.0.0.1:3029`). **All six checks pass.** Files: `a10-restart-window.txt`, `a10-w2-web.txt`.

```
== preflight
== W4. make status shows every service ok
  ok    off       supabase/config.jsonc                          realtime, edge runtime, analytics, pooler, S3 protocol not running
STACK: up
PASS  W4 make status: STACK: up
== W1. GOTRUE_URI_ALLOW_LIST is exactly http://localhost:3000/**
GOTRUE_URI_ALLOW_LIST=http://localhost:3000/**
PASS  W1 the allow-list is the one entry
== build the web app (always)
built
== start the web app on 127.0.0.1:3029
== make a test user (t029-w105859-known@example.com)
== W2. Auth accepts http://localhost:3000/** (direct call, redirect_to on localhost:3000)
   POST /auth/v1/recover -> HTTP 200
DECODED redirect_to: http://localhost:3000/en/auth/recovery?sb_flow_id=w2
PASS  W2 redirect_to kept: http://localhost:3000/en/auth/recovery?sb_flow_id=...
== W2-web. the same through the page, a request from http://localhost:3000/en/forgot-password
SKIP  W2-web needs WEB_PORT=3000 (the allow-list admits only localhost:3000); this run used 3029
== W3. the A2 check on 127.0.0.1:3029 (regression)
   status 200 answer SENT
DECODED redirect_to: http://127.0.0.1:3029/en/auth/recovery?sb_flow_id=<id>
PASS  W3 127.0.0.1 redirect_to kept (Auth's loopback rule, no allow-list entry needed)
== W5. a userinfo redirect to a non-loopback host must NOT be accepted
   redirect_to=http://localhost:1@0xc0000201/x (0xc0000201 is 192.0.2.1, a documentation address)
   POST /auth/v1/recover -> HTTP 200
DECODED redirect_to: http://127.0.0.1:3000
PASS  W5 Auth fell back to site_url (http://127.0.0.1:3000); 0xc0000201 is not in the link
== clean up (own run only: t029-w105859-)
users left for this run: 0
our web (pid 1173) still running: no
RESULT: 5 passed, 0 failed, 1 skipped
```

```
== W2-web (our web on 127.0.0.1:3029, request sent with Host and Origin localhost:3000)
   status 200 answer SENT
DECODED redirect_to: http://localhost:3000/en/auth/recovery?sb_flow_id=<id>
PASS  W2-web
users left for this run: 0
```

### CI failure on the first merged head, fixed by the orchestrator, 2026-12-02

CI run 46846686785 on `bc319b1` failed at `test`: 5 of 1405 web tests, all in
`recovery-real-library.test.ts` (`expected 1990 to be less than 1600`). Test defect, not product: `run()`
stepped the fake clock while the PKCE challenge (real WebCrypto, real time) was still running, so a slow
machine counted that work as fake milliseconds. Now the clock moves only while the action waits on a timer.
- Reproduced by slowing `crypto.subtle.digest` by 40 ms: 12 of 15 failed before, 15 of 15 pass after.
- 10 of 10 runs pass with 8 busy loops on the CPU. All of `src/auth` and `src/components` (526 tests) pass
  with the slowed digest.
- Mutation: with the `waitUntil` line removed, 8 of 15 fail (`expected 0 to be greater than or equal to 1500`).

## Outcome — written by the orchestrator

- Merged as: part A, pull request #81 (beb7bdc, squash), 2026-12-02. CI `verify` green on head d112c82
  (https://github.com/giladmeidan/ai_recepcionist/actions/runs/46847539877). Part B is T092 (#82). A10 passed before the merge (Verification).
  The orchestrator's `make verify` and `make e2e` on the merged head are in a comment on the pull request.
- Follow-up tasks created: T092 (part B: callback, new-password page, sign-in link, e2e recovery
  journey), T095 (Phase 4: Hebrew auth emails over real SMTP, a link that works on any device). T065's
  row gained the recovery limits and the hosting notes.
- Docs, rules or skills changed because of what we learned: `docs/references/supabase-local.md`
  (redirect check, glob separators, recovery limits, auth-js error classes), `docs/plan/mvp_dev_plan.md`
  (T029 split), `HANDOFF.md`, `tasks/BOARD.md`.
- Draft follow-ups and handoff lines: see the Brief, "Proposed follow-ups". The builder adds its
  own here.
  - **Builder's draft (part A), for files this task may not edit:**
    - `docs/references/supabase-local.md`: Auth's redirect check accepts any loopback host with no
      allow-list entry, so `http://127.0.0.1:<port>` works without one and `http://localhost:<port>`
      needs `additional_redirect_urls` (now exactly `http://localhost:3000/**`, matched against the
      whole URL, query included; no wildcard before the first `/`, because gotrue globs use only `.` and
      `/` as separators and a `*` in the host or port slot also matches userinfo); `GOTRUE_MAILER_AUTOCONFIRM=true` locally, so the hourly
      `email_sent` quota does not apply (5 recovery emails for one account arrived); the account limit
      is `over_email_send_rate_limit` (1 s); Auth's `/recover` answers an unknown email in about 3 ms
      and a known one in 16 to 58 ms.
    - A line for `docs/references` about auth-js 2.119.2: every 500, 501, 502, 503, 504 and 520 to 530
      is an `AuthRetryableFetchError`, a refused connection and a fetch that hit our deadline are the
      same class with status 0, so `error.status` is what tells them apart.
    - `HANDOFF.md`: T029 part A is built; the restart window (A10) must run before merge
      (`tasks/evidence/T029/tools/a10-restart-window.sh`); T092 (part B) needs no restart; until T092
      lands the emailed link ends at the site, and nothing links to `/forgot-password`.
    - T092 can reuse `form-input.ts` and `createRecoveryClient`'s pattern; it adds its own
      `test-support.ts` stubs (`exchangeCodeForSession`, `updateUser`; removed here in the fix pass, R4). It must not rename `sb_flow_id`: the flag is
      already set on the shared client.
    - The orchestrator's rows T092 and the Phase 4 Hebrew-email row are already in the brief's
      "Proposed follow-ups".
  - **Task session's Outcome draft (part A), for the orchestrator:**
    - **A10 before merge.** Restart window, then from this worktree
      `bash tasks/evidence/T029/tools/a10-restart-window.sh` (port 3000 must be free for W2-web;
      W1, W2, W2-web and W5 are the live proof of the allow-list and of S-M1). Paste the output into
      the Verification section.
    - **New row T092** (owner-approved scope and copy, 2026-12-02, "Approve all"): "Password recovery
      part 2 (WS-1), split from T029: callback route handler `/auth/recovery` (PKCE
      `exchangeCodeForSession` with `sb_flow_id`; after success delete every `sb-…-code-verifier`
      cookie, T031's leftovers included), set-new-password page and action (recovery-session gate on
      `amr` within 3600 s, 8-character minimum, `same_password`), 'Forgot your password?' link on
      sign-in. Criteria B1–B9 and C1–C5 in `tasks/T029-password-recovery.md`; the 12 part B keys there
      are **already owner-approved** (2026-12-02). **From T029 review:** U3 (the sent state has no
      visual cue beyond its text), U4 (the `link` notice: say plainly that the link must be opened in
      the browser that asked for it; the approved `linkInvalid` text already names 'a different
      browser'). Tags `security` `ui`. Depends on T029. Touches `apps/web`. No restart." Note for
      T013: the sign-in link moves the sign-in page's DOM.
    - **Phase 4 row** (owner-approved direction, Q1): "Auth emails in Hebrew through real SMTP
      (recovery first), and a recovery link that works on any device: a `token_hash` template with a
      confirm step against login CSRF. Revisit the 1.5 s floor against real SMTP time, and the
      502/503/504 → unavailable mapping, which holds only while our 3 s deadline fires before any
      gateway or SMTP timeout (T029 S-notes 5, R6)."
    - **Add to T065's row:** `/recover` has no per-client limit and the web is one IP to Auth (one
      client can exhaust the bucket or mail a victim every second); at hosting the proxy must
      overwrite `Host` and `X-Forwarded-Host` (Next trusts a `Host` that matches `Origin`, so Auth's
      allow-list is the only guard on `redirectTo`); verifier cookies need `Secure`; Auth's
      `/recover` is reachable directly (per-account limit and timing visible there); hosted
      allow-list entries must keep every wildcard after the host and port (S-M1); a status-0
      connection reset mid-SMTP (known email only) answers "unavailable" (R6).
    - **After T013:** an e2e recovery journey through Mailpit (sign up, forgot, link, new password,
      sign in), once T092 is merged.
    - **Docs at merge** (files T029 may not edit): the `supabase-local.md` and auth-js lines in the
      builder's draft above. No `docs/references/supabase-auth-recovery.md` was added, so no index
      line.
    - **`HANDOFF.md` line:** "T029 (part A) merged: `/forgot-password` sends a recovery email to
      Mailpit with the same answer, cookies and timing whether or not the account exists; the
      allow-list is `http://localhost:3000/**` (no wildcard before the path). Nothing links to the page
      and the emailed link lands on a 404 until T092."
