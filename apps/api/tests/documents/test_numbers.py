"""The number rules the document reading and the interview share (T206 review S7, T1,
C2): one copy in `sources/numbers.py`, so what one accepts the other accepts."""

from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.onboarding.said import digits_shown
from aibos_api.modules.sources import numbers
from aibos_api.modules.sources.verify import numbers_shown


def test_a_price_has_its_cents_and_a_number_with_cents_is_not_its_whole_part() -> None:
    assert numbers.amounts("תספורת 120 ש״ח") == {Decimal(120)}
    assert numbers.amounts("תספורת 120.50") == {Decimal("120.50")}
    assert numbers.amounts("1,200 ש״ח") >= {Decimal(1200)}
    assert Decimal("120.99") not in numbers.amounts("120 ש״ח")


def test_a_time_has_its_minutes_and_a_bare_number_is_a_whole_hour() -> None:
    assert numbers.clocks("9:45-19:00") == {(9, 45), (19, 0)}
    assert numbers.clocks("9-19") == {(9, 0), (19, 0)}
    assert (9, 45) not in numbers.clocks("9:00")
    # midnight is written 24:00 or 0:00 and stored as 23:59
    assert (23, 59) in numbers.clocks("עד 24:00")


def test_a_phone_is_one_run_whatever_its_separators() -> None:
    assert numbers.phone_shown("0541234567", "טלפון 054-123-4567")
    assert numbers.phone_shown("054 123 4567", "0541234567")
    assert not numbers.phone_shown("0541234567", "054-123")
    assert not numbers.text_digits_shown("התקשרו 0541234567", "טלפון 054-123")
    assert numbers.text_digits_shown("התקשרו 054-123-4567", "טלפון 0541234567")


def test_a_month_is_a_number_or_a_name_with_or_without_a_prefix() -> None:
    assert numbers.month_shown(12, "ב-25 בדצמבר", {25})
    assert numbers.month_shown(12, "25 December", {25})
    assert numbers.month_shown(12, "25.12", {25, 12})
    assert not numbers.month_shown(12, "ביום 25", {25})


CASES: list[tuple[dict[str, Any], str, bool]] = [
    ({"price_amount": "120.00"}, "120 ש״ח", True),
    ({"price_amount": "120.99"}, "120 ש״ח", False),
    ({"opens_at": "09:00", "closes_at": "19:00"}, "9:00-19:00", True),
    ({"opens_at": "09:45"}, "9:00-19:00", False),
    ({"duration_minutes": 30}, "חצי שעה", True),
    ({"duration_minutes": 45}, "30 דקות", False),
    ({"phone": "03-1234567"}, "טלפון 031234567", True),
    ({"phone": "03-1234567"}, "טלפון 031234568", False),
    ({"is_closed": True}, "שבת: סגורה", True),
    ({"is_closed": True}, "שבת: פתוח", False),
]


@pytest.mark.parametrize(("fields", "quote", "shown"), CASES)
def test_the_document_reading_and_the_interview_answer_alike(
    fields: dict[str, Any], quote: str, shown: bool
) -> None:
    assert numbers.structured_digits_shown(fields, quote) is shown
    assert digits_shown(fields, quote) is shown
    if "phone" not in fields:
        assert numbers_shown(fields, quote) is shown
