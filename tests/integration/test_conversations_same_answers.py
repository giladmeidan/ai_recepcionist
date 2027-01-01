# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""The list of "שיחות" answers what it answered before T380 made it fast: the same
customers, order, pages, outcomes, counts and numbers, for every filter and for a
search, on a mix of every state a customer can be in. The statements it is compared with
are the old ones, word for word (`tests/support/inbox_before_t380/`), run as the same
member. Then the badge's number, and a message that arrives between two pages.
THROWAWAY ONLY, as `test_conversations_inbox.py`."""

import asyncio
import base64
import json
import random
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.channels import inbox_gate, inbox_reads
from aibos_api.modules.channels.inbox_reads import InboxFilter, InboxRow
from aibos_api.modules.channels.turn import IDLE_SECONDS
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_find import named, page_size
from tests.integration.test_conversations_inbox import (
    Api,
    Json,
    Seeder,
    api,  # noqa: F401
    paused_chat,
    rows_of,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    api_engine,
    chat,
    engine,
)

pytestmark = pytest.mark.anyio

OLD = Path(__file__).parents[1] / "support" / "inbox_before_t380"
FILTERS: tuple[InboxFilter, ...] = ("all", "paused", "unanswered", "blocked")
NAMES = ("דנה", "רוני", "נועה", "Dana")
ENDINGS = ("answered", "answered", "unknown", "booked", "code:model_timeout")


def hours_back(s: Seeder, chat_id: str, hours: float) -> None:
    """Everything that happened in the chat, `hours` earlier."""
    s.sql(
        "update public.conversation_events set created_at = created_at - "
        f"interval '{hours} hours' where conversation_id = '{chat_id}'"
    )


def block(s: Seeder, contact: uuid.UUID, *, lifted: bool) -> None:
    until = f"now(), '{s.api.a.id}'" if lifted else "null, null"
    s.sql(
        "insert into public.contact_blocks (business_id, contact_id, blocked_at, "
        "blocked_by, unblocked_at, unblocked_by) values "
        f"('{s.api.business}', '{contact}', now() - interval '1 hour', "
        f"'{s.api.a.id}', {until})"
    )


def staff_reply(s: Seeder, chat_id: str, minutes_ago: float) -> None:
    s.sql(
        "insert into public.staff_replies (business_id, conversation_id, body, "
        "client_key, author_id, created_at) values "
        f"('{s.api.business}', '{chat_id}', 'כאן דנה', 'k', '{s.api.a.id}', "
        f"now() - interval '{minutes_ago} minutes')"
    )


def mix(s: Seeder, customers: int) -> None:
    """Customers in every state, by one seed: up to three chats, quiet for minutes or
    for days, handed off, given back, answered by staff, blocked, unblocked; no message
    at all, a message and no chat, an ignored reaction last, two messages at one
    instant, and two customers at one instant."""
    dice = random.Random(380)
    for i in range(customers):
        contact = s.contact(None if i % 9 == 0 else f"+9725{i:08d}")
        newest = dice.choice((0.0, 0.5, 20.0, 23.9, 24.1, 50.0, 400.0))
        chats = dice.choice((0, 1, 1, 1, 2, 3)) if i % 11 else 0
        for k in range(chats):
            hours = newest + k * 30
            chat_id = s.chat(contact, hours_ago=hours + 0.2)
            if dice.random() < 0.9:  # a chat in which nothing happened yet
                for turn in range(1, dice.randint(2, 4)):
                    s.turn(chat_id, turn, dice.choice(ENDINGS))
                hours_back(s, chat_id, hours)
            if dice.random() < 0.5:
                s.handoff(chat_id)
                if dice.random() < 0.3:
                    s.resume(chat_id)
                if dice.random() < 0.4:
                    staff_reply(s, chat_id, newest * 60 + dice.choice((-4, 4)))
            for table in ("bookings", "messages_taken", "leads"):
                if dice.random() < 0.2:
                    named(s, chat_id, table, f"{dice.choice(NAMES)} {i}", minutes_ago=k)
            if dice.random() < 0.3:
                s.refused_tool(chat_id)
            s.cost(chat_id, f"0.0{dice.randint(1, 9)}")
        if chats == 0 or i % 7:  # the others: a chat and no message
            for _ in range(dice.randint(1, 3)):
                s.message_in(contact, f"שאלה {i}", minutes=newest * 60 + dice.random())
        if i % 5 == 0:  # does not count as her last message
            s.world.inbound(None, kind="reaction", handled="ignored", contact=contact)
        if i % 13 == 0:
            block(s, contact, lifted=False)
        elif i % 13 == 1:
            block(s, contact, lifted=True)
    # Two messages of one customer, and of two customers, at the very same instant.
    s.sql(
        "update public.channel_messages set received_at = date_trunc('hour', "
        "received_at) where kind = 'text'"
    )


class Before:
    """The list as it was read before T380."""

    def __init__(self, api: Api) -> None:
        self.api = api
        self.page = text((OLD / "page.sql").read_text())
        self.totals = text((OLD / "totals.sql").read_text())

    async def read(
        self, filter_: InboxFilter, query: str | None
    ) -> tuple[list[InboxRow], Json]:
        base = {
            "b": self.api.business,
            "idle": IDLE_SECONDS,
            "quiet": ["paused", "duplicate", "interrupted"],
        }
        binds: dict[str, Any] = {
            "filter": filter_,
            "q": query,
            "full": query if query and query.isdigit() else None,
            "local": None,
            "tail": None,
            "cr": None,
            "ct": None,
            "cid": None,
            "n": 1000,
        }
        factory = self.api.app.state.session_factory
        context = UserContext(user_id=self.api.a.id)
        async with user_session_scope(factory, context) as session:
            found = await session.execute(self.page, {**base, **binds})
            rows = [inbox_reads._row(r) for r in found]
            totals = (await session.execute(self.totals, base)).one()
        return rows, dict(totals._mapping)


async def all_pages(api: Api, filter_: str, query: str | None) -> tuple[Any, Any]:
    """Every row, page after page, and the numbers, which every page repeats."""
    rows: list[Json] = []
    totals: list[Json] = []
    cursor: str | None = None
    while True:
        if query is None:
            after = "" if cursor is None else f"&cursor={cursor}"
            page = await rows_of(api, f"?filter={filter_}{after}")
        else:
            body = {"query": query, "filter": filter_, "cursor": cursor}
            page = (await api.call("POST", "/conversations/search", body)).json()
        rows += page["rows"]
        totals.append(page["totals"])
        cursor = page["next_cursor"]
        if cursor is None:
            assert all(t == totals[0] for t in totals)
            return rows, totals[0]


async def test_old_and_new_give_the_same_rows_order_pages_and_numbers(
    api: Api,
) -> None:
    s = Seeder(api)
    mix(s, 90)
    page_size(api, 7)
    before = Before(api)
    seen: set[str] = set()
    for query in (None, "דנה", "שאלה 1", "5000", "אין כזאת"):
        for filter_ in FILTERS:
            old, old_totals = await before.read(filter_, query)
            new, new_totals = await all_pages(api, filter_, query)
            where = f"{filter_} {query}"
            assert [r["contact_id"] for r in new] == [str(r.contact_id) for r in old], (
                where
            )
            assert new == [r.model_dump(mode="json") for r in old], where
            assert new_totals == old_totals, where
            if query is None:
                assert len(new) > 3, f"the mix must reach {filter_}"
                seen |= {r["outcome"] for r in new}
                badge = await api.call("GET", "/conversations/waiting/count")
                assert badge.json() == {"waiting": old_totals["waiting"]}
    assert seen >= {"paused", "staff_answered", "handed_off", "unanswered", "booked"}


async def test_a_message_between_two_pages_moves_only_its_customer(api: Api) -> None:
    s = Seeder(api)
    made = []
    for i in range(12):
        contact = s.contact(f"+9725{i:08d}")
        s.turn(s.chat(contact), 1, "answered")
        s.message_in(contact, f"הודעה {i}", minutes=i)
        made.append(str(contact))
    page_size(api, 5)
    first = await rows_of(api)
    assert [r["contact_id"] for r in first["rows"]] == made[:5]

    s.message_in(uuid.UUID(made[8]), "עוד משהו")  # she was on the second page

    second = await rows_of(api, f"?cursor={first['next_cursor']}")
    assert [r["contact_id"] for r in second["rows"]] == [
        *made[5:8],
        made[9],
        made[10],
    ]
    again = await rows_of(api)
    assert [r["contact_id"] for r in again["rows"]][:2] == [made[8], made[0]]


async def test_the_badge_is_a_number_and_nothing_else_for_any_member(api: Api) -> None:
    await paused_chat(api)
    for role in ("owner", "administrator", "operator", "viewer"):
        api.role(role)
        answer = await api.call("GET", "/conversations/waiting/count")
        assert (answer.status_code, answer.json()) == (200, {"waiting": 1})
    path = "/conversations/waiting/count"
    assert (await api.call("GET", path, user=api.b)).status_code == 404
    assert (await api.call("GET", path, business=uuid.uuid4())).status_code == 404


async def test_a_member_of_two_salons_sees_each_salon_s_own_customers(
    api: Api,
) -> None:
    """The access rules let this user read both, so only the statements' own condition
    keeps one salon's customers out of the other's list and numbers."""
    await paused_chat(api)
    here = (await rows_of(api))["totals"]
    assert here["contacts"] == here["waiting"] == 1
    api.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{api.other}', '{api.a.id}', 'owner')"
    )
    for query in ({}, {"query": "a", "filter": "all", "cursor": None}):
        if query:
            there = await api.call(
                "POST", "/conversations/search", query, business=api.other
            )
        else:
            there = await api.call("GET", "/conversations", business=api.other)
        assert there.status_code == 200
        assert there.json()["rows"] == []
        assert set(there.json()["totals"].values()) == {0}
    count = "/conversations/waiting/count"
    assert (await api.call("GET", count, business=api.other)).json() == {"waiting": 0}
    assert (await rows_of(api))["totals"] == here


async def test_her_place_and_last_words_follow_what_arrived_last(api: Api) -> None:
    """The order is by when a message reached us, and two that arrived at one instant
    (one delivery) by when she sent them. So an older message that arrives late counts
    as new, as it did before T380: nobody has read it yet."""
    s = Seeder(api)
    first, second = s.contact("+972500000001"), s.contact("+972500000002")
    for contact in (first, second):
        s.turn(s.chat(contact), 1, "answered")
    # One delivery holds three of her messages, stored out of their order.
    for body, sent_ago in (("אמצע", 50.0), ("אחרונה", 40.0), ("ראשונה", 60.0)):
        s.world.inbound(body, age=600.0, sent_ago=sent_ago, contact=first)
    s.sql(
        "update public.channel_messages set received_at = now() - interval '10 min' "
        f"where contact_id = '{first}'"
    )
    # The row's own id, the last way to tell them apart, says otherwise.
    s.sql(
        f"update public.channel_messages set id = '{uuid.UUID(int=2**128 - 1)}' "
        "where body = 'ראשונה'"
    )
    s.world.inbound("מהשנייה", age=300.0, sent_ago=300.0, contact=second)

    async def shown() -> list[tuple[str, str]]:
        rows = (await rows_of(api))["rows"]
        return [(r["contact_id"], r["last_message_preview"]) for r in rows]

    assert await shown() == [(str(second), "מהשנייה"), (str(first), "אחרונה")]
    s.world.inbound("מאוחרת", age=0.0, sent_ago=3000.0, contact=first)
    assert await shown() == [(str(first), "מאוחרת"), (str(second), "מהשנייה")]


@pytest.mark.parametrize(
    ("at", "status"),
    [
        ("2027-01-01T00:00:00+00:00", 200),
        ("2027-01-01T00:00:00+23:00", 200),
        ("2027-01-01T00:00:00+05:30:15.123456", 200),
        ("9999-12-31T23:59:59-23:59", 422),
        ("0001-01-01T00:00:00+10:00", 422),
    ],
)
async def test_a_hand_made_cursor_is_an_answer_or_a_422(
    api: Api, at: str, status: int
) -> None:
    raw = json.dumps([0, at, str(uuid.uuid4())]).encode()
    cursor = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    listed = await api.call("GET", f"/conversations?cursor={cursor}")
    body = {"query": "a", "filter": "all", "cursor": cursor}
    searched = await api.call("POST", "/conversations/search", body)
    assert (listed.status_code, searched.status_code) == (status, status)


async def test_one_user_s_many_lists_leave_room_for_the_others(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three are read at once; the rest wait without a database connection, and another
    user's list goes straight in. One that waits too long or behind too many: a 503."""
    reading, go_on = 0, asyncio.Event()
    real = inbox_reads.read_page

    async def slow(*args: Any, **kwargs: Any) -> Any:
        nonlocal reading
        reading += 1
        await go_on.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(inbox_reads, "read_page", slow)
    body = {"query": "a", "filter": "all", "cursor": None}
    many = [asyncio.create_task(api.call("GET", "/conversations")) for _ in range(5)]
    many.append(asyncio.create_task(api.call("POST", "/conversations/search", body)))

    async def settled(expected: int) -> None:
        async with asyncio.timeout(20):  # a busy machine is slow, not wrong
            while reading < expected:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.3)  # nobody else gets in
        assert reading == expected

    await settled(3)
    pool = api.app.state.session_factory.kw["bind"].pool
    assert pool.checkedout() == 3
    other = asyncio.create_task(
        api.call("GET", "/conversations", user=api.b, business=api.other)
    )
    await settled(4)
    monkeypatch.setattr(inbox_gate, "WAIT_SECONDS", 0.05)
    late = await api.call("GET", "/conversations")
    assert (late.status_code, late.json()["error"]["code"]) == (503, "unavailable")
    monkeypatch.setattr(inbox_gate, "WAIT_SECONDS", 5.0)
    monkeypatch.setattr(inbox_gate, "WAITING_AT_MOST", 3)  # as many as wait now
    full = await asyncio.wait_for(api.call("GET", "/conversations"), 4)
    assert full.status_code == 503
    go_on.set()
    answers = await asyncio.gather(*many, other)
    assert [a.status_code for a in answers] == [200] * 7
    assert (await api.call("GET", "/conversations")).status_code == 200


INDEXES = {
    "channel_messages_answerable_idx": "channel_messages",
    "conversation_events_recent_idx": "conversation_events",
    "conversation_events_unknown_idx": "conversation_events",
    "conversations_started_idx": "conversations",
    "tool_invocations_refused_idx": "tool_invocations",
}


def first_page(api: Api, size: int) -> tuple[str, dict[str, Any]]:
    binds = {"b": api.business, "quiet": ["paused"], "n": size}
    return inbox_reads._PAGES["all", False].text, {
        **binds,
        **inbox_reads._page_binds(None),
    }


async def test_each_read_can_use_the_index_made_for_it(api: Api) -> None:
    """A partial index serves only a statement that says its condition: one reworded
    here or in the migration would read everything again, and no answer would differ.
    Asked on empty copies of the tables that have these indexes only, so that the plan
    does not depend on what the database has measured of its rows."""
    page, binds = first_page(api, 26)
    shown = {"b": f"'{api.business}'::uuid", "quiet": "array['paused']"}
    shown |= {k: f"'{v}'" for k, v in binds.items() if k not in shown}
    page = re.sub(r"(?<!:):([a-z]+)\b", lambda m: shown[m[1]], page)
    script = ["begin", "set local enable_seqscan = off"]
    for table in sorted(set(INDEXES.values())):
        script.append(f"create temp table {table} (like public.{table})")
        page = re.sub(rf"\bpublic\.{table}\b", f"pg_temp.{table}", page)
    for name in INDEXES:
        (made,) = api.target.sql(f"select pg_get_indexdef('public.{name}'::regclass)")
        script.append(made.replace("ON public.", "ON pg_temp."))
    lines = api.target.sql(";\n".join([*script, f"explain {page}", "rollback"]))
    plan = "\n".join(lines)
    assert [name for name in INDEXES if name not in plan] == []
    # Her messages (`m` the walk, `i` the newest): said in other words, a read has
    # nothing here but the whole table.
    assert re.findall(r"Seq Scan on channel_messages [im](?:_\d+)?  .*", plan) == []
    assert "Seq Scan on tool_invocations" not in plan


async def test_only_the_page_s_customers_are_counted(api: Api) -> None:
    """What made the list slow: counting every chat of the salon for each page."""
    mix(Seeder(api), 60)
    page, binds = first_page(api, 8)
    factory = api.app.state.session_factory
    context = UserContext(user_id=api.a.id)
    async with user_session_scope(factory, context) as session:
        explained = await session.execute(
            text(f"explain (analyze, format json) {page}"), binds
        )
        nodes = [explained.scalar_one()[0]["Plan"]]
    counted = None
    while nodes:
        node = nodes.pop()
        nodes += node.get("Plans", [])
        if node.get("Subplan Name") == "CTE stats":
            counted = node["Actual Rows"] * node["Actual Loops"]
    # A customer of the mix has three chats at most.
    assert counted is not None and 8 <= counted <= 8 * 3


def test_the_cursor_of_the_first_page_is_above_every_row() -> None:
    top = inbox_reads._page_binds(None)
    assert (top["cr"], top["ct"], top["wt"]) == (3, "infinity", "infinity")
    at = datetime.fromisoformat("2027-01-01T10:00:00+00:00")
    who = uuid.uuid4()
    waiting = inbox_reads._page_binds(inbox_reads.Cursor(rank=2, at=at, contact_id=who))
    assert (waiting["cr"], waiting["ct"]) == (2, at.isoformat())
    assert waiting["wt"] == "infinity"  # none of the others was listed yet
    rest = inbox_reads._page_binds(inbox_reads.Cursor(rank=0, at=at, contact_id=who))
    assert (rest["wt"], rest["wid"]) == (at.isoformat(), str(who))
