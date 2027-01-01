"""T364, criteria 1 to 9: a one-off day is a dated row of the opening hours, and an
extra charge is in its treatment's description. A throwaway database, a scripted model
and a fixed clock."""

import datetime
import json
from typing import Any

import pytest
from aibos_api.modules.onboarding import interview
from aibos_api.modules.onboarding.messages import InterviewTurn

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import http, salon
from tests.integration.test_businesses import throwaway
from tests.integration.test_interview import (
    MESSAGES,
    WEEK,
    WEEK_FACTS,
    Rig,
    asked,
    extracted,
    fact,
    rig,
    throwaway_db,
)
from tests.integration.test_owner_changes import compiled

__all__ = ["http", "rig", "salon", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

# 24 December 2026 is a Thursday, 25 a Friday and 26 a Saturday.
DECEMBER = datetime.datetime(2026, 12, 20, 10, tzinfo=datetime.UTC)
EARLY = "ב-24 בדצמבר סוגרים ב-14:00"
LONG = "תוספת 50 ש״ח לשיער ארוך"


@pytest.fixture(autouse=True)
def december(monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, DECEMBER)


def at(monkeypatch: pytest.MonkeyPatch, now: datetime.datetime) -> None:
    monkeypatch.setattr(interview, "utc_now", lambda: now)


def day(on_date: str | None, quote: str, **given: Any) -> dict[str, Any]:
    return {
        "on_date": on_date,
        "is_closed": False,
        "opens_at": None,
        "closes_at": None,
        "break_starts_at": None,
        "break_ends_at": None,
        "quote": quote,
        "hedged": False,
        **given,
    }


def charge(service: str | None, quote: str) -> dict[str, Any]:
    return {"service": service, "quote": quote, "hedged": False}


def hours(rig: Rig, where: str) -> list[dict[str, Any]]:
    return [
        json.loads(row)
        for row in rig.salon.target.sql(
            "select row_to_json(h) from (select weekday, on_date, is_closed, "
            "to_char(opens_at, 'HH24:MI') as opens, to_char(closes_at, 'HH24:MI') as "
            "closes, to_char(break_starts_at, 'HH24:MI') as rest, source "
            f"from public.business_hours where business_id = '{rig.salon.id}' "
            f"and {where} order by on_date, weekday) h"
        )
    ]


def services(rig: Rig) -> list[dict[str, Any]]:
    return [
        json.loads(row)
        for row in rig.salon.target.sql(
            "select row_to_json(s) from (select name, description, price_kind, "
            "price_amount, duration_minutes from public.services "
            f"where business_id = '{rig.salon.id}' order by name) s"
        )
    ]


async def with_week(rig: Rig) -> list[dict[str, Any]]:
    await rig.turn(WEEK, extracted(WEEK_FACTS), asked())
    return hours(rig, "weekday is not null")


def seed_services(rig: Rig, *rows: tuple[str, str | None]) -> None:
    for name, description in rows:
        said = "null" if description is None else f"'{description}'"
        rig.salon.target.sql(
            "insert into public.services (business_id, name, description, price_kind, "
            f"price_amount, duration_minutes) values ('{rig.salon.id}', '{name}', "
            f"{said}, 'fixed', 250, 90)"
        )


def follow_up(turn: InterviewTurn) -> str | None:
    assert (turn.state, turn.reply) == ("replied", None), turn.failure_code
    assert turn.fallback == interview.FOLLOW_UP
    return turn.asked


async def test_an_early_closing_is_a_special_day_and_the_week_stays(rig: Rig) -> None:
    week = await with_week(rig)
    before = await compiled(rig.salon, rig.sessions)
    turn = await rig.turn(
        EARLY, extracted(dates=[day("12-24", EARLY, closes_at="14:00")]), asked()
    )
    assert turn.fallback is None and len(turn.changes) == 1
    assert hours(rig, "on_date is not null") == [
        {
            "weekday": None,
            "on_date": "2026-12-24",
            "is_closed": False,
            "opens": "09:00",
            "closes": "14:00",
            "rest": None,
            "source": "owner",
        }
    ]
    assert hours(rig, "weekday is not null") == week
    # Criterion 9: what a publish would store holds the day.
    draft = json.loads(await compiled(rig.salon, rig.sessions))
    (dated,) = draft["hours"]["dates"]
    assert (dated["date"], dated["opens_at"], dated["closes_at"]) == (
        "2026-12-24",
        "09:00",
        "14:00",
    )
    # Said again with another hour: the same row, completed from itself.
    later = "ב-24 בדצמבר סוגרים בעצם ב-15:00"
    await rig.turn(
        later, extracted(dates=[day("12-24", later, closes_at="15:00")]), asked()
    )
    (row,) = hours(rig, "on_date is not null")
    assert (row["opens"], row["closes"]) == ("09:00", "15:00")
    # Criterion 8: newest first, each undo takes its own change back.
    for change in (await rig_changes(rig))[::-1][:2]:
        undone = await rig.salon.call("POST", f"/brain/changes/{change}/undo")
        assert undone.status_code == 204, undone.text
    assert await compiled(rig.salon, rig.sessions) == before


async def rig_changes(rig: Rig) -> list[str]:
    seen: list[str] = []
    for row in rig.proposals():
        if row["change_id"] not in seen:
            seen.append(row["change_id"])
    return seen


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # 23:30 on 2 January in Israel, and half an hour into the 4th.
        (datetime.datetime(2027, 1, 2, 21, 30, tzinfo=datetime.UTC), "2027-01-03"),
        (datetime.datetime(2027, 1, 3, 21, 30, tzinfo=datetime.UTC), "2027-01-03"),
        (datetime.datetime(2027, 1, 3, 22, 30, tzinfo=datetime.UTC), "2028-01-03"),
    ],
)
async def test_the_year_is_read_in_the_businesss_own_time_zone(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    now: datetime.datetime,
    expected: str,
) -> None:
    at(monkeypatch, now)
    text = "ב-3 בינואר סגור"
    await rig.turn(text, extracted(dates=[day("01-03", text, is_closed=True)]), asked())
    (row,) = hours(rig, "true")
    assert (row["on_date"], row["is_closed"]) == (expected, True)


async def test_a_day_with_nothing_to_complete_it_is_asked_about_once(rig: Rig) -> None:
    """Criterion 3: no regular hours, then a closed weekday (Saturday, 26.12)."""
    said = extracted(dates=[day("12-24", EARLY, closes_at="14:00")])
    assert follow_up(await rig.turn(EARLY, said)) == "clarify.date"
    assert hours(rig, "true") == [] and rig.proposals() == []
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert view["open_question"]["requirement"] == "clarify.date"
    # Still unclear: counted, and the interview goes on.
    again = await rig.turn(EARLY, said, asked())
    assert (again.asked, again.fallback, again.refused) == ("location.city", None, 1)
    # The model is told what the owner is answering.
    told = [r for r in rig.model.requests if r.purpose == "interview_extract"]
    assert "one day that is closed or has other hours" in str(told[-1].messages)
    saturday = "ב-26 בדצמבר סוגרים ב-14:00"
    closed = fact("hours", "בשבת סגור", weekday="saturday", is_closed="true")
    await rig.turn("בשבת סגור", extracted([closed]), asked())
    turn = await rig.turn(
        saturday, extracted(dates=[day("12-26", saturday, closes_at="14:00")])
    )
    assert follow_up(turn) == "clarify.date"
    assert hours(rig, "on_date is not null") == []


async def test_the_answer_to_the_follow_up_is_stored(rig: Rig) -> None:
    await with_week(rig)
    text = "בערב חג סוגרים מוקדם"
    turn = await rig.turn(text, extracted(dates=[day(None, text)]))
    assert follow_up(turn) == "clarify.date"
    answer = "24.12, 9:00 עד 13:00"
    turn = await rig.turn(
        answer,
        extracted(dates=[day("12-24", answer, opens_at="09:00", closes_at="13:00")]),
        asked(),
    )
    assert (turn.fallback, turn.asked) == (None, "location.city")
    (row,) = hours(rig, "on_date is not null")
    assert (row["opens"], row["closes"]) == ("09:00", "13:00")


async def test_a_week_and_a_special_day_in_one_message(rig: Rig) -> None:
    text = f"{WEEK}, {EARLY}, וב-25 בדצמבר סגור"
    turn = await rig.turn(
        text,
        extracted(
            WEEK_FACTS,
            dates=[
                day("12-24", EARLY, closes_at="14:00"),
                day("12-25", "ב-25 בדצמבר סגור", is_closed=True),
            ],
        ),
        asked(),
    )
    assert len(turn.changes) == 8 and turn.refused == 0
    assert len(hours(rig, "weekday is not null")) == 6
    assert [(r["on_date"], r["opens"]) for r in hours(rig, "on_date is not null")] == [
        ("2026-12-24", "09:00"),
        ("2026-12-25", None),
    ]


async def test_a_break_that_no_longer_fits_is_left_out(rig: Rig) -> None:
    text = "בחמישי 9–19, הפסקה 14–15"
    given = fact(
        "hours",
        text,
        weekday="thursday",
        opens_at="9",
        closes_at="19",
        break_starts_at="14",
        break_ends_at="15",
    )
    await rig.turn(text, extracted([given]), asked())
    await rig.turn(
        EARLY, extracted(dates=[day("12-24", EARLY, closes_at="14:00")]), asked()
    )
    (row,) = hours(rig, "on_date is not null")
    assert (row["closes"], row["rest"]) == ("14:00", None)
    later = "ב-31 בדצמבר סוגרים ב-17:00"
    await rig.turn(
        later, extracted(dates=[day("12-31", later, closes_at="17:00")]), asked()
    )
    assert hours(rig, "on_date = '2026-12-31'")[0]["rest"] == "14:00"


async def test_an_extra_charge_is_in_the_treatments_description(rig: Rig) -> None:
    """Criteria 4, 8 and 9."""
    seed_services(rig, ("צבע", "כולל חפיפה"), ("פן", None))
    before = await compiled(rig.salon, rig.sessions)
    text = f"בצבע יש {LONG}"
    turn = await rig.turn(text, extracted(extras=[charge("צבע", LONG)]), asked())
    assert len(turn.changes) == 1 and turn.fallback is None
    dye = next(s for s in services(rig) if s["name"] == "צבע")
    assert dye == {
        "name": "צבע",
        "description": f"כולל חפיפה. {LONG}",
        "price_kind": "fixed",
        "price_amount": 250.0,
        "duration_minutes": 90,
    }
    assert len(services(rig)) == 2
    draft = json.loads(await compiled(rig.salon, rig.sessions))
    assert any(LONG in (s["description"] or "") for s in draft["services"])
    # Said again: nothing is added twice.
    again = await rig.turn(text, extracted(extras=[charge("צבע", LONG)]), asked())
    assert (again.changes, again.suggestions, again.refused) == ([], 0, 0)
    change = turn.changes[0].change_id
    undone = await rig.salon.call("POST", f"/brain/changes/{change}/undo")
    assert undone.status_code == 204, undone.text
    assert await compiled(rig.salon, rig.sessions) == before


async def test_a_treatment_and_its_extra_in_one_message(rig: Rig) -> None:
    text = f"צבע 300 ש״ח, {LONG}"
    price = fact(
        "service", "צבע 300", name="צבע", price_kind="fixed", price_amount="300"
    )
    await rig.turn(text, extracted([price], extras=[charge("צבע", LONG)]), asked())
    (dye,) = services(rig)
    assert (dye["price_amount"], dye["description"]) == (300.0, LONG)


async def test_an_extra_with_no_treatment_is_asked_about(rig: Rig) -> None:
    """Criterion 5."""
    seed_services(rig, ("צבע", None), ("פן", None))
    rows = services(rig)
    turn = await rig.turn(LONG, extracted(extras=[charge(None, LONG)]))
    assert follow_up(turn) == "clarify.extra"
    assert services(rig) == rows and rig.proposals() == []
    answer = "בצבע, 50 ש״ח לשיער ארוך"
    said = extracted(extras=[charge("צבע", "50 ש״ח לשיער ארוך")])
    turn = await rig.turn(answer, said, asked())
    assert turn.fallback is None
    dye = next(s for s in services(rig) if s["name"] == "צבע")
    assert dye["description"] == "תוספת: 50 ש״ח לשיער ארוך"


async def test_an_extra_that_may_replace_another_waits_for_the_owner(rig: Rig) -> None:
    seed_services(rig, ("צבע", LONG))
    text = "בצבע תוספת 100 ש״ח לשיער ארוך במיוחד"
    said = extracted(extras=[charge("צבע", "תוספת 100 ש״ח לשיער ארוך במיוחד")])
    turn = await rig.turn(text, said, asked())
    assert (turn.changes, turn.suggestions) == ([], 1)
    assert services(rig)[0]["description"] == LONG


async def test_extras_of_one_message_do_not_undo_each_other(rig: Rig) -> None:
    """Review S3: what is sure is written; one suggestion holds the rest over it."""
    seed_services(rig, ("צבע", LONG))
    special = "תוספת 100 ש״ח לשיער ארוך במיוחד"
    saturday = "תוספת 30 ש״ח בשבת"
    turn = await rig.turn(
        f"בצבע {special}, {saturday}",
        extracted(extras=[charge("צבע", special), charge("צבע", saturday)]),
        asked(),
    )
    assert (len(turn.changes), turn.suggestions, turn.refused) == (1, 1, 0)
    assert services(rig)[0]["description"] == f"{LONG}. {saturday}"
    (waiting,) = rig.salon.target.sql(
        "select to_jsonb(p) from public.proposals p "
        f"where business_id = '{rig.salon.id}' and change_id is null"
    )
    assert f"{LONG}. {saturday}. {special}" in waiting


async def test_an_unclear_date_and_an_unclear_extra_are_not_both_silent(
    rig: Rig,
) -> None:
    seed_services(rig, ("צבע", None), ("פן", None))
    first = "בערב חג סוגרים מוקדם"
    turn = await rig.turn(
        f"{first}, ו{LONG}",
        extracted(dates=[day(None, first)], extras=[charge(None, LONG)]),
    )
    assert follow_up(turn) == "clarify.date" and turn.refused == 1


async def test_another_hour_for_a_stored_day_is_completed_from_that_day(
    rig: Rig,
) -> None:
    await with_week(rig)
    first = "ב-24 בדצמבר 10:00 עד 13:00"
    await rig.turn(
        first,
        extracted(dates=[day("12-24", first, opens_at="10:00", closes_at="13:00")]),
        asked(),
    )
    later = "ב-24 בדצמבר סוגרים ב-15:00"
    await rig.turn(
        later, extracted(dates=[day("12-24", later, closes_at="15:00")]), asked()
    )
    (row,) = hours(rig, "on_date is not null")
    assert (row["opens"], row["closes"]) == ("10:00", "15:00")


async def test_an_extra_that_does_not_fit_the_description_is_refused(rig: Rig) -> None:
    seed_services(rig, ("צבע", "א" * 995))
    said = extracted(extras=[charge("צבע", LONG)])
    turn = await rig.turn(f"בצבע {LONG}", said, asked())
    assert (turn.changes, turn.suggestions, turn.refused) == ([], 0, 1)
    assert services(rig)[0]["description"] == "א" * 995


async def test_a_follow_up_where_the_chapter_has_nothing_left(rig: Rig) -> None:
    """The question is still asked, and the next message is read as its answer."""
    seed_services(rig, ("צבע", None), ("פן", None))
    await rig.chapter("later")
    turn = await rig.turn(LONG, extracted(extras=[charge(None, LONG)]))
    assert follow_up(turn) == "clarify.extra"
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert view["open_question"] is None  # the chapter's end card is drawn under it
    await rig.turn("בפן", extracted(), asked())
    told = [r for r in rig.model.requests if r.purpose == "interview_extract"]
    assert "an extra charge: on which treatment" in str(told[-1].messages)
