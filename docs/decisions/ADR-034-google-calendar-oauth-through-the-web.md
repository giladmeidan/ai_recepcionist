# ADR-034: Google Calendar OAuth through the web app; the refresh token sealed, the access token in memory

## Status

Accepted, 12 December 2026 (written at T303 step 1; accepted when T303 merged; the owner approved the brief's six
recommendations on 11 December 2026; checked against the build at step 5: decisions 1, 6, 9, 10, 11 say what was built, 12 and 13 were added). Uses ADR-033 for the stored secrets. Fills in ADR-014 for Google and ADR-030 "Revisit when" (T303).

## Context

The owner connects the business's Google Calendar so the receptionist books in it (IN-1, IN-2, BB-7). Google's web-server
flow needs a registered redirect URI that the browser returns to with a one-time `code`. The API (port 8010) checks a
bearer token and has no browser session; the web app (port 3000, `127.0.0.1` is the address every runbook uses) has the
session cookie. The API and the worker both book (T315), so both must reach the calendar. The project is External, in
Testing: refresh tokens die after 7 days. Facts verified on 2026-12-12 are in `docs/references/google-calendar.md`.

## Decision

1. **The client.** A separate Web client "aibos-calendar-local" in `aibos-local` (owner's Q1); its values are the
   settings `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`, read by the API and the worker (a refresh needs
   the secret), never by the web app. Its one redirect URI is `GOOGLE_CALENDAR_REDIRECT_URI`, by default
   `http://127.0.0.1:3000/auth/google-calendar` (a localhost IP is exempt from Google's HTTPS rule). Either value
   missing, or no `CONNECTION_CREDENTIALS_KEY` (ADR-033): the card says "not set up on this machine" and offers no button, and
   connecting answers 503 `unavailable`.
2. **Scopes.** `calendar.events.freebusy` (freeBusy.query) and `calendar.events.owned` (events.insert, events.get), plus
   `openid email` to show the connected address (owner's Q2). Neither calendar scope alone covers both calls. Always
   calendar `primary`. No `include_granted_scopes`, so sign-in's grants never mix in.
3. **The attempt.** `POST …/integrations/google-calendar/connect` (owner, administrator) stores one attempt per business
   (a new one replaces the earlier): the SHA-256 of a random 32-byte `state`, the PKCE verifier sealed (ADR-033,
   purpose `google_calendar.pkce_verifier`), the user, the return locale, an expiry of at most 10 minutes, unused. It
   answers Google's authorization address with `response_type=code`, `access_type=offline`, `prompt=consent`, the
   `state` and `code_challenge` (S256). A server action redirects (303) only to an address that starts with
   `https://accounts.google.com/`.
4. **PKCE with the secret.** S256 is sent together with the client secret. Google's discovery document advertises S256,
   but no Google page documents PKCE for a Web client (only for installed apps); the owner's first real connect (T303
   criterion 16) is the proof. If Google refuses it, PKCE is dropped (one parameter and one column) and `state` with the
   secret still protect the flow.
5. **The return, through the web.** `app/[locale]/auth/google-calendar/route.ts`: GET only (HEAD 405), `Cache-Control:
   no-store`, `Referrer-Policy: no-referrer`; the proxy neither redirects nor refreshes the session on it (T215's
   callback rule). Signed out: to sign-in (the attempt expires on its own). Signed in: it posts `{state, code}` or
   `{state, error}` to the API with the user's own token, then redirects (303) to the card in the attempt's locale with
   `?calendar=<notice code>`; when the API cannot say where (no attempt found), a 10-minute httpOnly cookie set at the start
   remembers the business and locale. The API answers a refusal as a 200 with a code, never an error status. The code and state never reach a log, a page or the address bar after it.
6. **The API's check.** The attempt is found by the state's hash in the caller's scope and must be the same user, still
   owner or administrator, unexpired and unused (a user demoted below administrator no longer sees the attempt at all, RLS
   hides it, so that refusal is `unknown_state`; `not_allowed` is the case where the row is still visible); it is marked used and committed BEFORE Google is called (single use;
   no transaction is open during any Google call, ADR-030 decision 6). The code is exchanged server-side (secret,
   verifier, redirect URI). Refused, with nothing stored: Google's `error`, a token endpoint failure, an answer whose
   `scope` lacks either calendar scope (granular consent lets the owner untick one), or no `refresh_token`. The address
   comes from the ID token's `email`, trusted without a signature check because it came straight from Google's token
   endpoint over TLS with our secret (OpenID Connect page); the ID token itself is not kept or passed on.
7. **What is kept.** The refresh token, sealed (ADR-033, purpose `google_calendar.refresh_token`), in its own table that
   only owner and administrator members and the job principal can read; the connection row (status, scopes,
   capabilities, address, who connected, last check) holds no secret; audit `integration.connected` with ids and codes.
8. **The access token lives in process memory only**, keyed by the connection id and the stored credential's identity,
   with its expiry less a margin. Each process refreshes on its own, with no transaction open. A refresh returns no
   new refresh token: the stored one stays. Dropped on disconnect, on reconnect and on `invalid_grant`.
9. **`invalid_grant`** (expired, revoked, 7 days in Testing) during a refresh: whichever process saw it marks the
   connection `needs_reconnect` in its own short transaction, under its own principal; the call fails as unavailable,
   so she never says "booked". A secret that does not open (a key that is gone or changed, ADR-033 decision 8) marks it the same way. "בדיקת חיבור" marks
    like a booking does and reports Google being down as unavailable without marking. A network error, 5xx or rate limit
    marks nothing.
10. **Disconnect.** Owner or administrator: the connection (its secret goes with it, by cascade) is deleted and
    `integration.disconnected` written in one transaction, then the access token is dropped from memory, then the refresh
    token is revoked at `https://oauth2.googleapis.com/revoke` best-effort, outside any
    transaction (a failed revoke still disconnects). Google's revoke removes every scope the user granted the PROJECT,
    sign-in's included: harmless (sign-in keeps no token; the next Google sign-in asks consent again). It also drops
    another business's connection made with the same Google account (it shows "reconnect"). For the same reason a
    reconnect never revokes the previous token: that would revoke the new one too.
11. **Which calendar, per turn.** In the API and the worker, under the caller's own principal: a `connected` Google
    connection wins, else the demo calendar when `CALENDAR_DEMO` is on, else none. A connection that needs reconnect, one
    this machine cannot use (no key, no client) and one the caller may not write to are NO calendar, never the demo one,
    so she offers a message (a business that has a Google connection never falls back to the demo). In the playground only
    an owner or an administrator writes to a Google calendar (ADR-030 S3); the worker is the job principal. Only a writer
    reads the sealed secret, so a viewer can cause no false mark. Nothing is cached across turns, so a disconnect or a mark
    in one process is seen by the other's next turn.
12. **Two chats, one slot: the booking claim.** Google does not refuse an overlap, so before its free/busy re-read
    `create_booking` takes a claim in `booking_claims` for the slot. The database refuses (an exclusion constraint) a claim
    that overlaps a live claim of the same business with another booking key, so a retry never meets its own claim and
    two chats cannot both book. A claim is live for a lease of at most 60 seconds (= ADR-030's booking bound, so a dead
    process stops blocking); `released` ends the lease at once (nothing was created), `kept` lets it run out (covers
    Google's free/busy lag after an insert). *Claims are deleted since T331 (see the note below).* Every member reads claims;
    only an owner, an administrator or the job principal takes or settles one, naming the slot and key only on insert
    and the outcome and lease only on update (T303 review S1: a viewer could otherwise release a live claim or block
    every slot).
    *Note, 20 December 2026 (T331): the claims are deleted, only by the worker, and the table is no longer "never
    deleted".* The job principal (`aibos_job`) has DELETE under a policy of its own scoped to its job's business; an
    owner, an administrator and every other role still cannot delete one. The worker's job `calendar.reconcile` deletes,
    for one business: claims older than the grace whose key has a `bookings` row, the reconciler's own `reconcile:`
    claims (it takes one on a slot before it removes an orphan event, ADR-030's note), and any claim past the keep age
    (default 30 days), and, after an orphan event is removed or found gone, the key's own claims. The tick finds the
    businesses with `private.calendar_claims_due(min_age_seconds, keep_age_seconds, max)`: a definer function with
    `search_path = ''`, three bounded arguments, business ids only, EXECUTE for the worker's login (`aibos_worker`) alone,
    and a business whose claims the worker cannot touch (no connected Google calendar) is due only past the keep age, and
    a claim whose slot has ended is not an orphan candidate (it waits for the keep age). The order is the oldest due
    claim first, which is NOT starvation-proof: a user with many businesses (nothing limits them) who bulk-inserts old
    claims could delay other businesses' cleanup by many ticks. It is a delay only, never a wrong delete; a fairer order
    is left for before the pilot. The lease of at most 60 seconds is unchanged and is what the
    reconciler's own claim relies on. The settings (all bounded, read by the worker) are
    `CALENDAR_RECONCILE_TICK_SECONDS`, `_GRACE_SECONDS`, `_CLAIMS_PER_RUN`, `_BUSINESSES_PER_TICK`, `_DELETE_MARGIN_SECONDS`,
    `_TOUCH_TOLERANCE_SECONDS`, `_RUN_SECONDS` and `CALENDAR_CLAIMS_KEEP_DAYS`. A Google event is removed with `events.delete` (`sendUpdates=none`, `If-Match` the version just read), which the scope
    `calendar.events.owned` already covers: an old connection needs no reconnect.
13. **The fake.** `GOOGLE_CALENDAR_FAKE=1` with an explicit `APP_ENV=local` (else the settings refuse to start) puts the
    fake Google inside the API for the e2e test; its codes are stateless, so any process's fake accepts them. It needs
    the credentials key and no Google client. Not for a person's use; `make start` leaves it off.

## Consequences

Good: no Google library and no new service (plain `httpx`, injected, so a fake Google serves every test); the secret
never reaches the browser or the web build; one connection serves the playground and WhatsApp.

Bad: the owner reconnects weekly while the project is in Testing; PKCE for a Web client rests on Google's discovery
document until the first real connect; disconnecting one business can drop another of the same Google account;
each process refreshes separately (at most one extra refresh per process per hour).

## Alternatives considered

- **Redirect straight to the API.** The API has no browser session, so it could not tie the return to a signed-in user
  without a second cookie scheme.
- **Supabase Auth's provider token from sign-in.** Ties the calendar to how the owner signs in, and ADR-028 keeps no
  Google token; a staff member's sign-in is not the business's calendar.
- **Store the access token too.** One more secret at rest for an hour's use; refreshing per process is cheap.
- **Google's Python client libraries.** A new dependency that hides the HTTP the fake must script.

## Revisit when

Hosting in Phase 4 (an HTTPS redirect on our domain, Google verification and production status, T406); a calendar other
than `primary`; a second calendar provider; or Google refusing PKCE for the Web client at criterion 16.
