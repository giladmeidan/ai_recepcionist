-- T306 step 1: what the job role (aibos_job) may do with a simulation, for the worker's
-- `simulation.scenario` job (ADR-036 decision 4): read the run it plays and write the result of
-- one scenario. A file of its own, as T303's `..._integrations_job_policy.sql`: it names the job
-- role and its helper, so the tests that build a database without the job role's files
-- (tests/integration/test_job_role.py) leave it out.
--
-- The grants (the owner's Q4 of 2026-12-14 accepts them under ADR-018/020's residual until T043):
--   - `simulation_runs`: SELECT.
--   - `simulation_results`: SELECT and INSERT; never UPDATE or DELETE (a result is final, and a
--     retried job writes nothing twice: its key).
-- The job already reads `snapshots` (a draft included), `conversations` and writes the chat's
-- tables (T315). Every policy is the one shape of ADR-020 decision 2. Residual until T043: code
-- on an `aibos_api` connection can switch to the job role and write a result for any business.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create policy simulation_runs_select_job on public.simulation_runs
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy simulation_results_select_job on public.simulation_results
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy simulation_results_insert_job on public.simulation_results
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant select on public.simulation_runs to aibos_job;
grant select, insert on public.simulation_results to aibos_job;
