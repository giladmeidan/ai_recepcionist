-- T353 step 1 (ADR-046, ADR-020): a customer moves or cancels an appointment the receptionist
-- booked (the owner's "yes" of 2026-12-31). No table, column or policy is changed or removed.
-- ONE GRANT IS NARROWED: `authenticated` held INSERT on the whole table, which would have covered
-- the two new columns; it now holds INSERT on the columns the table had before, one by one.
--
-- 1. `by_receptionist` is true for a row the worker's job role inserted, by the column's default:
--    no one is granted it for INSERT or for UPDATE, so no member and no code on either login can
--    say it. A row made before this file is false, the desk's (the default is evaluated once
--    here, as `postgres`). `customer_change` is likewise no one's to INSERT.
-- 2. `customer_change` says that the customer moved or cancelled it, for the desk to see. A change
--    at the desk clears it, so members may update it.
-- 3. The job role `aibos_job` UPDATES an appointment's person, times, status, `customer_change` and
--    `updated_at`: only of its own job's business, only one the receptionist booked that is still
--    `booked` and ahead by the database's clock, and only to (`booked`, `moved`) or (`cancelled`,
--    `cancelled`), still ahead. No DELETE.
-- 4. THE DATABASE DOES NOT HOLD that the appointment is this contact's, the salon's time limit, or
--    the free-time rules: code does (`modules/diary/customer.py` and the tools).
-- RESIDUAL (ADR-020 decision 6, ADR-044): tampered code on the worker's login could move or cancel
-- any business's future appointments that the receptionist booked. A move may give it to any of
-- that business's staff, at any later time, with a length of up to 24 hours. The database forces
-- no audit row for it. "Past" is judged by the time the transaction started. Never the desk's,
-- never past ones, never a customer's details, nothing deleted. The API login cannot.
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

-- A table-level INSERT covers columns added later: replaced by the columns of before, so that
-- neither new one can be said in an insert.
revoke insert on public.diary_appointments from authenticated;
grant insert (id, business_id, staff_id, service_id, service_name, starts_at, ends_at,
  customer_name, phone, status, request_key, created_at, updated_at, answers)
  on public.diary_appointments to authenticated;

grant update (staff_id, starts_at, ends_at, status, customer_change, updated_at)
  on public.diary_appointments to aibos_job;
grant update (customer_change) on public.diary_appointments to authenticated;

comment on column public.diary_appointments.by_receptionist is
  'True when the receptionist booked it (the job role''s insert, T353): only such a one can a customer move or cancel.';
comment on column public.diary_appointments.customer_change is
  'The customer''s own change of this appointment, moved or cancelled (T353); null after a change at the desk.';
