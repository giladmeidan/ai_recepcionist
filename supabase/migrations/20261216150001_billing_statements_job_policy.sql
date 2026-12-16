-- T455 step 1: what the job role (aibos_job) may do for the period close and the operator's
-- adjustments. A file of its own, as T452's and T453's: it names the job role and its helper, so
-- the tests that build a database without the job role's files
-- (tests/integration/test_job_role.py) leave it out.
--
-- The grants (the owner's go of 2026-12-16, recorded in the T455 brief and ADR-040; ADR-018/020's
-- residual until T043):
--   - `usage_events`: SELECT (the close sums a period's ledger and the reconciliation reads
--     which sources it holds). T453 gave the job INSERT only; this is the read. Still no UPDATE
--     and no DELETE for anyone.
--   - `billing_adjustments`, `billing_statements`, `billing_statement_lines`: SELECT, and INSERT
--     of named columns only (an id and a timestamp are the defaults', and a statement's
--     `period_*`, totals and fingerprint are what the close computed). No UPDATE and no DELETE
--     on any of the three: they are append-only, and an adjustment is consumed by being listed
--     in a statement, not by a change.
--   - `billing_subscriptions`: UPDATE of `next_close_at` besides T452's three columns. Nothing
--     else of a subscription moves.
--   Every policy is the one shape of ADR-020 decision 2 (`business_id = (select
--   private.job_business_id())`), so a job writes only its own business's rows: an insert for
--   another business is refused by the policy, and the self-check pins both.
-- RESIDUAL until T043 (ADR-040, ADR-038 note of 2026-12-16): code on an `aibos_api` connection can
-- switch to the job role and write a statement or an adjustment for any business; the end check
-- does not catch a handler that tampers and restores. What it cannot do is change or remove a
-- row. An owner's action never opens a job scope in the request.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy usage_events_select_job on public.usage_events
  for select to aibos_job
  using (business_id = (select private.job_business_id()));

create policy billing_adjustments_select_job on public.billing_adjustments
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_adjustments_insert_job on public.billing_adjustments
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

create policy billing_statements_select_job on public.billing_statements
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_statements_insert_job on public.billing_statements
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

create policy billing_statement_lines_select_job on public.billing_statement_lines
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_statement_lines_insert_job on public.billing_statement_lines
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant select on public.usage_events to aibos_job;
grant select on public.billing_adjustments, public.billing_statements,
  public.billing_statement_lines to aibos_job;
grant insert (business_id, kind, amount_minor, currency, basis_points, reason, source)
  on public.billing_adjustments to aibos_job;
grant insert (business_id, subscription_id, period_number, period_first_day,
    period_end_day, period_days, period_start, period_end, catalog_version, currency,
    net_minor, vat_minor, gross_minor, vat_basis_points, carry_forward_minor,
    limits_exceeded, usage, trial_usage, trial_end_day, adjustment_ids, fingerprint)
  on public.billing_statements to aibos_job;
grant insert (business_id, statement_id, position, kind, price_id, metric, quantity,
    amount_minor, currency, reason)
  on public.billing_statement_lines to aibos_job;
grant update (next_close_at) on public.billing_subscriptions to aibos_job;
