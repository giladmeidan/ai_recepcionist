"""Words that say an appointment was or is being made (T313, the owner's yes
2026-12-19).

`booking_words.booking_claim` reads a reply's text: a `past` claim says it is done, a
`future` one is the ambiguous "נקבע לכם תור" ("we will set"), and a true statement is
none: a denial, a question that asks, a price, a message or details written down, a
read-back with no verb. The patterns are the app's own: the eval checker in `scripts/`
is the independent judge of this guard and shares none of them.
"""

import json
from pathlib import Path

import pytest
from aibos_api.modules.receptionist.booking_words import (
    booking_claim,
    may_become_claim,
)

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
]
FUTURE = [
    "בשמחה נקבע לכם תור",
    "ואז נקבע את התור",
    "נקבע תור: תספורת אישה ביום שלישי ב-10:00, לאשר?",
    "נקבע לך תור ל-10:00?",
    "את התור נקבע למספר שממנו אתם כותבים",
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
    assert len(replies) > 50
    held = [
        (n, t) for n, outcome, t in replies if outcome != "booked" and booking_claim(t)
    ]
    assert held == []
