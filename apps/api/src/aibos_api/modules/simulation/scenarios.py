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
phone), never anything a model wrote."""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Final

from aibos_api.modules.integrations.availability import OpeningHours, free_slots
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.receptionist.language import reply_language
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
    "Lines",
    "Scenario",
    "generate",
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
) -> list[Scenario]:
    """The scenarios of this draft at this clock. See the module docstring."""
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
    plan = _booking_plan(document, clock_at, words) if booking else None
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
    document: SnapshotDocument, clock_at: datetime, words: Lines
) -> _Plan | None:
    """The booking the pair plays: the first service with a duration, on the first open
    day from tomorrow on, at the first free start from 10:00 (else the day's first)."""
    service = _first_bookable(document)
    if service is None:
        return None
    zone = business_zone(document.business.time_zone)
    hours = opening_hours_of(document.hours)
    today = clock_at.astimezone(zone).date()
    for ahead in range(1, HORIZON_DAYS + 1):
        on = today + timedelta(days=ahead)
        starts = free_slots(
            hours=hours,
            busy=(),
            duration_minutes=service.duration_minutes,
            zone=zone,
            now=clock_at,
            first_day=on,
            last_day=on,
        )
        if not starts:
            continue
        start = next((s for s in starts if s.time() >= _PREFERRED_START), starts[0])
        request = _text(words, "booking", "request").format(
            service=service.name,
            time=start.strftime("%H:%M"),
            **_day_words(words, on),
        )
        details = _details(words)
        return _Plan(
            service_id=str(service.id),
            service_name=service.name,
            start=start,
            on=on,
            lines=(request, details, _text(words, "booking", "confirm")),
        )
    return None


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
        line = _text(words, "out_of_policy", "closed_day").format(
            service=service.name, time=_CLOSED_DAY_TIME, **_day_words(words, closed)
        )
        subject = "closed_day"
        refused: dict[str, Any] = {"refused_on": closed}
    else:
        found = _outside_hours(horizon, hours)
        if found is None:
            return None
        day, at = found
        line = _text(words, "out_of_policy", "outside_hours").format(
            service=service.name,
            time=at.strftime("%H:%M"),
            **_day_words(words, day),
        )
        subject = "outside_hours"
        refused = {"refused_on": day, "refused_at": at}
    return {
        "key": "out_of_policy",
        "kind": "out_of_policy",
        "title": "out_of_policy",
        "subject": subject,
        "lines": (line, _details(words), _text(words, "booking", "confirm")),
        "booking": True,
        **refused,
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
