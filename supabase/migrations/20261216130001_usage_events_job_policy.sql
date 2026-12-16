-- T453 step 1: what the job role (aibos_job) may do with the usage ledger. A file of its own, as
-- T452's `..._billing_job_policy.sql`: it names the job role and its helper, so the tests that
-- build a database without the job role's files (tests/integration/test_job_role.py) leave it
-- out.
--
-- The grant (the brief carries the owner's go of 2026-12-16; ADR-018/020's residual until T043):
--   - INSERT of five named columns only (`business_id`, `metric`, `quantity`, `source_kind`,
--     `source_id`; `recorded_at` is the database's clock, so a job cannot backdate a row), and
--     only for the job's own business (the one policy shape of ADR-020 decision 2).
--   - No SELECT: the writer (`billing/usage.py`) is `insert ... on conflict do nothing` and reads
--     the row count, never the row. A job that must read the ledger (the period close, B5) is
--     granted that in its own row.
--   - No UPDATE and no DELETE, here or for any user: the ledger is append-only.
-- RESIDUAL until T043 (ADR-038 note of 2026-12-16): code on an `aibos_api` connection can switch to
-- the job role and insert a usage row for any business, so a salon's allowance could be inflated by
-- tampering code. The end-of-attempt check does not catch a handler that tampers and restores.
-- What it cannot do is change or remove a row, or write another business's row from a request that
-- never switches role.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy usage_events_insert_job on public.usage_events
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant insert (business_id, metric, quantity, source_kind, source_id)
  on public.usage_events to aibos_job;
