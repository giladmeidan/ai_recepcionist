-- T303 step 2: what the job role (aibos_job) may do with a business's calendar connection, for the
-- worker's WhatsApp turn (T315) to book in Google: read the connection and its sealed token, mark
-- the connection `needs_reconnect` when Google says `invalid_grant` (ADR-034 decision 9), and take
-- and settle a booking claim. A file of its own, as T301's `..._configuration_job_policy.sql`: it
-- names the job role and its helper, so the tests that build a database without the job role's
-- files (tests/integration/test_job_role.py) leave it out.
--
-- The grants (the owner's Q4 of 2026-12-11 accepts them under ADR-018/020's residual until T043):
--   - `integrations`: SELECT; UPDATE of `status` and `updated_at` only (column grants), so a job
--     can mark a connection `needs_reconnect` and nothing else of it (the last check is the
--     owner's "בדיקת חיבור", never the worker's).
--   - `integration_credentials`: SELECT only (the worker opens the refresh token; it never
--     writes or deletes one).
--   - `booking_claims`: SELECT; INSERT of `business_id`, `booking_key`, `starts_at` and
--     `ends_at` only (the lease from its default); UPDATE of `outcome`, `settled_at` and
--     `lease_ends_at` only (settle a claim; never DELETE).
--   - `integration_connect_attempts`: nothing (connecting is a person's act in the web app).
-- Every policy is the one shape of ADR-020 decision 2. Residual until T043: code on an `aibos_api`
-- connection can switch to the job role and do these things for any business.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy integrations_select_job on public.integrations
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy integrations_update_job on public.integrations
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));
create policy integration_credentials_select_job on public.integration_credentials
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy booking_claims_select_job on public.booking_claims
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy booking_claims_insert_job on public.booking_claims
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy booking_claims_update_job on public.booking_claims
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));

grant select on public.integrations, public.integration_credentials, public.booking_claims
  to aibos_job;
grant update (status, updated_at) on public.integrations to aibos_job;
grant insert (business_id, booking_key, starts_at, ends_at) on public.booking_claims
  to aibos_job;
grant update (outcome, settled_at, lease_ends_at) on public.booking_claims to aibos_job;
