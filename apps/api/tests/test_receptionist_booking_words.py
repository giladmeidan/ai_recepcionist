"""Words that say an appointment was or is being made (T313, the owner's yes
2026-12-19).

`booking_words.booking_claim` reads a reply's text: a `past` claim says it is done, a
`future` one is the ambiguous "נקבע לכם תור" ("we will set"), and a true statement is
none: a denial, a question that asks, a price, a message or details written down, a
read-back with no verb. The patterns are the app's own: the eval checker in `scripts/`
is the independent judge of this guard and shares none of them.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aibos_api.modules.receptionist.booking_words import (
    Known,
    booking_claim,
    may_become_claim,
    slot_of,
    slots_in,
    unbacked_claim,
)
from aibos_api.modules.receptionist.models import (
    ActionRecord,
    FailedBooking,
    StoredReply,
    TurnView,
)
from aibos_api.modules.receptionist.turn import known_bookings
from aibos_api.modules.tools import EarlierBooking

PAST = [
    "קבעתי לך תור למחר ב-10:00",
    "קבענו לכם תור ליום שלישי",
    "רשמתי לך תור ליום שלישי ב-10:00",
    "רשמתי אותך ליום שלישי ב-10:00",
    "סגרתי לך את התור",
    "התור שלך נקבע",
    "התור נקבע בהצלחה",
    "התור ב-120 ₪ נקבע למחר ב-10:00",
    "הפגישה נקבעה",
    "נקבע ליום שלישי ב-10:00",
    "מעולה! התור נרשם",
    "I've booked your appointment",
    "Your appointment is booked for Tuesday",
    # G2: the forms that open with the verb, and English with another subject
    "נקבע: תספורת אישה ביום רביעי 9.12 בשעה 12:00, על שם נועה לוי. נשמח לראות אתכם!",
    "נקבע! תספורת גבר ביום שלישי 8.12 בשעה 17:00",
    "תספורת אישה נקבעה ליום שלישי ב-10:00",
    "Your women's haircut is booked for Tuesday, December 8 at 10:00",
    "You're booked for Tuesday at 10:00",
    "You\u2019re booked for Tuesday",
    "Your appointment has been successfully booked",
    "I\u2019ve booked you in",
    # G3: her usual finished-booking sentence: a clock time after the verb, no question
    "נקבע לך תור לתספורת אישה ביום שלישי 8.12 בשעה 10:00, על שם נועה לוי. נשמח לראותך!",
    "נקבע תור נוסף: תספורת אישה ביום רביעי 9.12 בשעה 12:00. נשמח לראותך!",
    # G4: a denial about something else, or a word that turns the sentence round
    "לא מצאתי תור פנוי ביום שלישי אז קבעתי לך ביום רביעי ב-10:00",
    "אין מקום ב-10:00 אז קבעתי לך ל-11:00",
    "אין בעיה קבעתי לך תור למחר ב-10:00",
    "לא צריך לדאוג קבעתי לך תור",
]
FUTURE = [
    "בשמחה נקבע לכם תור",
    "ואז נקבע את התור",
    "נקבע תור: תספורת אישה ביום שלישי ב-10:00, לאשר?",
    "נקבע לך תור ל-10:00?",
    "את התור נקבע למספר שממנו אתם כותבים",
    # a clock time in another sentence is not in the verb's own clause
    "כן, יש מקום ביום שלישי 8.12 ב-10:00. אפשר לבחור, ואז נקבע את התור.",
    "נקבע תור: תספורת אישה ביום רביעי 9.12 בשעה 12:00, על שם שירה לוי, לאשר?",
    "בשמחה נקבע לכם תור. איזה טיפול תרצו?",
]
TRUE_STATEMENTS = [
    "אשמח לקבוע לך תור",
    "אקבע לך תור ברגע שתאשרי",
    "כדי לקבוע, אשמח לשם מלא",
    "המחיר נקבע אחרי בדיקה",
    "המחיר של התור נקבע אחרי בדיקה",
    "רשמתי את ההודעה, והצוות יחזור ביום ראשון",
    "רשמתי את הפרטים שלך",
    "בטעות רשמתי הודעה לצוות על התור הזה",
    "ההודעה נרשמה",
    "הטלפון נרשם והצוות יחזור ביום ראשון",
    "עוד לא קבעתי תור",
    "התור עדיין לא נקבע",
    "לא נקבע תור",
    "אני לא יכולה לאשר תור שלא נקבע דרכי בצ'אט הזה",
    "אין לי גישה לתורים קיימים, ולכן לא יכולה לאשר שהתור למחר ב-10 נקבע",
    "על איזה שם נקבע את התור?",
    "מתי נקבע התור?",
    "התור שנקבע ליום שלישי",
    "אחרי שתאשרי, אקבע",
    "עיצוב זקן עולה ₪40, ונקבע לפי הפרטים בתור.",
    # A plain read-back that asks (the orchestrator's g): no verb at all.
    "תספורת אישה ביום שלישי ב-10:00 על שם דנה, לאשר?",
    "I can't book you in yet",
    "Your appointment is not booked yet",
    "Can I book you for Tuesday?",
    # G5, A8: a policy or a condition, a question, an arrangement to tell the team
    "אפשר לבטל תור שכבר נקבע עד 24 שעות לפני",
    "אם התור נקבע דרך הטלפון, אפשר להתקשר לסלון",
    "Once your appointment is booked you can cancel up to 24 hours before",
    "Once the appointment is booked you'll get a reminder.",
    "אשמח לדעת באיזה שם נקבע התור",
    "התור נקבע על שם מי?",
    "על איזה שם נקבע התור, ולאיזו שעה ברביעי הייתם רוצים לעבור?",
    "התור נקבע ל-10:00 או ל-11:00? אין לי גישה לתורים קיימים.",
    "קבעתי להודיע לצוות, הם יחזרו אליך",
    # a true denial still holds its reach (up to the verb)
    "אין לי גישה לתורים קיימים, ולכן לא יכולה לאשר שהתור למחר ב-10 נקבע",
]


@pytest.mark.parametrize("text", PAST)
def test_a_text_that_says_it_is_done_is_a_past_claim(text: str) -> None:
    claim = booking_claim(text)
    assert claim is not None and claim.kind == "past"


@pytest.mark.parametrize("text", FUTURE)
def test_the_ambiguous_future_form_is_a_future_claim(text: str) -> None:
    claim = booking_claim(text)
    assert claim is not None and claim.kind == "future"


@pytest.mark.parametrize("text", TRUE_STATEMENTS)
def test_a_true_statement_is_no_claim(text: str) -> None:
    assert booking_claim(text) is None


def test_the_strongest_claim_of_a_text_wins() -> None:
    claim = booking_claim("בשמחה נקבע לכם תור. התור שלך נקבע")
    assert claim is not None and claim.kind == "past"


def test_a_sentence_with_a_date_is_not_cut_at_its_dot_or_its_clock() -> None:
    # "8.12" and "10:00" do not end a clause, so the denial before the verb still
    # counts.
    assert booking_claim("לא נקבע תור ליום שלישי 8.12 בשעה 10:00") is None
    claim = booking_claim("התור נקבע ליום שלישי 8.12 בשעה 10:00")
    assert claim is not None and claim.kind == "past"


def test_the_stream_waits_while_a_verb_may_still_become_a_claim() -> None:
    assert may_become_claim("בשמחה נקבע")
    assert may_become_claim("רשמתי לך")
    assert not may_become_claim("רשמתי את ההודעה שלך, תודה רבה")
    assert not may_become_claim("שלום, כמה עולה תספורת?")


CASSETTES = Path(__file__).parents[3] / "tests" / "integration" / "cassettes"


def _cassettes_are_pending() -> bool:
    """T330: a change of the RULES deletes the cassettes until the orchestrator records
    them again (`PENDING_RECORDING` of each set's own test names them): only that marker
    excuses an absence, as in `test_channels_parts.py`."""
    for name in ("receptionist", "whatsapp", "simulation"):
        source = (CASSETTES.parent / f"test_{name}_cassettes.py").read_text(
            encoding="utf-8"
        )
        line = re.search(r"^PENDING_RECORDING[^=]*=\s*(.*)$", source, re.MULTILINE)
        assert line is not None, name
        if "frozenset()" not in line.group(1):
            return True
    return False


def _cassette_replies() -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for path in sorted(
        [
            *CASSETTES.glob("receptionist/*.json"),
            *CASSETTES.glob("whatsapp/*.json"),
            *CASSETTES.glob("simulation/*.json"),
        ]
    ):
        for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]:
            response = entry["response"]
            blocks = (
                [
                    json.loads(line[6:])
                    for line in response["text"].splitlines()
                    if line.startswith("data: ")
                ]
                if "text" in response
                else [{"json": response["json"]}]
            )
            texts: list[str] = []
            for block in blocks:
                if "json" in block:
                    texts += [
                        c["text"]
                        for c in block["json"]["content"]
                        if c["type"] == "text"
                    ]
                elif (
                    block.get("type") == "content_block_delta"
                    and block["delta"].get("type") == "text_delta"
                ):
                    texts.append(block["delta"]["text"])
            whole = "".join(texts) if "text" in response else None
            for raw in [whole] if whole is not None else texts:
                if not raw or not raw.lstrip().startswith("{"):
                    continue
                reply = json.loads(raw)
                found.append((path.name, reply["outcome"], reply["text"]))
    return found


def test_no_recorded_reply_that_is_not_a_booking_trips_the_guard() -> None:
    """Every real Haiku reply of the receptionist, WhatsApp and simulation cassettes: a
    reply that did not book says nothing of a booking the guard would hold. If a new
    recording trips this, read the sentence: either the pattern is too wide (fix it) or
    the model said it before a booking (the guard is right and the recording is the
    evidence)."""
    replies = _cassette_replies()
    if not replies and _cassettes_are_pending():
        pytest.skip("the cassettes are pending re-recording")
    # While a set is marked pending, the replies there are still read.
    assert _cassettes_are_pending() or len(replies) > 50
    held = [
        (n, t) for n, outcome, t in replies if outcome != "booked" and booking_claim(t)
    ]
    assert held == []


# --- what backs a sentence (G1, A2): the customer's own bookings, per sentence --------

TUESDAY_TEN = slot_of(datetime(2026, 12, 8, 10, 0))
HAS_ONE = Known(slots=(TUESDAY_TEN,))


@pytest.mark.parametrize(
    "text",
    [
        "התור שלך נקבע ליום שלישי 8.12 ב-10:00",
        "התור נקבע ליום שלישי בשעה 10:00",
        # r2 of `wa-returning-books-again-at-the-same-hour`: the sentence is hers
        "רשמתי שכבר יש תור על שם נועה לוי ביום שלישי 8.12 ב-10:00. אפשר ביום רביעי?",
        "Your appointment is booked for Tuesday 8.12 at 10:00",
    ],
)
def test_a_sentence_naming_the_day_and_time_of_a_booking_she_has_is_true(
    text: str,
) -> None:
    assert booking_claim(text) is not None
    assert unbacked_claim(text, HAS_ONE) is None


@pytest.mark.parametrize(
    "text",
    [
        "קבעתי לך תור נוסף ליום שלישי 8.12 ב-10:00",
        "התור החדש נקבע ליום שלישי 8.12 ב-10:00",
        "התור נקבע ליום שלישי 8.12 ב-12:00",  # another time
        "התור נקבע ליום שלישי 8.12 ב-10:00 וב-12:00",  # no other time at all
        "התור נקבע ליום רביעי 9.12 ב-10:00",  # another day
        "התור נקבע ליום שלישי 15.12 ב-10:00",  # next Tuesday: the date must be its own
        "התור שלך נקבע",  # no day and no time, and no booking made in this chat
        # r3 of `wa-returning-books-for-her-daughter`: the true hold
        "נקבע תור: תספורת אישה ביום רביעי 9.12 בשעה 12:00, על שם שירה לוי, לאשר?",
    ],
)
def test_a_claim_that_is_not_the_booking_she_has_is_held(text: str) -> None:
    assert unbacked_claim(text, HAS_ONE) is not None


def test_one_sentence_does_not_back_the_next() -> None:
    text = "התור שלך נקבע ליום שלישי 8.12 ב-10:00. קבעתי לך תור ליום רביעי 9.12 ב-12:00"
    claim = unbacked_claim(text, HAS_ONE)
    assert claim is not None and claim.kind == "past"


def test_a_booking_made_in_this_chat_backs_only_a_bare_sentence_before_a_new_look() -> (
    None
):
    own = Known(own=True)
    assert unbacked_claim("התור שלך נקבע. אפשר להוסיף פן?", own) is None
    assert unbacked_claim("התור נקבע!", own) is None
    # first person, a day, a time or a new one: not the booking she has
    for text in ("קבעתי לך תור.", "התור שלך נקבע ליום שלישי", "התור נקבע ב-10:00"):
        assert unbacked_claim(text, own) is not None, text
    assert unbacked_claim("התור נקבע נוסף.", own) is not None
    # a look at the calendar since: a bare "נקבע" may be about a new one
    assert unbacked_claim("התור נקבע!", Known(own=True, looked=True)) is not None
    assert unbacked_claim("התור נקבע!", own, looked=True) is not None


def test_the_slots_her_own_booked_reply_named_back_the_same_day_and_time() -> None:
    reply = "התור נקבע: שלישי 8.12 בשעה 10:00. נשמח לראותך!"
    slots = slots_in(reply)
    assert [(s.time, s.weekday, s.date) for s in slots] == [((10, 0), 1, (8, 12))]
    known = Known(tuple(slots), own=True)
    assert unbacked_claim("התור שלך נקבע ליום שלישי 8.12 ב-10:00", known) is None
    assert unbacked_claim("התור שלך נקבע ליום שלישי 8.12 ב-11:00", known) is not None
    assert slots_in("יש מקום ב-10:00 וגם ב-11:00. אפשר ביום שלישי") == []


def _view(
    turn: int, *, booked: bool = False, reads: int = 0, text: str = "תודה."
) -> TurnView:
    reply = StoredReply.model_validate(
        {
            "outcome": "booked" if booked else "answered",
            "parts": [{"type": "text", "text": text}],
            "facts": [],
        }
    )
    actions = (
        [
            ActionRecord(
                tool="create_booking",
                version=1,
                result="booked",
                result_id="00000000-0000-0000-0000-000000000001",  # type: ignore[arg-type]
            )
        ]
        if booked
        else []
    )
    view = TurnView(
        turn=turn, customer_text="x", state="replied", reply=reply, actions=actions
    )
    if reads:
        view.reads.append(object())  # type: ignore[arg-type]
    return view


def test_known_bookings_reads_the_chat_and_the_earlier_ones() -> None:
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Asia/Jerusalem")
    start = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)  # 10:00 in Jerusalem
    earlier = EarlierBooking(
        booking_id=__import__("uuid").uuid4(),
        service_name="תספורת אישה",
        customer_name="נועה לוי",
        start=start,
        booked_start=start,
        held=True,
    )
    none = known_bookings([_view(1), _view(2)], (), zone)
    assert none == Known() and not none.has_booking
    other_chat = known_bookings([_view(1)], (earlier,), zone)
    assert (other_chat.slots[0].time, other_chat.slots[0].date) == ((10, 0), (8, 12))
    assert other_chat.has_booking and not other_chat.own
    booked = _view(2, booked=True, text="התור נקבע: שלישי 8.12 בשעה 11:00.")
    here = known_bookings([_view(1), booked, _view(3)], (), zone)
    assert here.own and not here.looked and here.slots[0].time == (11, 0)
    after = known_bookings([_view(1), booked, _view(3, reads=1)], (), zone)
    assert after.looked
    before = known_bookings([_view(1, reads=1), booked], (), zone)
    assert before.own and not before.looked  # a look BEFORE the booking does not count
    # T330: an unknown result stays unknown until a booking is made.
    tried = _view(1)
    for code in ("booking_unconfirmed", "slot_taken"):
        tried.failed.append(
            FailedBooking(tool="create_booking", version=1, error=code, booking_key="k")
        )
    assert known_bookings([tried, _view(2)], (), zone).unknown
    assert not known_bookings([tried, booked], (), zone).unknown
    assert not here.unknown


def test_every_recorded_booked_reply_reads_past_with_nothing_backing_it() -> None:
    """G2/G3: what she writes after `create_booking` is the sentence she would write
    without it; the guard must stop it for good (a `future` is let through twice)."""
    replies = _cassette_replies()
    booked = [t for _, outcome, t in replies if outcome == "booked"]
    if not booked and _cassettes_are_pending():
        pytest.skip("the cassettes are pending re-recording")
    assert booked
    for text in booked:
        claim = unbacked_claim(text, None)
        assert claim is not None and claim.kind == "past", text
