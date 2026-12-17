"""T051: the per-account rate limits, through HTTP on a throwaway database.

The real app, a real token, the real policies, and a clock the test moves. What the
limiter does with its windows is a unit test (`apps/api/tests/test_request_limits.py`);
here: that a refused request writes nothing, that the count is the account's and not the
business's, that no token is a 401 and never a 429, and that a stranger under the limit
still gets 404.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import PUBLISH, Salon, refused
from tests.integration.test_businesses import (
    AuthUsers,
    Target,
    bearer,
    throwaway,
)
from tests.integration.test_snapshots import state
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t051_"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def move(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t051_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


Make = Callable[..., httpx.AsyncClient]


@pytest.fixture
async def make_http(throwaway: Target) -> AsyncIterator[Make]:
    """`make(clock, **limits)`: a client of the real app with the limits given."""
    async with AsyncExitStack() as stack:

        def make(clock: Clock | None = None, **limits: Any) -> httpx.AsyncClient:
            settings = throwaway.settings.model_copy(update=limits)
            app = create_app(settings, clock=clock)
            engine = create_engine(settings)
            app.state.session_factory = create_session_factory(engine)
            stack.push_async_callback(engine.dispose)
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            client = httpx.AsyncClient(transport=transport, base_url="http://t")
            stack.push_async_callback(client.aclose)
            return client

        yield make


def audit_events(target: Target, business: uuid.UUID) -> int:
    return int(
        target.sql(
            f"select count(*) from public.audit_events where business_id = '{business}'"
        )[0]
    )


def proposals(target: Target, business: uuid.UUID) -> int:
    return int(
        target.sql(
            f"select count(*) from public.proposals where business_id = '{business}'"
        )[0]
    )


def location(target: Target, business: uuid.UUID) -> list[str]:
    return target.sql(
        "select md5(t::text) from public.business_locations t "
        f"where business_id = '{business}'"
    )


async def test_the_121st_brain_write_of_an_account_is_429_and_writes_nothing(
    make_http: Make, throwaway: Target, auth_users: AuthUsers
) -> None:
    clock = Clock()
    salon = Salon(make_http(clock), throwaway, auth_users[0], "owner")
    for i in range(120):
        await salon.call("PUT", "/brain/location", {"city": f"c{i}"}, ok=200)
    events, rows = audit_events(throwaway, salon.id), location(throwaway, salon.id)
    suggested = proposals(throwaway, salon.id)

    response = await salon.call("PUT", "/brain/location", {"city": "too many"})
    assert refused(response) == (429, "rate_limited", [])
    assert int(response.headers["retry-after"]) >= 1
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
    assert (audit_events(throwaway, salon.id), location(throwaway, salon.id)) == (
        events,
        rows,
    )
    assert proposals(throwaway, salon.id) == suggested
    # Every route of the Brain's writes is behind it, the suggestions' too.
    for method, path in (
        ("POST", "/proposals/bulk-approve"),
        ("POST", f"/proposals/{uuid.uuid4()}/reject"),
        ("DELETE", f"/brain/services/{uuid.uuid4()}"),
    ):
        assert (await salon.call(method, path, {})).status_code == 429, path
    # The refused decisions wrote nothing either: no proposal row, no audit event.
    assert proposals(throwaway, salon.id) == suggested
    assert audit_events(throwaway, salon.id) == events

    clock.move(60)  # the first of the 120 left the window long ago
    await salon.call("PUT", "/brain/location", {"city": "again"}, ok=200)


async def test_an_account_at_its_limit_does_not_limit_another_and_a_stranger_is_404(
    make_http: Make, throwaway: Target, auth_users: AuthUsers
) -> None:
    http = make_http(Clock(), brain_write_rate_limit=2)
    a = Salon(http, throwaway, auth_users[0], "owner")
    b = Salon(http, throwaway, auth_users[1], "owner")
    for _ in range(2):
        await b.call("PUT", "/brain/location", {"city": "b"}, ok=200)
    assert (await b.call("PUT", "/brain/location", {"city": "b"})).status_code == 429
    # B at its limit does not limit A.
    await a.call("PUT", "/brain/location", {"city": "a"}, ok=200)
    # The count is B's own, whatever business B names: B at its limit is told so on A's
    # business too, and A's quota is not touched by it.
    on_a = f"/v1/businesses/{a.id}/brain/location"
    stranger = await http.put(on_a, json={}, headers=bearer(auth_users[1]))
    assert stranger.status_code == 429
    await a.call("PUT", "/brain/location", {"city": "a2"}, ok=200)
    # A stranger UNDER the limit still gets the 404 of a business that is not theirs.
    fresh = make_http(Clock(), brain_write_rate_limit=5)
    # (A valid body: the body is checked before the handler's membership check.)
    under = await fresh.put(on_a, json={"city": "b"}, headers=bearer(auth_users[1]))
    assert refused(under)[:2] == (404, "not_found")


async def test_no_token_is_401_and_never_429(
    make_http: Make, throwaway: Target, auth_users: AuthUsers
) -> None:
    http = make_http(Clock(), brain_write_rate_limit=1, publish_rate_limit=1)
    salon = Salon(http, throwaway, auth_users[0], "owner")
    for _ in range(3):
        for method, path in (
            ("PUT", "/brain/location"),
            ("POST", "/snapshots"),
            ("POST", "/snapshots/rollback"),
        ):
            response = await http.request(
                method, f"/v1/businesses/{salon.id}{path}", json={}
            )
            assert response.status_code == 401, path
    # A token that is not one is 401 as well.
    bad = await http.put(
        f"/v1/businesses/{salon.id}/brain/location",
        json={},
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert bad.status_code == 401
    await salon.call("PUT", "/brain/location", {"city": "ok"}, ok=200)


async def test_the_21st_publish_or_rollback_in_ten_minutes_is_429_and_writes_nothing(
    make_http: Make, throwaway: Target, auth_users: AuthUsers
) -> None:
    clock = Clock()
    salon = Salon(make_http(clock), throwaway, auth_users[0], "owner")
    for _ in range(20):  # refused by the gate (409), and counted all the same
        assert refused(await salon.call(*PUBLISH))[:2] == (409, "publish_refused")
    before = (state(throwaway, salon.id), audit_events(throwaway, salon.id))

    publish = await salon.call(*PUBLISH)
    assert refused(publish) == (429, "rate_limited", [])
    assert int(publish.headers["retry-after"]) >= 1
    rollback = await salon.call("POST", "/snapshots/rollback", {"version": 1})
    assert refused(rollback) == (429, "rate_limited", [])
    assert (state(throwaway, salon.id), audit_events(throwaway, salon.id)) == before
    # Brain writes are another counter.
    await salon.call("PUT", "/brain/location", {"city": "c"}, ok=200)

    clock.move(600)
    assert refused(await salon.call(*PUBLISH))[:2] == (409, "publish_refused")
