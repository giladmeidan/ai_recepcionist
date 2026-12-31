"""The words of a move and a cancellation on our own diary (T353, step 2): the summary
code writes and how it reads the yes. No database: the list, the write and the records
are `tests/integration/test_receptionist_diary_change.py`'s. Criterion 3, point 6."""

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.tools import accepts_change, asks_to_book, change_text
from aibos_api.modules.tools.confirmation import require_read_back
from aibos_api.modules.tools.contracts import (
    Change,
    CreateBookingInput,
    ToolContext,
    ToolRefusal,
)
from aibos_api.modules.tools.diary_change_words import reads_yes, shown_language

from tests.support.booking_world import HAIRCUT, document

ZONE = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2037, 1, 11, 8, 0, tzinfo=ZONE)  # Sunday
OLD = datetime(2037, 1, 12, 10, 0, tzinfo=ZONE)  # Monday
NEW = datetime(2037, 1, 13, 12, 0, tzinfo=ZONE)  # Tuesday
NAME, OWN_PHONE = "אורית כהן", "+972541112223"


def change(action: str, **over: Any) -> Change:
    values: dict[str, Any] = {
        "action": action,
        "event_id": "abcde",
        "service_id": HAIRCUT,
        "service": "תספורת אישה",
        "name": NAME,
        "start": OLD,
        "end": OLD + timedelta(hours=1),
        "person_id": uuid.uuid4(),
        "person": "נועה",
    }
    if action == "move":
        values |= {
            "new_start": NEW,
            "new_person_id": uuid.uuid4(),
            "new_person": "דנה",
        }
    return Change(**{**values, **over})


def context(*texts: str, **more: Any) -> ToolContext:
    values: dict[str, Any] = {
        "business_id": uuid.uuid4(),
        "conversation_id": uuid.uuid4(),
        "turn": 3,
        "customer_texts": texts,
        "permissions": frozenset(),
        "contact_phone": OWN_PHONE,
        "document": document(),
        "now": NOW,
    }
    return ToolContext(**{**values, **more})


def yes(action: str, message: str, **more: Any) -> bool:
    return reads_yes(context(message, **more), change(action), ZONE, ("מיכל",))


@pytest.mark.parametrize("action", ["move", "cancel"])
@pytest.mark.parametrize(
    "message",
    ["כן", "כן, תודה", "בטח 👍", "מאשרת", "yes please", "כן את התור", "כן, אצל נועה"],
)
def test_a_plain_yes(action: str, message: str) -> None:
    if "אצל" in message and action == "move":
        message = "כן, אצל דנה"
    assert yes(action, message)


@pytest.mark.parametrize(
    ("action", "message"),
    [
        ("cancel", "כן, תבטלי"),
        ("cancel", "כן, תבטלי את התור"),
        ("cancel", "כן ותבטלי בבקשה"),
        ("cancel", "Yes, cancel it please"),
        ("cancel", "כן, ביום שני בשעה 10:00"),
        ("move", "כן, תעבירי"),
        ("move", "כן, להזיז"),
        ("move", "yes, move it"),
        ("move", "כן, ביום שלישי ב-12:00"),
    ],
)
def test_the_changes_own_word_may_stand_beside_the_yes(
    action: str, message: str
) -> None:
    assert yes(action, message)


@pytest.mark.parametrize(
    ("action", "message"),
    [
        # The other change's word.
        ("move", "כן, תבטלי"),
        ("move", "yes, cancel it"),
        ("cancel", "כן, תעבירי"),
        ("cancel", "yes, move it"),
        # A question, a no, a change, a number, another day or person.
        ("move", "כן, אבל ב-12:00"),
        ("move", "כן, ב-13:00"),
        ("move", "כן?"),
        ("move", "לא"),
        ("cancel", "לא, אל תבטלי"),
        ("cancel", "כן, אל תבטלי"),
        ("cancel", "תבטלי"),  # no yes word: asked again
        ("cancel", "כן, ביום רביעי"),
        ("cancel", "כן 2"),
        ("cancel", "כן, אצל מיכל"),
        ("move", "כן, מיום שני"),
        # Harmless beside a booking, not beside a change.
        ("cancel", "כן, תקבעי"),
        ("cancel", "כן, לקבוע"),
        ("cancel", "כן, אגיע"),
        ("cancel", "כן, נתראה"),
        ("cancel", "yes, see you there"),
        ("cancel", "כן וגם"),
        ("move", "כן, בנוסף"),
        ("move", "כן, תור נוסף"),
        ("move", "כן, לא במקום"),
        ("cancel", "כן, ואת השני"),
        ("cancel", "כן, תשלחו לי כתובת"),
    ],
)
def test_anything_else_is_no_yes(action: str, message: str) -> None:
    assert not yes(action, message)


def test_a_stale_tap_and_an_unanswered_message_are_no_yes() -> None:
    assert not yes("cancel", "כן", stale_tap=True)
    assert not yes("cancel", "כן", unanswered_texts=("רגע, לא",))
    assert not yes("cancel", "כן", unanswered_texts=("כן, אגיע",))
    assert yes("cancel", "כן", unanswered_texts=("כן", "תודה"))


@pytest.mark.parametrize("action", ["move", "cancel"])
@pytest.mark.parametrize("language", ["he", "en"])
def test_the_summary_names_what_changes_and_ends_with_one_question(
    action: str, language: str
) -> None:
    shown = change(action)
    text = change_text(shown, language)
    assert text.count("?") == 1 and text.endswith("?")
    for part in ("תספורת אישה", NAME, "נועה", "12.1", "10:00"):
        assert part in text
    moving = action == "move"
    assert all((part in text) == moving for part in ("דנה", "13.1", "12:00"))
    assert shown_language(shown, "בסדר.\n\n" + text) == language
    assert accepts_change(shown, text)
    # Another question beside it, or words after it: a yes would not be to it.
    assert not accepts_change(shown, "להשאיר הודעה?\n" + text)
    assert not accepts_change(shown, text + "\nואפשר גם מחר?")
    assert not accepts_change(change(action, name="טל"), text)


@pytest.mark.parametrize("action", ["move", "cancel"])
@pytest.mark.parametrize("language", ["he", "en"])
def test_a_yes_to_a_change_books_nothing(action: str, language: str) -> None:
    """The booking guard is as it was: her question to move or cancel is no question to
    book, though the summary holds all a read-back holds."""
    shown = change(action)
    reply = change_text(shown, language)
    start = NEW if action == "move" else OLD
    person = "דנה" if action == "move" else "נועה"
    assert not asks_to_book(reply, start, ("תספורת אישה", NAME, person))
    given = CreateBookingInput(service_id=HAIRCUT, start=start, name=NAME, phone=None)
    (service,) = [s for s in document().services if s.id == HAIRCUT]
    with pytest.raises(ToolRefusal) as refused:
        require_read_back(
            context("כן", previous_reply=reply),
            given,
            service,
            ZONE,
            person=person,
        )
    assert refused.value.code == "not_confirmed"
