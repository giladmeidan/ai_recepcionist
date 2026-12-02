# Architecture Decision Records

Decisions that shape the system, written so a coding agent can follow them without asking.
They implement the accepted review in `docs/product/plan_review_v1.0.md` and the plan in
`docs/product/product_plan.md`. System shape at a glance: `docs/architecture/overview.md`.

Use `TEMPLATE.md` for new ADRs. An accepted ADR's Decision is never edited; supersede it with a new one.

| # | Title | Status | Decision in one line |
|---|---|---|---|
| [001](ADR-001-modular-monolith-worker-voice-runtime.md) | Modular monolith with a separate job worker and a separate voice runtime | Accepted; voice timing superseded by ADR-021 | One FastAPI app of 12 modules with enforced boundaries, plus a worker and (M4) a voice runtime. |
| [002](ADR-002-local-first-supabase-local.md) | Local-first stack on Supabase local; cloud infrastructure deferred to M4 | Accepted | M0-M2 run locally on Supabase local; only LLM usage costs money. |
| [003](ADR-003-tenant-isolation-rls-auth-context.md) | Tenant isolation: `business_id`, Row-Level Security and per-transaction auth context | Superseded by ADR-017 | Every tenant row has `business_id`; RLS applies because the API sets auth context per transaction; no service-role key for user requests. |
| [004](ADR-004-brain-typed-tables-proposals-change-records.md) | Business Brain: typed tables are canonical; proposals are change records | Accepted | Typed tables hold truth; every change is a proposal applied in one transaction with an audit event. |
| [005](ADR-005-immutable-snapshots-conversation-pinning.md) | Immutable snapshots; every conversation pins one snapshot | Accepted | Publish compiles an immutable snapshot; conversations never change snapshot. |
| [006](ADR-006-postgres-job-queue-instead-of-temporal.md) | Postgres-backed job queue instead of Temporal | Superseded by ADR-016 | Jobs run on a Postgres queue behind `JobQueuePort` (Procrastinate candidate). |
| [007](ADR-007-no-agent-framework-plain-typed-functions.md) | No agent framework: plain typed functions over `LLMPort` (LangGraph deferred) | Accepted | AI capabilities are typed Python functions with bounded loops. |
| [008](ADR-008-ports-and-adapters-claude-dev-llm.md) | Ports and adapters for every external provider; Claude as the development LLM | Accepted | Business logic uses ports; Claude is the first LLM adapter; every call is logged. |
| [009](ADR-009-snapshot-in-context-no-semantic-retrieval.md) | Snapshot-in-context instead of semantic retrieval (pgvector deferred) | Accepted | The receptionist loads the pinned snapshot into context; no embeddings. |
| [010](ADR-010-risk-tiered-approval-of-facts.md) | Risk-tiered approval of facts | Accepted | Owner-stated facts are trusted on entry; extracted facts need review. |
| [011](ADR-011-channel-agnostic-conversation-core.md) | Channel-agnostic conversation core; voice is a channel adapter | Accepted; M3 voice line superseded by ADR-021 | The receptionist core lives in the API; voice calls it as a channel. |
| [012](ADR-012-hebrew-first-rtl-i18n.md) | Hebrew-first: RTL and i18n from the first screen | Accepted | Hebrew RTL default, English second, no hard-coded UI strings. |
| [013](ADR-013-llm-testing-replay-and-on-demand-evals.md) | LLM testing: replayed recordings in CI, real-model evals on demand | Accepted | CI replays recorded LLM calls; real-model evals run on demand. |
| [014](ADR-014-booking-scope-google-calendar.md) | Booking scope on Google Calendar: free/busy and create-only | Accepted | One calendar, fixed durations, availability plus create-booking; no cancel or reschedule. |
| [015](ADR-015-voice-provider-gate-at-m3.md) | Voice provider selection gate at M3; free-tier sanity check earlier | Accepted; timing superseded by ADR-021 | Benchmark gate before any voice vendor, now at the start of M4 (Voice). |
| [016](ADR-016-job-queue-procrastinate-dedicated-schema.md) | Job queue on Procrastinate, in its own schema, behind `JobQueuePort` | Accepted; 'Worker role' and 'Open for T019' superseded by ADR-018 | Procrastinate 3.12 in the `procrastinate` schema; enqueue joins the caller's transaction; every job carries a `business_id`. |
| [017](ADR-017-rls-app-role-and-transaction-auth-context.md) | The API's database role and the per-transaction auth context | Accepted; Decision 1's 'one membership' superseded by ADR-018 | The API logs in as `aibos_api` (no bypass); each user transaction starts with one `set_config` that switches to `authenticated` and sets the claims, all transaction-local. |
| [018](ADR-018-queue-role-and-enqueue-function.md) | The queue role, the enqueue function and the job's business setting | Accepted | Only the NOLOGIN `aibos_queue` reads the queue tables (reached by `SET ROLE` after the bypass check); `aibos_api` enqueues through one `SECURITY DEFINER` function that takes the business from a server-set transaction setting, trusted only with this transaction's marker. |
| [019](ADR-019-tenant-membership-policies.md) | Tenant membership policies | Accepted | Membership by plain subquery on `business_members`; one narrow definer function for the `businesses` bootstrap; no UPDATE or DELETE grant yet; `require_role` with explicit allowed roles. |
| [020](ADR-020-job-principal.md) | The job principal | Accepted | A job reads tenant data as the NOLOGIN `aibos_job`, reached per transaction by `set_config('role', ...)`; one policy shape keyed on the job's business and marker; a wrapper session and an end-of-attempt check keep a handler on it; `SET ROLE` residuals recorded. |
| [021](ADR-021-whatsapp-first-channel-model.md) | WhatsApp is the first customer channel; one channel model for WhatsApp and voice | Accepted | MVP customers reach the receptionist on WhatsApp; pilot next, voice after; channel-neutral Brain and snapshot, structured replies, contacts by phone, a `channels` module the core never imports. |
| [022](ADR-022-brain-and-snapshot-tables.md) | The Brain and snapshot tables | Accepted | Brain rows are approved by definition (no status column); keys start with `business_id`; snapshots are immutable by missing privilege; a pointer cannot leave its business; publishes of one business are serialised by an advisory lock. |

ADRs 001 to 015: Accepted, 27 November 2026, except 003 (superseded by ADR-017) and 006 (superseded by ADR-016). ADR-016, ADR-017, ADR-018 and ADR-019: Accepted, 28 November 2026 (ADR-018 partly supersedes ADR-016 and ADR-017, in their Status lines). ADR-020 and ADR-021: Accepted, 1 December 2026 (ADR-021 partly supersedes ADR-001, ADR-011 and ADR-015, in their Status lines; milestone numbers in ADRs 001-020 follow v1.1: M3 = voice, M4 = pilot). ADR-022: Accepted, 2 December 2026 (notes in ADR-004, 005, 009 and 010).
