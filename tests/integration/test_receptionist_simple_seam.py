"""The switch of the second receptionist (T344) on a real database: a turn that
carries v2's settings is v2's, and the playground reads the switch when it claims a
turn. Without them the turn is v1's, which the other receptionist tests pin. What v2
does is `test_receptionist_simple_turn.py`; WhatsApp's and the simulation's callers
have their tests in their own files."""

import uuid

import pytest
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist import (
    SIMPLE_PROMPT_VERSION,
    Inbound,
    SimpleSettings,
    run_turn,
)

from tests.integration.test_receptionist_routes import (
    Rig,
    engine,
    model,
    names,
    parse,
    rig,
    throwaway,
    throwaway_db,
)
from tests.integration.test_receptionist_turn import answer, scope_for

__all__ = ["engine", "model", "rig", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

SIMPLE = SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000)


async def test_a_turn_with_v2s_settings_is_v2s(rig: Rig) -> None:
    conversation = await rig.start()
    inbound = Inbound(
        conversation_id=conversation,
        channel="playground",
        message_key=uuid.uuid4(),
        text="כמה עולה תספורת אישה?",
    )
    scope = scope_for(rig.app.state.session_factory, rig.user_a.id)
    rig.model.queue.append(scripted_reply(answer("120 שקלים.", facts=())))

    turn = await run_turn(scope, rig.llm, rig.a, inbound, simple=SIMPLE)

    assert turn.state == "replied"
    (request,) = rig.model.requests
    assert (request.prompt_version, request.effort) == (SIMPLE_PROMPT_VERSION, "high")


async def test_the_playground_keeps_no_v2_fact_with_the_switch_off(rig: Rig) -> None:
    conversation = await rig.start()
    rig.model.queue.append(scripted_reply(answer("120 שקלים.", facts=())))

    found, _ = parse((await rig.send(conversation)).text)

    assert names(found)[-1] == "done"
    assert rig.sql(
        "select count(*) from public.conversation_events "
        f"where conversation_id = '{conversation}' and payload ? 'reply_seen'"
    ) == ["0"]


async def test_the_playground_reads_the_switch_when_it_claims_a_turn(rig: Rig) -> None:
    rig.app.state.settings = rig.app.state.settings.model_copy(
        update={"receptionist_v2": True}
    )
    conversation = await rig.start()
    rig.model.queue.append(scripted_reply(answer("120 שקלים.", facts=())))

    found, _ = parse((await rig.send(conversation)).text)

    assert names(found)[-1] == "done"  # v2's reply arrives whole
    assert "text" not in names(found)
    assert rig.model.requests[0].prompt_version == SIMPLE_PROMPT_VERSION
    # The playground's word that the customer had the last reply.
    assert rig.sql(
        "select payload->>'reply_seen' from public.conversation_events "
        f"where conversation_id = '{conversation}' and kind = 'customer_message'"
    ) == ["true"]
