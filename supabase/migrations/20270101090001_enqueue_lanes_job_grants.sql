-- T379 (ADR-047): the job role calls the two lane-aware enqueue functions, as it does the
-- two before them: `aibos_enqueue_v3` when a handler queues a follow-up, and
-- `aibos_enqueue_v4` for the delayed, one-waiting-job kind (the webhook, the turn, a
-- simulation's next scenario, the ticks). It already holds USAGE on the schema, and
-- nothing else is added: no table, no library function.
grant execute on function procrastinate.aibos_enqueue_v3(
  text, jsonb, text, integer, integer) to aibos_job;
grant execute on function procrastinate.aibos_enqueue_v4(
  text, jsonb, text, integer, integer, text, double precision) to aibos_job;
