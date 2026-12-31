"""`propose_booking` and `confirm_booking`: how the second receptionist books (T344,
ADR-045). v1 is never shown them and cannot run them. The model is shown
`propose_booking` only: `confirm_booking` is a step code runs, on the card's own "yes"
or when the model's answer says the customer approved.

TWO STEPS. `propose_booking` takes the details, refuses all that a booking would be
refused for, looks at the calendar, and hands the accepted `Proposal` to the caller's
`leave`, which keeps it with the chat. It books nothing and writes no invocation (a
refusal writes its `refused` row, as every tool does). Code writes a card from the
stored values (the receptionist's). `confirm_booking` takes NOTHING: it books the
chat's newest proposal through `create_booking`'s own path (`booking.py`:
key, claim, live check, limits, shield, audit, usage, and the stored tool name
`create_booking`), and only if code reads an agreement to that card.

THE AGREEMENT (`require_card_yes`). All of these, or nothing is booked:
  (a) `card_not_shown`     her last reply carries the card of the newest proposal (the
                           marker the reply's writer stored), and the customer had been
                           sent that reply when they wrote (the channel's word, or a
                           tap on it);
  (b) `card_not_answered`  the current message is the customer's first since it;
  (c) `card_stale_tap`     a tap in it is a tap on that reply;
      `card_declined`      no line of it is the card's "no";
      `message_unread`     nothing came with it that was not read;
  (d) `card_numbers`       it holds no number that is not on the card.
Beyond the card's own "no" it does not read the words: whether a typed message is a
yes is the model's decision (its answer's `summary`).

WHAT (d) CANNOT SEE. Only digits are read. A time or a day in WORDS ("בעשר וחצי",
"ביום רביעי", "half past ten") passes, and so do "10 וחצי" or "10 PM" against a card
of 10:00, a number drawn as an emoji, and a date written like the card's but meant as a
time. What then stands: only the card's own values can be booked, and code says what
was booked. The numbers accepted are those of the appointment being approved (its time,
its date, its phone), not of an earlier booking the card also names, not of the
customer's name and not of the service's ("אבל ב-2" beside "לק ג'ל 2"): "כן, אבל
ב-14:00" is not a yes to 10:00.
"""

import re
import unicodedata
from dataclasses import replace
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.snapshots.document import Service, SnapshotDocument
from aibos_api.modules.tools.booking import (
    CHECK_AVAILABILITY,
    CREATE_BOOKING,
    MAX_BOOKINGS_PER_CHAT,
    Agreement,
    CalendarTool,
    Enter,
    Leave,
    Scope,
    _existing_booking,
    _invalid_fields,
    _is_simulated,
    _not_free,
    _plan,
    _verdict_extra,
    execute_calendar_tool,
)
from aibos_api.modules.tools.common import as_data as _as_data
from aibos_api.modules.tools.common import local_iso as _iso
from aibos_api.modules.tools.common import weekdays_of as _weekdays
from aibos_api.modules.tools.contact_bookings import EarlierBooking, chat_bookings
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    ConfirmBookingInput,
    CreateBookingInput,
    EarlierOnCard,
    Proposal,
    ProposeBookingInput,
    ToolContext,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
    schema_for_model,
)
from aibos_api.modules.tools.leads import CAPTURE_LEAD
from aibos_api.modules.tools.service import refuse, succeeded_count
from aibos_api.modules.tools.validation import normalize_phone

__all__ = [
    "CARD_ANSWERS",
    "CONFIRM_BOOKING",
    "PROPOSE_BOOKING",
    "SIMPLE_CALENDAR_TOOLS",
    "card_declined",
    "describe_simple_booking_tools",
    "execute_simple_tool",
    "numbers_off_card",
    "require_card_yes",
]

PROPOSE_BOOKING = CalendarTool(
    name="propose_booking",
    version=1,
    description=(
        "Prepare one appointment for the customer to approve; it books nothing. Call "
        "it with the service, a time check_availability returned, the customer's name "
        "and phone number, and who on the team will do it. The system puts a summary "
        "with yes and no buttons under your reply: ask no question of your own. One "
        "appointment in a message; call it again when they change anything."
    ),
    input_model=ProposeBookingInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=True,
    # Part of the booking's write path: a simulation proposes only what it could book.
    writes=True,
)

CONFIRM_BOOKING = CalendarTool(
    name="confirm_booking",
    version=1,
    description=(
        "Code's own step, shown to no model: book the appointment in the summary "
        "the customer approved. It takes no input."
    ),
    input_model=ConfirmBookingInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=True,
    writes=True,
)

# v2's own words for the look at the calendar: v1's point at a rule of its prompt.
_LOOK = replace(
    CHECK_AVAILABILITY,
    description=(
        "Find the free times for one service. Pass the service's id and the first "
        "day, and the last day if the customer is flexible (at most 14 days). It "
        "returns the free starts, earliest first: offer only those, a few as choices. "
        "If `more` is true, later days were left out. It knows only the opening hours "
        "and the calendar, not the team (see `not_checked`) nor a closing written "
        "only in a note or a FAQ."
    ),
)

# The calendar tools of a v2 chat. `create_booking` is not one of them.
SIMPLE_CALENDAR_TOOLS = {t.name: t for t in (_LOOK, CONFIRM_BOOKING, PROPOSE_BOOKING)}

# The answers under the card, per language: the "yes" and the "no". The one place:
# the card is written with them and the agreement reads them.
CARD_ANSWERS = {"he": ("כן", "לא"), "en": ("Yes", "No")}
_DECLINED = frozenset(no.casefold() for _, no in CARD_ANSWERS.values())


def describe_simple_booking_tools() -> list[ToolDescription]:
    """What a v2 chat is shown where v1 is shown `describe_booking_tools`."""
    return [
        ToolDescription(
            CAPTURE_LEAD.name,
            CAPTURE_LEAD.description,
            schema_for_model(CAPTURE_LEAD.input_model),
        ),
        *(
            SIMPLE_CALENDAR_TOOLS[n].described()
            for n in sorted(SIMPLE_CALENDAR_TOOLS)
            if n != CONFIRM_BOOKING.name  # code runs it; no model is shown it
        ),
    ]


# --- what code reads of the yes ---------------------------------------------------

# A run of digits, with what joins the parts of a time, a date or a number.
_NUMBER = re.compile(r"[0-9]+(?:[.:/\-][0-9]+)*")
# What may be a phone number written with spaces, dashes, dots or brackets.
_PHONE_RUN = re.compile(r"\+?[0-9][0-9 ()\-.]*[0-9]")


def _plain_digits(text: str) -> str | None:
    """The text with every digit as 0 to 9, every dash as "-", and nothing invisible
    between two digits. None when it holds a number that cannot be read as digits."""
    out: list[str] = []
    for char in unicodedata.normalize("NFKC", text):
        category = unicodedata.category(char)
        if category == "Cf" or category.startswith("M"):
            continue  # a direction mark, a zero-width character, a keycap's ring
        if char.isdigit():
            out.append(str(unicodedata.digit(char)))
        elif category.startswith("N"):
            return None  # a number sign with no digit (a circled eleven)
        elif category == "Pd" or char in "−־":
            out.append("-")
        else:
            out.append("/" if char == "⁄" else char)
    return "".join(out)


def _card_numbers(proposal: Proposal) -> frozenset[str]:
    """Every way code accepts the card's own time and date to be written. The times
    are the salon's own wall clock."""
    start = proposal.start
    hours = {str(start.hour), f"{start.hour:02d}"}
    found = {f"{h}{sep}{start.minute:02d}" for h in hours for sep in ":."}
    if start.minute == 0:
        found |= hours
    years = (str(start.year), f"{start.year % 100:02d}")
    for day in (str(start.day), f"{start.day:02d}"):
        for month in (str(start.month), f"{start.month:02d}"):
            for sep in "./":
                found.add(f"{day}{sep}{month}")
                found |= {f"{day}{sep}{month}{sep}{year}" for year in years}
    found.add(start.date().isoformat())
    return frozenset(found)


def numbers_off_card(message: str, proposal: Proposal) -> bool:
    """Condition (d): does the message hold a number that is not on the card? When a
    number cannot be read, yes."""
    plain = _plain_digits(message)
    if plain is None:
        return True

    def without_phone(found: re.Match[str]) -> str:
        return (
            " " if normalize_phone(found.group()) == proposal.phone else found.group()
        )

    plain = _PHONE_RUN.sub(without_phone, plain)
    on_card = _card_numbers(proposal)
    return any(
        number not in on_card and normalize_phone(number) != proposal.phone
        for number in _NUMBER.findall(plain)
    )


def card_declined(message: str) -> bool:
    """Is any line of the message the card's "no"?"""
    return any(line.strip().casefold() in _DECLINED for line in message.splitlines())


def require_card_yes(context: ToolContext) -> None:
    """The conditions of the module docstring. Raises `ToolRefusal`."""
    proposed = context.proposed
    if proposed is None:
        raise ToolRefusal("nothing_proposed")
    if context.shown_card != proposed.seq or not context.reply_seen:
        raise ToolRefusal("card_not_shown")
    if context.unanswered_texts:
        raise ToolRefusal("card_not_answered")
    if context.stale_tap:
        raise ToolRefusal("card_stale_tap")
    said = context.customer_texts[-1] if context.customer_texts else None
    if said is None:
        raise ToolRefusal("card_numbers")
    if card_declined(said):
        raise ToolRefusal("card_declined")
    if context.unread:
        raise ToolRefusal("message_unread")
    if numbers_off_card(said, proposed.proposal):
        raise ToolRefusal("card_numbers")


def _card_agreement(proposal: Proposal) -> Agreement:
    """v2's way to agree, for the create path: the card, and no earlier booking that it
    did not name."""

    def held(
        context: ToolContext,
        given: CreateBookingInput,
        service: Service,
        zone: ZoneInfo,
    ) -> None:
        require_card_yes(context)
        # The create path books the channel's number over the given one: one the card
        # did not show (learned since) asks for a new card.
        if context.contact_phone not in (None, proposal.phone):
            raise ToolRefusal("card_not_shown")

    def not_on_card(context: ToolContext, zone: ZoneInfo) -> list[EarlierBooking]:
        named = {earlier.booking_id for earlier in proposal.earlier}
        return [b for b in context.earlier_bookings if b.booking_id not in named]

    return Agreement(held, not_on_card, "booking_not_on_card")


# The create path's checks without an agreement: a proposal asks for one later.
_NOT_ASKED = Agreement(lambda *_: None, lambda *_: [])


# --- the two calls ------------------------------------------------------------------


async def _gate(
    session: AsyncSession,
    context: ToolContext,
    tool: CalendarTool,
    given: object,
) -> tuple[BaseModel | None, ToolOutcome | None]:
    """Permission, simulation and input, as `execute_calendar_tool` checks them: the
    parsed input, or the refusal."""
    if tool.permission not in context.permissions:
        return None, await refuse(session, context, tool, "not_permitted")
    if context.simulation and not _is_simulated(context.calendar):
        return None, await refuse(session, context, tool, "not_available")
    try:
        return tool.input_model.model_validate(given), None
    except ValidationError as error:
        fields = _invalid_fields(tool.input_model, error)
        return None, await refuse(session, context, tool, "invalid_input", fields)


def _team_member(document: SnapshotDocument, given: str | None) -> str | None:
    """The team member as the pinned version writes the name; None only where there is
    no team. Raises `ToolRefusal`."""
    names = [" ".join(m.name.split()) for m in document.employees if m.name.strip()]
    if not names:
        if given is not None:
            raise ToolRefusal("unknown_team_member")
        return None
    wanted = None if given is None else " ".join(given.split()).casefold()
    for name in names:
        # The model reads the names escaped, as the salon's data is (`_as_data`).
        if wanted in (name.casefold(), _as_data(name).casefold()):
            return name
    raise ToolRefusal(
        "unknown_team_member", extra={"team": [_as_data(n) for n in names]}
    )


async def _propose(
    scope: Scope,
    context: ToolContext,
    given: object,
    enter: Enter | None,
    leave: Leave | None,
) -> ToolOutcome:
    tool = PROPOSE_BOOKING
    # --- A: what code can refuse ---
    async with scope() as session:
        if enter is not None:
            await enter(session)
        parsed, refused = await _gate(session, context, tool, given)
        if refused is not None:
            return refused
        assert isinstance(parsed, ProposeBookingInput)
        wanted = CreateBookingInput(
            service_id=parsed.service_id,
            start=parsed.start,
            name=parsed.name,
            phone=parsed.phone,
        )
        try:
            plan = _plan(context, tool, wanted, _NOT_ASKED)
            team_member = _team_member(plan.document, parsed.team_member)
        except ToolRefusal as refusal:
            return await refuse(
                session, context, tool, refusal.code, extra=refusal.extra
            )
        code = None
        if context.proposed is not None and context.proposed.turn == context.turn:
            code = "already_proposed"
        elif await _existing_booking(session, context, plan) is not None:
            code = "already_booked"
        elif (
            # The chat's limit only: a proposal is booked in a later turn.
            await succeeded_count(session, context, CREATE_BOOKING.name)
            >= MAX_BOOKINGS_PER_CHAT
        ):
            code = "booking_limit"
        if code is not None:
            return await refuse(session, context, tool, code)
        here = await chat_bookings(
            session, context.business_id, context.conversation_id
        )

    # --- B: the calendar; no transaction, no connection, no lock ---
    verdict = await _not_free(plan)
    if verdict is not None:
        assert verdict.code is not None
        async with scope() as session:
            if enter is not None:
                await enter(session)
            return await refuse(
                session, context, tool, verdict.code, extra=_verdict_extra(verdict)
            )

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
        team_member=team_member,
        # What the customer already has: another chat's, and this chat's own, so
        # that a card for a new time does not read as a move.
        earlier=(
            *(
                EarlierOnCard(
                    booking_id=b.booking_id,
                    service=b.service_name,
                    start=b.start.astimezone(plan.zone),
                )
                for b in context.earlier_bookings
            ),
            *(
                EarlierOnCard(
                    booking_id=b.booking_id,
                    service=b.service_name,
                    start=b.starts_at.astimezone(plan.zone),
                    this_chat=True,
                )
                for b in here
                if context.now is None or b.starts_at > context.now
            ),
        ),
    )
    start = _iso(plan.start, plan.zone)
    outcome = ToolOutcome(
        status="succeeded",
        content=_PROPOSED.format(start=start, weekday=_weekdays([start])[start[:10]]),
        is_error=False,
        tool=tool.name,
        version=tool.version,
        proposal=proposal.model_dump(mode="json"),
    )
    if leave is not None:
        try:
            async with scope() as session:
                if enter is not None:
                    await enter(session)
                # `leave` asks once more, under the lock that writes, whether this
                # turn already has one (two calls run side by side).
                await leave(session, outcome)
        except ToolRefusal as refusal:
            async with scope() as session:
                if enter is not None:
                    await enter(session)
                return await refuse(session, context, tool, refusal.code)
    return outcome


# What the model is told of an accepted proposal. Code's words and the slot, never the
# name or the phone.
_PROPOSED = (
    '{{"status": "ok", "result": "proposed", "start": "{start}", '
    '"weekday": "{weekday}", "note": "Nothing is booked yet. The summary, with yes and '
    "no, goes to the customer under your message. Ask no question of your own and wait "
    'for their answer."}}'
)


async def _confirm_proposal(
    scope: Scope,
    context: ToolContext,
    given: object,
    enter: Enter | None,
    leave: Leave | None,
) -> ToolOutcome:
    async with scope() as session:
        if enter is not None:
            await enter(session)
        _, refused = await _gate(session, context, CONFIRM_BOOKING, given)
        if refused is not None:
            return refused
        if context.proposed is None:
            return await refuse(session, context, CONFIRM_BOOKING, "nothing_proposed")
    proposal = context.proposed.proposal
    # Every value is the stored one: nothing of this call's input reaches the booking.
    return await execute_calendar_tool(
        scope,
        context,
        CREATE_BOOKING.name,
        {
            "service_id": str(proposal.service_id),
            "start": proposal.start.isoformat(),
            "name": proposal.name,
            "phone": proposal.phone,
        },
        enter=enter,
        leave=leave,
        agreement=_card_agreement(proposal),
    )


async def execute_simple_tool(
    scope: Scope,
    context: ToolContext,
    name: str,
    given: Any,
    *,
    enter: Enter | None = None,
    leave: Leave | None = None,
) -> ToolOutcome:
    """`execute_calendar_tool` for a v2 chat: one of `SIMPLE_CALENDAR_TOOLS`."""
    if name == PROPOSE_BOOKING.name:
        return await _propose(scope, context, given, enter, leave)
    if name == CONFIRM_BOOKING.name:
        return await _confirm_proposal(scope, context, given, enter, leave)
    assert name == CHECK_AVAILABILITY.name
    return await execute_calendar_tool(
        scope, context, name, given, enter=enter, leave=leave
    )
