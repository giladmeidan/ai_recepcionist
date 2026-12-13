# WhatsApp Cloud API (pricing, window, webhooks, sending, policy, onboarding)

Last verified: 2026-12-11 (T315 spike: webhook identity, interactive limits, send semantics, webhook
delivery, terms) against Meta's pages below; prices, onboarding and tunnels last verified 2026-12-01.
Spot-check prices, limits and versions before depending on them.
`M/` = `https://developers.facebook.com/documentation/business-messaging/whatsapp/`.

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
business; each new user message or call resets it to 24 hours. Inside it: text, media and interactive
messages, and automation is allowed. Outside it: approved templates only. Meta notes a rare known issue where a
message arrives but a reply inside the window fails. (`M/get-started`, `M/pricing`, `M/messages/send-messages`)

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
- Retries after a non-200 (or a failed delivery): immediately, then several more times with decreasing
  frequency, dropped after 7 days; they can cause duplicates. Payloads up to 3 MB. A POST may batch
  up to 1,000 updates (`entry[].changes[]`, `messages[]`, `statuses[]`), not guaranteed: handle each
  update on its own. Webhooks can be delayed or arrive out of order; `timestamp` is whole seconds, so it
  alone does not order events. (`M/webhooks/overview`, `M/webhooks/create-webhook-endpoint`)
- **No response deadline is documented** (checked 2026-12-11 on the overview, the endpoint page and the
  throughput page). The only figures are the load-test targets: median latency at most 250 ms, under 1% above
  1 s. Third parties quote 5 s (360dialog, a different provider); treat that as unverified. Answer 200 fast
  and do the work in a job. Only a 200 counts as acknowledged. (`M/throughput`)
- Signature: HMAC-SHA256 "of the JSON payload" with the app secret, compared to the hex after `sha256=`.
  The page does not say raw bytes versus re-serialised, nor how non-ASCII is escaped: verify over the exact
  received bytes, before parsing. (`M/webhooks/create-webhook-endpoint`) mTLS is optional, per app, not set
  per number.
- Message IDs are `wamid.` strings; a status webhook is keyed by (ID, status). When a user has the chat open, a
  message is `read` with no `delivered` webhook. A `failed` status may come late. Keep the furthest status
  (sent, delivered, read, played); a late `sent` never replaces a `failed`. (`M/webhooks/overview`,
  `M/webhooks/reference/messages/status`)
- Statuses: `sent`, `delivered`, `read`, `failed`, `played`; `delivered` may be skipped; a
  `pricing` object appears once; `errors[]` only on failure. (`M/webhooks/reference/messages/status`)
- Routing: `entry[].changes[].value.metadata.phone_number_id` identifies the business number. (`M/webhooks/overview`)
- **User identity (checked 2026-12-11).** The business-scoped user ID (BSUID) is **always present**, "regardless
  of whether the user has enabled the username feature": `contacts[].user_id` and `messages[].from_user_id`
  on inbound messages; `contacts[].user_id` and `statuses[].recipient_user_id` on statuses. The phone number
  is **conditional**: `contacts[].wa_id` and `messages[].from` (`statuses[].recipient_id`) are omitted when the
  user has adopted a username and the business has not messaged them, been messaged by them, or has them in its
  contact book in the last 30 days (per business number). A `failed` status has no `contacts` block at all.
  `contacts[].profile.username` is present only with a username. The docs tell businesses to rely on
  `from_user_id`/`user_id`. The BSUID is scoped to the business portfolio (a number of another portfolio
  cannot use it) and **can change**: when the user changes number, a `user_changed_number` system message
  carries `system.previous_user_id`; when it changes with no phone shareable, `user_changed_user_id` does
  (changelog 11 Aug 2026). So key the contact on the BSUID, keep the phone as optional data, and expect a
  merge case. `parent_user_id` exists only for enrolled managed businesses: ignore it.
- Sending to a BSUID: `recipient: "<BSUID>"` instead of `to`; if both are given `to` wins. The response then
  has `contacts[].input` and `user_id` and no `wa_id`. Authentication templates with one-tap, zero-tap or
  copy-code need a phone number. (`M/business-scoped-user-ids`, `M/messages/text-messages`)
- Inbound interactive replies: `interactive.type` is `button_reply` (`id`, `title`) or `list_reply` (`id`,
  `title`, `description`), plus `context.id` (the wamid of the message that held the button). A reaction is
  `reaction.message_id` and `reaction.emoji` (omitted when the user removes it). An unsupported type arrives
  with `type: "unsupported"` and `errors`. (`M/webhooks/reference/messages/interactive`, `.../reaction`)

**Sending.**
- `POST https://graph.facebook.com/<version>/<PHONE_NUMBER_ID>/messages`, Bearer token, body with
  `messaging_product: "whatsapp"`, `to`, `type`. Latest version v27.0 (4 Nov 2026). (`M/messages/text-messages`, Graph API changelog)
- Limits (checked 2026-12-11): text body up to 4,096 characters. **Reply buttons:** at most 3; `title`
  up to 20 characters and unique; `id` up to 256; body up to 1,024 (required); footer up to 60; header
  optional. **List:** up to 10 sections and **10 rows in all**; row `title` up to 24, `description` up to 72,
  `id` up to 200; section title up to 24; the list's button text up to 20; **body up to 4,096** (not 1,024);
  footer and header text up to 60. (`M/messages/interactive-reply-buttons-messages`,
  `M/messages/interactive-list-messages`, `M/messages/text-messages`)
- **No idempotency key, and no client-supplied message ID, is documented on any send page** (checked
  2026-12-11). A send that returns 200 gives a `wamid` and means only "accepted", not delivered; the result
  arrives as statuses. The page says nothing about a send that times out, so a retry after an unknown result
  can deliver twice. Meta retries undeliverable messages itself for 30 days (10 minutes for authentication
  templates); with no `delivered` by then, assume dropped. (`M/messages/send-messages`)
- `biz_opaque_callback_data` (up to 512 characters, a string you set on the send) comes back on that
  message's status webhooks. It can tie a status to our outbound row. Not verified: that text and interactive
  sends accept it. (`M/webhooks/reference/messages/status`, changelog)- The client renders `*bold*`, `_italic_`, `~strike~`, monospace, lists and quotes. (https://faq.whatsapp.com/539178204879377/)

**Inbound non-text.** Voice notes arrive as audio with `voice: true` (for example OGG/Opus). Media
URLs from `GET /<MEDIA_ID>` need the token and expire after 5 minutes; media IDs after 7 days.
Unsupported types arrive as `type: "unsupported"`. (`M/webhooks/reference/messages/audio`, `M/business-phone-numbers/media`)

**Policy (checked 2026-12-11).** Meta Terms for the WhatsApp Business Platform, last modified 23 Sep 2026
(in force for existing users since 15 Jan 2026, per press; new users since 15 Oct 2025). Section 4.7 bars
"AI Providers" (providers and developers of AI or machine-learning technology, such as LLMs and general-purpose
assistants) from using the platform to offer their AI when it is "the primary (rather than incidental or
ancillary) functionality", and Meta decides in its sole discretion. The section **does not name or permit
business-specific customer-service or booking assistants**; that reading comes from the "primary versus
incidental" wording and from vendor explainers (respond.io: business-specific bots for bookings and support are
allowed, the chatbot must serve a defined business function), not from a Meta sentence. A business may use an AI
provider as its Solution Provider. Platform data may not be used, directly or indirectly (anonymised,
aggregated and derived included), to create, train or improve any machine-learning model; fine-tuning one for the
business's exclusive use is allowed. The Terms have no AI-disclosure duty. The Business Messaging Policy (last
updated 23 Sep 2026): automation is allowed inside the 24-hour window; automated replies need a clear route to
a person (a transfer in chat, phone, email, web support, a form); a business may message only people who opted in
(gave their number or username and agreed to be messaged). (https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform,
https://whatsappbusiness.com/policy/) **Residual risk:** whether Meta treats a vendor that sells a
business-specific AI receptionist as an "AI Provider" is Meta's call. It is a legal and onboarding question for
the pilot (T318, the Tech Provider path), not something the Cloud API refuses technically.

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

## Connecting a salon's own number without our own business (researched 2026-12-13)

The owner has no registered business, so we cannot become a Tech Provider (business verification first). The
salon is a business, so it can be the client of a partner (BSP) that already is one. Checked against four questions:

| | 360dialog (direct client) | Twilio | Meta direct (the salon's own app) |
|---|---|---|---|
| Salon signs up alone, no partner needed from us | Yes: Client Hub direct sign-up, payment method, then Meta's Embedded Signup; the salon generates one API key per number (shown once; a new one revokes the old) | Self sign-up in the Twilio console, but Account SID and auth token, and its ISV path needs our own Meta app approved | Yes, but a developer app, a system user and a token: 30+ minutes of developer screens |
| Price | €49 (about $59) a month per number, Meta's fees passed through, no setup fee (360dialog's page; higher tiers vary by source) | $0.005 a message on top of Meta's | Meta's fees only |
| Keeps the number in the WhatsApp Business app (coexistence) | Yes, in its Embedded Signup: the app at 2.24.17 or later, used for some days (one guide says 7), a QR scan; open the app every 13 days or it disconnects | Not in its docs; one second-hand report says not for Tech Provider numbers | Only through a Tech Provider's Embedded Signup |
| Israel (+972) | A third-party table lists Israel as fully supported for coexistence; not on a Meta page | Not checked | Not on a Meta page |

Also: 360dialog can submit a salon's business documents to Meta for it (partner-led verification, up to 3 tries),
so the salon's display name can show. Its number-level webhooks are authenticated by a static header we set (for
example Basic auth), not by an HMAC like Meta's; partner-level webhooks carry `x-360dialog-signature` (HMAC-SHA256
of the raw body). Two sources disagree: confirm on a real account.

**Recommendation:** for the pilot, the salon becomes a 360dialog direct client and pastes its API key into
"חיבורים"; we add a 360dialog adapter behind `MessagingPort` (its API mirrors the Cloud API, base URL
`waba-v2.360dialog.io`, header `D360-API-KEY`). The key itself proves the salon controls the number: we read the
number from 360dialog with it before writing a `channel_connections` row. Cost €49 a month per salon (the salon's
or ours: the owner's call). Later, once there is a registered business, our own Tech Provider app with
Embedded Signup removes the copy-paste and the partner fee.

Sources: https://360dialog.com/whatsapp-api, https://docs.360dialog.com/docs/hub/create-account,
https://docs.360dialog.com/docs/hub/api-key, https://docs.360dialog.com/docs/hub/embedded-signup/whatsapp-coexistence,
https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding,
https://docs.360dialog.com/docs/resources/meta-business-verification/plbv,
https://docs.360dialog.com/partner/get-started/tech-provider-program/become-a-meta-tech-provider,
https://hookdeck.com/webhooks/360dialog/verify, https://docs.kapso.ai/docs/migrate/from-360dialog,
https://www.twilio.com/docs/whatsapp/isv/tech-provider-program, https://github.com/Pulsar-dating-app/ai-employees/pull/149,
https://chakrahq.com/product/whatsapp/tools/whatsapp-coexistence-support/

## Recommended approach for this project

Go direct to the Cloud API behind `MessagingPort` unless T314 finds a blocker. Verify the HMAC on
the raw body, store the message once by its ID, answer 200, and do the turn in a job. Key contacts
on the channel's user ID with the phone number optional. Build and test on the fake and the
simulator; use the test number and TryCloudflare only for the M2 demo.

## Gotchas

- Dedupe inbound by message ID and statuses by (message ID, status), keeping the keys at least 7 days (the
  retry window); no ordering guarantee, and `timestamp` is whole seconds; status only moves forward.
- A send has no idempotency key: write the outbound row first, send at most once, and on an unknown result
  record it and do not resend (ADR-031).
- Window expiry: store the last inbound time; anything after 24 hours needs a (paid) template.
- Past 1,000 replies a month with no payment method, replies silently stop: watch `failed` statuses.
- Hebrew option names may exceed 20/24 characters: shorten or fall back to numbered text. The WhatsApp eval set
  (`make eval EVAL_ARGS="--set whatsapp"`, T315) reports the share of slot labels of at most 24 characters and the
  numbered-text fallback rate, so the figure is measured on her real labels. The list's body
  allows 4,096 characters but the buttons' only 1,024: the smaller bound is the safe one for both.
- Fetch media at once (5-minute URLs).

## Cost

Development: free (test number, free tier, TryCloudflare). Pilot: Meta's per-reply charge past the
free tier. A third-party table lists Israel at about $0.0061 per service or utility message and
$0.0406 per marketing message from 1 Oct 2026 (https://docs.gallabox.com/pricing-and-billing/whatsapp-pricing/rate-card.md).
Providers: Twilio adds $0.005 per message; 360dialog charges about €49 a month per number.

## Not verified

- Israel rates on Meta's own rate card (only in its downloadable files); a second source says $0.0053.
- Whether the test number needs business verification.
- Coexistence for +972 numbers (a vendor says yes; Meta lists no countries; a second third-party table says yes, 2026-12-13).
- 360dialog: today's tiers, whether number-level webhooks can be signed, and that coexistence works for a +972 number in its Embedded Signup.
- Any RTL rendering of Hebrew mixed with Latin text or digits in buttons and lists: Meta's pages say nothing and
  a search found only third-party samples with Hebrew titles. Test on real iOS and Android in T318.
- Whether Meta counts characters by code point or UTF-16 unit for the 20 and 24 limits (Hebrew letters are one
  unit either way; an emoji is two in UTF-16). Count code points and keep margin.
- The webhook response deadline: none is documented (see Webhooks).
- That `biz_opaque_callback_data` is accepted on text and interactive sends.
- Whether the signature is computed over the raw bytes or over an escaped re-serialisation (the page says "the
  JSON payload"; verify raw bytes and, in T318 on the real test number, confirm with a real Hebrew body).
- An explicit AI-disclosure duty (none in the Terms or the policy page; "do not mislead" only).
- How Meta applies section 4.7 to a vendor selling a business-specific AI receptionist (see Policy).

## Links

- https://developers.facebook.com/documentation/business-messaging/whatsapp/
- https://developers.facebook.com/docs/graph-api/webhooks/getting-started
- https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids
- https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint
- https://developers.facebook.com/documentation/business-messaging/whatsapp/throughput
- https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform
- https://whatsappbusiness.com/policy/
- https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
- https://www.twilio.com/en-us/whatsapp/pricing
