# T215 — Continue with Google

| | |
|---|---|
| Phase | Upgrades and additions (owner, 2026-12-07; outside the phases) |
| Track | `full` |
| Tags | `security` `ui` `owner` |
| Depends on | T214 merged (same screens and auth code; never side by side). The owner's Google OAuth client, for the real try at the end only |
| Branch | `task/T215-google-sign-in` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On `/sign-in` and `/sign-up`, "המשך עם Google" signs the owner in with their Google account: an address with no account gets one, and an address that already has one (by password or code) lands in that same account with its businesses. Board row: **Continue with Google.** No phase exit criterion needs it (owner's addition, 2026-12-07; WS-1). CI never talks to Google; the owner tries the real flow on the laptop.

### What the owner does (free; no billing account; needed only for the try at the end)
1. <https://console.cloud.google.com>: a new project (for example "aibos-local").
2. Google Auth Platform → Branding: the app name and your support email. Audience: **External**, publishing status **Testing**, and add your own Gmail under test users. Data access: only `openid`, `email` and `profile` (no sensitive scope, so no verification).
3. Clients → Create client → **Web application**. Authorized redirect URIs: exactly `http://127.0.0.1:54321/auth/v1/callback` (local Auth's callback, not the web app's). JavaScript origins are not needed (the flow runs on the server); `http://localhost:3000` is harmless.
4. Put the two values in the root `.env` of the main checkout: `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID=…` and `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET=…`. Never commit them, never paste them into a chat. This client is not the Google Calendar one (IN-1, M2): other scopes, made separately.
5. After the merge the orchestrator restarts the stack in a window; then `make start` and the try under criterion 11.

### In scope
- **The button** on `/sign-in` and `/sign-up`, `he` and `en`, above the email form with an "או" divider, following Google's [sign-in branding guidelines](https://developers.google.com/identity/branding-guidelines) (the "G" mark as Google gives it, as a file under `apps/web/public/`, since a component may hold no hex value). Shown only when Auth says Google is on (decision 4).
- **Start action** (server action): the origin from `Origin` (`requestOrigin`), `next` checked (`safeNextPath`); `signInWithOAuth` with provider `google`, `redirectTo` = that origin + the locale's `/auth/google` + `?next=<checked>`, `queryParams` `prompt=select_account` (question 4), default scopes; then a 303 to the `/authorize` address Auth's client built, only if it is on `SUPABASE_URL`. Its client stores the PKCE verifier and neither reads nor changes the session cookie (as `createRecoveryClient`). The button shows a pending state and cannot start two flows.
- **Callback** `src/app/[locale]/auth/google/route.ts`, built like the recovery callback (T092 D1 to D5): GET only, HEAD 405; `callbackParams` (one `code`, one `sb_flow_id` of the right shape); `exchangeCodeForSession(code, { flowId })` through `createExchangeClient`, then `leaveOnlyTheNewSession`; a 307 to a relative `Location` ending in `#`, `Cache-Control: private, no-store`; `next` from its own query checked again. Failures go to `/sign-in?error=google` or `?error=unavailable`, a notice shown above the form until the first answer (as the forgot page's D9). The proxy refreshes no session on this path (beside `isRecoveryCallbackPath`).
- **Config**: `auth.external.google` in `supabase/config.jsonc`, client id and secret from the two variables, default `redirect_uri`, `skip_nonce_check` false. `scripts/stack.sh` passes them from the root `.env` to every `supabase` call and to `supabase/.env.local` (for manual CLI commands), masked in its output. With them absent Google is off and every CLI command still works (today an unset `env()` fails every command). `.env.example` lists both, empty.
- **Linking**: Supabase links a Google identity to the existing user with the same address (Google's addresses are verified) and removes that user's unconfirmed identities (Supabase's identities docs). We keep that: one person, one account, same user id, so memberships stay. A Google-made account has no password: password sign-in says wrong credentials; recovery or a code (T214) work.
- ADR-028; `docs/runbooks/google-sign-in.md` (the owner's steps, the try, `redirect_uri_mismatch`, `access_denied` for an address that is not a test user, the 5-minute flow); stack facts in `docs/references/supabase-local.md`; `apps/web/README.md`.

### Decisions (approving the brief approves them; ADR-028 records them)
1. **Google through Supabase Auth's provider, PKCE through our server.** Rejected: Google Identity Services in the browser with `signInWithIdToken` (needs a browser Supabase client, which the app has none of on purpose, and nonce handling).
2. **Automatic linking by address**, Supabase's behaviour. Rejected: refusing to link (no setting for it; a hook and a second account per person).
3. **The residual** (question 2): local Auth confirms a password sign-up without a mail (`enable_confirmations: false`), so someone who signs up first with another person's Gmail keeps that password after the real person links Google, and both reach the account (pre-account takeover). Recovery and T214's code already allow it; it closes when confirmations go on with real SMTP (T095).
4. **The button follows Auth**: shown when Auth's public settings (`GET /auth/v1/settings`) say Google is on, read on the server with the usual 3 s deadline and kept briefly; off or unreadable, no button. Rejected: a web flag of its own, which can disagree with Auth.
5. **No Google token is kept and no scope beyond sign-in**; the Calendar connection (IN-1) is separate.
6. **No migration**: Auth owns `auth.identities`. If one turns out to be needed, stop and ask (the slot may be T207's).

### Out of scope
Google One Tap; other providers; linking or unlinking on `/account`; showing the Google name or photo; storing Google tokens; Calendar; hosted setup (production publishing, brand verification, the hosted redirect URI and allow-list entry, `Secure` cookies: proposed for `BEFORE_PILOT.md`); email confirmation on sign-up (T095).

### Steps, each a commit with its checks green
1. **Facts on a probe stack** (own project id and ports, as T020; dummy client values; never the shared stack): how CLI 3.4.0 takes the two variables and whether `enabled` can follow them; Auth's settings with Google on and off; where `/authorize` redirects and with which `redirect_uri`; what Auth sends to our callback on an error. If Google cannot be off when the variables are absent, stop and ask.
2. **Config, `stack.sh`, `.env.example`** and `tests/integration/test_stack_script.py` (criteria 1, 8).
3. **Start action, callback, proxy** and their tests (criteria 2 to 7).
4. **Button, notice, e2e, docs, ADR-028** (criteria 9, 10); the orchestrator's window; the owner's try (11).

### Acceptance criteria
U unit or component · L real `@supabase/ssr` and auth-js, only `fetch` stubbed · I integration · S verifier on a running stack · E `make e2e` · V verifier looks · O the owner.
1. With the two variables absent, `make up` and every `supabase` call of `stack.sh` work, Auth says Google is off, neither page shows the button, and a forged post of the start action answers a "not available" notice, never Auth's raw JSON. [I, U, E]
2. With dummy values, the start action answers 303 to `<SUPABASE_URL>/auth/v1/authorize` with provider `google`, an S256 challenge, `prompt=select_account` and a `redirect_to` on the request's origin at the locale's `/auth/google` with the checked `next` and `sb_flow_id`; Auth's own redirect carries `redirect_uri=http://127.0.0.1:54321/auth/v1/callback`. [L, S]
3. The start action writes the verifier cookies `HttpOnly`, `SameSite=Lax`, `Path=/`, and touches no session cookie, also with an expired session whose refresh Auth refuses; a missing or foreign `Origin` gets the notice and no Auth call. [L]
4. A callback that succeeds: 307 to the checked `next` ending in `#`, `no-store`, exactly the new session (another account's cookie, split or unsplit, removed both ways), every verifier cookie expired. [L]
5. Each failure goes to `/sign-in` with the Google notice and touches no session cookie: `error=access_denied` (cancelled at Google), a missing, repeated or empty `code` or `sb_flow_id`, a flow id of another shape, no verifier (another browser), a used code, `flow_state_expired`. Auth down, slow or 429 gives "unavailable". A made-up code on the real stack ends the same. [U, L, E]
6. A hostile `next` (`//evil.example`, `/\evil.example`, `https://evil.example`) in the action or the callback lands on `/businesses`; Auth's `error_description` is never shown or logged. [U]
7. HEAD on the callback answers 405 and exchanges nothing; the proxy refreshes no session on `/auth/google`, `/he/auth/google`, `/en/auth/google`, and still does on `/auth/googlex`. [U]
8. Logs hold the error's name, code and status only, never a code, flow id, cookie, address or secret; `make up` and `make status` never print the secret; it is in no committed file (`make secrets`) and not in the web build (the verifier searches `.next` for the dummy value). [U, I, S]
9. The button and divider in `he` and `en` at 375 and 1280 px: keyboard reachable, visible focus, a pending state after one press, Google's branding rules; screenshots with Google on in `tasks/evidence/T215/`. [U, V]
10. Password, code and recovery sign-in behave as before. [E]
11. On the owner's laptop after the restart: (a) a Gmail with no account → Google's account chooser → a new account on `/businesses`; (b) the Gmail of an existing password account → its businesses, and the verifier's SQL shows that user's `auth.identities` as `email` and `google`; (c) cancel at Google → the notice; (d) the password and (e) a code still sign in to the same account. [O, S]

### Files likely touched
- `apps/web/src/auth/`: new `google.ts`, `google-actions.ts`, `auth-settings.ts`; `recovery.ts` (if `callbackParams` moves to a shared file), `supabase-server.ts`; their tests, new `google*.test.ts`, `google-real-library.test.ts`, `google-callback-real-library.test.ts`
- `apps/web/src/app/[locale]/auth/google/{route.ts,route.test.ts}` (new); `apps/web/src/{proxy-paths,proxy}.ts` and their tests
- `apps/web/src/components/` (new `google-button.tsx`; T214's sign-in and sign-up parts), `apps/web/src/app/[locale]/{sign-in,sign-up}/` (pages, tests), `apps/web/public/` (the mark, new folder)
- `apps/web/messages/{he,en}.json` (**shared**: rebase), `apps/web/src/messages.test.ts`
- `supabase/config.jsonc` (`auth.external.google` only), `scripts/stack.sh`, `tests/integration/test_stack_script.py`, `.env.example`
- `tests/e2e/google.spec.ts` (new)
- `docs/decisions/ADR-028-google-sign-in.md` (new) and `docs/decisions/README.md` (T207 adds ADR-027 there: keep both lines), `docs/runbooks/{google-sign-in.md,README.md}`, `docs/references/supabase-local.md`, `apps/web/README.md`, `tasks/evidence/T215/`
- Not touched (T207 edits them): `docs/process/{testing,gotchas}.md`, `docs/design/README.md`, `CLAUDE.md`; their lines go in the Outcome draft

### Tests
Each behaviour once, at its layer. No fake Google provider in CI (rejected: a mock OIDC server in the stack, heavy for one button); the route-level and real-library tests carry the logic, the e2e only the hidden button and a made-up code.

### Review panel
`reviewer` · `security-reviewer`: a new identity provider, OAuth redirect and PKCE, account linking, a secret in the stack's environment · `qa-reviewer`: `security`; each callback failure needs a test that can fail · `ux-reviewer`: `ui`, a branded button on two undrawn screens. Then `verifier`.

### Risks, invariants and what to read first
- **An unset `env()` fails every CLI command**, the merge window's manual `supabase migration up` in another worktree too: `stack.sh` and `supabase/.env.local` must always define both variables (empty means off). CI has neither.
- **The shared stack** changes only in the orchestrator's window (T207's session paused); the owner's `.env` must hold the values before that restart.
- Auth's PKCE flow expires 300 s after the press (T092): longer at Google's screen gives the notice. Testing mode lets only test users in, and their consent lasts 7 days (no token is kept, so it only means asking again).
- Decision 3's residual. A change to the proxy or session cookies must keep the recovery callback working (gotchas, Web).
- Invariants 3 (no service-role key) and 14; the web holds no provider secret: the Google secret lives only in Auth's environment and the root `.env`, never under a `NEXT_PUBLIC_` name.
- Read: T214's and T092's briefs; `.claude/rules/{web,database}.md`; `docs/design/README.md`; `docs/process/gotchas.md`; `docs/references/supabase-local.md`; `docs/runbooks/local-stack.md`; Supabase's [Google login](https://supabase.com/docs/guides/auth/social-login/auth-google) and [identities](https://supabase.com/docs/guides/auth/identities) pages; Google's [unverified apps and testing](https://support.google.com/cloud/answer/15549945) page.

### Questions for the owner
1. **Create the Google OAuth client** (steps above). Needed only for criterion 11; the build can start once T214 is merged and this brief is approved.
2. **Accept decision 3's residual until T095**, and add "email confirmation on sign-up" to T095's entry? Recommended: yes.
3. **The button first**, above the email form with "או", on both pages? Recommended: yes.
4. **Always show Google's account chooser** (`prompt=select_account`), so a shared browser never signs in the wrong Google account silently? Recommended: yes.
5. **ADR-028** as decisions 1 to 6. Recommended: yes, approved with this brief.

### Owner approval
Needed: yes (`security`, `owner`; a new identity provider, ADR-028) · Given on: 2026-12-07, in chat ("Yes, start T215"), with the recommended answers: (1) the owner creates the Google OAuth client; (2) decision 3's residual accepted until T095 (its "email confirmation on sign-up" line is in T095's entry); (3) the Google button first, above the email form with "או", on both pages; (4) always `prompt=select_account`; (5) ADR-028 as decisions 1 to 6

---

## Build log — written by `builder`

**Steps 1, 2 and 3 done (commits d128ee4, e271118, and step 3's); step 4 not started.**

Probe facts (CLI 3.4.0, Auth v2.198.0; probe project `aibos_t215_probe`, ports 55340 to 55349, dummy values; removed, shared stack untouched; full list G1 to G8 in `docs/references/supabase-local.md`):
- `enabled` cannot take `env()` (the CLI refuses it). An unset or empty `env()` in `client_id` or `secret` is **not** an error for any command, but the literal text `env(...)` reaches Auth, and with `enabled: true` Auth then says `google: true`. So `enabled: true` in the file is wrong with the values absent.
- **Google can be off with the values absent**, through the CLI's own override `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` (env or `supabase/.env.local`; empty means false; it beats the file in both directions). Found by trying; not in the CLI reference. A CLI upgrade should re-check it (the stack's `google` line would show Auth disagreeing with `.env`).
- `/auth/v1/settings` needs no apikey; `external.google` true or false; Google off: `/authorize` is 400 JSON `validation_failed`. `/authorize` is a 302 to Google with `redirect_uri=http://127.0.0.1:<api port>/auth/v1/callback`, `scope=email profile`, `prompt` passed on.
- Errors: Auth 302s to our `redirect_to` with `error=...` put BEFORE our own query (`next`, `sb_flow_id` kept) and again in the fragment; a callback with no or unknown `state` never reaches us (303 to the site URL `/?error=invalid_request&error_code=bad_oauth_callback`). The redirect allow-list is enforced at the callback (a foreign `redirect_to` ends at the site URL).

Decisions: config `google.enabled` stays false; `stack.sh` (`load_google_env`, called by `load_stack_env`, so `up`, `down` and `status`) takes the two values from the shell or the root `.env`, exports both always (empty when off) and `..._ENABLED=true` only when both are present and match `[A-Za-z0-9._-]`; half-set or malformed means off (no failure; a note on the `google` line). New `google` health line compares Auth's settings with `.env`: a difference is a WARN with the restart advice, never FAIL (Auth reads the values at start; a FAIL would break `make verify` for others before the restart window). `supabase/.env.local` now also carries the three Google lines (gitignored, mode 600, checked). Values go into `mask.sed` and are never printed.

Step 3 (start action, callback, proxy, settings): `auth-settings.ts` (`isGoogleEnabled`: `GET /auth/v1/settings`, 3 s deadline, a good answer kept 30 s, an unreadable one 5 s, one read in flight; off or unreadable is false); `google.ts` (redirect URL, `isAuthorizeUrl`, `callbackNext`); `google-actions.ts` (checks `Origin`, Auth's settings, the proxy's down flag, then `signInWithOAuth` through the new `createOAuthStartClient`, which hides the session cookie and accepts writes, and `redirect`s only to Auth's own `/authorize`); `app/[locale]/auth/google/route.ts` on the recovery callback's helpers (`callbackParams`, `callbackFailure`, `createExchangeClient`); `isGoogleCallbackPath` beside the recovery one in `proxy-paths.ts` and `proxy.ts`. Failures go to `/sign-in?error=google|unavailable`; the pages do not read `error` yet (step 4). The start action's notice state is `GoogleStartState`, key `googleUnavailable` (step 4 adds the words).
Facts met while building: Auth's failure redirect has no `code`, so it is the plain "missing code" case; a missing or unknown `state` never reaches the route (303 to `/?error=...`), so the web's `/` may see `error=` and I did nothing about it (the brief does not ask). `redirect()` in a server action is a 303 in Next, but unit tests see 307, so the 303 is for the verifier to see on a running stack. A foreign but well-formed `Origin` is stopped by Next's Host check, then by Auth's allow-list (G8), not by this code.
Checks (step 3): `pnpm vitest run` on the 10 files touched (466 tests passed; mutations: no session-hiding, no proxy branch, no `leaveOnlyTheNewSession` each turned tests red), `make lint`, `make typecheck`, `make imports` (21 kept). `pnpm install --frozen-lockfile` only. Not run: `make test`/`integration`/`e2e` (the orchestrator said not; step 4).

Deviation: the brief says "`enabled` follow the variables"; it follows through the override, not `env()`. No migration, no new dependency.

Checks run: `uv run pytest tests/integration/test_stack_script.py -k "not status"`: 18 passed (13 new; two mutations of the script made 2 and 1 of them fail); `make lint` ruff half passed, the eslint half could not run (the worktree has no `node_modules`); `mypy` on the test file: no issues. **Not run locally (shared stack, T207 uses it):** the new `test_status_never_prints_the_google_values` and the old `status` tests; CI runs them. Not run: `make imports`, `make contracts`, the whole stages (steps 3 and 4 will).

Lines for the docs others own (T207): `gotchas.md`, Stack: "Google in `config.jsonc` is `enabled: false`; `make up` sets `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` only with both values in `.env`; an `env()` cannot decide `enabled`." `testing.md`: nothing yet. `CLAUDE.md`: nothing.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
