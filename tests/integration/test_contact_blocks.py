"""The table of a contact's block periods (T321 step 1, ADR-043): what the database
itself holds and refuses. The role cases (an operator or a viewer is refused, an unblock
is the caller's own, between the transaction's start and the clock) and the isolation
cases are in
`tests/tenant-isolation` (the matrix entry, its own role test and the self-check's
pins); the webhook's and the claim's hold rule is in the later steps' tests.

THROWAWAY ONLY: a fresh database `t321_*` with every migration applied and the job role
(`throwaway_database_with_principal`). Cases that name another business run as
`postgres`, which no policy constrains: the refusal there is a composite foreign key or
a constraint, not row-level security.
"""

import uuid
from collections.abc import Iterator

import pytest
from aibos_api.core.settings import Settings

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    settings_for,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    throwaway_database_with_principal,
)

DB_PREFIX = "t321_"
CHECK, UNIQUE, FOREIGN_KEY, NOT_NULL = "23514", "23505", "23503", "23502"


@pytest.fixture(scope="module")
def built(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def throwaway(built: tuple[str, JobPrincipal], settings: Settings) -> Iterator[Target]:
    made = Target("throwaway", built[0], settings_for(settings, built[0]))
    try:
        yield made
    finally:
        made.sql("delete from public.businesses")


class World:
    """Two businesses, each with two contacts, and the user who blocks, as `postgres`
    (which has no `auth.uid()`: the author is always named)."""

    def __init__(self, target: Target, auth_users: AuthUsers) -> None:
        self.target = target
        user_a, user_b = auth_users
        self.a, self.b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
        self.author = user_a.id
        self.a1, self.a2 = self.contact(self.a), self.contact(self.a)
        self.b1 = self.contact(self.b)

    def contact(self, business: uuid.UUID) -> uuid.UUID:
        (made,) = self.target.sql(
            f"insert into public.contacts (business_id) values ('{business}') "
            "returning id"
        )
        return uuid.UUID(made)

    def block(self, business: uuid.UUID, contact: uuid.UUID, **changes: str) -> str:
        row = {
            "business_id": f"'{business}'",
            "contact_id": f"'{contact}'",
            "blocked_by": f"'{self.author}'",
            **changes,
        }
        return (
            f"insert into public.contact_blocks ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


# --- criterion 1: the table as the brief says, read from the catalog ---


def test_the_table_holds_the_privileges_policies_and_index_of_the_design(
    world: World, built: tuple[str, JobPrincipal]
) -> None:
    """Criterion 1: row-level security forced and no trigger; the writers' columns named
    one by one (the time and the author are the server's); UPDATE on the two unblock
    columns only; no DELETE for anyone; the job role reads and
    writes nothing; and exactly the policies that make the history final."""
    sql = world.target.sql
    job = built[1].role
    assert sql(
        "select relrowsecurity::text || ' ' || relforcerowsecurity::text "
        "from pg_class where oid = 'public.contact_blocks'::regclass"
    ) == ["true true"]
    assert sql(
        "select count(*) from pg_trigger "
        "where tgrelid = 'public.contact_blocks'::regclass and not tgisinternal"
    ) == ["0"]

    def columns(role: str, privilege: str) -> str:
        return sql(
            "select coalesce(string_agg(a.attname, ',' order by a.attname), '') "
            "from pg_attribute a where a.attrelid = 'public.contact_blocks'::regclass "
            "and a.attnum > 0 and not a.attisdropped "
            f"and has_column_privilege('{role}', a.attrelid, a.attname, '{privilege}')"
        )[0]

    # `authenticated`: reads, inserts three columns, updates two; the table-level
    # privileges say "no" for everything but SELECT (INSERT and UPDATE are per column).
    assert columns("authenticated", "INSERT") == "business_id,contact_id,reason"
    assert columns("authenticated", "UPDATE") == "unblocked_at,unblocked_by"
    assert sql(
        "select has_table_privilege('authenticated', 'public.contact_blocks', p) "
        "from unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p"
    ) == ["t", "f", "f", "f", "f"]
    # The job role reads; it writes nothing, not even a column.
    assert columns(job, "SELECT") != ""
    assert columns(job, "INSERT") == columns(job, "UPDATE") == ""
    assert sql(
        f"select has_table_privilege('{job}', 'public.contact_blocks', p) "
        "from unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p"
    ) == ["t", "f", "f", "f"]
    for role in ("anon", "public"):
        assert sql(
            f"select has_any_column_privilege('{role}', 'public.contact_blocks', p) "
            "from unnest(array['SELECT', 'INSERT', 'UPDATE']) p"
        ) == ["f", "f", "f"], role
    # The policies: three for users (no DELETE) and the job role's read.
    assert sql(
        "select polname || ' ' || polcmd::text from pg_policy "
        "where polrelid = 'public.contact_blocks'::regclass order by polname"
    ) == [
        "contact_blocks_insert a",
        "contact_blocks_select r",
        "contact_blocks_select_job r",
        "contact_blocks_update w",
    ]
    # The update policy sees an open row only: a lifted block is final.
    (using,) = sql(
        "select regexp_replace(pg_get_expr(polqual, polrelid), '\\s+', ' ', 'g') "
        "from pg_policy where polname = 'contact_blocks_update'"
    )
    assert "unblocked_at IS NULL" in using
    # One open block per contact: a partial unique index, led by the business.
    assert sql(
        "select indexdef from pg_indexes "
        "where indexname = 'contact_blocks_one_open_key'"
    ) == [
        (
            "CREATE UNIQUE INDEX contact_blocks_one_open_key ON public.contact_blocks "
            "USING btree (business_id, contact_id) WHERE (unblocked_at IS NULL)"
        )
    ]
    # Every default that matters: the time is the server's, the source is `manual`.
    assert sql(
        "select string_agg(a.attname || '=' || pg_get_expr(d.adbin, d.adrelid), ';' "
        "order by a.attname) from pg_attrdef d join pg_attribute a on a.attrelid = "
        "d.adrelid and a.attnum = d.adnum "
        "where d.adrelid = 'public.contact_blocks'::regclass"
    ) == [
        (
            "blocked_at=now();blocked_by=auth.uid();id=gen_random_uuid();"
            "source='manual'::text"
        )
    ]


# --- the rows ---


def test_a_block_is_a_contact_of_its_own_business_with_a_reason_from_the_list(
    world: World,
) -> None:
    a, b = world.a, world.b
    cases = {
        "no_reason": world.block(a, world.a1),
        "spam": world.block(a, world.a2, reason="'spam'"),
        "abuse": world.block(b, world.b1, reason="'abuse'"),
        "not_a_customer": world.block(a, world.a2, reason="'not_a_customer'"),
        "other": world.block(a, world.a2, reason="'other'"),
        "free_text": world.block(a, world.a2, reason="'rude to Dana'"),
        "empty": world.block(a, world.a2, reason="''"),
        "contact_of_another_business": world.block(a, world.b1),
        "unknown_contact": world.block(a, uuid.uuid4()),
        "no_author": world.block(a, world.a2, blocked_by="null"),
        "automatic": world.block(a, world.a2, source="'auto'"),
    }
    assert world.target.sqlstates(cases) == {
        "no_reason": None,
        "spam": None,
        "abuse": None,
        # a2 is blocked by "spam" and still is: one open block per contact
        "not_a_customer": UNIQUE,
        "other": UNIQUE,
        "free_text": CHECK,
        "empty": CHECK,
        "contact_of_another_business": FOREIGN_KEY,
        "unknown_contact": FOREIGN_KEY,
        "no_author": NOT_NULL,
        "automatic": CHECK,
    }


def test_one_open_block_per_contact_and_a_new_one_only_after_the_old_is_lifted(
    world: World,
) -> None:
    """Criterion 2's shape in the database: the periods of one contact are separate rows
    (blocked, lifted, blocked, lifted leaves two); an open one is unique."""
    a, a1, author = world.a, world.a1, world.author
    lift = (
        "update public.contact_blocks set unblocked_at = now(), "
        f"unblocked_by = '{author}' where business_id = '{a}' "
        f"and contact_id = '{a1}' and unblocked_at is null"
    )
    cases = {
        "block": world.block(a, a1, reason="'spam'"),
        "block_again_while_open": world.block(a, a1),
        "lift": lift,
        "block_after_the_lift": world.block(a, a1),
        "lift_the_second": lift,
        "block_a_third_time": world.block(a, a1, reason="'other'"),
    }
    assert world.target.sqlstates(cases) == {
        "block": None,
        "block_again_while_open": UNIQUE,
        "lift": None,
        "block_after_the_lift": None,
        "lift_the_second": None,
        "block_a_third_time": None,
    }
    assert world.target.sql(
        "select coalesce(reason, '-') || ' ' || (unblocked_at is not null)::text "
        f"from public.contact_blocks where contact_id = '{a1}' "
        "order by blocked_at, unblocked_at nulls last, reason nulls first"
    ) == ["spam true", "- true", "other false"]


def test_the_unblock_columns_are_both_empty_or_both_set_and_not_before_the_block(
    world: World,
) -> None:
    a, author = world.a, world.author
    cases = {
        "open": world.block(a, world.a1),
        "lifted_at_once": world.block(
            a,
            world.a2,
            blocked_at="now() - interval '1 hour'",
            unblocked_at="now()",
            unblocked_by=f"'{author}'",
        ),
        "time_without_a_person": world.block(
            a, world.a2, blocked_at="now()", unblocked_at="now()"
        ),
        "person_without_a_time": world.block(a, world.a2, unblocked_by=f"'{author}'"),
        "lifted_before_it_began": world.block(
            a,
            world.a2,
            blocked_at="now()",
            unblocked_at="now() - interval '1 hour'",
            unblocked_by=f"'{author}'",
        ),
        "infinite_time": world.block(
            a,
            world.a2,
            blocked_at="'infinity'",
        ),
        "infinite_lift": world.block(
            a,
            world.a2,
            unblocked_at="'infinity'",
            unblocked_by=f"'{author}'",
        ),
    }
    assert world.target.sqlstates(cases) == {
        "open": None,
        "lifted_at_once": None,
        "time_without_a_person": CHECK,
        "person_without_a_time": CHECK,
        "lifted_before_it_began": CHECK,
        "infinite_time": CHECK,
        "infinite_lift": CHECK,
    }


def test_the_blocks_of_a_business_go_with_it_and_a_contact_with_blocks_cannot_go_alone(
    world: World,
) -> None:
    sql = world.target.sql
    sql(world.block(world.a, world.a1, reason="'spam'"))
    # A contact that was blocked is part of the history: it stays as long as its
    # business does.
    assert world.target.sqlstates(
        {
            "contact": (
                f"delete from public.contacts where business_id = '{world.a}' "
                f"and id = '{world.a1}'"
            ),
        }
    ) == {"contact": FOREIGN_KEY}
    # The row goes only with the business, by cascade.
    sql(f"delete from public.businesses where id = '{world.a}'")
    assert sql(
        f"select count(*) from public.contact_blocks where business_id = '{world.a}'"
    ) == ["0"]
    assert sql(
        f"select count(*) from public.contacts where business_id = '{world.a}'"
    ) == ["0"]
