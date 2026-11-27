# Review of product plan v1.0 — accepted changes

**Date:** 27 November 2026
**Reviewed document:** `docs/product/archive/product_plan_v1.0.md`
**Outcome:** all 14 fixes accepted by the owner. This file is the authoritative list of
changes that turn v1.0 into v1.1. Where v1.0 and this file disagree, this file wins.

## Owner decisions

| Decision | Choice |
|---|---|
| First business type | Salons and beauty (appointment-based, no health data). Schema stays generic. |
| Local stack | Supabase local (Postgres + pgvector extension available, Auth, Storage) run via the Supabase CLI in Docker |
| Development LLM | Claude (Anthropic API), behind an `LLMPort` adapter |
| Paid services | Pushed to the end. Only LLM API usage is allowed before Phase 4. |
| Who builds | One owner directing AI coding agents (Claude Code). No human team assumed. |

## What v1.0 gets right (unchanged)

- Facts live in structured, versioned data; the model proposes, application code decides.
- Every extracted fact carries provenance; owner approval, not model confidence, makes a fact trusted.
- Typed tool contracts, server-side validation, idempotency keys, audit events.
- Immutable configuration snapshots; a conversation pins to one snapshot at start.
- One modular backend + a separately deployable voice runtime. No agent swarm, no microservices.
- Eval dataset before prompt tuning; text simulation before voice.
- Tenant isolation with Postgres Row-Level Security, tested from day one.
- Provider adapters for LLM, STT, TTS, telephony, storage, calendar.

## Accepted fixes

### Major

**1. Milestones replace the single "MVP".**
v1.0 defined the MVP three ways (sections 2.1/13 required live Hebrew calls; 17/18/20 said no phone).
v1.1 uses:

| Milestone | Definition | Paid? |
|---|---|---|
| M0 Foundation | Local stack, CI, auth, business workspace, tenant isolation, RTL web shell | No |
| M1 Brain demo | Walking skeleton first, then setup interview, website/file ingestion, proposals and review. Ends with the v1.0 section-18 demo, text only. | LLM usage only |
| M2 Text receptionist that books | Receptionist configuration, Google Calendar booking, simulation, publish and rollback. **M1 + M2 = the MVP.** | LLM usage only |
| M3 Voice | LiveKit runtime, Hebrew STT/TTS chosen by benchmark, Israeli phone number, call forwarding and transfer | Yes |
| M4 Pilot | Cloud deployment, monitoring, legal review, deferred security items, real businesses | Yes |

**2. Build order: thin end-to-end slice first.**
v1.0 built setup agent → Brain → configuration → receptionist, so the Brain schema was designed
without its only consumer. v1.1 starts M1 with a walking skeleton: hand-entered Brain →
published snapshot → text receptionist answering from it in Hebrew → eval harness. The setup
agent and ingestion are then built to fill a schema the receptionist has already proven.

**3. Local-first stack; heavy infrastructure deferred.**
Everything needed for M0–M2 runs on a laptop in Docker so that agents can run and verify it.

| v1.0 | v1.1 (M0–M2) | Revisit |
|---|---|---|
| AWS RDS PostgreSQL | Supabase local Postgres | M4 |
| Auth0 or Clerk | Supabase Auth | M4 if needed |
| Amazon S3 | Supabase Storage behind `StoragePort` | M4 |
| Temporal Cloud | Onboarding state as a database column + Postgres-backed job queue behind `JobQueuePort` | When a workflow needs multi-day timers, signals or sagas |
| LangGraph | Plain typed Python functions + `LLMPort` with schema-constrained output | When a flow needs branching checkpoints that plain code makes awkward |
| Redis / ElastiCache | Not used | When a measured need appears |
| ECS Fargate, Terraform, Secrets Manager | Not used; `.env` files locally | M4 |
| Sentry, Langfuse, PostHog, OpenTelemetry | Structured logs + an `llm_calls` table (provider, model, tokens, cost, latency) | M4 |
| OpenAI Responses API | Claude via `LLMPort` | After Hebrew eval (fix 10) |

Kept from v1.0: Next.js + TypeScript + Tailwind + shadcn/ui, Python + FastAPI + Pydantic,
PostgreSQL as source of truth, LiveKit Agents for voice (M3), GitHub Actions, the monorepo layout.
`apps/workers` remains but hosts the job-queue worker, not Temporal workers.

**4. One source of truth in the Business Brain.**
v1.0 had typed tables and a generic `knowledge_facts` table with no stated relationship. v1.1:

- Typed domain tables (`services`, `business_hours`, `employees`, `policies`, `faqs`, ...) are canonical.
- A `proposals` table holds a suggested change: target entity, target field(s), proposed value,
  source reference, confidence, status (`proposed`, `approved`, `rejected`, `superseded`), actor.
  Approving a proposal applies it to the typed table in the same transaction and writes an audit event.
- `knowledge_facts` is kept only for long-tail free-form facts that fit no typed table.
- A snapshot is compiled from approved typed data only.

**5. One business type first.**
M1–M3 target salons and beauty businesses. Interview questions, seed data, eval cases and demo
all use this vertical. The schema and code stay industry-agnostic; vertical knowledge lives in a
template (data), not in code branches. Clinics are deliberately excluded until legal review (health data).

### Medium

**6. Voice validation split in two.**
v1.0's "mandatory Phase 0" needed phone numbers, SIP and paid vendors before any product existed.
v1.1: (a) an optional one-day voice sanity check at the end of the walking skeleton, using a browser
microphone, free tiers only, no phone number; (b) the full Hebrew benchmark and telephony
procurement at the start of M3.

**7. Booking scope cut.**
Google Calendar is not a booking system: it has no services, durations or staff rules. M2 supports
one calendar per business, fixed service durations, free/busy availability, and create-booking
only. Cancellation and rescheduling by a caller need identity verification and move to after M2.
The M2 workflow set is: FAQ answer, lead capture, availability check, booking, take a message,
hand off to a human.

**8. No semantic search before it is needed.**
A small business's approved Brain is a few thousand tokens. The receptionist loads the pinned
snapshot into its context (with prompt caching). `document_chunks`, embeddings and pgvector are
deferred until a real business outgrows this. Raw extracted document text is still stored for
provenance.

**9. Risk-tiered approval.**
Facts the owner states directly in the interview or enters in a form are trusted on entry
(source = owner, status = approved). Facts extracted from websites and files need review. The
review UI supports bulk approval and highlights critical categories (prices, hours, policies)
and conflicts.

**10. The LLM is chosen by evaluation too.**
Development uses Claude. Before M3, the same Hebrew eval set is run against at least two LLM
candidates through `LLMPort`; provider, model and version are recorded per call.

**11. Telephony path specified (M3).**
The business keeps its existing number and sets conditional call forwarding (no answer / busy)
to a platform-provisioned Israeli number. Human handoff dials the owner's configured mobile;
if unanswered, the receptionist takes a message.

### Minor

**12. RTL and i18n from the first screen.** Hebrew (RTL) is the default locale, English second.
No hard-coded user-facing strings.

**13. Scenarios are generated, not authored.** Simulation scenarios are generated from the Brain
(one or more per service, policy and escalation rule), plus a "try it yourself" chat playground.
Owners never write assertions.

**14. Premature security items deferred to M4.** Malware scanning, MFA enforcement, PII redaction,
backup-restore drills and load tests. Kept from the start: tenant isolation with RLS, SSRF
protection for crawling, untrusted-content handling (prompt-injection defence), server-side tool
authorization, audit log, file type and size limits.

## Optional idea (not yet accepted)

A Google Maps / Business Profile link as a first-class knowledge source alongside the website,
because many Israeli small businesses have a listing but no real website. Parked in the backlog.
