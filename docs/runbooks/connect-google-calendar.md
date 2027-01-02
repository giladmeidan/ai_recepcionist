# Connect your Google Calendar (T303)

What the owner can try on a laptop: connect the business's real Google Calendar from "חיבורים", and from then on the
receptionist reads free times from it and books in it (the playground, and the WhatsApp simulator through the worker).
The reasons are ADR-033 (how the secret is kept) and ADR-034 (the flow); the API facts are
`docs/references/google-calendar.md`. CI never talks to Google: its tests run on a fake Google.

## One-time setup at Google (free; no billing account)

Do this in the same Google Cloud project as sign-in ("aibos-local"; see `google-sign-in.md`), as the account that owns
it. The calendar gets its own client: other scopes, other redirect list, and the sign-in secret stays out of the API.

1. Google Auth Platform, **Data Access**: add the two scopes
   `https://www.googleapis.com/auth/calendar.events.freebusy` and
   `https://www.googleapis.com/auth/calendar.events.owned`. The project stays **External**, publishing status
   **Testing**: no verification is needed for a test user.
2. **Audience**: the Google account whose calendar you will connect is a **test user** (use a test account, not your
   personal one).
3. **Clients**, Create client, **Web application**, name `aibos-calendar-local`. Authorized redirect URIs: exactly
   `http://127.0.0.1:3000/auth/google-calendar` (no trailing slash, `127.0.0.1`, not `localhost`).
4. Put its ID and secret in the root `.env` of the **main checkout**: `GOOGLE_OAUTH_CLIENT_ID=...` and
   `GOOGLE_OAUTH_CLIENT_SECRET=...`. Never commit them, never paste them into a chat or a screenshot. These are not the
   sign-in values (`SUPABASE_AUTH_EXTERNAL_GOOGLE_*`).
5. `make up`. It makes this machine's `CONNECTION_CREDENTIALS_KEY` once (`~/.config/aibos/credentials-<project>.env`,
   mode 600) and writes it into `.env`; it prints only that the key is present. The key seals the stored Google token:
   never share it, never paste it. Lose the file and every connection says "צריך חיבור מחדש" (reconnect, nothing else
   is lost). Every checkout that runs `make up` gets the same key.
6. `make start` (API, worker and web). Restart it after any change to `.env`: the API and the worker read it at start.

## The try

**Open the app at `http://127.0.0.1:3000`, not `localhost`.** Google returns the browser to the redirect URI above, and
a session cookie made on `localhost` is not sent to `127.0.0.1`: you would come back signed out.

1. Sign in (`make demo-salon` prints an account and the salon), open "חיבורים" in the sidebar
   (`/businesses/<id>/integrations`). Only an owner or administrator sees buttons; an operator or viewer reads.
2. The card says "לא מחובר". "חיבור ל-Google". On the card "לא מוגדר": the key or the client is missing (see below).
3. Google's page shows "Google hasn't verified this app" (Testing mode): Continue, choose the test account, and
   **tick both permissions** (view availability; see, create, change and delete events). Unticking one is allowed by
   Google and the card refuses it ("חסרה הרשאה").
4. You land on the card: "מחובר", the account's address, "יומן ראשי", what she can do (check free times, book) and what is
   not supported yet (cancel, move), and "בדיקה אחרונה". The address bar holds no code.
5. `/businesses/<id>/receptionist` says Google Calendar is connected. Then "שיחת ניסיון": ask for a haircut, pick a
   time, give a name and phone, say yes ("book-in-playground.md" has the steps). The free times come from your calendar:
   an event already there blocks that time.
6. In Google Calendar (the same account, calendar "primary") the event is there at the right time, titled with the
   service and the customer's name, and its description reads `טלפון: 05X-XXX-XXXX` (the phone you gave); no invitation
   was sent.
7. "בדיקת חיבור" asks Google for a token and a one-day free/busy, and updates "בדיקה אחרונה": "תקין".
8. "ניתוק" (confirm): the card goes back to "לא מחובר", the secret is deleted, and Google is asked to revoke the access.
   The next chat has no Google calendar (the demo calendar when `CALENDAR_DEMO` is on, else none). Events already made
   stay in Google.

## What the worker does with the calendar's leftovers (T331)

Every booking takes a short "claim" on its slot before Google is asked (ADR-034 decision 12), and these rows used to stay
forever. The worker (`make start` runs it) now looks every `CALENDAR_RECONCILE_TICK_SECONDS` (300) for businesses with
claims to settle and runs one job, `calendar.reconcile`, for each:

- **A claim whose booking was written** is deleted once it is older than the grace (`CALENDAR_RECONCILE_GRACE_SECONDS`, 600;
  never below 120). No call to Google. Any claim older than `CALENDAR_CLAIMS_KEEP_DAYS` (30) is deleted whatever it is.
- **An event with no booking behind it** is removed from the calendar. This is the rare case of a process that died
  between Google creating the event and our writing the booking, or a create whose answer was lost: the customer was
  told it failed, and the event blocks the slot for nobody. The worker removes it **only** when our own claim proves it
  is ours (the event's id is made from the booking's key), the claim is older than the grace, no booking and no newer
  claim of that key exists, the slot has not ended, and the event is still **untouched since our insert**: the exact
  times the claim recorded, not a series, and Google's last-change time no later than a few seconds after its creation
  time (`CALENDAR_RECONCILE_TOUCH_TOLERANCE_SECONDS`, 10). An event you made yourself, an event with another id, or one
  you moved, renamed, wrote in, made weekly or all-day is never touched (the delete itself is conditional on the
  version the worker just read, so an edit in the same instant stops it too); the log line counts it as `changed`. An
  orphan whose time has already passed is left alone too. It never creates a booking from it. One audit
  event, `calendar_event.removed` (reason `orphan`, provider `google`), says it; the customer is not told.
- This goes on after the salon moved to our own diary, as long as Google stays connected (T354).
- No Google connection (none, "צריך חיבור מחדש", no key or client, the demo calendar): nothing is called and nothing is
  removed; the claims wait for the keep age.

**Try it (criterion 14):** with Google connected, book in "שיחת ניסיון" as in "The try". To not wait ten minutes, put
`CALENDAR_RECONCILE_GRACE_SECONDS=120` and `CALENDAR_RECONCILE_TICK_SECONDS=30` in the root `.env` and restart
`make start` (both are bounded: a smaller value stops the app from starting). The claim is
there at once (`select booking_key, outcome from public.booking_claims;` as `supabase_admin`, `local-stack.md`). After about
three minutes the worker's terminal shows `calendar reconcile tick` (found 1, queued 1) and `calendar reconcile ran`
with `"swept": 1`; the claim is gone, the booking stays and its event is still in Google. Counts only are logged
(the business id, `swept`, `removed`, `gone`, `no_event`, `changed`, `skipped_*`, `late`, `deferred`, `unreached`, `stopped`);
a `removed` of 1 is the orphan case, `changed` is an event you changed (left alone), `deferred` is keys a run left for the next
tick because it ran for `CALENDAR_RECONCILE_RUN_SECONDS` (60), and `unreached` is claims waiting with no Google calendar.
**If `changed` is above 0 for an event nobody touched**, Google's gap between an event's creation and its first
"update" is longer than the tolerance (it has not been observed): the worker then removes nothing, which is safe; raise
`CALENDAR_RECONCILE_TOUCH_TOLERANCE_SECONDS` (at most 60). A lookup or queue failure
is one line with the error's class, and the next tick tries again.

## Every seven days (Testing mode)

While the project is in Testing, Google ends a refresh token after 7 days. The card says "צריך חיבור מחדש", the
receptionist takes a message instead of booking (she never says "booked"), and the publish page's calendar gate
fails if booking is on. "חיבור מחדש" repeats steps 3 and 4 and restores booking. It never revokes the old token.
Publishing the project and Google's verification (T406) end this.

## When it fails

| You see | Cause |
|---|---|
| Google: `redirect_uri_mismatch` | The URI in step 3 is not exactly `http://127.0.0.1:3000/auth/google-calendar`, or the client is not the one in `.env`. |
| Google: `access_denied` or "this app is blocked" | The account is not a test user (step 2), or the audience is not External/Testing. |
| Back on the card, "החיבור בוטל ב-Google" | You pressed Cancel at Google. |
| "חסרה הרשאה" | A permission was unticked. Connect again and tick both. |
| "Google לא נתן גישה קבועה" | Google sent no refresh token. Connect again; if it repeats, remove the app at <https://myaccount.google.com/permissions> first. |
| "עבר יותר מדי זמן", "הקישור כבר שימש", "לא מצאנו את ניסיון החיבור" | The attempt lasts 10 minutes and works once. Start again from the card. |
| Back on the sign-in page | The browser was on `localhost`, or the session ended. Open `http://127.0.0.1:3000` and start again. |
| "החיבור לא מוגדר במחשב הזה" or "לא מוגדר" with no button | No `CONNECTION_CREDENTIALS_KEY` in `.env` (run `make up`; `make status` has a `creds` line) or the client ID and secret are not both set. Restart `make start`. |
| "צריך חיבור מחדש" right after connecting | The key in `.env` is not the one that sealed the token (a key file replaced). Connect again. |
| "Google לא ענה" after "בדיקת חיבור" | Google or the network did not answer. Nothing was changed; try later. |

**Revoking at Google.** Removing the app at <https://myaccount.google.com/permissions> revokes every grant the project
holds for that Google account, so it disconnects **every business** connected with that account (each shows
"צריך חיבור מחדש" at its next check or booking), and the next sign-in with Google asks for consent again
(ADR-034 decision 10). Disconnecting from "חיבורים" does the same at Google, best effort; the card then says if the revoke
failed and where to remove the access yourself.

## Check 16: the owner's manual check on the real Google test account

The part of T303 CI cannot do (acceptance criterion 16). Evidence goes in `tasks/evidence/T303/`: mask the account's
address and every secret (the client secret and the key never appear on a screen; check the address bar and any page
you capture). Name the files by step.

1. `make up`, `make demo-salon`, `make start`. Browse at `http://127.0.0.1:3000`, open "חיבורים". Screenshot: "לא מחובר".
2. "חיבור ל-Google": the unverified-app screen, the test account, both permissions ticked. This also proves PKCE (S256)
   with the client secret on a Web client (ADR-034 decision 4): if Google refuses it here, tell the builder and PKCE is
   dropped. Screenshot: the card "מחובר" with the capabilities (address masked).
3. "שיחת ניסיון": book a time (a service, a time from the offered ones, a name and phone, "כן"). Screenshot: the
   playground with the line "המזכירה קבעה תור ביומן" and her reply.
4. Google Calendar, the same account: the event at the right time, with the service and the customer's name, and `טלפון: 05X-XXX-XXXX` in its
   description. Screenshot (masked).
5. Remove the app's access at <https://myaccount.google.com/permissions> (the app named in Google Auth Platform
   Branding).
6. Back in the playground, a new chat: ask for a time and book again. She takes a message and does not say "booked"
   (or offers no booking at all). Screenshot. In "חיבורים", "בדיקת חיבור": the card says "צריך חיבור מחדש". Screenshot.
7. "חיבור מחדש" (step 2 again): "מחובר", and book once more to see booking restored.
8. "ניתוק", confirm: "היומן נותק". Screenshot of the card "לא מחובר".
9. The verifier's SQL lines, as `supabase_admin` (`local-stack.md`): save the output, mask the address.

   ```sql
   select service_name, starts_at, event_id from public.bookings order by created_at desc limit 3;
   select status, last_check_code, last_checked_at from public.integrations;
   select action, created_at from public.audit_events
     where action like 'integration.%' order by created_at desc limit 10;
   ```

   Expected: a `bookings` row whose `event_id` is the id of the event in Google; `integration.connected`,
   `integration.needs_reconnect`, `integration.connected` (the reconnect) and `integration.disconnected` in the audit;
   no row in `integrations` after step 8.

## Logs and safety

No code, state, token, key or secret is in a log line, an audit row, an API answer or the web build; a failure logs
its code only. The refresh token sits in `integration_credentials` as ciphertext, readable only by owners,
administrators and the worker. The access token lives in each process's memory for about an hour.
