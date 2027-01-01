"""What a small change is, and the scenarios of its short test (T369): pure, no model,
no database. What matters is that the rule fails closed: every section and field of the
document that is not on the short list needs the full test."""

from copy import deepcopy
from datetime import UTC, date, datetime, time
from typing import Any

import pytest
from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    Scenario,
    generate,
    generate_short,
)
from aibos_api.modules.simulation.short import (
    base_version_of,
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
