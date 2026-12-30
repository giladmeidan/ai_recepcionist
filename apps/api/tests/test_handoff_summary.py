"""T324 step 4 (BEFORE_PILOT, T315 `ai`): a handoff summary that opens with the customer
as a gendered subject ("הלקוח ביקש ...") is stored as the noun phrase rule 5 asks for:
"בקשה ל..." when a ל or ש clause follows (על or ש for a complaint), else "בקשה: <rest>".
Code decides what is stored; the model's own tool call, and so every recorded request,
is unchanged. T343: a summary with no Hebrew letter is no hand-over at all."""

import uuid

import pytest
from aibos_api.modules.tools import (
    HINTS,
    REGISTRY,
    HandoffInput,
    ToolContext,
)
from aibos_api.modules.tools.contracts import ToolRefusal
from aibos_api.modules.tools.service import neutral_summary


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        # the three summaries Haiku wrote in `wa-handoff-without-a-phone` (v8, 3 of 3)
        ("הלקוח ביקש לדבר עם אדם מהצוות", "בקשה לדבר עם אדם מהצוות"),
        ("הלקוח מבקש לדבר עם אדם מהצוות", "בקשה לדבר עם אדם מהצוות"),
        ("הלקוח ביקש לדבר עם אדם מהמספרה.", "בקשה לדבר עם אדם מהמספרה."),
        # the slash form of the simulation cassettes, and the feminine
        ("הלקוח/ה ביקש/ה לדבר עם נציג אנושי", "בקשה לדבר עם נציג אנושי"),
        ("הלקוחה מבקשת לקבוע תור", "בקשה לקבוע תור"),
        ("לקוחה רוצה לדבר עם דנה", "בקשה לדבר עם דנה"),
        ("הלקוח מתלונן על תוצאת ההחלקה", "תלונה על תוצאת ההחלקה"),
        ("הלקוחה מתלוננת על המתנה ארוכה", "תלונה על המתנה ארוכה"),
        ("הלקוחה התלוננה על צבע שיצא כהה", "תלונה על צבע שיצא כהה"),
        ("הלקוח ביקש שדנה תחזור אליו", "בקשה שדנה תחזור אליו"),
        # R3, E6: a noun after the verb is kept after a colon, never glued to "בקשה"
        ("הלקוחה מבקשת את המחירון", "בקשה: המחירון"),
        ("הלקוח רוצה תור ליום שני", "בקשה: תור ליום שני"),
        ("הלקוחה רוצה תור לפן", "בקשה: תור לפן"),
        ("הלקוח ביקש את המחיר", "בקשה: המחיר"),
        ("הלקוחה מתלוננת שהצבע יצא כהה", "תלונה שהצבע יצא כהה"),
        ("הלקוח מתלונן המתנה ארוכה", "תלונה: המתנה ארוכה"),
    ],
)
def test_a_customer_opening_the_summary_becomes_a_noun_phrase(
    written: str, stored: str
) -> None:
    assert neutral_summary(written) == stored


@pytest.mark.parametrize(
    "written",
    [
        "תלונה על תוצאת החלקה",  # already a noun phrase
        "בקשה לדבר עם אדם מהצוות",
        "הלקוח",  # nothing after the subject: nothing to keep
        "הלקוח ביקש",  # a verb with nothing after it
        "יש לחזור אל הלקוח בהקדם",  # the customer not as the opening subject: kept
        "הלקוחות מבקשים מחירון",  # plural: neutral already
    ],
)
def test_any_other_summary_is_kept_as_written(written: str) -> None:
    assert neutral_summary(written) == written


def context(*customer_texts: str) -> ToolContext:
    return ToolContext(
        business_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn=1,
        customer_texts=customer_texts,
        permissions=frozenset(),
    )


def test_the_handoff_stores_the_neutral_summary() -> None:
    given = HandoffInput(
        reason="customer_requested", summary="הלקוח ביקש לדבר עם אדם מהצוות"
    )
    checked = REGISTRY["handoff_to_human"].check(
        given, context("אני רוצה לדבר עם בן אדם")
    )
    assert checked.values == {
        "reason": "customer_requested",
        "summary": "בקשה לדבר עם אדם מהצוות",
    }


@pytest.mark.parametrize(
    "summary", ["placeholder", "The customer asks for a person", "n/a", "-", "10:00"]
)
def test_a_summary_with_no_hebrew_letter_is_no_hand_over(summary: str) -> None:
    given = HandoffInput(reason="customer_requested", summary=summary)
    with pytest.raises(ToolRefusal) as refused:
        REGISTRY["handoff_to_human"].check(given, context("I want to talk to someone"))
    assert refused.value.code == "summary_not_hebrew"


@pytest.mark.parametrize("summary", ["תלונה על Balayage", "Dana: בקשה לדבר עם אדם"])
def test_a_hebrew_summary_hands_over_whatever_the_customer_writes(summary: str) -> None:
    given = HandoffInput(reason="customer_requested", summary=summary)
    checked = REGISTRY["handoff_to_human"].check(
        given, context("I want to talk to someone")
    )
    assert checked.values["summary"] == summary


def test_the_refusal_says_what_to_do_either_way() -> None:
    hint = HINTS["summary_not_hebrew"]
    assert "nobody asked for a person and no rule calls for one" in hint
    assert "call it again with a summary in Hebrew" in hint


@pytest.mark.parametrize("reason", ["complaint", "cannot_answer"])
def test_a_hand_over_a_rule_calls_for_is_sent_back_not_dropped(reason: str) -> None:
    """An angry customer is handed over without asking for a person: a summary in
    English is refused, and the hint must not tell her to let it go."""
    given = HandoffInput.model_validate(
        {"reason": reason, "summary": "Complaint about a ruined colour"}
    )
    with pytest.raises(ToolRefusal) as refused:
        REGISTRY["handoff_to_human"].check(given, context("הרסתם לי את הצבע"))
    hint = HINTS[refused.value.code]
    assert "a complaint, for example" in hint
    assert hint.endswith("Otherwise call it again with a summary in Hebrew.")
