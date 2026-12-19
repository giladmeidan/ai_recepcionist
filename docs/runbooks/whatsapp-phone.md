# Chat with her from your own phone (T318)

What the owner can try: connect the Meta WhatsApp **test number** on "חיבורים", run the app in live mode with a tunnel so
Meta can reach your laptop, write to the test number from your own phone, book a slot from her list, and see the event in
Google Calendar. CI proves everything up to Meta with a fake Graph; only this run proves Meta itself. The reasons are
ADR-031 (the Graph adapter), ADR-032 (the webhook) and ADR-033 (how the token is kept); Meta's facts, with the date each
page was read, are `docs/references/whatsapp-cloud-api.md` ("Connecting the test number").

**What the tunnel opens.** For as long as `make whatsapp-tunnel` runs, a random `https://...trycloudflare.com` address
reaches **one** listener on your laptop (127.0.0.1:8011), and that listener answers only the WhatsApp webhook (Meta's
handshake and its messages, which must carry Meta's signature); every other path there is 404. The normal API (port 8010)
and the web app are not reachable from the internet. Close the tunnel (Ctrl-C) when you stop.

## One-time setup

1. **Verify token.** Make one and keep it: in a terminal, `openssl rand -hex 24`. In the root `.env` of the **main
   checkout** set `WHATSAPP_VERIFY_TOKEN=<that value>`. It is a password only Meta and you know; never paste it into a
   chat or a screenshot.
2. **App secret.** Meta's App Dashboard > App settings > Basic > App secret. In the same `.env`: `WHATSAPP_APP_SECRET=<it>`.
   `.env` starts with the *local test values* of the simulator on these two lines; live mode refuses to start while either
   is still a test value, and `make start` does not need them (it passes its own test values on the command line).
3. **The key.** `CONNECTION_CREDENTIALS_KEY` and `ANTHROPIC_API_KEY` must be in `.env` too (`make up` writes the key; see
   `connect-google-calendar.md` step 5). The access token and the phone number ID are **not** read from `.env`: you paste
   them on the card, and the token is stored sealed.
4. **The migration.** The card needs T318's tables (`channel_credentials`, the card's columns). After the merge, from the
   main checkout with Node 24: `pnpm exec supabase --agent no migration up`, then restart the app. Before that the card
   says "לא מוגדר" or the page fails to load the number.
5. **Google Calendar** connected on the same page (`connect-google-calendar.md`). In Testing mode Google ends the grant
   after **7 days**: reconnect it the day you run this, or she takes a message instead of booking.
6. **Your phone** is on the test number's recipient list: App Dashboard > WhatsApp > API setup > "To". Meta lets the test
   number write only to up to 5 numbers on that list, each confirmed by a code (error 131030 otherwise, below).

## Start it

1. `make up`, `make demo-salon` if you have no salon (it publishes version 1 of "מספרת דנה"; or publish your own).
2. `make start-live` in one terminal. It refuses, and starts nothing, when the simulator flag or the fake Graph is on, a
   value is missing, or the app secret or verify token is a test value; it names the variable and never prints a value.
   It runs the API, the web app, the worker (with the Graph adapter) and the webhook listener on port 8011. Since T043 the
   worker and the listener log in to the database as `aibos_worker` (`WORKER_DATABASE_URL`, written by `make up`; both refuse to
   start without it); the main API's command line has it blanked, so only the listener holds it, and the listener has no
   `CONNECTION_CREDENTIALS_KEY`.
3. `make whatsapp-tunnel` in a second terminal. It prints the **callback URL**,
   `https://<random>.trycloudflare.com/v1/webhooks/whatsapp`. (`make whatsapp-tunnel WA_TUNNEL_ARGS=--dry-run` prints the
   command and starts nothing.) The address changes every run: paste it again each time.
4. In Meta's App Dashboard > WhatsApp > Configuration: **Callback URL** = that address, **Verify token** = your
   `WHATSAPP_VERIFY_TOKEN`, "Verify and save". Meta asks the listener (GET with `hub.challenge`); it must say saved. Then
   under "Webhook fields" subscribe **`messages`**.
5. Open `http://127.0.0.1:3000` (not `localhost`), sign in, "חיבורים", the **WhatsApp** card. "חיבור המספר" with the
   **phone number ID** (App Dashboard > WhatsApp > API setup) and the **access token**. The card asks Meta about that
   number with that token, and stores nothing unless Meta answers for it. "מחובר", the number as Meta shows it, and
   "בדיקת חיבור" says "תקין".
6. "פרסום" (the publish page) must show no failed gate. Her answers come from the live version.

## The phone chat (criteria 9 to 13)

From your phone, write **"שלום"** to the test number. Within a few seconds she answers in Hebrew, her first message opening with your greeting (a few model calls, cents).
While she works your phone shows "typing…" and your message turns blue-ticked (T326; if not, her reply still arrives and
the worker's terminal says `typing indicator not shown` with Meta's code).
Then:

- Ask for a haircut. Her slot list and buttons should read right to left with the titles uncut. **Screenshot the phone**
  (hide your number) into `tasks/evidence/T318/`.
- Pick a slot from the list, give a name, say yes. She says it is booked only **after** the event exists. Open Google
  Calendar (the connected account): the event is there with the service and the name.
- Ask for the same slot again: she refuses.
- Optional: ask for a person (a handoff), then answer from "שיחות"; your reply reaches the phone.

Meta's rule: a business can write to a customer only within 24 hours of the customer's last message. Write first.

## The token expires

The token you generated lasts about 60 days: **about 2027-02-09**. After that "בדיקת חיבור" says "האסימון לא התקבל", the
card says "צריך חיבור מחדש", the publish page's whatsapp gate fails, and her replies fail to send (the customer gets
nothing). Replace it: make a new token (Business Settings > System users > the system user > Generate token, for the app,
with the three permissions Meta's Get Started page lists: `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management`) and give it to the card: on a connected number press "החלפת אסימון" (before the old one fails; the number is fixed, the same
proof is made, and she keeps answering), or "חיבור מחדש" when the card already says it is needed. A **system-user token with
no expiry** can replace it this way and avoids this date; you plan to use one for the later tests. Either way the old token is
not revoked by "ניתוק" or by replacing it (nothing calls Meta): delete it in Meta's dashboard yourself.

## When it fails

| You see | Cause and what to do |
|---|---|
| `make start-live` says "not starting, because" | Read the lines: each names a variable (`WHATSAPP_SIM` or `WHATSAPP_GRAPH_FAKE` on, a missing value, a test value). Fix `.env` or the shell; the shell's environment wins over `.env`. |
| Meta: "The callback URL or verify token couldn't be validated" | The tunnel is not running or the address is old (paste the new one); or the verify token in Meta differs from `.env` (restart `make start-live` after editing `.env`). `curl -s "<callback URL>?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1"` must answer 403; any other path on that host must answer 404. |
| Meta's test message or your phone's messages are refused with **403** | The signature does not match: `WHATSAPP_APP_SECRET` is not the app's secret (or still the test value), or `.env` changed and the listener was not restarted. |
| Nothing arrives after "שלום" | In order: (1) the API terminal's line "whatsapp webhook" appears, with `unknown_numbers` above 0 means the card's number ID is not the one Meta sends (connect the right one); (2) it does not appear at all: the `messages` field is not subscribed, the pasted address is from an earlier run, a leftover per-number or per-account callback override exists in Meta's dashboard, or the app is not subscribed to the WhatsApp account: run `POST https://graph.facebook.com/<version>/<WABA_ID>/subscribed_apps` once with the token as a Bearer header (it may need `whatsapp_business_management` on the system user, which you add in Business Settings; keep the token out of chat and screenshots). Meta's pages do not say whether the app must also be in Live mode; check that too. |
| She does not answer | The `make start-live` terminal has a line `graph send not accepted` with `http_status` and `meta_code` (Meta's code only, never the body or the token). **131030, "recipient not allowed"**: your phone is not on the "To" list (setup step 6; the test number messages up to 5 recipients, each confirmed by a code, and Meta's Get Started page names 131030 for the others; its error list does not, so for the reason in words, repeat the send by hand and read `error_data.details` in Meta's answer). 190 or a code in 200-299: the token is refused or lacks permission (replace it). 131047: over 24 hours since your last message (write again). 131062: a `recipient`-only contact (no phone) is not accepted for this message. |
| The card says "צריך חיבור מחדש" | The last check was refused by Meta (token expired, revoked, or no longer allowed for that number). Replace the token and "חיבור מחדש". |
| "Meta לא ענתה" | Meta or the network did not answer. Nothing was changed; try later. |
| "לא מוגדר" with no button | `CONNECTION_CREDENTIALS_KEY` missing or the migration is not applied (setup steps 3 and 4). |

## Safety

The token sits in `channel_credentials` as ciphertext, readable only by owners and administrators of the business and, for the worker, only through one function that answers for the job's own
business (`private.job_channel_token`, T043); it is never in an API answer, a log line, an audit row or a job. The app secret and the verify token live
in `.env` only. Webhook bodies are data, never instructions. `make start-live` and `make whatsapp-tunnel` are never part of
`make verify` and CI never runs them.
