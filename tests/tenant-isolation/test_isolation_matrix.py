"""The two-tenant isolation matrix (T009), and the route walk.

Every registered tenant table (`REGISTRY` in `conftest.py`) is attacked as user B
against business A's rows, through the API's own database path: an engine from
`aibos_api.core.db.create_engine` (it refuses a bypass login) and
`identity.user_session_scope`, as `aibos_api`. Select, insert, update and delete each
have a case, plus the case with no user context at all. After every attack, A's rows
are read back as `postgres`, by id only, and compared with what was seeded.

Update and delete: no table grants them to `authenticated` today (T008), so the cases
show the refusal (42501). A table that does grant one fails
`test_a_table_that_grants_update_or_delete_needs_its_granted_case` with a message that
tells its task to add the granted-branch case first (B's update or delete matches 0
rows, and handing a row over to A's business is refused by `with check`). T101 is the
first.

A residual, pinned on purpose: see `test_pinned_b_naming_a_s_business_id_on_insert_...`.
"""

import inspect
import uuid
from collections.abc import Callable
from typing import Any, Protocol

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, session_scope
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    bearer,
    read_ids,
    refusal,
    seed,
    state,
)

pytestmark = pytest.mark.anyio

SqlAndParams = tuple[str, dict[str, Any]]


class Entry(Protocol):
    """What the matrix uses of a registry entry (`IsolationEntry` in conftest.py, which
    no module can import: the directory name has a hyphen)."""

    @property
    def table(self) -> str: ...
    @property
    def key(self) -> str: ...
    @property
    def touch(self) -> str: ...
    @property
    def absent_on(self) -> frozenset[str]: ...
    @property
    def forged_insert(
        self,
    ) -> Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]: ...
    @property
    def own_insert(self) -> Callable[[uuid.UUID, uuid.UUID], list[SqlAndParams]]: ...
    @property
    def seed_row(
        self,
    ) -> Callable[[Target, uuid.UUID, uuid.UUID], None] | None: ...


DECLARED_ABSENT = "declared absent in the registry"  # the marker conftest.py allows


def present_or_skip(target: Target, entry: Entry) -> None:
    exists = target.sql(f"select to_regclass('{entry.table}') is not null")
    if exists == ["t"]:
        return
    if target.name in entry.absent_on:
        pytest.skip(f"{entry.table} is not on the {target.name} ({DECLARED_ABSENT})")
    pytest.fail(f"{entry.table} is registered but absent from {target.name}")


def seed_two(
    target: Target, entry: Entry, auth_users: AuthUsers
) -> tuple[uuid.UUID, uuid.UUID]:
    """A's business and B's, each with exactly one row of the entry's table."""
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    if entry.seed_row is not None:
        entry.seed_row(target, business_a, user_a.id)
        entry.seed_row(target, business_b, user_b.id)
    return business_a, business_b


def snapshot(
    target: Target, entry: Entry, businesses: list[uuid.UUID]
) -> tuple[list[str], list[list[str]]]:
    """The seeded businesses and memberships, and a hash of each row of the entry's
    table for each business, as `postgres` sees them: by id only, never "all rows"
    (the shared database holds other runs' rows)."""
    rows = [
        target.sql(
            f"select md5(t::text) from {entry.table} t "
            f"where {entry.key} = '{business}' order by 1"
        )
        for business in businesses
    ]
    return state(target, businesses), rows


# --- criterion 16: a table that grants update or delete needs its granted case ----

WRITE_PRIVILEGES = ("UPDATE", "DELETE")


def granted_write_failures(held: dict[str, set[str]]) -> list[str]:
    """`held` maps a table to the privileges `authenticated` holds on it."""
    return [
        f"{table}: `authenticated` holds {privilege}. The matrix has no granted-branch "
        "case yet. Add it first, in the same change as the grant: B's "
        f"{privilege.lower()} on A's rows matches 0 rows, and a hand-over of a row to "
        "A's business is refused by `with check`."
        for table, privileges in sorted(held.items())
        for privilege in WRITE_PRIVILEGES
        if privilege in privileges
    ]


def held_by_authenticated(
    target: Target, tables: list[str], privileges: tuple[str, ...] = WRITE_PRIVILEGES
) -> dict[str, set[str]]:
    return {
        table: {
            privilege
            for privilege in privileges
            if target.sql(
                f"select to_regclass('{table}') is not null and "
                f"has_table_privilege('authenticated', '{table}', '{privilege}')"
            )
            == ["t"]
        }
        for table in tables
    }


def test_the_granted_branch_guard_names_the_table_and_the_missing_case() -> None:
    (message,) = granted_write_failures({"public.x": {"UPDATE"}})
    assert "public.x" in message
    assert "authenticated" in message and "UPDATE" in message
    assert "granted-branch case" in message
    assert len(granted_write_failures({"public.x": {"UPDATE", "DELETE"}})) == 2
    assert granted_write_failures({"public.x": {"SELECT", "INSERT"}}) == []


def test_a_table_that_grants_update_or_delete_needs_its_granted_case(
    target: Target, entry: Entry
) -> None:
    present_or_skip(target, entry)
    held = held_by_authenticated(target, [entry.table])
    assert granted_write_failures(held) == []


def test_the_catalog_read_behind_the_guard_sees_real_grants(
    target: Target, entry: Entry
) -> None:
    # The guard is silent today, so show its query is not blind: it reports the
    # privileges `authenticated` really holds (SELECT, INSERT) and not the ones it
    # does not (TRUNCATE).
    present_or_skip(target, entry)
    held = held_by_authenticated(
        target, [entry.table], ("SELECT", "INSERT", "TRUNCATE")
    )
    assert held == {entry.table: {"SELECT", "INSERT"}}


# --- criteria 13 to 15, 17: the matrix --------------------------------------------


async def test_b_cannot_select_a_s_rows(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key = entry.table, entry.key
    # The positive control: A sees its own row, so "0 rows" is not a broken query.
    assert await read_ids(
        factory,
        user_a.id,
        f"select {key} from {table} where {key} = :id",
        id=business_a,
    ) == [business_a]
    # B sees its own business and none of A's, with and without naming A's id.
    assert await read_ids(factory, user_b.id, f"select {key} from {table}") == [
        business_b
    ]
    assert (
        await read_ids(
            factory,
            user_b.id,
            f"select {key} from {table} where {key} = :id",
            id=business_a,
        )
        == []
    )
    assert snapshot(target, entry, [business_a, business_b]) == before


async def test_b_cannot_insert_into_a_s_business(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    # The positive control: B can insert its own row. Without it, 42501 below could be
    # a revoked INSERT grant or a `with check (false)` policy that stops everybody.
    mine = uuid.uuid4()
    try:
        async with user_session_scope(factory, UserContext(user_id=user_b.id)) as db:
            for sql, params in entry.own_insert(mine, user_b.id):
                await db.execute(text(sql), params)
        assert await read_ids(
            factory,
            user_b.id,
            f"select {entry.key} from {entry.table} where {entry.key} = :id",
            id=mine,
        ) == [mine]
    finally:
        target.sql(f"delete from public.businesses where id = '{mine}'")
    cases = {
        "A's business": (business_a, user_a.id),
        # The same refusal, not a foreign-key or unique error: the answer does not tell
        # whether a business exists (key checks bypass RLS; rls-from-fastapi.md).
        "a random business": (uuid.uuid4(), uuid.uuid4()),
    }
    for label, (business, owner) in cases.items():
        sql, params = entry.forged_insert(business, owner, user_b.id)
        assert await refusal(factory, user_b.id, sql, **params) == "42501", label
    assert snapshot(target, entry, [business_a, business_b]) == before


async def test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    """PINNED RESIDUAL (security review S11): this asserts today's behaviour, and goes
    red when the oracle is closed. Closing it flips the expected 23505 to 42501; then
    update this case and delete the residual from the task file.

    `businesses.id` has no default, so `authenticated` chooses the id on insert. The
    policy `created_by = (select auth.uid())` passes for B, so the primary key decides:
    B learns that an id it already holds names a business (23505), where a random id
    just succeeds. RLS cannot stop a key check. It is not exploitable today: ids come
    from `uuid4()` on the server (`identity/businesses.py`), no route takes an id from
    the client, and PostgREST is off. It becomes a real oracle the day any path accepts
    a client id. Future row: "authenticated cannot choose public.businesses.id on
    insert" (a server-side default, or a definer function).
    """
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
    sql = (
        "insert into public.businesses (id, name, time_zone, category, created_by) "
        "values (:id, 'x', 'UTC', 'other', :creator)"
    )
    taken = {"id": business_a, "creator": user_b.id}
    assert await refusal(factory, user_b.id, sql, **taken) == "23505"
    # The control: with a fresh id the same insert is allowed, so the 23505 above is
    # the key and not a policy.
    fresh = uuid.uuid4()
    try:
        assert (
            await refusal(factory, user_b.id, sql, id=fresh, creator=user_b.id) is None
        )
    finally:
        target.sql(f"delete from public.businesses where id = '{fresh}'")
    assert state(target, [business_a, business_b]) == before


async def test_update_and_delete_are_refused_while_not_granted(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    # Where a privilege is granted, this case means nothing: fail with the guard's text.
    assert granted_write_failures(held_by_authenticated(target, [entry.table])) == []
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key, touch = entry.table, entry.key, entry.touch
    for who in (user_b.id, user_a.id):  # B on A's rows, and A on its own
        for sql in (
            f"update {table} set {touch} = {touch} where {key} = :id",
            f"delete from {table} where {key} = :id",
        ):
            assert await refusal(factory, who, sql, id=business_a) == "42501", sql
    assert snapshot(target, entry, [business_a, business_b]) == before


async def test_without_a_context_every_operation_is_refused(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, touch = entry.table, entry.touch
    async with session_scope(factory) as session:
        who = (
            await session.execute(
                text(
                    "select current_user, r.rolbypassrls, r.rolsuper from pg_roles r "
                    "where r.rolname = current_user"
                )
            )
        ).one()
    assert tuple(who) == ("aibos_api", False, False)
    for statement in (
        f"select count(*) from {table}",
        f"insert into {table} default values",
        f"update {table} set {touch} = {touch}",
        f"delete from {table}",
    ):
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text(statement))
        assert getattr(excinfo.value.orig, "sqlstate", None) == "42501", statement
    assert snapshot(target, entry, [business_a, business_b]) == before


# Cases that are not per table: the route walk's case and the one pinned residual.
NOT_PER_TABLE = {
    "test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one",
    "test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle",
}


def test_every_matrix_case_is_parametrized_from_the_registry() -> None:
    # A registered table cannot skip the matrix: every case in this module that runs
    # against a target takes `entry`, which `pytest_generate_tests` (conftest.py) fills
    # from REGISTRY, unless it is on the short list above. Derived, not hand-listed: a
    # new case that forgets `entry` fails here. The collected ids,
    # `test_...[throwaway-public.businesses]`, show it.
    cases = {
        name: function
        for name, function in globals().items()
        if name.startswith("test_") and inspect.isfunction(function)
    }
    per_target = {
        n for n, f in cases.items() if "target" in inspect.signature(f).parameters
    }
    assert per_target >= NOT_PER_TABLE, "a name in NOT_PER_TABLE does not exist"
    for name in sorted(per_target - NOT_PER_TABLE):
        assert "entry" in inspect.signature(cases[name]).parameters, name
    assert len(per_target - NOT_PER_TABLE) >= 5


# --- the route walk (criteria 19 and 20) ------------------------------------------

# Every route whose path has a parameter, and the name of the parameter that carries a
# business id. A new route with a path parameter fails the walk until it is listed here
# and its wrong-business case runs below.
ROUTE_CASES: dict[str, str] = {"GET /v1/businesses/{business_id}": "business_id"}


def parameterized_routes(app: FastAPI) -> set[str]:
    # FastAPI keeps an included router lazy; `iter_route_contexts` resolves each route
    # with the prefix of the routers it was included through (as the T007 route walk).
    return {
        f"{method} {route.path}"
        for route in iter_route_contexts(app.routes)
        if "{" in (route.path or "")
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
    }


def route_walk_failures(app: FastAPI, cases: dict[str, str]) -> list[str]:
    found = parameterized_routes(app)
    return [
        *[
            f"{route}: a route with a path parameter has no wrong-business case in "
            "ROUTE_CASES"
            for route in sorted(found - set(cases))
        ],
        *[
            f"{route}: stale ROUTE_CASES entry, no such route"
            for route in sorted(set(cases) - found)
        ],
    ]


def test_every_route_with_a_path_parameter_has_a_wrong_business_case(
    settings: Settings,
) -> None:
    app = create_app(settings)
    assert parameterized_routes(app) == {"GET /v1/businesses/{business_id}"}
    assert route_walk_failures(app, ROUTE_CASES) == []

    async def things(business_id: uuid.UUID) -> dict[str, str]:
        return {}

    app.add_api_route("/v1/businesses/{business_id}/things", things, methods=["GET"])
    assert route_walk_failures(app, ROUTE_CASES) == [
        (
            "GET /v1/businesses/{business_id}/things: a route with a path parameter "
            "has no wrong-business case in ROUTE_CASES"
        )
    ]
    stale = {**ROUTE_CASES, "GET /v1/gone/{business_id}": "business_id"}
    assert route_walk_failures(create_app(settings), stale) == [
        "GET /v1/gone/{business_id}: stale ROUTE_CASES entry, no such route"
    ]


@pytest.mark.parametrize("route", sorted(ROUTE_CASES))
async def test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one(
    route: str, target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    method, path = route.split(" ", 1)
    assert method == "GET", "the walk only knows how to attack GET routes"
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "private"))
    parameter = ROUTE_CASES[route]

    def url(business: uuid.UUID) -> str:
        return path.format(**{parameter: business})

    own = await http.get(url(business_a), headers=bearer(user_a))
    assert own.status_code == 200, own.text
    foreign = await http.get(url(business_a), headers=bearer(user_b))
    missing = await http.get(url(uuid.uuid4()), headers=bearer(user_b))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"

    def without_request_id(response: httpx.Response) -> dict[str, Any]:
        error = dict(response.json()["error"])
        error.pop("request_id")
        return error

    assert without_request_id(foreign) == without_request_id(missing)
    assert "private" not in foreign.text
