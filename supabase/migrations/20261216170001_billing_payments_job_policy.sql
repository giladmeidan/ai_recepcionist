-- T457 step 1: what the job role (aibos_job) may do to collect a closed statement. A file of its
-- own, as T455's `..._billing_statements_job_policy.sql`: it names the job role and its helper, so
-- the tests that build a database without the job role's files
-- (tests/integration/test_job_role.py) leave it out.
--
-- The grants (the owner's go of 2026-12-16, recorded in the T457 brief and ADR-041; ADR-018/020's
-- residual until T043), exactly:
--   - `billing_accounts`: SELECT (the buyer's details for the tax document). Nothing else: the
--     owner's details are the owner's to write.
--   - `billing_payment_methods`: SELECT; INSERT of nine named columns (the id is named because the
--     sealing binds to it before the row is written); UPDATE of `status` and `replaced_at` only,
--     of an `active` row only, and only to `replaced` (a card is replaced, never revived).
--   - `billing_charges`: SELECT; INSERT of ten named columns, and only a row that is `pending` or
--     `failed`; UPDATE of nine named columns, and only of a `pending` or `unknown` row: a settled
--     charge (`succeeded`, `failed`) is final, in the database. No DELETE.
--   - `billing_subscriptions`: UPDATE of `next_collect_at` besides T452's and T455's columns.
--   Every policy is the one shape of ADR-020 decision 2 (`business_id = (select
--   private.job_business_id())`), narrowed where said above (pinned in the tenant-isolation
--   self-check's JOB_NARROWED), so a job writes only its own business's rows.
-- RESIDUAL until T043 (ADR-041, ADR-038 note of 2026-12-16): code on an `aibos_api` connection can
-- switch to the job role and write a card or a charge row for any business; the end check does not
-- catch a handler that tampers and restores. What it cannot do: change a settled charge, revive a
-- replaced card, or delete anything. It cannot call the provider either: the token is sealed under
-- a key only the processes hold.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy billing_accounts_select_job on public.billing_accounts
  for select to aibos_job
  using (business_id = (select private.job_business_id()));

create policy billing_payment_methods_select_job on public.billing_payment_methods
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_payment_methods_insert_job on public.billing_payment_methods
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()) and status = 'active');
create policy billing_payment_methods_update_job on public.billing_payment_methods
  for update to aibos_job
  using (business_id = (select private.job_business_id()) and status = 'active')
  with check (business_id = (select private.job_business_id()) and status = 'replaced');

create policy billing_charges_select_job on public.billing_charges
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_charges_insert_job on public.billing_charges
  for insert to aibos_job
  with check (
    business_id = (select private.job_business_id()) and status in ('pending', 'failed'));
create policy billing_charges_update_job on public.billing_charges
  for update to aibos_job
  using (
    business_id = (select private.job_business_id()) and status in ('pending', 'unknown'))
  with check (business_id = (select private.job_business_id()));

grant select on public.billing_accounts to aibos_job;
grant select on public.billing_payment_methods, public.billing_charges to aibos_job;
grant insert (id, business_id, provider, key_id, nonce, ciphertext, last_four,
    expiry_month, expiry_year)
  on public.billing_payment_methods to aibos_job;
grant update (status, replaced_at) on public.billing_payment_methods to aibos_job;
grant insert (business_id, statement_id, attempt, idempotency_key, payment_method_id,
    amount_minor, currency, status, reason, retry_at)
  on public.billing_charges to aibos_job;
grant update (status, reason, provider_reference, document_number, allocation_number,
    retry_at, lookups, next_lookup_at, settled_at)
  on public.billing_charges to aibos_job;
grant update (next_collect_at) on public.billing_subscriptions to aibos_job;
