-- T352 step 1 (ADR-046, ADR-020): what the receptionist needs of our diary: the salon's own
-- questions with the customer's answers on an appointment, and the worker's job role reading the
-- diary and adding appointments. Additive: no table, column, policy or grant is changed or removed.
--
-- 1. `answers` is null, or a JSON array of 1 to 3 objects, each exactly `question` (text) and
--    `answer` (text, or null: not answered), 4,000 characters in all. No user may update it: the
--    column grants of `..._diary.sql` leave it out.
-- 2. The job role `aibos_job` reads the six diary tables and INSERTS appointments through named
--    columns only (the server makes `id`, `status`, `created_at` and `updated_at`), each for the
--    job's own business (the one policy shape of ADR-020 decision 2). No UPDATE and no DELETE: a
--    customer's booking is never moved or cancelled here (the owner's answer of 2026-12-30).
-- RESIDUAL (ADR-020 decision 6, ADR-044): code on the worker's login can switch to the job role
-- and name any business, so tampering code there could add appointments. The API login cannot.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

alter table public.diary_appointments
  add column answers jsonb
  constraint diary_appointments_answers_check check (
    case
      when answers is null then true
      when jsonb_typeof(answers) <> 'array' then false
      else
        jsonb_array_length(answers) between 1 and 3
        and char_length(answers::text) <= 4000
        -- Strict: an element that is no object, or lacks a key, is not counted.
        and jsonb_array_length(jsonb_path_query_array(answers,
          'strict $[*] ? (@.type() == "object" && @.question.type() == "string"
             && (@.answer.type() == "string" || @.answer.type() == "null")
             && !exists(@.keyvalue() ? (@.key != "question" && @.key != "answer")))'
        )) = jsonb_array_length(answers)
    end);

create policy diary_settings_select_job on public.diary_settings
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_staff_select_job on public.diary_staff
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_staff_services_select_job on public.diary_staff_services
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_staff_hours_select_job on public.diary_staff_hours
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_time_off_select_job on public.diary_time_off
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_appointments_select_job on public.diary_appointments
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy diary_appointments_insert_job on public.diary_appointments
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant select on
  public.diary_settings, public.diary_staff, public.diary_staff_services,
  public.diary_staff_hours, public.diary_time_off, public.diary_appointments
  to aibos_job;
grant insert (business_id, staff_id, service_id, service_name, starts_at, ends_at,
  customer_name, phone, request_key, answers)
  on public.diary_appointments to aibos_job;

comment on column public.diary_appointments.answers is
  'The business''s own questions and the customer''s words to each (T352): [{"question","answer"}], answer null when not answered. Customer text: never logged or copied elsewhere.';
