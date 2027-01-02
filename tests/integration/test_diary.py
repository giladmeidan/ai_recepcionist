"""Our own diary over HTTP and in the database (T347, ADR-046), on a throwaway database:
the real app, two real users, a clock that stands still (Sunday 10 January 2027, 08:00
in Israel).

By the brief's criteria: 1 and 2 overlap, by raw SQL, by two sessions at once and by two
requests at once; 3 free times over the stored rows (the pure rules are in
`apps/api/tests/test_diary_free.py`); 4 a refused move; 5 time off; 7 each role on each
route; 8 the same key; 9 no name or phone in the audit or a log; 10 the mode.
Criterion 6 is the tenant-isolation suite's, and one HTTP case here.

The last part is what a customer's booking asks of the diary (T352): the look and the
write, run as the worker's job principal and as a member. After it, a customer's move
and cancel (T353), at dates years ahead."""

import asyncio
import json
import logging
import traceback
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.core.settings import Settings
from aibos_api.modules.diary.appointments import insert_appointment, mark_no_show
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar
from aibos_api.modules.diary.customer import (
    DiaryRefused,
    Look,
    Refusal,
    Standing,
    Treatment,
    appointment_by_key,
    customer_book,
    customer_cancel,
    customer_look,
    customer_move,
    customer_upcoming,
)
from aibos_api.modules.diary.models import (
    AppointmentAnswer,
    AppointmentStatus,
    AppointmentView,
    CustomerBooking,
    CustomerChange,
)
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    PeopleCode,
    PeopleRefused,
    PersonAnswer,
    TreatmentAsk,
)
from aibos_api.modules.llm import SinkBinder
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.support.diary_mode import set_mode
from tests.support.throwaway_db import JobPrincipal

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
        set_mode(self.target.sql, self.business, "own")

    async def google(self) -> None:
        set_mode(self.target.sql, self.business, "google")

    async def switch(self) -> Json:
        """The owner's list with nothing to decide on, and the press."""
        seen = await self.ok("GET", "/switch")
        press = {name: seen[name] for name in ("seen_at", "fingerprint")}
        return await self.ok("POST", "/switch", press)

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
    now: datetime = NOW,
    clock: Callable[[], datetime] | None = None,
) -> AsyncIterator[Diary]:
    app = create_app(settings, clock=clock or (lambda: now), llm=llm)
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
    await diary.google()
    # Back on Google: nothing is deleted, the diary is readable and not writable.
    assert (await diary.ok("GET", f"/appointments/{made['id']}"))["status"] == "booked"
    for path, body in (
        ("move", {"starts_at": clock("12:00")}),
        ("cancel", None),
        ("no-show", {"no_show": True}),
    ):
        answer = await diary.call("POST", f"/appointments/{made['id']}/{path}", body)
        assert code(answer)[:2] == (409, "diary_off")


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


PRESS: Json = {"seen_at": NOW.isoformat(), "fingerprint": "0" * 64}


async def test_our_diary_cannot_be_switched_on_where_nobody_said_local(
    unsaid: Diary,
) -> None:
    await unsaid.person()
    for answer in (
        await unsaid.call("GET", "/switch"),
        await unsaid.call("POST", "/switch", PRESS),
    ):
        assert code(answer) == (409, "diary_mode_refused", [])


async def test_our_diary_cannot_be_switched_on_outside_the_local_setup(
    deployed: Diary,
) -> None:
    await deployed.person()
    for answer in (
        await deployed.call("GET", "/switch"),
        await deployed.call("POST", "/switch", PRESS),
    ):
        assert code(answer) == (409, "diary_mode_refused", [])
    assert (await deployed.ok("GET", "/settings"))["mode"] == "google"
    assert "diary_mode.changed" not in [action for action, _ in deployed.audits()]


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
    ):
        answer = await diary.call(method, path, body, user=stranger)
        assert answer.status_code == 404, path
    # Her own business, naming his person and his treatment.
    (theirs,) = seed(diary.target, Seed(stranger.id, "B"))
    diary.business = theirs
    await diary.own()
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
        await diary.ok("PUT", "/settings", {})
    answer = await diary.call("PUT", "/settings", {})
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
    assert await diary.ok("PUT", "/settings", rules) == {
        **rules,
        "mode": "own",
        "paused_at": None,
        "waitlist": False,
    }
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
        if name not in ("mode", "paused_at", "waitlist")
    }


# --- T352: what a customer's booking asks of the diary -------------------------------

ZONE = "Asia/Jerusalem"
VERIFIED = "+972541112223"
MARK = "XMARKER"


@pytest.fixture
async def job(
    diary: Diary,
    built: tuple[str, JobPrincipal],  # noqa: F811
) -> AsyncIterator[JobScope]:
    """The worker's own door: its login, the job role, one business a transaction."""
    database, principal = built
    engine = worker_engine(diary.target.settings, database, principal)
    try:
        yield business_scope(engine, job_role=principal.role)
    finally:
        await engine.dispose()


def pinned(diary: Diary, **over: Any) -> Treatment:
    """What the chat's published version says of the treatment."""
    values: dict[str, Any] = {
        "service_id": diary.cut,
        "name": "תספורת",
        "duration_minutes": 60,
        "time_zone": ZONE,
    }
    return Treatment(**{**values, **over})


def asked(staff_id: str, starts_at: str, **over: Any) -> CustomerBooking:
    values: dict[str, Any] = {
        "request_key": uuid.uuid4(),
        "staff_id": uuid.UUID(staff_id),
        "starts_at": datetime.fromisoformat(starts_at),
        "customer_name": NAME,
        "phone": VERIFIED,
    }
    return CustomerBooking(**{**values, **over})


async def look(
    diary: Diary,
    job: JobScope,
    first: int = 11,
    last: int = 11,
    *,
    treatment: Treatment | None = None,
    verified: str | None = VERIFIED,
) -> Look:
    async with job(diary.business) as session:
        return await customer_look(
            session,
            diary.business,
            treatment or pinned(diary),
            date(2027, 1, first),
            date(2027, 1, last),
            NOW,
            verified_phone=verified,
            as_job=True,
        )


def hours_of(found: Look, day: int = 11) -> dict[str, list[str]]:
    return {
        str(person.staff_id): [
            f"{s:%H:%M}" for s in person.starts if s.date() == date(2027, 1, day)
        ]
        for person in found.people
    }


async def book(
    diary: Diary,
    job: JobScope,
    booking: CustomerBooking,
    *,
    treatment: Treatment | None = None,
    verified: str | None = VERIFIED,
) -> tuple[AppointmentView, bool]:
    async with job(diary.business) as session:
        return await customer_book(
            session,
            diary.business,
            treatment or pinned(diary),
            booking,
            NOW,
            verified_phone=verified,
            as_job=True,
        )


async def refusal(awaited: Any) -> Refusal:
    with pytest.raises(DiaryRefused) as raised:
        await awaited
    return raised.value.reason


async def by_key(diary: Diary, job: JobScope, key: uuid.UUID) -> AppointmentView | None:
    async with job(diary.business) as session:
        return await appointment_by_key(session, diary.business, key, as_job=True)


def in_three_days(rules: Json | None = None) -> Json:
    return {"step_minutes": 60, "gap_minutes": 10, "horizon_days": 3, **(rules or {})}


async def test_a_customer_look_gives_each_person_s_times_by_the_rules(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    await diary.person("לא עובדת", is_active=False)
    await diary.person("בלי הטיפול", service_ids=[])
    await diary.ok("PUT", "/settings", in_three_days({"questions": ["מה אורך השיער?"]}))
    await diary.book(noa, clock("12:00"))
    gone = await diary.book(noa, clock("14:00", 12))
    await diary.ok("POST", f"/appointments/{gone['id']}/cancel")
    off = {"starts_at": clock("15:00"), "ends_at": clock("16:00")}
    await diary.ok("POST", "/time-off", off)

    # The published length is 120 minutes; the live Brain's 60 is not used.
    found = await look(
        diary, job, 10, 20, treatment=pinned(diary, duration_minutes=120)
    )
    # The diary's own order (by name), active people who do it, and no one else.
    assert [p.name for p in found.people] == ["דנה", "נועה"]
    assert hours_of(found) == {
        dana: ["09:00", "10:00", "11:00", "12:00", "13:00"],
        noa: ["09:00"],
    }
    # Today 08:00 and two hours' notice; three days ahead and no further.
    assert hours_of(found, 10)[dana][0] == "10:00"
    assert hours_of(found, 13)[dana] != []
    assert {s.day for p in found.people for s in p.starts} == {10, 11, 12, 13}
    # Booked appointments per local day: the cancelled one does not count.
    counts = {str(p.staff_id): dict(p.booked) for p in found.people}
    assert counts == {noa: {date(2027, 1, 11): 1}, dana: {}}
    assert found.rules.customer_picks_staff is True
    assert found.rules.questions == ["מה אורך השיער?"]
    assert str(found.people[0].starts[0].tzinfo) == ZONE


async def test_a_job_books_for_a_customer_and_the_answer_stays_with_it(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    staff = [await diary.person(name) for name in ("נועה", "דנה", "מיכל")]
    answers = [
        AppointmentAnswer(question="מה אורך השיער?", answer="ארוך\nמאוד"),
        AppointmentAnswer(question="יש רגישות?", answer=None),
    ]
    made = [
        await book(diary, job, asked(one, clock("10:00"), answers=answers))
        for one in staff
    ]
    assert [new for _, new in made] == [True, True, True]
    assert len(diary.rows()) == 3
    view = made[0][0]
    assert (view.service_name, view.customer_name) == ("תספורת", NAME)
    assert (view.status, view.answers) == (AppointmentStatus.BOOKED, answers)
    assert same(view.ends_at.isoformat(), clock("11:00"))
    # Over HTTP, for a member: each question with its answer or none.
    shown = await diary.ok("GET", f"/appointments/{view.id}")
    assert shown["answers"] == [a.model_dump() for a in answers]
    listed = await diary.ok(
        "GET", "/appointments", **span(clock("10:00"), clock("11:00"))
    )
    assert all(len(a["answers"]) == 2 for a in listed["appointments"])
    # One made by hand has none.
    by_hand = await diary.book(staff[0], clock("12:00"))
    assert by_hand["answers"] == []
    assert diary.target.sql(
        "select answers is null from public.diary_appointments "
        f"where id = '{by_hand['id']}'"
    ) == ["t"]
    # The job is no user: its audit rows have no actor.
    assert diary.target.sql(
        "select count(*) from public.audit_events where actor_user_id is null "
        f"and business_id = '{diary.business}' "
        "and action = 'diary_appointment.added'"
    ) == ["3"]


async def test_the_customer_write_is_one_appointment_per_key(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa, dana = await diary.person(), await diary.person("דנה")
    booking = asked(noa, clock("10:00"))
    assert await by_key(diary, job, booking.request_key) is None
    first, new = await book(diary, job, booking)
    again, repeated = await book(diary, job, booking)
    assert (new, repeated, again) == (True, False, first)
    assert await by_key(diary, job, booking.request_key) == first
    assert len(diary.rows()) == 1
    assert [a for a, _ in diary.audits()].count("diary_appointment.added") == 1
    # What the desk did since is what a repeat and a read say: nothing is made again.
    move = {"starts_at": clock("14:00"), "staff_id": dana}
    await diary.ok("POST", f"/appointments/{first.id}/move", move)
    moved, repeated = await book(diary, job, booking)
    assert (repeated, str(moved.staff_id), moved.id) == (False, dana, first.id)
    assert same(moved.starts_at.isoformat(), clock("14:00"))
    await diary.ok("POST", f"/appointments/{first.id}/cancel")
    cancelled, repeated = await book(diary, job, booking)
    assert (repeated, cancelled.status) == (False, AppointmentStatus.CANCELLED)
    assert len(diary.rows()) == 1
    # A booking that was made is still told of after the diary is switched off or
    # the salon starts to approve.
    await diary.ok("PUT", "/settings", {"approval": "always"})
    await diary.google()
    assert (await book(diary, job, booking))[1] is False
    found = await by_key(diary, job, booking.request_key)
    assert found is not None and found.status is AppointmentStatus.CANCELLED


async def test_the_customer_write_checks_every_rule_again(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    split = [
        {"weekday": day, "starts_at": start, "ends_at": end}
        for day in range(7)
        for start, end in (("09:00", "13:00"), ("14:00", "17:00"))
    ]
    noa = await diary.person(hours=split)
    away = await diary.person("לא עובדת", is_active=False)
    other = await diary.person("בלי הטיפול", service_ids=[])
    await diary.ok("PUT", "/settings", in_three_days())
    await diary.book(noa, clock("10:00"))
    off = {"starts_at": clock("15:00"), "ends_at": clock("16:00")}
    await diary.ok("POST", "/time-off", off)
    diary.target.sql(
        "insert into public.business_hours (business_id, on_date, is_closed) "
        f"values ('{diary.business}', '2027-01-12', true)"
    )
    before = diary.rows()
    cases = {
        "notice": (noa, clock("09:00", 10), Refusal.NOT_FREE),
        "horizon": (noa, clock("09:00", 14), Refusal.NOT_FREE),
        "off the step": (noa, clock("09:30", 13), Refusal.NOT_FREE),
        "the break": (noa, clock("13:00"), Refusal.NOT_FREE),
        "time off": (noa, clock("15:00"), Refusal.NOT_FREE),
        "a closed date": (noa, clock("10:00", 12), Refusal.NOT_FREE),
        "an inactive person": (away, clock("14:00"), Refusal.NOT_FREE),
        "not her treatment": (other, clock("14:00"), Refusal.NOT_FREE),
        "no such person": (str(uuid.uuid4()), clock("14:00"), Refusal.NOT_FREE),
        "taken": (noa, clock("10:00"), Refusal.TAKEN),
        "inside the gap": (noa, clock("11:00"), Refusal.TAKEN),
    }
    found = {
        label: await refusal(book(diary, job, asked(who, when)))
        for label, (who, when, _) in cases.items()
    }
    assert found == {label: expected for label, (_, _, expected) in cases.items()}
    assert diary.rows() == before
    # A rule that changed between the look and the yes.
    assert "14:00" in hours_of(await look(diary, job))[noa]
    later = {"starts_at": clock("14:00"), "ends_at": clock("15:00")}
    await diary.ok("POST", "/time-off", later)
    late = book(diary, job, asked(noa, clock("14:00")))
    assert await refusal(late) is Refusal.NOT_FREE
    assert diary.rows() == before


async def test_neither_looks_nor_books_where_the_whole_booking_is_refused(
    diary: Diary, job: JobScope
) -> None:
    noa = await diary.person()

    async def both(treatment: Treatment | None = None) -> set[Refusal]:
        return {
            await refusal(look(diary, job, treatment=treatment)),
            await refusal(
                book(diary, job, asked(noa, clock("10:00")), treatment=treatment)
            ),
        }

    assert await both() == {Refusal.DIARY_OFF}
    await diary.own()
    other_zone = pinned(diary, time_zone="Europe/London")
    assert await both(other_zone) == {Refusal.TIME_ZONE}
    no_length = pinned(diary, duration_minutes=None)
    assert await both(no_length) == {Refusal.NOT_BOOKABLE}
    deleted = pinned(diary, service_id=uuid.uuid4())
    assert await both(deleted) == {Refusal.NOT_BOOKABLE}
    nobody = pinned(diary, service_id=diary.color)
    assert await both(nobody) == {Refusal.NOT_BOOKABLE}
    await diary.ok("PUT", "/settings", {"approval": "always"})
    assert await both() == {Refusal.APPROVAL_NEEDED}
    assert diary.rows() == []


async def test_a_first_visit_needs_approval_until_the_number_has_been_here(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa = await diary.person()
    await diary.ok("PUT", "/settings", {"approval": "first_visit"})

    async def needs(verified: str | None) -> bool:
        try:
            await look(diary, job, verified=verified)
        except DiaryRefused as refused:
            assert refused.reason is Refusal.APPROVAL_NEEDED
            write = book(diary, job, asked(noa, clock("16:00")), verified=verified)
            assert await refusal(write) is Refusal.APPROVAL_NEEDED
            return True
        return False

    def past(hour: str, status: str = "booked", phone: str = VERIFIED) -> None:
        diary.target.sql(
            raw(
                diary, noa, clock(f"{hour}:00", 4), clock(f"{hour}:45", 4), status
            ).replace(STORED, phone)
        )

    assert await needs(VERIFIED)
    past("09", "cancelled")
    past("10", "no_show")
    past("11", phone="+972500000000")
    # A booked one that has not ended yet is not a visit.
    await diary.book(noa, clock("10:00"), phone=VERIFIED)
    assert await needs(VERIFIED)
    past("12")
    assert await needs(None)  # no verified number: the playground
    assert not await needs(VERIFIED)
    _, new = await book(diary, job, asked(noa, clock("16:00")))
    assert new


async def test_two_jobs_that_confirm_one_time_together_make_one_appointment(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa = await diary.person()

    async def one(hour: str) -> str:
        try:
            _, new = await book(diary, job, asked(noa, clock(hour)))
        except DiaryRefused as refused:
            return refused.reason.value
        return "booked" if new else "repeat"

    for hour in ("09:00", "10:00", "11:00", "12:00", "13:00"):
        answers = await asyncio.gather(one(hour), one(hour))
        assert sorted(answers) == ["booked", "time_taken"], hour
    assert len(diary.rows()) == 5


async def test_a_member_looks_and_books_only_from_the_desk_s_roles(
    diary: Diary, job: JobScope
) -> None:
    """The playground is a user: its role is checked here and Row-Level Security holds
    it whatever the code says."""
    await diary.own()
    noa = await diary.person()
    me = UserContext(user_id=diary.users[0].id)
    day = date(2027, 1, 11)

    async def as_member(user: UserContext, hour: str, as_job: bool = False) -> bool:
        async with user_session_scope(diary.factory, user) as session:
            await customer_look(
                session,
                diary.business,
                pinned(diary),
                day,
                day,
                NOW,
                verified_phone=None,
                as_job=as_job,
            )
            _, new = await customer_book(
                session,
                diary.business,
                pinned(diary),
                asked(noa, clock(hour)),
                NOW,
                verified_phone=None,
                as_job=as_job,
            )
            return new

    for role, hour in (("owner", "09:00"), ("operator", "10:00")):
        diary.role(role)
        assert await as_member(me, hour)
    diary.role("viewer")
    with pytest.raises(AppError) as refused:
        await as_member(me, "11:00")
    assert refused.value.status_code == 403
    with pytest.raises(AppError) as stranger:
        await as_member(UserContext(user_id=diary.users[1].id), "11:00")
    assert stranger.value.status_code == 404
    with pytest.raises(DBAPIError) as database:
        await as_member(me, "11:00", as_job=True)
    assert getattr(database.value.orig, "sqlstate", None) == "42501"
    # The member's entry is not a way in for the worker.
    with pytest.raises(DBAPIError):
        async with job(diary.business) as session:
            await appointment_by_key(session, diary.business, uuid.uuid4())
    assert len(diary.rows()) == 2


async def test_no_customer_text_in_the_audit_a_log_or_a_database_error(
    diary: Diary, job: JobScope, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await diary.own()
    noa = await diary.person()
    answer = AppointmentAnswer(question=f"{MARK}-question?", answer=f"{MARK}-answer")
    booking = asked(noa, clock("10:00"), customer_name=f"{MARK}-name", answers=[answer])
    await book(diary, job, booking)
    await book(diary, job, booking)
    taken = book(diary, job, asked(noa, clock("10:00"), customer_name=f"{MARK}-second"))
    assert await refusal(taken) is Refusal.TAKEN
    # A database error: four answers, past the model, meet the column's check.
    bad = asked(noa, clock("12:00")).model_copy(
        update={"customer_name": f"{MARK}-name", "answers": [answer] * 4}
    )
    with pytest.raises(IntegrityError) as raised:
        await book(diary, job, bad)
    assert getattr(raised.value.orig, "sqlstate", None) == "23514"
    written = (
        "".join(traceback.format_exception(raised.value))
        + str(raised.value)
        + json.dumps(diary.audits())
        + caplog.text
    )
    assert MARK not in written and VERIFIED not in written
    assert len(diary.rows()) == 1


async def test_the_answers_are_bounded_and_no_user_changes_them(diary: Diary) -> None:
    noa = await diary.person()
    one = {"question": "q", "answer": "a"}

    def stored(value: Any, hour: int) -> str:
        sql = raw(diary, noa, clock(f"{hour:02}:00"), clock(f"{hour:02}:30"))
        return sql.replace("request_key)", "request_key, answers)").replace(
            "gen_random_uuid())",
            f"gen_random_uuid(), '{json.dumps(value)}'::jsonb)",
        )

    good = {
        "one": stored([one], 9),
        "three, one unanswered": stored([one, one, {**one, "answer": None}], 10),
    }
    values: dict[str, Any] = {
        "none of them": [],
        "four": [one] * 4,
        "not an array": one,
        "a string": "q",
        "a JSON null": None,
        "not objects": ["q"],
        "an array inside": [[one]],
        "no question": [{"answer": "a"}],
        "no answer": [{"question": "q"}],
        "a number": [{"question": "q", "answer": 5}],
        "another key": [{**one, "note": "x"}],
        "too long": [{"question": "q", "answer": "a" * 4000}],
    }
    cases = {name: stored(value, 11) for name, value in values.items()}
    assert diary.target.sqlstates({**good, **cases}) == {
        **{name: None for name in good},
        **{name: "23514" for name in cases},
    }
    me = UserContext(user_id=diary.users[0].id)
    with pytest.raises(DBAPIError) as refused:
        async with user_session_scope(diary.factory, me) as session:
            await session.execute(
                text("update public.diary_appointments set answers = null")
            )
    assert getattr(refused.value.orig, "sqlstate", None) == "42501"


async def test_a_booking_across_a_clock_change_is_stored_with_its_true_length(
    diary: Diary, job: JobScope
) -> None:
    """Friday 26 March 2027: 02:00 becomes 03:00 in Israel. A sum on the wall clock
    would end the appointment an hour early."""
    await diary.own()
    nights = [
        {"weekday": day, "starts_at": "00:00", "ends_at": "06:00"} for day in range(7)
    ]
    noa = await diary.person(hours=nights)
    await diary.ok("PUT", "/settings", {"step_minutes": 60, "horizon_days": 180})
    start = datetime(2027, 3, 26, 1, 0, tzinfo=ZoneInfo(ZONE))
    made, new = await book(
        diary,
        job,
        asked(noa, clock("10:00")).model_copy(update={"starts_at": start}),
        treatment=pinned(diary, duration_minutes=120),
    )
    assert new and made.ends_at.timestamp() - made.starts_at.timestamp() == 7200
    assert diary.target.sql(
        "select extract(epoch from ends_at - starts_at)::int / 60 "
        f"from public.diary_appointments where business_id = '{diary.business}'"
    ) == ["120"]


async def test_a_look_over_more_days_than_one_look_holds_is_cut(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    await diary.person()
    found = await look(diary, job, 11, 31)
    days = {s.date() for p in found.people for s in p.starts}
    assert (min(days), max(days)) == (date(2027, 1, 11), date(2027, 1, 24))


async def test_a_value_the_database_cannot_read_is_quoted_in_no_error(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa = await diary.person()
    # Past the model, which refuses it: the driver's error would quote the answer.
    bad = AppointmentAnswer.model_construct(question="q", answer=f"{MARK}\x00")
    with pytest.raises(AppError) as raised:
        async with job(diary.business) as session:
            await insert_appointment(
                session,
                diary.business,
                staff_id=uuid.UUID(noa),
                service_id=diary.cut,
                service_name="S",
                starts_at=datetime.fromisoformat(clock("10:00")),
                ends_at=datetime.fromisoformat(clock("11:00")),
                customer_name=f"{MARK}-name",
                phone=VERIFIED,
                request_key=uuid.uuid4(),
                answers=[bad],
            )
    assert MARK not in "".join(traceback.format_exception(raised.value))
    assert diary.rows() == []


async def test_a_customer_look_and_write_read_no_one_else_s_details(
    diary: Diary, job: JobScope
) -> None:
    await diary.own()
    noa = await diary.person()
    await diary.book(noa, clock("12:00"))
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        await look(diary, job)
        taken = book(diary, job, asked(noa, clock("12:00")))
        assert await refusal(taken) is Refusal.TAKEN
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    reads = [s for s in seen if "from public.diary_appointments" in s]
    # The one read by key (the appointment of this booking) is whole; no other is.
    others = [s for s in reads if "request_key" not in s]
    assert others
    for statement in others:
        for column in ("customer_name", "phone", "answers"):
            assert column not in statement.split(" from ")[0]


@pytest.mark.parametrize("other", ["customer", "desk"])
async def test_two_times_that_meet_only_through_the_gap_never_both_book(
    diary: Diary, job: JobScope, other: str
) -> None:
    """The database's constraint does not see the gap: only the write lock keeps a
    10:00 and an 11:00 of one person, with a 30 minute gap, from both being written."""
    await diary.own()
    noa = await diary.person()
    await diary.ok("PUT", "/settings", {"step_minutes": 30, "gap_minutes": 30})

    async def customer(hour: str) -> bool:
        try:
            await book(diary, job, asked(noa, clock(hour)))
        except DiaryRefused as refused:
            assert refused.reason is Refusal.TAKEN
            return False
        return True

    async def desk(hour: str) -> bool:
        body = diary.booking(noa, clock(hour))
        answer = await diary.call("POST", "/appointments", body)
        assert answer.status_code in (201, 409), answer.text
        return answer.status_code == 201

    first = customer if other == "customer" else desk
    for _ in range(20):
        made = await asyncio.gather(first("10:00"), customer("11:00"))
        assert sum(made) == 1, diary.rows()
        diary.target.sql(
            "delete from public.diary_appointments "
            f"where business_id = '{diary.business}'"
        )


# --- T353: a customer moves or cancels an appointment she booked ---------------------

# Years ahead: the job's UPDATE policy asks the database's clock, not the app's.
LATER = datetime(2037, 1, 11, 6, 0, tzinfo=UTC)  # 08:00 in Israel


def ahead(hour: str, day: int = 12) -> str:
    return f"2037-01-{day:02}T{hour}:00+02:00"


def when(at: str) -> datetime:
    return datetime.fromisoformat(at)


@pytest.fixture
async def later(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Diary]:  # noqa: F811
    """The desk's app with its clock years ahead."""
    settings = throwaway.settings.model_copy(update={"app_env": "local"})
    async for made in serve(settings, throwaway, auth_users, now=LATER):
        yield made


@pytest.fixture
async def door(
    later: Diary,
    built: tuple[str, JobPrincipal],  # noqa: F811
) -> AsyncIterator[JobScope]:
    database, principal = built
    engine = worker_engine(later.target.settings, database, principal)
    try:
        yield business_scope(engine, job_role=principal.role)
    finally:
        await engine.dispose()


class Salon:
    """Our diary with נועה and דנה on whole hours, and the receptionist's own door:
    every booking, move and cancellation here is made as the worker's job."""

    def __init__(self, diary: Diary, job: JobScope) -> None:
        self.diary, self.job, self.business = diary, job, diary.business
        self.noa = self.dana = ""

    async def open(self, **rules: Any) -> "Salon":
        await self.diary.own()
        self.noa, self.dana = (
            await self.diary.person(),
            await self.diary.person("דנה"),
        )
        await self.rules(**rules)
        return self

    async def rules(self, **rules: Any) -> None:
        await self.diary.ok("PUT", "/settings", {"step_minutes": 60, **rules})

    async def book(
        self,
        staff: str,
        at: str,
        *,
        now: datetime = LATER,
        verified: str | None = VERIFIED,
        **over: Any,
    ) -> tuple[uuid.UUID, AppointmentView]:
        booking = asked(staff, at, **over)
        async with self.job(self.business) as session:
            made, new = await customer_book(
                session,
                self.business,
                pinned(self.diary),
                booking,
                now,
                verified_phone=verified,
                as_job=True,
            )
        assert new
        return booking.request_key, made

    async def move(
        self,
        key: uuid.UUID,
        shown: AppointmentView,
        staff: str,
        at: str,
        *,
        now: datetime = LATER,
        verified: str | None = VERIFIED,
        **treatment: Any,
    ) -> tuple[AppointmentView, bool]:
        async with self.job(self.business) as session:
            return await customer_move(
                session,
                self.business,
                pinned(self.diary, **treatment),
                key,
                Standing(shown.staff_id, shown.starts_at),
                uuid.UUID(staff),
                when(at),
                now,
                verified_phone=verified,
                as_job=True,
            )

    async def cancel(
        self, key: uuid.UUID, shown: AppointmentView, *, now: datetime = LATER
    ) -> tuple[AppointmentView, bool]:
        async with self.job(self.business) as session:
            return await customer_cancel(
                session,
                self.business,
                key,
                Standing(shown.staff_id, shown.starts_at),
                now,
                as_job=True,
            )

    async def starts(
        self,
        key: uuid.UUID | None,
        day: int = 12,
        *,
        now: datetime = LATER,
    ) -> dict[str, list[str]]:
        """A customer's look of one day, for moving the appointment of `key`."""
        async with self.job(self.business) as session:
            found = await customer_look(
                session,
                self.business,
                pinned(self.diary),
                date(2037, 1, day),
                date(2037, 1, day),
                now,
                verified_phone=VERIFIED,
                as_job=True,
                moving=key,
            )
        return {str(p.staff_id): [f"{s:%H:%M}" for s in p.starts] for p in found.people}

    async def changeable(
        self, *keys: uuid.UUID, now: datetime = LATER
    ) -> list[tuple[uuid.UUID, bool]]:
        async with self.job(self.business) as session:
            found = await customer_upcoming(
                session, self.business, keys, now, as_job=True
            )
        return [(one.request_key, one.changeable) for one in found]

    def stored(self) -> list[str]:
        """`<day> <time> <person> <status> <customer's change>` of each."""
        return self.diary.target.sql(
            "select to_char(a.starts_at at time zone 'Asia/Jerusalem', 'DD HH24:MI') "
            "|| ' ' || s.name || ' ' || a.status || ' ' "
            "|| coalesce(a.customer_change, '-') "
            "from public.diary_appointments a join public.diary_staff s "
            "on s.business_id = a.business_id and s.id = a.staff_id "
            f"where a.business_id = '{self.business}' order by a.starts_at, s.name"
        )

    def changes(self) -> list[tuple[str, Json]]:
        return [
            one
            for one in self.diary.audits()
            if one[0] in ("diary_appointment.moved", "diary_appointment.cancelled")
        ]


@pytest.fixture
async def salon(later: Diary, door: JobScope) -> Salon:
    return await Salon(later, door).open()


async def test_a_customer_moves_her_appointment_and_cancels_it(salon: Salon) -> None:
    noa, dana = salon.noa, salon.dana
    answer = AppointmentAnswer(question="מה אורך השיער?", answer="ארוך")
    key, made = await salon.book(noa, ahead("10:00"), answers=[answer])
    assert made.customer_change is None
    # The published length changed since: the appointment keeps its own.
    moved, new = await salon.move(key, made, noa, ahead("14:00"), duration_minutes=90)
    assert new and (moved.id, moved.status) == (made.id, AppointmentStatus.BOOKED)
    assert (moved.answers, moved.customer_change) == ([answer], CustomerChange.MOVED)
    assert moved.ends_at - moved.starts_at == timedelta(minutes=60)
    # The same yes again: the same answer, nothing written.
    assert await salon.move(key, made, noa, ahead("14:00")) == (moved, False)
    # Another person, on another day.
    other, new = await salon.move(key, moved, dana, ahead("11:00", 13))
    assert new and str(other.staff_id) == dana
    assert salon.stored() == ["13 11:00 דנה booked moved"]

    gone, new = await salon.cancel(key, other)
    assert new and (gone.status, gone.customer_change) == (
        AppointmentStatus.CANCELLED,
        CustomerChange.CANCELLED,
    )
    assert await salon.cancel(key, other) == (gone, False)
    shown = await salon.diary.ok("GET", f"/appointments/{made.id}")
    assert shown["customer_change"] == "cancelled"
    # Its time is free for others.
    await salon.book(dana, ahead("11:00", 13))
    assert sorted(salon.stored()) == [
        "13 11:00 דנה booked -",
        "13 11:00 דנה cancelled cancelled",
    ]
    assert salon.changes() == [
        (
            "diary_appointment.moved",
            {"staff_id": noa, "from_staff_id": noa, "by": "customer"},
        ),
        (
            "diary_appointment.moved",
            {"staff_id": dana, "from_staff_id": noa, "by": "customer"},
        ),
        ("diary_appointment.cancelled", {"staff_id": dana, "by": "customer"}),
    ]


async def test_only_what_the_receptionist_booked_can_be_changed(
    salon: Salon, auth_users: AuthUsers
) -> None:
    noa, target = salon.noa, salon.diary.target
    mine, _ = await salon.book(noa, ahead("09:00"))
    # The desk's, and one from before the migration (the desk's by the column).
    desk = await salon.diary.book(noa, ahead("10:00"))
    desk_key = uuid.UUID(
        target.sql(
            "select request_key from public.diary_appointments "
            f"where id = '{desk['id']}'"
        )[0]
    )
    old, _ = await salon.book(noa, ahead("11:00"))
    target.sql(
        "update public.diary_appointments set by_receptionist = false "
        f"where request_key = '{old}'"
    )
    assert target.sql(
        "select attmissingval::text from pg_attribute where attname = "
        "'by_receptionist' and attrelid = 'public.diary_appointments'::regclass"
    ) == ["{f}"]
    # Another business's, though the receptionist there booked it.
    (other,) = seed(target, Seed(auth_users[1].id, "B"))
    theirs = uuid.uuid4()
    target.sql(
        "insert into public.diary_staff (id, business_id, name) values "
        f"('{other}', '{other}', 'x'); "
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key, "
        f"by_receptionist) values ('{other}', '{other}', '{other}', 'S', "
        f"'{ahead('10:00')}', '{ahead('11:00')}', 'N', '{VERIFIED}', '{theirs}', true)"
    )
    before = salon.stored()

    assert await salon.changeable(mine, desk_key, old, theirs, uuid.uuid4()) == [
        (mine, True),
        (desk_key, False),
        (old, False),
    ]
    view = AppointmentView.model_validate(desk)
    for key in (desk_key, old, theirs, uuid.uuid4()):
        assert await refusal(salon.cancel(key, view)) is Refusal.NOT_CHANGEABLE
        move = salon.move(key, view, noa, ahead("15:00"))
        assert await refusal(move) is Refusal.NOT_CHANGEABLE
        look = salon.starts(key)
        assert await refusal(look) is Refusal.NOT_CHANGEABLE
    assert salon.stored() == before and salon.changes() == []
    assert target.sql(
        "select status || ' ' || coalesce(customer_change, '-') "
        f"from public.diary_appointments where request_key = '{theirs}'"
    ) == ["booked -"]


async def test_after_the_desk_s_change_the_summary_is_stale(salon: Salon) -> None:
    noa = salon.noa
    key, made = await salon.book(noa, ahead("10:00"))
    moved, _ = await salon.move(key, made, noa, ahead("11:00"))

    async def stale(shown: AppointmentView, stands: str) -> None:
        assert await refusal(salon.cancel(key, shown)) is Refusal.CHANGED
        move = salon.move(key, shown, noa, ahead("15:00"))
        assert await refusal(move) is Refusal.CHANGED
        assert salon.stored() == [stands]

    # Moved at the desk: the mark goes.
    path = f"/appointments/{made.id}"
    shown = await salon.diary.ok("POST", f"{path}/move", {"starts_at": ahead("12:00")})
    assert shown["customer_change"] is None
    await stale(moved, "12 12:00 נועה booked -")
    at_noon = AppointmentView.model_validate(shown)
    # Marked at the desk as not come, and back.
    await salon.move(key, at_noon, noa, ahead("13:00"))
    me = UserContext(user_id=salon.diary.users[0].id)
    for no_show, stands in (
        (True, "12 13:00 נועה no_show -"),
        (False, "12 13:00 נועה booked -"),
    ):
        async with user_session_scope(salon.diary.factory, me) as session:
            marked = await mark_no_show(
                session,
                salon.business,
                made.id,
                no_show,
                LATER + timedelta(days=2),
            )
        assert marked.customer_change is None and salon.stored() == [stands]
    at_one = marked
    # Cancelled at the desk, after the customer had moved it.
    again, _ = await salon.move(key, at_one, noa, ahead("14:00"))
    cancelled = await salon.diary.ok("POST", f"{path}/cancel")
    assert cancelled["customer_change"] is None
    await stale(again, "12 14:00 נועה cancelled -")


async def test_a_diary_switched_off_between_changes_nothing(salon: Salon) -> None:
    key, made = await salon.book(salon.noa, ahead("10:00"))
    await salon.diary.google()
    assert await refusal(salon.cancel(key, made)) is Refusal.DIARY_OFF
    move = salon.move(key, made, salon.noa, ahead("15:00"))
    assert await refusal(move) is Refusal.DIARY_OFF
    assert await salon.changeable(key) == [(key, False)]
    assert salon.stored() == ["12 10:00 נועה booked -"]


async def test_a_move_the_rules_refuse_keeps_the_old_time(salon: Salon) -> None:
    diary, noa, dana = salon.diary, salon.noa, salon.dana
    split = [
        {"weekday": day, "starts_at": start, "ends_at": end}
        for day in range(7)
        for start, end in (("09:00", "13:00"), ("14:00", "17:00"))
    ]
    await diary.ok(
        "PUT",
        f"/staff/{noa}",
        {"name": "נועה", "service_ids": [str(diary.cut)], "hours": split},
    )
    idle = await diary.person("לא עובדת", is_active=False)
    other_work = await diary.person("בלי הטיפול", service_ids=[])
    await salon.rules(horizon_days=10, gap_minutes=30)
    await diary.ok(
        "POST",
        "/time-off",
        {"staff_id": noa, "starts_at": ahead("15:00"), "ends_at": ahead("17:00")},
    )
    diary.target.sql(
        "insert into public.business_hours (business_id, on_date, is_closed) "
        f"values ('{diary.business}', '2037-01-13', true)"
    )
    key, made = await salon.book(noa, ahead("09:00"))
    await salon.book(noa, ahead("11:00"))
    before = salon.stored()

    refused = {
        "notice": (noa, ahead("09:00", 11), Refusal.NOT_FREE),
        "horizon": (noa, ahead("09:00", 25), Refusal.NOT_FREE),
        "step": (noa, ahead("09:30"), Refusal.NOT_FREE),
        "break": (noa, ahead("13:00"), Refusal.NOT_FREE),
        "time off": (noa, ahead("15:00"), Refusal.NOT_FREE),
        "closed date": (noa, ahead("10:00", 13), Refusal.NOT_FREE),
        "gap": (noa, ahead("12:00"), Refusal.TAKEN),
        "inactive": (idle, ahead("14:00"), Refusal.NOT_FREE),
        "does not do it": (other_work, ahead("14:00"), Refusal.NOT_FREE),
        # Where it stands already: nothing to mark as moved.
        "no change": (noa, ahead("09:00"), Refusal.NOT_FREE),
    }
    for why, (staff, at, reason) in refused.items():
        assert await refusal(salon.move(key, made, staff, at)) is reason, why
    # A treatment that is not the appointment's, or that the Brain no longer has.
    unpublished = salon.move(key, made, noa, ahead("14:00"), service_id=diary.color)
    assert await refusal(unpublished) is Refusal.NOT_BOOKABLE
    zone = salon.move(key, made, noa, ahead("14:00"), time_zone="Europe/London")
    assert await refusal(zone) is Refusal.TIME_ZONE
    await salon.rules(horizon_days=10, customer_picks_staff=False)
    person = salon.move(key, made, dana, ahead("14:00"))
    assert await refusal(person) is Refusal.NOT_FREE
    assert set(await salon.starts(key)) == {noa}
    diary.target.sql(
        f"delete from public.services where business_id = '{diary.business}' "
        f"and id = '{diary.cut}'"
    )
    deleted = salon.move(key, made, noa, ahead("14:00"))
    assert await refusal(deleted) is Refusal.NOT_BOOKABLE
    assert salon.stored() == before and salon.changes() == []


async def test_a_move_may_overlap_the_appointment_s_own_old_time(
    salon: Salon,
) -> None:
    noa, dana = salon.noa, salon.dana
    await salon.rules(step_minutes=15, gap_minutes=10)
    key, made = await salon.book(noa, ahead("10:00"))
    plain = (await salon.starts(None))[noa]
    assert "10:15" not in plain and "09:00" not in plain
    mine = await salon.starts(key)
    assert {"09:00", "09:45", "10:15", "10:30"} <= set(mine[noa])
    # Where it stands is never offered to her; another person at that time is.
    assert "10:00" not in mine[noa] and "10:00" in mine[dana]
    # The desk's times for a move count its own time as free, with its own length.
    found = await salon.diary.free(date(2037, 1, 12), for_customer=False)
    assert "10:15" not in found[noa]
    moving = await salon.diary.free(
        date(2037, 1, 12), for_customer=False, moving=str(made.id)
    )
    assert {"10:00", "10:15"} <= set(moving[noa])
    unknown = await salon.diary.call(
        "GET",
        "/free-times",
        service_id=str(salon.diary.cut),
        first_day="2037-01-12",
        last_day="2037-01-12",
        moving=str(uuid.uuid4()),
    )
    assert unknown.status_code == 404
    _, new = await salon.move(key, made, noa, ahead("10:15"))
    assert new and salon.stored() == ["12 10:15 נועה booked moved"]


async def test_the_times_for_a_desk_move_are_for_the_appointment_s_own_length(
    salon: Salon,
) -> None:
    """T353 review Q5: the treatment takes 60 minutes, this appointment 90."""
    noa = salon.noa
    await salon.rules(step_minutes=15, gap_minutes=10)
    made = await salon.diary.book(noa, ahead("10:00"), duration_minutes=90)
    await salon.diary.book(noa, ahead("13:00"))
    found = await salon.diary.ok(
        "GET",
        "/free-times",
        service_id=str(salon.diary.cut),
        first_day="2037-01-12",
        last_day="2037-01-12",
        for_customer=False,
        moving=made["id"],
    )
    assert found["duration_minutes"] == 90
    starts = (
        await salon.diary.free(date(2037, 1, 12), for_customer=False, moving=made["id"])
    )[noa]
    # 11:15 ends at 12:45, ten minutes before the next one; 11:30 would not.
    assert "11:15" in starts and "11:30" not in starts


async def answered(change: Any, done: str) -> str:
    """`done`, or the code of the diary's refusal."""
    try:
        await change
    except DiaryRefused as refused:
        return refused.reason.value
    return done


async def test_a_new_time_taken_meanwhile_leaves_the_old_one(salon: Salon) -> None:
    """Twenty rounds of a move against another customer's booking of the same time:
    exactly one of the two gets it."""
    noa = salon.noa
    for day in range(12, 32):
        key, made = await salon.book(noa, ahead("09:00", day))

        outcome = tuple(
            await asyncio.gather(
                answered(salon.move(key, made, noa, ahead("12:00", day)), "moved"),
                answered(salon.book(noa, ahead("12:00", day)), "booked"),
            )
        )
        assert outcome in (("moved", "time_taken"), ("time_taken", "booked")), day
        on_day = [row for row in salon.stored() if row.startswith(f"{day} ")]
        assert on_day == (
            [f"{day} 12:00 נועה booked moved"]
            if outcome[0] == "moved"
            else [f"{day} 09:00 נועה booked -", f"{day} 12:00 נועה booked -"]
        )


async def test_the_limit_is_before_the_appointment_s_present_start(
    salon: Salon,
) -> None:
    noa = salon.noa
    key, made = await salon.book(noa, ahead("10:00"))
    at_limit = when(ahead("10:00", 11))  # 24 hours before, the default
    inside = at_limit + timedelta(minutes=1)
    assert await salon.changeable(key, now=at_limit) == [(key, True)]
    assert await salon.changeable(key, now=inside) == [(key, False)]
    for refused in (
        salon.cancel(key, made, now=inside),
        salon.move(key, made, noa, ahead("14:00", 15), now=inside),
        salon.starts(key, 15, now=inside),
    ):
        assert await refusal(refused) is Refusal.TOO_LATE
    assert salon.stored() == ["12 10:00 נועה booked -"]
    moved, _ = await salon.move(key, made, noa, ahead("11:00"), now=at_limit)
    # No limit: until the start itself.
    await salon.rules(cancel_until_minutes=0)
    start = when(ahead("11:00"))
    assert await refusal(salon.cancel(key, moved, now=start)) is Refusal.TOO_LATE
    _, new = await salon.cancel(key, moved, now=start - timedelta(minutes=1))
    assert new


@pytest.mark.parametrize("approval", ["always", "first_visit"])
async def test_a_salon_that_approves_bookings_lets_her_cancel_not_move(
    salon: Salon, approval: str
) -> None:
    noa = salon.noa
    key, made = await salon.book(noa, ahead("10:00"))
    await salon.rules(approval=approval)
    move = salon.move(key, made, noa, ahead("14:00"))
    assert await refusal(move) is Refusal.APPROVAL_NEEDED
    assert await refusal(salon.starts(key)) is Refusal.APPROVAL_NEEDED
    if approval == "first_visit":
        # A visit that has ended: this number has been here.
        salon.diary.target.sql(
            "insert into public.diary_appointments (business_id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            f"request_key) values ('{salon.business}', '{noa}', '{salon.diary.cut}', "
            "'S', '2036-05-01 08:00+00', '2036-05-01 09:00+00', 'N', "
            f"'{VERIFIED}', gen_random_uuid())"
        )
        made, new = await salon.move(key, made, noa, ahead("14:00"))
        assert new
    _, new = await salon.cancel(key, made)
    assert new


async def test_changes_made_together_are_at_most_one(salon: Salon) -> None:
    noa, dana = salon.noa, salon.dana
    key, made = await salon.book(noa, ahead("10:00"))
    # One yes sent twice.
    twice = await asyncio.gather(
        *(salon.move(key, made, noa, ahead("11:00")) for _ in range(2))
    )
    assert sorted(new for _, new in twice) == [False, True]
    moved = twice[0][0]

    def to(staff: str) -> Any:
        return answered(salon.move(key, moved, staff, ahead("15:00")), "moved")

    # Two chats of one contact, two answers to the same present time.
    both = await asyncio.gather(to(noa), to(dana))
    assert sorted(both) == ["appointment_changed", "moved"]
    assert len(salon.changes()) == 2

    # The desk at the same moment.
    path = f"/appointments/{made.id}"
    now = AppointmentView.model_validate(await salon.diary.ok("GET", path))

    desk_body = {"starts_at": ahead("16:00")}
    said, desk = await asyncio.gather(
        answered(salon.cancel(key, now), "cancelled"),
        salon.diary.call("POST", f"{path}/move", desk_body),
    )
    (row,) = salon.stored()
    if said == "cancelled":
        assert desk.status_code == 409 and row.endswith("cancelled cancelled")
    else:
        assert (said, desk.status_code) == ("appointment_changed", 200)
        assert row.startswith("12 16:00 ") and row.endswith("booked -")


async def test_a_change_that_touches_no_row_is_refused(salon: Salon) -> None:
    """The code's clock says the appointment is ahead and the database's says it is
    not: the job's UPDATE finds no row, and that is no success."""
    noa, then = salon.noa, datetime(2021, 1, 10, 6, 0, tzinfo=UTC)
    key, made = await salon.book(noa, "2021-01-12T10:00:00+02:00", now=then)
    cancel = salon.cancel(key, made, now=then)
    assert await refusal(cancel) is Refusal.CHANGED
    move = salon.move(key, made, noa, "2021-01-12T14:00:00+02:00", now=then)
    assert await refusal(move) is Refusal.CHANGED
    assert salon.stored() == ["12 10:00 נועה booked -"] and salon.changes() == []


def calendar_of(salon: Salon) -> DiaryCalendar:
    return DiaryCalendar(lambda: salon.job(salon.business), salon.business, as_job=True)


def treatment_ask(salon: Salon) -> TreatmentAsk:
    return TreatmentAsk(salon.diary.cut, "תספורת", 60, ZONE)


async def test_the_calendar_moves_and_cancels_by_the_event_id(
    salon: Salon,
) -> None:
    noa = uuid.UUID(salon.noa)
    calendar, ask, event_id = calendar_of(salon), treatment_ask(salon), "a" * 20
    start, new_start = when(ahead("10:00")), when(ahead("14:00"))
    await calendar.book(
        ask,
        event_id=event_id,
        person_id=noa,
        start=start,
        customer_name=NAME,
        phone=VERIFIED,
        answers=[],
        now=LATER,
        verified_phone=VERIFIED,
    )
    (one,) = await calendar.upcoming([event_id, "b" * 20], now=LATER)
    assert (one.event_id, one.person_id, one.person_name) == (event_id, noa, "נועה")
    assert (one.service_id, one.service_name) == (salon.diary.cut, "תספורת")
    assert (one.start, one.end, one.changeable) == (
        start,
        start + timedelta(hours=1),
        True,
    )
    # Nothing to list: no call of the database is needed, and past ones are gone.
    assert await calendar.upcoming([], now=LATER) == ()
    assert await calendar.upcoming([event_id], now=when(ahead("10:00"))) == ()

    look = await calendar.look(
        ask,
        date(2037, 1, 12),
        date(2037, 1, 12),
        now=LATER,
        verified_phone=VERIFIED,
        moving=event_id,
    )
    mine = next(p for p in look.people if p.person_id == noa)
    assert start not in mine.starts and new_start in mine.starts

    async def move(
        shown: datetime, to: datetime, event: str = event_id, now: datetime = LATER
    ) -> Any:
        return await calendar.move(
            ask,
            event_id=event,
            shown_person_id=noa,
            shown_start=shown,
            person_id=noa,
            start=to,
            now=now,
            verified_phone=VERIFIED,
        )

    done = await move(start, new_start)
    assert (done.start, done.booked, done.customer_change) == (new_start, True, "moved")
    assert await calendar.read_booking(event_id) == done
    with pytest.raises(PeopleRefused) as stale:
        await move(start, when(ahead("15:00")))
    assert stale.value.code is PeopleCode.CHANGED
    with pytest.raises(CalendarError) as not_free:
        await move(new_start, when(ahead("23:00")))
    assert not_free.value.code is CalendarCode.SLOT_TAKEN
    with pytest.raises(PeopleRefused) as late:
        await move(new_start, start, now=new_start)
    assert late.value.code is PeopleCode.TOO_LATE
    with pytest.raises(PeopleRefused) as unknown:
        await move(start, new_start, event="b" * 20)
    assert unknown.value.code is PeopleCode.NOT_CHANGEABLE

    async def cancel(shown: datetime) -> Any:
        return await calendar.cancel(
            event_id=event_id,
            shown_person_id=noa,
            shown_start=shown,
            now=LATER,
        )

    gone = await cancel(new_start)
    assert (gone.booked, gone.customer_change) == (False, "cancelled")
    assert await cancel(new_start) == gone
    assert await calendar.upcoming([event_id], now=LATER) == ()


async def test_a_change_leaves_no_customer_text_in_the_audit_a_log_or_an_error(
    salon: Salon, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    noa = uuid.UUID(salon.noa)
    calendar, ask, event_id = calendar_of(salon), treatment_ask(salon), "c" * 20
    start = when(ahead("10:00"))
    await calendar.book(
        ask,
        event_id=event_id,
        person_id=noa,
        start=start,
        customer_name=f"{MARK}-name",
        phone=VERIFIED,
        answers=[PersonAnswer(f"{MARK}-question?", f"{MARK}-answer")],
        now=LATER,
        verified_phone=VERIFIED,
    )
    # A database error that quotes the whole row it refused.
    target = salon.diary.target
    target.sql(
        "create function public.t353_fail() returns trigger language plpgsql as "
        "$$ begin raise exception '%', old::text; end $$"
    )
    target.sql(
        "create trigger t353_fail before update on public.diary_appointments "
        "for each row execute function public.t353_fail()"
    )
    raised: list[CalendarError] = []
    try:
        with pytest.raises(CalendarError) as cancelled:
            await calendar.cancel(
                event_id=event_id,
                shown_person_id=noa,
                shown_start=start,
                now=LATER,
            )
        raised.append(cancelled.value)
        with pytest.raises(CalendarError) as moved:
            await calendar.move(
                ask,
                event_id=event_id,
                shown_person_id=noa,
                shown_start=start,
                person_id=noa,
                start=when(ahead("14:00")),
                now=LATER,
                verified_phone=VERIFIED,
            )
        raised.append(moved.value)
    finally:
        target.sql("drop trigger t353_fail on public.diary_appointments")
        target.sql("drop function public.t353_fail()")
    assert [e.code for e in raised] == [CalendarCode.UNAVAILABLE] * 2
    assert salon.stored() == ["12 10:00 נועה booked -"]
    await calendar.cancel(
        event_id=event_id, shown_person_id=noa, shown_start=start, now=LATER
    )
    written = (
        "".join("".join(traceback.format_exception(e)) for e in raised)
        + json.dumps(salon.diary.audits())
        + caplog.text
    )
    assert MARK not in written and VERIFIED not in written
