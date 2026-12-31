"""The booking templates are data (T350): the four of the plan, every one a valid set of
`Rules`, no price, and a bad file refused when it loads."""

import json
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.diary.models import Rules
from aibos_api.modules.diary.templates import (
    SCHEMA_PATH,
    TEMPLATES_PATH,
    load_templates,
    render_schema,
)
from pydantic import ValidationError

Json = dict[str, Any]


def raw() -> Json:
    data: Json = json.loads(TEMPLATES_PATH.read_text("utf-8"))
    return data


def test_the_four_templates_hold_the_plan_s_rules() -> None:
    found = {
        t.id: (
            t.rules.customer_picks_staff,
            t.rules.min_notice_minutes // 60,
            t.rules.horizon_days,
            t.rules.gap_minutes,
            t.rules.cancel_until_minutes // 60,
            len(t.rules.questions),
            t.rules.approval.value,
            [c.value for c in t.suits],
        )
        for t in load_templates().templates
    }
    assert found == {
        "hair_salon": (True, 2, 30, 0, 24, 1, "never", ["hair_salon"]),
        "barbershop": (True, 1, 14, 0, 2, 0, "never", ["barbershop"]),
        "nail_studio": (False, 2, 30, 10, 24, 1, "never", ["nail_studio"]),
        "cosmetics": (True, 24, 60, 10, 48, 1, "first_visit", ["beauty_salon"]),
    }


def test_each_template_is_a_valid_set_of_rules_and_names_no_price() -> None:
    for template in load_templates().templates:
        rules = template.rules.model_dump(mode="json")
        assert Rules.model_validate({**rules, "template": template.id})
        assert template.treatments
    assert "price" not in TEMPLATES_PATH.read_text("utf-8")


def _first(data: Json) -> Json:
    found: Json = data["templates"][0]
    return found


@pytest.mark.parametrize(
    "spoil",
    [
        pytest.param(lambda d: _first(d).update(price=100), id="unknown field"),
        pytest.param(
            lambda d: _first(d)["rules"].update(colour="x"), id="unknown rule"
        ),
        pytest.param(
            lambda d: _first(d)["rules"].update(questions=["א?", "ב?", "ג?", "ד?"]),
            id="a fourth question",
        ),
        pytest.param(
            lambda d: _first(d)["rules"].update(horizon_days=181), id="past the limit"
        ),
        pytest.param(
            lambda d: _first(d)["rules"].update(step_minutes=25), id="not a step"
        ),
        pytest.param(
            lambda d: _first(d)["rules"].update(template="other"),
            id="the rules name a template",
        ),
        pytest.param(
            lambda d: _first(d)["treatments"][0].update(minutes=0), id="no minutes"
        ),
        pytest.param(
            lambda d: _first(d)["treatments"][0].update(words=[]), id="no words"
        ),
        pytest.param(lambda d: _first(d).update(suits=["clinic"]), id="no such kind"),
        pytest.param(
            lambda d: d["templates"].append(_first(d)), id="the same id twice"
        ),
    ],
)
def test_a_bad_file_is_refused_when_it_loads(spoil: Any, tmp_path: Path) -> None:
    data = raw()
    spoil(data)
    path = tmp_path / "templates.json"
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(ValidationError):
        load_templates(path)


def test_the_committed_json_schema_is_fresh() -> None:
    assert SCHEMA_PATH.read_text("utf-8") == render_schema(), (
        f"{SCHEMA_PATH.name} is stale: regenerate it with\n"
        "uv run --locked --all-packages python -m aibos_api.modules.diary.templates"
    )
