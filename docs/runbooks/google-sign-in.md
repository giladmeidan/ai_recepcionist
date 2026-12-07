# Continue with Google (T215)

How to turn "Continue with Google" on for the local stack, what to try, and what the errors mean. The design is
ADR-028. CI never talks to Google: it runs with Google off.

## One-time setup (free; no billing account)

1. <https://console.cloud.google.com>: a new project (for example "aibos-local").
2. Google Auth Platform, Branding: the app name and your support email. Audience: **External**, publishing status
   **Testing**, and add your own Gmail under **test users**. Data access: only `openid`, `email` and `profile` (no
   sensitive scope, so no verification).
3. Clients, Create client, **Web application**. Authorized redirect URIs: exactly
   `http://127.0.0.1:54321/auth/v1/callback` (the local Auth's callback, **not** the web app's). JavaScript origins
   are not needed (the flow runs on the server).
4. Put the two values in the root `.env` of the main checkout: `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID=...` and
   `SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET=...`. Never commit them, never paste them into a chat. This is not the
   Google Calendar client (`GOOGLE_OAUTH_CLIENT_*`): other scopes, made separately.
5. Restart the stack so Auth reads them (`make down`, then `make up`, when nothing else is using it). `make up`
   and `make status` print a `google` line: `on` or `off`, never a value. A WARN there means `.env` and the running
   Auth disagree: restart.

Allowed characters in the two values: letters, digits, `.`, `_` and `-` (Google's own are like that). With either one
missing or malformed Google stays off and the line says why.

## The try

`make start`, then `http://127.0.0.1:3000/sign-in` (the button shows only when Auth says Google is on):

- a Gmail with no account: Google's account chooser, then a new account on `/businesses`;
- the Gmail of an existing password account: its businesses, and in SQL
  `select provider from auth.identities where user_id = '<id>'` shows `email` and `google`;
- cancel at Google: back on `/sign-in` with a notice;
- the password, and then an emailed code, still sign in to the same account. A Google-made account has no password:
  use "Forgot your password?" or the code.

## When it fails

| You see | Cause |
|---|---|
| Google's page: `redirect_uri_mismatch` | The URI in step 3 is not exactly `http://127.0.0.1:54321/auth/v1/callback` (the port is Auth's, 54321). |
| Google's page: `access_denied` or "app not verified" for your address | The address is not a test user (step 2), or the audience is not External. |
| Back on `/sign-in` with the Google notice | Cancelled at Google; or more than 5 minutes passed from the press (Auth ends the flow at 300 s); or the page was opened in another browser than the one that pressed the button; or the link was used twice. |
| The Google notice right after you chose an account (not after a wait) | Usually a wrong client secret, or a client id and secret from different clients: Auth could not trade Google's code. Look in the Auth container's log (`docker logs supabase_auth_ai_recepcionist`) for "Unable to exchange external code", then copy the secret into `.env` again and restart the stack. |
| The "unavailable" notice | Auth is down, slow or limiting calls. Try again in a moment. |
| No button | `make status` says `google ... off`: the two values are not both in `.env`, or the stack runs the old config. Restart it. |
| Back on `/` with `?error=` in the address | Auth could not match the return to a flow (no or unknown `state`); nothing was signed in. |

Testing mode asks a test user to consent again after 7 days. No Google token is kept.

## Logs

A failed return logs one line: the error's name, code and status (`[web] google callback: AuthApiError code=... status=...`).
Never the code, the flow id, a cookie, an address or Auth's `error_description`.
