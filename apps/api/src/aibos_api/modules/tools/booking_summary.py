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

WHAT THE SALON WROTE COMES BEFORE THE SUMMARY (T395). Its rules and its team's days are
free text, so only she can weigh them, and in the paid runs she did so after the yes, or
told the rule and booked. So the call itself asks for it: `team_line`, the line she
booked by, and `against`, the salon's line that speaks against this booking, or null.
With a line that stands in the pinned data code shows no summary (`rule_against`), and
without a summary no yes books; for the rest of that turn the booking is neither shown
nor made, also when its summary was shown before. Words that stand nowhere there are
sent back once to look again (`rule_not_found`), then she answers without a summary
(`rule_unclear`): a turn has four model calls. `team_line` is only there to make her
read the team first; no code reads it.

The second receptionist has its own two steps (`booking_proposal.py`), our own diary its
own (`diary_summary.py`); neither uses this file."""

import re
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Any

from pydantic import BeforeValidator, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import knows_people
from aibos_api.modules.snapshots.document import Service, SnapshotDocument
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


MAX_LINE_CHARS = 500  # read of a line she copied; the rest is cut, not refused
FOUND_SHARE = 0.8  # of the quoted words, in one line of the salon's
MIN_WORDS = 3  # fewer count only when they are all the salon wrote there
# "Nothing", as she may write it in place of null.
_NOTHING = frozenset(
    ("", "none", "null", "no", "nothing", "n/a", "אין", "לא", "ללא", "כלום")
)


def _copied(value: object) -> object:
    if not isinstance(value, str):
        return value
    if value.strip(" \t\n-.\"'").casefold() in _NOTHING:
        return None
    return value[:MAX_LINE_CHARS]


class SummedProposeBookingInput(CreateBookingInput):
    """The input of `propose_booking` here. Field descriptions are prompt text, and she
    writes the fields in this order: what the salon wrote first."""

    team_line: Annotated[
        Text | None,
        BeforeValidator(_copied),
        Field(
            description=(
                "First copy from <salon_data> the team line of who does this "
                "treatment, with the days; if several do, of one who works that day. "
                "null only when no line covers the treatment, or there is no team."
            ),
        ),
    ]
    against: Annotated[
        Text | None,
        BeforeValidator(_copied),
        Field(
            description=(
                "Then check this booking against the policies, the FAQs, the notes and "
                "the team lines: this treatment, this day and time, and what the "
                "customer told you about themselves. If one of them says the salon "
                "does not do it for this customer, or not then, or that the only one "
                "who does it is away, copy that line word for word. null when none "
                "does. Advice, a line about another treatment, and what the customer "
                "only has to know, bring or pay break nothing: write null, and say it "
                "in your reply."
            ),
        ),
    ]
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

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """The two lines first: she writes them before the booking itself."""
        schema = handler.resolve_ref_schema(handler(core_schema))
        fields = schema["properties"]
        first = ("team_line", "against")
        schema["properties"] = {
            **{name: fields[name] for name in first},
            **{name: f for name, f in fields.items() if name not in first},
        }
        schema["required"] = list(schema["properties"])
        return schema


SUMMED_PROPOSE_BOOKING = CalendarTool(
    name="propose_booking",
    version=4,  # 1 is the second receptionist's, 2 our own diary's, 3 was T386's
    description=(
        "Show the customer the summary of one booking and ask whether to book it. The "
        "system writes the summary and its question under your reply: never write them "
        "yourself. Call it as soon as the customer chose a time that "
        "check_availability returned and you have their name (and their phone, unless "
        "you were told the number is already known); if something is missing, ask for "
        "it instead. Before calling, find in the team lines who does this treatment "
        "that day (rule 11): if the one who does it is off or away, or a note closes "
        "that time, do not call it, even if the customer insists: say so and offer "
        "another day. The same if this booking would break a policy or an FAQ: telling "
        "the customer the rule is not enough. It books nothing: only create_booking "
        "does, after the customer's next message says yes. Call it again when the "
        "customer changes something, or "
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
    "rule_against": (
        "No summary was shown and this cannot be booked: a line of the salon's speaks "
        "against it. Do not call propose_booking or create_booking for this time "
        "again, even if the customer insists, unless they later tell you something "
        "that means the line is not about them. Answer now: say in one sentence what "
        "the salon asks for, and ask which other day or time suits them, or offer to "
        "take a message."
    ),
    "rule_not_found": (
        "No summary was shown: what you wrote in against is not a line of "
        "<salon_data>. Read the policies, the FAQs and the team lines again. If one "
        "of them speaks against this booking, call propose_booking again with its "
        "words copied; if none does, call it again with null."
    ),
    "rule_unclear": (
        "No summary was shown: again what you wrote in against is not a line of "
        "<salon_data>. Do not call propose_booking again in this message. Answer now: "
        "tell the customer what the salon's own data says about this, and offer "
        "another day or time, or to take a message."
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
    if (proposal.service_id, proposal.start) in context.ruled_out:
        raise ToolRefusal("rule_against")  # named in this turn, after the summary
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


_WORD = re.compile(r"\w+")
# A new entry, and a new field of one: "[policies/2] topic: ... | statement: ...".
_ENTRY = re.compile(r"\n|\[\w+(?:/\w+)?\]")
# What <salon_data> writes around the salon's own words. Dropped on both sides.
_LABELS = frozenset(
    ("name", "role", "specialties", "notes", "note", "topic", "statement")
    + ("question", "answer", "description", "not", "known")
)


def _words(text: str) -> list[str]:
    found = (w.casefold() for w in _WORD.findall(text))
    return [w for w in found if w not in _LABELS]


def _lines(document: SnapshotDocument) -> Iterator[str]:
    """Each thing the salon wrote that can speak against a booking."""
    for member in document.employees:
        said = (member.name, member.role, member.specialties, member.notes)
        yield " ".join(filter(None, said))
    for policy in document.policies:
        yield f"{policy.topic.value} {policy.statement}"
    for faq in document.faqs:
        yield f"{faq.question} {faq.answer}"
    for service in document.services:
        yield f"{service.name} {service.description or ''}"
    if document.location is not None and document.location.arrival_notes:
        yield document.location.arrival_notes
    if document.preferences is not None and document.preferences.handoff_rules:
        yield document.preferences.handoff_rules


def _notes(document: SnapshotDocument) -> Iterator[str]:
    """What the salon wrote in a field of its own, each alone."""
    days = (*document.hours.weekly, *document.hours.dates)
    yield from (d.note for d in days if d.note)
    yield from (m.notes for m in document.employees if m.notes)
    yield from (p.statement for p in document.policies)
    yield from (f.answer for f in document.faqs)


def _is_the_salon_s(document: SnapshotDocument, quote: str) -> bool:
    """`quote` is a line of the salon's own, as she copies one: with or without its key
    and labels, or a part of it. Nearly all its words stand in one line; a word or two
    ("לא", a name, a treatment) are one only when they are a whole note."""
    lines = [set(_words(line)) for line in (*_lines(document), *_notes(document))]
    whole = [_words(note) for note in _notes(document)]
    entries = _ENTRY.split(quote)
    for part in (*entries, *(field for e in entries for field in e.split("|"))):
        words = _words(part)
        if len(words) < MIN_WORDS:
            if words and words in whole:
                return True
        elif any(
            sum(w in line for w in words) >= FOUND_SHARE * len(words) for line in lines
        ):
            return True
    return False


def _rule_against(
    context: ToolContext,
    given: SummedProposeBookingInput,
    about: tuple[uuid.UUID, datetime],
) -> str | None:
    """The code of the refusal when a line of the salon's speaks against this booking,
    or she says so in words that are nobody's. Once named, it holds for the turn."""
    if about in context.ruled_out:
        return "rule_against"
    if given.against is None or context.document is None:
        return None
    if _is_the_salon_s(context.document, given.against):
        return "rule_against"
    return "rule_unclear" if context.rule_asked else "rule_not_found"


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
        assert isinstance(parsed, SummedProposeBookingInput)
        try:
            plan = _plan(context, tool, parsed, _NOT_ASKED)
        except ToolRefusal as refusal:
            return await no(session, refusal.code, refusal.extra)
        assert plan.start is not None
        about = (plan.service.id, plan.start)
        rule = _rule_against(context, parsed, about)
        if rule is not None:
            outcome = await no(session, rule)
            return replace(outcome, ruled_out=about if rule == "rule_against" else None)
        if await _existing_booking(session, context, plan) is not None:
            return await no(session, "already_booked")
        if await succeeded_count(session, context, CREATE_BOOKING.name, this_turn=True):
            return await no(session, "one_booking_at_a_time")
        if (
            await succeeded_count(session, context, CREATE_BOOKING.name)
            >= MAX_BOOKINGS_PER_CHAT
        ):
            return await no(session, "booking_limit")
        if not context.yes_refused and agreed_summary(context) is not None:
            return await no(session, "already_agreed")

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
