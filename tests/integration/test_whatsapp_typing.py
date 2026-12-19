# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""She shows "typing…" while she writes (T326): the worker's turn on a throwaway
database with the fake messaging port. Pinned: one typing call per turn that asks the
model, for the NEWEST inbound message of the claim and BEFORE the model runs (criterion
1); a typing call that fails in any way changes nothing she says (2); no call on a turn
that asks no model: a paused chat, no model key, a message that is not text, a contact
limit (3). The Graph body, timeout and refusals are `test_channels_graph.py`'s."""

from dataclasses import replace
from typing import Any

import pytest
from aibos_api.modules.channels.port import MessagingCode, MessagingError
from aibos_api.modules.llm import ToolCall

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    ACCOUNT,
    LIMITS,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)

pytestmark = pytest.mark.anyio

HANDOFF = ToolCall(
    id="toolu_1",
    name="handoff_to_human",
    input={"reason": "customer_requested", "summary": "רוצה לדבר עם בן אדם"},
)


def watch_model(chat: Chat, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What the port had been called with at the moment each model call began."""
    seen: list[list[str]] = []
    send = chat.model.send

    async def spy(request: Any, model: str) -> Any:
        seen.append(list(chat.port.events))
        return await send(request, model)

    monkeypatch.setattr(chat.model, "send", spy)
    return seen


# --- criterion 1 --------------------------------------------------------------------


async def test_one_typing_call_for_the_newest_message_before_the_model_runs(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = watch_model(chat, monkeypatch)
    newest = chat.inbound("תספורת מחר", sent_ago=10)  # stored first, SENT last
    chat.inbound("היי", sent_ago=30)
    chat.inbound("רציתי לקבוע", sent_ago=20)
    chat.model.queue.append(said("איזו שעה?"))

    await chat.run()

    assert chat.port.typing == [(ACCOUNT, newest)]
    assert seen == [[f"typing:{newest}"]]  # before the model, and only that
    sent = chat.port.sent[0].provider_message_id
    assert chat.port.events == [f"typing:{newest}", f"send:{sent}"]
    assert chat.bodies() == ["איזו שעה?"]
    # A retried job finds nothing to answer: no model, no typing.
    await chat.run()
    assert len(chat.port.typing) == 1 and chat.asked() == 1


# --- criterion 2 --------------------------------------------------------------------


class Boom(Exception):
    pass


@pytest.mark.parametrize(
    "failure",
    [
        MessagingError(MessagingCode.REFUSED),
        MessagingError(MessagingCode.UNKNOWN),
        Boom("anything"),
        TimeoutError(),
    ],
)
async def test_a_typing_call_that_fails_does_not_change_her_reply(
    chat: Chat, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    calls: list[str] = []

    async def failing(account_id: str, message_id: str) -> None:
        calls.append(message_id)
        raise failure

    monkeypatch.setattr(chat.port, "show_typing", failing)
    chat.inbound("שלום")
    chat.model.queue.append(said("היי, איך אפשר לעזור?"))

    report = await chat.run()

    assert len(calls) == 1 and report.turns == 1 and chat.asked() == 1
    assert chat.bodies() == ["היי, איך אפשר לעזור?"]
    assert chat.events() == ["1:customer_message", "1:reply"]
    assert chat.outbound()[0].startswith("1.1:sent:")


async def test_the_ports_own_typing_failure_is_the_same(chat: Chat) -> None:
    chat.port.fail_typing_next(MessagingCode.UNKNOWN)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await chat.run()
    assert chat.bodies() == ["שלום לך"] and chat.port.typing == []


async def test_a_scripted_send_failure_is_still_the_sends_not_the_typing_calls(
    chat: Chat,
) -> None:
    chat.port.fail_next(MessagingCode.REFUSED)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await chat.run()
    assert len(chat.port.typing) == 1 and chat.port.sent == []
    assert chat.outbound() == ["1.1:failed:"]


# --- criterion 3 --------------------------------------------------------------------


async def test_no_typing_on_a_paused_chat(chat: Chat) -> None:
    chat.inbound("אני רוצה לדבר עם בן אדם")
    chat.model.queue += [asking(HANDOFF), said("העברתי לצוות", outcome="handed_off")]
    await chat.run()
    assert len(chat.port.typing) == 1  # the turn that handed off asked the model

    for body in ("יש מישהו?", "היי???"):
        chat.inbound(body)
        await chat.run(quiet_gap_seconds=0.0)

    assert len(chat.port.typing) == 1 and chat.bodies() == ["העברתי לצוות"]


async def test_no_typing_when_the_process_has_no_model(chat: Chat) -> None:
    chat.inbound("hello there")
    await chat.run(llm=None)
    assert chat.port.typing == [] and chat.bodies() != []  # the honest line went out


async def test_no_typing_for_a_message_that_is_not_text(chat: Chat) -> None:
    chat.inbound(None, kind="audio", handled="fixed_reply")
    report = await chat.run()
    assert report.closed_turns == 1 and chat.asked() == 0
    assert chat.port.typing == [] and len(chat.port.sent) == 1


async def test_no_typing_while_a_contact_limit_holds_her_back(chat: Chat) -> None:
    few = replace(LIMITS, turns_per_window=1)
    chat.inbound("שאלה ראשונה")
    chat.model.queue.append(said("תשובה"))
    await chat.run(limits=few, quiet_gap_seconds=0.0)
    assert len(chat.port.typing) == 1

    chat.inbound("שאלה שנייה")
    await chat.run(limits=few, quiet_gap_seconds=0.0)

    assert chat.asked() == 1  # the window is full: no model call
    assert len(chat.port.typing) == 1
