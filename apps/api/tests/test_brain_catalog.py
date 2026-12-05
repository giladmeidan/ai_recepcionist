"""The salon template, the requirement catalog (T203 step 1, criterion 1): it is checked
when it loads, and the salon's own file holds what the brief asks of it. What the
catalog says about a Brain is `test_brain_coverage.py`."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import (
    SCHEMA_PATH,
    TEMPLATE_PATH,
    Catalog,
    Check,
    CheckIs,
    render_schema,
    salon_catalog,
    text_key_problems,
)
from aibos_api.modules.brain.models import PolicyTopic
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
MESSAGES = {
    locale: json.loads((ROOT / f"apps/web/messages/{locale}.json").read_text("utf-8"))
    for locale in ("he", "en")
}
Json = dict[str, Any]


def raw() -> Json:
    data: Json = json.loads(TEMPLATE_PATH.read_text("utf-8"))
    return data


def requirement(data: Json, rid: str) -> Json:
    found: Json = next(r for r in data["requirements"] if r["id"] == rid)
    return found


def refused(data: Json) -> str:
    with pytest.raises(ValidationError) as caught:
        Catalog.model_validate(data)
    return str(caught.value)


# --- the salon's file -----------------------------------------------------------------


def test_the_salon_template_loads_and_every_text_key_is_in_both_locales() -> None:
    catalog = salon_catalog()
    assert catalog.vertical == "salon"
    assert text_key_problems(catalog, MESSAGES) == []


def test_it_walks_the_twelve_policy_topics_each_weekday_and_the_brief_s_list() -> None:
    catalog = salon_catalog()
    checks = [r.satisfied_by for r in catalog.requirements]
    topics = {
        c.arg for c in checks if isinstance(c, CheckIs) and c.check == Check.HAS_POLICY
    }
    assert topics == {t.value for t in PolicyTopic}
    days = {
        c.arg
        for c in checks
        if isinstance(c, CheckIs) and c.check == Check.WEEKDAY_KNOWN
    }
    assert days == set(range(7))
    ids = {r.id for r in catalog.requirements}
    for needed in (
        "location.city",
        "location.phone",
        "services.any",
        "services.prices",
        "services.durations",
        "staff.any",
        "preferences.handoff_rules",
        "preferences.greeting",
    ):
        assert needed in ids


def test_it_has_a_real_depends_on_and_a_real_applies_if() -> None:
    catalog = salon_catalog()
    assert any(r.depends_on for r in catalog.requirements)
    assert any(r.applies_if is not None for r in catalog.requirements)


def test_the_critical_list_is_the_owner_s_decision_2() -> None:
    critical = {r.id for r in salon_catalog().requirements if r.tier == "critical"}
    assert critical == {
        "location.city",
        "location.phone",
        *(
            f"hours.{d}"
            for d in (
                "sunday",
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
            )
        ),
        "services.any",
        "services.prices",
        "policies.cancellation",
        "policies.late_arrival",
        "policies.no_show",
        "policies.deposit",
        "policies.payment_methods",
        "preferences.handoff_rules",
    }


def test_the_committed_json_schema_is_the_models() -> None:
    assert SCHEMA_PATH.read_text("utf-8") == render_schema(), (
        f"{SCHEMA_PATH.name} is stale: regenerate it with\n"
        "  uv run --locked --all-packages python -m aibos_api.modules.brain.catalog\n"
    )


# --- what loading refuses, each naming the requirement --------------------------------


def test_an_unknown_check_is_refused_naming_the_id() -> None:
    data = raw()
    requirement(data, "services.any")["satisfied_by"] = {"check": "has_unicorn"}
    assert "services.any" in refused(data)


def test_an_unknown_predicate_is_refused_naming_the_id() -> None:
    data = raw()
    requirement(data, "staff.specialties")["applies_if"] = {"predicate": "is_open"}
    assert "staff.specialties" in refused(data)


@pytest.mark.parametrize(
    "field",
    [
        "location.fax",  # no such field
        "services.name",  # a list kind: no single value to read
        "location",  # no field at all
    ],
)
def test_an_unknown_field_is_refused_naming_the_id(field: str) -> None:
    data = raw()
    requirement(data, "location.city")["satisfied_by"] = {"field": field}
    assert "location.city" in refused(data)


def test_an_unknown_field_in_applies_if_is_refused_naming_the_id() -> None:
    data = raw()
    requirement(data, "preferences.greeting")["applies_if"] = {
        "field": "preferences.mood",
        "equals": "calm",
    }
    assert "preferences.greeting" in refused(data)


@pytest.mark.parametrize(
    ("check", "arg"),
    [
        ("weekday_known", 7),
        ("weekday_known", None),
        ("has_policy", "parking"),
        ("has_service", 1),
    ],
)
def test_a_check_with_a_wrong_argument_is_refused_naming_the_id(
    check: str, arg: Any
) -> None:
    data = raw()
    satisfied: Json = {"check": check}
    if arg is not None:
        satisfied["arg"] = arg
    requirement(data, "hours.sunday")["satisfied_by"] = satisfied
    assert "hours.sunday" in refused(data)


def test_a_depends_on_cycle_is_refused_naming_the_ids() -> None:
    data = raw()
    requirement(data, "services.any")["depends_on"] = ["services.prices"]
    message = refused(data)
    assert "services.any" in message
    assert "services.prices" in message


def test_a_requirement_that_depends_on_itself_is_refused() -> None:
    data = raw()
    requirement(data, "location.city")["depends_on"] = ["location.city"]
    assert "location.city" in refused(data)


def test_an_unknown_dependency_or_group_and_a_repeated_id_are_refused() -> None:
    data = raw()
    requirement(data, "staff.specialties")["depends_on"] = ["staff.many"]
    assert "staff.specialties" in refused(data)

    data = raw()
    requirement(data, "staff.any")["group"] = "team"
    assert "staff.any" in refused(data)

    data = raw()
    data["requirements"].append(copy.deepcopy(requirement(data, "location.city")))
    assert "location.city" in refused(data)


def test_a_text_key_missing_in_one_locale_names_the_id_and_the_locale() -> None:
    catalog = salon_catalog()
    messages = copy.deepcopy(MESSAGES)
    del messages["en"]["Catalog"]["policies"]["pets"]["why"]
    del messages["he"]["Catalog"]["groups"]["staff"]
    assert text_key_problems(catalog, messages) == [
        'group "staff": key "Catalog.groups.staff" is missing in "he"',
        (
            'requirement "policies.pets": '
            'key "Catalog.policies.pets.why" is missing in "en"'
        ),
    ]
