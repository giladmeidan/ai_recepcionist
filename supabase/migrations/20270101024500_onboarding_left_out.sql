-- T370: which details of a turn were not recorded. One purpose: one nullable column on
-- `onboarding_messages`. Approved by the owner on 2026-12-31 (inbox T370-1).
--
-- `left_out` is a list of at most 50 objects of exactly `kind` (the kind of Brain entry),
-- `name` (what names the entry, at most 80 characters, or null), `fields` (field names) and
-- `reason` (`unsure`, `unclear` or `later`). `refused` stays the count it was: a row written
-- before this file has a count and no list.
--
-- No backfill: every existing row keeps the column null. No grant or policy changes:
-- `onboarding_messages` keeps its table-level SELECT and INSERT for `authenticated`
-- (append-only by missing privilege) and its membership policies, and nothing for
-- `aibos_job`. Nothing here is cluster-wide. NULL IS NEVER A WAY AROUND A CHECK: the shape is
-- `coalesce`d, so a value that is not the shape (a JSON null, an object) is refused. The
-- jsonpath is `strict`, because the lax mode unwraps a nested array.

alter table public.onboarding_messages
  add column left_out jsonb
    constraint onboarding_messages_left_out_check check (
      left_out is null
      or coalesce(
        case when jsonb_typeof(left_out) = 'array'
          then jsonb_array_length(left_out) between 1 and 50
            and octet_length(left_out::text) <= 32768
            and not jsonb_path_exists(
              left_out, 'strict $[*] ? (@.type() != "object")')
            and jsonb_path_query_array(left_out, 'strict $[*] ? (
                exists(@.kind) && exists(@.name) && exists(@.fields) && exists(@.reason)
                && @.kind like_regex "^(location|hours|service|employee|policy|faq|preferences)$"
                && (@.name == null || @.name like_regex "^.{1,80}$")
                && @.fields.type() == "array"
                && @.reason like_regex "^(unsure|unclear|later)$")') = left_out
            and not jsonb_path_exists(left_out, 'strict $[*].keyvalue() ? (
                @.key != "kind" && @.key != "name" && @.key != "fields"
                && @.key != "reason")')
            and not jsonb_path_exists(left_out, 'strict $[*].fields[*] ? (
                @.type() != "string" || !(@ like_regex "^[a-z][a-z_]{0,31}$"))')
          else false end,
        false));

alter table public.onboarding_messages
  add constraint onboarding_messages_left_out_ending_check check (
    left_out is null or kind <> 'owner_message');

comment on column public.onboarding_messages.left_out is
  'The details of this turn that were not recorded (T370): [{kind, name, fields, reason}]. Null: none, or a turn from before the column (see refused).';
