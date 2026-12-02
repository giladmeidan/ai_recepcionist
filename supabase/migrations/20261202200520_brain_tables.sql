-- T101: the seven Brain tables (ADR-004, ADR-022): `business_locations`, `business_hours`,
-- `services`, `employees`, `policies`, `faqs` and `preferences`. Typed, validated facts about
-- one business: what the receptionist may say. The snapshot tables are the next migration.
--
-- Decisions (the brief's seven, and what they mean here). Each is pinned by a test in
-- `tests/integration/test_brain.py` or the tenant-isolation suite.
--
-- 1. A ROW IS APPROVED BY DEFINITION. There is no `status` column. `proposed` and `rejected`
--    will live only on `proposals` (T201), so no query can compile an unapproved fact by
--    forgetting a filter. `source` is a column with one allowed value, 'owner', which T201
--    widens in its own migration. Until T201 the audit event is the history.
--
-- 2. KEYS START WITH `business_id`. A primary key on `(business_id, id)` cannot say whether
--    an `id` exists in another business, on insert or on update, so these tables need no
--    column grants and do not join the self-check's `COLUMN_GRANT_TABLES`. `id` has a server
--    default. `business_locations` and `preferences` hold one row per business: the key is
--    `business_id`. Every table also has the single-column foreign key to `businesses` and
--    `on delete cascade`, like `audit_events` (retention is Phase 4).
--
-- 3. OPTIONAL MEANS NULL, AND NULL MEANS NOT KNOWN. A price, a duration, a day's hours, a
--    phone number that is null is not known: never 0, "closed" or "none". The checks below
--    refuse the combinations that would blur that (a fixed price with no amount, a day both
--    closed and open). Text is trimmed, non-empty and length-bounded; the patterns are
--    `^\S([^\r\n]*\S)?$` for a line and `^\S([\s\S]*\S)?$` for text that may span lines.
--
-- 4. UPDATE AND DELETE ARE GRANTED to `authenticated` on all seven tables, because T102 (the
--    screens that edit them) has no migration slot. Their policies are the membership
--    subquery of ADR-019 for all four commands, `using` and `with check` alike: a member
--    sees, adds, changes and removes rows of their own business only, and moving a row to
--    another business is refused by `with check`. The role (owner or administrator edits,
--    operator and viewer do not) is checked by the service through `require_role`, as for
--    every tenant table.
--
-- 5. `updated_by` AND `updated_at` ARE CALLER-WRITTEN. `updated_by` defaults to `auth.uid()`
--    on insert; an update sets both from the service (no trigger: `.claude/rules/database.md`
--    and self-check rule T6). With no column grants a member's own SQL could name another
--    user there, so they are a convenience, never evidence: `audit_events` (whose
--    `actor_user_id` the server makes) is the record of who changed what.
--
-- 6. NO GRANT FOR `aibos_job` OR ANY OTHER ROLE. A job that reads or writes the Brain is a
--    later task's row (ADR-020).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

-- 1. Where the business is. One row per business in the MVP, so the key is `business_id`.
--    Name, category and time zone stay on `businesses` and are never copied here.
create table public.business_locations (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- Everything but the city is optional: null means "not known", never "none".
  street text
    constraint business_locations_street_check check (
      street ~ '^\S([^\r\n]*\S)?$' and char_length(street) <= 120),
  city text not null
    constraint business_locations_city_check check (
      city ~ '^\S([^\r\n]*\S)?$' and char_length(city) <= 80),
  phone text
    constraint business_locations_phone_check check (
      phone ~ '^\S([^\r\n]*\S)?$' and char_length(phone) <= 32),
  email text
    constraint business_locations_email_check check (
      email ~ '^\S([^\r\n]*\S)?$' and char_length(email) <= 254),
  website text
    constraint business_locations_website_check check (
      website ~ '^\S([^\r\n]*\S)?$' and char_length(website) <= 300),
  arrival_notes text
    constraint business_locations_arrival_notes_check check (
      arrival_notes ~ '^\S([\s\S]*\S)?$' and char_length(arrival_notes) <= 1000),
  source text not null default 'owner'
    constraint business_locations_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id)
);

-- 2. Opening hours: one row per weekday (0 = Sunday) or per date; a dated row replaces the
--    weekly one for that day. No row at all means "not known", which is not "closed".
--    A day is closed (`is_closed`, no times) or open (`opens_at` before `closes_at`). The
--    optional break lies strictly inside the opening hours, so every time of an open day
--    is before 24:00: `time` accepts `24:00` and the driver cannot read it back, so a day
--    closes at 23:59 at the latest (a salon open until midnight closes at 23:59). A date
--    lies from 2020-01-01 to 2100-12-31, both inclusive: `date` accepts `infinity`, which
--    the driver cannot read either. Both limits are those of `modules/brain/models.py`.
--    `time` is a local clock time: the business's time zone is on `businesses`.
create table public.business_hours (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  weekday smallint
    constraint business_hours_weekday_check check (weekday between 0 and 6),
  on_date date
    constraint business_hours_on_date_check check (
      on_date between date '2020-01-01' and date '2100-12-31'),
  is_closed boolean not null default false,
  opens_at time,
  closes_at time,
  break_starts_at time,
  break_ends_at time,
  note text
    constraint business_hours_note_check check (
      note ~ '^\S([^\r\n]*\S)?$' and char_length(note) <= 200),
  source text not null default 'owner'
    constraint business_hours_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint business_hours_day_check check ((weekday is null) <> (on_date is null)),
  constraint business_hours_open_or_closed_check check (
    (
      is_closed
      and opens_at is null and closes_at is null
      and break_starts_at is null and break_ends_at is null
    ) or (
      not is_closed
      and opens_at is not null and closes_at is not null and opens_at < closes_at
      and closes_at < time '24:00'
      and (
        (break_starts_at is null and break_ends_at is null)
        or (
          break_starts_at is not null and break_ends_at is not null
          and opens_at < break_starts_at and break_starts_at < break_ends_at
          and break_ends_at < closes_at
        )
      )
    )
  ),
  constraint business_hours_weekday_key unique (business_id, weekday),
  constraint business_hours_on_date_key unique (business_id, on_date)
);

-- 3. Services. The price is in shekels. `price_kind` and `price_amount` agree: an amount
--    exactly when the kind is `fixed` or `from`; `on_consultation` and null (not known) have
--    none. A duration of null is "not known"; zero is refused.
create table public.services (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  name text not null
    constraint services_name_check check (
      name ~ '^\S([^\r\n]*\S)?$' and char_length(name) <= 120),
  description text
    constraint services_description_check check (
      description ~ '^\S([\s\S]*\S)?$' and char_length(description) <= 1000),
  price_kind text
    constraint services_price_kind_check check (
      price_kind in ('fixed', 'from', 'on_consultation')),
  price_amount numeric(9, 2)
    constraint services_price_amount_check check (
      price_amount >= 0 and price_amount <= 100000),
  duration_minutes integer
    constraint services_duration_minutes_check check (
      duration_minutes between 1 and 1440),
  source text not null default 'owner'
    constraint services_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint services_price_agrees_check check (
    coalesce(price_kind in ('fixed', 'from'), false) = (price_amount is not null)),
  constraint services_name_key unique (business_id, name)
);

-- 4. Staff. Nothing private: a name, what they do, what they are good at, working days.
create table public.employees (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  name text not null
    constraint employees_name_check check (
      name ~ '^\S([^\r\n]*\S)?$' and char_length(name) <= 120),
  role text
    constraint employees_role_check check (
      role ~ '^\S([^\r\n]*\S)?$' and char_length(role) <= 80),
  specialties text
    constraint employees_specialties_check check (
      specialties ~ '^\S([^\r\n]*\S)?$' and char_length(specialties) <= 300),
  notes text
    constraint employees_notes_check check (
      notes ~ '^\S([\s\S]*\S)?$' and char_length(notes) <= 500),
  source text not null default 'owner'
    constraint employees_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id)
);

-- 5. Policies, one statement per topic. The topic is a code: its format is checked here, the
--    list of known topics lives in Python (a new topic needs no migration). "We take no
--    deposit" is a `deposit` policy that says so; no row means "not known".
create table public.policies (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  topic text not null
    constraint policies_topic_check check (
      topic ~ '^[a-z][a-z0-9_]*$' and char_length(topic) <= 64),
  statement text not null
    constraint policies_statement_check check (
      statement ~ '^\S([\s\S]*\S)?$' and char_length(statement) <= 1000),
  source text not null default 'owner'
    constraint policies_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint policies_topic_key unique (business_id, topic)
);

-- 6. Questions and answers that fit no typed table.
create table public.faqs (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  question text not null
    constraint faqs_question_check check (
      question ~ '^\S([^\r\n]*\S)?$' and char_length(question) <= 300),
  answer text not null
    constraint faqs_answer_check check (
      answer ~ '^\S([\s\S]*\S)?$' and char_length(answer) <= 2000),
  source text not null default 'owner'
    constraint faqs_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id)
);

-- 7. How the receptionist speaks and when it hands over. One row per business. Nothing here
--    is about a channel. `reply_length` is a code (the list is in Python); `languages` is a
--    list of two-letter codes, Hebrew first (the order is checked in Python).
create table public.preferences (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  tone text
    constraint preferences_tone_check check (
      tone ~ '^\S([^\r\n]*\S)?$' and char_length(tone) <= 300),
  reply_length text
    constraint preferences_reply_length_check check (
      reply_length ~ '^[a-z][a-z_]*$' and char_length(reply_length) <= 32),
  greeting text
    constraint preferences_greeting_check check (
      greeting ~ '^\S([^\r\n]*\S)?$' and char_length(greeting) <= 300),
  languages text[] not null default array['he']
    constraint preferences_languages_check check (
      cardinality(languages) between 1 and 8
      and array_position(languages, null) is null
      and array_to_string(languages, ',') ~ '^[a-z]{2}(,[a-z]{2})*$'),
  topics_to_avoid text
    constraint preferences_topics_to_avoid_check check (
      topics_to_avoid ~ '^\S([\s\S]*\S)?$' and char_length(topics_to_avoid) <= 1000),
  handoff_rules text
    constraint preferences_handoff_rules_check check (
      handoff_rules ~ '^\S([\s\S]*\S)?$' and char_length(handoff_rules) <= 1000),
  source text not null default 'owner'
    constraint preferences_source_check check (source in ('owner')),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id)
);

-- 8. Row-level security. Every table: enabled and forced, and the four policies, all `to
--    authenticated`, all the membership subquery of ADR-019 and nothing else. The role that
--    may edit (owner, administrator) is checked by the service, as everywhere (ADR-019).

alter table public.business_locations enable row level security;
alter table public.business_locations force row level security;

alter table public.business_hours enable row level security;
alter table public.business_hours force row level security;

alter table public.services enable row level security;
alter table public.services force row level security;

alter table public.employees enable row level security;
alter table public.employees force row level security;

alter table public.policies enable row level security;
alter table public.policies force row level security;

alter table public.faqs enable row level security;
alter table public.faqs force row level security;

alter table public.preferences enable row level security;
alter table public.preferences force row level security;

create policy business_locations_select on public.business_locations
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_locations_insert on public.business_locations
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_locations_update on public.business_locations
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_locations_delete on public.business_locations
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_hours_select on public.business_hours
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_hours_insert on public.business_hours
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_hours_update on public.business_hours
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy business_hours_delete on public.business_hours
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy services_select on public.services
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy services_insert on public.services
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy services_update on public.services
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy services_delete on public.services
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy employees_select on public.employees
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy employees_insert on public.employees
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy employees_update on public.employees
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy employees_delete on public.employees
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy policies_select on public.policies
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy policies_insert on public.policies
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy policies_update on public.policies
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy policies_delete on public.policies
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy faqs_select on public.faqs
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy faqs_insert on public.faqs
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy faqs_update on public.faqs
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy faqs_delete on public.faqs
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy preferences_select on public.preferences
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy preferences_insert on public.preferences
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy preferences_update on public.preferences
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy preferences_delete on public.preferences
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

-- 9. Grants: explicit, to `authenticated` only (ADR-017). No column grants: the key starts
--    with `business_id`, so naming an `id` that exists in another business reveals nothing
--    (a primary key on `(business_id, id)` cannot collide across businesses), and the
--    columns the server defaults (`id`, `created_at`, `source`) hold no secret. UPDATE and
--    DELETE are granted because the screens that use them have no migration slot (T102).
--    Nothing to `anon`, `aibos_job` or the service role.

grant select, insert, update, delete on public.business_locations to authenticated;
grant select, insert, update, delete on public.business_hours to authenticated;
grant select, insert, update, delete on public.services to authenticated;
grant select, insert, update, delete on public.employees to authenticated;
grant select, insert, update, delete on public.policies to authenticated;
grant select, insert, update, delete on public.faqs to authenticated;
grant select, insert, update, delete on public.preferences to authenticated;

comment on table public.business_locations is
  'The business''s place (T101): street, city, public phone, email, website, arrival notes. One row per business; null means not known.';
comment on table public.business_hours is
  'Opening hours, one row per weekday (0 = Sunday) or per date (T101). No row means not known, not closed.';
comment on table public.services is
  'Services with a price in shekels and a duration (T101). Price and duration null mean not known.';
comment on table public.employees is
  'Staff the receptionist may mention (T101). Nothing private.';
comment on table public.policies is
  'One policy statement per topic code (T101). No row for a topic means not known.';
comment on table public.faqs is
  'Questions and answers that fit no typed table (T101).';
comment on table public.preferences is
  'Tone, reply length, greeting, languages, topics to avoid and when to hand off (T101). Nothing about a channel.';

