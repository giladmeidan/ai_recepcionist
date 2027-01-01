# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""A try that follows a fault asks the model exactly what the first try asked (T381
part A): whole requests, compared as they are, for every receptionist that answers a
WhatsApp customer (v1, our own diary and the second receptionist).

THROWAWAY ONLY. The worker's real turn, the fake port, a scripted model; the stored
rows are aged instead of waiting."""

from typing import Any

import pytest
from aibos_api.modules.llm import ToolCall
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_simple_turn import (
    TEAM,
    approve,
)
from tests.integration.test_receptionist_simple_turn import said as said_v2
from tests.integration.test_receptionist_simple_whatsapp import SimpleChat
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_diary import ASKS, CUSTOMER, wrote
from tests.integration.test_whatsapp_diary_change import (  # noqa: F401
    Changing,
    booked,
    books,
    create_call,
    look,
    read_back,
    salon,
)
from tests.integration.test_whatsapp_retry import age, down, endings, turn
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    Chat,
    api_engine,
    booking,
    chat,
    engine,
    read_back_of,
    said,
    with_buttons,
)
from tests.support.booking_world import HAIRCUT
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio


async def same_requests(world: Chat, before: list[Any], then: list[Any]) -> None:
    """Two tries that get as far as `before` and fail, then one that goes on: each try
    asks, call for call, what the first one asked."""
    tries: list[list[Any]] = []
    for answers in ([*before, down()], [*before, down()], [*before, *then]):
        world.model.queue += answers
        start = len(world.model.requests)
        report = await turn(world)
        tries.append(world.model.requests[start:])
        if len(tries) < 3:
            assert report.deferred_seconds is not None, endings(world)
            age(world, report.deferred_seconds + 0.5)
    first, *later = tries
    assert len(first) == len(before) + 1
    for again in later:
        assert again[: len(first)] == first


async def test_v1_a_yes_to_a_read_back(chat: Chat) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(with_buttons(read_back_of(10)))
    await turn(chat)
    age(chat, 60)
    chat.inbound("כן")

    await same_requests(
        chat, [], [asking(booking()), said("התור נקבע.", outcome="booked")]
    )


async def test_v1_a_try_that_had_looked_before_it_failed(chat: Chat) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(with_buttons(read_back_of(10)))
    await turn(chat)
    age(chat, 60)
    chat.inbound("ומה יש ביום רביעי?")
    looks = ToolCall(
        id="toolu_a",
        name="check_availability",
        input={"service_id": str(HAIRCUT), "date": "2027-06-02"},
    )

    await same_requests(chat, [asking(looks)], [said("אבדוק.")])


async def test_the_diary_a_yes_to_a_summary(salon: Changing) -> None:
    await salon.turn(ASKS, look(12), *wrote(read_back(10, 12, "נועה", CUSTOMER)))
    age(salon, 5)
    salon.inbound("כן")

    await same_requests(
        salon, [], [asking(create_call(10, 12, "נועה", CUSTOMER)), booked()]
    )


async def test_the_diary_a_try_that_had_looked_before_it_failed(
    salon: Changing,
) -> None:
    await books(salon)
    age(salon, 5)
    salon.inbound("ויש תור נוסף ביום שלישי?")

    await same_requests(salon, [look(12)], [said("אבדוק.")])


@pytest.fixture
def v2(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> SimpleChat:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return SimpleChat(
        throwaway,
        auth_users,
        engine,
        built[1].role,
        api_engine=api_engine,
        employees=TEAM,
    )


@pytest.mark.parametrize(
    ("words", "then"),
    [
        ("כמה זה עולה?", [said_v2("120 שקלים.")]),
        ("יאללה תקבעי", [approve(), said_v2("בסדר.")]),
    ],
)
async def test_the_second_receptionist_over_a_card(
    v2: SimpleChat, words: str, then: list[Any]
) -> None:
    await v2.card()
    v2.later()
    age(v2, 5)
    v2.inbound(words)

    await same_requests(v2, [], then)
