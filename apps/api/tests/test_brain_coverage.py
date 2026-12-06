"""`coverage` (T203 step 1, criterion 2): what the catalog says about one Brain, the
owner's nones and the open suggestions. Pure, so every case is built in memory."""

import datetime
import json
import uuid
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.catalog import Catalog, salon_catalog
from aibos_api.modules.brain.coverage import (
    Coverage,
    OpenSuggestion,
    OwnerSaidNone,
    Status,
    coverage,
)
from aibos_api.modules.brain.models import (
    Brain,
    EmployeeEntry,
    EntryKind,
    HoursEntry,
    LocationEntry,
    PolicyEntry,
    PreferencesEntry,
    ServiceEntry,
)

ROOT = Path(__file__).resolve().parents[3]
STAMP = datetime.datetime(2026, 12, 5, 9, 0, tzinfo=datetime.UTC)
BUSINESS = uuid.UUID("00000000-0000-4000-8000-000000000001")
Json = dict[str, Any]


def keyed(**fields: Any) -> Json:
    return {"id": uuid.uuid4(), "source": "owner", "updated_at": STAMP, **fields}


def single(**fields: Any) -> Json:
    return {"source": "owner", "updated_at": STAMP, **fields}


def brain(**parts: Any) -> Brain:
    return Brain(business_id=BUSINESS, **parts)


def service(name: str, **fields: Any) -> ServiceEntry:
    return ServiceEntry.model_validate(keyed(name=name, **fields))


def status_of(result: Coverage, rid: str) -> Status:
    return next(r.status for r in result.requirements if r.id == rid)


def demo_brain() -> Brain:
    """The demo salon's file (`make demo-salon`) as the Brain it writes."""
    demo = json.loads(
        (ROOT / "packages/domain-schemas/demo-salon.he.json").read_text("utf-8")
    )
    return Brain.model_validate(
        {
            "business_id": BUSINESS,
            "location": single(**demo["location"]),
            "hours": [keyed(**h) for h in demo["hours"]],
            "services": [keyed(**s) for s in demo["services"]],
            "employees": [keyed(**e) for e in demo["employees"]],
            "policies": [keyed(**p) for p in demo["policies"]],
            "faqs": [keyed(**f) for f in demo["faqs"]],
            "preferences": single(**demo["preferences"]),
        }
    )


CATALOG = salon_catalog()
EVERY_ID = [r.id for r in CATALOG.requirements]


def test_an_empty_brain_has_every_requirement_missing() -> None:
    result = coverage(brain(), (), (), CATALOG)
    assert {r.status for r in result.requirements} == {Status.MISSING}
    assert [r.id for r in result.requirements] == EVERY_ID
    assert (result.done, result.total, result.percent) == (0, len(EVERY_ID), 0)
    assert result.missing_critical == tuple(
        r.id for r in CATALOG.requirements if r.tier == "critical"
    )


def test_an_unmet_depends_on_hides_the_dependent_until_it_is_met() -> None:
    empty = coverage(brain(), (), (), CATALOG)
    prices = next(r for r in empty.requirements if r.id == "services.prices")
    assert (prices.status, prices.blocked_by) == (Status.MISSING, ("services.any",))
    assert "services.prices" not in empty.candidates

    one = coverage(brain(services=[service("פן")]), (), (), CATALOG)
    assert status_of(one, "services.any") == Status.ANSWERED
    prices = next(r for r in one.requirements if r.id == "services.prices")
    assert (prices.status, prices.blocked_by) == (Status.MISSING, ())
    assert "services.prices" in one.candidates


def test_a_false_applies_if_is_not_applicable_and_leaves_the_count() -> None:
    alone = OwnerSaidNone(kind=EntryKind.EMPLOYEE, field=None, entry_id=None)
    result = coverage(brain(), (alone,), (), CATALOG)
    assert status_of(result, "staff.any") == Status.NONE
    assert status_of(result, "staff.specialties") == Status.NOT_APPLICABLE
    assert result.total == len(EVERY_ID) - 1
    assert result.done == 1
    staff = next(g for g in result.groups if g.group == "staff")
    assert (staff.done, staff.total) == (1, 1)


def test_a_field_equals_value_applies_if_reads_the_one_row_entry() -> None:
    catalog = Catalog.model_validate(
        {
            "vertical": "test",
            "version": 1,
            "groups": [{"id": "g", "label": "Catalog.groups.g"}],
            "requirements": [
                {
                    "id": "preferences.greeting",
                    "tier": "useful",
                    "group": "g",
                    "state": "preferences",
                    "depends_on": [],
                    "applies_if": {
                        "field": "preferences.reply_length",
                        "equals": "detailed",
                    },
                    "satisfied_by": {"field": "preferences.greeting"},
                    "source_usually_answers": False,
                    "hint": "Catalog.preferences.greeting.hint",
                    "why": "Catalog.preferences.greeting.why",
                }
            ],
        }
    )
    short = PreferencesEntry.model_validate(single(reply_length="short"))
    detailed = PreferencesEntry.model_validate(single(reply_length="detailed"))
    for prefs, expected in [
        (None, Status.NOT_APPLICABLE),
        (short, Status.NOT_APPLICABLE),
        (detailed, Status.MISSING),
    ]:
        result = coverage(brain(preferences=prefs), (), (), catalog)
        assert status_of(result, "preferences.greeting") == expected


def test_a_none_counts_as_done_for_a_field_a_section_and_one_entry() -> None:
    nameless = service("גוונים", price_kind="on_consultation")
    nones = (
        OwnerSaidNone(kind=EntryKind.LOCATION, field="website", entry_id=None),
        OwnerSaidNone(kind=EntryKind.FAQ, field=None, entry_id=None),
        OwnerSaidNone(
            kind=EntryKind.SERVICE, field="duration_minutes", entry_id=nameless.id
        ),
    )
    result = coverage(brain(services=[nameless]), nones, (), CATALOG)
    assert status_of(result, "location.website") == Status.NONE
    assert status_of(result, "faqs.any") == Status.NONE
    assert status_of(result, "services.durations") == Status.NONE
    assert status_of(result, "services.prices") == Status.ANSWERED
    assert result.done == 5  # the three nones, the service and its price


def test_a_value_beats_a_none() -> None:
    location = LocationEntry.model_validate(
        single(city="חיפה", website="https://salon.example")
    )
    timed = service("פן", duration_minutes=30)
    nones = (
        OwnerSaidNone(kind=EntryKind.LOCATION, field="website", entry_id=None),
        OwnerSaidNone(kind=EntryKind.SERVICE, field="duration_minutes", entry_id=None),
    )
    result = coverage(brain(location=location, services=[timed]), nones, (), CATALOG)
    assert status_of(result, "location.website") == Status.ANSWERED
    assert status_of(result, "services.durations") == Status.ANSWERED


def test_an_open_suggestion_is_waiting_and_never_a_candidate() -> None:
    unpriced = service("החלקה")
    suggestions = (
        OpenSuggestion(kind=EntryKind.LOCATION, entry_id=None, fields={"city": "חיפה"}),
        OpenSuggestion(
            kind=EntryKind.HOURS,
            entry_id=None,
            fields={"weekday": 5, "is_closed": True},
        ),
        OpenSuggestion(
            kind=EntryKind.POLICY,
            entry_id=None,
            fields={"topic": "deposit", "statement": "אין"},
        ),
        OpenSuggestion(
            kind=EntryKind.SERVICE,
            entry_id=unpriced.id,
            fields={"name": "החלקה", "price_kind": "fixed", "price_amount": "650.00"},
        ),
        # Thursday's suggestion makes Thursday wait, never another day.
        OpenSuggestion(kind=EntryKind.HOURS, entry_id=None, fields={"weekday": 4}),
    )
    result = coverage(brain(services=[unpriced]), (), suggestions, CATALOG)
    waiting = {r.id for r in result.requirements if r.status == Status.WAITING}
    assert waiting == {
        "location.city",
        "hours.friday",
        "hours.thursday",
        "policies.deposit",
        "services.prices",
    }
    assert waiting.isdisjoint(result.candidates)
    assert status_of(result, "hours.sunday") == Status.MISSING
    assert result.done == 1  # only the service itself


def test_the_demo_salon_s_numbers() -> None:
    result = coverage(demo_brain(), (), (), CATALOG)
    groups = {g.group: (g.done, g.total) for g in result.groups}
    assert groups == {
        "business": (6, 6),
        "services": (2, 3),
        "hours": (7, 7),
        "policies": (8, 13),
        "staff": (2, 2),
        "preferences": (3, 3),
    }
    assert (result.done, result.total, result.percent) == (28, 34, 82)
    assert result.missing_critical == ("services.prices",)
    assert result.candidates == (
        "services.prices",
        "policies.refunds",
        "policies.sensitivity_test",
        "policies.gift_vouchers",
        "policies.product_returns",
        "policies.pets",
    )


def test_the_same_input_gives_the_same_output_in_any_order() -> None:
    timed = service("פן")
    nones = [
        OwnerSaidNone(kind=EntryKind.LOCATION, field="website", entry_id=None),
        OwnerSaidNone(kind=EntryKind.EMPLOYEE, field=None, entry_id=None),
    ]
    suggestions = [
        OpenSuggestion(kind=EntryKind.HOURS, entry_id=None, fields={"weekday": 0}),
        OpenSuggestion(
            kind=EntryKind.SERVICE, entry_id=timed.id, fields={"duration_minutes": 30}
        ),
    ]
    one = coverage(brain(services=[timed]), nones, suggestions, CATALOG)
    again = coverage(brain(services=[timed]), nones[::-1], suggestions[::-1], CATALOG)
    assert one == again


def test_candidates_are_critical_first_then_held_back_then_skipped() -> None:
    hours = [
        HoursEntry.model_validate(keyed(weekday=d, is_closed=True)) for d in range(7)
    ]
    policies = [
        PolicyEntry.model_validate(keyed(topic=t, statement="כן"))
        for t in (
            "cancellation",
            "late_arrival",
            "no_show",
            "deposit",
            "payment_methods",
            "children",
            "walk_ins",
            "refunds",
            "sensitivity_test",
            "gift_vouchers",
            "product_returns",
        )
    ]
    staff = [EmployeeEntry.model_validate(keyed(name="דנה", specialties="צבע"))]
    location = LocationEntry.model_validate(
        single(
            city="חיפה",
            phone="04-000-0000",
            street="הרצל 1",
            website="https://salon.example",
            arrival_notes="חניה ברחוב",
        )
    )
    filled = brain(hours=hours, policies=policies, employees=staff, location=location)

    plain = coverage(filled, (), (), CATALOG)
    assert plain.candidates == (
        "services.any",  # critical, in catalog order
        "preferences.handoff_rules",
        "location.email",  # then useful, in catalog order
        "policies.pets",
        "faqs.any",
        "preferences.greeting",
        "preferences.tone",
    )

    later = coverage(
        filled,
        (),
        (),
        CATALOG,
        skipped=frozenset({"preferences.handoff_rules", "location.email"}),
        holds_back_sources=True,
    )
    assert later.candidates == (
        "policies.pets",
        "faqs.any",
        "preferences.greeting",
        "preferences.tone",
        "services.any",  # a source usually answers it, and the owner has one
        "preferences.handoff_rules",  # skipped: critical first
        "location.email",
    )


def test_a_group_just_talked_about_is_followed_up_first() -> None:
    """A service just named without a price: its price comes before the weekdays
    (T203's first eval run), critical before useful within the group; a skipped one
    stays last."""
    named = brain(services=[service("מסכה לשיער")])
    plain = coverage(named, (), (), CATALOG)
    assert plain.candidates[0] == "location.city"
    assert plain.candidates.index("hours.sunday") < plain.candidates.index(
        "services.prices"
    )
    followed = coverage(named, (), (), CATALOG, follow_up=frozenset({"services"}))
    assert followed.candidates[:2] == ("services.prices", "services.durations")
    assert followed.candidates[2:] == tuple(
        c for c in plain.candidates if not c.startswith("services.")
    )
    skipped = coverage(
        named,
        (),
        (),
        CATALOG,
        follow_up=frozenset({"services"}),
        skipped=frozenset({"services.prices"}),
        holds_back_sources=True,
    )
    assert skipped.candidates[0] == "services.durations"
    assert skipped.candidates[-1] == "services.prices"


# --- the step 2 panel's cases (fix pass) ----------------------------------------------


def test_a_price_never_rests_on_a_none() -> None:
    """A price is an amount or "on consultation": a none about it covers nothing, for
    one entry or for all of them, so the requirement stays missing and critical."""
    unpriced = service("פן")
    nones = (
        OwnerSaidNone(kind=EntryKind.SERVICE, field="price_kind", entry_id=unpriced.id),
        OwnerSaidNone(kind=EntryKind.SERVICE, field="price_kind", entry_id=None),
    )
    result = coverage(brain(services=[unpriced]), nones, (), CATALOG)
    assert status_of(result, "services.prices") == Status.MISSING
    assert "services.prices" in result.missing_critical


def test_a_critical_requirement_done_by_a_none_is_listed_apart() -> None:
    phone = OwnerSaidNone(kind=EntryKind.LOCATION, field="phone", entry_id=None)
    website = OwnerSaidNone(kind=EntryKind.LOCATION, field="website", entry_id=None)
    rules = PreferencesEntry.model_validate(single(handoff_rules="כל שאלה רפואית"))
    result = coverage(brain(preferences=rules), (phone, website), (), CATALOG)
    assert status_of(result, "location.phone") == Status.NONE
    assert result.critical_by_none == ("location.phone",)  # not website: useful
    assert "location.phone" not in result.missing_critical
    assert "preferences.handoff_rules" not in result.critical_by_none  # a value


def test_every_entry_is_missing_while_one_entry_is_and_another_has_a_none() -> None:
    """Mixed entries: the worst status wins, missing before waiting before none."""
    said, unsaid = service("פן"), service("תספורת")
    timed = service("צבע", duration_minutes=60, price_kind="fixed", price_amount="200")
    none = OwnerSaidNone(
        kind=EntryKind.SERVICE, field="duration_minutes", entry_id=said.id
    )
    result = coverage(brain(services=[said, unsaid, timed]), (none,), (), CATALOG)
    assert status_of(result, "services.durations") == Status.MISSING
    priced = coverage(brain(services=[timed, unsaid]), (), (), CATALOG)
    assert status_of(priced, "services.prices") == Status.MISSING
    assert "services.prices" in priced.missing_critical
    only_said = coverage(brain(services=[said, timed]), (none,), (), CATALOG)
    assert status_of(only_said, "services.durations") == Status.NONE


def test_a_suggestion_about_one_entry_does_not_make_another_wait() -> None:
    suggested, other = service("החלקה"), service("פן")
    price = OpenSuggestion(
        kind=EntryKind.SERVICE,
        entry_id=suggested.id,
        fields={"name": "החלקה", "price_kind": "fixed", "price_amount": "650.00"},
    )
    both = coverage(brain(services=[suggested, other]), (), (price,), CATALOG)
    assert status_of(both, "services.prices") == Status.MISSING
    alone = coverage(brain(services=[suggested]), (), (price,), CATALOG)
    assert status_of(alone, "services.prices") == Status.WAITING


def test_a_dependency_that_does_not_apply_makes_its_dependent_not_apply() -> None:
    def requirement(rid: str, **more: Any) -> Json:
        return {
            "id": rid,
            "tier": "useful",
            "group": "g",
            "state": "discovery",
            "depends_on": [],
            "applies_if": None,
            "source_usually_answers": False,
            "hint": f"Catalog.{rid}.hint",
            "why": f"Catalog.{rid}.why",
            **more,
        }

    catalog = Catalog.model_validate(
        {
            "vertical": "test",
            "version": 1,
            "groups": [{"id": "g", "label": "Catalog.groups.g"}],
            "requirements": [
                requirement(
                    "staff.any",
                    applies_if={"predicate": "has_service"},
                    satisfied_by={"check": "has_employee"},
                ),
                requirement(
                    "staff.specialties",
                    depends_on=["staff.any"],
                    satisfied_by={"check": "every_employee_has_specialties"},
                ),
            ],
        }
    )
    result = coverage(brain(), (), (), catalog)
    assert status_of(result, "staff.any") == Status.NOT_APPLICABLE
    assert status_of(result, "staff.specialties") == Status.NOT_APPLICABLE
    assert (result.done, result.total, result.candidates) == (0, 0, ())


def test_an_entry_beats_a_none_about_the_whole_section() -> None:
    nobody = OwnerSaidNone(kind=EntryKind.EMPLOYEE, field=None, entry_id=None)
    dana = EmployeeEntry.model_validate(keyed(name="דנה"))
    result = coverage(brain(employees=[dana]), (nobody,), (), CATALOG)
    assert status_of(result, "staff.any") == Status.ANSWERED
