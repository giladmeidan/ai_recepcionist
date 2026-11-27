# ADR-002: Local-first stack on Supabase local; cloud infrastructure deferred to M4

## Status

Accepted, 27 November 2026

## Context

v1.0 specified AWS RDS, Auth0 or Clerk, S3, Temporal Cloud, Redis, ECS Fargate, Terraform, Secrets
Manager and several observability vendors. None of it is needed to prove the product, and the owner
decided that only LLM API usage may cost money before M3/M4 (review, owner decisions and fix 3).
Coding agents also work best when the whole system runs and can be verified on one laptop.

## Decision

Milestones M0 to M2 run entirely locally:

- Postgres, Auth and Storage come from Supabase local, started with the Supabase CLI in Docker.
- Schema changes are SQL files in `supabase/migrations`. They are the only way the schema changes.
- Object storage is used only through `StoragePort`; the first adapter is Supabase Storage.
- Configuration is one `.env` file at the repo root that is not committed (owner decision, T001);
  `.env.example` is its committed template. There is no secrets service.
- Observability is structured logs plus the `llm_calls` table (ADR-008).
- No Redis, no cloud provider account, no Terraform, no hosted observability or analytics.

The cloud target (hosted Supabase or another managed Postgres plus compute, secrets, monitoring,
backups) is chosen at the start of M4 in a new ADR. Supabase Auth is kept at M4 unless the
requirements then justify moving.

## Consequences

Good:

- Zero infrastructure cost until M3; a fresh clone can reach a working system with a few commands.
- CI can use the same containers as development.
- The Postgres feature set matches what production will use.

Bad:

- The system depends on Docker and the Supabase CLI. Their version drift can break local setup.
- Adopting Supabase Auth and its JWT shape couples identity and RLS (ADR-003) to Supabase conventions.
- Behaviour that depends on the cloud (network latency, managed-service limits, TLS, backups) is
  untested until M4, so M4 carries real migration risk.
- Free local tooling hides production costs; the M4 cost model is still unknown.

## Alternatives considered

- **Cloud-first (v1.0 stack).** Paid and slow to iterate; agents cannot verify it locally.
- **Plain Postgres in Docker plus separate auth and storage.** More assembly work, and nothing
  would be gained over the bundled Supabase services.
- **SQLite for early work.** Does not support RLS, so tenant isolation could not be tested.

## Revisit when

M3 begins (paid voice services arrive), or earlier if a required capability cannot be provided by
Supabase local. Hosting is decided at the start of M4.
