"""The limits every copy of the server shares, attacked (T383).

`private.limit_uses` holds, for a user or a salon, the hits and places that count now.
No role is granted anything on it. The three functions that reach it run as its owner
and are executable by `authenticated` alone: the user comes from the claims, a salon's
place is a member's only, and nothing here lets one caller use up, read or give back
what is another's. `test_schema_self_check.py` pins the catalog; these cases try it.
What the functions count is `tests/integration/test_limit_functions.py`.

THROWAWAY ONLY (`t009_*`): on the shared database the self-check's pins are the
proof."""

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest

from tests.integration.test_businesses import (  # noqa: F401 - fixtures
    AuthUsers,
    Seed,
    Target,
    seed,
    throwaway,
)
from tests.support.throwaway_db import (
    ADMIN_PASSWORD,
    ADMIN_USER,
    JobPrincipal,
    login_connection,
)

INSUFFICIENT_PRIVILEGE = "42501"

Connection = psycopg.Connection[Any]


class World:
    """User A with a business, user B with another, and a signed-in stranger with
    none. Calls go over the API's login as `authenticated` with a user's claims, as
    the API makes them."""

    def __init__(
        self, target: Target, principal: JobPrincipal, users: AuthUsers
    ) -> None:
        self.target = target
        self.principal = principal
        self.a, self.b = users[0].id, users[1].id
        self.stranger = uuid.uuid4()
        self.salon_a, self.salon_b = seed(target, Seed(self.a), Seed(self.b))

    @contextmanager
    def user(self, who: uuid.UUID) -> Iterator[Connection]:
        """One committed transaction as `who`."""
        with login_connection(
            self.target.database, self.principal, api=True
        ) as connection:
            connection.execute("set local role authenticated")
            connection.execute(
                "select pg_catalog.set_config('request.jwt.claims', %s, true)",
                (json.dumps({"sub": str(who), "role": "authenticated"}),),
            )
            yield connection
            connection.commit()

    def call(self, who: uuid.UUID, sql: str, *params: object) -> Any:
        with self.user(who) as connection:
            row = connection.execute(sql, params).fetchone()
        assert row is not None
        return row[0]

    def take(self, who: uuid.UUID, limit: int = 2) -> Any:
        return self.call(
            who, "select private.take_allowance('publish', %s, 600)", limit
        )

    def place(self, who: uuid.UUID, business: uuid.UUID, limit: int = 1) -> Any:
        return self.call(
            who,
            "select private.take_place('turn', %s, %s, 120)",
            business,
            limit,
        )

    def leave(self, who: uuid.UUID, place: object) -> None:
        self.call(who, "select private.leave_place(%s)", place)

    def held(self) -> list[str]:
        return self.target.sql(
            "select id, kind, subject_id, expires_at from private.limit_uses "
            "order by id"
        )


@pytest.fixture
def world(
    throwaway: Target,  # noqa: F811
    throwaway_principal: JobPrincipal,
    auth_users: AuthUsers,
) -> Iterator[World]:
    throwaway.sql("delete from private.limit_uses")
    try:
        yield World(throwaway, throwaway_principal, auth_users)
    finally:
        throwaway.sql("delete from private.limit_uses")


def test_one_users_hits_never_use_up_anothers(world: World) -> None:
    assert world.take(world.a) == 0
    for other in (world.b, world.stranger):
        assert [world.take(other) for _ in range(2)] == [0, 0]
        assert world.take(other) > 0
    assert world.take(world.a) == 0
    assert world.take(world.a) > 0


def test_only_a_member_takes_or_gives_back_a_salons_place(world: World) -> None:
    place = world.place(world.a, world.salon_a)
    assert place is not None
    before = world.held()
    for other in (world.b, world.stranger):
        for limit in (1, 100):  # full or not: refused the same way
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                world.place(other, world.salon_a, limit)
        world.leave(other, place)  # nothing happens
    assert world.held() == before
    assert world.place(world.a, world.salon_a) is None
    assert world.place(world.b, world.salon_b) is not None  # B's own salon
    world.leave(world.a, place)
    assert world.place(world.a, world.salon_a) is not None


def test_an_allowance_cannot_be_given_back(world: World) -> None:
    assert world.take(world.a, limit=1) == 0
    (hit,) = world.target.sql("select id from private.limit_uses")
    world.leave(world.a, uuid.UUID(hit))
    assert world.take(world.a, limit=1) > 0


# --- every role -----------------------------------------------------------------------

# How each role is reached: (the connection, the role set on it). The API's and the
# worker's logins cannot be taken on by `postgres`, so they log in themselves.
ROLES = {
    "anon": ("admin", "anon"),
    "authenticated": ("api", "authenticated"),
    "service_role": ("admin", "service_role"),
    "the API login": ("api", None),
    "the worker login": ("worker", None),
    "the job role": ("worker", "job"),
    "the queue role": ("worker", "queue"),
}


@contextmanager
def as_role(world: World, role: str) -> Iterator[tuple[Connection, str | None]]:
    login, switch = ROLES[role]
    switch = {"job": world.principal.role, "queue": world.principal.names.queue}.get(
        switch or "", switch
    )
    if login == "admin":
        url = world.target.settings.engine_url
        with psycopg.connect(
            host=url.host,
            port=url.port,
            dbname=world.target.database,
            user=ADMIN_USER,
            password=ADMIN_PASSWORD,
        ) as connection:
            yield connection, switch
    else:
        with login_connection(
            world.target.database, world.principal, api=login == "api"
        ) as connection:
            yield connection, switch


def refused(connection: Connection, role: str | None, sql: str) -> str:
    """The message of the 42501 that `sql` raises as `role`."""
    try:
        if role is not None:
            connection.execute(f'set local role "{role}"')
        connection.execute("select 1")  # the role itself was reached
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as error:
            connection.execute(sql)
        return str(error.value)
    finally:
        connection.rollback()


@pytest.mark.parametrize("role", ROLES)
def test_no_role_reads_or_changes_the_counts_itself(world: World, role: str) -> None:
    assert world.take(world.a) == 0
    before = world.held()
    with as_role(world, role) as (connection, switch):
        for sql in (
            "select * from private.limit_uses",
            (
                "insert into private.limit_uses (kind, subject_id, expires_at) "
                f"values ('publish', '{world.a}', now())"
            ),
            "update private.limit_uses set expires_at = now()",
            "delete from private.limit_uses",
            "truncate private.limit_uses",
        ):
            assert "permission denied" in refused(connection, switch, sql)
    assert world.held() == before


@pytest.mark.parametrize("role", [r for r in ROLES if r != "authenticated"])
def test_no_role_but_authenticated_runs_the_functions(world: World, role: str) -> None:
    place = world.place(world.a, world.salon_a)
    before = world.held()
    with as_role(world, role) as (connection, switch):
        for sql in (
            "select private.take_allowance('publish', 5, 60)",
            f"select private.take_place('turn', '{world.salon_a}', 5, 60)",
            f"select private.leave_place('{place}')",
        ):
            # the grant refuses, before anything in the body
            assert "permission denied" in refused(connection, switch, sql)
    assert world.held() == before


def test_a_type_or_table_planted_in_pg_temp_changes_nothing(world: World) -> None:
    """The temporary schema is searched first for type and relation names even under
    `search_path = ''`; every name in the three bodies is qualified."""
    with world.user(world.a) as connection:
        for name in (
            "uuid",
            "text",
            "int4",
            "int8",
            "float8",
            "bool",
            "timestamptz",
            "interval",
            "jsonb",
        ):
            connection.execute(f"create type pg_temp.{name} as enum ('x')")
        connection.execute("create temp table limit_uses (id int, kind int)")
        connection.execute("create temp table business_members (business_id int)")

        def run(sql: str) -> Any:
            row = connection.execute(sql).fetchone()
            assert row is not None
            return row[0]

        assert run("select private.take_allowance('publish', 1, 600)") == 0
        assert run("select private.take_allowance('publish', 1, 600)") > 0
        place = run(f"select private.take_place('turn', '{world.salon_a}', 1, 120)")
        assert place is not None
        assert len(world.held()) == 0  # not committed yet
        run(f"select private.leave_place('{place}')")
    assert [row.split("|")[1:3] for row in world.held()] == [["publish", str(world.a)]]
