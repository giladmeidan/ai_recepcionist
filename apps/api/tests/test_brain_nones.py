"""T203 criterion 5: what a none may name is exactly what coverage reads (retro P1)."""

import unicodedata
import uuid

import pytest
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.nones import NONE_FIELDS, NoneQuote, NoneTarget
from pydantic import TypeAdapter, ValidationError

ENTRY = uuid.uuid4()


@pytest.mark.parametrize(
    ("kind", "field", "entry"),
    [
        (EntryKind.LOCATION, "website", None),
        (EntryKind.PREFERENCES, "greeting", None),
        (EntryKind.EMPLOYEE, None, None),
        (EntryKind.FAQ, None, None),
        (EntryKind.SERVICE, "duration_minutes", None),
        (EntryKind.SERVICE, "description", ENTRY),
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
        (EntryKind.SERVICE, "price_kind", None),  # a price is an amount or
        (EntryKind.SERVICE, "price_amount", ENTRY),  # "on consultation"
    ],
)
def test_anything_coverage_cannot_read_is_refused(
    kind: EntryKind, field: str | None, entry: uuid.UUID | None
) -> None:
    with pytest.raises(ValidationError):
        NoneTarget(kind=kind, field=field, entry_id=entry)


def test_a_quote_is_nfc_cleaned_and_bounded() -> None:
    quote = TypeAdapter(NoneQuote)
    decomposed = "  אין לנו אתר, cafe\u0301  "
    assert quote.validate_python(decomposed) == "אין לנו אתר, caf\u00e9"
    assert unicodedata.is_normalized("NFC", quote.validate_python(decomposed))
    for bad in ("", "   ", "א" * 2001, "a\x00b"):
        with pytest.raises(ValidationError):
            quote.validate_python(bad)


def test_the_fields_fit_the_table_s_column_check() -> None:
    for fields in NONE_FIELDS.values():
        for name in fields:
            assert name.isascii() and name.islower() and len(name) <= 63, name
