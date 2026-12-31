"""`check_availability` and `create_booking` where the calendar knows people: our own
diary (T352, ADR-046). The same two tool names, so the prompt's rules hold; other
inputs, results and hints. `booking.py` keeps the one create path (its phases, limits,
shield, rows and audit) and asks this file for what differs. With any other calendar
nothing here is used.

WHO IS TOLD WHAT. The model names a person, never an id. With no name (or where
customers do not pick) each free start comes with ONE person, picked by code: free then,
with the fewest booked appointments that local day, a tie in the diary's own order.

WHAT CAN BE BOOKED. Only a start and person a look of this chat returned (the chat's
stored reads, and the other times of a `slot_taken`), read back with the person's name
and agreed to. The diary checks every rule again under its lock. The booking key holds
the person too, so two people at one hour are two bookings.

THE DIARY IS ASKED FIRST. An appointment of this key that exists is compared: cancelled
or moved by the desk is `booking_changed`, never "booked". A write with an unknown
result is read back, never written again.

THE SALON'S QUESTIONS. An answer counts only in words the customer wrote in this chat,
matched to the question by the question's own text (the list may be edited during a
chat, so never by order). What is kept is the customer's whole message that holds those
words, cut at `MAX_ANSWER_CHARS`: a fragment can lose its meaning ("רגישות" out of
"אין לי רגישות"). Anything else is kept as not answered and the booking goes on.
Answers are customer text: they go to the diary and nowhere else (no log, no audit,
no `bookings` or `tool_invocations` column).

No transaction is open here: every port call is the adapter's own short one, bounded by
the caller's `seconds`."""

import datetime
import html
import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from aibos_api.modules.integrations.availability import MAX_RANGE_DAYS
from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    CalendarEvent,
    PeopleCalendarPort,
    PeopleCode,
    PeopleLook,
    PeopleRefused,
    PersonAnswer,
    PersonBooking,
    PersonTimes,
    TreatmentAsk,
)
from aibos_api.modules.tools.common import (
    MAX_ALTERNATIVES,
    as_data,
    bounded,
    local_iso,
    weekdays_of,
    whole_days,
)
from aibos_api.modules.tools.confirmation import _words, normalised
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    BookedResult,
    CalendarTool,
    CheckAvailabilityInput,
    CreateBookingInput,
    LookedTime,
    Text,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
    schema_for_model,
)
from aibos_api.modules.tools.leads import CAPTURE_LEAD
from aibos_api.modules.tools.validation import is_unsafe_character

__all__ = [
    "DIARY_CALENDAR_TOOLS",
    "DIARY_CHECK_AVAILABILITY",
    "DIARY_CREATE_BOOKING",
    "DIARY_HINTS",
    "MAX_ANSWER_CHARS",
    "DiaryAnswerInput",
    "DiaryCheckAvailabilityInput",
    "DiaryConfirmation",
    "DiaryCreateBookingInput",
    "DiaryPlan",
    "Offer",
    "answers_of",
    "asked_time",
    "booked_content",
    "describe_diary_booking_tools",
    "diary_confirm",
    "diary_look",
    "diary_standing",
    "looked_times",
    "offers",
    "other_times",
    "taken_extra",
    "taken_read",
]

MAX_ANSWER_CHARS = 300  # the appointment's column holds three of them
# Why 3: the salon has at most three questions.
_MAX_ANSWERS = 3
_PERSON_CHARS = 120  # as the diary holds a name
_NOT_CHECKED = "Not checked: a closing written only in a note or a FAQ."
_CHANGED = "booking_changed"

# --- the inputs -----------------------------------------------------------------------


class DiaryCheckAvailabilityInput(CheckAvailabilityInput):
    """The input of `check_availability` on a diary. Field descriptions are prompt
    text."""

    to_date: Annotated[
        datetime.date | None,
        Field(
            description=(
                "The last day to look at, as YYYY-MM-DD; null to look at from_date "
                "only."
            )
        ),
    ] = None
    person: (
        Annotated[
            Text,
            Field(
                min_length=1,
                max_length=_PERSON_CHARS,
                description=(
                    "The name of the team member the customer asked for, as the salon "
                    "writes it; null when they did not ask for anyone."
                ),
            ),
        ]
        | None
    ) = None


class DiaryAnswerInput(BaseModel):
    """One answered question of `create_booking` on a diary. Field descriptions are
    prompt text."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    question: Annotated[
        str,
        Field(description="The salon's question, copied from <booking_questions>."),
    ]
    # No bound: a long one is kept as not answered, never a refusal.
    answer: Annotated[
        str | None,
        Field(
            description=(
                "The words the customer wrote in this chat that answer it, copied; "
                "null if they did not answer it."
            )
        ),
    ]


class DiaryCreateBookingInput(CreateBookingInput):
    """The input of `create_booking` on a diary. Field descriptions are prompt text."""

    person: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=_PERSON_CHARS,
            description=(
                "Who will do it: the name check_availability gave with the start the "
                "customer chose."
            ),
        ),
    ]
    answers: (
        Annotated[
            list[DiaryAnswerInput],
            Field(
                max_length=_MAX_ANSWERS,
                description=(
                    "The customer's answers to the salon's questions, one item for "
                    "each question in <booking_questions>; null when the salon has "
                    "no questions."
                ),
            ),
        ]
        | None
    ) = None


DIARY_CHECK_AVAILABILITY = CalendarTool(
    name="check_availability",
    version=2,
    description=(
        "Find the free times of the salon's appointment diary for one service. Pass "
        "the id of the service and the first day, and the last day if the customer is "
        "flexible. Pass person only if the customer asked for a particular member of "
        "the team. It returns free times, earliest first, whole days, each with the "
        "one who would do it (person), and only those may be offered to the customer: "
        "offer a few of them as choices and never name a time, or a person for a "
        "time, that it did not return together. A time the customer names is free "
        "only if it is in the list for that day. If `more` is true, later days were "
        "left out: look again from the day after the last one. If it returns none, "
        "say so and offer other days or to take a message. It knows the team's "
        "working hours, time off and appointments, not a closing written only in a "
        "note or a FAQ (rule 11)."
    ),
    input_model=DiaryCheckAvailabilityInput,
    permission=PERMISSION_BOOK,
    # A simulation never touches the diary: it has a calendar of its own.
    runs_in_simulation=False,
)

DIARY_CREATE_BOOKING = CalendarTool(
    name="create_booking",
    version=2,
    description=(
        "Book a time for a customer with one member of the team. Call it only after "
        "the customer said yes to this exact service, day, time and person, and has "
        "given their name and a phone number in this chat: pass the id of the "
        "service, the start and person exactly as check_availability gave them "
        "together, the customer's name, and the number exactly as the customer wrote "
        "it (null only if you were told the number is already known). If the salon "
        "has questions, pass answers. Never invent or complete a name, a number or an "
        "answer. It is booked only when the result says booked: on an error, say only "
        "what its hint says."
    ),
    input_model=DiaryCreateBookingInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=False,
    writes=True,
)

DIARY_CALENDAR_TOOLS: Mapping[str, CalendarTool] = {
    t.name: t for t in (DIARY_CHECK_AVAILABILITY, DIARY_CREATE_BOOKING)
}

_READ_BACK = (
    "Write one message that reads back the service named exactly as in the salon's "
    "data, the day, the time as digits (for example 10:00), who will do it (the "
    "person's name exactly as check_availability gave it), the customer's name "
    "exactly as you pass it to create_booking and their phone if they typed it"
)

# The diary's own words for its codes; a code that is not here keeps `service.HINTS`'s.
DIARY_HINTS: Mapping[str, str] = {
    "invalid_range": "The last day must not be before the first.",
    "too_far": (
        "That is later than this salon books: the last day that can be booked is "
        "last_day. Do not try again for that day: tell the customer and offer an "
        "earlier day or to take a message."
    ),
    "unknown_person": (
        "No one person of the team who does this service has that name. The ones who "
        "do are listed in people: ask the customer whom they mean, or look with "
        "person null."
    ),
    "time_not_offered": (
        "Nothing was booked: that time with that person is not one that "
        "check_availability returned in this chat. Call check_availability and offer "
        "only what it returns."
    ),
    "approval_needed": (
        "Nothing can be booked here: the salon approves this booking itself. Do not "
        "try again and offer no times: say so plainly and offer to take a message "
        "with the day and the person the customer wishes."
    ),
    "booking_changed": (
        "This appointment was made earlier, and the salon has since cancelled or "
        "changed it. Do not say it is booked and do not book it again: say that it "
        "was changed and offer to take a message so that the team checks it."
    ),
    "slot_taken": (
        "That time is no longer free with that person. Offer the other times in this "
        "result, each with its person, or call check_availability again. Do not say "
        "it is booked."
    ),
    "not_confirmed": (
        "Nothing was booked by this call: your previous message did not read this "
        "booking back and ask only whether to book it, so the customer has not agreed "
        "to it yet. Do not call create_booking again in this message. If the day, the "
        "time, the service or the person is one you have not read back yet, call "
        f"check_availability for it first. {_READ_BACK}, and ends with one question, "
        "whether to book it, and no other question, with a yes and a no as the "
        "choices. Call create_booking only after their next message says yes."
    ),
    "read_back_incomplete": (
        "Nothing was booked by this call: your previous message left out part of the "
        "booking (the parts are listed in `missing`), so the customer has not agreed "
        "to all of it. Do not call create_booking again in this message. "
        f"{_READ_BACK}, ask for a yes with a yes and a no as the choices, and call "
        "create_booking only after their next message says yes."
    ),
}


def describe_diary_booking_tools() -> list[ToolDescription]:
    """`booking.describe_booking_tools` for a chat whose calendar knows people: the
    same names in the same order."""
    return [
        ToolDescription(
            CAPTURE_LEAD.name,
            CAPTURE_LEAD.description,
            schema_for_model(CAPTURE_LEAD.input_model),
        ),
        *(DIARY_CALENDAR_TOOLS[n].described() for n in sorted(DIARY_CALENDAR_TOOLS)),
    ]


# --- people and times, decided by code ------------------------------------------------


@dataclass(frozen=True)
class Offer:
    """One free start and the person it is offered with."""

    start: datetime.datetime
    person_id: uuid.UUID
    person: str


def _key(name: str) -> str:
    """A name as two writings of it compare. A result escapes the salon's names, and
    the model writes them back as it read them."""
    return normalised(html.unescape(name))


def _matching[T](name: str, items: Sequence[T], of: Any) -> list[T]:
    """The items whose name is `name`; with none, those whose first words it is."""
    wanted = _key(name)
    exact = [item for item in items if _key(of(item)) == wanted]
    if exact:
        return exact
    words = _words(wanted)
    return [
        item
        for item in items
        if words and _words(_key(of(item)))[: len(words)] == words
    ]


def _named(people: Sequence[PersonTimes], name: str) -> PersonTimes:
    found = _matching(name, people, lambda p: p.name)
    if len(found) != 1:
        raise ToolRefusal(
            "unknown_person", extra={"people": [as_data(p.name) for p in people]}
        )
    return found[0]


def _pick(
    people: Sequence[PersonTimes], start: datetime.datetime, zone: ZoneInfo
) -> PersonTimes:
    """Code's choice among those free at `start`. `min` keeps the first of a tie: the
    diary's own order."""
    day = start.astimezone(zone).date()
    return min(people, key=lambda p: p.booked.get(day, 0))


def _by_start(people: Iterable[PersonTimes], zone: ZoneInfo) -> list[Offer]:
    """Each start of `people` once, with one person, earliest first."""
    free: dict[float, tuple[datetime.datetime, list[PersonTimes]]] = {}
    for person in people:
        for start in person.starts:
            free.setdefault(start.timestamp(), (start, []))[1].append(person)
    out: list[Offer] = []
    for _, (start, candidates) in sorted(free.items()):
        chosen = _pick(candidates, start, zone)
        out.append(Offer(start, chosen.person_id, chosen.name))
    return out


def offers(look: PeopleLook, name: str | None, zone: ZoneInfo) -> list[Offer]:
    """What a look offers: the person asked for, where customers pick; else whoever is
    free, one per start. Raises `ToolRefusal` (`unknown_person`)."""
    if name is not None and look.customer_picks:
        return _by_start([_named(look.people, name)], zone)
    return _by_start(look.people, zone)


def other_times(
    look: PeopleLook,
    person_id: uuid.UUID,
    start: datetime.datetime,
    zone: ZoneInfo,
) -> list[Offer]:
    """What to offer for a taken time: someone else at that hour (only where customers
    pick), then the same person's next times, `MAX_ALTERNATIVES` in all."""
    at = start.timestamp()
    out: list[Offer] = []
    others = [
        p
        for p in look.people
        if p.person_id != person_id and any(s.timestamp() == at for s in p.starts)
    ]
    if look.customer_picks and others:
        chosen = _pick(others, start, zone)
        out.append(Offer(start, chosen.person_id, chosen.name))
    for person in look.people:
        if person.person_id == person_id:
            out += [
                Offer(s, person.person_id, person.name)
                for s in person.starts
                if s.timestamp() > at
            ]
    return out[:MAX_ALTERNATIVES]


def looked_times(reads: Iterable[Mapping[str, Any]]) -> tuple[LookedTime, ...]:
    """Every start and person the stored reads of a chat hold, in their order: what
    `ToolContext.looked` is. A read with no people (another calendar's) holds none."""
    out: list[LookedTime] = []
    for read in reads:
        people = read.get("people")
        if not people:
            continue
        service = uuid.UUID(str(read["service_id"]))
        for slot, person in zip(read["slots"], people, strict=True):
            out.append(
                LookedTime(
                    service,
                    datetime.datetime.fromisoformat(slot),
                    uuid.UUID(str(person["id"])),
                    str(person["name"]),
                )
            )
    return tuple(out)


def asked_time(
    looked: Sequence[LookedTime],
    service_id: uuid.UUID,
    start: datetime.datetime,
    name: str,
) -> LookedTime:
    """The newest look's entry for this service, start and person. Raises
    `ToolRefusal` (`time_not_offered`) when no look returned them together, or the name
    is part of two names that were."""
    here = [
        t
        for t in looked
        if t.service_id == service_id and t.start.timestamp() == start.timestamp()
    ]
    found = _matching(name, here, lambda t: t.person)
    exact = bool(found) and _key(found[-1].person) == _key(name)
    if not found or (not exact and len({t.person_id for t in found}) > 1):
        raise ToolRefusal("time_not_offered")
    return found[-1]


def answers_of(
    questions: Sequence[str],
    given: Sequence[DiaryAnswerInput] | None,
    customer_texts: Sequence[str],
) -> tuple[PersonAnswer, ...]:
    """Each live question with the customer's words to it. An item counts for the
    question whose text it names (by its words; a question nobody asked for is not
    kept), and only if its answer is a run of words of one of the customer's own
    messages; what is kept is that whole message (`_own`). Else the question is not
    answered."""
    said = [(text, _words(normalised(text))) for text in customer_texts]
    # The last message is the yes: an earlier one that holds the words is the answer.
    said = [*reversed(said[:-1]), *said[-1:]]
    fragments: dict[tuple[str, ...], str] = {}
    for item in given or ():
        if item.answer is not None:
            fragments.setdefault(_question_key(item.question), item.answer)
    out: list[PersonAnswer] = []
    for question in questions:
        fragment = fragments.get(_question_key(question))
        kept = None if fragment is None else _own(fragment, said)
        out.append(PersonAnswer(question, kept))
    return tuple(out)


def _question_key(question: str) -> tuple[str, ...]:
    return tuple(_words(_key(question)))


def _own(fragment: str, said: Sequence[tuple[str, list[str]]]) -> str | None:
    """The newest of the customer's messages that holds the fragment's words, one line,
    with nothing a person could not read, cut at `MAX_ANSWER_CHARS`."""
    if len(fragment) > MAX_ANSWER_CHARS * 4:  # not read at all
        return None
    words = _words(normalised(fragment))
    size = len(words)
    if not size:
        return None
    for message, theirs in said:
        if any(theirs[i : i + size] == words for i in range(len(theirs) - size + 1)):
            readable = "".join(
                c for c in " ".join(message.split()) if not is_unsafe_character(c)
            )
            return readable[:MAX_ANSWER_CHARS].strip() or None
    return None


# --- what the model and the chat are given --------------------------------------------


@dataclass(frozen=True)
class DiaryPlan:
    """What a call on a calendar that knows people needs beyond any booking's plan.
    `person` is set for `create_booking`."""

    calendar: PeopleCalendarPort
    ask: TreatmentAsk
    now: datetime.datetime
    verified_phone: str | None
    person: LookedTime | None = None


def _slots(found: Sequence[Offer], zone: ZoneInfo) -> list[dict[str, str]]:
    return [
        {"start": local_iso(o.start, zone), "person": as_data(o.person)} for o in found
    ]


def _read(
    plan: DiaryPlan,
    tool: CalendarTool,
    found: Sequence[Offer],
    first: datetime.date,
    last: datetime.date,
    zone: ZoneInfo,
    *,
    more: bool,
) -> dict[str, Any]:
    """What the chat keeps of the times offered (`looked_times` reads it back). Staff
    ids stay here and never reach the model."""
    return {
        "tool": tool.name,
        "version": tool.version,
        "service_id": str(plan.ask.service_id),
        "service": plan.ask.name,
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "slots": [local_iso(o.start, zone) for o in found],
        "people": [{"id": str(o.person_id), "name": o.person} for o in found],
        "more": more,
    }


def _refusal(code: PeopleCode) -> str:
    return {
        PeopleCode.DIARY_OFF: "no_calendar",
        PeopleCode.TIME_ZONE: "no_calendar",
        PeopleCode.APPROVAL_NEEDED: "approval_needed",
        PeopleCode.NOT_BOOKABLE: "service_not_bookable",
    }[code]


async def _look(
    plan: DiaryPlan, first: datetime.date, last: datetime.date, seconds: float
) -> PeopleLook:
    return await bounded(
        plan.calendar.look(
            plan.ask,
            first,
            last,
            now=plan.now,
            verified_phone=plan.verified_phone,
        ),
        seconds,
    )


async def diary_look(
    plan: DiaryPlan,
    tool: CalendarTool,
    given: CheckAvailabilityInput,
    zone: ZoneInfo,
    seconds: float,
) -> ToolOutcome:
    """`check_availability` on a diary: a read, nothing written. Raises `ToolRefusal`
    or `CalendarError`."""
    assert isinstance(given, DiaryCheckAvailabilityInput)
    first = given.from_date
    asked = given.to_date or first
    # A longer range is cut, and said to have more: no number for the model to learn.
    last = min(asked, first + datetime.timedelta(days=MAX_RANGE_DAYS - 1))
    try:
        look = await _look(plan, first, last, seconds)
    except PeopleRefused as refused:
        raise ToolRefusal(_refusal(refused.code)) from None
    if first > look.last_day:
        raise ToolRefusal("too_far", extra={"last_day": look.last_day.isoformat()})
    cut = last < min(asked, look.last_day)
    last = min(last, look.last_day)
    found = offers(look, given.person, zone)
    starts = whole_days([o.start for o in found], zone)
    kept = found[: len(starts)]
    more = cut or len(found) > len(kept)
    slots = _slots(kept, zone)
    content = {
        "status": "ok",
        "service_id": str(plan.ask.service_id),
        "time_zone": plan.ask.time_zone,
        "slots": slots,
        "weekdays": weekdays_of([slot["start"] for slot in slots]),
        "more": more,
        "not_checked": _NOT_CHECKED,
    }
    return ToolOutcome(
        status="succeeded",
        content=_json(content),
        is_error=False,
        tool=tool.name,
        version=tool.version,
        read=_read(plan, tool, kept, first, last, zone, more=more),
    )


def _json(content: Mapping[str, Any]) -> str:
    return json.dumps(content, ensure_ascii=False, separators=(",", ":"))


def booked_content(result: BookedResult, person: str) -> str:
    """What the model is told of a booking: the usual result and who does it."""
    return _json({**result.model_dump(mode="json"), "person": as_data(person)})


def taken_extra(found: Sequence[Offer], zone: ZoneInfo) -> dict[str, Any]:
    """What `slot_taken` tells the model: the other times, each with its person."""
    slots = _slots(found, zone)
    return {
        "slots": slots,
        "weekdays": weekdays_of([slot["start"] for slot in slots]),
    }


def taken_read(
    plan: DiaryPlan, tool: CalendarTool, found: Sequence[Offer], zone: ZoneInfo
) -> dict[str, Any] | None:
    """The other times as the chat keeps a look, so that a yes to one can be booked."""
    if not found:
        return None
    days = [o.start.astimezone(zone).date() for o in found]
    return _read(plan, tool, found, min(days), max(days), zone, more=False)


# --- the booking ----------------------------------------------------------------------


@dataclass(frozen=True)
class DiaryConfirmation:
    """What the diary said of a `create_booking`: the confirmed `event`, else `code`,
    with `others` for a taken time."""

    event: CalendarEvent | None = None
    code: str | None = None
    others: tuple[Offer, ...] = ()


def _standing(
    plan: DiaryPlan,
    found: PersonBooking,
    start: datetime.datetime,
    end: datetime.datetime,
) -> DiaryConfirmation:
    """The appointment of this booking's key, as the diary has it now: confirmed only
    where it is still what was asked."""
    assert plan.person is not None
    stands = (
        found.booked
        and found.person_id == plan.person.person_id
        and found.start.timestamp() == start.timestamp()
        and found.end.timestamp() == end.timestamp()
    )
    if not stands:
        return DiaryConfirmation(code=_CHANGED)
    return DiaryConfirmation(event=CalendarEvent(found.event_id, start, end, ""))


async def diary_standing(
    plan: DiaryPlan,
    event_id: str,
    start: datetime.datetime,
    end: datetime.datetime,
    seconds: float,
) -> str | None:
    """For a repeat of a booking that has its row: None when the diary still has it as
    booked, else the refusal's code. A read that fails is not known."""
    try:
        found = await bounded(plan.calendar.read_booking(event_id), seconds)
    except CalendarError:
        return "booking_unconfirmed"
    if found is None:
        return _CHANGED
    return _standing(plan, found, start, end).code


async def _read_back(
    plan: DiaryPlan,
    event_id: str,
    start: datetime.datetime,
    end: datetime.datetime,
    seconds: float,
) -> DiaryConfirmation:
    """The answer to a write whose result is not known: read it, never write again."""
    try:
        found = await bounded(plan.calendar.read_booking(event_id), seconds)
    except CalendarError:
        found = None
    if found is None:
        return DiaryConfirmation(code="booking_unconfirmed")
    return _standing(plan, found, start, end)


async def _others(
    plan: DiaryPlan, start: datetime.datetime, zone: ZoneInfo, seconds: float
) -> tuple[Offer, ...]:
    """Other times around the taken one, a week from its day. None if the diary cannot
    say."""
    assert plan.person is not None
    day = start.astimezone(zone).date()
    try:
        look = await _look(plan, day, day + datetime.timedelta(days=6), seconds)
    except (CalendarError, PeopleRefused):
        return ()
    return tuple(other_times(look, plan.person.person_id, start, zone))


async def diary_confirm(
    plan: DiaryPlan,
    *,
    event_id: str,
    start: datetime.datetime,
    end: datetime.datetime,
    customer_name: str,
    phone: str,
    answers: Sequence[DiaryAnswerInput] | None,
    customer_texts: Sequence[str],
    zone: ZoneInfo,
    seconds: float,
) -> DiaryConfirmation:
    """The calendar step of `create_booking` on a diary."""
    assert plan.person is not None
    # An earlier try of this booking may have made it: with no answer, not known.
    try:
        own = await bounded(plan.calendar.read_booking(event_id), seconds)
    except CalendarError:
        return DiaryConfirmation(code="booking_unconfirmed")
    if own is not None:
        return _standing(plan, own, start, end)
    try:
        rules = await bounded(plan.calendar.rules(), seconds)
    except CalendarError:
        return DiaryConfirmation(code="calendar_unavailable")
    try:
        made = await bounded(
            plan.calendar.book(
                plan.ask,
                event_id=event_id,
                person_id=plan.person.person_id,
                start=start,
                customer_name=customer_name,
                phone=phone,
                answers=answers_of(rules.questions, answers, customer_texts),
                now=plan.now,
                verified_phone=plan.verified_phone,
            ),
            seconds,
        )
    except PeopleRefused as refused:
        return DiaryConfirmation(code=_refusal(refused.code))
    except CalendarError as error:
        if error.code is CalendarCode.SLOT_TAKEN:
            return DiaryConfirmation(
                code="slot_taken", others=await _others(plan, start, zone, seconds)
            )
        if error.code in (
            CalendarCode.DUPLICATE_ID,
            CalendarCode.TIMEOUT,
            CalendarCode.UNAVAILABLE,
        ):
            return await _read_back(plan, event_id, start, end, seconds)
        return DiaryConfirmation(code="calendar_unavailable")
    return _standing(plan, made, start, end)
