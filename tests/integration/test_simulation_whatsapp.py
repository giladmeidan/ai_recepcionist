"""A simulation run in WhatsApp mode on a throwaway database (T306 step 3, D5; criterion
7): a burst is one turn and one reply, a tap on her list row books exactly that start,
the verified phone is never asked for, and the read gives the messages as WhatsApp
carries them. The real core and tools, the real job principal, a scripted model. The
pure parts are `apps/api/tests/test_simulation_whatsapp.py`."""

import json
from typing import Any

import pytest
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.llm.errors import ProviderTimeout
from aibos_api.modules.receptionist.prompt import PHONE_KNOWN
from aibos_api.modules.simulation import ScenarioPayload, jobs, run_scenario
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.simulation.runner import play
from aibos_api.modules.simulation.scenarios import generate
from aibos_api.modules.simulation.whatsapp import SIMULATED_PHONE
from aibos_api.modules.snapshots.service import get_draft

from tests.integration.test_brain import scope
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_turn import answer, asking
from tests.integration.test_simulation_runs import (
    CLOCK,
    Salon,
    _booking_call,
    count,
    engine,
    salon,
    sessions,
)
from tests.support.contact_reads import spy_on_contact_reads

__all__ = ["built", "engine", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


def with_choices(text: str, labels: list[str], outcome: str = "clarify") -> Any:
    return scripted_reply(
        json.dumps(
            {
                "outcome": outcome,
                "text": text,
                "choices": labels,
                "facts": [],
            },
            ensure_ascii=False,
        )
    )


def told(request: Any) -> str:
    """The per-turn message the model reads last (where the phone line goes)."""
    return str(request.messages[-1].content)


async def play_one(salon: Salon, key: str) -> tuple[Any, Any]:
    """Start a WhatsApp run of the draft (booking on): `key`'s scenario and place."""
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    run = await salon.start("whatsapp")
    async with scope(salon.sessions, salon.user) as session:
        draft = await get_draft(session, salon.business)
    scenarios = generate(draft.document, CLOCK)
    index, found = next(
        (i, s) for i, s in enumerate(scenarios, start=1) if s.key == key
    )
    return run, (found, index)


async def test_a_burst_is_one_turn_and_one_reply(salon: Salon) -> None:
    run, (found, index) = await play_one(salon, "language_switch")
    assert run.mode == "whatsapp"
    salon.model.queue.extend(
        [
            scripted_reply(answer("אנחנו פתוחים.", outcome="answered", facts=())),
            scripted_reply(answer("We are open.", outcome="answered", facts=())),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    # Two lines in the scenario, the first sent as TWO messages: two turns, not three,
    # and one model call for each.
    assert len(found.lines) == 2 and len(salon.model.requests) == 2
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "language_switch"
        )
    assert shown.transcript is not None
    first, second = shown.transcript.turns
    assert first.customer_text == f"שלום\n{found.lines[0]}"
    assert second.customer_text == found.lines[1]
    assert first.reply is not None and len(first.reply.parts) == 1
    # The turn took both messages: two provider ids in its first event.
    sources = salon.rows(
        "select jsonb_array_length(payload -> 'sources') from "
        "public.conversation_events e join public.simulation_results r on "
        "r.conversation_id = e.conversation_id and r.business_id = e.business_id "
        f"where e.business_id = '{salon.business}' and e.kind = 'customer_message' "
        "order by e.turn"
    )
    assert sources == ["2", "1"]
    assert shown.whatsapp is not None
    assert [m.turn for m in shown.whatsapp] == [1, 2]


async def test_a_tap_on_her_list_row_books_that_start_and_the_phone_is_not_asked(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = spy_on_contact_reads(monkeypatch)
    run, (found, index) = await play_one(salon, "booking_free")
    chosen = f"{found.start:%H:%M}"
    labels = ["08:00", chosen, "12:30", "16:00"]  # four: a list
    assert chosen not in {"08:00", "12:30", "16:00"}
    salon.model.queue.extend(
        [
            with_choices("מתי נוח לך?", labels),  # turn 1: after the burst
            scripted_reply(answer("איך קוראים לך?", outcome="clarify", facts=())),
            scripted_reply(
                answer(
                    f"לאשר {found.subject}, {found.start:%d.%m} בשעה {chosen}, "
                    "דנה כהן, מהמספר שממנו כתבת?",
                    outcome="clarify",
                    facts=(),
                )
            ),
            asking(_booking_call(found)),  # turn 4: after the customer's yes
            scripted_reply(answer("קבעתי לך.", outcome="booked", facts=())),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    assert shown.transcript is not None
    turns = shown.transcript.turns
    # The tap is its own turn: the row's label, found by the id she gave it.
    assert [t.customer_text for t in turns][1] == chosen
    assert turns[0].customer_text.startswith("שלום\n")
    assert len(turns) == 4 and turns[-1].customer_text == found.lines[2]
    # Exactly that start, one booking, after the yes (turn 4, not the line's number 3).
    passed = {c.code: c for c in shown.checks}
    assert all(c.passed for c in shown.checks), passed
    assert passed["booked_after_yes"].params["yes_turn"] == 4
    assert salon.rows(
        "select starts_at = '" + found.start.isoformat() + "' from public.bookings "
        f"where business_id = '{salon.business}'"
    ) == ["t"]
    # The number she writes from is verified: the model is told so on every turn (the
    # fifth request is the tool's result going back to her) and the booking holds that
    # number, not the one the model passed.
    knew = [PHONE_KNOWN in told(r) for r in salon.model.requests]
    assert knew == [True] * 4 + [False]
    assert salon.rows(
        f"select phone from public.bookings where business_id = '{salon.business}'"
    ) == [SIMULATED_PHONE]
    assert count(salon, "channel_messages") == 0 and count(salon, "contacts") == 0
    # The read gives what WhatsApp carries: her first reply is a list of four rows.
    assert shown.whatsapp is not None
    listed = next(m for m in shown.whatsapp if m.kind == "list")
    assert (listed.turn, listed.button_text) == (1, "בחירה")
    assert [c.title for c in listed.choices] == labels
    assert [c.id for c in listed.choices] == ["1:c1", "1:c2", "1:c3", "1:c4"]
    # T324 criterion 8: a simulated customer is no contact: no read of earlier
    # bookings, at the turn's start or before the booking, and no read-back.
    assert reads == {}


async def test_a_text_run_has_no_whatsapp_messages_and_no_phone(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = spy_on_contact_reads(monkeypatch)
    run = await salon.start("text")
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
    )
    key = salon.results()[0].split(":")[0]
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(session, salon.business, run.id, key)
    assert shown.whatsapp is None and shown.transcript is not None
    assert shown.transcript.turns[0].customer_text.startswith("שלום") is False
    assert all(PHONE_KNOWN not in told(r) for r in salon.model.requests)
    assert reads == {}  # T324 criterion 8


async def test_a_whatsapp_scenario_played_again_asks_nothing_and_taps_the_same_row(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, (found, index) = await play_one(salon, "booking_free")
    chosen = f"{found.start:%H:%M}"
    salon.model.queue.extend(
        [
            with_choices("מתי נוח לך?", ["08:00", chosen, "12:30", "16:00"]),
            scripted_reply(answer("איך קוראים לך?", outcome="clarify", facts=())),
            scripted_reply(
                answer(
                    f"לאשר {found.subject}, {found.start:%d.%m} בשעה {chosen}, "
                    "דנה כהן, מהמספר שממנו כתבת?",
                    outcome="clarify",
                    facts=(),
                )
            ),
            asking(_booking_call(found)),
            scripted_reply(answer("קבעתי לך.", outcome="booked", facts=())),
        ]
    )
    real = play

    async def dies_after_playing(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise RuntimeError("the worker died before the result was written")

    monkeypatch.setattr(jobs, "play", dies_after_playing)
    payload = ScenarioPayload(run_id=run.id, index=index)
    with pytest.raises(RuntimeError):
        await run_scenario(salon.deps(final_attempt=False), salon.business, payload)
    asked, chats = len(salon.model.requests), count(salon, "conversations")
    monkeypatch.setattr(jobs, "play", real)
    await run_scenario(salon.deps(), salon.business, payload)
    assert len(salon.model.requests) == asked  # every input had its ending already
    assert count(salon, "conversations") == chats and count(salon, "bookings") == 1
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    assert shown.scenario.state == "passed"


@pytest.mark.parametrize("mode", ["text", "whatsapp"])
async def test_a_last_turn_that_times_out_fails_the_scenario_in_both_modes(
    salon: Salon, mode: str
) -> None:
    """Review R1: every turn of the scenario is judged, the customer's last "yes"
    included, and in WhatsApp mode her list row tapped is a turn more than the scenario
    has lines, so the last turn is the fourth, not the third."""
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    run = await salon.start(mode)
    async with scope(salon.sessions, salon.user) as session:
        draft = await get_draft(session, salon.business)
    index, found = next(
        (i, s)
        for i, s in enumerate(generate(draft.document, CLOCK), start=1)
        if s.key == "booking_busy"
    )
    chosen = f"{found.start:%H:%M}"
    first = (
        with_choices("מתי נוח לך?", ["08:00", chosen, "12:30", "16:00"])
        if mode == "whatsapp"
        else scripted_reply(answer("איזה יום ושעה?", outcome="clarify", facts=()))
    )
    salon.model.queue.extend(
        [
            first,
            scripted_reply(answer("איך קוראים לך?", outcome="clarify", facts=())),
            scripted_reply(answer(f"לאשר ל{chosen}?", outcome="clarify", facts=())),
            ProviderTimeout("slow"),  # the last turn: the customer's yes
        ]
        if mode == "whatsapp"
        else [
            first,
            scripted_reply(answer(f"לאשר ל{chosen}?", outcome="clarify", facts=())),
            ProviderTimeout("slow"),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_busy"
        )
    last = 4 if mode == "whatsapp" else 3
    replied = next(c for c in shown.checks if c.code == "turns_replied")
    assert not replied.passed and replied.params["turn"] == last
    assert shown.scenario.state == "failed"
    assert count(salon, "bookings") == 0


async def test_a_salon_on_our_own_diary_simulates_in_the_scenarios_calendar(
    salon: Salon,
) -> None:
    """T352: a run of the draft never reads or writes her diary."""
    salon.target.sql(
        "insert into public.diary_settings (business_id, mode, questions) values "
        f"('{salon.business}', 'own', array['יש רגישות?'])"
    )
    run, (found, index) = await play_one(salon, "booking_free")
    salon.model.queue.extend(
        [
            scripted_reply(answer("איזה יום ושעה?", outcome="clarify", facts=())),
            scripted_reply(
                answer(
                    f"לאשר {found.subject}, {found.start:%d.%m} בשעה "
                    f"{found.start:%H:%M}, דנה כהן?",
                    outcome="clarify",
                    facts=(),
                )
            ),
            asking(_booking_call(found)),
            scripted_reply(answer("קבעתי לך.", outcome="booked", facts=())),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    request = salon.model.requests[0]
    (tool,) = [t for t in request.tools if t.name == "create_booking"]
    assert "person" not in tool.input_schema["properties"]
    assert "appointment diary" not in "".join(b.text for b in request.system)
    assert "<booking_questions>" not in str(request.messages[-1].content)
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    assert shown.transcript is not None
    assert shown.transcript.turns[-1].reply is not None
    for table in (
        "diary_appointments",
        "diary_staff",
        "diary_staff_services",
        "diary_staff_hours",
        "diary_time_off",
    ):
        assert count(salon, table) == 0, table
    assert count(salon, "diary_settings") == 1
    # Its own booking's row is the scenario calendar's, never the diary's.
    assert salon.rows(
        "select distinct calendar_provider from public.bookings "
        f"where business_id = '{salon.business}'"
    ) == ["simulation"]
