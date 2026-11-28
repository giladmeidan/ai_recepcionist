# MVP development plan

**Version:** 1.0 · **Date:** 27 November 2026 · **Source of scope:** [product plan v1.1](../product/product_plan.md)

This is the ordered route to the MVP. It says what gets built, in what order, and how we know
each phase is finished. Live status lives in [tasks/BOARD.md](../../tasks/BOARD.md); how a single
task moves from idea to merged lives in [docs/process/workflow.md](../process/workflow.md).

## The route at a glance

| Phase | Milestone reached | What exists at the end | Cost |
|---|---|---|---|
| 0 Foundation | M0 | Sign up, create a business, RTL dashboard; local stack, CI, tenant isolation | Free |
| 1 Walking skeleton | — | A hand-entered demo salon answers questions in Hebrew in a chat playground; evals run | LLM usage |
| 2 Setup agent and knowledge | M1 Brain demo | Interview + website/file ingestion → reviewed, approved Business Brain | LLM usage |
| 3 Receptionist that books | M2 = **MVP** | Text receptionist books into Google Calendar, passes simulations, is published with a share link | LLM usage |
| 4 Voice | M3 | Hebrew phone calls through a real Israeli number | **Paid** |
| 5 Pilot | M4 | Cloud deployment, monitoring, legal review, 2–3 real salons | **Paid** |

Rules for the whole route:

1. **Nothing paid before Phase 4** except LLM API usage. A task tagged `paid` never starts without the owner's explicit yes.
2. **Each phase ends with a demo the owner runs**, not a report. The phase is not done until the owner says so.
3. **Thin first, then deep.** Phase 1 touches every layer with the least possible depth. Later phases deepen one layer at a time.
4. **A later phase's tasks are only sketched here.** They are broken down into task briefs when the phase starts, using what the previous phase taught us.

## What needs the owner

| When | What | Cost |
|---|---|---|
| Phase 0 | Create a private GitHub repository and push (needed for CI and pull requests) | Free |
| Phase 1 | Anthropic API key in `.env`; set a monthly spend limit in the Anthropic console | Pay per use; development and evals are expected to stay small because tests replay recordings |
| Phase 1 (optional) | Accounts for the free-tier voice sanity check (T110) | Free tiers |
| Phase 3 | A Google Cloud project with an OAuth client in testing mode, and a test Google Calendar | Free |
| Every phase end | Run the demo, judge the Hebrew, approve or send back | — |
| Phase 4 | Voice vendor accounts, an Israeli phone number | Paid |
| Phase 5 | Cloud hosting, a lawyer for the privacy review, pilot salons | Paid |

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
| Google OAuth in testing mode: refresh tokens expire after 7 days, 100 test users; verification needed for more | T303, Phase 5 | Fine for the MVP; reconnect weekly in development; Google verification becomes a Phase 5 task |
| LiveKit's turn-detection model does not cover Hebrew; Hebrew TTS choice is narrow | T110, Phase 4 | Use voice-activity or STT endpointing; benchmark before choosing |
| LiveKit SIP needs a trunk without SIP REGISTER; no Israeli carrier is on its tested list | Phase 4 | Start with an international provider's +972 number; test call forwarding per carrier |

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
| T029 | Password recovery (product plan WS-1) | `security` `ui` | T028 |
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
| T101 | Brain schema v0: typed tables for profile, locations, hours and exceptions, services, employees, policies, FAQs, preferences; RLS; isolation tests; a realistic demo-salon seed | `schema` `security` | T009 |
| T102 | Brain API and plain edit forms. Owner-entered data is stored with source = owner, status = approved | `ui` | T101, T012 |
| T103 | Snapshots: compile approved typed data into one immutable, versioned JSON document (schema in `packages/domain-schemas`); publish and roll back by moving a pointer | `schema` | T101 |
| T104 | `LLMPort`: Claude adapter, scripted fake, record/replay for tests, `llm_calls` logging, a hard cost cap per run | `ai` `owner` | T003 |
| T105 | Conversation core v0: `conversations` and `conversation_events`; a turn = pinned snapshot in context + structured reply; says "I don't know" instead of guessing | `ai` `schema` | T103, T104 |
| T106 | Tool framework v0: contract registry (input/output schema, permission, idempotency, audit, simulation flag) with two tools — `take_message`, `handoff_to_human` (recorded as an escalation) | `ai` `security` | T105, T010 |
| T107 | Chat playground: streaming chat with the receptionist for a chosen snapshot, showing which facts and tools each reply used | `ui` | T105, T012 |
| T108 | Eval harness v0: dataset format, runner, baseline file, `make eval`; about 30 Hebrew salon cases — known answers, unknown questions, out-of-policy requests, prompt injection, message taking | `ai` | T106 |
| T109 | Skeleton demo and schema retro: demo script; list what the receptionist needed that the schema lacked or modelled badly; fix the schema now | `owner` | T107, T108 |
| T110 | Optional voice sanity check, free tiers only: browser microphone → STT → conversation core → TTS on about 10 Hebrew utterances; a one-page go / no-go note | `spike` `owner` | T105 |

**Exit criteria**
- `make demo` seeds the demo salon, publishes a snapshot and opens the playground; the owner asks ten questions in Hebrew and judges the answers.
- Eval baseline recorded: no hallucinated facts on the known-answer and unknown-question cases; every injection case is refused.
- A conversation started on snapshot v1 keeps using v1 after v2 is published (tested).
- The schema retro is written into the task file and its fixes are merged.

**Can run in parallel:** T102 with T103 with T104; T107 with T108.

---

## Phase 2 — Setup agent and knowledge (M1)

**Goal:** the owner no longer types into forms. The setup agent interviews them, reads their
website and files, and proposes facts they review. Ends with the Brain demo.

| ID | Task | Tags |
|---|---|---|
| T201 | Proposals: `proposals` table and lifecycle; approving applies the change to the typed table and writes an audit event in one transaction; owner-sourced facts skip review | `schema` `security` |
| T202 | Review UI: proposal queue, bulk approve, edit-then-approve, reject, source view, critical categories and conflicts highlighted | `ui` |
| T203 | Onboarding session and state machine (created → discovery → sources → review → preferences → ready), validated in code, resumable after refresh or restart | `schema` |
| T204 | Interview agent: schema-constrained extraction from owner messages; next question chosen from a missing-information checklist defined in the salon template (data, not code); never re-asks a confirmed fact | `ai` |
| T205 | Setup workspace UI: chat, live Brain panel, progress and missing items | `ui` |
| T206 | Sources and uploads: PDF, DOCX, TXT, CSV; type and size limits; originals stored apart from extracted text | `security` |
| T207 | Website ingestion as a job: fetcher restricted to the owner's domain, SSRF guard (private ranges, localhost, metadata endpoints, redirects), page, size and time limits | `security` |
| T208 | Extraction: document text → proposals with source references; document content is treated as data, never instructions | `ai` `security` |
| T209 | Conflict and duplicate detection between proposals and the approved Brain | `ai` |
| T210 | Extraction evals: synthetic salon websites and price lists with gold answers; precision and recall for services, prices and hours | `ai` |
| T211 | Preference discovery: tone, greeting, languages, topics to avoid, handoff conditions → typed preferences | `ai` `ui` |
| T212 | M1 demo and owner acceptance | `owner` |

**Exit criteria (the Brain demo)**
1. Owner creates a business and is interviewed in Hebrew.
2. Owner gives a website; services, prices and hours appear as proposals with sources.
3. Owner uploads a price list that disagrees with the website; the conflict is shown and resolved.
4. Owner bulk-approves the rest; every approved fact shows where it came from.
5. A snapshot is published and the playground receptionist answers from it.
6. Setup of the demo salon takes under 30 minutes of owner time.
7. Extraction evals meet the thresholds set in T210; injection cases pass.

---

## Phase 3 — Receptionist that books (M2 = MVP)

**Goal:** a published text receptionist that a real customer can use through a link, which books
real appointments and fails safely.

| ID | Task | Tags |
|---|---|---|
| T301 | Receptionist configuration: behaviours and enabled workflows as typed configuration inside the snapshot; validation rules | `schema` |
| T302 | `CalendarPort`, a fake calendar, and the availability engine as a pure function: business hours ∩ free/busy, service duration, `Asia/Jerusalem` and daylight-saving edges | — |
| T303 | Google Calendar adapter: OAuth connect, encrypted token storage and refresh, free/busy, create event with an idempotent ID, health check | `security` `owner` |
| T304 | Booking tools: `check_availability`, `create_booking` (server-side validation, idempotency, the customer is told "booked" only after Google confirms), `capture_lead` | `ai` `security` |
| T305 | Conversation core v1: multi-turn booking (collect, confirm, execute), safe fallbacks to take-a-message when anything fails | `ai` |
| T306 | Simulation: scenarios generated from the Brain, run against the fake calendar, asserted on tool calls and final state; results page with plain-language failure reasons | `ai` `ui` |
| T307 | Publish flow: release gates (required facts approved, escalation path set, integration healthy, mandatory scenarios pass), owner approval, one-click rollback | `ui` |
| T308 | Customer chat link: a hosted, rate-limited chat page for the published receptionist | `ui` `security` |
| T309 | Inbox and basic numbers: conversations, outcomes, messages and escalations, bookings, unanswered questions | `ui` |
| T310 | Improvement loop v0: repeated unanswered questions become suggested proposals in the review queue | `ai` |
| T311 | Eval expansion: booking, several intents in one conversation, language switching; the same set run on two models to compare quality, latency and cost | `ai` |
| T312 | MVP hardening: rate limits, error and empty states, translation completeness, accessibility pass, full security review | `security` |
| T313 | MVP demo and owner acceptance | `owner` |

**Exit criteria (MVP acceptance)**
- A non-technical owner goes from sign-up to a published receptionist with no developer help.
- A customer using the chat link books a slot and it appears in the real Google Calendar; a second attempt for the same slot is refused; a retried request never double-books.
- Unknown, sensitive and unsupported requests end in a message or handoff, never a guess.
- Every tool action has an audit record; unauthorized actions = 0; cross-tenant leaks = 0.
- Mandatory simulation pass rate ≥ 90%; booking success ≥ 98% of valid, available test bookings.
- Publishing is versioned and rollback works.

---

## Phase 4 — Voice (M3) · paid

Sketch only; broken down when Phase 3 ends. Every task here is `paid` and needs the owner's go-ahead.

| ID | Task |
|---|---|
| T401 | Hebrew benchmark: 30–50 consented utterances, two STT and two TTS candidates, the Phase 3 eval set on two LLMs → provider decision (ADR-015) |
| T402 | Voice runtime in `apps/voice-agent` on LiveKit Agents, calling the conversation core; latency budget; interruption handling |
| T403 | `STTPort`, `TTSPort`, `TelephonyPort` and their first adapters |
| T404 | Israeli number, SIP trunk, and a call-forwarding guide for owners |
| T405 | Handoff by phone: dial the owner's mobile, fall back to taking a message |
| T406 | Call records, transcripts, recording off by default, AI disclosure greeting |
| T407 | Voice evals and real test calls |

**Exit:** a real inbound Hebrew call completes a booking; a failed transfer ends in a message.

## Phase 5 — Pilot (M4) · paid

| ID | Task |
|---|---|
| T501 | Choose and build cloud environments (staging and production) |
| T502 | Deployment pipeline: staging → smoke tests → production, with rollback |
| T503 | Monitoring: errors, LLM traces, uptime, cost per conversation |
| T504 | Deferred security: MFA, malware scanning, PII redaction, backup and restore drill, load tests |
| T505 | Legal and privacy review with a lawyer |
| T507 | Google OAuth app verification so more than 100 calendar users can connect |
| T506 | Onboard 2–3 salons; weekly feedback loop |

## Backlog (not scheduled)

- Cancellation and rescheduling with caller verification
- Google Maps / Business Profile as a knowledge source
- WhatsApp channel
- Multiple locations and routing
- OCR for scanned documents; scheduled source refresh
- Other calendars and booking systems
- Voice-based owner onboarding
- Semantic retrieval with pgvector
- Second vertical template
