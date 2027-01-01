"""`check_availability` and `create_booking` where the calendar knows people: our own
diary (T352, ADR-046). The same two tool names, so the prompt's rules hold; other
inputs, results and hints. `booking.py` keeps the one create path (its phases, limits,
shield, rows and audit) and asks this file for what differs. With any other calendar
nothing here is used.

WHO IS TOLD WHAT. The model names a person, never an id. With no name (or where
customers do not pick) each free start comes with ONE person, picked by code: free then,
with the fewest booked appointments that local day, a tie in the diary's own order.

WHAT A LOOK HOLDS IS BOUNDED (the chat stores it in one event and the model reads it):
days, earliest first, until `MAX_SLOTS` times, and of one day at most `MAX_DAY_SLOTS`,
spread from its first to its last. A day that was cut is said to be (`partial_days`),
and `from_time` looks at it from the time the customer names, so that time can be
returned and then booked.

WHAT CAN BE BOOKED. Only a start and person a look of this chat returned (the chat's
stored reads, and the other times of a `slot_taken`), read back with the person's name
and agreed to. The diary checks every rule again under its lock. The booking key holds
the person too, so two people at one hour are two bookings.

THE DIARY IS ASKED FIRST. An appointment of this key that exists is compared: cancelled
or moved by the desk is `booking_changed`, never "booked". A write with an unknown
result is read back, never written again.

THE SALON'S QUESTIONS. An answer counts only in words the customer wrote in this chat,
matched to the question by the question's own text (the list may be edited during a
chat, so never by order), and to the message that answered THAT question: the
customer's first one after a reply of hers that held the question's words, or a later
correction of it ("בעצם ..."). Where no reply held them (she asked in other words), only
a single message with the words counts. The current message, the yes to the summary,
answers nothing. What is kept is the customer's whole message: a fragment can lose its
meaning ("רגישות" out of "אין לי רגישות"). One over `MAX_ANSWER_CHARS`, and anything
else, is kept as not answered and the booking goes on: a wrong answer about an allergy
is worse than none.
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
    MAX_SLOTS,
    as_data,
    bounded,
    local_iso,
    weekdays_of,
)
from aibos_api.modules.tools.confirmation import _has_word, _run_at, _words, normalised
from aibos_api.modules.tools.contracts import (
    MAX_NAME_CHARS,
    PERMISSION_BOOK,
    BookedResult,
    CalendarTool,
    CheckAvailabilityInput,
    CreateBookingInput,
    LookedTime,
    Text,
    ToolContext,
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
    "DIARY_PROPOSE_BOOKING",
    "MAX_ANSWER_CHARS",
    "MAX_DAY_SLOTS",
    "DiaryAnswerInput",
    "DiaryCheckAvailabilityInput",
    "DiaryConfirmation",
    "DiaryCreateBookingInput",
    "DiaryPlan",
    "DiaryProposeBookingInput",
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
# A message that starts with one of these takes back what was said before.
_CORRECTS = frozenset(
    normalised(w) for w in ("בעצם", "תיקון", "טעיתי", "actually", "correction")
)
# A word of a question shorter than this says nothing about what a message is about.
_TOPIC_WORD = 4
_PERSON_CHARS = 120  # as the diary holds a name
# Times of one day a look holds: a normal day at 15-minute steps is whole, and with
# `MAX_SLOTS` before it the chat's event stays under its size limit even with the
# longest names (a test computes it).
MAX_DAY_SLOTS = 40
_NOT_CHECKED = "Not checked: a closing written only in a note or a FAQ."
# Beside the times: the paid runs showed that she looked for the wrong one of the team,
# and that she went on to book too early.
_RIGHT_PERSON = (
    "If the customer asked for a member of the team and `asked_for` is not that one, "
    "look again now with that name. "
)
_NEXT = (
    "This look booked nothing. Do not call create_booking now, unless your previous "
    "message "
    "read back this exact booking and the customer's newest message says yes to it. "
    "If the time the customer wants is here and you have their name, call "
    "propose_booking now (first ask any question of the salon's not asked yet): "
    "without that call they see no summary and nothing can be booked."
)
_CHANGED = "booking_changed"

# --- the inputs -----------------------------------------------------------------------


class DiaryCheckAvailabilityInput(CheckAvailabilityInput):
    """The input of `check_availability` on a diary. Field descriptions are prompt
    text. `person` is required, null for nobody: in the second paid run looks came back
    for another one than the customer had named, again and again (null or the wrong
    name was sent: not known)."""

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
                    "writes it (the team lines have it: a customer may write it in "
                    "other letters); null only when they did not ask for anyone."
                ),
            ),
        ]
        | None
    )
    from_time: Annotated[
        datetime.time | None,
        Field(
            description=(
                "A time of day as HH:MM to look from on from_date, for a time the "
                "customer asks about that a partial day did not list; else null."
            )
        ),
    ] = None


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


class DiaryProposeBookingInput(CreateBookingInput):
    """The input of `propose_booking` on a diary. Field descriptions are prompt text."""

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
    person: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=_PERSON_CHARS,
            description=(
                "Who will do it: the name check_availability gave with the start the "
                "customer chose, copied."
            ),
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
        "flexible. Always pass person: the name of the member of the team the customer "
        "asked for, or null if they asked for nobody: with person null each time comes "
        "with only "
        "one of those who are free, which does not show that anyone else is taken "
        "(`asked_for` says whom the look was for). It returns free times, earliest "
        "first, each with the one who would do it (person), and only those may "
        "be offered to the customer: offer a few "
        "of them as choices and never name a time, or a person for a time, that it "
        "did not return together. A time the customer names is free only if it is "
        "in the list, except on a day in partial_days: there only some of the "
        "free times "
        "are listed, so never say another one is taken, call it again for that day "
        "with from_time set to the time they named. `looked_from` is the day and "
        "time the list starts from: whether that time is free is now answered, do not "
        "look again for it. Another time of that day that is not listed needs its own "
        "look, and if nothing is listed from there on, only earlier times of that day "
        "are left: look without from_time. If `more` is true, something was "
        "left out: such a day, or later days (look again from the day after the last "
        "one, only if the customer needs them). If it returns none, "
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

DIARY_PROPOSE_BOOKING = CalendarTool(
    name="propose_booking",
    version=2,  # 1 is the second receptionist's (`booking_proposal`)
    description=(
        "Show the customer the summary of one booking and ask whether to book it. The "
        "system writes the summary and its question under your reply: never write "
        "them yourself. Call it as soon as the customer chose a time that "
        "check_availability returned, you have their name (and their phone, unless "
        "you were told the number is already known), and every question of the "
        "salon's was asked; if something is missing, ask for it instead. It books "
        "nothing: only create_booking does, after the customer's next message says "
        "yes. Call it again when the customer changes something, or answers the "
        "summary with something that is neither a yes nor a no."
    ),
    input_model=DiaryProposeBookingInput,
    permission=PERMISSION_BOOK,
    runs_in_simulation=False,
)

DIARY_CALENDAR_TOOLS: Mapping[str, CalendarTool] = {
    t.name: t
    for t in (DIARY_CHECK_AVAILABILITY, DIARY_CREATE_BOOKING, DIARY_PROPOSE_BOOKING)
}

_PROPOSE = (
    "Call propose_booking with this exact booking: the system then shows the customer "
    "its summary and asks whether to book it. Call create_booking only after their "
    "next message says yes."
)

# The diary's own words for its codes; a code that is not here keeps `service.HINTS`'s.
# `approval_needed` for a chat that has not spoken of a message: with the words that say
# when to take one, she took one that nobody had asked for (the fourth paid run).
OFFER_A_MESSAGE = (
    "Nothing can be booked here: the salon approves this booking itself. Do not try "
    "again and offer no times. Do not call take_message or capture_lead in this "
    "answer: say so plainly and ask whether to take a message (הודעה) for the salon "
    "with the day and the person they wish. Nothing is noted or passed on yet, so do "
    "not say it is."
)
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
        "check_availability returned in this chat. Call check_availability (with "
        "from_time where its day was in partial_days) and offer only what it returns. "
        "If looked_with is here, it lists who check_availability gave for that start: "
        "copy that name exactly as it is written, or look again with the person the "
        "customer asked for."
    ),
    "approval_needed": (
        "Nothing can be booked here: the salon approves this booking itself. Do not "
        "try again and offer no times. If the customer's newest message asks you to "
        'pass something on to the salon ("תעבירי להם") or agrees to a message, call '
        "take_message now with what they wished (once you have their name and phone): "
        "do not ask again whether to take it, nor whom they prefer. Asking for an "
        "appointment is not that. Otherwise say so plainly and "
        "offer to take a message with the day and the person they wish."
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
        f"check_availability for it first. {_PROPOSE}"
    ),
    "read_back_incomplete": (
        "Nothing was booked by this call: your previous message left out part of the "
        "booking (the parts are listed in `missing`), so the customer has not agreed "
        "to all of it. Do not call create_booking again in this message. "
        f"{_PROPOSE}"
    ),
    "not_a_yes": (
        "Nothing was booked by this call: the customer's message is not a plain yes "
        "to your summary (it may be a question, a change, a no or a doubt, or an "
        "earlier message you never answered). Do not call create_booking again in "
        "this message. If they said no, ask what to change. If they changed the day, "
        "the time, the service or the person, call check_availability for it first. "
        f"If they still want a booking: {_PROPOSE} In your reply answer what they "
        "actually said."
    ),
    "existing_booking": (
        "Nothing was booked by this call: this customer already has the booking "
        "listed here, made in an earlier chat, and it was not named in this chat. Do "
        "not call create_booking again in this message. If they mean an additional "
        f"booking: {_PROPOSE} The summary names the booking they have."
    ),
    "already_agreed": (
        "The customer has just said yes to exactly this booking. Do not ask again: "
        "call create_booking now with it."
    ),
    "already_booked": ("This booking is already made. Do not show or make it again."),
    "one_booking_at_a_time": (
        "A booking was just made in this answer. Tell the customer it is booked, and "
        "ask whether to go on with the next one."
    ),
    "question_not_asked": (
        "Nothing was shown: the salon's questions in `questions` were not asked yet. "
        "Ask them now, in one message, in the salon's words (in the customer's "
        "language if it is another), and do not read the booking back or ask whether "
        "to book it. After the customer's next message call propose_booking again, "
        "also if they did not answer."
    ),
    "summary_not_readable": (
        "This booking cannot be summed up here. Do not try again: say that you "
        "cannot book it in this chat and offer to take a message."
    ),
}


def diary_hints(context: ToolContext) -> Mapping[str, str]:
    """The diary's hints for this chat: code, not the model, reads whether anyone spoke
    of a message."""
    if context.message_wished:
        return DIARY_HINTS
    return {**DIARY_HINTS, "approval_needed": OFFER_A_MESSAGE}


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
    replies: Sequence[tuple[int, str]] = (),
) -> tuple[PersonAnswer, ...]:
    """Each live question with the customer's words to it (the module's note). An item
    counts for the question whose text it names (by its words; a question nobody asked
    for is not kept), and only if its answer is a run of words of one of the customer's
    messages. `customer_texts` ends with the current message; `replies` are hers, as
    `ToolContext.replies_after` has them."""
    # The current message is the yes: an answer only where nothing else was written.
    said = [_words(normalised(t)) for t in customer_texts]
    said = said[:-1] if len(said) > 1 else said
    hers = [(at, _words(_key(text))) for at, text in replies]
    fragments: dict[tuple[str, ...], str] = {}
    for item in given or ():
        if item.answer is not None:
            fragments.setdefault(_question_key(item.question), item.answer)
    out: list[PersonAnswer] = []
    for question in questions:
        fragment = fragments.get(_question_key(question))
        at = None
        if fragment is not None and len(fragment) <= MAX_ANSWER_CHARS:
            at = _answering(
                _question_key(question), _words(normalised(fragment)), said, hers
            )
        kept = None if at is None else _readable(customer_texts[at])
        out.append(PersonAnswer(question, kept))
    return tuple(out)


def _question_key(question: str) -> tuple[str, ...]:
    return tuple(_words(_key(question)))


def _holds(message: list[str], words: list[str]) -> bool:
    size = len(words)
    return any(message[i : i + size] == words for i in range(len(message) - size + 1))


def _corrects(message: list[str]) -> bool:
    return not _CORRECTS.isdisjoint(message[:2])


def _answering(
    question: tuple[str, ...],
    words: list[str],
    said: Sequence[list[str]],
    hers: Sequence[tuple[int, list[str]]],
) -> int | None:
    """Which message answers the question with these words, or None where that is not
    clear (the module's note)."""
    if not words or not question:
        return None
    holders = [i for i, message in enumerate(said) if _holds(message, words)]
    asked = list(question)
    tied = [
        at
        for at, reply in hers
        if at < len(said) and any(_run_at(reply, asked, i) for i in range(len(reply)))
    ]
    if not tied:
        if len(holders) == 1:
            return holders[0]
        return holders[-1] if holders and _corrects(said[holders[-1]]) else None
    answered = max((i for i in tied if i in holders), default=None)
    topic = [w for w in asked if len(w) >= _TOPIC_WORD]
    # A later correction counts where it is plainly of this answer: of the same words,
    # or about what the question names.
    corrections = [
        i
        for i in holders
        if i > (min(tied) if answered is None else answered)
        and _corrects(said[i])
        and (answered is not None or any(_has_word(said[i], w) for w in topic))
    ]
    return max(corrections, default=answered)


def _readable(message: str) -> str | None:
    """A message on one line, with nothing a person could not read; None where it is
    longer than the appointment keeps."""
    line = "".join(
        c for c in " ".join(message.split()) if not is_unsafe_character(c)
    ).strip()
    return line if 0 < len(line) <= MAX_ANSWER_CHARS else None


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
    partial: Sequence[datetime.date] = (),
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
        **({"partial_days": [d.isoformat() for d in partial]} if partial else {}),
    }


def _spread[T](items: Sequence[T], count: int) -> list[T]:
    """`count` of `items` (which has more) at even steps, the first and last among
    them: a morning and an evening both show."""
    last = len(items) - 1
    return [items[round(i * last / (count - 1))] for i in range(count)]


def _shown(
    found: Sequence[Offer],
    zone: ZoneInfo,
    first: datetime.date,
    from_time: datetime.time | None,
) -> tuple[list[Offer], list[datetime.date]]:
    """What of `found` a look holds (the module's note) and the days it holds only
    some of. A day that fits is always whole, whatever `from_time` says: part of it
    would look like something was left out, and she would look again. On a longer first
    day `from_time` starts the list, cut from its end, so that the time asked about is
    in it."""
    days: dict[datetime.date, list[Offer]] = {}
    for offer in found:
        days.setdefault(offer.start.astimezone(zone).date(), []).append(offer)
    kept: list[Offer] = []
    partial: list[datetime.date] = []
    for day, of_day in days.items():
        if len(kept) >= MAX_SLOTS:
            break
        wanted = of_day
        if len(of_day) > MAX_DAY_SLOTS:
            if from_time is not None and day == first:
                at = from_time.replace(tzinfo=None)
                wanted = [o for o in of_day if o.start.astimezone(zone).time() >= at]
                wanted = wanted[:MAX_DAY_SLOTS]
            else:
                wanted = _spread(of_day, MAX_DAY_SLOTS)
        if len(wanted) < len(of_day):
            partial.append(day)
        kept += wanted
    return kept, partial


def _count(items: Sequence[Offer], day: datetime.date, zone: ZoneInfo) -> int:
    return sum(o.start.astimezone(zone).date() == day for o in items)


def _refusal(code: PeopleCode) -> str:
    return {
        PeopleCode.DIARY_OFF: "no_calendar",
        PeopleCode.TIME_ZONE: "no_calendar",
        PeopleCode.APPROVAL_NEEDED: "approval_needed",
        PeopleCode.NOT_BOOKABLE: "service_not_bookable",
        PeopleCode.NOT_CHANGEABLE: "not_changeable",
        PeopleCode.TOO_LATE: "too_late",
        PeopleCode.CHANGED: "appointment_changed",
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
    kept, partial = _shown(found, zone, first, given.from_time)
    more = cut or len(found) > len(kept)
    slots = _slots(kept, zone)
    asked_for, then = "nobody in particular (person was null)", _RIGHT_PERSON + _NEXT
    if not look.customer_picks:
        asked_for, then = "anyone (customers of this salon do not choose)", _NEXT
    elif given.person is not None:
        asked_for = as_data(given.person)
    # The day was listed from the time she gave: said, so that she does not repeat it.
    begun = given.from_time
    if _count(kept, first, zone) == _count(found, first, zone):
        begun = None  # whole
    content = {
        "status": "ok",
        "service_id": str(plan.ask.service_id),
        "time_zone": plan.ask.time_zone,
        "asked_for": asked_for,
        "days": [first.isoformat(), last.isoformat()],
        "slots": slots,
        "weekdays": weekdays_of([slot["start"] for slot in slots]),
        "more": more,
        **({"partial_days": [d.isoformat() for d in partial]} if partial else {}),
        **({"looked_from": f"{first} {begun:%H:%M}"} if begun else {}),
        "not_checked": _NOT_CHECKED,
        "next": then,
    }
    return ToolOutcome(
        status="succeeded",
        content=_json(content),
        is_error=False,
        tool=tool.name,
        version=tool.version,
        read=_read(plan, tool, kept, first, last, zone, more=more, partial=partial),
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
    replies: Sequence[tuple[int, str]],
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
                answers=answers_of(rules.questions, answers, customer_texts, replies),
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
