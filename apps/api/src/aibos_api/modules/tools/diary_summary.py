"""The booking summary code writes on our own diary (T352, after nine paid runs). Its
text and its question are also those of every other calendar (`booking_summary`, T386).

THE MODEL SAYS THAT IT WANTS THE SUMMARY, CODE WRITES IT. `propose_booking` takes the
service, a looked time with its person, and the customer's name and phone. It books and
stores nothing. An accepted call gives the turn a `BookingSummary`; the reply of that
turn ends with its text and one question, "shall I book it?" (`receptionist.loop`).

THE GUARD STAYS THE ONLY JUDGE. `require_read_back` (`confirmation`) still reads the
stored reply and the customer's yes before `create_booking` books, unchanged.
`BookingSummary.accepts` asks that very guard, beforehand, what it would say to a "כן"
after a text: a summary it would refuse is never shown, and a sentence of the model's
that would spoil one is left out.

A QUESTION OF THE SALON'S COMES FIRST. While one was not asked in this chat the call is
refused (`question_not_asked`) and the outcome carries the questions (`to_ask`): the
turn adds one the reply left out, in the salon's words. A question counts as asked when
a question of hers holds at least half of its words, or once an earlier turn was refused
for it (she asked it then, perhaps in another language). It never needs an answer."""

import datetime
import html
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Final
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import (
    CalendarError,
    TeamMember,
    knows_people,
)
from aibos_api.modules.snapshots.document import Service
from aibos_api.modules.tools.booking import (
    CALENDAR_CALL_SECONDS,
    CREATE_BOOKING,
    MAX_BOOKINGS_PER_CHAT,
    Enter,
    Scope,
    _existing_booking,
    _gone,
    _invalid_fields,
    _latest,
    _not_named_by_her,
    _Plan,
    _plan,
)
from aibos_api.modules.tools.common import as_data, bounded
from aibos_api.modules.tools.confirmation import (
    _QUESTION,
    _SENTENCE_END,
    _has_word,
    _words,
    normalised,
    require_read_back,
)
from aibos_api.modules.tools.contracts import (
    BookingSummary,
    CreateBookingInput,
    ToolContext,
    ToolOutcome,
    ToolRefusal,
)
from aibos_api.modules.tools.diary_booking import (
    DIARY_CREATE_BOOKING,
    DIARY_PROPOSE_BOOKING,
    DiaryCreateBookingInput,
    DiaryProposeBookingInput,
    diary_hints,
    diary_standing,
)
from aibos_api.modules.tools.service import refuse, succeeded_count
from aibos_api.modules.tools.validation import display_phone, is_unsafe_character

__all__ = [
    "appointment_text",
    "execute_diary_proposal",
    "holds_summary",
    "is_asked",
    "summary_text",
]

QUESTION_NOT_ASKED = "question_not_asked"
# A word of a question shorter than this says nothing of what it is about.
_TOPIC_WORD: Final = 4

_DAYS: Final = {
    "he": ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"),
    "en": (
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ),
}
# THE HEBREW IS A DRAFT for the owner. Nobody is addressed as a man or a woman.
_TEXTS: Final = {
    "he": {
        "slot": "יום {day} {date} בשעה {time}",
        "summary": "פרטי התור: {service}, {slot}, אצל {person}, על שם {name}, {phone}.",
        # T386, on a calendar that knows no people.
        "summary_alone": "פרטי התור: {service}, {slot}, על שם {name}, {phone}.",
        "with": "אצל {}",
        "own_phone": "למספר הוואטסאפ הזה",
        "phone": "טלפון {}",
        "earlier": "זה תור נוסף, מלבד {service} ב{slot}.",
        "ask": "לקבוע את התור?",
    },
    "en": {
        "slot": "{day} {date} at {time}",
        "summary": (
            "Your appointment: {service}, {slot}, with {person}, under the name "
            "{name}, {phone}."
        ),
        "summary_alone": (
            "Your appointment: {service}, {slot}, under the name {name}, {phone}."
        ),
        "with": "with {}",
        "own_phone": "for this WhatsApp number",
        "phone": "phone {}",
        "earlier": "It is in addition to {service} on {slot}.",
        "ask": "Shall I book it?",
    },
}
_MARKUP: Final = frozenset("<>*`_[]?؟？!")


def _value(written: str) -> str:
    """A stored value on the summary's one line: no markup, no end of a sentence that
    asks, nothing a reader cannot see."""
    return " ".join(
        "".join(
            c
            for c in " ".join(written.split())
            if c not in _MARKUP and not is_unsafe_character(c)
        ).split()
    )


def _slot(start: datetime.datetime, language: str) -> str:
    return _TEXTS[language]["slot"].format(
        day=_DAYS[language][start.weekday()],
        date=f"{start.day}.{start.month}",
        time=f"{start:%H:%M}",
    )


def appointment_text(
    service: str, start: datetime.datetime, language: str, person: str = ""
) -> str:
    """An appointment in a line of code's own: the service, the day and time (`start`
    at the salon's own clock) and, where one is known, who does it."""
    said = f"{_value(service)}, {_slot(start, language)}"
    return (
        f"{said}, {_TEXTS[language]['with'].format(_value(person))}" if person else said
    )


def summary_text(summary: BookingSummary, language: str) -> str:
    """The summary and its one question, in `he` or `en`. The person and the service
    are written as the salon writes them, in every language. A calendar that knows no
    people has no person, and none is named (T386, `booking_summary`)."""
    words = _TEXTS[language]
    phone = words["own_phone"]
    if summary.phone is not None:
        phone = words["phone"].format(summary.phone)
    lines = [
        words["summary" if summary.person else "summary_alone"].format(
            service=_value(summary.service),
            slot=_slot(summary.start, language),
            person=_value(summary.person),
            name=_value(summary.name),
            phone=phone,
        ),
        *(
            words["earlier"].format(service=_value(name), slot=_slot(start, language))
            for name, start in summary.earlier
        ),
        words["ask"],
    ]
    return "\n".join(lines)


def readable(summary: BookingSummary) -> BookingSummary | None:
    """The summary as the guard takes a yes to it, in every language; None where it
    never would. A customer whose whole name is that of the one who does it is named by
    the first name too: the guard takes the second mention for the other person's."""
    first = (_value(summary.name).split() or [""])[0]
    for name in (summary.name, f"{first} ({summary.name})"):
        shown = replace(summary, name=name)
        if all(shown.accepts(summary_text(shown, language)) for language in _TEXTS):
            return shown
    return None


def holds_summary(reply: str) -> bool:
    """Is a reply of hers one that ended with the summary code writes?"""
    lines = set(reply.splitlines())
    return any(words["ask"] in lines for words in _TEXTS.values())


def is_asked(
    question: str, replies: Iterable[str], *, others: Iterable[str] = ()
) -> bool:
    """Did one of her replies ask this question of the salon's: is there a sentence
    that asks and holds at least half of the words the question is about, and two where
    there are two? `others`: the salon's other questions, whose words tell nothing of
    this one ("what colour is your hair", "how long is your hair")."""
    words = _words(normalised(question))
    shared = {w for q in others if q != question for w in _words(normalised(q))}
    own = [w for w in words if w not in shared] or words
    topic = [w for w in own if len(w) >= _TOPIC_WORD] or own
    need = max(min(len(topic), 2), math.ceil(len(topic) / 2))
    return any(
        sum(_has_word(said, w, reply=True) for w in topic) >= need
        for reply in replies
        for sentence in _SENTENCE_END.split(html.unescape(reply))
        if _QUESTION.search(sentence)
        for said in [_words(normalised(sentence))]
    )


async def _told_before(session: AsyncSession, context: ToolContext) -> bool:
    """Was a call of an earlier turn of this chat refused for an unasked question, and
    did that turn end with a reply? The turn puts the question in its reply; one that
    failed asked nothing."""
    found = await session.execute(
        sql(
            "select 1 from public.tool_invocations i where i.business_id = :b "
            "and i.conversation_id = :c and i.tool = :t and i.error_code = :e "
            "and i.turn < :turn and exists (select 1 from "
            "public.conversation_events r where r.business_id = i.business_id "
            "and r.conversation_id = i.conversation_id and r.turn = i.turn "
            "and r.kind = 'reply') limit 1"
        ),
        {
            "b": context.business_id,
            "c": context.conversation_id,
            "t": DIARY_PROPOSE_BOOKING.name,
            "e": QUESTION_NOT_ASKED,
            "turn": context.turn,
        },
    )
    return found.first() is not None


def _guard(
    context: ToolContext,
    given: CreateBookingInput,
    service: Service,
    zone: ZoneInfo,
    person: str,
    other_people: tuple[str, ...],
) -> Callable[[str], bool]:
    """The booking guard's answer to "כן" after a text, asked before it is sent."""

    def accepts(reply: str) -> bool:
        asked = replace(
            context,
            previous_reply=reply,
            customer_texts=("כן",),
            unanswered_texts=(),
            stale_tap=False,
        )
        try:
            require_read_back(
                asked,
                given,
                service,
                zone,
                person=person,
                other_people=other_people,
            )
        except ToolRefusal:
            return False
        return True

    return accepts


async def execute_diary_proposal(
    scope: Scope,
    context: ToolContext,
    given: object,
    *,
    enter: Enter | None = None,
) -> ToolOutcome:
    """Run one call of `propose_booking` on our own diary. It writes nothing but a
    refusal's row. The free time itself is not looked up again: only a time a look of
    this chat returned is taken, and `create_booking` checks it at the write."""
    gone: frozenset[str] = frozenset()
    while True:
        try:
            return await _propose(scope, context, given, enter, gone)
        except _AlreadyMade as made:
            plan = made.plan
        # T353, point 11: an appointment the desk or the customer cancelled or moved
        # does not stand in the way of a new summary of that time.
        if not await _gone(plan):
            break
        gone |= {plan.key}
    # The row alone does not say that the appointment still stands: the desk may have
    # cancelled or moved it. The diary is read with no transaction open.
    assert plan.diary is not None and plan.start is not None and plan.end is not None
    code = await diary_standing(
        plan.diary, plan.event_id, plan.start, plan.end, CALENDAR_CALL_SECONDS
    )
    async with scope() as session:
        if enter is not None:
            await enter(session)
        return await refuse(
            session,
            context,
            DIARY_PROPOSE_BOOKING,
            code or "already_booked",
            hints=diary_hints(context),
        )


class _AlreadyMade(Exception):
    """This chat made this very booking before."""

    def __init__(self, plan: _Plan) -> None:
        super().__init__()
        self.plan = plan


async def _propose(
    scope: Scope,
    context: ToolContext,
    given: object,
    enter: Enter | None,
    gone: frozenset[str],
) -> ToolOutcome:
    """`execute_diary_proposal`; raises `_AlreadyMade` with nothing written."""
    tool, hints = DIARY_PROPOSE_BOOKING, diary_hints(context)
    calendar = context.calendar
    assert knows_people(calendar)
    team: tuple[TeamMember, ...] | None = None
    questions: tuple[str, ...] | None = None
    if context.now is not None:
        try:  # no transaction is open while the diary is read
            team = await bounded(calendar.team(context.now), CALENDAR_CALL_SECONDS)
            rules = await bounded(calendar.rules(), CALENDAR_CALL_SECONDS)
            questions = tuple(rules.questions)
        except CalendarError:
            pass

    async with scope() as session:
        if enter is not None:
            await enter(session)

        async def no(
            code: str,
            extra: Mapping[str, object] | None = None,
            fields: list[str] | None = None,
        ) -> ToolOutcome:
            return await refuse(
                session, context, tool, code, fields, extra=extra, hints=hints
            )

        if tool.permission not in context.permissions:
            return await no("not_permitted")
        if context.simulation:
            return await no("not_available")
        try:
            parsed = tool.input_model.model_validate(given)
        except ValidationError as error:
            return await no(
                "invalid_input", fields=_invalid_fields(tool.input_model, error)
            )
        assert isinstance(parsed, DiaryProposeBookingInput)
        wanted = DiaryCreateBookingInput(**parsed.model_dump(), answers=None)
        if team is None or questions is None:
            return await no("calendar_unavailable")
        try:
            plan = _plan(context, DIARY_CREATE_BOOKING, wanted, team=team)
        except ToolRefusal as refusal:
            if refusal.code == "time_not_offered":
                # "Michal" for מיכל, or somebody no look was made for: who it was.
                here = {
                    t.person: None
                    for t in context.looked
                    if t.service_id == wanted.service_id
                    and t.start.timestamp() == wanted.start.timestamp()
                }
                return await no(refusal.code, {"looked_with": [*map(as_data, here)]})
            if refusal.code != "existing_booking":
                return await no(refusal.code, refusal.extra)
            # The yes to it is in, and a booking of another chat was never named: the
            # summary names it.
            held = replace(context, earlier_bookings=())
            plan = _plan(held, DIARY_CREATE_BOOKING, wanted, team=team)
        else:
            if plan.held is None:  # the guard takes the newest message as its yes
                return await no("already_agreed")
        assert plan.start is not None and context.now is not None
        if plan.start <= context.now:  # looked for in time, asked for too late
            return await no("time_not_offered")
        plan = await _latest(session, context, plan, gone)
        if await _existing_booking(session, context, plan) is not None:
            raise _AlreadyMade(plan)
        if await succeeded_count(session, context, CREATE_BOOKING.name, this_turn=True):
            return await no("one_booking_at_a_time")
        if (
            await succeeded_count(session, context, CREATE_BOOKING.name)
            >= MAX_BOOKINGS_PER_CHAT
        ):
            return await no("booking_limit")
        unasked = [
            q
            for q in questions
            if not is_asked(q, (r for _, r in context.replies_after), others=questions)
        ]
        if unasked and not await _told_before(session, context):
            refused = await no(QUESTION_NOT_ASKED, {"questions": unasked})
            return replace(refused, to_ask=tuple(unasked))

        assert plan.start is not None and plan.diary is not None
        assert plan.diary.person is not None
        booked = plan.diary.person
        doing = [m for m in team if plan.service.id in m.service_ids]
        person = next(
            (m.name for m in doing if m.person_id == booked.person_id), booked.person
        )
        found = BookingSummary(
            service=plan.service.name,
            start=plan.start.astimezone(plan.zone),
            person=person,
            name=parsed.name,
            phone=None if context.contact_phone else display_phone(plan.phone),
            earlier=tuple(
                (b.service_name, b.start.astimezone(plan.zone))
                for b in _not_named_by_her(context, plan.zone)
            ),
            accepts=_guard(
                context,
                wanted,
                plan.service,
                plan.zone,
                person,
                tuple(m.name for m in doing if m.person_id != booked.person_id),
            ),
        )
        summary = readable(found)
        if summary is None:
            # A name the guard cannot tell from another: no yes to it would count.
            return await no("summary_not_readable")
    return ToolOutcome(
        status="succeeded",
        content=_ACCEPTED,
        is_error=False,
        tool=tool.name,
        version=tool.version,
        summary=summary,
    )


# Code's words only: the model knows what it passed.
_ACCEPTED = (
    '{"status": "ok", "result": "summary_ready", "note": "Nothing is booked yet. The '
    "system adds the summary, its question and a yes and a no under your reply. Now "
    "write the reply: at most one or two short sentences with what the customer still "
    "needs to hear (an answer to something they asked; that the person they asked for "
    "is not free, that person named without אצל or with: דנה תפוסה בשעה הזו), or only "
    'a short thanks in their language. No details, no question, no choices."}'
)
