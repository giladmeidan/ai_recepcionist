"""The gift of a regular customer (T373) over HTTP and in the database, on the diary
tests' throwaway database. The clock stands on Sunday 10 January 2027, 08:00 in Israel
unless a test moves it. The count's own rules are pure and tested in
`apps/api/tests/test_diary_gift_*.py`; here is what the routes read and write.

Appointments of past days are put in with SQL: the desk cannot add that far back."""

# The imported fixtures are used by name, as pytest wants them.
# ruff: noqa: F811

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.diary import gift_desk
from aibos_api.modules.llm import ProviderTimeout
from aibos_api.modules.llm.fake import ScriptedLLM, scripted_reply
from sqlalchemy import Engine, event

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    seed,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import Diary, Json, code

pytestmark = pytest.mark.anyio

ZONE = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2027, 1, 10, 8, 0, tzinfo=ZONE)
# Planted: none of them may reach a log, the audit or the model.
PHONE = "+972541112233"
OTHER_PHONE = "+972544445566"
NAME = "אביטל שושני"
GIFT = "מסכת לחות קטנה"
GOOD = {"visits": 5, "gift": "חפיפה וקרם", "reason": "הלקוחות חוזרים בערך כל 5 שבועות."}


class Gift(Diary):
    """The diary's business on our diary, with one person, a clock a test moves and a
    scripted model."""

    now = NOW
    model: ScriptedLLM
    noa: str

    def visit(
        self,
        days_ago: int,
        hour: str = "09:00",
        *,
        phone: str = PHONE,
        status: str = "booked",
        business: uuid.UUID | None = None,
    ) -> str:
        """An appointment of 30 minutes, `days_ago` local days before 10 January
        (negative: after it)."""
        one = str(uuid.uuid4())
        day = NOW.date() - timedelta(days=days_ago)
        start = datetime.fromisoformat(f"{day}T{hour}").replace(tzinfo=ZONE)
        self.target.sql(
            "insert into public.diary_appointments (business_id, id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            f"status, request_key) values ('{business or self.business}', '{one}', "
            f"'{self.noa if business is None else business}', '{self.cut}', 'תספורת', "
            f"'{start.isoformat()}', '{(start + timedelta(minutes=30)).isoformat()}', "
            f"'{NAME}', '{phone}', '{status}', '{one}')"
        )
        return one

    async def rule(
        self, visits: int = 3, gift: str = GIFT, on: bool = True, **kw: Any
    ) -> Json:
        return await self.ok(
            "PUT", "/gift", {"visits": visits, "gift": gift, "on": on}, **kw
        )

    async def on(self, visits: int = 3, *, days_ago: int = 60) -> None:
        """Turn the gift on as if `days_ago` days before now, then come back."""
        now, self.now = self.now, self.now - timedelta(days=days_ago)
        await self.rule(visits)
        self.now = now

    async def day(self, first: int = -14, last: int = 40, **kw: Any) -> Json:
        """The appointments from `last` days ago to `-first` days ahead."""
        span: Json = {
            "from": (NOW - timedelta(days=last)).isoformat(),
            "to": (NOW - timedelta(days=first)).isoformat(),
        }
        return await self.ok("GET", "/appointments", **span, **kw)

    async def today(self, **kw: Any) -> Json:
        """What "סקירה" reads."""
        midnight = datetime.combine(self.now.date(), datetime.min.time(), ZONE)
        span: Json = {
            "from": midnight.isoformat(),
            "to": (midnight + timedelta(days=1)).isoformat(),
        }
        return await self.ok("GET", "/appointments", **span, **kw)

    async def marks(self) -> dict[str, tuple[int, bool, bool, str | None]]:
        gift = (await self.day())["gift"]
        return {
            key: (m["visit"], m["due"], m["given"], m["refusal"])
            for key, m in gift["marks"].items()
        }

    async def give(
        self, appointment: str, given: bool = True, **kw: Any
    ) -> httpx.Response:
        return await self.call(
            "POST", f"/appointments/{appointment}/gift", {"given": given}, **kw
        )

    async def suggest(self, **kw: Any) -> httpx.Response:
        return await self.call("POST", "/gift/terms/suggest", {"language": "he"}, **kw)

    def given(self) -> list[str]:
        """The ids of the appointments that hold a mark."""
        return self.target.sql(
            "select id from public.diary_appointments "
            "where gift_given_at is not null order by starts_at"
        )

    def stored(self) -> list[str]:
        return self.target.sql(
            "select coalesce(gift_visits::text, '-') || '|' || "
            "coalesce(gift_text, '-') || '|' || coalesce(gift_from::text, '-') "
            f"from public.diary_settings where business_id = '{self.business}'"
        )

    def gift_audits(self) -> list[tuple[str, Json]]:
        return [a for a in self.audits() if a[0].startswith("diary_gift.")]

    def member(self, user: AuthUser, role: str) -> None:
        self.target.sql(
            "insert into public.business_members (business_id, user_id, role) "
            f"values ('{self.business}', '{user.id}', '{role}') "
            "on conflict (business_id, user_id) do update set role = excluded.role"
        )

    def history(self) -> None:
        """Ten customers who came every 35 days, six times each."""
        for customer in range(10):
            for visit in range(6):
                self.visit(
                    5 + 35 * visit,
                    f"{9 + customer:02}:00",
                    phone=f"+9725210000{customer:02}",
                )


@asynccontextmanager
async def running(
    target: Target, users: AuthUsers, *script: Any, **more: Any
) -> AsyncIterator[Gift]:
    model = ScriptedLLM(list(script))
    settings = target.settings.model_copy(update={"app_env": "local", **more})
    clock: list[Gift] = []
    app = create_app(settings, clock=lambda: clock[0].now if clock else NOW, llm=model)
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    app.state.session_factory = factory
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            made = Gift(target, http, users, factory)
            made.model = model
            clock.append(made)
            await made.own()
            made.noa = await made.person()
            yield made
    finally:
        await engine.dispose()


@pytest.fixture
async def gift(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Gift]:
    async with running(throwaway, auth_users) as made:
        yield made


def assert_unsaid(gift: Gift, caplog: pytest.LogCaptureFixture, *more: str) -> None:
    """Neither a log line nor an audit event holds the words, a phone or a name."""
    said = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert said  # something was logged, so there was something to read
    said += json.dumps(gift.audits(), ensure_ascii=False)
    for planted in (GIFT, PHONE, PHONE[1:], OTHER_PHONE, NAME, *more):
        assert planted not in said, planted


@contextmanager
def statements() -> Iterator[list[str]]:
    """Every statement any engine runs meanwhile."""
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", record)


def history_reads(seen: list[str]) -> list[str]:
    """The reads of the gift's history: the only ones that ask for the mark."""
    return [
        s
        for s in seen
        if "from public.diary_appointments" in s and "gift_given_at" in s
    ]


# --- the four columns ----------------------------------------------------------------


async def test_the_database_holds_the_rule_to_its_shape(gift: Gift) -> None:
    def settings(values: str) -> str:
        return (
            f"update public.diary_settings set {values} "
            f"where business_id = '{gift.business}'"
        )

    appointment = gift.visit(1)

    def given(value: str) -> str:
        return (
            "update public.diary_appointments set gift_given_at = "
            f"'{value}' where id = '{appointment}'"
        )

    refused = gift.target.sqlstates(
        {
            "two": settings("gift_visits = 2"),
            "eleven": settings("gift_visits = 11"),
            "empty": settings("gift_text = ''"),
            "long": settings("gift_text = repeat('א', 61)"),
            "two_lines": settings("gift_text = E'a\\nb'"),
            "separator": settings("gift_text = E'a\\u2028b'"),
            "on_without_both": settings("gift_from = '2027-01-01'"),
            "on_without_words": settings("gift_visits = 5, gift_from = '2027-01-01'"),
            "no_day": settings(
                "gift_visits = 5, gift_text = 'x', gift_from = 'infinity'"
            ),
            "year_20000": settings(
                "gift_visits = 5, gift_text = 'x', gift_from = '20000-01-01'"
            ),
            "before_christ": settings(
                "gift_visits = 5, gift_text = 'x', gift_from = '0044-03-15 BC'"
            ),
            "no_time": given("infinity"),
            "time_in_year_20000": given("20000-01-01 00:00+00"),
            "time_before_christ": given("0044-03-15 00:00+00 BC"),
        }
    )
    assert refused == dict.fromkeys(refused, "23514")


# --- the rule ------------------------------------------------------------------------


async def test_the_first_day_that_counts_is_the_day_it_was_turned_on(
    gift: Gift,
) -> None:
    off = {"visits": None, "gift": None, "on": False, "since": None}
    assert await gift.ok("GET", "/gift") == {**off, "in_the_middle": 0}
    # 23:30 UTC on the 10th is 01:30 on the 11th in Israel.
    gift.now = datetime(2027, 1, 10, 23, 30, tzinfo=UTC)
    on = await gift.rule(5)
    assert on == {
        "visits": 5,
        "gift": GIFT,
        "on": True,
        "since": "2027-01-11",
        "in_the_middle": 0,
    }
    gift.now += timedelta(days=3)
    assert (await gift.rule(4, "קפה"))["since"] == "2027-01-11"
    stopped = await gift.rule(4, "קפה", on=False)
    assert stopped == {**off, "visits": 4, "gift": "קפה", "in_the_middle": 0}
    assert gift.stored() == ["4|קפה|-"]
    assert (await gift.rule(4, "קפה"))["since"] == "2027-01-14"
    assert gift.gift_audits() == [
        ("diary_gift.rule_saved", {"visits": 5, "on": True}),
        ("diary_gift.rule_saved", {"visits": 4, "on": True}),
        ("diary_gift.rule_saved", {"visits": 4, "on": False}),
        ("diary_gift.rule_saved", {"visits": 4, "on": True}),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"visits": 2, "gift": GIFT, "on": True},
        {"visits": 11, "gift": GIFT, "on": True},
        {"visits": "5", "gift": GIFT, "on": True},
        {"visits": 5, "gift": "", "on": True},
        {"visits": 5, "gift": "  ", "on": True},
        {"visits": 5, "gift": "א" * 61, "on": True},
        {"visits": 5, "gift": "קפה\nועוגה", "on": True},
        {"visits": 5, "gift": GIFT},
        {"visits": 5, "gift": GIFT, "on": True, "since": "2020-01-01"},
    ],
)
async def test_a_rule_that_is_not_one_is_422_and_nothing_is_written(
    gift: Gift, body: Json
) -> None:
    answer = await gift.call("PUT", "/gift", body)
    assert code(answer)[:2] == (422, "validation_error")
    assert gift.stored() == ["-|-|-"]


async def test_on_google_the_rule_is_not_saved(gift: Gift) -> None:
    await gift.ok("PUT", "/mode", {"mode": "google"})
    body = {"visits": 5, "gift": GIFT, "on": True}
    assert code(await gift.call("PUT", "/gift", body))[:2] == (409, "diary_off")
    assert gift.stored() == ["-|-|-"]


# --- the marks and the press ---------------------------------------------------------


async def test_the_due_visit_is_marked_given_once_and_the_next_starts_again(
    gift: Gift, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await gift.on(3)
    first, second = gift.visit(5), gift.visit(3)
    today, later = gift.visit(0, "07:00"), gift.visit(-1)
    day = await gift.day()
    assert (day["gift"]["visits"], day["gift"]["gift"]) == (3, GIFT)
    assert day["gift"]["due_today"] == 1
    assert await gift.marks() == {
        first: (1, False, False, "gift_not_due"),
        second: (2, False, False, "gift_not_due"),
        today: (3, True, False, None),
        later: (3, True, False, "not_started"),
    }

    pressed = await gift.give(today)
    assert pressed.status_code == 200, pressed.text
    assert pressed.json() == {
        "visits": 3,
        "gift": GIFT,
        "mark": {"visit": 3, "due": False, "given": True, "refusal": None},
    }
    assert (await gift.give(today)).json() == pressed.json()
    assert gift.given() == [today]
    assert (await gift.marks())[later] == (1, False, False, "gift_not_due")
    assert (await gift.today())["gift"]["due_today"] == 0

    undone = await gift.give(today, False)
    assert undone.json()["mark"] == {
        "visit": 3,
        "due": True,
        "given": False,
        "refusal": None,
    }
    assert (await gift.give(today, False)).json() == undone.json()
    assert gift.given() == []
    assert (await gift.today())["gift"]["due_today"] == 1
    assert [action for action, _ in gift.gift_audits()[1:]] == [
        "diary_gift.given",
        "diary_gift.undone",
    ]
    assert gift.gift_audits()[-1][1] == {"staff_id": gift.noa, "appointments": 1}
    assert_unsaid(gift, caplog)


async def test_a_no_show_or_a_cancel_counts_for_nothing_and_its_undo_returns(
    gift: Gift,
) -> None:
    await gift.on(3)
    first, second, third = gift.visit(5), gift.visit(3), gift.visit(1)
    assert (await gift.marks())[third][:2] == (3, True)
    await gift.ok("POST", f"/appointments/{first}/no-show", {"no_show": True})
    marks = await gift.marks()
    assert first not in marks
    assert (marks[second][0], marks[third][:2]) == (1, (2, False))
    await gift.ok("POST", f"/appointments/{first}/no-show", {"no_show": False})
    assert (await gift.marks())[third][:2] == (3, True)
    await gift.ok("POST", f"/appointments/{second}/cancel")
    assert (await gift.marks())[third][:2] == (2, False)


async def test_given_and_then_a_no_show_is_due_again(gift: Gift) -> None:
    await gift.on(3)
    gift.visit(5), gift.visit(3)
    third, today = gift.visit(1), gift.visit(0, "07:00")
    assert (await gift.give(third)).status_code == 200
    assert (await gift.marks())[today][:2] == (1, False)
    await gift.ok("POST", f"/appointments/{third}/no-show", {"no_show": True})
    assert (await gift.marks())[today][:2] == (3, True)
    await gift.ok("POST", f"/appointments/{third}/no-show", {"no_show": False})
    marks = await gift.marks()
    assert marks[third][2] is True and marks[today][:2] == (1, False)


async def test_two_appointments_of_one_phone_on_one_day_act_as_one(
    gift: Gift,
) -> None:
    await gift.on(3)
    gift.visit(5), gift.visit(3)
    morning, noon = gift.visit(1, "09:00"), gift.visit(1, "12:00")
    assert (await gift.give(morning)).status_code == 200
    marks = await gift.marks()
    assert marks[morning][2] and marks[noon][2]
    assert (await gift.give(noon)).status_code == 200
    assert gift.given() == [morning]
    assert (await gift.give(noon, False)).status_code == 200
    assert gift.given() == []


async def test_two_people_who_press_at_once_make_one_mark_and_one_event(
    gift: Gift, monkeypatch: pytest.MonkeyPatch
) -> None:
    await gift.on(3)
    gift.visit(5), gift.visit(3)
    today = gift.visit(0, "07:00")
    gift.member(gift.users[1], "operator")
    # The first to read the history waits for the other to read it too, so the two
    # presses overlap. Behind the write lock the other cannot, and the wait runs out.
    read, reads, second = gift_desk._counted, 0, asyncio.Event()

    async def together(*args: Any, **kw: Any) -> Any:
        nonlocal reads
        history = await read(*args, **kw)
        reads += 1
        if reads == 1:
            with suppress(TimeoutError):
                await asyncio.wait_for(second.wait(), timeout=1)
        else:
            second.set()
        return history

    monkeypatch.setattr(gift_desk, "_counted", together)
    answers = await asyncio.gather(
        gift.give(today), gift.give(today, user=gift.users[1])
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert answers[0].json() == answers[1].json()
    assert gift.given() == [today]
    assert [a for a, _ in gift.gift_audits()] == [
        "diary_gift.rule_saved",
        "diary_gift.given",
    ]


async def test_a_visit_just_after_midnight_is_counted_on_the_salons_day(
    gift: Gift,
) -> None:
    await gift.on(3)
    gift.visit(2), gift.visit(1)
    # 00:30 in Israel is 22:30 UTC the day before: a third visit only on local days.
    night = gift.visit(0, "00:30")
    assert (await gift.today())["gift"]["due_today"] == 1
    assert (await gift.marks())[night][:2] == (3, True)
    pressed = await gift.give(night)
    assert pressed.status_code == 200, pressed.text
    assert gift.given() == [night]


@pytest.mark.parametrize(
    ("what", "refusal"),
    [
        ("not_due", "gift_not_due"),
        ("off", "gift_off"),
        ("google", "gift_off"),
        ("future", "not_started"),
        ("cancelled", "gift_not_due"),
        ("no_show", "gift_not_due"),
        ("before_the_first_day", "gift_not_due"),
    ],
)
async def test_a_refused_press_writes_nothing(
    gift: Gift, what: str, refusal: str
) -> None:
    await gift.on(3, days_ago=7)
    gift.visit(5), gift.visit(3)
    target = {
        "not_due": lambda: gift.visit(5, "11:00", phone=OTHER_PHONE),
        "future": lambda: gift.visit(-1),
        "cancelled": lambda: gift.visit(0, "07:00", status="cancelled"),
        "no_show": lambda: gift.visit(0, "07:00", status="no_show"),
        "before_the_first_day": lambda: gift.visit(20),
    }.get(what, lambda: gift.visit(0, "07:00"))()
    if what == "off":
        await gift.rule(on=False)
    if what == "google":
        await gift.ok("PUT", "/mode", {"mode": "google"})
    answer = await gift.give(target)
    assert code(answer) == (409, "appointment_state", [refusal])
    # Undo of what holds no mark changes nothing, or is refused the same way.
    undone = await gift.give(target, False)
    if what in ("not_due", "future"):
        assert undone.status_code == 200
    else:
        assert code(undone) == (409, "appointment_state", [refusal])
    assert gift.given() == []
    assert [a for a, _ in gift.gift_audits() if a != "diary_gift.rule_saved"] == []


async def test_another_business_s_appointment_is_not_there(gift: Gift) -> None:
    await gift.on(3)
    (other,) = seed(gift.target, Seed(gift.users[1].id, "B"))
    gift.target.sql(
        "insert into public.diary_staff (id, business_id, name) values "
        f"('{other}', '{other}', 'x')"
    )
    theirs = gift.visit(0, "07:00", business=other)
    for one in (theirs, str(uuid.uuid4())):
        assert code(await gift.give(one))[:2] == (404, "not_found")
    assert gift.given() == []


async def test_a_viewer_sees_and_an_operator_presses_and_neither_saves_or_asks(
    gift: Gift,
) -> None:
    gift.history()  # enough that an owner's press would call the model
    await gift.on(3)
    gift.visit(5, "07:00"), gift.visit(3)
    today = gift.visit(0, "07:00")
    other = gift.users[1]
    for path, method, body in (
        ("/gift", "GET", None),
        ("/gift/terms", "GET", None),
        ("/gift", "PUT", {"visits": 5, "gift": "x", "on": True}),
        ("/gift/terms/suggest", "POST", {"language": "he"}),
        (f"/appointments/{today}/gift", "POST", {"given": True}),
    ):
        answer = await gift.call(method, path, body, user=other)
        assert code(answer)[:2] == (404, "not_found"), path

    async def refused(**kw: Any) -> None:
        body = {"visits": 5, "gift": "x", "on": True}
        saved = await gift.call("PUT", "/gift", body, **kw)
        assert code(saved)[:2] == (403, "forbidden")
        assert code(await gift.suggest(**kw))[:2] == (403, "forbidden")

    gift.member(other, "viewer")
    seen = await gift.day(user=other)
    assert seen["gift"]["marks"][today]["due"] is True
    assert (await gift.ok("GET", "/gift", user=other))["on"] is True
    await gift.ok("GET", "/gift/terms", user=other)
    await refused(user=other)
    assert code(await gift.give(today, user=other))[:2] == (403, "forbidden")
    gift.member(other, "operator")
    await refused(user=other)
    assert (await gift.give(today, user=other)).status_code == 200
    assert (await gift.ok("GET", "/gift/terms"))["little_data"] is False
    assert gift.model.requests == []


async def test_another_business_s_visits_of_the_same_phone_never_count(
    gift: Gift,
) -> None:
    await gift.on(3)
    today = gift.visit(0, "07:45")  # not over at 08:00: no visit of its own yet
    (other,) = seed(gift.target, Seed(gift.users[1].id, "B"))
    gift.target.sql(
        "insert into public.diary_staff (id, business_id, name) values "
        f"('{other}', '{other}', 'x')"
    )
    for days in (2, 4, 100):
        gift.visit(days, business=other)
    # Also one the owner may read: a member of both.
    gift.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{other}', '{gift.users[0].id}', 'owner')"
    )
    assert (await gift.marks())[today][:2] == (1, False)
    assert (await gift.ok("GET", "/gift"))["in_the_middle"] == 0
    terms = await gift.ok("GET", "/gift/terms")
    assert (terms["recent_visits"], terms["returning"]) == (0, 0)


async def test_a_smaller_number_names_who_is_in_the_middle_and_applies_at_once(
    gift: Gift,
) -> None:
    await gift.on(5)
    for days in (9, 6, 3):
        gift.visit(days)
    gift.visit(4, phone=OTHER_PHONE)
    coming = gift.visit(-1)
    assert (await gift.ok("GET", "/gift"))["in_the_middle"] == 2
    assert (await gift.marks())[coming][:2] == (4, False)
    assert (await gift.rule(4))["in_the_middle"] == 2
    assert (await gift.marks())[coming][:2] == (4, True)
    # Off, and on again on a later day: from zero.
    await gift.rule(4, on=False)
    gift.now += timedelta(days=1)
    again = await gift.rule(4)
    assert (again["since"], again["in_the_middle"]) == ("2027-01-11", 0)
    assert (await gift.marks())[coming][:2] == (1, False)


@pytest.mark.parametrize("what", ["off", "google"])
async def test_off_or_on_google_no_history_is_read_and_the_day_is_as_before(
    gift: Gift, what: str
) -> None:
    today = gift.visit(0, "07:00")
    if what == "google":
        await gift.on(3)
        await gift.ok("PUT", "/mode", {"mode": "google"})
    with statements() as seen:
        day = await gift.day()
        rule = await gift.ok("GET", "/gift")
    assert day["gift"] is None
    assert [a["id"] for a in day["appointments"]] == [today]
    assert rule["in_the_middle"] == 0
    assert history_reads(seen) == []
    if what == "google":
        with statements() as seen:
            terms = await gift.call("GET", "/gift/terms")
            asked = await gift.suggest()
            assert code(await gift.give(today))[2] == ["gift_off"]
        for answer in (terms, asked):
            assert code(answer)[:2] == (409, "diary_off")
        assert history_reads(seen) == []
        # Back to our diary: the count is what it was.
        await gift.ok("PUT", "/mode", {"mode": "own"})
        assert (await gift.marks())[today][:2] == (1, False)
    assert gift.model.requests == []


async def test_the_day_reads_the_history_of_its_phones_once(gift: Gift) -> None:
    await gift.on(3)
    gift.visit(3)
    gift.visit(0, "07:00")
    gift.visit(0, "08:00", phone=OTHER_PHONE)
    with statements() as seen:
        await gift.today()
    assert len(history_reads(seen)) == 1
    with statements() as seen:
        empty = await gift.day(-30, -20)
    assert (empty["gift"]["marks"], history_reads(seen)) == ({}, [])


@pytest.mark.parametrize(
    "starts", ["20000-01-01 10:00+00", "0044-03-15 10:00+00 BC"], ids=["far", "bc"]
)
async def test_a_row_of_a_year_no_clock_reads_breaks_no_gift_read(
    gift: Gift, starts: str
) -> None:
    await gift.on(3)
    today = gift.visit(0, "07:00")
    # A member may insert any finite time; such a row is in no day the desk asks for.
    one = str(uuid.uuid4())
    gift.target.sql(
        "insert into public.diary_appointments (business_id, id, staff_id, "
        "service_id, service_name, starts_at, ends_at, customer_name, phone, "
        f"request_key) values ('{gift.business}', '{one}', '{gift.noa}', "
        f"'{gift.cut}', 'x', '{starts}', timestamptz '{starts}' + interval '1 hour', "
        f"'{NAME}', '{PHONE}', '{one}')"
    )
    assert (await gift.marks())[today][:2] == (1, False)
    assert (await gift.ok("GET", "/gift"))["in_the_middle"] == 1
    assert (await gift.ok("GET", "/gift/terms"))["recent_visits"] == 1
    assert (await gift.give(today, False)).status_code == 200


# --- the terms -----------------------------------------------------------------------


async def test_the_plain_terms_come_from_the_history(gift: Gift) -> None:
    gift.history()
    terms = await gift.ok("GET", "/gift/terms")
    assert terms == {
        "suggested": 5,
        "little_data": False,
        "under_a_year": True,
        "gap_days": 35,
        "returning": 10,
        # Of each one's visits, those at 5, 40 and 75 days ago are in the last 91.
        "recent_visits": 30,
        # From the oldest of six: the 5th was 40 days ago, the 6th 5; the 3rd 110.
        "replay": [
            {"visits": n, "gifts": gifts}
            for n, gifts in zip(range(3, 11), (10, 10, 10, 10, 0, 0, 0, 0), strict=True)
        ],
    }


async def test_the_diarys_age_is_this_business_s_first_visit_on_its_local_day(
    gift: Gift,
) -> None:
    (other,) = seed(gift.target, Seed(gift.users[1].id, "B"))
    gift.target.sql(
        "insert into public.diary_staff (id, business_id, name) values "
        f"('{other}', '{other}', 'x'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{other}', '{gift.users[0].id}', 'owner')"
    )
    gift.visit(400, business=other)

    async def under_a_year() -> bool:
        return bool((await gift.ok("GET", "/gift/terms"))["under_a_year"])

    # 00:30 in Israel is the day before in UTC: 364 local days old, 365 UTC ones.
    gift.visit(364, "00:30")
    assert await under_a_year()
    gift.visit(400)
    assert not await under_a_year()


async def test_with_little_data_the_page_shows_five_and_asks_no_model(
    gift: Gift,
) -> None:
    gift.visit(40), gift.visit(5)
    terms = await gift.ok("GET", "/gift/terms")
    assert (terms["suggested"], terms["little_data"]) == (5, True)
    answer = await gift.suggest()
    assert (answer.status_code, answer.json()) == (200, {"suggestion": None})
    assert gift.model.requests == []


def calls(gift: Gift) -> list[str]:
    return gift.target.sql(
        "select purpose || ':' || outcome from public.llm_calls "
        f"where business_id = '{gift.business}'"
    )


async def test_one_press_is_one_call_with_no_customer_and_no_transaction(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    reply = scripted_reply(json.dumps(GOOD))
    async with running(throwaway, auth_users, reply) as gift:
        gift.history()
        await gift.on(3)
        appointment = gift.visit(0, "07:00")
        await gift.ok("GET", "/gift")
        await gift.ok("GET", "/gift/terms")
        assert gift.model.requests == []
        send, idle = gift.model._script.send, []

        async def meanwhile(request: Any, name: str) -> Any:
            idle.extend(
                gift.target.sql(
                    "select count(*) from pg_stat_activity where datname = "
                    "current_database() and state like 'idle in transaction%'"
                )
            )
            return await send(request, name)

        monkeypatch.setattr(gift.model._script, "send", meanwhile)
        before = gift.stored()
        answer = await gift.suggest()
        assert (answer.status_code, answer.json()) == (200, {"suggestion": GOOD})
        assert idle == ["0"]  # no transaction is held while the model works
        assert gift.stored() == before  # nothing is saved
        assert calls(gift) == ["diary_gift_terms:ok"]
        (request,) = gift.model.requests
        # The business's id stays with the call's own row: it is not sent.
        sent = request.model_dump_json(exclude={"output_model", "business_id"})
        assert "<treatment>תספורת</treatment>" in sent
        assert "<category>" in sent and "<language>he</language>" in sent
        for planted in (
            NAME,
            "אביטל",
            "972",
            "2027",
            "2026",
            appointment,
            gift.noa,
            str(gift.business),
            GIFT,
        ):
            assert planted not in sent, planted

        assert_unsaid(gift, caplog, str(GOOD["gift"]))


@pytest.mark.parametrize(
    ("script", "limits", "called"),
    [
        (ProviderTimeout(f"slow {GIFT}"), {}, 1),
        (scripted_reply(json.dumps({**GOOD, "reason": f"{GIFT} בחינם"})), {}, 1),
        (scripted_reply(json.dumps(GOOD), stop_reason="max_tokens"), {}, 1),
        (None, {"diary_gift_daily_cap_usd": 0.0}, 0),
    ],
    ids=["timeout", "bad_answer", "cut", "cap"],
)
async def test_with_no_suggestion_the_page_keeps_the_plain_one(
    throwaway: Target,
    auth_users: AuthUsers,
    caplog: pytest.LogCaptureFixture,
    script: Any,
    limits: Json,
    called: int,
) -> None:
    caplog.set_level(logging.DEBUG)
    replies = [] if script is None else [script]
    async with running(throwaway, auth_users, *replies, **limits) as gift:
        gift.history()
        answer = await gift.suggest()
        assert (answer.status_code, answer.json()) == (200, {"suggestion": None})
        assert len(gift.model.requests) == called
        said = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
        assert GIFT not in said
