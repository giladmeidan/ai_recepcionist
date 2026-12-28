"""T236 on the v2 turn, a throwaway database and a scripted model: a change of one end
of a day is completed from the Brain (rule 1, the owner's Q1), and everything that is
not certain fails closed (rule 4). The model names what changed; code reads the rest of
the day under the write lock. The v1 turn, and every other writer of hours, are as
before."""

import datetime
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.models import EntryKind, Source
from aibos_api.modules.onboarding import agent, interview
from aibos_api.modules.onboarding.messages import InterviewTurn
from aibos_api.modules.proposals.suggest import DateKind, Suggestion
from pydantic import ValidationError

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import Rig, asked, extracted, fact
from tests.integration.test_interview_v2 import V2Rig, reply_requests, says, text_of
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t236p_"

SUNDAY, THURSDAY, FRIDAY, SATURDAY = 0, 4, 5, 6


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


def _sql(value: str | None) -> str:
    return "null" if value is None else f"'{value}'"


def seed(
    rig: Rig,
    weekday: int,
    opens: str | None = "09:00",
    closes: str | None = "19:00",
    *,
    break_: tuple[str, str] | None = None,
    note: str | None = None,
) -> None:
    """One weekly day in the Brain; no `opens`: a closed one."""
    starts, ends = break_ or (None, None)
    if opens is None:
        closes = None
    rig.salon.target.sql(
        "insert into public.business_hours (business_id, weekday, is_closed, "
        "opens_at, closes_at, break_starts_at, break_ends_at, note) values "
        f"('{rig.salon.id}', {weekday}, {'true' if opens is None else 'false'}, "
        f"{_sql(opens)}, {_sql(closes)}, {_sql(starts)}, {_sql(ends)}, {_sql(note)})"
    )


async def day(rig: Rig, weekday: int) -> tuple[Any, ...]:
    """`(is_closed, opens_at, closes_at, break_starts_at, break_ends_at, note)`."""
    (row,) = [h for h in (await rig.salon.brain())["hours"] if h["weekday"] == weekday]
    return tuple(
        row[name]
        for name in (
            "is_closed",
            "opens_at",
            "closes_at",
            "break_starts_at",
            "break_ends_at",
            "note",
        )
    )


def hours_fact(quote: str, weekday: str, **times: str) -> dict[str, Any]:
    return fact("hours", quote, weekday=weekday, **times)


def waiting(rig: Rig) -> list[dict[str, Any]]:
    return [p for p in rig.proposals() if p["status"] == "proposed"]


def nothing_written(rig: Rig, turn: InterviewTurn) -> None:
    assert (turn.changes, turn.nones, turn.suggestions) == ([], [], 0)
    assert rig.proposals() == []


# --- criteria 1 and 2: a partial change completes from the Brain ----------------------

EARLY = "בחמישי סוגרים ב-17:00"


@pytest.mark.parametrize(
    ("quote", "times", "after"),
    [
        (EARLY, {"closes_at": "17:00"}, ("09:00", "17:00", "13:00", "14:00")),
        (
            "בחמישי פותחים ב-10",
            {"opens_at": "10"},
            ("10:00", "19:00", "13:00", "14:00"),
        ),
        (
            "בחמישי ההפסקה מ-12 עד 15",
            {"break_starts_at": "12", "break_ends_at": "15"},
            ("09:00", "19:00", "12:00", "15:00"),
        ),
    ],
)
async def test_one_end_of_a_day_is_recorded_as_the_owners_and_undo_restores_it(
    rig: V2Rig, quote: str, times: dict[str, str], after: tuple[str, ...]
) -> None:
    seed(rig, THURSDAY, break_=("13:00", "14:00"), note="בתיאום")
    before = await day(rig, THURSDAY)
    turn = await rig.turn(
        quote, extracted([hours_fact(quote, "thursday", **times)]), says("בסדר.")
    )
    assert (turn.state, turn.refused, turn.suggestions) == ("replied", 0, 0)
    # the rest of the day stays, the break and the note included
    assert await day(rig, THURSDAY) == (False, *after, "בתיאום")
    (row,) = rig.proposals()
    assert (row["source"], row["status"], row["quote"]) == ("owner", "approved", quote)
    (change,) = turn.changes
    assert change.after is not None and change.after["source"] == "owner"
    undone = await rig.salon.call("POST", f"/brain/changes/{change.change_id}/undo")
    assert undone.status_code == 204, undone.text
    assert await day(rig, THURSDAY) == before


async def test_the_reply_is_told_the_day_as_it_is_now_and_marks_only_the_change(
    rig: V2Rig,
) -> None:
    seed(rig, THURSDAY)
    await rig.turn(
        EARLY,
        extracted([hours_fact(EARLY, "thursday", closes_at="17:00")]),
        says("בסדר."),
    )
    (request,) = reply_requests(rig)
    told = text_of(request)
    assert "closes_at: 17:00 (was: 19:00)" in told
    assert "opens_at: 09:00" in told and "opens_at: 09:00 (was" not in told


async def test_one_closing_time_for_the_whole_week_moves_the_open_days_only(
    rig: V2Rig,
) -> None:
    for weekday in range(SATURDAY):
        seed(rig, weekday)
    seed(rig, SATURDAY, None)
    quote = "כל השבוע סוגרים ב-18"
    names = [
        "sunday",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
    ]
    turn = await rig.turn(
        quote,
        extracted([hours_fact(quote, name, closes_at="18") for name in names]),
        says("בסדר."),
    )
    assert (turn.refused, turn.suggestions) == (1, 0)
    assert len(turn.changes) == 6 and len({c.change_id for c in turn.changes}) == 1
    for weekday in range(SATURDAY):
        assert await day(rig, weekday) == (False, "09:00", "18:00", None, None, None)
    assert (await day(rig, SATURDAY))[0] is True


# --- criterion 3: not certain, nothing written, counted -------------------------------


@pytest.mark.parametrize(
    ("weekday", "seeded", "quote", "times"),
    [
        pytest.param(THURSDAY, None, EARLY, {"closes_at": "17:00"}, id="no-row"),
        pytest.param(
            SATURDAY,
            {"opens": None},
            "בשבת סוגרים ב-17",
            {"closes_at": "17"},
            id="closed-day",
        ),
        pytest.param(
            THURSDAY,
            {},
            "בחמישי סוגרים ב-8",
            {"closes_at": "8"},
            id="closes-before-it-opens",
        ),
        pytest.param(
            THURSDAY,
            {"break_": ("13:00", "14:00")},
            "בחמישי סוגרים ב-13",
            {"closes_at": "13"},
            id="break-left-outside",
        ),
        pytest.param(
            THURSDAY,
            {"break_": ("13:00", "14:00")},
            "בחמישי ההפסקה נגמרת ב-15",
            {"break_ends_at": "15"},
            id="one-end-of-a-break",
        ),
    ],
)
async def test_a_partial_change_that_is_not_certain_writes_nothing_and_is_counted(
    rig: V2Rig,
    weekday: int,
    seeded: dict[str, Any] | None,
    quote: str,
    times: dict[str, str],
) -> None:
    if seeded is not None:
        seed(rig, weekday, **seeded)
    before = await rig.salon.brain()
    name = {THURSDAY: "thursday", SATURDAY: "saturday"}[weekday]
    turn = await rig.turn(
        quote,
        extracted([hours_fact(quote, name, **times)]),
        says("רשמתי את השעות."),
    )
    nothing_written(rig, turn)
    assert turn.refused == 1
    assert (await rig.salon.brain())["hours"] == before["hours"]
    # the reply may not claim a record: no row backs it
    assert (turn.reply, turn.fallback) == (None, "ungrounded")


async def test_an_unsure_partial_change_writes_nothing(rig: V2Rig) -> None:
    seed(rig, THURSDAY)
    quote = "נראה לי שבחמישי סוגרים ב-17"
    turn = await rig.turn(
        quote,
        extracted([hours_fact(quote, "thursday", closes_at="17")]),
        says("בסדר."),
    )
    nothing_written(rig, turn)
    assert turn.refused == 0
    assert (await day(rig, THURSDAY))[2] == "19:00"


async def test_the_other_days_of_the_same_message_are_still_written(
    rig: V2Rig,
) -> None:
    seed(rig, THURSDAY)
    quote = "בחמישי ובשישי סוגרים ב-17"
    turn = await rig.turn(
        quote,
        extracted(
            [
                hours_fact(quote, "thursday", closes_at="17"),
                hours_fact(quote, "friday", closes_at="17"),  # no row for Friday
            ]
        ),
        says("בסדר."),
    )
    assert (len(turn.changes), turn.refused, turn.suggestions) == (1, 1, 0)
    assert (await day(rig, THURSDAY))[2] == "17:00"


# --- criteria 4 and 5: an echoed value, and the window --------------------------------


async def test_an_opening_time_echoed_from_the_brain_is_not_part_of_the_fact(
    rig: V2Rig,
) -> None:
    seed(rig, THURSDAY, break_=("13:00", "14:00"), note="בתיאום")
    await rig.turn("בחמישי פותחים ב-9", extracted(), says("בסדר."))  # "9" is said
    quote = "ב-17"
    echo = hours_fact(quote, "thursday", opens_at="09:00", closes_at="17:00")
    turn = await rig.turn(f"בחמישי סוגרים {quote}", extracted([echo]), says("בסדר."))
    assert (turn.refused, turn.suggestions, len(turn.changes)) == (0, 0, 1)
    assert await day(rig, THURSDAY) == (
        False,
        "09:00",
        "17:00",
        "13:00",
        "14:00",
        "בתיאום",
    )


async def test_the_merge_reads_the_day_under_the_write_lock_not_the_first_read(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(rig, THURSDAY)
    real = interview.write_whole

    async def write_after_a_change(*args: Any) -> None:
        rig.salon.target.sql(
            "update public.business_hours set opens_at = '10:00' "
            f"where business_id = '{rig.salon.id}' and weekday = {THURSDAY}"
        )
        await real(*args)

    monkeypatch.setattr(agent, "write_whole", write_after_a_change)
    echo = hours_fact("ב-17", "thursday", opens_at="09:00", closes_at="17:00")
    turn = await rig.turn("בחמישי סוגרים ב-17", extracted([echo]), says("בסדר."))
    assert (turn.refused, len(turn.changes)) == (0, 1)
    assert await day(rig, THURSDAY) == (False, "10:00", "17:00", None, None, None)


async def test_a_time_said_for_thursday_and_returned_as_fridays_is_still_dropped(
    rig: V2Rig,
) -> None:
    seed(rig, THURSDAY)
    seed(rig, FRIDAY, "09:00", "13:00")
    first = hours_fact("בחמישי סוגרים ב-17", "thursday", closes_at="17")
    await rig.turn("בחמישי סוגרים ב-17", extracted([first]), says("בסדר."))
    copied = hours_fact("שישי כמו חמישי", "friday", opens_at="9", closes_at="17")
    turn = await rig.turn("ושישי כמו חמישי", extracted([copied]), says("בסדר."))
    assert (turn.changes, turn.suggestions, turn.refused) == ([], 0, 0)
    assert await day(rig, FRIDAY) == (False, "09:00", "13:00", None, None, None)


# --- criterion 10: v1, and every other writer of hours, as before ---------------------


async def test_the_v1_turn_still_refuses_a_lone_closing_time(
    salon: Salon, sessions: SessionFactory
) -> None:
    rig = Rig(salon, sessions)
    seed(rig, THURSDAY)
    turn = await rig.turn(
        EARLY,
        extracted([hours_fact(EARLY, "thursday", closes_at="17:00")]),
        asked(),
    )
    nothing_written(rig, turn)
    assert turn.refused == 1
    assert (await day(rig, THURSDAY))[2] == "19:00"


def test_a_websites_lone_closing_time_is_still_refused() -> None:
    with pytest.raises(ValidationError):
        Suggestion(
            kind=EntryKind.HOURS,
            fields={"weekday": THURSDAY, "closes_at": "17:00"},
            source=Source.WEBSITE,
            source_name="dana-salon.example",
            source_date=datetime.date(2026, 12, 4),
            source_date_kind=DateKind.READ,
        )


# --- A3: the reply reads its doubted numbers from the extraction as it came ---------


async def test_a_doubted_number_stays_doubted_after_its_echo_is_taken_out(
    rig: V2Rig,
) -> None:
    """S4: "פן נראה לי 90, אבדוק" with the Brain's 120 copied into the fact. Once the
    echo is taken out nothing is left of the fact; 90 must still be a number the reply
    may not say."""
    rig.salon.target.sql(
        "insert into public.services (business_id, name, price_kind, price_amount) "
        f"values ('{rig.salon.id}', 'פן', 'fixed', 120)"
    )
    doubted = "פן נראה לי 90, אבדוק"
    said = fact("service", doubted, name="פן", price_kind="fixed", price_amount="120")
    turn = await rig.turn(doubted, extracted([said]), says("פן עולה 90."))
    nothing_written(rig, turn)
    assert (turn.reply, turn.fallback) == (None, "ungrounded")
