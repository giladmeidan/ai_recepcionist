"""T225 criteria 3 and 4: what code keeps of a panel the model asked for (`panels.py`).
A case per category of P7 and per form of the action words; the panel-level drops and
their codes of P8; five good extras keep three."""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import PanelKind, Requirement, salon_catalog
from aibos_api.modules.brain.models import Brain, HoursEntry, ServiceEntry
from aibos_api.modules.onboarding.panels import (
    EXTRAS_NOT_ALLOWED,
    MALFORMED,
    NO_PANEL,
    OPTION_DROPPED,
    WRONG_KIND,
    check,
    clean_option,
    has_action_word,
)
from aibos_api.modules.onboarding.prompts import (
    WEEKDAYS,
    Asked,
    Extraction,
    MalformedPanel,
    PanelOut,
)
from aibos_api.modules.onboarding.question import LastReply, OpenQuestion, open_question
from aibos_api.modules.onboarding.said import MAX_FACTS, plan


def panel(kind: str, *extras: str) -> PanelOut:
    return PanelOut(kind=kind, extra_options=list(extras))


def accept(
    out: PanelOut | None, requirement: Requirement | None
) -> tuple[PanelOut | None, str | None]:
    """`check` as the pair the turn stores: the accepted panel and the drop code."""
    checked = check(out, requirement)
    return checked.panel, checked.code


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


# What a model (or an owner's quotes) can do to get an action word past the check
# (T225 review: reviewer major, security minor 1, QA minor): quote marks around or
# inside a word, the vav and yod spellings, the passive, the participle and the noun.
@pytest.mark.parametrize(
    "text",
    [
        "'פרסם עכשיו'",
        '"פרסם עכשיו"',
        "״אשר״",
        '"כפתור"',
        "כפתור'",
        "מחק״",
        "פר׳סם עכשיו",
        "פר'סם",
        'פר"סם',
        "פירסום",
        "פירסמו",
        "עידכון",
        "ביטל",
        "ביטלתי",
        "בוטל",
        "בוטלו",
        "מבוטל",
        "מאושר",
        "מפורסם",
        "יפורסם",
        "מעודכן",
        "מסומן",
        "כפתורי",
        "סימן",
        "דילג",
        "שילח",
        "שולח",
        "שולחים",
        "מוחק",
        "לוחץ",
        "שומר",
        "הופעל",
        "מופעל",
        "בפרסום",
        "באישור",
        "במחיקה",
        "בשליחה",
        "בלחיצה",
        "תוסיפו",
        "מוסיף",
        "ומפרסם",
        "כשתפרסמו",
        "פרסמתי",
        "מחקתי",
    ],
)
def test_an_action_word_in_quotes_in_any_spelling_or_conjugation_is_refused(
    text: str,
) -> None:
    assert has_action_word(text)
    assert clean_option(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "אשראי",
        "צ׳קים",
        "ביט",
        "פייבוקס",
        "פיי בוקס",
        "העברה בנקאית",
        "מזומן",
        "כרטיס אשראי",
        "ביטוח",
        "שוברי מתנה",
        "אפל פיי",
        "גוגל פיי",
        "פיי-פאל",
        "קריפטו",
        "ארנק דיגיטלי",
        "תו קנייה",
    ],
)
def test_the_names_of_ways_to_pay_are_not_action_words(text: str) -> None:
    assert not has_action_word(text)
    assert clean_option(text) == text


# An extra is a name, not a term (T225 review, eval-engineer E3): two words at most and
# no word of a condition, an amount or a refund.
@pytest.mark.parametrize(
    "text",
    [
        "צ׳קים רק ללקוחות קבועות",
        "צ׳קים עד חמש מאות",
        "אשראי בלי עמלה",
        "אפשר להחזיר כסף",
        "הנחה של חצי",
        "מזומן בלבד",
        "תשלום מראש",
        "אשראי בתשלומים",
        "צ׳קים רק",
        "מעל מאה",
        "ללא עמלה",
        "בחינם",
    ],
)
def test_an_option_that_states_a_condition_or_a_term_is_refused(text: str) -> None:
    assert clean_option(text) is None


def test_three_words_are_too_many_even_when_each_is_innocent() -> None:
    assert clean_option("כרטיס אשראי ישראלי") is None
    assert clean_option("כרטיס-אשראי ישראלי") is None
    assert clean_option("כרטיס אשראי") == "כרטיס אשראי"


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


@pytest.mark.parametrize("kind", ["choice-detail", "choice detail", " Choice_Detail "])
def test_a_hyphen_or_a_space_in_the_kind_is_an_underscore(kind: str) -> None:
    deposit = salon_catalog().requirement("policies.deposit")
    assert accept(panel(kind), deposit) == (panel("choice_detail"), None)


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


# A bad panel never fails the whole output (spec 5.2): its shape is judged by code, the
# question stays, the code is `malformed`.
BAD_SHAPES = {
    "extra_options missing": '{"kind": "multi"}',
    "extra_options null": '{"kind": "multi", "extra_options": null}',
    "extra_options a string": '{"kind": "multi", "extra_options": "ביט"}',
    "an extra a number": '{"kind": "multi", "extra_options": [1]}',
    "an extra nested": '{"kind": "multi", "extra_options": [["ביט"]]}',
    "kind a number": '{"kind": 3, "extra_options": []}',
    "kind null": '{"kind": null, "extra_options": []}',
    "kind missing": '{"extra_options": []}',
    "an extra key": '{"kind": "multi", "extra_options": [], "label": "x"}',
    "a string": '"multi"',
    "a number": "7",
    "a list": '["multi"]',
    "an empty object": "{}",
}


@pytest.mark.parametrize("shape", list(BAD_SHAPES.values()), ids=list(BAD_SHAPES))
def test_a_malformed_panel_keeps_the_question_and_gets_the_code_malformed(
    shape: str,
) -> None:
    asked = Asked.model_validate_json(
        '{"asks": "policies.payment_methods", "text": "איך משלמים?", "panel": '
        + shape
        + "}"
    )
    assert asked.text == "איך משלמים?"
    assert isinstance(asked.panel, MalformedPanel)
    assert accept(asked.panel, PAYMENT) == (None, MALFORMED)
    # whatever the requirement is: the shape is judged before the catalog
    assert accept(asked.panel, None) == (None, MALFORMED)


def test_a_good_or_null_panel_is_parsed_as_before() -> None:
    body = '{"asks": "none", "text": "?", "panel": %s}'
    good = Asked.model_validate_json(
        body % '{"kind": "multi", "extra_options": ["ביט"]}'
    )
    assert good.panel == panel("multi", "ביט")
    assert Asked.model_validate_json(body % "null").panel is None


def test_the_schema_sent_to_the_api_is_still_strict() -> None:
    """The leniency is in the validator, not in the grammar the API is given."""
    schema = Asked.model_json_schema()
    assert "panel" in schema["required"]
    assert schema["additionalProperties"] is False
    inner = schema["$defs"]["PanelOut"]
    assert inner["required"] == ["kind", "extra_options"]
    assert inner["additionalProperties"] is False
    assert {"$ref": "#/$defs/PanelOut"} in schema["properties"]["panel"]["anyOf"]


# --- the panel of the open question (T225 criterion 5, P3 to P5) ------------------

STAMP = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)
BUSINESS = uuid.UUID(int=1)


def entry(**fields: Any) -> dict[str, Any]:
    return {"id": uuid.uuid4(), "source": "owner", "updated_at": STAMP} | fields


def brain(**lists: Any) -> Brain:
    return Brain(business_id=BUSINESS, **lists)


def service(name: str, **fields: Any) -> ServiceEntry:
    return ServiceEntry.model_validate(entry(name=name, **fields))


def day(**fields: Any) -> HoursEntry:
    return HoursEntry.model_validate(entry(**fields))


def asking(
    requirement: str,
    stored: PanelOut | None = None,
    *,
    text: str | None = "שאלה?",
    given: Brain | None = None,
) -> OpenQuestion:
    """The open question after a reply that asked `requirement` (the model's, or with
    `text=None` a fallback), and nothing changed since."""
    found = open_question(
        LastReply(requirement, text, LATER, stored), [requirement], STAMP, given
    )
    assert found is not None
    return found


def test_a_model_question_has_the_panel_that_was_stored_for_it() -> None:
    stored = panel("multi", "פייפאל")
    view = asking("policies.payment_methods", stored).panel
    assert view is not None
    assert (view.kind, view.extra_options) == (PanelKind.MULTI, ["פייפאל"])
    assert [o.id for o in view.options] == [
        "cash",
        "credit",
        "bit",
        "paybox",
        "transfer",
    ]
    assert (view.week, view.services) == (None, None)


def test_a_model_question_with_no_stored_panel_has_none() -> None:
    """The model turned it off, or code dropped it: the catalog's does not come back."""
    assert asking("policies.payment_methods", None).panel is None
    assert asking("policies.deposit", None).panel is None


def test_a_stored_panel_of_another_kind_than_the_catalog_s_is_not_drawn() -> None:
    assert asking("policies.deposit", panel("multi")).panel is None
    assert asking("location.city", panel("multi")).panel is None


def test_a_hint_question_has_the_catalog_s_panel_with_no_extras() -> None:
    """A fallback reply (no text), a first question, a skip or a move: the catalog's."""
    fallback = asking("policies.deposit", None, text=None).panel
    assert fallback is not None
    assert (fallback.kind, fallback.extra_options) == (PanelKind.CHOICE_DETAIL, [])
    assert [(o.id, o.detail) for o in fallback.options] == [
        ("none", None),
        ("some", "shekels"),
    ]
    first = open_question(None, ["policies.pets", "policies.children"], STAMP)
    assert first is not None and first.panel is not None
    assert [o.id for o in first.panel.options] == ["yes", "no"]
    skipped = open_question(  # a skip since the reply: the first candidate, its hint
        LastReply("policies.pets", "חיות?", STAMP, panel("choice")),
        ["policies.children"],
        LATER,
    )
    assert skipped is not None and skipped.text is None
    assert skipped.panel is not None and skipped.panel.kind == PanelKind.CHOICE


def test_a_requirement_with_no_panel_and_a_chapter_with_nothing_left_have_none() -> (
    None
):
    assert asking("location.city", None, text=None).panel is None
    assert asking("faqs.any", None, text=None).panel is None
    assert open_question(LastReply(None, None, LATER), [], STAMP) is None


def test_the_week_is_filled_from_the_weekday_hours_and_dated_days_are_ignored() -> None:
    given = brain(
        hours=[
            day(weekday=0, opens_at="09:00", closes_at="19:00"),
            day(weekday=1, is_closed=True),
            day(weekday=6, opens_at="10:00", closes_at="14:00"),
            day(on_date="2026-12-25", is_closed=True),
        ]
    )
    view = asking("hours.sunday", None, text=None, given=given).panel
    assert view is not None and view.week is not None
    assert [(r.weekday, r.state) for r in view.week] == [
        (0, "open"),
        (1, "closed"),
        (2, "unset"),
        (3, "unset"),
        (4, "unset"),
        (5, "unset"),
        (6, "open"),
    ]
    assert (view.week[0].opens_at, view.week[0].closes_at) == ("09:00", "19:00")
    assert (view.week[1].opens_at, view.week[2].closes_at) == (None, None)
    # The same week whichever day of it is asked, and from a model question too.
    other = asking("hours.friday", panel("week"), given=given).panel
    assert other is not None and other.week == view.week


def test_the_week_of_an_empty_brain_is_seven_days_not_chosen() -> None:
    view = asking("hours.sunday", None, text=None, given=brain()).panel
    assert view is not None and view.week is not None
    assert [r.state for r in view.week] == ["unset"] * 7


def test_services_rows_are_the_services_lacking_the_value_six_at_most() -> None:
    priced = service(
        "תספורת", price_kind="fixed", price_amount="120", duration_minutes=45
    )
    given = brain(
        services=[priced]
        + [service(f"טיפול {i}", duration_minutes=30) for i in range(8)]
        + [service("צבע", price_kind="on_consultation")]
    )
    prices = asking("services.prices", None, text=None, given=given).panel
    assert prices is not None and prices.services is not None
    assert [r.name for r in prices.services] == [f"טיפול {i}" for i in range(6)]
    durations = asking("services.durations", None, text=None, given=given).panel
    assert durations is not None and durations.services is not None
    assert [r.name for r in durations.services] == ["צבע"]


def test_the_services_panel_of_a_first_question_is_one_empty_row() -> None:
    given = brain(services=[service("תספורת")])
    view = asking("services.any", None, text=None, given=given).panel
    assert view is not None and view.services is not None
    assert [r.name for r in view.services] == [None]


# --- criterion 9: the sentence of a tap is read back whole ---------------------------

SENTENCES = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "packages/eval-datasets/panel-sentences.json"
    ).read_text(encoding="utf-8")
)["cases"]
DAYS_HE = ("ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת")
_RUN = re.compile(
    r"^(?P<first>\S+)(?: עד (?P<last>\S+))? "
    r"(?:(?P<opens>\d\d:\d\d) עד (?P<closes>\d\d:\d\d)|(?P<closed>סגור))$"
)
_ROW = re.compile(r"^(?P<name>.+?)(?: (?P<price>\d+) ₪)?(?:,? (?P<minutes>\d+) דקות)?$")


def _fact(kind: str, quote: str, **fields: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "quote": quote,
        "hedged": False,
    }


def facts_quoted_from(case: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """What a faithful reading of the sentence gives: every fact quoted from it in its
    words, and how many entries that is. Hours: a fact per day of each run, with the
    run as the quote; services: a fact per line; the rest: one policy."""
    sentence: str = case["sentence"]
    kind: str = case["builder"]
    if kind == "week":
        out: list[dict[str, Any]] = []
        for piece in sentence.split(", "):
            run = _RUN.match(piece)
            assert run is not None, piece
            first = DAYS_HE.index(run["first"])
            last = DAYS_HE.index(run["last"]) if run["last"] else first
            for day in range(first, last + 1):
                if run["closed"]:
                    out.append(
                        _fact("hours", piece, weekday=WEEKDAYS[day], is_closed="true")
                    )
                else:
                    out.append(
                        _fact(
                            "hours",
                            piece,
                            weekday=WEEKDAYS[day],
                            opens_at=run["opens"],
                            closes_at=run["closes"],
                        )
                    )
        return out, 7
    if kind == "services":
        rows = []
        for line in sentence.split("\n"):
            row = _ROW.match(line)
            assert row is not None, line
            fields = {"name": row["name"]}
            if row["price"]:
                fields |= {"price_kind": "fixed", "price_amount": row["price"]}
            if row["minutes"]:
                fields["duration_minutes"] = row["minutes"]
            rows.append(_fact("service", line, **fields))
        return rows, len(rows)
    topic = case["input"]["requirement"].split(".", 1)[1]
    return [_fact("policy", sentence, topic=topic, statement=sentence)], 1


def test_the_fixture_has_every_form_the_screen_builds() -> None:
    assert {c["builder"] for c in SENTENCES} == {
        "week",
        "services",
        "choice",
        "choice_detail",
        "multi",
    }


@pytest.mark.parametrize("case", SENTENCES, ids=[c["id"] for c in SENTENCES])
def test_every_sentence_a_panel_sends_is_said_whole_none_inferred_or_hedged(
    case: dict[str, Any],
) -> None:
    facts, entries = facts_quoted_from(case)
    read = plan(
        Extraction.model_validate({"facts": facts, "nones": []}),
        case["sentence"],
        Brain(business_id=uuid.UUID(int=1)),
    )
    assert (read.inferred, read.hedged, read.refused) == ([], 0, 0)
    assert read.nones == []
    assert sum(len(change) for change in read.changes) == entries
    assert all(f.quote for change in read.changes for f in change)


def test_the_most_one_message_can_carry_fits_the_facts_code_reads() -> None:
    # Six services and the seven days make 13 facts; 19 if each service came in two
    # pieces (a price and a length). One panel never sends both, but the cap must hold
    # either way.
    assert MAX_FACTS >= 6 + 7
    assert MAX_FACTS >= 6 * 2 + 7
