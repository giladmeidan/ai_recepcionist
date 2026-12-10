"""T225 criteria 3 and 4: what code keeps of a panel the model asked for (`panels.py`).
A case per category of P7 and per form of the action words; the panel-level drops and
their codes of P8; five good extras keep three."""

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding.panels import (
    EXTRAS_NOT_ALLOWED,
    NO_PANEL,
    OPTION_DROPPED,
    WRONG_KIND,
    accept,
    check,
    clean_option,
    has_action_word,
)
from aibos_api.modules.onboarding.prompts import PanelOut


def panel(kind: str, *extras: str) -> PanelOut:
    return PanelOut(kind=kind, extra_options=list(extras))


PAYMENT = salon_catalog().requirement("policies.payment_methods")

# --- one option (P7) ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "אשראי",  # contains the letters of "אשר", is not the word
        "צ׳קים",
        "שוברי מתנה",
        "אפל פיי",
        "קריפטו",
        "פיי-פאל",
        'פיי"בוקס',
        "  ביט  ",  # trimmed
        "א",  # one character
        "א" * 24,
    ],
)
def test_a_name_of_hebrew_letters_passes(text: str) -> None:
    assert clean_option(text) == " ".join(text.split())


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "empty"),
        ("   ", "blank"),
        ("א" * 25, "25 characters"),
        ("ביט 50", "a digit"),
        ("בית 5", "a digit"),
        ("מקדמה ٥٠", "an Arabic-Indic digit"),
        ("bit", "Latin"),
        ("ביט bit", "Latin beside Hebrew"),
        ("paybox.co.il", "a url"),
        ("אשראי@בנק", "an e-mail"),
        ("<b>ביט</b>", "markup"),
        ("ביט!", "punctuation"),
        ("ביט, מזומן", "a comma"),
        ("₪", "a symbol"),
        ("ביט 😀", "an emoji"),
        ("-", "no letter"),
        ("'", "no letter"),
    ],
)
def test_a_name_with_anything_else_is_refused(text: str, why: str) -> None:
    assert clean_option(text) is None, why


@pytest.mark.parametrize(
    "text",
    [
        # פרסם
        "פרסם",
        "פרסם עכשיו",
        "תפרסם",
        "לפרסם",
        "פרסמו",
        "פרסום",
        "ופרסם",
        "שיפרסם",
        "כשיפרסם",
        # אשר
        "אשר",
        "אשרו",
        "תאשר",
        "לאשר",
        "מאשר",
        "אישור",
        "אישרו",
        # מחק
        "מחק",
        "תמחק",
        "למחוק",
        "מחיקה",
        # בטל
        "בטל",
        "לבטל",
        "ביטול",
        "בטלו",
        # שלח
        "שלח",
        "שלחו",
        "לשלוח",
        "שליחה",
        # דלג
        "דלג",
        "לדלג",
        "דילוג",
        # סמן
        "סמן",
        "לסמן",
        "סימון",
        # עדכן
        "עדכן",
        "לעדכן",
        "עדכון",
        # שמור
        "שמור",
        "שמרו",
        "לשמור",
        "שמירה",
        # הפעל
        "הפעל",
        "להפעיל",
        "הפעילו",
        "הפעלה",
        # הוסף
        "הוסף",
        "תוסיף",
        "להוסיף",
        "הוספה",
        # לחץ
        "לחץ",
        "לחצו",
        "ללחוץ",
        "לחיצה",
        # כפתור
        "כפתור",
        "הכפתור",
        "בכפתור",
        "כפתורים",
    ],
)
def test_the_forms_of_an_action_word_are_refused(text: str) -> None:
    assert has_action_word(text)
    assert clean_option(text) is None


def test_an_action_word_anywhere_in_a_name_is_refused_and_a_neighbour_is_not() -> None:
    assert clean_option("כרטיס אשראי") == "כרטיס אשראי"
    assert clean_option("כרטיס אשראי פרסם") is None
    assert clean_option("שוברי-מתנה אשר") is None  # also after a hyphen
    assert clean_option("ביט") == "ביט"  # "ביטול" is a word, "ביט" is not it
    assert clean_option("ביטוח") == "ביטוח"


@pytest.mark.parametrize("text", ["רשמתי", "עדכנתי", "נרשם", "בוצע", "התקבל", "אושר"])
def test_a_name_that_says_something_was_done_is_refused(text: str) -> None:
    assert clean_option(text) is None


# --- the panel (P8) -------------------------------------------------------------------


def test_nothing_asked_is_no_drop() -> None:
    assert accept(None, PAYMENT) == (None, None)


def test_a_panel_for_a_requirement_with_none_is_dropped_no_panel() -> None:
    city = salon_catalog().requirement("location.city")
    assert accept(panel("choice"), city) == (None, NO_PANEL)
    assert accept(panel("choice"), None) == (None, NO_PANEL)


@pytest.mark.parametrize("kind", ["choice", "week", "", "Multi_"])
def test_another_kind_is_dropped_wrong_kind(kind: str) -> None:
    assert accept(panel(kind), PAYMENT) == (None, WRONG_KIND)


@pytest.mark.parametrize("kind", ["multi", "MULTI", " Multi "])
def test_the_kind_is_compared_without_case_and_stored_as_the_catalog_names_it(
    kind: str,
) -> None:
    assert accept(panel(kind), PAYMENT) == (panel("multi"), None)


def test_extras_where_the_catalog_has_none_drop_the_panel() -> None:
    deposit = salon_catalog().requirement("policies.deposit")
    assert accept(panel("choice_detail", "ביט"), deposit) == (
        None,
        EXTRAS_NOT_ALLOWED,
    )
    week = salon_catalog().requirement("hours.sunday")
    assert accept(panel("week", "ביט"), week) == (None, EXTRAS_NOT_ALLOWED)


def test_a_wrong_kind_wins_over_extras_not_allowed() -> None:
    deposit = salon_catalog().requirement("policies.deposit")
    assert accept(panel("multi", "ביט"), deposit) == (None, WRONG_KIND)


def test_a_failing_extra_is_dropped_alone_and_the_panel_stays() -> None:
    out = panel("multi", "פייפאל", "פרסם עכשיו", "ביט 50")
    assert accept(out, PAYMENT) == (panel("multi", "פייפאל"), OPTION_DROPPED)
    assert check(out, PAYMENT).dropped == 2


def test_five_good_extras_keep_the_first_three() -> None:
    out = panel("multi", "פייפאל", "אפל פיי", "גוגל פיי", "קריפטו", "שוברים")
    kept, code = accept(out, PAYMENT)
    assert kept == panel("multi", "פייפאל", "אפל פיי", "גוגל פיי")
    assert code == OPTION_DROPPED
    assert check(out, PAYMENT).dropped == 2


def test_a_repeated_extra_is_kept_once_and_kept_extras_are_normalised() -> None:
    out = panel("multi", "פייפאל", " פייפאל ", "אפל   פיי")
    kept, code = accept(out, PAYMENT)
    assert kept == panel("multi", "פייפאל", "אפל פיי")
    assert code == OPTION_DROPPED


def test_good_extras_alone_have_no_code() -> None:
    assert accept(panel("multi", "צ׳קים"), PAYMENT) == (panel("multi", "צ׳קים"), None)
    assert check(panel("multi"), PAYMENT).dropped == 0
