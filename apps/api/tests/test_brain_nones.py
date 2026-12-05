"""T203 criterion 5: what a none may name is exactly what coverage reads (retro P1)."""

import uuid

import pytest
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.nones import NONE_FIELDS, NoneTarget
from pydantic import ValidationError

ENTRY = uuid.uuid4()


@pytest.mark.parametrize(
    ("kind", "field", "entry"),
    [
        (EntryKind.LOCATION, "website", None),
        (EntryKind.PREFERENCES, "greeting", None),
        (EntryKind.EMPLOYEE, None, None),
        (EntryKind.FAQ, None, None),
        (EntryKind.SERVICE, "duration_minutes", None),
        (EntryKind.SERVICE, "price_kind", ENTRY),
    ],
)
def test_a_field_a_section_or_a_field_of_entries_is_a_none(
    kind: EntryKind, field: str | None, entry: uuid.UUID | None
) -> None:
    assert NoneTarget(kind=kind, field=field, entry_id=entry).kind == kind


@pytest.mark.parametrize(
    ("kind", "field", "entry"),
    [
        (EntryKind.HOURS, None, None),  # a day is open or closed
        (EntryKind.POLICY, "statement", None),  # "אין מקדמה" is a statement
        (EntryKind.LOCATION, None, None),  # a one-row kind names a field
        (EntryKind.LOCATION, "website", ENTRY),  # and never an entry
        (EntryKind.LOCATION, "city", None),  # a required field is never unknown
        (EntryKind.PREFERENCES, "languages", None),  # it has a default
        (EntryKind.SERVICE, "name", None),
        (EntryKind.SERVICE, "colour", None),
        (EntryKind.SERVICE, None, ENTRY),  # a whole section names no entry
    ],
)
def test_anything_coverage_cannot_read_is_refused(
    kind: EntryKind, field: str | None, entry: uuid.UUID | None
) -> None:
    with pytest.raises(ValidationError):
        NoneTarget(kind=kind, field=field, entry_id=entry)


def test_the_fields_fit_the_table_s_column_check() -> None:
    for fields in NONE_FIELDS.values():
        for name in fields:
            assert name.isascii() and name.islower() and len(name) <= 63, name
