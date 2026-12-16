-- T452 step 1: what the job role (aibos_job) may do with a business's subscription, for the
-- billing service (`billing/subscriptions.py`: start a trial, move the status) and, later, the
-- period close (B5). A file of its own, as T303's `..._integrations_job_policy.sql`: it names the
-- job role and its helper, so the tests that build a database without the job role's files
-- (tests/integration/test_job_role.py) leave it out.
--
-- The grants (the brief carries the owner's go of 2026-12-16; ADR-018/020's residual until T043):
--   - `billing_subscriptions`: SELECT; INSERT of six named columns only (`business_id`, `status`,
--     `cycle`, `anchor_date`, `catalog_version`, `trial_ends_at`; the id and the timestamps are the
--     defaults'), and only a row that is `trialing` (the policy's check: the trial path is the only
--     insert, and no job can start a subscription as `active` or `canceled`); UPDATE of `status`,
--     `canceled_at` and `updated_at` only (column grants), and only of a row that is not yet
--     `canceled` (the policy's USING: `canceled` is final, as the edge table says in code). The
--     cycle, the anchor, the catalog version and the trial's end never move once written.
--   - `billing_subscription_items`: SELECT; INSERT of five named columns only (`business_id`,
--     `subscription_id`, `price_id`, `quantity`, `active_from`); UPDATE of `active_to` and
--     `updated_at` only (closing an item); never DELETE.
--   - `billing_accounts`: nothing (the owner's details are the owner's to write).
-- The state machine's edges stay in code (`billing/subscriptions.py`, no business rule in a trigger,
-- and the self-check forbids a trigger on a tenant table [T6]); the policies above are the floor
-- under it, so a job that skips the code still cannot reopen a canceled subscription or insert one
-- in another state.
-- The job writes the audit event of each change with the grant it already holds (T206). Every
-- policy is the one shape of ADR-020 decision 2, except the two narrowed above (pinned in the
-- tenant-isolation self-check's JOB_NARROWED). RESIDUAL until T043 (ADR-038, note of 2026-12-16):
-- code on an `aibos_api` connection can switch to the job role and write a subscription for any
-- business, and the end check does not catch a handler that tampers and restores. So a later
-- action of an OWNER on a subscription (cancel, change the plan) must not run as the job from the
-- request: it checks `require_role` first and then enqueues a job, or goes through a definer
-- function that checks the user's own role. A request handler never opens a job scope itself.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy billing_subscriptions_select_job on public.billing_subscriptions
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_subscriptions_insert_job on public.billing_subscriptions
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()) and status = 'trialing');
create policy billing_subscriptions_update_job on public.billing_subscriptions
  for update to aibos_job
  using (business_id = (select private.job_business_id()) and status <> 'canceled')
  with check (business_id = (select private.job_business_id()));

create policy billing_subscription_items_select_job on public.billing_subscription_items
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy billing_subscription_items_insert_job on public.billing_subscription_items
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy billing_subscription_items_update_job on public.billing_subscription_items
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));

grant select on public.billing_subscriptions, public.billing_subscription_items to aibos_job;
grant insert (business_id, status, cycle, anchor_date, catalog_version, trial_ends_at)
  on public.billing_subscriptions to aibos_job;
grant insert (business_id, subscription_id, price_id, quantity, active_from)
  on public.billing_subscription_items to aibos_job;
grant update (status, canceled_at, updated_at) on public.billing_subscriptions to aibos_job;
grant update (active_to, updated_at) on public.billing_subscription_items to aibos_job;
