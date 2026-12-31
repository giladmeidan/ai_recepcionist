"""Playing one scenario (T306 D4, D5, D6): the text runner.

THE CHAT. A scenario's chat is made for it by `receptionist.start_simulation_chat`, on
the run's snapshot (a stored draft or a published version), under an id made from the
run and the scenario (`chat_id`), so a retried job finds its own chat. Each customer
line is one `Inbound` on the channel `simulation`, claimed and answered by the same core
as the playground's and WhatsApp's (`begin_turn_as_job`, `finish_turn(as_job=True)`):
the tools, the policy checks and the logging are the receptionist's own, and the model
proposes while code decides. A line's key is made from the chat and the line's number,
so a line that has an ending is not asked again.

THE WORLD. The run's frozen clock is the clock of every turn (so "today" is the same for
every scenario and every retry). When booking is on, the scenario has a calendar of its
own, in memory (`FakeCalendar.for_simulation`, the only one `create_booking` accepts in
a simulation chat, ADR-036 decision 8): empty, busy all day on the scenario's day, or
failing every `create_event`. Nothing here reaches a real calendar.

THE JUDGMENT is `checks.run_checks` over what the chat left (turns, actions, rows). The
cost of a scenario is the sum of its chat's `llm_calls` rows, the same rows
`persisting_sinks` wrote.

MODES. Text: each line is one `Inbound`. WhatsApp (`whatsapp.py`, ADR-036 decision 5):
the same core and chat, but every input is folded by the channel's own `fold` (the first
message of a scenario is a burst of two, one turn; a choice she offered is a tap), the
contact carries a verified invented phone, and her replies are rendered on the read, not
here. A tap is an extra turn before the line it precedes, so the turn of the customer's
"yes" is not always the line's number: the checks are given the turn it really was."""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import text

from aibos_api.core.jobs.port import SideScope
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCode,
    CalendarPort,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import SinkBinder
from aibos_api.modules.receptionist import (
    Contact,
    Inbound,
    SimpleSettings,
    begin_turn_as_job,
    finish_turn,
    read_events,
    start_simulation_chat,
    turn_views,
)
from aibos_api.modules.receptionist.models import TurnView
from aibos_api.modules.simulation import whatsapp
from aibos_api.modules.simulation.checks import (
    BookingRow,
    Check,
    Evidence,
    run_checks,
    stored_checks,
)
from aibos_api.modules.simulation.scenarios import Scenario
from aibos_api.modules.snapshots.document import SnapshotDocument

__all__ = ["Played", "chat_id", "play", "stored_checks"]

_NAMESPACE: Final = uuid.UUID("5b1c0f6e-7a3d-4e29-9c41-3d8e2a7f6b10")
# Calls of `create_event` that fail in a `fail_create` scenario: more than a turn makes.
_FAILURES: Final = 50


@dataclass(frozen=True)
class Played:
    """What a scenario left: its chat, what it cost (USD) and its checks."""

    conversation: uuid.UUID
    cost: Decimal
    checks: list[Check]


def chat_id(run_id: uuid.UUID, scenario_key: str) -> uuid.UUID:
    """The id of the scenario's chat: the same for every attempt of the job."""
    return uuid.uuid5(_NAMESPACE, f"{run_id}|{scenario_key}")


def _line_key(conversation: uuid.UUID, number: int) -> uuid.UUID:
    return uuid.uuid5(conversation, f"line|{number}")


def calendar_of(scenario: Scenario) -> CalendarPort | None:
    """The scenario's own calendar, or none when booking is off."""
    if not scenario.booking:
        return None
    busy: list[BusyInterval] = []
    if scenario.calendar == "busy_day":
        assert scenario.busy_on is not None and scenario.start is not None
        busy = [_whole_day(scenario.busy_on, scenario.start)]
    calendar = FakeCalendar.for_simulation(busy=busy)
    if scenario.calendar == "fail_create":
        calendar.fail("create_event", CalendarCode.UNAVAILABLE, times=_FAILURES)
    return calendar


def _whole_day(day: date, like: datetime) -> BusyInterval:
    """Busy from local midnight to the next, in the zone of `like`."""
    assert like.tzinfo is not None
    first = datetime.combine(day, time.min, tzinfo=like.tzinfo)
    return BusyInterval(
        first.astimezone(UTC),
        datetime.combine(
            day + timedelta(days=1), time.min, tzinfo=like.tzinfo
        ).astimezone(UTC),
    )


_BOOKINGS = text(
    "select id, service_id, starts_at from public.bookings "
    "where business_id = :b and conversation_id = :c order by created_at, id"
)
_IDS = {
    "messages": "select id from public.messages_taken",
    "handoffs": "select id from public.handoffs",
    "leads": "select id from public.leads",
}
_COST = text(
    "select coalesce(sum(cost_usd), 0) from public.llm_calls "
    "where business_id = :b and conversation_id = :c"
)


async def play(
    side: SideScope,
    llm: SinkBinder,
    business_id: uuid.UUID,
    run_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    scenario: Scenario,
    clock_at: datetime,
    document: SnapshotDocument,
    mode: str,
    *,
    deadline_seconds: float = 90.0,
    simple: SimpleSettings | None = None,
) -> Played:
    """Play the scenario's lines in a chat of its own, then judge what is stored. A
    line whose turn did not reply ends the play (the rest would answer a conversation
    that is not there); `turns_replied` names it. Raises `AppError` `turn_in_progress`
    when a dead attempt's turn is still fresh: the queue retries later."""
    is_whatsapp = mode == "whatsapp"
    async with side() as session:
        chat = await start_simulation_chat(
            session,
            business_id,
            snapshot_id,
            conversation_id=chat_id(run_id, scenario.key),
        )
    calendar = calendar_of(scenario)
    contact = Contact(phone=whatsapp.SIMULATED_PHONE) if is_whatsapp else None
    turns: list[TurnView] = []  # the chat's turns so far, as stored
    number = 0  # the turn being played; also the key of its input
    yes_turn = scenario.confirm_turn
    tapped = False

    async def turn(text_: str, sources: tuple[str, ...] = ()) -> TurnView:
        nonlocal number
        number += 1
        inbound = Inbound(
            conversation_id=chat.conversation_id,
            channel="simulation",
            message_key=_line_key(chat.conversation_id, number),
            text=text_,
            contact=contact,
            sources=sources,
            # T344 (v2): the next line is written after the reply, never before it.
            reply_seen=simple is not None,
        )
        async with side() as session:
            begun = await begin_turn_as_job(session, business_id, inbound)
        if begun.stored is not None:
            view = begun.stored  # this input was answered by an earlier attempt
        else:
            view = await finish_turn(
                side,
                llm,
                begun,
                clock=lambda: clock_at,
                deadline_seconds=deadline_seconds,
                calendar=calendar,
                as_job=True,
                simple=simple,
            )
        turns.append(view)
        return view

    for line_number, line in enumerate(scenario.lines, start=1):
        if (
            is_whatsapp
            and line_number > 1
            and not tapped
            and scenario.start is not None
        ):
            tap = whatsapp.tap_for(turns[-1], scenario.start.strftime("%H:%M"))
            if tap is not None:
                tapped = True
                folded = whatsapp.tapped(
                    chat.conversation_id, number + 1, tap, turns, clock_at
                )
                view = await turn(folded.text, folded.sources)
                if view.state != "replied":
                    break
        if is_whatsapp and line_number == 1:
            folded = whatsapp.burst(chat.conversation_id, number + 1, line, clock_at)
            view = await turn(folded.text, folded.sources)
        elif is_whatsapp:
            folded = whatsapp.plain(chat.conversation_id, number + 1, line, clock_at)
            view = await turn(folded.text, folded.sources)
        else:
            view = await turn(line)
        if line_number == scenario.confirm_turn:
            yes_turn = view.turn
        if view.state != "replied":
            break
    scenario = replace(scenario, confirm_turn=yes_turn)
    evidence = await _evidence(side, business_id, chat.conversation_id)
    async with side() as session:
        cost = Decimal(
            (
                await session.execute(
                    _COST, {"b": business_id, "c": chat.conversation_id}
                )
            ).scalar_one()
        )
    return Played(chat.conversation_id, cost, run_checks(scenario, document, evidence))


async def _evidence(
    side: SideScope, business_id: uuid.UUID, conversation: uuid.UUID
) -> Evidence:
    """The chat's turns and the ids of the rows its tools wrote, read in one short
    transaction after the last turn."""
    async with side() as session:
        events = await read_events(session, business_id, conversation)
        params = {"b": business_id, "c": conversation}
        bookings = [
            BookingRow(r.id, r.service_id, r.starts_at)
            for r in await session.execute(_BOOKINGS, params)
        ]
        ids: dict[str, frozenset[uuid.UUID]] = {}
        for name, select in _IDS.items():
            found = await session.execute(
                text(f"{select} where business_id = :b and conversation_id = :c"),
                params,
            )
            ids[name] = frozenset(r.id for r in found)
    return Evidence(
        turns=turn_views(events),
        bookings=bookings,
        messages=ids["messages"],
        handoffs=ids["handoffs"],
        leads=ids["leads"],
    )
