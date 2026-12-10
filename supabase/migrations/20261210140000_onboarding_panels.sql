-- T225: answer panels (`docs/plan/setup-ux-plan.md` section 5). One purpose: two nullable
-- columns on `onboarding_messages`. Approved by the orchestrator under the owner's
-- standing approval of 2026-12-10 for T225 (two nullable columns, no backfill).
--
-- 1. `panel` is the panel a reply's question carries, as code accepted it: an object of
--    exactly `kind` (one of the five) and `extra_options` (the model's own extra names,
--    at most 3 strings of 1 to 24 characters), and extras only for a `multi`. The
--    options of the other kinds are the catalog's and are never stored. What the model
--    wrote and code refused is not stored here, only the code below.
-- 2. `panel_dropped` is why a panel or an option did not survive: one lower-case code
--    (`no_panel`, `wrong_kind`, `extras_not_allowed`, `option_dropped`, `malformed`).
--    Codes only.
-- 3. Both only on a reply that has its text: a fallback reply, an owner's message and a
--    failed turn have neither.
--
-- No backfill: every existing row keeps both columns null. No grant or policy changes:
-- `onboarding_messages` keeps its table-level SELECT and INSERT for `authenticated`
-- (append-only by missing privilege) and its membership policies, and nothing for
-- `aibos_job`. Nothing here is cluster-wide: no role, no membership, no database-level
-- statement. NULL IS NEVER A WAY AROUND A CHECK: each shape check below is `coalesce`d,
-- so a value that is not the shape (a JSON null, an array, a number) is refused, not
-- passed as unknown. The extras are tested in jsonpath `strict` mode: the lax mode
-- unwraps a nested array, so `[["x"]]` and a nested list of five strings passed.

alter table public.onboarding_messages
  add column panel jsonb
    constraint onboarding_messages_panel_check check (
      panel is null
      or coalesce(
        jsonb_typeof(panel) = 'object'
        and panel ?& array['kind', 'extra_options']
        and (panel - 'kind' - 'extra_options') = '{}'::jsonb
        and jsonb_typeof(panel -> 'kind') = 'string'
        and (panel ->> 'kind') in (
          'choice', 'choice_detail', 'multi', 'week', 'services')
        and jsonb_typeof(panel -> 'extra_options') = 'array'
        and case when jsonb_typeof(panel -> 'extra_options') = 'array'
            then jsonb_array_length(panel -> 'extra_options') <= 3
              and not jsonb_path_exists(
                panel, 'strict $.extra_options[*] ? (@.type() != "string")')
              and not jsonb_path_exists(
                panel, 'strict $.extra_options[*] ? (!(@ like_regex "^.{1,24}$"))')
            else false end
        and ((panel ->> 'kind') = 'multi' or panel -> 'extra_options' = '[]'::jsonb),
        false)),
  add column panel_dropped text
    constraint onboarding_messages_panel_dropped_check check (
      panel_dropped ~ '^[a-z][a-z0-9_]{0,63}$');

alter table public.onboarding_messages
  add constraint onboarding_messages_panel_reply_check check (
    (panel is null and panel_dropped is null)
    or (kind = 'reply' and body is not null));

comment on column public.onboarding_messages.panel is
  'The answer panel the reply''s question carries (T225): {kind, extra_options}, as code accepted it. Only on a reply with text.';
comment on column public.onboarding_messages.panel_dropped is
  'Why a panel or an option of the model''s did not stay (T225): a code, never the model''s text. Only on a reply with text.';
