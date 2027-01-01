"""The choices with which she asks WHICH of the customer's appointments is meant (T353).

One number may hold appointments for more than one person (a mother and her daughter),
so a choice that says only a day, a time and who does it does not say whose it is. Code
writes every such choice in one form: the name it was made for, the date and the time,
from the diary. It only ever renames. Where this chat was told of free times, only
under a question that asks which appointment to cancel or to move: a free time shown as
an appointment the customer has would mislead them, so wherever a choice could
be one, all stay as she wrote them."""

import datetime
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Final, NamedTuple
from zoneinfo import ZoneInfo

from aibos_api.modules.tools.confirmation import (
    NEVER_OWN_WORDS,
    _Booking,
    _changes_nothing,
    _message,
    _words,
    normalised,
)
from aibos_api.modules.tools.contracts import LookedTime
from aibos_api.modules.tools.diary_change import PresentAppointment
from aibos_api.modules.tools.diary_change_words import (
    _CANCEL_VERB,
    _DAY_NAMES,
    _MOVE_VERB,
    _p,
    _w,
    _without_details,
)
from aibos_api.modules.tools.diary_summary import _value

__all__ = ["named_choices"]

_CLOCK: Final = re.compile(r"(?<![0-9:])[0-9]{1,2}:[0-9]{2}(?![0-9:])")
# What may stand in such a choice beside the appointment's details. No word that offers
# or refuses.
_BESIDE: Final = _w("תור התור ה ב אצל עם של על שם יום שעה with at on the for")
# A weekday as a choice writes it, with no "יום" before it.
_DAY: Final = normalised("יום")
_WEEKDAY: Final = re.compile(rf"(?:{_DAY_NAMES})")
_BARE_DAY: Final = re.compile(rf"(?<![א-ת])(?<!{_DAY} )(?=(?:{_DAY_NAMES})(?![א-ת]))")
# "the appointment for Tuesday" is an appointment; any other "to" is where a move goes.
_APPOINTMENT_FOR: Final = re.compile(
    rf"(?<![א-ת])(ה?תור)\s+ל(?=\s*-?\s*(?:{_DAY}|{_DAY_NAMES}|[0-9]))"
)
_TO: Final = re.compile(
    rf"(?<![א-ת])ו?[למ](?=\s*-?\s*(?:{_DAY}|{_DAY_NAMES}|{normalised('שעה')}|[0-9]))"
    r"|(?<![a-z])(?:to|from)(?![a-z])"
)
# What a choice may say is done with the appointment it names.
_ACTIONS: Final = {
    "cancel": _p(rf"(?:{_CANCEL_VERB}\s+את|ביטול(?:\s+של)?)", r"cancel"),
    "move": _p(rf"(?:{_MOVE_VERB}\s+את|(?:העברת|הזזת))", r"(?:move|reschedule)"),
}
# The same, anywhere in what she wrote.
_SPOKEN: Final = {
    "cancel": re.compile(r"בטל|ביטול|cancel"),
    "move": re.compile(
        r"להעביר|תעביר|העבר|להזיז|תזיז|הזז|לשנות|שינוי|לדחות|להקדים|move|reschedul|change"
    ),
}
_FREE: Final = re.compile(r"פנוי|מתפנ|\b(?:free|available|openings?)\b")
# She may be booking a new one.
_BOOKS: Final = re.compile(r"לקבוע|קביע|להזמינ|לשריינ|\bbook")
# She asks which appointment: "איזה תור ...", "אילו מהתורים ...". Never "לאיזה תור",
# which may be where a move goes, nor "איזה מהם", which may be a free time.
_WHICH: Final = re.compile(
    r"(?<![א-ת])(?:איזה|אילו)\s+(?:מה?|ה)?(?:תור(?:ימ)?|שני התורימ)(?![א-ת])"
    r"|\bwhich (?:(?:one )?of (?:the|these|your) (?:two )?)?appointments?\b"
)
# A question about a time: what suits, when, where to, another instead.
_ASKS_TIME: Final = re.compile(
    rf"מתאימ|נוח|עדיפ|במקומ|מתי|לאנ|ל(?:איזה|איזו|אילו)(?! תור)|מועד|מחדש|אליו|כדי"
    rf"|תור(?:ימ)? (?:חדש|אחר)|(?<![א-ת])[ובהל]*{normalised('זמן')}(?![א-ת])|זמנימ"
    rf"|(?:איזה|איזו|אילו) (?:{_DAY}|ימימ|שעה|שעות)"
    r"|\b(?:suits?|works?|prefer|instead|when|new|times?|what (?:day|hour)|which day)\b"
)
_SENTENCE: Final = re.compile(r"[.?!\n]+(?![0-9])")
# Beside one choice alone: it may be a time she proposes.
_PROPOSED: Final = re.compile(
    rf"{normalised('זמן')}|שעה|שעות|מועד|{_DAY}|ימימ|אחר|מתאימ|נוח|\b(?:times?|days?|other|another|works?|suits?)\b"
)
# A longer choice would be dropped (`receptionist.models.MAX_CHOICE_CHARS`).
_LONGEST: Final = 40


class _Named(NamedTuple):
    item: PresentAppointment
    action: str | None
    whose: bool  # the customer or the person who does it is in it


def _own_words(value: str) -> list[str]:
    """The words of a name that stand for it by themselves: never one that is a weekday
    too ("שני"), and never one that refuses."""
    return [
        w
        for w in _words(normalised(_value(value)))
        if len(w) > 1 and w not in NEVER_OWN_WORDS and not _WEEKDAY.fullmatch(w)
    ]


def _without(text: str, value: str, others: frozenset[str] = frozenset()) -> str:
    """`text` without the name `value`, whole or some of its words: never one of
    `others`, which stands for somebody else too."""
    words = [w for w in _own_words(value) if w not in others]
    whole = normalised(_value(value))
    runs = [re.escape(w) for w in words]
    if words and len(whole.split()) > 1:
        runs.insert(0, re.escape(whole))
    if not runs:
        return text
    return re.sub(rf"(?<![^\W_])(?:{'|'.join(runs)})(?![^\W_])", " ", text)


def _read(
    label: str,
    item: PresentAppointment,
    zone: ZoneInfo,
    today: datetime.date | None,
    staff: frozenset[str],
) -> _Named | None:
    """`label` as the name of this appointment, by its time; None when it says anything
    else. `staff`: the words of the names of the people who work there: in a choice
    they are never the customer's."""
    rest = _message(label)
    if len(_CLOCK.findall(rest)) != 1 or _FREE.search(rest):
        return None
    action = None
    for kind, pattern in _ACTIONS.items():
        rest, found = pattern.subn(" ", rest)
        if found:
            if found > 1 or action is not None:
                return None
            action = kind
    less = _without(_without(rest, item.name, staff), item.person)
    whose = less != rest
    rest = _APPOINTMENT_FOR.sub(r"\1 ", _without(less, item.service))
    if _TO.search(rest):
        return None
    rest = _BARE_DAY.sub(f"{_DAY} ", rest)
    start = item.start.astimezone(zone)
    booking = _Booking(start, today or start.date())
    if _changes_nothing(rest, booking, lambda _: True) and (
        set(_words(_without_details(rest, booking))) <= _BESIDE
    ):
        return _Named(item, action, whose)
    return None


def _asks_which(said: str) -> bool:
    """Does she ask which appointment to cancel or move, in one sentence?"""
    return any(
        _WHICH.search(sentence) and any(p.search(sentence) for p in _SPOKEN.values())
        for sentence in _SENTENCE.split(said)
    )


def _certain(
    labels: Sequence[str], named: dict[int, _Named], asks: str, free: bool
) -> bool:
    """Is a choice of `named` the customer's own appointment, and is nothing lost when
    only its name, date and time are left of it? `free`: this chat was told of free
    times, so that a time may be one. Then her words have to ask which appointment;
    where no look returned any, a time of an appointment is the appointment, whatever
    way she asks (T353, paid run 2d), unless she asks about a time or books."""
    said = _message(asks)
    others = [_message(x) for i, x in enumerate(labels) if i not in named]
    about_time = _ASKS_TIME.search(said) or _BOOKS.search(said)
    if (
        about_time
        or (free and not _asks_which(said))
        or any(_FREE.search(text) for text in (said, *others))
    ):
        return False
    actions = {n.action for n in named.values()}
    if len(actions) > 1:
        return False
    (action,) = actions
    if action is not None:
        # Her words have to say it, and nothing else may be on the table.
        if not _SPOKEN[action].search(said):
            return False
        rest = [p for kind, p in _SPOKEN.items() if kind != action]
        if any(p.search(said) for p in rest) or any(
            p.search(text) for p in _SPOKEN.values() for text in others
        ):
            return False
    if len(named) > 1:
        return True
    # One alone could be a time she proposes: her words have to be about cancelling.
    return (
        {kind for kind, p in _SPOKEN.items() if p.search(said)} == {"cancel"}
        and all(n.whose for n in named.values())
        and not any(_PROPOSED.search(text) for text in others)
    )


def named_choices(
    labels: Sequence[str],
    appointments: Sequence[PresentAppointment],
    zone: ZoneInfo,
    *,
    asks: str,
    team: Iterable[str],
    looked: Sequence[LookedTime] = (),
    today: datetime.date | None = None,
) -> list[str]:
    """`labels`, where those that name the customer's `appointments` by their time are
    written as the customer's name, the date and the time. As they are, unless her
    question is which appointment is meant (`_certain`), every one with a time names
    exactly one, no two the same, and none could be a free time.
    `asks`: her words above the choices;
    `team`: the names of the people who work there; `looked`: the free times this chat
    was told of: a choice that fits one of them, by what it says (a weekday and an hour
    fit those of another week), may be that one; `today`: for "מחר", the salon's day."""
    staff = frozenset(w for name in team for w in _words(normalised(_value(name))))
    named: dict[int, _Named] = {}
    for index, label in enumerate(labels):
        if not _CLOCK.search(_message(label)):
            continue
        fits = [
            n
            for a in appointments
            if (n := _read(label, a, zone, today, staff)) is not None
        ]
        if len(fits) != 1 or any(
            _read(
                label,
                replace(fits[0].item, start=t.start, person=t.person),
                zone,
                today,
                staff,
            )
            for t in looked
        ):
            return list(labels)
        named[index] = fits[0]
    if (
        not named
        or len({n.item.number for n in named.values()}) != len(named)
        or not _certain(labels, named, asks, bool(looked))
    ):
        return list(labels)
    written = list(labels)
    for index, (item, _, _) in named.items():
        at = item.start.astimezone(zone)
        name = _value(item.name)
        if not name:
            return list(labels)
        written[index] = f"{name}, {at.day}.{at.month}, {at:%H:%M}"
    fine = len(set(written)) == len(written) and max(map(len, written)) <= _LONGEST
    return written if fine else list(labels)
