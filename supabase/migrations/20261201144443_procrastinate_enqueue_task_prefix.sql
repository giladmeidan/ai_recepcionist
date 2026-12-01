-- T045 / ADR-018 Decision 4: `procrastinate.aibos_enqueue_v1` refuses a task name that
-- starts with `procrastinate.`, the library's own task namespace (`builtin_tasks`). The
-- worker never runs a queued built-in (the adapter's handler table does not know it), but
-- a refused name never becomes a row at all.
--
-- `create or replace` keeps the function's owner and its ACL (postgres; EXECUTE for
-- aibos_api and aibos_job), so no grant statement is needed here, and this file does not
-- name `aibos_job`. Everything else is as the first version was: the same signature,
-- SECURITY DEFINER, `search_path = ''`, qualified names, no dynamic SQL, the same fixed
-- refusal that echoes nothing.
--
-- TRAP: the queue seam (`tests/integration/test_job_queue.py`) installs every
-- `*_procrastinate_*.sql` into a throwaway schema with `switch_names`, which rewrites the
-- word `procrastinate` everywhere, string literals included. A plain `'^procrastinate\.'`
-- would then test for the throwaway schema's name there and never refuse the real prefix.
-- The bracket keeps the word out of that rewrite: `procrastinat[e]` matches the same text
-- and is not the word. A test shows the refusal in a seam schema.
create or replace function procrastinate.aibos_enqueue_v1(task_name text, payload jsonb)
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
  then
    raise exception 'job rejected' using errcode = '22023';
  end if;
  return (
    procrastinate.procrastinate_defer_jobs_v2(
      array[
        row(
          'default', task_name, 0, null, null,
          pg_catalog.jsonb_build_object(
            'business_id', business::pg_catalog.text, 'payload', payload
          ),
          null, 'ordered'
        )::procrastinate.procrastinate_job_to_defer_v2
      ]
    )
  )[1];
end
$$;
