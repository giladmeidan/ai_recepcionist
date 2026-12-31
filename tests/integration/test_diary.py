"""Our own diary over HTTP and in the database (T347, ADR-046), on a throwaway database:
the real app, two real users, a clock that stands still (Sunday 10 January 2027, 08:00
in Israel).

By the brief's criteria: 1 and 2 overlap, by raw SQL, by two sessions at once and by two
requests at once; 3 free times over the stored rows (the pure rules are in
`apps/api/tests/test_diary_free.py`); 4 a refused move; 5 time off; 7 each role on each
route; 8 the same key; 9 no name or phone in the audit or a log; 10 the mode.
Criterion 6 is the tenant-isolation suite's, and one HTTP case here."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import SinkBinder
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401

pytestmark = pytest.mark.anyio

Json = dict[str, Any]
NOW = datetime(2027, 1, 10, 6, 0, tzinfo=UTC)  # Sunday, 08:00 in Israel
NAME, PHONE, STORED = "אורית כהן", "050-765-4321", "+972507654321"
EVERY_DAY = [
    {"weekday": day, "starts_at": "09:00", "ends_at": "17:00"} for day in range(7)
]


def clock(hour: str, day: int = 11) -> str:
    return f"2027-01-{day:02}T{hour}:00+02:00"


def span(start: str, end: str) -> Json:
    return {"from": start, "to": end}


def same(shown: str, expected: str) -> bool:
    return datetime.fromisoformat(shown) == datetime.fromisoformat(expected)


class Diary:
    """User A's business, with one treatment of 60 minutes and one of unknown length."""

    def __init__(
        self,
        target: Target,
        client: httpx.AsyncClient,
        users: AuthUsers,
        factory: Any,
    ) -> None:
        self.target, self.client, self.users = target, client, users
        self.factory = factory
        (self.business,) = seed(target, Seed(users[0].id, "A"))
        self.cut, self.color = uuid.uuid4(), uuid.uuid4()
        target.sql(
            "insert into public.services (business_id, id, name, duration_minutes) "
            f"values ('{self.business}', '{self.cut}', 'תספורת', 60), "
            f"('{self.business}', '{self.color}', 'צבע', null)"
        )

    async def call(
        self,
        method: str,
        path: str,
        body: Json | None = None,
        *,
        user: AuthUser | None = None,
        **params: Any,
    ) -> httpx.Response:
        return await self.client.request(
            method,
            f"/v1/businesses/{self.business}/diary{path}",
            json=body,
            params=params,
            headers=bearer(user or self.users[0]),
        )

    async def ok(
        self, method: str, path: str, body: Json | None = None, **kw: Any
    ) -> Json:
        answer = await self.call(method, path, body, **kw)
        assert answer.status_code in (200, 201), answer.text
        found: Json = answer.json()
        return found

    async def own(self) -> None:
        await self.ok("PUT", "/mode", {"mode": "own"})

    async def person(self, name: str = "נועה", **fields: Any) -> str:
        made = await self.ok(
            "POST",
            "/staff",
            {
                "name": name,
                "service_ids": [str(self.cut)],
                "hours": EVERY_DAY,
                **fields,
            },
        )
        return str(made["id"])

    def booking(self, staff_id: str, starts_at: str, **fields: Any) -> Json:
        return {
            "request_key": str(uuid.uuid4()),
            "staff_id": staff_id,
            "service_id": str(self.cut),
            "starts_at": starts_at,
            "customer_name": NAME,
            "phone": PHONE,
            **fields,
        }

    async def book(self, staff_id: str, starts_at: str, **fields: Any) -> Json:
        return await self.ok(
            "POST", "/appointments", self.booking(staff_id, starts_at, **fields)
        )

    async def free(self, day: date = date(2027, 1, 11), **params: Any) -> Json:
        found = await self.ok(
            "GET",
            "/free-times",
            service_id=str(self.cut),
            first_day=day.isoformat(),
            **{"last_day": day.isoformat(), **params},
        )
        return {
            person["staff_id"]: [
                datetime.fromisoformat(s).strftime("%H:%M") for s in person["starts"]
            ]
            for person in found["staff"]
        }

    def role(self, role: str) -> None:
        self.target.sql(
            f"update public.business_members set role = '{role}' "
            f"where business_id = '{self.business}'"
        )

    def rows(self) -> list[str]:
        return self.target.sql(
            "select status || ' ' || staff_id || ' ' || "
            "to_char(starts_at at time zone 'Asia/Jerusalem', 'DD HH24:MI') "
            f"from public.diary_appointments where business_id = '{self.business}' "
            "order by starts_at, created_at"
        )

    def audits(self) -> list[tuple[str, Json]]:
        rows = self.target.sql(
            "select action || ' ' || payload::text from public.audit_events "
            f"where business_id = '{self.business}' and action like 'diary%' "
            "order by created_at, id"
        )
        return [(r.split(" ", 1)[0], json.loads(r.split(" ", 1)[1])) for r in rows]


def code(answer: httpx.Response) -> tuple[int, str, list[str]]:
    error = answer.json()["error"]
    return (
        answer.status_code,
        error["code"],
        [detail["type"] for detail in error.get("details") or []],
    )


async def serve(
    settings: Settings,
    target: Target,
    users: AuthUsers,
    llm: SinkBinder | None = None,
) -> AsyncIterator[Diary]:
    app = create_app(settings, clock=lambda: NOW, llm=llm)
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    app.state.session_factory = factory
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            yield Diary(target, http, users, factory)
    finally:
        await engine.dispose()


@pytest.fixture
async def diary(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Diary]:  # noqa: F811
    settings = throwaway.settings.model_copy(update={"app_env": "local"})
    async for made in serve(settings, throwaway, auth_users):
        yield made


@pytest.fixture
async def deployed(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Diary]:  # noqa: F811
    settings = throwaway.settings.model_copy(update={"app_env": "production"})
    async for made in serve(settings, throwaway, auth_users):
        yield made


# --- criterion 10: the mode ---


async def test_a_business_is_on_google_until_our_diary_is_switched_on(
    diary: Diary,
) -> None:
    before = await diary.ok("GET", "/settings")
    assert before["mode"] == "google" and before["questions"] == []
    staff = await diary.person()  # staff can be prepared before the switch
    refused = await diary.call(
        "POST", "/appointments", diary.booking(staff, clock("10:00"))
    )
    assert code(refused) == (409, "diary_off", [])
    await diary.own()
    made = await diary.book(staff, clock("10:00"))
    await diary.ok("PUT", "/mode", {"mode": "google"})
    # Back on Google: nothing is deleted, the diary is readable and not writable.
    assert (await diary.ok("GET", f"/appointments/{made['id']}"))["status"] == "booked"
    for path, body in (
        ("move", {"starts_at": clock("12:00")}),
        ("cancel", None),
        ("no-show", {"no_show": True}),
    ):
        answer = await diary.call("POST", f"/appointments/{made['id']}/{path}", body)
        assert code(answer)[:2] == (409, "diary_off")
    assert [a for a, _ in diary.audits()].count("diary_mode.changed") == 2


@pytest.fixture
async def unsaid(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Diary]:  # noqa: F811
    """A server whose `APP_ENV` nobody gave: the setting's default is `local`."""
    given = {
        name: getattr(throwaway.settings, name)
        for name in throwaway.settings.model_fields_set - {"app_env"}
    }
    settings = Settings.model_construct(_fields_set=set(given), **given)
    assert settings.app_env == "local" and "app_env" not in settings.model_fields_set
    async for made in serve(settings, throwaway, auth_users):
        yield made


async def test_our_diary_cannot_be_switched_on_where_nobody_said_local(
    unsaid: Diary,
) -> None:
    answer = await unsaid.call("PUT", "/mode", {"mode": "own"})
    assert code(answer)[:2] == (409, "diary_mode_refused")


async def test_our_diary_cannot_be_switched_on_outside_the_local_setup(
    deployed: Diary,
) -> None:
    answer = await deployed.call("PUT", "/mode", {"mode": "own"})
    assert code(answer)[:2] == (409, "diary_mode_refused")
    assert (await deployed.ok("GET", "/settings"))["mode"] == "google"
    assert deployed.audits() == []


# --- criteria 1 and 2: overlap ---


def raw(diary: Diary, staff: str, start: str, end: str, status: str = "booked") -> str:
    return (
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, status, request_key) "
        f"values ('{diary.business}', '{staff}', '{diary.cut}', 'S', '{start}', "
        f"'{end}', 'N', '{STORED}', '{status}', gen_random_uuid())"
    )


async def test_the_database_itself_refuses_two_appointments_of_one_person(
    diary: Diary,
) -> None:
    noa, dana = await diary.person(), await diary.person("דנה")
    ten, eleven, twelve = clock("10:00"), clock("11:00"), clock("12:00")
    half = clock("10:30")
    diary.target.sql(raw(diary, noa, ten, eleven))
    refusals = diary.target.sqlstates(
        {
            "the same time": raw(diary, noa, ten, eleven),
            "half of it": raw(diary, noa, half, twelve),
            "all of it": raw(diary, noa, clock("09:00"), twelve),
            "right after": raw(diary, noa, eleven, twelve),
            "another person": raw(diary, dana, ten, eleven),
            "a cancelled row": raw(diary, noa, ten, eleven, "cancelled"),
        }
    )
    assert refusals == {
        "the same time": "23P01",
        "half of it": "23P01",
        "all of it": "23P01",
        "right after": None,
        "another person": None,
        "a cancelled row": None,
    }


async def test_two_transactions_at_once_make_one_appointment(diary: Diary) -> None:
    """The database without our lock: the second insert waits for the first one's
    commit, then is refused."""
    noa = await diary.person()
    owner = UserContext(user_id=diary.users[0].id)
    sql = text(raw(diary, noa, clock("10:00"), clock("11:00")))
    first_wrote = asyncio.Event()

    async def first() -> None:
        async with user_session_scope(diary.factory, owner) as session:
            await session.execute(sql)
            first_wrote.set()
            await asyncio.sleep(0.5)

    async def second() -> str:
        await first_wrote.wait()
        try:
            async with user_session_scope(diary.factory, owner) as session:
                await session.execute(sql)
        except DBAPIError as error:
            return str(getattr(error.orig, "sqlstate", None))
        return "written"

    assert (await asyncio.gather(first(), second()))[1] == "23P01"
    assert len(diary.rows()) == 1


async def test_two_requests_at_once_make_one_appointment(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    answers = await asyncio.gather(
        *(
            diary.call("POST", "/appointments", diary.booking(noa, clock(hour)))
            for hour in ("10:00", "10:30", "10:00", "10:15")
        )
    )
    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409]
    assert {code(a)[1] for a in answers if a.status_code == 409} == {"time_taken"}
    assert len(diary.rows()) == 1


async def test_three_people_each_have_an_appointment_at_the_same_hour(
    diary: Diary,
) -> None:
    await diary.own()
    staff = [await diary.person(name) for name in ("נועה", "דנה", "מיכל")]
    answers = await asyncio.gather(
        *(
            diary.call("POST", "/appointments", diary.booking(one, clock("10:00")))
            for one in staff
        )
    )
    assert [a.status_code for a in answers] == [201, 201, 201]
    listed = await diary.ok(
        "GET", "/appointments", **span(clock("10:00"), clock("11:00"))
    )
    assert {a["staff_id"] for a in listed["appointments"]} == set(staff)
    shown = listed["appointments"][0]
    assert (shown["customer_name"], shown["phone"]) == (NAME, STORED)


# --- criterion 3: free times ---


async def test_free_times_follow_the_stored_rows_and_rules(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    await diary.person("בלי הטיפול", service_ids=[])
    away = await diary.person("לא עובדת", is_active=False)
    await diary.ok(
        "PUT",
        "/settings",
        {"step_minutes": 60, "gap_minutes": 10, "horizon_days": 3},
    )
    assert await diary.free() == {
        noa: [f"{h:02}:00" for h in range(9, 17)],
    }
    await diary.book(noa, clock("12:00"))
    await diary.ok(
        "POST",
        "/time-off",
        {"starts_at": clock("15:00"), "ends_at": clock("16:00")},
    )
    # 12:00 is taken, 11:00 and 13:00 are inside its gap, 15:00 is off.
    assert (await diary.free())[noa] == ["09:00", "10:00", "14:00", "16:00"]
    # Today at 08:00 with two hours' notice, and the last bookable day.
    today = date(2027, 1, 10)
    assert (await diary.free(today))[noa][0] == "10:00"
    assert (await diary.free(today, for_customer=False))[noa][0] == "09:00"
    assert (await diary.free(date(2027, 1, 13)))[noa] != []
    assert (await diary.free(date(2027, 1, 14)))[noa] == []
    assert (await diary.free(date(2027, 1, 14), for_customer=False))[noa] != []
    assert (await diary.free(date(2027, 1, 9), for_customer=False))[noa] == []
    # The Brain's closed date closes everyone.
    diary.target.sql(
        "insert into public.business_hours (business_id, on_date, is_closed) "
        f"values ('{diary.business}', '2027-01-12', true)"
    )
    assert (await diary.free(date(2027, 1, 12)))[noa] == []
    assert away not in await diary.free()


async def test_a_treatment_with_no_length_has_no_free_time_and_needs_one_by_hand(
    diary: Diary,
) -> None:
    await diary.own()
    noa = await diary.person(service_ids=[str(diary.color)])
    found = await diary.ok(
        "GET",
        "/free-times",
        service_id=str(diary.color),
        first_day="2027-01-11",
        last_day="2027-01-11",
    )
    assert found["duration_minutes"] is None and found["staff"][0]["starts"] == []
    color = {"service_id": str(diary.color)}
    answer = await diary.call(
        "POST", "/appointments", diary.booking(noa, clock("10:00"), **color)
    )
    assert code(answer) == (422, "validation_error", ["missing"])
    made = await diary.book(noa, clock("10:00"), duration_minutes=90, **color)
    assert same(made["ends_at"], clock("11:30"))


async def test_free_times_and_hours_are_in_the_business_s_own_zone(
    diary: Diary,
) -> None:
    diary.target.sql(
        "update public.businesses set time_zone = 'America/New_York' "
        f"where id = '{diary.business}'"
    )
    await diary.own()
    noa = await diary.person()
    found = await diary.ok(
        "GET",
        "/free-times",
        service_id=str(diary.cut),
        first_day="2027-01-11",
        last_day="2027-01-11",
    )
    starts = found["staff"][0]["starts"]
    assert same(starts[0], "2027-01-11T09:00:00-05:00")
    assert same(starts[-1], "2027-01-11T16:00:00-05:00")
    early = diary.booking(noa, clock("10:00"))  # 03:00 there
    assert code(await diary.call("POST", "/appointments", early))[2] == [
        "outside_hours"
    ]
    await diary.book(noa, "2027-01-11T09:00:00-05:00")


async def test_one_person_can_be_asked_for(diary: Diary) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    hers = await diary.book(noa, clock("10:00"))
    await diary.book(dana, clock("10:00"))
    assert set(await diary.free()) == {noa, dana}
    assert set(await diary.free(staff_id=noa)) == {noa}
    day = span(clock("00:00"), clock("23:00"))
    listed = await diary.ok("GET", "/appointments", staff_id=noa, **day)
    assert [a["id"] for a in listed["appointments"]] == [hers["id"]]


# --- the rules hold for the desk too, on an add and on a move ---


async def test_the_treatment_and_the_gap_are_checked_on_an_add_and_on_a_move(
    diary: Diary,
) -> None:
    await diary.own()
    await diary.ok("PUT", "/settings", {"gap_minutes": 15})
    noa, dana = await diary.person(), await diary.person("דנה")
    other = await diary.person("בלי הטיפול", service_ids=[])
    await diary.book(noa, clock("10:00"))
    mine = await diary.book(dana, clock("10:00"))
    move = f"/appointments/{mine['id']}/move"
    for staff, hour, why in (
        (other, "13:00", "service_not_offered"),
        (noa, "11:10", "gap"),
        (noa, "08:50", "outside_hours"),
    ):
        expected = (409, "time_not_free", [why])
        if hour == "08:50":  # before the shift, and inside the gap
            expected = (409, "time_not_free", ["outside_hours", "gap"])
        new = diary.booking(staff, clock(hour))
        assert code(await diary.call("POST", "/appointments", new)) == expected
        to = {"starts_at": clock(hour), "staff_id": staff}
        assert code(await diary.call("POST", move, to)) == expected
    assert len(diary.rows()) == 2
    # Said to be outside the rules, the move goes through.
    freely: Json = {"starts_at": clock("11:10"), "staff_id": noa, "outside_rules": True}
    assert (await diary.ok("POST", move, freely))["staff_id"] == noa


# --- criterion 4: a move ---


async def test_a_refused_move_keeps_the_old_time_and_a_good_one_is_one_step(
    diary: Diary,
) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    mine = await diary.book(noa, clock("10:00"))
    await diary.book(noa, clock("12:00"))
    await diary.book(dana, clock("10:00"))
    before = diary.rows()
    path = f"/appointments/{mine['id']}/move"
    for body, expected in (
        ({"starts_at": clock("12:30")}, (409, "time_taken", [])),
        ({"starts_at": clock("12:30"), "outside_rules": True}, (409, "time_taken", [])),
        ({"starts_at": clock("10:00"), "staff_id": dana}, (409, "time_taken", [])),
        ({"starts_at": clock("20:00")}, (409, "time_not_free", ["outside_hours"])),
        (
            {"starts_at": "2029-01-11T10:00:00Z"},
            (422, "validation_error", ["out_of_range"]),
        ),
        (
            {"starts_at": clock("10:00"), "staff_id": str(uuid.uuid4())},
            (422, "validation_error", ["unknown"]),
        ),
    ):
        assert code(await diary.call("POST", path, body)) == expected
    assert diary.rows() == before
    # Half an hour later overlaps only itself; then another person at a free time.
    moved = await diary.ok("POST", path, {"starts_at": clock("10:30")})
    assert same(moved["ends_at"], clock("11:30"))
    moved = await diary.ok(
        "POST", path, {"starts_at": clock("14:00"), "staff_id": dana}
    )
    assert moved["staff_id"] == dana and len(diary.rows()) == 3
    assert (await diary.free())[noa].count("10:00") == 1  # the old time is free again


# --- criterion 5: time off ---


async def test_time_off_lists_what_it_affects_and_moves_nothing(diary: Diary) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    hers = await diary.book(noa, clock("10:00"))
    await diary.book(dana, clock("10:00"))
    gone = await diary.book(noa, clock("12:00"))
    await diary.ok("POST", f"/appointments/{gone['id']}/cancel")
    before = diary.rows()
    day = {"starts_at": clock("00:00"), "ends_at": clock("00:00", 12)}
    one = await diary.ok("POST", "/time-off", {**day, "staff_id": noa})
    assert [a["id"] for a in one["affected"]] == [hers["id"]]
    everyone = await diary.ok("POST", "/time-off", day)
    assert len(everyone["affected"]) == 2
    assert diary.rows() == before
    refused = await diary.call(
        "POST", "/appointments", diary.booking(noa, clock("14:00"))
    )
    assert code(refused) == (409, "time_not_free", ["time_off"])
    listed = await diary.ok("GET", "/time-off", **span(clock("08:00"), clock("09:00")))
    assert len(listed["time_off"]) == 2
    for made in (one, everyone):
        path = f"/time-off/{made['time_off']['id']}"
        assert (await diary.call("DELETE", path)).status_code == 204
        assert (await diary.call("DELETE", path)).status_code == 404
    await diary.book(noa, clock("14:00"))


async def test_one_person_s_time_off_leaves_the_others_free(diary: Diary) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    day = {"starts_at": clock("00:00"), "ends_at": clock("00:00", 12)}
    await diary.ok("POST", "/time-off", {**day, "staff_id": noa})
    free = await diary.free()
    assert free[noa] == [] and free[dana] != []
    await diary.book(dana, clock("10:00"))


async def test_the_same_time_off_twice_is_one_and_the_list_has_an_end(
    diary: Diary,
) -> None:
    noa = await diary.person()
    off = {"starts_at": clock("10:00"), "ends_at": clock("11:00"), "staff_id": noa}
    first = await diary.ok("POST", "/time-off", off)
    assert await diary.ok("POST", "/time-off", off) == first
    everyone = await diary.ok("POST", "/time-off", {**off, "staff_id": None})
    assert everyone["time_off"]["id"] != first["time_off"]["id"]
    assert [a for a, _ in diary.audits()].count("diary_time_off.added") == 2
    ended = {"starts_at": clock("07:00", 10), "ends_at": clock("08:00", 10)}
    answer = await diary.call("POST", "/time-off", ended)
    assert code(answer) == (422, "validation_error", ["past"])
    unknown = {**off, "staff_id": str(uuid.uuid4())}
    answer = await diary.call("POST", "/time-off", unknown)
    assert code(answer) == (422, "validation_error", ["unknown"])
    diary.target.sql(
        "insert into public.diary_time_off (business_id, starts_at, ends_at) "
        f"select '{diary.business}', timestamptz '2027-03-01 08:00+00' + n * "
        "interval '2 minutes', timestamptz '2027-03-01 08:01+00' + n * "
        "interval '2 minutes' from generate_series(1, 498) n"
    )
    later = {"starts_at": clock("12:00"), "ends_at": clock("13:00")}
    answer = await diary.call("POST", "/time-off", later)
    assert code(answer)[:2] == (409, "entry_limit_reached")


async def test_the_desk_may_go_outside_the_rules_but_not_over_an_appointment(
    diary: Diary,
) -> None:
    await diary.own()
    noa = await diary.person()
    away = await diary.person("לא עובדת", is_active=False)
    late = diary.booking(noa, clock("20:00"))
    assert code(await diary.call("POST", "/appointments", late)) == (
        409,
        "time_not_free",
        ["outside_hours"],
    )
    await diary.ok("POST", "/appointments", {**late, "outside_rules": True})
    again = diary.booking(noa, clock("20:30"), outside_rules=True)
    assert code(await diary.call("POST", "/appointments", again))[1] == "time_taken"
    nobody = diary.booking(away, clock("10:00"), outside_rules=True)
    assert code(await diary.call("POST", "/appointments", nobody)) == (
        409,
        "time_not_free",
        ["staff_inactive"],
    )


# --- criterion 7: roles, on every route ---


async def test_who_may_do_what(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    made = await diary.book(noa, clock("10:00"))
    past = await diary.book(noa, clock("07:00", 10), outside_rules=True)
    person = {"name": "רות", "hours": [], "service_ids": []}
    off = {"starts_at": clock("08:00", 20), "ends_at": clock("09:00", 20)}
    reads: list[tuple[str, str, Json]] = [
        ("GET", "/settings", {}),
        ("GET", "/staff", {}),
        ("GET", f"/appointments/{made['id']}", {}),
        ("GET", "/appointments", {"from": clock("08:00"), "to": clock("09:00")}),
        ("GET", "/time-off", {"from": clock("08:00"), "to": clock("09:00")}),
        (
            "GET",
            "/free-times",
            {
                "service_id": str(diary.cut),
                "first_day": "2027-01-11",
                "last_day": "2027-01-12",
            },
        ),
    ]

    def desk() -> list[tuple[str, str, Json | None]]:
        return [
            ("POST", f"/appointments/{made['id']}/move", {"starts_at": clock("11:00")}),
            ("POST", f"/appointments/{past['id']}/no-show", {"no_show": True}),
            ("POST", f"/appointments/{past['id']}/no-show", {"no_show": False}),
            ("POST", "/appointments", diary.booking(noa, clock("15:00", 12))),
            ("POST", f"/appointments/{made['id']}/cancel", None),
        ]

    managers: list[tuple[str, str, Json | None]] = [
        ("PUT", "/settings", {"gap_minutes": 5}),
        ("PUT", "/mode", {"mode": "own"}),
        ("POST", "/staff", person),
        (
            "PUT",
            f"/staff/{noa}",
            {"name": "נועה", "service_ids": [str(diary.cut)], "hours": EVERY_DAY},
        ),
        ("POST", "/time-off", off),
        ("DELETE", f"/time-off/{uuid.uuid4()}", None),
    ]
    for role in ("viewer", "operator", "administrator", "owner"):
        diary.role(role)
        for method, path, params in reads:
            answer = await diary.call(method, path, **params)
            assert answer.status_code == 200, (role, path, answer.text)
        for method, path, body in managers:
            answer = await diary.call(method, path, body)
            refused = role in ("viewer", "operator")
            assert (answer.status_code == 403) is refused, (role, path, answer.text)
        if role == "viewer":
            for method, path, body in desk():
                answer = await diary.call(method, path, body)
                assert answer.status_code == 403, (role, path)
    diary.role("operator")
    for method, path, body in desk():
        answer = await diary.call(method, path, body)
        assert answer.status_code in (200, 201), (path, answer.text)


@pytest.mark.parametrize(
    ("role", "appointments", "rules"),
    [
        ("viewer", False, False),
        ("operator", True, False),
        ("administrator", True, True),
    ],
)
async def test_the_database_holds_the_same_roles(
    diary: Diary, role: str, appointments: bool, rules: bool
) -> None:
    noa = await diary.person()
    diary.role(role)
    me = UserContext(user_id=diary.users[0].id)

    async def may(sql: str) -> bool:
        try:
            async with user_session_scope(diary.factory, me) as session:
                result = await session.execute(text(sql))
                return bool(result.rowcount)  # type: ignore[attr-defined]
        except DBAPIError as error:
            assert getattr(error.orig, "sqlstate", None) == "42501"
            return False

    b = diary.business
    assert await may(raw(diary, noa, clock("10:00"), clock("11:00"))) is appointments
    for sql in (
        f"insert into public.diary_staff (business_id, name) values ('{b}', 'x')",
        f"update public.diary_staff set name = 'y' where business_id = '{b}'",
        f"insert into public.diary_settings (business_id) values ('{b}')",
        (
            "insert into public.diary_time_off (business_id, starts_at, ends_at) "
            f"values ('{b}', '{clock('08:00')}', '{clock('09:00')}')"
        ),
        f"delete from public.diary_staff_hours where business_id = '{b}'",
        f"delete from public.diary_staff_services where business_id = '{b}'",
    ):
        assert await may(sql) is rules, sql


async def test_another_business_answers_as_if_nothing_were_there(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    made = await diary.book(noa, clock("10:00"))
    stranger = diary.users[1]
    for method, path, body in (
        ("GET", "/settings", None),
        ("GET", "/staff", None),
        ("GET", f"/appointments/{made['id']}", None),
        ("POST", "/appointments", diary.booking(noa, clock("12:00"))),
        ("POST", f"/appointments/{made['id']}/cancel", None),
        ("PUT", "/mode", {"mode": "google"}),
    ):
        answer = await diary.call(method, path, body, user=stranger)
        assert answer.status_code == 404, path
    # Her own business, naming his person and his treatment.
    (theirs,) = seed(diary.target, Seed(stranger.id, "B"))
    diary.business = theirs
    await diary.ok("PUT", "/mode", {"mode": "own"}, user=stranger)
    answer = await diary.call(
        "POST", "/appointments", diary.booking(noa, clock("12:00")), user=stranger
    )
    assert code(answer) == (422, "validation_error", ["unknown"])
    answer = await diary.call(
        "POST",
        "/staff",
        {"name": "x", "service_ids": [str(diary.cut)]},
        user=stranger,
    )
    assert code(answer) == (422, "validation_error", ["unknown"])


# --- criteria 8 and 9, and the life of an appointment ---


async def test_the_same_key_makes_one_appointment(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    body = diary.booking(noa, clock("10:00"))
    answers = await asyncio.gather(
        *(diary.call("POST", "/appointments", body) for _ in range(3))
    )
    assert sorted(a.status_code for a in answers) == [200, 200, 201]
    assert len({a.json()["id"] for a in answers}) == 1
    assert len(diary.rows()) == 1
    assert [a for a, _ in diary.audits()].count("diary_appointment.added") == 1
    # The key with other details is not the old booking and not a new one.
    changes: list[Json] = [
        {"starts_at": clock("12:00")},
        {"customer_name": "דנה"},
        {"duration_minutes": 90},
    ]
    for change in changes:
        answer = await diary.call("POST", "/appointments", {**body, **change})
        assert code(answer) == (409, "appointment_state", ["key_used"])
    assert len(diary.rows()) == 1


async def test_every_change_has_its_audit_event(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    whole = {"name": "נועה", "service_ids": [str(diary.cut)], "hours": EVERY_DAY}
    await diary.ok("PUT", f"/staff/{noa}", whole)
    off = await diary.ok(
        "POST", "/time-off", {"starts_at": clock("08:00"), "ends_at": clock("09:00")}
    )
    path = f"/time-off/{off['time_off']['id']}"
    assert (await diary.call("DELETE", path)).status_code == 204
    past = await diary.book(noa, clock("07:00", 10), outside_rules=True)
    for no_show in (True, False):
        await diary.ok(
            "POST", f"/appointments/{past['id']}/no-show", {"no_show": no_show}
        )
    assert [action for action, _ in diary.audits()] == [
        "diary_mode.changed",
        "diary_staff.created",
        "diary_staff.updated",
        "diary_time_off.added",
        "diary_time_off.removed",
        "diary_appointment.added",
        "diary_appointment.no_show",
        "diary_appointment.no_show_undone",
    ]


async def test_cancel_and_no_show(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    made = await diary.book(noa, clock("10:00"))
    path = f"/appointments/{made['id']}"
    early = await diary.call("POST", f"{path}/no-show", {"no_show": True})
    assert code(early) == (409, "appointment_state", ["not_started"])
    for _ in range(2):  # again: the same answer
        assert (await diary.ok("POST", f"{path}/cancel"))["status"] == "cancelled"
    for action, body in (
        ("move", {"starts_at": clock("12:00")}),
        ("no-show", {"no_show": False}),
    ):
        answer = await diary.call("POST", f"{path}/{action}", body)
        assert code(answer) == (409, "appointment_state", ["cancelled"])
    second = await diary.book(noa, clock("10:00"))  # its time is free again
    assert second["id"] != made["id"]
    past = await diary.book(noa, clock("07:00", 10), outside_rules=True)
    path = f"/appointments/{past['id']}/no-show"
    assert (await diary.ok("POST", path, {"no_show": True}))["status"] == "no_show"
    # Someone else took the time meanwhile: the mark cannot be taken back over them.
    await diary.book(noa, clock("07:30", 10), outside_rules=True)
    assert code(await diary.call("POST", path, {"no_show": False}))[1] == "time_taken"
    missing = await diary.call("POST", f"/appointments/{uuid.uuid4()}/cancel")
    assert missing.status_code == 404


async def test_no_name_phone_or_question_in_the_audit_or_a_log(
    diary: Diary, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await diary.own()
    await diary.ok("PUT", "/settings", {"questions": ["מה אורך השיער"]})
    noa = await diary.person("נועה לוי")
    made = await diary.book(noa, clock("10:00"))
    path = f"/appointments/{made['id']}"
    await diary.ok("POST", f"{path}/move", {"starts_at": clock("12:00")})
    refused = diary.booking(noa, clock("12:30"))
    assert (await diary.call("POST", "/appointments", refused)).status_code == 409
    bad = await diary.call(
        "POST", "/appointments", diary.booking(noa, clock("15:00"), phone="7654321x")
    )
    assert bad.status_code == 422 and "7654321" not in bad.text
    await diary.ok("POST", f"{path}/cancel")
    written = json.dumps(diary.audits(), ensure_ascii=False) + caplog.text
    for private in (NAME, "אורית", "7654321", "765-4321", "נועה", "אורך"):
        assert private not in written, private
    assert [action for action, _ in diary.audits()] == [
        "diary_mode.changed",
        "diary_rules.updated",
        "diary_staff.created",
        "diary_appointment.added",
        "diary_appointment.moved",
        "diary_appointment.cancelled",
    ]


# --- staff and settings ---


async def test_a_person_is_saved_whole_and_kept_when_inactive(diary: Diary) -> None:
    await diary.own()
    noa = await diary.person()
    await diary.book(noa, clock("10:00"))
    changed = await diary.ok(
        "PUT",
        f"/staff/{noa}",
        {
            "name": "נועה ב",
            "is_active": False,
            "hours": [{"weekday": 1, "starts_at": "10:00", "ends_at": "12:00"}],
        },
    )
    assert changed["hours"] == [
        {"weekday": 1, "starts_at": "10:00", "ends_at": "12:00"}
    ]
    assert changed["service_ids"] == [] and changed["upcoming_appointments"] == 1
    assert len(diary.rows()) == 1
    listed = (await diary.ok("GET", "/staff"))["staff"]
    assert [p["name"] for p in listed] == ["נועה ב"]
    for body in (
        {"name": "x", "service_ids": [str(uuid.uuid4())]},
        {"name": "x", "employee_id": str(uuid.uuid4())},
    ):
        answer = await diary.call("PUT", f"/staff/{noa}", body)
        assert code(answer) == (422, "validation_error", ["unknown"])
    missing = await diary.call("PUT", f"/staff/{uuid.uuid4()}", {"name": "x"})
    assert missing.status_code == 404


async def test_a_person_can_be_saved_as_shown_after_the_brain_lost_their_employee(
    diary: Diary,
) -> None:
    (employee,) = diary.target.sql(
        "insert into public.employees (business_id, name) "
        f"values ('{diary.business}', 'נועה') returning id"
    )
    noa = await diary.person(employee_id=employee)
    (shown,) = (await diary.ok("GET", "/staff"))["staff"]
    assert shown["employee_id"] == employee
    diary.target.sql(f"delete from public.employees where id = '{employee}'")
    diary.target.sql(f"delete from public.services where id = '{diary.cut}'")
    (shown,) = (await diary.ok("GET", "/staff"))["staff"]
    assert shown["employee_id"] is None and shown["service_ids"] == []
    form = {k: v for k, v in shown.items() if k not in ("id", "upcoming_appointments")}
    saved = await diary.ok("PUT", f"/staff/{noa}", {**form, "name": "נועה ב"})
    assert saved["name"] == "נועה ב"


@pytest.fixture
async def small(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Diary]:  # noqa: F811
    """Every limit of the diary at another value than its default."""
    settings = throwaway.settings.model_copy(
        update={
            "app_env": "local",
            "diary_staff_limit": 1,
            "diary_time_off_limit": 1,
            "diary_range_days": 7,
            "diary_free_days": 2,
            "diary_days_back": 0,
            "diary_days_ahead": 30,
        }
    )
    async for made in serve(settings, throwaway, auth_users):
        yield made


async def test_every_limit_is_the_setting(small: Diary) -> None:
    await small.own()
    noa = await small.person()
    second = await small.call("POST", "/staff", {"name": "דנה"})
    assert code(second)[:2] == (409, "entry_limit_reached")
    off = {"starts_at": clock("08:00"), "ends_at": clock("09:00")}
    await small.ok("POST", "/time-off", off)
    off = {"starts_at": clock("08:00", 12), "ends_at": clock("09:00", 12)}
    answer = await small.call("POST", "/time-off", off)
    assert code(answer)[:2] == (409, "entry_limit_reached")
    for path in ("/appointments", "/time-off"):
        week = span(clock("08:00", 11), clock("08:00", 18))
        assert (await small.call("GET", path, **week)).status_code == 200
        longer = span(clock("08:00", 11), clock("08:00", 19))
        assert code(await small.call("GET", path, **longer))[2] == ["range"]
    await small.free(last_day="2027-01-12")
    days: Json = {"first_day": "2027-01-11", "last_day": "2027-01-13"}
    answer = await small.call("GET", "/free-times", service_id=str(small.cut), **days)
    assert code(answer)[2] == ["range"]
    for starts_at in (clock("07:00", 10), "2027-02-10T10:00:00+02:00"):
        far = small.booking(noa, starts_at, outside_rules=True)
        answer = await small.call("POST", "/appointments", far)
        assert code(answer) == (422, "validation_error", ["out_of_range"])


async def test_writes_have_a_limit_and_reads_do_not(diary: Diary) -> None:
    for _ in range(120):
        await diary.ok("PUT", "/mode", {"mode": "google"})
    answer = await diary.call("PUT", "/mode", {"mode": "google"})
    assert code(answer)[:2] == (429, "rate_limited")
    await diary.ok("GET", "/settings")


async def test_the_rules_are_replaced_and_the_mode_stays(diary: Diary) -> None:
    await diary.own()
    rules = {
        "template": "hair_salon",
        "min_notice_minutes": 60,
        "horizon_days": 14,
        "gap_minutes": 10,
        "step_minutes": 30,
        "cancel_until_minutes": 120,
        "customer_picks_staff": False,
        "approval": "first_visit",
        "questions": ["מה אורך השיער?"],
    }
    assert await diary.ok("PUT", "/settings", rules) == {**rules, "mode": "own"}
    assert (await diary.ok("PUT", "/settings", {}))["gap_minutes"] == 0
    for bad in (
        {"horizon_days": 0},
        {"step_minutes": 7},
        {"gap_minutes": 121},
        {"questions": ["א", "ב", "ג", "ד"]},
        {"mode": "own"},
        {"template": "Hair salon"},
    ):
        assert (await diary.call("PUT", "/settings", bad)).status_code == 422, bad


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/appointments", {"from": clock("10:00"), "to": clock("10:00")}),
        ("/appointments", {"from": clock("10:00"), "to": "2027-06-01T10:00:00Z"}),
        ("/appointments", {"from": "2027-01-11T10:00:00", "to": clock("11:00")}),
        ("/time-off", {"from": "0001-01-01T00:00:00Z", "to": "0001-01-02T00:00:00Z"}),
        ("/free-times", {"first_day": "2027-01-11", "last_day": "2027-01-25"}),
        ("/free-times", {"first_day": "2027-01-11", "last_day": "2027-01-10"}),
        ("/free-times", {"first_day": "9999-12-31", "last_day": "9999-12-31"}),
    ],
)
async def test_a_range_that_makes_no_sense_is_422(
    diary: Diary, path: str, params: Json
) -> None:
    if path == "/free-times":
        params = {**params, "service_id": str(diary.cut)}
    assert (await diary.call("GET", path, **params)).status_code == 422


async def test_the_templates_are_listed_to_a_signed_in_user_only(diary: Diary) -> None:
    """T350: fixed data with the API's own defaults; it names no business."""
    path = "/v1/diary/templates"
    assert (await diary.client.get(path)).status_code == 401
    answer = await diary.client.get(path, headers=bearer(diary.users[1]))
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert [t["id"] for t in found["templates"]] == [
        "hair_salon",
        "barbershop",
        "nail_studio",
        "cosmetics",
    ]
    # What a business with no rules has: the screen compares against it.
    assert found["defaults"] == {
        name: value
        for name, value in (await diary.ok("GET", "/settings")).items()
        if name != "mode"
    }
