"""The confirmation guard of `create_booking` (T301, ADR-030): her previous reply must
read the time back. The time matching alone, and where the reply comes from; the refusal
itself is in `test_tools_booking.py` and the whole path through a real turn in
`tests/integration/test_receptionist_booking.py`."""

import uuid
from typing import Any

import pytest
from aibos_api.modules.receptionist.conversations import EventRow
from aibos_api.modules.receptionist.loop import previous_reply_text
from aibos_api.modules.tools.confirmation import read_back_names, times_named

from tests.support.booking_world import TUESDAY, at


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("שלישי 8.12 בשעה 10:00", {(10, 0)}),
        ("at 9:00 or 09:30", {(9, 0), (9, 30)}),
        ("10 AM", {(10, 0)}),
        ("1:00 PM", {(13, 0)}),  # never 01:00
        ("1 pm and 9:15 am", {(13, 0), (9, 15)}),
        ("4:30 p.m.", {(16, 30)}),
        ("12 AM, 12:30 PM", {(0, 0), (12, 30)}),
        ("17:45", {(17, 45)}),
        ("בעשר, ב-10 וחצי", set()),  # words are not read
        ("050-123-4567, 8.12", set()),  # a phone and a date are not times
        ("24:00 and 10:75", set()),
        ("", set()),
    ],
)
def test_the_times_a_text_names(text: str, expected: set[tuple[int, int]]) -> None:
    assert times_named(text) == frozenset(expected)


@pytest.mark.parametrize(
    ("hour", "minute", "reply", "expected"),
    [
        (10, 0, None, False),  # the first turn: no reply, no read-back
        (10, 0, "", False),
        (10, 0, "יש לי מקום ב-11:00. מתאים?", False),  # another time
        (10, 0, "מקבלת: תספורת, שלישי ב-10:00, תמר, 052-000-0000?", True),
        (9, 0, "תספורת ב-9:00?", True),  # 9:00 for 09:00
        (9, 0, "תספורת ב-09:00?", True),
        (13, 0, "Haircut Tuesday at 1:00 PM?", True),  # 12-hour
        (13, 0, "Haircut Tuesday at 1 PM?", True),
        (13, 0, "Haircut Tuesday at 1:00 AM?", False),  # the wrong half of the day
        (10, 0, "10 AM, is that right?", True),
        (10, 30, "10:00?", False),  # the minutes count
    ],
)
def test_a_read_back_names_the_time_in_the_salons_zone(
    hour: int, minute: int, reply: str | None, expected: bool
) -> None:
    assert read_back_names(reply, at(TUESDAY, hour, minute)) is expected


def row(turn: int, kind: str, payload: dict[str, Any], seq: int = 0) -> EventRow:
    return EventRow(seq, turn, kind, payload, uuid.uuid4(), 0.0)


def reply(*parts: dict[str, Any]) -> dict[str, Any]:
    return {"outcome": "answered", "parts": list(parts), "facts": []}


TEXT = {"type": "text", "text": "ב-10:00?"}
CHOICES = {"type": "choices", "options": [{"id": "c1", "label": "11:00"}]}


def test_the_previous_reply_is_the_last_one_before_this_turn_text_parts_only() -> None:
    rows = [
        row(1, "customer_message", {"text": "היי"}),
        row(1, "reply", reply({"type": "text", "text": "ראשונה"})),
        row(2, "customer_message", {"text": "ב-10"}),
        row(2, "reply", reply(TEXT, CHOICES)),
        row(3, "customer_message", {"text": "כן"}),
    ]
    assert previous_reply_text(rows, 3) == "ב-10:00?"  # not the choice's 11:00
    assert previous_reply_text(rows, 2) == "ראשונה"
    assert previous_reply_text(rows, 1) is None


def test_a_failed_turn_has_no_reply_and_the_one_before_it_stays() -> None:
    rows = [
        row(1, "reply", reply(TEXT)),
        row(2, "turn_failed", {"code": "interrupted"}),
        row(3, "customer_message", {"text": "כן"}),
    ]
    assert previous_reply_text(rows, 3) == "ב-10:00?"
