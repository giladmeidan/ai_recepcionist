"""`said.set_aside` (T234 step 1, criterion 2, design 4.3): which of the model's
set-asides code keeps. Hermetic: no database, no model.

Kept: a requirement the catalog has and the interview asks, optional or critical, said
as declined or later, whose quote is verbatim in THIS message, holds a Hebrew word of
its OWN topic and, besides it, a decline or later marker (both are the template's data;
S1).
Dropped: a quote that is only somewhere else (an earlier turn, `<open_items>`,
`<brain>`: the function sees only this message), a quote shorter than
`MIN_QUOTE_CHARS`, an id the catalog lacks, a `settings` requirement, anything past the
bound, a repeated id, and every set-aside of a message that is only a yes or a no."""

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding.prompts import SetAsideOut
from aibos_api.modules.onboarding.said import (
    MAX_SET_ASIDE,
    MIN_QUOTE_CHARS,
    SetAside,
    has_doubt,
    set_aside,
)

CATALOG = salon_catalog()
EMAIL = "location.email"
FRIDAY = "hours.friday"
DECLINE = "את המייל אני לא רוצה לתת עכשיו, תדלגו על זה"


def one(requirement: str, quote: str, why: str = "declined") -> SetAsideOut:
    return SetAsideOut.model_validate(
        {"requirement": requirement, "quote": quote, "why": why}
    )


def kept(message: str, *items: SetAsideOut) -> list[SetAside]:
    return set_aside(items, message, CATALOG)


def test_an_optional_decline_is_kept_with_its_quote_and_not_critical() -> None:
    assert kept(DECLINE, one(EMAIL, "המייל אני לא רוצה לתת")) == [
        SetAside(EMAIL, "declined", "המייל אני לא רוצה לתת", False)
    ]


def test_a_critical_requirement_and_a_later_are_kept_and_marked() -> None:
    message = "שישי עוד לא החלטנו"
    assert kept(message, one(FRIDAY, message, "later")) == [
        SetAside(FRIDAY, "later", message, True)
    ]
    assert kept(message, one(FRIDAY, message, "declined"))[0].critical


def test_a_quote_with_a_word_of_doubt_is_kept_a_hedge_is_how_owners_defer() -> None:
    message = "את שעות שישי אבדוק ואחזור אליכם"
    assert has_doubt("שישי אבדוק ואחזור אליכם")  # the words that would stop a FACT
    assert kept(message, one(FRIDAY, "שישי אבדוק ואחזור אליכם", "later")) != []


def test_thanks_names_no_topic_and_sets_nothing_aside() -> None:
    """S1: a quote any message holds ("תודה") silenced five requirements."""
    message = "תודה רבה, הכל טוב"
    ids = [r.id for r in CATALOG.requirements if r.state.value == "discovery"]
    assert kept(message, *[one(rid, "תודה") for rid in ids[:5]]) == []
    assert kept(message, *[one(rid, "תודה רבה") for rid in ids[:5]]) == []


def test_a_quote_that_names_the_topic_but_no_decline_is_dropped() -> None:
    message = "המייל שלנו הוא dana@example.com ואת שישי נפתח בשמונה"
    assert kept(message, one(EMAIL, "המייל שלנו הוא", "declined")) == []
    assert kept(message, one(FRIDAY, "את שישי נפתח בשמונה", "later")) == []


def test_a_quote_that_names_another_topic_is_dropped() -> None:
    # the owner declines the email; a set-aside of Friday cannot ride on it
    assert kept(DECLINE, one(FRIDAY, "את המייל אני לא רוצה לתת", "later")) == []
    assert kept(DECLINE, one("location.website", "אני לא רוצה לתת")) == []


def test_one_quote_serves_several_requirements_only_if_it_names_each_topic() -> None:
    message = "את המייל והאתר אני לא רוצה לתת"
    got = kept(
        message,
        one(EMAIL, "את המייל והאתר אני לא רוצה לתת"),
        one("location.website", "את המייל והאתר אני לא רוצה לתת"),
        one("location.street", "את המייל והאתר אני לא רוצה לתת"),
    )
    assert [g.requirement for g in got] == [EMAIL, "location.website"]


def test_the_topic_words_are_not_the_decline() -> None:
    # "בלי תור" is how walk-ins are described, not a decline of the topic
    message = "אנחנו עובדים בלי תור"
    assert kept(message, one("policies.walk_ins", "עובדים בלי תור")) == []
    assert (
        kept("בלי תור לא רוצה לדבר", one("policies.walk_ins", "בלי תור לא רוצה")) != []
    )


@pytest.mark.parametrize(
    "quote",
    [
        "אמרתי קודם שלא",  # only in an earlier turn
        "החלקה: 550",  # only in <brain> or <open_items>
        "ל",  # shorter than MIN_QUOTE_CHARS
        "",
    ],
)
def test_a_quote_that_is_not_in_this_message_is_dropped(quote: str) -> None:
    assert len(quote) < MIN_QUOTE_CHARS or quote not in DECLINE
    assert kept(DECLINE, one(EMAIL, quote)) == []


def test_the_quote_is_compared_in_the_one_form_of_the_verbatim_check() -> None:
    # invisible marks and white space are forgiven, a changed word is not
    assert kept("את המייל  אני\u200f לא רוצה", one(EMAIL, "מייל אני לא רוצה")) != []
    assert kept("את המייל אני לא רוצה", one(EMAIL, "המייל אני לא מעוניינת")) == []


@pytest.mark.parametrize(
    "requirement",
    [
        "location.fax",  # the catalog has no such id
        "preferences.tone",  # a settings requirement: its own screen
        "preferences.greeting",
        "setup.sources",  # the sources question is answered on its step
        "",
    ],
)
def test_an_id_the_interview_does_not_ask_is_dropped(requirement: str) -> None:
    assert kept(DECLINE, one(requirement, "המייל אני לא רוצה לתת")) == []


def test_only_the_first_of_the_same_requirement_is_kept() -> None:
    got = kept(
        DECLINE,
        one(EMAIL, "המייל אני לא רוצה לתת", "declined"),
        one(EMAIL, "המייל אני לא רוצה לתת עכשיו", "later"),
    )
    assert got == [SetAside(EMAIL, "declined", "המייל אני לא רוצה לתת", False)]


def test_no_more_than_the_bound_is_read_the_rest_are_dropped() -> None:
    ids = [r.id for r in CATALOG.requirements if r.state.value == "discovery"]
    words = [" ".join(CATALOG.requirement(rid).topic_words[:1]) for rid in ids]
    message = " ".join(f"{w} לא רוצה" for w in words)
    items = [one(rid, f"{w} לא רוצה") for rid, w in zip(ids, words, strict=True)][
        : MAX_SET_ASIDE + 3
    ]
    got = kept(message, *items)
    assert [g.requirement for g in got] == ids[:MAX_SET_ASIDE]


@pytest.mark.parametrize("message", ["כן", "לא", "No", "לא תודה!", "  כן. "])
def test_a_bare_yes_or_no_sets_nothing_aside(message: str) -> None:
    # the quote IS in the message and the id is askable: still nothing
    assert kept(message, one(EMAIL, message.strip(" .!"))) == []
    assert kept("לא", one(EMAIL, "לא")) == []
