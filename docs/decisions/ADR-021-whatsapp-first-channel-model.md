# ADR-021: WhatsApp is the first customer channel; one channel model for WhatsApp and voice

## Status

Accepted, 1 December 2026. Partly supersedes ADR-001 (when the voice runtime arrives), ADR-011
(the M3 channel line; adds the asynchronous channel shape) and ADR-015 (the gate moves to M4).

T315, 11 December 2026 (ADR-031, ADR-032): the spike chose Meta's Cloud API, direct (decision 8), with no blocker found.
Decision 2's per-channel overrides in the snapshot are not built: there is no snapshot v3; WhatsApp is on when a business has
an active connection, and an override becomes a new schema version when the owner first asks (ADR-031 decision 6).
Decision 4's "idempotency key" does not exist on Meta's send: our own outbound row and at-most-once rule replace it
(ADR-031 decision 4). Decision 5's contact identity is the BSUID, always present; the phone is optional (ADR-031
decision 3). Decision 9's webhook principal is ADR-032. No Decision text above is edited.

## Context

v1.1 made voice the first real customer channel (M3), before the pilot (M4). The owner decided on
2026-12-01 to start with a WhatsApp receptionist: it is cheaper and simpler to validate with the
first businesses than a Hebrew phone agent (no STT/TTS benchmark, no SIP, no latency budget), and
Israeli salon customers already book over WhatsApp. Voice stays a planned channel the business can
choose later, so the foundations must serve both without a rewrite. ADR-011 already puts one
channel-agnostic conversation core in the API; this ADR fixes what "channel" means around it.
WhatsApp facts (window, webhooks, pricing, policy) are in `docs/references/whatsapp-cloud-api.md`;
anything marked there "Not verified" is confirmed by the Phase 3 channel spike.

## Decision

1. **Order.** M2 (MVP) = the text receptionist that books, reached by customers on WhatsApp.
   M3 = Pilot (cloud, legal review, real salons on WhatsApp). M4 = Voice. Dev plan: Phase 4 is
   the Pilot, Phase 5 is Voice. ADRs 001-020 and older task files say "M3" for voice and "M4"
   for the pilot: read them by name, not by number.
2. **One receptionist, many channels.** The Brain, receptionist configuration and snapshot are
   channel-neutral. Brain tables hold no channel-specific facts. The business enables channels in
   its receptionist configuration (compiled into the snapshot); per-channel differences are typed
   overrides there (reply length, choice lists, spoken style), never a second prompt or Brain.
3. **Turn interface.** The core takes an inbound turn (conversation, contact, channel kind, text,
   attachment kinds) and returns a structured reply: ordered parts of plain text and choice lists
   (options with stable IDs), plus events. The core emits no markup (no Markdown, HTML or SSML).
   Each channel adapter renders the reply: buttons on the web, reply buttons or lists on
   WhatsApp, read-aloud options on a call.
4. **Two channel shapes.** Synchronous (playground, simulation, web chat, and later each voice
   turn) calls the core directly. Asynchronous (WhatsApp): a public webhook in the API verifies the
   provider signature, stores the inbound message once by provider message ID, and enqueues a turn
   job; the worker runs one turn at a time per conversation, folding in messages that arrived
   meanwhile; the reply goes out through `MessagingPort` with an idempotency key and its delivery
   status is recorded.
5. **Contacts.** A customer is a business-scoped contact, owned by the `receptionist` module. A
   contact has channel identities (channel kind plus the provider's user ID: WhatsApp's
   business-scoped user ID now, caller ID with voice) and an E.164 phone number when one is known;
   identities with the same phone number are one person across channels. WhatsApp may omit the
   phone number, so the receptionist asks for it when a tool needs one. When the channel verified
   the number, tools take it from the contact, never from model output.
6. **Conversation boundaries.** A conversation pins one snapshot (ADR-005). A call is one
   conversation. A WhatsApp thread stays one conversation until it is idle longer than a gap set
   by the channel task (default: the provider's customer-service window); the next message starts
   a new conversation on the then-active snapshot.
7. **A `channels` module**, added with its folder and import contract by the first channel task:
   channel connections (business, channel kind, provider, provider account ID, encrypted
   credentials, status, health) and provider messages (unique provider message ID, direction,
   delivery status). `channels` may import `receptionist`; `receptionist` never imports `channels`,
   so `make imports` keeps the core channel-agnostic. The voice runtime later reuses connections.
8. **Ports.** `MessagingPort` (send text and choice lists, fetch media, verify webhook signatures,
   capability metadata such as button limits and the reply window) with an in-memory fake and a
   local simulator that posts signed webhook payloads. The first adapter is chosen by the Phase 3
   spike; Meta's WhatsApp Cloud API, direct, is the default candidate. `STTPort`, `TTSPort` and
   `TelephonyPort` arrive with voice (M4).
9. **Tenant routing.** The webhook has no user. After the signature check, it finds the business
   only by mapping the provider account ID to a channel connection, through one narrow lookup, and
   runs everything else under a business-scoped principal like the job principal (ADR-020). The
   exact shape is that task's ADR.
10. **Handoff on WhatsApp:** an escalation in the owner inbox with summary and contact; the AI
    pauses on that conversation until the owner resumes it; the customer is told a person will
    reply. Live transfer remains the voice form (M4).
11. **M2 limits.** Replies only inside the provider's customer-service window; no template,
    marketing or outbound-first messages. Non-text inbound (voice notes, images) gets a polite
    "text only" reply and an offer to take a message, and is counted as unanswered. Owner
    notifications stay in the inbox until the pilot (IN-4). Meta's terms (section 4.7, 2026) allow
    a business-specific assistant but not a general-purpose one, require a clear path to a human
    (the handoff above), and forbid using WhatsApp data to train models.
12. **Local first.** Every channel test runs on the fake and the local simulator. A real WhatsApp
    test number (free Meta developer account, up to 5 recipients, inside the monthly free tier;
    a TryCloudflare tunnel needs no account) is an owner action, never needed for `make verify`.

## Consequences

Good:

- Real businesses can be piloted months earlier, with no paid speech or telephony vendor.
- Voice is an adapter plus `STTPort`/`TTSPort`/`TelephonyPort`; Brain, snapshot, tools, contacts
  and connections are already shaped for it.
- The import contract, not discipline, keeps channel code out of the core.

Bad:

- An asynchronous channel adds a webhook, ordering, retries and per-conversation serialisation
  before the MVP; text simulation does not cover them, so the simulator must.
- A public, unauthenticated webhook is a new attack surface in M2 (previously M3).
- Meta's policy and account approval become a product risk. Keeping a salon's existing number
  (coexistence) needs us to become a Meta Tech Provider (business verification, App Review); a
  pilot question.
- Since 1 October 2026 replies inside the window are free only for 1,000 messages per number per
  month; beyond that Meta needs a payment method (about $0.006 a reply in Israel, unconfirmed).
  Free for development, a small paid cost in the pilot.
- Milestone numbers in older documents now mean something else.

## Alternatives considered

- **Voice first (v1.1).** Paid vendors, Hebrew STT/TTS risk and latency work before any real user.
- **Web chat link only.** Free, but salon customers do not look for a website chat; it validates little.
- **A separate channel service.** Contradicts ADR-001; the API plus worker already handle webhooks and jobs.
- **A business solution provider (for example Twilio) from day one.** Extra per-message cost and
  an account; kept as the spike's fallback behind `MessagingPort`.

## Revisit when

The Phase 3 spike finds Meta's terms or onboarding block an AI receptionist; the pilot shows
customers prefer calling; or the async path cannot meet a reply time the owner sets.
