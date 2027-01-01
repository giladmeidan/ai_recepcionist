# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""The list of "שיחות" answers what it answered before T380 made it fast: the same
customers, order, pages, outcomes, counts and numbers, for every filter and for a
search, on a mix of every state a customer can be in. The statements it is compared with
are the old ones, word for word (`tests/support/inbox_before_t380/`), run as the same
member. Then the badge's number, and a message that arrives between two pages.
THROWAWAY ONLY, as `test_conversations_inbox.py`."""

import random
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.channels import inbox_reads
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
    for who in ({"user": api.b}, {"business": uuid.uuid4()}):
        refused = await api.call("GET", "/conversations/waiting/count", **who)  # type: ignore[arg-type]
        assert refused.status_code == 404


INDEXES = (
    "channel_messages_answerable_idx",
    "conversation_events_recent_idx",
    "conversation_events_unknown_idx",
    "conversations_started_idx",
    "tool_invocations_refused_idx",
)


async def test_each_read_can_use_the_index_made_for_it(api: Api) -> None:
    """A partial index serves only a statement that says its condition: one reworded
    here or in the migration would read everything again, and no answer would differ."""
    page = inbox_reads._PAGES["all", False]
    binds = {
        "b": api.business,
        "quiet": ["paused"],
        "n": 26,
        **inbox_reads._page_binds(None),
    }
    factory = api.app.state.session_factory
    context = UserContext(user_id=api.a.id)
    async with user_session_scope(factory, context) as session:
        await session.execute(text("set local enable_seqscan = off"))
        plan = "\n".join(
            row[0] for row in await session.execute(text(f"explain {page.text}"), binds)
        )
    assert [name for name in INDEXES if name not in plan] == []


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
