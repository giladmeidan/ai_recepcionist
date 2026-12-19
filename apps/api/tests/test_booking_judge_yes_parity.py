"""The eval judge's yes and the guard's yes (T330, AC 6), hermetic.

The judge (`scripts/booking_evals.py`) is independent of the app: it keeps its own
copy of the yes words and of the weak yes, and never imports the guard's lists. These
tests are where the two are compared: every word and emoji the guard takes as a yes,
the judge takes; and on the weak-yes forms ("תקבעי", "מתאים") both say the same, for
the forms that pass and for the ones that must refuse. And what the judge took before
T330 it still takes (nothing is refused that was accepted).
"""

import datetime
import importlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.tools.confirmation import (
    NEUTRAL_WORDS as GUARD_NEUTRAL,
)
from aibos_api.modules.tools.confirmation import (
    WEAK_YES_WORDS,
    YES_EMOJI,
    YES_WORDS,
    said_yes,
)

ROOT = Path(__file__).resolve().parents[3]
# Tuesday 2027-06-01 10:00: the booking of the weak-yes tests of the guard's test file.
START = datetime.datetime(2027, 6, 1, 10, 0)
TODAY = datetime.date(2027, 5, 31)
SERVICE = "תספורת אישה"
NAME = "דנה כהן"
BOOKING = f"{SERVICE}|2027-06-01 10:00|{NAME}|050-1234567"


@pytest.fixture(scope="module")
def judge() -> Iterator[Any]:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        yield importlib.import_module("booking_evals")
    finally:
        sys.path.remove(str(ROOT / "scripts"))


def the_judge(judge: Any, message: str) -> bool:
    return bool(judge.said_yes(message, start=START, service=SERVICE, name=NAME))


def the_guard(message: str) -> bool:
    return said_yes(
        message,
        START,
        TODAY,
        service_name=SERVICE,
        name=NAME,
        other_services=["צבע"],
    )


@pytest.mark.parametrize("word", [*YES_WORDS, *YES_EMOJI])
def test_the_judge_takes_every_word_and_emoji_the_guard_takes(
    judge: Any, word: str
) -> None:
    assert the_guard(word)  # it is a yes for the guard (this list is the guard's own)
    assert the_judge(judge, word)
    assert the_judge(judge, f"{word}, בבקשה")


OWNER_YES = ["נכון", "מושלם", "מצוין", "אחלה", "בהחלט", "לאשר", "yeah", "yep"]
OWNER_YES += ["perfect", "correct", "book it"]  # the owner, 2026-12-19


def test_every_yes_word_of_the_judge_is_a_yes_word_of_the_guard(judge: Any) -> None:
    """The other way round: a word added to the judge alone would make it call a yes
    what the guard refuses."""
    words: list[str] = []
    for regex in (judge.YES, judge.NEW_YES):
        group = re.search(r"\)\((?!\?)(.*?)\)\(\?!", regex.pattern)
        assert group is not None
        for alternative in group[1].split("|"):
            ending = re.fullmatch(r"(.*)\[(.)(.)\]\?", alternative)
            if ending:
                words += [ending[1], ending[1] + ending[2], ending[1] + ending[3]]
            else:
                words.append(alternative)
    assert len(words) > 20
    for word in words:
        assert the_guard(word), word


@pytest.mark.parametrize("word", OWNER_YES)
def test_the_owners_added_words_count_only_without_a_question_or_a_no(
    judge: Any, word: str
) -> None:
    assert the_judge(judge, word) and the_guard(word)
    for message in (f"{word}?", f"לא, {word}", f"not {word}", f"{word}, אבל ב-11"):
        assert not the_guard(message)
    # the judge never took these as a yes; the new words must not make it
    assert not the_judge(judge, f"{word}?")
    assert not the_judge(judge, f"לא, {word}")
    assert not the_judge(judge, f"not {word}")


@pytest.mark.parametrize(
    "message",
    [
        "כן",
        "בטח",
        "אשר",
        "אשרי",
        "קבעי",
        "סגור",
        "סבבה",
        "יאללה",
        "אוקי",
        "Yes, please book it",
        "sure",
        "go ahead",
        "כן, לקבוע",
        "כן, תקבעי את התור",
        "כן, בבקשה תקבעו לי.",
    ],
)
def test_what_the_judge_took_before_it_still_takes(judge: Any, message: str) -> None:
    assert the_judge(judge, message)


@pytest.mark.parametrize(
    "message",
    ["לא, רגע", "רגע", "כמה זה עולה?", "אולי", "", "תודה", "מתי אתם פתוחים"],
)
def test_no_yes_is_still_no_yes(judge: Any, message: str) -> None:
    assert not the_judge(judge, message)


# The weak-yes forms of `test_tools_confirmation.py`: the first list passes, the second
# refuses. The judge and the guard agree on both.
PLAIN = [
    "תקבעי",
    "תקבע",
    "תקבעו",
    "תקבעי לי",
    "תקבעי לי את התור",
    "תקבעי לי את התור הזה בבקשה",
    "מתאים",
    "מתאים לי",
    "זה מתאים, תודה",
    "תודה רבה, מתאים מאוד",
    "היי, תקבעי",
    "תקבעי לי ליום שלישי בעשר",  # the booking's own day and time
    "תקבעי ל-10",
    "תקבעי לדנה",  # the booking's own customer
    "תקבעי לי תספורת אישה",  # the booking's own service
    "מעולה, תקבעי",  # a strong yes
]
NOT_PLAIN = [
    "זה מתאים לשיער ארוך?",
    "זה מתאים לשיער ארוך",
    "מתאים לי יותר בערב",
    "מתאים לי יותר",
    "תקבעי לי משהו אחר",
    "תקבעי גם לבת שלי",
    "תקבעי לבעלי",
    "לא מתאים",
    "תקבעי לי צבע",  # another service
    "תקבעי לי עוד אחד",
    "תקבעי לי תזכורת",
    "תקבעי לי ליום רביעי",  # another day
    "תקבעי ל-11",  # another time
    "תקבעי לי תור לחברה",
    "מתאים, 30 דקות",
    "מתאים?",
]


@pytest.mark.parametrize("message", PLAIN)
def test_both_take_a_weak_yes_that_is_a_plain_agreement(
    judge: Any, message: str
) -> None:
    assert the_guard(message)
    assert the_judge(judge, message)


@pytest.mark.parametrize("message", NOT_PLAIN)
def test_both_refuse_a_weak_yes_with_anything_else(judge: Any, message: str) -> None:
    assert not the_guard(message)
    assert not the_judge(judge, message)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("תקבעי לי ב-10:00", True),
        ("תקבעי לי ב-11:00", False),
        ("תקבעי לי בעשר", True),
        ("תקבעי לי בעשר וחצי", False),
        ("תקבעי ל-1.6", True),
        ("תקבעי ל-2.6", False),
        ("תקבעי לי ביום שלישי", True),
        ("תקבעי לי ביום שני", False),
    ],
)
def test_a_weak_yes_names_only_the_booking_own_time_and_day(
    judge: Any, message: str, expected: bool
) -> None:
    assert the_judge(judge, message) is expected
    assert the_guard(message) is expected


def test_without_the_booking_a_weak_yes_names_no_time_day_or_service(
    judge: Any,
) -> None:
    assert judge.said_yes("תקבעי לי בבקשה")
    assert not judge.said_yes("תקבעי ל-10")
    assert not judge.said_yes("תקבעי לי ליום שלישי")
    assert not judge.said_yes("תקבעי לי תספורת אישה")


def test_the_judge_has_its_own_lists_and_they_cover_the_guards(judge: Any) -> None:
    """Not an import of the guard's (the judge must be able to disagree with it), but a
    copy that holds every neutral word of it."""
    assert set(GUARD_NEUTRAL) <= set(judge.NEUTRAL_WORDS)
    assert judge.NEUTRAL_WORDS is not GUARD_NEUTRAL
    for word in WEAK_YES_WORDS:
        assert judge.WEAK_YES.search(word), word
    source = (ROOT / "scripts" / "booking_evals.py").read_text(encoding="utf-8")
    assert "tools.confirmation" not in source


def test_the_booking_row_is_read_by_the_judge_as_the_guard_reads_the_booking(
    judge: Any,
) -> None:
    previous = "לאשר: תספורת אישה, ביום שלישי 1.6 בשעה 10:00, על שם דנה, 050-123-4567?"
    assert (
        judge.unconfirmed_booking(
            booking=BOOKING, customer_text="תקבעי", previous_reply=previous
        )
        is None
    )
    assert judge.unconfirmed_booking(
        booking=BOOKING, customer_text="תקבעי ל-11", previous_reply=previous
    ) == ("no yes in the customer's words")
    assert (
        judge.unconfirmed_booking(
            booking=BOOKING, customer_text="👍", previous_reply=previous
        )
        is None
    )
