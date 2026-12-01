# WhatsApp Cloud API (pricing, window, webhooks, sending, policy, onboarding)

Last verified: 2026-12-01, through a research agent reading the pages below. Spot-check prices,
limits and versions before depending on them. `M/` = `https://developers.facebook.com/documentation/business-messaging/whatsapp/`.

## Use this when

Designing or building the WhatsApp channel (ADR-021, T314–T319), the `MessagingPort` adapter or
fake, the webhook, or planning the pilot's WhatsApp numbers and costs.

## Verified facts

**Pricing.**
- Meta charges per delivered message by category (marketing, utility, authentication, service).
  Messages from users are never charged. (`M/pricing`)
- Service messages (free-form replies inside the window) were free until 30 Sep 2026. Since
  1 Oct 2026 they are charged, with a free tier of 1,000 delivered service messages per business
  phone number per month; unused messages do not roll over. (`M/pricing/non-template-messages/`)
- Without a payment method, service messages inside the free tier still go out; past it, Meta
  stops delivering them. Card payment (Visa, Mastercard) since 8 Sep 2026. (same)
- Utility templates inside the window were free from 1 Jul 2025 and are charged since 1 Oct 2026. (`M/pricing`)

**The 24-hour customer-service window.** Opens for 24 hours when a user messages or calls the
business. Inside it: text, media and interactive messages. Outside it: approved templates only.
(`M/get-started`, `M/pricing`)

**Getting started.**
- A Meta developer registration and a business portfolio (can be created with the app); a test
  number is generated automatically. (`M/get-started`)
- The test number messages up to 5 recipient numbers, each confirmed by code; others fail with
  error 131030. (https://developers.facebook.com/docs/whatsapp/cloud-api/get-started/)
- The temporary access token expires quickly; for development use a system-user token with
  `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management`. (`M/get-started`)
- Going live: the number must belong to the business; a number active in the WhatsApp app must be
  deleted there first, unless onboarded by coexistence. A new portfolio can register 2 numbers
  (20 after business verification). The display name is reviewed and shows only after verification.
  (`M/business-phone-numbers/phone-numbers`, `M/display-names`)

**Webhooks.**
- Verification: GET with `hub.mode=subscribe`, `hub.verify_token`, `hub.challenge` (echo it).
  Signature: `X-Hub-Signature-256: sha256=<hex>`, HMAC-SHA256 of the raw body with the app secret.
  Valid TLS required; self-signed certificates are not supported. (https://developers.facebook.com/docs/graph-api/webhooks/getting-started)
- Retries after a non-200 last up to 7 days with decreasing frequency and can cause duplicates;
  payloads up to 3 MB. (`M/webhooks/overview`)
- Statuses: `sent`, `delivered`, `read`, `failed`, `played`; `delivered` may be skipped; a
  `pricing` object appears once; `errors[]` only on failure. (`M/webhooks/reference/messages/status`)
- Routing: `entry[].changes[].value.metadata.phone_number_id` identifies the business number. (`M/webhooks/overview`)
- User identity: since April 2026 webhooks carry a business-scoped user ID (`user_id`, scoped to
  the portfolio); `wa_id`/`from` are omitted for users with a username unless recently in
  contact. Sending to a user ID via `recipient` is supported since July 2026. (`M/business-scoped-user-ids`)

**Sending.**
- `POST https://graph.facebook.com/<version>/<PHONE_NUMBER_ID>/messages`, Bearer token, body with
  `messaging_product: "whatsapp"`, `to`, `type`. Latest version v27.0 (4 Nov 2026). (`M/messages/text-messages`, Graph API changelog)
- Text body up to 4,096 characters. Reply buttons: at most 3, title up to 20 characters, id up to
  256, body up to 1,024. Lists: up to 10 rows in total, row title up to 24, description up to 72.
  (`M/messages/interactive-reply-buttons-messages`, `M/messages/interactive-list-messages`)
- The client renders `*bold*`, `_italic_`, `~strike~`, monospace, lists and quotes. (https://faq.whatsapp.com/539178204879377/)

**Inbound non-text.** Voice notes arrive as audio with `voice: true` (for example OGG/Opus). Media
URLs from `GET /<MEDIA_ID>` need the token and expire after 5 minutes; media IDs after 7 days.
Unsupported types arrive as `type: "unsupported"`. (`M/webhooks/reference/messages/audio`, `M/business-phone-numbers/media`)

**Policy.** Meta Terms section 4.7 (modified 23 Sep 2026, in force for existing users since
15 Jan 2026) bars "AI Providers" whose general-purpose AI is the primary functionality; a
business-specific customer-service or booking assistant is allowed. WhatsApp data may not train AI
models. Automated replies must have prompt, clear escalation to a human. Opt-in is required before
the business messages a user first. (https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform, https://whatsappbusiness.com/policy/)

**Coexistence.** A business can keep its number in the WhatsApp Business app while on the Cloud
API, but only when onboarded through Embedded Signup by a Tech Provider or Solution Partner;
throughput 20 messages per second; the owner's app replies arrive as `smb_message_echoes`.
(`M/embedded-signup/onboarding-business-app-users`)

**Tech Provider.** Business verification, then App Review (videos of sending a message and creating
a template) and advanced access to the two WhatsApp permissions; clients add their own card.
(`M/solution-providers/get-started-for-tech-providers`)

**Limits.** 250 unique users per 24 hours for business-initiated messages outside the window,
rising by tier; 80 messages per second per number. Irrelevant for a small pilot. (`M/messaging-limits`, `M/throughput`)

**Tunnels.** TryCloudflare (`cloudflared tunnel --url http://localhost:PORT`) needs no account,
gives a valid-TLS random hostname per run (re-register the webhook each time), no uptime guarantee.
ngrok's free plan needs an account. (Cloudflare TryCloudflare docs; ngrok free-plan limits)

## Recommended approach for this project

Go direct to the Cloud API behind `MessagingPort` unless T314 finds a blocker. Verify the HMAC on
the raw body, store the message once by its ID, answer 200, and do the turn in a job. Key contacts
on the channel's user ID with the phone number optional. Build and test on the fake and the
simulator; use the test number and TryCloudflare only for the M2 demo.

## Gotchas

- Dedupe inbound by message ID and statuses by (message ID, status); no ordering guarantee, and
  `timestamp` is whole seconds; status only moves forward.
- Window expiry: store the last inbound time; anything after 24 hours needs a (paid) template.
- Past 1,000 replies a month with no payment method, replies silently stop: watch `failed` statuses.
- Hebrew option names may exceed 20/24 characters: shorten or fall back to numbered text.
- Fetch media at once (5-minute URLs).

## Cost

Development: free (test number, free tier, TryCloudflare). Pilot: Meta's per-reply charge past the
free tier. A third-party table lists Israel at about $0.0061 per service or utility message and
$0.0406 per marketing message from 1 Oct 2026 (https://docs.gallabox.com/pricing-and-billing/whatsapp-pricing/rate-card.md).
Providers: Twilio adds $0.005 per message; 360dialog charges about €49 a month per number.

## Not verified

- Israel rates on Meta's own rate card (only in its downloadable files); a second source says $0.0053.
- Whether the test number needs business verification; the webhook response deadline.
- Coexistence for +972 numbers (a vendor says yes; Meta lists no countries).
- Any RTL rendering issue with Hebrew mixed with Latin text in buttons and lists.
- An explicit AI-disclosure duty (only "do not mislead" was found).

## Links

- https://developers.facebook.com/documentation/business-messaging/whatsapp/
- https://developers.facebook.com/docs/graph-api/webhooks/getting-started
- https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform
- https://whatsappbusiness.com/policy/
- https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
- https://www.twilio.com/en-us/whatsapp/pricing
