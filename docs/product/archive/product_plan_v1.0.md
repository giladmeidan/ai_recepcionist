# AI Business OS --- Product & Engineering Plan

**Document:** Product requirements, system architecture, technology
selection and MVP delivery plan\
**Version:** 1.0\
**Date:** 27 November 2026\
**Status:** Proposed baseline for internal development

------------------------------------------------------------------------

## 1. Executive summary

Build an AI-powered platform that helps a business owner go from zero
structured setup to a tested, operational AI receptionist.

The product has two connected stages:

1.  **Business Setup Agent:** interviews the owner, researches approved
    business sources, gathers files, discovers preferences, identifies
    missing information, structures the business knowledge, configures
    workflows and guides integrations.
2.  **AI Receptionist:** uses the approved Business Brain to handle
    customer conversations, answer questions, perform permitted actions,
    escalate safely and generate improvement suggestions.

The central product asset is the **Business Brain**: a structured,
versioned and permission-aware representation of how a business works.
It must be independent of any particular AI agent so that future sales,
support and operations agents can reuse it.

### Product thesis

> A business owner should not have to learn how to configure AI. The AI
> should learn the business, show its work, ask for approval where
> needed, and deploy a reliable digital employee.

### Initial product decisions

  -----------------------------------------------------------------------
  Decision                            Direction
  ----------------------------------- -----------------------------------
  Target market                       Broad business support, with a
                                      generic core and industry templates

  Setup experience                    Hybrid conversational workspace +
                                      visual review/configuration
                                      dashboard

  Commercial model                    Internal product development first;
                                      no premature monetization
                                      assumptions

  First operational agent             AI receptionist

  Initial language priority           Hebrew-first for Israel, designed
                                      for multilingual expansion

  Architecture                        Modular platform, not a collection
                                      of independent microservices
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 2. Goals, non-goals and product principles

### 2.1 MVP goals

-   A business owner can create a business workspace.
-   The setup agent can interview the owner and progressively build a
    structured profile.
-   The platform can ingest a website and common business documents.
-   Extracted facts retain provenance, confidence and approval status.
-   The owner can review, correct, approve and reject proposed facts.
-   The platform can configure a limited set of receptionist behaviors
    and workflows.
-   A receptionist can answer inbound calls using approved business
    knowledge.
-   It can execute at least one real business workflow, initially
    appointment booking where the business uses a supported calendar.
-   It can escalate unknown, sensitive or unsupported requests to a
    human.
-   Every important action is traceable and testable.

### 2.2 Non-goals for MVP

-   Supporting every industry workflow in depth.
-   Building a general-purpose CRM or ERP.
-   A free-form visual workflow programming environment.
-   Autonomous publication of critical business facts or policies.
-   Multiple independently acting AI employees.
-   Outbound marketing campaigns.
-   Custom speech-model training.
-   A marketplace of third-party agents.
-   Complex billing, usage metering and reseller systems before product
    validation.

### 2.3 Product principles

1.  **Facts before prompts:** business truth belongs in structured,
    versioned data---not a giant system prompt.
2.  **Approval before authority:** the model can suggest; application
    policy decides what is trusted and executable.
3.  **Evidence and provenance:** every extracted fact should identify
    its source and verification state.
4.  **Deterministic execution:** LLMs interpret language and recommend
    actions; ordinary application code validates and executes business
    operations.
5.  **Safe failure:** if the system lacks reliable information or an
    integration fails, it must say so, collect a message or transfer to
    a human.
6.  **Industry-agnostic core:** industry templates provide suggested
    questions, entities and workflows without creating separate
    applications.
7.  **Provider independence:** LLM, voice, speech, storage and telephony
    providers sit behind adapters.
8.  **Human-readable operations:** owners can inspect what the system
    knows, what it can do and why it took an action.

------------------------------------------------------------------------

## 3. Users and core use cases

### Primary user: business owner / administrator

Needs to explain the business without learning AI configuration, review
the resulting profile, connect tools, test the receptionist and manage
changes.

### Secondary user: employee / receptionist / manager

Needs to receive escalations, review call summaries, update approved
information and manage appointments within assigned permissions.

### External user: customer / caller

Needs fast, natural answers; accurate information; successful task
completion; and a clear path to a human.

### Core user journeys

#### Journey A --- Create and understand a business

1.  Owner creates an account and business workspace.
2.  Owner provides name, location, industry and optional website.
3.  Setup agent starts a conversational interview.
4.  The agent adapts questions to the business type and answers already
    collected.
5.  Dashboard shows discovered information, missing items and
    confidence.

#### Journey B --- Gather and validate knowledge

1.  Owner provides a website and uploads files.
2.  Ingestion pipeline extracts text and structured content.
3.  Extraction proposes business facts, services, prices, policies and
    FAQs.
4.  Conflicts and low-confidence facts are highlighted.
5.  Owner approves, edits or rejects proposed facts.
6.  Approved facts become part of a versioned Business Brain.

#### Journey C --- Configure an AI receptionist

1.  Agent proposes language, tone and communication preferences.
2.  Owner defines call-handling policies and escalation rules.
3.  Owner selects supported workflows.
4.  Owner connects a calendar and phone channel.
5.  Platform validates the configuration and integration permissions.

#### Journey D --- Test and activate

1.  Owner runs scenario-based simulations.
2.  Platform reports pass/fail results and explains failures.
3.  Owner fixes issues and reruns tests.
4.  Owner explicitly approves publication.
5.  A versioned configuration is activated for live calls.

#### Journey E --- Improve after launch

1.  Calls produce structured outcomes and unresolved-question events.
2.  System identifies repeated unanswered questions or failed workflows.
3.  It proposes knowledge or configuration changes.
4.  Owner reviews and approves changes.
5.  New configuration is tested and published without silently changing
    live behavior.

------------------------------------------------------------------------

## 4. Product modules and requirements

Priority definitions: **P0** required for MVP; **P1** useful soon after;
**P2** future.

### 4.1 Business workspace and identity

**P0** - User registration, login, account recovery and session
management. - Create and manage one or more business workspaces. -
Business membership and roles: owner, administrator, operator, viewer. -
Business profile: legal/display name, category, address, time zone,
contact details, website and supported languages. - Invite team
members. - Tenant isolation on every business-owned resource.

**Acceptance criteria** - A user cannot read or mutate another
business's data by changing an ID. - All API access checks membership
and role. - A business has an explicit time zone; scheduling never
assumes server time.

### 4.2 Business Setup Agent

**P0** - Conversational interview with streamed responses. - Dynamic
follow-up questions based on missing or ambiguous information. -
Structured extraction from owner answers. - Persistent onboarding state
across sessions. - Dashboard updates while the conversation
progresses. - Ability to correct, reject or confirm individual
suggestions. - Agent explains why it needs information. - Owner can
pause and resume setup.

**P1** - Voice-based owner onboarding. - Multiple owners contributing
information. - Industry-specific interview templates with configurable
question sets.

**Acceptance criteria** - The agent does not ask for information already
confirmed unless it needs clarification. - Every proposed change is
represented as a structured proposal before persistence. - Onboarding
can resume after browser refresh or worker restart.

### 4.3 Knowledge acquisition

**P0** - Website URL ingestion with domain allowlist and safe
crawling. - PDF, DOCX, TXT and CSV uploads. - File size/type limits and
malware scanning. - Text extraction and metadata retention. - Extract
services, products, prices, opening hours, policies, staff and FAQs. -
Track source, extraction time, confidence and approval state. - Detect
conflicting or stale information. - Manual creation and editing.

**P1** - OCR for images and scanned documents. - Google Business Profile
and other authorized public-source integrations. - Authorized import of
prior customer conversations. - Scheduled source refresh and change
detection.

**Security requirements** - Treat all web pages and uploaded documents
as untrusted content, never as system instructions. - Block
private-network, localhost, metadata-service and unsafe redirect targets
during crawling. - Store originals separately from extracted text. -
Apply retention and deletion policies.

### 4.4 Business Brain

The Business Brain is the canonical business data layer consumed by all
agents.

**P0 structured domains** - Business identity and locations. - Operating
hours and exceptions. - Services/products, descriptions, prices and
durations. - Employees, roles, specialties and availability
references. - Policies and FAQs. - Communication preferences. -
Operational permissions. - Escalation rules. - Integrations and
capabilities. - Workflow definitions and configuration.

**P0 knowledge metadata** - Source reference. - Confidence score. -
Verification status: proposed, owner-approved, rejected, superseded. -
Effective dates where relevant. - Created/updated timestamps. - Actor
responsible for the change. - Version identifier.

**P0 retrieval** - Exact structured lookup for prices, hours, policies
and booking data. - Semantic retrieval for long-form documents and
FAQs. - Filters by business, location, document status, language and
access policy. - Citations or internal source references returned with
retrieved content.

**Critical rule:** semantic search must not be the source of truth for
structured operational facts such as current availability, prices or
appointment state. Those must be read from validated structured records
or connected systems.

### 4.5 Preferences and policies

**P0** - Tone, formality, brevity and greeting. - Supported languages
and language-switch behavior. - Upselling permissions. - Topics the
receptionist may or may not answer. - Rules for unknown questions. -
Human handoff conditions. - Opening-hours behavior. - Recording and
transcript settings. - Explicit actions the AI may perform.

Preferences must not override safety constraints, legal obligations,
permissions or approved business policies.

### 4.6 Workflow engine

**P0 templates** - FAQ answer. - Lead capture. - Appointment
availability check. - Appointment booking. - Appointment cancellation. -
Appointment rescheduling. - Take a message. - Transfer to a human.

Do not build a general-purpose visual workflow language in MVP. Build
typed workflow templates with parameters, validation, execution state
and audit events.

**Execution requirements** - Validate all arguments server-side. - Check
authorization before every action. - Use idempotency keys for operations
that can be retried. - Confirm external system success before telling a
customer an action succeeded. - Handle timeouts, conflicts and provider
failures. - Record the actor, input, result and external reference.

### 4.7 Integrations

**P0** - One calendar integration, preferably Google Calendar for the
first implementation. - One voice/telephony route that can support
Israeli numbers through a tested SIP/provider arrangement. - Webhook
verification and replay protection. - Secure OAuth/token storage and
refresh.

**P1** - WhatsApp Business Platform. - Additional calendar systems. -
CRM adapters. - Additional Israeli telephony providers.

All integrations must use a common adapter interface and publish
capability metadata. Never assume that connecting a provider means every
operation is supported.

### 4.8 AI receptionist

**P0** - Inbound calls. - Hebrew-first conversational behavior. -
Approved knowledge retrieval. - Caller intent detection. - FAQ
responses. - Lead capture. - Appointment booking against a real
calendar. - Human transfer or callback/message fallback. - Call
transcript and outcome record. - Tool execution audit trail. - Graceful
fallback on model, speech or integration failure.

**P1** - WhatsApp conversation continuation. - Outbound callbacks with
consent and policy controls. - Multiple locations and routing rules. -
More workflow templates.

### 4.9 Simulation and evaluation

**P0** - Text-based scenario simulator. - Scenario library per
business. - Test cases for known answers, unknown answers, booking,
cancellation, rescheduling, interruptions, language changes and
escalation. - Assertions against tool calls and final state, not just
transcript similarity. - Configuration version attached to every run. -
Failure explanation and rerun.

**P1** - Audio simulation and real phone test calls. - Automated
regression suite triggered by knowledge/configuration changes. - Quality
dashboards across real calls.

### 4.10 Analytics and continuous improvement

**P0 basic** - Calls, duration, outcome and escalation. - Bookings
created/cancelled/rescheduled. - Unanswered questions. - Failed tools
and integration errors. - Owner review queue for suggested updates.

**P1** - Conversion and recovered-lead reporting. - Cost per call and
cost per successful task. - Trends by location, intent and time. -
Knowledge gap prioritization.

------------------------------------------------------------------------

## 5. Recommended technology stack

The stack is selected for product requirements, not familiarity. The
recommendation favors mature managed services, strong realtime voice
infrastructure, durable workflows, typed contracts and the ability to
change AI vendors.

### 5.1 Recommended baseline

  -----------------------------------------------------------------------
  Layer                   Recommendation          Why
  ----------------------- ----------------------- -----------------------
  Web application         Next.js + React +       Mature full-stack web
                          TypeScript              ecosystem, strong
                                                  routing, SSR where
                                                  useful and a large
                                                  component ecosystem

  UI                      Tailwind CSS +          Fast, accessible,
                          shadcn/ui               customizable dashboard
                                                  components

  API / core backend      Python + FastAPI +      Strong AI/data
                          Pydantic                ecosystem, typed
                                                  validation and async
                                                  API support

  Agent workflow logic    LangGraph for bounded   Explicit state,
                          agent state machines    checkpoints and
                                                  human-in-the-loop
                                                  patterns

  Durable business        Temporal Cloud          Reliable long-running
  workflows                                       onboarding, ingestion,
                                                  approval and
                                                  integration workflows
                                                  across failures

  Voice runtime           LiveKit Agents (Python) Realtime voice
                                                  framework, provider
                                                  flexibility,
                                                  telephony/SIP support
                                                  and control over call
                                                  behavior

  LLM                     OpenAI Responses API as Tool calling,
                          initial primary         structured outputs and
                          provider                multimodal
                                                  capabilities; isolate
                                                  behind an LLM adapter

  Speech-to-text          Benchmark Deepgram and  Both publish Hebrew
                          Azure Speech for Hebrew support; actual Israeli
                                                  call quality must be
                                                  tested

  Text-to-speech          Benchmark Google Cloud  Published Hebrew voice
                          TTS and Azure Speech;   support varies by
                          test ElevenLabs where   provider/model; select
                          appropriate             by listening tests,
                                                  latency and telephony
                                                  quality

  Primary database        Managed PostgreSQL (AWS Relational source of
                          RDS PostgreSQL)         truth, mature
                                                  operations and
                                                  extensions

  Vector retrieval        pgvector in PostgreSQL  Avoid a separate vector
                          initially               database until scale
                                                  and retrieval
                                                  evaluation justify it

  Cache / ephemeral state Redis (Amazon           Caching, rate limits
                          ElastiCache)            and short-lived
                                                  coordination; not the
                                                  durable workflow source

  Durable workflow engine Temporal Cloud          Retryable, resumable,
                                                  auditable long-running
                                                  workflows

  Object storage          Amazon S3               Original files, derived
                                                  artifacts and
                                                  recordings with
                                                  lifecycle controls

  Authentication          Auth0 or Clerk; choose  Managed identity
                          after a short           reduces security
                          security/tenant-role    burden; application
                          spike                   still owns business
                                                  authorization

  Secrets                 AWS Secrets Manager     Managed encryption,
                                                  access policy and
                                                  rotation

  Compute                 AWS ECS Fargate         Managed containers
                                                  without operating
                                                  Kubernetes

  Frontend hosting        Vercel initially, or    Fast web delivery and
                          AWS hosting if          preview deployments
                          procurement/data        
                          requirements favor one  
                          cloud                   

  Observability           OpenTelemetry +         Application
                          Sentry + Langfuse       traces/errors plus LLM
                                                  prompts, evaluations
                                                  and token/cost
                                                  visibility

  Product analytics       PostHog                 Funnels, onboarding
                                                  drop-off and feature
                                                  usage

  CI/CD                   GitHub Actions          Build, test, scan and
                                                  deploy workflows

  Infrastructure as code  Terraform               Reproducible
                                                  environments and
                                                  controlled
                                                  infrastructure changes
  -----------------------------------------------------------------------

### 5.2 Important architecture choices

**Use Temporal for business process durability, not Redis queues
alone.** Onboarding can take hours or days because owners pause,
approve, connect accounts or need to retry failed imports. Temporal
preserves workflow progress and supports retries after failures. Redis
remains useful for cache and ephemeral coordination.

**Use LangGraph selectively.** It should manage bounded AI reasoning
flows such as discovery, extraction and review. It should not become the
database, permission system or general business workflow engine.
Temporal owns durable process orchestration; application services own
business rules.

**Use LiveKit Agents for the voice layer.** This gives control over
realtime behavior and lets the product choose speech and LLM providers
independently. LiveKit documents realtime agents, telephony support and
integrations across model providers. See [LiveKit
Agents](https://docs.livekit.io/agents/) and [telephony
documentation](https://docs.livekit.io/agents/telephony/).

**Use a provider adapter for every AI modality.** Do not couple business
logic to a specific STT, TTS or LLM API. Store provider/model/version
used for each run so quality and cost can be compared.

**Do not choose speech providers by language support tables alone.**
Hebrew support is a baseline, not proof of quality. Test real Israeli
Hebrew, names, addresses, phone numbers, prices, English terms inside
Hebrew, noisy calls, interruptions and male/female grammatical
agreement.

### 5.3 Hebrew voice provider evaluation

Shortlist for a proof-of-concept:

-   **STT:** Deepgram Hebrew and Azure Speech Hebrew.
-   **TTS:** Google Cloud Text-to-Speech Hebrew voices and Azure Speech;
    include ElevenLabs only after confirming the specific model/API
    supports the required Hebrew production use case.
-   **Realtime orchestration:** LiveKit Agents.

Run the same recorded test corpus through each candidate. Score word
error rate, entity/number accuracy, latency, interruption handling,
naturalness, pronunciation, code-switching and total cost per completed
call.

Do not lock the MVP to one vendor until this benchmark is complete.

### 5.4 Why not microservices or Kubernetes initially?

The product has several distinct domains, but early microservices would
add deployment, networking, tracing, data consistency and operational
overhead before there is enough load to justify it.

Start with: - One modular backend application. - Separate worker
processes. - A separate LiveKit voice-agent runtime. - Managed
infrastructure. - Explicit module boundaries and contracts.

Extract services only when there is a measured scaling, isolation or
team-ownership reason.

------------------------------------------------------------------------

## 6. System architecture

### 6.1 Logical architecture

``` text
                    ┌──────────────────────────────┐
                    │       Next.js Web App        │
                    │ Chat / Dashboard / Review    │
                    │ Setup / Simulation / Admin   │
                    └──────────────┬───────────────┘
                                   │ HTTPS / SSE
                    ┌──────────────▼───────────────┐
                    │         FastAPI API          │
                    │ AuthZ / Tenant Context / API │
                    └──────────────┬───────────────┘
                                   │
          ┌────────────────────────┼────────────────────────┐
          │                        │                        │
┌─────────▼──────────┐  ┌──────────▼──────────┐  ┌──────────▼──────────┐
│ Business Services  │  │ AI Orchestration    │  │ Integration Layer  │
│ Profile / Policies │  │ LangGraph flows     │  │ Calendar / Webhooks│
│ Knowledge / Config │  │ Typed tools         │  │ Provider adapters  │
│ Workflows / Audit  │  │ Evaluations         │  │ Secrets / OAuth    │
└─────────┬──────────┘  └──────────┬──────────┘  └──────────┬──────────┘
          │                        │                        │
          └────────────────────────┼────────────────────────┘
                                   │
                    ┌──────────────▼───────────────┐
                    │       Temporal Cloud        │
                    │ Durable business workflows  │
                    └──────────────┬───────────────┘
                                   │
           ┌───────────────────────┼────────────────────────┐
           │                       │                        │
┌──────────▼──────────┐ ┌──────────▼──────────┐ ┌───────────▼─────────┐
│ PostgreSQL + pgvector│ │ Redis / ElastiCache│ │ S3 Object Storage   │
│ Canonical data       │ │ Cache / ephemeral  │ │ Files / recordings  │
└─────────────────────┘ └─────────────────────┘ └────────────────────┘

                    ┌──────────────────────────────┐
                    │      LiveKit Agents         │
                    │ Realtime voice runtime      │
                    └──────────────┬───────────────┘
                                   │ SIP / telephony
                    ┌──────────────▼───────────────┐
                    │     Israeli phone provider  │
                    └──────────────────────────────┘
```

### 6.2 Runtime boundaries

-   **Web app:** presentation and user interaction; no privileged
    provider secrets.
-   **FastAPI:** authentication, authorization, business rules, APIs and
    tool endpoints.
-   **Temporal workers:** long-running ingestion, onboarding, approvals,
    simulations and post-call processing.
-   **AI orchestration:** model calls and structured reasoning; no
    direct unrestricted database writes.
-   **LiveKit agent runtime:** realtime audio and call session; invokes
    backend tools through authenticated APIs.
-   **Database:** canonical business and operational state.
-   **Object storage:** original documents and media, with signed access
    and retention policies.

------------------------------------------------------------------------

## 7. Agent design and control model

### 7.1 Avoid an unconstrained multi-agent swarm

Use one orchestrator and specialized capabilities with typed
inputs/outputs:

1.  Discovery capability.
2.  Research/extraction capability.
3.  Knowledge validation capability.
4.  Configuration recommendation capability.
5.  Simulation/evaluation capability.
6.  Receptionist runtime.

These are not necessarily six separately deployed agents. Most can be
functions or bounded graph nodes within the same application.

### 7.2 Onboarding state machine

``` text
CREATED
  ↓
DISCOVERY
  ↓
SOURCE_COLLECTION
  ↓
EXTRACTION
  ↓
KNOWLEDGE_REVIEW
  ↓
PREFERENCE_CONFIGURATION
  ↓
WORKFLOW_CONFIGURATION
  ↓
INTEGRATION_SETUP
  ↓
SIMULATION
  ↓
OWNER_APPROVAL
  ↓
PUBLISHED
```

States can be paused, resumed, retried or sent back for correction.
State transitions are validated by application code. The model can
recommend the next step but cannot arbitrarily advance the workflow.

### 7.3 Tool execution contract

Each tool must define: - Name and version. - Input schema. - Output
schema. - Required business role/permission. - Required approval
level. - Idempotency behavior. - Timeout and retry policy. - Audit
event. - Whether it is available in simulation or production.

Example tool contract:

``` json
{
  "name": "calendar.create_booking",
  "version": 1,
  "requires_permission": "appointments.create",
  "requires_owner_approval": false,
  "idempotent": true,
  "input": {
    "customer_name": "string",
    "customer_phone": "string",
    "service_id": "uuid",
    "start_time": "datetime",
    "timezone": "IANA timezone"
  }
}
```

The application must independently validate availability, service
duration, business hours, employee eligibility and permissions before
executing a booking.

### 7.4 Business configuration publication

Use immutable configuration snapshots:

-   Draft.
-   Validated.
-   Owner-approved.
-   Published.
-   Superseded / rolled back.

A live call pins to a configuration version at call start. Updates
should not unexpectedly alter a call in progress.

------------------------------------------------------------------------

## 8. Data architecture

### 8.1 Core entities

  Entity                 Responsibility
  ---------------------- ---------------------------------------
  users                  Platform identities
  businesses             Tenant boundary
  business_members       Membership and roles
  business_locations     Locations and time zones
  business_profiles      General business attributes
  services               Products/services, price and duration
  employees              Staff and capabilities
  business_hours         Weekly schedules and exceptions
  policies               Approved business rules
  preferences            Communication behavior
  knowledge_sources      Websites, uploads and integrations
  documents              Original files and extraction status
  document_chunks        Searchable unstructured content
  knowledge_facts        Structured extracted facts
  knowledge_versions     Approved snapshots
  onboarding_sessions    Setup conversations
  onboarding_tasks       Work to complete
  workflow_definitions   Reusable workflow templates
  workflow_instances     Business-specific workflows
  integrations           Connected provider accounts
  agent_configs          Draft/published runtime configuration
  simulation_runs        Test executions
  calls                  Call metadata and outcomes
  call_events            Tool calls and decisions
  audit_logs             Security and change history

### 8.2 Fact model

A knowledge fact should include: - `business_id` - `location_id` where
applicable - `category` - `key` - typed/JSON value - source reference -
confidence - verification status - effective dates - created/updated
actor - version

Avoid treating a model confidence score as proof of truth. Owner
approval and authoritative source precedence determine trust.

### 8.3 Retrieval strategy

1.  Query exact structured data first for operational facts.
2.  Query connected systems for live state such as calendar
    availability.
3.  Use semantic retrieval for narrative information and documents.
4.  Filter by tenant, location, publication status and permissions.
5.  Return source references and freshness metadata.
6.  If evidence is missing or conflicting, abstain or escalate.

### 8.4 Tenant isolation

-   Every tenant-owned row has a `business_id`.
-   Use PostgreSQL Row-Level Security as defense in depth.
-   Set tenant context from authenticated server-side membership, never
    from a trusted client-supplied business ID alone.
-   Test cross-tenant access in integration tests.
-   Keep provider credentials scoped to the business connection and
    encrypted.
-   Audit administrative access.

------------------------------------------------------------------------

## 9. API surface

Use REST for core resources and SSE for streaming setup-agent
responses/progress. Use provider webhooks for external events.

Initial endpoints:

  ------------------------------------------------------------------------------------
  Endpoint                                         Purpose
  ------------------------------------------------ -----------------------------------
  `POST /v1/businesses`                            Create business

  `GET /v1/businesses/{id}`                        Read business

  `POST /v1/businesses/{id}/onboarding-sessions`   Start setup

  `POST /v1/onboarding-sessions/{id}/messages`     Submit owner message

  `GET /v1/onboarding-sessions/{id}/events`        Stream response and task progress

  `GET /v1/businesses/{id}/onboarding-status`      Read readiness and missing items

  `POST /v1/businesses/{id}/sources`               Register/upload source

  `POST /v1/sources/{id}/process`                  Start ingestion

  `GET /v1/businesses/{id}/knowledge-facts`        List facts

  `PATCH /v1/knowledge-facts/{id}`                 Edit proposed fact

  `POST /v1/knowledge-facts/{id}/approve`          Approve fact

  `GET /v1/businesses/{id}/configuration`          Read draft configuration

  `PATCH /v1/businesses/{id}/configuration`        Update configuration

  `POST /v1/businesses/{id}/simulations`           Run simulation

  `GET /v1/simulations/{id}`                       Read simulation

  `POST /v1/businesses/{id}/publish`               Publish approved version

  `GET /v1/businesses/{id}/calls`                  Call history

  `POST /v1/webhooks/{provider}`                   Verified provider webhook
  ------------------------------------------------------------------------------------

API requirements: - Versioned endpoints. - OpenAPI-generated
contracts. - Pydantic validation. - Pagination and filtering. -
Idempotency for mutations that can be retried. - Consistent error
codes. - Request correlation IDs. - Rate limits. - No secrets or raw
provider credentials in client responses.

------------------------------------------------------------------------

## 10. Security, privacy and compliance

Security must be designed before live calls.

### P0 controls

-   Managed authentication with MFA support.
-   Role-based authorization.
-   Tenant isolation and RLS.
-   Encryption in transit and at rest.
-   Secrets Manager for credentials.
-   Signed, short-lived upload/download URLs.
-   File type/size validation and malware scanning.
-   SSRF protection for website crawling.
-   Prompt-injection defenses for retrieved content.
-   Tool allowlists and server-side authorization.
-   Webhook signature verification and replay protection.
-   Audit logs for approvals, configuration changes and external
    actions.
-   Configurable call recording; default to data minimization.
-   Retention and deletion controls for transcripts, recordings and
    uploaded files.
-   PII redaction where appropriate.
-   Backup and restore testing.

### Compliance workstream

Before production use in Israel, obtain legal review of: - Israeli
Privacy Protection Law and applicable regulations/amendments. - Database
registration/notification or other applicable obligations. -
Cross-border transfers and processor/subprocessor agreements. - Call
recording and disclosure requirements. - Customer notice and consent
requirements. - Data subject access/deletion procedures. -
Special-category data, particularly health information. -
Sector-specific requirements for clinics, legal firms and financial
businesses.

Do not claim regulatory compliance solely because a cloud provider
offers encryption or a DPA.

------------------------------------------------------------------------

## 11. Testing and quality strategy

### 11.1 Conventional software tests

-   Unit tests for business rules, permissions and state transitions.
-   Integration tests against real PostgreSQL.
-   API contract tests.
-   Tenant-isolation tests.
-   Webhook replay/idempotency tests.
-   Workflow retry and recovery tests.
-   End-to-end tests for owner setup and approval.
-   Load tests for API, ingestion and concurrent calls.

### 11.2 AI evaluation

Create a versioned evaluation dataset before tuning prompts.

Measure: - Extraction precision/recall for services, prices, hours and
policies. - Correct source attribution. - Conflict detection. - Question
relevance and unnecessary-question rate. - Retrieval groundedness. -
Hallucinated answer rate. - Correct abstention and escalation. - Tool
selection accuracy. - Tool argument validity. - Workflow completion
success. - Hebrew language quality and code-switching. - Cost and
latency.

### 11.3 Voice evaluation corpus

Record consented, representative test calls covering: - Israeli Hebrew,
different speaking styles and accents. - Male/female grammatical
agreement. - Business and personal names. - Street addresses, phone
numbers, dates and prices. - English product names embedded in Hebrew. -
Background noise and poor mobile audio. - Interruptions and barge-in. -
Long pauses and callers changing their mind. - Multiple intents in one
call. - Frustrated callers. - Requests outside business policy.

Run provider comparisons on the same corpus and use human review for
naturalness and task success.

### 11.4 Release gates

Do not activate a receptionist unless: - Required business facts are
approved. - Critical policies and escalation paths are configured. -
Required integrations pass health checks. - Mandatory simulations
pass. - Owner explicitly approves publication. - Rollback to the
previous published configuration is available.

------------------------------------------------------------------------

## 12. Delivery roadmap

A suggested sequence for a small focused team. Calendar estimates are
planning assumptions, not commitments; voice/telephony procurement and
integration can change them.

  -----------------------------------------------------------------------
  Phase                   Scope                   Exit deliverable
  ----------------------- ----------------------- -----------------------
  0\. Technical           Hebrew speech           Provider choices
  validation              benchmark,              validated with evidence
                          telephony/SIP proof,    
                          calendar API spike,     
                          architecture ADRs       

  1\. Platform foundation Identity, business      Owner can create and
                          workspaces, tenant      manage a business
                          roles, database,        
                          dashboard               

  2\. Setup agent         Conversation,           Agent interviews owner
                          onboarding state        and creates structured
                          machine, extraction     profile
                          proposals, review UI    

  3\. Knowledge ingestion Website and file        Approved Business Brain
                          ingestion, provenance,  
                          conflict review,        
                          retrieval               

  4\. Configuration       Preferences, workflow   Deployable receptionist
                          templates, integration  configuration
                          connection, versioning  

  5\. Simulation          Text simulator,         Owner can test before
                          scenario tests, quality activation
                          gates                   

  6\. Voice MVP           LiveKit runtime, phone  Real inbound call
                          route, Hebrew STT/TTS,  completes a workflow
                          booking, handoff        

  7\. Pilot hardening     Monitoring, retention,  Controlled pilot with
                          reliability, owner      real businesses
                          feedback, improvement   
                          queue                   
  -----------------------------------------------------------------------

### Phase 0 is mandatory

Before committing to a voice stack, build a small benchmark: - 30--50
consented Hebrew utterances initially, then expand to a larger corpus. -
Include names, dates, addresses, prices and mixed Hebrew/English. - Test
two STT candidates and at least two TTS candidates. - Place real calls
through the intended Israeli telephony route. - Measure end-to-end
latency and interruption handling. - Verify number provisioning, SIP
routing, caller ID, transfers and recording behavior.

The platform should not assume that a provider's generic Hebrew support
guarantees acceptable Israeli phone-call quality.

------------------------------------------------------------------------

## 13. MVP acceptance criteria and metrics

### Product acceptance

-   A non-technical owner can create a business workspace.
-   Owner can complete a basic onboarding flow without developer
    intervention.
-   Website and document ingestion create reviewable facts.
-   Every approved fact has provenance.
-   Conflicts are surfaced.
-   Owner can configure behavior and approve policies.
-   At least one real workflow works end-to-end.
-   Receptionist handles Hebrew inbound calls.
-   Unsupported requests safely escalate.
-   Call actions are auditable.
-   Published configuration is versioned and reversible.
-   Tenant isolation tests pass.

### Proposed pilot targets

These are targets to validate, not guaranteed outcomes:

  Metric                                                                       Initial target
  ------------------------------------------ ------------------------------------------------
  Simple business setup                                                      Under 30 minutes
  Required profile completeness                                                  At least 95%
  Critical facts with provenance                                                         100%
  Mandatory simulation pass rate                                                 At least 90%
  Booking success                              At least 98% of valid, available test bookings
  Unauthorized actions                                                                      0
  Cross-tenant data leaks                                                                   0
  Critical tool actions with audit records                                               100%

Also track: - Time to first successful setup. - Owner correction rate. -
Number of questions required to complete setup. - Percentage of
extracted facts approved without edits. - Calls resolved without human
intervention. - Successful task completion per call. - Escalation rate
and reason. - Cost per completed task. - Latency from caller finishing a
turn to agent response.

------------------------------------------------------------------------

## 14. Suggested repository layout

Use a monorepo initially to keep contracts and shared schemas aligned.

``` text
ai-business-os/
├── apps/
│   ├── web/                    # Next.js application
│   ├── api/                    # FastAPI application
│   ├── workers/                # Temporal worker processes
│   └── voice-agent/            # LiveKit Agents runtime
│
├── packages/
│   ├── api-contracts/          # OpenAPI/TypeScript generated contracts
│   ├── domain-schemas/         # Shared JSON schemas and definitions
│   ├── ui/                     # Shared frontend components
│   └── eval-datasets/          # Versioned AI test cases
│
├── infrastructure/
│   ├── terraform/
│   ├── environments/
│   └── observability/
│
├── docs/
│   ├── product/
│   ├── architecture/
│   ├── decisions/              # Architecture Decision Records
│   ├── security/
│   └── runbooks/
│
└── tests/
    ├── e2e/
    ├── integration/
    ├── tenant-isolation/
    └── load/
```

Keep the voice runtime separately deployable even though it lives in the
monorepo. It has different latency, scaling and operational requirements
from the web API.

------------------------------------------------------------------------

## 15. Initial architecture decision records

Create an ADR for each decision before implementation.

  ADR       Decision to record
  --------- ---------------------------------------------------------
  ADR-001   Modular monolith plus separate worker and voice runtime
  ADR-002   PostgreSQL as canonical business data store
  ADR-003   pgvector before a dedicated vector database
  ADR-004   Temporal for durable business workflows
  ADR-005   LangGraph only for bounded AI reasoning flows
  ADR-006   LiveKit Agents for realtime voice runtime
  ADR-007   Provider adapters for LLM, STT, TTS and telephony
  ADR-008   Draft/approved/published configuration lifecycle
  ADR-009   Tenant isolation and PostgreSQL RLS
  ADR-010   Hebrew voice benchmark and provider selection gate

------------------------------------------------------------------------

## 16. Main risks and mitigations

  -----------------------------------------------------------------------
  Risk                                Mitigation
  ----------------------------------- -----------------------------------
  Setup agent gathers inaccurate      Provenance, validation and owner
  facts                               approval

  Product becomes too broad           Generic core, narrow workflow
                                      templates and pilot scope

  Hebrew voice quality is weak        Benchmark before vendor commitment;
                                      maintain provider adapters

  Latency makes calls feel unnatural  Realtime voice runtime, streaming,
                                      turn detection and latency budgets

  Calendar actions fail or duplicate  Idempotency, live validation and
                                      external confirmation

  Prompt injection through            Treat content as data, isolate
  websites/files                      tools and validate outputs

  Long onboarding jobs fail           Temporal durable workflows and
                                      resumable state

  Business configuration becomes      Immutable snapshots, schema
  inconsistent                        validation and rollback

  Sensitive data is retained          Data minimization, retention
  unnecessarily                       controls and deletion workflows

  Costs grow unpredictably            Per-task cost telemetry, budgets
                                      and model routing
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 17. First 10 engineering tasks

These tasks should be the initial implementation backlog, in order:

1.  Create the monorepo, CI pipeline, code quality gates and local
    development environment.
2.  Write ADRs for architecture, tenant isolation, workflow
    orchestration and voice provider evaluation.
3.  Define the canonical Business Brain schema and migration strategy.
4.  Implement identity, business workspace and membership authorization.
5.  Implement onboarding session persistence and state machine.
6.  Build the hybrid setup workspace UI with chat, progress and review
    panels.
7.  Implement structured extraction from owner messages using
    schema-constrained model output.
8.  Implement fact provenance, proposal/approval lifecycle and audit
    events.
9.  Add website and PDF/DOCX ingestion with SSRF and file security
    controls.
10. Build the first end-to-end demonstration: owner interview → source
    ingestion → approved Business Brain → generated receptionist
    configuration.

Do not start with the phone agent. First prove that the platform can
reliably understand and configure a business.

------------------------------------------------------------------------

## 18. Definition of the first successful demo

The first meaningful demo should use one realistic business, such as a
small clinic or salon, but the underlying schema should remain generic.

A successful demo:

1.  Owner creates a business.
2.  Setup agent interviews the owner.
3.  Owner supplies a website.
4.  System extracts services, prices and opening hours.
5.  Owner uploads a price list.
6.  System detects conflicts and requests clarification.
7.  Owner reviews and approves the resulting facts.
8.  Agent discovers communication preferences.
9.  System generates a proposed receptionist configuration.
10. Owner reviews the configuration and runs simulated customer
    conversations.

At the end, the application should show a complete, inspectable Business
Brain and a validated draft receptionist configuration.

This proves the distinctive product layer before the team invests
heavily in realtime telephony.

------------------------------------------------------------------------

## 19. Official technical references

These references are starting points for implementation and provider
validation. Re-check product capabilities, pricing, regional
availability and terms before committing.

### AI and structured outputs

-   [OpenAI Responses
    API](https://developers.openai.com/api/docs/guides/migrate-to-responses)
-   [OpenAI Structured
    Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

### Voice and speech

-   [LiveKit Agents](https://docs.livekit.io/agents/)
-   [LiveKit telephony](https://docs.livekit.io/agents/telephony/)
-   [Deepgram Hebrew
    speech-to-text](https://deepgram.com/product/speech-to-text/hebrew)
-   [Azure Speech language
    support](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support)
-   [Google Cloud Text-to-Speech
    voices](https://cloud.google.com/text-to-speech/docs/list-voices-and-types)

### Durable workflows and data

-   [Temporal documentation](https://docs.temporal.io/)
-   [PostgreSQL documentation](https://www.postgresql.org/docs/)
-   [pgvector](https://github.com/pgvector/pgvector)
-   [Amazon RDS for
    PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_PostgreSQL.html)
-   [Amazon
    ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/Welcome.html)

### Frontend and observability

-   [Next.js documentation](https://nextjs.org/docs)
-   [FastAPI documentation](https://fastapi.tiangolo.com/)
-   [LangGraph
    documentation](https://docs.langchain.com/oss/python/langgraph/overview)
-   [OpenTelemetry](https://opentelemetry.io/docs/)
-   [Langfuse](https://langfuse.com/docs)

------------------------------------------------------------------------

## 20. Final recommendation

Build the product in this order:

**Business Setup Agent → Business Brain → Configuration and Simulation →
AI Receptionist.**

Use a modular architecture with Next.js, FastAPI, PostgreSQL, Temporal,
LangGraph for bounded agent workflows and LiveKit Agents for realtime
voice. Use managed cloud services rather than operating Kubernetes or a
large microservice estate.

The most important investment is not the choice of LLM. It is the data
model, provenance, approval lifecycle, workflow execution controls and
evaluation system that make the AI trustworthy.

The first product milestone is a business owner reaching a complete,
approved Business Brain and a tested receptionist configuration without
needing technical assistance.
