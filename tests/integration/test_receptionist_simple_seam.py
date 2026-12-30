"""The switch of the second receptionist (T344 step 1, the seam) on a real database.

v2 is not built: a turn that carries its settings fails closed, with no model call, and
is never answered by v1 under a switch that says v2. Without them the turn is v1's,
which the other receptionist tests pin. WhatsApp's and the simulation's callers have
their test in their own files."""

import logging
import uuid

import pytest
from aibos_api.modules.receptionist import Inbound, SimpleSettings, run_turn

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
from tests.integration.test_receptionist_turn import scope_for

__all__ = ["engine", "model", "rig", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

SIMPLE = SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000)


async def test_a_turn_with_v2s_settings_fails_closed_and_asks_no_model(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    conversation = await rig.start()

    inbound = Inbound(
        conversation_id=conversation,
        channel="playground",
        message_key=uuid.uuid4(),
        text="כמה עולה תספורת אישה?",
    )
    scope = scope_for(rig.app.state.session_factory, rig.user_a.id)
    with caplog.at_level(logging.WARNING, "aibos_api.modules.receptionist"):
        turn = await run_turn(scope, rig.llm, rig.a, inbound, simple=SIMPLE)
    assert (turn.state, turn.failure_code) == ("failed", "internal_error")
    assert rig.model.requests == []
    assert rig.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:internal_error",
    ]
    (record,) = [r for r in caplog.records if r.getMessage() == "turn failed"]
    assert record.__dict__["fields"]["error"] == "SimpleNotBuilt"


async def test_the_playground_reads_the_switch_when_it_claims_a_turn(rig: Rig) -> None:
    rig.app.state.settings = rig.app.state.settings.model_copy(
        update={"receptionist_v2": True}
    )
    conversation = await rig.start()
    found, _ = parse((await rig.send(conversation)).text)
    assert names(found) == ["failed"]
    assert found[0][1]["turn"]["failure_code"] == "internal_error"
    assert rig.model.requests == []
