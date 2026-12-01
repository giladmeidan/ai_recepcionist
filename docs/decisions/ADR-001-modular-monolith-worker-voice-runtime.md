# ADR-001: Modular monolith with a separate job worker and a separate voice runtime

## Status

Accepted, 27 November 2026; the voice runtime's timing ("M3 only") superseded by ADR-021 (voice is M4)

## Context

The product has distinct domains (identity, Business Brain, ingestion, receptionist, integrations,
simulation), but it is built by one owner directing AI coding agents and has no production load.
Microservices would add networking, deployment, tracing and cross-service consistency work that
nobody is available to operate. Three workloads do differ in kind:

- Request/response API traffic.
- Long-running or retryable background work (crawling, extraction, simulation runs).
- Realtime voice sessions (M3), with strict latency needs and a different runtime (LiveKit Agents).

Agents also need boundaries they can respect (`docs/product/plan_review_v1.0.md`, "What v1.0 gets right").

## Decision

Deploy at most four process types from one monorepo:
1. `apps/web`: Next.js application.
2. `apps/api`: one FastAPI application organised into 12 modules (identity, brain, proposals,
   sources, onboarding, snapshots, receptionist, tools, integrations, simulation, audit, llm).
3. `apps/workers`: the job-queue worker (ADR-006). It runs jobs by calling API module services as a
   library; it does not re-implement business logic.
4. `apps/voice-agent`: the LiveKit Agents runtime, M3 only. It calls the API; it has no database access.

Modules talk through service interfaces, never through another module's tables or internals.
The rule is enforced in CI by an import-boundary check, not by convention alone.
No other deployable is added without a new ADR.

## Consequences

Good:

- One deploy unit for the API: simple to run locally and for agents to verify.
- Cross-module changes are ordinary database transactions (approve proposal plus audit event).
- Explicit boundaries let a module be extracted later without a rewrite.
- The voice runtime scales and releases independently of the API.

Bad:

- Discipline depends on the CI boundary check; if it is weak, the monolith tangles.
- A slow or crashing module can affect the whole API process.
- The worker shares API code, so API and worker releases are coupled.
- Service interfaces add boilerplate compared with direct table access.

## Alternatives considered

- **Microservices per domain.** Operational overhead with no scaling or team-ownership reason.
- **Single process including workers and voice.** Voice latency and lifecycle differ too much;
  background jobs would compete with request handling.
- **Serverless functions.** Poor fit for long jobs and a Postgres-centred transactional model.

## Revisit when

A module shows a measured need for independent scaling or isolation (for example extraction
saturating the API process in load tests), or a second team needs to own a module.
