"""The v2 turn's pure parts (T233 step 5, design 4.3, 6.2, criteria 6, 9 and 10),
hermetic: no database, no model.

What is pinned: the reply's guards (`reply.judge`), each refusal with its code and the
replies that pass (a thanks with no question, an answer from the Brain, a question about
a candidate); the length limit; `drop_window_numbers` (a number only an earlier message
had cannot come back as a suggestion); the bare yes or no word; the follow-up groups
come from the template."""

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.nones import NoneTarget
from aibos_api.modules.onboarding import said
from aibos_api.modules.onboarding.agent import drop_window_numbers, touched
from aibos_api.modules.onboarding.prompts import (
    MAX_REPLY_CHARS,
    NO_QUESTION,
    Reply,
)
from aibos_api.modules.onboarding.reply import Basis, Refused, judge
from aibos_api.modules.onboarding.said import (
    DayCopy,
    InferredFact,
    Plan,
    SaidNoneFact,
    row_of,
)

CATALOG = salon_catalog()
BRAIN = "policy cancellation: ביטול עד 24 שעות לפני התור\nservice: name תספורת, 120"
CANDIDATES = ("location.city", "location.phone")


def out(text: str, asks: str = "location.city") -> Reply:
    return Reply(asks=asks, acknowledges=[], panel=None, text=text)


def basis(**kw: object) -> Basis:
    args: dict[str, object] = {
        "candidates": CANDIDATES,
        "rows": (),
        "brain": BRAIN,
        "message": "",
    }
    return Basis(**{**args, **kw})  # type: ignore[arg-type]


# --- what passes ----------------------------------------------------------------------


def test_a_question_about_a_candidate_passes_with_its_requirement() -> None:
    accepted = judge(out("באיזו עיר נמצא הסלון?"), basis(), CATALOG)
    assert (accepted.text, accepted.asked) == ("באיזו עיר נמצא הסלון?", "location.city")


def test_a_reply_that_asks_nothing_passes_with_no_requirement() -> None:
    accepted = judge(out("בשמחה.", NO_QUESTION), basis(), CATALOG)
    assert (accepted.text, accepted.asked) == ("בשמחה.", None)


def test_an_answer_from_the_brain_passes_without_a_row() -> None:
    answer = out("לפי מה שרשום אצלי, אפשר לבטל עד 24 שעות לפני התור.", NO_QUESTION)
    assert judge(answer, basis(), CATALOG).asked is None


def test_an_answer_may_be_followed_by_a_question() -> None:
    both = out("לפי מה שרשום אצלי, ביטול עד 24 שעות. באיזו עיר נמצא הסלון?")
    assert judge(both, basis(), CATALOG).asked == "location.city"


# --- what is refused, and its code ----------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (out("   ", NO_QUESTION), "empty"),
        (out("תודה! מה הטלפון?", NO_QUESTION), "question_when_none"),
        (out("בשמחה؟", NO_QUESTION), "question_when_none"),
        (out("באיזו עיר? ומה הטלפון?"), "two_questions"),
        (out("תודה לכם."), "no_question"),
        (out("מה הטלפון?", "hours.friday"), "off_list"),
        (out("מה הטלפון?", ""), "off_list"),
        (out("נרשם גם פן 80. באיזו עיר?"), "ungrounded"),
        (out("אפשר לבטל עד 48 שעות לפני התור.", NO_QUESTION), "ungrounded"),
        (out("אישרתי את זה.", NO_QUESTION), "ungrounded"),
        (out("פורסם.", NO_QUESTION), "ungrounded"),
        (out("כתבו לנו ב-x@evil.example", NO_QUESTION), "link_not_given"),
    ],
)
def test_a_reply_a_guard_refuses_gives_its_code(reply: Reply, code: str) -> None:
    with pytest.raises(Refused) as why:
        judge(reply, basis(), CATALOG)
    assert why.value.code == code


def test_a_pick_is_refused_even_when_the_text_is_otherwise_fine() -> None:
    """`asks` is checked against the candidates code listed, whatever the text says."""
    with pytest.raises(Refused) as why:
        judge(out("מה הטלפון?", "hours.friday"), basis(candidates=()), CATALOG)
    assert why.value.code == "off_list"


def test_the_acknowledged_list_is_not_evidence() -> None:
    """A model that lists a row its text does not have changes no verdict: the text is
    graded against the rows code read."""
    lying = Reply(asks="none", acknowledges=["r1"], panel=None, text="נרשם: פן 80.")
    with pytest.raises(Refused) as why:
        judge(lying, basis(), CATALOG)
    assert why.value.code == "ungrounded"


def test_a_row_the_turn_wrote_lets_its_claim_pass_and_only_its_numbers() -> None:
    rows = (row_of("r1", "said", {"name": "פן", "price_amount": "90"}),)
    assert judge(out("נרשם: פן 90.", NO_QUESTION), basis(rows=rows), CATALOG)
    with pytest.raises(Refused):
        judge(out("נרשם: פן 80.", NO_QUESTION), basis(rows=rows), CATALOG)


def test_the_reply_may_be_1500_characters_and_no_more() -> None:
    word = "מילה "
    long = (word * 400).strip() + "."
    accepted = judge(out(long, NO_QUESTION), basis(), CATALOG)
    assert len(accepted.text) <= MAX_REPLY_CHARS
    assert said.shown_text("א" * 2000) == "א" * 1000  # v1's limit is untouched
    assert len(said.shown_text("א" * 2000, MAX_REPLY_CHARS)) == MAX_REPLY_CHARS


def test_the_1500_character_boundary_keeps_1500_whole_and_cuts_one_more() -> None:
    whole = "מילה " * 299 + "אבגד."
    assert len(whole) == MAX_REPLY_CHARS
    assert judge(out(whole, NO_QUESTION), basis(), CATALOG).text == whole
    cut = judge(out(whole + "ה", NO_QUESTION), basis(), CATALOG).text
    assert cut == whole  # the 1,501st character is the one that goes
    # a cut that takes away the only question mark leaves a reply that asks nothing
    with pytest.raises(Refused) as why:
        judge(out("מילה " * 300 + "?"), basis(), CATALOG)
    assert why.value.code == "no_question"
    # and one that stops just before it keeps the question
    kept = judge(out("מילה " * 299 + "אבג?"), basis(), CATALOG)
    assert kept.asked == "location.city" and len(kept.text) == 1499


# --- the window is never evidence: drop_window_numbers --------------------------------


def priced(name: str, amount: str) -> InferredFact:
    return InferredFact(
        EntryKind.SERVICE,
        {"name": name, "price_kind": "fixed", "price_amount": amount},
    )


def test_a_number_only_an_earlier_message_had_cannot_come_back_as_a_suggestion() -> (
    None
):
    kept = drop_window_numbers([priced("החלקה", "500")], ["החלקה נראה לי 500"], "תודה")
    assert kept == []


def test_a_number_this_message_states_again_is_kept() -> None:
    fact = priced("החלקה", "550")
    assert drop_window_numbers([fact], ["החלקה נראה לי 500"], "זה 550 סופי") == [fact]


def test_a_number_no_message_had_is_kept_it_is_arithmetic() -> None:
    fact = priced("תספורת גברים", "70")
    window = ["תספורת נשים 120", "גברים פחות 50"]
    assert drop_window_numbers([fact], window, "כמו נשים פחות 50") == [fact]


def test_a_fact_with_no_number_is_untouched() -> None:
    fact = InferredFact(EntryKind.POLICY, {"topic": "deposit", "statement": "אין"})
    assert drop_window_numbers([fact], ["אין מקדמה 0"], "תודה") == [fact]


def test_only_the_offending_fact_goes() -> None:
    bad, good = priced("החלקה", "500"), priced("פן", "90")
    kept = drop_window_numbers([bad, good], ["החלקה 500"], "ופן 90")
    assert kept == [good]


# --- the bare answer ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["כן", "כן.", " כן! ", "כן בבקשה", "נכון", "לא", "לא תודה", "Yes", "no 👍"]
)
def test_a_message_that_is_only_a_yes_or_a_no_word_is_a_bare_answer(text: str) -> None:
    assert said.is_bare_answer(text)


@pytest.mark.parametrize(
    "text",
    ["כן אבל", "כן, ובשישי 16", "אולי", "תודה", "לא, 75", "כן כן כן", "", "120"],
)
def test_anything_longer_or_other_is_an_ordinary_message(text: str) -> None:
    assert not said.is_bare_answer(text)


# --- the groups a turn follows up come from the template ------------------------------


def test_a_day_like_another_is_a_turn_about_the_hours() -> None:
    plan_ = Plan(day_copies=[DayCopy(5, 4)])
    assert touched(plan_, CATALOG) == {CATALOG.group_of_kind(EntryKind.HOURS)}


def test_the_groups_a_turn_touched_are_the_templates_not_v1s_table() -> None:
    said_plan = Plan(
        inferred=[priced("פן", "90")],
        nones=[
            SaidNoneFact(
                NoneTarget(kind=EntryKind.LOCATION, field="website"), "אין לנו אתר"
            )
        ],
    )
    assert touched(said_plan, CATALOG) == {
        CATALOG.group_of_kind(EntryKind.SERVICE),
        CATALOG.group_of_kind(EntryKind.LOCATION),
    }
    assert touched(Plan(), CATALOG) == frozenset()
