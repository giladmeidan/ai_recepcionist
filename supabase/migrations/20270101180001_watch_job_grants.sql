-- T381 (the owner's yes of 2027-01-01; ADR-051): the worker may mark its own business's
-- connection as refused. When Meta refuses the token on a send, the worker makes the same
-- free read as "בדיקת חיבור" and writes what it said, so the card says so with no press
-- (`integrations` has had the same right since T303).
--
-- The one shape of ADR-020 decision 2, and by column grant the two "last check" columns and
-- `updated_at` only: the status, the provider, the account id and the business never move
-- from a job. No INSERT, no DELETE, nothing on the sealed token. A file of its own, as the
-- other job policies: it names the job role and its helper.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy channel_connections_update_job on public.channel_connections
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));

grant update (last_checked_at, last_check_code, updated_at)
  on public.channel_connections to aibos_job;
