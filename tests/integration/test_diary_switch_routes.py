"""The switch between Google and our diary over HTTP (T354 step 4, ADR-046), on a
throwaway database and the fake Google. What a switch does is `test_diary_switch.py` and
`test_diary_switch_back.py`; here: the answers the page tells apart, every refusal's
code, who may, the bounds, the audit events, and that no customer's name, phone or event
title is in an error, a log line or an audit event (criteria 2, 3, 10 to 13; where our
diary is not allowed is `test_diary.py`'s)."""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, TransactionDeadlineExceeded
from aibos_api.modules.diary import switch as switch_module
from aibos_api.modules.diary import switch_back
from aibos_api.modules.diary.switch import SwitchReason, SwitchRefused
from fastapi import FastAPI

from tests.integration.test_booking_tools import NAME, PHONE
from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    bearer,
    seed,
    throwaway,
)
from tests.integration.test_diary import code
from tests.integration.test_diary_switch import TITLE
from tests.integration.test_diary_switch_back import WEDNESDAY, Back, connected, salon
from tests.integration.test_google_booking import (
    engine,
    google_built,
    sessions,
    throwaway_db,
)
from tests.support.booking_world import TUESDAY, at

__all__ = [
    "connected",
    "engine",
    "google_built",
    "salon",
    "sessions",
    "throwaway",
    "throwaway_db",
]

pytestmark = pytest.mark.anyio

Json = dict[str, Any]
ZERO = "0" * 64


class Page:
    """The owner's page: the salon's routes, with the salon's own fake Google."""

    def __init__(
        self, salon: Back, app: FastAPI, http: httpx.AsyncClient, users: AuthUsers
    ) -> None:
        self.salon, self.app, self.http = salon, app, http
        self.owner, self.second = users

    async def call(
        self,
        method: str,
        path: str,
        body: Json | None = None,
        *,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
    ) -> httpx.Response:
        return await self.http.request(
            method,
            f"/v1/businesses/{business or self.salon.business}/diary{path}",
            json=body,
            headers=bearer(user or self.owner),
        )

    async def ok(self, method: str, path: str, body: Json | None = None) -> Json:
        answer = await self.call(method, path, body)
        assert answer.status_code == 200, answer.text
        found: Json = answer.json()
        return found

    def every(self) -> list[tuple[str, str, Json | None]]:
        press = {"seen_at": self.salon.now.isoformat(), "fingerprint": ZERO}
        return [
            ("GET", "/switch", None),
            ("POST", "/switch", press),
            ("GET", "/switch/back", None),
            ("POST", "/switch/back/start", None),
            ("POST", "/switch/back/copy", {}),
            ("POST", "/switch/back/finish", {}),
            ("POST", "/switch/back/stay", None),
            ("POST", "/switch/back/leave", {"confirmed": True}),
        ]

    def audits(self) -> list[tuple[str, Json]]:
        rows = self.salon.target.sql(
            "select action || ' ' || payload::text from public.audit_events "
            "where action in ('diary_mode.changed', 'diary_copy.started', "
            "'diary_copy.stopped') order by created_at, id"
        )
        return [(r.split(" ", 1)[0], json.loads(r.split(" ", 1)[1])) for r in rows]


@pytest.fixture
async def page(
    connected: Back, sessions: SessionFactory, auth_users: AuthUsers
) -> AsyncIterator[Page]:
    app = create_app(connected.settings, clock=lambda: connected.now)
    app.state.session_factory = sessions
    app.state.google = connected.google.google
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        yield Page(connected, app, http, auth_users)


def pressed(seen: Json, **choices: Any) -> Json:
    return {"seen_at": seen["seen_at"], "fingerprint": seen["fingerprint"], **choices}


def named(answer: httpx.Response) -> list[list[str]]:
    return [detail["loc"] for detail in answer.json()["error"]["details"]]


def others(salon: Back) -> list[str]:
    """Every row of every table a switch has no business in: the chats, the channel,
    the jobs. The Google connection keeps its own state."""
    tables = salon.target.sql(
        "select format('%I.%I', schemaname, tablename) from pg_tables where "
        "(schemaname = 'public' or tablename like 'procrastinate%') "
        "and tablename not like 'diary%' and tablename not like 'integration%' "
        "and tablename <> 'audit_events' order by 1"
    )
    assert "public.conversations" in tables and len(tables) > 20
    return [
        f"{table} {row}"
        for table in tables
        for row in salon.target.sql(f"select md5(t::text) from {table} t order by 1")
    ]


async def test_to_our_diary_and_back_to_google(
    page: Page, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    salon, errors = page.salon, []
    first, _ = await salon.booked(9)
    second, _ = await salon.booked(10)
    salon.fake.events[(await salon.booked(11))[1]].edit(
        start=at(TUESDAY, 10), end=at(TUESDAY, 11)
    )
    salon.writes("lunch", at(TUESDAY, 13))
    assert (await page.ok("GET", "/settings"))["paused_at"] is None

    async def refused(body: Json) -> tuple[int, str, list[str]]:
        answer = await page.call("POST", "/switch", body)
        errors.append(answer.text)
        return code(answer)

    # Criterion 2: no person, and two at one hour for one person, each by its id.
    seen = await page.ok("GET", "/switch")
    ids = [a["id"] for a in seen["appointments"]]
    assert ids[0] == str(first) and len(ids) == 3
    assert seen["events"][0]["title"] == TITLE
    some = [{"id": ids[0], "staff_id": str(salon.noa)}]
    everyone = [{"id": one, "staff_id": str(salon.noa)} for one in ids]
    assert await refused(pressed(seen, appointments=some)) == (
        409,
        "diary_switch_refused",
        ["person_missing", "person_missing"],
    )
    assert {loc for *_, loc in named_of(errors[-1])} == set(ids[1:])
    assert (await refused(pressed(seen, appointments=everyone)))[2] == [
        "same_hour",
        "same_hour",
    ]
    assert named_of(errors[-1]) == [
        ["body", "appointments", one] for one in sorted(ids[1:], key=ids.index)
    ]
    assert str(second) in ids[1:]
    assert salon.mode() == "google" and page.audits() == []

    # A person of another business is no more than one who does not exist.
    (other,) = seed(salon.target, Seed(page.second.id, "B"))
    salon.target.sql(
        "insert into public.diary_staff (business_id, id, name) values "
        f"('{other}', '{other}', 'B')"
    )
    for nobody in (other, uuid.uuid4()):
        theirs = [{**one, "staff_id": str(nobody)} for one in everyone]
        assert (await refused(pressed(seen, appointments=theirs)))[2] == [
            "person_not_active"
        ] * 3
    untouched = others(salon)

    # Criterion 3: something changed, which is not a success and not an error.
    everyone[2]["staff_id"] = str(salon.dana)
    salon.fake.events["lunch"].edit(summary=f"{TITLE} 2")
    changed = await page.ok(
        "POST", "/switch", pressed(seen, appointments=everyone, events=[])
    )
    assert set(changed) == {"outcome", "seen"} and changed["outcome"] == "changed"
    assert changed["seen"]["fingerprint"] != seen["fingerprint"]
    assert salon.mode() == "google" and salon.appointments() == []

    press = pressed(
        changed["seen"],
        appointments=everyone,
        events=[{"key": "lunch", "block": "person", "staff_id": str(salon.noa)}],
    )
    done = await page.ok("POST", "/switch", press)
    assert set(done) == {"outcome", "settings"} and done["outcome"] == "switched"
    assert done["settings"]["mode"] == "own" and len(salon.appointments()) == 3
    assert await page.ok("POST", "/switch", press) == done  # again
    answer = await page.call("GET", "/switch")
    assert code(answer) == (409, "diary_switch_refused", ["already_ours"])

    # Back: one more at the desk, the pause, a copy, and only then Google.
    made = await salon.desk(9, salon.noa, day=WEDNESDAY)
    view = await page.ok("GET", "/switch/back")
    assert (view["paused_at"], view["total"], view["to_add"]) == (None, 4, 1)
    view = await page.ok("POST", "/switch/back/start")
    settings = await page.ok("GET", "/settings")
    assert settings["paused_at"] == view["paused_at"] is not None
    await page.ok("POST", "/switch/back/start")  # again: one pause
    off = {"starts_at": str(at(WEDNESDAY, 9)), "ends_at": str(at(WEDNESDAY, 10))}
    for path in (f"/appointments/{made}/cancel", "/time-off"):
        answer = await page.call("POST", path, off if path == "/time-off" else None)
        assert code(answer) == (409, "diary_paused", []), path
    left = await page.ok("POST", "/switch/back/finish", {})
    assert set(left) == {"outcome", "view"} and left["outcome"] == "incomplete"
    assert left["view"]["to_add"] == 1 and salon.mode() == "own"
    step = await page.ok("POST", "/switch/back/copy", {})
    assert (step["after"], step["total"], step["copied"]) == (None, 4, 4)
    done = await page.ok("POST", "/switch/back/finish", {})
    assert (done["outcome"], done["settings"]["mode"]) == ("switched", "google")
    assert done["settings"]["paused_at"] is None
    assert await page.ok("POST", "/switch/back/finish", {}) == done  # again

    # Counts only; no customer and no title; nothing of a chat, no message, no job.
    assert page.audits() == [
        (
            "diary_mode.changed",
            {
                "mode": "own",
                "google_read": True,
                "appointments": 3,
                "already_here": 0,
                "removed": 0,
                "come_back": 0,
                "blocks": 1,
                "blocks_kept": 0,
            },
        ),
        ("diary_copy.started", {"appointments": 4}),
        (
            "diary_mode.changed",
            {
                "mode": "google",
                "copied": True,
                "appointments": 4,
                "removed": 0,
                "kept": 0,
            },
        ),
    ]
    audit = " ".join(salon.state()["audit_events"])
    for text in (NAME, PHONE, TITLE):
        assert all(text not in said for said in (audit, caplog.text, *errors))
    assert others(salon) == untouched


def named_of(error: str) -> list[list[str]]:
    return [detail["loc"] for detail in json.loads(error)["error"]["details"]]


async def test_staying_and_leaving_without_google(page: Page) -> None:
    salon = page.salon
    await salon.move()
    made = await salon.desk(9, salon.noa)
    await salon.desk(10, salon.noa)
    answer = await page.call("POST", "/switch/back/copy", {})
    assert code(answer) == (409, "diary_switch_refused", ["not_paused"])
    await page.ok("POST", "/switch/back/start")
    salon.fake.fail("insert", "server_error", times=5)
    step = await page.ok("POST", "/switch/back/copy", {})
    assert [one["appointment_id"] for one in step["failed"]] == [str(made)]
    (copy,) = salon.standing()
    salon.fake.events[copy].edit(summary="שינוי של הבעלים")
    stayed = await page.ok("POST", "/switch/back/stay")
    assert [len(stayed[k]) for k in ("left", "edited", "unknown")] == [0, 1, 1]
    await page.ok("POST", "/switch/back/stay")  # again: no second pause was ended
    assert (await page.ok("GET", "/settings"))["paused_at"] is None

    for body in ({}, {"confirmed": False}):
        answer = await page.call("POST", "/switch/back/leave", body)
        assert code(answer) == (409, "diary_switch_refused", ["not_confirmed"])
    answer = await page.call("POST", "/switch/back/leave", {"confirmed": True})
    assert code(answer) == (409, "diary_switch_refused", ["google_connected"])
    assert not (await page.ok("GET", "/switch/back"))["can_leave"]
    salon.target.sql("update public.integrations set status = 'needs_reconnect'")
    assert (await page.ok("GET", "/switch/back"))["can_leave"]
    left = await page.ok("POST", "/switch/back/leave", {"confirmed": True})
    assert left["mode"] == "google"
    answer = await page.call("GET", "/switch/back")
    assert code(answer) == (409, "diary_switch_refused", ["already_google"])
    assert page.audits()[1:] == [
        ("diary_copy.started", {"appointments": 2}),
        ("diary_copy.stopped", {"copies": 2}),
        ("diary_mode.changed", {"mode": "google", "copied": False}),
    ]


async def test_an_appointment_that_is_not_on_the_list_is_named_as_the_diary_s(
    page: Page,
) -> None:
    """Two at one hour: one of Google's list and one that was here all the time."""
    salon = page.salon
    await salon.move()
    here = await salon.desk(9, salon.noa)
    await salon.back()
    there, _ = await salon.booked(9)
    seen = await page.ok("GET", "/switch")
    choice = {"id": str(there), "staff_id": str(salon.noa)}
    answer = await page.call("POST", "/switch", pressed(seen, appointments=[choice]))
    assert code(answer)[2] == ["same_hour", "same_hour"]
    assert named(answer) == [
        ["body", "appointments", str(there)],
        ["diary", "appointments", str(here)],
    ]


async def test_the_owner_s_word_on_a_conflict_reaches_the_copy_and_the_end(
    page: Page,
) -> None:
    salon = page.salon
    for hour in (9, 10):
        await salon.booked(hour)
    await salon.move(salon.noa)
    for event, hour in zip(salon.fake.events.values(), (13, 14), strict=True):
        event.edit(start=at(TUESDAY, hour), end=at(TUESDAY, hour + 1))
    await page.ok("POST", "/switch/back/start")
    step = await page.ok("POST", "/switch/back/copy", {})
    ours, theirs = [
        {"event_id": one["event_id"], "version": one["version"], "keep": keep}
        for one, keep in zip(step["conflicts"], ("ours", "google"), strict=True)
    ]
    await page.ok("POST", "/switch/back/copy", {"choices": [ours, theirs]})
    body = {"choices": [theirs]}
    done = await page.ok("POST", "/switch/back/finish", body)
    assert done["outcome"] == "switched"
    assert [h[6:11] for h in salon.hours()] == ["09:00", "14:00"]


async def test_a_removal_goes_only_when_the_page_names_it(page: Page) -> None:
    salon = page.salon
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    await salon.cancelled(salon.id_of(event_id))
    await page.ok("POST", "/switch/back/start")
    left = await page.ok("POST", "/switch/back/finish", {})
    assert left["outcome"] == "incomplete"
    shown = [one["event_id"] for one in left["view"]["removals"]]
    assert shown == [event_id] and salon.mode() == "own"
    done = await page.ok("POST", "/switch/back/finish", {"removals": shown})
    assert done["outcome"] == "switched" and salon.standing() == {}


async def test_every_refusal_has_its_code(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the service refuses with, on a read and on a press."""
    raised: list[Exception] = []

    async def refuse(*_: Any, **__: Any) -> None:
        raise raised[-1]

    monkeypatch.setattr(switch_module, "switch_list", refuse)
    monkeypatch.setattr(switch_back, "copy_next", refuse)
    for reason in SwitchReason:
        raised.append(SwitchRefused(reason))
        expected = (409, "diary_switch_refused", [reason.value])
        if reason is SwitchReason.NOT_ALLOWED:
            expected = (409, "diary_mode_refused", [])
        assert code(await page.call("GET", "/switch")) == expected
        assert code(await page.call("POST", "/switch/back/copy", {})) == expected
    raised.append(TransactionDeadlineExceeded("no answer"))
    answer = await page.call("GET", "/switch")
    assert code(answer) == (503, "database_unavailable", [])


async def test_who_may_and_how_often(
    page: Page, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    """Criterion 11, and nothing is written for anyone who may not."""
    salon = page.salon
    await salon.booked(9)
    before = salon.state()
    for method, path, body in page.every():
        for business in (salon.business, uuid.uuid4()):
            answer = await page.call(
                method, path, body, user=page.second, business=business
            )
            assert code(answer) == (404, "not_found", []), path
        bare = f"/v1/businesses/{salon.business}/diary{path}"
        assert (await page.http.request(method, bare, json=body)).status_code == 401
    for role in ("operator", "viewer"):
        salon.google.member(salon.google.second, role)
        for method, path, body in page.every():
            answer = await page.call(method, path, body, user=page.second)
            assert code(answer) == (403, "forbidden", []), (role, path)
    assert salon.state() == before
    # The limit of the diary's writes, one count for all of them.
    page.app.state.limits = create_app(
        salon.settings.model_copy(update={"brain_write_rate_limit": 1})
    ).state.limits
    await page.call("PUT", "/settings", {}, user=page.owner)
    for method, path, body in page.every():
        answer = await page.call(method, path, body)
        assert code(answer) == (429, "rate_limited", []), path


async def test_what_is_sent_is_bounded_and_never_echoed(page: Page) -> None:
    def person(one: Any = None) -> Json:
        return {"id": str(one or uuid.uuid4()), "staff_id": str(page.salon.noa)}

    def said(one: Any = None) -> Json:
        return {"event_id": str(one or uuid.uuid4()), "version": "1", "keep": "ours"}

    def free(count: int) -> list[Json]:
        return [{"key": f"e{n}", "block": "nobody"} for n in range(count)]

    press = {"seen_at": page.salon.now.isoformat(), "fingerprint": ZERO}
    twice = uuid.uuid4()
    for path, body in (
        ("", {**press, "appointments": [person() for _ in range(501)]}),
        ("", {**press, "come_back": [person() for _ in range(501)]}),
        ("", {**press, "events": free(501)}),
        ("", {**press, "appointments": [person(twice)], "come_back": [person(twice)]}),
        ("", {**press, "events": [{"key": TITLE * 60, "block": "nobody"}]}),
        ("", {**press, "events": [{"key": TITLE, "block": "person"}]}),
        ("", {**press, "fingerprint": TITLE}),
        ("", {**press, "seen_at": "2027-05-31T08:00:00"}),
        ("", {**press, "title": TITLE}),
        ("/back/copy", {"choices": [said() for _ in range(501)]}),
        ("/back/finish", {"choices": [said() for _ in range(501)]}),
        ("/back/finish", {"choices": [said(twice), said(twice)]}),
        ("/back/finish", {"choices": [{**said(), "version": "v" * 201}]}),
        ("/back/finish", {"removals": ["e"] * 501}),
        ("/back/finish", {"removals": [TITLE * 60]}),
        ("/back/leave", {"confirmed": "yes"}),
    ):
        answer = await page.call("POST", f"/switch{path}", body)
        assert code(answer)[:2] == (422, "validation_error"), (path, answer.text)
        assert TITLE not in answer.text
    # As many as a list can hold are taken.
    full = await page.ok("POST", "/switch", {**press, "events": free(500)})
    assert full["outcome"] == "changed"
