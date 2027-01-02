"""The salon's waiting list over HTTP and in the database (T394), on a throwaway
database: the real app, two real users and a clock the test moves. It starts on Sunday
10 January 2027 at 08:00 in Israel. What fits what, over every rule, is pure and tested
in `apps/api/tests/test_diary_waitlist_match.py`; here is what is stored, who may, and
that the list follows the diary with nothing else done."""

import asyncio
import json
import logging
import time
import traceback
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.diary import waitlist, waitlist_gate
from aibos_api.modules.diary.waitlist_models import WaitlistRequest
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import EVERY_DAY, NAME, NOW, Diary, clock, code, serve

pytestmark = pytest.mark.anyio

Json = dict[str, Any]
# One hour a week: Mondays 11, 18 and 25 January, 1 and 8 February.
MONDAYS = [{"weekday": 1, "starts_at": "10:00", "ends_at": "11:00"}]
EMPTY = {"on": False, "rows": []}
NOBODY = {"waiting": 0, "fits": 0}


class Salon(Diary):
    """User A's business on our diary, with the list on."""

    now = NOW

    async def add(self, **fields: Any) -> Json:
        return await self.ok("POST", "/waitlist", self.asking(**fields))

    def asking(self, **fields: Any) -> Json:
        days = (
            {}
            if fields.get("any_time")
            else {"first_day": "2027-01-10", "last_day": "2027-02-09"}
        )
        return {
            "customer_name": NAME,
            "phone": "050-123-4567",
            "service_id": str(self.cut),
            "any_time": False,
            **days,
            **fields,
        }

    async def refused(self, **fields: Any) -> tuple[int, str, list[str]]:
        return code(await self.call("POST", "/waitlist", self.asking(**fields)))

    async def listed(self) -> list[Json]:
        shown = await self.ok("GET", "/waitlist")
        assert shown["on"] is True
        rows: list[Json] = shown["rows"]
        counted = await self.ok("GET", "/waitlist/count")
        fits = [row["fit"] is not None for row in rows]
        assert counted == {"waiting": len(rows), "fits": sum(fits)}
        assert fits == sorted(fits, reverse=True)  # who fits is first
        return rows

    async def fit(self) -> str | None:
        """When the one who waits fits, in the salon's time."""
        (row,) = await self.listed()
        return None if row["fit"] is None else short(row["fit"]["starts_at"])

    def stored(self) -> int:
        (count,) = self.target.sql(
            "select count(*) from public.diary_waitlist "
            f"where business_id = '{self.business}'"
        )
        return int(count)


def short(instant: str) -> str:
    return f"{datetime.fromisoformat(instant):%d %H:%M}"


@pytest.fixture
async def salon(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Salon]:  # noqa: F811
    settings = throwaway.settings.model_copy(
        update={"app_env": "local", "diary_waitlist_limit": 10}
    )
    made: list[Salon] = []
    async for diary in serve(
        settings, throwaway, auth_users, clock=lambda: made[0].now if made else NOW
    ):
        diary.__class__ = Salon
        assert isinstance(diary, Salon)
        made.append(diary)
        await diary.own()
        await diary.ok("PUT", "/waitlist/switch", {"on": True})
        yield diary


async def test_the_list_follows_the_diary_with_nothing_else_done(salon: Salon) -> None:
    noa = await salon.person(hours=MONDAYS)
    visit = await salon.book(noa, clock("10:00"))
    added = await salon.add(last_day="2027-01-11")
    assert added["replaced"] is False and added["row"]["fit"] is None
    assert await salon.fit() is None
    path = f"/appointments/{visit['id']}"
    # A move away, and back.
    await salon.ok("POST", f"{path}/move", {"starts_at": clock("10:00", 18)})
    (row,) = await salon.listed()
    assert row["fit"]["staff_id"] == noa
    assert (short(row["fit"]["starts_at"]), short(row["fit"]["ends_at"])) == (
        "11 10:00",
        "11 11:00",
    )
    await salon.ok("POST", f"{path}/move", {"starts_at": clock("10:00")})
    assert await salon.fit() is None
    # A cancellation.
    await salon.ok("POST", f"{path}/cancel")
    assert await salon.fit() == "11 10:00"
    # A day off, and its removal.
    off = await salon.ok(
        "POST", "/time-off", {"starts_at": clock("00:00"), "ends_at": clock("23:00")}
    )
    assert await salon.fit() is None
    await salon.call("DELETE", f"/time-off/{off['time_off']['id']}")
    assert await salon.fit() == "11 10:00"
    # Shorter hours, longer hours, and a person who is not active any more.
    team = {"name": "נועה", "service_ids": [str(salon.cut)]}
    for hours, active, shown in (
        ([{**MONDAYS[0], "ends_at": "10:30"}], True, None),
        ([{**MONDAYS[0], "starts_at": "08:00"}], True, "11 08:00"),
        (MONDAYS, False, None),
        (MONDAYS, True, "11 10:00"),
    ):
        body = {**team, "hours": hours, "is_active": active}
        await salon.ok("PUT", f"/staff/{noa}", body)
        assert await salon.fit() == shown
    # A treatment that lost its length, and one that is gone from the Brain.
    of = f"where business_id = '{salon.business}' and id = '{salon.cut}'"
    salon.target.sql(f"update public.services set duration_minutes = null {of}")
    assert await salon.fit() is None
    salon.target.sql(f"update public.services set duration_minutes = 60 {of}")
    assert await salon.fit() == "11 10:00"
    salon.target.sql(f"delete from public.services {of}")
    assert await salon.fit() is None


async def test_the_shortest_notice_does_not_hide_a_time_and_the_horizon_does(
    salon: Salon,
) -> None:
    await salon.person(hours=MONDAYS)
    await salon.add()
    salon.now = datetime.fromisoformat(clock("09:55"))
    await salon.ok("PUT", "/settings", {"min_notice_minutes": 600, "horizon_days": 3})
    assert await salon.fit() == "11 10:00"
    salon.now = datetime.fromisoformat(clock("10:01"))
    assert await salon.fit() is None
    await salon.ok("PUT", "/settings", {"horizon_days": 7})
    assert await salon.fit() == "18 10:00"


async def test_the_days_that_are_stored_are_the_ones_the_answer_says(
    salon: Salon,
) -> None:
    noa = await salon.person()
    row = (await salon.add(any_time=True))["row"]
    assert (row["first_day"], row["last_day"]) == ("2027-01-10", "2027-02-09")
    assert row["from_time"] is None and row["weekdays"] is None
    row = (
        await salon.add(
            first_day="2027-01-02",
            last_day="2027-05-01",
            staff_id=noa,
            from_time="16:00",
            until_time="23:59",
            weekdays=[5, 0, 5],
        )
    )["row"]
    assert (row["first_day"], row["last_day"]) == ("2027-01-10", "2027-02-09")
    assert (row["from_time"], row["until_time"], row["weekdays"], row["staff_id"]) == (
        "16:00",
        "23:59",
        [0, 5],
        noa,
    )
    assert (row["customer_name"], row["phone"]) == (NAME, "+972501234567")
    assert await salon.listed() == [row]


async def test_what_cannot_be_waited_for_is_refused_and_nothing_is_written(
    salon: Salon,
) -> None:
    noa = await salon.person(hours=MONDAYS)
    maya = await salon.person("מאיה", service_ids=[])
    gone = await salon.person("דנה", is_active=False)
    for fields, kind in (
        ({"first_day": "2027-01-01", "last_day": "2027-01-09"}, "past"),
        ({"first_day": "2027-02-10", "last_day": "2027-02-12"}, "too_far"),
        ({"first_day": "2027-01-12", "last_day": "2027-01-17"}, "nobody_works"),
        ({"weekdays": [0, 2, 6]}, "nobody_works"),
        ({"staff_id": maya}, "service_not_offered"),
        ({"staff_id": gone}, "staff_inactive"),
        ({"staff_id": str(uuid.uuid4())}, "unknown"),
        ({"service_id": str(uuid.uuid4())}, "unknown"),
        ({"service_id": str(salon.color)}, "no_length"),
        ({"first_day": "2027-01-20", "last_day": "2027-01-11"}, "value_error"),
        ({"first_day": None}, "value_error"),
        ({"any_time": True, "first_day": "2027-01-11"}, "value_error"),
        ({"from_time": "16:00", "until_time": "16:00"}, "value_error"),
        ({"until_time": "24:00"}, "value_error"),
        ({"weekdays": []}, "too_short"),
        ({"weekdays": [7]}, "less_than_equal"),
        ({"phone": ""}, "value_error"),
        ({"phone": "0501"}, "value_error"),
        ({"customer_name": ""}, "value_error"),
    ):
        status, name, kinds = await salon.refused(**fields)
        assert (status, name, kinds) == (422, "validation_error", [kind]), fields
    assert salon.stored() == 0
    assert (await salon.add(staff_id=noa))["row"]["staff_id"] == noa


async def test_one_request_for_each_number_and_treatment_the_last_one(
    salon: Salon,
) -> None:
    await salon.person(service_ids=[str(salon.cut), str(salon.color)])
    salon.target.sql(
        "update public.services set duration_minutes = 30 "
        f"where business_id = '{salon.business}' and id = '{salon.color}'"
    )
    first = await salon.add(phone="050-123-4567", last_day="2027-01-12")
    second = await salon.add(phone="+972501234567", any_time=True)
    assert (first["replaced"], second["replaced"]) == (False, True)
    assert [row["id"] for row in await salon.listed()] == [second["row"]["id"]]
    other = await salon.add(service_id=str(salon.color))
    assert other["replaced"] is False and len(await salon.listed()) == 2
    # The list has an end; a request that takes another's place does not add to it.
    for n in range(8):
        await salon.add(phone=f"050-765-432{n}")
    assert await salon.refused(phone="052-123-4567") == (409, "entry_limit_reached", [])
    assert (await salon.add())["replaced"] is True
    assert salon.stored() == 10


async def test_who_has_an_appointment_is_offered_a_move_and_the_order_holds(
    salon: Salon,
) -> None:
    noa = await salon.person(hours=[{**EVERY_DAY[0], "weekday": d} for d in (0, 4, 6)])
    friday = clock("10:00", 15)
    dana, rina = "050-111-1111", "050-222-2222"
    for phone in (dana, rina):
        await salon.book(noa, friday, phone=phone, outside_rules=True)
        friday = clock("11:00", 15)
    # Who ends last is added first, so that the order is not that of adding.
    plain = (await salon.add(phone="050-333-3333"))["row"]
    salon.now += timedelta(minutes=1)
    chosen = (await salon.add(phone=rina, first_day="2027-01-15"))["row"]
    salon.now += timedelta(minutes=1)
    any_time = (await salon.add(phone=dana, any_time=True))["row"]
    shown = await salon.listed()
    assert [row["id"] for row in shown] == [any_time["id"], plain["id"], chosen["id"]]
    assert [short(row["fit"]["starts_at"]) for row in shown] == [
        "10 09:00",
        "10 09:00",
        "16 09:00",
    ]
    assert [row["appointment"] and row["appointment"]["phone"] for row in shown] == [
        "+972501111111",
        None,
        "+972502222222",
    ]
    # Only the Saturday after it is free: no use to who waits for anything sooner.
    for day in (10, 14):
        block = {"starts_at": clock("08:00", day), "ends_at": clock("18:00", day)}
        await salon.ok("POST", "/time-off", block)
    shown = await salon.listed()
    assert [(row["id"], bool(row["fit"])) for row in shown] == [
        (plain["id"], True),
        (chosen["id"], True),
        (any_time["id"], False),
    ]
    # Her appointment came: who waited for any time is done, who chose days is not.
    salon.now = datetime.fromisoformat(clock("12:00", 15))
    shown = await salon.listed()
    assert [row["id"] for row in shown] == [plain["id"], chosen["id"]]
    assert shown[1]["appointment"] is None


async def test_only_the_appointment_that_stands_and_is_next_counts(
    salon: Salon,
) -> None:
    noa = await salon.person(service_ids=[str(salon.cut), str(salon.color)])
    mine = {"phone": "050-123-4567", "outside_rules": True}
    gone = await salon.book(noa, clock("10:00", 10), **mine)
    await salon.ok("POST", f"/appointments/{gone['id']}/cancel")
    await salon.add(any_time=True)
    (row,) = await salon.listed()
    assert row["appointment"] is None and await salon.fit() == "10 09:00"
    # It would have started, had it not been cancelled: she waits on.
    salon.now = datetime.fromisoformat(clock("12:00", 10))
    (row,) = await salon.listed()
    assert row["appointment"] is None
    # The earliest coming one of the treatment she waits for, whichever was made first.
    await salon.book(noa, clock("10:00", 15), **mine)
    next_one = await salon.book(noa, clock("10:00", 13), **mine)
    other = {**mine, "service_id": str(salon.color), "duration_minutes": 60}
    await salon.book(noa, clock("10:00", 12), **other)
    assert await salon.listed() == []  # the first booking was what she waited for
    await salon.add(any_time=True)
    (row,) = await salon.listed()
    assert row["appointment"]["id"] == next_one["id"]


async def test_a_visit_that_started_before_the_request_does_not_end_it(
    salon: Salon,
) -> None:
    noa = await salon.person()
    older = (await salon.add(any_time=True, phone="050-765-4321"))["row"]["id"]
    await salon.book(noa, clock("10:00"), phone="050-123-4567")
    salon.now = datetime.fromisoformat(clock("10:30"))
    mine = (await salon.add(any_time=True))["row"]["id"]
    assert {row["id"] for row in await salon.listed()} == {older, mine}
    await salon.book(noa, clock("10:00", 12), phone="050-123-4567")
    salon.now = datetime.fromisoformat(clock("10:00", 12))
    assert [row["id"] for row in await salon.listed()] == [older]


async def test_today_is_the_salon_s_day(salon: Salon) -> None:
    await salon.person()
    # 00:30 on the 11th; the app's own clock is in UTC, where it is still the 10th.
    salon.now = datetime.fromisoformat(clock("00:30")).astimezone(UTC)
    row = (await salon.add(any_time=True))["row"]
    assert (row["first_day"], row["last_day"]) == ("2027-01-11", "2027-02-10")


async def test_a_row_with_an_appointment_shows_a_time_the_move_form_has(
    salon: Salon,
) -> None:
    """Hers takes 80 minutes and the treatment 60: it is moved with its own length."""
    noa = await salon.person(hours=MONDAYS)
    hers = await salon.book(
        noa,
        clock("10:00", 20),
        phone="050-123-4567",
        duration_minutes=80,
        outside_rules=True,
    )
    await salon.add(last_day="2027-01-11")
    form = {"for_customer": "false", "moving": hers["id"]}
    assert await salon.fit() is None and not any((await salon.free(**form)).values())
    hours = [{**MONDAYS[0], "ends_at": "11:20"}]
    team = {"name": "נועה", "service_ids": [str(salon.cut)], "hours": hours}
    await salon.ok("PUT", f"/staff/{noa}", {**team, "is_active": True})
    (row,) = await salon.listed()
    fit = row["fit"]
    assert (short(fit["starts_at"]), short(fit["ends_at"])) == ("11 10:00", "11 11:20")
    assert "10:00" in (await salon.free(**form))[fit["staff_id"]]
    press = {"starts_at": fit["starts_at"], "called": True}
    marked = await salon.ok("POST", f"/waitlist/{row['id']}/called", press)
    assert short(marked["called"][0]["ends_at"]) == "11 11:20"
    moved = {"starts_at": fit["starts_at"], "waitlist_id": row["id"]}
    await salon.ok("POST", f"/appointments/{hers['id']}/move", moved)
    assert salon.stored() == 0


async def test_taking_back_one_of_two_marks_leaves_the_other_without_an_hour(
    salon: Salon,
) -> None:
    """One hour is stored for the row: after an undo nobody knows whose it was."""
    await salon.person(hours=MONDAYS)
    path = f"/waitlist/{(await salon.add())['row']['id']}/called"

    async def press(day: int, called: bool) -> tuple[list[str], str | None]:
        body = {"starts_at": clock("10:00", day), "called": called}
        row = await salon.ok("POST", path, body)
        return [short(c["starts_at"]) for c in row["called"]], row["called_at"]

    await press(11, True)
    salon.now += timedelta(hours=2)
    both, at = await press(18, True)
    assert both == ["11 10:00", "18 10:00"]
    assert at is not None and datetime.fromisoformat(at) == salon.now
    assert await press(25, False) == (both, at)  # nothing was marked there
    assert await press(18, False) == (["11 10:00"], None)
    assert await salon.fit() == "18 10:00"


async def test_a_phone_call_marks_the_stretch_until_another_time_opens(
    salon: Salon,
) -> None:
    hours = [{"weekday": 1, "starts_at": "15:00", "ends_at": "18:00"}]
    noa = await salon.person(hours=hours)
    before = await salon.book(noa, clock("15:00"), duration_minutes=120)
    row = (await salon.add(last_day="2027-01-11"))["row"]
    path = f"/waitlist/{row['id']}/called"
    press = {"starts_at": row["fit"]["starts_at"], "called": True}
    marked = await salon.ok("POST", path, press)
    assert short(press["starts_at"]) == "11 17:00" and marked["fit"] is None
    assert datetime.fromisoformat(marked["called_at"]) == NOW
    assert await salon.fit() is None
    salon.now += timedelta(hours=26)  # the next day at 10:00
    assert await salon.fit() is None
    # The two hours before it open: another time.
    await salon.ok("POST", f"/appointments/{before['id']}/cancel")
    assert await salon.fit() == "11 15:00"
    again = {"starts_at": clock("15:00"), "called": True}
    assert (await salon.ok("POST", path, again))["fit"] is None
    back = await salon.ok("POST", path, {**press, "called": False})
    assert short(back["fit"]["starts_at"]) == "11 15:00"
    assert (back["called"], back["called_at"]) == ([], None)
    # Gone while the phone rang: marked all the same.
    await salon.book(noa, clock("15:30"), duration_minutes=120)
    gone = await salon.ok("POST", path, {"starts_at": clock("16:00"), "called": True})
    assert [(short(c["starts_at"]), short(c["ends_at"])) for c in gone["called"]] == [
        ("11 16:00", "11 17:00")
    ]
    assert gone["fit"] is None
    outside = {"starts_at": clock("16:00", 18), "called": True}
    assert code(await salon.call("POST", path, outside)) == (
        422,
        "validation_error",
        ["outside"],
    )
    # What has passed is dropped at the next press.
    salon.now = datetime.fromisoformat(clock("17:05"))
    last = await salon.ok("POST", path, {"starts_at": clock("17:00"), "called": True})
    assert [short(c["starts_at"]) for c in last["called"]] == ["11 17:00"]


async def test_a_request_is_not_listed_from_the_midnight_after_its_last_day(
    salon: Salon,
) -> None:
    await salon.person()
    row = (await salon.add(last_day="2027-01-12"))["row"]
    salon.now = datetime.fromisoformat(clock("23:59", 12))
    assert [r["id"] for r in await salon.listed()] == [row["id"]]
    salon.now = datetime.fromisoformat(clock("00:00", 13))
    assert await salon.listed() == []
    press = {"starts_at": clock("10:00", 12), "called": True}
    gone = await salon.call("POST", f"/waitlist/{row['id']}/called", press)
    assert gone.status_code == 404
    # It is not "there already" either.
    assert (await salon.add(last_day="2027-01-20"))["replaced"] is False


async def test_off_on_google_or_paused_nothing_is_read_or_written(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    await salon.person()
    row = (await salon.add())["row"]

    async def no_look(*_: Any) -> Any:
        raise AssertionError("it looked at the diary")

    async def silent(refusal: str) -> None:
        with monkeypatch.context() as patch:
            patch.setattr(waitlist, "_rows", no_look)
            assert await salon.ok("GET", "/waitlist") == EMPTY
            assert await salon.ok("GET", "/waitlist/count") == NOBODY
        press = {"starts_at": clock("10:00"), "called": True}
        for answer in (
            await salon.call("POST", "/waitlist", salon.asking()),
            await salon.call("POST", f"/waitlist/{row['id']}/called", press),
            await salon.call("DELETE", f"/waitlist/{row['id']}"),
        ):
            assert code(answer) == (409, refusal, [])
        assert salon.stored() == 1

    off = await salon.ok("PUT", "/waitlist/switch", {"on": False})
    assert off["waitlist"] is False
    await silent("waitlist_off")
    # Saving the rules, or a template, does not turn it on or off.
    assert (await salon.ok("PUT", "/settings", {"gap_minutes": 5}))["waitlist"] is False
    await salon.ok("PUT", "/waitlist/switch", {"on": True})
    await salon.ok("PUT", "/waitlist/switch", {"on": True})
    assert (await salon.ok("PUT", "/settings", {}))["waitlist"] is True
    assert [r["id"] for r in await salon.listed()] == [row["id"]]
    await salon.google()
    await silent("diary_off")
    switch = await salon.call("PUT", "/waitlist/switch", {"on": False})
    assert code(switch) == (409, "diary_off", [])
    await salon.own()
    salon.target.sql(
        "update public.diary_settings set paused_at = now() "
        f"where business_id = '{salon.business}'"
    )
    await silent("diary_paused")
    await salon.own()
    assert [r["id"] for r in await salon.listed()] == [row["id"]]
    switches = [p for a, p in salon.audits() if a == "diary_waitlist.switched"]
    assert switches == [{"on": True}, {"on": False}, {"on": True}]


async def test_who_may_read_write_and_switch(salon: Salon) -> None:
    await salon.person()
    row = (await salon.add())["row"]
    stranger = salon.users[1]
    press = {"starts_at": row["fit"]["starts_at"], "called": True}
    writes: list[tuple[str, str, Json | None]] = [
        ("POST", "", salon.asking()),
        ("POST", f"/{row['id']}/called", press),
        ("DELETE", f"/{row['id']}", None),
    ]
    switch: tuple[str, str, Json | None] = ("PUT", "/switch", {"on": True})
    for method, path, body in (
        ("GET", "", None),
        ("GET", "/count", None),
        *writes,
        switch,
    ):
        answer = await salon.call(method, f"/waitlist{path}", body, user=stranger)
        assert answer.status_code == 404, path
    salon.role("viewer")
    assert len(await salon.listed()) == 1
    for method, path, body in (*writes, switch):
        answer = await salon.call(method, f"/waitlist{path}", body)
        assert code(answer) == (403, "forbidden", []), path
    salon.role("operator")
    assert (
        await salon.call("PUT", "/waitlist/switch", {"on": True})
    ).status_code == 403
    row = (await salon.add())["row"]
    await salon.ok("POST", f"/waitlist/{row['id']}/called", press)
    for status in (204, 404):  # removed once
        answer = await salon.call("DELETE", f"/waitlist/{row['id']}")
        assert answer.status_code == status
    assert salon.stored() == 0


async def test_the_database_holds_the_roles_and_the_shape(salon: Salon) -> None:
    await salon.person()
    me = UserContext(user_id=salon.users[0].id)

    async def said(sql: str) -> str | int:
        try:
            async with user_session_scope(salon.factory, me) as session:
                result = await session.execute(text(sql))
                return int(result.rowcount)  # type: ignore[attr-defined]
        except DBAPIError as error:
            return str(getattr(error.orig, "sqlstate", None))

    def row(number: str = "+972501234567", **fields: str) -> str:
        values = {
            "business_id": f"'{salon.business}'",
            "customer_name": "'x'",
            "phone": f"'{number}'",
            "service_id": f"'{salon.cut}'",
            "any_time": "true",
            "first_day": "date '2027-01-10'",
            "last_day": "date '2027-02-10'",
            **fields,
        }
        return (
            f"insert into public.diary_waitlist ({', '.join(values)}) "
            f"values ({', '.join(values.values())})"
        )

    for fields in (
        {"customer_name": "''"},
        {"customer_name": "repeat('x', 101)"},
        {"phone": "'0501234567'"},
        {"last_day": "date '2027-02-11'"},  # 32 days
        {"last_day": "date '2027-01-09'"},
        {"first_day": "date '2019-12-31'", "last_day": "date '2020-01-02'"},
        {"from_time": "'10:00'", "until_time": "'10:00'"},
        {"until_time": "'24:00'"},
        {"from_time": "'24:00'"},
        {"weekdays": "'{}'"},
        {"weekdays": "'{7}'"},
        {"weekdays": "'{1,null}'"},
        {"weekdays": "'{{1,2}}'"},
        {"called_at": "'infinity'"},
        {"created_at": "'infinity'"},
        {"called_times": "'{[2027-01-10 08:00+00,)}'"},
        {"called_times": "'{(,2027-01-10 08:00+00)}'"},
        {"called_times": "'{[2027-01-10 08:00+00,infinity)}'"},
    ):
        assert await said(row(**fields)) == "23514", fields
    assert await said(row(staff_id="gen_random_uuid()")) == "23503"
    assert await said(row()) == 1
    assert await said(row()) == "23505"  # one for a number and treatment
    table = f"public.diary_waitlist where business_id = '{salon.business}'"
    for column in ("phone", "customer_name", "last_day", "service_id", "staff_id"):
        changed = table.replace("where", f"set {column} = {column} where")
        assert await said(f"update {changed}") == "42501", column
    salon.role("viewer")
    assert await said(row("+972501234568")) == "42501"
    called = table.replace("where", "set called_at = now() where")
    assert await said(f"update {called}") == 0
    assert await said(f"delete from {table}") == 0
    salon.role("operator")
    assert await said(f"update {called}") == 1
    assert await said(f"delete from {table}") == 1


async def test_no_name_or_number_in_the_audit_a_log_or_a_database_error(
    salon: Salon, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await salon.person()
    row = (await salon.add())["row"]
    press = {"starts_at": row["fit"]["starts_at"], "called": True}
    await salon.ok("POST", f"/waitlist/{row['id']}/called", press)
    bad = await salon.call("POST", "/waitlist", salon.asking(phone="1234567x"))
    assert bad.status_code == 422 and "1234567" not in bad.text
    assert (await salon.call("DELETE", f"/waitlist/{row['id']}")).status_code == 204
    audits = [(a, p) for a, p in salon.audits() if a.startswith("diary_waitlist")]
    assert audits == [
        ("diary_waitlist.switched", {"on": True}),
        (
            "diary_waitlist.added",
            {"service_id": str(salon.cut), "any_time": False, "replaced": False},
        ),
        ("diary_waitlist.called", {"called": True}),
        ("diary_waitlist.removed", {}),
    ]
    # The database refuses a row, and its message would quote it.
    table = "alter table public.diary_waitlist"
    salon.target.sql(f"{table} add constraint t394 check (false) not valid")
    try:
        answer = await salon.call("POST", "/waitlist", salon.asking())
        assert answer.status_code == 500
        with pytest.raises(IntegrityError) as raised:
            async with user_session_scope(
                salon.factory, UserContext(user_id=salon.users[0].id)
            ) as session:
                await waitlist.add_request(
                    session,
                    salon.business,
                    WaitlistRequest.model_validate(
                        salon.asking(
                            first_day=NOW.date(),
                            last_day=NOW.date(),
                            service_id=salon.cut,
                        )
                    ),
                    NOW,
                    settings=salon.target.settings,
                )
    finally:
        salon.target.sql(f"{table} drop constraint t394")
    written = (
        json.dumps(salon.audits(), ensure_ascii=False)
        + caplog.text
        + answer.text
        + "".join(traceback.format_exception(raised.value))
    )
    for private in (NAME, "אורית", "1234567", "123-4567"):
        assert private not in written, private


async def test_another_salon_s_list_appointments_and_people_are_not_there(
    salon: Salon,
) -> None:
    """The same number waits, and has an appointment, in two salons."""
    noa = await salon.person(hours=MONDAYS)
    await salon.book(noa, clock("10:00"), phone="050-123-4567")
    mine = (await salon.add())["row"]
    assert mine["appointment"] is not None
    (other,) = seed(salon.target, Seed(salon.users[0].id, "B"))
    first, salon.business = salon.business, other
    salon.target.sql(
        "insert into public.services (business_id, id, name, duration_minutes) "
        f"values ('{other}', '{salon.cut}', 'x', 60)"
    )
    await salon.own()
    await salon.ok("PUT", "/waitlist/switch", {"on": True})
    assert await salon.refused(staff_id=noa) == (422, "validation_error", ["unknown"])
    await salon.person(hours=MONDAYS)
    theirs = await salon.add()
    assert theirs["replaced"] is False and theirs["row"]["appointment"] is None
    assert short(theirs["row"]["fit"]["starts_at"]) == "11 10:00"
    for method, path, body in (
        ("DELETE", "", None),
        ("POST", "/called", {"starts_at": clock("10:00"), "called": True}),
    ):
        answer = await salon.call(method, f"/waitlist/{mine['id']}{path}", body)
        assert answer.status_code == 404
    salon.business = first
    assert [row["id"] for row in await salon.listed()] == [mine["id"]]


async def test_a_full_salon_is_listed_within_a_second(salon: Salon) -> None:
    """200 requests, 50 people, 20 treatments, a step of 5 minutes and a full month."""
    b = salon.business
    await salon.ok("PUT", "/settings", {"step_minutes": 5, "horizon_days": 30})
    salon.target.sql(
        f"""
        insert into public.services (business_id, id, name, duration_minutes)
          select '{b}', ('00000000-0000-4000-8000-0000000000' || (10 + n))::uuid,
                 's' || n, 20 + 5 * (n % 9) from generate_series(1, 20) n;
        insert into public.diary_staff (business_id, id, name)
          select '{b}', ('00000000-0000-4000-9000-0000000000' || (10 + n))::uuid,
                 'p' || (10 + n) from generate_series(1, 50) n;
        insert into public.diary_staff_hours
            (business_id, staff_id, weekday, starts_at, ends_at)
          select '{b}', s.id, d, p.a::time, p.b::time from public.diary_staff s,
                 generate_series(0, 6) d,
                 (values ('08:00', '13:00'), ('14:00', '20:00')) p (a, b)
          where s.business_id = '{b}';
        insert into public.diary_staff_services (business_id, staff_id, service_id)
          select '{b}', s.id, v.id from public.diary_staff s, public.services v
          where s.business_id = '{b}' and v.business_id = '{b}'
            and v.id::text like '00000000%';
        insert into public.diary_appointments (business_id, staff_id, service_id,
            service_name, starts_at, ends_at, customer_name, phone, request_key)
          select '{b}', s.id, '{salon.cut}', 'x', t, t + interval '30 minutes', 'x',
                 '+972507654321', gen_random_uuid()
          from public.diary_staff s, generate_series(0, 30) d,
               generate_series(0, 14) n,
               lateral (select timestamptz '2027-01-10 08:00+02'
                 + make_interval(days => d, mins => 45 * n)) x (t)
          where s.business_id = '{b}';
        insert into public.diary_waitlist (business_id, customer_name, phone,
            service_id, staff_id, any_time, first_day, last_day, from_time, created_at)
          select '{b}', 'x', '+9725012' || (10000 + n),
                 ('00000000-0000-4000-8000-0000000000' || (11 + n % 20))::uuid,
                 case when n % 3 = 0 then
                   ('00000000-0000-4000-9000-0000000000' || (11 + n % 50))::uuid end,
                 true, '2027-01-10', '2027-02-09',
                 case when n % 2 = 0 then time '19:40' end, '{NOW.isoformat()}'
          from generate_series(1, 200) n;
        """
    )
    await salon.ok("GET", "/waitlist/count")  # the first request opens the connection

    async def look(hours: str) -> int:
        """How many of the 200 fit nothing."""
        spent: list[float] = []
        for _ in range(3):
            began = time.perf_counter()
            shown = await salon.ok("GET", "/waitlist")
            spent.append(time.perf_counter() - began)
        print(f"\n200 requests, {hours}: {min(spent):.2f} s")
        assert len(shown["rows"]) == 200
        assert min(spent) < 1
        return sum(row["fit"] is None for row in shown["rows"])

    assert 0 < await look("some fit") < 200
    # Nobody fits, so every day of every person is looked at to its end; treatments as
    # short as the quarter hours between the appointments make the most of them.
    salon.target.sql(
        f"update public.services set duration_minutes = 15 where business_id = '{b}'"
    )
    for only in ("until_time = '08:30', from_time = null", "from_time = '19:55'"):
        salon.target.sql(
            "update public.diary_waitlist set until_time = null; "
            f"update public.diary_waitlist set {only} where business_id = '{b}'"
        )
        assert await look(only) == 200


async def test_one_user_s_many_looks_leave_room_for_the_others(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two are worked out at once; the rest wait without a database connection, and
    another user's goes straight in. Too long or behind too many: a 503."""
    looking, go_on = 0, asyncio.Event()
    real = waitlist._rows

    async def slow(*args: Any) -> Any:
        nonlocal looking
        looking += 1
        await go_on.wait()
        return await real(*args)

    async def settled(expected: int) -> None:
        async with asyncio.timeout(20):  # a busy machine is slow, not wrong
            while looking < expected:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.3)  # nobody else gets in
        assert looking == expected

    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{salon.business}', '{salon.users[1].id}', 'viewer')"
    )
    # Six tabs of "יומן" and of "סקירה" drawn at one moment, and the list's own page.
    paths = ["/waitlist/count"] * 12 + ["/waitlist"]
    with monkeypatch.context() as patch:
        patch.setattr(waitlist, "_rows", slow)
        many = [asyncio.create_task(salon.call("GET", path)) for path in paths]
        await settled(2)
        pool = salon.factory.kw["bind"].pool
        assert pool.checkedout() == 2
        other = asyncio.create_task(
            salon.call("GET", "/waitlist/count", user=salon.users[1])
        )
        await settled(3)
        patch.setattr(waitlist_gate, "WAIT_SECONDS", 0.05)
        late = await salon.call("GET", "/waitlist/count")
        assert code(late)[:2] == (503, "unavailable")
        patch.setattr(waitlist_gate, "WAIT_SECONDS", 5.0)
        patch.setattr(waitlist_gate, "WAITING_AT_MOST", 11)  # as many as wait now
        full = await asyncio.wait_for(salon.call("GET", "/waitlist"), 4)
        assert code(full)[:2] == (503, "unavailable")
        go_on.set()
        answers = await asyncio.gather(*many, other)
    assert [a.status_code for a in answers] == [200] * 14
    assert await salon.ok("GET", "/waitlist") == {"on": True, "rows": []}
