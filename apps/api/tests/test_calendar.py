"""`CalendarPort`, its fake and the local demo calendar (T301)."""

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendar_list import (
    MAX_LIST_DAYS,
    MAX_LIST_EVENTS,
    ListedEvent,
    ListLimit,
    ListTooLarge,
)
from aibos_api.modules.integrations.calendar_port import (
    MAX_DESCRIPTION_CHARS,
    BusyInterval,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    event_id_from_key,
    valid_event_id,
)
from aibos_api.modules.integrations.calendars import (
    CalendarDirectory,
    FollowingCalendar,
    demo_directory,
)
from aibos_api.modules.integrations.demo_calendar import (
    DEMO_CALENDAR_FILE,
    DemoCalendar,
    build_demo_calendar,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.zones import business_zone

pytestmark = pytest.mark.anyio

START = datetime(2027, 6, 1, 7, 0, tzinfo=UTC)
END = START + timedelta(hours=1)
EVENT = event_id_from_key("conversation|service|start")


def at(hours: float) -> datetime:
    return START + timedelta(hours=hours)


# --- the event id ---


def test_calendar_event_id_is_a_google_id_made_from_the_key() -> None:
    event_id = event_id_from_key("conversation|service|start")
    assert valid_event_id(event_id)
    assert len(event_id) == 52
    assert event_id == event_id_from_key("conversation|service|start")
    assert event_id != event_id_from_key("conversation|service|start2")


@pytest.mark.parametrize(
    "bad", ["", "abc", "ABCDE12345", "has space 123", "w" * 10, "a" * 1025]
)
def test_calendar_event_id_refuses_what_google_refuses(bad: str) -> None:
    assert not valid_event_id(bad)


# --- the fake ---


async def test_fake_free_busy_returns_scripted_busy_that_overlaps_the_range() -> None:
    fake = FakeCalendar(busy=[BusyInterval(at(1), at(2)), BusyInterval(at(5), at(6))])
    found = await fake.free_busy(at(0), at(3))
    assert found == [BusyInterval(at(1), at(2))]
    assert await fake.free_busy(at(2), at(3)) == []  # ends as the range starts: free
    assert fake.calls == ["free_busy", "free_busy"]


async def test_fake_create_then_get_gives_the_event_back_and_it_is_busy_after() -> None:
    fake = FakeCalendar()
    event = await fake.create_event(
        event_id=EVENT, start=START, end=END, summary="Haircut"
    )
    assert await fake.get_event(EVENT) == event
    assert await fake.get_event(event_id_from_key("other")) is None
    assert await fake.free_busy(at(-1), at(3)) == [BusyInterval(START, END)]


async def test_fake_refuses_an_overlapping_create_and_writes_nothing() -> None:
    fake = FakeCalendar(busy=[BusyInterval(at(3), at(4))])
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    for start in (START, at(0.5), at(-0.5), at(3.5)):
        with pytest.raises(CalendarError) as caught:
            await fake.create_event(
                event_id=event_id_from_key(f"x{start}"),
                start=start,
                end=start + timedelta(hours=1),
                summary="b",
            )
        assert caught.value.code is CalendarCode.SLOT_TAKEN
    assert list(fake.events) == [EVENT]
    # Touching times are free.
    await fake.create_event(
        event_id=event_id_from_key("next"), start=END, end=at(2), summary="c"
    )


async def test_fake_the_same_id_twice_is_a_duplicate_and_keeps_one_event() -> None:
    fake = FakeCalendar()
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    with pytest.raises(CalendarError) as caught:
        await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    assert caught.value.code is CalendarCode.DUPLICATE_ID
    assert len(fake.events) == 1


async def test_fake_refuses_what_google_refuses() -> None:
    fake = FakeCalendar()
    bad = [
        {"event_id": "no", "start": START, "end": END, "summary": "a"},
        {"event_id": EVENT, "start": END, "end": START, "summary": "a"},
        {"event_id": EVENT, "start": START, "end": START, "summary": "a"},
        {
            "event_id": EVENT,
            "start": datetime(2027, 6, 1, 9),
            "end": END,
            "summary": "a",
        },
        {"event_id": EVENT, "start": START, "end": END, "summary": "x" * 201},
    ]
    for kwargs in bad:
        with pytest.raises(CalendarError) as caught:
            await fake.create_event(**kwargs)  # type: ignore[arg-type]
        assert caught.value.code is CalendarCode.BAD_REQUEST
    assert fake.events == {}


async def test_fake_keeps_the_description_and_refuses_one_over_the_bound() -> None:
    fake = FakeCalendar()
    made = await fake.create_event(
        event_id=EVENT, start=START, end=END, summary="a", description="טלפון: 050"
    )
    assert made.description == "טלפון: 050"
    assert (await fake.get_event(EVENT)) == made
    bare = await fake.create_event(
        event_id=event_id_from_key("bare"), start=at(2), end=at(3), summary="a"
    )
    assert bare.description == ""  # no description is the empty one
    exact = "x" * MAX_DESCRIPTION_CHARS
    await fake.create_event(
        event_id=event_id_from_key("exact"),
        start=at(4),
        end=at(5),
        summary="a",
        description=exact,
    )
    with pytest.raises(CalendarError) as caught:
        await fake.create_event(
            event_id=event_id_from_key("long"),
            start=at(6),
            end=at(7),
            summary="a",
            description=exact + "x",
        )
    assert caught.value.code is CalendarCode.BAD_REQUEST
    assert len(fake.events) == 3  # the long one wrote nothing


async def test_fake_a_scripted_failure_happens_once_and_writes_nothing() -> None:
    fake = FakeCalendar()
    fake.fail("create_event", CalendarCode.UNAVAILABLE)
    with pytest.raises(CalendarError) as caught:
        await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    assert caught.value.code is CalendarCode.UNAVAILABLE
    assert fake.events == {}
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    assert EVENT in fake.events


async def test_fake_a_timeout_after_the_effect_leaves_the_event_to_read_back() -> None:
    fake = FakeCalendar()
    fake.fail("create_event", CalendarCode.TIMEOUT, after_effect=True)
    with pytest.raises(CalendarError) as caught:
        await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    assert caught.value.code is CalendarCode.TIMEOUT
    # The retry with the same id is a duplicate, and the event is there: one event.
    with pytest.raises(CalendarError) as again:
        await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    assert again.value.code is CalendarCode.DUPLICATE_ID
    assert (await fake.get_event(EVENT)) is not None
    assert len(fake.events) == 1


async def test_fake_scripted_failures_of_the_reads_and_a_count() -> None:
    fake = FakeCalendar()
    fake.fail("free_busy", CalendarCode.TIMEOUT, times=2)
    fake.fail("get_event", CalendarCode.UNAVAILABLE)
    for _ in range(2):
        with pytest.raises(CalendarError):
            await fake.free_busy(START, END)
    assert await fake.free_busy(START, END) == []
    with pytest.raises(CalendarError):
        await fake.get_event(EVENT)
    assert await fake.get_event(EVENT) is None


async def test_fake_before_call_sees_every_operation_while_it_is_in_flight() -> None:
    seen: list[str] = []

    async def hook(operation: str) -> None:
        seen.append(operation)

    fake = FakeCalendar(before_call=hook)
    await fake.free_busy(START, END)
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="a")
    await fake.get_event(EVENT)
    assert seen == ["free_busy", "create_event", "get_event"]


def test_fake_says_what_it_can_do() -> None:
    caps = FakeCalendar().capabilities
    assert caps.provider == "demo"
    assert caps.free_busy and caps.create_event and caps.client_event_ids
    assert caps.refuses_overlap


async def test_calendar_errors_carry_the_code_and_nothing_else() -> None:
    fake = FakeCalendar()
    with pytest.raises(CalendarError) as caught:
        await fake.create_event(
            event_id=EVENT, start=END, end=START, summary="Dana 050-1234567"
        )
    assert str(caught.value) == "bad_request"


# --- the demo calendar ---

ZONE = business_zone("Asia/Jerusalem")


def clock_at(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


async def test_demo_busy_times_follow_today() -> None:
    first = datetime(2027, 6, 1, 6, 0, tzinfo=UTC)
    demo = DemoCalendar(clock_at(first))
    busy = await demo.free_busy(first, first + timedelta(days=1))
    assert busy, "the file has busy times for day 0"
    local = [item.start.astimezone(ZONE) for item in busy]
    assert all(item.date() == first.astimezone(ZONE).date() for item in local)
    later = DemoCalendar(clock_at(first + timedelta(days=10)))
    assert await later.free_busy(first, first + timedelta(days=1)) == []
    moved = await later.free_busy(
        first + timedelta(days=10), first + timedelta(days=11)
    )
    assert [(b.start, b.end) for b in moved] == [
        (b.start + timedelta(days=10), b.end + timedelta(days=10)) for b in busy
    ]


async def test_demo_busy_times_keep_their_wall_clock_across_a_clock_change() -> None:
    # Day 1 is 2027-03-26, the day the clocks go forward: the file's day 1 has a
    # "16:00" busy time, which stays 16:00 on the wall (13:00 UTC, after the change).
    today = datetime(2027, 3, 25, 6, 0, tzinfo=UTC)
    demo = DemoCalendar(clock_at(today))
    busy = await demo.free_busy(today, today + timedelta(days=3))
    spring = [
        b
        for b in busy
        if b.start.astimezone(ZONE).strftime("%m-%d %H:%M") == "03-26 16:00"
    ]
    assert [b.start for b in spring] == [datetime(2027, 3, 26, 13, 0, tzinfo=UTC)]


async def test_demo_books_in_memory_and_refuses_an_overlap() -> None:
    now = datetime(2027, 6, 1, 6, 0, tzinfo=UTC)
    demo = DemoCalendar(clock_at(now))
    free = await demo.free_busy(now, now + timedelta(hours=12))
    first_busy = free[0]
    with pytest.raises(CalendarError) as caught:
        await demo.create_event(
            event_id=EVENT,
            start=first_busy.start,
            end=first_busy.start + timedelta(minutes=30),
            summary="a",
        )
    assert caught.value.code is CalendarCode.SLOT_TAKEN
    assert demo.capabilities.provider == "demo"


def test_demo_calendar_is_built_only_when_the_setting_is_on(
    make_settings: Callable[..., Settings],
) -> None:
    now = datetime(2027, 6, 1, tzinfo=UTC)
    assert build_demo_calendar(make_settings(), clock_at(now)) is None
    on = make_settings(app_env="local", calendar_demo=True)
    assert isinstance(build_demo_calendar(on, clock_at(now)), DemoCalendar)


def test_demo_file_is_valid() -> None:
    data = json.loads(Path(DEMO_CALENDAR_FILE).read_text(encoding="utf-8"))
    days = {row["day"] for row in data["busy"]}
    assert days == set(range(21))
    assert all(row["from"] < row["to"] for row in data["busy"])
    DemoCalendar(clock_at(datetime(2027, 6, 1, tzinfo=UTC)))


# --- the flag's gate ---


def test_settings_calendar_demo_is_off_by_default(
    make_settings: Callable[..., Settings],
) -> None:
    assert make_settings().calendar_demo is False


def test_settings_calendar_demo_needs_an_explicit_local_app_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from aibos_api.core.settings import load_settings
    from pydantic import ValidationError

    base = (
        "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
        "SUPABASE_URL=http://127.0.0.1:54321\n"
    )
    for var in ("APP_ENV", "CALENDAR_DEMO", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(var, raising=False)

    def load(extra: str) -> Settings:
        env = tmp_path / ".env"
        env.write_text(base + extra)
        return load_settings(env_file=env)

    assert load("CALENDAR_DEMO=1\nAPP_ENV=local\n").calendar_demo is True
    for extra in (
        "CALENDAR_DEMO=1\n",  # APP_ENV left at its default: hosted stacks never set it
        "CALENDAR_DEMO=1\nAPP_ENV=staging\n",
        "CALENDAR_DEMO=1\nAPP_ENV=production\n",
    ):
        with pytest.raises(ValidationError) as caught:
            load(extra)
        assert "APP_ENV=local" in str(caught.value)
    assert load("APP_ENV=production\n").calendar_demo is False
    # The environment counts the same as the file.
    monkeypatch.setenv("CALENDAR_DEMO", "1")
    with pytest.raises(ValidationError):
        load("")
    monkeypatch.setenv("APP_ENV", "local")
    assert load("").calendar_demo is True


# --- the app's wiring ---


def test_app_wires_no_calendar_the_demo_calendar_or_the_one_it_is_given(
    make_settings: Callable[..., Settings],
) -> None:
    from aibos_api.app import create_app

    one = uuid.UUID(int=1)
    assert create_app(make_settings()).state.calendars.calendar_for(one) is None
    demo = create_app(make_settings(app_env="local", calendar_demo=True))
    assert isinstance(demo.state.calendars.calendar_for(one), DemoCalendar)
    fake = FakeCalendar()
    given = create_app(
        make_settings(app_env="local", calendar_demo=True), calendar=fake
    )
    assert given.state.calendars.calendar_for(one) is fake


# --- one calendar for each business (review S1), seeded after a start (R3) ---


A, B = uuid.UUID(int=10), uuid.UUID(int=11)


def demo_directory_at(
    make_settings: Callable[..., Settings], now: datetime
) -> "CalendarDirectory":
    return demo_directory(
        make_settings(app_env="local", calendar_demo=True), clock_at(now)
    )


async def test_each_business_has_a_demo_calendar_of_its_own(
    make_settings: Callable[..., Settings],
) -> None:
    now = datetime(2027, 6, 1, 6, 0, tzinfo=UTC)
    directory = demo_directory_at(make_settings, now)
    a, b = directory.calendar_for(A), directory.calendar_for(B)
    assert a is not None and b is not None and a is not b
    assert directory.calendar_for(A) is a  # the same one each time
    # A free time of the demo file: A books it, and for B it is still free.
    window = (now, now + timedelta(days=2))
    taken_before = len(await b.free_busy(*window))
    start = datetime(2027, 6, 1, 18, 0, tzinfo=UTC)
    await a.create_event(
        event_id=EVENT, start=start, end=start + timedelta(minutes=30), summary="a"
    )
    assert len(await a.free_busy(*window)) == taken_before + 1
    assert len(await b.free_busy(*window)) == taken_before
    await b.create_event(  # B can book the very same time
        event_id=EVENT, start=start, end=start + timedelta(minutes=30), summary="b"
    )


def test_no_calendar_for_any_business_when_the_demo_is_off(
    make_settings: Callable[..., Settings],
) -> None:
    from aibos_api.modules.integrations.calendars import same_calendar_for_all

    assert demo_directory(make_settings(), clock_at(START)).calendar_for(A) is None
    fake = FakeCalendar()
    shared = same_calendar_for_all(fake)
    assert shared.calendar_for(A) is fake and shared.calendar_for(B) is fake


async def test_a_demo_calendar_is_seeded_once_from_its_own_booking_rows(
    make_settings: Callable[..., Settings],
) -> None:
    now = datetime(2027, 6, 1, 6, 0, tzinfo=UTC)
    directory = demo_directory_at(make_settings, now)
    start = datetime(2027, 6, 1, 18, 0, tzinfo=UTC)
    loads: list[str] = []

    async def rows_of_a() -> list[CalendarEvent]:
        loads.append("a")
        return [CalendarEvent(EVENT, start, start + timedelta(minutes=30), "x")]

    async def no_rows() -> list[CalendarEvent]:
        loads.append("b")
        return []

    a = await directory.prepare(A, rows_of_a)
    await directory.prepare(A, rows_of_a)  # once only
    b = await directory.prepare(B, no_rows)
    assert loads == ["a", "b"]
    assert a is not None and b is not None
    # After a restart the time that was booked is not free again, and it is A's alone.
    with pytest.raises(CalendarError) as caught:
        await a.create_event(
            event_id=event_id_from_key("other"),
            start=start,
            end=start + timedelta(minutes=30),
            summary="again",
        )
    assert caught.value.code is CalendarCode.SLOT_TAKEN
    await b.create_event(
        event_id=event_id_from_key("other"),
        start=start,
        end=start + timedelta(minutes=30),
        summary="b",
    )


async def test_following_calendar_forwards_the_description() -> None:
    inner = DemoCalendar(lambda: START)

    async def load() -> list[CalendarEvent]:
        return []

    start = START + timedelta(days=2)  # a day with none of the demo's busy times
    await FollowingCalendar(inner, load).create_event(
        event_id=EVENT,
        start=start,
        end=start + timedelta(minutes=30),
        summary="a",
        description="טלפון: 050-123-4567",
    )
    assert inner.events[EVENT].description == "טלפון: 050-123-4567"


# --- the demo calendar that follows the booking rows (T315 review QA 10) ---


async def test_a_demo_calendar_that_cannot_read_the_rows_is_unavailable() -> None:
    """A time that may already be taken is never offered or booked: every read and
    every create says `UNAVAILABLE`, and nothing is created behind it."""
    demo = DemoCalendar(lambda: START)
    broken = True

    async def load() -> list[CalendarEvent]:
        if broken:
            raise RuntimeError("the database is gone: secret detail")
        return []

    following = FollowingCalendar(demo, load)
    for call in (
        following.free_busy(START, END),
        following.create_event(event_id=EVENT, start=START, end=END, summary="x"),
        following.get_event(EVENT),
    ):
        with pytest.raises(CalendarError) as error:
            await call
        assert error.value.code is CalendarCode.UNAVAILABLE
        assert "secret" not in str(error.value)
    assert EVENT not in demo.events  # nothing was created behind the failed read
    broken = False  # and when the rows can be read again, it works
    assert await following.free_busy(START, END) == await demo.free_busy(START, END)


# --- delete_event (T331) ---


async def test_the_fake_deletes_an_event_and_frees_its_slot() -> None:
    fake = FakeCalendar()
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="x")
    assert await fake.free_busy(START, END) != []
    assert await fake.delete_event(EVENT, version="1") is True
    assert await fake.get_event(EVENT) is None
    assert await fake.free_busy(START, END) == []
    assert await fake.delete_event(EVENT, version="1") is False  # gone
    assert await fake.delete_event(event_id_from_key("never"), version="1") is False
    assert fake.calls.count("delete_event") == 3
    await fake.create_event(
        event_id=event_id_from_key("other"), start=START, end=END, summary="y"
    )


async def test_the_fake_refuses_a_bad_id_and_scripts_failures() -> None:
    fake = FakeCalendar()
    with pytest.raises(CalendarError) as bad:
        await fake.delete_event("NOT an id", version="1")
    assert bad.value.code is CalendarCode.BAD_REQUEST
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="x")
    fake.fail("delete_event", CalendarCode.TIMEOUT)
    with pytest.raises(CalendarError) as timeout:
        await fake.delete_event(EVENT, version="1")
    assert timeout.value.code is CalendarCode.TIMEOUT
    assert EVENT in fake.events  # nothing was removed
    assert await fake.delete_event(EVENT, version="1") is True


async def test_the_fake_can_delete_then_fail_like_a_timeout_after_the_effect() -> None:
    fake = FakeCalendar()
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="x")
    fake.fail("delete_event", CalendarCode.TIMEOUT, after_effect=True)
    with pytest.raises(CalendarError):
        await fake.delete_event(EVENT, version="1")
    assert await fake.get_event(EVENT) is None


async def test_following_calendar_takes_in_the_rows_then_deletes() -> None:
    demo = DemoCalendar(lambda: START)
    start = START + timedelta(days=2)
    await demo.create_event(
        event_id=EVENT, start=start, end=start + timedelta(minutes=30), summary="a"
    )
    rows = 0

    async def load() -> list[CalendarEvent]:
        nonlocal rows
        rows += 1
        return []

    following = FollowingCalendar(demo, load)
    assert await following.delete_event(EVENT, version="1") is True
    assert rows == 1 and EVENT not in demo.events
    assert await following.delete_event(EVENT, version="1") is False


async def test_the_fake_reads_state_and_refuses_the_delete_of_a_changed_event() -> None:
    fake = FakeCalendar()
    assert await fake.read_event_state(EVENT) is None
    await fake.create_event(event_id=EVENT, start=START, end=END, summary="x")
    state = await fake.read_event_state(EVENT)
    assert state is not None and state.version == "1" and not state.recurring
    assert (state.start, state.end, state.updated) == (START, END, state.created)
    fake.touch(EVENT, all_day=True)
    changed = await fake.read_event_state(EVENT)
    assert changed is not None and changed.start is None and changed.version == "2"
    assert changed.updated != changed.created
    with pytest.raises(CalendarError) as error:
        await fake.delete_event(EVENT, version=state.version)  # the old version
    assert error.value.code is CalendarCode.CHANGED
    assert EVENT in fake.events
    assert await fake.delete_event(EVENT, version=changed.version) is True


# --- the fake's list of what is ahead (T354 step 1) ---


async def test_fake_lists_the_busy_events_with_their_series_and_versions() -> None:
    fake = FakeCalendar()
    await fake.create_event(event_id=EVENT, start=at(5), end=at(6), summary="ours")
    for n, hour in enumerate((1, 25)):
        fake.add_event(f"lesson_{n}", at(hour), at(hour + 1), series_id="lesson")
    fake.add_event("holiday", at(30), at(54), all_day=True, summary="חופש")
    fake.add_event("free", at(2), at(3), transparent=True)
    fake.add_event("declined", at(3), at(4), declined=True)
    fake.add_event("over", at(-5), at(-4))

    listed = await fake.list_events(START, START + timedelta(days=MAX_LIST_DAYS))

    assert [(e.event_id, e.series_id, e.all_day) for e in listed] == [
        ("lesson_0", "lesson", False),
        (EVENT, None, False),
        ("lesson_1", "lesson", False),
        ("holiday", None, True),
    ]
    assert listed[1] == ListedEvent(EVENT, at(5), at(6), version="1", title="ours")
    assert BusyInterval(at(2), at(3)) not in await fake.free_busy(at(0), at(10))
    fake.touch(EVENT, summary="renamed")
    again = await fake.list_events(START, at(48), keep={"free"})
    assert [(e.event_id, e.version) for e in again if e.event_id == EVENT] == [
        (EVENT, "2")
    ]
    assert "free" in [e.event_id for e in again]


async def test_fake_list_has_the_ports_bounds_and_scripted_failures() -> None:
    fake = FakeCalendar()
    end = START + timedelta(days=MAX_LIST_DAYS)
    for n in range(MAX_LIST_EVENTS + 1):
        fake.add_event(f"e{n}", at(n), at(n + 1))
    with pytest.raises(ListTooLarge) as many:
        await fake.list_events(START, end)
    assert many.value.code is ListLimit.EVENTS
    with pytest.raises(ListTooLarge) as long:
        await fake.list_events(START, end + timedelta(seconds=1))
    assert long.value.code is ListLimit.DAYS
    fake.fail("list_events", CalendarCode.TIMEOUT)
    with pytest.raises(CalendarError) as error:
        await fake.list_events(START, at(1))
    assert error.value.code is CalendarCode.TIMEOUT
