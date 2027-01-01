-- T379 (ADR-047): every job carries its lane (the queue a worker process reads), its
-- priority inside the lane, and a place. The database, not the caller, writes the lock.
--
-- `procrastinate.aibos_enqueue_v3(task_name, payload, lane, priority, place)` is
-- `aibos_enqueue_v1`, and `procrastinate.aibos_enqueue_v4(..., queueing_lock,
-- delay_seconds)` is `aibos_enqueue_v2`, with those three arguments more and the same
-- guards: the business from the transaction's own marked setting, never an argument; the
-- task name and payload checked; one fixed refusal (22023) that echoes nothing. New
-- guards:
--   - lane, priority and place are on fixed lists: `customers` with priority 40 and a
--     place from 0 to 7; `background` with 0, 10, 20 or 30 and place 0. The same lists
--     are in `core/jobs/port.py`; a test compares them.
--   - the lock is written here, `<business id>:<lane>:<place>`, mode `mutex`: at most one
--     job RUNS per place (the library's unique index on a `doing` job's lock), and a job
--     scheduled for later does not hold it. No caller gives a lock's text, so none can
--     hold up another business's jobs.
-- v4 puts the business in front of the queueing lock exactly as v2 does, so a job queued
-- by older code and one queued by this are still one waiting job.
--
-- v1 and v2 stay: processes that run the older code use them until they are restarted.
--
-- Grants: v3 to `aibos_api`, as v1. The job role's two are in the next file
-- (`..._enqueue_lanes_job_grants.sql`), because the seam schema the queue tests make from
-- this file has no `aibos_job`. v4 is the job role's alone, as v2 is.
--
-- Same trap as `..._enqueue_task_prefix.sql`: the seam rewrites the word `procrastinate`
-- everywhere, so the one string pattern that names it is bracketed.

create function procrastinate.aibos_enqueue_v3(
  task_name text, payload jsonb, lane text, priority integer, place integer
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
     or lane is null
     or priority is null
     or place is null
     or not (
       (lane = 'customers' and priority = 40 and place between 0 and 7)
       or (lane = 'background' and priority in (0, 10, 20, 30) and place = 0)
     )
  then
    raise exception 'job rejected' using errcode = '22023';
  end if;
  return (
    procrastinate.procrastinate_defer_jobs_v2(
      array[
        row(
          lane, task_name, priority,
          business::pg_catalog.text || ':' || lane || ':' || place::pg_catalog.text,
          null,
          pg_catalog.jsonb_build_object(
            'business_id', business::pg_catalog.text, 'payload', payload
          ),
          null, 'mutex'
        )::procrastinate.procrastinate_job_to_defer_v2
      ]
    )
  )[1];
end
$$;

revoke all on function procrastinate.aibos_enqueue_v3(text, jsonb, text, integer, integer)
  from public;
grant execute on function procrastinate.aibos_enqueue_v3(
  text, jsonb, text, integer, integer) to aibos_api;

create function procrastinate.aibos_enqueue_v4(
  task_name text, payload jsonb, lane text, priority integer, place integer,
  queueing_lock text, delay_seconds double precision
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
     or lane is null
     or priority is null
     or place is null
     or not (
       (lane = 'customers' and priority = 40 and place between 0 and 7)
       or (lane = 'background' and priority in (0, 10, 20, 30) and place = 0)
     )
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
            lane, task_name, priority,
            business::pg_catalog.text || ':' || lane || ':' || place::pg_catalog.text,
            business::pg_catalog.text || ':' || queueing_lock,
            pg_catalog.jsonb_build_object(
              'business_id', business::pg_catalog.text, 'payload', payload
            ),
            pg_catalog.now() + pg_catalog.make_interval(secs => delay_seconds), 'mutex'
          )::procrastinate.procrastinate_job_to_defer_v2
        ]
      )
    )[1];
  exception when unique_violation then
    return null;
  end;
end
$$;

revoke all on function procrastinate.aibos_enqueue_v4(
  text, jsonb, text, integer, integer, text, double precision) from public;
