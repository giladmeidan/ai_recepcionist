-- T323 (ADR-039): the platform's model spend, as ONE number, for the cap that stops every
-- paid path when the whole platform has spent too much (gate G1, plan section 6).
--
-- `llm_calls` is tenant data under Row-Level Security: no role may read across businesses,
-- and the cap must. So there are two objects here and nothing else:
--
-- 1. `private.platform_llm_spend(window_seconds, per_business_ceiling)`: the sum of every
--    business's `cost_usd` in the last `window_seconds`, one number and no id, where each
--    business adds AT MOST `per_business_ceiling` (`sum(least(per_business_sum, ceiling))`):
--    a member may insert `llm_calls` rows with any cost (the table's membership-only
--    policy), and one forged row must not stop every business (review S1). SECURITY DEFINER, search_path
--    empty, executable by `aibos_api` only, the same shape as the webhook's lookup
--    (`20261211120000_whatsapp_channel.sql`, ADR-032 decision 7). The comparison with the
--    cap stays in code (`.claude/rules/database.md`: no business rule in a function); the
--    only rule here is the window's range, so a caller cannot ask for an unbounded scan.
--    The range is the same as `LLM_SPEND_WINDOW_SECONDS`'s bounds in `core/settings.py`.
-- 2. An index on `llm_calls (created_at)`: the existing one starts with `business_id`, so
--    the sum would read the whole table on every model call. Not unique, so the tenant
--    rule on unique indexes does not apply.
--
-- `aibos_job` gets no execute right: the worker's gate reads the same number on the API's login
-- (`build_platform_gate`), never as its own principal (and `tests/integration/test_job_role.py`
-- builds its planted databases from the files that do not name `aibos_job`, so a file
-- that reads `llm_calls` must say so to stay out of that build).
--
-- The refused calls the cap writes have cost 0 and count as nothing. No new table, no new
-- column, no data touched.

create index llm_calls_created_at_idx on public.llm_calls (created_at);

create function private.platform_llm_spend(
  window_seconds pg_catalog.int4,
  per_business_ceiling pg_catalog.numeric
)
returns pg_catalog.numeric
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if window_seconds is null or window_seconds < 3600 or window_seconds > 604800 then
    raise exception 'the window is out of range' using errcode = '22023';
  end if;
  if per_business_ceiling is null or per_business_ceiling < 0
     or per_business_ceiling = 'NaN'::pg_catalog.numeric then
    raise exception 'the per-business ceiling is out of range' using errcode = '22023';
  end if;
  return (
    select coalesce(pg_catalog.sum(least(s.total, per_business_ceiling)), 0)::pg_catalog.numeric
    from (
      select c.business_id, pg_catalog.sum(c.cost_usd) as total
      from public.llm_calls c
      where c.created_at > pg_catalog.now() - pg_catalog.make_interval(secs => window_seconds)
      group by c.business_id
    ) s
  );
end
$$;

revoke all on function private.platform_llm_spend(pg_catalog.int4, pg_catalog.numeric) from public;
grant usage on schema private to aibos_api;
grant execute on function private.platform_llm_spend(pg_catalog.int4, pg_catalog.numeric) to aibos_api;

comment on function private.platform_llm_spend(pg_catalog.int4, pg_catalog.numeric) is
  'The platform''s model spend over a rolling window, one number (T323, ADR-039): the sum of every business''s llm_calls.cost_usd, each business capped at the ceiling passed in. Executable by aibos_api only; the cap is compared in code.';
