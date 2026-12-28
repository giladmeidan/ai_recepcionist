---
id: T215
title: Continue with Google on sign-in and sign-up: a new account or the existing one with the same address, through Auth's Google provider (ADR-028); shown only when the owner's Google client is in `.env`. The owner's real try (criterion 11) waits for the stack restart
group: upgrades
track: full
tags: security, ui, owner
depends: T214 merged (same screens and auth code; never side by side). The owner's Google OAuth client, for the real try at the end only
touches:
status: done
lane:
branch: task/T215-google-sign-in
pr: 103
done: 2026-12-07
waits:
spend:
---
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

**Steps 1 to 4 done** (commits d128ee4, e271118, 4756cbd, and step 4's). Not done: criterion 11 (the owner's real try) and the verifier's screenshots at 375 and 1280 px with Google on (criterion 9, `tasks/evidence/T215/`).

Probe facts (CLI 3.4.0, Auth v2.198.0, dummy values, probe project removed, shared stack untouched; full list G1 to G8 in `docs/references/supabase-local.md`): `enabled` cannot take `env()`; an unset or empty `env()` in `client_id` or `secret` is not an error but reaches Auth as literal text, and with `enabled: true` Auth says `google: true`. Google can be off with the values absent through the CLI's own override `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` (found by trying it; re-check on a CLI upgrade, in ADR-028). `/auth/v1/settings` needs no apikey; `/authorize` redirects to Google with `redirect_uri=http://127.0.0.1:<api port>/auth/v1/callback`; on an error Auth puts `error=` before our own query and in the fragment, and a missing or unknown `state` never reaches our route (303 to `/?error=...`).

Built. Step 2: `auth.external.google` (`enabled: false`), `stack.sh` `load_google_env` (shell or root `.env`, both variables always exported, `ENABLED=true` only when both are present and match `[A-Za-z0-9._-]`, never printed, masked, written to `supabase/.env.local`, a `google` health line that WARNs, never FAILs, when Auth and `.env` disagree), `.env.example`. Step 3: `auth-settings.ts` (`isGoogleEnabled`), `google.ts`, `google-actions.ts` (`startGoogleAction`), `createOAuthStartClient`, the callback `auth/google/route.ts` on the recovery callback's helpers, the proxy branch. Step 4: `google-button.tsx` (outline button, the mark as `public/google-g.svg`, pending state, divider "או"/"or"), `google-notice.tsx` (the `?error=` notice on `/sign-in` until the first form is submitted: a capturing `submit` listener, because the forms are separate components), `Google.*` messages (he and en), ADR-028, runbook, `apps/web/README.md`.

Decisions and deviations: the unreadable-settings answer is kept 5 s, a good one 30 s. The notice on `/sign-in` shows even with the button hidden. The "G" file (`public/google-g.svg`) is Google's own current mark, taken from the official sign-in assets zip (the Dark "no text" button, frame removed, viewBox cropped to the G, nothing else changed); my first file, a flat four-colour G written from memory, was the old mark and is replaced. It uses a `foreignObject` conic gradient: it renders in Chromium (checked); **Safari and Firefox are for the verifier or the owner to look at**. The e2e forged post reads the start action's id from `.next/server/server-reference-manifest.json` and posts the multipart a form would send; I checked the shape by hand against a `next start` of this build (Auth: the shared stack, read-only `GET /settings`): `{"error":"googleUnavailable"}`. `redirect()` in a server action is a 303 in Next but unit tests see 307: the verifier sees the 303 on a stack with Google on. Hebrew copy (`Google.*` in `he.json`) is a draft for the owner to approve.

Checks: `make lint`, `make typecheck`, `make imports` (21 kept), `make build` ok; `pnpm vitest run` in apps/web: 114 files, 3319 tests passed; earlier `test_stack_script.py -k "not status"`: 18 passed. NOT run: `make e2e` (the shared stack runs the old config; CI does), `make test`, `make integration` (the new `status` test in `test_stack_script.py` reads the shared stack: CI), `contract-check` (no route changed), `make verify`.

Lines for docs I did not touch (T207 owns them): `gotchas.md`, Stack: "Google in `config.jsonc` is `enabled: false`; `make up` sets `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` only with both `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_*` values in `.env`; an `env()` cannot decide `enabled`; a change needs the stack restarted." Web: "The Google callback `/auth/google` and the recovery callback are the two paths the proxy does not refresh (`proxy-paths.ts`) and `next dev` does not log (`next.config.ts`, `logging.incomingRequests.ignore`); a callback that reads a PKCE verifier or code must be added to both." `testing.md`: "`tests/e2e/google.spec.ts` follows what Auth's settings say: with Google off (CI) it checks the hidden button and the notice, with it on (an owner's laptop) the button and the redirect to `/authorize`; the real flow is the owner's try (`docs/runbooks/google-sign-in.md`); no mock Google." `docs/design/README.md`: "Auth pages: an optional 'Continue with Google' outline button (Google's mark first) above the form with an 'או' divider, shown only when Auth has Google on." `CLAUDE.md`, Commands: "`make up` turns Google sign-in on when both `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID` and `_SECRET` are in `.env` (guide `docs/runbooks/google-sign-in.md`)."

Review fix pass (one commit after a50f496): the dev request log ignores `/auth/google` too (`next.config.ts`, tests); `google.spec.ts` follows Auth's `/settings` (off: hidden button and notice; on: button and a redirect to `/authorize`, never followed; the real reply to a made-up code is the verifier's S step); the start action also needs `Origin`'s host to equal `x-forwarded-host`, else `Host` (as the chat relay does), with a real-library test and a stubbed-library test (`google-actions.test.ts`: a non-`/authorize` address, an error, a throw); the pages do not wait on Auth when the proxy knows it is down; `env_file_val` takes the last non-empty value; the divider is `aria-hidden`, the button border is the `muted-foreground` token, the G is 20 px with a 10 px gap; the runbook row for a wrong client secret; ADR-028 line on `email_verified`. Not run: `make e2e` (still), so the "on" group of `google.spec.ts` has never run.

Proposed `BEFORE_PILOT.md` entries (the orchestrator decides): (1) *Hosted Google sign-in*: publish the OAuth app to production, brand verification, the hosted redirect URI and Auth's allow-list entry, `Secure` cookies; trigger: before hosting. (2) *A bad `state` lands on `/?error=`*: Auth sends a missing or unknown state to the site URL, so the home page sees `error=invalid_request`; show a notice or redirect to `/sign-in?error=google`; trigger: when the home page becomes a real page. I judge it small (only a stale or tampered return gets there), so one line is enough.

---

## Review — one round

All four on a50f496, in parallel; findings recorded by the orchestrator (the panel did not edit this file). One fix pass: e516baa.

### Code — `reviewer` (changes needed → fixed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| 1 | major | `next.config.ts` | `next dev` logs `/auth/google?code=…&sb_flow_id=…&error_description=…` (criteria 6, 8) | fixed in e516baa |
| 2 | major | `tests/e2e/google.spec.ts` | assumes Google off; every local `make e2e` fails after the restart with the owner's values | fixed in e516baa (follows `/auth/v1/settings`) |
| 3 | minor | runbook | no row for a wrong client secret | fixed in e516baa |
| 4 | minor | `google-actions.ts` | a foreign `Origin` not refused by our code (criterion 3) | fixed in e516baa (same as QA 2) |
| 5 | minor | sign-in/up pages | wait up to 3 s on `/settings` when Auth is known down | fixed in e516baa |
| 6 | minor | `stack.sh` `env_file_val` | first (empty) definition hides a later value | fixed in e516baa |

### Security — `security-reviewer` (ready)
1 minor: the dev log leak (= code 1, fixed). Note: `email_verified` on a non-Gmail Google account reflects confirmation at creation, so a former holder of an address could link: line in ADR-028, revisit at hosting (fixed in e516baa). Note: local cookies do not separate ports (pre-existing, local only; no change).

### QA — `qa-reviewer` (changes needed → fixed)
14 mutations, 13 red. Major 1: e2e off-only (= code 2, fixed). Major 2: no foreign-`Origin` test (fixed in e516baa: host check + real-library and unit tests). Minors: action-level `isAuthorizeUrl`/error/throw tests (fixed, `google-actions.test.ts`); vacuous hostile-`next` e2e (removed); status test asserts the `google` line, the G file exists (fixed); stub/real-library row overlap (accepted).

### UX — `ux-reviewer` (ready)
Looked at the real button against a fake Auth settings server, he/en, 375/1280. Minors: faint border and G 18 px/8 px gap (fixed: `border-muted-foreground`, 20 px, `gap-2.5`, Google's official G); divider `role=separator` with text (fixed: `aria-hidden`); notice look and jump on submit (not fixed, accepted). Hebrew `Google.*` wording is a draft for the owner.

---

## Verification — written by `verifier`

Run on commit 56b97bb, on a PROBE stack (project `aibos_t215_verify`, ports 55340-55346, dummy Google client values, Auth site URL `http://127.0.0.1:3187`) with this branch's `next build` + `next start` on port 3187; shared stack untouched (`docker ps` before and after: only the five `ai_recepcionist` containers); probe, volumes, network and web server removed. Evidence in `tasks/evidence/T215/`. The `review/` screenshots of the UX reviewer were replaced by mine (six files).

| # | Result | Evidence |
|---|---|---|
| 1 | not run by me (off path; CI) | needs the shared stack's old config. The "on" side was seen: probe `/auth/v1/settings` says `"google":true` and the page shows the button |
| 2 | PASS | `criterion2-start-action.txt`: a plain form POST of the page's own form answers `HTTP/1.1 303 See Other`, `Location: http://127.0.0.1:55340/auth/v1/authorize?provider=google&redirect_to=…/auth/google?next=/businesses&sb_flow_id=<id>&code_challenge=…&code_challenge_method=s256&prompt=select_account` (he: `/auth/google`, en: `/en/auth/google`). Auth's own answer: `302 https://accounts.google.com/o/oauth2/v2/auth` with `redirect_uri = http://127.0.0.1:55340/auth/v1/callback`, `prompt=select_account`, `scope=email profile` (the probe's API port; 54321 on the shared stack). Not followed further. Note: the JS client's fetch post gets `200` + `x-action-redirect` (Next's own protocol); the real 303 is the no-JS form post |
| 3 | PASS (partly L's) | verifier cookies `HttpOnly; SameSite=lax; Path=/` on the 303, no session cookie. A missing `Origin` gives the "isn't available" notice, no Location, no cookie. A foreign `Origin` (`https://evil.example`) is refused by Next itself with a 500 "Invalid Server Actions request" before our action runs (web log), so no Auth call, but it is not the notice (see findings) |
| 4 | not shown (needs a real Google code) | unit/real-library tests; criterion 11 is the owner's |
| 5 | PASS | `criterion5-callback-failures.txt`, `criterion3-5-6-7-callback-and-action.txt`: real probe Auth. A made-up code: Auth redirects to our route with `error=server_error&error_code=unexpected_failure` and the route answers `307 /en/sign-in?error=google#`, `cache-control: private, no-store`. Cancel (`error=access_denied`): same 307. A made-up `code` straight to our route with the verifier: same 307 and the verifier cookies expired (`Max-Age=0`); no verifier: same; repeated `code`, empty `sb_flow_id`, a flow id of another shape: same. A signed-in user hitting the cancel callback: session cookie unchanged, no `Set-Cookie` (`unlisted-checks.txt`). Not run: Auth down/slow/429 at the callback, used code |
| 6 | PASS (start action) / partly (callback) | hostile `next` (`//evil.example`, `/\evil.example`, `https://evil.example`) in the start action gives `next=/businesses` in `redirect_to`; a good `next=/businesses/abc` is kept. In the callback the hostile values were tried only on failure paths (all land on `/sign-in?error=google#`); the success path with a hostile `next` needs a real code (unit tests). Web log lines seen: `[web] google callback: AuthApiError code=flow_state_not_found status=404` and `AuthPKCECodeVerifierMissingError code=pkce_code_verifier_not_found status=400`: no code, flow id, address or `error_description` |
| 7 | PARTLY | HEAD on the callback: `405 Method Not Allowed`. The proxy's no-refresh paths were not observed from outside (unit tests) |
| 8 | PASS (S part) | `criterion8-build-search.txt`: build made with both dummy variables exported; `grep -rl` over all of `apps/web/.next`: `dummy-secret-T215` 0 files, `dummy-client-id` 0 files (control string `google-g.svg`: 41 files); the web log holds neither. Only committed hit: the builder's probe note in `docs/references/supabase-local.md:132` (dummy values, documented). Not verified by me: `make up` / `make status` masking and `make secrets` (would touch the shared stack; CI/integration) |
| 9 | PASS | six screenshots: `he-sign-in-1280.jpg`, `he-sign-in-375-notice.jpg` (notice above the button), `en-sign-in-1280.png`, `en-sign-up-375.png`, `en-pending-375.png` ("Opening Google…", button disabled, the action held: two presses made one post), `he-focus-1280.png` (Tab: language switch, then the Google button, 2 px green outline). In all 8 page/locale/width combinations (he/en, sign-in/sign-up, 375/1280): the G image loaded (naturalWidth 20, Chromium), `dir` rtl/ltr right, no horizontal overflow. Not seen: Safari and Firefox rendering of the G (foreignObject gradient); the sign-up page in Hebrew and the empty/error states on sign-up were looked at only by DOM, not by image |
| 10 | PASS (probe) | `criterion10-password-and-code.txt`: sign-up, password sign-in and emailed-code sign-in (code read from the probe's Mailpit) each land on `/en/businesses` with one session cookie. Recovery not exercised |
| 11 | not done, as instructed (owner's) | no real Google client was used |

Unlisted things tried: (a) a signed-in user opening the cancel callback keeps the same session; opening `/en/sign-in` signed in stays on the sign-in page (pre-existing behaviour, not Google's); (b) Auth's gateway paused: after the 30 s settings cache the page answers 200 in 3 s with no Google button and the email form (`unlisted-checks.txt`); (c) while Auth was paused, a press on the button hung the navigation to `/authorize` (the page stays on the form, pending).

Findings and oddities, in full:
1. My own slip: I pressed the button in the built-in browser once before the gateway was paused, and the browser followed the redirect to `accounts.google.com` with the dummy client id (a request to Google's public page, no account, no data sent beyond the dummy id). I left that page at once. Later checks used Playwright with Google blocked.
2. The first no-JS form POST in he returned `200` (a re-rendered page, no redirect) once; five later he/en posts all returned 303. Not reproduced; cause unknown (possibly the first request after the earlier fetch-style post). Worth a look if an e2e flake shows.
3. A foreign `Origin` ends in Next's own 500 "Invalid Server Actions request", not the unavailable notice criterion 3 describes; the builder's own host check is therefore never reached for a different host. No security impact seen (nothing is sent to Auth); the wording of criterion 3 is stricter than what happens.
4. `x-action-redirect` / 303: see criterion 2.

Definition of done (`docs/process/definition_of_done.md`): not walked line by line by me; CI's gate, `make verify` and `make e2e` (Google off) are not rerun here. Lines I can say are not met by evidence of mine: criterion 4 and the success path of 6 have unit evidence only; criterion 11 and the Hebrew copy approval are the owner's.

---

## Outcome — written by the orchestrator

- Pull request: [#103](https://github.com/giladmeidan/ai_recepcionist/pull/103). Criteria 1-10 met (2, 3, 5, 8-10 seen on a probe stack with Google on; 1 and 10's e2e in CI; 4 and 6's success path by real-library tests). **Criterion 11 (the owner's real try) is open**, after the orchestrator's shared-stack restart.
- Deviations: `enabled` cannot read `env()`, so `make up` sets the CLI's undocumented `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` (ADR-028: re-check on a CLI upgrade). A foreign `Origin` is refused by Next itself (500) before our host check; no Auth call either way.
- Proposed for `BEFORE_PILOT.md` (orchestrator edits it): T095's entry already holds hosted Google (production publishing, brand verification, hosted callback, allow-list); add `Secure` cookies there, and the `email_verified` caveat for non-Gmail Google accounts (ADR-028). New, trigger "when `/` becomes a real page": a bad OAuth `state` lands on `/?error=invalid_request` (Auth sends it to the site URL); redirect to `/sign-in?error=google`.
- Proposed lines for files T207 holds, from the Build log: `gotchas.md` Stack (`enabled: false` + the ENABLED override; restart to apply) and Web (`/auth/google` and `/auth/recovery` are the two paths the proxy does not refresh and `next dev` does not log: `proxy-paths.ts`, `next.config.ts`); `testing.md` (`google.spec.ts` follows Auth's settings; no mock Google); `docs/design/README.md` (optional Google outline button above the form with "או"); `CLAUDE.md` Commands (`make up` turns Google on with both values in `.env`; guide `docs/runbooks/google-sign-in.md`).
- Proposed `HANDOFF.md` line: "**Sign in with Google (T215).** With the owner's Google client in `.env` and the stack restarted, `/sign-in` and `/sign-up` offer 'המשך עם Google'; an address with an account lands in that account. Guide: `docs/runbooks/google-sign-in.md`. Owner's try open."
- Owner, still to see: the Hebrew `Google.*` wording; the G in Safari/Firefox (Google's official gradient mark, checked in Chromium only).
- Docs changed because of what we learned: `docs/references/supabase-local.md` (G1-G8), ADR-028, `docs/runbooks/google-sign-in.md`.
