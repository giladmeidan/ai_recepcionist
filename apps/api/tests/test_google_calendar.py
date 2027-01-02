"""The Google Calendar adapter (T303) against the fake Google: what it sends (the id,
`sendUpdates=none`, no attendees, the IANA zone and its offset on every time), what
Google's answers mean (409, rate limits with a bounded backoff, 401, 5xx, timeouts,
`invalid_grant`), the access token kept in memory, and both 2027 clock changes of
`Asia/Jerusalem` (criterion 15: the fake refuses an offset that is not the zone's)."""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from aibos_api.app import create_app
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
    CalendarCode,
    CalendarError,
    event_id_from_key,
)
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.fake_google import FakeEvent, FakeGoogle
from aibos_api.modules.integrations.google_calendar import (
    BACKOFF_SECONDS,
    GOOGLE_CAPABILITIES,
    JITTER_SECONDS,
    AccessTokens,
    GoogleCalendar,
    GoogleConnection,
)
from aibos_api.modules.integrations.google_oauth import (
    GoogleOAuth,
    GoogleOAuthError,
    OAuthClient,
    OAuthCode,
)
from aibos_api.modules.tools.booking import CALENDAR_CALL_SECONDS
from pydantic import SecretStr, ValidationError

pytestmark = pytest.mark.anyio

ZONE = "Asia/Jerusalem"
JERUSALEM = ZoneInfo(ZONE)
NOW = datetime(2027, 3, 20, 7, 0, tzinfo=UTC)
EVENT = event_id_from_key("create_booking:k1")
OTHER = event_id_from_key("create_booking:k2")


def local(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=JERUSALEM)


class Rig:
    def __init__(self) -> None:
        self.fake = FakeGoogle()
        self.now = NOW
        self.http = self.fake.client()
        self.oauth = GoogleOAuth(
            self.http,
            OAuthClient("id", SecretStr("secret"), "http://127.0.0.1:3000/cb"),
            clock=lambda: self.now,
        )
        self.tokens = AccessTokens(lambda: self.now)
        self.marks = 0
        self.slept: list[float] = []
        self.connection = GoogleConnection(
            uuid.uuid4(),
            uuid.uuid4(),
            b"k1|nonce",
            SecretStr("fakerefresh.sealed-in-the-database"),
            ZONE,
        )

    async def mark(self) -> None:
        self.marks += 1

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)

    def calendar(self) -> GoogleCalendar:
        return GoogleCalendar(
            self.http,
            self.oauth,
            self.tokens,
            self.connection,
            on_invalid_grant=self.mark,
            sleep=self.sleep,
        )


@pytest.fixture
def rig() -> Rig:
    return Rig()


async def test_it_is_google_and_does_not_refuse_an_overlap(rig: Rig) -> None:
    assert rig.calendar().capabilities == GOOGLE_CAPABILITIES
    assert GOOGLE_CAPABILITIES.provider == "google"
    assert GOOGLE_CAPABILITIES.refuses_overlap is False


async def test_an_event_is_inserted_as_adr_030_says_and_read_back_by_its_id(
    rig: Rig,
) -> None:
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    made = await calendar.create_event(
        event_id=EVENT,
        start=start,
        end=start + timedelta(hours=1),
        summary="תספורת · דנה כהן",
    )
    assert made.event_id == EVENT and made.start == start
    (insert,) = rig.fake.inserts
    assert insert["query"] == {"sendUpdates": "none"}
    assert insert["body"] == {
        "id": EVENT,
        "summary": "תספורת · דנה כהן",
        "start": {"dateTime": "2027-06-01T10:00:00+03:00", "timeZone": ZONE},
        "end": {"dateTime": "2027-06-01T11:00:00+03:00", "timeZone": ZONE},
    }
    assert await calendar.get_event(EVENT) == made
    assert await calendar.get_event(OTHER) is None
    with pytest.raises(CalendarError) as twice:
        await calendar.create_event(
            event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
        )
    assert twice.value.code is CalendarCode.DUPLICATE_ID
    assert rig.fake.problems == []


async def test_free_busy_is_read_on_primary_in_the_zone(rig: Rig) -> None:
    rig.fake.add_busy(local(2027, 6, 1, 9, 0), local(2027, 6, 1, 9, 30))
    rig.fake.add_busy(local(2027, 6, 3, 9, 0), local(2027, 6, 3, 9, 30))  # outside
    calendar = rig.calendar()
    busy = await calendar.free_busy(local(2027, 6, 1, 0, 0), local(2027, 6, 2, 0, 0))
    assert [(b.start, b.end) for b in busy] == [
        (local(2027, 6, 1, 9, 0), local(2027, 6, 1, 9, 30))
    ]
    with pytest.raises(CalendarError) as empty:
        await calendar.free_busy(local(2027, 6, 2, 0, 0), local(2027, 6, 1, 0, 0))
    assert empty.value.code is CalendarCode.BAD_REQUEST
    assert rig.fake.problems == []


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # Summer time begins: Friday 26 March 2027, 02:00 becomes 03:00 (+02 to +03).
        (local(2027, 3, 25, 10, 0), local(2027, 3, 26, 10, 0)),
        # Summer time ends: Sunday 31 October 2027, 02:00 becomes 01:00 (+03 to +02).
        (local(2027, 10, 30, 10, 0), local(2027, 10, 31, 10, 0)),
    ],
)
async def test_both_2027_clock_changes_keep_the_wall_clock_time(
    rig: Rig, before: datetime, after: datetime
) -> None:
    """Criterion 15: an event the day before and the day of a change keeps 10:00 on the
    wall; the fake refuses any offset that is not the zone's at that instant."""
    assert before.utcoffset() != after.utcoffset()
    calendar = rig.calendar()
    for n, start in enumerate((before, after)):
        made = await calendar.create_event(
            event_id=event_id_from_key(f"k{n}"),
            start=start,
            end=start + timedelta(minutes=30),
            summary="x",
        )
        assert made.start == start
        assert made.start.astimezone(JERUSALEM).hour == 10
    busy = await calendar.free_busy(
        before - timedelta(days=1), after + timedelta(days=1)
    )
    assert [b.start for b in busy] == [before, after]
    assert [b.start.astimezone(JERUSALEM).hour for b in busy] == [10, 10]
    sent = [i["body"]["start"]["dateTime"] for i in rig.fake.inserts]
    assert sent == [before.isoformat(), after.isoformat()]
    assert rig.fake.problems == []


async def test_the_fake_refuses_an_offset_that_is_not_the_zones(rig: Rig) -> None:
    """The check above is real: the summer offset on a winter day is a 400."""
    token = await rig.tokens.get(
        rig.connection, lambda: rig.oauth.refresh(rig.connection.refresh_token)
    )
    answer = await rig.http.post(
        "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        params={"sendUpdates": "none"},
        headers={"Authorization": f"Bearer {token.get_secret_value()}"},
        json={
            "id": EVENT,
            "start": {"dateTime": "2027-03-25T10:00:00+03:00", "timeZone": ZONE},
            "end": {"dateTime": "2027-03-25T10:30:00+03:00", "timeZone": ZONE},
        },
    )
    assert answer.status_code == 400
    assert rig.fake.problems == ["start_offset"]


async def test_a_rate_limit_waits_within_the_bound_then_succeeds(rig: Rig) -> None:
    rig.fake.fail("free_busy", "rate_limit")
    rig.fake.fail("free_busy", "rate_limit_403")
    busy = await rig.calendar().free_busy(
        local(2027, 6, 1, 0, 0), local(2027, 6, 2, 0, 0)
    )
    assert busy == []
    assert len(rig.slept) == 2
    assert rig.fake.calls.count("free_busy") == 3


async def test_a_rate_limit_that_lasts_is_unavailable_within_one_calls_bound(
    rig: Rig,
) -> None:
    rig.fake.fail("insert", "rate_limit", times=10)
    start = local(2027, 6, 1, 10, 0)
    with pytest.raises(CalendarError) as error:
        await rig.calendar().create_event(
            event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
        )
    assert error.value.code is CalendarCode.UNAVAILABLE
    assert len(rig.slept) == len(BACKOFF_SECONDS)
    bound = sum(BACKOFF_SECONDS) + JITTER_SECONDS * len(BACKOFF_SECONDS)
    assert sum(rig.slept) <= bound < CALENDAR_CALL_SECONDS
    assert EVENT not in rig.fake.events


async def test_the_description_is_sent_when_there_is_one_and_read_back(
    rig: Rig,
) -> None:
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    made = await calendar.create_event(
        event_id=EVENT,
        start=start,
        end=start + timedelta(hours=1),
        summary="תספורת · דנה כהן",
        description="טלפון: 050-123-4567",
    )
    (insert,) = rig.fake.inserts
    assert insert["body"]["description"] == "טלפון: 050-123-4567"
    assert insert["body"]["summary"] == "תספורת · דנה כהן"  # the title is unchanged
    assert insert["query"] == {"sendUpdates": "none"}
    assert "attendees" not in insert["body"]
    assert made.description == "טלפון: 050-123-4567"
    assert (await calendar.get_event(EVENT)) == made
    assert rig.fake.problems == []


async def test_a_description_at_the_bound_is_sent(rig: Rig) -> None:
    start = local(2027, 6, 1, 10, 0)
    made = await rig.calendar().create_event(
        event_id=EVENT,
        start=start,
        end=start + timedelta(hours=1),
        summary="x",
        description="x" * MAX_DESCRIPTION_CHARS,
    )
    (insert,) = rig.fake.inserts
    assert insert["body"]["description"] == "x" * MAX_DESCRIPTION_CHARS
    assert made.description == "x" * MAX_DESCRIPTION_CHARS


@pytest.mark.parametrize("description", [None, ""])
async def test_no_description_is_no_key_never_an_empty_string(
    rig: Rig, description: str | None
) -> None:
    start = local(2027, 6, 1, 10, 0)
    made = await rig.calendar().create_event(
        event_id=EVENT,
        start=start,
        end=start + timedelta(hours=1),
        summary="x",
        description=description,
    )
    (insert,) = rig.fake.inserts
    assert "description" not in insert["body"]
    assert made.description == ""


async def test_a_description_over_the_bound_is_refused_before_any_request(
    rig: Rig,
) -> None:
    start = local(2027, 6, 1, 10, 0)
    with pytest.raises(CalendarError) as error:
        await rig.calendar().create_event(
            event_id=EVENT,
            start=start,
            end=start + timedelta(hours=1),
            summary="x",
            description="x" * (MAX_DESCRIPTION_CHARS + 1),
        )
    assert error.value.code is CalendarCode.BAD_REQUEST
    assert rig.fake.calls == [] and rig.fake.inserts == []


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("server_error", CalendarCode.UNAVAILABLE),
        ("timeout", CalendarCode.TIMEOUT),
    ],
)
async def test_no_answer_is_never_success(
    rig: Rig, kind: str, code: CalendarCode
) -> None:
    rig.fake.fail("insert", kind)
    start = local(2027, 6, 1, 10, 0)
    with pytest.raises(CalendarError) as error:
        await rig.calendar().create_event(
            event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
        )
    assert error.value.code is code
    assert rig.slept == []


async def test_free_busy_that_names_errors_for_the_calendar_is_never_all_free(
    rig: Rig,
) -> None:
    """Review M1: Google may answer 200 with `calendars.primary.errors` and no busy
    times; that is no answer, never a free day."""
    rig.fake.fail("free_busy", "calendar_errors")
    with pytest.raises(CalendarError) as error:
        await rig.calendar().free_busy(
            local(2027, 6, 1, 10, 0), local(2027, 6, 1, 18, 0)
        )
    assert error.value.code is CalendarCode.UNAVAILABLE
    assert (
        await rig.calendar().free_busy(
            local(2027, 6, 1, 10, 0), local(2027, 6, 1, 18, 0)
        )
        == []
    )  # the next one answers


async def test_an_insert_that_timed_out_after_it_was_made_is_found_by_its_id(
    rig: Rig,
) -> None:
    rig.fake.fail("insert", "timeout_after")
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    with pytest.raises(CalendarError) as error:
        await calendar.create_event(
            event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
        )
    assert error.value.code is CalendarCode.TIMEOUT
    found = await calendar.get_event(EVENT)
    assert found is not None and found.start == start


async def test_the_access_token_is_kept_in_memory_and_refreshed_on_a_401(
    rig: Rig,
) -> None:
    calendar = rig.calendar()
    day = (local(2027, 6, 1, 0, 0), local(2027, 6, 2, 0, 0))
    await calendar.free_busy(*day)
    await calendar.free_busy(*day)
    assert rig.fake.calls.count("refresh") == 1
    rig.fake.fail("free_busy", "unauthorized")
    await calendar.free_busy(*day)
    assert rig.fake.calls.count("refresh") == 2
    # It runs out: a new one.
    rig.now += timedelta(hours=2)
    await calendar.free_busy(*day)
    assert rig.fake.calls.count("refresh") == 3
    # A reconnect's new credential is never served the old token.
    rig.connection = GoogleConnection(
        rig.connection.business_id,
        rig.connection.connection_id,
        b"k1|other-nonce",
        rig.connection.refresh_token,
        ZONE,
    )
    await rig.calendar().free_busy(*day)
    assert rig.fake.calls.count("refresh") == 4


async def test_invalid_grant_marks_the_connection_and_fails_unavailable(
    rig: Rig,
) -> None:
    rig.fake.revoked.add(rig.connection.refresh_token.get_secret_value())
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    with pytest.raises(CalendarError) as error:
        await calendar.create_event(
            event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
        )
    assert error.value.code is CalendarCode.UNAVAILABLE
    assert rig.marks == 1
    assert not rig.tokens.holds(rig.connection.connection_id)
    assert "insert" not in rig.fake.calls
    # A refresh that only failed (Google down) marks nothing.
    rig.fake.revoked.clear()
    rig.fake.fail("refresh", "server_error")
    with pytest.raises(CalendarError):
        await calendar.free_busy(start, start + timedelta(hours=1))
    assert rig.marks == 1


async def test_a_mark_that_fails_still_fails_the_call_as_unavailable(
    rig: Rig,
) -> None:
    async def broken() -> None:
        raise RuntimeError("database down")

    rig.fake.fail("refresh", "invalid_grant")
    calendar = GoogleCalendar(
        rig.http, rig.oauth, rig.tokens, rig.connection, on_invalid_grant=broken
    )
    with pytest.raises(CalendarError) as error:
        await calendar.get_event(EVENT)
    assert error.value.code is CalendarCode.UNAVAILABLE


async def test_a_cancelled_event_is_not_the_bookings(rig: Rig) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        return httpx.Response(200, json={"id": EVENT, "status": "cancelled"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    oauth = GoogleOAuth(
        http, OAuthClient("id", SecretStr("s"), "http://x/cb"), clock=lambda: NOW
    )
    calendar = GoogleCalendar(
        http,
        oauth,
        AccessTokens(lambda: NOW),
        rig.connection,
        on_invalid_grant=rig.mark,
    )
    assert await calendar.get_event(EVENT) is None


# --- the process's wiring ---------------------------------------------------------

KEY = "k1:" + "A" * 43


async def test_the_api_reaches_the_fake_google_only_when_it_is_turned_on(
    make_settings: Callable[..., Settings],
) -> None:
    real = create_app(make_settings(connection_credentials_key=SecretStr(KEY)))
    assert real.state.google.configured is False  # no client: not set up here
    assert real.state.calendars.google is real.state.google
    fake = create_app(
        make_settings(
            app_env="local",
            google_calendar_fake=True,
            connection_credentials_key=SecretStr(KEY),
        )
    )
    google: GoogleCalendars = fake.state.google
    assert google.configured is True
    assert google.oauth is not None
    # The fake answers Google's token endpoint in this process: no network.
    with pytest.raises(GoogleOAuthError) as refused:
        await google.oauth.refresh(SecretStr("not-a-fake-token"))
    assert refused.value.code is OAuthCode.INVALID_GRANT
    await real.state.google_http.aclose()
    await fake.state.google_http.aclose()
    with pytest.raises(ValidationError):
        make_settings(google_calendar_fake=True)  # APP_ENV not said: refused


# --- delete_event and read_event_state (T331) ---

V1 = '"1"'  # the fake's first version of an event (its etag, with the quotes)


async def test_a_delete_is_sent_without_notices_and_frees_the_slot(rig: Rig) -> None:
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    end = start + timedelta(hours=1)
    await calendar.create_event(event_id=EVENT, start=start, end=end, summary="x")
    assert await calendar.free_busy(start, end) != []
    state = await calendar.read_event_state(EVENT)
    assert state is not None and state.version == '"1"'
    assert await calendar.delete_event(EVENT, version=state.version) is True
    assert rig.fake.deletes == [
        {"query": {"sendUpdates": "none"}, "id": EVENT, "if_match": '"1"'}
    ]
    assert await calendar.free_busy(start, end) == []
    # Google keeps the deleted event: a get answers `cancelled`, which is no event.
    assert EVENT in rig.fake.events and rig.fake.events[EVENT].cancelled
    assert await calendar.get_event(EVENT) is None
    # The same slot can be taken by another id.
    await calendar.create_event(event_id=OTHER, start=start, end=end, summary="y")
    assert rig.fake.problems == []


async def test_deleting_what_is_gone_is_false_never_an_error(rig: Rig) -> None:
    calendar = rig.calendar()
    assert await calendar.delete_event(EVENT, version=V1) is False  # never existed: 404
    start = local(2027, 6, 1, 10, 0)
    await calendar.create_event(
        event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
    )
    assert await calendar.delete_event(EVENT, version=V1) is True
    assert await calendar.delete_event(EVENT, version=V1) is False  # deleted: 410
    assert rig.fake.problems == []


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("server_error", CalendarCode.UNAVAILABLE),
        ("timeout", CalendarCode.TIMEOUT),
        ("rate_limit", CalendarCode.UNAVAILABLE),
    ],
)
async def test_a_delete_with_no_answer_is_never_gone(
    rig: Rig, kind: str, code: CalendarCode
) -> None:
    start = local(2027, 6, 1, 10, 0)
    await rig.calendar().create_event(
        event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
    )
    rig.fake.fail("delete", kind, times=10)
    with pytest.raises(CalendarError) as error:
        await rig.calendar().delete_event(EVENT, version=V1)
    assert error.value.code is code
    assert not rig.fake.events[EVENT].cancelled


async def test_a_delete_that_timed_out_after_it_was_made_is_read_back_as_gone(
    rig: Rig,
) -> None:
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    await calendar.create_event(
        event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
    )
    rig.fake.fail("delete", "timeout_after")
    with pytest.raises(CalendarError) as error:
        await calendar.delete_event(EVENT, version=V1)
    assert error.value.code is CalendarCode.TIMEOUT
    assert await calendar.get_event(EVENT) is None  # the caller can find out


@pytest.mark.parametrize(("event_id", "version"), [("NOT/an id", V1), (EVENT, "")])
async def test_a_bad_id_or_no_version_is_refused_before_any_request(
    rig: Rig, event_id: str, version: str
) -> None:
    with pytest.raises(CalendarError) as error:
        await rig.calendar().delete_event(event_id, version=version)
    assert error.value.code is CalendarCode.BAD_REQUEST
    assert rig.fake.calls == []


async def test_a_delete_after_invalid_grant_marks_the_connection_and_fails(
    rig: Rig,
) -> None:
    rig.fake.revoked.add(rig.connection.refresh_token.get_secret_value())
    with pytest.raises(CalendarError) as error:
        await rig.calendar().delete_event(EVENT, version=V1)
    assert error.value.code is CalendarCode.UNAVAILABLE
    assert rig.marks == 1 and "delete" not in rig.fake.calls


async def _made(rig: Rig) -> datetime:
    start = local(2027, 6, 1, 10, 0)
    await rig.calendar().create_event(
        event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="x"
    )
    return start


async def test_the_state_of_a_fresh_insert_says_it_is_untouched(rig: Rig) -> None:
    start = await _made(rig)
    state = await rig.calendar().read_event_state(EVENT)
    assert state is not None
    assert (state.start, state.end) == (start, start + timedelta(hours=1))
    assert state.version == V1 and state.recurring is False
    assert state.created is not None and state.updated == state.created


async def test_the_state_of_a_missing_or_deleted_event_is_none(rig: Rig) -> None:
    assert await rig.calendar().read_event_state(EVENT) is None  # 404
    await _made(rig)
    assert await rig.calendar().delete_event(EVENT, version=V1) is True
    assert await rig.calendar().read_event_state(EVENT) is None  # cancelled


async def test_the_state_of_an_all_day_event_has_no_times_and_get_event_still_fails(
    rig: Rig,
) -> None:
    """The reconciler reads an all-day event as an event with other times. The
    booking's own read keeps its behaviour (the event is no match: unavailable)."""
    await _made(rig)
    rig.fake.events[EVENT].edit(all_day=True)
    state = await rig.calendar().read_event_state(EVENT)
    assert state is not None and state.start is None and state.end is None
    with pytest.raises(CalendarError) as error:
        await rig.calendar().get_event(EVENT)
    assert error.value.code is CalendarCode.UNAVAILABLE


async def test_the_state_of_an_edited_series_says_so(rig: Rig) -> None:
    await _made(rig)
    rig.fake.events[EVENT].edit(recurrence=("RRULE:FREQ=WEEKLY",))
    state = await rig.calendar().read_event_state(EVENT)
    assert state is not None and state.recurring is True
    assert state.version == '"2"' and state.updated != state.created


async def test_a_delete_of_an_event_changed_since_it_was_read_is_refused(
    rig: Rig,
) -> None:
    """Google answers 412 to an `If-Match` that is no longer the etag: nothing is
    deleted, and the port says `CHANGED`."""
    await _made(rig)
    rig.fake.events[EVENT].edit(summary="hers")  # after our read, before our delete
    with pytest.raises(CalendarError) as error:
        await rig.calendar().delete_event(EVENT, version=V1)
    assert error.value.code is CalendarCode.CHANGED
    assert not rig.fake.events[EVENT].cancelled
    assert rig.fake.deletes[-1]["if_match"] == V1 and rig.fake.problems == []


# --- move_event, for the way back from our diary (T354 step 3) ---


async def test_a_move_sends_the_times_alone_and_names_the_version(rig: Rig) -> None:
    """The owner's title and notes stay; an all-day event gets hours; nobody is
    written to."""
    await _made(rig)
    event = rig.fake.events[EVENT]
    event.edit(summary="hers", description="note", all_day=True)
    start = local(2027, 11, 2, 9, 0)  # past the clock change
    moved = await rig.calendar().move_event(
        EVENT, start=start, end=start + timedelta(hours=2), version='"2"'
    )
    assert (moved.start, moved.end, moved.version) == (
        start,
        start + timedelta(hours=2),
        '"3"',
    )
    assert (event.summary, event.description, event.all_day) == ("hers", "note", False)
    (sent,) = rig.fake.patches
    assert (sent["id"], sent["if_match"]) == (EVENT, '"2"')
    assert rig.fake.problems == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"summary": "hers"}, CalendarCode.CHANGED),  # 412
        ({"cancelled": True}, CalendarCode.NOT_FOUND),
    ],
)
async def test_a_move_of_an_event_changed_since_it_was_read_is_refused(
    rig: Rig, change: dict[str, Any], code: CalendarCode
) -> None:
    start = await _made(rig)
    rig.fake.events[EVENT].edit(**change)
    later = start + timedelta(hours=5)
    version = V1 if code is CalendarCode.CHANGED else '"2"'
    with pytest.raises(CalendarError) as error:
        await rig.calendar().move_event(
            EVENT, start=later, end=later + timedelta(hours=1), version=version
        )
    assert error.value.code is code
    assert rig.fake.events[EVENT].start == start


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("server_error", CalendarCode.UNAVAILABLE),
        ("timeout", CalendarCode.TIMEOUT),
        ("timeout_after", CalendarCode.TIMEOUT),
    ],
)
async def test_a_move_with_no_answer_is_never_a_success(
    rig: Rig, kind: str, code: CalendarCode
) -> None:
    start = await _made(rig)
    rig.fake.fail("patch", kind, times=10)
    with pytest.raises(CalendarError) as error:
        await rig.calendar().move_event(
            EVENT, start=start, end=start + timedelta(hours=2), version=V1
        )
    assert error.value.code is code


@pytest.mark.parametrize("version", ["", "kept"])
async def test_a_change_with_no_version_of_google_s_is_refused_before_any_request(
    rig: Rig, version: str
) -> None:
    start = local(2027, 6, 1, 10, 0)
    for change in (
        rig.calendar().move_event(
            EVENT, start=start, end=start + timedelta(hours=1), version=version
        ),
        rig.calendar().delete_event(EVENT, version=version),
    ):
        with pytest.raises(CalendarError) as error:
            await change
        assert error.value.code is CalendarCode.BAD_REQUEST
    assert rig.fake.calls == []


# --- the list of what is ahead, for the switch to our diary (T354 step 1) ---

AHEAD = NOW + timedelta(days=180)
TITLE = "רותם לוי 050-1234567"


def owners(
    rig: Rig,
    event_id: str,
    start: datetime,
    *,
    hours: float = 1,
    title: str = "ספק מוצרים",
    **fields: object,
) -> None:
    """An event the owner wrote in Google."""
    rig.fake.events[event_id] = FakeEvent(
        event_id,
        start.astimezone(UTC),
        (start + timedelta(hours=hours)).astimezone(UTC),
        title,
        ZONE,
        **fields,  # type: ignore[arg-type]
    )


async def test_the_list_gives_the_busy_events_ahead_and_nothing_else(
    rig: Rig,
) -> None:
    calendar = rig.calendar()
    start = local(2027, 6, 1, 10, 0)
    await calendar.create_event(
        event_id=EVENT, start=start, end=start + timedelta(hours=1), summary="תספורת"
    )
    owners(rig, "supplier", local(2027, 4, 5, 9, 0), title="ספק")
    owners(rig, "running", NOW - timedelta(minutes=30))  # started, not over
    owners(rig, "over", NOW - timedelta(hours=2))
    owners(rig, "far", AHEAD + timedelta(hours=1))
    owners(rig, "free", local(2027, 4, 6, 9, 0), transparent=True)
    owners(rig, "gone", local(2027, 4, 7, 9, 0), cancelled=True)
    owners(rig, "instant", local(2027, 4, 8, 9, 0), hours=0)  # takes no time

    listed = await calendar.list_events(NOW, AHEAD)

    assert [e.event_id for e in listed] == ["running", "supplier", EVENT]
    assert listed[1] == ListedEvent(
        "supplier",
        local(2027, 4, 5, 9, 0),
        local(2027, 4, 5, 10, 0),
        version=V1,
        title="ספק",
    )
    assert listed[2].start.utcoffset() == timedelta(0)  # UTC: safe to subtract
    assert rig.fake.lists == [
        {
            "singleEvents": "true",
            "showDeleted": "false",
            "maxResults": "250",
            "timeMin": "2027-03-20T09:00:00+02:00",
            "timeMax": "2027-09-16T10:00:00+03:00",
            "timeZone": ZONE,
        }
    ]
    assert rig.fake.problems == []


async def test_an_event_marked_free_is_listed_when_the_caller_keeps_it(
    rig: Rig,
) -> None:
    """A booking's own event the owner marked "free" still stands."""
    owners(rig, EVENT, local(2027, 4, 5, 9, 0), transparent=True)
    owners(rig, "other", local(2027, 4, 5, 11, 0), transparent=True)
    listed = await rig.calendar().list_events(NOW, AHEAD, keep={EVENT})
    assert [e.event_id for e in listed] == [EVENT]


async def test_an_invitation_the_owner_declined_takes_none_of_her_time(
    rig: Rig,
) -> None:
    """Only her own "no" counts, never another guest's; a booking's event stays."""
    day = local(2027, 4, 5, 9, 0)
    owners(rig, "said-no", day, own_response="declined")
    owners(rig, "no-answer-yet", day + timedelta(hours=1), own_response="needsAction")
    owners(rig, "maybe", day + timedelta(hours=2), own_response="tentative")
    owners(rig, "said-yes", day + timedelta(hours=3), own_response="accepted")
    owners(rig, EVENT, day + timedelta(hours=4), own_response="declined")
    listed = await rig.calendar().list_events(NOW, AHEAD, keep={EVENT})
    assert [e.event_id for e in listed] == ["no-answer-yet", "maybe", "said-yes", EVENT]


@pytest.mark.parametrize(
    ("first", "offsets"),
    [
        (date(2027, 3, 16), [2, 2, 3, 3]),  # summer time begins 26 March
        (date(2027, 10, 19), [3, 3, 2, 2]),  # and ends 31 October
    ],
)
async def test_a_series_comes_as_its_instances_across_the_clock_changes(
    rig: Rig, first: date, offsets: list[int]
) -> None:
    """13:00 on the wall every week, and one `series_id` to group them by."""
    start = local(first.year, first.month, first.day, 13, 0)
    owners(rig, "lesson", start, recurrence=("RRULE:FREQ=WEEKLY;COUNT=4",))
    window = (start - timedelta(days=1), start + timedelta(days=60))
    calendar = rig.calendar()

    listed = await calendar.list_events(*window)

    assert [e.series_id for e in listed] == ["lesson"] * 4
    assert len({e.event_id for e in listed}) == 4
    on_the_wall = [e.start.astimezone(JERUSALEM) for e in listed]
    assert [(m.date(), m.hour) for m in on_the_wall] == [
        (first + timedelta(weeks=n), 13) for n in range(4)
    ]
    assert [m.utcoffset() for m in on_the_wall] == [timedelta(hours=h) for h in offsets]
    assert [e.end - e.start for e in listed] == [timedelta(hours=1)] * 4
    busy = await calendar.free_busy(*window)  # the fake's two reads agree
    assert [(b.start, b.end) for b in busy] == [(e.start, e.end) for e in listed]
    assert rig.fake.problems == []


async def test_an_all_day_event_runs_from_midnight_to_midnight_in_the_zone(
    rig: Rig,
) -> None:
    """26 March 2027 has 23 hours in Israel; `end.date` is exclusive."""
    rig.fake.events["holiday"] = FakeEvent(
        "holiday",
        local(2027, 3, 26, 0, 0),
        local(2027, 3, 27, 0, 0),
        "חופש",
        ZONE,
        all_day=True,
    )
    (listed,) = await rig.calendar().list_events(NOW, AHEAD)
    assert listed.all_day is True
    assert listed.start == datetime(2027, 3, 25, 22, 0, tzinfo=UTC)
    assert listed.end == datetime(2027, 3, 26, 21, 0, tzinfo=UTC)


async def test_the_list_is_read_page_by_page(rig: Rig) -> None:
    for n in range(5):
        owners(rig, f"e{n}", local(2027, 4, 1 + n, 9, 0))
    rig.fake.page_size = 2  # Google may answer fewer than was asked for
    listed = await rig.calendar().list_events(NOW, AHEAD)
    assert [e.event_id for e in listed] == ["e0", "e1", "e2", "e3", "e4"]
    assert rig.fake.calls.count("list") == 3
    assert [q.get("pageToken") for q in rig.fake.lists] == [None, "2", "4"]


async def test_more_than_the_bound_is_refused_never_cut(rig: Rig) -> None:
    for n in range(MAX_LIST_EVENTS):
        owners(rig, f"e{n}", NOW + timedelta(hours=2 * n + 1))
    owners(rig, "free", NOW + timedelta(hours=1), transparent=True)  # not counted
    assert len(await rig.calendar().list_events(NOW, AHEAD)) == MAX_LIST_EVENTS
    owners(rig, "one-more", NOW + timedelta(hours=1))
    with pytest.raises(ListTooLarge) as many:
        await rig.calendar().list_events(NOW, AHEAD)
    assert many.value.code is ListLimit.EVENTS
    rig.fake.calls.clear()
    with pytest.raises(ListTooLarge) as long:
        longest = timedelta(days=MAX_LIST_DAYS)
        await rig.calendar().list_events(NOW, NOW + longest + timedelta(seconds=1))
    assert long.value.code is ListLimit.DAYS
    assert rig.fake.calls == []


async def test_pages_without_an_end_are_refused(rig: Rig) -> None:
    for n in range(41):
        owners(rig, f"free{n}", NOW + timedelta(hours=n + 1), transparent=True)
    rig.fake.page_size = 1
    with pytest.raises(ListTooLarge) as error:
        await rig.calendar().list_events(NOW, AHEAD)
    assert error.value.code is ListLimit.EVENTS
    assert rig.fake.calls.count("list") == 40


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("server_error", CalendarCode.UNAVAILABLE),
        ("timeout", CalendarCode.TIMEOUT),
        ("rate_limit", CalendarCode.UNAVAILABLE),
        ("unauthorized", CalendarCode.UNAVAILABLE),
    ],
)
async def test_a_page_that_fails_gives_no_list_at_all(
    rig: Rig, kind: str, code: CalendarCode
) -> None:
    for n in range(3):
        owners(rig, f"e{n}", local(2027, 4, 1 + n, 9, 0))
    rig.fake.page_size = 2

    async def second_page(operation: str) -> None:
        if operation == "list" and rig.fake.calls.count("list") == 2:
            rig.fake.fail("list", kind, times=10)

    rig.fake.before = second_page
    with pytest.raises(CalendarError) as error:
        await rig.calendar().list_events(NOW, AHEAD)
    assert error.value.code is code


async def test_a_401_or_one_rate_limit_is_tried_again(rig: Rig) -> None:
    owners(rig, "e", local(2027, 4, 1, 9, 0))
    rig.fake.fail("list", "unauthorized")
    rig.fake.fail("list", "rate_limit")
    assert len(await rig.calendar().list_events(NOW, AHEAD)) == 1
    assert rig.fake.calls.count("refresh") == 2 and len(rig.slept) == 1


async def test_an_event_that_cannot_be_read_gives_no_list(rig: Rig) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        return httpx.Response(
            200, json={"items": [{"id": "x", "summary": TITLE, "start": {}}]}
        )

    calendar = GoogleCalendar(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        GoogleOAuth(
            httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            OAuthClient("id", SecretStr("s"), "http://x/cb"),
            clock=lambda: NOW,
        ),
        AccessTokens(lambda: NOW),
        rig.connection,
        on_invalid_grant=rig.mark,
    )
    with pytest.raises(CalendarError) as error:
        await calendar.list_events(NOW, AHEAD)
    assert error.value.code is CalendarCode.UNAVAILABLE
    assert TITLE not in repr(error.value)


async def test_a_title_reaches_no_log_error_or_repr(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for n in range(2):
        owners(rig, f"e{n}", local(2027, 4, 1 + n, 9, 0), title=TITLE)
    rig.fake.page_size = 1
    listed = await rig.calendar().list_events(NOW, AHEAD)
    assert listed[0].title == TITLE
    assert TITLE not in repr(listed) and TITLE not in str(listed[0])
    rig.fake.before = None
    rig.fake.fail("list", "server_error")
    with pytest.raises(CalendarError) as error:
        await rig.calendar().list_events(NOW, AHEAD)
    assert TITLE not in repr(error.value)
    assert TITLE not in caplog.text
    assert all(TITLE not in str(record.__dict__) for record in caplog.records)
