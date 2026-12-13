"""The ask-word counter of the eval harness (T234 criterion 11), hermetic: no database,
model or stack."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import AskedIn, salon_catalog

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def EA() -> Any:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        yield importlib.import_module("eval_asks")
    finally:
        sys.path.remove(str(ROOT / "scripts"))


def test_an_instruction_with_no_question_mark_is_an_ask_of_its_requirement(
    EA: Any,
) -> None:
    # the reply declared `asks: none`; the text asks the prices all the same
    assert EA.asks_in("ספרו לי מה המחיר") == {"services.prices"}
    assert EA.asked_ids(None, "ספרו לי מה המחיר") == {"services.prices"}
    assert EA.asked_declared(None) == frozenset()


def test_a_statement_of_what_was_recorded_is_not_an_ask(EA: Any) -> None:
    assert EA.asks_in("נרשם: אין אתר") == frozenset()
    assert EA.asks_in("נרשם: אין אתר. מה הטלפון?") == {"location.phone"}


def test_a_statement_that_opens_with_a_lead_word_is_not_an_ask(EA: Any) -> None:
    """E6: "מה", "יש" and "תנו" lead a question, and also "מה שרשום: ...", "יש אצלי
    ...", which hold ask words and ask nothing; the same words with a "?" still ask."""
    assert EA.asks_in("מה שרשום: מחיר פן 90") == frozenset()
    assert EA.asks_in("יש אצלי מחיר לפן.") == frozenset()
    assert EA.asks_in("מה שרשום אצלי, אין אתר.") == frozenset()
    assert EA.asks_in("מה המחיר?") == {"services.prices"}
    assert EA.asks_in("מה המחיר") == {"services.prices"}
    assert EA.asks_in("מה שרשום אצלי על המחיר?") == {"services.prices"}


def test_a_question_holds_the_requirement_of_its_words_with_a_prefix(EA: Any) -> None:
    assert EA.asks_in("יש לכם אתר?") == {"location.website"}
    assert EA.asks_in("ומה כתובת המייל שלכם?") == {"location.email"}
    assert EA.asks_in("ובשישי, באיזו שעה סוגרים?") == {"hours.friday"}
    assert EA.asks_in("כמה זמן לוקחת תספורת נשים?") == {"services.durations"}


def test_a_sentence_that_is_neither_a_question_nor_a_lead_asks_nothing(
    EA: Any,
) -> None:
    assert EA.asks_in("רשמתי את המחיר של פן. תודה.") == frozenset()
    assert EA.asks_in(None) == frozenset()
    assert EA.asks_in("") == frozenset()


def test_the_declared_ask_stays_when_the_text_asks_another(EA: Any) -> None:
    assert EA.asked_ids("location.phone", "ספרו לי מה המחיר") == {
        "location.phone",
        "services.prices",
    }
    # a fallback has no text: the declared one is all there is
    assert EA.asked_ids("location.phone", None) == {"location.phone"}


def test_a_lead_after_a_connector_still_leads(EA: Any) -> None:
    assert EA.asks_in("ועכשיו ספרו לי על ביטולים") == {"policies.cancellation"}
    assert EA.asks_in("אז כמה עולה פן") == {"services.prices"}


def test_every_requirement_the_interview_asks_has_words_and_no_other_has(
    EA: Any,
) -> None:
    asked = {r.id for r in salon_catalog().requirements if r.state == AskedIn.DISCOVERY}
    assert set(EA.default_words().words) == asked
