-- T008 / ADR-019: the business workspace. `businesses` is the tenant root, `business_members`
-- says who belongs to it and in which role. The first two tenant tables; every later one
-- copies the policy pattern below.
--
-- Tables, policies, grants and one narrow function (see 3). No role, no role membership, so
-- nothing here is cluster-wide: applying it to a second database changes nothing outside that
-- database.
--
-- Nothing is granted by default (ADR-017). `authenticated` gets SELECT and INSERT and nothing
-- else: M0 has no update or delete path, so UPDATE and DELETE are "permission denied" for
-- everyone, which is stronger than a policy that matches no row. The task that adds such a path
-- adds its grant and its policy.

-- 1. The tenant root. It has `id`, not `business_id`: every other tenant table points here.
create table public.businesses (
  -- No default: the API chooses it, so the insert needs no RETURNING (which would have to pass
  -- the SELECT policy before the membership row exists).
  id uuid primary key,
  name text not null
    constraint businesses_name_check check (
      name = btrim(name) and char_length(name) between 1 and 120
    ),
  -- An IANA name. Which names are valid is decided in the API (a check constraint cannot read
  -- the time-zone catalog); this only bounds the size.
  time_zone text not null
    constraint businesses_time_zone_check check (char_length(time_zone) between 1 and 64),
  -- Codes, not wording: the labels belong to the web app's messages.
  category text not null
    constraint businesses_category_check check (
      category in ('hair_salon', 'barbershop', 'nail_studio', 'beauty_salon', 'other')
    ),
  -- No foreign key: deleting a user must neither delete nor block the business. It exists for
  -- the insert policies below and is never returned by the API.
  created_by uuid not null default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 2. Membership. The primary key starts with `business_id`; the second index serves the
--    policy lookups ("which businesses is this user in").
create table public.business_members (
  business_id uuid not null references public.businesses (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null
    constraint business_members_role_check check (
      role in ('owner', 'administrator', 'operator', 'viewer')
    ),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, user_id)
);

create index business_members_user_id_business_id_idx
  on public.business_members (user_id, business_id);

alter table public.businesses enable row level security;
alter table public.businesses force row level security;
alter table public.business_members enable row level security;
alter table public.business_members force row level security;

-- 3. Policies. All `to authenticated`, all through `(select auth.uid())` (evaluated once per
--    statement), every column inside a subquery qualified with its table.
--
--    Why one SECURITY DEFINER function. The membership insert (below) must look at
--    `businesses` to see who created it, and the `businesses` SELECT policy must look at
--    `business_members` to see who belongs. Postgres refuses that cycle at run time
--    (42P17, "infinite recursion detected in policy"; found by the T008 tests), even though
--    the two policies are for different commands. The cycle is cut at one place:
--    `private.is_business_member` reads `business_members` as its owner, so the `businesses`
--    policy never expands the `business_members` policies. It answers one question, for the
--    caller only, and is executable by `authenticated` alone. Every later tenant table
--    still uses a plain membership subquery (ADR-019).
--
--    The body is fully qualified and calls no function that is not (T008 review S1). It does
--    NOT call `auth.uid()`: that is Supabase's own `language sql` function with no search path
--    of its own and the unqualified casts `::jsonb` and `::uuid`, so inside a definer with an
--    empty path those type names would resolve in the caller's `pg_temp` first, and a type the
--    caller planted there would run as `postgres` (BYPASSRLS). The body reads the caller's id
--    exactly as `auth.uid()` does, claim and precedence (the legacy `request.jwt.claim.sub`
--    setting first, then `sub` in `request.jwt.claims`), through `pg_catalog` names only, so
--    the policies and this function always agree on who the caller is. A test compares the
--    two across the claim settings.
create schema private;
grant usage on schema private to authenticated;

create function private.is_business_member(p_business_id pg_catalog.uuid)
returns pg_catalog.bool
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
    from public.business_members m
    where m.business_id = p_business_id
      and m.user_id = coalesce(
        nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''),
        (
          nullif(pg_catalog.current_setting('request.jwt.claims', true), '')
            ::pg_catalog.jsonb ->> 'sub'
        )
      )::pg_catalog.uuid
  )
$$;

revoke all on function private.is_business_member(pg_catalog.uuid) from public;
grant execute on function private.is_business_member(pg_catalog.uuid) to authenticated;

-- A user sees only their own membership rows (no member list in M0).
create policy business_members_select on public.business_members
  for select to authenticated
  using (user_id = (select auth.uid()));

-- A member sees the business. The second clause lets the creator see the row they just
-- inserted, which the membership insert below checks (ADR-019).
create policy businesses_select on public.businesses
  for select to authenticated
  using (
    private.is_business_member(businesses.id)
    or created_by = (select auth.uid())
  );

create policy businesses_insert on public.businesses
  for insert to authenticated
  with check (created_by = (select auth.uid()));

-- A user can only add themselves, only as owner, only to a business they created.
create policy business_members_insert on public.business_members
  for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and role = 'owner'
    and exists (
      select 1 from public.businesses b
      where b.id = business_members.business_id
        and b.created_by = (select auth.uid())
    )
  );

-- 4. Grants: explicit, to one role, no UPDATE or DELETE.
grant select, insert on public.businesses to authenticated;
grant select, insert on public.business_members to authenticated;

comment on table public.businesses is
  'Tenant root (ADR-019). One row per business workspace. created_by is never returned by the API.';
comment on table public.business_members is
  'Who belongs to which business, and in which role (owner, administrator, operator, viewer).';
