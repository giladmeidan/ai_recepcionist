# ADR-034: Google Calendar OAuth through the web app; the refresh token sealed, the access token in memory

## Status

Proposed, 12 December 2026 (T303 step 1; accepted when T303 merges; the owner approved the brief's six recommendations on
11 December 2026). Uses ADR-033 for the stored secrets. Fills in ADR-014 for Google and ADR-030 "Revisit when" (T303).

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
   missing: the card says "not set up on this machine" and offers no button.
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
   `{state, error}` to the API with the user's own token, then redirects to the card in the attempt's locale with a
   notice code. The code and state never reach a log, a page or the address bar after it.
6. **The API's check.** The attempt is found by the state's hash in the caller's scope and must be the same user, still
   owner or administrator, unexpired and unused; it is marked used and committed BEFORE Google is called (single use;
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
   so she never says "booked". A network error, 5xx or rate limit marks nothing.
10. **Disconnect.** Owner or administrator: the secret and the connection are deleted, `integration.disconnected` is
    written, and the refresh token is revoked at `https://oauth2.googleapis.com/revoke` best-effort, outside any
    transaction (a failed revoke still disconnects). Google's revoke removes every scope the user granted the PROJECT,
    sign-in's included: harmless (sign-in keeps no token; the next Google sign-in asks consent again). It also drops
    another business's connection made with the same Google account (it shows "reconnect"). For the same reason a
    reconnect never revokes the previous token: that would revoke the new one too.
11. **Which calendar, per turn.** In the API and the worker, under the caller's own principal: a `connected` Google
    connection wins, else the demo calendar when `CALENDAR_DEMO` is on, else none. Nothing is cached across turns, so a
    disconnect or a mark in one process is seen by the other's next turn.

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
