# MVP development plan

**Version:** 1.4 · **Date:** 10 December 2026 · **Source of scope:** [product plan v1.8](../product/product_plan.md)

v1.4: Phase 3's nineteen sketched tasks are eight rows (owner decision, 2026-12-10; [Phase 3 plan](phase-3-plan.md),
which holds the owner's seven decisions, the rows and the notes each brief takes in). Cut from Phase 3: the web chat
link T308 (Later), the improvement loop T310 (pilot), T311's model comparison (start of Phase 4). The spike T314 is
T315's first step. Booking and channel rows no longer run side by side: both write migrations. The table below is the
original sketch; the board and the Phase 3 plan are the rows.

v1.3: Phase 2's twelve sketched tasks are seven (owner decision, 2026-12-04; [Phase 2 plan](phase-2-plan.md),
which also holds the owner's nine product decisions for the phase). The exit criteria are unchanged. Two
decisions change scope and are written into the product plan in T203's pull request: a requirement catalog in
the salon template, and no `knowledge_facts` table in Phase 2.

v1.2: one task is one thing the owner can try, so Phase 1's eight remaining core tasks are four (owner
decision, 2026-12-02; [workflow](../process/workflow.md), "Sizing and slicing"). Scope and exit criteria are
unchanged.

v1.1: WhatsApp is the MVP's customer channel; the pilot comes before voice (owner decision,
2026-12-01; [ADR-021](../decisions/ADR-021-whatsapp-first-channel-model.md)).

This is the ordered route to the MVP. It says what gets built, in what order, and how we know
each phase is finished. Live status lives in [tasks/BOARD.md](../../tasks/BOARD.md); how a single
task moves from idea to merged lives in [docs/process/workflow.md](../process/workflow.md).

## The route at a glance

| Phase | Milestone reached | What exists at the end | Cost |
|---|---|---|---|
| 0 Foundation | M0 | Sign up, create a business, RTL dashboard; local stack, CI, tenant isolation | Free |
| 1 Walking skeleton | — | A hand-entered demo salon answers questions in Hebrew in a chat playground; evals run | LLM usage |
| 2 Setup agent and knowledge | M1 Brain demo | Interview + website/file ingestion → reviewed, approved Business Brain | LLM usage |
| 3 Receptionist that books, on WhatsApp | M2 = **MVP** | Customers chat with the receptionist on WhatsApp; it books into Google Calendar, passes simulations, is published and rolled back by the owner | LLM usage |
| 4 Pilot | M3 | Cloud deployment, monitoring, legal review, 2–3 real salons on WhatsApp | **Paid** |
| 5 Voice | M4 | Hebrew phone calls through a real Israeli number, as a channel a business can enable | **Paid** |

Rules for the whole route:

1. **Nothing paid before Phase 4** except LLM API usage. A task tagged `paid` never starts without the owner's explicit yes.
2. **Each phase ends with a demo the owner runs**, not a report. The phase is not done until the owner says so.
3. **Thin first, then deep.** Phase 1 touches every layer with the least possible depth. Later phases deepen one layer at a time.
4. **A later phase's tasks are only sketched here.** They are broken down into task briefs when the phase starts, using what the previous phase taught us. The sketch of Phase 3 is finer than a task should be; `plan-phase` merges it, as it did for Phase 2.

## What needs the owner

| When | What | Cost |
|---|---|---|
| Phase 0 | Create a private GitHub repository and push (needed for CI and pull requests) | Free |
| Phase 1 | Anthropic API key in `.env`; set a monthly spend limit in the Anthropic console | Pay per use; development and evals are expected to stay small because tests replay recordings |
| Phase 3 | A Google Cloud project with an OAuth client in testing mode, and a test Google Calendar | Free |
| Phase 3 | A Meta developer app with a WhatsApp test number, and a tunnel to the laptop, for the M2 demo only (T314 confirms what is needed) | Free inside Meta's 1,000 replies per number per month; TryCloudflare needs no account |
| Every phase end | Run the demo, judge the Hebrew, approve or send back | — |
| Phase 4 | Cloud hosting, a lawyer for the privacy review, Meta business verification (and Tech Provider App Review if salons keep their numbers), a payment method on Meta for replies past the free tier, pilot salons and their WhatsApp numbers | Paid |
| Phase 5 | Voice vendor accounts, an Israeli phone number | Paid |

## Findings from the reference research that shape tasks

Collected on 27 November 2026 in [docs/references/](../references/README.md). They were read through
a summarising tool, so the task that depends on one confirms it first.

| Finding | Affects | What we do |
|---|---|---|
| Supabase is moving to asymmetric JWT signing keys; local behaviour is unconfirmed | T006, T007 | Verify tokens via the JWKS with ES256 only: no HS256 path and no setting (T007); tested against a real `supabase start` |
| With a direct Postgres connection, a forgotten `SET LOCAL ROLE` means RLS silently does not apply | T006, T009 | Connect as a dedicated role without `BYPASSRLS`; the isolation suite connects exactly as the API does |
| Procrastinate is the recommended queue but is seeking maintainers; workers need a direct or session-mode connection | T011 | Keep it behind `JobQueuePort`; record the risk in ADR-006 |
| The Anthropic Python SDK changed its HTTP layer, so some HTTP-mocking libraries no longer intercept it | T104 | Choose the record/replay tool by trying it against the installed SDK, including streaming |
| Current Claude models reject forced tool choice and sampling parameters such as temperature | T104, T105 | Use structured outputs and strict tools; do not design around forcing a tool |
| Hebrew is absent from Anthropic's published multilingual benchmarks | T108, T311 | Model choice is decided by our Hebrew evals, not by price or English results. Evals run on Haiku; a comparison run on Sonnet or Opus is approved by the owner in the task brief |
| Google OAuth in testing mode: refresh tokens expire after 7 days, 100 test users; verification needed for more | T303, Phase 4 | Fine for the MVP; reconnect weekly in development; Google verification becomes a Phase 4 task |
| LiveKit's turn-detection model does not cover Hebrew; Hebrew TTS choice is narrow | Phase 5 | Use voice-activity or STT endpointing; benchmark before choosing |
| LiveKit SIP needs a trunk without SIP REGISTER; no Israeli carrier is on its tested list | Phase 5 | Start with an international provider's +972 number; test call forwarding per carrier |
| WhatsApp (2026-12-01): replies in the 24-hour window are free only for 1,000 per number per month; webhooks may omit the phone number (business-scoped user IDs); duplicates and out-of-order delivery happen, retries last up to 7 days; 3 reply buttons and 10 list rows with short titles; keeping an existing number needs Tech Provider status | T314–T319, Phase 4 | Contacts keyed by channel identity with phone optional; store-once by message ID; text fallback for long Hebrew option names; number path decided by T314 |

Task tags used below: `schema` (database change), `security`, `ai` (prompt or model behaviour),
`ui`, `owner` (needs an owner action), `paid`, `spike` (time-boxed investigation that ends in a decision).

---

## Phase 0 — Foundation (M0)

**Goal:** a clean clone can be started, tested and demoed by an agent with three commands.

| ID | Task | Tags | Depends on |
|---|---|---|---|
| T001 | Repo tooling: uv workspace (Python), pnpm workspace (web), `Makefile` with `up`, `down`, `verify`, `test`, `e2e`, `eval`, `demo`; ruff, mypy, eslint, prettier, tsc; pre-commit; `.env.example` | — | — |
| T002 | Local stack: Supabase CLI project in `supabase/`; `make up` starts it and prints health | — | T001 |
| T003 | API skeleton: FastAPI app factory, settings, health endpoint, error envelope, correlation IDs, structured logs, module folder convention, database session | — | T002 |
| T004 | Web skeleton: Next.js App Router, Tailwind, shadcn/ui, next-intl with Hebrew (RTL) default and English, app shell | `ui` | T001 |
| T005 | CI: GitHub Actions runs `make verify` against Supabase local on every pull request | `owner` | T002, T003, T004 |
| T006 | Spike: RLS from FastAPI. Prove the per-transaction auth-context pattern, pick the database role and pooling mode, update ADR-003 | `spike` `security` `schema` | T003 |
| T007 | Identity API: the API verifies the Supabase JWT (ES256, JWKS), `UserContext`, user routes only through the user session, `GET /v1/me`, startup refusal of a bypass-RLS database login (the web half is T028, password recovery T029) | `security` | T006 |
| T028 | Identity web: sign-in and sign-out with Supabase Auth, session refresh, account page from `GET /v1/me` (sign-up split to T031) | `security` `ui` | T007, T004 |
| T031 | Sign-up (product plan WS-1), reusing T028's form, actions and error mapping; the form checks the 8-character minimum | `security` `ui` | T028 |
| T029 | Password recovery (product plan WS-1), part A: the forgot-password page and the emailed link (part B split to T092) | `security` `ui` | T028 |
| T092 | Password recovery, part B: the link's callback, the set-new-password page, the link on sign-in | `security` `ui` | T029 |
| T008 | Business workspace: `businesses`, `business_members` with roles, create-business flow with an explicit time zone, RLS policies | `schema` `security` | T007, T028 |
| T009 | Tenant-isolation harness: two-tenant fixture; a test that fails if any table with `business_id` lacks RLS or lacks an isolation test | `security` | T008 |
| T010 | Audit module: append-only `audit_events` and a helper every mutating service calls | `schema` | T008 |
| T011 | Job queue: confirm the library (ADR-006), worker in `apps/workers`, one sample job, in-memory fake for tests | `spike` | T003 |
| T012 | Contract pipeline: export OpenAPI, generate TypeScript types into `packages/api-contracts`, fail `make verify` on drift | — | T003, T004 |
| T013 | E2E harness: Playwright; one test — sign up → create business → dashboard renders in Hebrew RTL | `ui` | T008, T012 |

**Exit criteria**
- On a clean clone: `make up`, `make verify` and `make e2e` all pass, locally and in CI.
- The owner signs up, creates a business and sees the dashboard in Hebrew, right-to-left.
- The tenant-isolation suite proves user B cannot read or change business A's rows by changing an ID.
- ADR-003 and ADR-006 are updated with what the spikes found.

**Can run in parallel:** T003 with T004; T010 with T011 with T012 (after their dependencies).

---

## Phase 1 — Walking skeleton

**Goal:** every layer exists, thinly. A hand-entered salon is published as a snapshot and a text
receptionist answers from it in Hebrew. This phase exists to test the Brain schema against its
consumer before the setup agent is built to fill it.

| ID | Task | Tags | Depends on |
|---|---|---|---|
| T101 | **The Brain exists** (was T101 + T103). (1) Brain schema v0: typed tables for profile, locations, hours and exceptions, services, employees, policies, FAQs, preferences; RLS; isolation tests; a realistic demo-salon seed. Channel-neutral (ADR-021): no table or field describes one channel. (2) Snapshots: compile approved typed data into one immutable, versioned JSON document (schema in `packages/domain-schemas`); publish and roll back by moving a pointer | `schema` `security` | T009 |
| T102 | **Fill in the salon's details.** Brain API and plain edit forms. Owner-entered data is stored with source = owner, status = approved. A plain publish button and the live version number (owner, 2026-12-02); the full Publish screen stays T307 | `ui` `security` | T101, T012 |
| T104 | `LLMPort`: Claude adapter, scripted fake, record/replay for tests, `llm_calls` logging, a hard cost cap per run | `ai` `owner` | T003 |
| T105 | **Chat with the receptionist** (was T105 + T106 + T107). (1) Conversation core v0: `conversations` and `conversation_events`; a turn = pinned snapshot in context + structured reply; says "I don't know" instead of guessing. The turn interface is the ADR-021 shape from day one: inbound turn with a channel kind (playground, simulation now) and an optional contact; reply = plain-text parts and choice lists, no markup. (2) Tool framework v0: contract registry (input/output schema, permission, idempotency, audit, simulation flag) with two tools — `take_message`, `handoff_to_human` (recorded as an escalation; the contract names no channel, and what a handoff does on a channel is decided outside the core). (3) Chat playground: streaming chat with the receptionist for a chosen snapshot, showing which facts and tools each reply used | `ai` `schema` `security` `ui` | T101, T104, T010, T012 |
| T108 | **Judge it** (was T108 + T109). (1) Eval harness v0: dataset format, runner, baseline file, `make eval`; kept light (owner, 2026-12-04): 15 to 20 Hebrew salon cases — known answers, unknown questions, owner's instructions, claimed actions, prompt injection, message and handoff. It validates the current receptionist only. (2) Skeleton demo and schema retro: demo script; list what the receptionist needed that the schema lacked or modelled badly, with proposals. The owner approves each schema change; approved fixes are a task of their own | `ai` `owner` | T102, T105 |

**Exit criteria**
- `make demo` seeds the demo salon, publishes a snapshot and opens the playground; the owner asks ten questions in Hebrew and judges the answers.
- Eval baseline recorded: no hallucinated facts on the known-answer and unknown-question cases; every injection case is refused.
- A conversation started on snapshot v1 keeps using v1 after v2 is published (tested).
- The schema retro is written (`docs/architecture/schema-retro-phase-1.md`), and the fixes the owner approved are merged before Phase 2 builds on the data model.

**Can run in parallel:** T102 with T105, until T105's playground page (both change the sidebar). T101 and T105
each write migrations, so they run one after the other.

---

## Phase 2 — Setup agent and knowledge (M1)

**Goal:** the owner no longer types into forms. The setup agent interviews them, reads their
website and files, and proposes facts they review. Ends with the Brain demo.

Regrouped on 2026-12-04 (owner): the twelve sketched tasks are seven, each one thing the owner can try. The
decisions behind them, why they were merged this way and the notes for each brief: [Phase 2 plan](phase-2-plan.md).

| ID | Task | Tags | Depends on |
|---|---|---|---|
| T201 | **Review suggested facts** (was T201 + T202). `proposals` table and lifecycle: approving applies the change to the typed table and writes an audit event in one transaction; an owner's own change is approved on entry and can be undone. The "מוח עסקי" screen replaces "פרטי העסק": every fact with its source and status; approve, edit then approve, reject, bulk approve; critical categories highlighted. `make demo-proposals` fills the demo salon with sample suggestions | `schema` `security` `ui` | T098 |
| T203 | **Be interviewed** (was T203 + T204 + T205, with the requirement catalog). Onboarding session and state machine (created → discovery → sources → review → preferences → ready), validated in code, resumable. The salon template with its requirement catalog; coverage computed from the Brain; the "owner said there is none" record. Interview agent: schema-constrained extraction from owner messages, next question from the catalog, never re-asks a confirmed fact, says why it asks. Setup workspace: chat, live Brain panel, readiness and missing items; a warning at publish | `schema` `security` `ai` `ui` | T201 |
| T206 | **Upload business documents** (was T206 + T208, with the file half of T210; widened from "a price list" by the owner on 2026-12-06). PDF, DOCX, TXT, CSV with a text layer; type and size limits; originals stored apart from extracted text. Extraction as a job: document text → suggestions of services, prices, durations, hours, policies, staff and FAQs (KA-5) with the file, page and quote; document content is data, never instructions. Eval cases: price lists, policy sheets, hours and staff, FAQs, with gold answers; injection | `schema` `security` `ai` `ui` | T201, T203 |
| T207 | **Have the website read** (was T207, with the website half of T210). Crawl as a job: plain fetch restricted to the owner's domain, SSRF guard (private ranges, localhost, metadata endpoints, redirects), page, size and time limits; the same extraction; the agent says in the chat what it found. Eval cases: synthetic salon websites | `security` `ai` | T206 |
| T209 | **Settle a disagreement** (was T209, with the conflict part of T202). Conflict and duplicate detection between suggestions and the approved Brain and between two sources; both values shown with their quotes and dates; the owner picks | `ai` `ui` | T206 (T207 for the demo's case) |
| T211 | **Set how the receptionist speaks** (was T211). The "הגדרות המזכירה" screen for tone, reply length, greeting, languages, topics to avoid and when to hand off, with the agent's suggestions from the interview | `ai` `ui` | T203 |
| T212 | **Judge it and run the Brain demo** (was T210's thresholds + T212). `make eval` on the whole extraction and interview set against the thresholds; the review of all the phase's screens; the M1 demo, timed, and owner acceptance | `ai` `owner` | all |

Order: T201 → T203 → T206 → T207 → T209 → T212. T211 may run beside T206 or T207, and T209 beside T211, when
their briefs list disjoint files. T201, T203 and T206 each write a migration, one at a time.

**Exit criteria (the Brain demo)**
1. Owner creates a business and is interviewed in Hebrew.
2. Owner gives a website; services, prices and hours appear as proposals with sources.
3. Owner uploads a price list that disagrees with the website; the conflict is shown and resolved.
4. Owner bulk-approves the rest; every approved fact shows where it came from.
5. A snapshot is published and the playground receptionist answers from it.
6. Setup of the demo salon takes under 30 minutes of owner time.
7. Extraction evals meet the thresholds set in T206's brief (was T210); injection cases pass.

---

## Phase 3 — Receptionist that books, on WhatsApp (M2 = MVP)

**Goal:** a published receptionist that a real customer reaches on WhatsApp, which books real
appointments and fails safely. Everything is proven locally against the WhatsApp simulator and
fakes; one real test number is used only in the demo.

Order: T314 (the spike) comes first, before any WhatsApp code; T315 needs T105; T316 →
T317 → T318 and T319. The booking tasks (T301–T305) run beside the channel tasks.

| ID | Task | Tags |
|---|---|---|
| T301 | Receptionist configuration: behaviours and enabled workflows as typed configuration inside the snapshot; validation rules | `schema` |
| T302 | `CalendarPort`, a fake calendar, and the availability engine as a pure function: business hours ∩ free/busy, service duration, `Asia/Jerusalem` and daylight-saving edges | — |
| T303 | Google Calendar adapter: OAuth connect, encrypted token storage and refresh, free/busy, create event with an idempotent ID, health check | `security` `owner` |
| T304 | Booking tools: `check_availability`, `create_booking` (server-side validation, idempotency, the customer is told "booked" only after Google confirms), `capture_lead` | `ai` `security` |
| T305 | Conversation core v1: multi-turn booking (collect, confirm, execute; offered slots as a choice list), safe fallbacks to take-a-message when anything fails | `ai` |
| T306 | Simulation: scenarios generated from the Brain, run against the fake calendar, as plain text or through the WhatsApp simulator, asserted on tool calls and final state; results page with plain-language failure reasons | `ai` `ui` |
| T307 | Publish flow: release gates (required facts approved, escalation path set, integrations and enabled channels healthy, mandatory scenarios pass), owner approval, one-click rollback | `ui` |
| T308 | Customer chat link: a hosted, rate-limited chat page for the published receptionist | `ui` `security` |
| T309 | Inbox and basic numbers: conversations (with channel and contact), outcomes, messages and escalations, bookings, unanswered questions | `ui` |
| T310 | Improvement loop v0: repeated unanswered questions become suggested proposals in the review queue | `ai` |
| T311 | Eval expansion: booking, several intents in one conversation, language switching, short WhatsApp-style messages and bursts; the same set run on two models to compare quality, latency and cost | `ai` |
| T312 | MVP hardening: rate limits, error and empty states, translation completeness, accessibility pass, full security review | `security` |
| T313 | MVP demo and owner acceptance: a booking made from a phone on a real WhatsApp test number | `owner` |
| T314 | Spike: WhatsApp provider and terms. Meta's current terms for a business AI receptionist; Cloud API direct or a provider; test-number limits; whether service replies are free; connecting many businesses' numbers (Embedded Signup); keeping a salon's existing number for the pilot; ends in an ADR and an updated `docs/references/whatsapp-cloud-api.md` | `spike` `owner` |
| T315 | Channel model (ADR-021): the `channels` module (folder, import contract, overview section 3 row, `.claude/rules/api.md`), `contacts` and their channel identities in `receptionist`, `channel_connections`, `channel_messages`, the conversation idle gap; RLS and isolation tests; `MessagingPort` with its fake | `schema` `security` |
| T316 | WhatsApp webhook: verification handshake, signature check, store once by provider message ID, find the business only through the channel connection and run under a business-scoped principal, enqueue the turn job; a local simulator that posts signed payloads (duplicates, out of order, bursts, after the window) | `security` |
| T317 | WhatsApp turns and replies: one turn at a time per conversation, folding in messages that arrived meanwhile; render the structured reply (text, reply buttons, lists; Hebrew); idempotent send; delivery status; window guard; polite text-only reply to voice notes and images; the owner's own replies (coexistence echoes, if T314 picks it) pause the AI | `ai` |
| T318 | WhatsApp adapter and connect: the adapter T314 picked; the owner connects a number (IDs and token stored encrypted), health check, channel card on the Integrations page; owner test from a real phone through a tunnel | `security` `ui` `owner` |
| T319 | Handoff on WhatsApp: an escalation pauses the AI on that conversation; the customer is told a person will reply; the owner resumes the AI from the inbox | `ai` `ui` |

**Exit criteria (MVP acceptance)**
- A non-technical owner goes from sign-up to a published receptionist with no developer help.
- A customer on WhatsApp books a slot and it appears in the real Google Calendar; a second attempt for the same slot is refused; a retried request never double-books. CI proves it on the simulator and fake calendar; the demo does it from a real phone.
- A duplicated, retried or burst WhatsApp message never produces two replies or two bookings.
- Unknown, sensitive and unsupported requests end in a message or handoff, never a guess.
- Every tool action has an audit record; unauthorized actions = 0; cross-tenant leaks = 0.
- Mandatory simulation pass rate ≥ 90%; booking success ≥ 98% of valid, available test bookings.
- Publishing is versioned and rollback works.

---

## Phase 4 — Pilot (M3) · paid

Sketch only; broken down when Phase 3 ends. Every task here is `paid` or needs an owner account, and needs the owner's go-ahead.

| ID | Task |
|---|---|
| T401 | Choose and build cloud environments (staging and production); the WhatsApp webhook gets a stable public URL |
| T402 | Deployment pipeline: staging → smoke tests → production, with rollback |
| T403 | Monitoring: errors, LLM traces, uptime, cost per conversation, webhook failures and reply latency |
| T404 | Deferred security: MFA, malware scanning, PII redaction, backup and restore drill, load tests |
| T405 | Legal and privacy review with a lawyer, including Meta's WhatsApp terms and telling customers they are talking to an AI |
| T406 | Google OAuth app verification so more than 100 calendar users can connect |
| T407 | WhatsApp for real businesses: Meta business verification, owner notifications outside the dashboard (IN-4); connecting each salon's own number is T232 (through 360dialog with the salon as the client, coexistence; written early on 2026-12-12, path proposed 2026-12-13) |
| T408 | Onboard 2–3 salons on WhatsApp; weekly feedback loop |

**Exit:** real salons' customers book on WhatsApp in the cloud deployment; the pilot metrics (product plan 13.2) are measured.

## Phase 5 — Voice (M4) · paid

Sketch only; broken down when Phase 4 ends. Every task here is `paid` and needs the owner's go-ahead. Voice is a second channel on the same Brain, snapshot, tools and contacts (ADR-021): a business chooses to enable it.

| ID | Task |
|---|---|
| T501 | Hebrew benchmark: 30–50 consented utterances, two STT and two TTS candidates, the Phase 3 eval set on two LLMs → provider decision (ADR-015) |
| T502 | Voice runtime in `apps/voice-agent` on LiveKit Agents, calling the conversation core; latency budget; interruption handling; spoken rendering of the structured reply |
| T503 | `STTPort`, `TTSPort`, `TelephonyPort` and their first adapters; the phone number as a channel connection |
| T504 | Israeli number, SIP trunk, and a call-forwarding guide for owners |
| T505 | Handoff by phone: dial the owner's mobile, fall back to taking a message |
| T506 | Call records, transcripts, recording off by default, AI disclosure greeting; caller ID matched to existing contacts |
| T507 | Voice evals and real test calls |

**Exit:** a real inbound Hebrew call completes a booking; a failed transfer ends in a message; the same business answers on WhatsApp and by phone from one snapshot.

## Backlog (not scheduled)

- Cancellation and rescheduling with caller verification
- Google Maps / Business Profile as a knowledge source
- Transcribing WhatsApp voice notes (reuses `STTPort` from Phase 5)
- WhatsApp templates: reminders and outbound messages with consent
- Multiple locations and routing
- OCR for scanned documents; scheduled source refresh
- Other calendars and booking systems
- Voice-based owner onboarding
- Semantic retrieval with pgvector
- Second vertical template
