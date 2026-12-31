# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""`GET /v1/businesses/{id}/overview` (T366), the numbers of "סקירה", over HTTP on a
throwaway database. THROWAWAY ONLY (`t315_*`). Every row is written as `postgres` with
an explicit instant and the app's clock is fixed, so both sides of a local midnight and
the days the clocks change (Asia/Jerusalem) are exact."""

import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_session_factory
from aibos_api.modules.identity.businesses import business_zone
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_tables import make_snapshot
from tests.integration.test_whatsapp_turn import api_engine  # noqa: F401

pytestmark = pytest.mark.anyio

ZONE = business_zone("Asia/Jerusalem")
PHONE = "+972501234567"
SAID = "טקסט פרטי של לקוחה 7788"
LONG_AGO = "2025-06-01 12:00"
Json = dict[str, Any]


def at(local: str) -> datetime:
    """The instant of a wall-clock time at the salon: "2026-03-24 00:00"."""
    return datetime.fromisoformat(local).replace(tzinfo=ZONE).astimezone(UTC)


class Salon:
    """One business, its snapshot and WhatsApp connection, and its rows."""

    def __init__(
        self, target: Target, business: uuid.UUID, owner: uuid.UUID, account: str
    ) -> None:
        self.target, self.id, self.n = target, business, 0
        self.snapshot = make_snapshot(target, business, owner)
        self.connection = self._one(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{business}', 'whatsapp', "
            f"'whatsapp_cloud', '{account}') returning id"
        )

    def _one(self, sql: str) -> str:
        (made,) = self.target.sql(sql)
        return made

    def contact(self) -> str:
        return self._one(
            f"insert into public.contacts (business_id) values ('{self.id}') "
            "returning id"
        )

    def chat(
        self,
        contact: str | None = None,
        *,
        channel: str = "whatsapp",
        created: str = LONG_AGO,
    ) -> str:
        if channel == "whatsapp":
            contact = contact or self.contact()
        holder = "null" if contact is None else f"'{contact}'"
        return self._one(
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id, created_at) values ('{self.id}', '{self.snapshot}', "
            f"'{channel}', {holder}, '{at(created).isoformat()}') returning id"
        )

    def message(
        self, contact: str, when: str, *, handled: str = "turn", body: str = SAID
    ) -> None:
        self.n += 1
        instant = at(when).isoformat()
        self.target.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            f"provider_timestamp, received_at) values ('{self.id}', "
            f"'{self.connection}', '{contact}', 'inbound', "
            f"'wamid.{uuid.uuid4().hex}', 'text', '{handled}', '{body}', "
            f"'{instant}', '{instant}')"
        )

    def outbound(self, contact: str, chat: str, when: str) -> None:
        self.n += 1
        self.target.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, conversation_id, direction, kind, turn, part, "
            f"delivery_status, received_at) values ('{self.id}', '{self.connection}', "
            f"'{contact}', '{chat}', 'outbound', 'text', {self.n}, 1, 'sent', "
            f"'{at(when).isoformat()}')"
        )

    def reply(self, chat: str, when: str, outcome: str = "unknown") -> None:
        self.n += 1
        self.target.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            f"seq, turn, kind, payload, created_at) values ('{self.id}', '{chat}', "
            f"{self.n}, {self.n}, 'reply', "
            f'\'{{"outcome": "{outcome}", "parts": [], "facts": []}}\', '
            f"'{at(when).isoformat()}')"
        )

    def handoff(self, chat: str, when: str, reason: str = "customer_requested") -> None:
        self.target.sql(
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary, created_at) values ('{self.id}', '{chat}', '{reason}', "
            f"'{SAID}', '{at(when).isoformat()}')"
        )

    def booking(
        self,
        chat: str,
        *,
        created: str,
        starts: str = "2027-01-10 10:00",
        name: str = "דנה",
        service: str = "תספורת",
    ) -> None:
        self.n += 1
        start = at(starts)
        self.target.sql(
            "insert into public.bookings (business_id, conversation_id, booking_key, "
            "event_id, calendar_provider, service_id, service_name, starts_at, "
            "ends_at, customer_name, phone, created_at, simulated, contact_id) "
            f"select c.business_id, c.id, 'bk{self.n}', 'evt{self.n}abc', 'demo', "
            f"'{uuid.uuid4()}', '{service}', '{start.isoformat()}', "
            f"'{(start + timedelta(hours=1)).isoformat()}', '{name}', '{PHONE}', "
            f"'{at(created).isoformat()}', c.simulated, c.contact_id "
            f"from public.conversations c where c.id = '{chat}'"
        )

    def block(self, contact: str, owner: uuid.UUID, *, lifted: bool = False) -> None:
        end = f"now(), '{owner}'" if lifted else "null, null"
        self.target.sql(
            "insert into public.contact_blocks (business_id, contact_id, blocked_by, "
            f"unblocked_at, unblocked_by) values ('{self.id}', '{contact}', "
            f"'{owner}', {end})"
        )


class World:
    """User A's salon, user B's beside it, and the app with a fixed clock."""

    def __init__(self, target: Target, users: AuthUsers, engine: AsyncEngine) -> None:
        self.target = target
        self.a, self.b = users
        made_a, made_b = seed(target, Seed(self.a.id, "A"), Seed(self.b.id, "B"))
        self.salon = Salon(target, made_a, self.a.id, "acc-a")
        self.other = Salon(target, made_b, self.b.id, "acc-b")
        self.now = at("2026-03-30 12:00")
        app = create_app(target.settings, clock=lambda: self.now)
        app.state.session_factory = create_session_factory(engine)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://t",
        )

    async def get(
        self, business: object = None, user: AuthUser | None = None
    ) -> httpx.Response:
        return await self.client.get(
            f"/v1/businesses/{business or self.salon.id}/overview",
            headers=bearer(user or self.a),
        )

    async def overview(self) -> Json:
        answer = await self.get()
        assert answer.status_code == 200, answer.text
        body: Json = answer.json()
        return body


@pytest.fixture
async def world(
    throwaway: Target, auth_users: AuthUsers, api_engine: AsyncEngine
) -> AsyncIterator[World]:
    made = World(throwaway, auth_users, api_engine)
    async with made.client:
        yield made


def per_day(body: Json) -> dict[str, int]:
    return {d["day"][-2:]: d["customers"] for d in body["week"]["days"]}


def counts(period: Json) -> tuple[int, int, int, int]:
    return (
        period["customers"],
        period["bookings"],
        period["handoffs"],
        period["unanswered"],
    )


# --- criterion 3: the week and the week before ---------------------------------------


async def test_customers_are_counted_by_local_day_across_the_spring_clock_change(
    world: World,
) -> None:
    """The clocks went forward on 27 March 2026. The week is 24 to 30 March; the week
    before runs from 17 March 00:00 to 23 March 12:00 on the wall clock, though `now`
    minus seven times 24 hours is 23 March 11:00."""
    s = world.salon
    regular, late, today, early, too_early, morning, noon = (
        s.contact() for _ in range(7)
    )
    s.chat(regular)
    for when in ("2026-03-24 00:00", "2026-03-27 23:59", "2026-03-28 00:00"):
        s.message(regular, when)
    s.message(regular, "2026-03-28 00:01")  # the same customer, the same day
    s.message(late, "2026-03-23 23:59")  # before the week, after the week before
    s.message(today, "2026-03-30 11:00", handled="fixed_reply")
    s.message(early, "2026-03-17 00:00")
    s.message(too_early, "2026-03-16 23:59")
    s.message(morning, "2026-03-23 11:30")
    s.message(noon, "2026-03-23 12:00")
    ignored = s.contact()
    s.message(ignored, "2026-03-26 10:00", handled="ignored")  # a reaction
    s.outbound(ignored, s.chat(ignored), "2026-03-26 10:01")

    body = await world.overview()

    assert body["today_date"] == "2026-03-30"
    assert [d["day"] for d in body["week"]["days"]] == [
        str(date(2026, 3, 24) + timedelta(days=i)) for i in range(7)
    ]
    assert per_day(body) == {
        "24": 1,
        "25": 0,
        "26": 0,
        "27": 1,
        "28": 1,
        "29": 0,
        "30": 1,
    }
    assert body["week"]["customers"] == 2
    assert body["previous"]["customers"] == 2  # `early` and `morning`


async def test_bookings_handoffs_and_unanswered_of_both_weeks(world: World) -> None:
    s = world.salon
    chat, second, third = s.chat(), s.chat(), s.chat()
    s.booking(chat, created="2026-03-24 00:00")
    s.booking(chat, created="2026-03-30 11:59")
    s.booking(chat, created="2026-03-23 23:59")  # neither week
    s.booking(chat, created="2026-03-17 00:00")
    s.booking(chat, created="2026-03-23 11:59")
    s.booking(chat, created="2026-03-16 23:59")  # neither
    # A chat counts once however often it was handed off; the owner's own take-over
    # is no handoff.
    s.handoff(chat, "2026-03-25 10:00")
    s.handoff(chat, "2026-03-29 10:00")
    s.handoff(second, "2026-03-25 10:00", reason="contact_limit")
    s.handoff(third, "2026-03-25 10:00", reason="owner_took_over")
    s.handoff(third, "2026-03-18 10:00")
    s.handoff(second, "2026-03-18 10:00", reason="owner_took_over")
    s.reply(chat, "2026-03-25 10:00")
    s.reply(chat, "2026-03-26 10:00")
    s.reply(second, "2026-03-27 10:00")
    s.reply(second, "2026-03-27 11:00", outcome="answered")
    s.reply(chat, "2026-03-20 10:00")
    s.reply(chat, "2026-03-23 12:00")  # neither

    body = await world.overview()

    assert counts(body["week"]) == (0, 2, 2, 3)
    assert counts(body["previous"]) == (0, 2, 1, 1)


async def test_the_day_the_clocks_go_back_holds_25_hours(world: World) -> None:
    world.now = at("2026-10-25 23:45")
    s = world.salon
    one, two = s.contact(), s.contact()
    chat = s.chat(one)
    s.message(one, "2026-10-25 00:00")
    s.message(one, "2026-10-25 23:30")
    s.message(two, "2026-10-24 23:59")
    s.booking(chat, created="2026-10-01 09:00", starts="2026-10-25 23:50")
    s.booking(chat, created="2026-10-01 09:00", starts="2026-10-26 00:00")

    body = await world.overview()

    assert body["today_date"] == "2026-10-25"
    assert (per_day(body)["24"], per_day(body)["25"]) == (1, 1)
    assert (body["today"]["total"], body["tomorrow"]) == (1, 1)


async def test_playground_simulation_blocked_and_another_business_count_nothing(
    world: World,
) -> None:
    s, owner = world.salon, world.a.id
    for channel in ("playground", "simulation"):
        made = s.chat(channel=channel)
        s.reply(made, "2026-03-25 10:00")
        s.handoff(made, "2026-03-25 10:00")
        s.booking(made, created="2026-03-25 10:00", starts="2026-03-30 15:00")
    blocked, lifted = s.contact(), s.contact()
    for contact in (blocked, lifted):
        made = s.chat(contact)
        s.message(contact, "2026-03-25 10:00")
        s.reply(made, "2026-03-25 10:00")
        s.handoff(made, "2026-03-25 10:00")
    s.block(blocked, owner)
    s.block(lifted, owner, lifted=True)  # no longer blocked: counted
    (blocked_chat,) = world.target.sql(
        f"select id from public.conversations where contact_id = '{blocked}'"
    )
    # A blocked customer's booking is still on the calendar.
    s.booking(blocked_chat, created="2026-03-25 10:00", starts="2026-03-30 16:00")
    s.booking(blocked_chat, created="2026-03-25 10:00", starts="2026-03-31 16:00")
    other = world.other
    theirs = other.contact()
    made = other.chat(theirs)
    other.message(theirs, "2026-03-25 10:00")
    other.reply(made, "2026-03-25 10:00")
    other.handoff(made, "2026-03-25 10:00")
    other.booking(made, created="2026-03-25 10:00", starts="2026-03-30 17:00")

    body = await world.overview()

    assert counts(body["week"]) == (1, 2, 1, 1)
    assert per_day(body)["25"] == 1
    assert [i["conversation_id"] for i in body["today"]["items"]] == [blocked_chat]
    assert (body["today"]["total"], body["tomorrow"]) == (1, 1)


async def test_playground_and_simulation_alone_count_nothing(world: World) -> None:
    """With nobody blocked, so that only the channel leaves them out: a playground or
    simulation chat has no contact, and the blocked filter would drop it by itself."""
    s = world.salon
    for channel in ("playground", "simulation"):
        made = s.chat(channel=channel)
        for when in ("2026-03-25 10:00", "2026-03-18 10:00"):
            s.reply(made, when)
            s.handoff(made, when)
            s.booking(made, created=when, starts="2026-03-30 15:00")
    s.chat(created="2026-03-01 09:00")  # old enough for a week before

    body = await world.overview()

    assert counts(body["week"]) == (0, 0, 0, 0)
    assert counts(body["previous"]) == (0, 0, 0, 0)
    assert (body["today"], body["tomorrow"]) == ({"items": [], "total": 0}, 0)


async def test_the_owners_other_business_counts_nothing(
    world: World, throwaway: Target
) -> None:
    """Row-Level Security lets her read both businesses: only the statements' own filter
    by the business keeps the other one's rows out."""
    (made,) = seed(throwaway, Seed(world.a.id, "A2"))
    beside = Salon(throwaway, made, world.a.id, "acc-a2")
    contact = beside.contact()
    chat = beside.chat(contact, created="2026-01-01 10:00")
    for when in ("2026-03-25 10:00", "2026-03-18 10:00"):
        beside.message(contact, when)
        beside.reply(chat, when)
        beside.handoff(chat, when)
        beside.booking(chat, created=when, starts="2026-03-30 15:00")
    beside.booking(chat, created="2026-03-25 10:00", starts="2026-03-31 15:00")

    body = await world.overview()

    assert (body["has_chats"], body["previous"]) == (False, None)
    assert counts(body["week"]) == (0, 0, 0, 0)
    assert per_day(body) == {str(day): 0 for day in range(24, 31)}
    assert (body["today"], body["tomorrow"]) == ({"items": [], "total": 0}, 0)

    # Her own first chat is inside this week: the other one's older chat opens no week
    # before for it.
    world.salon.chat(created="2026-03-28 10:00")
    body = await world.overview()
    assert (body["has_chats"], body["previous"]) == (True, None)


async def test_a_blocked_customer_counts_in_neither_week(world: World) -> None:
    s = world.salon
    blocked = s.contact()
    chat = s.chat(blocked, created="2026-03-01 09:00")
    for when in ("2026-03-25 10:00", "2026-03-18 10:00"):
        s.message(blocked, when)
        s.reply(chat, when)
        s.handoff(chat, when)
    s.block(blocked, world.a.id)

    body = await world.overview()

    assert counts(body["week"]) == (0, 0, 0, 0)
    assert counts(body["previous"]) == (0, 0, 0, 0)


async def test_no_week_before_until_the_first_whatsapp_chat_is_old_enough(
    world: World,
) -> None:
    empty = await world.overview()
    assert (empty["has_chats"], empty["previous"]) == (False, None)
    assert [d["customers"] for d in empty["week"]["days"]] == [0] * 7
    assert counts(empty["week"]) == (0, 0, 0, 0)
    assert (empty["today"], empty["tomorrow"]) == ({"items": [], "total": 0}, 0)

    s = world.salon
    s.chat(channel="playground", created="2026-01-01 10:00")
    assert (await world.overview())["has_chats"] is False

    s.chat(created="2026-03-17 00:01")  # a minute after the week before began
    body = await world.overview()
    assert (body["has_chats"], body["previous"]) == (True, None)

    s.chat(created="2026-03-17 00:00")
    body = await world.overview()
    assert counts(body["previous"]) == (0, 0, 0, 0)


# --- criterion 4 (Google): today's bookings ------------------------------------------


async def test_today_is_what_starts_today_by_the_salons_clock_earliest_first(
    world: World,
) -> None:
    s = world.salon
    chat = s.chat()
    made = "2026-03-01 09:00"
    s.booking(chat, created=made, starts="2026-03-29 23:59")
    s.booking(chat, created=made, starts="2026-03-30 23:59", name="רוני")
    s.booking(chat, created=made, starts="2026-03-30 00:00", service="צבע")
    s.booking(chat, created=made, starts="2026-03-31 00:00")
    s.booking(chat, created=made, starts="2026-03-31 23:59")
    s.booking(chat, created=made, starts="2026-04-01 00:00")

    body = await world.overview()

    first, last = body["today"]["items"]
    assert datetime.fromisoformat(first["starts_at"]) == at("2026-03-30 00:00")
    assert (first["service_name"], first["customer_name"]) == ("צבע", "דנה")
    assert (last["service_name"], last["customer_name"]) == ("תספורת", "רוני")
    assert first["conversation_id"] == chat
    assert set(first) == {
        "id",
        "conversation_id",
        "starts_at",
        "service_name",
        "customer_name",
    }
    assert (body["today"]["total"], body["tomorrow"]) == (2, 2)


async def test_today_lists_at_most_50_and_says_how_many_there_are(
    world: World,
) -> None:
    s = world.salon
    chat = s.chat()
    for minute in range(52):
        s.booking(
            chat, created="2026-03-01 09:00", starts=f"2026-03-30 10:{minute:02d}"
        )

    today = (await world.overview())["today"]

    assert (len(today["items"]), today["total"]) == (50, 52)
    assert datetime.fromisoformat(today["items"][-1]["starts_at"]) == at(
        "2026-03-30 10:49"
    )


# --- criterion 7: the route ----------------------------------------------------------


async def test_every_member_reads_it_and_anyone_else_is_refused(world: World) -> None:
    world.target.sql(
        "update public.business_members set role = 'viewer' where "
        f"business_id = '{world.salon.id}'"
    )
    assert (await world.get()).status_code == 200

    unsigned = await world.client.get(f"/v1/businesses/{world.salon.id}/overview")
    assert unsigned.status_code == 401
    for user, business in (
        (world.b, world.salon.id),
        (world.a, world.other.id),
        (world.a, uuid.uuid4()),
        (world.a, "not-a-uuid"),
    ):
        answer = await world.get(business, user)
        assert answer.status_code == 404, answer.text
        assert answer.json()["error"]["code"] == "not_found"


async def test_no_phone_and_no_message_text_is_in_the_body_or_a_log(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    s = world.salon
    contact = s.contact()
    chat = s.chat(contact)
    s.message(contact, "2026-03-30 10:00")
    s.handoff(chat, "2026-03-30 10:00")
    s.booking(chat, created="2026-03-30 10:00", starts="2026-03-30 15:00")

    with caplog.at_level(logging.DEBUG):
        answer = await world.get()

    assert answer.status_code == 200, answer.text
    for secret in (PHONE, PHONE[1:], SAID, "7788"):
        assert secret not in answer.text
        assert secret not in caplog.text
