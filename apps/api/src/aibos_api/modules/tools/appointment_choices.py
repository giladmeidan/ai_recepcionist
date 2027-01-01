"""The choices with which she asks WHICH of the customer's appointments is meant (T353).

One number may hold appointments for more than one person (a mother and her daughter),
so a choice that says only a day, a time and who does it does not say whose it is. Where
she wrote such choices code writes them: the name it was made for, the date and the
time, from the diary. It only ever renames: a choice that is anything else (a free time,
an answer, a move) is as she wrote it."""

import datetime
import re
from collections.abc import Sequence
from typing import Final
from zoneinfo import ZoneInfo

from aibos_api.modules.tools.confirmation import (
    _Booking,
    _changes_nothing,
    _message,
    _words,
    normalised,
)
from aibos_api.modules.tools.diary_change import PresentAppointment
from aibos_api.modules.tools.diary_change_words import (
    _DAY_NAMES,
    _w,
    _without_details,
)
from aibos_api.modules.tools.diary_summary import _value

__all__ = ["named_choices"]

_CLOCK: Final = re.compile(r"(?<![0-9:])[0-9]{1,2}:[0-9]{2}(?![0-9:])")
# What may stand in such a choice beside the appointment's details. No word that offers,
# refuses or moves ("ל").
_BESIDE: Final = _w("תור התור ה ב אצל עם של על שם יום שעה with at on the for")
# A weekday as a choice writes it, with no "יום" before it.
_DAY: Final = normalised("יום")
_BARE_DAY: Final = re.compile(rf"(?<![א-ת])(?<!{_DAY} )(?=(?:{_DAY_NAMES})(?![א-ת]))")
# A longer choice would be dropped (`receptionist.models.MAX_CHOICE_CHARS`).
_LONGEST: Final = 40


def _has(text: str, value: str) -> bool:
    return normalised(_value(value)) in text


def _is_only(label: str, item: PresentAppointment, zone: ZoneInfo) -> bool:
    """Does `label` name this appointment, with its time, and say nothing else?"""
    rest = _message(label)
    if len(_CLOCK.findall(rest)) != 1:
        return False
    for own in (item.name, item.service, item.person):
        rest = rest.replace(normalised(_value(own)), " ") if _value(own) else rest
    rest = _BARE_DAY.sub(f"{_DAY} ", rest)
    start = item.start.astimezone(zone)
    booking = _Booking(start, start.date())
    return (
        _changes_nothing(rest, booking, lambda _: True)
        and set(_words(_without_details(rest, booking))) <= _BESIDE
    )


def named_choices(
    labels: Sequence[str],
    appointments: Sequence[PresentAppointment],
    zone: ZoneInfo,
    offered: Sequence[datetime.datetime] = (),
) -> list[str]:
    """`labels`, where those that name the customer's `appointments` by their time say
    whose each is. As they are, unless every one with a time names one appointment, at
    least two are named, and one of them lacks its name. `offered`: the free times this
    turn's looks returned: one at an appointment's own time is another person's, so the
    choice may be an offer."""
    named: dict[int, PresentAppointment] = {}
    for index, label in enumerate(labels):
        if not _CLOCK.search(_message(label)):
            continue
        fits = [a for a in appointments if _is_only(label, a, zone)]
        if len(fits) != 1 or fits[0].start in offered:
            return list(labels)
        named[index] = fits[0]
    if len({a.number for a in named.values()}) < max(2, len(named)) or all(
        _has(_message(labels[i]), a.name) for i, a in named.items()
    ):
        return list(labels)
    written = list(labels)
    for index, item in named.items():
        at = item.start.astimezone(zone)
        name = _value(item.name)
        if not name:
            return list(labels)
        written[index] = f"{name}, {at.day}.{at.month}, {at:%H:%M}"
    fine = len(set(written)) == len(written) and max(map(len, written)) <= _LONGEST
    return written if fine else list(labels)
