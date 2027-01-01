"""T383: two copies of the server share every limit.

A copy is a `create_app` with its own engine; both are on one throwaway database, so
what one counts the other sees, and a "restarted" copy is a new app with a new engine
(it holds nothing of the old one's). Requests are sent at the same moment, spread over
the copies. Time passes by ageing the rows: the database's clock is the only one.

THROWAWAY ONLY: the fixtures of `test_businesses.py`."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope

from tests.integration.test_brain_routes import PUBLISH, Salon
from tests.integration.test_businesses import (  # noqa: F401 - fixtures
    AuthUsers,
    Seed,
    Target,
    seed,
    throwaway,
    throwaway_db,
)
from tests.integration.test_snapshots import fill

pytestmark = pytest.mark.anyio

# Small numbers, the default windows: the numbers themselves are settings, and the load
# test (`tests/load/two_copies.py`) uses the real ones.
LIMITS = {
    "brain_write_rate_limit": 6,
    "publish_rate_limit": 4,
    "draft_start_rate_limit": 3,
}
# kind -> (the request, its body, what an allowed one answers, the limit, the window)
KINDS: dict[str, tuple[tuple[str, str], Any, int, int, int]] = {
    "changes": (
        ("PUT", "/brain/location"),
        {"city": "c"},
        200,
        LIMITS["brain_write_rate_limit"],
        60,
    ),
    # Counted, then refused by the publish gate: there is no simulation of the draft.
    "publishes": (PUBLISH[:2], PUBLISH[2], 409, LIMITS["publish_rate_limit"], 600),
    "practice starts": (
        ("POST", "/conversations"),
        {"draft": True},
        201,
        LIMITS["draft_start_rate_limit"],
        600,
    ),
}


class Copy:
    """One copy of the server, and a client that reaches only it."""

    def __init__(
        self, target: Target, stack: AsyncExitStack, connections: int | None
    ) -> None:
        settings = target.settings.model_copy(update=LIMITS)
        self.app = create_app(settings)
        engine = create_engine(settings, connections=connections)
        stack.push_async_callback(engine.dispose)
        self.factory = create_session_factory(engine)
        self.app.state.session_factory = self.factory
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://t")
        stack.push_async_callback(self.client.aclose)


Start = Callable[..., Awaitable[Copy]]


@pytest.fixture
async def start() -> AsyncIterator[Callable[..., Copy]]:
    """`start(target)`: one more copy, on an engine of its own."""
    async with AsyncExitStack() as stack:

        def make(target: Target, connections: int | None = None) -> Copy:
            return Copy(target, stack, connections)

        yield make


def filled(
    copy: Copy,
    target: Target,
    users: AuthUsers,
) -> Salon:
    """A salon of user A whose draft is ready to chat with."""
    salon = Salon(copy.client, target, users[0], "owner")
    fill(target, salon.id)
    return salon


async def send(salon: Salon, copy: Copy, kind: str) -> httpx.Response:
    (method, path), body, _, _, _ = KINDS[kind]
    salon.http = copy.client
    return await salon.call(method, path, body)


async def at_once(
    salon: Salon, copies: list[Copy], kind: str, count: int
) -> list[httpx.Response]:
    """`count` requests at the same moment, one copy after the other."""
    return list(
        await asyncio.gather(
            *(send(salon, copies[n % len(copies)], kind) for n in range(count))
        )
    )


def time_passes(target: Target, seconds: float) -> None:
    target.sql(
        "update private.limit_uses "
        f"set expires_at = expires_at - make_interval(secs => {seconds})"
    )


@pytest.mark.parametrize("kind", KINDS)
async def test_a_user_gets_exactly_the_allowed_number_across_two_copies(
    kind: str,
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    copies = [start(throwaway), start(throwaway)]
    salon = filled(copies[0], throwaway, auth_users)
    _, _, allowed, limit, window = KINDS[kind]

    answers = await at_once(salon, copies, kind, 2 * limit)
    passed = [a for a in answers if a.status_code != 429]
    assert [a.status_code for a in passed] == [allowed] * limit, [
        a.text for a in passed
    ]
    waits = [int(a.headers["retry-after"]) for a in answers if a.status_code == 429]
    assert len(waits) == limit
    assert all(window - 30 <= wait <= window for wait in waits), waits

    # the waiting time is true, on either copy: short of it still refused, after it not
    time_passes(throwaway, min(waits) - 10)
    early = await send(salon, copies[1], kind)
    assert early.status_code == 429
    wait = int(early.headers["retry-after"])
    assert 1 <= wait <= 20
    time_passes(throwaway, wait)
    assert (await send(salon, copies[0], kind)).status_code == allowed


async def test_a_restarted_copy_gives_nobody_a_new_allowance(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    old = [start(throwaway), start(throwaway)]
    salon = filled(old[0], throwaway, auth_users)
    for kind, (_, _, _, limit, _) in KINDS.items():
        answers = await at_once(salon, old, kind, limit)
        assert 429 not in [a.status_code for a in answers], kind

    new = [start(throwaway), start(throwaway)]  # both restarted
    for kind in KINDS:
        answers = await at_once(salon, new, kind, 2)
        assert [a.status_code for a in answers] == [429, 429], kind


async def test_a_change_and_a_practice_start_need_one_connection_each(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The count is a transaction of its own, over before the route's session opens: a
    request that held both would wait for a second connection and answer 503."""
    copy = start(throwaway, connections=1)
    salon = filled(copy, throwaway, auth_users)
    for kind, (_, _, allowed, _, _) in KINDS.items():
        answer = await send(salon, copy, kind)
        assert answer.status_code == allowed, (kind, answer.text)


async def test_a_place_taken_through_one_copy_is_counted_by_the_other(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The port's two calls for places, on the real functions."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    copies = [start(throwaway), start(throwaway)]

    def scope(copy: Copy) -> Any:
        return lambda: user_session_scope(copy.factory, UserContext(user_id=owner))

    async def take(copy: Copy) -> uuid.UUID | None:
        store = copy.app.state.limits.store
        made: uuid.UUID | None = await store.take_place(
            scope(copy), "turn", business, limit=1, lease_seconds=120
        )
        return made

    place = await take(copies[0])
    assert place is not None
    assert await take(copies[1]) is None
    await copies[1].app.state.limits.store.leave_place(scope(copies[1]), place)
    assert await take(copies[1]) is not None
