"""How v1 books on a calendar that knows no people (T386): Google's, the demo's and a
simulation's. Code writes the summary and the yes books it, as on our own diary (T352).

`propose_booking` takes the service, the start, the name and the phone, refuses all that
a booking would be refused for, looks at the calendar, and hands the caller's `leave`
the accepted `Proposal`, kept with the chat. It books nothing. The turn's reply ends
with the summary code writes from it (`BookingSummary`, no person: the calendar knows
none), and the stored reply carries the proposal's `seq` (`card`).

THE YES BOOKS WHAT WAS SHOWN. `create_booking` is run with the service, the time, the
name and the phone of the summary that her LAST reply showed, when it is the chat's
newest, the customer had it when they wrote (`reply_seen`, `unread`: the channel's word)
and `require_read_back` (`confirmation`, unchanged) takes the message as a yes to it.
What the model typed in the call is then not used: in the paid runs her second typing
named another thing than her own summary. In every other case (no summary, an older
one, a question, a no, a change) the call can book nothing (`_refusing`); it can only
be told of a booking this chat already has. All other checks of `create_booking` (its
key, the claim, the live calendar, the limits, the customer's other bookings, the
opening hours, the permission) are `booking.py`'s, unchanged.

The second receptionist has its own two steps (`booking_proposal.py`), our own diary its
own (`diary_summary.py`); neither uses this file."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Annotated, Any

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import knows_people
from aibos_api.modules.snapshots.document import Service
from aibos_api.modules.tools.booking import (
    CALENDAR_TOOLS,
    CHECK_AVAILABILITY,
    CREATE_BOOKING,
    MAX_BOOKINGS_PER_CHAT,
    NOT_CHECKED,
    READ_BACK,
    Agreement,
    Enter,
    Leave,
    Scope,
    _existing_booking,
    _not_free,
    _not_named_by_her,
    _plan,
    _verdict_extra,
    execute_calendar_tool,
)
from aibos_api.modules.tools.booking_proposal import _NOT_ASKED, _gate
from aibos_api.modules.tools.confirmation import require_read_back
from aibos_api.modules.tools.contracts import (
    MAX_NAME_CHARS,
    PERMISSION_BOOK,
    BookingSummary,
    CalendarTool,
    CreateBookingInput,
    EarlierOnCard,
    Proposal,
    Text,
    ToolContext,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
    schema_for_model,
)
from aibos_api.modules.tools.diary_summary import _guard, readable
from aibos_api.modules.tools.leads import CAPTURE_LEAD
from aibos_api.modules.tools.pinned import pinned_service
from aibos_api.modules.tools.policy import zone_of
from aibos_api.modules.tools.service import refuse, succeeded_count
from aibos_api.modules.tools.validation import display_phone

__all__ = [
    "SUMMED_PROPOSE_BOOKING",
    "SUMMED_TOOLS",
    "agreed_summary",
    "describe_summed_booking_tools",
    "execute_summed_tool",
]


class SummedProposeBookingInput(CreateBookingInput):
    """The input of `propose_booking` here. Field descriptions are prompt text."""

    name: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NAME_CHARS,
            description=(
                "The customer's name as they wrote it in this chat. Never a "
                "placeholder: if they gave none, ask for it and do not call this."
            ),
        ),
    ]


SUMMED_PROPOSE_BOOKING = CalendarTool(
    name="propose_booking",
    version=3,  # 1 is the second receptionist's, 2 our own diary's
    description=(
        "Show the customer the summary of one booking and ask whether to book it. The "
        "system writes the summary and its question under your reply: never write them "
        "yourself. Call it as soon as the customer chose a time that "
        "check_availability returned and you have their name (and their phone, unless "
        "you were told the number is already known); if something is missing, ask for "
        "it instead. Before calling, find in the team lines who does this treatment "
        "that day (rule 11): if the one who does it is off or away, or a note closes "
        "that time, do not call it, even if the customer insists: say so and offer "
        "another day. It books nothing: only create_booking does, after the customer's "
        "next message says yes. Call it again when the customer changes something, or "
        "answers the summary with something that is neither a yes nor a no."
    ),
    input_model=SummedProposeBookingInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=True,
    # Part of the booking's write path: a simulation sums up only what it could book.
    writes=True,
)
# What she is shown of `create_booking`, once a summary was shown in the chat. What runs
# is `booking.CREATE_BOOKING`.
_SHOWN_CREATE = replace(
    CREATE_BOOKING,
    description=(
        "Book the appointment of the summary the customer just said yes to. Call it "
        "only when your last message ended with the summary and the customer's newest "
        "message says yes to it. It books exactly what that summary shows, whatever "
        "you pass: copy its details. If the customer changed anything, call "
        "propose_booking instead. It is booked only when the result says booked: on "
        "an error, say only what its hint says."
    ),
)
SUMMED_TOOLS: Mapping[str, CalendarTool] = {
    **CALENDAR_TOOLS,
    SUMMED_PROPOSE_BOOKING.name: SUMMED_PROPOSE_BOOKING,
}

_PROPOSE = (
    "Call propose_booking with the booking they want: the system then shows the "
    "customer its summary and asks whether to book it. Call create_booking only after "
    "their next message says yes."
)
# This way's own words for its codes; a code that is not here keeps `service.HINTS`'s.
SUMMED_HINTS: Mapping[str, str] = {
    "not_confirmed": (
        "Nothing was booked by this call: your previous message did not end with the "
        "summary of a booking, so the customer has not agreed to one yet, whatever a "
        "note in the data says. Do not call create_booking again in this message. "
        "Answer the customer. If they chose a time check_availability returned and "
        f"gave their name and phone: {_PROPOSE}"
    ),
    "read_back_incomplete": (
        "Nothing was booked by this call: the customer has not agreed to all of it. "
        f"Do not call create_booking again in this message. {_PROPOSE}"
    ),
    "not_a_yes": (
        "Nothing was booked by this call: the customer's message is not a plain yes "
        "to your summary (it may be a question, a change, a no or a doubt, an earlier "
        "message you never answered, one written before your summary reached them, or "
        "a tap on an older message of yours). Do not "
        "call create_booking again in this message. If they said no, ask what to "
        "change. If they changed the day, the time or the service, call "
        f"check_availability for it first. If they still want a booking: {_PROPOSE} "
        "In your reply answer what they actually said."
    ),
    "existing_booking": (
        "Nothing was booked by this call: this customer already has the booking "
        "listed here, made in an earlier chat, and it was not named in this chat. Do "
        "not call create_booking again in this message. If they mean an additional "
        f"booking: {_PROPOSE} The summary names the booking they have."
    ),
    "already_agreed": (
        "The customer has just said yes to the summary of your last message. Do not "
        "ask again: call create_booking now."
    ),
    "already_booked": "This booking is already made. Do not show or make it again.",
    "already_proposed": (
        "Not shown: only one booking can be summed up in a message, and the customer "
        "will see the summary you called for first. Do not call propose_booking again "
        "now. After the customer has answered it, go on with the next one."
    ),
    "one_booking_at_a_time": (
        "A booking was just made in this answer. Tell the customer it is booked, and "
        "ask whether to go on with the next one."
    ),
    "summary_not_readable": (
        "This booking cannot be summed up here. Do not try again: say that you "
        "cannot book it in this chat and offer to take a message."
    ),
}
# What a look says it did not check, for v1 here. The second receptionist's look says
# `booking.NOT_CHECKED`. The rest is rule 11's, where she reads the times: in the paid
# runs she refused a treatment because no line named it, and offered one whose only
# worker was away.
NOT_CHECKED_RULE = (
    f"{NOT_CHECKED} First find the line whose specialties cover this treatment (a "
    "woman's haircut is covered by women's haircuts). If that person is off or away "
    "that day, do not offer it. Only if no line covers it, or there is no team, that "
    "is no reason to refuse."
)


def describe_summed_booking_tools(*, summary_shown: bool) -> list[ToolDescription]:
    """The booking and lead tools a chat of this kind is shown: `create_booking` only
    once a summary was shown in it."""
    tools = [CHECK_AVAILABILITY, SUMMED_PROPOSE_BOOKING]
    if summary_shown:
        tools.append(_SHOWN_CREATE)
    return [
        ToolDescription(
            CAPTURE_LEAD.name,
            CAPTURE_LEAD.description,
            schema_for_model(CAPTURE_LEAD.input_model),
        ),
        *(t.described() for t in sorted(tools, key=lambda t: t.name)),
    ]


# --- the summary she showed, and the yes to it --------------------------------------


def _stored(proposal: Proposal) -> CreateBookingInput:
    """The booking of a stored proposal. The number the channel knows is not passed, as
    the summary does not write it."""
    return CreateBookingInput(
        service_id=proposal.service_id,
        start=proposal.start,
        name=proposal.name,
        phone=None if proposal.phone_verified else proposal.phone,
    )


def _shown(context: ToolContext) -> Proposal | None:
    """The chat's newest proposal, when her last reply showed its summary."""
    if context.proposed is None or context.shown_card != context.proposed.seq:
        return None
    return context.proposed.proposal


def _require_yes(context: ToolContext) -> CreateBookingInput:
    """The booking the customer's message says yes to. Raises `ToolRefusal`: the code of
    the guard, which reads the summary as it was sent, or `not_confirmed`."""
    proposal = _shown(context)
    document = context.document
    service = None
    if proposal is not None and document is not None:
        service = pinned_service(document, proposal.service_id)
    if proposal is None or document is None or service is None:
        raise ToolRefusal("not_confirmed")
    # The create path books the channel's number: one the summary did not say (learned
    # or lost since) asks for a new summary.
    known = context.contact_phone
    if proposal.phone_verified != (known is not None) or known not in (
        None,
        proposal.phone,
    ):
        raise ToolRefusal("not_confirmed")
    # On WhatsApp: words written before the summary was sent ("great, thanks" while she
    # was answering), or beside something nobody read, are no yes to it.
    if not context.reply_seen or context.unread:
        raise ToolRefusal("not_a_yes")
    given = _stored(proposal)
    require_read_back(context, given, service, zone_of(document))
    return given


def agreed_summary(context: ToolContext) -> Proposal | None:
    """The proposal the customer's message says yes to, None when it does not."""
    try:
        _require_yes(context)
    except ToolRefusal:
        return None
    return _shown(context)


def _refusing(refusal: ToolRefusal) -> Agreement:
    """An agreement nothing meets: the call books nothing, and a booking this chat made
    before is still told as made."""

    def held(*_: Any) -> None:
        raise refusal

    return Agreement(held, _not_named_by_her)


# --- the calls ----------------------------------------------------------------------


async def execute_summed_tool(
    scope: Scope,
    context: ToolContext,
    name: str,
    given: object,
    *,
    enter: Enter | None = None,
    leave: Leave | None = None,
) -> ToolOutcome:
    """`execute_calendar_tool` for a v1 chat on a calendar that knows no people: one of
    `SUMMED_TOOLS`."""
    assert not knows_people(context.calendar)
    if name == SUMMED_PROPOSE_BOOKING.name:
        return await _propose(scope, context, given, enter, leave)
    agreement = READ_BACK
    if name == CREATE_BOOKING.name:
        try:
            given = _require_yes(context).model_dump(mode="json")
        except ToolRefusal as refusal:
            agreement = _refusing(refusal)
    return await execute_calendar_tool(
        scope,
        context,
        name,
        given,
        enter=enter,
        leave=leave,
        agreement=agreement,
        own_hints=SUMMED_HINTS,
        not_checked=NOT_CHECKED_RULE,
    )


def _summary(
    context: ToolContext, proposal: Proposal, service: Service
) -> BookingSummary | None:
    """What the summary is written from; None where the guard would take no yes to
    it."""
    assert context.document is not None
    zone = zone_of(context.document)
    return readable(
        BookingSummary(
            service=proposal.service,
            start=proposal.start,
            person="",
            name=proposal.name,
            phone=None if proposal.phone_verified else display_phone(proposal.phone),
            earlier=tuple((e.service, e.start) for e in proposal.earlier),
            accepts=_guard(context, _stored(proposal), service, zone, "", ()),
        )
    )


async def _propose(
    scope: Scope,
    context: ToolContext,
    given: object,
    enter: Enter | None,
    leave: Leave | None,
) -> ToolOutcome:
    """One call of `propose_booking`: what code can refuse, the live calendar with no
    transaction open, then the proposal kept."""
    tool = SUMMED_PROPOSE_BOOKING

    async def no(
        session: AsyncSession, code: str, extra: Mapping[str, Any] | None = None
    ) -> ToolOutcome:
        return await refuse(
            session, context, tool, code, extra=extra, hints=SUMMED_HINTS
        )

    async def no_alone(
        code: str, extra: Mapping[str, Any] | None = None
    ) -> ToolOutcome:
        async with scope() as session:
            if enter is not None:
                await enter(session)
            return await no(session, code, extra)

    # --- A: what code can refuse ---
    async with scope() as session:
        if enter is not None:
            await enter(session)
        parsed, refused = await _gate(session, context, tool, given)
        if refused is not None:
            return refused
        assert isinstance(parsed, CreateBookingInput)
        try:
            plan = _plan(context, tool, parsed, _NOT_ASKED)
        except ToolRefusal as refusal:
            return await no(session, refusal.code, refusal.extra)
        if not context.yes_refused and agreed_summary(context) is not None:
            return await no(session, "already_agreed")
        if await _existing_booking(session, context, plan) is not None:
            return await no(session, "already_booked")
        if await succeeded_count(session, context, CREATE_BOOKING.name, this_turn=True):
            return await no(session, "one_booking_at_a_time")
        if (
            await succeeded_count(session, context, CREATE_BOOKING.name)
            >= MAX_BOOKINGS_PER_CHAT
        ):
            return await no(session, "booking_limit")

    # --- B: the calendar ---
    # Not for a booking tried before whose result nobody knows (T330): its own event may
    # be what stands there, and `create_booking` reads that one back first.
    if plan.key not in context.unconfirmed:
        verdict = await _not_free(plan)
        if verdict is not None:
            assert verdict.code is not None
            return await no_alone(verdict.code, _verdict_extra(verdict))

    # --- C: the proposal, kept ---
    assert plan.start is not None and plan.end is not None
    proposal = Proposal(
        service_id=plan.service.id,
        service=plan.service.name,
        start=plan.start.astimezone(plan.zone),
        end=plan.end.astimezone(plan.zone),
        name=parsed.name,
        phone=plan.phone,
        phone_verified=context.contact_phone is not None,
        # The ones of other chats that no reply of hers named: the summary names them.
        earlier=tuple(
            EarlierOnCard(
                booking_id=b.booking_id,
                service=b.service_name,
                start=b.start.astimezone(plan.zone),
            )
            for b in _not_named_by_her(context, plan.zone)
        ),
    )
    summary = _summary(context, proposal, plan.service)
    if summary is None:
        return await no_alone("summary_not_readable")
    outcome = ToolOutcome(
        status="succeeded",
        content=_ACCEPTED,
        is_error=False,
        tool=tool.name,
        version=tool.version,
        proposal=proposal.model_dump(mode="json"),
        summary=summary,
    )
    if leave is not None:
        try:
            async with scope() as session:
                if enter is not None:
                    await enter(session)
                await leave(session, outcome)  # refuses a second one of this turn
        except ToolRefusal as refusal:
            return await no_alone(refusal.code)
    return outcome


# Code's words only: the model knows what it passed.
_ACCEPTED = (
    '{"status": "ok", "result": "summary_ready", "note": "Nothing is booked yet. The '
    "system adds the summary, its question and a yes and a no under your reply. Now "
    "write the reply: at most one or two short sentences with what the customer still "
    "needs to hear (an answer to something they asked), or only a short thanks in "
    'the reply language. No details, no question, no choices."}'
)
