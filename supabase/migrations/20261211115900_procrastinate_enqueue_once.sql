-- T315 fix pass (review S1, ADR-032 decision 6): a delayed, deduplicated enqueue, so a
-- WhatsApp customer's quiet gap is a job scheduled for later and not a sleep inside a job
-- on the one worker (WORKER_CONCURRENCY = 1).
--
-- `procrastinate.aibos_enqueue_v2(task_name, payload, queueing_lock, delay_seconds)` is
-- `aibos_enqueue_v1` with two more arguments and the same guards (the business from the
-- transaction's own marked setting, never an argument; the task name and payload checked;
-- one fixed refusal that echoes nothing):
--   - `queueing_lock`: at most ONE `todo` job per lock. The business id is put in front of
--     the caller's text here, so a lock can never collide with, or block, another
--     business's job. A second enqueue with a lock that is held returns NULL and writes
--     nothing (the library's unique index `procrastinate_jobs_queueing_lock_idx_v1`).
--   - `delay_seconds`: 0 to 86400, added to the DATABASE's clock (`now()`), never to a
--     client's: a clock that lags or leads cannot make a job wake early or never.
--
-- Grants in this file: EXECUTE to the queue role only (a new function is executable by
-- nobody until granted). The API login gets none: the only caller is a job's own session,
-- the WhatsApp webhook and the turn, and their EXECUTE is in the WhatsApp migration (the
-- queue seam installs this file into a throwaway schema without renaming the job role;
-- see `job_principal.sql` section 3).
--
-- Same trap as `..._enqueue_task_prefix.sql`: the seam rewrites the word `procrastinate`
-- everywhere, so the one string pattern that names it is bracketed.

create function procrastinate.aibos_enqueue_v2(
  task_name text, payload jsonb, queueing_lock text, delay_seconds double precision
)
  returns bigint
  language plpgsql
  security definer
  set search_path = ''
as $$
declare
  business pg_catalog.uuid;
begin
  begin
    if pg_catalog.current_setting('aibos.job_xact', true) is not distinct from
       pg_catalog.pg_current_xact_id()::pg_catalog.text then
      business := pg_catalog.current_setting('aibos.job_business_id', true)
        ::pg_catalog.uuid;
    end if;
  exception when others then
    business := null;
  end;
  if business is null
     or task_name is null
     or pg_catalog.length(task_name) > 128
     or task_name !~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
     or task_name ~ '^procrastinat[e]\.'
     or payload is null
     or pg_catalog.jsonb_typeof(payload) <> 'object'
     or pg_catalog.octet_length(payload::pg_catalog.text) > 8192
     or queueing_lock is null
     or pg_catalog.length(queueing_lock) not between 1 and 128
     or delay_seconds is null
     or delay_seconds not between 0 and 86400
  then
    raise exception 'job rejected' using errcode = '22023';
  end if;
  begin
    return (
      procrastinate.procrastinate_defer_jobs_v2(
        array[
          row(
            'default', task_name, 0, null,
            business::pg_catalog.text || ':' || queueing_lock,
            pg_catalog.jsonb_build_object(
              'business_id', business::pg_catalog.text, 'payload', payload
            ),
            pg_catalog.now() + pg_catalog.make_interval(secs => delay_seconds),
            'ordered'
          )::procrastinate.procrastinate_job_to_defer_v2
        ]
      )
    )[1];
  exception when unique_violation then
    return null;
  end;
end
$$;

revoke all on function procrastinate.aibos_enqueue_v2(text, jsonb, text, double precision)
  from public;
grant execute on function procrastinate.aibos_enqueue_v2(text, jsonb, text, double precision)
  to aibos_queue;
