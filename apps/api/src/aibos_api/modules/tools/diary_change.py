"""A customer moves or cancels an appointment the receptionist booked in our own diary
(T353). The model may only ask (`propose_change`, which changes nothing); code writes
the summary (`diary_change_words`), reads the yes and makes the change
(`confirm_change`).

WHOSE. Only an appointment whose `bookings` row carries the writing chat's own contact,
read from the conversation row in the statement that reads the rows (`OWN_SQL`), in
provider `diary`, not simulated. The model names a number of the list the turn showed,
never an id; a typed name, number or time finds nothing.

WHAT STANDS is the diary's to say: the rows are read whatever their old time, and the
diary is asked which are still booked and ahead (`present_appointments`).

THE SUMMARY'S OWN NUMBER is the `seq` of the chat event that keeps it (`CHANGE`): the
caller's `leave` writes `outcome.change` under that key. A yes counts only for the
summary her last reply ends with, and the succeeded invocation's key holds that
number, so moving there and back is two changes and one yes twice is one.

THE WRITE. It is marked in the chat before the diary is asked (`ATTEMPT`), so a turn
that takes the same yes again after a stop only reads: it never writes twice, also where
the desk has put the appointment back. No transaction is open during a port call. The
diary checks every rule again under its lock and returns success for a change already
made, so stopping an old yes is this layer's job (above). An unknown result is read back
and never written again.
"Moved" or "cancelled" is said only where the diary shows it. Records: the invocation,
the `action` event (the caller's `leave`) and the diary's own audit event; no usage row.

`bookings` is never changed: its row keeps the time that was booked."""

import datetime
import hashlib
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Any, Final, Literal, NamedTuple

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    CalendarPort,
    OwnAppointment,
    PeopleCalendarPort,
    PeopleRefused,
    PersonBooking,
    TeamMember,
    TreatmentAsk,
    knows_people,
)
from aibos_api.modules.tools.booking import (
    CALENDAR_CALL_SECONDS,
    Enter,
    Leave,
    Scope,
    _invalid_fields,
    _shielded,
)
from aibos_api.modules.tools.common import MAX_ALTERNATIVES, bounded
from aibos_api.modules.tools.contact_bookings import MAX_LISTED
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    CalendarTool,
    Change,
    Text,
    ToolContext,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
)
from aibos_api.modules.tools.diary_booking import (
    DiaryPlan,
    Offer,
    _matching,
    _named,
    _refusal,
    diary_hints,
    other_times,
    taken_extra,
    taken_read,
)
from aibos_api.modules.tools.diary_change_words import (
    asks_for_change,
    done_text,
    reads_yes,
    refusal_text,
    shown_language,
    standing_text,
)
from aibos_api.modules.tools.message_wish import message_wished_of_change, plain_no
from aibos_api.modules.tools.person_wish import person_wished
from aibos_api.modules.tools.pinned import pinned_service
from aibos_api.modules.tools.policy import outside_hours_refusal, zone_of
from aibos_api.modules.tools.service import (
    EXECUTABLE,
    HANDOFF_TO_HUMAN,
    invocation,
    refuse,
)

__all__ = [
    "ATTEMPT",
    "CHANGE",
    "CHANGE_HINTS",
    "DIARY_PROPOSE_CHANGE",
    "ChangeAnswer",
    "DiaryProposeChangeInput",
    "GoneAppointment",
    "PresentAppointment",
    "PresentAppointments",
    "confirm_change",
    "describe_change_tool",
    "execute_change_proposal",
    "hold_handoff",
    "hold_message",
    "present_appointments",
    "team_names",
]

_log = logging.getLogger(__name__)

# The key of the chat event that keeps a summary's values: `{CHANGE: outcome.change}`.
CHANGE: Final = "change"
# The key of the chat event written before a summary's write: its number.
ATTEMPT: Final = "change_attempt"
_KEY_PREFIX: Final = "change_booking:"
_UNKNOWN: Final = "change_unconfirmed"
# How long words about an appointment that has passed are still backed by it.
JUST_PASSED: Final = datetime.timedelta(days=1)

OWN_SQL: Final = (
    "select b.id, b.event_id, b.customer_name, b.starts_at, "
    "b.conversation_id is not distinct from c.id as own from public.conversations c "
    "join public.bookings b on b.business_id = c.business_id "
    "and b.contact_id = c.contact_id "
    "where c.business_id = :business and c.id = :conversation "
    "and b.calendar_provider = 'diary' and not b.simulated and not c.simulated"
)


class DiaryProposeChangeInput(BaseModel):
    """The input of `propose_change`. Field descriptions are prompt text."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    number: Annotated[
        int,
        Field(
            ge=1,
            description=(
                "The number of the appointment in the list of the customer's "
                "appointments you were given."
            ),
        ),
    ]
    change: Annotated[
        Literal["move", "cancel"],
        Field(description="What the customer asked for."),
    ]
    # No default on the two below, so that the schema sent lists them as required:
    # left optional, the model left `start` out again and again (paid run 1).
    start: Annotated[
        AwareDatetime | None,
        Field(
            description=(
                "For a move, the new start the customer asked for, with its offset "
                "(like 2026-12-09T10:00:00+02:00); null for a cancellation."
            )
        ),
    ]
    person: Annotated[
        Annotated[Text, Field(min_length=1, max_length=120)] | None,
        Field(
            description=(
                "For a move, the team member the customer asked for, as the salon "
                "writes it; null to keep the same one, and for a cancellation."
            )
        ),
    ]

    @model_validator(mode="before")
    @classmethod
    def _left_out_is_null(cls, data: Any) -> Any:
        """A call without one of the two is read as null, not refused as unread."""
        return {"start": None, "person": None, **data} if type(data) is dict else data


DIARY_PROPOSE_CHANGE = CalendarTool(
    name="propose_change",
    version=1,
    description=(
        "Show the customer the summary of moving or cancelling one of their own "
        "appointments and ask whether to do it. It changes nothing: the system writes "
        "the summary and its question under your reply, and makes the change itself "
        "only after the customer's next message says yes. Call it as soon as you know "
        "which appointment and, for a move, the new time."
    ),
    input_model=DiaryProposeChangeInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=False,
)


class _Step(NamedTuple):
    """Code's own step, no tool of the model's: what an invocation row names."""

    name: str
    version: int


_CHANGE_BOOKING: Final = _Step("change_booking", 1)

# The model's hints, over the diary's: none says that anything was changed.
_NOTHING: Final = "Nothing was changed. "
CHANGE_HINTS: Mapping[str, str] = {
    "not_changeable": (
        _NOTHING + "There is no such appointment that can be moved or cancelled here. "
        "Do not try again: say so and offer to take a message for the team."
    ),
    "too_late": (
        _NOTHING + "It is past the salon's limit for changing this appointment here. "
        "Do not try again: say so and offer to take a message."
    ),
    "appointment_changed": (
        _NOTHING + "The appointment is no longer as it was listed: the salon or the "
        "customer changed it. Say how it stands now, from the list of their "
        "appointments, and do not say that you changed it."
    ),
    "approval_needed": (
        _NOTHING + "The salon approves this time itself, so it cannot be moved here. "
        "Say so and offer to take a message with the time they wish. Cancelling is "
        "allowed."
    ),
    "service_not_bookable": (
        _NOTHING + "This treatment cannot be moved here. Offer to take a message."
    ),
    "slot_taken": (
        _NOTHING + "The new time is not free, and the appointment stands as it was. "
        "Offer the other times in this result, each with its person."
    ),
    "nothing_to_change": (
        _NOTHING + "The appointment is already at that time with that person."
    ),
    "no_other_person": (
        _NOTHING + "This salon does not let customers choose who does a service: a "
        "move keeps the same person."
    ),
    "time_missing": (
        _NOTHING + "A move needs `start`. If the customer already gave the new time, "
        "call propose_change again now with start set to it, as an ISO date and time "
        "with its offset (like 2026-12-09T10:00:00+02:00). Ask them for the time only "
        "if they gave none."
    ),
    # Of `handoff_to_human`, held once in a change turn (`hold_handoff`).
    "handoff_not_asked": (
        "Nothing was handed over and the chat goes on. An appointment that cannot be "
        "changed here is not by itself a reason to hand the chat over, also where a "
        "policy says to speak with someone: say that it cannot be changed here and "
        "offer to take a message for them (take_message). If the customer asked for a "
        "person, complained, or something else needs the team now, call "
        "handoff_to_human again."
    ),
    "calendar_unavailable": (
        _NOTHING + "The diary did not answer. Say that you cannot reach it now and "
        "offer to take a message."
    ),
    _UNKNOWN: (
        "The diary did not answer, so it is not known whether the change was made. Do "
        "not say that it was or was not: offer to take a message so that the team "
        "checks."
    ),
}

_ACCEPTED: Final = (
    '{"status": "ok", "result": "change_ready", "note": "Nothing is changed yet. The '
    "system adds the summary, its question and a yes and a no under your reply. Write "
    "at most one or two short sentences with what the customer still needs to hear, or "
    'only a short thanks in their language. No details, no question, no choices."}'
)


def describe_change_tool() -> ToolDescription:
    return DIARY_PROPOSE_CHANGE.described()


# --- whose appointments, as the diary has them ----------------------------------------


@dataclass(frozen=True)
class PresentAppointment:
    """One appointment of the chat's contact that is booked and ahead, at its time now
    (the salon's own clock). `number` is how the model names it; `name` is the
    customer's, as booked (the owner's and the customer's words: data). `changeable`:
    it can be moved or cancelled here now. `booked_start` is the time its booking was
    made for, before any change."""

    number: int
    booking_id: uuid.UUID
    event_id: str
    name: str
    service_id: uuid.UUID
    service: str
    start: datetime.datetime
    end: datetime.datetime
    person_id: uuid.UUID
    person: str
    changeable: bool
    booked_start: datetime.datetime | None = None


@dataclass(frozen=True)
class GoneAppointment:
    """A booking of the chat's contact whose time was still ahead and whose appointment
    the diary no longer shows as booked and ahead. `own`: this chat made it."""

    booking_id: uuid.UUID
    own: bool


@dataclass(frozen=True)
class PresentAppointments:
    """Earliest first, at most `MAX_LISTED`; `more` when there were more. `gone`: the
    contact's bookings that no longer stand. `passed`: the start of each appointment
    that is still booked and started within the last day (`JUST_PASSED`)."""

    items: tuple[PresentAppointment, ...] = ()
    more: bool = False
    gone: tuple[GoneAppointment, ...] = ()
    passed: tuple[datetime.datetime, ...] = ()


def _scoped(context: ToolContext) -> dict[str, Any]:
    return {"business": context.business_id, "conversation": context.conversation_id}


async def present_appointments(
    scope: Scope, context: ToolContext, *, enter: Enter | None = None
) -> PresentAppointments:
    """The list of this turn. Empty where there is no diary, no pinned version, a
    simulation, no contact or nothing ahead. Raises `CalendarError`."""
    calendar, document, now = context.calendar, context.document, context.now
    if (
        not knows_people(calendar)
        or document is None
        or now is None
        or context.simulation
    ):
        return PresentAppointments()
    async with scope() as session:
        if enter is not None:
            await enter(session)
        rows = (await session.execute(text(OWN_SQL), _scoped(context))).all()
    own = {r.event_id: (r.id, r.customer_name, r.starts_at) for r in rows}
    if not own:
        return PresentAppointments()
    found = await bounded(calendar.upcoming(list(own), now=now), CALENDAR_CALL_SECONDS)
    zone = zone_of(document)
    items = tuple(
        PresentAppointment(
            number,
            own[a.event_id][0],
            a.event_id,
            own[a.event_id][1],
            a.service_id,
            a.service_name,
            a.start.astimezone(zone),
            a.end.astimezone(zone),
            a.person_id,
            a.person_name,
            a.changeable,
            own[a.event_id][2].astimezone(zone),
        )
        for number, a in enumerate(found[:MAX_LISTED], start=1)
    )
    gone, passed = await _not_ahead(calendar, rows, {a.event_id for a in found}, now)
    return PresentAppointments(items, len(found) > MAX_LISTED, gone, passed)


async def team_names(
    calendar: CalendarPort | None, now: datetime.datetime
) -> tuple[str, ...] | None:
    """The names of the people who work there now; None where they cannot be read."""
    if not knows_people(calendar):
        return None
    try:
        team = await bounded(calendar.team(now), CALENDAR_CALL_SECONDS)
    except CalendarError:
        return None
    return tuple(m.name for m in team)


async def _not_ahead(
    calendar: PeopleCalendarPort,
    rows: Sequence[Any],
    ahead: set[str],
    now: datetime.datetime,
) -> tuple[tuple[GoneAppointment, ...], tuple[datetime.datetime, ...]]:
    """What became of the bookings that are not ahead. The row keeps the time that was
    booked, so the diary is asked where each stands now: of the newest `MAX_LISTED`;
    an older one is gone if its booked time is still ahead. Raises `CalendarError`."""
    rest = sorted(
        (r for r in rows if r.event_id not in ahead),
        key=lambda r: r.starts_at,
        reverse=True,
    )
    gone: list[GoneAppointment] = []
    passed: list[datetime.datetime] = []
    for place, row in enumerate(rest):
        stored = None
        if place < MAX_LISTED:
            stored = await bounded(
                calendar.read_booking(row.event_id), CALENDAR_CALL_SECONDS
            )
        if stored is not None and stored.booked and stored.start <= now:
            if stored.start > now - JUST_PASSED:
                passed.append(stored.start)
        elif row.starts_at > now or (stored is not None and stored.start > now):
            gone.append(GoneAppointment(row.id, row.own))
    return tuple(gone), tuple(passed)


async def _owned(
    session: AsyncSession, context: ToolContext, event_id: str
) -> uuid.UUID | None:
    """The booking's id if it is this chat's contact's."""
    return await session.scalar(  # type: ignore[no-any-return]
        text(OWN_SQL + " and b.event_id = :event"),
        {**_scoped(context), "event": event_id},
    )


# --- the proposal ---------------------------------------------------------------------


def _hints(context: ToolContext) -> Mapping[str, str]:
    return {**diary_hints(context), **CHANGE_HINTS}


def _ask(context: ToolContext, live: OwnAppointment) -> TreatmentAsk:
    """The appointment's own treatment and length, in the published zone and, where the
    pinned version still has it, under its name there."""
    assert context.document is not None
    service = pinned_service(context.document, live.service_id)
    return TreatmentAsk(
        live.service_id,
        live.service_name if service is None else service.name,
        (live.end - live.start) // datetime.timedelta(minutes=1),
        context.document.business.time_zone,
    )


def _may_change(context: ToolContext) -> None:
    """What the pinned version says of booking now. Raises `ToolRefusal`."""
    document = context.document
    if document is None or context.now is None or not knows_people(context.calendar):
        raise ToolRefusal("no_calendar")
    if document.configuration is None or not document.configuration.book:
        raise ToolRefusal("not_permitted")
    outside_hours_refusal(document, context.now)


@dataclass(frozen=True)
class _Accepted:
    change: Change


@dataclass(frozen=True)
class _NotFree:
    plan: DiaryPlan
    others: tuple[Offer, ...]


async def _checked(
    context: ToolContext, given: DiaryProposeChangeInput, chosen: PresentAppointment
) -> _Accepted | _NotFree:
    """The live check, with no transaction open. Raises `ToolRefusal` or
    `CalendarError`."""
    calendar, now = context.calendar, context.now
    assert knows_people(calendar) and now is not None and context.document is not None
    zone = zone_of(context.document)
    found = await bounded(
        calendar.upcoming([chosen.event_id], now=now), CALENDAR_CALL_SECONDS
    )
    if not found:
        raise ToolRefusal("appointment_changed")
    live = found[0]
    ask = _ask(context, live)
    old = live.start.astimezone(zone)

    async def look(first: datetime.date, days: int) -> Any:
        try:
            return await bounded(
                calendar.look(
                    ask,
                    first,
                    first + datetime.timedelta(days=days - 1),
                    now=now,
                    verified_phone=context.contact_phone,
                    moving=chosen.event_id,
                ),
                CALENDAR_CALL_SECONDS,
            )
        except PeopleRefused as refused:
            raise ToolRefusal(_refusal(refused.code)) from None

    if not live.changeable:
        # The diary's look for moving it says why: the desk's, too late, mode off.
        await look(old.date(), 1)
        raise ToolRefusal("not_changeable")
    stands = Change(
        action=given.change,
        event_id=chosen.event_id,
        service_id=live.service_id,
        service=live.service_name,
        name=chosen.name,
        start=old,
        end=live.end.astimezone(zone),
        person_id=live.person_id,
        person=live.person_name,
    )
    if given.change == "cancel":
        return _Accepted(stands)

    if given.start is None and given.person is None:
        raise ToolRefusal("time_missing")
    if pinned_service(context.document, live.service_id) is None:
        raise ToolRefusal("service_not_bookable")
    # Only another person named: at the appointment's present time.
    start = old if given.start is None else given.start.astimezone(zone)
    days = await look(start.date(), 7)
    person_id, person = live.person_id, live.person_name
    if given.person is not None:
        if days.customer_picks:
            picked = _named(days.people, given.person)
            person_id, person = picked.person_id, picked.name
        elif not _matching(given.person, [live], lambda a: a.person_name):
            raise ToolRefusal("no_other_person")
    if person_id == live.person_id and start.timestamp() == live.start.timestamp():
        raise ToolRefusal(
            "time_missing" if given.start is None else "nothing_to_change"
        )
    if not any(
        p.person_id == person_id
        and any(s.timestamp() == start.timestamp() for s in p.starts)
        for p in days.people
    ):
        plan = DiaryPlan(calendar, ask, now, context.contact_phone)
        return _NotFree(plan, tuple(other_times(days, person_id, start, zone)))
    return _Accepted(
        stands.model_copy(
            update={
                "new_start": start,
                "new_person_id": person_id,
                "new_person": person,
            }
        )
    )


async def hold_handoff(session: AsyncSession, context: ToolContext) -> ToolOutcome:
    """`handoff_to_human` is not run this once (the caller's rule: a change turn, an
    appointment that cannot be changed here, and no person asked for). It is recorded
    as a refusal, as every held call of a tool is."""
    return await refuse(
        session,
        context,
        HANDOFF_TO_HUMAN,
        "handoff_not_asked",
        hints=CHANGE_HINTS,
    )


async def hold_message(
    session: AsyncSession, context: ToolContext, tool: str
) -> ToolOutcome | None:
    """A message about a change that cannot be made here is saved only once this chat
    spoke of one (T353, paid run 2e: she left one unasked, and a second when asked).
    None: it may run. Every doubt of `person_wished` is a yes here too. Held in one turn
    only: once the customer has written again, whatever the words of her offer and of
    the answer, it runs, unless that answer is a plain no."""
    texts = context.customer_texts
    if (
        not asks_for_change(texts[-2:])
        or person_wished(texts)
        or message_wished_of_change(texts, (r for _, r in context.replies_after))
        or (not plain_no(texts[-1]) and await _held_before(session, context))
    ):
        return None
    # Words she is told already: the prompt of a change turn is as it was.
    hints = {"message_not_asked": CHANGE_HINTS["not_changeable"]}
    return await refuse(
        session, context, EXECUTABLE[tool], "message_not_asked", hints=hints
    )


async def _held_before(session: AsyncSession, context: ToolContext) -> bool:
    """Was a message held in an earlier turn of this chat? A turn that failed and is
    tried again (T381) told nobody anything, so its refusal is none."""
    found = await session.execute(
        text(
            "select exists (select 1 from public.tool_invocations i where "
            "i.business_id = :business and i.conversation_id = :conversation "
            "and i.turn < :turn and i.error_code = 'message_not_asked' "
            "and not exists (select 1 from public.conversation_events e "
            "where e.business_id = i.business_id "
            "and e.conversation_id = i.conversation_id and e.turn = i.turn "
            "and e.kind = 'turn_failed' and e.payload ->> 'retry' = 'true'))"
        ),
        {
            "business": context.business_id,
            "conversation": context.conversation_id,
            "turn": context.turn,
        },
    )
    return bool(found.scalar_one())


async def execute_change_proposal(
    scope: Scope,
    context: ToolContext,
    given: object,
    appointments: Sequence[PresentAppointment],
    *,
    enter: Enter | None = None,
    leave: Leave | None = None,
) -> ToolOutcome:
    """Run one call of `propose_change`. `appointments` is the list the turn showed
    (`present_appointments`). It writes nothing but a refusal's row, and what `leave`
    keeps: the accepted `change`, or the other times (`offered`) of a taken time."""
    tool, hints = DIARY_PROPOSE_CHANGE, _hints(context)

    async def refused(
        session: AsyncSession,
        code: str,
        extra: Mapping[str, Any] | None = None,
        fields: list[str] | None = None,
    ) -> ToolOutcome:
        return await refuse(
            session, context, tool, code, fields, extra=extra, hints=hints
        )

    async with scope() as session:
        if enter is not None:
            await enter(session)
        if tool.permission not in context.permissions:
            return await refused(session, "not_permitted")
        if context.simulation:
            return await refused(session, "not_available")
        try:
            parsed = DiaryProposeChangeInput.model_validate(given)
        except ValidationError as error:
            fields = _invalid_fields(DiaryProposeChangeInput, error)
            return await refused(session, "invalid_input", fields=fields)
        try:
            _may_change(context)
        except ToolRefusal as refusal:
            return await refused(session, refusal.code)
        chosen = next((a for a in appointments if a.number == parsed.number), None)
        if chosen is None or await _owned(session, context, chosen.event_id) is None:
            return await refused(session, "not_changeable")

    code, extra, result = None, None, None
    try:
        result = await _checked(context, parsed, chosen)
    except ToolRefusal as refusal:
        code, extra = refusal.code, refusal.extra
    except CalendarError:
        code = "calendar_unavailable"

    async with scope() as session:
        if enter is not None:
            await enter(session)
        if isinstance(result, _NotFree):
            assert context.document is not None
            zone = zone_of(context.document)
            outcome = replace(
                await refused(session, "slot_taken", taken_extra(result.others, zone)),
                offered=taken_read(result.plan, tool, result.others, zone),
            )
        elif result is None:
            assert code is not None
            return await refused(session, code, extra)
        elif await _has_change(session, context):
            return await refused(session, "already_proposed")
        else:
            outcome = ToolOutcome(
                status="succeeded",
                content=_ACCEPTED,
                is_error=False,
                tool=tool.name,
                version=tool.version,
                change=result.change.model_dump(mode="json"),
            )
        if leave is not None:
            await leave(session, outcome)
        return outcome


# --- the yes and the write ------------------------------------------------------------

_EVENTS: Final = (
    "from public.conversation_events e where e.business_id = :business "
    "and e.conversation_id = :conversation and e.kind = 'action' "
    "and jsonb_exists(e.payload, 'change') "
)


async def _has_change(session: AsyncSession, context: ToolContext) -> bool:
    """Did this turn already keep a change? One summary a message."""
    found = await session.execute(
        text("select 1 " + _EVENTS + "and e.turn = :turn limit 1"),
        {**_scoped(context), "turn": context.turn},
    )
    return found.first() is not None


async def _pending(
    session: AsyncSession, context: ToolContext
) -> tuple[int, Change] | None:
    """The change kept by the turn of her last reply, with its own number."""
    row = (
        await session.execute(
            text(
                "select e.seq, e.payload -> 'change' as change "
                + _EVENTS
                + "and e.turn = (select max(r.turn) from public.conversation_events r "
                "where r.business_id = :business "
                "and r.conversation_id = :conversation and r.kind = 'reply' "
                "and r.turn < :turn) order by e.seq desc limit 1"
            ),
            {**_scoped(context), "turn": context.turn},
        )
    ).first()
    return None if row is None else (row.seq, Change.model_validate(row.change))


def _change_key(context: ToolContext, change: Change, number: int) -> str:
    """By code, from the chat, the appointment, the change and the summary's number:
    never a name or a phone."""
    wanted = "|".join(
        map(
            str,
            (
                context.conversation_id,
                change.event_id,
                change.action,
                change.new_person_id,
                None if change.new_start is None else change.new_start.timestamp(),
                number,
            ),
        )
    )
    return _KEY_PREFIX + hashlib.sha256(wanted.encode("utf-8")).hexdigest()


async def _made_before(session: AsyncSession, context: ToolContext, key: str) -> bool:
    found = await session.execute(
        text(
            "select 1 from public.tool_invocations where business_id = :business "
            "and conversation_id = :conversation and idempotency_key = :key "
            "and status = 'succeeded'"
        ),
        {**_scoped(context), "key": key},
    )
    return found.first() is not None


async def _tried_before(
    session: AsyncSession, context: ToolContext, number: int
) -> bool:
    """Did an earlier turn start this summary's write? (Two calls of one turn are one
    attempt: the diary takes a change already made as made.)"""
    found = await session.execute(
        text(
            "select 1 from public.conversation_events where business_id = :business "
            "and conversation_id = :conversation and kind = 'action' "
            "and payload ->> 'change_attempt' = :number and turn < :turn limit 1"
        ),
        {**_scoped(context), "number": str(number), "turn": context.turn},
    )
    return found.first() is not None


# Of a code only the yes can come to, which no model is told of: apart from the hints
# above, which are prompt text.
_YES_HINTS: Final = {
    "change_not_made": "Nothing was changed. The diary does not show that change.",
}


@dataclass(frozen=True)
class ChangeAnswer:
    """What a yes came to, and code's whole reply about it, in the language the summary
    was shown in. `outcome.outcome` is "moved" or "cancelled" only where the diary shows
    it."""

    outcome: ToolOutcome
    text: str
    language: str


@dataclass(frozen=True)
class _Verdict:
    """`code` None: the diary shows the change. `standing` is how the appointment is
    now, where nothing was changed and that is known."""

    code: str | None = None
    others: tuple[Offer, ...] = ()
    standing: tuple[datetime.datetime | None, str] | None = None


def _at_target(found: PersonBooking, change: Change) -> bool:
    """Does the appointment stand as the change would leave it?"""
    if change.action == "cancel":
        return not found.booked
    assert change.new_start is not None
    return (
        found.booked
        and found.person_id == change.new_person_id
        and found.start.timestamp() == change.new_start.timestamp()
    )


async def _read(calendar: PeopleCalendarPort, event_id: str) -> PersonBooking | None:
    return await bounded(calendar.read_booking(event_id), CALENDAR_CALL_SECONDS)


async def _read_back(
    calendar: PeopleCalendarPort, change: Change, unchanged: str = _UNKNOWN
) -> str | None:
    """The answer to a write whose result is not known: read, never write again. Done
    only where the diary shows the customer's own change. `unchanged` is the code where
    the appointment stands as the summary showed it: just after a write that is still
    not known; for an attempt of an earlier turn, which is over, it was not made (or
    was put back)."""
    try:
        found = await _read(calendar, change.event_id)
    except CalendarError:
        return _UNKNOWN
    if found is None:
        return _UNKNOWN
    mark = "moved" if change.action == "move" else "cancelled"
    if _at_target(found, change) and found.customer_change == mark:
        return None
    as_shown = (
        found.booked
        and found.person_id == change.person_id
        and found.start.timestamp() == change.start.timestamp()
    )
    return unchanged if as_shown else "appointment_changed"


async def _write(
    calendar: PeopleCalendarPort,
    context: ToolContext,
    change: Change,
    ask: TreatmentAsk,
) -> _Verdict:
    now = context.now
    assert now is not None
    try:
        if change.action == "move":
            assert change.new_start is not None and change.new_person_id is not None
            call = calendar.move(
                ask,
                event_id=change.event_id,
                shown_person_id=change.person_id,
                shown_start=change.start,
                person_id=change.new_person_id,
                start=change.new_start,
                now=now,
                verified_phone=context.contact_phone,
            )
        else:
            call = calendar.cancel(
                event_id=change.event_id,
                shown_person_id=change.person_id,
                shown_start=change.start,
                now=now,
            )
        made = await bounded(call, CALENDAR_CALL_SECONDS)
    except PeopleRefused as refused:
        return _Verdict(_refusal(refused.code))
    except CalendarError as error:
        if error.code is CalendarCode.SLOT_TAKEN:
            return _Verdict("slot_taken", await _other_free(calendar, context, change))
        if error.code in (
            CalendarCode.DUPLICATE_ID,
            CalendarCode.TIMEOUT,
            CalendarCode.UNAVAILABLE,
        ):
            return _Verdict(await _read_back(calendar, change))
        return _Verdict("calendar_unavailable")
    return _Verdict(None if _at_target(made, change) else "appointment_changed")


async def _other_free(
    calendar: PeopleCalendarPort, context: ToolContext, change: Change
) -> tuple[Offer, ...]:
    """Other times around the taken one, a week from its day. None if the diary cannot
    say."""
    assert context.document is not None and context.now is not None
    assert change.new_start is not None and change.new_person_id is not None
    zone = zone_of(context.document)
    day = change.new_start.astimezone(zone).date()
    minutes = (change.end - change.start) // datetime.timedelta(minutes=1)
    try:
        look = await bounded(
            calendar.look(
                TreatmentAsk(
                    change.service_id,
                    change.service,
                    minutes,
                    context.document.business.time_zone,
                ),
                day,
                day + datetime.timedelta(days=6),
                now=context.now,
                verified_phone=context.contact_phone,
                moving=change.event_id,
            ),
            CALENDAR_CALL_SECONDS,
        )
    except (CalendarError, PeopleRefused):
        return ()
    found = other_times(look, change.new_person_id, change.new_start, zone)
    return tuple(found[:MAX_ALTERNATIVES])


async def _standing_now(
    calendar: PeopleCalendarPort, context: ToolContext, change: Change
) -> tuple[datetime.datetime | None, str] | None:
    """How the appointment is now: its start and person, (None, "") where it is no
    longer booked and ahead, None where the diary cannot say."""
    assert context.now is not None and context.document is not None
    try:
        found = await bounded(
            calendar.upcoming([change.event_id], now=context.now),
            CALENDAR_CALL_SECONDS,
        )
    except CalendarError:
        return None
    if not found:
        return (None, "")
    zone = zone_of(context.document)
    return (found[0].start.astimezone(zone), found[0].person_name)


async def confirm_change(
    scope: Scope,
    context: ToolContext,
    *,
    enter: Enter | None = None,
    leave: Leave | None = None,
) -> ChangeAnswer | None:
    """For the turn to call before it asks the model. None: her last reply asked for no
    change, or this message is not a yes to it; nothing was written and the message is
    the model's to read. Otherwise the change was made or refused, `leave` ran in the
    transaction that wrote it, and `text` is the reply."""
    calendar = context.calendar
    if context.now is None or context.document is None:
        return None
    # A yes to words the customer was not sent is no yes, and neither is one beside
    # something of theirs that was not read.
    if not context.reply_seen or context.unread:
        return None
    async with scope() as session:
        if enter is not None:
            await enter(session)
        pending = await _pending(session, context)
    if pending is None:
        return None
    number, change = pending
    language = shown_language(change, context.previous_reply)
    if language is None:
        return None
    team: tuple[TeamMember, ...] | None = None
    if knows_people(calendar):
        try:
            team = await bounded(calendar.team(context.now), CALENDAR_CALL_SECONDS)
        except CalendarError:
            team = None
    target = change.new_person_id or change.person_id
    others = tuple(m.name for m in team or () if m.person_id != target)
    if not reads_yes(context, change, zone_of(context.document), others):
        return None

    tool = _CHANGE_BOOKING
    key = _change_key(context, change, number)

    def answered(outcome: ToolOutcome, verdict: _Verdict) -> ChangeAnswer:
        if verdict.code is None:
            return ChangeAnswer(outcome, done_text(change, language), language)
        said = refusal_text(
            verdict.code,
            language,
            tuple((o.start, o.person) for o in verdict.others),
        )
        if verdict.standing is not None:
            said += "\n" + standing_text(*verdict.standing, language)
        return ChangeAnswer(outcome, said, language)

    async def refused(session: AsyncSession, verdict: _Verdict) -> ChangeAnswer:
        assert verdict.code is not None and context.document is not None
        zone = zone_of(context.document)
        offered = None
        if verdict.others:
            assert knows_people(calendar) and context.now is not None
            plan = DiaryPlan(
                calendar,
                TreatmentAsk(
                    change.service_id,
                    change.service,
                    (change.end - change.start) // datetime.timedelta(minutes=1),
                    context.document.business.time_zone,
                ),
                context.now,
                context.contact_phone,
            )
            offered = taken_read(plan, DIARY_PROPOSE_CHANGE, verdict.others, zone)
        outcome = replace(
            await refuse(
                session,
                context,
                tool,
                verdict.code,
                hints={**_hints(context), **_YES_HINTS},
            ),
            offered=offered,
        )
        if leave is not None:
            await leave(session, outcome)
        return answered(outcome, verdict)

    # --- A: what code can refuse, and a change that was already made ---
    async with scope() as session:
        if enter is not None:
            await enter(session)
        if PERMISSION_BOOK not in context.permissions:
            return await refused(session, _Verdict("not_permitted"))
        if context.simulation:
            return await refused(session, _Verdict("not_available"))
        booking_id = await _owned(session, context, change.event_id)
        if booking_id is None:
            return await refused(session, _Verdict("not_changeable"))
        done = await _made_before(session, context, key)
        tried = not done and await _tried_before(session, context, number)
        if not done and not tried:
            try:
                _may_change(context)
            except ToolRefusal as refusal:
                return await refused(session, _Verdict(refusal.code))
            if team is None:
                return await refused(session, _Verdict("calendar_unavailable"))
            if leave is not None:
                marker = ToolOutcome(
                    status="succeeded",
                    content="",
                    is_error=False,
                    tool=tool.name,
                    version=tool.version,
                    attempt=number,
                )
                await leave(session, marker)

    # --- B: the diary; no transaction, no connection, no lock ---
    async def make() -> _Verdict:
        if not knows_people(calendar):
            return _Verdict("no_calendar")
        if done:  # this yes made it already: say it only while it still stands
            try:
                found = await _read(calendar, change.event_id)
            except CalendarError:
                return _Verdict(_UNKNOWN)
            if found is not None and _at_target(found, change):
                return _Verdict()
            verdict = _Verdict("appointment_changed")
        elif tried:  # an earlier turn started the write: read what came of it
            verdict = _Verdict(await _read_back(calendar, change, "change_not_made"))
        else:
            assert context.document is not None
            service = pinned_service(context.document, change.service_id)
            if change.action == "move" and service is None:
                verdict = _Verdict("service_not_bookable")
            else:
                ask = TreatmentAsk(
                    change.service_id,
                    change.service if service is None else service.name,
                    (change.end - change.start) // datetime.timedelta(minutes=1),
                    context.document.business.time_zone,
                )
                verdict = await _write(calendar, context, change, ask)
        if verdict.code in (None, _UNKNOWN):
            return verdict
        return replace(verdict, standing=await _standing_now(calendar, context, change))

    # --- C: the answer, written ---
    said: list[ChangeAnswer] = []

    async def make_and_record() -> ToolOutcome:
        verdict = await make()
        try:
            async with scope() as session:
                if enter is not None:
                    await enter(session)
                if verdict.code is not None:
                    said.append(await refused(session, verdict))
                else:
                    outcome = await _record(session, context, change, booking_id, key)
                    if leave is not None:
                        await leave(session, outcome)
                    said.append(answered(outcome, verdict))
        except Exception:
            if verdict.code is None:
                # The diary HAS the change and this transaction did not keep its row
                # (the turn was closed meanwhile): keep it alone, so that the same yes
                # again is this change and not a second one. Nothing is reported.
                await _keep(scope, context, change, booking_id, key)
            raise
        return said[0].outcome

    # Shielded from the turn's deadline, as a booking's write is.
    await _shielded(make_and_record())
    return said[0]


async def _record(
    session: AsyncSession,
    context: ToolContext,
    change: Change,
    booking_id: uuid.UUID,
    key: str,
) -> ToolOutcome:
    """The invocation and the `action` of a change the diary shows."""
    tool = _CHANGE_BOOKING
    # Two of one yes side by side: one writes the row, the other is its repeat.
    await session.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
    )
    repeat = await _made_before(session, context, key)
    if not repeat:
        await invocation(session, context, tool, key=key, result_id=booking_id)
    result = "moved" if change.action == "move" else "cancelled"
    return ToolOutcome(
        status="succeeded",
        content="",
        is_error=False,
        tool=tool.name,
        version=tool.version,
        result_id=booking_id,
        outcome=result,
        repeat=repeat,
        action={
            "tool": tool.name,
            "version": tool.version,
            "result": result,
            "result_id": str(booking_id),
            "repeat": repeat,
        },
    )


async def _keep(
    scope: Scope,
    context: ToolContext,
    change: Change,
    booking_id: uuid.UUID,
    key: str,
) -> None:
    try:
        async with scope() as session:
            await _record(session, context, change, booking_id, key)
    except Exception as error:  # noqa: BLE001 - the caller re-raises the first one
        _log.error(
            "a diary change has no row",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(context.business_id),
                    "conversation_id": str(context.conversation_id),
                }
            },
        )
