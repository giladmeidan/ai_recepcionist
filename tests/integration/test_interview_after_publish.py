"""T370, criteria 1 to 6: after a publish the setup still takes a change, in the draft
only; what was not recorded is kept by name; a change that starts later waits. A
throwaway database, a scripted model and a fixed clock; v1 and v2."""

import datetime
import json
import uuid
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.onboarding import interview
from aibos_api.modules.onboarding.agent import run_turn_v2
from aibos_api.modules.onboarding.messages import InterviewTurn, read_interview

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import http, salon
from tests.integration.test_businesses import throwaway
from tests.integration.test_interview import (
    WEEK,
    WEEK_FACTS,
    Rig,
    asked,
    extracted,
    fact,
    rig,
    throwaway_db,
)
from tests.integration.test_interview_one_off import hours
from tests.integration.test_owner_changes import compiled
from tests.integration.test_snapshots import fill
from tests.support.publishable import publish_over_http

__all__ = ["http", "rig", "salon", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

NOW = datetime.datetime(2027, 1, 1, 10, tzinfo=datetime.UTC)
FRIDAY = "מעכשיו בשישי 9-12"
FRIDAY_FACT = fact("hours", FRIDAY, weekday="friday", opens_at="9", closes_at="12")
LATER = "מהחודש הבא סוגרים ב-18:00"
NO_MORE: dict[str, list[Any]] = {
    "facts": [],
    "nones": [],
    "set_aside": [],
    "like_days": [],
}


@pytest.fixture(autouse=True)
def january(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(interview, "utc_now", lambda: NOW)


async def stored(rig: Rig) -> InterviewTurn:
    """The newest turn, as a page opened now reads it."""
    async with rig.scope()() as session:
        return (await read_interview(session, rig.salon.id)).turns[-1]


def left(turn: InterviewTurn) -> list[tuple[str, str | None, list[str], str]]:
    return [(x.kind.value, x.name, x.fields, x.reason) for x in turn.left_out]


def waiting(rig: Rig) -> list[dict[str, Any]]:
    return [
        json.loads(row)
        for row in rig.salon.target.sql(
            "select json_build_object('suggested', suggested, 'quote', quote) "
            f"from public.proposals where business_id = '{rig.salon.id}' "
            "and status = 'proposed' order by suggested ->> 'weekday'"
        )
    ]


async def test_a_change_after_a_publish_is_in_the_draft_and_not_in_the_live_version(
    rig: Rig,
) -> None:
    fill(rig.salon.target, rig.salon.id)
    await rig.chapter("ready")
    await publish_over_http(rig.salon.call, simulated=rig.salon.simulate, ok=200)
    live = (
        "select document::text from public.snapshots "
        f"where business_id = '{rig.salon.id}'"
    )
    published = rig.salon.target.sql(live)
    draft = await compiled(rig.salon, rig.sessions)
    turn = await rig.turn(
        "תספורת ילדים 70",
        extracted(
            [
                fact(
                    "service",
                    "תספורת ילדים 70",
                    name="תספורת ילדים",
                    price_kind="fixed",
                    price_amount="70",
                )
            ]
        ),
    )
    assert len(turn.changes) == 1
    assert await compiled(rig.salon, rig.sessions) != draft
    assert published and rig.salon.target.sql(live) == published
    shown = (await rig.salon.call("GET", "/snapshots/live", ok=200)).json()
    assert shown["live"]["version"] == 1


@pytest.mark.parametrize("chapter", ["review", "ready"])
async def test_a_change_in_the_last_steps_is_recorded_with_its_undo_and_no_reply_call(
    rig: Rig, chapter: str
) -> None:
    await rig.turn(WEEK, extracted(WEEK_FACTS), asked())
    before = await compiled(rig.salon, rig.sessions)
    await rig.chapter(chapter)
    calls = len(rig.model.requests)
    turn = await rig.turn(FRIDAY, extracted([FRIDAY_FACT]))
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, "chapter_done")
    assert len(rig.model.requests) == calls + 1  # the reading, and no question
    (change,) = turn.changes
    assert hours(rig, "weekday = 5")[0]["closes"] == "12:00"
    undone = await rig.salon.call("POST", f"/brain/changes/{change.change_id}/undo")
    assert undone.status_code == 204, undone.text
    assert await compiled(rig.salon, rig.sessions) == before


async def test_what_was_not_recorded_is_listed_live_and_after_a_reload(
    rig: Rig,
) -> None:
    await rig.chapter("ready")
    text = "תספורת 120, נמשכת קצת. ועל פן לשיער ארוך אנחנו נראה לי 90"
    turn = await rig.turn(
        text,
        extracted(
            [
                fact("service", "נראה לי 90", name="פן", price_amount="90"),
                fact(
                    "service",
                    "תספורת 120",
                    name="תספורת",
                    price_kind="fixed",
                    price_amount="120",
                    duration_minutes="קצת",
                ),
            ]
        ),
    )
    expected = [
        ("service", "פן", ["price_amount"], "unsure"),
        ("service", "תספורת", ["duration_minutes"], "unclear"),
    ]
    assert left(turn) == expected and turn.refused == 1 and len(turn.changes) == 1
    assert left(await stored(rig)) == expected


async def test_a_refusal_of_the_write_is_listed_by_name(rig: Rig) -> None:
    await rig.chapter("ready")
    text = "תספורת 45 דקות"
    for name in ("תספורת", "תספורת "):
        rig.salon.target.sql(
            "insert into public.services (business_id, name) values "
            f"('{rig.salon.id}', '{name.strip()}{'' if name == 'תספורת' else '!'}')"
        )
    long = "א" * 201
    turn = await rig.turn(
        text,
        extracted([fact("service", text, name=long, duration_minutes="45")]),
    )
    assert not turn.changes and turn.refused == 1
    ((kind, shown, _, reason),) = left(turn)
    assert (kind, reason) == ("service", "unclear") and shown == "א" * 80


async def test_a_turn_from_before_the_list_keeps_its_count(rig: Rig) -> None:
    await rig.chapter("ready")
    await rig.turn(
        "בשישי", extracted([fact("hours", "בשישי", weekday="friday", opens_at="בוקר")])
    )
    rig.salon.target.sql(
        "update public.onboarding_messages set left_out = null "
        f"where business_id = '{rig.salon.id}'"
    )
    turn = await stored(rig)
    assert turn.refused == 1 and turn.left_out == []


async def test_a_lasting_change_that_starts_later_only_waits(rig: Rig) -> None:
    await rig.turn(WEEK, extracted(WEEK_FACTS), asked())
    week = hours(rig, "weekday is not null")
    await rig.chapter("ready")
    days = ("sunday", "monday", "saturday")
    turn = await rig.turn(
        LATER,
        extracted([fact("hours", LATER, weekday=d, closes_at="18") for d in days]),
    )
    assert hours(rig, "weekday is not null") == week and not turn.changes
    assert turn.suggestions == 2
    found = waiting(rig)
    assert [w["suggested"]["weekday"] for w in found] == [0, 1]
    assert {w["quote"] for w in found} == {LATER}
    # completed from the day the Brain holds; a day it does not hold is listed
    assert (found[0]["suggested"]["opens_at"], found[0]["suggested"]["closes_at"]) == (
        "09:00",
        "18:00",
    )
    assert left(turn) == [("hours", "saturday", ["closes_at"], "later")]


async def test_a_start_the_model_read_as_a_one_off_day_writes_no_date(rig: Rig) -> None:
    await rig.chapter("ready")
    text = "החל מ-1.2 פתוחים 10-18"
    day = {
        "on_date": "02-01",
        "is_closed": False,
        "opens_at": "10",
        "closes_at": "18",
        "break_starts_at": None,
        "break_ends_at": None,
        "quote": text,
        "hedged": False,
    }
    turn = await rig.turn(text, extracted(dates=[day]))
    assert hours(rig, "on_date is not null") == [] and not turn.changes
    assert [(x.name, x.reason) for x in turn.left_out] == [("2027-02-01", "later")]


async def test_a_later_closing_hour_keeps_only_a_break_that_still_fits(
    rig: Rig,
) -> None:
    rig.salon.target.sql(
        "insert into public.business_hours (business_id, weekday, opens_at, closes_at, "
        f"break_starts_at, break_ends_at) values ('{rig.salon.id}', 0, '09:00', "
        f"'19:00', '13:00', '14:00'), ('{rig.salon.id}', 1, '09:00', '19:00', "
        "'17:30', '18:30')"
    )
    await rig.chapter("ready")
    days = ("sunday", "monday")
    turn = await rig.turn(
        LATER,
        extracted([fact("hours", LATER, weekday=d, closes_at="18") for d in days]),
    )
    assert turn.suggestions == 2 and turn.suggestions_later
    assert [
        (w["suggested"]["closes_at"], w["suggested"]["break_starts_at"])
        for w in waiting(rig)
    ] == [("18:00", "13:00"), ("18:00", None)]


@pytest.mark.parametrize(
    ("chapter", "published", "closes"),
    [
        ("ready", False, "18:00"),
        ("review", False, "18:00"),
        ("hours", True, "18:00"),
        ("hours", False, "17:00"),  # a chapter that asks, before the first publish
    ],
)
async def test_a_closing_hour_alone_changes_the_day_the_brain_has(
    rig: Rig, chapter: str, published: bool, closes: str
) -> None:
    fill(rig.salon.target, rig.salon.id)
    if published:
        await rig.chapter("ready")
        await publish_over_http(rig.salon.call, simulated=rig.salon.simulate, ok=200)
    await rig.chapter(chapter)
    text = "בחמישי אנחנו סוגרים עכשיו ב-18:00"
    said = fact("hours", text, weekday="thursday", closes_at="18:00")
    turn = await rig.turn(text, extracted([said]), asked())
    (day,) = hours(rig, "weekday = 4")
    assert (day["opens"], day["closes"]) == ("09:00", closes)
    assert len(turn.changes) == (closes == "18:00")
    assert left(turn) == (
        [] if closes == "18:00" else [("hours", "thursday", ["closes_at"], "unclear")]
    )


async def test_a_price_from_is_not_a_start(rig: Rig) -> None:
    await rig.chapter("ready")
    text = "פן החל מ-90"
    turn = await rig.turn(
        text,
        extracted(
            [fact("service", text, name="פן", price_kind="from", price_amount="90")]
        ),
    )
    assert len(turn.changes) == 1 and not turn.suggestions and not turn.left_out


async def test_a_message_with_nothing_in_it_records_and_lists_nothing(rig: Rig) -> None:
    await rig.chapter("ready")
    turn = await rig.turn("תודה רבה", extracted())
    assert (turn.state, turn.fallback) == ("replied", "chapter_done")
    assert not (turn.changes or turn.nones or turn.suggestions or turn.refused)
    assert not turn.left_out


async def test_v2_does_the_same_in_the_last_step(rig: Rig) -> None:
    await rig.chapter("ready")
    rig.model.add(
        scripted_reply(
            json.dumps(
                {
                    **NO_MORE,
                    "facts": [
                        fact("service", "פן נראה לי 90", name="פן", price_amount="90")
                    ],
                },
                ensure_ascii=False,
            )
        )
    )
    turn = await run_turn_v2(
        rig.scope(),
        rig.model,
        salon_catalog(),
        rig.salon.id,
        uuid.uuid4(),
        "פן נראה לי 90",
        cap=None,
    )
    assert turn.fallback == "chapter_done"
    assert left(turn) == [("service", "פן", ["price_amount"], "unsure")]
