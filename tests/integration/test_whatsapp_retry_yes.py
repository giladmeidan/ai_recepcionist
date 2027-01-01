# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""A "כן" whose turn met a fault (T381 criterion 4): the try that follows does exactly
what it was a yes to, once, or asks again. Typed and tapped; a booking on the demo
calendar and in our own diary, and a move and a cancellation there.

THROWAWAY ONLY. The worker's real turn, the fake port, a scripted model; the stored
rows are aged instead of waiting."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.channels.faults import RetryPolicy
from aibos_api.modules.channels.port import TextMessage
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist import turn as turn_module

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_diary import (
    ASKS,
    CUSTOMER,
    Salon,
    result_of,
    wrote,
)
from tests.integration.test_whatsapp_diary_change import (  # noqa: F401
    Changing,
    asked_to_move,
    at,
    booked,
    books,
    cancelling,
    create_call,
    kept,
    leaves_a_message,
    look,
    moves,
    moving,
    read_back,
    salon,
    stands,
)
from tests.integration.test_whatsapp_retry import (
    HOLDING,
    TEAM,
    age,
    down,
    endings,
    handoffs,
    turn,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    ELEVEN,
    Chat,
    api_engine,
    booking,
    chat,
    engine,
    read_back_of,
    said,
    tap_yes,
    with_buttons,
    yes_button,
)

pytestmark = pytest.mark.anyio

FAULTS = RetryPolicy()
BOOKED = "התור נקבע: שלישי 1.6 בשעה 10:00."


def bookings(chat: Chat) -> int:
    return chat.number(
        f"select count(*) from public.bookings where business_id = '{chat.business}'"
    )


async def faulted(chat: Chat, times: int = 2) -> None:
    """The turn for what is unanswered fails `times` times."""
    for _ in range(times):
        chat.model.queue.append(down())
        report = await turn(chat)
        assert chat.model.queue == [] and report.deferred_seconds is not None
        age(chat, report.deferred_seconds + 0.5)


async def asked_to_book(chat: Chat, reply: Any = None) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(reply or with_buttons(read_back_of(10)))
    await turn(chat)
    age(chat, 60)


# --- a booking on the demo calendar ---------------------------------------------------


async def test_a_typed_yes_books_once_on_the_try_after_the_fault(chat: Chat) -> None:
    await asked_to_book(chat)
    chat.inbound("כן")
    await faulted(chat)
    assert bookings(chat) == 0

    chat.model.queue += [asking(booking()), said(BOOKED, outcome="booked")]
    report = await turn(chat)

    assert report.deferred_seconds is None and bookings(chat) == 1
    assert chat.bodies()[-2:] == [HOLDING, BOOKED]
    assert handoffs(chat) == []


async def test_a_tapped_yes_books_once_on_the_try_after_the_fault(chat: Chat) -> None:
    await asked_to_book(chat)
    tap_yes(chat, yes_button(chat))
    await faulted(chat)

    chat.model.queue += [asking(booking()), said(BOOKED, outcome="booked")]
    await turn(chat)

    assert bookings(chat) == 1 and chat.bodies()[-1] == BOOKED


async def test_a_tap_on_an_older_read_back_is_still_no_yes_after_a_fault(
    chat: Chat,
) -> None:
    await asked_to_book(chat)
    old_yes = yes_button(chat)
    chat.inbound("ויש ב-11:00?")
    chat.model.queue.append(with_buttons(read_back_of(11)))
    await turn(chat)
    age(chat, 60)
    tap_yes(chat, old_yes)
    await faulted(chat)

    chat.model.queue += [asking(booking(start=ELEVEN)), with_buttons(read_back_of(11))]
    await turn(chat)

    assert bookings(chat) == 0
    assert result_of(chat)["error"] == "not_a_yes"


async def test_a_yes_followed_by_a_no_while_she_waited_books_nothing(
    chat: Chat,
) -> None:
    await asked_to_book(chat)
    chat.inbound("כן")
    await faulted(chat, 1)
    chat.inbound("רגע, לא. תשכחו מזה", age=5)

    chat.model.queue += [asking(booking()), said("בסדר, לא קבעתי.")]
    await turn(chat)

    assert bookings(chat) == 0
    assert result_of(chat)["status"] == "error"


async def test_the_fault_after_the_booking_asks_a_person_and_books_no_more(
    chat: Chat,
) -> None:
    await asked_to_book(chat)
    chat.inbound("כן")
    chat.model.queue += [asking(booking()), down()]
    report = await turn(chat)

    assert report.deferred_seconds is None and bookings(chat) == 1
    assert handoffs(chat) == ["receptionist_failed"] and chat.bodies()[-1] == TEAM


async def test_a_bare_number_still_answers_the_numbered_list_after_a_fault(
    chat: Chat,
) -> None:
    long = [f"ביום שלישי בבוקר בשעה {hour}:00" for hour in (9, 10, 11, 12)]
    chat.inbound("מתי אפשר?")
    chat.model.queue.append(scripted_choices("מתי נוח?", long))
    await turn(chat)
    assert isinstance(chat.port.sent[-1].message, TextMessage)  # numbered text
    age(chat, 60)
    chat.inbound("2")
    await faulted(chat)

    chat.model.queue.append(said("מצוין."))
    await turn(chat)

    assert long[1] in str(chat.model.requests[-1].messages[-1].content)


def scripted_choices(text: str, choices: list[str]) -> Any:
    return scripted_reply(
        json.dumps(
            {"outcome": "clarify", "text": text, "choices": choices, "facts": []},
            ensure_ascii=False,
        )
    )


# --- our own diary: a booking, a move, a cancellation ---------------------------------


async def test_the_diary_s_yes_books_once_on_the_try_after_the_fault(
    salon: Changing,
) -> None:
    await salon.turn(ASKS, look(12), *wrote(read_back(10, 12, "נועה", CUSTOMER)))
    age(salon, 5)
    salon.inbound("כן")
    await faulted(salon)
    assert stands(salon) == []

    salon.model.queue += [
        asking(create_call(10, 12, "נועה", CUSTOMER)),
        booked(),
    ]
    await turn(salon)

    assert stands(salon) == ["12 10 נועה booked"] and handoffs(salon) == []


def once(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """The next call of `turn.<name>` runs out of time before it does anything."""
    real = getattr(turn_module, name)
    calls: list[int] = []

    async def late(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError
        return await real(*args, **kwargs)

    monkeypatch.setattr(turn_module, name, late)


async def change_yes_meets_a_fault(
    salon: Salon,
    monkeypatch: pytest.MonkeyPatch,
    say: str = "כן",
    *,
    tapped: bool = False,
) -> int:
    """The yes's turn fails before the diary is asked; the try makes the change."""
    once(monkeypatch, "confirm_pending_change")
    if tapped:
        tap_yes(salon, yes_button(salon))
    else:
        salon.inbound(say)
    report = await turn(salon)
    assert report.deferred_seconds is not None and endings(salon)[-1] == (
        "turn_timeout retry"
    )
    asked = len(salon.model.requests)
    salon.delivered(90)  # type: ignore[attr-defined]
    age(salon, report.deferred_seconds + 0.5)
    await turn(salon)
    return len(salon.model.requests) - asked


async def test_a_move_s_yes_moves_once_on_the_try_after_the_fault(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    await books(salon)
    await asked_to_move(salon, 12)

    asked = await change_yes_meets_a_fault(salon, monkeypatch)

    assert asked == 0 and stands(salon) == ["12 12 נועה booked"]
    assert moves(salon) == 1
    assert salon.bodies()[-1].startswith("התור הועבר")


async def test_a_cancellation_s_yes_cancels_once_on_the_try_after_the_fault(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    await books(salon)
    await salon.turn("לבטל את התור", cancelling(), said("בשמחה."))

    asked = await change_yes_meets_a_fault(salon, monkeypatch, "כן לבטל")

    assert asked == 0 and stands(salon) == ["12 10 נועה cancelled"]
    assert moves(salon) == 1


async def test_a_move_cut_after_the_diary_was_asked_is_never_tried_again(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aibos_api.modules.tools import diary_change

    await books(salon)
    await asked_to_move(salon, 12)

    async def late(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError

    # The attempt is marked in the chat, then the diary is asked.
    monkeypatch.setattr(diary_change, "_record", late)
    salon.inbound("כן")
    report = await turn(salon)

    assert report.deferred_seconds is None
    assert handoffs(salon) == ["receptionist_failed"]
    monkeypatch.undo()
    asked = len(salon.model.requests)
    age(salon, 600)
    await turn(salon)
    assert len(salon.model.requests) == asked and moves(salon) <= 1


async def test_a_tapped_yes_moves_once_on_the_try_after_the_fault(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    await books(salon)
    await asked_to_move(salon, 12)

    asked = await change_yes_meets_a_fault(salon, monkeypatch, tapped=True)

    assert asked == 0 and stands(salon) == ["12 12 נועה booked"]
    assert moves(salon) == 1


async def test_a_tapped_yes_cancels_once_on_the_try_after_the_fault(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    await books(salon)
    await salon.turn("לבטל את התור", cancelling(), said("בשמחה."))

    asked = await change_yes_meets_a_fault(salon, monkeypatch, tapped=True)

    assert asked == 0 and stands(salon) == ["12 10 נועה cancelled"]
    assert moves(salon) == 1


async def test_a_summary_of_a_try_that_failed_is_not_what_a_yes_answers(
    salon: Changing, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The try proposed 13:00 and ran out of time before she was told; the next one
    proposed 12:00, and the yes is to what she was sent."""
    await books(salon)
    age(salon, 5)
    real = salon.model.send
    calls: list[int] = []

    async def hangs_after_the_proposal(request: Any, model: str) -> Any:
        calls.append(1)
        if len(calls) == 2:
            await asyncio.sleep(30)
        return await real(request, model)

    monkeypatch.setattr(salon.model, "send", hangs_after_the_proposal)
    salon.inbound("להזיז?")
    salon.model.queue += [moving(at(13))]
    report = await turn(salon, turn_deadline_seconds=3.0)
    assert report.deferred_seconds is not None and moves(salon) == 0
    assert endings(salon)[-1] == "turn_timeout retry"
    age(salon, report.deferred_seconds + 0.5)
    salon.model.queue += [moving(at(12)), said("בשמחה.")]
    await turn(salon)
    age(salon, 60)

    await salon.turn("כן")

    assert stands(salon) == ["12 12 נועה booked"] and moves(salon) == 1


async def test_a_message_held_in_a_failed_try_is_still_held_on_the_next(
    salon: Changing,
) -> None:
    """She was never told to ask for it: the next try saves no message either."""
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    age(salon, 5)
    salon.inbound("אפשר לבטל את התור שלי היום?")
    salon.model.queue += [leaves_a_message(), down()]
    report = await turn(salon)
    assert report.deferred_seconds is not None
    age(salon, report.deferred_seconds + 0.5)
    salon.model.queue += [leaves_a_message(), said("לרשום הודעה לצוות?")]

    await turn(salon)

    assert result_of(salon)["error"] == "message_not_asked"
    assert kept(salon, "messages_taken") == 0
