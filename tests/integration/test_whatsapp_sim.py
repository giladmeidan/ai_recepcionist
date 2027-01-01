# ruff: noqa: F811 - the fixtures of the other test files are imported by name
"""The WhatsApp simulator, end to end on a throwaway database (T315 step 5): the CLI's
own code (`scripts/whatsapp_sim.py`) plays a customer through the REAL webhook route
(signed bodies, the app's own engine and job principal), the worker's REAL turn
(`run_whatsapp_turn`, the real tools, a scripted model and a real clock), the
simulator's REAL adapter (an HTTP post to a real listener on a free port) and the
window's statuses back through the webhook. Nothing leaves this machine.

What is pinned: the brief's commands behave as in criteria 2, 3, 6, 7 and 8 when played
through the window (`/dup`, `/swap`, `/burst`, `/voice`, `/late`, a tap on a list row
that books), her replies arrive as buttons or a list, the statuses reach her outbound
rows, and the demo salon's connection is made once, by an owner, on the owner's own
session. THROWAWAY ONLY (`t315_*`)."""

import asyncio
import json
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Self

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    SimulatorMessaging,
    ensure_simulated_connection,
)
from aibos_api.modules.channels.door import DatabaseDoor
from aibos_api.modules.channels.turn import run_whatsapp_turn
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist import whatsapp_texts as texts
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_pause import staff_reply_row
from tests.integration.test_whatsapp_returning_customer import (
    ask,
    book_in_chat_a,
    told,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    LIMITS,
    USER_ID,
    Chat,
    api_engine,
    booking,
    engine,
    said,
    summing,
)
from tests.integration.test_whatsapp_webhook import SECRET, TOKEN, webhook_settings
from tests.support.booking_world import MONDAY_MORNING
from tests.support.throwaway_db import JobPrincipal
from tests.support.whatsapp_sim_script import load_sim

pytestmark = pytest.mark.anyio

sim: Any = load_sim()

HOURS = ["יום שלישי 09:00", "יום שלישי 10:00", "יום שלישי 11:00", "יום שלישי 14:00"]
SERVICES = ["תור לתספורת", "מחירון", "שעות פתיחה"]
SCRIPT = """\
# ברכה
שלום
# a tap on a reply button
/tap 1
# a list of hours, and a tap on its second row
אפשר תספורת אישה ביום שלישי?
/tap 2
כן, קבעי
# a retry of the same message: no second reply
/dup
# three at once, then two out of order: one reply each
/burst היי | רציתי עוד תור | תספורת
/swap ראשונה | שנייה
# not text, and older than a day
/voice
/late מה שלומך
"""


def offering(text: str, choices: list[str]) -> Any:
    """A scripted reply that offers choices (buttons for up to three, else a list)."""
    return scripted_reply(
        json.dumps(
            {"outcome": "clarify", "text": text, "choices": choices, "facts": []},
            ensure_ascii=False,
        )
    )


class Worker:
    """What the worker process does for this business, as a task: run the WhatsApp turn
    again and again (a turn with nothing unanswered is a no-op; a turn that wants to
    wait is simply run again, which is what the queue's delay is) with the
    simulator's adapter, a clock that starts on Monday morning and runs in real time,
    and a quiet gap short enough for a test but twenty times the pause between a
    burst's messages. The window listens on any free port (`port=0`) and tells the
    worker which (`listening`).
    """

    QUIET_GAP = 0.4

    def __init__(self, chat: Chat, **deps: Any) -> None:
        self.chat = chat
        self.deps = deps  # what a test changes in the turn's dependencies
        self.port = 0
        self.adapter: SimulatorMessaging | None = None
        self.started = time.monotonic()
        self.errors: list[BaseException] = []
        self._stop = asyncio.Event()
        self._ready = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def listening(self, port: int) -> None:
        self.port = port
        self.adapter = SimulatorMessaging(SECRET, port=port)
        self._ready.set()

    def clock(self) -> Any:
        return MONDAY_MORNING + timedelta(seconds=time.monotonic() - self.started)

    async def _loop(self) -> None:
        await self._ready.wait()
        while not self._stop.is_set():
            # Every contact of the business, as the queue has one job for each (a
            # customer the window made up arrives with her first message).
            contacts = [
                uuid.UUID(c)
                for c in self.chat.table(
                    "select id from public.contacts "
                    f"where business_id = '{self.chat.business}'"
                )
            ]
            await asyncio.gather(*(self._turn(c) for c in contacts))
            await asyncio.sleep(0.1)

    async def _turn(self, contact: uuid.UUID) -> None:
        try:
            await run_whatsapp_turn(
                self.chat.deps(
                    **{
                        "messaging": self.adapter,
                        "clock": self.clock,
                        "quiet_gap_seconds": self.QUIET_GAP,
                        **self.deps,
                    }
                ),
                self.chat.business,
                self.chat.payload(contact),
            )
        except Exception as error:  # noqa: BLE001 - reported by the test
            self.errors.append(error)

    async def __aenter__(self) -> Self:
        self._task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._stop.set()
        self._ready.set()
        assert self._task is not None
        await self._task


SIM_ACCOUNT = "sim.integration"


@pytest.fixture
def chat(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Chat:
    """The salon's connection is the SIMULATOR's (T318: the account id starts `sim.`, so
    the database marks it `simulated`): the window only ever finds that kind."""
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return Chat(
        throwaway,
        auth_users,
        engine,
        built[1].role,
        account=SIM_ACCOUNT,
        api_engine=api_engine,
    )


@pytest.fixture
async def worker(chat: Chat) -> AsyncIterator[Worker]:
    async with Worker(chat) as running:
        yield running


async def test_a_scripted_conversation_runs_through_webhook_worker_adapter_and_window(
    chat: Chat,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    worker: Worker,
    tmp_path: Path,
) -> None:
    # The window looks the salon up by the demo's name, as it does on the laptop.
    throwaway.sql(
        f"update public.businesses set name = 'מספרת דנה' where id = '{chat.business}'"
    )
    chat.model.queue += [
        offering("שלום! כאן הקבלה של מספרת דנה. במה אפשר לעזור?", SERVICES),
        said("בשמחה. איזה יום נוח לך?"),
        offering("יש לי כמה שעות פנויות ביום שלישי:", HOURS),
        *summing(),
        asking(booking()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
        said("סבבה, אני על זה."),  # the burst
        said("קיבלתי."),  # the swap
    ]
    app = create_app(
        webhook_settings(throwaway.settings),
        jobs=ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS),
        webhook_door=DatabaseDoor(chat.engine, job_role=built[1].role),
    )
    script = tmp_path / "chat.txt"
    script.write_text(SCRIPT, encoding="utf-8")
    page = tmp_path / "chat.html"
    shown: list[str] = []
    options = sim.Options(
        api="http://test",
        user_id=USER_ID,
        script=script,
        html=page,
        port=0,
        on_listening=worker.listening,
        app_secret=SECRET,
        verify_token=TOKEN,
        clock=worker.clock,
        timing=sim.Timing(
            status_gap=0.15,
            reply_timeout=20,
            # Over a second after "read" (0.45): the provider's times are whole seconds,
            # and only a yes written after the summary was sent books (T386 M2).
            settle=1.6,
            silent_wait=1.5,
            burst_gap=0.02,
        ),
    )

    await sim.command(
        throwaway.settings,
        options,
        sim.Transcript(out=shown.append),
        user=UserContext(user_id=chat.user),
        api_transport=httpx.ASGITransport(app=app),
    )
    out = "\n".join(shown)

    assert worker.errors == []
    # The connection of the business was there already: reused, not made twice.
    assert f"reused ({SIM_ACCOUNT})" in out
    # Her greeting, then the four hours as a LIST (more than three), then the tap.
    assert "  │ שלום! כאן הקבלה של מספרת דנה. במה אפשר לעזור?" in out
    assert "  │ [1] תור לתספורת" in out  # three short choices: reply buttons
    assert "  me> [tap 1] תור לתספורת" in out
    assert "  ├─ list: ( בחירה ) ───" in out
    assert "  │ (2) יום שלישי 10:00" in out
    assert "  me> [tap 2] יום שלישי 10:00" in out
    # The confirmation book: one booking, from the verified phone, told after the fact.
    assert chat.number("select count(*) from public.bookings") == 1
    assert "  │ התור נקבע: שלישי 1.6 בשעה 10:00." in out
    # /dup and /late got no reply, and /voice got the fixed text, with no model call.
    assert out.count("# no reply, as expected") == 2
    assert out.count(f"  │ {texts.NON_TEXT['he']}") == 1
    # greeting, tap, list, summary (two calls), booking (two), burst, swap
    assert chat.asked() == 9
    # A burst is one turn; the swap was read in the order it was SENT.
    assert "היי\nרציתי עוד תור\nתספורת" in str(
        chat.model.requests[7].messages[-1].content
    )
    assert "ראשונה\nשנייה" in str(chat.model.requests[8].messages[-1].content)
    # The message older than the window was recorded once, not answered, though this
    # worker polls and runs the turn many times after it.
    assert chat.audited() == ["window_closed"]
    # Every reply she sent was answered with sent, delivered and read by the window.
    states = chat.table(
        "select distinct delivery_status from public.channel_messages where "
        f"business_id = '{chat.business}' and direction = 'outbound'"
    )
    assert states == ["read"]
    # The page is the same conversation, for a terminal that shows Hebrew back to front.
    html = page.read_text(encoding="utf-8")
    save = os.environ.get("T315_EVIDENCE_DIR")  # the owner-look transcript (step 5)
    if save:
        Path(save).mkdir(parents=True, exist_ok=True)
        (Path(save) / "transcript.txt").write_text(out + "\n", encoding="utf-8")
        (Path(save) / "transcript.html").write_text(html, encoding="utf-8")
    assert 'dir="rtl"' in html and "יום שלישי 14:00" in html and "&lt;" not in html


async def test_the_window_stops_and_says_what_to_start_when_the_api_is_not_there(
    chat: Chat, throwaway: Target
) -> None:
    class Down(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no api", request=request)

    shown: list[str] = []
    options = sim.Options(business="A", port=0, script=None)
    with pytest.raises(sim.SimError, match="make start"):
        await sim.command(
            throwaway.settings,
            options,
            sim.Transcript(out=shown.append),
            user=UserContext(user_id=chat.user),
            api_transport=Down(),
        )


async def test_the_demo_salons_connection_is_made_once_by_an_owner_on_their_own_session(
    throwaway: Target, auth_users: AuthUsers, api_engine: AsyncEngine
) -> None:
    owner, other = auth_users[0].id, auth_users[1].id
    (mine,) = seed(throwaway, Seed(owner, "B"))
    (theirs,) = seed(throwaway, Seed(other, "V", role="viewer"))
    factory = create_session_factory(api_engine)

    async def ensure(user: Any, business: Any) -> Any:
        async with user_session_scope(factory, UserContext(user_id=user)) as session:
            return await ensure_simulated_connection(session, business)

    first = await ensure(owner, mine)
    again = await ensure(owner, mine)
    assert (first.created, again.created) == (True, False)
    assert again.connection_id == first.connection_id
    assert first.account_id == f"sim.{mine}"
    assert throwaway.sql(
        "select provider || ':' || channel || ':' || status from "
        f"public.channel_connections where business_id = '{mine}'"
    ) == ["whatsapp_cloud:whatsapp:active"]
    assert throwaway.sql(
        f"select count(*) from public.audit_events where business_id = '{mine}' "
        "and action = 'channel.connected'"
    ) == ["1"]
    # A viewer may not connect; a stranger is told the business is not there.
    with pytest.raises(AppError) as viewer:
        await ensure(other, theirs)
    assert viewer.value.status_code == 403
    with pytest.raises(AppError) as stranger:
        await ensure(owner, theirs)
    assert stranger.value.status_code == 404
    assert throwaway.sql(
        "select count(*) from public.channel_connections "
        f"where business_id = '{theirs}'"
    ) == ["0"]


async def test_the_simulator_never_posts_as_a_real_number_and_lives_beside_it(
    throwaway: Target, auth_users: AuthUsers, api_engine: AsyncEngine
) -> None:
    """T318: a business with an active REAL connection (a Meta number id) gets its own
    simulated one beside it, never the real one; the real one is not touched."""
    owner = auth_users[0].id
    (mine,) = seed(throwaway, Seed(owner, "B"))
    (real,) = throwaway.sql(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) values ('{mine}', 'whatsapp', 'whatsapp_cloud', "
        "'104000000000001') returning id"
    )
    factory = create_session_factory(api_engine)

    async def ensure() -> Any:
        async with user_session_scope(factory, UserContext(user_id=owner)) as session:
            return await ensure_simulated_connection(session, mine)

    first, again = await ensure(), await ensure()
    assert (first.created, again.created) == (True, False)
    assert str(first.connection_id) != real and first.account_id == f"sim.{mine}"
    assert again.connection_id == first.connection_id
    assert throwaway.sql(
        "select provider_account_id || ':' || simulated::text || ':' || status "
        f"from public.channel_connections where business_id = '{mine}' "
        "order by simulated"
    ) == ["104000000000001:false:active", f"sim.{mine}:true:active"]


# --- /newchat (T324, D6) --------------------------------------------------------------


def _chat_of(target: Target, business: uuid.UUID, user_id: str) -> None:
    """A WhatsApp contact `user_id` of `business` with one chat on its live version."""
    (contact,) = target.sql(
        f"insert into public.contacts (business_id) values ('{business}') returning id"
    )
    target.sql(
        "insert into public.contact_identities (business_id, channel, "
        f"provider_user_id, contact_id) values ('{business}', 'whatsapp', "
        f"'{user_id}', '{contact}'); "
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) select business_id, snapshot_id, 'whatsapp', '{contact}' "
        f"from public.active_snapshots where business_id = '{business}'"
    )


async def test_newchat_ages_only_her_newest_chat_and_her_next_turn_opens_a_new_one(
    chat: Chat, throwaway: Target
) -> None:
    """`/newchat`'s own SQL, through the window's own psql runner, on the throwaway
    database: this customer's newest chat and its events move 25 hours back; another
    customer's chat, the same WhatsApp id's chat in another business and every booking
    stay as they were. Her next message then opens a new chat, which is told the
    booking she made in the first."""
    await book_in_chat_a(chat)
    _chat_of(throwaway, chat.business, "IL.2222")
    (other_business,) = seed(throwaway, Seed(chat.user, "B"))
    publish(throwaway, other_business, chat.user)
    _chat_of(throwaway, other_business, USER_ID)
    hers = (
        f"select id from public.conversations where contact_id = '{chat.contact}' "
        "order by created_at"
    )
    (first,) = chat.table(hers)
    chats_before = dict(
        r.split("|")
        for r in throwaway.sql(
            "select id || '|' || extract(epoch from created_at) "
            "from public.conversations"
        )
    )
    events_sql = (
        "select seq || '|' || extract(epoch from created_at) "
        "from public.conversation_events order by seq"
    )
    events_before = dict(r.split("|") for r in throwaway.sql(events_sql))
    bookings_sql = (
        "select id || '|' || starts_at || '|' || created_at || '|' || contact_id "
        "from public.bookings order by id"
    )
    bookings_before = throwaway.sql(bookings_sql)

    local = Settings(
        app_env="local",
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    ager = sim.ChatAger(
        local,
        str(chat.business),
        USER_ID,
        run_sql=lambda sql, v: sim.local_psql(sql, v, database=throwaway.database),
        docker_check=lambda: None,
    )
    assert ager() == 1

    chats_after = dict(
        r.split("|")
        for r in throwaway.sql(
            "select id || '|' || extract(epoch from created_at) "
            "from public.conversations"
        )
    )
    for chat_id, before in chats_before.items():
        moved = float(before) - float(chats_after[chat_id])
        assert moved == (25 * 3600 if chat_id == first else 0), chat_id
    events_after = dict(r.split("|") for r in throwaway.sql(events_sql))
    in_first = set(
        throwaway.sql(
            "select seq from public.conversation_events "
            f"where conversation_id = '{first}'"
        )
    )
    assert in_first and set(events_after) == set(events_before)
    for seq, before in events_before.items():
        moved = float(before) - float(events_after[seq])
        assert moved == (25 * 3600 if seq in in_first else 0), seq
    assert throwaway.sql(bookings_sql) == bookings_before

    # Her next message, on the next day's clock: a new chat, told of the booking.
    chat.now += timedelta(days=1)
    await ask(chat, "מתי התור שלי?")
    assert chat.table(hers)[0] == first and len(chat.table(hers)) == 2
    assert "<earlier_bookings>" in told(chat)


# --- /flood and /fast (T320) ----------------------------------------------------------


async def play_crowd(
    chat: Chat,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    worker: Worker,
    script: str,
    tmp_path: Path,
    **changes: Any,
) -> str:
    """Play `script` through the real webhook, worker and window (as the test above),
    the flooder's counts read from the throwaway database. Returns what the window
    showed."""
    throwaway.sql(
        f"update public.businesses set name = 'מספרת דנה' where id = '{chat.business}'"
    )
    app = create_app(
        webhook_settings(throwaway.settings),
        jobs=ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS),
        webhook_door=DatabaseDoor(chat.engine, job_role=built[1].role),
    )
    path = tmp_path / "crowd.txt"
    path.write_text(script, encoding="utf-8")
    stats = sim.CrowdStats(
        throwaway.settings,
        str(chat.business),
        run_sql=lambda sql, v: sim.local_psql(sql, v, database=throwaway.database),
        docker_check=lambda: None,
        refusal=lambda settings: None,
    )
    shown: list[str] = []
    options = sim.Options(
        api="http://test",
        user_id=USER_ID,
        script=path,
        html=tmp_path / "crowd.html",
        port=0,
        on_listening=worker.listening,
        app_secret=SECRET,
        verify_token=TOKEN,
        clock=worker.clock,
        crowd_stats=stats,
        timing=sim.Timing(
            status_gap=0.15,
            reply_timeout=20,
            settle=0.5,
            silent_wait=1.0,
            burst_gap=0.02,
        ),
        **changes,
    )
    await sim.command(
        throwaway.settings,
        options,
        sim.Transcript(out=shown.append),
        user=UserContext(user_id=chat.user),
        api_transport=httpx.ASGITransport(app=app),
    )
    return "\n".join(shown)


def test_the_flood_counts_are_read_in_a_read_only_transaction() -> None:
    """The guarantee is in the SQL, not only in its words: a write inside it fails."""
    lines = [line.strip() for line in sim.CROWD_SQL.splitlines() if line.strip()]
    assert lines[0] == "begin read only;" and lines[-1] == "commit;"
    assert not any(
        word in sim.CROWD_SQL.lower() for word in ("insert ", "update ", "delete ")
    )


async def test_the_flood_summary_counts_no_owner_reply_as_one_of_hers(
    chat: Chat, throwaway: Target
) -> None:
    """T309: an owner's reply (an outbound row with no turn) is no turn and no part of
    the customer's flood: the counts are the same with it there."""
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run()
    (conversation,) = chat.chats()
    stats = sim.CrowdStats(
        throwaway.settings,
        str(chat.business),
        run_sql=lambda sql, v: sim.local_psql(sql, v, database=throwaway.database),
        docker_check=lambda: None,
        refusal=lambda settings: None,
    )
    before = stats(USER_ID)
    staff_reply_row(chat, conversation, "wamid.staff.1")
    assert stats(USER_ID) == before
    assert before[:3] == (1, 1, 1)


async def test_flood_slows_a_new_customer_tells_her_once_and_answers_you_meanwhile(
    chat: Chat,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    tmp_path: Path,
) -> None:
    """`/flood 1` on lowered limits (a minute is 6 s, a turn window 3 s with two turns
    in it, three replies in the roll): the flooder's batches wait, her third reply is
    her last, her contact line comes once, and the customer of the window, writing
    meanwhile, is answered as always."""
    tight = replace(
        LIMITS,
        turns_per_window=2,
        window_seconds=3.0,
        replies_per_day=3,
        parts_per_day=12,
    )
    chat.model.queue += [said(f"תשובה {n}") for n in range(60)]
    async with Worker(chat, limits=tight, max_quiet_seconds=1.0) as worker:
        out = await play_crowd(
            chat,
            throwaway,
            built,
            worker,
            "/flood 1\n# you, meanwhile\nשלום\n",
            tmp_path,
            flood=sim.FloodPlan(
                line_seconds=0.15, voice_notes=3, minute_seconds=6.0, drain_seconds=4.0
            ),
        )
    assert worker.errors == []
    # Her contact line came once; she was slowed (a wait), then stopped (the replies).
    shown = texts.CONTACT_LIMIT["he"][: sim.FLOOD_SHOWN_CHARS]
    assert out.count(f"[flood] her> {shown}") == 1
    assert "1 of them her contact line" in out
    codes = chat.audited()
    assert "contact_throttled" in codes and "contact_cap" in codes
    # The summary reads her counts from the database: at most the parts limit and one.
    counts = [line for line in out.splitlines() if "the salon recorded" in line]
    (parts,) = re.findall(r"in (\d+) parts", counts[0])
    assert 1 <= int(parts) <= tight.parts_per_day + 1
    assert "model spend was" in counts[0]
    # You were answered, with no wait note, while she flooded.
    assert "No reply arrived" not in out
    assert (
        chat.number(
            "select count(*) from public.conversation_events e "
            "join public.conversations c on c.business_id = e.business_id "
            "and c.id = e.conversation_id "
            f"where c.contact_id = '{chat.contact}' and e.kind = 'reply'"
        )
        == 1
    )
    assert worker.errors == []


async def test_fast_books_with_every_reply_inside_the_limit_and_taps_her_first_time(
    chat: Chat,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    tmp_path: Path,
) -> None:
    """`/fast` on the real limits: 12 turns, 0.1 to 0.3 s after each reply, the fourth
    a tap on the first hour she offered; no reply waits and each delay is shown."""
    chat.model.queue += [
        said("שלום! במה אפשר לעזור?"),
        said("בשמחה. איזה יום נוח לך?"),
        offering("יש לי כמה שעות פנויות ביום שלישי:", HOURS),
        said("לאשר תספורת אישה ביום שלישי בשעה 09:00?"),
        *[said(f"תשובה {n}") for n in range(8)],
    ]
    async with Worker(chat) as worker:
        out = await play_crowd(
            chat,
            throwaway,
            built,
            worker,
            "/fast\n",
            tmp_path,
            fast=sim.FastPlan(turns=12, delay_min=0.1, delay_max=0.3),
        )
    assert worker.errors == []
    assert chat.asked() == 12
    assert "the slowest" in out and "(within 30 s)" in out
    assert out.count("[fast] turn ") == 12 and "OVER" not in out
    assert "no reply within" not in out
    # Her fourth message was the tap on the first hour of the list.
    assert HOURS[0] in str(chat.model.requests[3].messages[-1].content)
    assert chat.audited() == []  # nothing waited, nothing stopped
