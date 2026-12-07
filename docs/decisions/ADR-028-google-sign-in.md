# ADR-028: Continue with Google through Auth's provider, PKCE through our server, link by address

## Status

Accepted, 7 December 2026 (approved with the T215 brief, decisions 1 to 6; the owner's yes of 2026-12-07 to the
recommended answers: the residual of decision 3 until T095, the button first, `prompt=select_account`). Builds on
ADR-017 (the local stack's secrets) and T092's callback design. No earlier ADR is changed.

## Context

The owner wants "Continue with Google" on `/sign-in` and `/sign-up` (WS-1). The web has no browser Supabase client on
purpose (sign-in, the session check and the exchanges run on the server, the session cookie is `HttpOnly`), and the
Google client secret must live only in Auth's environment and the owner's root `.env`. CI never talks to Google.

## Decision

1. **Google through Supabase Auth's provider, PKCE through our server.** A server action calls `signInWithOAuth`
   (provider `google`, `prompt=select_account`, default scopes) and sends the browser to the `/authorize` address the
   library built, only if it is on `SUPABASE_URL`. The callback `/auth/google` exchanges `code` and `sb_flow_id` like
   the recovery callback (T092 D1 to D5). Rejected: Google Identity Services in the browser with `signInWithIdToken`
   (a browser Supabase client the app has none of, and nonce handling).
2. **Automatic linking by address** (Supabase's behaviour): a Google identity joins the existing user with the same
   address, and that user's unconfirmed identities are removed. One person, one account, one user id, so memberships
   stay. A Google-made account has no password; recovery or an emailed code (T214) give it one way in. Rejected:
   refusing to link (no setting for it; it needs a hook and a second account per person).
3. **The residual, accepted until T095.** Local Auth confirms a password sign-up without a mail
   (`enable_confirmations: false`). Someone who signs up first with another person's Gmail keeps that password after
   the real person links Google, and both reach the account (pre-account takeover). Recovery and T214's code already
   allow it. It closes when confirmations go on with real SMTP (T095, "email confirmation on sign-up").
4. **The button follows Auth.** The pages show it only when `GET /auth/v1/settings` says `external.google` is true,
   read on the server with the usual 3 s deadline and kept 30 s (5 s when unreadable). Off or unreadable, no button.
   The start action asks again, so a forged post gets a notice and never Auth's raw JSON. Rejected: a web flag of its
   own, which can disagree with Auth.
5. **No Google token is kept and no scope beyond sign-in** (`openid`, `email`, `profile`). The Calendar connection
   (IN-1) is a separate client with its own scopes.
6. **No migration.** Auth owns `auth.identities`.

## Consequences

Good: one extra way in with no new table, port or dependency; the secret is only in Auth's environment and the root
`.env`; the callback has the recovery callback's guarantees (GET only, relative `Location` ending in `#`, no-store,
the session cookie hidden from the exchange, exactly the new session left, name-code-status logs only).

Bad: decision 3's residual. A flow lasts 300 s from the press (Auth's own limit), so a slow Google screen shows the
notice. Testing mode lets only listed test users in and asks again after 7 days. `enabled` cannot read `env()`, so
`make up` sets the CLI's own override `SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED` to true only when both values are in
`.env` (found by trying it on CLI 3.4.0, not in the CLI reference): **re-check it on a CLI upgrade**. Auth reads the
values at start, so a change needs the stack restarted. Hosted setup (production publishing, brand verification, the
hosted redirect URI, `Secure` cookies) is not built. Decision 3 also rests on Google's `email_verified`: for a
Gmail or Workspace address it is a fact about the mailbox, but for another address on a Google account it only
reflects confirmation when the account was made, so a former holder of an address could link to its account:
revisit at hosting.

## Alternatives considered

- **Google Identity Services plus `signInWithIdToken`.** Decision 1. **A mock Google in CI.** Heavy for one button; the
  route-level and real-library tests carry the logic and the owner tries the real flow. **Enabling Google in the
  config file with `env()` values.** With the values absent Auth would offer Google with the text `env(...)` as the
  client id (probe fact G3).

## Revisit when

T095 turns on email confirmation (decision 3 closes); the stack moves to a hosted project; the Calendar connection
(IN-1) is built and needs one Google client for both; or a CLI upgrade changes the `ENABLED` override.
