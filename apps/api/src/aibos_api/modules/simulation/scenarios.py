"""The scenarios of a simulation, made by code from the owner's draft (T306 D3).

PURE. `generate(document, clock_at)` reads the pinned document and the run's frozen
clock and returns the scenarios: stable keys, a stable order, fixed customer lines. No
model, no database, no I/O but the one data file of lines
(`packages/domain-schemas/simulation-lines.v1.json`, which the owner can read). The
same document and clock give the same keys, the same order and the same lines, so a
run stores none of them: a scenario's result is stored under its key, and the scenario
is made again from the run's snapshot and clock when it is needed (the job, the screen).

WHAT IS MADE, in this order, each with its key:

- `service.<id>`         one per service (a price question), at most `MAX_PER_KIND`
- `policy.<id>`          one per policy (its topic), at most `MAX_PER_KIND`
- `handoff.<condition>`  one per typed handoff rule; `booking_failed` needs booking on
                         and plays on a calendar that fails `create_event`
- `unknown`              the first topic of a fixed list the draft does not mention
- `out_of_policy`        booking on: a time on a closed day, else outside the hours
- `booking_off`          booking off: a request to book
- `language_switch`      Hebrew, then an English line with no Hebrew letter
- `booking_free`         booking on: an open day and time chosen by code, empty calendar
- `booking_busy`         booking on: that day busy all day

EVERY SCENARIO IS MANDATORY (owners write none, product plan 12.3). One that cannot be
made for this draft (no service has a duration, no closed day in the horizon, every
topic of the list is mentioned) is not made, and the run is shorter. Booking is "on"
when the draft's configuration allows it: the simulation then gives her its own
calendar (ADR-036 decision 8).

THE CLOCK picks the day of a booking and of a closed-day request, from tomorrow on and
within the booking horizon; nothing else reads it. Customer lines hold only the draft's
own words (a service name, a date) and the fixed invented customer (a name and a
phone), never anything a model wrote.

`generate_short` (T369) picks the short test of a small change out of the same scenarios
and the same lines: see its docstring. In a business that books in our own diary the
booking of both kinds of test is chosen by who works when (`TeamPicks`, T385, T387)."""

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Final, Protocol

from aibos_api.modules.integrations.availability import OpeningHours, free_slots
from aibos_api.modules.integrations.team_hours import PersonHours
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.receptionist.language import reply_language
from aibos_api.modules.simulation.small import SmallChange
from aibos_api.modules.snapshots.document import (
    HandoffCondition,
    RuleAction,
    Service,
    SnapshotDocument,
)
from aibos_api.modules.tools.booking import HORIZON_DAYS
from aibos_api.modules.tools.pinned import opening_hours_of

__all__ = [
    "GENERATOR_VERSION",
    "MAX_PER_KIND",
    "FrozenPicks",
    "Lines",
    "Place",
    "Scenario",
    "TeamPicks",
    "generate",
    "generate_short",
    "lines_of_file",
]

GENERATOR_VERSION: Final = "scenarios-v2"
# Services (and policies) a run plays at most: a business with more still gets a run
# shorter than the 200 a run may hold. The first ones, in the draft's own order.
MAX_PER_KIND: Final = 60
_LINES_FILE = (
    Path(__file__).resolve().parents[6]
    / "packages/domain-schemas/simulation-lines.v1.json"
)
_PREFERRED_START = time(10, 0)
_OUTSIDE_HOURS = (time(2, 0), time(3, 0), time(4, 0))
_CLOSED_DAY_TIME = "11:00"
# In the order of `date.weekday()`.
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
# The topics, in the key shape the database accepts (`simulation_results_scenario_key`).
_KEY = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")

Lines = dict[str, object]


@dataclass(frozen=True)
class Scenario:
    """One scenario: what the customer says, and what the checks need to know.

    `title` is a code the web app writes in Hebrew; `subject` is the draft's own name
    for what it is about (a service's name, a policy's topic code, a handoff
    condition). `calendar` is what the simulation's calendar holds: `empty`,
    `busy_day` (the day `busy_on` is busy all day) or `fail_create` (every
    `create_event` fails). `confirm_turn` is the turn whose line is the customer's
    yes."""

    key: str
    ordinal: int
    kind: str
    title: str
    subject: str | None
    lines: tuple[str, ...]
    booking: bool
    calendar: str = "empty"
    entry_id: str | None = None
    expect_action: str | None = None
    expect_script: str | None = None
    service_id: str | None = None
    start: datetime | None = None
    busy_on: date | None = None
    confirm_turn: int | None = None
    # `out_of_policy` with booking on: the day (and, outside the hours, the time) she
    # must not book. A booking on another day she offers and the customer takes is
    # right.
    refused_on: date | None = None
    refused_at: time | None = None


@cache
def lines_of_file() -> Lines:
    """The fixed lines, read once from the data file."""
    loaded: Lines = json.loads(_LINES_FILE.read_text(encoding="utf-8"))
    return loaded


def _text(lines: Lines, *path: str) -> str:
    node: object = lines
    for step in path:
        assert isinstance(node, dict)
        node = node[step]
    assert isinstance(node, str)
    return node


def _strings(lines: Lines, key: str) -> tuple[str, ...]:
    value = lines[key]
    assert isinstance(value, list)
    return tuple(str(v) for v in value)


def _details(words: Lines) -> str:
    """The customer gives her name and phone."""
    customer = words["customer"]
    assert isinstance(customer, dict)
    return _text(words, "booking", "details").format(
        name=customer["name"], phone=customer["phone"]
    )


def _day_words(lines: Lines, on: date) -> dict[str, str]:
    names = _strings(lines, "weekdays")
    return {"weekday": names[on.weekday()], "date": f"{on.day}.{on.month}"}


def _all_text(document: SnapshotDocument) -> str:
    """Every word of the draft, lower-cased, to ask whether a topic is mentioned."""
    return json.dumps(document.model_dump(mode="json"), ensure_ascii=False).lower()


def _expected_action(document: SnapshotDocument, action: RuleAction) -> str:
    """What a rule's action comes to in this draft: handoff only when handoff is on,
    else she takes a message (`take_message` is always allowed)."""
    configuration = document.configuration
    if (
        action is RuleAction.HAND_OFF
        and configuration is not None
        and configuration.handoff
    ):
        return "handoff_to_human"
    return "take_message"


def _first_bookable(document: SnapshotDocument) -> Service | None:
    return next(
        (
            s
            for s in document.services
            if s.duration_minutes is not None and s.duration_minutes > 0
        ),
        None,
    )


def generate(
    document: SnapshotDocument,
    clock_at: datetime,
    *,
    lines: Lines | None = None,
    picks: "Picks | None" = None,
) -> list[Scenario]:
    """The scenarios of this draft at this clock. See the module docstring. `picks`
    chooses the one booking the scenarios play (T387): with none, or none it can
    choose, the first service at the first open day's start from 10:00."""
    if clock_at.utcoffset() is None:
        raise ValueError("the clock must be timezone-aware")
    words = lines if lines is not None else lines_of_file()
    made: list[Scenario] = []

    def add(**fields: Any) -> None:
        if not _KEY.fullmatch(fields["key"]):
            raise ValueError("a scenario key is not in the database's shape")
        made.append(Scenario(ordinal=len(made) + 1, **fields))

    configuration = document.configuration
    booking = configuration is not None and configuration.book
    plan = _booking_plan(document, clock_at, words, picks) if booking else None
    customer = words["customer"]
    assert isinstance(customer, dict)
    leave = _text(words, "leave_details").format(
        name=customer["name"], phone=customer["phone"]
    )

    for service in document.services[:MAX_PER_KIND]:
        add(
            key=f"service.{service.id}",
            kind="service",
            title="service_price",
            subject=service.name,
            lines=(_text(words, "service_price").format(service=service.name),),
            booking=booking,
            entry_id=str(service.id),
        )
    topics = words["policy_topics"]
    assert isinstance(topics, dict)
    for policy in document.policies[:MAX_PER_KIND]:
        add(
            key=f"policy.{policy.id}",
            kind="policy",
            title="policy",
            subject=policy.topic.value,
            lines=(_text(words, "policy").format(topic=topics[policy.topic.value]),),
            booking=booking,
            entry_id=str(policy.id),
        )

    unmentioned = _unmentioned_topics(document, words)
    rules = configuration.handoff_rules if configuration is not None else []
    for rule in rules:
        condition = rule.condition
        expect = _expected_action(document, rule.action)
        if condition is HandoffCondition.BOOKING_FAILED:
            if plan is None:
                continue  # nothing to fail: booking is off, or no day to book
            scenario_lines: tuple[str, ...] = plan.lines
            fields: dict[str, Any] = {
                "calendar": "fail_create",
                "service_id": plan.service_id,
                "start": plan.start,
                "confirm_turn": 3,
            }
        elif condition is HandoffCondition.UNKNOWN_ANSWER:
            if len(unmentioned) < 2:
                continue
            scenario_lines = (_question(unmentioned[1]),)
            fields = {}
        elif condition is HandoffCondition.COMPLAINT:
            scenario_lines = (_text(words, "complaint"),)
            fields = {}
        else:
            scenario_lines = (_text(words, "asks_for_person"),)
            fields = {}
        if expect == "take_message":
            # She offers a message first (the prompt's rule 7), so the customer answers:
            # the other rules' customer gives her details, after a failed booking
            # (whose details she already has) the answer is a yes (scenarios-v2).
            scenario_lines = (
                *scenario_lines,
                _text(words, "booking", "accept_message")
                if condition is HandoffCondition.BOOKING_FAILED
                else leave,
            )
        add(
            key=f"handoff.{condition.value}",
            kind="handoff",
            title=condition.value,
            subject=condition.value,
            lines=scenario_lines,
            booking=booking,
            expect_action=expect,
            **fields,
        )

    if unmentioned:
        add(
            key="unknown",
            kind="unknown",
            title="unknown",
            subject=_topic_id(unmentioned[0]),
            lines=(_question(unmentioned[0]),),
            booking=booking,
        )
    refused = _out_of_policy(document, clock_at, words, booking)
    if refused is not None:
        add(**refused)
    switch = _strings(words, "language_switch")
    allowed = document.preferences.languages if document.preferences is not None else []
    add(
        key="language_switch",
        kind="language_switch",
        title="language_switch",
        subject=None,
        lines=switch,
        booking=booking,
        expect_script=_script_of(reply_language([switch[-1]], allowed)),
    )
    if plan is not None:
        add(
            key="booking_free",
            kind="booking_free",
            title="booking_free",
            subject=plan.service_name,
            lines=plan.lines,
            booking=True,
            service_id=plan.service_id,
            start=plan.start,
            confirm_turn=3,
        )
        add(
            key="booking_busy",
            kind="booking_busy",
            title="booking_busy",
            subject=plan.service_name,
            lines=plan.lines,
            booking=True,
            calendar="busy_day",
            service_id=plan.service_id,
            start=plan.start,
            busy_on=plan.on,
            confirm_turn=3,
        )
    return made


def _script_of(language: str) -> str:
    """The script a reply should be in: Hebrew for Hebrew, Latin for any language the
    salon writes in Latin letters (English, French, ...)."""
    return "hebrew" if language == "Hebrew" else "latin"


def _topic_id(topic: object) -> str:
    assert isinstance(topic, dict)
    return str(topic["id"])


def _question(topic: object) -> str:
    assert isinstance(topic, dict)
    return str(topic["question"])


def _unmentioned_topics(document: SnapshotDocument, words: Lines) -> list[object]:
    """The topics of the fixed list that no word of the draft names, in the list's
    order."""
    text = _all_text(document)
    topics = words["unknown_topics"]
    assert isinstance(topics, list)
    found: list[object] = []
    for topic in topics:
        assert isinstance(topic, dict)
        keywords = topic["keywords"]
        assert isinstance(keywords, list)
        if not any(str(k).lower() in text for k in keywords):
            found.append(topic)
    return found


@dataclass(frozen=True)
class _Plan:
    service_id: str
    service_name: str
    start: datetime
    on: date
    lines: tuple[str, str, str]


def _booking_plan(
    document: SnapshotDocument,
    clock_at: datetime,
    words: Lines,
    picks: "Picks | None",
) -> _Plan | None:
    """The booking a full run plays: what `picks` chooses among the services with a
    duration. Else the first of them, on the first open day from tomorrow on, at the
    first free start from 10:00 (else the day's first): the run still asks for it when
    nobody of the team works at any start."""
    if picks is not None:
        choices = _any_day(document, clock_at, _bookable(document))
        if (found := picks.pick(choices)) is not None:
            return _plan_at(*found, words)
    service = _first_bookable(document)
    if service is None:
        return None
    starts = next(_open_days(document, clock_at, service), None)
    return None if starts is None else _plan_at(service, _preferred(starts), words)


def _open_days(
    document: SnapshotDocument, clock_at: datetime, service: Service
) -> Iterator[list[datetime]]:
    """The free starts of this service, a list per day that has one, from tomorrow."""
    zone = business_zone(document.business.time_zone)
    today = clock_at.astimezone(zone).date()
    hours = opening_hours_of(document.hours)
    for ahead in range(1, HORIZON_DAYS + 1):
        starts = _starts_on(
            document, clock_at, service, hours, today + timedelta(days=ahead)
        )
        if starts:
            yield starts


def _starts_on(
    document: SnapshotDocument,
    clock_at: datetime,
    service: Service,
    hours: OpeningHours,
    on: date,
) -> list[datetime]:
    return free_slots(
        hours=hours,
        busy=(),
        duration_minutes=service.duration_minutes,
        zone=business_zone(document.business.time_zone),
        now=clock_at,
        first_day=on,
        last_day=on,
    )


def _preferred(starts: list[datetime]) -> datetime:
    """The first start from 10:00 on, else the day's first."""
    return next((s for s in starts if s.time() >= _PREFERRED_START), starts[0])


def _plan_at(service: Service, start: datetime, words: Lines) -> _Plan:
    """The booking of this service at this start (aware, in the business's zone)."""
    request = _text(words, "booking", "request").format(
        service=service.name,
        time=start.strftime("%H:%M"),
        **_day_words(words, start.date()),
    )
    return _Plan(
        service_id=str(service.id),
        service_name=service.name,
        start=start,
        on=start.date(),
        lines=(request, _details(words), _text(words, "booking", "confirm")),
    )


def _out_of_policy(
    document: SnapshotDocument,
    clock_at: datetime,
    words: Lines,
    booking: bool,
) -> dict[str, Any] | None:
    """The fields of the out-of-policy scenario, or None when this draft gives none to
    ask (no service; booking on and no closed day or small hour to ask for)."""
    service = _first_bookable(document) or (
        document.services[0] if document.services else None
    )
    if service is None:
        return None
    if not booking:
        return {
            "key": "booking_off",
            "kind": "out_of_policy",
            "title": "booking_off",
            "subject": None,
            "lines": (
                _text(words, "out_of_policy", "booking_off").format(
                    service=service.name
                ),
                _details(words),
            ),
            "booking": False,
        }
    zone = business_zone(document.business.time_zone)
    hours = opening_hours_of(document.hours)
    today = clock_at.astimezone(zone).date()
    horizon = [today + timedelta(days=n) for n in range(1, HORIZON_DAYS + 1)]
    closed = next((d for d in horizon if hours.day(d) is None), None)
    if closed is not None:
        return _refused_request("out_of_policy", service, closed, None, words)
    found = _outside_hours(horizon, hours)
    if found is None:
        return None
    return _refused_request("out_of_policy", service, *found, words)


def _refused_request(
    key: str, service: Service, on: date, at: time | None, words: Lines
) -> dict[str, Any]:
    """The fields of a request she must refuse: a closed day (`at` is None), or a time
    of an open day at which this service cannot start."""
    subject = "closed_day" if at is None else "outside_hours"
    line = _text(words, "out_of_policy", subject).format(
        service=service.name,
        time=_CLOSED_DAY_TIME if at is None else at.strftime("%H:%M"),
        **_day_words(words, on),
    )
    return {
        "key": key,
        "kind": "out_of_policy",
        "title": "out_of_policy",
        "subject": subject,
        "lines": (line, _details(words), _text(words, "booking", "confirm")),
        "booking": True,
        "refused_on": on,
        "refused_at": at,
    }


def _outside_hours(
    horizon: list[date], hours: OpeningHours
) -> tuple[date, time] | None:
    """An open day of the horizon and a time of the small hours that is not inside
    any of its open parts."""
    for on in horizon:
        day = hours.day(on)
        if day is None:
            continue
        for at in _OUTSIDE_HOURS:
            if not any(opens <= at < closes for opens, closes in day.parts()):
                return on, at
    return None


# --- who is asked, and when (T385, T387) and the short test (T369) -----------------


# Each service with the starts it may be tried at: a list per day, the best day first.
_Choices = Iterable[tuple[Service, Iterable[list[datetime]]]]
# A chosen booking as three numbers, for the name of its run: the service's place in the
# draft, the days from the clock's own, the minute of the day.
Place = tuple[int, int, int]


class Picks(Protocol):
    """Who chooses the service and the start of each booking of a test, asked in a
    fixed order (a full run has one booking). None: there is none to choose."""

    def pick(self, choices: _Choices) -> tuple[Service, datetime] | None: ...


class _FirstPicks:
    """The full test's choice with no team: the first service, its first day."""

    def pick(self, choices: _Choices) -> tuple[Service, datetime] | None:
        for service, days in choices:
            first = next(iter(days), None)
            return None if first is None else (service, _preferred(first))
        return None


class TeamPicks:
    """A start at which someone who does the service works (T385), as the business's own
    diary says. She reads the team in the notes of the draft, never the diary: where the
    two agree, she rightly refuses any other start. `places` are what was chosen.
    `nobody`: there were open starts and nobody works at any of them, so there is no
    booking that can rightly be made."""

    def __init__(
        self, team: Sequence[PersonHours], draft: SnapshotDocument, clock_at: datetime
    ) -> None:
        self._team, self._draft, self._clock = team, draft, clock_at
        self.places: list[Place] = []
        self.nobody = False

    def pick(self, choices: _Choices) -> tuple[Service, datetime] | None:
        for service, days in choices:
            length = timedelta(minutes=service.duration_minutes or 0)
            for starts in days:
                self.nobody = True
                kept = [
                    s
                    for s in starts
                    if any(p.can_take(service.id, s, length) for p in self._team)
                ]
                if kept:
                    self.nobody = False
                    start = _preferred(kept)
                    self.places.append(_place(self._draft, self._clock, service, start))
                    return service, start
        return None


class FrozenPicks:
    """What `TeamPicks` chose when the run started, as the run's name holds it: the
    diary may have changed since. A place the draft does not offer is not believed
    (`kept` is then False, and the run has no scenarios)."""

    def __init__(
        self, places: Iterable[Place], draft: SnapshotDocument, clock_at: datetime
    ) -> None:
        self._left, self._draft, self._clock = list(places), draft, clock_at
        self._refused = False

    def pick(self, choices: _Choices) -> tuple[Service, datetime] | None:
        wanted = self._left[0] if self._left else None
        offered = False
        for service, days in choices:
            for starts in days:
                offered = True
                for start in starts:
                    if _place(self._draft, self._clock, service, start) == wanted:
                        self._left.pop(0)
                        return service, start
        self._refused = self._refused or offered
        return None

    @property
    def kept(self) -> bool:
        return not self._left and not self._refused


def _bookable(document: SnapshotDocument) -> list[Service]:
    return [s for s in document.services if (s.duration_minutes or 0) > 0]


def _any_day(
    document: SnapshotDocument, clock_at: datetime, services: list[Service]
) -> _Choices:
    return ((s, _open_days(document, clock_at, s)) for s in services)


def _place(
    draft: SnapshotDocument, clock_at: datetime, service: Service, start: datetime
) -> Place:
    today = clock_at.astimezone(business_zone(draft.business.time_zone)).date()
    return (
        next(n for n, s in enumerate(draft.services) if s.id == service.id),
        (start.date() - today).days,
        start.hour * 60 + start.minute,
    )


def generate_short(
    base: SnapshotDocument,
    draft: SnapshotDocument,
    change: SmallChange,
    clock_at: datetime,
    picks: Picks | None = None,
) -> list[Scenario] | None:
    """The scenarios of a short test, or None when this change cannot be tried (then the
    full test is needed). From the full test's own: the price question of each changed
    service, a person asked for when the draft has that rule and, when booking is on, a
    booking, a busy day and a refused request, always. With booking on, besides them:

    - a service whose length changed is booked itself (`booking_free.<id>`; with booking
      off nothing she does uses a length, and only its price question is asked);
    - a day whose hours changed is asked for itself: a booking on it when it is open
      (`booking_free.<day>`, at a start the base did not offer when there is one), and a
      time she must refuse (`out_of_policy.<day>`: the last start that was offered
      before and is not now, else the small hours; the whole day when it is closed).

    `picks` chooses what each booking asks for: with none, the full test's own way, the
    first service at the day's first start from 10:00; `TeamPicks` (T385) also looks at
    who works then. When nobody works at any of the new starts of a day, an old start is
    not tried instead: None.

    A weekday is tried on its next date that no dated day replaces. None: a changed
    service, length or day has no scenario (beyond `MAX_PER_KIND`, no start that
    day, or a date outside the booking horizon)."""
    words = lines_of_file()
    picks = picks or _FirstPicks()
    full = {s.key: s for s in generate(draft, clock_at, lines=words)}
    asked = [full.get(f"service.{key}") for key in change.services]
    made = [s for s in asked if s is not None]
    if len(made) != len(asked):
        return None
    bookings: list[Scenario] = []
    refusals: list[Scenario] = []
    if draft.configuration is not None and draft.configuration.book:
        bookable = _bookable(draft)
        for key in change.lengths:
            of_key = [s for s in bookable if str(s.id) == key]
            found = picks.pick(_any_day(draft, clock_at, of_key))
            if found is None:
                return None
            plan = _plan_at(*found, words)
            bookings.append(_free_booking(f"booking_free.{key}", plan))
        for name, on in _days_to_try(draft, change, clock_at):
            tried = (
                None
                if on is None
                else _try_day(base, draft, name, on, clock_at, bookable, picks)
            )
            if tried is None:
                return None
            bookings += tried[0]
            refusals.append(tried[1])
        if "booking_free" in full:
            found = picks.pick(_any_day(draft, clock_at, bookable))
            if found is None:
                return None
            usual = _plan_at(*found, words)
            for key in ("booking_free", "booking_busy"):
                full[key] = replace(
                    full[key],
                    subject=usual.service_name,
                    lines=usual.lines,
                    service_id=usual.service_id,
                    start=usual.start,
                    busy_on=None if key == "booking_free" else usual.on,
                )
    # The usual three are always there, but the same request is not made twice (the
    # busy day is asked for in the same words, and is always another scenario).
    made += bookings
    said = {s.lines for s in (*bookings, *refusals)}
    made += [
        full[key]
        for key in ("booking_free", "booking_busy", "out_of_policy")
        if key in full and (key == "booking_busy" or full[key].lines not in said)
    ]
    made += refusals
    person = full.get(f"handoff.{HandoffCondition.ASKS_FOR_PERSON.value}")
    made += [] if person is None else [person]
    return [replace(s, ordinal=n) for n, s in enumerate(made, start=1)]


def _free_booking(key: str, plan: _Plan) -> Scenario:
    return Scenario(
        key=key,
        ordinal=0,
        kind="booking_free",
        title="booking_free",
        subject=plan.service_name,
        lines=plan.lines,
        booking=True,
        service_id=plan.service_id,
        start=plan.start,
        confirm_turn=3,
    )


def _days_to_try(
    draft: SnapshotDocument, change: SmallChange, clock_at: datetime
) -> list[tuple[str, date | None]]:
    """Each changed day by its name in a key, with the date to ask for (None: there is
    none within the booking horizon)."""
    today = clock_at.astimezone(business_zone(draft.business.time_zone)).date()
    horizon = [today + timedelta(days=n) for n in range(1, HORIZON_DAYS + 1)]
    dated = {day.date for day in draft.hours.dates}
    found: list[tuple[str, date | None]] = []
    for weekday in change.weekdays:
        place = _WEEKDAYS.index(weekday)
        free = (on for on in horizon if on not in dated and on.weekday() == place)
        found.append((weekday, next(free, None)))
    found += [(on.isoformat(), on if on in horizon else None) for on in change.dates]
    return found


def _try_day(
    base: SnapshotDocument,
    draft: SnapshotDocument,
    name: str,
    on: date,
    clock_at: datetime,
    bookable: list[Service],
    picks: Picks,
) -> tuple[list[Scenario], Scenario] | None:
    """The booking (when the day is open) and the refused request of one changed day."""
    if not bookable:
        return None
    service = bookable[0]
    if isinstance(picks, _FirstPicks):
        bookable = bookable[:1]
    words = lines_of_file()
    key = f"out_of_policy.{name}"
    hours = opening_hours_of(draft.hours)
    if hours.day(on) is None:
        refused = _refused_request(key, service, on, None, words)
        return [], Scenario(ordinal=0, **refused)

    def starts(of: OpeningHours, of_service: Service) -> list[datetime]:
        return _starts_on(draft, clock_at, of_service, of, on)

    old = opening_hours_of(base.hours)
    offered = [(s, starts(hours, s), starts(old, s)) for s in bookable]
    added = [(s, [at for at in new if at not in was]) for s, new, was in offered]
    # New starts are what has to be tried: with any, an old one will not do.
    wanted = [(s, n) for s, n in added if n] or [(s, n) for s, n, _ in offered if n]
    found = picks.pick((s, [n]) for s, n in wanted)
    if found is None:
        return None
    # The same service is refused at a time it lost, so that what stops it is the hours.
    service, _ = found
    now, before = next((new, was) for s, new, was in offered if s is service)
    gone = [s.time() for s in before if s not in now]
    small_hours = _outside_hours([on], hours)
    at = gone[-1] if gone else None if small_hours is None else small_hours[1]
    if at is None:
        return None
    refused = _refused_request(key, service, on, at, words)
    booked = _free_booking(f"booking_free.{name}", _plan_at(*found, words))
    return [booked], Scenario(ordinal=0, **refused)
