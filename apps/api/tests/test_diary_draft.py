"""The rules a confirmed draft writes (T351): the template's and the checked cancel
limit, never over a rule the owner set. "Set" is T350's `planOf`: it differs from the
template chosen before, or from the default when none was. The three cases of T350's
review finding 1 are here and in `apps/web/src/business/diary-settings.test.ts`."""

from typing import Any

import pytest
from aibos_api.modules.diary.draft import merge_rules
from aibos_api.modules.diary.models import Rules
from aibos_api.modules.diary.templates import load_templates

TEMPLATES = load_templates().templates


def applied(template_id: str) -> Rules:
    """The rules as they are right after `template_id` was applied."""
    template = next(t for t in TEMPLATES if t.id == template_id)
    return template.rules.model_copy(update={"template": template_id})


@pytest.mark.parametrize(
    ("template", "rule", "value"),
    [
        ("hair_salon", "questions", []),
        ("nail_studio", "gap_minutes", 0),
        ("cosmetics", "approval", "never"),
    ],
)
def test_a_rule_the_owner_set_back_to_the_default_is_kept(
    template: str, rule: str, value: Any
) -> None:
    stored = applied(template).model_copy(update={rule: value})
    assert merge_rules(stored, TEMPLATES, template, cancel=None) == stored


def test_untouched_rules_take_the_template_and_its_name() -> None:
    assert merge_rules(Rules(), TEMPLATES, "cosmetics", cancel=None) == applied(
        "cosmetics"
    )


def test_a_rule_the_owner_set_with_no_template_is_kept() -> None:
    merged = merge_rules(Rules(gap_minutes=25), TEMPLATES, "cosmetics", cancel=None)
    assert merged == applied("cosmetics").model_copy(update={"gap_minutes": 25})


def test_a_checked_cancel_limit_wins_over_the_template() -> None:
    merged = merge_rules(Rules(), TEMPLATES, "hair_salon", cancel=180)
    assert merged == applied("hair_salon").model_copy(
        update={"cancel_until_minutes": 180}
    )


@pytest.mark.parametrize(
    "stored",
    [
        Rules(cancel_until_minutes=60),
        applied("barbershop").model_copy(update={"cancel_until_minutes": 1440}),
    ],
)
def test_a_checked_cancel_limit_never_wins_over_the_owner_s_own(stored: Rules) -> None:
    merged = merge_rules(stored, TEMPLATES, "hair_salon", cancel=180)
    assert merged.cancel_until_minutes == stored.cancel_until_minutes


def test_with_a_template_chosen_another_one_changes_no_rule() -> None:
    stored = applied("barbershop")
    assert merge_rules(stored, TEMPLATES, "cosmetics", cancel=None) == stored
    assert merge_rules(stored, TEMPLATES, "cosmetics", cancel=180) == stored.model_copy(
        update={"cancel_until_minutes": 180}
    )


def test_with_no_template_only_the_cancel_limit_changes() -> None:
    assert merge_rules(Rules(), TEMPLATES, None, cancel=180) == Rules(
        cancel_until_minutes=180
    )
    assert merge_rules(Rules(), TEMPLATES, None, cancel=None) == Rules()
