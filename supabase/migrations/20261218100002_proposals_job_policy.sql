-- T043 / ADR-044 (Phase 2 security pass, item 3): the job role (aibos_job) suggests only
-- the five kinds a source can name (`sources/verify.py` KINDS: service, hours, policy,
-- employee, faq), by a list and not by a refusal: a kind added to `proposals_kind_check`
-- later is closed to jobs until someone widens this list on purpose. `location` and
-- `preferences` are the two one-row kinds of the Brain and `configuration` is the owner's
-- (T301): a file or a website never proposes them (the model's output is checked in code,
-- and the database says it too). A file of its own, as T301's: it names the job role's
-- policy.
alter policy proposals_insert_job on public.proposals
  with check (
    business_id = (select private.job_business_id())
    and source in ('file', 'website')
    and kind in ('service', 'hours', 'policy', 'employee', 'faq')
    and status = 'proposed'
    and created_by is null and decided_by is null
    and before is null and after is null
  );
