"""What a small change is, and the scenarios of its short test (T369): pure, no model,
no database. What matters is that the rule fails closed: every section and field of the
document that is not on the short list needs the full test."""

from copy import deepcopy
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from aibos_api.modules.integrations.availability import Interval
from aibos_api.modules.integrations.team_hours import PersonHours
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    Scenario,
    TeamPicks,
    generate,
    generate_short,
)
from aibos_api.modules.simulation.short import (
    TEAM_PREFIX,
    base_version_of,
    full_generator,
    is_full_name,
    scenarios_of_run,
    short_generator,
)
from aibos_api.modules.simulation.small import NotSmall, SmallChange, small_change
from aibos_api.modules.snapshots.document import SnapshotDocument

from tests.support.booking_world import document
from tests.support.demo_document import demo_document

# A Monday morning in Jerusalem (winter time, UTC+2).
CLOCK = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)
type Body = dict[str, Any]

# The demo salon without its holidays, so a test's own date is the only one.
DEMO, _ = demo_document()
BASE = DEMO.model_copy(update={"hours": DEMO.hours.model_copy(update={"dates": []})})
BODY: Body = BASE.model_dump(mode="json")


def read(body: Body) -> SnapshotDocument:
    return SnapshotDocument.model_validate(body)


def edited(*path_and_value: Any) -> SnapshotDocument:
    """The demo salon with one value replaced: `edited("services", 0, "name", "x")`."""
    body = deepcopy(BODY)
    *path, last, value = path_and_value
    node: Any = body
    for step in path:
        node = node[step]
    node[last] = value
    return read(body)


def small(draft: SnapshotDocument, base: SnapshotDocument = BASE) -> SmallChange:
    change = small_change(base, draft)
    assert isinstance(change, SmallChange), change
    return change


def short(
    draft: SnapshotDocument, base: SnapshotDocument = BASE
) -> list[Scenario] | None:
    return generate_short(base, draft, small(draft, base), CLOCK)


def dated(on: str, opens: str | None, closes: str | None, **more: Any) -> Body:
    return {
        "id": "00000000-0000-0000-0000-0000000000d1",
        "source": "owner",
        "date": on,
        "is_closed": opens is None,
        "opens_at": opens,
        "closes_at": closes,
        "break_starts_at": None,
        "break_ends_at": None,
        "note": None,
        **more,
    }


FIRST = str(BASE.services[0].id)
PRICE = {"kind": "fixed", "amount": "999.00", "currency": "ILS"}


# --- small ------------------------------------------------------------------------


def test_a_price_a_length_a_weekday_and_a_date_are_small() -> None:
    assert small(edited("services", 0, "price", PRICE)) == SmallChange(
        (FIRST,), (), (), ()
    )
    assert small(edited("services", 0, "duration_minutes", 35)) == SmallChange(
        (FIRST,), (FIRST,), (), ()
    )
    assert small(edited("hours", "weekly", 0, "opens_at", "08:00")).weekdays == (
        "sunday",
    )
    added = edited("hours", "dates", [dated("2027-03-07", None, None)])
    assert small(added).dates == (date(2027, 3, 7),)
    assert small(BASE, added).dates == (date(2027, 3, 7),)  # and its removal
    later = edited("hours", "dates", [dated("2027-03-07", "10:00", "12:00")])
    assert small(later, added).dates == (date(2027, 3, 7),)


def test_three_entries_are_small_and_four_are_not() -> None:
    body = deepcopy(BODY)
    for n in range(2):
        body["services"][n]["price"] = PRICE
        body["services"][n]["duration_minutes"] = 35  # one entry, two fields
    body["hours"]["weekly"][0]["opens_at"] = "08:00"
    assert isinstance(small_change(BASE, read(body)), SmallChange)
    body["hours"]["dates"].append(dated("2027-03-07", None, None))
    assert small_change(BASE, read(body)) is NotSmall.TOO_MANY


def test_the_same_document_has_nothing_to_test() -> None:
    assert small_change(BASE, BASE) is NotSmall.NOTHING_CHANGED


def _leaves(node: Any, path: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    if isinstance(node, dict):
        return [p for k, v in node.items() for p in _leaves(v, (*path, k))] or [path]
    if isinstance(node, list):
        return [p for n, v in enumerate(node) for p in _leaves(v, (*path, n))] or [path]
    return [path]


_SMALL_SERVICE = {"price", "duration_minutes", "source"}
_NOT_HOURS = {"day", "date", "note"}


def _may_be_small(path: tuple[Any, ...]) -> bool:
    if path[0] == "services" and len(path) > 2:
        return path[2] in _SMALL_SERVICE
    return path[0] == "hours" and len(path) > 3 and path[3] not in _NOT_HOURS


class _Raw:
    """A draft of any shape: the rule reads the whole dump and the booking switch."""

    def __init__(self, body: Body) -> None:
        self.body, self.configuration = body, DEMO.configuration

    def model_dump(self, *, mode: str) -> Body:
        return self.body


def test_every_other_field_of_the_document_needs_the_full_test() -> None:
    """Each leaf of the demo salon is changed, one at a time, past any validation: the
    rule must not rest on what the editor allows."""
    demo: Body = DEMO.model_dump(mode="json")
    paths = _leaves(demo)
    assert {p[0] for p in paths} == set(demo)  # every section is there
    checked = 0
    for path in paths:
        body = deepcopy(demo)
        node: Any = body
        for step in path[:-1]:
            node = node[step]
        node[path[-1]] = "2099-01-01"
        change = small_change(DEMO, _Raw(body))  # type: ignore[arg-type]
        if _may_be_small(path):
            assert isinstance(change, SmallChange), path
        else:
            assert change is NotSmall.OTHER_DETAIL, path
            checked += 1
    assert checked > 50


def test_a_section_nobody_knows_yet_needs_the_full_test() -> None:
    class Later(SnapshotDocument):
        gifts: list[str]

    draft = Later.model_validate({**deepcopy(BODY), "gifts": ["x"]})
    assert small_change(BASE, draft) is NotSmall.OTHER_DETAIL


def test_added_removed_and_reordered_entries_need_the_full_test() -> None:
    body = deepcopy(BODY)
    gone = body["services"].pop()
    assert small_change(BASE, read(body)) is NotSmall.OTHER_DETAIL
    assert small_change(read(body), BASE) is NotSmall.OTHER_DETAIL
    body["services"].insert(0, gone)
    assert small_change(BASE, read(body)) is NotSmall.OTHER_DETAIL
    body = deepcopy(BODY)
    body["hours"]["weekly"].pop()
    assert small_change(BASE, read(body)) is NotSmall.OTHER_DETAIL
    assert small_change(read(body), BASE) is NotSmall.OTHER_DETAIL


def test_a_note_on_a_date_is_not_its_hours() -> None:
    plain = edited("hours", "dates", [dated("2027-03-07", None, None)])
    noted = edited("hours", "dates", [dated("2027-03-07", None, None, note="חג")])
    for base, draft in ((BASE, noted), (noted, BASE), (plain, noted)):
        assert small_change(base, draft) is NotSmall.OTHER_DETAIL


def test_hours_with_booking_off_and_an_old_document_need_the_full_test() -> None:
    off = document(book=False).model_dump(mode="json")
    later = deepcopy(off)
    later["hours"]["weekly"][0]["opens_at"] = "08:00"
    change = small_change(read(off), read(later))
    assert change is NotSmall.HOURS_WITHOUT_BOOKING
    priced = deepcopy(off)
    priced["services"][0]["price"] = PRICE
    assert isinstance(small_change(read(off), read(priced)), SmallChange)
    first = document(version=1)
    assert small_change(first, document()) is NotSmall.OTHER_DETAIL


# --- the scenarios ------------------------------------------------------------------


def keys(made: list[Scenario] | None) -> list[str]:
    assert made is not None
    assert [s.ordinal for s in made] == list(range(1, len(made) + 1))
    return [s.key for s in made]


def test_a_price_is_asked_with_the_risky_scenarios_of_the_full_test() -> None:
    draft = edited("services", 0, "price", PRICE)
    made = short(draft)
    assert keys(made) == [
        f"service.{FIRST}",
        "booking_free",
        "booking_busy",
        "out_of_policy",
        "handoff.asks_for_person",
    ]
    full = {s.key: s for s in generate(draft, CLOCK)}
    assert made is not None
    for scenario in made:
        same = full[scenario.key]
        assert (scenario.lines, scenario.kind) == (same.lines, same.kind)


def test_a_length_is_tried_by_booking_that_service() -> None:
    second = str(BASE.services[1].id)
    made = short(edited("services", 1, "duration_minutes", 35))
    assert keys(made)[:3] == [
        f"service.{second}",
        f"booking_free.{second}",
        "booking_free",
    ]
    assert made is not None and made[1].service_id == second


def test_shorter_hours_are_tried_on_that_day_at_a_time_that_was_open() -> None:
    sunday = BASE.hours.weekly[0]
    assert sunday.day.value == "sunday" and sunday.closes_at is not None
    draft = edited("hours", "weekly", 0, "closes_at", "15:00")
    made = short(draft)
    assert keys(made) == [
        "booking_free.sunday",
        "booking_free",
        "booking_busy",
        "out_of_policy",
        "out_of_policy.sunday",
        "handoff.asks_for_person",
    ]
    assert made is not None
    free, refused = made[0], made[4]
    assert free.start is not None and free.start.date() == date(2027, 3, 7)
    assert free.start.time() < time(15)
    assert refused.refused_on == date(2027, 3, 7)
    assert refused.refused_at is not None and refused.refused_at >= time(14)
    assert refused.refused_at.strftime("%H:%M") in refused.lines[0]


def test_longer_hours_are_tried_at_a_start_that_was_not_there() -> None:
    made = short(edited("hours", "weekly", 0, "opens_at", "06:00"))
    assert made is not None and made[0].start is not None
    assert made[0].start.time() < time(9)
    assert made[4].refused_at == time(2)  # nothing was taken away: the small hours


def test_a_day_now_closed_is_asked_for_and_refused_whole() -> None:
    draft = edited("hours", "dates", [dated("2027-03-02", None, None)])
    made = short(draft)
    assert keys(made) == [
        "booking_free",
        "booking_busy",
        "out_of_policy.2027-03-02",
        "handoff.asks_for_person",
    ]
    assert made is not None
    refused = made[2]
    assert (refused.refused_on, refused.refused_at) == (date(2027, 3, 2), None)
    assert refused.subject == "closed_day" and "2.3" in refused.lines[0]
    assert made[0].start is not None and made[0].start.date() == date(2027, 3, 3)


def test_a_weekday_is_tried_on_a_date_no_dated_day_replaces() -> None:
    base = edited("hours", "dates", [dated("2027-03-07", None, None)])
    body = base.model_dump(mode="json")
    body["hours"]["weekly"][0]["closes_at"] = "15:00"
    made = short(read(body), base)
    assert made is not None and made[0].start is not None
    assert made[0].start.date() == date(2027, 3, 14)


@pytest.mark.parametrize("on", ["2027-02-01", "2027-03-01", "2027-03-16"])
def test_a_date_that_cannot_be_booked_cannot_be_tried(on: str) -> None:
    assert short(edited("hours", "dates", [dated(on, None, None)])) is None


def test_hours_no_service_fits_in_and_a_removed_length_cannot_be_tried() -> None:
    tiny = edited("hours", "dates", [dated("2027-03-02", "09:00", "09:10")])
    assert short(tiny) is None
    assert short(edited("services", 0, "duration_minutes", None)) is None


def test_the_usual_booking_scenarios_are_always_played() -> None:
    """A changed day or length adds to them (review C1); only the very same request is
    not made twice, and a busy day is never left out."""
    drafts = [
        edited("services", 0, "duration_minutes", 35),
        *(edited("hours", "weekly", n, "closes_at", "15:00") for n in range(5)),
    ]
    for draft in drafts:
        made = short(draft)
        full = {s.key: s for s in generate(draft, CLOCK)}
        assert made is not None
        assert "booking_busy" in keys(made)
        for key in ("booking_free", "out_of_policy"):
            assert full[key].lines in {s.lines for s in made}


def test_the_largest_short_test_is_ten_scenarios() -> None:
    body = deepcopy(BODY)
    for n in (0, 3, 4):
        body["hours"]["weekly"][n]["closes_at"] = "15:00"
    assert len(keys(short(read(body)))) == 10


def test_three_lengths_are_nine_scenarios() -> None:
    body = deepcopy(BODY)
    for n in range(3):
        body["services"][n]["duration_minutes"] = 35
    made = short(read(body))
    assert len(keys(made)) == 9 and len(set(keys(made))) == 9


# --- the name of a run --------------------------------------------------------------


def test_a_run_is_short_only_by_its_exact_name() -> None:
    assert short_generator(12) == f"{GENERATOR_VERSION}-short-v12"
    assert base_version_of(short_generator(12)) == 12
    for other in (
        GENERATOR_VERSION,
        f"{GENERATOR_VERSION}-short-v0",
        f"{GENERATOR_VERSION}-short-v01",
        f"{GENERATOR_VERSION}-short-v1x",
        "scenarios-v1-short-v1",
    ):
        assert base_version_of(other) is None


def test_the_scenarios_are_made_again_from_the_name_or_not_at_all() -> None:
    draft = edited("services", 0, "price", PRICE)
    name = short_generator(1)
    assert scenarios_of_run(name, draft, CLOCK, BASE) == short(draft)
    assert scenarios_of_run(GENERATOR_VERSION, draft, CLOCK) == generate(draft, CLOCK)
    assert scenarios_of_run(name, draft, CLOCK) is None
    assert scenarios_of_run("scenarios-v1", draft, CLOCK, BASE) is None
    renamed = edited("services", 0, "name", "אחר")
    assert scenarios_of_run(name, renamed, CLOCK, BASE) is None


# --- who works when (T385) ----------------------------------------------------------

ZONE = business_zone(BASE.business.time_zone)


def person(*services: int, off: tuple[Interval, ...] = (), **days: str) -> PersonHours:
    """Someone who does these services of the demo salon, `sun="10:00-16:00"`."""
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    shifts = []
    for name, hours in days.items():
        opens, closes = (time.fromisoformat(at) for at in hours.split("-"))
        shifts.append((names.index(name), opens, closes))
    ids = frozenset(BASE.services[n].id for n in services)
    return PersonHours(ids, tuple(shifts), off)


def staffed(
    draft: SnapshotDocument, *team: PersonHours
) -> tuple[list[Scenario] | None, TeamPicks]:
    picks = TeamPicks(team, draft, CLOCK)
    return generate_short(BASE, draft, small(draft), CLOCK, picks), picks


def by_key(made: list[Scenario] | None) -> dict[str, Scenario]:
    assert made is not None
    return {s.key: s for s in made}


def later_sunday() -> tuple[SnapshotDocument, time]:
    """The demo salon open two hours longer on Sunday, and when it closed before."""
    closes = BASE.hours.weekly[0].closes_at
    assert closes is not None
    was = time.fromisoformat(str(closes))
    return edited(
        "hours", "weekly", 0, "closes_at", f"{was.hour + 2:02}:{was.minute:02}"
    ), was


def test_a_new_hour_is_tried_with_a_service_someone_does_then() -> None:
    draft, was = later_sunday()
    end = f"{was.hour + 2:02}:00"
    # The first service's only worker leaves early; the second's stays.
    made, picks = staffed(
        draft, person(0, sun="10:00-16:00"), person(1, sun=f"09:00-{end}")
    )
    free = by_key(made)["booking_free.sunday"]
    assert free.service_id == str(BASE.services[1].id)
    length = BASE.services[1].duration_minutes
    assert free.start is not None and length is not None
    assert free.start.date() == date(2027, 3, 7)
    assert free.start + timedelta(minutes=length) > datetime.combine(
        date(2027, 3, 7), was, ZONE
    )
    assert free.start.strftime("%H:%M") in free.lines[0]
    assert BASE.services[1].name in free.lines[0]
    assert not picks.nobody


def test_without_a_team_the_first_service_is_asked_for_as_ever() -> None:
    """Review m3: 15 more minutes give only the longer service a new start."""
    body = deepcopy(BODY)
    body["services"][0]["duration_minutes"] = 30
    body["services"][1]["duration_minutes"] = 45
    base = read(body)
    was = time.fromisoformat(body["hours"]["weekly"][0]["closes_at"])
    body["hours"]["weekly"][0]["closes_at"] = f"{was.hour}:{was.minute + 15:02}"
    draft = read(body)
    change = small(draft, base)
    free = by_key(generate_short(base, draft, change, CLOCK))["booking_free.sunday"]
    assert free.service_id == FIRST
    picks = TeamPicks([person(0, 1, sun="08:00-23:00")], draft, CLOCK)
    made = generate_short(base, draft, change, CLOCK, picks)
    assert by_key(made)["booking_free.sunday"].service_id == str(BASE.services[1].id)


def test_a_new_hour_in_which_nobody_works_is_not_tried_at_an_old_one() -> None:
    draft, was = later_sunday()
    made, picks = staffed(draft, person(0, 1, 2, sun=f"09:00-{was:%H:%M}"))
    assert made is None and picks.nobody


def test_the_usual_booking_goes_to_a_day_its_worker_is_there() -> None:
    """A changed price, and the first service's worker comes on Thursdays only."""
    draft = edited("services", 0, "price", PRICE)
    made, _ = staffed(draft, person(0, thu="12:00-15:00"))
    for key in ("booking_free", "booking_busy"):
        found = by_key(made)[key]
        assert found.start == datetime(2027, 3, 4, 12, tzinfo=ZONE)
        assert found.service_id == FIRST and "12:00" in found.lines[0]
    assert by_key(made)["booking_busy"].busy_on == date(2027, 3, 4)
    assert by_key(made)["booking_free"].busy_on is None
    none, picks = staffed(draft, person(0, thu="12:00-12:10"))
    assert none is None and picks.nobody


def test_a_changed_length_is_tried_with_that_service_or_not_at_all() -> None:
    draft = edited("services", 1, "duration_minutes", 35)
    second = str(BASE.services[1].id)
    made, _ = staffed(draft, person(0, tue="09:00-17:00"), person(1, wed="13:00-17:00"))
    tried = by_key(made)[f"booking_free.{second}"]
    assert tried.service_id == second
    assert tried.start == datetime(2027, 3, 3, 13, tzinfo=ZONE)
    none, picks = staffed(draft, person(0, tue="09:00-17:00"))
    assert none is None and picks.nobody


def test_the_refused_time_is_asked_for_the_service_that_was_picked() -> None:
    """Review E2 and E3: shorter hours, and a first service nobody does or that does not
    fit the day any more."""
    for first_length in (BASE.services[0].duration_minutes, 600):
        body = deepcopy(BODY)
        body["services"][0]["duration_minutes"] = first_length
        base = read(body)
        body["hours"]["weekly"][0]["closes_at"] = "15:00"
        draft = read(body)
        team = [person(1, sun="09:00-19:00", mon="09:00-17:00")]
        picks = TeamPicks(team, draft, CLOCK)
        made = generate_short(base, draft, small(draft, base), CLOCK, picks)
        refused = by_key(made)["out_of_policy.sunday"]
        assert BASE.services[1].name in refused.lines[0]
        assert refused.refused_at is not None and refused.refused_at >= time(14)
        name = short_generator(1, picks.places)
        assert scenarios_of_run(name, draft, CLOCK, base) == made


def test_time_off_and_the_end_of_a_shift_are_respected() -> None:
    at = datetime(2027, 3, 4, 12, tzinfo=ZONE)
    half = timedelta(minutes=30)
    service = BASE.services[0].id
    here = person(0, thu="12:00-15:00")
    assert here.can_take(service, at, half)
    assert here.can_take(service, at + 5 * half, half)
    assert not here.can_take(service, at + 5 * half, 2 * half)  # ends too late
    assert not here.can_take(service, at - half, half)
    assert not here.can_take(service, at + timedelta(days=1), half)
    assert not here.can_take(BASE.services[1].id, at, half)
    # Time off is kept in UTC: 12:30 to 13:00 in Jerusalem.
    away = (Interval(at.astimezone(UTC) + half, at.astimezone(UTC) + 2 * half),)
    away_person = person(0, off=away, thu="12:00-15:00")
    assert away_person.can_take(service, at, half)
    assert not away_person.can_take(service, at, 2 * half)
    assert not away_person.can_take(service, at + half, half)
    assert away_person.can_take(service, at + 2 * half, half)
    late = PersonHours(frozenset({service}), ((3, time(20), time(23, 59)),))
    assert not late.can_take(service, at + timedelta(hours=11, minutes=45), half)


def test_a_closed_day_and_booking_off_need_nobody() -> None:
    closed = edited("hours", "dates", [dated("2027-03-02", None, None)])
    made, _ = staffed(closed, person(0, thu="12:00-15:00"))
    assert "out_of_policy.2027-03-02" in by_key(made)
    body = deepcopy(BODY)
    body["configuration"]["book"] = False
    base = read(body)
    body["services"][0]["price"] = PRICE
    draft = read(body)
    picks = TeamPicks([], draft, CLOCK)
    made = generate_short(base, draft, small(draft, base), CLOCK, picks)
    assert made is not None and picks.places == []


def test_the_name_holds_the_bookings_that_were_chosen() -> None:
    body = deepcopy(BODY)
    for n in range(3):
        body["services"][n]["duration_minutes"] = 35
    for draft in (later_sunday()[0], edited("services", 0, "price", PRICE), read(body)):
        made, picks = staffed(
            draft,
            person(0, 2, sun="10:00-16:00", thu="12:00-15:00"),
            person(1, sun="09:00-23:30"),
        )
        name = short_generator(999_999_999, picks.places)
        assert made is not None and len(name) <= 64
        assert base_version_of(name) == 999_999_999
        # The same scenarios with no team at hand: the diary may have changed since.
        assert scenarios_of_run(name, draft, CLOCK, BASE) == made
        assert scenarios_of_run(short_generator(1), draft, CLOCK, BASE) != made


def test_a_name_with_bookings_the_draft_does_not_offer_makes_no_scenarios() -> None:
    draft = edited("services", 0, "price", PRICE)
    _, picks = staffed(draft, person(0, thu="12:00-15:00"))
    (place,) = picks.places
    service, days, minute = place
    for places in (
        [place, place],  # one too many
        [(service, days, 2 * 60)],  # closed then
        [(service, days, minute + 1)],  # not a start
        [(service, 0, minute)],  # today
        [(1295, days, minute)],  # no such service
    ):
        name = short_generator(1, places)
        assert base_version_of(name) == 1
        assert scenarios_of_run(name, draft, CLOCK, BASE) is None
    good = short_generator(1, [place])
    for broken in (good[:-1], f"{good}-", good.upper(), f"{good}0"):
        assert base_version_of(broken) is None
    with pytest.raises(ValueError):
        short_generator(1, [(1296, 1, 600)])


# --- the full test asks for a time someone on the team works (T387) ------------------

BOOKINGS = ("booking_free", "booking_busy", "handoff.booking_failed")


def full(
    *team: PersonHours, draft: SnapshotDocument = BASE
) -> tuple[list[Scenario], TeamPicks]:
    picks = TeamPicks(team, draft, CLOCK)
    return generate(draft, CLOCK, picks=picks), picks


def asked(made: list[Scenario], service: int, at: datetime) -> None:
    """Every booking of the full run asks for this service at this time."""
    found = by_key(made)
    for key in BOOKINGS:
        scenario = found[key]
        assert scenario.service_id == str(BASE.services[service].id), key
        assert scenario.start == at, key
        assert BASE.services[service].name in scenario.lines[0], key
        assert at.strftime("%H:%M") in scenario.lines[0], key
    assert found["booking_busy"].busy_on == at.date()


@pytest.mark.parametrize(
    ("team", "service", "at"),
    [
        # The first service's worker comes later that first open day (Tuesday).
        ([person(0, tue="14:00-18:00")], 0, datetime(2027, 3, 2, 14, tzinfo=ZONE)),
        # ... or only on another day.
        ([person(0, thu="12:00-15:00")], 0, datetime(2027, 3, 4, 12, tzinfo=ZONE)),
        # Nobody does the first service; somebody does the second.
        ([person(1, wed="13:00-17:00")], 1, datetime(2027, 3, 3, 13, tzinfo=ZONE)),
    ],
)
def test_the_full_run_asks_for_a_time_someone_works(
    team: list[PersonHours], service: int, at: datetime
) -> None:
    usual = generate(BASE, CLOCK)
    first = by_key(usual)["booking_free"]
    assert first.start == datetime(2027, 3, 2, 10, tzinfo=ZONE)
    made, picks = full(*team)
    asked(made, service, at)
    assert not picks.nobody
    # Nothing else of the run changes: the same scenarios, and the other lines.
    assert [s.key for s in made] == [s.key for s in usual]
    assert [s for s in made if s.key not in BOOKINGS] == [
        s for s in usual if s.key not in BOOKINGS
    ]


def test_the_full_runs_name_holds_its_booking_whatever_the_diary_says_later() -> None:
    made, picks = full(person(1, wed="13:00-17:00"))
    name = full_generator(picks.places)
    assert name.startswith(f"{GENERATOR_VERSION}-team-") and len(name) == 24
    assert is_full_name(name) and is_full_name(GENERATOR_VERSION)
    assert scenarios_of_run(name, BASE, CLOCK) == made  # no team at hand
    assert scenarios_of_run(GENERATOR_VERSION, BASE, CLOCK) != made
    assert full_generator(()) == GENERATOR_VERSION
    with pytest.raises(ValueError):
        full_generator([*picks.places, *picks.places])


def test_a_full_name_with_a_booking_the_draft_does_not_offer_makes_nothing() -> None:
    _, picks = full(person(0, thu="12:00-15:00"))
    ((service, days, minute),) = picks.places
    for place in (
        (service, days, 2 * 60),  # closed then
        (service, days, minute + 1),  # not a start
        (service, 0, minute),  # today
        (1295, days, minute),  # no such service
    ):
        name = full_generator([place])
        assert is_full_name(name)
        assert scenarios_of_run(name, BASE, CLOCK) is None
    good = full_generator(picks.places)
    for broken in (good[:-1], f"{good}0", good.upper(), f"{good}-", TEAM_PREFIX,
                   good + good.removeprefix(TEAM_PREFIX), "scenarios-v2x"):  # fmt: skip
        assert not is_full_name(broken), broken
        assert scenarios_of_run(broken, BASE, CLOCK, BASE) is None, broken
    # With booking off there is no booking a name could hold.
    body = deepcopy(BODY)
    body["configuration"]["book"] = False
    assert scenarios_of_run(good, read(body), CLOCK) is None


def test_a_full_name_and_a_short_name_are_never_read_as_each_other() -> None:
    draft = edited("services", 0, "price", PRICE)
    _, picks = full(person(0, thu="12:00-15:00"), draft=draft)
    whole, short = full_generator(picks.places), short_generator(1, picks.places)
    assert "-short-" not in whole and base_version_of(whole) is None
    assert not is_full_name(short) and not is_full_name(short_generator(1))
    assert scenarios_of_run(short, draft, CLOCK) is None  # no base: not a full run
    # A base at hand does not make a full run short.
    assert scenarios_of_run(whole, draft, CLOCK, BASE) == generate(
        draft, CLOCK, picks=TeamPicks([person(0, thu="12:00-15:00")], draft, CLOCK)
    )


def test_when_nobody_works_the_full_run_asks_as_it_always_did() -> None:
    for team in (
        [],
        [person(0, 1, 2, sat="10:00-16:00")],
        [person(0, thu="12:00-12:10")],
    ):
        made, picks = full(*team)
        assert made == generate(BASE, CLOCK)  # the booking scenarios are still in it
        assert picks.nobody and picks.places == []
        assert full_generator(picks.places) == GENERATOR_VERSION


def test_with_booking_off_the_team_says_nothing_of_the_full_run() -> None:
    body = deepcopy(BODY)
    body["configuration"]["book"] = False
    draft = read(body)
    made, picks = full(draft=draft)
    assert made == generate(draft, CLOCK)
    assert not picks.nobody and picks.places == []
