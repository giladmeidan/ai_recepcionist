"""T383: the shared count of the limits, as three database functions.

`private.take_allowance` counts a user's own hits in a sliding window,
`private.take_place` holds one of a salon's places for a lease, and
`private.leave_place` gives it back. They are called as the API calls them: inside
`user_session_scope`, on a pool of many connections, so callers really are at the same
moment. Time is the database's and no function takes a time: a case that needs time to
pass ages the rows as `postgres`. Who may call what, and what another user can reach, is
`tests/tenant-isolation/test_shared_limits.py`.

THROWAWAY ONLY: the fixtures of `test_businesses.py`."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Coroutine, Iterator
from typing import Any

import psycopg
import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_businesses import (  # noqa: F401 - fixtures
    AuthUsers,
    Seed,
    Target,
    seed,
    throwaway,
    throwaway_db,
)
from tests.support.throwaway_db import ADMIN_PASSWORD, ADMIN_USER

pytestmark = pytest.mark.anyio

INVALID_PARAMETER = "22023"
INSUFFICIENT_PRIVILEGE = "42501"
CONNECTIONS = 12

TAKE = "select private.take_allowance(:kind, :limit, :window)"
PLACE = "select private.take_place(:kind, :business, :limit, :lease)"
LEAVE = "select private.leave_place(:place)"


@pytest.fixture
async def factory(throwaway: Target) -> AsyncIterator[SessionFactory]:  # noqa: F811
    engine = create_engine(throwaway.settings, connections=CONNECTIONS)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
def no_rows(throwaway: Target) -> Iterator[None]:  # noqa: F811
    throwaway.sql("delete from private.limit_uses")
    yield
    throwaway.sql("delete from private.limit_uses")


@pytest.fixture
def salon(throwaway: Target, auth_users: AuthUsers) -> tuple[uuid.UUID, uuid.UUID]:  # noqa: F811
    """A business and its owner."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    return business, owner


async def run(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> Any:
    async with user_session_scope(factory, UserContext(user_id=who)) as session:
        return (await session.execute(text(sql), params)).scalar_one()


async def take(
    factory: SessionFactory,
    who: uuid.UUID,
    limit: int | None = 3,
    window: float | None = 600,
    kind: str | None = "brain_write",
) -> int:
    answer = await run(factory, who, TAKE, kind=kind, limit=limit, window=window)
    assert isinstance(answer, int)  # never null: a missing answer is not a yes
    return answer


async def place(
    factory: SessionFactory,
    who: uuid.UUID,
    business: uuid.UUID | None,
    limit: int | None = 2,
    lease: float | None = 120,
    kind: str | None = "turn",
) -> uuid.UUID | None:
    made = await run(
        factory, who, PLACE, kind=kind, business=business, limit=limit, lease=lease
    )
    assert made is None or isinstance(made, uuid.UUID)
    return made


def rows(target: Target, subject: uuid.UUID, kind: str = "brain_write") -> int:
    (count,) = target.sql(
        "select count(*) from private.limit_uses "
        f"where subject_id = '{subject}' and kind = '{kind}'"
    )
    return int(count)


def expire_in(target: Target, subject: uuid.UUID, *seconds: float) -> None:
    """The subject's rows, oldest first, now expire in these many seconds."""
    values = ", ".join(f"({n}, {s}::float8)" for n, s in enumerate(seconds, start=1))
    target.sql(
        "update private.limit_uses u set expires_at = clock_timestamp() "
        "+ make_interval(secs => v.secs) "
        "from (select id, row_number() over (order by expires_at) as n "
        f"from private.limit_uses where subject_id = '{subject}') o, "
        f"(values {values}) as v(n, secs) where u.id = o.id and o.n = v.n"
    )


# --- the exact count, with callers at the same moment -------------------------------


def admin(target: Target) -> psycopg.Connection[Any]:
    """A connection of its own as `postgres`, whose transaction stays open."""
    url = target.settings.engine_url
    return psycopg.connect(
        host=url.host,
        port=url.port,
        dbname=target.database,
        user=ADMIN_USER,
        password=ADMIN_PASSWORD,
    )


async def all_at_once(target: Target, *calls: Coroutine[Any, Any, Any]) -> list[Any]:
    """Run the calls so that all of them are inside their function at the same moment:
    inserts are held until every call waits for a lock, then let go. A function that
    counted without its own lock would have counted by then, each seeing no other."""
    holder = admin(target)
    tasks: list[asyncio.Task[Any]] = []
    try:
        holder.execute("lock table private.limit_uses in share mode")
        tasks = [asyncio.create_task(call) for call in calls]
        async with asyncio.timeout(3):
            while target.sql(
                "select count(*) from pg_stat_activity "
                "where datname = current_database() and wait_event_type = 'Lock'"
            ) != [str(len(tasks))]:
                await asyncio.sleep(0.01)
    finally:
        holder.close()
    return list(await asyncio.gather(*tasks))


async def test_exactly_the_limit_is_allowed_to_each_of_several_users_at_once(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
) -> None:
    users = [uuid.uuid4() for _ in range(3)]
    each = CONNECTIONS // len(users)
    answers = await all_at_once(
        throwaway,
        *(take(factory, user, limit=2) for _ in range(each) for user in users),
    )
    for n, user in enumerate(users):
        mine = answers[n :: len(users)]
        assert mine.count(0) == 2
        assert all(590 <= a <= 600 for a in mine if a != 0)
        assert rows(throwaway, user) == 2  # a refusal counts nothing


async def test_exactly_the_places_are_given_to_callers_at_once(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    salon: tuple[uuid.UUID, uuid.UUID],
) -> None:
    business, owner = salon
    made = await all_at_once(
        throwaway,
        *(place(factory, owner, business, limit=5) for _ in range(CONNECTIONS)),
    )
    assert len({p for p in made if p is not None}) == 5
    assert rows(throwaway, business, "turn") == 5


# --- the sliding window and the seconds of a refusal --------------------------------


async def test_a_refusal_says_when_the_oldest_hit_leaves_and_counts_nothing(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
) -> None:
    user = uuid.uuid4()
    assert [await take(factory, user) for _ in range(3)] == [0, 0, 0]
    expire_in(throwaway, user, 100, 200, 300)
    assert 95 <= await take(factory, user) <= 100
    assert rows(throwaway, user) == 3
    # the oldest leaves: one more is allowed, then the next oldest decides
    expire_in(throwaway, user, -1, 200, 300)
    assert await take(factory, user) == 0
    assert 195 <= await take(factory, user) <= 200
    # less than a second left is still at least 1
    expire_in(throwaway, user, 0.9, 200, 300)
    assert await take(factory, user) == 1


async def test_a_lowered_limit_waits_until_enough_hits_have_left(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
) -> None:
    user = uuid.uuid4()
    for _ in range(5):
        assert await take(factory, user, limit=5) == 0
    expire_in(throwaway, user, 100, 200, 300, 400, 500)
    # two are allowed now: four of the five must leave first
    assert 395 <= await take(factory, user, limit=2) <= 400
    assert rows(throwaway, user) == 5


async def test_each_kind_is_counted_apart(factory: SessionFactory) -> None:
    user = uuid.uuid4()
    for kind in ("brain_write", "diary_write", "publish", "draft_start"):
        assert await take(factory, user, limit=1, kind=kind) == 0
        assert await take(factory, user, limit=1, kind=kind) > 0


# --- a place: taken, refused, left and expired --------------------------------------


async def test_a_place_is_taken_refused_left_and_expires(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    salon: tuple[uuid.UUID, uuid.UUID],
) -> None:
    business, owner = salon
    first = await place(factory, owner, business)
    second = await place(factory, owner, business)
    assert first is not None and second is not None and first != second
    assert await place(factory, owner, business) is None
    # another kind has its own places
    suggest = await place(factory, owner, business, limit=1, kind="preferences_suggest")
    assert suggest is not None

    await run(factory, owner, LEAVE, place=first)
    await run(factory, owner, LEAVE, place=first)  # twice does nothing more
    await run(factory, owner, LEAVE, place=uuid.uuid4())  # nor does an unknown one
    assert await place(factory, owner, business) is not None
    assert await place(factory, owner, business) is None

    throwaway.sql(
        "update private.limit_uses set expires_at = clock_timestamp() "
        f"where id = '{second}'"
    )
    assert await place(factory, owner, business) is not None

    # a signed-in user who is no member holds nothing and takes nothing
    before = rows(throwaway, business, "turn")
    with pytest.raises(DBAPIError) as refused:
        await place(factory, uuid.uuid4(), business, limit=100)
    assert getattr(refused.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    assert rows(throwaway, business, "turn") == before


async def test_a_caller_with_no_user_takes_nothing(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    salon: tuple[uuid.UUID, uuid.UUID],
) -> None:
    """The role without the claims of a signed-in user."""
    business, _ = salon
    for sql in (
        "select private.take_allowance('publish', 5, 60)",
        f"select private.take_place('turn', '{business}', 5, 60)",
    ):
        with pytest.raises(DBAPIError) as refused:
            async with factory() as session, session.begin():
                await session.execute(text("set local role authenticated"))
                await session.execute(text(sql))
        assert getattr(refused.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    assert throwaway.sql("select count(*) from private.limit_uses") == ["0"]


# --- old rows go as new ones come ----------------------------------------------------


def old_rows(target: Target, count: int) -> None:
    target.sql(
        "insert into private.limit_uses (kind, subject_id, expires_at) "
        "select 'publish', gen_random_uuid(), now() - make_interval(mins => n) "
        f"from generate_series(1, {count}) n"
    )


def expired(target: Target) -> int:
    (count,) = target.sql(
        "select count(*) from private.limit_uses where expires_at <= clock_timestamp()"
    )
    return int(count)


async def test_a_successful_take_removes_at_most_fifty_expired_rows_of_anyone(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    salon: tuple[uuid.UUID, uuid.UUID],
) -> None:
    business, owner = salon
    assert await take(factory, owner, limit=1) == 0
    old_rows(throwaway, 120)
    assert await take(factory, owner, limit=1) > 0  # a refusal removes nothing
    assert expired(throwaway) == 120
    assert await take(factory, owner, limit=2) == 0
    assert expired(throwaway) == 70
    assert await place(factory, owner, business) is not None
    assert expired(throwaway) == 20
    assert rows(throwaway, owner) == 2  # what has not expired stays
    assert rows(throwaway, business, "turn") == 1


async def test_a_take_does_not_wait_for_an_expired_row_that_another_holds(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
) -> None:
    old_rows(throwaway, 2)
    (held,) = throwaway.sql(
        "select id from private.limit_uses order by expires_at limit 1"
    )
    holder = admin(throwaway)
    try:
        holder.execute(
            "select from private.limit_uses where id = %s for update", (held,)
        )
        assert await take(factory, uuid.uuid4()) == 0
        assert throwaway.sql(
            "select id from private.limit_uses where expires_at <= clock_timestamp()"
        ) == [held]
    finally:
        holder.close()


# --- arguments ------------------------------------------------------------------------

BAD_TAKE = [
    {"kind": None},
    {"kind": "nope"},
    {"kind": "turn"},  # a place's kind is not an allowance
    {"limit": None},
    {"limit": 0},
    {"limit": 100001},
    {"window": None},
    {"window": 0.5},
    {"window": 86401},
    {"window": float("nan")},
]
BAD_PLACE = [
    {"kind": None},
    {"kind": "publish"},  # an allowance's kind is not a place
    {"business": None},
    {"limit": None},
    {"limit": 0},
    {"limit": 100001},
    {"lease": None},
    {"lease": 0.5},
    {"lease": 601},
    {"lease": float("nan")},
]


async def sqlstate_of(call: Any) -> str | None:
    try:
        await call
    except DBAPIError as exc:
        return str(getattr(exc.orig, "sqlstate", None))
    return None


@pytest.mark.parametrize("bad", BAD_TAKE, ids=str)
async def test_an_allowance_refuses_a_bad_argument(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    bad: dict[str, Any],
) -> None:
    assert await sqlstate_of(take(factory, uuid.uuid4(), **bad)) == INVALID_PARAMETER
    assert throwaway.sql("select count(*) from private.limit_uses") == ["0"]


@pytest.mark.parametrize("bad", BAD_PLACE, ids=str)
async def test_a_place_refuses_a_bad_argument(
    throwaway: Target,  # noqa: F811
    factory: SessionFactory,
    salon: tuple[uuid.UUID, uuid.UUID],
    bad: dict[str, Any],
) -> None:
    business, owner = salon
    call = place(factory, owner, **{"business": business, **bad})
    assert await sqlstate_of(call) == INVALID_PARAMETER
    assert throwaway.sql("select count(*) from private.limit_uses") == ["0"]


async def test_the_edges_of_the_bounds_are_accepted_and_no_place_is_refused(
    factory: SessionFactory, salon: tuple[uuid.UUID, uuid.UUID]
) -> None:
    business, owner = salon
    assert await take(factory, uuid.uuid4(), limit=1, window=1) == 0
    assert await take(factory, uuid.uuid4(), limit=100000, window=86400) == 0
    assert await place(factory, owner, business, limit=100000, lease=600) is not None
    assert await place(
        factory, owner, business, limit=1, lease=1, kind="preferences_suggest"
    )
    assert await sqlstate_of(run(factory, owner, LEAVE, place=None)) == (
        INVALID_PARAMETER
    )
