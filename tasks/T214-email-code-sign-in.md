# T214 — Sign in with an emailed code, on better-looking sign-in and sign-up pages

| | |
|---|---|
| Phase | Upgrades and additions (owner, 2026-12-07; outside the phases) |
| Track | `full` |
| Tags | `security` `ui` |
| Depends on | Nothing open (T092's recovery is done). May run beside T207 (shared file: `apps/web/messages/{he,en}.json`, rebase); never beside T215 |
| Branch | `task/T214-email-code-sign-in` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The owner signs in with their email address and a 6-digit code that Auth emails them, as an alternative to the password, on sign-in, sign-up and recovery pages that look finished. Board row: **Sign in with an emailed code, on better-looking sign-in and sign-up pages.** No phase exit criterion needs it (the owner added it on 2026-12-07); it sits under WS-1 (sign-up, login and recovery through Supabase Auth). Locally every mail, a Gmail address's too, lands in Mailpit (`http://127.0.0.1:54324`); delivery to a real inbox needs SMTP (T095).

### In scope
- **Two ways on `/sign-in`**: password (the default, so `tests/e2e/support/auth.ts` keeps working) and "קוד במייל", chosen with the design's segmented toggle (`docs/design/README.md`, "Segmented toggle"); switching keeps the typed address. Code way, one page in two steps: the address and "שליחת קוד" → "שלחנו קוד ל-<address>" with the code field, "כניסה", "שליחה חוזרת" (disabled with a visible 60 s countdown) and "כתובת אחרת". `next` and `locale` travel as hidden fields through both steps and are checked again (`safeNextPath`, `localeOf`).
- **Request action** (`signInWithOtp`, `shouldCreateUser: false`, no redirect URL): the same "sent" state for every well-formed address and for every Auth answer that can depend on the account (no account, the per-account send limit, a failed mail), with identical `Set-Cookie` and no sooner than `RESET_FLOOR_MS` after it started: the rules of `requestPasswordResetAction` (`answerFor`, `createRecoveryClient`). Auth's IP limit is `rateLimited`; Auth unreachable, slow (3 s) or not configured is "unavailable". It neither reads nor changes the session cookie of whoever is signed in.
- **Verify action** (`verifyOtp`, type `email`): the code is cleaned of spaces and dashes and must then be exactly 6 ASCII digits, else a message and no request to Auth. Every refusal from Auth (wrong, used, replaced, another address's code, an address with no account) is one message, with its own "expired, ask for a new code" wording when the step's send time is past `otp_expiry`; refusals take the same floor. Success leaves exactly the new session in the jar, whoever was signed in before (T092 facts P4 to P6), no verifier cookie of this flow, and redirects to the checked `next`.
- **Config**, `supabase/config.jsonc` `auth.email`: `otp_expiry` 3600 → 600, `max_frequency` "1s" → "60s", `template.magic_link` (subject and `content_path`) → new `supabase/templates/magic_link.html`: Hebrew first, then English, the code large, no link and no `{{ .ConfirmationURL }}`. `otp_length` stays 6. A vitest pins these against the web's constants (as `password-rules.test.ts` does).
- **New look** of `/sign-in`, `/sign-up`, `/forgot-password`, `/reset-password`. No canvas design exists for them (`docs/design/README.md`, "Screens not drawn yet"): the builder designs within the T063 tokens, the header frame and `AuthCard`, Hebrew RTL first, 375 and 1280 px, and the owner reviews screenshots. A title and a one-line description, calmer spacing, clear secondary links, a "show password" button on password fields (question 4). Sign-up and recovery change their look only, never their behaviour.
- **Accessibility**: one labelled code field (`inputmode="numeric"`, `autocomplete="one-time-code"`, `dir="ltr"`, no `maxlength` that would cut a pasted "123 456"); errors in the always-present `role="alert"` regions with focus back on the field to fix; pending states disable the fields and say so (`role="status"`); the countdown is not a live region; 44 px targets; Tab order is the reading order.
- Copy: every new string in both catalogues, the Hebrew drafted by the builder and marked for the owner (question 3).
- Stack facts found in step 1 go to `docs/references/supabase-local.md` (a dated "Verified" section); `apps/web/README.md`'s sign-in section describes the code.

### Decisions (approving the brief approves them; no ADR: config and screens, each reversible in one change)
1. **A code signs in; it never creates an account** (question 1). Sign-up stays the one way to make an account (its password rules, its "email taken" answer). A code asked for an unknown address sends nothing and makes no `auth.users` row, so nobody can fill Auth with accounts for other people's addresses. The sent text says "if an account uses this address" and links to sign-up. Rejected for now: a code that also signs up (`shouldCreateUser: true`, one line; a smoother first visit, but a second way to make accounts and a row for every typed address).
2. **The email holds only the code.** The default magic-link mail also carries a link, which we have no callback for; a link that signs in is T095's login-CSRF question. One template for both languages: Auth does not know the reader's locale.
3. **A code lives 10 minutes** (600 s): a sixth of today's guessing window and of a code's life in a mailbox; local mail is instant and real mail usually arrives within a minute. Rejected: 300 s (tight for slow mail), 3600 s (six times the window). Auth uses the same value for emailed links; the recovery link stays held to 300 s by its flow (T092), and T095 decides again with real SMTP.
4. **One mail per account per minute** (`max_frequency` 60 s), for codes and recovery alike, matching the countdown. Today one account can be mailed every second (T065). The action answers that limit with "sent".
5. **No guess counter of our own.** Auth's 30 verifications per 5 minutes per IP (one bucket for everybody today, T065) allow about 60 guesses at one code among 10^6. The builder records whether Auth voids a code after wrong tries; a per-account limit is proposed for `BEFORE_PILOT.md`.
6. **One code field, not six boxes** (rejected: paste, autofill and screen readers all suffer).
7. **No migration**: Supabase Auth owns its schema. T207 holds the migration slot; if one turns out to be needed, stop and ask.

### Out of scope
Real SMTP, a Hebrew recovery mail, a sign-in link, email confirmation on sign-up (T095); per-client limits, captcha, `Secure` cookies (T065); Google (T215); a change-password page, sign-out everywhere, MFA (WS-6); codes by SMS or WhatsApp; a code way on sign-up or on the recovery pages; shared components used beyond these pages (`submit-button.tsx`, `header-frame.tsx`); the API.

### Steps, each a commit with its checks green
1. **Facts on the shared stack, no restart.** Own `t214-<run>-…@example.com` users, deleted after; Mailpit only through `to:"<own address>"`, never `DELETE /api/v1/messages`. Record: `/otp`'s answer and time for a known and an unknown address with `create_user: false`; whether `verifyOtp` takes the code after a PKCE request (if not, the request sends no code challenge); the answers to a wrong, a used, a replaced and another address's code; whether a code survives wrong tries; the per-account limit's code. Config changes are proven on a probe stack (own project id and ports, as T020) or by CI, never by restarting the shared stack.
2. **Actions and helpers**, with unit and real-library tests (criteria 2 to 10).
3. **Screens**: the code way and the new look of the four pages; screenshots to the orchestrator for the owner's Hebrew and look (criteria 11 to 13).
4. **Config, template, e2e and docs** (criteria 1, 14, 15).

### Acceptance criteria
U unit or component (vitest) · L real `@supabase/ssr` and auth-js, only `fetch` stubbed · S verifier on a running stack (own `next start`, Mailpit, curl or a browser) · E `make e2e` · V verifier looks · O the owner.
1. A known address asks for a code: one mail to it, the template's subject and Hebrew-then-English body, 6 digits, no link; the page shows the code step and the address (`dir="ltr"`). [E, S]
2. An unknown address gets the same state and the same `Set-Cookie` names and attributes, no mail and no `auth.users` row; known and unknown both answer after at least 1.5 s. [L, S, E]
3. The right code signs in and lands on `next`; `//evil.example`, `/\evil.example`, `https://evil.example` and `/%2F%2Fevil.example` land on `/businesses`; the businesses page then loads through the API with that session. [U, E]
4. A wrong code, a used one, B's code typed with A's address and any code for an address with no account: one message, focus on the code field, still on the code step; nobody is signed in. [L, S]
5. "123 456", "123-456" and a pasted code with spaces around it sign in; 5 or 7 digits, letters or an empty field show the 6-digit message with no request to Auth. [U]
6. A refusal after the send time plus 600 s says the code expired and offers a new one; the verifier sees an expired code refused once (probe stack or waiting). [U, S]
7. "שליחה חוזרת" stays disabled with a visible countdown for 60 s, then sends a new code; what Auth answers to the older code is recorded. [U, S]
8. Auth's IP limit on sending or verifying gives "rateLimited"; the per-account send limit gives the sent state. [U, L]
9. Auth down, past the 3 s deadline or not configured: "unavailable" on both steps, never an error page; one log line with the error's name, code and status, never the address, the code or a cookie. [U, L]
10. Signed in as A, then B signs in by code in the same browser: one session after, B's (A's cookie split and unsplit, both ways), and no verifier cookie of this flow. A code session is not a recovery session: `/reset-password` still sends it to ask for a link. [L]
11. Password sign-in, sign-up and recovery behave as before: their unit, real-library and e2e tests pass, changed only where the new look renamed a label or a role. [U, L, E]
12. The four pages in `he` and `en` at 375 and 1280 px: keyboard only through both ways of signing in, visible focus, every error read out and focused, loading and disabled states; no hex value or physical class (`design-rules.test.ts`, `physical-classes.test.ts`); a few screenshots in `tasks/evidence/T214/`. [U, E, V]
13. No hard-coded strings: every new key in both catalogues and in `messages.test.ts`. [U]
14. `otp_expiry` 600, `otp_length` 6, `max_frequency` "60s" and the template path are in `supabase/config.jsonc` and equal the web's constants. [U]
15. After the orchestrator's restart, the owner asks for a code for their own account, reads it in Mailpit and signs in, in Hebrew, on the laptop and on a phone-width window. [O]

### Files likely touched
- `apps/web/src/auth/`: `actions.ts` or a new `code-actions.ts`, a new `code.ts` (cleaning, answers, constants), `recovery.ts` (if the floor and `answerFor` are shared), `supabase-server.ts`, `form-input.ts`, `test-support.ts`; their tests and new `code*.test.ts`, `code-real-library.test.ts`, `otp-config.test.ts`
- `apps/web/src/components/`: `sign-in-form.tsx`, `auth-card.tsx`, `auth-link.tsx`, `forgot-password-form.tsx`, `reset-password-form.tsx`, new code-way parts; tests `auth-screens`, `auth-card`, `forgot-password-form`, `reset-password-form`, `focus-after-error`
- `apps/web/src/app/[locale]/{sign-in,sign-up,forgot-password,reset-password}/` (pages, layouts, tests)
- `apps/web/messages/{he,en}.json` (**shared with T207**: rebase), `apps/web/src/messages.test.ts`
- `packages/ui/src/styles/{globals.css,tokens.test.ts}`, only if a token is missing
- `supabase/config.jsonc` (`auth.email` only), `supabase/templates/magic_link.html` (new)
- `tests/e2e/sign-in-code.spec.ts` (new), `tests/e2e/support/{mailpit,auth,messages}.ts`; other specs only for a renamed label
- `docs/references/supabase-local.md`, `apps/web/README.md`, `tasks/evidence/T214/`
- Not touched, because T207 edits them: `docs/process/{testing,gotchas}.md`, `docs/design/README.md`, `CLAUDE.md`; their lines go in the Outcome draft

### Tests
Each behaviour once, at its layer. The new e2e spec uses at most one sign-up, two code requests (one to an unknown address) and two verifications, inside Auth's shared per-IP limits (`docs/process/testing.md`, "Users and cleanup"). It reads the code from Mailpit without ever printing it, as the recovery spec treats its link.

### Review panel
`reviewer` · `security-reviewer`: sign-in, account enumeration by text, cookies and time, session cookies, Auth's limits · `qa-reviewer`: `security`; every refusal and limit needs a test that can fail · `ux-reviewer`: `ui`, four undrawn screens and a new form. Then `verifier`.

### Risks, invariants and what to read first
- **The shared stack** runs the old config until the orchestrator restarts it, in a window with T207's session paused (gotchas, "The shared local stack"); until then it sends the default mail with a link, every 1 s, valid 3600 s. Only the e2e depends on the new values, and CI runs it on a fresh stack. After the restart no checkout without this change may run `make up`.
- **Residuals kept, not new**: Auth's `/otp` is reachable directly (Kong does not check the key on `/auth/v1/*`), as `/recover` is; sign-up still says an address is taken. With confirmations off locally, someone who signs up first with another person's address can later share the account that person enters by code, as recovery already allows; it closes when confirmations go on (T095).
- Invariants 3 (no service-role key anywhere) and 14 (strings, `he` and `en`); the web decides no authorization.
- Read: `.claude/rules/{web,database}.md`; `docs/design/README.md`; `docs/process/gotchas.md` (Web, shared stack); `docs/process/testing.md` ("End-to-end", Mail); T029's and T092's briefs (F and P facts); `docs/references/{supabase-local,web-i18n-rtl,playwright}.md`; Supabase's [passwordless email](https://supabase.com/docs/guides/auth/auth-email-passwordless) and [local email templates](https://supabase.com/docs/guides/local-development/customizing-email-templates) pages.

### Questions for the owner
1. **Should a code also create an account** for an address that has none? Recommended: no, sign in only (decision 1). Work can start; the answer changes one option and the sent text.
2. **A code valid 10 minutes, one mail per account per minute** (decisions 3, 4)? Recommended: yes.
3. **Hebrew** of the new texts and of the email, at step 3, from the screenshots.
4. **The look**, from the screenshots, including a "show password" button on password fields. Recommended: yes.
5. **Product plan**: WS-1 says "sign-up, login, password recovery and sessions through Supabase Auth". Recommended: the orchestrator adds "by password or an emailed code" as v1.5 in its own docs pull request, not this task's.

### Owner approval
Needed: yes (`security`; a scope addition) · Given on: 2026-12-07, relayed by the orchestrator: go straight from the brief to the build, with the brief's defaults for questions 1, 2 and 4; the builder drafts the Hebrew (3) for the owner

---

## Build log — written by `builder`

**Step 1 (facts, 2026-12-07; full text in `docs/references/supabase-local.md`, "T214" section, C1 to C9).** Own `t214-<run>-…` users on the shared stack and on a probe stack (`aibos_t214_probe`, ports 55330-55339, own Mailpit; stopped with `stop --no-backup`); the shared stack was not restarted, my 2 users and their mail were deleted by exact address.
- **C1 (changes the brief's picture):** the shared stack's default magic-link mail holds a link and **no code**. A code arrives only from a template with `{{ .Token }}`. Until the stack runs the new config nobody can sign in by code locally, and the e2e cannot read one.
- `/otp`, `create_user: false`: unknown address 422 `otp_disabled` in 1-5 ms, no mail, no `auth.users` row; known 200 `{}` in 4-30 ms. So the sent state needs the 1.5 s floor, and `otp_disabled` maps to sent.
- `verifyOtp` takes the code after a PKCE request with no verifier (200). The request client therefore writes no cookie at all.
- Wrong, used, replaced, another address's, no-account and expired code: all 403 `otp_expired` "Token has expired or is invalid". Nothing in Auth tells expiry apart: the wording comes from the step's send time. 8 wrong tries do not void a code (then the right one: 200); a newer code replaces the older (older: 403).
- Per-account limit: 429 `over_email_send_rate_limit` ("only request this after N seconds"; N = 59 at the new setting); it sends no mail and leaves the earlier code valid.
- Probe: `otp_expiry` 600, `max_frequency` "60s" and a `magic_link` template reach Auth as `GOTRUE_MAILER_OTP_EXP=600`, `GOTRUE_SMTP_MAX_FREQUENCY=1m0s`, `GOTRUE_MAILER_TEMPLATES_MAGIC_LINK`; a code unused for 605 s was refused. Code session `amr` is `otp`, not `recovery`.
- **No per-IP limit was seen:** 150 parallel `/otp` and 150 `/verify` calls all got their normal answers (limits are 30). `rateLimited` is proven with stubbed 429s only; the brief's "30 verifications per 5 minutes" did not show up locally (a note for BEFORE_PILOT: the real guess limit locally is none).
**Step 2 (actions and helpers; criteria 2 to 10, units and real-library tests, 83 new).** `code.ts` (cleaning, answers, constants), `code-actions.ts` (`requestCodeAction`, `verifyCodeAction`), `createCodeRequestClient` in `supabase-server.ts` (session hidden, every cookie write dropped, `/otp` timeout noted); verify reuses `createExchangeClient`. Decisions: the request's state carries `sentAt` (its start, ms), which the code step posts back, so a refusal after 600 s says "expired"; a plain refusal is not logged; the code is cleaned of whitespace, dashes and invisible direction marks. Error keys are in the types; catalogue strings come with step 3.
- **Deviation (criterion 9; the orchestrator accepted it, for the owner to know):** a `/otp` call that hits the 3 s deadline after it left gives the **sent** state, as `requestPasswordResetAction` does, not "unavailable": with a real SMTP server only an existing account makes the call slow, so "unavailable" would tell. A refused connection, a 502 and Auth known down are "unavailable"; on the verify step a deadline is "unavailable". If the owner wants "unavailable" there too, it is one line in `codeRequestAnswer`.
- Commands (step 2): `vitest run` in `apps/web` 3047 passed; `eslint --max-warnings 0 apps/web/src/auth`, `prettier --check`, `pnpm run typecheck` in `apps/web`: clean. Mutations checked: `shouldCreateUser: true`, writes allowed or session visible in the request client, no cleanup in the exchange client each turn a test red. The whole stages are left to the last step.
**Step 3 (screens; criteria 11 to 13).** `/sign-in` has the segmented toggle (`SignInWays`: password by default, "קוד במייל"; the typed address travels across) and the code way (`CodeSignInForm`: address step, then code step with a 60 s resend countdown, "כתובת אחרת", focus back on the field after each answer). All four pages got `AuthHeading` (title and one line), a ruled line before the link to the other page, and a "show password" button in the label's row (`PasswordField`; sign-in, sign-up, reset). Sign-up and recovery behave as before; the only changed old tests are the `<button` index (now the submit button). `code.ts` was split so the client form imports no server code (`code-answers.ts`). Screenshots: `tasks/evidence/T214/` (he, 1280 and 375, from my own `next dev` on port 3214 against the shared stack).
- **Hebrew for the owner to approve** (blocks `AuthLook`, `SignInCode`, `CodeErrors` in `apps/web/messages/he.json`, listed in the report): drafted by me, not approved. The sent text says "if an account uses this address"; the code step has no sign-up link of its own (review U1), the page footer's one stays.
- Tap targets: the toggle buttons are 44 px tall (`h-11`), more than the design's 36 px, on purpose (touch size on a phone); "show password" is a text button whose 44 px tap area is an invisible `::after`.
- Interactive behaviour (toggle, countdown, step change) has no DOM test layer in this app; it is covered by static markup, the focus-effect stand-in (`code-focus.test.tsx`) and the e2e.
**Step 4 (config, template, e2e, README).** `auth.email`: `otp_expiry` 600, `max_frequency` "60s", `template.magic_link` (subject "קוד הכניסה שלכם | Your sign-in code") from `supabase/templates/magic_link.html`: Hebrew first, English after, the 6 digits large, no link. `otp-config.test.ts` pins the three values, that the template exists, prints `{{ .Token }}` and holds no link. `tests/e2e/sign-in-code.spec.ts` (same answer for any address, one mail, wrong then right code, session) plus `signInCodeTo` in the mail helper (reads the 6 digits, never prints them; refuses a mail with a link) and two teardown recipients. README: new sign-in section.
- **Probe re-run with the real config and template** (own project id, ports 55330-55339, stopped with `stop --no-backup`, nothing left): the mail has the code and no link; a code signs in; the unknown address gets the same screen and no mail; the resend countdown and "כתובת אחרת" work. The shared stack was not restarted.
- **The new e2e spec cannot pass on the shared stack** (old config: its mail holds a link, no code); the run there fails at the helper's "holds a link" check, as designed. Left to CI's fresh stack (`isolation-e2e`); the flow itself was driven by script on the probe. Old specs on the shared stack: `make e2e` with `recovery`, `journey`, `mailpit-guard` 8 passed; with `urls`, `statuses` 18 passed. Whoever restarts the shared stack must do it from a checkout that has T214's config.

**Review fixes (one pass).** The code step's moves are plain functions (`firstStep`, `stepOnRequest`, `stepOnChange`): a new code silences the old refusal and shows "a new code was sent"; "another address" hides a failed resend's message. The resend button is its own `ResendButton` (described by the countdown; `SubmitButton` is out of scope). Show password goes back to hidden on submit. E2E: clock moved 61 s, resend restarts the countdown (Auth answers inside its minute: no mail), `next` is honoured; a second test with no Auth call covers the toggle and show password. Run here: the e2e up to the last step on the shared stack with the code faked (passed through the resend), the toggle test (passed); the real-code run is CI's.
---

## Review — one round

Panel on commit 532b08a, in parallel: `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`. Findings collected by the orchestrator.

| # | From | Severity | Where | What is wrong | Status |
|---|---|---|---|---|---|
| R1 | reviewer | major | `code-sign-in-form.tsx` verify state | An old refusal ("wrong", "expired") stays in the code step's alert, with `aria-invalid`, after a new code is sent (resend, or another address then send) | fixed in a641758 |
| Q1 | qa | major | countdown, `sign-in-ways.tsx`, `password-field.tsx` | No test can fail if resend never enables, the countdown never runs, switching ways drops the address, or show-password does nothing | fixed in a641758 |
| R2 | reviewer | minor | `code-sign-in-form.tsx` | A failed resend's error shows on the address step after "כתובת אחרת" | fixed in a641758 |
| R3 / U3 | reviewer, ux | minor | `code-sign-in-form.tsx` | Focus falls to `body` after a failed resend; the disabled resend has no `aria-describedby` to the countdown | fixed in a641758 |
| R4 / Q4 | reviewer, qa | minor | `code-actions.test.ts` | `sentAt` taken from the real clock before the fake one: the "just inside" row tests nothing | fixed in a641758 |
| R5 | reviewer | minor | `supabase-local.md` C9, `recovery.ts` comment | IP limit is mapped by code only, not by 429; "per second" comments now wrong | fixed in a641758 |
| U1 | ux | minor | code step | Two sign-up links on the code step | fixed in a641758 |
| U2 | ux | minor | code step | No sign that a new code was sent (see R1) | fixed in a641758 |
| U4 | ux | minor | `sign-in-ways.tsx` | Switching ways drops the code step (brief: states not kept) | not fixed: brief says the ways' states are not kept |
| U5 | ux | minor | toggle, `bdi` | Toggle 44 px vs design 36 px (unrecorded); a long address orphans the comma | fixed in a641758 |
| Q2 | qa | minor | e2e | Criterion 3 "lands on `next`" not tested; `SignInWays` → `next` unasserted | fixed in a641758 |
| Q3 | qa | minor | e2e | Playwright's call log prints `fill("<code>")` on a failed fill | fixed in a641758 |
| Q5 | qa | minor | three test files | Answer mapping repeated in three layers | not fixed: skipped as ruled (dedupe) |
| Q6 | qa | minor | `otp-config.test.ts` | The template subject is not pinned | fixed in a641758 |
| S1 | security | minor | decision 5 | Auth's per-IP limits are off locally (no `GOTRUE_RATE_LIMIT_HEADER`); with C5 a code can be guessed in ~17 min at 1000/s | not fixed: goes to BEFORE_PILOT (orchestrator) |
| S2 | security | minor | floor 1.5 s < deadline 3 s | With real SMTP, a known address answers later than an unknown one (recovery too) | not fixed: goes to BEFORE_PILOT (orchestrator) |

Verdicts: reviewer changes needed (R1); qa changes needed (Q1); security ready; ux ready.

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
