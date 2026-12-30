"""The booking templates (T350): a ready set of rules an owner starts from.

The templates are data, `packages/domain-schemas/booking-templates.v1.json`, checked by
these models when they load. Each holds the rules to start from, the business categories
it fits (only to mark its card) and common treatments with a suggested length: no price,
and no code reads a template's id or category to decide anything. Applying one is the
screen's job, through the diary's and the Brain's own routes, after the owner confirmed.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator

from aibos_api.modules.brain.models import line
from aibos_api.modules.diary.models import Rules
from aibos_api.modules.identity.businesses import Category

_ROOT = Path(__file__).resolve().parents[6]
TEMPLATES_PATH = _ROOT / "packages/domain-schemas/booking-templates.v1.json"
SCHEMA_PATH = _ROOT / "packages/domain-schemas/booking-templates.v1.schema.json"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TemplateTreatment(_Frozen):
    """A common treatment: the words its name may hold, and the length to suggest to a
    treatment of the business that has none."""

    words: Annotated[
        list[Annotated[StrictStr, line(60)]], Field(min_length=1, max_length=8)
    ]
    minutes: Annotated[StrictInt, Field(ge=1, le=1440)]


class BookingTemplate(_Frozen):
    id: Annotated[StrictStr, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    suits: list[Category]
    # The template's own name is `id`: the screen writes it with the rules it saves.
    rules: Rules
    treatments: Annotated[list[TemplateTreatment], Field(min_length=1)]

    @model_validator(mode="after")
    def _unnamed(self) -> Self:
        if self.rules.template is not None:
            raise ValueError("the rules of a template do not name a template")
        return self


class TemplateFile(_Frozen):
    version: Literal[1]
    templates: Annotated[list[BookingTemplate], Field(min_length=1)]

    @model_validator(mode="after")
    def _once(self) -> Self:
        ids = [template.id for template in self.templates]
        if len(set(ids)) != len(ids):
            raise ValueError("a template is listed twice")
        return self


class TemplateList(_Frozen):
    templates: list[BookingTemplate]
    # What a business with no rules has: a rule that differs from it, and from the
    # template chosen before, is one the owner set.
    defaults: Rules


@cache
def load_templates(path: Path = TEMPLATES_PATH) -> TemplateFile:
    return TemplateFile.model_validate_json(path.read_text("utf-8"))


def render_schema() -> str:
    """The committed JSON Schema of the file; the models are the source."""
    schema = TemplateFile.model_json_schema()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
