"""The summary code writes on a calendar that knows no people (T386): what such a turn
sends, that the guard as it is takes a yes to every summary, and what a reply of hers
leaves undone. No model, no database."""

import hashlib
import time
import uuid
from dataclasses import replace
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.receptionist import booking_sentences, prompt
from aibos_api.modules.receptionist.booking_sentences import (
    BOOK_IT_NOW,
    BOOKING_ON_SUMMED,
    BOOKING_PROMPT_VERSION,
    CALL_PROPOSE,
    RULE_6_HEAD,
    RULE_6_HEAD_BEFORE,
    RULE_6B,
    SHOW_IT_AGAIN,
)
from aibos_api.modules.receptionist.booking_words import Known, slot_of
from aibos_api.modules.receptionist.models import TurnOutput
from aibos_api.modules.receptionist.summary_turn import SummaryTurn
from aibos_api.modules.tools import (
    BookingSummary,
    LookedTime,
    Proposal,
    ToolOutcome,
    describe_summed_booking_tools,
    summary_text,
)
from aibos_api.modules.tools.booking_summary import (
    _ACCEPTED,
    NOT_CHECKED_RULE,
    SUMMED_HINTS,
)
from aibos_api.modules.tools.diary_summary import readable

from apps.api.tests.test_tools_diary_summary import CASES, made
from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, TUESDAY, at, document

TEN = at(TUESDAY, 10)
CALENDAR = FakeCalendar()


def sent(**given: Any) -> prompt.Prompt:
    options: dict[str, Any] = {"now": MONDAY_MORNING, "calendar": CALENDAR, **given}
    salon = options.pop("salon", document())
    return prompt.build_prompt(salon, [], "אפשר תור?", **options)


# --- what the turn sends --------------------------------------------------------------

# Change a sentence of this way of booking, or what every turn shares
# (`PROMPT_VERSION`), bump `BOOKING_PROMPT_VERSION` and put the new digest here.
SENTENCES_OF = {
    "receptionist-v12": (
        "1818ab050b2a5d99257936cbddd463207fddfff2984db6e464a6479c03e674d0"
    )
}


def test_a_changed_sentence_needs_a_new_version_name() -> None:
    parts = [prompt.PROMPT_VERSION, RULE_6_HEAD, RULE_6B, BOOKING_ON_SUMMED]
    shown = describe_summed_booking_tools(summary_shown=True)
    parts += [f"{t.name} {t.description}" for t in shown]
    parts += [BOOK_IT_NOW, CALL_PROPOSE, SHOW_IT_AGAIN, _ACCEPTED, NOT_CHECKED_RULE]
    parts += [f"{code} {hint}" for code, hint in sorted(SUMMED_HINTS.items())]
    digest = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    assert digest == SENTENCES_OF[BOOKING_PROMPT_VERSION]
    assert BOOKING_PROMPT_VERSION != prompt.PROMPT_VERSION


def test_create_booking_is_sent_only_once_a_summary_was_shown() -> None:
    """Criterion 6. Nothing else of the saved part differs."""
    before, after = sent(), sent(summary_shown=True)
    names = [t.name for t in after.tools]
    assert "create_booking" in names and "propose_booking" in names
    assert [t for t in after.tools if t.name != "create_booking"] == list(before.tools)
    assert before.system == after.system and before.messages == after.messages
    assert before.version == after.version == BOOKING_PROMPT_VERSION


def test_the_rules_differ_in_rule_6_s_head_and_its_b_and_nowhere_else() -> None:
    rules = sent().system[0].text
    assert rules == prompt.RULES_WITH_SUMMARY
    start = prompt.RULES.index(booking_sentences.RULE_6B_STARTS)
    end = prompt.RULES.index(booking_sentences.RULE_6B_ENDS)
    back = rules.replace(RULE_6B, prompt.RULES[start:end])
    assert back.replace(RULE_6_HEAD, RULE_6_HEAD_BEFORE) == prompt.RULES
    assert BOOKING_ON_SUMMED in sent().system[1].text
    assert len(rules) < 12_000  # the cap of `test_receptionist_rules.py`


@pytest.mark.parametrize(
    "given", [{"calendar": None}, {"salon": document(book=False)}], ids=str
)
def test_a_turn_that_cannot_book_sends_v11(given: dict[str, Any]) -> None:
    made = sent(summary_shown=True, **given)
    assert made.version == prompt.PROMPT_VERSION
    assert made.system[0].text == prompt.RULES
    assert not {"propose_booking", "create_booking"} & {t.name for t in made.tools}


def test_the_looks_result_says_when_a_missing_name_is_no_reason_to_refuse() -> None:
    """In scope 5 (B2): where she reads the times. A line that says who does it, or who
    is away, still decides."""
    assert "is no reason to refuse" in " ".join(NOT_CHECKED_RULE.split())
    assert "who is away, go by it" in NOT_CHECKED_RULE


# --- the summary ----------------------------------------------------------------------


@pytest.mark.parametrize("language", ["he", "en"])
@pytest.mark.parametrize("case", CASES, ids=str)
def test_the_unchanged_guard_takes_the_yes_to_a_summary_with_no_person(
    case: dict[str, Any], language: str
) -> None:
    """Criterion 4, over the names that were hard on our own diary."""
    summary = readable(made(**{**case, "person": "", "others": ()}))
    assert summary is not None
    text = summary_text(summary, language)
    assert summary.accepts(text), text
    assert text.count("?") == 1 and text.endswith("?")
    assert "אצל" not in text and ", with" not in text


def test_the_summary_in_both_languages() -> None:
    summary = made(person="", others=(), phone="050-1234567", earlier=(("פן", TEN),))
    assert summary_text(summary, "he") == (
        "פרטי התור: תספורת אישה, יום שלישי 1.6 בשעה 10:00, על שם ליה כהן, טלפון "
        "050-1234567.\nזה תור נוסף, מלבד פן ביום שלישי 1.6 בשעה 10:00.\n"
        "לקבוע את התור?"
    )
    assert summary_text(summary, "en").startswith("Your appointment: תספורת אישה, ")


# --- what a reply leaves undone -------------------------------------------------------


def proposal() -> Proposal:
    return Proposal(
        service_id=HAIRCUT,
        service="תספורת אישה",
        start=TEN,
        end=TEN + timedelta(hours=1),
        name="ליה כהן",
        phone="+972501234567",
        phone_verified=False,
        earlier=(),
    )


def turn(**given: Any) -> SummaryTurn:
    looked = [LookedTime(HAIRCUT, TEN, uuid.UUID(int=0), "")]
    return SummaryTurn(document(), MONDAY_MORNING, Known(), looked, **given)


def said(text: str, choices: tuple[str, ...] = (), outcome: str = "clarify") -> Any:
    return TurnOutput.model_validate(
        {"outcome": outcome, "text": text, "choices": list(choices), "facts": []}
    )


HERS = "לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, על שם ליה כהן?"


@pytest.mark.parametrize(
    ("text", "choices", "told"),
    [
        # She reads the booking back or asks whether to book, in her own words.
        (HERS, (), True),
        ("שלישי 1.6 בשעה 10:00, על שם ליה. הכול נכון?", (), True),
        ("יום שלישי ב-10:00 פנוי. לקבוע?", ("כן", "לא"), True),
        ("מעולה, לקבוע לך את התור?", (), True),
        ("Shall I book Tuesday 1.6 at 10:00 for Lia?", (), True),
        # An offer, a question of hers, an answer: nothing to put right.
        (
            "יש מקום ביום שלישי. איזו שעה?",
            ("שלישי 1.6, 10:00", "שלישי 1.6, 11:00"),
            False,
        ),
        ("מה השם והטלפון?", (), False),
        ("יום שלישי ב-10:00 פנוי. על איזה שם לקבוע?", (), False),
        ("תספורת אישה עולה 120 שקלים.", (), False),
        ("להשאיר הודעה לצוות?", (), False),
    ],
)
def test_a_read_back_in_her_own_words_is_told_once(
    text: str, choices: tuple[str, ...], told: bool
) -> None:
    sums = turn()
    first = sums.wrong_with(said(text, choices), set(), {"check_availability"})
    assert first == (CALL_PROPOSE if told else None)
    assert sums.wrong_with(said(text, choices), set(), {"check_availability"}) is None
    assert sums.rounds == int(told)


def test_after_a_yes_she_is_told_to_book_the_summary() -> None:
    sums = turn(agreed=proposal())
    told = sums.wrong_with(said("רק לוודא: לקבוע?"), set(), set())
    assert told is not None and "create_booking now" in told
    assert "תספורת אישה" in told and TEN.isoformat() in told


def test_a_summary_left_behind_is_told_once() -> None:
    answer = said("התספורת נמשכת 60 דקות.")
    sums = turn(left_open=True)
    assert sums.wrong_with(answer, set(), set()) == SHOW_IT_AGAIN
    assert sums.wrong_with(answer, set(), set()) is None


@pytest.mark.parametrize("case", ["proposed", "booked", "late", "has it"])
def test_nothing_is_asked_again_after_a_try_a_deed_or_too_late(case: str) -> None:
    sums = turn(left_open=case != "has it")
    confirmed: set[str] = set()
    tried: set[str] = set()
    if case == "proposed":
        tried = {"propose_booking"}  # refused: what is missing is hers to ask
    if case == "booked":
        confirmed, tried = {"booked"}, {"create_booking"}
    if case == "late":
        sums.began = time.monotonic() - 46
    if case == "has it":  # the time of the booking the customer already has
        sums.known = Known(
            (slot_of(TEN.astimezone(ZoneInfo("Asia/Jerusalem"))),), True, False, False
        )
    assert sums.wrong_with(said(HERS), confirmed, tried) is None


def test_a_refused_yes_still_leaves_her_own_read_back_to_put_right() -> None:
    sums = turn()
    sums.heard(
        ToolOutcome(
            status="refused",
            content="{}",
            is_error=True,
            tool="create_booking",
            version=1,
            error_code="not_confirmed",
        )
    )
    assert sums.wrong_with(said(HERS), set(), {"create_booking"}) == CALL_PROPOSE


def with_summary() -> SummaryTurn:
    sums = turn()
    sums.summary = replace(made(person="", others=()), name="ליה כהן")
    return sums


@pytest.mark.parametrize(
    ("words", "kept"),
    [
        ("תודה.", "תודה."),
        ("החניה ברחוב חופשית. לקבוע?", "החניה ברחוב חופשית."),
        ("קבעתי לך תור.", ""),
        ("התור בוטל.", ""),
        ("רשמתי את הפרטים.", ""),
        ("יש גם ב-11:30.", ""),
    ],
)
def test_of_her_words_only_what_leaves_the_one_question_alone_stands(
    words: str, kept: str
) -> None:
    sums = with_summary()
    assert isinstance(sums.summary, BookingSummary)
    ends = summary_text(sums.summary, "he")
    reply = sums.reply(said(words), "he", set(), unknown=False)
    assert reply is not None and reply.choices == ["כן", "לא"]
    assert reply.text == (f"{kept}\n\n{ends}" if kept else ends)


def test_no_summary_after_a_booking_or_one_that_may_have_been_made() -> None:
    sums = with_summary()
    assert sums.reply(None, "he", set(), unknown=False) is not None
    assert sums.reply(None, "he", {"booked"}, unknown=False) is None
    assert sums.reply(None, "he", set(), unknown=True) is None
