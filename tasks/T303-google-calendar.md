# T303 — Connect your Google Calendar

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `schema` `security` `ui` `owner` |
| Depends on | T301 (merged); **T315 merged first** (it holds the migration slot and changes the same booking files) |
| Branch | `task/T303-google-calendar` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On a new "חיבורים" page the owner connects the business's Google Calendar, sees it healthy and what it can do, and from then on bookings made in the playground and through the WhatsApp simulator land in the real calendar; she can disconnect, and an expired or revoked connection says "reconnect" while the receptionist takes a message instead of booking. Serves Phase 3 exit criteria 1 (calendar without developer help), 2 (a booking in the real Google Calendar; a second attempt refused; a retry never double-books, CI on a fake Google) and 5 (audit, zero cross-tenant leaks). Product plan IN-1, IN-2, BB-7, 8.2; ADR-014, ADR-030 "Revisit when"; phase-3-plan §5 "T303".

### In scope
- **Connection credentials, a reusable scheme (ADR-033)** in `aibos_api.core` (no module import, so T318's `channels` stores its WhatsApp token the same way): AES-256-GCM (`cryptography`, declared directly; today only transitive), associated data binding the ciphertext to its business, connection and purpose (a ciphertext copied to another row does not open); a key id stored with each ciphertext; current key plus at most one previous key accepted for reading. The key is `CONNECTION_CREDENTIALS_KEY`, a per-machine secret made once by `make up` in `~/.config/aibos/` (T020's pattern) and written into the root `.env`, so every worktree and both processes share it. Never in the database, a log, an error, an audit row or an API answer. A missing key: connecting is "not set up on this machine"; a key that cannot open a stored secret: the connection "needs reconnect", never a crash. Rotation is documented in the ADR; a rotation command waits (proposed `BEFORE_PILOT`).
- **Tables (one migration, after T315's):** `integrations` (the overview's name): one Google Calendar connection per business; status (`connected`, `needs_reconnect`), granted scopes, capabilities (IN-2, BB-7), connected-by user, last check and its code; no secret. Credentials in a table of their own, readable only by owner and administrator members and the job principal (PostgREST exposes `public`, so a viewer must not even get the ciphertext). Pending connect attempts: state hash, the PKCE verifier encrypted, user, business, return locale, expiry ≤ 10 min, single use; a new start replaces the business's earlier attempt. Booking claims (ADR-030's residual, BEFORE_PILOT T301): a claim taken in phase A for the slot's range; the database refuses a claim that overlaps a live claim of the same business; released or kept in C; a stale claim (older than the call's bound) no longer blocks. RLS and an isolation row for each table; every new `aibos_job` write grant listed (T043).
- **OAuth connect, through the web (ADR-034).** `POST …/integrations/google-calendar/connect` (owner, administrator) stores an attempt and answers Google's authorization address: scopes `calendar.events.freebusy` + `calendar.events.owned` (plus `openid email` if Q2 is yes), `access_type=offline`, `prompt=consent`, a random `state`, PKCE S256 if step 1 confirms Google accepts it for a Web client; no `include_granted_scopes`. A server action redirects (303) only to `https://accounts.google.com/`. Google returns the browser to the **fixed redirect URI `http://127.0.0.1:3000/auth/google-calendar`** (`GOOGLE_CALENDAR_REDIRECT_URI`, this default), a web route handler (GET only; HEAD 405; `no-store`; `Referrer-Policy: no-referrer`; the proxy neither redirects nor refreshes on it, like T215's callback). It posts `code` and `state` with the user's own token to the API, which checks the attempt (same user, still owner or administrator, unexpired, unused), exchanges the code server-side, checks Google's `scope` answer holds both scopes (granular consent lets the owner untick one) and a refresh token came back, stores it encrypted, writes the connection and `integration.connected` (ids and codes only), and the browser lands on the card in the attempt's locale with the code gone from the address. The access token lives in process memory only (each process refreshes on its own); it is never stored.
- **Google adapter** behind `CalendarPort` (no new operation): free/busy on `primary`, `events.insert` with the id from the booking key, `sendUpdates=none`, no attendees, IANA `timeZone` on every call; `events.get` for the read-back; 409 → `DUPLICATE_ID`; 403/429 rate limits → backoff within ADR-030's bound, then `UNAVAILABLE`; `invalid_grant` (expired, revoked) → the connection is marked `needs_reconnect` by whichever process saw it, and the call fails as unknown/unavailable. Capabilities: `provider="google"`, `refuses_overlap=False`. Calls go through an injected `httpx` client, so a **fake Google** (token, free/busy, insert, get, revoke; scripted `invalid_grant`, 409, 429, 5xx, timeouts, a partial `scope`) serves every test. No test reaches Google.
- **Which calendar a business has, in the API and the worker.** `CalendarDirectory` asks per turn, under the caller's scope (user or `aibos_job`): a `connected` Google connection wins; else the demo calendar when its flag is on; else none. Nothing is cached across a disconnect or a mark: a change made in one process is seen by the other's next turn. `create_booking` takes the claim (above) when the adapter does not refuse overlaps. `GET /brain`'s `calendar` gains `google` and `needs_reconnect`; T301's settings line shows them.
- **Playground right to write (ADR-030 S3, BEFORE_PILOT T301):** on a Google calendar only an owner or administrator books from the playground; for an operator or viewer the chat has no calendar and she takes a message (Q6). The demo calendar keeps today's rule.
- **"חיבורים" page** `/businesses/<id>/integrations` and its sidebar entry (Integrations canvas): the header and its line about secrets; the Google Calendar card: status (connected, needs reconnect with "חיבור מחדש", not connected with "חיבור ל-Google"), the account address (Q2) and "יומן ראשי", what she can do (check free times, book) and what is not supported (cancel and move), the line that events carry the service and the customer's name (ADR-030), the last check; "בדיקת חיבור" (a live refresh and a one-day free/busy, which updates the status) and "ניתוק" (ConfirmDialog; revokes at Google best-effort, deletes the secret, `integration.disconnected`). Owner and administrator act; operator and viewer read. Connect errors (cancelled at Google, missing permission, expired attempt, another user's link) show a notice in plain Hebrew. A local client not set: the card says so, no button.
- **T307 gate** `calendar` (Q3): fails when the draft's configuration has booking on and the Google connection needs reconnect; `snapshots` reads `integrations` (read), contract and overview updated.
- Docs: ADR-033, ADR-034, `docs/references/google-calendar.md` re-verified, runbook `docs/runbooks/connect-google-calendar.md` (the owner's Google steps, weekly reconnect, `redirect_uri_mismatch`, `access_denied` for a non-test user), overview (§2 to §5, ports), `docs/design/README.md` ("Integrations as built"), one `CLAUDE.md` line.

### Out of scope
Choosing a calendar other than `primary` (needs a calendar-list scope); cancel, move, edit, attendees, invites; watching or syncing changes; periodic health checks ("רצות כל 5 דקות"); the WhatsApp card (T318); a key-rotation command; orphan-event reconciliation (Q5); Google verification or production publishing (T406); a model, prompt or tool-text change. From the Integrations canvas, left out (not drawn disabled): the phone-line card, the health table and "פרטים טכניים", "בשלב הבא" (WhatsApp, CRM, Outlook), the header's "חיבור ספק", "תורים חוזרים", the calendar name "תורים".

### Steps (each a commit with the checks of what changed green)
1. **Re-check against `main` after T315 merges**, before any code: `integrations/{demo_calendar,calendars,calendar_port}.py`, `tools/{validation,service,booking,chat,pinned}.py`, `receptionist/router.py` (`_calendar_of`), the worker's `CALENDAR_DEMO` and its calendar wiring and turn job, `core/settings.py`, `app.py`, ADR-031/032, T043's grant list, the newest migration's timestamp, the isolation matrix. Re-verify the reference (scopes, PKCE for a Web client, refresh answer, revoke, granular consent); write ADR-033 and ADR-034 drafts. A finding that changes this brief: stop and ask.
2. Credentials scheme, `make up` key, the migration, RLS, isolation, job grants. The panel may review the migration now.
3. Fake Google, the adapter, the directory (API and worker), the claim, the playground right.
4. Routes, web callback, "חיבורים", sidebar, settings line, the gate, e2e. **Owner-look checkpoint** behind `make start` (he, 390 and 1280 px, `tasks/evidence/T303/`).
5. Runbook and docs; the orchestrator's restart window if `make up` changed; the owner's real connect (criterion 16).

### Acceptance criteria (CI: in `make verify` · V: verifier on the running app · O: owner on the laptop)
1. A stored secret is ciphertext; it opens only with its key and its own row's binding (moved to another business or connection: refused); a previous key still opens; a wrong or missing key marks `needs_reconnect`. (CI: U, I)
2. No token, code, state, verifier, ciphertext, key or client secret in any API answer (the OpenAPI schema has no such field), log line, audit row or error; the web build holds no dummy client secret or key (verifier searches `.next`); `make secrets` passes. (CI: U, I, C · V)
3. Connect, happy path on the fake Google: the attempt, the callback, both scopes granted → `connected`, one encrypted secret, `integration.connected`, the card shows connected and capabilities, the address bar holds no code. (CI: I, E)
4. Callback refused, nothing stored, a notice shown: another user's state (CSRF), an unknown, expired or used state, a user no longer owner or administrator, `error=access_denied`, a scope unticked, no refresh token, Google's token endpoint failing. HEAD 405; signed out → sign-in. (CI: U, I, E)
5. Operator or viewer: connect, check and disconnect 403, card read-only; a stranger 404; business B's id from A's session 404; B's user cannot read A's `integrations`, credentials, attempts or claims, through the API or directly as `authenticated`; a viewer of A cannot read A's credentials directly. (CI: I, T)
6. Playground, Google connected (fake): she offers free times read from Google's free/busy, books after the yes; one `bookings` row, one event inserted with the key's id, `timeZone` and `sendUpdates=none`; "booked" only after the insert answered. (CI: I, E · V)
7. **From the worker** (job principal, T315's turn path or the simulator): the same booking reads and opens the secret, refreshes, checks free/busy and inserts, with no network; `invalid_grant` there marks `needs_reconnect`. (CI: I)
8. Retry after a timeout or a 409: read back by id, one event, one row. Two chats racing for overlapping slots: one booked, the other `slot_taken`, one event. A stale claim does not block. (CI: I)
9. Expired or revoked (`invalid_grant`) during a turn: never `booked`; she offers a message; the card says "reconnect"; the next turn offers no booking; reconnecting restores booking. (CI: I, E)
10. Disconnect: secret deleted, revoke attempted (its failure still disconnects), `integration.disconnected`; the next turn in either process has no Google calendar (demo or none). (CI: I, E)
11. With Google connected, an operator or viewer chatting in the playground cannot book; owner and administrator can. (CI: I)
12. "בדיקת חיבור": healthy → last check updated; `invalid_grant` → `needs_reconnect`; Google down → not marked reconnect, the check shows unavailable. (CI: I, C)
13. Publish gate `calendar`: booking on and needs reconnect → fails with its reason; booking off, or no connection → passes; rollback never gated. (CI: U, I, C)
14. "חיבורים" in he (RTL) and en, 390 and 1280 px, every state (connected, needs reconnect, not connected, not set up, each connect notice), keyboard reachable; ConfirmDialog for disconnect ignores Escape while busy (BEFORE_PILOT T216); no hard-coded string; the sidebar shows "חיבורים". (CI: C, E · V)
15. The adapter's free/busy and create keep both 2027 clock changes of `Asia/Jerusalem` right (fake Google checks offsets and zone). (CI: U)
16. **Owner, manual, on the laptop with the real Google test account**: connect from `make start` (the unverified-app screen, both permissions); book in the playground; see the event in Google Calendar at the right time; then remove the app's access at Google's account permissions page and try to book again: she takes a message and the card says "reconnect"; reconnect; disconnect. Evidence in `tasks/evidence/T303/`: screenshots of the card in each state, the playground reply and the Google Calendar event (secrets and the address masked), and the verifier's SQL lines (the `bookings` row with its event id, the connection's status, the audit events). (O, V)

### Files likely touched
- `supabase/migrations/` (one file, or two as T301 split its job policy); `scripts/stack.sh`, `scripts/start.sh`, `.env.example`, `Makefile` only if a target changes; `pyproject.toml` (contracts), `apps/api/pyproject.toml`, `uv.lock`.
- API: `core/{credentials.py (new),settings.py}`; `modules/integrations/` (new `google_calendar.py`, `google_oauth.py`, `connections.py`, `router.py`, `fake_google.py`; `calendars.py`, `calendar_port.py`, `demo_calendar.py`); `tools/{booking,chat,pinned,service,validation}.py`; `receptionist/router.py`; `brain/{router,models}.py`; `snapshots/{gates,service}.py`; `audit/service.py`; `app.py`; `apps/workers/src/aibos_workers/` (calendar wiring).
- Web: `app/[locale]/businesses/[id]/integrations/` (new), `app/[locale]/auth/google-calendar/route.ts` (new), `proxy-paths.ts`, `components/app-sidebar.tsx`, new `components/integrations-*.tsx`, the settings calendar line, the publish gate label, `api/` and `business/` helpers, `messages/{he,en}.json`.
- `packages/api-contracts/` (generated). Tests: `apps/api/tests/test_{credentials,google_calendar,google_oauth}.py`, `tests/integration/test_{integrations_routes,google_booking,worker_google}.py`, `tests/tenant-isolation/{test_isolation_matrix,test_schema_self_check}.py`, `tests/e2e/integrations.spec.ts`, `tests/integration/test_stack_script.py`, web unit tests.
- Docs: `docs/decisions/{ADR-033,ADR-034,README}.md`, `docs/references/google-calendar.md`, `docs/runbooks/{connect-google-calendar,README}.md`, `docs/architecture/overview.md`, `docs/design/README.md`, `CLAUDE.md`.

### Tests
U unit · I integration (real Postgres, fake Google) · T tenant isolation · C component · E e2e (scripted model; the API's fake Google on only with `GOOGLE_CALENDAR_FAKE=1` and an explicit `APP_ENV=local`, refusing to start otherwise; the test reads `state` from the connect answer and opens the callback itself, skipping only Google's own page) · O owner.
- As in the criteria. Rejected, simpler: e2e seeding the connection row (nothing would prove the callback, the locale return and the notices in a browser).
- **No real Claude call, no eval, no recording: cost cap 0 USD.** No prompt or tool text changes; if one turns out to be needed, the builder stops (it makes the task `ai`, Haiku only, recordings ≤ 0.25 USD with the orchestrator's go). Google's Calendar API is free (reference, "Cost").

### Review panel
- `reviewer`: always.
- `security-reviewer`: OAuth and `state`, the first secret at rest and its key, new RLS tables and `aibos_job` grants, a public-ish callback, the playground's right to write.
- `qa-reviewer`: `schema` `security`; many refusal paths, the race and the claim, the worker path, the fake Google's fidelity.
- `ux-reviewer`: full-track `ui`; a new page against the canvas, its states, RTL and phone width.

### Risks, invariants and what to read first
- Invariants 1–3, 7–9, 13–14 (and 15–16 untouched). No transaction or lock is held during a Google call, including the token refresh (ADR-030 decision 6); a refresh that marks `needs_reconnect` writes in its own short transaction.
- The access token cache must be keyed by connection and dropped on disconnect, or a disconnected calendar keeps booking in the other process.
- Revoking at Google removes every scope the user granted the project (web-server OAuth docs), sign-in's included: harmless (sign-in keeps no token), stated in ADR-034.
- Testing mode: refresh tokens die after 7 days, so the owner reconnects weekly; that is criterion 9's real path.
- Read: `docs/plan/phase-3-plan.md` (§1, §4, §5 "T303"), ADR-014, 020, 021, 028, 030, 031, 032; `docs/references/google-calendar.md`; `tasks/T301-book-in-playground.md`, `tasks/T215-google-sign-in.md`; `docs/design/README.md` and `docs/design/screens/Integrations.dc.html`; `docs/process/testing.md`.

### Questions for the owner (the build follows each recommendation unless the owner says otherwise)
1. **Second Google client or the sign-in one?** Recommended: a second Web client "aibos-calendar-local" in `aibos-local`, its values in `GOOGLE_OAUTH_CLIENT_ID/SECRET` (ADR-028 decision 5 and `.env.example` already say so; the Auth secret stays out of the API and worker; separate redirect lists and token limits). Free, two minutes, no new account. Reuse works too: copy the sign-in values into those two names. The build is the same either way.
2. **Show the connected account's address on the card** (adds `openid email`, not sensitive)? Recommended yes: you see at once that the test account, not your personal one, is connected.
3. **The publish gate:** recommended it fails only when booking is on and the connection needs reconnect; with no calendar she already takes messages and the settings line says so.
4. **T043:** new `aibos_job` write grants (the connection's status, booking claims) keep ADR-018/020's residual until the worker's own login. Recommended: accept again.
5. **Orphan events** (a process dying between Google's insert and the row): recommended to move reconciliation to "before the pilot"; the event shows in Google's free/busy, so it cannot be double-booked, and a retry heals it.
6. **Playground on a real calendar:** recommended only owner and administrator book (ADR-030 S3).

### Owner approval
Needed: yes (`schema`, `security`, `owner`). Owner's Google steps, after approval: (1) Google Auth Platform → Data Access: add `…/auth/calendar.events.freebusy` and `…/auth/calendar.events.owned` (Testing needs no verification); (2) Clients: per Q1 create the Web client, or edit the sign-in one; Authorized redirect URI exactly `http://127.0.0.1:3000/auth/google-calendar`; (3) its ID and secret in the main checkout's root `.env` as `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`, never committed or pasted in a chat; (4) the test account stays a test user; (5) after the merge, criterion 16. Cost: nothing. Given on: 2026-12-11, as written (all six recommendations).

---

## Build log — written by `builder`

**Step 1 findings (2026-12-12, on `main` after T315).** No finding changes scope or a criterion. Where T303 plugs in:
`CalendarDirectory` (`integrations/calendars.py`) caches one calendar per business forever and `calendar_for` is sync: it
becomes a per-turn async lookup under the caller's scope; its two callers are `receptionist/router.py:_calendar_of` (user
scope; also the playground right, via `identity.require_role`) and the worker's `whatsapp.py:handle_whatsapp_turn.calendar`
(`context.side_transaction`, aibos_job); `brain/router.py:get_brain` calls `calendar_for` sync and must await it;
`BrainView.calendar` is `Literal["demo","none"]`. The claim goes in `booking.execute_calendar_tool` A (when
`not capabilities.refuses_overlap`), released or kept in `_confirm_and_write` C; stale after `BOOKING_SECONDS`.
The gate: `snapshots/gates.py` (`GateId`, `GATES`, `GateInputs`) fed by `snapshots/service.py:_draft`; the snapshots
import contract (root `pyproject.toml`) forbids `integrations` today. The job grants are pinned in
`tests/tenant-isolation/test_schema_self_check.py` (`JOB_GRANTS_T315` pattern) and recorded in `BEFORE_PILOT.md` T043;
the credentials' owner/administrator policy is not the membership shape, so it joins `PINNED_POLICIES`. Files outside the
list: `tests/tenant-isolation/{conftest,test_job_isolation}.py`, `apps/web/src/components/sidebar-items.tsx`.
Reference re-verified: both scopes right (each covers one call only); refresh returns no new refresh token; revoke drops
every grant of the project; `sendUpdates` defaults to `externalOnly`; PKCE for a Web client undocumented (S256 advertised): kept, proven at criterion 16 (ADR-034 d4).

**Step 2 (2026-12-12).** `core/credentials.py` (ADR-033: AES-256-GCM, AAD `aibos-credential/v1|biz|conn|purpose`, `not_configured`/`unreadable`, `SecretStr` out) and the settings (key, Google client, redirect URI, fake flag). `make up` makes `~/.config/aibos/credentials-<project>.env` once and writes the key into `.env`; `status` WARNs only. Migrations `20261212120000_integrations.sql` (four tables, `btree_gist` in `extensions`) and `..._integrations_job_policy.sql` (split as T301's), applied to the shared stack (orchestrator's go).
Decisions: writes on `integrations` and all of credentials and attempts are owner/administrator IN THE POLICIES (pinned), not only in the service; an attempt row must name `auth.uid()`. A claim is live for a lease `[created_at, lease_ends_at)` ≤ 60 s (= `BOOKING_SECONDS`, pinned by a test): exclusion on business `=`, slot `&&`, lease `&&`, booking key `<>` (a retry never meets its own claim); `released` empties the lease, `kept` lets it run out (covers Google's free/busy lag). Step 3 must take the claim BEFORE its free/busy re-read.
Deviations: `provider` is a shape check, not `in ('google_calendar')` (the matrix's id case needs a second row per business; uniqueness per provider stays). Outside the list, forced by the change: `test_settings.py` (field set; its sentinel moved to an Auth key), `test_audit.py` (pinned names), `tests/integration/test_job_role.py` (baseline leaves the job file out; job ACL list).
Commands: `pytest test_credentials.py test_settings.py test_audit.py` 136 passed; `pytest test_stack_script.py test_google_booking.py test_job_role.py` 97 passed; `make lint`, `make typecheck` (mypy: no issues in 276 files), `make imports` (23 kept, 0 broken) green; `make test` 3333 passed, 1 skipped (+ web 4162, ui 278, contracts 5); `make tenant-isolation` 1379 passed, 1 failed (a T009 plant made `extensions`, which the migration now makes: fixed to `if not exists`; `test_schema_self_check.py` re-run 151 passed).
Open: claims are never deleted (clean-up for BEFORE_PILOT); `.env` of other worktrees gains the key at their next `make up`.

**Step 3 (2026-12-12).** `google_oauth.py` (scopes freebusy + events.owned + `openid email`, offline, consent, PKCE S256 with the secret, email from the ID token), `google_calendar.py` (the `CalendarPort`: free/busy and insert on `primary`, `sendUpdates=none`, IANA `timeZone`, id from the key, 409 → `DUPLICATE_ID`, rate limits backed off then `UNAVAILABLE`, `invalid_grant` marks; access tokens in memory per connection id + secret identity), `fake_google.py` (an httpx transport, scriptable failures, checks offsets against the zone: both 2027 changes pass), `connections.py` (`GoogleCalendars`: `start_connect`, `finish_connect`, `check`, `disconnect`, `lookup`, `mark_needs_reconnect`, `read`/`status`; refusals are `ConnectRefused(code)`, `NotConnected`, `AppError` 404/403). `CalendarDirectory.prepare` is per turn under the caller's scope (API and worker); booking takes a claim in A when the calendar does not refuse overlaps, settles it in C.
Decisions: needs_reconnect, "not set up here" and a non-writer with Google connected all give NO calendar, never the demo one (criterion 9's next turn has no booking tool even with `CALENDAR_DEMO=1`); a non-writer never reads the secret, so cannot cause a false mark. A reconnect replaces the row under a new id and never revokes. A demoted user's callback is `unknown_state` (RLS hides the attempt). `check` marks and logs like a booking's mark.
The fake: `GOOGLE_CALENDAR_FAKE=1` with an explicit `APP_ENV=local` (settings refuse it otherwise); no Google client id or secret needed (a fake client is used), `CONNECTION_CREDENTIALS_KEY` is. Codes are stateless, so ANY process's fake accepts them: **step 4's e2e** intercepts `https://accounts.google.com/**`, reads `state` and `code_challenge` from that URL, and opens `<redirect_uri>?code=fakecode.<code_challenge>&state=<state>` (`fakecode.<challenge>.partial` or `.norefresh` for those refusals; `?error=access_denied&state=<state>` for a cancel). `fake_google.callback_for(url, grant=...)` builds the same in Python.
Deviations: service-layer connect/check/disconnect tests sit in `test_google_booking.py` (no routes yet). Outside the list, forced: `apps/workers/tests/test_whatsapp_turn_job.py` (its fake session must answer the lookup), `apps/web/src/api/brain.ts` (the widened contract; the type keeps `demo|none` as `toBrain` already does until step 4). The worker's Google httpx client lives as long as the process. `BrainView.calendar` says `google` even where this machine has no key (the row is what is known).
Commands: `pytest test_google_oauth.py test_google_calendar.py` 29 passed; `pytest test_google_booking.py test_worker_google.py` 37 + 3 passed (the race test fails with the claim switched off); `make lint`, `make typecheck` (mypy: no issues in 282 files; web OK), `make imports` (23 kept, 0 broken), `make contracts` green; `make test` 3362 passed, 1 skipped (+ web 4162, ui 278, contracts 5); `make integration` 2547 passed, 6 skipped; `make tenant-isolation` 1380 passed; `make llm-replay` 35 passed, 1 skipped.
Open for step 4: routes, screens, the publish gate; the settings screen still shows `none` for a Google business.

**Step 4 (2026-12-12).** Routes `GET /v1/businesses/{id}/integrations` (`configured` + card), `POST …/google-calendar/connect` (body `{locale}`, answers the Google address), `POST /v1/integrations/google-calendar/callback` (refusals are a 200 with the code), `POST …/check`, `DELETE …/google-calendar`; Google is called in a `scope="function"` dependency before `UserSessionDep` (no transaction open). Not set up → 503 `unavailable`, no connection → 404 `not_found` (no new error code). Web: `/auth/google-calendar` (GET, HEAD 405, no-store, no-referrer, 303 with `?calendar=<code>` and a `#`), the connect as a server action that redirects only to `https://accounts.google.com/`, a 10-minute httpOnly return cookie for where to land when the API cannot say; the proxy skips it like T215's callback. Page "חיבורים", sidebar entry, dashboard link, settings line (`google`, `needs_reconnect` + link), gate `calendar` (booking on + needs_reconnect; rollback ungated; titled "יומן Google לא דורש חיבור מחדש", true when nothing is connected).
Decisions: `make start` unchanged (API and worker read the Google settings from root `.env`; fake off). The owner must browse at `127.0.0.1:3000` (the redirect URI's host) so the session cookie reaches the callback: for step 5's runbook. The e2e API runs the fake with a key made per run; the test plays Google's page by intercepting `accounts.google.com`.
New keys (draft Hebrew, for the owner): `Integrations.*` (page, card, 14 notices, dialog, results), `Sidebar.integrations`, `Dashboard.links.integrations`, `Receptionist.configuration.calendar.{google,needs_reconnect,toIntegrations}`, `Publish.gates.calendar.*`.
Outside the list (forced): `business/{load,sections,calendar-return,calendar-callback,integrations-actions}.ts`, `api/snapshots.ts`, `proxy-paths.ts`, `publish-gates.tsx`; tests `test_publish_gates.py`, `test_publish_view.py`, `publish/page.test.tsx`, `app-sidebar.test.tsx`, `brain.test.ts`, `receptionist/page.test.tsx`, `proxy-paths.test.ts`, e2e `publish.spec.ts` (5 gates), `support/{admin-sql.ts,chat_api.py}` (the e2e directory asks Google first, as `make start` does).
Screenshots `tasks/evidence/T303/integrations-*.png`: not-connected, connected (+ en), needs-reconnect, refused-missing-scope, disconnect-dialog, settings-line, operator (he 390 and 1280); not-set-up from a one-off run of the e2e API with no client and no fake.
Commands: `make lint`, `make typecheck`, `make imports` (23 kept, 0 broken), `make contracts` + `contract-check` (in sync) green; `make test` 3363 passed, 1 skipped (+ web 4255, ui 278, contracts 5); `pytest test_integrations_routes.py test_publish_view.py` 28 passed; `make e2e` 74 passed, 3 failed, 5 skipped: `publish.spec.ts` (fixed to 5 gates; with `integrations.spec.ts` re-run, 4 passed) and `documents`/`websites`, whose jobs a `python -m aibos_workers` from the main checkout (running since 12:12, not this run's) was also taking (testing.md: no other worker during `make e2e`); re-run, websites passed and documents failed at another step. `make build` green. `make tenant-isolation` not run (no policy or table change in step 4).

**Step 5 (2026-12-12), docs only.** Runbook `connect-google-calendar.md` (the owner's Google steps, the try at `127.0.0.1:3000`, weekly reconnect, errors, revoking, criterion 16 as numbered steps with its SQL and evidence), its row in the runbooks README; overview (§2, §3 core and `integrations`, ports, booking step 0 and 4, new flow (g)); design README ("Integrations as built", row 5, the fifth gate); one `CLAUDE.md` line; one gotcha (127.0.0.1 vs `localhost`; the stray-worker gotcha was already there); ADR-033 and ADR-034 set to Accepted and matched to the build.
ADR changes to the build, no behaviour change: 034 decision 6 (a demoted user's callback is `unknown_state`, RLS hides the attempt), 9 (an unreadable secret and "בדיקת חיבור" mark too), 10 (the order of disconnect), 11 (needs reconnect, not set up and a non-writer are no calendar, never the demo), the return cookie in 5, 1 (no key is also "not set up"); new 12 (the booking claim, its 60 s lease) and 13 (the fake). 033: the verifier columns, the key shape, `make up` fails on a bad file and `status` only warns. `google-calendar.md` unchanged: nothing new learned without a real Google (PKCE and the sign-in scope spelling stay "not verified" until criterion 16).
Checks: `pytest test_import_boundaries.py test_docs_only.py`, `make lint`. No code was touched. Not done: criterion 16 (the owner's).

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
