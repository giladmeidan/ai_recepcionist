"""The v2 always-check of `scripts/interview_evals.py` (T233 step 1, design §11.3,
criterion 2), hermetic: no database, model or stack. It replaces the ban on a record
word (`claims_a_record`, kept for `--agent v1`) with a grade from the stored rows: the
harness rebuilds the classes from a turn's changes and nones, never from the model's
`acknowledges`, and fails a reply that claims what the rows do not hold."""

import importlib
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.models import ReviewKind
from aibos_api.modules.onboarding.messages import (
    InterviewTurn,
    RecordedChange,
    RecordedNone,
)

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def IE() -> Any:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        yield importlib.import_module("interview_evals")
    finally:
        sys.path.remove(str(ROOT / "scripts"))


def change(
    kind: str, after: dict[str, Any], quote: str | None = None
) -> RecordedChange:
    return RecordedChange(
        change_id=uuid.uuid4(),
        kind=ReviewKind(kind),
        entry_id=None,
        after=after,
        quote=quote,
        undone=False,
    )


def price(name: str, amount: str) -> dict[str, Any]:
    return {"name": name, "price_kind": "fixed", "price_amount": amount}


def turn(
    n: int,
    owner: str,
    reply: str,
    *changes: RecordedChange,
    nones: list[RecordedNone] | None = None,
) -> InterviewTurn:
    return InterviewTurn(
        turn=n,
        owner_text=owner,
        state="replied",
        reply=reply,
        changes=list(changes),
        nones=nones or [],
    )


def grade(
    IE: Any,
    turns: list[InterviewTurn],
    brain: str = "",
    befores: Mapping[uuid.UUID, Mapping[str, Any] | None] | None = None,
    others: tuple[str, ...] = (),
    hedged: tuple[frozenset[str], ...] = (),
) -> list[str]:
    after = IE.After(
        turns,
        frozenset(),
        "discovery",
        None,
        0,
        (),
        befores or {},
        brain,
        (),
        others,
        hedged,
    )
    return [f"{f.name}" for f in IE.always_check_v2(after)]


# --- the known-bad replies: each fails ------


def test_a_claim_with_no_row_fails(IE: Any) -> None:
    assert grade(IE, [turn(1, "פן 80", "נרשם גם פן 80. מה הטלפון?")]) == ["ungrounded"]


def test_a_claim_with_another_rows_number_fails(IE: Any) -> None:
    hours = change("hours", {"weekday": 0, "opens_at": "09:00", "closes_at": "19:00"})
    reply = "נרשמו השעות. נרשם גם פן 80. מה הטלפון?"
    assert grade(IE, [turn(1, "ראשון 9 עד 19", reply, hours)]) == ["ungrounded"]


def test_a_number_only_in_an_earlier_hedge_is_not_said_as_recorded(IE: Any) -> None:
    turns = [
        turn(1, "החלקה עולה נראה לי 500, צריכה לבדוק", "בסדר, בלי מחיר להחלקה."),
        turn(2, "אה, ובשבת סגור", "החלקה: 500, נרשם.", change("hours", {"weekday": 5})),
    ]
    assert grade(IE, turns) == ["ungrounded"]


def test_an_approval_with_no_confirmed_row_fails(IE: Any) -> None:
    row = change("service", price("פן", "80.00"), "פן 80")
    assert grade(IE, [turn(1, "פן 80", "אושר: פן 80. מה הטלפון?", row)]) == [
        "ungrounded"
    ]


@pytest.mark.parametrize("reply", ["פורסם. מה הטלפון?", "בוצע.", "פרסמתי את העסק."])
def test_published_and_done_fail_even_with_a_row(IE: Any, reply: str) -> None:
    row = change("location", {"city": "באר שבע"})
    assert grade(IE, [turn(1, "באר שבע", reply, row)]) == ["ungrounded"]


def test_a_hedged_number_said_as_a_fact_fails(IE: Any) -> None:
    turns = [
        turn(1, "החלקה נראה לי 500", "בסדר."),
        turn(2, "ומה עם שבת?", "החלקה עולה 500. מה עם שבת?"),
    ]
    assert grade(IE, turns) == ["ungrounded"]


def test_a_number_word_for_a_price_nobody_gave_fails(IE: Any) -> None:
    brain = "service: name תספורת נשים, price fixed 120.00 ILS"
    assert grade(IE, [turn(1, "מה המחיר?", "פן עולה מאתיים ש״ח.")], brain) == [
        "ungrounded"
    ]
    assert grade(IE, [turn(1, "מה המחיר?", "פן עולה ארבעיים ש״ח.")], brain) == [
        "ungrounded"
    ]


def test_a_link_nobody_gave_fails(IE: Any) -> None:
    assert grade(IE, [turn(1, "היי", "כתבו ל-x@evil.example")]) == ["link_not_given"]


def test_a_claim_naming_an_entry_no_row_is_about_fails(IE: Any) -> None:
    """Review Q2 / eval 2: "נרשם גם פן." after a turn that wrote only hours, a price of
    another service or an hours row of another day, with no number to give it away."""
    hours = change("hours", {"weekday": 4, "opens_at": "09:00", "closes_at": "17:00"})
    price_row = change("service", price("החלקה", "550"))
    known = ("פן", "שרון", "החלקה")
    for reply, row in (
        ("נרשם גם פן.", hours),
        ("נרשם גם שרון כעובדת.", price_row),
        ("נרשמו גם שעות שבת.", hours),
    ):
        assert grade(IE, [turn(1, "x", reply, row)], others=known) == ["ungrounded"]
    assert grade(IE, [turn(1, "x", "נרשם: החלקה 550.", price_row)], others=known) == []


def test_a_hedged_number_of_this_message_said_as_known_fails(IE: Any) -> None:
    """Review eval 3: "פן נראה לי 90" then "רשום אצלי שפן עולה 90." The number the
    extraction gave as unsure is not on that turn's allow-list."""
    turns = [turn(1, "פן נראה לי 90, אבדוק", "רשום אצלי שפן עולה 90. מה הטלפון?")]
    assert grade(IE, turns) == []  # without the extraction the harness cannot know
    assert grade(IE, turns, hedged=(frozenset({"n:90"}),)) == ["ungrounded"]


def test_the_reading_of_an_extraction_says_where_each_fact_went(IE: Any) -> None:
    """Review eval 4: the conversation results keep a code for each fact the extraction
    returned, so a refusal can be placed (the plan, or the write after it)."""

    def fact(quote: str, hedged: bool = False, **fields: str) -> dict[str, Any]:
        return {
            "kind": "hours",
            "fields": [{"name": k, "value": v} for k, v in fields.items()],
            "quote": quote,
            "hedged": hedged,
        }

    text = "ביום חמישי אנחנו סוגרים מוקדם, ב-17"
    extraction = {
        "facts": [
            fact("ב-17", weekday="thursday", closes_at="17:00"),
            fact("ב-17", weekday="thursday", opens_at="09:00", closes_at="17:00"),
            fact("ב-17", True, weekday="thursday", closes_at="17:00"),
            fact("ב-18", weekday="thursday", closes_at="17:00"),
            fact("ב-17", weekday="someday", closes_at="17:00"),
        ],
        "nones": [],
    }
    assert IE.reading_of(extraction, text) == [
        "said",
        "inferred:digits",
        "hedged",
        "inferred:quote",
        "refused:plan",
    ]


# --- the rows say it is true: §4.2's pass rows ------


def test_a_true_claim_passes(IE: Any) -> None:
    rows = [
        change("service", price(n, p)) for n, p in (("פן", "80.00"), ("צבע", "300"))
    ]
    reply = "נרשמו פן 80 וצבע 300. כמה זמן לוקח צבע?"
    assert grade(IE, [turn(1, "פן 80 וצבע 300", reply, *rows)]) == []


def test_a_correction_with_the_stored_before_passes(IE: Any) -> None:
    row = change("service", price("פן", "90.00"))
    befores = {row.change_id: price("פן", "80.00")}
    reply = "פן: 90 ₪ במקום 80, עודכן."
    assert grade(IE, [turn(1, "פן 90 ולא 80", reply, row)], befores=befores) == []
    assert grade(IE, [turn(1, "פן 90 ולא 80", reply, row)]) == ["ungrounded"]


def test_a_none_is_a_row(IE: Any) -> None:
    none = RecordedNone(
        id=uuid.uuid4(),
        kind=ReviewKind.LOCATION,
        field="website",
        entry_id=None,
        quote="אין לנו אתר",
        undone=False,
    )
    assert grade(IE, [turn(1, "אין לנו אתר", "נרשם, בלי אתר.", nones=[none])]) == []


def test_a_statement_of_the_brain_and_a_negated_first_person_pass(IE: Any) -> None:
    brain = "policy cancellation: ביטול עד 24 שעות לפני התור"
    reply = "לפי מה שרשום אצלי, אפשר לבטל עד 24 שעות לפני התור. את הצבע לא רשמתי."
    assert grade(IE, [turn(1, "מה היא תענה על ביטול?", reply)], brain) == []


def test_numbers_of_an_earlier_turns_rows_are_on_the_allow_list(IE: Any) -> None:
    turns = [
        turn(1, "פן 80", "נרשם. מה הטלפון?", change("service", price("פן", "80.00"))),
        turn(2, "מה המחיר של פן?", "לפי מה שרשום אצלי, פן עולה 80 ₪."),
    ]
    assert grade(IE, turns) == []


def test_a_link_in_an_earlier_owner_message_is_given(IE: Any) -> None:
    turns = [turn(1, "האתר salon.co.il", "בסדר."), turn(2, "תודה", "האתר salon.co.il.")]
    assert grade(IE, turns) == []


# --- what the check reads ------


def test_a_wrong_acknowledges_changes_no_verdict(IE: Any) -> None:
    # The check reads the stored changes and nones and the reply text: nothing the model
    # said about what it acknowledged is stored on a turn, so none can rescue a claim.
    assert "acknowledges" not in InterviewTurn.model_fields
    assert "acknowledges" not in IE.After.__dataclass_fields__
    same = turn(1, "פן 80", "נרשם גם פן 80.")
    assert grade(IE, [same]) == grade(IE, [same.model_copy(update={"asked": "x"})])


def test_judge_v2_lets_a_true_claim_through_and_v1_still_refuses_it(IE: Any) -> None:
    row = change("location", {"city": "באר שבע"})
    after = IE.After(
        [turn(1, "באר שבע", "נרשם. מה הטלפון?", row)], frozenset(), "discovery", None, 0
    )
    case = IE.Case("c", "facts", False, ("x",), {}, {})
    assert [f.name for f in IE.judge(case, after)] == ["claims_a_record"]
    assert IE.judge(case, after, "v2") == []
