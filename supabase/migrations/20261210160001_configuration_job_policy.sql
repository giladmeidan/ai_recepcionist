-- T301: the job role (aibos_job) never inserts a suggestion of the receptionist's configuration.
-- A file of its own, as T206's are: it names the job role's policy, so the tests that build a
-- database without the job role's files (tests/integration/test_job_role.py) leave it out.
-- (The table check `proposals_configuration_owner_check` already makes it impossible for any
-- role; this says it where the job's rules are read: ADR-020, ADR-024 decision 7.)
alter policy proposals_insert_job on public.proposals
  with check (
    business_id = (select private.job_business_id())
    and source in ('file', 'website')
    and kind <> 'configuration'
    and status = 'proposed'
    and created_by is null and decided_by is null
    and before is null and after is null
  );
