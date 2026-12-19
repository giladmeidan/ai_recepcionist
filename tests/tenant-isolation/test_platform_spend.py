# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The platform's model spend, as one number, for the cap that stops every paid path
(T323 step 1, ADR-039).

`private.platform_llm_spend(window_seconds, per_business_ceiling)` sums
`llm_calls.cost_usd` over every business (each adding at most the ceiling: a forged row
cannot stop everyone), which no role may do under Row-Level Security: so it is a
SECURITY DEFINER function that returns the sum and nothing else, executable by the
API's login only. These cases show who may run it, what it returns, that a caller
cannot plant a type or a table that changes it, and that a window outside its range is
refused. The comparison with the cap is in code
(`apps/api/tests/llm/test_llm_platform_cap.py`).

THROWAWAY ONLY (`t315_*`), the fixtures of `tests/integration/test_channel_tables.py`.
Rows are written as `postgres`, with a backdated `created_at` where a case needs one."""

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import psycopg
import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.settings import Settings
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import (  # noqa: F401 - fixtures
    World,
    built,
    throwaway,
)
from tests.support.throwaway_db import JobPrincipal, login_connection

pytestmark = pytest.mark.anyio

INVALID_PARAMETER = "22023"
DAY = 86400


def _bounds_of_the_setting() -> tuple[int, int]:
    """`LLM_SPEND_WINDOW_SECONDS`'s own `ge` and `le`: the definer's range is a copy of
    them in SQL, and this is what ties the two (review R2)."""
    low = high = None
    for item in Settings.model_fields["llm_spend_window_seconds"].metadata:
        low = getattr(item, "ge", low)
        high = getattr(item, "le", high)
    assert isinstance(low, int) and isinstance(high, int)
    return low, high


HOUR, WEEK = _bounds_of_the_setting()


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


@pytest.fixture
async def api_session(throwaway: Target) -> AsyncIterator[AsyncSession]:
    """A session on the API's own login, no role switch: how the API's port calls it
    (`platform_llm_spend` is executable by the worker's login too, T043)."""
    engine = create_engine(throwaway.settings)
    try:
        async with AsyncSession(engine) as session:
            yield session
    finally:
        await engine.dispose()


def call(
    world: World,
    business: uuid.UUID,
    cost: str,
    age: str = "0 seconds",
    outcome: str = "ok",
) -> None:
    """One `llm_calls` row, as `postgres`, made `age` ago."""
    world.target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome, created_at) values "
        f"('{business}', 'anthropic', 'claude-haiku-5-5', 'v1', 'receptionist_turn', "
        f"1, 1, 0, 0, {cost}, 1, '{outcome}', now() - interval '{age}')"
    )


NO_CEILING = Decimal(100000)  # far above any row of these cases


async def spend(
    session: AsyncSession,
    window: int | None,
    ceiling: Decimal | None = NO_CEILING,
) -> Decimal:
    value = (
        await session.execute(
            text("select private.platform_llm_spend(:w, :c)"),
            {"w": window, "c": ceiling},
        )
    ).scalar_one()
    assert isinstance(value, Decimal)
    return value


async def test_the_sum_is_every_business_in_the_window_and_nothing_older(
    world: World, api_session: AsyncSession
) -> None:
    assert await spend(api_session, DAY) == Decimal(0)
    call(world, world.a, "1.25")
    call(world, world.b, "0.75")
    call(world, world.b, "0", outcome="budget_exceeded")  # a refusal costs nothing
    call(world, world.a, "4.00", age="2 hours")
    call(world, world.b, "8.00", age="30 hours")
    assert await spend(api_session, HOUR) == Decimal("2.00")
    assert await spend(api_session, DAY) == Decimal("6.00")
    assert await spend(api_session, WEEK) == Decimal("14.00")


async def test_it_returns_one_number_and_no_id(
    world: World, api_session: AsyncSession
) -> None:
    call(world, world.a, "1")
    result = await api_session.execute(
        text("select * from private.platform_llm_spend(:w, :c)"),
        {"w": DAY, "c": NO_CEILING},
    )
    assert list(result.keys()) == ["platform_llm_spend"]
    assert len(result.all()) == 1


@pytest.mark.parametrize("window", [None, -1, 0, HOUR - 1, WEEK + 1])
async def test_a_window_out_of_range_is_refused_and_the_edges_are_not(
    world: World, api_session: AsyncSession, window: int | None
) -> None:
    with pytest.raises(DBAPIError) as refused:
        await spend(api_session, window)
    assert getattr(refused.value.orig, "sqlstate", None) == INVALID_PARAMETER
    await api_session.rollback()
    assert await spend(api_session, HOUR) == Decimal(0)
    assert await spend(api_session, WEEK) == Decimal(0)


async def test_it_is_not_fooled_by_a_type_or_table_planted_in_the_callers_pg_temp(
    world: World, api_session: AsyncSession
) -> None:
    """Rule T019/T008: under `search_path = ''` the temporary schema is still searched
    first for type and relation names; every name in the body is qualified, so a planted
    `pg_temp.numeric`, `pg_temp.int4` or `pg_temp.llm_calls` changes nothing."""
    call(world, world.a, "1.50")
    await api_session.execute(text("create type pg_temp.numeric as enum ('x')"))
    await api_session.execute(text("create type pg_temp.int4 as enum ('x')"))
    await api_session.execute(
        text("create temp table llm_calls (cost_usd int, created_at int)")
    )
    await api_session.execute(text("insert into pg_temp.llm_calls values (99, 1)"))
    assert await spend(api_session, DAY) == Decimal("1.50")


@pytest.mark.parametrize("ceiling", [None, Decimal(-1), Decimal("NaN")])
async def test_a_ceiling_that_is_not_a_number_to_count_with_is_refused(
    world: World, api_session: AsyncSession, ceiling: Decimal | None
) -> None:
    with pytest.raises(DBAPIError) as refused:
        await spend(api_session, DAY, ceiling)
    assert getattr(refused.value.orig, "sqlstate", None) == INVALID_PARAMETER


async def test_each_business_adds_at_most_the_ceiling_so_a_forged_row_cannot_stop_all(
    world: World, api_session: AsyncSession
) -> None:
    """Review S1: a member may insert an `llm_calls` row with any cost; one such row
    (1e9) adds the ceiling and no more, and the ceiling applies to the business's
    SUM, not to a row, so many small forged rows add the same."""
    call(world, world.a, "1000000000")
    call(world, world.b, "1.00")
    call(world, world.b, "0.50")
    ceiling = Decimal("5.00")
    assert await spend(api_session, DAY, ceiling) == ceiling + Decimal("1.50")
    for _ in range(3):
        call(world, world.a, "1000000000")  # more forged rows: still the ceiling
    assert await spend(api_session, DAY, ceiling) == ceiling + Decimal("1.50")
    # a business under the ceiling adds exactly what it spent
    assert await spend(api_session, DAY, Decimal("0.75")) == Decimal("0.75") * 2
    assert await spend(api_session, DAY, Decimal(0)) == Decimal(0)


def can_execute(
    database: str, principal: JobPrincipal, role: str, *, api: bool = False
) -> bool:
    with login_connection(database, principal, api=api) as connection:
        try:
            connection.execute(f"set local role {role}")
            connection.execute("select private.platform_llm_spend(86400, 5)")
            return True
        except psycopg.errors.InsufficientPrivilege:
            return False
        finally:
            connection.rollback()


def test_only_the_api_login_and_the_worker_login_may_execute_it(
    world: World, built: tuple[str, JobPrincipal]
) -> None:
    """ADR-039, then ADR-044 (T043): both processes read the platform's spend (the API
    gate, the worker's turn), so the function is executable by the two logins and by no
    role either can become."""
    database, principal = built
    assert can_execute(database, principal, principal.api_login, api=True)
    assert not can_execute(database, principal, "authenticated", api=True)
    assert not can_execute(database, principal, principal.role)
    # The catalog, for the roles this login cannot become: the ACL is the owner and the
    # login, no one else, so `anon`, `service_role`, the queue role and `public` hold
    # nothing.
    owners = world.target.sql(
        "select string_agg(coalesce(grantee::regrole::text, 'public'), ',' "
        "order by grantee::regrole::text) "
        "from aclexplode((select proacl from pg_proc where oid = "
        "'private.platform_llm_spend(integer, numeric)'::regprocedure))"
    )
    assert set(owners[0].split(",")) == {
        "postgres",
        principal.api_login,
        principal.login,
    }
    holders = world.target.sql(
        "select r.rolname from pg_roles r where r.rolname in "
        "('anon', 'authenticated', 'service_role', 'aibos_queue', 'authenticator') "
        "and has_function_privilege(r.oid, "
        "'private.platform_llm_spend(integer, numeric)'::regprocedure, 'EXECUTE')"
    )
    assert holders == []


def test_the_sum_has_an_index_of_its_own_on_created_at(world: World) -> None:
    columns = world.target.sql(
        "select string_agg(a.attname, ',' order by k.ord) "
        "from pg_index i join pg_class c on c.oid = i.indexrelid "
        "cross join lateral unnest(i.indkey) with ordinality as k(attnum, ord) "
        "join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum "
        "where i.indrelid = 'public.llm_calls'::regclass "
        "and c.relname = 'llm_calls_created_at_idx' group by i.indexrelid"
    )
    assert columns == ["created_at"]
