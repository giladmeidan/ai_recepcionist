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
import time
import uuid
from collections.abc import AsyncIterator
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
from tests.integration.test_whatsapp_returning_customer import (
    ask,
    book_in_chat_a,
    told,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    USER_ID,
    Chat,
    booking,
    chat,
    engine,
    said,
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

    def __init__(self, chat: Chat) -> None:
        self.chat = chat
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
            try:
                await run_whatsapp_turn(
                    self.chat.deps(
                        messaging=self.adapter,
                        clock=self.clock,
                        quiet_gap_seconds=self.QUIET_GAP,
                    ),
                    self.chat.business,
                    self.chat.payload(),
                )
            except Exception as error:  # noqa: BLE001 - reported by the test
                self.errors.append(error)
            await asyncio.sleep(0.1)

    async def __aenter__(self) -> Self:
        self._task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._stop.set()
        self._ready.set()
        assert self._task is not None
        await self._task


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
        said("לאשר תספורת אישה, שלישי 1.6 בשעה 10:00?"),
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
            settle=0.8,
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
    assert "reused (acc-a)" in out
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
    # greeting, tap, list, read-back, booking (two calls), burst, swap
    assert chat.asked() == 8
    # A burst is one turn; the swap was read in the order it was SENT.
    assert "היי\nרציתי עוד תור\nתספורת" in str(
        chat.model.requests[6].messages[-1].content
    )
    assert "ראשונה\nשנייה" in str(chat.model.requests[7].messages[-1].content)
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
    throwaway: Target, auth_users: AuthUsers, engine: AsyncEngine
) -> None:
    owner, other = auth_users[0].id, auth_users[1].id
    (mine,) = seed(throwaway, Seed(owner, "B"))
    (theirs,) = seed(throwaway, Seed(other, "V", role="viewer"))
    factory = create_session_factory(engine)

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
