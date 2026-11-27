---
paths:
  - "supabase/**"
---
# Database rules

Follow the `db-migration` skill for every change here.

- Every table holding a business's data has `business_id`, RLS enabled, membership-based
  policies for all four operations, and a test in `tests/tenant-isolation`.
- Merged migrations are never edited. Fix forward with a new migration.
- Typed tables are the source of truth for the Business Brain. `proposals` hold suggested
  changes; `knowledge_facts` is only for facts that fit no typed table (ADR-004).
- `snapshots` rows are immutable. Publishing and rollback move a pointer.
- `audit_events` is append-only: no update or delete policy.
- No business rules in triggers or database functions beyond integrity constraints.
- No grants to `anon` or `public` on tenant tables.
- One migration-writing task at a time across the whole project.
