"""The words of a move and a cancellation on our own diary (T353, step 2): the summary
code writes and how it reads the yes. No database: the list, the write and the records
are `tests/integration/test_receptionist_diary_change.py`'s. Criterion 3, point 6."""

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.llm import LLMRequest, Message, ToolSpec
from aibos_api.modules.llm._claude import build_params
from aibos_api.modules.tools import accepts_change, asks_to_book, change_text
from aibos_api.modules.tools.confirmation import _YES, _message, require_read_back
from aibos_api.modules.tools.contracts import (
    Change,
    CreateBookingInput,
    ToolContext,
    ToolRefusal,
)
from aibos_api.modules.tools.diary_booking import (
    DIARY_CHECK_AVAILABILITY,
    DIARY_CREATE_BOOKING,
    DIARY_PROPOSE_BOOKING,
)
from aibos_api.modules.tools.diary_change import (
    DIARY_PROPOSE_CHANGE,
    DiaryProposeChangeInput,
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


# THE YES, both ways (T353's review: R1, R6, S2, S6). An allowlist: a bare yes, thanks,
# this change's own words beside a yes (never alone: paid run 2), and the appointment's
# own details (beside a cancellation only next to a cancel word). Any wish for, approval
# of or keeping of the appointment is no yes. The move is to Tuesday 13.1 at 12:00 with
# דנה; the appointment is Monday 12.1 at 10:00 with נועה; today is Sunday.
_CANCEL_YES = """
כן|כן.|כן 👍|👍|כן תודה|כן, תודה רבה|כן בבקשה|בטח|בטח, תודה|מאשרת|מאשר|אוקיי|אוקי, תודה
בסדר|בסדר, תודה|כן כן|כןןן תודה|כן 🙏|כן תבטלי אותו|כן, תבטלי
כן, תבטלי את זה|כן, תבטלי את התור|כן ותבטלי בבקשה
כן אפשר לבטל|כן, לבטל|כן, ביטול|כן, אני רוצה לבטל
מאשרת את הביטול|כן, מאשרת את הביטול|אני מאשרת את ביטול התור|כן, את התור תבטלי
כן, תבטלי את התור ביום שני בשעה 10:00|כן, תבטלי את התור של אורית כהן
כן, תבטלי אצל נועה|כן, אני בטוחה|תודה רבה, כן|יאללה תבטלי
yes|Yes.|yes please|yes, thanks|sure|ok|okay, thank you|confirm
yes cancel it|yes, cancel it please|Yes, cancel the appointment
yes, go ahead and cancel it|go ahead|yes, I'm sure|yes, please do
I confirm the cancellation|yes, I want to cancel
yes cancel my appointment on Monday at 10:00
כן, אין בעיה, תבטלי|בסדר, תבטלי|אוקיי לבטל|מאשרת, תבטלי בבקשה
ok cancel it|sure, please cancel it
"""
_CANCEL_NO = """
לא|לא, תודה|כן?|אפשר לבטל?|כן, אני רוצה את התור|מאשרת את התור|כן, מאשרת את התור
התור מתאים לי, תודה|כן, התור בסדר|התור בסדר|כן, תרשמי אותי|כן, את התור|כן, מתאים
כן, מתאים לי|מושלם|כן, מעולה|כן, אני רוצה|כן, אגיע|כן, נתראה|כן, אני מגיעה
כן, תשאירי את התור|כן, תשמרי לי|כן, לקבוע|כן, תקבעי|כן, סגרנו את התור|כן, אצל נועה
כן, ביום שני בשעה 10:00|כן, ביום רביעי|כן, תבטלי את התור של יום רביעי
כן, תבטלי ותקבעי חדש|כן, תעבירי|כן, אל תבטלי|לא, אל תבטלי|תבטלי את הביטול
אני רוצה לבטל את הביטול|כן, אני לא רוצה לבטל|כן, אבל לא עכשיו|כן, תבטלי את השני
כן, תבטלי את שניהם|כן, תבטלי הכל|כן, ואת השני|כן, תשלחו לי כתובת|כן וגם|כן 2
כן, אצל מיכל|כן, תבטלי אצל דנה|כן 😢|כן ❌|תשאירי, תודה|תודה
yes the appointment works|yes that time works|the appointment is perfect
yes, I want the appointment|yes I confirm the appointment|yes, keep it|perfect
great, thanks|yes great|yes, see you there|yes, I'll be there|yes, move it|yes, book it
no|no, don't cancel|yes, don't cancel it|cancel the cancellation
yes, cancel the other one
yes cancel my appointment on Wednesday|cancel?|yes, but not now|yes, and book another
yes that works|yes, change the name|thank you
תבטלי|תבטלי אותו|תבטל בבקשה|תבטלו, תודה|אפשר לבטל|לבטל בבקשה|אין בעיה, תבטלי
ותבטלי בבקשה את התור ביום שני|אני רוצה לבטל|ביטול|confirmed|cancel it|please cancel it
I want to cancel
"""
_MOVE_YES = """
כן|כן 👍|👍|כן, תודה|כן בבקשה|בטח|מאשרת|אוקיי|בסדר|סבבה|מעולה|כן, מעולה|מתאים
כן, מתאים|מתאים לי, תודה|כן, זה מתאים לי|כן, השעה החדשה מתאימה|מושלם
יופי, תודה|כן, תעבירי|כן, תעבירי אותו|כן, להזיז
כן, תשני|כן, תעבירי את התור לשם|מאשרת את ההעברה|כן, מאשרת את השינוי
כן, ביום שלישי ב-12:00|כן, בשעה 12:00|כן, ב-12|כן, אצל דנה|כן, ביום שלישי אצל דנה
כן, 13.1 ב-12:00 מתאים|כן, תעבירי לשלישי ב-12:00 אצל דנה
כן, נשמע טוב|כן, תעבירי את התור שלי|כן, ביום ג' ב-12:00
yes|yes please|yes, thanks|sure|ok|confirm|perfect|yes, move it
yes move the appointment|yes, reschedule it|yes, change it|go ahead
yes that time works|yes, that works for me|yes, the new time works
yes, Tuesday at 12:00|yes, move it to Tuesday at 12:00|yes, at 12|yes, please do
אוקיי תעבירי|כן, אין בעיה, תעבירי|בסדר, להעביר|מאשרת, תזיזי את התור
ok, move it|sure, please move it
"""
_MOVE_NO = """
לא|לא, תודה|כן?|כן, אבל ב-12:00|כן, ב-13:00|כן, מיום שני|כן, ביום שני|כן, אצל נועה
כן, אצל מיכל|כן, תבטלי|כן, לבטל|כן, בנוסף|כן, תור נוסף|כן וגם|כן, לא במקום
כן, אל תעבירי|לא, אל תזיזי|כן, אני רוצה את התור|מאשרת את התור|התור בסדר
התור מתאים לי|כן, התור הישן מתאים|כן, השעה הקודמת מתאימה|כן, תשאירי|כן, תרשמי אותי
כן, תקבעי|כן, תשני את השם|כן, תשני את הטלפון|כן, תשני את השעה|כן, תשני שעה
כן, תעבירי לדנה הודעה|כן, להעביר הודעה לצוות|כן, תעבירי את השני|כן, תעבירי את שניהם
כן, תעבירי ותקבעי עוד אחד|כן 2|כן, תשלחו לי כתובת|כן 😢|כן, אגיע|תודה
כן, תעבירי ליום רביעי|כן, על שם טל
yes change the name|yes, change the phone number|yes change the time|yes, change the day
yes, cancel it|no, keep it|yes, keep the old time|the old time works
yes the appointment works
the appointment is perfect|yes, I want the appointment|yes but at 13:00
yes, move it to Wednesday
yes?|don't move it|yes, book another one|yes, move the other one|yes, move both
yes with Noa|thank you|yes, and change the service|no thanks|yes, see you there
yes, at 1|yes, move my daughter's too|yes, pass a message|yes, register me
yes, also Friday
yes on Monday|yes, later|yes, maybe
תעבירי|תעבירי בבקשה|תזיזי את התור|להעביר, תודה|אין בעיה, תעבירי|אפשר להעביר
ותעבירי בבקשה את התור ליום שלישי|אני רוצה להעביר|השעה מתאימה|great, thank you
move it|please move it|I want to move it|sounds good
"""


def _table(*action_and_block: tuple[str, str]) -> list[tuple[str, str]]:
    return [
        (action, message)
        for action, block in action_and_block
        for message in block.strip().replace("\n", "|").split("|")
    ]


_YES_TABLE = _table(("cancel", _CANCEL_YES), ("move", _MOVE_YES))
_NO_TABLE = _table(("cancel", _CANCEL_NO), ("move", _MOVE_NO))


def test_the_tables_hold_forty_wordings_each_way_per_change_in_both_languages() -> None:
    for table in (_YES_TABLE, _NO_TABLE):
        for action in ("move", "cancel"):
            mine = [m for a, m in table if a == action]
            assert len(set(mine)) >= 40
            assert any(m.isascii() for m in mine)
            assert any(not m.isascii() for m in mine)


@pytest.mark.parametrize(("action", "message"), _YES_TABLE)
def test_a_yes(action: str, message: str) -> None:
    assert yes(action, message)


@pytest.mark.parametrize(("action", "message"), _NO_TABLE)
def test_anything_else_is_no_yes(action: str, message: str) -> None:
    assert not yes(action, message)


@pytest.mark.parametrize(("action", "message"), _YES_TABLE)
def test_a_yes_to_a_change_holds_a_yes_of_a_booking(action: str, message: str) -> None:
    """The change's own word stands beside the yes, never instead of it (the brief,
    point 6; paid run 2)."""
    assert _YES.search(_message(message))


def test_a_yes_word_that_is_only_the_appointments_name_is_no_yes() -> None:
    def of_asher(action: str, message: str) -> bool:
        shown = change(action, name="אשר כהן")
        return reads_yes(context(message), shown, ZONE, ("מיכל",))

    for action, verb in (("cancel", "תבטלי"), ("move", "תעבירי")):
        assert not of_asher(action, f"{verb} את התור של אשר כהן")
        assert of_asher(action, f"כן, {verb} את התור של אשר כהן")


def test_a_stale_tap_and_an_unanswered_message_are_no_yes() -> None:
    assert not yes("cancel", "כן", stale_tap=True)
    assert not yes("cancel", "כן", unanswered_texts=("רגע, לא",))
    assert not yes("cancel", "כן", unanswered_texts=("כן, אגיע",))
    assert not yes("cancel", "כן", unanswered_texts=("התור מתאים לי",))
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


# --- the tools' schemas as the provider gets them ------------------------------------

# Left optional on purpose: each is on a turn that books, whose bytes T353 keeps, and
# no paid run showed one of them left out to its harm.
OPTIONAL_STILL = {
    "check_availability": {"to_date", "from_time"},
    "create_booking": {"answers"},
    "propose_booking": set(),
    "propose_change": set(),
}


def sent_to_the_provider() -> dict[str, dict[str, Any]]:
    tools = (
        DIARY_CHECK_AVAILABILITY,
        DIARY_CREATE_BOOKING,
        DIARY_PROPOSE_BOOKING,
        DIARY_PROPOSE_CHANGE,
    )
    request = LLMRequest(
        max_tokens=1,
        messages=(Message(role="user", content="x"),),
        tools=tuple(
            ToolSpec(
                name=t.name,
                description=t.description,
                input_schema=t.described().input_schema,
            )
            for t in tools
        ),
        purpose="test",
        prompt_version="test",
        business_id=uuid.uuid4(),
    )
    params = build_params(request, "any-model")
    return {t["name"]: t["input_schema"] for t in params["tools"]}


def test_every_property_of_a_diary_tool_is_required() -> None:
    sent = sent_to_the_provider()
    assert set(sent) == set(OPTIONAL_STILL)
    for name, schema in sent.items():
        optional = set(schema["properties"]) - set(schema["required"])
        assert optional == OPTIONAL_STILL[name], name
    person = sent["propose_change"]["properties"]["person"]
    assert person["description"].startswith("For a move, the team member")
    assert "team member" not in str(person["anyOf"])


def test_a_call_that_leaves_a_key_out_is_still_read() -> None:
    given = DiaryProposeChangeInput.model_validate({"number": 1, "change": "move"})
    assert (given.start, given.person) == (None, None)
