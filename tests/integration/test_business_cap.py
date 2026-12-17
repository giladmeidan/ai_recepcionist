"""T051: one account creates at most MAX_BUSINESSES_PER_ACCOUNT businesses (HTTP, a
throwaway database).

The count is the businesses the caller CREATED, in their own Row-Level Security: being a
member of another account's businesses does not count, nor does another account's own.
At the cap the answer is 409 `business_limit_reached` and no business, membership or
audit row is written; two creates at once with one place left give one 201 and one 409.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t051c_"
BODY = {"name": "Salon", "time_zone": "Asia/Jerusalem", "category": "hair_salon"}


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t051c_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def http(throwaway: Target) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(throwaway.settings)
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await engine.dispose()


def rows(target: Target) -> tuple[int, int, int]:
    """Every business, membership and audit event in the database."""
    return tuple(  # type: ignore[return-value]
        int(target.sql(f"select count(*) from public.{table}")[0])
        for table in ("businesses", "business_members", "audit_events")
    )


async def make(http: httpx.AsyncClient, user: AuthUser) -> httpx.Response:
    return await http.post("/v1/businesses", json=BODY, headers=bearer(user))


def made_by(target: Target, user: AuthUser, count: int) -> None:
    seed(target, *(Seed(user.id) for _ in range(count)))


async def test_the_eleventh_business_is_409_and_writes_nothing(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    user = auth_users[0]
    made_by(throwaway, user, 9)
    tenth = await http.post("/v1/businesses", json=BODY, headers=bearer(user))
    assert tenth.status_code == 201, tenth.text
    before = rows(throwaway)

    eleventh = await http.post("/v1/businesses", json=BODY, headers=bearer(user))
    assert eleventh.status_code == 409
    error = eleventh.json()["error"]
    assert error["code"] == "business_limit_reached"
    assert error["request_id"] == eleventh.headers["x-request-id"]
    assert rows(throwaway) == before


async def test_membership_of_others_and_other_accounts_businesses_do_not_count(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    a, b = auth_users
    made_by(throwaway, b, 10)  # B is at its cap
    # A is a member of all ten, and has created none of them.
    throwaway.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"select id, '{a.id}', 'viewer' from public.businesses "
        f"where created_by = '{b.id}'"
    )
    assert (
        await http.post("/v1/businesses", json=BODY, headers=bearer(a))
    ).status_code == 201
    # B's ten do not make A's quota B's, and A's one does not give B a place.
    assert (
        await http.post("/v1/businesses", json=BODY, headers=bearer(b))
    ).status_code == 409


async def test_two_creates_at_once_with_one_place_left_give_one_201_and_one_409(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    user = auth_users[0]
    made_by(throwaway, user, 9)
    first, second = await asyncio.gather(make(http, user), make(http, user))
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    created = throwaway.sql(
        f"select count(*) from public.businesses where created_by = '{user.id}'"
    )
    assert created == ["10"]
