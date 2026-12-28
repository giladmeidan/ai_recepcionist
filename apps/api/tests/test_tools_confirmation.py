"""The confirmation guard of `create_booking` (T301, T330, ADR-030 decision 15): her
previous reply must read the whole booking back and the customer's message must be a
yes. The matching alone (the time in digits and in words, the day, the service, the
name, the phone, the yes), the order of the three codes, and where the reply comes
from; the refusal in a plan is in `test_tools_booking.py` and the whole path through a
real turn in `tests/integration/test_receptionist_booking.py`."""

import importlib
import json
import re
import time
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.receptionist.conversations import BegunTurn, EventRow
from aibos_api.modules.receptionist.loop import (
    _context,
    previous_reply_text,
    unanswered_texts,
)
from aibos_api.modules.tools import HINTS, ToolContext
from aibos_api.modules.tools.confirmation import (
    HARMLESS_WORDS,
    YES_EMOJI,
    YES_WORDS,
    asks_to_book,
    missing_parts,
    named_times,
    normalised,
    require_read_back,
    said_yes,
    time_words,
    times_named,
)
from aibos_api.modules.tools.contracts import CreateBookingInput, ToolRefusal

from tests.support.booking_world import (
    HAIRCUT,
    MONDAY_MORNING,
    TUESDAY,
    at,
    document,
)
from tests.support.yes_messages import (
    ALMOST_HARMLESS,
    ASKED_AGAIN,
    CHATTY,
    GUARD_ONLY,
    NEVER_HARMLESS,
    NO_LIST_HELD,
)

ROOT = Path(__file__).resolve().parents[3]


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


def test_the_unanswered_texts_are_those_since_her_last_reply_before_this_turn() -> None:
    rows = [
        row(1, "customer_message", {"text": "היי"}),
        row(1, "reply", reply({"type": "text", "text": "ראשונה"})),
        row(2, "customer_message", {"text": "ב-10"}),
        row(2, "reply", reply(TEXT)),
        row(3, "customer_message", {"text": "לא, ביום רביעי"}),
        row(3, "turn_failed", {"code": "model_unavailable"}),
        row(4, "customer_message", {"text": "תודה"}),
        row(4, "action", {"tool": "check_availability"}),
        row(4, "turn_failed", {"code": "interrupted"}),
        row(5, "customer_message", {"text": "כן"}),
    ]
    # two turns ended with no reply, and a turn of another kind lies between them
    assert unanswered_texts(rows, 5) == ("לא, ביום רביעי", "תודה")
    assert unanswered_texts(rows, 4) == ("לא, ביום רביעי",)
    assert unanswered_texts(rows, 3) == ()  # her reply came right before this turn
    assert unanswered_texts(rows, 1) == ()  # no reply yet and no earlier message


def test_before_her_first_reply_every_earlier_message_is_unanswered() -> None:
    rows = [
        row(1, "customer_message", {"text": "היי"}),
        row(1, "turn_failed", {"code": "interrupted"}),
        row(2, "customer_message", {"text": "ב-10"}),
    ]
    assert unanswered_texts(rows, 2) == ("היי",)


def test_a_message_of_a_later_turn_is_never_unanswered() -> None:
    rows = [
        row(1, "reply", reply(TEXT)),
        row(2, "customer_message", {"text": "כן"}),
        row(3, "customer_message", {"text": "אחר כך"}),
    ]
    assert unanswered_texts(rows, 2) == ()


def test_the_whatsapp_greeting_never_reaches_the_booking_guard() -> None:
    # T313: the salon's greeting is stored with the turn's first message and added when
    # it is sent. It names a day and an hour that are not the booking's.
    greeting = "שלום! פתוחים ביום רביעי עד 19:00"
    rows = [
        row(
            1,
            "customer_message",
            {"text": "תור לתספורת ביום שלישי ב-10", "greeting": greeting},
        ),
        row(1, "reply", reply({"type": "text", "text": FULL})),
        row(2, "customer_message", {"text": "כן"}),
    ]
    turn = BegunTurn(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=2,
        snapshot_id=uuid.UUID(int=3),
        channel="whatsapp",
        text="כן",
        contact_phone=None,
        contact_name=None,
    )
    context = _context(turn, rows, frozenset(), None)
    assert context.previous_reply == FULL
    assert context.customer_texts == ("תור לתספורת ביום שלישי ב-10", "כן")
    assert context.unanswered_texts == ()
    assert greeting not in context.customer_texts
    context = replace(context, document=document(), now=MONDAY_MORNING)
    given = CreateBookingInput.model_validate(
        {
            "service_id": str(HAIRCUT),
            "start": START.isoformat(),
            "name": "דנה",
            "phone": "050-1234567",
        }
    )
    require_read_back(context, given, SERVICE, START.tzinfo)  # type: ignore[arg-type]


# --- time words (T330) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "hour", "expected"),
    [
        ("בעשר", 10, {(10, 0)}),
        ("עשר וחצי", 10, {(10, 30)}),
        ("בעשר וחצי", 10, {(10, 30)}),  # 10:30 and never also 10:00
        ("עשר", 10, set()),  # a number word alone is no time
        ("ארבע תספורות", 16, set()),  # a count
        ("ברבע לאחת", 12, {(12, 45)}),
        ("ברבע לאחת", 0, {(0, 45)}),
        ("עשרה לארבע", 16, {(15, 50)}),
        ("בארבע", 16, {(16, 0)}),  # the half of the day is the start's
        ("בארבע", 4, {(4, 0)}),
        ("בשש ורבע", 18, {(18, 15)}),
        ("בשתים עשרה", 12, {(12, 0)}),
        ("באחת עשרה", 11, {(11, 0)}),
        ("בשעה 10", 10, {(10, 0)}),
        ("ב-10", 10, {(10, 0)}),
        ("ב10", 10, {(10, 0)}),
        ("ב-17", 10, {(17, 0)}),  # 17 is 17:00 whatever the start
        ("ב-10 וחצי", 10, {(10, 30)}),
        ("עשר בבוקר", 10, {(10, 0)}),
        ("10 בערב", 22, {(22, 0)}),
        ("שעה אחת", 13, set()),  # a duration
        ("בשעה אחת", 13, {(13, 0)}),
        ("ב-10 בדצמבר", 10, set()),  # a date, not 10:00
        ("ב-8.12", 8, set()),
        ("ב-10/12", 10, set()),
        ("ב-120 ₪", 10, set()),
        ("ב-10 דקות", 10, set()),
        ("050-1234567", 10, set()),
        ("", 10, set()),
    ],
)
def test_time_words_read_a_word_time_in_the_starts_half_of_the_day(
    text: str, hour: int, expected: set[tuple[int, int]]
) -> None:
    assert time_words(text, hour) == frozenset(expected)


def test_named_times_are_the_digits_and_the_words_together() -> None:
    assert named_times("ב-10:00, או בארבע וחצי", 16) == {(10, 0), (16, 30)}
    # T301's digit reader is unchanged: words are not its business (ADR-037 decision 5).
    assert times_named("בעשר, ב-10 וחצי") == frozenset()


# --- what a read-back has to hold ----------------------------------------------------

SERVICE = document().services[0]  # "תספורת אישה"
FULL = "לאשר: תספורת אישה, ביום שלישי 1.6 בשעה 10:00, על שם דנה, 050-123-4567?"
TODAY = date(2027, 5, 31)  # Monday: the clock of MONDAY_MORNING in the salon's zone


def missing(reply: str, **more: Any) -> list[str]:
    given: dict[str, Any] = {
        "service": SERVICE,
        "name": "דנה",
        "phone": "050-1234567",
        "start": at(TUESDAY, 10),
        "today": TODAY,
    }
    return missing_parts(reply, **{**given, **more})


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (FULL, []),
        # each part missing alone: exactly that part is listed
        (FULL.replace("תספורת אישה, ", ""), ["service"]),
        (FULL.replace("ביום שלישי 1.6 ", ""), ["day"]),
        (FULL.replace("על שם דנה, ", ""), ["name"]),
        (FULL.replace("050-123-4567", ""), ["phone"]),
        # the first two words of the service both count
        (FULL.replace("תספורת אישה", "תספורת"), ["service"]),
        (FULL.replace("תספורת אישה", "תספורת גבר"), ["service"]),
        # prefixes before the service, the name, the day
        (FULL.replace("תספורת אישה", "לתספורת האישה"), []),
        (FULL.replace("על שם דנה", "ל" + "דנה"), []),
        # the day: a date, an ISO date, a weekday, "tomorrow" against today's clock
        (FULL.replace("שלישי 1.6", "שלישי"), []),
        (FULL.replace("ביום שלישי 1.6", "1/6"), []),
        (FULL.replace("ביום שלישי 1.6", "2027-06-01"), []),
        (FULL.replace("ביום שלישי 1.6", "מחר"), []),
        (FULL.replace("ביום שלישי 1.6", "היום"), ["day"]),  # today is Monday
        (FULL.replace("ביום שלישי 1.6", "ביום רביעי"), ["day"]),
        (FULL.replace("1.6", "2.6"), ["day"]),  # the weekday matches, the date does not
        (FULL.replace("ביום שלישי 1.6", "1 ביוני"), []),
        (FULL.replace("ביום שלישי 1.6", "1 בדצמבר"), ["day"]),
        (FULL.replace("ביום שלישי 1.6", "יום ג'"), []),
        # the phone: separators and the country code do not matter, its last 7 digits do
        (FULL.replace("050-123-4567", "+972 50-1234567"), []),
        (FULL.replace("050-123-4567", "0501234567"), []),
        (FULL.replace("050-123-4567", "050-123-45"), ["phone"]),
        (FULL.replace("050-123-4567", "050-***-4567"), ["phone"]),
        # all four at once, in the fixed order
        ("תור ב-10:00?", ["service", "day", "name", "phone"]),
        ("", ["service", "day", "name", "phone"]),
    ],
)
def test_each_missing_part_is_listed_alone_in_a_fixed_order(
    reply: str, expected: list[str]
) -> None:
    assert missing(reply) == expected


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2027, 5, 31), []),  # the day before
        (date(2027, 5, 26), []),  # 6 days before: this week's Tuesday
        (date(2027, 5, 25), ["day"]),  # 7 days before: same weekday, next week's
        (date(2027, 5, 11), ["day"]),
    ],
)
def test_a_weekday_alone_names_the_day_only_within_the_next_seven_days(
    today: date, expected: list[str]
) -> None:
    reply = FULL.replace("ביום שלישי 1.6", "ביום שלישי")
    assert missing(reply, today=today) == expected
    assert missing(FULL, today=date(2027, 5, 11)) == []  # a date is a date


def test_a_part_of_the_day_beside_the_time_must_fit_the_start() -> None:
    assert named_times("ב-8 בערב", 8) == frozenset()
    assert named_times("ב-8:00 בערב", 8) == frozenset()
    assert named_times("בשמונה בערב", 8) == frozenset()
    assert named_times("ב-8 בערב", 20) == {(20, 0)}
    assert named_times("ב-8 בבוקר", 8) == {(8, 0)}
    assert code_of(FULL.replace("10:00", "10:00 בערב"), "כן") == "not_confirmed"
    assert code_of(FULL.replace("10:00", "10:00 בבוקר"), "כן") is None


def test_a_latin_name_does_not_turn_a_hebrew_reply_into_an_english_one() -> None:
    name = "Christopher Montgomery Featherstonehaugh"
    reply = f"לקבוע ל-{name} החלקה ביום שלישי 1.6 ב-10:00, 050-123-4567?"
    assert missing(reply, name=name) == ["service"]
    assert missing(reply.replace("החלקה", "תספורת אישה"), name=name) == []
    english = f"Haircut for {name} on Tuesday 1.6 at 10:00, 050-123-4567?"
    assert missing(english, name=name) == []


def test_a_message_and_a_salon_of_any_size_are_read_in_no_time() -> None:
    services = [" ".join(f"מילה{i}x{j}" for j in range(12)) for i in range(500)]
    nasty = "\ufdfa" * 2000  # NFKC makes 18 characters of each
    kwargs: dict[str, Any] = {
        "service_name": "תספורת אישה ארוכה מאוד של בית המספרה הגדול",
        "name": "דנה בן אל כהן לוי",
    }

    def best(call: Any) -> float:
        runs = []
        for _ in range(3):
            began = time.perf_counter()
            call()
            runs.append(time.perf_counter() - began)
        return min(runs)

    read_back = FULL + " " + nasty
    for text in ("תודה", "כן, " + nasty, "כן " * 600):
        assert best(lambda t=text: said_yes(t, START, TODAY, **kwargs)) < 0.5
    assert (
        best(
            lambda: missing_parts(
                read_back,
                service=SERVICE,
                name="דנה",
                phone="050-1234567",
                start=START,
                today=TODAY,
                other_services=services,
            )
        )
        < 0.5
    )
    assert len(normalised(nasty)) <= 4 * len(nasty) + 2


@pytest.mark.parametrize("gap", ["…", "…" * 40, "\ufdfa", "\ufdfa" * 3, "㎏" * 50])
@pytest.mark.parametrize("end", ["לא", "עזבי", "ב-11", "wait"])
def test_a_character_that_grows_never_hides_the_end_of_a_message(
    gap: str, end: str
) -> None:
    """One character can become several in the normal form ("…" is three): the text was
    cut back to its own length, so "כן… לא" read as "כן" (T330, the re-check)."""
    assert not said_yes(f"כן{gap} {end}", START, TODAY)


def test_a_message_too_long_to_read_whole_is_no_yes() -> None:
    assert said_yes("כן… תודה", START, TODAY)
    assert not said_yes("כן " + "\ufdfa" * 50, START, TODAY)  # its end was not read


def test_a_weekday_word_that_is_a_number_is_not_a_day() -> None:
    monday = at(date(2027, 5, 31), 10)
    reply = "תספורת אישה, דנה, 050-1234567, 10:00: יש שני תורים פנויים"
    assert missing(reply, start=monday) == ["day"]  # "שני תורים" is not Monday
    assert missing(reply.replace("יש שני תורים פנויים", "ביום שני"), start=monday) == []
    assert missing(
        reply.replace("יש שני תורים פנויים", "לשני אנשים"), start=monday
    ) == ["day"]


def test_an_english_read_back_is_not_checked_for_a_hebrew_service() -> None:
    reply = "Haircut on Tuesday 1.6 at 10:00, Dana, 050-123-4567?"
    assert missing(reply, name="Dana") == []
    assert missing(reply.replace("Tuesday 1.6", "Wednesday"), name="Dana") == ["day"]


def test_the_salons_own_name_is_not_the_customers() -> None:
    reply = "לאשר תספורת אישה במספרת דנה ביום שלישי 1.6 ב-10:00, 050-1234567?"
    assert missing(reply) == []  # the name "דנה" is in "מספרת דנה"
    assert missing(reply, business_name="מספרת דנה") == ["name"]
    assert missing(reply + " דנה", business_name="מספרת דנה") == []


@pytest.mark.parametrize(
    ("name", "service_name"),
    [
        ("Анна", "Стрижка"),
        ("محمد", "قص الشعر"),
        ("Dana", "💅"),
        ("王芳", "剪发"),
    ],
)
def test_names_in_any_script_can_be_read_back(name: str, service_name: str) -> None:
    service = SERVICE.model_copy(update={"name": service_name})
    reply = f"לאשר {service_name}, ביום שלישי 1.6 ב-10:00, על שם {name}, 050-123-4567?"
    assert missing(reply, name=name, service=service) == []
    gone = reply.replace(name, "").replace(service_name, "")
    assert missing(gone, name=name, service=service) == ["service", "name"]


def test_a_service_with_no_letters_is_matched_by_its_text_never_by_nothing() -> None:
    service = SERVICE.model_copy(update={"name": "💅"})
    assert missing(FULL.replace("תספורת אישה", "💅"), service=service) == []
    assert missing(FULL, service=service) == ["service"]
    blank = SERVICE.model_copy(update={"name": " "})
    assert missing(FULL, service=blank) == ["service"]


def test_a_salon_named_like_the_customer_does_not_hide_her_name() -> None:
    reply = "לאשר תספורת אישה ביום שלישי 1.6 ב-10:00, דנה, 050-123-4567?"
    assert missing(reply, business_name="דנה") == []  # "דנה" is the customer here
    assert missing(reply, business_name="מספרת דנה") == []  # taken out: the name stays
    only_salon = reply.replace("דנה, ", "במספרת דנה, ")
    assert missing(only_salon, business_name="מספרת דנה") == ["name"]


def test_the_language_of_a_reply_is_the_majority_of_its_letters() -> None:
    english = "Haircut on Tuesday 1.6 at 10:00 for דנה כהן, 050-123-4567"
    assert missing(english) == []  # English with a Hebrew name: no service check
    assert missing(english.replace("Tuesday 1.6", "Wednesday")) == ["day"]
    hebrew = "לאשר תספורת אישה ביום שלישי 1.6 ב-10:00 על שם דנה, 050-123-4567 ok?"
    assert missing(hebrew) == []
    assert missing(hebrew.replace("תספורת אישה", "צבע")) == ["service"]


@pytest.mark.parametrize(
    ("reply", "others", "expected"),
    [
        # told apart by the third word
        ("תספורת אישה קצר", ["תספורת אישה ארוך"], []),
        ("תספורת אישה ארוך", ["תספורת אישה ארוך"], ["service"]),
        ("תספורת אישה", ["תספורת אישה ארוך"], ["service"]),
        # no other service shares them: two words, as AC 1 says
        ("תספורת אישה", ["צבע"], []),
        ("תספורת אישה", [], []),
    ],
)
def test_services_that_share_their_first_words_are_told_apart(
    reply: str, others: list[str], expected: list[str]
) -> None:
    service = SERVICE.model_copy(update={"name": "תספורת אישה קצר"})
    full = f"לאשר {reply}, ביום שלישי 1.6 ב-10:00, דנה, 050-123-4567?"
    assert missing(full, service=service, other_services=others) == expected


def test_a_service_whose_name_another_contains_is_not_the_longer_one() -> None:
    short = SERVICE.model_copy(update={"name": "תספורת אישה"})
    both = ["תספורת אישה קצר"]
    ok = FULL
    assert missing(ok, service=short, other_services=both) == []
    longer = FULL.replace("תספורת אישה", "תספורת אישה קצר")
    assert missing(longer, service=short, other_services=both) == ["service"]
    long = SERVICE.model_copy(update={"name": "תספורת אישה קצר"})
    assert missing(ok, service=long, other_services=["תספורת אישה"]) == ["service"]
    assert missing(longer, service=long, other_services=["תספורת אישה"]) == []


def test_an_empty_token_never_matches() -> None:
    # A name or a service that is nothing after normalising is never "read back".
    assert "name" in missing(FULL, name="'")
    assert "name" in missing(FULL, name="   ")
    assert "phone" in missing(FULL, phone="")
    assert "phone" in missing("050-1234567", phone="---")
    assert "service" in missing(FULL, service=SERVICE.model_copy(update={"name": "!"}))


def test_a_verified_phone_need_not_be_read_back_and_a_typed_one_must() -> None:
    no_phone = FULL.replace("050-123-4567", "")
    assert missing(no_phone, phone=None) == []
    assert missing(no_phone) == ["phone"]


def test_the_text_is_read_in_its_normal_form() -> None:
    # niqqud, final letters, direction marks, a zero-width space inside a word
    assert normalised("תְּספּוֹרֶת") == "תספורת"
    assert normalised("דן\u200f") == normalised("דן")
    assert normalised("כ\u200bן") == "כנ"
    assert missing(FULL.replace("דנה", "דָּנָה")) == []
    assert said_yes("👍\U0001f3fd", at(TUESDAY, 10), TODAY)


# --- the yes -------------------------------------------------------------------------

START = at(TUESDAY, 10)


@pytest.mark.parametrize(
    "message",
    [
        "כן",
        "בטח",
        "סגור",
        "יאללה",
        "סבבה",
        "אוקיי",
        "בסדר",
        "מעולה",
        "יופי",
        "אישור",
        "מאשרת",
        "👍",
        "👍🏽",
        "✅",
        "👌",
        "Yes, please book it",
        "ok",
        "go ahead",
        "כן, לקבוע",  # a tap's label
        "כן, תקבעי את התור",
        "כן, בבקשה תקבעו לי.",
        "כן, בבקשה",
        "כן, ביום שלישי ב-10:00",  # its own day and time again are fine
        "כן, בעשר",
        "כן, 1.6",
        "כן, ב-1.6",
        "כן, מחר",
        "כן, בשעה 10",
        "כן, 10",
        "כן, 050 123 45 67",  # a phone is no hour
        "כן, 050 12 34 567",
        "כן, 0501234567",
        "כן, 2027-06-01",
        "כן, תודה, שבת שלום!",  # a greeting is no day
        "כן, שלישי",  # the booking's own weekday, bare
        "yes, thanks",
    ],
)
def test_a_yes_passes(message: str) -> None:
    assert said_yes(message, START, TODAY)


@pytest.mark.parametrize(
    "message",
    [
        "",
        "   ",
        "לא, רגע",
        "כן אבל ב-11:00",
        "רגע, בעצם ביום רביעי",
        "כמה זה עולה?",
        "אולי",
        "כן?",
        "כן, אבל אפשר לשנות לשעה אחרת",
        "כן, ביום רביעי",  # another day
        "כן, ב-10 בדצמבר",  # another date
        "כן, ב-11",  # another hour
        "כן, בעשר וחצי",  # another time
        "כן, ביום שני",
        "yes but wait",
        "no, I don't want it",
        "yes, maybe instead at 11:00",
        "לא כן",
        "ולא",
        "תודה",
        "מה השעה?",
        # a deferral
        "אוקיי, אני אחשוב על זה",
        "בסדר, אבדוק ואחזור אליכם",
        "מעולה, אעדכן",
        "ok let me think",
        "ok, later",
        "כן, נחשוב",
        "כן, אתייעץ",
        "כן, לבדוק",
        "yes, I'll check",
        # a change
        "כן, בשבוע הבא",
        "כן, יותר מאוחר",
        "כן, מוקדם יותר",
        "yes, next week",
        "yes, earlier",
        "כן, חצי שעה לפני",
        "כן, שעה אחרי",
        "כן, תעבירי",
        # another hour or weekday, in a loose form
        "כן, תעבירי ל-11",
        "כן, לארבע",
        "כן, 11",
        "כן, אחת עשרה",
        "כן, רביעי",
        "כן, לשני",
        "כן, שני",
        "כן, ל-9",
    ],
)
def test_anything_but_a_plain_yes_is_not_a_yes(message: str) -> None:
    assert not said_yes(message, START, TODAY)


@pytest.mark.parametrize(
    "message",
    [
        # a polite decline, a cancel, a change, a deferral (C1, S1)
        "בסדר, אין צורך",
        "בסדר, עזבי",
        "אוקיי, נוותר",
        "אוקיי, התחרטתי",
        "אוקיי, נראה",
        "בסדר, תשכחי מזה",
        "אוקיי, נדבר",
        "אוקיי, מוותרת",
        "יקר לי, בסדר תודה",
        "כן, תבטלי",
        "בסדר, תבטלו את זה",
        "כן, תשני",
        "ok, forget it",
        "ok, skip it",
        "ok, stop",
        "ok, another time",
        "ok thanks, leave it",
        "yes, cancel it",
        # another time in a form the old readers dropped (C2, S1)
        "כן, ב-10.30",
        "כן, ב-11.30",
        "yes, at 10.30",
        "כן, 10 וחצי",
        "כן, ל-10 וחצי",
        "כן, ברבע ל-10",
        "כן, רבע ל-10",
        "כן ב1130",
        "כן, באחד עשר בבוקר",
        "yes, half past 10",
        "yes, ten thirty",
        "yes, at eleven",
        "yes, make it eleven",
        "yes, quarter to 10",
        "כן, בעשר ועשר דקות",
        "כן, ב-10 ועשרים",
        "כן, עשר ארבעים",
        "כן, יום ד",
        "כן, ביום ד",
        "כן, השם רות",
        "כן, ב-१२",  # digits of another script
        "אוקי תעזבי",
        "ok nvm",
        # a day of the month, a delay
        "כן, ב-9 לחודש",
        "כן, ב-17 לחודש",
        "yes, on the 9th",
        "yes, the 17th",
        "כן, בעוד שבוע",
        "yes, in a week",
        "כן, שבועיים",
    ],
)
def test_a_decline_a_change_or_another_time_is_never_a_yes(message: str) -> None:
    assert not said_yes(message, START, TODAY)


@pytest.mark.parametrize(
    "message",
    ["כן, 10 וחצי", "כן, ב-10.30", "כן, בעשר וחצי", "כן, ב-10:30", "כן, בשעה 10:30"],
)
def test_the_bookings_own_time_in_any_form_is_a_yes(message: str) -> None:
    assert said_yes(message, at(TUESDAY, 10, 30), TODAY)
    assert not said_yes(message, at(TUESDAY, 10, 45), TODAY)


def test_a_typed_phone_other_than_the_bookings_is_not_a_yes() -> None:
    mine = "050-123-4567"
    assert said_yes("כן, הטלפון 050 123 4567", START, TODAY, phone=mine)
    assert said_yes("כן, +972501234567", START, TODAY, phone=mine)
    assert not said_yes("כן, הטלפון 052-7654321", START, TODAY, phone=mine)
    assert said_yes("כן, הטלפון 052-7654321", START, TODAY)  # no phone known


OWNER_YES = ["נכון", "מושלם", "מצוין", "אחלה", "בהחלט", "לאשר", "yeah", "yep"]
OWNER_YES += ["perfect", "correct", "book it"]  # the owner, 2026-12-19


@pytest.mark.parametrize("word", OWNER_YES)
def test_the_words_the_owner_added_are_a_yes_alone(word: str) -> None:
    assert word in YES_WORDS
    assert said_yes(word, START, TODAY)
    assert said_yes(f"{word}, תודה", START, TODAY)


@pytest.mark.parametrize("word", OWNER_YES)
@pytest.mark.parametrize(
    "template", ["לא, {}", "{}, אבל ב-11", "{}?", "{}, ביום רביעי", "not {}"]
)
def test_the_words_the_owner_added_never_beat_a_no_a_change_or_a_question(
    word: str, template: str
) -> None:
    assert not said_yes(template.format(word), START, TODAY)


@pytest.mark.parametrize(
    "message",
    ["לא נכון", "not correct", "please correct my name", "ok, correct the name"],
)
def test_a_wrong_or_a_correction_is_no_yes(message: str) -> None:
    assert not said_yes(message, START, TODAY)


@pytest.mark.parametrize(
    ("message", "hour"),
    [
        ("בוקר טוב, כן", 16),
        ("בוקר טוב! כן, מאשרת", 14),
        ("ערב טוב, כן", 10),
        ("כן, לילה טוב", 10),
        ("כן, תודה וערב טוב", 10),
        ("כן, צהריים טובים", 17),
        ("good morning, yes", 16),
        ("yes, have a great evening", 10),
        ("כן, שבוע טוב", 10),
        ("כן, בשלוש בצהריים", 15),
        ("כן, 3 בצהריים", 15),
        ("כן, בארבע בצהריים", 16),
        ("כן, בחמש בצהריים", 17),
    ],
)
def test_a_greeting_is_no_part_of_the_day_and_noon_reaches_the_afternoon(
    message: str, hour: int
) -> None:
    assert plain(message, at(TUESDAY, hour))


@pytest.mark.parametrize(
    ("message", "ok"),
    [
        ("כן, ללא בעיה", True),
        ("yes, no problem", True),
        ("כן, למה לא", True),
        ("yes! can't wait", True),
        ("כן, על שם יעל לוי", False),  # another name
        ("כן, גם לבת שלי", False),  # another person
        ("yes, and one for my daughter", False),
        ("כן, למה זה עולה כל כך הרבה", False),  # a question with no "?"
        ("כן, כמה זה עולה", False),
        ("yes, how much is it", False),
        ("yes, what time do you close", False),
    ],
)
def test_a_question_without_a_mark_is_not_a_yes_and_a_harmless_phrase_is(
    message: str, ok: bool
) -> None:
    assert said_yes(message, START, TODAY) is ok


def test_a_part_of_the_day_after_the_noon_hours_is_still_a_change() -> None:
    assert not plain("כן, בצהריים", at(TUESDAY, 18))
    assert not plain("כן, ערב טוב לי", at(TUESDAY, 10))  # "evening suits me"
    assert not plain("בוקר טוב, כן, בערב", at(TUESDAY, 16))


@pytest.mark.parametrize(
    ("message", "service", "name"),
    [
        ("כן, איפור ערב", "איפור ערב", "דנה כהן"),
        ("כן, עיסוי אחרי לידה", "עיסוי אחרי לידה", "דנה כהן"),
        ("כן, עיסוי ארבע ידיים", "עיסוי ארבע ידיים", "דנה כהן"),
        ("כן, על שם בן אל", "תספורת אישה", "בן אל כהן"),
    ],
)
def test_the_bookings_own_service_and_name_never_refuse_its_yes(
    message: str, service: str, name: str
) -> None:
    assert said_yes(message, START, TODAY, service_name=service, name=name)


@pytest.mark.parametrize(
    ("message", "service", "name"),
    [
        ("כן, ביום שני", SERVICE.name, "שני"),
        ("כן, ביום שני", SERVICE.name, "שני לוי"),
        ("כן, ביום ראשון", SERVICE.name, "ראשון"),
        ("yes, friday", SERVICE.name, "Friday"),
        ("כן, ביום שני", SERVICE.name, "שני בן אל"),
        ("כן, ביום חמישי", "מבצע יום חמישי", "דנה"),
        ("כן, בערב", "ערב", "דנה"),
        ("כן, באחת עשרה", "אחת עשרה", "דנה"),
        # the model writes the name: it may hold a no
        ("בסדר, לא", SERVICE.name, "לא נמסר"),
        ("בסדר, לא רוצה", SERVICE.name, "לא רוצה"),
        ("ok, cancel", SERVICE.name, "Cancel"),
    ],
)
def test_a_name_or_a_service_never_hides_a_change_or_a_no(
    message: str, service: str, name: str
) -> None:
    """T330, the re-check: the booking's own words are taken out of the message before
    it is checked, so a customer called שני hid "ביום שני"."""
    assert not said_yes(message, START, TODAY, service_name=service, name=name)
    assert said_yes("כן, תודה", START, TODAY, service_name=service, name=name)


def test_a_full_name_that_holds_a_day_word_is_still_the_customers() -> None:
    assert said_yes("כן, על שם שני לוי", START, TODAY, name="שני לוי")


def test_the_bookings_own_name_is_a_yes_and_another_is_not() -> None:
    kwargs: dict[str, Any] = {"name": "דנה כהן"}
    assert said_yes("כן, על שם דנה, תודה", START, TODAY, **kwargs)
    assert not said_yes("כן, על שם יעל", START, TODAY, **kwargs)


def test_a_word_of_the_own_service_alone_is_no_cover_for_a_change() -> None:
    # "ערב" is the booking's word only inside its name: alone it asks for the evening
    assert not said_yes("כן, בערב", START, TODAY, service_name="איפור ערב")


@pytest.mark.parametrize(
    "message",
    ["yes, I'll be there", "Yes, I will be there, thanks", "yes, I'll see you then"],
)
def test_i_will_is_no_refusal_by_itself(message: str) -> None:
    assert said_yes(message, START, TODAY)
    assert not said_yes("yes, I'll check", START, TODAY)
    assert not said_yes("yes, I will think about it", START, TODAY)


@pytest.mark.parametrize(
    "message",
    ["כן, תור נוסף, לא במקום", "כן, זה בנוסף, לא במקום התור הקודם", "yes, not instead"],
)
def test_an_additional_booking_that_is_not_instead_is_a_yes(message: str) -> None:
    assert said_yes(message, START, TODAY)


def test_an_additional_booking_that_names_the_other_days_may_still_refuse() -> None:
    assert not said_yes("כן, זה בנוסף לתור ביום חמישי", START, TODAY)
    assert said_yes("כן, זה תור נוסף", START, TODAY)


@pytest.mark.parametrize(
    ("reply", "service", "name", "expected"),
    [
        (
            "לאשר תור לפן ביום שלישי 1.6 בשעה 10:00, על שם דנה כהן, 050-123-4567?",
            "פן",
            "דנה כהן",
            [],
        ),
        (
            "לאשר פן ביום שלישי 1.6 בשעה 10:00, על שם דנה כהן, 050-123-4567?",
            "פן",
            "דנה כהן",
            [],
        ),
        (
            "לאשר תספורת אישה לטל כהן ביום שלישי 1.6 בשעה 10:00, 050-123-4567?",
            "תספורת אישה",
            "טל כהן",
            [],
        ),
        (
            "לאשר תספורת אישה ביום שלישי 1.6 בשעה 10:00 לשי לוי, 050-123-4567?",
            "תספורת אישה",
            "שי לוי",
            [],
        ),
        # two prefix letters, or a letter after the word: another word
        (
            "לאשר תור בלפן ביום שלישי 1.6 בשעה 10:00, דנה כהן, 050-123-4567?",
            "פן",
            "דנה כהן",
            ["service"],
        ),
        (
            "לאשר תספורת אישה ללטל כהן ביום שלישי 1.6 בשעה 10:00, 050-123-4567?",
            "תספורת אישה",
            "טל כהן",
            ["name"],
        ),
        (
            "לאשר תספורת אישה לטלי ביום שלישי 1.6 בשעה 10:00, 050-123-4567?",
            "תספורת אישה",
            "טל",
            ["name"],
        ),
        (
            "לאשר תספורת אישה ביום שלישי 1.6 בשעה 10:00, דנה כהן, 050-123-4567?",
            "תספורת אישה",
            "טל כהן",
            ["name"],
        ),
    ],
)
def test_one_prefix_letter_before_a_two_letter_name_or_service_counts_in_her_reply(
    reply: str, service: str, name: str, expected: list[str]
) -> None:
    named = SERVICE.model_copy(update={"name": service})
    assert missing(reply, service=named, name=name) == expected


def test_the_customers_text_keeps_the_strict_prefix_rule() -> None:
    kwargs: dict[str, Any] = {"service_name": "פן", "name": "טל"}
    assert said_yes("תקבעי פן", START, TODAY, **kwargs)
    assert not said_yes("תקבעי לפן", START, TODAY, **kwargs)
    assert not said_yes("תקבעי לטל", START, TODAY, **kwargs)


def test_a_salon_named_with_the_extra_word_of_a_longer_service_is_not_refused() -> None:
    short = SERVICE.model_copy(update={"name": "תספורת"})
    reply = "לאשר תספורת במספרת ילדים ביום שלישי 1.6 ב-10:00, דנה, 050-123-4567?"
    both = ["תספורת ילדים"]
    assert missing(reply, service=short, other_services=both) == ["service"]
    assert (
        missing(reply, service=short, other_services=both, business_name="מספרת ילדים")
        == []
    )
    # the longer one read back is still not the short one
    longer = reply.replace("תספורת במספרת", "תספורת ילדים במספרת")
    assert missing(
        longer, service=short, other_services=both, business_name="מספרת ילדים"
    ) == ["service"]


def test_next_week_is_no_change_when_the_booking_is_next_week() -> None:
    # TODAY is Monday 31.5.2027, START Tuesday 1.6: this week; the 8.6 is next week
    next_week = at(date(2027, 6, 8), 10)
    assert said_yes("כן, נתראה בשבוע הבא", next_week, TODAY)
    assert said_yes("yes, see you next week", next_week, TODAY)
    assert not said_yes("כן, בשבוע הבא", START, TODAY)
    assert not said_yes("yes, next week", START, TODAY)
    assert not said_yes("כן, בשבוע הבא", at(date(2027, 6, 15), 10), TODAY)


def test_a_prefix_of_four_letters_is_another_word_and_one_of_three_is_not() -> None:
    reply = FULL.replace("תספורת אישה", "ובלהתספורת האישה")
    assert missing(reply) == ["service"]
    assert missing(FULL.replace("תספורת אישה", "ולהתספורת האישה")) == []
    own: dict[str, Any] = {"service_name": "צבע"}
    assert said_yes("כן, בלהצבע", START, TODAY, **own)
    assert not said_yes("כן, ובלהצבע", START, TODAY, **own)


def plain(message: str, start: Any = START) -> bool:
    return said_yes(
        message,
        start,
        TODAY,
        service_name="תספורת אישה",
        name="דנה כהן",
    )


def test_no_word_of_a_change_a_no_a_question_or_a_person_is_harmless() -> None:
    harmless = {normalised(w) for w in HARMLESS_WORDS}
    assert all(harmless)
    assert not harmless & {normalised(w) for w in NEVER_HARMLESS}


@pytest.mark.parametrize("word", NEVER_HARMLESS)
def test_a_yes_beside_any_of_them_books_nothing(word: str) -> None:
    assert not plain(f"כן, {word}")
    assert not plain(f"yes {word}")


@pytest.mark.parametrize("message", [*NO_LIST_HELD, *ALMOST_HARMLESS, *GUARD_ONLY])
def test_a_yes_beside_a_word_nobody_listed_is_no_yes(message: str) -> None:
    assert not plain(message)


@pytest.mark.parametrize(
    ("service", "change"),
    [
        ("תספורת ללא פן", "כן, עם פן"),
        ("צבע בלי אמוניה", "כן, עם אמוניה"),
        ("Haircut without blowdry", "yes with blowdry"),
        ("תספורת לפני אירוע", "כן, לפני"),
        ("שינוי צבע", "כן, שינוי"),
    ],
)
def test_a_word_of_the_own_service_that_turns_it_around_is_no_yes(
    service: str, change: str
) -> None:
    """The second re-check: "פן" of "תספורת ללא פן" is the booking's only with "ללא"."""
    assert not said_yes(change, START, TODAY, service_name=service)
    assert said_yes(f"כן, {service}", START, TODAY, service_name=service)


@pytest.mark.parametrize("other", ["איפור יום", "איפור ערב"])
def test_the_day_of_a_read_back_is_not_the_longer_service(other: str) -> None:
    """ "איפור ביום שלישי בערב" names no "איפור יום": it was refused every time, so a
    plain "כן" never booked."""
    short = SERVICE.model_copy(update={"name": "איפור"})
    evening = at(TUESDAY, 18)
    reply = "לאשר איפור, ביום שלישי 1.6 בשעה 18:00 בערב, על שם דנה, 050-123-4567?"
    for said in (reply, reply.replace("ביום שלישי", "יום שלישי")):
        assert missing(said, service=short, start=evening, other_services=[other]) == []
    longer = reply.replace("איפור,", f"{other},")
    assert missing(longer, service=short, start=evening, other_services=[other]) == [
        "service"
    ]


@pytest.mark.parametrize("message", CHATTY)
def test_an_ordinary_chatty_yes_is_a_yes(message: str) -> None:
    assert plain(message)


@pytest.mark.parametrize("message", ASKED_AGAIN)
def test_a_yes_with_a_request_or_a_story_is_asked_again(message: str) -> None:
    assert not plain(message)


@pytest.mark.parametrize(
    ("message", "hour", "ok"),
    [
        ("כן, בבוקר", 10, True),
        ("כן, בעשר בבוקר", 10, True),
        ("כן, לפני הצהריים", 10, True),
        ("כן, בערב", 10, False),
        ("כן, אחר הצהריים", 10, False),
        ("כן, אחרי הצהריים", 10, False),
        ("כן, בלילה", 10, False),
        ("כן, ב-10 בערב", 10, False),
        ("yes, in the evening", 10, False),
        ("yes, in the afternoon", 10, False),
        ("yes, in the morning", 10, True),
        ("כן, בערב", 18, True),
        ("כן, בצהריים", 12, True),
        ("כן, בצהריים", 18, False),
        ("כן, אחר הצהריים", 15, True),
        ("כן, אחר הצהריים", 12, True),  # could fit: the afternoon starts at noon
        ("כן, בבוקר", 15, False),
        ("כן, בלילה", 22, True),
    ],
)
def test_a_part_of_the_day_must_fit_the_start(
    message: str, hour: int, ok: bool
) -> None:
    assert plain(message, at(TUESDAY, hour)) is ok


@pytest.mark.parametrize(
    ("message", "ok"),
    [
        ("כן, תקבעי לי צבע", False),
        ("כן, צבע", False),
        ("כן, בצבע", False),
        ("yes, book the צבע", False),
        ("כן, תספורת אישה", True),
        ("כן, תקבעי את התספורת", True),
        ("כן, תקבעי לי תספורת", True),
    ],
)
def test_another_service_of_the_document_is_not_this_booking(
    message: str, ok: bool
) -> None:
    assert plain(message) is ok


def of_noa(message: str) -> bool:
    return said_yes(
        message,
        START,
        TODAY,
        service_name="תספורת אישה",
        name="נועה כהן",
    )


@pytest.mark.parametrize(
    "message",
    [
        "כן, תקבעי את התור",
        "כן, אני מאשרת את התור",
        "כן, על שם נועה",
        "כן, תודה רבה, יום טוב",
        "כן, יום שלישי בעשר",
        "כן, זה בסדר עם השעה",
        "תקבעי לי את התור",
        "תקבעי לי ליום שלישי בעשר",
        "כן, בבוקר",
        "yes, with the appointment on the day",
    ],
)
def test_an_everyday_word_beside_a_yes_is_no_other_service(
    message: str,
) -> None:
    assert of_noa(message)


@pytest.mark.parametrize(
    "message",
    [
        "כן, תקבעי לי צבע",
        "כן, פן",
        "תקבעי לי ייעוץ",
        "כן, Keratin",
        "תקבעי לי תספורת גבר",
        "כן, החלקה",
        "כן, כלה",
    ],
)
def test_the_name_of_another_service_refuses(message: str) -> None:
    assert not of_noa(message)


def test_a_word_the_own_service_shares_with_another_is_the_bookings() -> None:
    kwargs: dict[str, Any] = {"service_name": "תספורת אישה"}
    assert said_yes("כן, אישה", START, TODAY, **kwargs)
    assert not said_yes("כן, צבע אישה", START, TODAY, **kwargs)


def test_after_noon_is_not_a_change_for_an_afternoon_booking() -> None:
    afternoon = at(TUESDAY, 15)
    assert said_yes("כן, אחרי הצהריים", afternoon, TODAY)
    assert said_yes("כן, בשלוש", afternoon, TODAY)
    assert said_yes("yes, in the afternoon", afternoon, TODAY)
    assert not said_yes("כן, אחרי שלוש", afternoon, TODAY)
    assert not said_yes("כן, 4", afternoon, TODAY)


def test_a_word_inside_another_word_is_no_yes_and_no_no() -> None:
    assert not said_yes("כנסת", START, TODAY)  # "כן" inside a word
    assert not said_yes("okapi", START, TODAY)
    assert not said_yes("כן, לאה", START, TODAY)  # another customer's name
    assert said_yes("כן, לאה", START, TODAY, name="לאה")  # "לאה" is no "לא"


# --- the entry point: the three codes and their order --------------------------------


def ask(previous: str | None, *texts: str, **more: Any) -> ToolRefusal | None:
    unanswered = more.pop("unanswered", ())
    now = more.pop("now", MONDAY_MORNING)
    context = ToolContext(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=2,
        customer_texts=texts,
        permissions=frozenset(),
        document=document(),
        now=now,
        previous_reply=previous,
        unanswered_texts=unanswered,
        **more,
    )
    given = CreateBookingInput.model_validate(
        {
            "service_id": str(HAIRCUT),
            "start": START.isoformat(),
            "name": "דנה",
            "phone": "050-1234567",
        }
    )
    try:
        require_read_back(context, given, SERVICE, START.tzinfo)  # type: ignore[arg-type]
    except ToolRefusal as refusal:
        return refusal
    return None


def code_of(previous: str | None, *texts: str, **more: Any) -> str | None:
    refusal = ask(previous, *texts, **more)
    return None if refusal is None else refusal.code


def test_a_full_read_back_and_a_yes_book() -> None:
    assert code_of(FULL, "קוראים לי דנה", "כן, תקבעי") is None


def test_no_read_back_or_no_time_is_not_confirmed_whatever_the_customer_says() -> None:
    assert code_of(None, "כן") == "not_confirmed"
    assert code_of("", "כן") == "not_confirmed"
    assert code_of("יש מקום ב-11:00, תרצי?", "כן") == "not_confirmed"
    assert code_of(None, "לא") == "not_confirmed"  # not_confirmed comes first
    assert code_of(None) == "not_confirmed"


def test_a_message_that_is_not_a_yes_is_answered_before_a_missing_part() -> None:
    assert code_of(FULL, "לא, רגע") == "not_a_yes"
    assert code_of(FULL, "כמה זה עולה?") == "not_a_yes"
    assert code_of(FULL) == "not_a_yes"  # no customer text at all
    # an incomplete read-back and a "no": the "no" is what she must deal with
    assert code_of("ב-10:00?", "לא, רגע") == "not_a_yes"


def test_a_tap_on_an_older_reply_is_never_the_yes_to_this_read_back() -> None:
    assert code_of(FULL, "כן", stale_tap=True) == "not_a_yes"
    assert code_of(FULL, "כן", stale_tap=False) is None


def test_a_yes_to_an_incomplete_read_back_lists_exactly_what_was_left_out() -> None:
    refusal = ask(FULL.replace("על שם דנה, ", "").replace("050-123-4567", ""), "כן")
    assert refusal is not None and refusal.code == "read_back_incomplete"
    assert refusal.extra == {"missing": ["name", "phone"]}
    refusal = ask("ב-10:00?", "כן")
    assert refusal is not None and refusal.extra == {
        "missing": ["service", "day", "name", "phone"]
    }


@pytest.mark.parametrize(
    "unanswered",
    [
        "לא, ביום רביעי",
        "רגע, בעצם ב-11:00",
        "אולי עדיף אחר הצהריים",
        "כמה זה עולה?",
        "אחשוב על זה",
        "תקבעי לי תור לצבע",
    ],
)
def test_an_unanswered_message_with_a_no_a_change_or_a_question_stops_the_booking(
    unanswered: str,
) -> None:
    assert code_of(FULL, "כן", "כן", unanswered=(unanswered,)) == "not_a_yes"
    assert code_of(FULL, "כן", unanswered=("תודה", unanswered, "כן")) == "not_a_yes"


@pytest.mark.parametrize(
    "unanswered",
    ["תודה", "קוראים לי דנה, 050-1234567", "כן", "כן, תקבעי", "מעולה, תודה רבה", ""],
)
def test_a_harmless_unanswered_message_does_not_stop_the_booking(
    unanswered: str,
) -> None:
    assert code_of(FULL, "כן", unanswered=(unanswered,)) is None


def test_the_current_message_must_still_be_a_yes_whatever_was_unanswered() -> None:
    assert code_of(FULL, "תודה", unanswered=("כן",)) == "not_a_yes"
    assert code_of(FULL, "לא, רגע", unanswered=("תודה",)) == "not_a_yes"


def test_an_unanswered_message_of_the_same_booking_is_not_another_time_or_day() -> None:
    assert code_of(FULL, "כן", unanswered=("שלישי ב-10:00 מתאים",)) is None
    assert code_of(FULL, "כן", unanswered=("ב-11:00 מתאים",)) == "not_a_yes"


@pytest.mark.parametrize(
    "unanswered",
    ["תבטלי בבקשה", "תשני ל-11.30", "מוותרת", "ב-10.30 עדיף", "עזבי"],
)
def test_an_unanswered_cancel_or_change_in_other_words_stops_the_booking(
    unanswered: str,
) -> None:
    assert code_of(FULL, "כן", unanswered=(unanswered,)) == "not_a_yes"


def test_the_guard_passes_the_bookings_phone_to_the_yes() -> None:
    assert code_of(FULL, "כן, 050-1234567") is None
    assert code_of(FULL, "כן, 052-7654321") == "not_a_yes"
    # a verified number is the booking's phone, not the one the model passed
    refused = code_of(FULL, "כן, 050-1234567", contact_phone="+972527654321")
    assert refused == "not_a_yes"


# 22:30 UTC on the 31st is 01:30 on the 1st in Jerusalem (summer time): "today" there
# is the booking's day, and "tomorrow" is not.
LATE = datetime(2027, 5, 31, 22, 30, tzinfo=UTC)


def test_today_and_tomorrow_are_the_salons_day_not_the_utc_day() -> None:
    today = FULL.replace("ביום שלישי 1.6", "היום")
    tomorrow = FULL.replace("ביום שלישי 1.6", "מחר")
    assert code_of(today, "כן", now=LATE) is None
    refusal = ask(tomorrow, "כן", now=LATE)
    assert refusal is not None and refusal.extra == {"missing": ["day"]}
    assert code_of(tomorrow, "כן") is None  # at 09:00 on the 31st it is the 1st
    assert code_of(FULL, "כן, היום", now=LATE) is None
    assert code_of(FULL, "כן, מחר", now=LATE) == "not_a_yes"
    assert code_of(FULL, "כן, מחר") is None


def test_a_greeting_beside_an_unanswered_row_is_harmless() -> None:
    assert code_of(FULL, "כן", unanswered=("בוקר טוב",)) is None
    assert (
        code_of(FULL, "כן", unanswered=("בוקר טוב, אפשר ביום רביעי?",)) == "not_a_yes"
    )


def test_a_verified_contact_phone_is_not_asked_for_in_the_read_back() -> None:
    no_phone = FULL.replace("050-123-4567", "")
    assert code_of(no_phone, "כן", contact_phone="+972501234567") is None
    refusal = ask(no_phone, "כן")  # a typed phone must be read back
    assert refusal is not None and refusal.extra == {"missing": ["phone"]}


def test_the_other_services_of_the_pinned_document_tell_a_service_apart() -> None:
    doc = document()
    short, other = doc.services[0], doc.services[1]
    services = [
        short.model_copy(update={"name": "תספורת אישה קצר"}),
        other.model_copy(update={"name": "תספורת אישה ארוך"}),
    ]
    context = ToolContext(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=2,
        customer_texts=("כן",),
        permissions=frozenset(),
        document=doc.model_copy(update={"services": services}),
        now=MONDAY_MORNING,
        previous_reply=FULL.replace("תספורת אישה", "תספורת אישה ארוך"),
    )
    given = CreateBookingInput.model_validate(
        {
            "service_id": str(HAIRCUT),
            "start": START.isoformat(),
            "name": "דנה",
            "phone": "050-1234567",
        }
    )
    with pytest.raises(ToolRefusal) as caught:  # the long one was read back
        require_read_back(context, given, services[0], START.tzinfo)  # type: ignore[arg-type]
    assert caught.value.extra == {"missing": ["service"]}


def test_the_entry_point_passes_the_booking_and_the_other_services_to_the_yes() -> None:
    assert code_of(FULL, "תקבעי לי") is None
    assert code_of(FULL, "תקבעי לי משהו אחר") == "not_a_yes"
    assert code_of(FULL, "כן, תקבעי לי צבע") == "not_a_yes"  # the document has "צבע"
    assert code_of(FULL, "כן, בערב") == "not_a_yes"
    assert code_of(FULL, "מתאים") is None


def test_no_clock_is_refused_not_confirmed() -> None:
    context = ToolContext(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=2,
        customer_texts=("כן",),
        permissions=frozenset(),
        previous_reply=FULL,
    )
    given = CreateBookingInput.model_validate(
        {
            "service_id": str(HAIRCUT),
            "start": START.isoformat(),
            "name": "דנה",
            "phone": "050-1234567",
        }
    )
    with pytest.raises(ToolRefusal) as caught:
        require_read_back(context, given, SERVICE, START.tzinfo)  # type: ignore[arg-type]
    assert caught.value.code == "not_confirmed"


@pytest.mark.parametrize("code", ["not_confirmed", "read_back_incomplete", "not_a_yes"])
def test_every_hint_says_nothing_was_booked_and_not_to_call_again_but_to_ask(
    code: str,
) -> None:
    hint = HINTS[code]
    assert "Nothing was booked" in hint
    assert "Do not call create_booking again in this message" in hint
    assert "ask" in hint.lower()


def test_the_incomplete_hint_says_to_write_the_names_exactly_as_given() -> None:
    hint = HINTS["read_back_incomplete"]
    assert "exactly as" in hint and "salon" in hint and "create_booking" in hint


def test_the_hint_of_a_no_makes_her_answer_before_she_asks() -> None:
    hint = HINTS["not_a_yes"]
    assert hint.index("answer") < hint.lower().index("ask for a yes")


# --- every scripted yes of the eval sets passes (AC 4) --------------------------------


def _demo_salon_services() -> list[str]:
    path = ROOT / "packages" / "domain-schemas" / "demo-salon.he.json"
    return [s["name"] for s in json.loads(path.read_text("utf-8"))["services"]]


def _booking_yes_lines() -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = []
    for name in ("booking", "whatsapp"):
        path = ROOT / "packages" / "eval-datasets" / f"{name}.he.yaml"
        yaml: Any = importlib.import_module("yaml")  # no type stubs for it
        for case in yaml.safe_load(path.read_text(encoding="utf-8")):
            if not case.get("completes"):
                continue
            # A tap on her "כן" reaches the guard as that choice's text.
            lines = [t.get("tap") if isinstance(t, dict) else t for t in case["turns"]]
            yes = [t for t in lines if t and re.search(r"כן|yes|👍", t, re.IGNORECASE)]
            items = case.get("expect", {}).get("booking") or []
            when = next((i for i in items if re.match(r"\d{4}-\d\d-\d\d ", i)), None)
            known = _demo_salon_services()
            service = next((i for i in items if i in known), None)
            out.append((case["id"], yes[-1], (when, service)))
    return out


@pytest.mark.parametrize(
    ("case", "line", "booked"), _booking_yes_lines(), ids=lambda v: str(v)[:30]
)
def test_the_booking_yes_of_every_completing_case_passes(
    case: str, line: str, booked: Any
) -> None:
    when, service = booked
    start = START if when is None else at(date.fromisoformat(when[:10]), 10)
    service = service or "תספורת אישה"
    assert said_yes(line, start, TODAY, service_name=service), (
        case,
        line,
    )


def test_the_simulations_and_the_whatsapp_simulators_yes_pass() -> None:
    lines = json.loads(
        (ROOT / "packages/domain-schemas/simulation-lines.v1.json").read_text("utf-8")
    )
    source = (ROOT / "scripts/whatsapp_sim.py").read_text(encoding="utf-8")
    fast = re.search(r'^FAST_YES = "(.+)"$', source, re.MULTILINE)
    assert fast is not None
    for line in (lines["booking"]["confirm"], fast[1]):
        assert said_yes(line, START, TODAY), line


def test_the_yes_list_has_no_empty_word() -> None:
    assert all(normalised(w) for w in (*YES_WORDS, *YES_EMOJI))


FIVE = "תספורת אישה, שלישי 8.12 בשעה 10:00, דנה כהן, 050-1234567"
TEN_OCLOCK = datetime(2026, 12, 8, 10, 0)


@pytest.mark.parametrize(
    "reply",
    [
        f"{FIVE}. לאשר?",
        f"לקבוע לך {FIVE}?",
        "לקבוע לך תספורת אישה על שם דנה כהן, בטלפון 050-1234567?",
        f"{FIVE}?",
        f"האם זה תור נוסף? אם כן, אקבע: {FIVE}. לאשר?",
        f"{FIVE}. זה מאושר?",
        f"לאשר את התור? {FIVE}. ענו כן או לא.",
        f"Shall I book it? {FIVE}",
        f"{FIVE}. Is that right?",
        f"To confirm: {FIVE}. Shall I book it? Yes or no?",  # a paid run, refused
        f"{FIVE}. לקבוע את התור? כן או לא?",
        # The failure list stays narrow: a read-back may quote the salon's rule.
        f"{FIVE}. שימו לב: לא ניתן לבטל פחות מ-24 שעות לפני. לקבוע את התור?",
        f"{FIVE}. לא יכולה להבטיח פן באותו יום. לקבוע את התור?",
    ],
)
def test_a_reply_that_asks_to_book(reply: str) -> None:
    assert asks_to_book(reply, TEN_OCLOCK)


@pytest.mark.parametrize(
    "reply",
    [
        f"לא הצלחתי לקבוע {FIVE}. לרשום הודעה לצוות?",
        f"לא הצלחתי לקבוע {FIVE}, לרשום הודעה?",
        f"להשאיר לצוות בקשה שיקבעו {FIVE}?",
        f"עדיין לא קבעתי: {FIVE}. יש לך עוד שאלות?",
        f"לבטל {FIVE}?",
        f"יש לך כבר תור: {FIVE}. להזיז אותו?",
        f"לאשר {FIVE}? ולהשאיר גם הודעה?",
        f"קבוע לך: {FIVE}. אפשר לעזור בעוד משהו?",
        f"{FIVE}. אשמח לקבוע.",
        f"I could not book {FIVE}. Shall I take a message?",
        f"Cancel {FIVE}?",
        f"לא הצלחתי לקבוע {FIVE}. כן או לא?",
        f"לא הצלחתי לקבוע {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"לא הצלחתי לקבוע {FIVE}. לרשום פנייה לאישור התור?",
        f"לא הצלחתי לקבוע {FIVE}. שארשום את הפרטים כדי שיקבעו לך?",
        f"לא הצלחתי לקבוע {FIVE}. רוצה לקבוע ליום רביעי?",
        f"I couldn’t book {FIVE}. Would you like the salon to book it?",
        # The security read of f2abde97 (M1): other ways of saying it, each with a
        # question that only holds a booking word.
        f"התור עדיין לא נקבע: {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"אני לא יכולה לקבוע כרגע {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"אני לא מצליחה לקבוע {FIVE}. לרשום פנייה לאישור התור?",
        f"לא אוכל לקבוע {FIVE}. שארשום את הפרטים כדי שיקבעו לך?",
        f"אין לי אפשרות לקבוע {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"המערכת נכשלה: {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"לא ניתן היה לקבוע {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"לא יכלתי לקבוע {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"הייתה תקלה ביומן: {FIVE}. רוצה שיתקשרו אלייך לקביעת התור?",
        f"I can't book {FIVE}. Want me to book it later?",
        f"I cannot book {FIVE}. Want me to book it later?",
        f"Booking failed for {FIVE}. Want me to book it later?",
        f"לבטל {FIVE}? כן או לא?",
        f"לא הצלחתי לקבוע {FIVE}. אפשר לעזור במשהו נוסף?",
        f"לא הצלחתי לקבוע {FIVE}. לקבוע מועד אחר?",
        f"השעה כבר נתפסה: {FIVE}. לקבוע במקום ב-11:00?",
        f"I couldn't book {FIVE}. Would you like to book another time?",
        f"I couldn't confirm {FIVE}. Shall I ask the salon to confirm?",
    ],
)
def test_a_reply_that_asks_something_else_or_nothing(reply: str) -> None:
    """The verifier's V3: the yes that follows is to what she asked."""
    assert not asks_to_book(reply, TEN_OCLOCK)


@pytest.mark.parametrize(
    "own", ["הצוות של דנה", "ייעוץ ושאלות", "Color change", "הודעה כהן"]
)
def test_the_bookings_own_names_are_no_other_question(own: str) -> None:
    """The security re-check's M3: such a salon could never take a booking."""
    reply = f"לקבוע ל{own}, שלישי 8.12 בשעה 10:00?"
    assert asks_to_book(reply, TEN_OCLOCK, [own])
    assert not asks_to_book(reply, TEN_OCLOCK)
    assert not asks_to_book(f"{reply} ולהשאיר הודעה לצוות?", TEN_OCLOCK, [own])


def test_a_one_letter_name_hides_no_other_question() -> None:
    assert not asks_to_book("לבטל תור ב-10:00?", TEN_OCLOCK, ["ל", ""])
