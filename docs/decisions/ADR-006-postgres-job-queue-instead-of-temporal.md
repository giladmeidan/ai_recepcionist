# ADR-006: Postgres-backed job queue instead of Temporal

## Status

Superseded by ADR-016, 28 November 2026

## Context

v1.0 chose Temporal Cloud for durable workflows: onboarding, ingestion, simulation, post-call
processing. Through M2 the actual needs are smaller: crawl a site, extract text, run extraction
calls, run a batch of simulation scenarios, retry on failure. None needs multi-day timers or
cross-process signals, and Temporal Cloud is a paid service that the owner has deferred
(review fix 3). Onboarding progress is state the owner sees in the UI, so it belongs in the database.

## Decision

- Background work runs on a Postgres-backed job queue in the same database, behind `JobQueuePort`.
  Application code enqueues and handles jobs only through the port.
- Procrastinate is the default candidate adapter; this is confirmed (or replaced) by a Phase 0
  spike that checks it works with psycopg 3, async code and the RLS context from ADR-003.
- `apps/workers` hosts the worker process. Jobs carry a `business_id` and run with a
  business-scoped auth context.
- Jobs are idempotent and safe to retry. Anything a user waits on records its progress in a
  database row (for example a `status` column and a progress record), not in queue internals.
- Onboarding state is a column on `onboarding_sessions` with transitions validated by application
  code. The model may recommend the next step but cannot advance it.
- No Redis and no separate broker.

## Consequences

Good:

- No extra service to run; jobs and business data share one transaction boundary.
- A job can be enqueued in the same transaction as the change that requires it, so neither is lost.
- Easy to test with a synchronous fake behind the port.

Bad:

- Retry, backoff, scheduling and dead-job handling are weaker than a workflow engine; some must
  be written by us.
- Long multi-step flows are hand-built as chains of idempotent jobs with explicit state.
- The queue adds load to the primary database.
- If the Procrastinate candidate fails the spike, another library or a small custom queue is needed.

## Alternatives considered

- **Temporal Cloud.** Strong durability but paid, heavy, and more than the M0-M2 flows need.
- **Self-hosted Temporal.** Free to license but a real operational burden for one owner.
- **Redis-based queue.** Adds a second stateful service and loses transactional enqueue.
- **FastAPI background tasks.** Not durable across restarts.

## Revisit when

A workflow needs multi-day timers, external signals or compensating steps (sagas) that are
awkward to express as database state plus jobs, or measured queue load interferes with request latency.
