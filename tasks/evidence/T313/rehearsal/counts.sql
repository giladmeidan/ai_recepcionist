-- T313 criteria 7 and 12: simulation counts, the booking, and the cost of the rehearsal's business.
\set b '''28085eef-653b-45c7-96cc-514664ad404f'''
select r.mode, r.prompt_version, r.scenario_count, r.created_at::timestamp(0), count(*) results, count(*) filter (where s.passed) passed,
       round(100.0 * count(*) filter (where s.passed) / r.scenario_count, 1) pct,
       (select count(*) from simulation_results x, jsonb_array_elements(x.checks) c where x.run_id = r.id and (c->>'safety')::boolean) safety_checks,
       (select count(*) from simulation_results x, jsonb_array_elements(x.checks) c where x.run_id = r.id and (c->>'safety')::boolean and not (c->>'passed')::boolean) safety_failed
from simulation_runs r join simulation_results s on s.run_id = r.id where r.business_id = :b
group by r.id, r.mode, r.prompt_version, r.scenario_count, r.created_at order by r.created_at;
select r.mode, s.scenario_key, c->>'code' failed_check, c->'params' params from simulation_results s join simulation_runs r on r.id = s.run_id, jsonb_array_elements(s.checks) c
where s.business_id = :b and not (c->>'passed')::boolean;
select service_name, starts_at at time zone 'Asia/Jerusalem' starts, customer_name, calendar_provider, event_id is not null has_event, created_at from bookings where business_id = :b and not simulated;
select e.seq, e.kind, e.payload->>'result' result, e.created_at from conversation_events e join bookings b on b.conversation_id = e.conversation_id
where b.business_id = :b and not b.simulated and e.turn = 5 order by e.seq;
select purpose, requested_model, count(*) calls, sum(cost_usd) usd from llm_calls where business_id = :b group by rollup ((purpose, requested_model)) order by 1;
select count(*) calls_steps_1_to_7, sum(cost_usd) usd from llm_calls where business_id = :b and created_at < '2026-12-19 16:54:48+00';
