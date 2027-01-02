"""A fake Google (T303): OAuth (authorize, token, revoke) and Calendar (freeBusy,
events.insert, events.get, events.delete, events.list, events.patch) behind an
`httpx.MockTransport`, so every test runs the real adapter (`google_calendar.py`,
`google_oauth.py`) with no network.
The API and the worker use it only with `GOOGLE_CALENDAR_FAKE=1` and an explicit
`APP_ENV=local` (`Settings` refuses it otherwise), for the e2e test.

IT CHECKS WHAT GOOGLE WOULD, AND A LITTLE MORE. The authorization address (client,
redirect, both scopes, offline, consent, S256, no `include_granted_scopes`); the code
exchange (the PKCE verifier against the challenge the code was issued for, the redirect
URI, the client secret); every Calendar call's bearer token; RFC3339 times WITH the
offset the IANA `timeZone` has at that instant (stricter than Google, so a clock change
the adapter gets wrong is a 400 here: criterion 15); `sendUpdates=none` and no attendees
on an insert; a valid client event id. What it refused is in `problems`, for a test to
read.

CODES ARE STATELESS, so a process that never saw the authorization page still accepts
one: `fakecode.<code_challenge>[.<grant>]`, where `<grant>` is `full` (the default),
`partial` (the owner unticked `calendar.events.owned`) or `norefresh` (no refresh
token). The e2e test reads `code_challenge` and `state` from the authorization address
the API answered and opens `<redirect_uri>?code=fakecode.<challenge>&state=<state>`
itself, skipping only Google's page (`callback_for`); `GET` on the authorization
endpoint answers the same redirect (302). A refresh token is `fakerefresh.<random>` and
is accepted in any process until revoked; an access token is valid only in the process
that issued it (each process refreshes on its own, as with Google).

SCRIPTED FAILURES (`fail`): per operation (`token`, `refresh`, `free_busy`, `insert`,
`get`, `delete`, `list`, `patch`, `revoke`), the next `times` calls answer
`invalid_grant`,
`conflict` (409), `rate_limit` (429), `rate_limit_403`, `server_error` (500),
`unauthorized` (401), `timeout` (raised before anything happens), `timeout_after` (an
insert, a delete or a patch that did its work, then timed out) or
`calendar_errors` (free/busy answers 200 with `calendars.primary.errors` and no busy
times, as Google does when it could not read the calendar). Revoking a refresh token
ends the access tokens issued with it; revoking a token it does not know, or no longer,
answers 400 `invalid_token`. With `redirect_uri` set, an exchange naming another one is
refused (`redirect_uri_mismatch`), as Google refuses an unregistered one. Grants:
`full`, `partial` (no `calendar.events.owned`), `partial_freebusy` (no
`calendar.events.freebusy`), `norefresh`. `before`, when set, is awaited at the start of
each operation with its name (a test looks at the world while a call is in flight, or
slows one down).

EVENT VERSIONS (T331): an event answers `etag` (a counter in quotes), `created` and
`updated` (UTC, milliseconds, `Z`), `recurrence` when it has one, and `date` instead of
`dateTime` when it is an all-day event. `FakeEvent.edit(...)` is the owner changing it:
a new etag, `updated` moves on. A delete must carry `If-Match` (without it: 400 and a
`problems` entry `if_match`); an etag that is not the event's current one answers 412
(`conditionNotMet`) and deletes nothing. `insert_gap` is how long after `created` a
fresh insert's `updated` reads (zero: real Google's gap has not been observed).

THE LIST (T354): `events.list` answers the events that overlap `timeMin` to `timeMax`,
cancelled ones only with `showDeleted=true`, `page_size` at a time when it is set (else
`maxResults`), with a `nextPageToken` while there are more. With `singleEvents=true` a
series is expanded into instances at the same wall-clock time in its zone (an
`RRULE:FREQ=DAILY` or `WEEKLY`, with or without `COUNT`: no other rule), each with
`recurringEventId` and `originalStartTime`; free/busy expands it the same way and
leaves out an event marked free (`transparent`).

THE MOVE (T354): `events.patch` takes new times and nothing else, with `If-Match` as a
delete does; the event gets a new version and is a timed one from then on. An all-day
event whose `date` the patch does not clear (`null`) is a 400: a patch is merged, and an
event with both a date and a time is refused.
"""

import json
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

import httpx
import jwt

from aibos_api.modules.integrations.calendar_port import valid_event_id
from aibos_api.modules.integrations.google_oauth import (
    AUTHORIZATION_ENDPOINT,
    REVOKE_ENDPOINT,
    SCOPE_EVENTS_OWNED,
    SCOPE_FREEBUSY,
    TOKEN_ENDPOINT,
    code_challenge,
)
from aibos_api.modules.integrations.zones import UnknownZone, business_zone

__all__ = ["FAKE_CODE_PREFIX", "FakeGoogle", "callback_for"]

FAKE_CODE_PREFIX = "fakecode."
_REFRESH_PREFIX = "fakerefresh."
_ACCESS_PREFIX = "fakeaccess."
_CALENDAR = "https://www.googleapis.com/calendar/v3"
_EVENTS = f"{_CALENDAR}/calendars/primary/events"
GRANTS = ("full", "partial", "partial_freebusy", "norefresh")
ACCESS_SECONDS = 3600

# The only recurrence the fake expands; without a COUNT it goes on past any window.
_RRULE = re.compile(r"RRULE:FREQ=(DAILY|WEEKLY)(?:;COUNT=(\d+))?")
_ENDLESS = 400
_PERIOD = {"DAILY": timedelta(days=1), "WEEKLY": timedelta(weeks=1)}

Hook = Callable[[str], Awaitable[None]]


@dataclass
class _Failure:
    kind: str
    times: int


@dataclass
class FakeEvent:
    event_id: str
    start: datetime
    end: datetime
    summary: str
    time_zone: str
    description: str = ""
    # Deleted (T331): Google keeps the event as `status: cancelled`; a get still
    # answers it, a delete says 410, and it no longer takes its time.
    cancelled: bool = False
    # What Google's resource carries besides the times (T331): when the event was made
    # and last changed, its version (`etag`, a counter here), a recurrence, and whether
    # it is an all-day event (dates, no times). `edit` is the owner changing it.
    created: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated: datetime | None = None
    version: int = 1
    recurrence: tuple[str, ...] = ()
    all_day: bool = False
    # Marked free (T354), and for an instance the series it was expanded from.
    transparent: bool = False
    series_id: str | None = None
    # An invitation: the owner's own answer. Another guest, who declined, comes with it.
    own_response: str | None = None

    def __post_init__(self) -> None:
        if self.updated is None:
            self.updated = self.created

    def edit(self, *, after: timedelta = timedelta(hours=1), **changes: Any) -> None:
        """The owner changes the event in Google: any field, a new version, and
        `updated` reads `after` past its creation (a recurrence or an all-day flag
        included)."""
        for name, value in changes.items():
            if not hasattr(self, name):
                raise AttributeError(name)
            setattr(self, name, value)
        self.version += 1
        self.updated = self.created + after

    @property
    def etag(self) -> str:
        return f'"{self.version}"'


@dataclass
class FakeGoogle:
    """One fake Google. `email` is the connected account's address in the ID token."""

    email: str = "salon.test@example.com"
    busy: list[tuple[datetime, datetime]] = field(default_factory=list)
    events: dict[str, FakeEvent] = field(default_factory=dict)
    # Every call, by operation name, in order (no bodies, no tokens).
    calls: list[str] = field(default_factory=list)
    # What it refused as malformed (a 400), by reason.
    problems: list[str] = field(default_factory=list)
    # Every insert's query and body as received (no token), for a test to read.
    inserts: list[dict[str, Any]] = field(default_factory=list)
    # Every delete's query, event id and `If-Match` as received (no token).
    deletes: list[dict[str, Any]] = field(default_factory=list)
    # Every patch's event id and `If-Match` as received (T354).
    patches: list[dict[str, Any]] = field(default_factory=list)
    # How long after `created` a fresh insert's `updated` reads (real Google's gap on an
    # insert has not been observed, T331): zero until a test says otherwise.
    insert_gap: timedelta = timedelta(0)
    # Every list's query as received (no token), and the most events one page holds
    # when a test wants fewer than `maxResults` (T354).
    lists: list[dict[str, str]] = field(default_factory=list)
    page_size: int | None = None
    revoked: set[str] = field(default_factory=set, repr=False)
    # The registered redirect URI; None accepts any non-empty one.
    redirect_uri: str | None = None
    before: Hook | None = None
    _access: set[str] = field(default_factory=set, repr=False)
    # The access tokens issued with each refresh token (revoked with it).
    _issued: dict[str, set[str]] = field(default_factory=dict, repr=False)
    _used_codes: set[str] = field(default_factory=set, repr=False)
    _failures: dict[str, list[_Failure]] = field(default_factory=dict)

    # --- scripting ---

    def fail(self, operation: str, kind: str, *, times: int = 1) -> None:
        self._failures.setdefault(operation, []).append(_Failure(kind, times))

    def revoke(self, token: str) -> bool:
        """What Google's revoke does (the owner removing the app at Google does the
        same): a refresh token stops working with every access token issued with it;
        an access token stops working. False for a token it does not know, or no
        longer."""
        if token.startswith(_REFRESH_PREFIX) and token not in self.revoked:
            self.revoked.add(token)
            self._access -= self._issued.pop(token, set())
            return True
        if token in self._access:
            self._access.discard(token)
            return True
        return False

    def add_busy(self, start: datetime, end: datetime) -> None:
        self.busy.append((start, end))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    def authorize(self, authorization_url: str, *, grant: str = "full") -> str:
        """Google's consent page: the callback address the browser is sent back to.
        `grant` may also be `denied` (the owner pressed cancel)."""
        query = _query(authorization_url)
        problem = _authorization_problem(authorization_url, query)
        if problem is not None:
            self.problems.append(problem)
            raise AssertionError(problem)
        return callback_for(authorization_url, grant=grant)

    # --- the transport ---

    async def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?", 1)[0]
        if request.method == "GET" and url == AUTHORIZATION_ENDPOINT:
            return httpx.Response(
                302, headers={"location": callback_for(str(request.url))}
            )
        if request.method == "POST" and url == TOKEN_ENDPOINT:
            form = _form(request)
            operation = (
                "refresh" if form.get("grant_type") == "refresh_token" else "token"
            )
            failure = await self._begin(operation)
            if failure is not None:
                return failure
            if operation == "refresh":
                return self._refresh(form)
            return self._exchange(form)
        if request.method == "POST" and url == REVOKE_ENDPOINT:
            failure = await self._begin("revoke")
            if failure is not None:
                return failure
            token = _form(request).get("token", "")
            if not token:
                return _error(400, "invalid_request")
            if not self.revoke(token):
                return _error(400, "invalid_token")
            return httpx.Response(200, json={})
        if request.method == "POST" and url == f"{_CALENDAR}/freeBusy":
            return await self._calendar("free_busy", request, self._free_busy)
        if request.method == "POST" and url == _EVENTS:
            return await self._calendar("insert", request, self._insert)
        if request.method == "GET" and url == _EVENTS:
            return await self._calendar("list", request, self._list)
        if request.method == "GET" and url.startswith(_EVENTS + "/"):
            return await self._calendar("get", request, self._get)
        if request.method == "DELETE" and url.startswith(_EVENTS + "/"):
            return await self._calendar("delete", request, self._delete)
        if request.method == "PATCH" and url.startswith(_EVENTS + "/"):
            return await self._calendar("patch", request, self._patch)
        return httpx.Response(404, json={"error": {"code": 404}})

    async def _begin(self, operation: str) -> httpx.Response | None:
        self.calls.append(operation)
        if self.before is not None:
            await self.before(operation)
        queue = self._failures.get(operation)
        if not queue:
            return None
        failure = queue[0]
        failure.times -= 1
        if failure.times <= 0:
            queue.pop(0)
        kind = failure.kind
        if kind == "timeout":
            raise httpx.ReadTimeout("fake timeout")
        if kind == "timeout_after":
            return _TIMEOUT_AFTER
        if kind == "calendar_errors":
            return _CALENDAR_ERRORS
        return _scripted(kind)

    async def _calendar(
        self,
        operation: str,
        request: httpx.Request,
        answer: Callable[[httpx.Request], httpx.Response],
    ) -> httpx.Response:
        failure = await self._begin(operation)
        after = failure is _TIMEOUT_AFTER
        errors = failure is _CALENDAR_ERRORS
        if failure is not None and not after and not errors:
            return failure
        bearer = request.headers.get("authorization", "")
        if not bearer.startswith("Bearer ") or bearer[7:] not in self._access:
            return _calendar_error(401, "authError")
        response = answer(request)
        if errors and response.status_code == 200:
            body = json.loads(response.content)
            body["calendars"]["primary"] = {
                "busy": [],
                "errors": [{"domain": "global", "reason": "backendError"}],
            }
            return httpx.Response(200, json=body)
        if after:
            raise httpx.ReadTimeout("fake timeout after the effect")
        return response

    # --- OAuth ---

    def _exchange(self, form: dict[str, str]) -> httpx.Response:
        code = form.get("code", "")
        if not form.get("client_id") or not form.get("client_secret"):
            return _error(401, "invalid_client")
        if not form.get("redirect_uri") or (
            self.redirect_uri is not None and form["redirect_uri"] != self.redirect_uri
        ):
            return _error(400, "redirect_uri_mismatch")
        challenge, grant = _parse_code(code)
        verifier = form.get("code_verifier", "")
        if challenge is None or code in self._used_codes or not verifier:
            return _error(400, "invalid_grant")
        if code_challenge(verifier) != challenge:
            return _error(400, "invalid_grant")
        self._used_codes.add(code)
        scopes = ["openid", "https://www.googleapis.com/auth/userinfo.email"]
        if grant != "partial_freebusy":
            scopes.append(SCOPE_FREEBUSY)
        if grant != "partial":
            scopes.append(SCOPE_EVENTS_OWNED)
        refresh = (
            None
            if grant == "norefresh"
            else _REFRESH_PREFIX + secrets.token_urlsafe(24)
        )
        body: dict[str, Any] = {
            **self._new_access(refresh),
            "scope": " ".join(scopes),
            "id_token": jwt.encode(
                {"sub": "1234567890", "email": self.email, "email_verified": True},
                "fake-google-signing-key-not-secret-0123456789",
                algorithm="HS256",
            ),
        }
        if refresh is not None:
            body["refresh_token"] = refresh
        return httpx.Response(200, json=body)

    def _refresh(self, form: dict[str, str]) -> httpx.Response:
        token = form.get("refresh_token", "")
        if not form.get("client_id") or not form.get("client_secret"):
            return _error(401, "invalid_client")
        if not token.startswith(_REFRESH_PREFIX) or token in self.revoked:
            return _error(400, "invalid_grant")
        return httpx.Response(
            200,
            json={
                **self._new_access(token),
                "scope": f"{SCOPE_FREEBUSY} {SCOPE_EVENTS_OWNED}",
            },
        )

    def _new_access(self, refresh: str | None) -> dict[str, Any]:
        token = _ACCESS_PREFIX + secrets.token_urlsafe(24)
        self._access.add(token)
        if refresh is not None:
            self._issued.setdefault(refresh, set()).add(token)
        return {
            "access_token": token,
            "expires_in": ACCESS_SECONDS,
            "token_type": "Bearer",
        }

    # --- Calendar ---

    def _free_busy(self, request: httpx.Request) -> httpx.Response:
        body = _body(request)
        zone = self._zone(body.get("timeZone"))
        start = self._moment(body.get("timeMin"), zone, "timeMin")
        end = self._moment(body.get("timeMax"), zone, "timeMax")
        if zone is None or start is None or end is None or not start < end:
            return _calendar_error(400, "badRequest")
        if body.get("items") != [{"id": "primary"}]:
            self.problems.append("items")
            return _calendar_error(400, "badRequest")
        taken = [
            *self.busy,
            *(
                (instance.start, instance.end)
                for event in self.events.values()
                if not event.cancelled and not event.transparent
                for instance in _instances(event)
            ),
        ]
        busy = sorted((s, e) for s, e in taken if s < end.astimezone(UTC) and e > start)
        return httpx.Response(
            200,
            json={
                "kind": "calendar#freeBusy",
                "timeMin": body["timeMin"],
                "timeMax": body["timeMax"],
                "calendars": {
                    "primary": {
                        "busy": [
                            {
                                "start": _rfc3339(s, zone),
                                "end": _rfc3339(e, zone),
                            }
                            for s, e in busy
                        ]
                    }
                },
            },
        )

    def _insert(self, request: httpx.Request) -> httpx.Response:
        body = _body(request)
        query = dict(request.url.params)
        self.inserts.append({"query": query, "body": body})
        if query.get("sendUpdates") != "none":
            self.problems.append("sendUpdates")
            return _calendar_error(400, "badRequest")
        if "attendees" in body:
            self.problems.append("attendees")
            return _calendar_error(400, "badRequest")
        event_id = body.get("id")
        if not isinstance(event_id, str) or not valid_event_id(event_id):
            self.problems.append("id")
            return _calendar_error(400, "invalid")
        times = self._times(body)
        if isinstance(times, httpx.Response):
            return times
        start, end, zone_name = times
        if event_id in self.events:
            return _calendar_error(409, "duplicate")
        summary = body.get("summary")
        description = body.get("description")
        event = FakeEvent(
            event_id,
            start.astimezone(UTC),
            end.astimezone(UTC),
            summary if isinstance(summary, str) else "",
            zone_name,
            description if isinstance(description, str) else "",
        )
        event.updated = event.created + self.insert_gap
        self.events[event_id] = event
        return httpx.Response(200, json=_event_json(event))

    def _get(self, request: httpx.Request) -> httpx.Response:
        event_id = str(request.url.path).rsplit("/", 1)[-1]
        event = self.events.get(event_id)
        if event is None:
            return _calendar_error(404, "notFound")
        return httpx.Response(200, json=_event_json(event))

    def _list(self, request: httpx.Request) -> httpx.Response:
        query = dict(request.url.params)
        self.lists.append(query)
        zone = self._zone(query.get("timeZone"))
        start = self._moment(query.get("timeMin"), zone, "timeMin")
        end = self._moment(query.get("timeMax"), zone, "timeMax")
        if start is None or end is None or not start < end:
            return _calendar_error(400, "badRequest")
        single = query.get("singleEvents") == "true"
        deleted = query.get("showDeleted") == "true"
        found = [
            instance
            for event in self.events.values()
            if deleted or not event.cancelled
            for instance in (_instances(event) if single else [event])
            if instance.start < end and instance.end > start
        ]
        size = int(query.get("maxResults", "250"))
        if self.page_size is not None:
            size = min(size, self.page_size)
        first = int(query.get("pageToken", "0"))
        body: dict[str, Any] = {
            "kind": "calendar#events",
            "items": [_event_json(event) for event in found[first : first + size]],
        }
        if first + size < len(found):
            body["nextPageToken"] = str(first + size)
        return httpx.Response(200, json=body)

    def _delete(self, request: httpx.Request) -> httpx.Response:
        event_id = str(request.url.path).rsplit("/", 1)[-1]
        query = dict(request.url.params)
        match = request.headers.get("if-match")
        self.deletes.append({"query": query, "id": event_id, "if_match": match})
        if query.get("sendUpdates") != "none":
            self.problems.append("sendUpdates")
            return _calendar_error(400, "badRequest")
        if request.content:
            self.problems.append("delete_body")
            return _calendar_error(400, "badRequest")
        if not match:  # the reconciler always names the version it read
            self.problems.append("if_match")
            return _calendar_error(400, "badRequest")
        if not valid_event_id(event_id):
            self.problems.append("id")
            return _calendar_error(400, "invalid")
        event = self.events.get(event_id)
        if event is None:
            return _calendar_error(404, "notFound")
        if event.cancelled:
            return _calendar_error(410, "deleted")
        if match != event.etag:  # "Conditional modification": changed since it was read
            return _calendar_error(412, "conditionNotMet")
        event.cancelled = True
        return httpx.Response(204)

    def _patch(self, request: httpx.Request) -> httpx.Response:
        event_id = str(request.url.path).rsplit("/", 1)[-1]
        match = request.headers.get("if-match")
        self.patches.append({"id": event_id, "if_match": match})
        body = _body(request)
        if dict(request.url.params).get("sendUpdates") != "none":
            self.problems.append("sendUpdates")
            return _calendar_error(400, "badRequest")
        if not match or body.keys() != {"start", "end"}:
            self.problems.append("patch")
            return _calendar_error(400, "badRequest")
        times = self._times(body)
        if isinstance(times, httpx.Response):
            return times
        event = self.events.get(event_id)
        if event is None or event.cancelled:
            return _calendar_error(404, "notFound")
        if match != event.etag:
            return _calendar_error(412, "conditionNotMet")
        if event.all_day and any(
            body[edge].get("date", "") is not None for edge in ("start", "end")
        ):  # the patch is merged: the event would have a date and a time
            self.problems.append("date")
            return _calendar_error(400, "invalid")
        event.edit(
            start=times[0].astimezone(UTC), end=times[1].astimezone(UTC), all_day=False
        )
        return httpx.Response(200, json=_event_json(event))

    def _times(
        self, body: dict[str, Any]
    ) -> tuple[datetime, datetime, str] | httpx.Response:
        """The `start` and `end` a write names, with the zone's name, or the 400."""
        times = []
        for edge in ("start", "end"):
            part = body.get(edge)
            if not isinstance(part, dict):
                self.problems.append(edge)
                return _calendar_error(400, "required")
            zone = self._zone(part.get("timeZone"))
            moment = self._moment(part.get("dateTime"), zone, edge)
            if zone is None or moment is None:
                return _calendar_error(400, "invalid")
            times.append((moment, part["timeZone"]))
        (start, zone_name), (end, _) = times
        if not start < end:
            self.problems.append("range")
            return _calendar_error(400, "timeRangeEmpty")
        return start, end, zone_name

    def _zone(self, name: object) -> ZoneInfo | None:
        if not isinstance(name, str):
            self.problems.append("timeZone")
            return None
        try:
            return business_zone(name)
        except UnknownZone:
            self.problems.append("timeZone")
            return None

    def _moment(
        self, value: object, zone: ZoneInfo | None, name: str
    ) -> datetime | None:
        """An RFC3339 time with an explicit offset, and that offset is the one `zone`
        has at that instant (a clock change the adapter got wrong is refused)."""
        if not isinstance(value, str) or zone is None:
            self.problems.append(name)
            return None
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            self.problems.append(name)
            return None
        offset = moment.utcoffset()
        if offset is None or "T" not in value or value.endswith("Z"):
            self.problems.append(f"{name}_offset")
            return None
        if offset != moment.astimezone(zone).utcoffset():
            self.problems.append(f"{name}_offset")
            return None
        return moment


_TIMEOUT_AFTER = httpx.Response(599)
_CALENDAR_ERRORS = httpx.Response(598)


def callback_for(authorization_url: str, *, grant: str = "full") -> str:
    """Where Google's page sends the browser back: the redirect URI with a code issued
    for the address's `code_challenge` (or `error=access_denied` for `denied`) and its
    `state`. What the e2e test does itself, in TypeScript, from the same address."""
    query = _query(authorization_url)
    state = query.get("state", "")
    redirect = query.get("redirect_uri", "")
    if grant == "denied":
        answer = {"error": "access_denied", "state": state}
    else:
        if grant not in GRANTS:
            raise ValueError(f"grant is one of {', '.join(GRANTS)} or denied")
        code = FAKE_CODE_PREFIX + query.get("code_challenge", "")
        if grant != "full":
            code += f".{grant}"
        answer = {"code": code, "state": state}
    return f"{redirect}?{urlencode(answer)}"


def _authorization_problem(url: str, query: dict[str, str]) -> str | None:
    if not url.startswith(AUTHORIZATION_ENDPOINT + "?"):
        return "authorization_endpoint"
    scopes = set(query.get("scope", "").split())
    wanted = {
        "response_type": query.get("response_type") == "code",
        "client_id": bool(query.get("client_id")),
        "redirect_uri": bool(query.get("redirect_uri")),
        "scope": {SCOPE_FREEBUSY, SCOPE_EVENTS_OWNED, "openid", "email"} <= scopes,
        "access_type": query.get("access_type") == "offline",
        "prompt": query.get("prompt") == "consent",
        "state": len(query.get("state", "")) >= 32,
        "code_challenge": len(query.get("code_challenge", "")) == 43,
        "code_challenge_method": query.get("code_challenge_method") == "S256",
        "include_granted_scopes": "include_granted_scopes" not in query,
    }
    return next((name for name, ok in wanted.items() if not ok), None)


def _parse_code(code: str) -> tuple[str | None, str]:
    if not code.startswith(FAKE_CODE_PREFIX):
        return None, ""
    challenge, _, grant = code[len(FAKE_CODE_PREFIX) :].partition(".")
    grant = grant or "full"
    if len(challenge) != 43 or grant not in GRANTS:
        return None, ""
    return challenge, grant


def _query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def _form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


def _body(request: httpx.Request) -> dict[str, Any]:
    try:
        body = json.loads(request.content or b"{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _rfc3339(moment: datetime, zone: ZoneInfo) -> str:
    return moment.astimezone(zone).isoformat(timespec="seconds")


def _instances(event: FakeEvent) -> list[FakeEvent]:
    """A series' events, each at the first one's wall-clock time in its zone (so a
    clock change moves the instant, never the hour), or the event itself."""
    if not event.recurrence:
        return [event]
    rule = _RRULE.fullmatch(event.recurrence[0])
    if rule is None:
        raise AssertionError("the fake does not expand this recurrence rule")
    zone = business_zone(event.time_zone)
    start, end = event.start.astimezone(zone), event.end.astimezone(zone)
    period = _PERIOD[rule[1]]
    found = []
    for n in range(int(rule[2] or _ENDLESS)):
        # Aware arithmetic inside one zone is wall-clock arithmetic.
        begins = (start + period * n).astimezone(UTC)
        found.append(
            replace(
                event,
                event_id=f"{event.event_id}_{begins:%Y%m%dT%H%M%SZ}",
                start=begins,
                end=(end + period * n).astimezone(UTC),
                recurrence=(),
                series_id=event.event_id,
            )
        )
    return found


def _event_json(event: FakeEvent) -> dict[str, Any]:
    if event.cancelled:  # what Google returns for a deleted event: no times, no text
        return {"kind": "calendar#event", "id": event.event_id, "status": "cancelled"}
    zone = business_zone(event.time_zone)
    shown: dict[str, Any] = (
        {"description": event.description} if event.description else {}
    )
    if event.all_day:  # dates and no times, as Google answers an all-day event
        start: dict[str, Any] = {
            "date": event.start.astimezone(zone).date().isoformat()
        }
        end: dict[str, Any] = {"date": event.end.astimezone(zone).date().isoformat()}
    else:
        start = {"dateTime": _rfc3339(event.start, zone), "timeZone": event.time_zone}
        end = {"dateTime": _rfc3339(event.end, zone), "timeZone": event.time_zone}
    assert event.updated is not None
    return {
        **shown,
        "kind": "calendar#event",
        "etag": event.etag,
        "id": event.event_id,
        "status": "confirmed",
        "created": _stamp(event.created),
        "updated": _stamp(event.updated),
        "summary": event.summary,
        "start": start,
        "end": end,
        **({"recurrence": list(event.recurrence)} if event.recurrence else {}),
        **({"transparency": "transparent"} if event.transparent else {}),
        **(
            {
                "attendees": [
                    {"email": "guest@example.com", "responseStatus": "declined"},
                    {
                        "email": "owner@example.com",
                        "self": True,
                        "responseStatus": event.own_response,
                    },
                ]
            }
            if event.own_response
            else {}
        ),
        **(
            {"recurringEventId": event.series_id, "originalStartTime": start}
            if event.series_id
            else {}
        ),
    }


def _stamp(moment: datetime) -> str:
    """Google's form of `created` and `updated`: UTC with milliseconds and a Z."""
    return (
        moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def _error(status: int, error: str) -> httpx.Response:
    return httpx.Response(
        status, json={"error": error, "error_description": "fake description"}
    )


def _calendar_error(status: int, reason: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "error": {
                "code": status,
                "message": "fake message",
                "errors": [{"reason": reason, "message": "fake message"}],
            }
        },
    )


def _scripted(kind: str) -> httpx.Response:
    if kind == "invalid_grant":
        return _error(400, "invalid_grant")
    if kind == "conflict":
        return _calendar_error(409, "duplicate")
    if kind == "rate_limit":
        return _calendar_error(429, "rateLimitExceeded")
    if kind == "rate_limit_403":
        return _calendar_error(403, "rateLimitExceeded")
    if kind == "unauthorized":
        return _calendar_error(401, "authError")
    if kind == "server_error":
        return _calendar_error(500, "backendError")
    raise ValueError(f"unknown scripted failure: {kind}")
