"""The salon template, the requirement catalog (T203 step 1, criterion 1): it is checked
when it loads, and the salon's own file holds what the brief asks of it. What the
catalog says about a Brain is `test_brain_coverage.py`."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import (
    SCHEMA_PATH,
    TEMPLATE_PATH,
    Catalog,
    Check,
    CheckIs,
    PanelKind,
    panel_keys,
    render_schema,
    salon_catalog,
    text_key_problems,
    v2_gaps,
)
from aibos_api.modules.brain.models import EntryKind, PolicyTopic
from aibos_api.modules.onboarding.said import shown_text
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


# --- answer panels (T225 criterion 1) -------------------------------------------

YES_NO = ("yes", "no")
EXPECTED_PANELS: dict[str, tuple[PanelKind, tuple[str, ...]]] = {
    **{
        f"hours.{day}": (PanelKind.WEEK, ())
        for day in (
            "sunday",
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
        )
    },
    "services.any": (PanelKind.SERVICES, ()),
    "services.prices": (PanelKind.SERVICES, ()),
    "services.durations": (PanelKind.SERVICES, ()),
    "policies.deposit": (PanelKind.CHOICE_DETAIL, ("none", "some")),
    "policies.cancellation": (PanelKind.CHOICE_DETAIL, ("none", "some")),
    "policies.payment_methods": (
        PanelKind.MULTI,
        ("cash", "credit", "bit", "paybox", "transfer"),
    ),
    **{
        f"policies.{topic}": (PanelKind.CHOICE, YES_NO)
        for topic in (
            "walk_ins",
            "children",
            "pets",
            "gift_vouchers",
            "sensitivity_test",
        )
    },
}


def test_the_salon_template_has_the_panels_of_the_brief_and_no_others() -> None:
    found = {
        r.id: (r.panel.kind, tuple(o.id for o in r.panel.options))
        for r in salon_catalog().requirements
        if r.panel is not None
    }
    assert found == EXPECTED_PANELS


def test_the_two_detail_panels_and_the_payment_extras_are_as_the_brief_says() -> None:
    catalog = salon_catalog()
    deposit = catalog.requirement("policies.deposit").panel
    cancellation = catalog.requirement("policies.cancellation").panel
    payment = catalog.requirement("policies.payment_methods").panel
    assert deposit is not None
    assert cancellation is not None
    assert payment is not None
    assert [(o.id, o.detail) for o in deposit.options] == [
        ("none", None),
        ("some", "shekels"),
    ]
    assert [(o.id, o.detail) for o in cancellation.options] == [
        ("none", None),
        ("some", "hours"),
    ]
    assert payment.extras is True
    assert not any(
        r.panel.extras
        for r in catalog.requirements
        if r.panel is not None and r.id != "policies.payment_methods"
    )


def test_every_panel_key_is_in_both_locales_and_a_missing_one_names_it() -> None:
    catalog = salon_catalog()
    keys = {k for r in catalog.requirements for k in panel_keys(r)}
    assert "Catalog.policies.deposit.panel.some.detail" in keys
    assert "Catalog.policies.payment_methods.panel.sentence" in keys
    assert "Catalog.policies.pets.panel.no.sentence" in keys
    assert not any(k.startswith("Catalog.hours.") for k in keys)  # code's, not text
    assert text_key_problems(catalog, MESSAGES) == []
    messages = copy.deepcopy(MESSAGES)
    del messages["en"]["Catalog"]["policies"]["deposit"]["panel"]["some"]["detail"]
    assert text_key_problems(catalog, messages) == [
        (
            'requirement "policies.deposit": '
            'key "Catalog.policies.deposit.panel.some.detail" is missing in "en"'
        )
    ]


def with_panel(rid: str, panel: Json | None) -> Json:
    data = raw()
    requirement(data, rid)["panel"] = panel
    return data


def options(*ids: str, detail: str | None = None) -> list[Json]:
    return [
        {"id": i, **({"detail": detail} if detail and i == ids[-1] else {})}
        for i in ids
    ]


@pytest.mark.parametrize(
    ("rid", "panel", "reason"),
    [
        # `week` is the only kind of an hours requirement, and always there
        ("hours.sunday", None, "has a week panel, always"),
        ("hours.sunday", {"kind": "services"}, "has a week panel, always"),
        (
            "hours.sunday",
            {"kind": "choice", "options": options("yes", "no")},
            "has a week panel, always",
        ),
        # `week` and `services` only where they belong, and with no options
        ("policies.pets", {"kind": "week"}, "only an hours requirement"),
        ("policies.pets", {"kind": "services"}, "only a services requirement"),
        ("location.city", {"kind": "services"}, "only a services requirement"),
        (
            "services.any",
            {"kind": "services", "options": options("a", "b")},
            "has no options",
        ),
        ("hours.sunday", {"kind": "week", "extras": True}, "only a multi panel"),
        # choice: 2 to 5 options
        ("policies.pets", {"kind": "choice", "options": options("yes")}, "2 to 5"),
        (
            "policies.pets",
            {"kind": "choice", "options": options("a", "b", "c", "d", "e", "f")},
            "2 to 5",
        ),
        # multi: options plus the 3 extras stay within 8
        (
            "policies.payment_methods",
            {"kind": "multi", "extras": True, "options": options(*"abcdef")},
            "2 to 5 options (room is kept for the extras)",
        ),
        (
            "policies.payment_methods",
            {"kind": "multi", "options": options("a")},
            "a multi panel has 2 to 8",
        ),
        # extras only on multi
        (
            "policies.pets",
            {"kind": "choice", "extras": True, "options": options("yes", "no")},
            "only a multi panel",
        ),
        # at least one detail on choice_detail, and details only there
        (
            "policies.deposit",
            {"kind": "choice_detail", "options": options("none", "some")},
            "needs a detail field",
        ),
        (
            "policies.pets",
            {"kind": "choice", "options": options("yes", "no", detail="hours")},
            "only a choice_detail panel may have a detail",
        ),
        # a detail is shekels or hours
        (
            "policies.deposit",
            {
                "kind": "choice_detail",
                "options": options("none", "some", detail="text"),
            },
            "shekels",
        ),
        # option ids: well formed and unique
        (
            "policies.pets",
            {"kind": "choice", "options": options("yes", "yes")},
            "listed more than once",
        ),
        (
            "policies.pets",
            {"kind": "choice", "options": options("yes", "No")},
            "String should match pattern",
        ),
        # an unknown kind or key
        (
            "policies.pets",
            {"kind": "dropdown", "options": options("yes", "no")},
            "kind",
        ),
        (
            "policies.pets",
            {"kind": "choice", "options": options("yes", "no"), "label": "x"},
            "label",
        ),
    ],
)
def test_a_bad_panel_is_refused_naming_the_requirement_and_the_rule(
    rid: str, panel: Json | None, reason: str
) -> None:
    message = refused(with_panel(rid, panel))
    assert rid in message
    assert reason in message


@pytest.mark.parametrize(
    ("rid", "panel"),
    [
        (
            "policies.pets",
            {"kind": "choice", "options": options("a", "b", "c", "d", "e")},
        ),
        ("policies.pets", {"kind": "choice", "options": options("yes", "no")}),
        (
            "policies.payment_methods",
            {"kind": "multi", "extras": True, "options": options(*"abcde")},
        ),
        (
            "policies.payment_methods",
            {"kind": "multi", "options": options(*"abcdefgh")},
        ),
        (
            "policies.deposit",
            {
                "kind": "choice_detail",
                "options": options("none", "some", detail="hours"),
            },
        ),
        ("policies.walk_ins", None),
    ],
)
def test_the_limits_are_not_tighter_than_the_rules_say(
    rid: str, panel: Json | None
) -> None:
    """The boundary neighbours of the refusals above load."""
    Catalog.model_validate(with_panel(rid, panel))


def test_the_panel_of_a_requirement_is_found_by_its_id() -> None:
    catalog = salon_catalog()
    found = catalog.panel_of("policies.deposit")
    assert found is not None and found.kind == PanelKind.CHOICE_DETAIL
    assert catalog.panel_of("location.city") is None
    assert catalog.panel_of("nothing.here") is None


# --- the fields of the v2 setup agent (T233 step 2) -----------------------------------


def test_the_salon_template_is_whole_for_the_v2_agent() -> None:
    catalog = salon_catalog()
    assert v2_gaps(catalog) == []
    assert catalog.discovery is not None
    assert catalog.discovery.business_noun == "a hair and beauty salon"
    assert set(catalog.discovery.guidance) == {g.id for g in catalog.groups}


def test_the_topics_and_the_kind_groups_are_the_ones_v1_keeps_in_code() -> None:
    """The v2 path reads the template; v1 still reads `TOPICS` and `GROUP_OF`. Until v1
    goes (V6) the two must say the same, so the v2 prompts are v1's words."""
    from aibos_api.modules.onboarding.interview import GROUP_OF
    from aibos_api.modules.onboarding.prompts import TOPICS

    catalog = salon_catalog()
    assert {r.id: r.topic for r in catalog.requirements} == TOPICS
    assert {k.value: g for k, g in catalog.kind_group.items()} == {
        k.value: g for k, g in GROUP_OF.items()
    }
    assert catalog.topic_of("hours.friday") == TOPICS["hours.friday"]
    assert catalog.group_of_kind(EntryKind.FAQ) == "policies"


def test_a_template_with_no_discovery_block_is_not_whole_for_v2() -> None:
    data = raw()
    del data["discovery"]
    del data["kind_group"]
    for r in data["requirements"]:
        del r["topic"]
    gaps = v2_gaps(Catalog.model_validate(data))
    assert gaps[:2] == ["discovery", "kind_group"]
    assert 'topic of "location.city"' in gaps
    assert 'topic of "preferences.tone"' not in gaps  # settings: never asked


def test_a_topic_on_some_requirements_and_not_all_is_refused_naming_the_id() -> None:
    data = raw()
    del requirement(data, "hours.friday")["topic"]
    message = refused(data)
    assert "hours.friday" in message and "no topic" in message


@pytest.mark.parametrize("topic", ["a\nb", "<b>x</b>", "x", "y" * 201])
def test_a_topic_is_one_short_line_with_no_markup(topic: str) -> None:
    data = raw()
    requirement(data, "hours.friday")["topic"] = topic
    assert "hours.friday" in refused(data)


def test_kind_group_must_name_known_groups_and_every_kind_an_owner_can_state() -> None:
    data = raw()
    data["kind_group"]["service"] = "nowhere"
    assert "unknown group" in refused(data)
    data = raw()
    del data["kind_group"]["faq"]
    assert "no group for faq" in refused(data)


def test_a_guidance_line_for_an_unknown_group_is_refused() -> None:
    data = raw()
    data["discovery"]["guidance"]["nowhere"] = "a line"
    assert "guidance for unknown group" in refused(data)


# --- what a bare "yes" may approve (T235, rule C) ---------------------------------


def test_the_salon_template_lists_what_a_yes_may_approve_and_its_words() -> None:
    catalog = salon_catalog()
    assert {c.kind for c in catalog.confirmable} == {
        EntryKind.SERVICE,
        EntryKind.HOURS,
        EntryKind.LOCATION,
    }
    assert catalog.confirmable_kind(EntryKind.POLICY) is None  # free text: never
    assert catalog.confirm is not None
    assert catalog.confirm.ask == "לאשר?"
    assert catalog.confirm.lead_in == shown_text(catalog.confirm.lead_in)
    assert len(catalog.confirm.weekdays) == 7


def test_a_template_with_no_confirm_data_is_not_whole_for_v2() -> None:
    data = raw()
    del data["confirmable"], data["confirm"]
    assert v2_gaps(Catalog.model_validate(data))[-2:] == ["confirmable", "confirm"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["confirmable"].append(d["confirmable"][0]), "more than once"),
        (lambda d: d["confirmable"][0]["fields"].append("nope"), "has no field"),
        (lambda d: d["confirmable"][0]["only"].update({"name": ["x"]}), "unlisted"),
        (lambda d: d["confirm"]["fields"].pop("price_amount"), "no words for"),
        (lambda d: d["confirm"]["fields"].update({"city": {"label": "x"}}), "unlisted"),
        (lambda d: d["confirm"]["sources"].pop("file"), "sources are"),
        (lambda d: d["confirm"].update({"ask": "לאשר"}), "exactly one question"),
        (lambda d: d["confirm"].update({"ask": "האם? לאשר?"}), "exactly one question"),
        (lambda d: d["confirm"].update({"approved": "אושר?"}), "asks nothing"),
        (lambda d: d["confirm"].update({"money": "שקלים"}), "place for the value"),
        # the offer's lead-in is code's sentence and says nothing to decide on (S1)
        (lambda d: d["confirm"].update({"lead_in": "לאשר?"}), "asks nothing"),
        (lambda d: d["confirm"].update({"lead_in": "יש 70:"}), "no number"),
        (lambda d: d["confirm"].update({"lead_in": "יש {}:"}), "no number"),
        (lambda d: d["confirm"].update({"lead_in": "**יש**:"}), "no markup"),
        (lambda d: d["confirm"].pop("lead_in"), "Field required"),
        # the sentence that says a copy was not made (T236 A4): code's, with both days
        (lambda d: d["confirm"].update({"not_copied": "{day}?{like}"}), "asks nothing"),
        (lambda d: d["confirm"].update({"not_copied": "רק {day}"}), "both days"),
        (lambda d: d["confirm"].update({"not_copied": "רק {like}"}), "both days"),
        (lambda d: d["confirm"].update({"not_copied": "{day}{like}{x}"}), "both days"),
        (lambda d: d["confirm"].pop("not_copied"), "Field required"),
        (lambda d: d["confirm"]["weekdays"].pop(), "at least 7"),
        (
            lambda d: d["confirm"]["fields"]["phone"].update({"silent": True}),
            "not both",
        ),
        (lambda d: d["confirm"]["fields"]["phone"].update({"label": "מה?"}), "String"),
        (lambda d: d["confirm"].pop("fields"), "Field required"),
    ],
)
def test_a_confirm_block_that_is_not_whole_or_could_ask_twice_is_refused(
    change: Callable[[Json], object], message: str
) -> None:
    data = raw()
    change(data)
    assert message in refused(data)


def test_confirmable_kinds_without_words_are_refused() -> None:
    data = raw()
    del data["confirm"]
    assert "no confirm words" in refused(data)
