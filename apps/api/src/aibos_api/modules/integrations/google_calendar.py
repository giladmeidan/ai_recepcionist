"""The Google Calendar adapter behind `CalendarPort` (T303, ADR-034, ADR-014, IN-2).

One adapter per connection and turn, made by `connections.GoogleCalendars`: free/busy on
`primary`, `events.insert` under the id made from the booking key with
`sendUpdates=none` and no attendees, `events.get` for the read-back, and (T331)
`events.delete` with `sendUpdates=none` for the one caller that removes an orphan event
(`tools.claims`), and (T354) `events.list` for the switch to our own diary
(`calendar_list.py`: no part of the port the receptionist uses), and `events.patch` for
the way back (an event's times only, with `If-Match` and `sendUpdates=none`).
Every time is sent as RFC3339 in the business's IANA zone WITH that zone's offset, and
the zone's name goes with it (`timeZone`), so both clock changes of a year come out
right (criterion 15). Facts: `docs/references/google-calendar.md` (verified
2026-12-12).

WHAT GOOGLE'S ANSWERS MEAN HERE:

- 409 on insert: `DUPLICATE_ID` (the caller reads the event back by its id);
- delete: 200 or 204 is removed (`True`); 404 and 410 ("already deleted: no further
  action is necessary", Google's errors page) is gone (`False`), the same end state; it
  always carries `If-Match: <the etag just read>` and a 412 ("Version resources": the
  event changed since) is `CHANGED`, nothing deleted;
- `read_event_state` (the reconciler's read, T331): `etag`, `created`, `updated`, a
  series (`recurrence` or `recurringEventId`) and the times, which an all-day event does
  not have (`date`, no `dateTime`: `start` is `None`); `get_event` is unchanged;
- 403 or 429 with a rate-limit reason: wait and try again (`BACKOFF_SECONDS`, plus a
  little jitter, inside the 10 s one call has in `tools.booking`, ADR-030), then
  `UNAVAILABLE`;
- 401: the access token is dropped and refreshed once;
- `events.list` (T354): `singleEvents=true`, so Google expands a series into instances;
  pages are followed to the last one or the whole read fails;
- a timeout: `TIMEOUT`; a 5xx or anything else: `UNAVAILABLE` (an insert's result is
  then unknown, and the caller reads it back);
- `invalid_grant` at the refresh (the owner revoked the app, or 7 days passed in
  Testing): `on_invalid_grant` marks the connection `needs_reconnect` (in its own short
  transaction, under the caller's own principal) and the call fails `UNAVAILABLE`, so
  she never says "booked".

THE ACCESS TOKEN LIVES IN THIS PROCESS ONLY (`AccessTokens`), keyed by the connection
and the stored credential's identity, dropped on disconnect, on a reconnect (a new
credential) and on `invalid_grant`. Each process refreshes on its own. No database
transaction or lock is held during any call here, the refresh included (ADR-030
decision 6): the adapter never touches the database except through `on_invalid_grant`.
"""

import asyncio
import logging
import random
import uuid
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from aibos_api.modules.integrations.calendar_choice import Choice
from aibos_api.modules.integrations.calendar_list import (
    ListedEvent,
    ListLimit,
    ListTooLarge,
    check_window,
    in_window,
    is_kept,
    listing,
)
from aibos_api.modules.integrations.calendar_port import (
    MAX_DESCRIPTION_CHARS,
    MAX_SUMMARY_CHARS,
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    EventState,
    valid_event_id,
)
from aibos_api.modules.integrations.google_oauth import (
    AccessToken,
    GoogleOAuth,
    GoogleOAuthError,
    OAuthCode,
)
from aibos_api.modules.integrations.zones import business_zone

__all__ = [
    "BACKOFF_SECONDS",
    "CALENDAR_API",
    "GOOGLE_CAPABILITIES",
    "AccessTokens",
    "GoogleCalendar",
    "GoogleConnection",
]

CALENDAR_API = "https://www.googleapis.com/calendar/v3"
CALENDAR_ID = "primary"
# Rate limits: three more tries after 0.5, 1 and 2 s, each plus up to 0.25 s: at most
# 4.25 s of waiting, inside the 10 s bound of one calendar call (ADR-030).
BACKOFF_SECONDS = (0.5, 1.0, 2.0)
JITTER_SECONDS = 0.25
# `events.list` (T354): 250 is Google's own default page. A page may hold fewer, or
# none, and still name a next one, so pages are bounded too, far past what 500 need.
LIST_PAGE_SIZE = 250
MAX_LIST_PAGES = 40
_RATE_LIMITS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})

_log = logging.getLogger(__name__)

GOOGLE_CAPABILITIES = CalendarCapabilities(provider="google", refuses_overlap=False)

type Sleep = Callable[[float], Awaitable[None]]
type Mark = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class GoogleConnection:
    """What a turn opened of one stored connection. `identity` names the stored
    credential (its key id and nonce), so a reconnect's new token is never mixed up
    with a cached access token of the old one."""

    business_id: uuid.UUID
    connection_id: uuid.UUID
    identity: bytes = field(repr=False)
    refresh_token: SecretStr = field(repr=False)
    time_zone: str


@dataclass
class _Cached:
    identity: bytes
    token: AccessToken


class AccessTokens:
    """Access tokens in process memory, one per connection. Never stored anywhere."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._tokens: dict[uuid.UUID, _Cached] = {}
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

    async def get(
        self,
        connection: GoogleConnection,
        refresh: Callable[[], Awaitable[AccessToken]],
    ) -> SecretStr:
        """The connection's access token, refreshed when there is none or it runs out.
        One refresh at a time per connection in this process. Raises what `refresh`
        raises (and keeps nothing)."""
        key = connection.connection_id
        async with self._locks.setdefault(key, asyncio.Lock()):
            cached = self._tokens.get(key)
            if (
                cached is not None
                and cached.identity == connection.identity
                and cached.token.expires_at > self._clock()
            ):
                return cached.token.token
            self._tokens.pop(key, None)
            made = await refresh()
            self._tokens[key] = _Cached(connection.identity, made)
            return made.token

    def put(self, connection: GoogleConnection, token: AccessToken) -> None:
        """Keep the access token a code exchange just gave (saves one refresh)."""
        self._tokens[connection.connection_id] = _Cached(connection.identity, token)

    def drop(self, connection_id: uuid.UUID) -> None:
        self._tokens.pop(connection_id, None)

    def holds(self, connection_id: uuid.UUID) -> bool:
        return connection_id in self._tokens


class GoogleCalendar:
    """`CalendarPort` on one Google connection's primary calendar."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        oauth: GoogleOAuth,
        tokens: AccessTokens,
        connection: GoogleConnection,
        *,
        on_invalid_grant: Mark,
        sleep: Sleep = asyncio.sleep,
        backoff: tuple[float, ...] = BACKOFF_SECONDS,
        choice: Choice | None = None,
    ) -> None:
        self._http = http
        self._oauth = oauth
        self._tokens = tokens
        self._connection = connection
        self._on_invalid_grant = on_invalid_grant
        self._sleep = sleep
        self._backoff = backoff
        self._choice = choice
        self._zone_name = connection.time_zone
        self._zone = business_zone(connection.time_zone)

    @property
    def capabilities(self) -> CalendarCapabilities:
        return GOOGLE_CAPABILITIES

    @property
    def connection_id(self) -> uuid.UUID:
        return self._connection.connection_id

    @property
    def choice(self) -> Choice | None:
        """Why the business books here (`calendar_choice.py`, T354)."""
        return self._choice

    # --- the port ---

    async def free_busy(self, start: datetime, end: datetime) -> list[BusyInterval]:
        _require_range(start, end)
        answer = await self._send(
            "POST",
            f"{CALENDAR_API}/freeBusy",
            json={
                "timeMin": self._rfc3339(start),
                "timeMax": self._rfc3339(end),
                "timeZone": self._zone_name,
                "items": [{"id": CALENDAR_ID}],
            },
        )
        if answer.status_code == 400:
            raise CalendarError(CalendarCode.BAD_REQUEST)
        if answer.status_code != 200:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        body = _json(answer)
        calendar = _get(body, "calendars", CALENDAR_ID)
        if not isinstance(calendar, dict) or calendar.get("errors"):
            raise CalendarError(CalendarCode.UNAVAILABLE)
        busy = calendar.get("busy", [])
        if not isinstance(busy, list):
            raise CalendarError(CalendarCode.UNAVAILABLE)
        found = []
        for item in busy:
            begins = _moment(_get(item, "start"))
            ends = _moment(_get(item, "end"))
            if begins is None or ends is None:
                raise CalendarError(CalendarCode.UNAVAILABLE)
            if begins < end and ends > start:
                found.append(BusyInterval(begins, ends))
        return sorted(found, key=lambda item: (item.start, item.end))

    async def create_event(
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        if (
            not valid_event_id(event_id)
            or len(summary) > MAX_SUMMARY_CHARS
            or len(description or "") > MAX_DESCRIPTION_CHARS
        ):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        _require_range(start, end)
        body: dict[str, Any] = {
            "id": event_id,
            "summary": summary,
            "start": {"dateTime": self._rfc3339(start), "timeZone": self._zone_name},
            "end": {"dateTime": self._rfc3339(end), "timeZone": self._zone_name},
        }
        if description:  # absent, never "": an empty field would blank an edit
            body["description"] = description
        answer = await self._send(
            "POST",
            f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events",
            params={"sendUpdates": "none"},
            json=body,
        )
        if answer.status_code == 409:
            raise CalendarError(CalendarCode.DUPLICATE_ID)
        if answer.status_code == 400:
            raise CalendarError(CalendarCode.BAD_REQUEST)
        if answer.status_code != 200:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        event = _event(_json(answer))
        if event is None:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        return event

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        if not valid_event_id(event_id):
            return None
        answer = await self._send(
            "GET",
            f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events/{quote(event_id)}",
            params={"timeZone": self._zone_name},
        )
        if answer.status_code in (404, 410):
            return None
        if answer.status_code != 200:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        body = _json(answer)
        if isinstance(body, dict) and body.get("status") == "cancelled":
            return None  # a deleted event is not the booking's
        event = _event(body)
        if event is None:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        return event

    async def read_event_state(self, event_id: str) -> EventState | None:
        if not valid_event_id(event_id):
            return None
        answer = await self._send(
            "GET",
            f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events/{quote(event_id)}",
            params={"timeZone": self._zone_name},
        )
        if answer.status_code in (404, 410):
            return None
        if answer.status_code != 200:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        body = _json(answer)
        if not isinstance(body, dict):
            raise CalendarError(CalendarCode.UNAVAILABLE)
        if body.get("status") == "cancelled":
            return None  # a deleted event is not the booking's
        state = _event_state(body)
        if state is None:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        return state

    async def delete_event(self, event_id: str, *, version: str) -> bool:
        if not valid_event_id(event_id) or not _is_etag(version):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        answer = await self._send(
            "DELETE",
            f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events/{quote(event_id)}",
            params={"sendUpdates": "none"},
            headers={"If-Match": version},
        )
        if answer.status_code == 412:
            # Conditional modification (Google's "Version resources"): the etag we read
            # is no longer the event's. It changed after we read it: not ours to delete.
            raise CalendarError(CalendarCode.CHANGED)
        if answer.status_code in (404, 410):
            return False
        if answer.status_code == 400:
            raise CalendarError(CalendarCode.BAD_REQUEST)
        if answer.status_code not in (200, 204):
            raise CalendarError(CalendarCode.UNAVAILABLE)
        return True

    # --- the switch's list, beside the port (`calendar_list.py`) ---

    async def list_events(
        self, start: datetime, end: datetime, *, keep: Collection[str] = ()
    ) -> list[ListedEvent]:
        check_window(start, end)
        params = {
            "singleEvents": "true",
            "showDeleted": "false",
            "maxResults": str(LIST_PAGE_SIZE),
            "timeMin": self._rfc3339(start),
            "timeMax": self._rfc3339(end),
            "timeZone": self._zone_name,
        }
        found: list[ListedEvent] = []
        for _ in range(MAX_LIST_PAGES):
            answer = await self._send(
                "GET",
                f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events",
                params=params,
            )
            if answer.status_code == 400:
                raise CalendarError(CalendarCode.BAD_REQUEST)
            if answer.status_code != 200:
                raise CalendarError(CalendarCode.UNAVAILABLE)
            body = _json(answer)
            items = body.get("items", []) if isinstance(body, dict) else None
            if not isinstance(items, list):
                raise CalendarError(CalendarCode.UNAVAILABLE)
            for item in items:
                event = self._listed(item, keep)
                if event is not None and in_window(event, start, end):
                    found.append(event)
            page = body.get("nextPageToken")
            # Refuses as soon as there are too many, without reading the rest.
            ordered = listing(found)
            if not page:
                return ordered
            params = {**params, "pageToken": str(page)}
        raise ListTooLarge(ListLimit.EVENTS)

    async def move_event(
        self, event_id: str, *, start: datetime, end: datetime, version: str
    ) -> EventState:
        if not valid_event_id(event_id) or not _is_etag(version):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        _require_range(start, end)

        def edge(moment: datetime) -> dict[str, Any]:
            # `date` is cleared: an all-day event has one and no `dateTime`.
            return {
                "dateTime": self._rfc3339(moment),
                "timeZone": self._zone_name,
                "date": None,
            }

        answer = await self._send(
            "PATCH",
            f"{CALENDAR_API}/calendars/{CALENDAR_ID}/events/{quote(event_id)}",
            params={"sendUpdates": "none"},
            headers={"If-Match": version},
            json={"start": edge(start), "end": edge(end)},
        )
        if answer.status_code == 412:
            raise CalendarError(CalendarCode.CHANGED)
        if answer.status_code in (404, 410):
            raise CalendarError(CalendarCode.NOT_FOUND)
        if answer.status_code in (400, 422):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        body = _json(answer)
        state = _event_state(body) if isinstance(body, dict) else None
        if answer.status_code != 200 or state is None:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        return state

    # --- inside ---

    def _listed(self, item: Any, keep: Collection[str]) -> ListedEvent | None:
        """One item of `events.list`, or None for one the list leaves out. An event
        that takes time and cannot be read fails the whole list."""
        if _get(item, "status") == "cancelled":
            return None
        event_id, series = _get(item, "id"), _get(item, "recurringEventId")
        series = series if isinstance(series, str) else None
        if not isinstance(event_id, str):
            raise CalendarError(CalendarCode.UNAVAILABLE)
        takes_none = _get(item, "transparency") == "transparent" or _declined(item)
        if takes_none and not is_kept(event_id, series, keep):
            return None
        all_day = _get(item, "start", "date") is not None
        read = self._midnight if all_day else _moment
        begins, ends = read(_get(item, "start")), read(_get(item, "end"))
        if begins is None or ends is None:
            raise CalendarError(CalendarCode.UNAVAILABLE)
        etag, summary = _get(item, "etag"), _get(item, "summary")
        return ListedEvent(
            event_id,
            begins.astimezone(UTC),
            ends.astimezone(UTC),
            all_day=all_day,
            series_id=series,
            version=etag if isinstance(etag, str) else "",
            title=summary if isinstance(summary, str) else "",
            created=_moment(_get(item, "created")),
            updated=_moment(_get(item, "updated")),
        )

    def _midnight(self, edge: Any) -> datetime | None:
        """The start of an all-day event's `date` in the business's zone."""
        value = _get(edge, "date")
        if not isinstance(value, str):
            return None
        try:
            day = date.fromisoformat(value)
        except ValueError:
            return None
        return datetime.combine(day, time(), tzinfo=self._zone)

    def _rfc3339(self, moment: datetime) -> str:
        """The instant in the business's zone, with that zone's offset at that
        instant: `2027-03-26T03:00:00+03:00`."""
        return moment.astimezone(self._zone).isoformat(timespec="seconds")

    async def _token(self) -> SecretStr:
        try:
            return await self._tokens.get(
                self._connection,
                lambda: self._oauth.refresh(self._connection.refresh_token),
            )
        except GoogleOAuthError as error:
            if error.code is OAuthCode.INVALID_GRANT:
                self._tokens.drop(self._connection.connection_id)
                await self._mark()
            raise CalendarError(CalendarCode.UNAVAILABLE) from None

    async def _mark(self) -> None:
        try:
            await self._on_invalid_grant()
        except Exception as error:  # noqa: BLE001 - the call fails as unavailable anyway
            _log.warning(
                "calendar connection could not be marked",
                extra={"fields": {"error": type(error).__name__}},
            )

    async def _send(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """One request with a fresh-enough token: a 401 refreshes once, a rate limit
        waits and tries again within the bound. Raises `CalendarError` for no answer."""
        refreshed = False
        waits = list(self._backoff)
        while True:
            token = await self._token()
            try:
                answer = await self._http.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    headers={
                        **(headers or {}),
                        "Authorization": f"Bearer {token.get_secret_value()}",
                    },
                )
            except httpx.TimeoutException:
                raise CalendarError(CalendarCode.TIMEOUT) from None
            except httpx.HTTPError:
                raise CalendarError(CalendarCode.UNAVAILABLE) from None
            if answer.status_code == 401 and not refreshed:
                refreshed = True
                self._tokens.drop(self._connection.connection_id)
                continue
            if _rate_limited(answer) and waits:
                await self._sleep(waits.pop(0) + random.uniform(0, JITTER_SECONDS))
                continue
            if _rate_limited(answer):
                raise CalendarError(CalendarCode.UNAVAILABLE)
            return answer


def _rate_limited(answer: httpx.Response) -> bool:
    if answer.status_code == 429:
        return True
    if answer.status_code != 403:
        return False
    errors = _get(_json(answer), "error", "errors")
    return isinstance(errors, list) and any(
        isinstance(e, dict) and e.get("reason") in _RATE_LIMITS for e in errors
    )


def _is_etag(version: str) -> bool:
    """An entity tag is a quoted string, as Google answers it. A mark of our own is no
    version: `If-Match` with one must never be sent."""
    return version.startswith(('"', 'W/"')) and version.endswith('"')


def _require_range(start: datetime, end: datetime) -> None:
    if start.utcoffset() is None or end.utcoffset() is None or not start < end:
        raise CalendarError(CalendarCode.BAD_REQUEST)


def _json(answer: httpx.Response) -> Any:
    try:
        return answer.json()
    except ValueError:
        return None


def _get(value: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _declined(item: Any) -> bool:
    """Did the calendar's own owner say no to this invitation? The attendee entry marked
    `self` is theirs; another guest's answer says nothing about their time."""
    guests = _get(item, "attendees")
    return isinstance(guests, list) and any(
        _get(guest, "self") is True and _get(guest, "responseStatus") == "declined"
        for guest in guests
    )


def _moment(value: Any) -> datetime | None:
    """An RFC3339 time with an offset (Google's busy and event times)."""
    if isinstance(value, dict):
        value = value.get("dateTime")
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


def _event(body: Any) -> CalendarEvent | None:
    event_id = _get(body, "id")
    start, end = _moment(_get(body, "start")), _moment(_get(body, "end"))
    summary = _get(body, "summary")
    description = _get(body, "description")
    if not isinstance(event_id, str) or start is None or end is None:
        return None
    return CalendarEvent(
        event_id,
        start,
        end,
        summary if isinstance(summary, str) else "",
        description if isinstance(description, str) else "",
    )


def _event_state(body: dict[str, Any]) -> EventState | None:
    """The reconciler's facts about an event (T331). Each one that cannot be read
    safely is left out (`None`, `""`), and the reconciler reads a missing fact as "not
    untouched": `etag` (the version), `created` and `updated` (RFC3339 with an offset),
    `recurrence` or `recurringEventId` (a series), and the times, which an all-day
    event has as `date` and not `dateTime`."""
    event_id = body.get("id")
    if not isinstance(event_id, str):
        return None
    etag = body.get("etag")
    start, end = _moment(_get(body, "start")), _moment(_get(body, "end"))
    return EventState(
        event_id=event_id,
        version=etag if isinstance(etag, str) else "",
        start=start,
        end=end,
        created=_moment(body.get("created")),
        updated=_moment(body.get("updated")),
        recurring="recurrence" in body or "recurringEventId" in body,
    )
