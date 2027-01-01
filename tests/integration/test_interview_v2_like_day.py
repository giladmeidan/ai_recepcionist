"""T236 on the v2 turn, a throwaway database and a scripted model: "Friday like
Thursday" (rule 3). The model names two weekdays and never a time; code checks the
owner's words, copies the day from the Brain in the turn's write transaction and only
SUGGESTS it. Everything that is not certain writes nothing and is counted (rule 4); when
the copied day has another value waiting, that one may be offered first (the owner's
Q2), and nothing is loosened."""

import json
from collections.abc import Iterator
from datetime import date
from typing import Any, cast

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.catalog import ConfirmWords, salon_catalog
from aibos_api.modules.brain.models import EntryKind, Source
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.onboarding import agent
from aibos_api.modules.onboarding.messages import InterviewTurn
from aibos_api.modules.proposals.suggest import DateKind, Suggestion, suggest

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview_v2 import (
    V2Rig,
    replied,
    reply_requests,
    says,
    text_of,
)
from tests.integration.test_interview_v2_partial import (
    FRIDAY,
    SATURDAY,
    THURSDAY,
    day,
    hours_fact,
    seed,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t236l_"

WORDS = cast(ConfirmWords, salon_catalog().confirm)
ASK = "שישי בדיוק כמו חמישי"
FRIDAY_LINE = "שישי: סגירה עכשיו 13:00, אחרי האישור 19:00 (מחושב ממה שאמרתם). לאשר?"
# code's sentence when a value waits for the copied day (A4; DRAFT Hebrew)
NOT_COPIED = (
    "עוד לא רשמתי את השעות של יום שישי, כי יש ערך אחר ליום חמישי שמחכה לאישור. "
    "קודם נסגור אותו, ואחר כך כתבו לי שוב על יום שישי."
)


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """As in `test_interview_v2.py`: no retry of a refused reply."""
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


# --- helpers --------------------------------------------------------------------------


def like(
    quote: str, day_: str = "friday", other: str = "thursday", hedged: bool = False
) -> dict[str, Any]:
    return {"day": day_, "like": other, "quote": quote, "hedged": hedged}


def named(*items: dict[str, Any], facts: list[dict[str, Any]] | None = None) -> Any:
    """A v2 extraction that says which days are like which."""
    body = {
        "facts": facts or [],
        "nones": [],
        "set_aside": [],
        "like_days": list(items),
    }
    return scripted_reply(json.dumps(body, ensure_ascii=False))


def offering() -> Any:
    return replied("יש פרט שמחכה לאישור שלכם:", "none", confirms="p1")


def week(rig: V2Rig) -> None:
    seed(rig, THURSDAY)
    seed(rig, FRIDAY, "09:00", "13:00", note="ערב שבת")


def suggestions(rig: V2Rig) -> list[dict[str, Any]]:
    return [
        json.loads(row)
        for row in rig.salon.target.sql(
            "select json_build_object('source', source, 'status', status, "
            "'quote', quote, 'fields', suggested) from public.proposals "
            f"where business_id = '{rig.salon.id}' and source <> 'owner' "
            "order by created_at, id"
        )
    ]


def times(opens: str | None, closes: str | None, **more: Any) -> dict[str, Any]:
    return {
        "is_closed": opens is None,
        "opens_at": opens,
        "closes_at": closes,
        "break_starts_at": None,
        "break_ends_at": None,
    } | more


async def wait_for(rig: V2Rig, *made: Suggestion) -> None:
    for one in made:  # one at a time: the older one is older
        async with scope(rig.sessions, rig.salon.user.id) as session:
            await suggest(session, rig.salon.id, [one])


def website(
    kind: EntryKind, *, site: str = "dana-salon.example", **fields: Any
) -> Suggestion:
    return Suggestion(
        kind=kind,
        fields=fields,
        source=Source.WEBSITE,
        source_name=site,
        quote="מהעמוד",
        source_date=date(2026, 12, 4),
        source_date_kind=DateKind.READ,
    )


def thursday_until(
    closes: str, *, site: str = "dana-salon.example", **more: Any
) -> Suggestion:
    return website(
        EntryKind.HOURS,
        site=site,
        weekday=THURSDAY,
        **(times("09:00", closes, **more)),
    )


PRICE_WAITING = website(
    EntryKind.SERVICE, name="פן", price_kind="fixed", price_amount="130"
)


def target_of(rig: V2Rig) -> str:
    """The one line the last reply call was told it may offer ("" when none)."""
    told = text_of(reply_requests(rig)[-1])
    if "<confirm_target" not in told:
        return ""
    return told.split('<confirm_target alias="p1">')[1].split("</confirm_target>")[0]


def nothing_written(rig: V2Rig, turn: InterviewTurn) -> None:
    assert (turn.changes, turn.nones, turn.suggestions) == ([], [], 0)


# --- criterion 6: a suggestion, never the owner's own ---------------------------------


async def test_like_thursday_is_suggested_for_friday_and_a_yes_approves_exactly_it(
    rig: V2Rig,
) -> None:
    week(rig)
    before = await rig.salon.brain()
    message = f"ו{ASK}"
    turn = await rig.turn(message, named(like(ASK)), offering())
    assert (turn.changes, turn.suggestions, turn.refused) == ([], 1, 0)
    assert (await rig.salon.brain())["hours"] == before["hours"]
    (waiting,) = suggestions(rig)
    assert (waiting["source"], waiting["status"], waiting["quote"]) == (
        "interview",
        "proposed",
        message,
    )
    assert waiting["fields"] == {"weekday": FRIDAY} | times("09:00", "19:00")
    assert target_of(rig) == FRIDAY_LINE
    assert turn.reply == f"{WORDS.lead_in}\n{FRIDAY_LINE}"
    yes = await rig.turn("כן", says("בסדר."), after_turn=turn.turn)
    assert yes.reply is not None
    assert yes.reply.startswith(WORDS.approved.split("{}")[0])
    # the note of the day is its own: it is not copied and not lost
    assert await day(rig, FRIDAY) == (False, "09:00", "19:00", None, None, "ערב שבת")
    (row,) = [h for h in (await rig.salon.brain())["hours"] if h["weekday"] == FRIDAY]
    assert row["source"] == "interview"


async def test_a_day_like_the_one_this_message_changed_copies_the_new_hours(
    rig: V2Rig,
) -> None:
    week(rig)
    message = "חמישי 9 עד 17, ושישי כמו חמישי"
    said = hours_fact("חמישי 9 עד 17", "thursday", opens_at="9", closes_at="17")
    turn = await rig.turn(
        message, named(like("ושישי כמו חמישי"), facts=[said]), says("בסדר.")
    )
    assert (len(turn.changes), turn.suggestions, turn.refused) == (1, 1, 0)
    assert (await day(rig, THURSDAY))[2] == "17:00"
    assert (await day(rig, FRIDAY))[2] == "13:00"
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": FRIDAY} | times("09:00", "17:00")


async def test_a_day_that_changes_later_is_not_copied_as_it_is_now(
    rig: V2Rig,
) -> None:
    """T370: Thursday's new hours only wait; Friday gets neither them nor today's."""
    week(rig)
    message = "מהחודש הבא חמישי 9 עד 17, ושישי כמו חמישי"
    said = hours_fact("חמישי 9 עד 17", "thursday", opens_at="9", closes_at="17")
    turn = await rig.turn(
        message, named(like("ושישי כמו חמישי"), facts=[said]), says("בסדר.")
    )
    assert turn.changes == [] and turn.suggestions == 1 and turn.suggestions_later
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": THURSDAY} | times("09:00", "17:00")
    assert (await day(rig, THURSDAY))[2] == "19:00"


# --- criteria 3 and 7: not certain, nothing written, counted --------------------------


@pytest.mark.parametrize(
    ("message", "item"),
    [
        pytest.param(f"ו{ASK}", like("שישי כמו אתמול"), id="quote-not-in-message"),
        pytest.param("שישי אותו דבר", like("שישי אותו דבר"), id="one-day-named"),
        pytest.param(
            "חמישי כמו חמישי",
            like("חמישי כמו חמישי", "thursday", "thursday"),
            id="like-itself",
        ),
        pytest.param(
            "שישי לא כמו חמישי",
            like("שישי לא כמו חמישי"),
            id="said-not-to-be-like-it",
        ),
        pytest.param(
            "שישי כמו שבת",
            like("שישי כמו שבת", "friday", "saturday"),
            id="no-row-for-the-day-to-copy",
        ),
    ],
)
async def test_a_reference_that_is_not_certain_writes_nothing_and_is_counted(
    rig: V2Rig, message: str, item: dict[str, Any]
) -> None:
    week(rig)
    before = await rig.salon.brain()
    turn = await rig.turn(message, named(item), says("רשמתי את השעות."))
    nothing_written(rig, turn)
    assert turn.refused == 1 and rig.proposals() == []
    assert (await rig.salon.brain())["hours"] == before["hours"]
    assert (turn.reply, turn.fallback) == (None, "ungrounded")


@pytest.mark.parametrize(
    ("message", "item"),
    [
        pytest.param(ASK, like(ASK, hedged=True), id="the-model-says-unsure"),
        pytest.param(f"נראה לי ש{ASK}", like(ASK), id="a-word-of-doubt"),
    ],
)
async def test_an_unsure_reference_writes_nothing(
    rig: V2Rig, message: str, item: dict[str, Any]
) -> None:
    week(rig)
    turn = await rig.turn(message, named(item), says("בסדר."))
    nothing_written(rig, turn)
    assert turn.refused == 0 and rig.proposals() == []


# --- A1: the day to change needs no row ----------------------------------------------


async def test_a_day_with_no_row_yet_is_suggested(rig: V2Rig) -> None:
    week(rig)
    message = "שבת כמו חמישי"
    turn = await rig.turn(message, named(like(message, "saturday")), says("בסדר."))
    assert (turn.suggestions, turn.refused) == (1, 0)
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": SATURDAY} | times("09:00", "19:00")


async def test_a_first_week_said_with_a_day_like_another_suggests_that_day(
    rig: V2Rig,
) -> None:
    said = "ראשון עד חמישי 9 עד 19"
    facts = [
        hours_fact(said, weekday, opens_at="9", closes_at="19")
        for weekday in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    ]
    message = f"{said}, ושישי כמו חמישי"
    turn = await rig.turn(
        message, named(like("ושישי כמו חמישי"), facts=facts), says("בסדר.")
    )
    assert (len(turn.changes), turn.suggestions, turn.refused) == (5, 1, 0)
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": FRIDAY} | times("09:00", "19:00")


# --- A2: nothing of the copied day left unrecorded ------------------------------------


@pytest.mark.parametrize(
    ("message", "said"),
    [
        pytest.param(
            "בחמישי סוגרים ב-5, ושישי כמו חמישי",
            hours_fact("בחמישי סוגרים ב-5", "thursday", closes_at="17"),
            id="inferred",
        ),
        pytest.param(
            "חמישי עוד משתנה. שישי כמו חמישי",
            hours_fact("חמישי עוד משתנה", "thursday", opens_at="9", closes_at="19")
            | {"hedged": True},
            id="doubted-and-equal-to-what-is-held",
        ),
    ],
)
async def test_no_copy_when_something_said_of_the_copied_day_was_not_recorded(
    rig: V2Rig, message: str, said: dict[str, Any]
) -> None:
    week(rig)
    turn = await rig.turn(
        message, named(like("שישי כמו חמישי"), facts=[said]), says("בסדר.")
    )
    assert (turn.changes, turn.suggestions, turn.reply) == ([], 0, "בסדר.")
    assert rig.proposals() == []


# --- A7: a copy writes no row, so nothing may say it was done -------------------------


@pytest.mark.parametrize(
    ("message", "item", "made"),
    [
        pytest.param(f"ו{ASK}", like("שישי כמו אתמול"), 0, id="refused"),
        pytest.param(ASK, like(ASK), 1, id="waiting"),
    ],
)
async def test_a_reply_that_says_it_copied_the_hours_is_refused(
    rig: V2Rig, message: str, item: dict[str, Any], made: int
) -> None:
    week(rig)
    turn = await rig.turn(message, named(item), says("העתקתי את השעות של חמישי לשישי."))
    assert turn.suggestions == made
    assert (turn.reply, turn.fallback) == (None, "ungrounded")


# --- A5: a day this message recorded is settled ---------------------------------------

SAID_AND_LIKE = "חמישי 9 עד 17, ושישי כמו חמישי"


async def test_a_waiting_value_that_differs_only_in_what_was_just_said_blocks_nothing(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, thursday_until("20:00"))
    said = hours_fact("חמישי 9 עד 17", "thursday", opens_at="9", closes_at="17")
    turn = await rig.turn(
        SAID_AND_LIKE,
        named(like("ושישי כמו חמישי"), facts=[said]),
        says("בסדר."),
    )
    assert (len(turn.changes), turn.suggestions, turn.refused) == (1, 1, 0)
    assert turn.reply == "בסדר."
    assert suggestions(rig)[-1]["fields"] == {"weekday": FRIDAY} | times(
        "09:00", "17:00"
    )


async def test_a_waiting_value_that_differs_in_something_not_said_still_blocks(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(
        rig,
        thursday_until("20:00", break_starts_at="13:00", break_ends_at="14:00"),
    )
    said = hours_fact("חמישי 9 עד 17", "thursday", opens_at="9", closes_at="17")
    turn = await rig.turn(
        SAID_AND_LIKE,
        named(like("ושישי כמו חמישי"), facts=[said]),
        says("בסדר."),
    )
    assert (len(turn.changes), turn.suggestions, turn.refused) == (1, 0, 1)
    assert turn.reply == f"{NOT_COPIED}\nבסדר."


async def test_a_day_that_is_already_the_same_adds_nothing(rig: V2Rig) -> None:
    seed(rig, THURSDAY)
    seed(rig, FRIDAY)
    turn = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    nothing_written(rig, turn)
    assert turn.refused == 0 and rig.proposals() == []


async def test_a_day_the_message_also_states_is_not_copied_over_it(
    rig: V2Rig,
) -> None:
    week(rig)
    message = "שישי כמו חמישי אבל סוגרים ב-15"
    said = hours_fact("סוגרים ב-15", "friday", closes_at="15")
    turn = await rig.turn(message, named(like(message), facts=[said]), says("בסדר."))
    assert (len(turn.changes), turn.suggestions, turn.refused) == (1, 0, 1)
    assert (await day(rig, FRIDAY))[2] == "15:00"


async def test_a_day_that_takes_a_day_which_is_itself_waiting_to_change_is_refused(
    rig: V2Rig,
) -> None:
    week(rig)
    seed(rig, SATURDAY, "10:00", "14:00")
    message = "שבת כמו שישי ושישי כמו חמישי"
    turn = await rig.turn(
        message,
        named(like("שבת כמו שישי", "saturday", "friday"), like("ושישי כמו חמישי")),
        says("בסדר."),
    )
    assert (turn.suggestions, turn.refused) == (1, 1)
    (waiting,) = suggestions(rig)
    assert waiting["fields"]["weekday"] == FRIDAY


async def test_a_copied_day_that_did_not_take_what_was_just_said_is_not_copied(
    rig: V2Rig,
) -> None:
    # Thursday is closed, so a lone closing time is refused: copying its old value
    # would offer Friday something other than what was just said of Thursday.
    seed(rig, THURSDAY, None)
    seed(rig, FRIDAY, "09:00", "13:00")
    message = "בחמישי סוגרים ב-17, ושישי כמו חמישי"
    said = hours_fact("בחמישי סוגרים ב-17", "thursday", closes_at="17")
    turn = await rig.turn(
        message, named(like("ושישי כמו חמישי"), facts=[said]), says("בסדר.")
    )
    nothing_written(rig, turn)
    assert turn.refused == 2 and rig.proposals() == []


# --- criterion 8: a closed or split day is copied and never offered -------------------


@pytest.mark.parametrize(
    ("thursday", "copied"),
    [
        pytest.param({"opens": None}, times(None, None), id="closed"),
        pytest.param(
            {"break_": ("13:00", "14:00")},
            times("09:00", "19:00", break_starts_at="13:00", break_ends_at="14:00"),
            id="split",
        ),
    ],
)
async def test_a_closed_or_split_day_waits_and_is_never_offered_in_chat(
    rig: V2Rig, thursday: dict[str, Any], copied: dict[str, Any]
) -> None:
    seed(rig, THURSDAY, **thursday)
    seed(rig, FRIDAY, "09:00", "13:00")
    turn = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert (turn.suggestions, turn.refused) == (1, 0)
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": FRIDAY} | copied
    assert target_of(rig) == ""


# --- what is copied, and from which value ---------------------------------------------


async def test_the_copied_days_note_stays_its_own(rig: V2Rig) -> None:
    seed(rig, THURSDAY, note="עד מאוחר")
    seed(rig, FRIDAY, "09:00", "13:00")
    turn = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert turn.suggestions == 1
    (waiting,) = suggestions(rig)
    assert waiting["fields"] == {"weekday": FRIDAY} | times("09:00", "19:00")


async def test_only_another_value_of_the_copied_day_stands_in_the_way(
    rig: V2Rig,
) -> None:
    seed(rig, FRIDAY, "09:00", "13:00")
    saturday = website(EntryKind.HOURS, weekday=SATURDAY, **times("10:00", "12:00"))
    # a Thursday value that waits and is, by now, what the Brain holds
    await wait_for(rig, saturday, thursday_until("19:00"))
    seed(rig, THURSDAY)
    assert len(suggestions(rig)) == 2
    turn = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert (turn.suggestions, turn.refused) == (1, 0)
    assert suggestions(rig)[-1]["fields"]["weekday"] == FRIDAY


async def test_two_days_named_for_one_day_copy_neither(rig: V2Rig) -> None:
    week(rig)
    seed(rig, SATURDAY, "10:00", "14:00")
    message = "שישי כמו חמישי, שישי כמו שבת"
    turn = await rig.turn(
        message,
        named(like("שישי כמו חמישי"), like("שישי כמו שבת", "friday", "saturday")),
        says("בסדר."),
    )
    nothing_written(rig, turn)
    assert turn.refused == 1 and rig.proposals() == []


# --- A4: a value waits for the copied day: code closes it -----------------------------


def offered_line(turn: InterviewTurn) -> str:
    """The line of a reply that is code's sentence and line, and nothing else."""
    assert turn.reply is not None
    sentence, line = turn.reply.split("\n")
    assert sentence == NOT_COPIED
    assert (turn.asked, turn.fallback) == (None, None)
    return line


async def test_a_waiting_value_of_the_copied_day_is_closed_by_code_alone(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, PRICE_WAITING, thursday_until("20:00"))
    turn = await rig.turn(ASK, named(like(ASK)))
    nothing_written(rig, turn)
    assert turn.refused == 1
    assert reply_requests(rig) == []  # no model wrote a word of it
    line = offered_line(turn)
    assert line.startswith("חמישי: ") and line.endswith(WORDS.ask)

    yes = await rig.turn("כן", says("בסדר."), after_turn=turn.turn)
    assert yes.reply is not None
    assert yes.reply.startswith(WORDS.approved.split("{}")[0])
    assert (await day(rig, THURSDAY))[2] == "20:00"
    assert (await day(rig, FRIDAY))[2] == "13:00"
    assert [s["status"] for s in suggestions(rig)] == ["proposed", "approved"]

    again = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert (again.suggestions, again.refused) == (1, 0)
    assert suggestions(rig)[-1]["fields"] == {"weekday": FRIDAY} | times(
        "09:00", "20:00"
    )


async def test_without_a_reference_the_oldest_suggestion_is_still_offered_first(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, PRICE_WAITING, thursday_until("20:00"))
    await rig.turn("שלום", named(), says("בסדר."))
    assert target_of(rig).startswith("פן: ")


async def test_a_cooled_waiting_value_leaves_the_sentence_and_the_reply(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, PRICE_WAITING, thursday_until("20:00"))
    first = await rig.turn(ASK, named(like(ASK)))
    assert offered_line(first).startswith("חמישי: ")
    again = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert again.reply == f"{NOT_COPIED}\nבסדר."
    assert target_of(rig) == ""  # no other offer either


async def test_several_copies_refused_for_one_reason_get_one_sentence(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, thursday_until("20:00"))
    message = "שבת ושישי כמו חמישי"
    turn = await rig.turn(
        message,
        named(like(message, "saturday"), like("ושישי כמו חמישי")),
    )
    assert turn.refused == 2 and turn.reply is not None
    sentence, line = turn.reply.split("\n")
    assert sentence == NOT_COPIED.replace("שישי", "שבת")
    assert line.startswith("חמישי: ")


async def test_a_reply_refused_after_the_sentence_leaves_the_sentence(
    rig: V2Rig,
) -> None:
    week(rig)
    await wait_for(rig, thursday_until("20:00"), thursday_until("21:00", site="o.il"))
    turn = await rig.turn(ASK, named(like(ASK)), says("רשמתי את השעות."))
    assert (turn.reply, turn.fallback, turn.asked) == (NOT_COPIED, None, None)


@pytest.mark.parametrize(
    "made",
    [
        # a break is not confirmable: not eligible, so no preference
        pytest.param(
            [thursday_until("19:00", break_starts_at="13:00", break_ends_at="14:00")],
            id="not-eligible",
        ),
        # two that differ: neither is eligible, and two give no preference
        pytest.param(
            [thursday_until("20:00"), thursday_until("21:00", site="other.example")],
            id="two-of-them",
        ),
    ],
)
async def test_a_waiting_value_that_cannot_be_offered_gets_no_offer_at_all(
    rig: V2Rig, made: list[Suggestion]
) -> None:
    week(rig)
    await wait_for(rig, PRICE_WAITING, *made)
    turn = await rig.turn(ASK, named(like(ASK)), says("בסדר."))
    assert (turn.suggestions, turn.refused) == (0, 1)
    assert turn.reply == f"{NOT_COPIED}\nבסדר."
    assert target_of(rig) == ""
