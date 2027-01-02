# AI Business OS — Product and Engineering Plan

**Version:** 1.11 · **Date:** 2 January 2027 · **Status:** Approved baseline (v1.11: a waiting list that the salon fills by hand, with the diary add-on; v1.10: a small gift for a regular customer, with the diary add-on; v1.9: our own appointment diary as a paid add-on; v1.8: Phase 3 scope, the web chat link and the improvement loop leave the MVP, owner decision 2026-12-10; v1.7: setup in chapters, T224; v1.6: setup starts with the website and files, and how the receptionist speaks is set on its own screen, owner decision 2026-12-09; v1.5: a source's suggestions are reviewed in "מוח עסקי", not confirmed in the chat, owner decision 2026-12-07; v1.4: the setup agent asks about a website or business documents, owner decision 2026-12-06; v1.3: the setup agent's requirement catalog and computed readiness, owner decision 2026-12-05)

This document is the single source of truth for product scope and architecture. Every requirement carries a milestone tag (`M0`–`M4` or `Later`) stating when it must hold. Tasks and their order live in [`docs/plan/mvp_dev_plan.md`](../plan/mvp_dev_plan.md), not here.

## 1. Summary

AI Business OS takes a business owner from no structured setup to a tested, working AI receptionist.

1. **Business Setup Agent** — interviews the owner, reads the sources the owner provides (website, files), finds missing or conflicting information, and proposes structured knowledge and receptionist configuration for approval.
2. **AI Receptionist** — answers customers on the channels the business enables (WhatsApp first, phone calls later) from approved knowledge, performs permitted actions (booking), escalates safely and records outcomes.

The central asset is the **Business Brain**: a structured, versioned, permission-aware record of how a business works. It does not depend on any one agent, so future sales, support and operations agents can reuse it.

> **Product thesis.** A business owner should not have to learn how to configure AI. The AI should learn the business, show its work, ask for approval where needed, and deploy a reliable digital employee.

### 1.1 Baseline decisions

| Decision | Direction |
|---|---|
| Market | Generic core. First vertical: **salons and beauty** (appointment-based, no health data). Interview questions, seed data, eval cases and the demo use this vertical. Clinics are excluded until the M4 legal review. |
| Vertical knowledge | A template stored as data (questions, checklists, entity hints, seed values). No vertical-specific code branches. |
| Language | Hebrew first (RTL, default locale), English second; built for more languages. |
| Product shape | Conversational setup workspace plus a visual review dashboard. First operational agent: the receptionist — one per business, reached through the channels the business enables: owner playground and simulation from M1, **WhatsApp for customers from M2**, phone calls from M4. |
| Channels | WhatsApp first (owner decision, 2026-12-01; ADR-021): simpler and cheaper to validate with the first businesses than a voice agent. The Brain, receptionist configuration and snapshot are channel-neutral, so voice is added later as a channel a business can choose. |
| Architecture | Modular monolith API, a job-queue worker, and (M4) a separately deployable voice runtime. WhatsApp needs no new process: the API receives the webhook and the worker runs the turn. No microservices, no agent swarm. |
| Environment | Local-first: M0–M2 run entirely on a laptop in Docker so an AI agent can start and verify everything. WhatsApp is tested against a local simulator; a real test number is an optional owner step. |
| Spending | Only LLM API usage before the pilot (M3). WhatsApp in M2 uses Meta's free developer test number, inside the free tier of 1,000 service replies per number per month. Cloud hosting and other paid services at M3; voice and telephony vendors at M4. No billing or monetization work. |
| Who builds | One owner directing AI coding agents (Claude Code). No human team assumed. |

## 2. Goals, non-goals and principles

### 2.1 MVP goals and non-goals (MVP = M1 + M2)

**Goals.** The setup agent interviews the owner and ingests a website and documents into a structured Brain; every extracted fact keeps its source, confidence and status. The owner reviews, edits, approves (individually or in bulk) and rejects proposed facts, and configures receptionist behavior and the M2 workflow set. A receptionist answers customers on WhatsApp in Hebrew from the published Brain and books into the owner's Google Calendar. Unknown, sensitive and unsupported requests end in a message or a handoff, never a guess. The owner tests with generated scenarios before publishing and can roll back. Every important action is traceable and testable.

**Non-goals.** Voice and telephony (M4); cloud deployment and real pilot businesses (M3); WhatsApp template, outbound or marketing messages; transcribing WhatsApp voice notes; cancellation, rescheduling, staff-specific booking or more than one calendar; semantic search and embeddings; verticals other than salons and beauty; a general CRM or ERP; a free-form visual workflow builder; autonomous publication of critical facts or policies; multiple independently acting AI employees; outbound campaigns; an agent marketplace; custom speech-model training; billing, metering or resellers.

### 2.2 Product principles

1. **Facts before prompts.** Business truth lives in structured, versioned data, not in a large system prompt.
2. **Approval before authority.** The model proposes; application code decides what is trusted and executable.
3. **Evidence and provenance.** Every fact identifies its source and verification state.
4. **Deterministic execution.** The LLM interprets language and recommends actions; ordinary code validates and executes them.
5. **Safe failure.** Without reliable information or a working integration, the receptionist says so, takes a message or hands off.
6. **Industry-agnostic core.** Vertical templates supply questions, entities and workflows as data.
7. **Provider independence.** LLM, messaging, speech, storage, calendar and telephony sit behind ports.
9. **Channel-neutral core.** What the business knows and allows is the same on every channel; channels only change how a reply is delivered.
8. **Human-readable operations.** Owners can see what the system knows, what it can do and why it acted.

## 3. Milestones and roadmap

| Milestone | Definition | Paid services |
|---|---|---|
| **M0 Foundation** | Local stack, CI, auth, business workspace, tenant isolation, RTL web shell | None |
| **M1 Brain demo** | Walking skeleton first, then setup interview, website and file ingestion, proposals and review. Ends with the Brain demo (3.2), text only. | LLM usage only |
| **M2 Receptionist that books, on WhatsApp** | Receptionist configuration, Google Calendar booking, the WhatsApp channel, simulation, publish and rollback. **M1 + M2 = the MVP.** Exit criteria in 13.1. | LLM usage only (WhatsApp test number inside Meta's monthly free tier) |
| **M3 Pilot** | Cloud deployment, monitoring, legal review, deferred security items, real salons on WhatsApp | Yes |
| **M4 Voice** | LiveKit runtime, Hebrew STT/TTS chosen by benchmark, Israeli phone number, call forwarding and transfer, as a channel a business can enable | Yes |

Ordered tasks, owner actions and per-phase exit checks: [`docs/plan/mvp_dev_plan.md`](../plan/mvp_dev_plan.md).

### 3.1 Build order: thin end-to-end slice first

M1 starts with a **walking skeleton** that tests the Brain schema against its only consumer before the setup agent is built to fill it: (1) hand-entered Brain for a demo salon (seed data and plain forms) → (2) compiled, published snapshot → (3) text receptionist answering from it in Hebrew in a chat playground → (4) eval harness. A schema retrospective then fixes what the receptionist needed and the schema lacked. Only after that are the setup interview, ingestion and proposals built.

### 3.2 M1 exit: the Brain demo

1. Owner creates a salon business and is interviewed in Hebrew.
2. Owner gives a website; services, prices and hours appear as proposals with sources.
3. Owner uploads a price list that disagrees with the website; the conflict is shown and resolved.
4. Owner approves the remaining proposals (bulk allowed); every approved fact shows its source.
5. How the receptionist speaks (tone, greeting, handoff conditions) is set on its own settings screen, where the setup agent's suggestion from the interview can be approved; the interview never asks it (v1.6).
6. A snapshot is published; the playground receptionist answers from it and abstains on unknown questions. The result is a complete, inspectable Business Brain, set up in under 30 minutes of owner time.

### 3.3 Voice validation (M4)

- **Full Hebrew benchmark and telephony procurement (start of M4)** — see 6.5. No voice vendor is locked in before it completes.
- The optional free-tier sanity check that v1.1 placed after the walking skeleton is dropped (ADR-021). If useful, it runs as the first day of M4.

## 4. Users and core journeys

**Owner / administrator** explains the business without learning AI configuration, reviews the profile, connects tools, tests and manages changes. **Employee / manager** receives escalations and messages, reviews conversation summaries and updates approved information within their role. **Customer** wants fast, accurate answers, completed tasks and a clear path to a human.

| Journey | Flow | Tag |
|---|---|---|
| A — Create and understand a business | Sign up; create a workspace (name, location, category, time zone, optional website); the setup agent interviews, adapting to the vertical template and to answers already given; the dashboard shows discovered information, missing items and conflicts | M0–M1 |
| B — Gather and validate knowledge | Website and files become proposals for services, prices, hours, policies and FAQs, with conflicts and critical categories highlighted; the owner approves, edits or rejects | M1 |
| C — Configure the receptionist | The agent proposes tone, greeting and language behavior; the owner sets handoff rules, enables workflows, chooses the channels (WhatsApp from M2, a phone channel from M4) and connects Google Calendar (M2); the platform validates configuration, channel and integration health | M1–M4 |
| D — Test and activate | Generated scenarios and the playground show pass/fail with plain-language reasons; the owner fixes, reruns and explicitly approves publication; the previous snapshot stays available for rollback | M2 |
| E — Improve after launch | Conversations record outcomes and unanswered questions; repeated unanswered questions become proposals; approved changes ship only through a new snapshot | M2 basic, M3 full |

## 5. Requirements

Tag = the milestone at whose end the requirement must hold. `Later` = not scheduled.

### 5.1 Business workspace and identity

| ID | Requirement | Tag |
|---|---|---|
| WS-1 | Sign-up, login, password recovery and sessions through Supabase Auth | M0 |
| WS-2 | A user can create and switch between one or more business workspaces | M0 |
| WS-3 | Roles: owner, administrator, operator, viewer; every API call checks membership and role | M0 |
| WS-4 | Business profile: display name, category, address, explicit IANA time zone, contact details, website, languages | M0 |
| WS-5 | Tenant isolation on every business-owned row (9.4) | M0 |
| WS-6 | Invite team members by email; MFA enforcement | M3 |

Acceptance: a user cannot read or change another business's data by changing an ID (automated test per table). Scheduling code uses the business time zone, never server time.

### 5.2 Business Setup Agent

| ID | Requirement | Tag |
|---|---|---|
| SA-1 | Conversational interview with streamed responses (SSE); structured extraction from owner answers with schema-constrained output | M1 |
| SA-2 | Next question chosen by code from the vertical template's requirement catalog: the Brain's coverage (computed, never stored) gives the readiness, what is still missing and the candidates, and the model words one of the top three. A question waits for what it depends on, is not asked when it does not apply, and can be put off ("לא עכשיו"). The agent says why it asks, in the catalog's text (ADR-025) | M1 |
| SA-3 | Onboarding state persisted; resumes after browser refresh or worker restart. Leaving is the pause: the owner comes back to where they left off (no pause button in M1) | M1 |
| SA-4 | Live Brain panel updates during the conversation. What the owner says is recorded at once and shown back with an undo (ADR-010, ADR-025); what the agent inferred waits as a suggestion in the review screen. A finished website or file is told in the chat (what was read and found, with a link to review); confirming, correcting or rejecting a source's suggestion in the chat itself is Later (v1.5) | M1 |
| SA-5 | Salon vertical template as data: the requirement catalog (per requirement its tier, critical or useful; its group; the step that asks it, or `settings` for what is filled on the settings screen and never asked; what it depends on; when it applies; what in the Brain satisfies it; whether a website or business documents usually answer it; its question and why-we-ask texts), versioned and checked when it loads (ADR-025). The demo salon's seed data is a file of its own | M1 |
| SA-6 | Additional vertical templates; voice-based onboarding; several owners contributing | Later |

Acceptance: the agent never re-asks a confirmed fact, or what the owner said there is none of, without stating a reason. A fact the owner states is stored as owner-sourced and approved, with an undo, when the owner's words are found verbatim in their message (9.2); a fact the agent inferred becomes a proposal (source = interview); a hedged answer records nothing. What the owner says there is none of is recorded apart from the Brain's tables and the snapshot, and counts as answered (ADR-025).

### 5.3 Knowledge acquisition

| ID | Requirement | Tag |
|---|---|---|
| KA-1 | Website ingestion restricted to the owner's domain, with page, size and time limits | M1 |
| KA-2 | SSRF protection: block private ranges, localhost, link-local and metadata endpoints, unsafe redirects | M1 |
| KA-3 | Uploads: PDF, DOCX, TXT, CSV, with file type and size limits | M1 |
| KA-4 | Originals stored in Storage apart from extracted text; raw extracted text kept for provenance | M1 |
| KA-5 | Extract services, prices, durations, hours, policies, staff and FAQs into proposals with source references | M1 |
| KA-6 | Detect conflicts and duplicates between proposals and the approved Brain | M1 |
| KA-7 | Manual creation and editing of any Brain entity | M1 |
| KA-8 | Pages and documents are untrusted data, never instructions (tested by injection eval cases) | M1 |
| KA-9 | Malware scanning; retention and deletion policies for originals and extracted text | M3 |
| KA-10 | OCR; Google Maps / Business Profile as a source (parked, not accepted); import of prior conversations; scheduled refresh with change and staleness detection | Later |

### 5.4 Business Brain, preferences and policies

| ID | Requirement | Tag |
|---|---|---|
| BB-1 | Typed tables for identity, locations, hours and exceptions, services (price, duration), employees, policies, FAQs, preferences | M1 |
| BB-2 | Proposal lifecycle for every suggested change (9.2) | M1 |
| BB-3 | `knowledge_facts` only for long-tail facts that fit no typed table. Until then, what fits no typed table becomes a FAQ suggestion ([Phase 2 plan](../plan/phase-2-plan.md) D8) | Later |
| BB-4 | Every fact records source, status, actor and timestamps; effective dates where relevant; proposals record confidence | M1 |
| BB-5 | Snapshots compiled from approved data only (8.3) | M1 |
| BB-6 | Receptionist configuration (behavior, enabled channels with typed per-channel overrides, enabled workflows, escalation rules, permitted actions) as typed configuration compiled into the snapshot. Brain tables hold no channel-specific facts | M2 |
| BB-7 | Integration capabilities recorded per connection | M2 |
| BB-8 | Multiple locations with routing rules; semantic retrieval over long-form documents (trigger in 6.3) | Later |
| PP-1 | Tone, formality, brevity, greeting; supported languages and language-switch behavior | M1 |
| PP-2 | Topics the receptionist may or may not discuss; rule for unknown questions; handoff conditions | M1 |
| PP-3 | Outside-hours behavior; explicit list of actions the AI may perform; upselling permission (M2). Transcript retention setting, with the retention and deletion controls of section 11 (M3, v1.8) | M2, M3 |
| PP-4 | Call recording setting, default off | M4 |

Operational facts come only from approved structured data or a live connected system (9.3). Preferences never override safety constraints, legal obligations, permissions or approved policies.

### 5.5 Workflows

Workflows are typed templates with parameters, validation, execution state and audit events. There is no general-purpose workflow language.

| ID | Workflow | Tag |
|---|---|---|
| WF-1 | FAQ answer (from the snapshot) | M1 |
| WF-2 | Take a message (name, phone, message → owner inbox) | M1 |
| WF-3 | Hand off to a human: text = escalation in the owner inbox with summary and contact; WhatsApp = the same, and the AI pauses on that conversation until the owner resumes it; while it is paused the owner answers the customer from the inbox, inside the 24-hour window (v1.8); voice = live transfer (6.5) | M1 text, M2 WhatsApp, M4 voice |
| WF-4 | Lead capture | M2 |
| WF-5 | Availability check | M2 |
| WF-6 | Booking (create only) | M2 |
| WF-7 | Cancellation and rescheduling by the customer, only for a business with the booking add-on (IN-7). The customer is recognised by the WhatsApp contact, never by a typed name or number (v1.9) | M3 |

**Booking scope (M2).** One Google Calendar per business. Fixed service durations from `services`. Availability = business hours and exceptions ∩ calendar free/busy, in the business time zone (including daylight-saving edges). Create-booking only; no staff assignment or staff rules. The server re-checks free/busy before creating, and the customer is told "booked" only after Google confirms the event. A business with the booking add-on (IN-7) books per staff member in our own diary instead (v1.9, ADR-046).

### 5.6 Integrations

| ID | Requirement | Tag |
|---|---|---|
| IN-1 | Google Calendar via `CalendarPort`: OAuth connect, encrypted token storage and refresh, free/busy, create event with idempotent ID, health check | M2 |
| IN-2 | Every adapter publishes capability metadata; connecting a provider never implies every operation is supported | M2 |
| IN-3 | Israeli telephony via `TelephonyPort` (6.5); webhook signature verification and replay protection | M4 |
| IN-4 | Owner notifications outside the dashboard (email, SMS, WhatsApp) | M3 |
| IN-5 | Other calendars and booking systems; CRM adapters; more telephony and messaging providers | Later |
| IN-6 | WhatsApp via `MessagingPort` (6.6): connect a business number (provider account ID, encrypted credentials), webhook signature verification, replay protection and duplicate suppression, delivery status, health check | M2 |
| IN-7 | Our own appointment diary, an optional paid add-on beside Google Calendar, which stays the default: staff, their hours and time off, booking rules, starting from a ready template the owner adjusts (v1.9). With it, the owner may set a small gift after a number of visits: the diary counts and marks who is due, and no customer is told (v1.10). It also has a waiting list that the salon fills by hand, and when a time opens the salon phones the customer (v1.11) | M3 |

### 5.7 AI receptionist

| ID | Requirement | Tag |
|---|---|---|
| RC-1 | Channel-agnostic conversation core in the API (8.4) | M1 |
| RC-2 | Hebrew-first answers from the pinned snapshot; abstains when the snapshot lacks the answer; intent detection | M1 |
| RC-3 | Owner chat playground showing which facts and tools each reply used; transcript and structured outcome record per conversation | M1 |
| RC-4 | Lead capture and booking against the real calendar; tool execution audit trail | M2 |
| RC-5 | Fallback to take-a-message on model or integration failure | M2 |
| RC-6 | Public customer chat link per published receptionist, rate-limited. Moved out of the MVP (v1.8): back if a pilot salon asks for a website chat | Later |
| RC-7 | Inbound phone calls as a channel adapter; fallback on speech failure | M4 |
| RC-8 | Outbound messages and callbacks with consent (WhatsApp templates); transcribing WhatsApp voice notes; more workflow templates | Later |
| RC-9 | WhatsApp channel: messages to the business's number reach the core; replies rendered as text, reply buttons or lists; one turn at a time per conversation; replies only inside the customer-service window; non-text messages get a polite text-only reply and an offer to take a message | M2 |
| RC-10 | Contacts: a customer has channel identities (WhatsApp's business-scoped user ID now, caller ID with voice) and an E.164 phone number when known; the same phone number is the same person across channels. WhatsApp may omit the number, so the receptionist asks for it when a tool needs one | M2 |

### 5.8 Simulation, evaluation and analytics

| ID | Requirement | Tag |
|---|---|---|
| SIM-1 | Text simulator running the conversation core against a fake `CalendarPort` | M2 |
| SIM-2 | Scenarios generated from the Brain (12.3) covering known and unknown answers, booking, out-of-policy requests, language changes and escalation; owners never write assertions | M2 |
| SIM-3 | Assertions on tool calls and final state, not transcript similarity | M2 |
| SIM-4 | Snapshot version on every run; plain-language failure reasons; rerun; mandatory suite runs on every publish candidate | M2 |
| SIM-5 | Audio simulation and real test calls, including interruption and barge-in | M4 |
| SIM-6 | Quality dashboards across real conversations | M3 |
| SIM-7 | WhatsApp simulator: signed webhook payloads posted locally, including duplicates, out-of-order messages, bursts and a message after the window | M2 |
| AN-1 | Owner inbox: conversations, outcomes, messages, escalations, bookings created | M2 |
| AN-2 | Unanswered questions; failed tools and integration errors; LLM cost per conversation | M2 |
| AN-3 | Repeated unanswered questions become proposals in the review queue (v1.8: needs real customers' questions) | M3 |
| AN-4 | Voice call counts, duration, outcome and escalation | M4 |
| AN-5 | Cost per successful task; pilot metrics (13.2) | M3 |
| AN-6 | Conversion and recovered-lead reporting; trends; knowledge-gap prioritization | Later |

## 6. Technology stack

### 6.1 Stack for M0–M2

| Layer | Choice |
|---|---|
| Web | Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui; next-intl with Hebrew (RTL) default and English second |
| API | Python 3.12 + FastAPI + Pydantic v2; SQLAlchemy 2 (async) + psycopg 3; managed with uv |
| Database, auth, files | Supabase local (Postgres, Auth, Storage) run by the Supabase CLI in Docker; SQL migrations in `supabase/migrations` |
| Background jobs | Postgres-backed job queue behind `JobQueuePort`; Procrastinate, confirmed in ADR-016 |
| LLM | Claude via the Anthropic API behind `LLMPort`; schema-constrained output; prompt caching for the snapshot |
| Calendar | Google Calendar API behind `CalendarPort` (M2) |
| Customer channel | WhatsApp behind `MessagingPort` (M2); first adapter chosen by the Phase 3 spike, default candidate Meta's WhatsApp Cloud API, direct (6.6) |
| Observability, secrets | Structured JSON logs with correlation IDs; `llm_calls` table. `.env` locally; `.env.example` committed, real values never |
| CI | GitHub Actions: lint, type checks, tests and tenant-isolation tests against Supabase local |
| Added at M4 | LiveKit Agents (Python) in `apps/voice-agent`; STT/TTS vendors chosen by benchmark; an Israeli telephony provider |

Architecture rules:
- **No agent framework.** Discovery, extraction, validation, configuration recommendation and the receptionist are typed Python functions calling `LLMPort`. Application code owns state, permissions and persistence; the model never writes to the database.
- **No durable-workflow engine.** Long work (crawling, extraction, simulation runs) is a job with an idempotent handler. Each job carries `business_id` and runs under that tenant context (9.4).
- **Boundaries.** The web app holds no provider secrets and talks only to the API (and Supabase Auth for sign-in). A WhatsApp webhook is verified and routed to one business in the API, and the turn runs in the worker (ADR-021). The voice runtime (M4) handles audio and call session only and calls the conversation core through an authenticated API scoped to one business. Extract a service only for a measured scaling, isolation or ownership reason.

### 6.2 Ports

Business logic depends on ports, never on a vendor SDK. Each port has a real adapter and an in-memory fake used by tests and simulation. Every adapter call records provider, model and version.

| Port | Responsibility | From |
|---|---|---|
| `LLMPort` | Model calls, structured output, cost and latency per call, spend cap | M0 |
| `StoragePort` | Original files and derived artifacts; signed, short-lived URLs | M0 |
| `JobQueuePort` | Enqueue, run and retry background jobs | M0 |
| `CalendarPort` | Free/busy, create event, capability metadata, health check | M2 |
| `MessagingPort` | Send replies (text, choice lists), fetch media, verify webhook signatures, capability metadata (button limits, reply window), health check | M2 |
| `STTPort`, `TTSPort` | Speech-to-text, text-to-speech | M4 |
| `TelephonyPort` | Numbers, inbound calls, transfer, caller ID | M4 |

### 6.3 Deferred, with the trigger that brings each back

None of these is used before M3 (Pilot).

| Deferred | Used instead | Trigger to adopt |
|---|---|---|
| Temporal | Onboarding state column + job queue | A workflow needs multi-day timers, signals or sagas |
| LangGraph | Plain typed functions + `LLMPort` | A flow needs branching checkpoints that plain code makes awkward |
| Redis | Nothing | A measured caching or rate-limit need the database cannot meet |
| AWS (RDS, S3, ECS Fargate, Secrets Manager) | Supabase local; `.env` | M3 cloud deployment decision |
| Terraform | Nothing | M3, once cloud environments exist |
| Auth0 / Clerk | Supabase Auth | M3, only if Supabase Auth fails a pilot requirement |
| Sentry, OpenTelemetry | Structured logs | M3 monitoring |
| Langfuse | `llm_calls` table | M3, when traces across real conversations are needed |
| PostHog | Nothing | M3, when real owners produce onboarding funnels |
| pgvector, embeddings | Snapshot in context | A real business's approved Brain no longer fits the context budget |
| Other LLM providers in production | Claude | The Hebrew LLM evaluation (6.4) favors another candidate |

### 6.4 LLM selection by evaluation

Development uses Claude. At the start of the pilot (M3; v1.8, with its own cost estimate for the owner's yes), the same versioned Hebrew eval set (12.2) runs through `LLMPort` against at least two LLM candidates, scored on accuracy, abstention, tool-call validity, Hebrew quality, latency and cost. The result is recorded in a new ADR that confirms or supersedes ADR-008. Vendor claims of Hebrew support are not evidence; eval results are.

### 6.5 Voice (M4): benchmark and telephony path

**Benchmark (start of M4).** Start with 30–50 consented Hebrew utterances, then expand the corpus to cover Israeli speaking styles and accents, male and female grammatical agreement, names, addresses, phone numbers, dates and prices, English product names inside Hebrew, noise and poor mobile audio, interruptions and barge-in, long pauses and changed minds, several intents per call, frustrated callers and out-of-policy requests. All candidates run on the same corpus, with human review of naturalness and task success. The candidate shortlist (at least two STT and two TTS providers with confirmed Hebrew support) is drawn up at the start of M4 from [`docs/references/voice-livekit-hebrew.md`](../references/voice-livekit-hebrew.md), re-checked on that day. Score word error rate, entity and number accuracy, latency, interruption handling, naturalness, pronunciation, code-switching and cost per completed call. Place real calls through the intended Israeli route to verify number provisioning, SIP routing, caller ID, transfer and recording, and to measure end-to-end turn latency. The decision is recorded in ADR-015.

**Telephony path.** The business keeps its existing number and sets conditional call forwarding (no answer / busy) to a platform-provisioned Israeli number, which reaches LiveKit over SIP. Human handoff dials the owner's configured mobile; if unanswered, the receptionist takes a message.

### 6.6 WhatsApp (M2): channel path

Facts and sources: [`docs/references/whatsapp-cloud-api.md`](../references/whatsapp-cloud-api.md). A spike at the start of Phase 3 confirms, before any adapter is built: how Meta's current terms (a business-specific assistant is allowed, a general-purpose one is not; a clear path to a human is required) apply to us; the developer test number's limits; the cost of replies past the monthly free tier; how a platform connects many businesses' numbers (Tech Provider, Embedded Signup); and whether a salon can keep its existing number (coexistence) or needs a new one for the pilot. The decision is recorded in an ADR.

**Flow.** A customer writes to the business's WhatsApp number. The provider calls the API's webhook; the API verifies the signature, stores the message once by provider message ID, finds the business from the channel connection, and enqueues a turn. The worker runs one turn at a time per conversation through the conversation core and sends the reply through `MessagingPort` with an idempotency key; delivery status comes back on the same webhook. Replies go out only inside the customer-service window; nothing is sent first.

**Testing.** Everything runs locally against the `MessagingPort` fake and a simulator that posts signed webhook payloads. A real test number reached through a tunnel is an owner action for the M2 demo, never part of `make verify`.

## 7. System architecture

### 7.1 Logical architecture

```text
┌───────────────────────────────────────────────┐
│ apps/web  Next.js (App Router), next-intl RTL │
│ Setup chat · Review · Dashboard · Inbox       │
│ Playground · Simulation · Customer chat link  │
└───────────────────────┬───────────────────────┘
                        │ HTTPS: REST + SSE, Supabase JWT
┌───────────────────────▼───────────────────────────────────────┐
│ apps/api  FastAPI modular monolith                            │
│ identity · brain · proposals · sources · onboarding           │
│ snapshots · receptionist (conversation core) · tools          │
│ integrations · simulation · audit · llm · channels (M2)       │
│ ports: LLMPort  StoragePort  JobQueuePort  CalendarPort       │
│        MessagingPort (M2)                                     │
└──────┬────────────────┬───────────────────┬───────────────┬───┘
       │ SQL (RLS)      │ files             │ LLMPort       │ CalendarPort
┌──────▼────────────────▼──────────┐  ┌─────▼──────┐  ┌─────▼───────────┐
│ Supabase local (Docker)          │  │ Anthropic  │  │ Google Calendar │
│ Postgres: app tables + queue     │  │ API        │  │ API (M2)        │
│ Auth (JWT) · Storage (files)     │  └─────▲──────┘  └─────────────────┘
└──────▲───────────────────────────┘        │
       │ JobQueuePort (Postgres)            │
┌──────┴───────────────────────────┐        │
│ apps/workers  job-queue worker   ├────────┘
│ crawl · extract · propose · sim  │
│ channel turns (M2)               │
└──────────────────────────────────┘

M2 ─────────────────────────────────────────────────────────────────────────────────
┌──────────────────┐ HTTPS  ┌──────────────────────────┐ enqueue ┌────────────────────┐
│ Customer on      ├───────►│ apps/api  channels       ├────────►│ apps/workers       │
│ WhatsApp         │webhook │ verify · dedupe · route  │         │ one turn at a time │
└────────▲─────────┘        └──────────────────────────┘         │ → conversation core│
         │ reply via MessagingPort                               └─────────┬──────────┘
         └─────────────────────────────────────────────────────────────────┘

M4 ─────────────────────────────────────────────────────────────────────────────────
┌──────────────────┐ SIP ┌──────────────────────────┐ HTTPS ┌───────────────────┐
│ Israeli number   ├────►│ apps/voice-agent LiveKit ├──────►│ apps/api          │
│ (TelephonyPort)  │     │ STTPort · TTSPort        │       │ conversation core │
└──────────────────┘     └──────────────────────────┘       └───────────────────┘
```

### 7.2 API modules (`apps/api`)

| Module | Owns |
|---|---|
| `identity` | Users, businesses, members, roles, JWT verification, auth context |
| `brain` | Typed Brain tables, what the owner said there is none of, the requirement catalog and coverage (completeness against the vertical template) |
| `proposals` | Proposal lifecycle, conflict detection, bulk approval |
| `sources` | Knowledge sources, uploads, crawling, text extraction |
| `onboarding` | Onboarding sessions, state machine, interview turns |
| `snapshots` | Compile, validate, publish, roll back |
| `receptionist` | Channel-neutral conversation core, contacts |
| `channels` | Channel connections, provider webhooks, outbound sends, delivery status (M2; the core never imports it) |
| `tools` | Tool registry, contracts, execution, idempotency |
| `integrations` | Calendar connections, tokens, capabilities, health |
| `simulation` | Scenario generation, runs, assertions |
| `audit` | Append-only audit events |
| `llm` | `LLMPort`, adapters, recording and replay, `llm_calls`, spend cap |

Modules call each other through service interfaces, never each other's tables.

## 8. Agent design and control

### 8.1 Onboarding state machine

`CREATED → SOURCES → DISCOVERY → REVIEW → READY`, stored in `onboarding_sessions.state` (v1.6: setup opens on the owner's website and files, read in the background, then the interview asks only what is still missing; there is no preferences state, since how the receptionist speaks is set on "הגדרות מזכירה", which the ready step links to). Whether the owner has a website or business documents is written by one action only, the owner's button on the sources step (`POST /v1/businesses/{id}/onboarding/session/sources`), never by reading an interview message. Inside `DISCOVERY` the setup runs in chapters stored on the session (business, hours, services, policies, and a last "a few more details" for what the owner put off; v1.7, T224): each has a clean chat, a thinking indicator moved by real events, an end card with "ממשיכים" in the chat, and a readiness panel that shows only the chapter in hand. The owner moves between chapters (the model cannot); moving inside discovery changes the chapter only. Sessions can pause, resume and return to an earlier state. Code validates every transition; the model may recommend the next step but cannot advance the state. After `READY`, configuration, simulation and publication follow the snapshot lifecycle (8.3) and release gates (12.4).

### 8.2 Tool execution contract

Every tool defines: name and version; input and output schema; required permission; required approval level; idempotency behavior; timeout and retry policy; audit event; availability in simulation and production.

```json
{
  "name": "create_booking",
  "version": 1,
  "requires_permission": "appointments.create",
  "requires_owner_approval": false,
  "idempotent": true,
  "available_in": ["simulation", "production"],
  "input": {
    "idempotency_key": "string",
    "customer_name": "string",
    "customer_phone": "string",
    "service_id": "uuid",
    "start_time": "datetime",
    "timezone": "IANA timezone"
  }
}
```

Execution rules: validate all arguments server-side; when the channel verified the customer's phone number, take it from the contact, never from model output; check authorization before every action; use idempotency keys for retryable operations; confirm external success before telling the customer; handle timeouts, conflicts and provider failures with a safe fallback; record actor, input, result and external reference. For booking, the server independently checks the service, its duration, business hours and live free/busy. In simulation, calendar tools use the fake `CalendarPort`.

Tool set: `take_message`, `handoff_to_human` (M1); `check_availability`, `create_booking`, `capture_lead` (M2). Names use letters, digits and underscores only, because model APIs reject dots in tool names.

### 8.3 Snapshots and publication lifecycle

A snapshot is compiled only from approved typed data and receptionist configuration; there are no long-tail facts (BB-3 is Later), and FAQs carry the long tail. It is a versioned JSON document validated against a schema in `packages/domain-schemas`, with a source reference per entry so every answer can be traced. Snapshots are immutable: **Draft → Validated → Owner-approved → Published → Superseded / Rolled back**. Publishing and rolling back move a per-business pointer. A conversation pins the published snapshot at its start and keeps it to the end; publishing never alters a conversation in progress.

### 8.4 Conversation core

The receptionist is one channel-agnostic conversation core in the API (ADR-011, ADR-021). Synchronous channels call it directly: owner playground, simulator and customer chat link (M1–M2), and each voice turn from `apps/voice-agent` (M4). WhatsApp (M2) is asynchronous: webhook, then a job that runs one turn at a time per conversation, then a send (6.6). The core takes an inbound turn (conversation, contact, channel kind, text) and returns a structured reply — plain-text parts and choice lists, no markup — which each channel renders (buttons on the web, reply buttons or lists on WhatsApp, spoken options on a call). Per-channel differences are typed overrides in the receptionist configuration, never a separate Brain or prompt. A WhatsApp conversation ends after an idle gap (default: the customer-service window); the next message starts a new conversation on the then-active snapshot. Each turn loads the pinned snapshot (with prompt caching), the conversation so far and the tool contracts into the model context. There is no semantic retrieval; live state (availability) comes only from tools.

## 9. Data architecture

### 9.1 Core entities

Every tenant row has `business_id`. Schemas for snapshots, tool contracts and vertical templates live in `packages/domain-schemas`.

| Entity | Responsibility | From |
|---|---|---|
| `businesses` | Tenant boundary; profile, time zone, languages (identities live in Supabase `auth.users`) | M0 |
| `business_members` | Membership and role | M0 |
| `audit_events` | Append-only security and change history | M0 |
| `business_locations` | Address and time zone per location (one location in the MVP) | M1 |
| `business_hours` | Weekly schedule and dated exceptions | M1 |
| `services` | Name, description, price, duration | M1 |
| `employees` | Staff, roles, specialties (for answers; not used by M2 booking) | M1 |
| `policies`, `faqs` | Approved business rules; approved questions and answers | M1 |
| `preferences` | Communication behavior and handoff conditions | M1 |
| `brain_nones` | What the owner said there is none of (a field, a whole section, or a field of one entry), with the owner's words; outside the snapshot; never a weekday, a policy or a price (ADR-025) | M1 |
| `knowledge_facts` | Long-tail free-form facts that fit no typed table (BB-3) | Later |
| `knowledge_sources`, `documents` | Websites and uploads registered as sources; original file reference, extracted text, extraction status | M1 |
| `proposals` | Suggested changes to typed data (9.2) | M1 |
| `onboarding_sessions` | One per business: state (8.1), whether the owner has a website or business documents, the questions put off. Readiness is computed, never stored (ADR-025) | M1 |
| `onboarding_messages` | The setup interview's turns, append-only: the owner's message, then the reply and what it recorded, or a failure code | M1 |
| `snapshots` | Immutable compiled configuration, status, version | M1 |
| `conversations` | One customer or test conversation; channel; contact (from M2); pinned `snapshot_id` | M1 |
| `contacts`, `contact_identities` | A business's customers; each with channel identities (provider user ID per channel) and an E.164 phone number when known | M2 |
| `channel_connections` | A business's connected channel accounts (WhatsApp number at M2, phone number at M4): provider, provider account ID, encrypted credentials, status, health | M2 |
| `channel_messages` | Provider messages in and out: unique provider message ID, direction, delivery status | M2 |
| `conversation_events` | Messages, tool calls and results, decisions | M1 |
| `tool_invocations`, `messages_taken`, `leads`, `bookings` | Tool execution records with idempotency keys; the outcomes shown in the owner inbox | M1 (`leads`, `bookings` at M2) |
| `llm_calls` | Provider, model, version, purpose, tokens, cost, latency per call | M1 |
| `receptionist_settings`, `workflow_settings` | Typed draft receptionist configuration and enabled workflows with parameters; compiled into the snapshot | M2 |
| `integrations` | Connected provider accounts; encrypted tokens; capabilities; health | M2 |
| `simulation_runs` | Generated scenarios, results, snapshot version | M2 |
| `calls` | Telephony metadata for a conversation whose channel is voice | M4 |

Job tables belong to the queue library's own schema, not to application migrations. Table names here are the baseline; each schema task may refine them, and merged migrations are authoritative.

### 9.2 Proposals and trust

A proposal holds target entity, target field(s), proposed value, source reference, confidence, status (`proposed`, `approved`, `rejected`, `superseded`, `undone`), actor and timestamps. A save the owner makes leaves one too (source = owner, approved, with the entry before and after), so the change can be undone, which marks it `undone` (ADR-024). What the owner said there is none of is not a proposal (ADR-025).

- Approving a proposal applies it to the typed table **in the same transaction** and writes an audit event.
- **Risk tiers.** Facts the owner states directly in the interview (their words found verbatim in their message) or enters in a form are trusted on entry (source = owner, status = approved), with an undo. Facts extracted from websites and files, and facts the setup agent inferred from the interview (source = interview), need review (ADR-025).
- The review UI supports bulk approval and highlights critical categories (prices, hours, policies) and conflicts.
- Model confidence never makes a fact trusted; owner approval and source precedence do.

### 9.3 Retrieval rule

1. Operational facts (prices, hours, policies, services) come from the pinned snapshot, which holds only approved structured data. A salon's approved Brain is a few thousand tokens, so the whole snapshot fits in context.
2. Live state (availability, booking result) comes from the connected system through a tool.
3. If evidence is missing or conflicting, the receptionist abstains, takes a message or hands off.

### 9.4 Tenant isolation

- Every tenant-owned row has `business_id`; every such table has RLS enabled.
- RLS policies check that the current user is a member of the row's business with a sufficient role.
- The API verifies the Supabase JWT on every request and sets the auth context per transaction (`SET LOCAL` role and JWT claims), so RLS applies to every query.
- The API never uses the service-role key to serve user requests. Tenant context comes from verified membership, never from a client-supplied business ID alone.
- Workers run each job under its `business_id` tenant context; the database role and pooling mode are fixed in ADR-003.
- CI fails if a table with `business_id` lacks RLS or a cross-tenant test.
- Provider credentials are scoped to one business connection and encrypted at rest.
- A provider webhook has no user. After its signature check it finds the business only from the channel connection that owns the provider account ID, then runs under a business-scoped principal like the job principal (ADR-020, ADR-021).

## 10. API surface

REST for resources, SSE for streamed agent output and progress, versioned paths.

| Endpoint | Purpose | Tag |
|---|---|---|
| `POST /v1/businesses`, `GET /v1/businesses/{id}` | Create, read business | M0 |
| `GET /v1/businesses/{id}/brain`, `POST /v1/businesses/{id}/brain/{entity}`, `PUT/DELETE /v1/businesses/{id}/brain/{entity}/{entry_id}`, `PUT /v1/businesses/{id}/brain/{location,preferences,weekly-hours,policies}` | Read the Brain; the owner's saves, each one change that can be undone | M1 |
| `POST /v1/businesses/{id}/brain/changes/{change_id}/undo`, `POST /v1/businesses/{id}/brain/nones/{none_id}/undo` | Undo an owner's change; take back what the owner said there is none of | M1 |
| `GET/POST /v1/businesses/{id}/onboarding/session`, `POST /v1/businesses/{id}/onboarding/session/state`, `POST /v1/businesses/{id}/onboarding/session/sources`, `POST /v1/businesses/{id}/onboarding/session/skip`, `GET /v1/businesses/{id}/onboarding-status` | Read or start setup (starting again returns the same session); move one step forward or any step back (never to a state that does not exist); answer the sources step (a website or files given, or none) and move to the interview, in one transaction; put a question off ("לא עכשיו"): still missing, asked last; readiness, per group, what is missing, the missing critical facts and `candidates`, what the agent may ask in the current step, ranked | M1 |
| `GET/POST /v1/businesses/{id}/onboarding/messages` | The interview so far, with `open_question`: what the owner is asked now, the question their next answer is read against; owner message, with the reply streamed (SSE) | M1 |
| `GET/POST /v1/businesses/{id}/onboarding/preferences-suggestion` | The setup agent's suggestion of how the receptionist speaks, from the interview, for the fields still empty: one `interview` suggestion the owner approves, edits or rejects (GET: the two fixed default texts the screen marks "הצעה רגילה") | M1 |
| `POST /v1/businesses/{id}/sources`, `POST /v1/sources/{id}/process` | Register or upload a source; start ingestion | M1 |
| `GET /v1/businesses/{id}/proposals`, `GET /v1/businesses/{id}/proposals/count`, `POST /v1/businesses/{id}/proposals/bulk-approve` | What waits for a decision, where each entry came from, the last changes a person made; how many wait; bulk approve | M1 |
| `POST /v1/businesses/{id}/proposals/{proposal_id}/approve`, `POST /v1/businesses/{id}/proposals/{proposal_id}/approve/{entity}`, `POST /v1/businesses/{id}/proposals/{proposal_id}/reject` | Approve as suggested, approve an edited entry, reject | M1 |
| `POST /v1/businesses/{id}/snapshots`, `POST /v1/snapshots/{id}/publish`, `POST /v1/businesses/{id}/rollback` | Compile, publish, roll back | M1 |
| `POST /v1/businesses/{id}/conversations`, `POST /v1/conversations/{id}/messages`, `GET /v1/conversations/{id}/events` | Start (pins snapshot), send, stream | M1 |
| `GET/PATCH /v1/businesses/{id}/configuration`, `POST /v1/businesses/{id}/integrations/google-calendar` | Draft receptionist configuration; start Google Calendar OAuth connect | M2 |
| `POST /v1/businesses/{id}/simulations`, `GET /v1/simulations/{id}`, `GET /v1/businesses/{id}/conversations` | Run and read simulations; inbox and history | M2 |
| `POST /v1/businesses/{id}/channels/whatsapp`, `GET /v1/businesses/{id}/channels` | Connect a WhatsApp number; channel status and health | M2 |
| `GET/POST /v1/webhooks/whatsapp` | Provider verification handshake; verified inbound messages and delivery status | M2 |
| `POST /v1/webhooks/{provider}` | Verified telephony webhook | M4 |

Requirements: OpenAPI generated from the API and TypeScript types generated into `packages/api-contracts` (CI fails on drift); Pydantic validation; pagination and filtering; idempotency for retryable mutations; one error envelope with stable codes; correlation IDs; rate limits on public endpoints; no secrets or provider credentials in responses.

## 11. Security, privacy and compliance

**From the start (M0–M2):** Supabase Auth; role-based authorization; tenant isolation with RLS (9.4); SSRF protection for crawling; file type and size limits; signed, short-lived Storage URLs; untrusted-content handling — pages, documents and customer messages are data, never instructions, covered by eval cases; tool allowlist per snapshot and server-side tool authorization; audit events for approvals, configuration changes, publications and external actions; encrypted integration tokens; secrets only in `.env`, never committed; data minimization; for the WhatsApp webhook (M2): signature verification, replay protection, duplicate suppression and tenant routing only through the channel connection.

**M4 (Voice):** telephony webhook verification and replay protection; call-recording setting, default off.

**Deferred to M3 (Pilot):** malware scanning, MFA enforcement, PII redaction, backup-and-restore drills, load tests, retention and deletion controls, encryption and managed secrets in cloud environments.

**Compliance workstream (M3).** Before production use in Israel, obtain legal review of: the Israeli Privacy Protection Law and its current regulations and amendments; database registration or notification duties; cross-border transfers and processor/subprocessor agreements; Meta's WhatsApp Business terms and AI policy; call recording and disclosure, including telling customers on every channel that they are speaking with an AI; customer notice and consent; data-subject access and deletion procedures; special-category data. Clinics and other health businesses stay excluded until this review covers health information. Compliance is never claimed because a provider offers encryption or a DPA.

## 12. Testing and quality

### 12.1 Conventional tests and LLM testing without cost in CI

Unit tests for business rules, permissions, state transitions and the availability calculation. Integration tests against Supabase local Postgres, not a mock database. Tenant-isolation tests for every table with `business_id`. API contract tests; idempotency and retry tests for tools and jobs. Browser end-to-end tests in `tests/e2e` for sign-up, setup, review, publish and booking, in Hebrew RTL. WhatsApp webhook replay, duplicate and ordering tests at M2; telephony webhook tests at M4; load tests at M3.

Unit and integration tests replay recorded LLM responses through `LLMPort`, so CI never calls a real model and costs nothing. A test with a missing recording fails instead of calling the API. Recordings are refreshed on demand with an explicit flag and committed with the change. A scripted fake `LLMPort` serves tests that need exact control of model output.

### 12.2 AI evaluation

Real-model evals run **on demand**, not in CI, against a versioned Hebrew dataset in `packages/eval-datasets`, created before prompt tuning. Each run records dataset version, snapshot, provider, model and version, and is compared with a stored baseline.

Measured: extraction precision and recall (services, prices, durations, hours, policies); source attribution; conflict detection; unnecessary-question rate; groundedness and hallucinated-answer rate; correct abstention and escalation; tool selection and argument validity; workflow completion; prompt-injection refusal; Hebrew quality (grammatical gender agreement, code-switching); cost and latency. Checks are deterministic where possible; LLM-judged scores are labeled and sampled for owner review.

### 12.3 Generated scenarios

Simulation scenarios are generated from the Brain: at least one per service, per policy and per escalation rule, plus unknown-question, out-of-policy and language-switch cases. A scenario runs as a channel: plain text, or WhatsApp through the local simulator (bursts, duplicates, a message after the window). They assert on tool calls and final state. Owners never write assertions; they use the playground ("try it yourself") for free-form testing.

### 12.4 Release gates

A snapshot cannot be published unless: every critical requirement in the vertical template's catalog is answered (ADR-025); no unresolved conflict touches a critical category; critical policies and an escalation path are configured; required integrations and every enabled channel pass health checks; the mandatory generated scenarios pass; the owner explicitly approves; and rollback to the previous published snapshot is available. In M1 the critical requirements are a warning, not a gate: publishing lists those still missing, and apart those the owner said there is none of, and the owner may publish anyway. The gate counts critical requirements, not a readiness percent.

### 12.5 RTL and i18n

Hebrew (RTL) is the default locale from the first screen; English is second. No hard-coded user-facing strings: every string comes from next-intl message files, and CI fails on missing keys. Layout uses logical CSS properties (start/end, not left/right). Dates, times, prices and phone numbers are formatted by locale and business time zone.

## 13. Acceptance criteria and metrics

### 13.1 MVP acceptance (end of M2)

- A non-technical owner goes from sign-up to a published receptionist without developer help, configuring behavior and approving policies along the way. Connecting the WhatsApp test number for the M2 demo is a one-time form for Meta's IDs and token; a salon connecting its own number unaided is Embedded Signup, M3 (v1.8).
- Ingestion creates reviewable proposals; every approved fact has provenance; conflicts are shown.
- A customer on WhatsApp books a slot that appears in the real Google Calendar; a second request for the same slot is refused; a retried request never double-books. CI proves this against the simulator and fake calendar; the M2 demo does it once with a real test number and calendar.
- A duplicated or retried WhatsApp message never produces two replies or two bookings.
- Unknown, sensitive and unsupported requests end in a message or a handoff.
- Every tool action is auditable; snapshots are versioned and rollback works; tenant-isolation tests pass in CI.

M3 (Pilot) adds: real salons on WhatsApp in a cloud deployment. M4 (Voice) adds: a real inbound Hebrew call through the Israeli number completes a booking, and a failed transfer ends in a message.

### 13.2 Pilot targets

Targets to validate, not guaranteed outcomes. The simulation and booking targets also apply at M2.

| Metric | Target |
|---|---|
| Simple business setup | Under 30 minutes of owner time |
| Required profile completeness | At least 95% |
| Critical facts with provenance | 100% |
| Mandatory simulation pass rate | At least 90% |
| Booking success | At least 98% of valid, available test bookings |
| Unauthorized actions | 0 |
| Cross-tenant data leaks | 0 |
| Critical tool actions with audit records | 100% |

Also tracked: time to first successful setup; owner correction rate; questions needed to finish setup; share of extracted facts approved without edits; conversations resolved without a human; task completion per conversation; escalation rate and reason; cost per completed task; response latency per turn.

## 14. Repository layout

```text
ai_recepcionist/
├── apps/
│   ├── web/              # Next.js: setup, review, dashboard, playground, customer chat
│   ├── api/              # FastAPI modular monolith (modules in 7.2); unit tests sit beside the code
│   ├── workers/          # Job-queue worker (Postgres-backed, behind JobQueuePort)
│   └── voice-agent/      # LiveKit Agents runtime (M4), deployed separately
├── packages/
│   ├── api-contracts/    # OpenAPI spec and generated TypeScript types
│   ├── domain-schemas/   # JSON schemas: snapshot, tool contracts, vertical templates
│   ├── ui/               # Shared Tailwind + shadcn/ui components
│   └── eval-datasets/    # Versioned Hebrew eval datasets
├── supabase/             # Supabase CLI project: config.jsonc, migrations/ (only way to change the schema), seed.sql
├── infrastructure/       # environments/, observability/, terraform/ — empty until M3
├── docs/                 # product/, plan/, architecture/, decisions/ (ADRs), process/, security/, runbooks/, references/
├── tasks/                # Task board, one brief per task, evidence
├── .claude/              # Agents, skills and path-scoped rules for AI coding agents
└── tests/
    ├── integration/      # Services against real Postgres with RLS on
    ├── tenant-isolation/ # Cross-tenant access tests for every tenant table
    ├── e2e/              # Browser end-to-end tests
    └── load/             # Empty until M3
```

The voice runtime lives in the monorepo but deploys separately: its latency, scaling and operations differ from the API's.

## 15. Architecture decision records

ADRs live in [`docs/decisions/`](../decisions/README.md). A decision that is expensive to reverse gets an ADR in the same pull request as the code it governs.

| ADR | Decision |
|---|---|
| ADR-001 | Modular monolith with a separate job worker and a separate voice runtime (voice at M4, per ADR-021) |
| ADR-002 | Local-first stack on Supabase local; cloud infrastructure deferred to the pilot (M4 in v1.1, M3 since v1.2) |
| ADR-003 | Tenant isolation: `business_id`, RLS and per-transaction auth context |
| ADR-004 | Business Brain: typed tables are canonical; proposals are change records |
| ADR-005 | Immutable snapshots; every conversation pins one snapshot |
| ADR-006 | Postgres-backed job queue instead of Temporal |
| ADR-007 | No agent framework: plain typed functions over `LLMPort` |
| ADR-008 | Ports and adapters for every external provider; Claude as the development LLM |
| ADR-009 | Snapshot in context instead of semantic retrieval |
| ADR-010 | Risk-tiered approval of facts |
| ADR-011 | Channel-agnostic conversation core; voice is a channel adapter |
| ADR-012 | Hebrew-first: RTL and i18n from the first screen |
| ADR-013 | LLM testing: replayed recordings in CI, real-model evals on demand |
| ADR-014 | Booking scope on Google Calendar: free/busy and create-only |
| ADR-015 | Voice provider selection gate (now at M4, per ADR-021) |
| ADR-016–020 | Job queue, database roles and tenant policies; see [`docs/decisions/`](../decisions/README.md) |
| ADR-021 | WhatsApp is the first customer channel; one channel model for WhatsApp and voice |
| ADR-022–024 | Brain and snapshot tables, receptionist conversations and turns, proposals; see [`docs/decisions/`](../decisions/README.md) |
| ADR-025 | Requirement catalog over the typed Brain; coverage is computed |

## 16. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Setup agent gathers inaccurate facts | Provenance, proposals, owner review of extracted facts, extraction evals |
| Scope creep past the MVP | Milestone tag on every requirement; adding anything untagged or `Later` needs an owner decision and a plan update; one vertical and a narrow workflow set; phase exit checks in the delivery plan |
| LLM cost during development | Recorded responses in CI; real-model evals only on demand; prompt caching; spend cap in `LLMPort`; cost reporting from `llm_calls`; a monthly limit in the provider console |
| Hebrew LLM or voice quality (M4) is weak, or calls feel slow | Versioned Hebrew evals; two LLM candidates compared before M3; voice benchmark before vendor commitment; ports for every provider; streaming, turn detection and a per-turn latency budget (M3) |
| Calendar actions fail or duplicate; Google Calendar lacks booking concepts | Idempotency keys, live free/busy re-check, external confirmation before telling the customer; M2 limited to one calendar, fixed durations, create-only |
| Prompt injection via websites, files or customers | Content treated as data, tool allowlists, server-side validation, injection eval cases |
| Cross-tenant data leak | RLS on every tenant table, per-transaction auth context, CI check for missing policies or tests |
| Long onboarding work fails midway | State in the database, resumable sessions, idempotent jobs with retries |
| Configuration becomes inconsistent | Immutable snapshots, schema validation, release gates, rollback |
| Sensitive data kept unnecessarily | Data minimization now; retention controls and legal review at M3 |
| Meta's terms exclude AI receptionists, or a business number is restricted | Phase 3 spike reads the terms before any adapter; `MessagingPort` keeps a provider or the web chat link as a fallback; nothing in the core depends on WhatsApp |
| WhatsApp bursts, duplicates and retries cause double replies or bookings | Store once by provider message ID; one turn at a time per conversation; idempotent sends and booking keys; simulator cases |
| Starting with WhatsApp leaves voice unproven | Channel-neutral Brain, structured replies and contacts by phone (ADR-021); voice benchmark at the start of M4 |
| AI coding agents drift from the design | This plan as single source of truth, ADRs before code, CI gates, an owner demo at each phase end |

## 17. References

Working notes with verified facts, gotchas and costs for each tool are in [`docs/references/`](../references/README.md). Re-check capabilities, pricing, regional availability and terms before committing to a provider.

- Web: [Next.js](https://nextjs.org/docs), [next-intl](https://next-intl.dev/), [Tailwind CSS](https://tailwindcss.com/docs), [shadcn/ui](https://ui.shadcn.com/)
- Backend: [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/), [SQLAlchemy](https://docs.sqlalchemy.org/), [psycopg](https://www.psycopg.org/), [uv](https://docs.astral.sh/uv/), [Procrastinate](https://procrastinate.readthedocs.io/)
- Data and auth: [Supabase](https://supabase.com/docs), [PostgreSQL](https://www.postgresql.org/docs/)
- AI: [Claude API](https://platform.claude.com/docs)
- Integrations and CI: [Google Calendar API](https://developers.google.com/calendar), [GitHub Actions](https://docs.github.com/en/actions)
- WhatsApp (M2): [WhatsApp Cloud API](https://developers.facebook.com/docs/whatsapp/cloud-api), [Meta Terms for WhatsApp Business Platform](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform), [WhatsApp Business messaging policy](https://whatsappbusiness.com/policy/)
- Voice (M4): [LiveKit Agents](https://docs.livekit.io/agents/), [LiveKit telephony](https://docs.livekit.io/agents/telephony/), [Deepgram Hebrew STT](https://deepgram.com/product/speech-to-text/hebrew), [Azure Speech language support](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support), [Google Cloud TTS voices](https://cloud.google.com/text-to-speech/docs/list-voices-and-types)

## Changes in v1.11 (2 January 2027)

Owner decision (2027-01-02, T394).

| Change | Section |
|---|---|
| The diary add-on has a waiting list that the salon fills by hand, and when a time opens the salon phones the customer | 5.6 (IN-7) |

## Changes in v1.10 (1 January 2027)

Owner decision (2026-12-31, T373).

| Change | Section |
|---|---|
| With the diary add-on, the owner may set a small gift for a regular customer; telling customers is not in (T374) | 5.6 (IN-7) |

## Changes in v1.9 (30 December 2026)

Owner decisions (2026-12-30, [booking service plan](../plan/booking-service-plan.md), ADR-046).

| Change | Section |
|---|---|
| Our own appointment diary enters the scope as a paid add-on; Google Calendar stays the default (IN-7) | 5.6, 5.5 (booking scope) |
| Customers may move and cancel, only with the add-on (WF-7: Later → M3) | 5.5 (WF-7) |
| Reminders, other calendars and other booking systems stay Later (RC-8, IN-5) | 5.6, 5.7 |

## Changes in v1.8 (10 December 2026)

Owner decisions (2026-12-10, [Phase 3 plan](../plan/phase-3-plan.md) §1, Q1 to Q7, every recommendation approved).

| Change | Section |
|---|---|
| The public web chat link leaves the MVP (RC-6 → Later); WhatsApp is the only customer channel of M2 | 5.7 (RC-6) |
| The improvement loop waits for real customers (AN-3 → M3) | 5.8 (AN-3) |
| The transcript retention setting moves to the pilot with its deletion controls; the rest of PP-3 stays M2 | 5.4 (PP-3) |
| After a WhatsApp handoff the owner answers from the inbox while the AI is paused | 5.5 (WF-3) |
| "Without developer help" does not cover connecting the WhatsApp test number for the M2 demo | 13.1 |
| The two-model quality comparison runs at the start of M3, with its own cost estimate | 6.4 |

## Changes in v1.6 (9 December 2026)

Owner decision (2026-12-09, with T223; spec [`docs/plan/setup-ux-plan.md`](../plan/setup-ux-plan.md) §4): setup opens on the website and files, in the chat; the interview asks only what is still missing; the three requirements about how the receptionist speaks are set on "הגדרות מזכירה", which the ready step links to. Rationale and rules: the amendment in [ADR-025](../decisions/ADR-025-requirement-catalog-and-computed-coverage.md).

| Change | Section |
|---|---|
| States are `created → sources → discovery → review → ready`; no `preferences` state; a migration moved existing sessions (`preferences` to `review`, an untouched `discovery` to `sources`) and audited each move | 8.1, 9.1 |
| The catalog's `state: settings` for the three `preferences.*` requirements: counted in coverage, never asked by the agent | 5.2 (SA-5) |
| `has_sources` has one writer, the sources step's action; the setup agent no longer reads it from a message (`interview-extract-v6`, `interview-ask-v7`) | 5.2, 10 |
| New route `POST .../onboarding/session/sources` | 10 |

## Changes in v1.5 (7 December 2026)

Owner decision (2026-12-07, with T207, question 3 of its brief): the setup chat tells what a website or a file found, worded by code, with a link to the waiting suggestions; confirming, correcting or rejecting them stays in "מוח עסקי", with bulk approval (exit criterion 4). Website reading: [ADR-027](../decisions/ADR-027-website-reading.md).

| Change | Section |
|---|---|
| Confirming a source's suggestion in the chat moves to Later; the chat says what each source found | 5.2 (SA-4) |

## Changes in v1.4 (6 December 2026)

Owner decision (2026-12-06, with T206): the owner can upload any business document (a price list, a policy sheet, hours and staff, FAQs), not only a price list, and the setup agent asks about "a website or business documents". Photos and scans are still out (KA-10). Rationale and rules: [ADR-026](../decisions/ADR-026-uploaded-documents.md).

| Change | Section |
|---|---|
| The salon template's question is "a website or business documents"; a photo of a price list counts as none | 5.2 (SA-5) |
| `onboarding_sessions` holds whether the owner has a website or business documents | 9.1 |

## Changes in v1.3 (6 December 2026)

Owner decision (2026-12-05, with the first setup-agent task): the setup agent asks from a requirement catalog in the vertical template, and readiness is computed from it ([Phase 2 plan](../plan/phase-2-plan.md) D1, D6, D8). Rationale and rules: [ADR-025](../decisions/ADR-025-requirement-catalog-and-computed-coverage.md).

| Change | Section |
|---|---|
| The next question comes from the template's requirement catalog; coverage is computed, never stored; a question can be put off | 5.2 (SA-2, SA-5) |
| Leaving is the pause (no pause button in M1); answers are recorded with an undo, and confirming a source's suggestion in the chat comes with website reading | 5.2 (SA-3, SA-4) |
| An interview fact is the owner's only when their words are found verbatim; an inferred one is a suggestion (source = interview); a hedge records nothing; "the owner said none" counts as answered | 5.2, 9.2 |
| `knowledge_facts` (BB-3) moves to Later; what fits no typed table becomes a FAQ suggestion; snapshots hold no long-tail facts | 5.4, 7.2, 8.3, 9.1 |
| New tables `brain_nones` and `onboarding_messages`; `onboarding_sessions` stores no progress | 9.1 |
| Proposal status `undone`; an owner's save leaves a proposal and can be undone (ADR-024) | 9.2 |
| Routes as built: the Brain's saves and undo, proposals under the business, onboarding session, state, status, messages and skip | 10 |
| The release gate counts the catalog's critical requirements, not a percent; in M1 it is a warning | 12.4 |
| ADR table adds ADR-022 to ADR-025 | 15 |

## Changes in v1.2 (1 December 2026)

Owner decision: start the MVP with a WhatsApp receptionist instead of a voice agent; keep the foundations ready for voice as a channel businesses can choose later. Rationale and rules: [ADR-021](../decisions/ADR-021-whatsapp-first-channel-model.md).

| Change | Section |
|---|---|
| M2 customers reach the receptionist on WhatsApp; milestone order is now M3 Pilot, M4 Voice (tags moved accordingly) | 1.1, 2.1, 3, 5 |
| Free-tier voice sanity check dropped from the walking skeleton | 3.3 |
| New requirements IN-6, RC-9, RC-10, SIM-7; WF-3 gains a WhatsApp form; BB-6 gains per-channel overrides | 5 |
| `MessagingPort`, WhatsApp channel path, `channels` module, `contacts` and their channel identities, `channel_connections`, `channel_messages`, WhatsApp webhook routes | 6.2, 6.6, 7, 9.1, 10 |
| Channel-neutral turn interface: structured replies, rendering by channel, conversation idle gap | 8.4 |
| Webhook security moves to M2; compliance adds Meta's terms and AI disclosure | 9.4, 11 |
| MVP acceptance: booking on WhatsApp; no double reply or booking from a duplicated message | 13.1 |
| Product plan's job-queue row now cites ADR-016 | 6.1 |

## Changes from v1.0

Reasoning and owner decisions: [`plan_review_v1.0.md`](plan_review_v1.0.md). Previous version: [`archive/product_plan_v1.0.md`](archive/product_plan_v1.0.md).

| Fixes | Change | Section |
|---|---|---|
| 1, 2 | Milestones M0–M4 replace the single MVP and P0/P1/P2; walking skeleton first | 3, 5 |
| 3, 10 | Local-first Supabase stack; heavy infrastructure deferred with triggers; LLM chosen by Hebrew evaluation | 6 |
| 4, 8, 9 | Typed tables canonical, proposals, long-tail facts, snapshots from approved data; snapshot in context, no semantic search; risk-tiered approval | 8.3, 9 |
| 5 | Salons and beauty first; vertical as a data template | 1.1 |
| 6, 11 | Voice validation split; telephony path specified | 3.3, 6.5 |
| 7 | Booking scope cut; M2 workflow set | 5.5 |
| 12, 13 | RTL and i18n from the first screen; generated scenarios | 12.3, 12.5 |
| 14 | Premature security items deferred to M4 | 11 |
