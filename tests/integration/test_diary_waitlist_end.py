"""How a booking or a move ends a waiting request (T394 step 2, criteria 8, 9 and 12),
on a throwaway database: the desk over HTTP, and the customer's own booking and move as
the worker's job role. The clock stands in 2037 (`test_diary.LATER`), because the job's
UPDATE policy asks the database's own clock."""

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

import pytest
from aibos_api.modules.diary import appointments, customer
from aibos_api.modules.diary.customer import customer_book
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text

from tests.integration.test_businesses import Seed, seed
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import (  # noqa: F401
    LATER,
    NAME,
    VERIFIED,
    Salon,
    ahead,
    asked,
    code,
    door,
    later,
    pinned,
    when,
)

pytestmark = pytest.mark.anyio

Json = dict[str, Any]
# A request of `VERIFIED` for the cut, on Monday 12 and Tuesday 13 January 2037 from
# 10:00 to before 15:00.
DAYS = {"first_day": "2037-01-12", "last_day": "2037-01-13"}
HOURS = {"from_time": "10:00", "until_time": "15:00"}


class Waited(Salon):
    """The diary with נועה and דנה, its list on, and the doors of a booking."""

    async def waits(self, phone: str = VERIFIED, **fields: Any) -> str:
        body = {
            "customer_name": NAME,
            "phone": phone,
            "service_id": str(self.diary.cut),
            "any_time": False,
            **DAYS,
            **HOURS,
            **fields,
        }
        made = await self.diary.ok("POST", "/waitlist", body)
        return str(made["row"]["id"])

    def waiting(self) -> list[str]:
        return self.diary.target.sql(
            "select id from public.diary_waitlist order by created_at, id"
        )

    async def desk(self, at: str, **fields: Any) -> Any:
        body = self.diary.booking(self.noa, at, **{"phone": VERIFIED, **fields})
        return await self.diary.call("POST", "/appointments", body)

    async def desk_move(self, appointment: Any, at: str, **fields: Any) -> Any:
        path = f"/appointments/{appointment}/move"
        return await self.diary.call("POST", path, {"starts_at": at, **fields})

    def events(self) -> list[Json]:
        """The payloads of the appointments' events, oldest first."""
        return [p for a, p in self.diary.audits() if a.startswith("diary_appointment.")]


@pytest.fixture
async def salon(later: Any, door: Any) -> Waited:  # noqa: F811
    made = Waited(later, door)
    await made.open()
    await later.ok("PUT", "/waitlist/switch", {"on": True})
    return made


@pytest.mark.parametrize("path", ["desk", "desk_move", "book", "move"])
@pytest.mark.parametrize(
    ("at", "fields", "ends"),
    [
        ("12 10:00", {}, True),  # the first start of the hours, on the first day
        ("13 14:00", {}, True),
        ("12 09:00", {}, False),
        ("12 15:00", {}, False),  # before, not at
        ("14 10:00", {}, False),
        ("13 10:00", {"weekdays": [2]}, True),  # a Tuesday
        ("12 10:00", {"weekdays": [2]}, False),
        ("16 16:00", {"any_time": True}, True),
        ("12 10:00", {"staff": True}, True),  # she waited for the other person
        ("12 10:00", {"off": True}, True),  # the list is turned off
        ("12 10:00", {"phone": "+972541112224"}, False),
    ],
)
async def test_what_is_inside_the_request_ends_it_and_nothing_else(
    path: str, at: str, fields: Json, ends: bool, salon: Waited
) -> None:
    day, hour = at.split()
    start = ahead(hour, int(day))
    extra = {k: v for k, v in fields.items() if k not in ("staff", "off")}
    if extra.get("any_time"):
        extra |= dict.fromkeys((*DAYS, *HOURS))
    if fields.get("staff"):
        extra["staff_id"] = salon.dana
    if path in ("desk", "book"):
        mine = await salon.waits(**extra)
    else:  # a far appointment first: made before the request, it ends nothing
        far = ahead("16:00", 20)
        key, made = await salon.book(salon.noa, far)
        mine = await salon.waits(**extra)
    other = await salon.waits(phone="+972507777777")
    if fields.get("off"):
        await salon.diary.ok("PUT", "/waitlist/switch", {"on": False})
    if path == "desk":
        assert (await salon.desk(start)).status_code == 201
    elif path == "desk_move":
        assert (await salon.desk_move(made.id, start)).status_code == 200
    elif path == "book":
        await salon.book(salon.noa, start)
    else:
        await salon.move(key, made, salon.noa, start)
    assert sorted(salon.waiting()) == sorted([other] if ends else [mine, other])
    assert salon.events()[-1].get("waitlist_ended") == (1 if ends else None)


@pytest.mark.parametrize("path", ["desk", "desk_move", "book", "move"])
@pytest.mark.parametrize(
    ("day", "ends"),
    [(13, True), (19, False)],  # sooner than what she has, and later
)
async def test_who_waits_for_any_time_and_has_one_waits_for_something_sooner(
    path: str, day: int, ends: bool, salon: Waited
) -> None:
    key, made = await salon.book(salon.noa, ahead("16:00", 15))
    # A later one of hers, and one that was cancelled: neither is what she has.
    far_key, far = await salon.book(salon.noa, ahead("16:00", 20))
    off = (await salon.desk(ahead("10:00"))).json()["id"]
    await salon.diary.ok("POST", f"/appointments/{off}/cancel")
    mine = await salon.waits(any_time=True, **dict.fromkeys((*DAYS, *HOURS)))
    start = ahead("11:00", day)
    if path == "desk":
        assert (await salon.desk(start)).status_code == 201
    elif path == "desk_move":
        # Moving the later one nearer is still after the one she has.
        nearer = await salon.desk_move(far.id, ahead("16:00", 16))
        assert nearer.status_code == 200 and salon.waiting() == [mine]
        assert (await salon.desk_move(made.id, start)).status_code == 200
    elif path == "book":
        await salon.book(salon.noa, start)
    else:
        await salon.move(far_key, far, salon.noa, ahead("16:00", 16))
        assert salon.waiting() == [mine]
        await salon.move(key, made, salon.noa, start)
    assert salon.waiting() == ([] if ends else [mine])


async def test_saved_from_the_row_a_later_time_ends_it_too(salon: Waited) -> None:
    made = (await salon.desk(ahead("10:00", 15))).json()["id"]
    any_time = {"any_time": True, **dict.fromkeys((*DAYS, *HOURS))}
    mine = await salon.waits(**any_time)
    booked = await salon.desk(ahead("10:00", 19), waitlist_id=mine)
    assert booked.status_code == 201 and salon.waiting() == []
    mine = await salon.waits(**any_time)
    moved = await salon.desk_move(made, ahead("10:00", 20), waitlist_id=mine)
    assert moved.status_code == 200 and salon.waiting() == []


@pytest.mark.parametrize("verified", [None, "+972541112224"])
async def test_a_number_the_channel_did_not_give_ends_nothing(
    verified: str | None, salon: Waited
) -> None:
    """Anybody can type a waiting customer's number: the row stays, and shows it."""
    mine = await salon.waits()

    async def shown(at: str) -> None:
        (row,) = (await salon.diary.ok("GET", "/waitlist"))["rows"]
        assert row["id"] == mine
        assert datetime.fromisoformat(row["appointment"]["starts_at"]) == when(at)
        assert "waitlist_ended" not in salon.events()[-1]

    start = ahead("10:00")
    key, made = await salon.book(salon.noa, start, verified=verified)
    await shown(start)
    later_on = ahead("12:00")
    moved, _ = await salon.move(key, made, salon.noa, later_on, verified=verified)
    await shown(later_on)
    # From the number itself, the same move ends it.
    await salon.move(key, moved, salon.noa, start)
    assert salon.waiting() == []


async def test_another_treatment_s_booking_ends_nothing(salon: Waited) -> None:
    diary = salon.diary
    mine = await salon.waits()
    booked = await salon.desk(
        ahead("10:00"),
        service_id=str(diary.color),
        duration_minutes=60,
        outside_rules=True,
    )
    assert booked.status_code == 201
    assert salon.waiting() == [mine]


async def test_the_playground_s_booking_ends_it_with_the_member_s_own_rights(
    salon: Waited,
) -> None:
    await salon.waits()
    me = UserContext(user_id=salon.diary.users[0].id)
    async with user_session_scope(salon.diary.factory, me) as session:
        await customer_book(
            session,
            salon.business,
            pinned(salon.diary),
            asked(salon.noa, ahead("10:00")),
            LATER,
            verified_phone=VERIFIED,
        )
    assert salon.waiting() == []


@pytest.mark.parametrize("path", ["desk", "desk_move", "book", "move"])
async def test_a_failure_after_the_write_keeps_the_request_and_makes_nothing(
    path: str, salon: Waited, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, made = await salon.book(salon.noa, ahead("16:00", 20))
    mine = await salon.waits()
    before = salon.stored()

    async def broken(*_: Any, **said: Any) -> None:
        assert said["waitlist_ended"] == 1  # the request was deleted by now
        raise RuntimeError("the audit failed")

    monkeypatch.setattr(appointments, "audit_appointment", broken)
    monkeypatch.setattr(customer, "audit_appointment", broken)
    start = ahead("10:00")
    if path == "desk":
        assert (await salon.desk(start)).status_code == 500
    elif path == "desk_move":
        assert (await salon.desk_move(made.id, start)).status_code == 500
    else:
        with pytest.raises(RuntimeError):
            if path == "book":
                await salon.book(salon.noa, start)
            else:
                await salon.move(key, made, salon.noa, start)
    assert (salon.waiting(), salon.stored()) == ([mine], before)


async def test_saved_from_the_row_it_always_ends_and_once_gone_nothing_is_booked(
    salon: Waited,
) -> None:
    # The desk books her outside what she asked for, and with another number.
    mine = await salon.waits()
    late = ahead("16:00")
    first = salon.diary.booking(salon.noa, late, waitlist_id=mine)
    made = await salon.diary.call("POST", "/appointments", first)
    assert made.status_code == 201 and salon.waiting() == []
    assert salon.events()[-1]["waitlist_ended"] == 1
    # The answer was lost: the same form again is the same appointment.
    again = await salon.diary.call("POST", "/appointments", first)
    assert (again.status_code, again.json()) == (200, made.json())
    # Another form of that row, for a time that is free and for the one now taken.
    for at in (ahead("12:00"), late):
        gone = await salon.desk(at, waitlist_id=mine)
        assert code(gone) == (409, "waitlist_gone", [])
    path = f"/appointments/{made.json()['id']}"
    moved = await salon.desk_move(made.json()["id"], ahead("12:00"), waitlist_id=mine)
    assert code(moved) == (409, "waitlist_gone", [])
    assert await salon.diary.ok("GET", path) == made.json()
    # One of another salon is not there either.
    (other,) = seed(salon.diary.target, Seed(salon.diary.users[0].id, "B"))
    (theirs,) = salon.diary.target.sql(
        "insert into public.diary_waitlist (business_id, customer_name, phone, "
        "service_id, any_time, first_day, last_day) values "
        f"('{other}', 'x', '{VERIFIED}', '{salon.diary.cut}', true, '2037-01-12', "
        "'2037-01-13') returning id"
    )
    # ... nor ended by a booking of the same number and treatment here.
    for named in (theirs, str(uuid.uuid4())):
        answer = await salon.desk(ahead("10:00"), waitlist_id=named)
        assert code(answer) == (409, "waitlist_gone", [])
    assert (await salon.desk(ahead("10:00"))).status_code == 201
    await salon.book(salon.noa, ahead("11:00"))
    assert salon.waiting() == [theirs]


async def test_a_move_saved_from_the_row_ends_it_and_can_be_sent_again(
    salon: Waited,
) -> None:
    made = (await salon.desk(ahead("16:00", 20))).json()
    mine = await salon.waits()
    other = await salon.waits(phone="+972507777777")
    press = {"waitlist_id": mine, "outside_rules": False}
    for _ in range(2):  # the second time it stands there already
        moved = await salon.desk_move(made["id"], ahead("16:00"), **press)
        assert moved.status_code == 200, moved.text
    assert salon.waiting() == [other]
    # Where it stands already, from another row: nothing moves, and that one ends.
    moved = await salon.desk_move(made["id"], ahead("16:00"), waitlist_id=other)
    assert moved.status_code == 200 and salon.waiting() == []
    assert [a for a, _ in salon.diary.audits()][-3:] == [
        "diary_waitlist.added",
        "diary_appointment.moved",
        "diary_waitlist.removed",
    ]


async def test_one_row_in_two_tabs_and_two_rows_for_one_time(salon: Waited) -> None:
    for hour in ("10:00", "11:00", "12:00"):
        # Two tabs of one row, each with a time of its own that is free.
        mine = await salon.waits()
        tabs = await asyncio.gather(
            salon.desk(ahead(hour), waitlist_id=mine),
            salon.desk(ahead(hour, 13), waitlist_id=mine),
        )
        assert sorted(t.status_code for t in tabs) == [201, 409]
        (lost,) = [t for t in tabs if t.status_code == 409]
        assert code(lost) == (409, "waitlist_gone", [])
        assert salon.waiting() == []
    assert len(salon.stored()) == 3
    # Two customers, one time.
    phones = ("+972501111111", "+972502222222")
    rows = [await salon.waits(phone=phone) for phone in phones]
    both = await asyncio.gather(
        *(
            salon.desk(ahead("14:00"), phone=phone, waitlist_id=row)
            for phone, row in zip(phones, rows, strict=True)
        )
    )
    assert sorted(t.status_code for t in both) == [201, 409]
    lost_at = [t.status_code for t in both].index(409)
    assert code(both[lost_at])[1] == "time_taken"
    assert salon.waiting() == [rows[lost_at]]  # still waits


async def test_her_booking_and_the_desk_s_from_her_row_at_one_moment(
    salon: Waited,
) -> None:
    """She confirms in the chat as the desk saves the form of her row."""
    for hour in ("10:00", "11:00", "12:00"):
        mine = await salon.waits()
        chat, desk = await asyncio.gather(
            salon.book(salon.noa, ahead(hour)),
            salon.desk(ahead(hour, 13), waitlist_id=mine),
        )
        assert chat[1].status.value == "booked"  # hers is never lost to the row
        # The desk was first and both stand, or its row was gone.
        if desk.status_code != 201:
            assert code(desk) == (409, "waitlist_gone", [])
        assert salon.waiting() == []


async def test_an_error_while_a_request_ends_says_nothing_of_the_customer(
    salon: Waited, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mine = await salon.waits()
    target = salon.diary.target
    target.sql(
        "create function public.t394() returns trigger language plpgsql as "
        "'begin raise exception ''no''; end'; create trigger t394 before delete on "
        "public.diary_waitlist for each row execute function public.t394()"
    )
    try:
        desk = await salon.desk(ahead("10:00"))
        assert desk.status_code == 500
        with pytest.raises(Exception, match="no") as raised:
            await salon.book(salon.noa, ahead("10:00"))
    finally:
        target.sql("drop function public.t394() cascade")
    assert (salon.waiting(), salon.stored()) == ([mine], [])
    written = caplog.text + desk.text + str(raised.value) + str(salon.diary.audits())
    for private in (NAME, VERIFIED, VERIFIED[1:]):
        assert private not in written


async def test_the_worker_s_functions_give_days_and_end_only_what_they_may(
    salon: Waited,
) -> None:
    """As the job role: by the appointment it made itself and no other, in its salon."""
    other = await salon.waits(phone="+972507777777")
    made = (await salon.desk(ahead("16:00", 20))).json()["id"]  # the desk's
    _, hers = await salon.book(salon.dana, ahead("16:00", 20))
    mine = await salon.waits()
    table = "public.diary_appointments"

    async def call(sql: str, **values: Any) -> list[tuple[Any, ...]]:
        async with salon.job(salon.business) as session:
            return [tuple(r) for r in await session.execute(text(sql), values)]

    asks = "select * from private.waitlist_asks(:a)"
    ends = "select private.waitlist_end(:a, cast(:ids as uuid[]))"
    ((found, _, first, last, *_),) = await call(asks, a=hers.id)
    assert (str(found), str(first), str(last)) == (mine, *DAYS.values())
    both = [mine, other]
    assert await call(asks, a=made) == []
    assert await call(ends, a=made, ids=both) == [(0,)]
    salon.diary.target.sql(f"update {table} set status = 'cancelled'")
    assert await call(ends, a=hers.id, ids=both) == [(0,)]
    salon.diary.target.sql(f"update {table} set status = 'booked'")
    (theirs,) = seed(salon.diary.target, Seed(salon.diary.users[0].id, "B"))
    async with salon.job(theirs) as session:
        assert (await session.execute(text(asks), {"a": hers.id})).all() == []
        ended = await session.scalar(text(ends), {"a": hers.id, "ids": both})
    assert ended == 0 and sorted(salon.waiting()) == sorted(both)
    assert await call(ends, a=hers.id, ids=both) == [(1,)]
    assert salon.waiting() == [other]
