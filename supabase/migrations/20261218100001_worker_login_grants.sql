-- T043 / ADR-044: what the worker login (`aibos_worker`, migration `worker_login`) holds
-- itself, and the job role's one remaining read of a sealed token. Nothing here is
-- cluster-wide (the role and its memberships are in `worker_login`, pinned), so this file
-- is applied to every throwaway database as written, with the role names switched to
-- stand-ins when the real roles are not on the cluster yet (mode B).
--
-- 1. THE WORKER'S OWN GRANTS (decision 5). The worker's connections log in as
--    `aibos_worker` and, in a transaction, become the job role (a business's job) or the
--    queue role (the queue); a few lookups run before any business is chosen, as the
--    login itself: the due-businesses list of the period close and of the collection, the
--    webhook's lookup of an account id, and the platform's one spend number. They were
--    executable by `aibos_api` while the API login was the worker's login; they move to the
--    worker. `platform_llm_spend` stays with the API as well (the API's cap check calls it
--    too). The worker holds nothing on any table, any sequence or `procrastinate`: its
--    rights are the two roles' it may become, and these five.
--
--    `aibos_enqueue_v1` stays the API login's (a definer, ADR-018 decision 4): a user route
--    enqueues with no membership of the queue role.
grant usage on schema private to aibos_worker;

grant execute on function private.billing_due_businesses(pg_catalog.int4) to aibos_worker;
revoke execute on function private.billing_due_businesses(pg_catalog.int4) from aibos_api;

grant execute on function private.billing_collect_due(pg_catalog.int4) to aibos_worker;
revoke execute on function private.billing_collect_due(pg_catalog.int4) from aibos_api;

grant execute on function private.channel_connection_for_webhook(
  pg_catalog.text, pg_catalog.text) to aibos_worker;
revoke execute on function private.channel_connection_for_webhook(
  pg_catalog.text, pg_catalog.text) from aibos_api;

grant execute on function private.platform_llm_spend(pg_catalog.int4, pg_catalog.numeric)
  to aibos_worker;

-- 2. THE SEALED TOKEN (decision 7, the owner's answer of 2026-12-18). The job role read
--    every business's `channel_credentials` rows where its transaction named a business
--    (T318). It no longer reads the table: it calls this function, which returns the
--    sealed token of ONE connection of the business in the job's own scope
--    (`private.job_business_id()`, the marker-checked helper) and nothing for any other
--    business. The ciphertext only, as the table holds it (key id, nonce, ciphertext with
--    its tag): the key is the process's, the plaintext never exists in the database.
--
--    SECURITY DEFINER, owner `postgres` (which bypasses Row-Level Security: the table is
--    forced), `search_path = ''`, every name qualified; PUBLIC revoked; EXECUTE for the job
--    role only. A business named in the call that is not the scope's, or no scope at all,
--    answers no row (never an error, never a hint that the row exists).
create function private.job_channel_token(
  p_business_id pg_catalog.uuid,
  p_connection_id pg_catalog.uuid,
  p_purpose pg_catalog.text
)
returns table (
  key_id pg_catalog.text,
  nonce pg_catalog.bytea,
  ciphertext pg_catalog.bytea
)
language sql
stable
security definer
set search_path = ''
as $$
  select k.key_id, k.nonce, k.ciphertext
  from public.channel_credentials k
  where k.business_id = p_business_id
    and k.business_id = (select private.job_business_id())
    and k.connection_id = p_connection_id
    and k.purpose = p_purpose
$$;

revoke all on function private.job_channel_token(
  pg_catalog.uuid, pg_catalog.uuid, pg_catalog.text) from public;
grant execute on function private.job_channel_token(
  pg_catalog.uuid, pg_catalog.uuid, pg_catalog.text) to aibos_job;

drop policy channel_credentials_select_job on public.channel_credentials;
revoke select on public.channel_credentials from aibos_job;

comment on function private.job_channel_token(
  pg_catalog.uuid, pg_catalog.uuid, pg_catalog.text) is
  'The sealed token (key id, nonce, ciphertext) of one connection of the business in the job''s own scope (T043, ADR-044 decision 7); no row for any other business. Executable by the job role only; the job role has no SELECT on channel_credentials.';
comment on table public.channel_credentials is
  'A channel connection''s secret sealed with AES-256-GCM (T318, ADR-033): key id, nonce and ciphertext, bound in code to business, connection and purpose (whatsapp.access_token). Readable only by owner and administrator members; the job role reaches one business''s ciphertext only through private.job_channel_token (T043). Deleted with its connection.';

-- The four lookups said "Executable by aibos_api only" in the comments of the migrations
-- that made them (never edited). Those lines are stale: the three lookups moved to the
-- worker login (decision 5) and the spend number is read by both logins. The catalog
-- comment is what a person reads in psql, so it says what is true now.
comment on function private.channel_connection_for_webhook(pg_catalog.text, pg_catalog.text) is
  'The webhook''s one lookup (T315, ADR-032): the business and connection ids of an active connection, nothing else. Executable by aibos_worker only since T043 (ADR-044 decision 5).';
comment on function private.billing_due_businesses(pg_catalog.int4) is
  'The period close''s one lookup (T455, ADR-040): the ids of businesses whose oldest unclosed period has ended, at most max (1 to 1000). Ids only. Executable by aibos_worker only since T043 (ADR-044 decision 5).';
comment on function private.billing_collect_due(pg_catalog.int4) is
  'The collection''s one lookup (T457, ADR-041): the ids of businesses whose next_collect_at has passed, at most max (1 to 1000). Ids only. Executable by aibos_worker only since T043 (ADR-044 decision 5).';
comment on function private.platform_llm_spend(pg_catalog.int4, pg_catalog.numeric) is
  'The platform''s model spend over a rolling window, one number (T323, ADR-039): the sum of every business''s llm_calls.cost_usd, each business capped at the ceiling passed in. Executable by aibos_api (the gate) and aibos_worker (the turn) only since T043 (ADR-044 decision 5); the cap is compared in code.';
