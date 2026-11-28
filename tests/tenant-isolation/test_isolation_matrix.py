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


class Entry(Protocol):
    """What the matrix uses of a registry entry (`IsolationEntry` in conftest.py, which
    no module can import: the directory name has a hyphen)."""

    @property
    def table(self) -> str: ...
    @property
    def key(self) -> str: ...
    @property
    def absent_on(self) -> frozenset[str]: ...
    @property
    def forged_insert(
        self,
    ) -> Callable[[uuid.UUID, uuid.UUID, uuid.UUID], tuple[str, dict[str, Any]]]: ...


def present_or_skip(target: Target, entry: Entry) -> None:
    exists = target.sql(f"select to_regclass('{entry.table}') is not null")
    if exists == ["t"]:
        return
    if target.name in entry.absent_on:
        pytest.skip(f"{entry.table} is not on the {target.name} database yet")
    pytest.fail(f"{entry.table} is registered but absent from {target.name}")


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


def held_by_authenticated(target: Target, tables: list[str]) -> dict[str, set[str]]:
    held: dict[str, set[str]] = {}
    for table in tables:
        privileges = {
            privilege
            for privilege in WRITE_PRIVILEGES
            if target.sql(
                f"select to_regclass('{table}') is not null and "
                f"has_table_privilege('authenticated', '{table}', '{privilege}')"
            )
            == ["t"]
        }
        held[table] = privileges
    return held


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


# --- criteria 13 to 15, 17: the matrix --------------------------------------------


async def test_b_cannot_select_a_s_rows(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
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
    assert state(target, [business_a, business_b]) == before


async def test_b_cannot_insert_into_a_s_business(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
    cases = {
        "A's business": (business_a, user_a.id),
        # The same refusal, not a foreign-key or unique error: the answer does not tell
        # whether a business exists (key checks bypass RLS; rls-from-fastapi.md).
        "a random business": (uuid.uuid4(), uuid.uuid4()),
    }
    for label, (business, owner) in cases.items():
        sql, params = entry.forged_insert(business, owner, user_b.id)
        assert await refusal(factory, user_b.id, sql, **params) == "42501", label
    assert state(target, [business_a, business_b]) == before


async def test_update_and_delete_are_refused_while_not_granted(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    # Where a privilege is granted, this case means nothing: fail with the guard's text.
    assert granted_write_failures(held_by_authenticated(target, [entry.table])) == []
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
    table, key = entry.table, entry.key
    for who in (user_b.id, user_a.id):  # B on A's rows, and A on its own
        for sql in (
            f"update {table} set created_at = now() where {key} = :id",
            f"delete from {table} where {key} = :id",
        ):
            assert await refusal(factory, who, sql, id=business_a) == "42501", sql
    assert state(target, [business_a, business_b]) == before


async def test_without_a_context_every_operation_is_refused(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, _ = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    before = state(target, [business_a])
    table = entry.table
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
        f"update {table} set created_at = now()",
        f"delete from {table}",
    ):
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text(statement))
        assert getattr(excinfo.value.orig, "sqlstate", None) == "42501", statement
    assert state(target, [business_a]) == before


def test_every_matrix_case_is_parametrized_from_the_registry() -> None:
    # A registered table cannot skip the matrix: each case takes `entry`, which
    # `pytest_generate_tests` (conftest.py) fills from REGISTRY. The collected ids,
    # `test_...[throwaway-public.businesses]`, show it.
    cases = (
        test_a_table_that_grants_update_or_delete_needs_its_granted_case,
        test_b_cannot_select_a_s_rows,
        test_b_cannot_insert_into_a_s_business,
        test_update_and_delete_are_refused_while_not_granted,
        test_without_a_context_every_operation_is_refused,
    )
    for case in cases:
        assert "entry" in inspect.signature(case).parameters, case.__name__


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
