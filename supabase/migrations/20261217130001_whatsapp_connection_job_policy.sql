-- T318 step 2: what the job role (aibos_job) may do with a WhatsApp connection's sealed token: read
-- it, so the worker's send opens it under the business's job principal, in memory, for one send
-- (ADR-033 decision 6, ADR-031 decision 1). SELECT only: the worker never writes or deletes a
-- token, and does not mark a dead one (the owner's "בדיקת חיבור" does; a write grant on
-- `channel_connections` waits for T043). A file of its own, as T303's `..._integrations_job_policy.sql`:
-- it names the job role and its helper, so the tests that build a database without the job role's
-- files (tests/integration/test_job_role.py) leave it out.
--
-- The grant is the owner's Q1 of 2026-12-17 (the brief's approval), accepted under ADR-018/020's
-- residual until T043, as T303's Q4 was for the calendar: code on an `aibos_api` connection can
-- switch to the job role and read the token of any business. The policy is the one shape of
-- ADR-020 decision 2.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy channel_credentials_select_job on public.channel_credentials
  for select to aibos_job
  using (business_id = (select private.job_business_id()));

grant select on public.channel_credentials to aibos_job;
