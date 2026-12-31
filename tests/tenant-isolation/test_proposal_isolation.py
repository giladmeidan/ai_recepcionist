"""v2's stored proposal across businesses (T344, criterion 4): a proposal made in
business A's chat cannot be read, or booked, from business B.

A proposal is an `action` event of A's conversation, so Row-Level Security on the events
and on the conversation is what keeps it. Here B's owner tries each way in: their own
chat's `confirm_booking`, A's turn from B's session, and a turn that names B's business
with A's conversation. Nothing is booked, no calendar is asked and nothing is written
in A.

THROWAWAY ONLY (`t009_*`), the world of
`tests/integration/test_receptionist_simple_booking.py`.
"""

import copy
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import replace

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.receptionist.conversations import read_events
from aibos_api.modules.receptionist.loop import TurnClosed
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    throwaway,  # noqa: F401 - a fixture
)
from tests.integration.test_receptionist_simple_booking import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:  # noqa: F811
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


async def test_another_businesss_proposal_is_never_read_or_booked(
    throwaway: Target,  # noqa: F811
    sessions: SessionFactory,
    auth_users: AuthUsers,
) -> None:
    a = World(throwaway, sessions, auth_users)
    conversation = await a.start()
    await a.card(conversation)
    theirs = await a.claim(conversation, "כן")

    # B: their own business, published, and a world that is A's but for who acts.
    other = auth_users[1].id
    (business_b,) = seed(throwaway, Seed(other, "B"))
    publish(throwaway, business_b, other)

    def b_scope() -> AbstractAsyncContextManager[AsyncSession]:
        return user_session_scope(sessions, UserContext(user_id=other))

    b = copy.copy(a)
    b.business, b.user, b.scope, b.channels = business_b, other, b_scope, {}
    mine = await b.start()

    # B's own chat: A's proposal is not this chat's.
    turn = await b.claim(mine, "כן")
    stopped = await b.confirm(turn)
    assert stopped.error_code == "nothing_proposed"

    # B's session on A's turn, and B's business naming A's conversation.
    for forged in (theirs, replace(theirs, business_id=business_b)):
        with pytest.raises(TurnClosed):
            await b.confirm(forged)
    async with b_scope() as session:
        assert await read_events(session, a.business, conversation) == []

    assert a.bookings() == []
    assert a.calendar.calls == ["free_busy"]  # A's own proposal, nothing after it
    assert throwaway.sql(
        "select count(*) from public.tool_invocations "
        f"where business_id = '{a.business}'"
    ) == ["0"]
    assert await a.proposals(conversation)  # still there, for A alone
