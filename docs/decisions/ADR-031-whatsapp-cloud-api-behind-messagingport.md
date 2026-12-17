# ADR-031: WhatsApp through Meta's Cloud API, direct, behind `MessagingPort`; send at most once

## Status

Accepted, 11 December 2026 (the Phase 3 channel spike, T315 step 1; the owner approved Q1 to Q5 of the T315 brief the
same day). Amends ADR-021: Decision 2 (the snapshot, below), Decision 4 (the send's idempotency key, below) and Decision 8
(this is the adapter the spike chose). No Decision text of ADR-021 is edited; a dated note there points here.

## Context

ADR-021 left the first provider to the spike, with Meta's Cloud API, direct, as the default candidate, and left
Decision 2's "per-channel typed overrides in the receptionist configuration, compiled into the snapshot" open for the
first channel task. The spike (2026-12-11, `docs/references/whatsapp-cloud-api.md`) found: no blocker; the user's
business-scoped ID is always in the webhook and the phone number is not; a send has **no idempotency key and no
client message ID**; no webhook response deadline is documented; list bodies allow 4,096 characters, button bodies 1,024;
and Meta's Terms (4.7) do not name business-specific assistants as allowed (a reading, not a sentence: see Consequences).

## Decision

1. **Provider.** Meta's WhatsApp Cloud API, direct, behind `MessagingPort` (`channels` module). No provider's own SDK; the
   Graph adapter is T318. Until then the port has an in-memory fake and a local simulator adapter (ADR-021 decision 12).
2. **What is per business and what is the platform's.** Per business, a `channel_connections` row holds the provider's
   `phone_number_id` (unique per provider) and a status, and **no credential column** in T315; the access token comes with
   T318, stored under the encryption scheme T303 sets. The platform holds one Meta app: its **app secret** (webhook
   signature) and **verify token** (the GET handshake) are settings, never database rows, and are local test values in
   development.
3. **Identity.** A contact's channel identity is the **BSUID** (`contacts[].user_id`, `messages[].from_user_id`), the one
   identifier always present. The phone (`wa_id`/`from`) is optional and is marked verified only when WhatsApp sent it.
   The BSUID can change (a user who changes number, or a username change); a merge of two identities is out of scope here
   and is a known case for the pilot. `parent_user_id` is ignored.
4. **Send semantics: at most once.** The API takes no idempotency key and the docs say nothing of a timed-out send, so a
   retry after an unknown result can reach the customer twice. Therefore: an outbound `channel_messages` row per (turn,
   part) is written **before** the call; a 2xx with a message ID marks it `sent`; any other outcome that may have reached
   Meta (timeout, connection reset, a crash between the call and the write) marks it `unknown` and is **never resent**; a
   definite refusal (4xx with an error body) marks it `failed`. A lost reply is cheaper than a double one: the customer
   can write again, and a status webhook may still show the truth. Delivery status moves forward only, deduped by
   (message ID, status). `biz_opaque_callback_data` may later tie a status to our row (not verified for text sends).
5. **Limits are capability metadata, not owner settings**: 3 buttons, title 20; list 10 rows, row title 24, button text 20;
   body 1,024 for every interactive message (the smaller bound, though a list body allows 4,096); text 4,096; window 24 h.
6. **No snapshot v3 (amends ADR-021 decision 2 for now).** Snapshot v2 has no channels and T315 adds none. In Phase 3
   WhatsApp is on for a business when it has an active connection. The "typed override in the configuration" of decision 2
   becomes a new schema version when the owner first asks for a per-channel difference (reply length, choice style);
   until then no override exists and no snapshot field is empty on purpose. Conversations pinned to v1 or v2 answer on
   WhatsApp unchanged. The "one receptionist, no second prompt" rule of decision 2 stands.
7. **Idempotency of our own turns replaces decision 4's "idempotency key to the provider":** the inbound message is stored once
   by (business, provider message ID); a turn's `message_key` derives from the folded message IDs (ADR-023); the outbound
   row of decision 4 above is what stops a second send.

## Consequences

Good:

- No new account, dependency or vendor fee; the whole path runs on the laptop; the adapter is the only Meta-specific code.
- The webhook and the turn are safe to repeat: duplicates, a 7-day retry and a worker crash cause at most a missing reply.

Bad:

- A reply can be lost silently on an unknown result; nothing resends it. The owner may later want a "send the apology
  once" rule after an `unknown` row; today there is none.
- **Terms risk, not a technical block.** Section 4.7 bars "AI Providers" whose AI is the primary functionality and says
  Meta decides, without naming business-specific assistants. We rely on the business-specific reading (a salon's own number,
  one business's Brain, a clear route to a person) as vendors and press do. It is a legal and onboarding question for T318
  and the pilot (Tech Provider review), not the code's.
- No response deadline is documented, so the webhook answers 200 as soon as the message row is stored, and Meta's load
  targets (median 250 ms, 1% over 1 s) become ours.
- RTL rendering of Hebrew in buttons and lists is unverified on real phones until T318.

## Alternatives considered

- **A solution provider (Twilio, 360dialog).** An account and a per-message fee (about $0.005 each, or about 49 euro a month a
  number); it is the fallback behind the same port if Meta's review blocks a vendor like us.
- **Resend an `unknown` send once.** A double message in a booking conversation is worse than a missing one; with no key
  there is no way to make it safe.
- **A snapshot v3 with a `channels` section now.** Nothing would read it; the schema change is cheap when someone asks.

## Revisit when

Meta documents an idempotency key or a client message ID on send (then resend `unknown` rows with it); T318 finds Meta's
review treats us as an AI Provider (then the solution-provider fallback); or the owner asks for a per-channel setting.

## Note, 2026-12-17 (T318: the Graph adapter built)

`GraphMessaging` (`channels/graph.py`) is the direct adapter of decision 1: text, buttons and a list to Meta's
`/<number id>/messages` with the business's own token, opened for each send under the job principal and dropped after it. Decision
4 holds as written, and the outcome is mapped on `error.code`, not on the HTTP status (Meta's own advice, and no status is
documented for a send error): a code of the refused table is `REFUSED`, Meta's "unknown error" and "temporarily unavailable"
codes are `UNKNOWN` even on a 4xx, and only a code in neither table falls back to the status class (4xx `REFUSED`, the rest
`UNKNOWN`). A connection that could not be made is `REFUSED`; a timeout or a reset after the request began is `UNKNOWN`. A list
always carries a section title. The send's log line holds Meta's numeric code and the status, nothing else. The reference's
"Connecting the test number" has each page and date. Still open until the owner's phone run: whether the test number takes `recipient`.
