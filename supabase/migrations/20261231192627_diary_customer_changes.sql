-- T353 step 1 (ADR-046, ADR-020): a customer moves or cancels an appointment the receptionist
-- booked (the owner's "yes" of 2026-12-31). Additive: no table, column, policy or grant is changed
-- or removed.
--
-- 1. `by_receptionist` is true for a row the worker's job role inserted, by the column's default:
--    no one is granted it for UPDATE and the job not for INSERT. A row made before this file is
--    false, the desk's (the default is evaluated once here, as `postgres`).
-- 2. `customer_change` says that the customer moved or cancelled it, for the desk to see. A change
--    at the desk clears it, so members may update it.
-- 3. The job role `aibos_job` UPDATES an appointment's person, times, status, `customer_change` and
--    `updated_at`: only of its own job's business, only one the receptionist booked that is still
--    `booked` and ahead by the database's clock, and only to (`booked`, `moved`) or (`cancelled`,
--    `cancelled`), still ahead. No DELETE.
-- 4. THE DATABASE DOES NOT HOLD that the appointment is this contact's, the salon's time limit, or
--    the free-time rules: code does (`modules/diary/customer.py` and the tools).
-- RESIDUAL (ADR-020 decision 6, ADR-044): tampered code on the worker's login could move or cancel
-- any business's future appointments that the receptionist booked. Never the desk's, never past
-- ones, never a customer's details, nothing deleted. The API login cannot.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

alter table public.diary_appointments
  add column by_receptionist boolean not null default (current_user = 'aibos_job'),
  add column customer_change text
    constraint diary_appointments_customer_change_check check (
      customer_change in ('moved', 'cancelled'));

create policy diary_appointments_update_job on public.diary_appointments
  for update to aibos_job
  using (
    business_id = (select private.job_business_id())
    and by_receptionist
    and status = 'booked'
    and starts_at > now()
  )
  with check (
    business_id = (select private.job_business_id())
    and by_receptionist
    and starts_at > now()
    and (
      (status = 'booked' and customer_change = 'moved')
      or (status = 'cancelled' and customer_change = 'cancelled')
    )
  );

grant update (staff_id, starts_at, ends_at, status, customer_change, updated_at)
  on public.diary_appointments to aibos_job;
grant update (customer_change) on public.diary_appointments to authenticated;

comment on column public.diary_appointments.by_receptionist is
  'True when the receptionist booked it (the job role''s insert, T353): only such a one can a customer move or cancel.';
comment on column public.diary_appointments.customer_change is
  'The customer''s own change of this appointment, moved or cancelled (T353); null after a change at the desk.';
