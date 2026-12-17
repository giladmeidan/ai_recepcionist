"""`make whatsapp-sim` (T315 step 5): play a WhatsApp customer of the demo salon on this
laptop. You type Hebrew; she answers as WhatsApp would show it (text, up to three reply
buttons, a list); you book a slot from the list.

    make start                  # the API, the worker and the web app (one terminal)
    make whatsapp-sim           # this window
    uv run --locked --all-packages python scripts/whatsapp_sim.py --script FILE

THE REAL PATH. Nothing here talks to her directly. A message is a signed Cloud-API body
(`PayloadBuilder`, signed with the local test app secret) posted to the API's own
webhook `/v1/webhooks/whatsapp`; the API stores it once and wakes the worker's turn; the
worker answers through the simulator's `MessagingPort` adapter, which posts the Graph
API's send body to THIS window (a listener on 127.0.0.1:8765); this window shows it, and
answers with the statuses Meta would send (sent, delivered, read), as signed webhooks
too. So duplicates, the quiet gap, the 24-hour window, the numbered-text fallback and
the booking all behave as they will on a real number.

WHAT YOU TYPE
  anything             a text message
  /tap N               tap option N of her last buttons or list (a button reply or a
                       list reply with her id for it); a number you type as text counts
                       only when she offered numbered text
  /dup                 send the last message again, the same bytes (Meta's retry): no
                       second reply
  /swap A | B          send A then B, delivered as B then A: one reply, read in order
  /burst A | B | C     three messages in a row: one reply
  /voice               a voice note: one polite text-only reply
  /image [caption]     an image: the same
  /late [text]         a message sent 25 hours ago: no reply (it is recorded)
  /newchat             your last chat ends: it is aged 25 hours in the LOCAL database,
                       so your next message starts a new chat (T324); bookings, the
                       calendar and the clock are untouched
  /flood [MINUTES]     a NEW customer floods the salon in the background (T320): a
                       distinct line every 2 seconds and 20 voice notes, until her
                       contact line arrives and 2 minutes more (at most 45 minutes),
                       or for MINUTES minutes; you go on chatting as yourself
  /fast                another NEW customer plays a 12-turn booking, answering 5 to
                       10 seconds after each reply and tapping her first offered
                       time; each reply's delay is shown
  /wait SECONDS        wait (script mode)
  /help, /quit

`--script FILE` reads one line each (a line starting with `#` is a heading in the
transcript) and waits for her reply after each. At the end the whole conversation is
also written as a page (`--html FILE`; by default `whatsapp-sim-transcript.html` in the
temp folder) for a terminal that shows Hebrew back to front: a terminal that does no
right-to-left shows each Hebrew word with its letters reversed.

THE SAME WAY IN AS THE APP. The window signs in as the demo account (the demo salon's
owner) and makes or reuses the salon's WhatsApp connection through the `channels`
service on the owner's own session (RLS applies, an audit event is written): no
service-role key, no SQL of its own. LOCAL ONLY: it refuses, before anything is sent,
unless the stack is on this computer (`demo_salon.refusal`), and the signing secret
below is a test value, never Meta's.

`/flood` and `/fast` (T320) are other customers of the same salon, each with her own
WhatsApp id, signed and posted through the same webhook, answered through the same
listener (her replies are routed by the recipient id). Every number of the flood and of
the fast customer is a named constant of `FloodPlan` and `FastPlan` below, set by a
command-line option; the protection limits themselves are the worker's settings
(`WHATSAPP_CONTACT_*`). At the end of a flood the window prints its summary; the
flooder's turns, replies, parts and model spend are read (read only) from the local
database the way `/newchat` reaches it.

`/newchat` (T324, ADR-037) is the one thing that writes to the database directly: a chat
ends when it has been idle 24 hours by the DATABASE's clock (`latest_contact_chat`), so
to try a returning customer on a laptop the window moves this customer's newest chat
(its row and its events, nothing else) 25 hours back, as the integration tests do,
through `docker exec psql` on the local database container (as `make demo-brain
FRESH=1` removes its account). It refuses, and changes nothing, unless the stack is this
computer's (`demo_salon.refusal`, checked again at the command) and Docker is a local
socket (`run_evals.docker_refusal`). The business and the customer's WhatsApp id reach
psql as variables, never inside the SQL text.
"""

import argparse
import asyncio
import contextlib
import html
import importlib
import json
import random
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from aibos_api.core.db import (
    SessionFactory,
    create_engine,
    create_session_factory,
    session_scope,
)
from aibos_api.core.settings import (
    LOCAL_TEST_APP_SECRET,
    LOCAL_TEST_VERIFY_TOKEN,
    Settings,
    load_settings,
)
from aibos_api.modules.channels import (
    Customer,
    PayloadBuilder,
    ensure_simulated_connection,
)
from aibos_api.modules.channels.builder import Delivery, Update
from aibos_api.modules.channels.simulator import SIM_HOST, SIM_PORT
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.receptionist import whatsapp_texts as texts
from pydantic import ValidationError
from sqlalchemy import text

demo_salon: Any = importlib.import_module("demo_salon")

# The platform's two test values (no real secret exists before T318). `scripts/start.sh`
# gives the API and the worker the same two; a test pins that they agree.
LOCAL_APP_SECRET = LOCAL_TEST_APP_SECRET
LOCAL_VERIFY_TOKEN = LOCAL_TEST_VERIFY_TOKEN
API_ADDRESS = "http://127.0.0.1:8010"
WEBHOOK_PATH = "/v1/webhooks/whatsapp"
DEFAULT_PHONE = "972501234567"
DEFAULT_USER_ID = "IL.13491208655302741918"
RUNBOOK = "docs/runbooks/whatsapp-simulator.md"

NO_TABLES = (
    "The WhatsApp tables are not on this database yet (T315's migration is applied "
    "when the task merges). Nothing was done."
)
API_DOWN = (
    "The API is not answering on 127.0.0.1:8010. Start it in another terminal:  "
    "make start"
)
WEBHOOK_OFF = (
    "The API is running but its WhatsApp webhook is off or has other secrets. Stop it "
    "and start it with:  make start"
)
NO_REPLY = (
    "No reply arrived. Is `make start` running (the API AND the worker), is the salon "
    "published (`make demo`) and is ANTHROPIC_API_KEY set in .env? See " + RUNBOOK
)
HELP = """  anything             a text message
  /tap N               tap option N of her last buttons or list
  /dup                 send the last message again (Meta's retry): no second reply
  /swap A | B          send A then B, delivered as B then A: one reply, read in order
  /burst A | B | C     three messages in a row: one reply
  /voice               a voice note: one polite text-only reply
  /image [caption]     an image: the same
  /late [text]         a message sent 25 hours ago: no reply (it is recorded)
  /newchat             your last chat ends (aged 25 hours in the local database);
                       bookings, the calendar and the clock are untouched
  /flood [MINUTES]     a new customer floods the salon in the background (until her
                       contact line arrives and 2 minutes more, or MINUTES minutes)
  /fast                a new customer plays a fast 12-turn booking, delays shown
  /wait SECONDS        wait
  /quit                stop"""


NEW_CHAT_DONE = (
    "Your last chat is now 25 hours old in the local database: your next message "
    "starts a new chat. Bookings, the calendar and the clock are untouched."
)
NEW_CHAT_NONE = "You have no chat yet: nothing was aged."

# `/newchat` (T324, D6): the customer's newest WhatsApp chat in this business, and its
# events, 25 hours back. psql fills `:'business'` and `:'user_id'` as quoted literals
# from `-v` arguments: neither is ever part of this text. It prints how many chats it
# aged (0 or 1).
NEW_CHAT_SQL = """\
with chat as (
  select c.business_id, c.id from public.conversations c
  join public.contact_identities i
    on i.business_id = c.business_id and i.contact_id = c.contact_id
  where c.business_id = :'business' and c.channel = 'whatsapp'
    and i.channel = 'whatsapp' and i.provider_user_id = :'user_id'
  order by c.created_at desc, c.id desc
  limit 1
), events as (
  update public.conversation_events e
  set created_at = e.created_at - interval '25 hours'
  from chat where e.business_id = chat.business_id and e.conversation_id = chat.id
  returning 1
), aged as (
  update public.conversations c
  set created_at = c.created_at - interval '25 hours'
  from chat where c.business_id = chat.business_id and c.id = chat.id
  returning 1
)
select count(*) from aged;
"""


def local_psql(
    sql: str,
    variables: Mapping[str, str],
    *,
    database: str = "postgres",
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    """`psql -U postgres` in the local database container, `sql` on stdin, each of
    `variables` as `-v name=value` (an argument, never a shell word). The lines it
    printed. The caller checked first that the stack and Docker are this computer's."""
    run_evals: Any = importlib.import_module("run_evals")
    args = ["docker", "exec", "-i", run_evals.db_container()]
    args += ["psql", "-U", "postgres", "-d", database, "-X", "-q", "-At"]
    args += ["-v", "ON_ERROR_STOP=1"]
    for name, value in variables.items():
        args += ["-v", f"{name}={value}"]
    args += ["-f", "-"]
    try:
        done = run(args, input=sql, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is None or done.returncode != 0:
        raise SimError(
            "Could not reach the local database. Is Docker running? (make up starts "
            "it.) Nothing was changed."
        )
    return done.stdout.splitlines()


def _docker_refusal() -> str | None:
    run_evals: Any = importlib.import_module("run_evals")
    reason: str | None = run_evals.docker_refusal(run_evals.environment())
    return reason


@dataclass(frozen=True)
class ChatAger:
    """`/newchat` for one customer of one business: the guards, then `NEW_CHAT_SQL`.
    Returns how many chats it aged (0: she has none yet)."""

    settings: Settings
    business_id: str
    user_id: str
    run_sql: Callable[[str, Mapping[str, str]], list[str]] = local_psql
    docker_check: Callable[[], str | None] = _docker_refusal

    def __call__(self) -> int:
        reason = demo_salon.refusal(self.settings) or self.docker_check()
        if reason is not None:
            raise SimError(
                "/newchat only runs on your own computer's local stack. "
                f"{reason} Nothing was changed."
            )
        printed = self.run_sql(
            NEW_CHAT_SQL, {"business": self.business_id, "user_id": self.user_id}
        )
        return int(printed[-1]) if printed else 0


# --- what she sent, as WhatsApp shows it ----------------------------------------------


@dataclass(frozen=True)
class Option:
    """A button or a list row she offered: the id a tap sends, its title."""

    number: int
    id: str
    title: str
    kind: str  # "button" or "list"


@dataclass
class Reply:
    """One message from her, as the window received it."""

    id: str  # the provider's id the window gave it (wamid)
    kind: str  # "text", "buttons" or "list"
    body: str
    options: tuple[Option, ...] = ()
    list_button: str = ""
    to: str = ""  # the user id she was sent to (routes the reply to its customer)

    @property
    def tappable(self) -> bool:
        return bool(self.options)


def parse_send_body(body: dict[str, Any], reply_id: str) -> Reply:
    """A Graph API send body (text, reply buttons, list) as a `Reply`. Raises
    `ValueError` for anything else."""
    kind = body.get("type")
    to = str(body.get("recipient") or "")
    if kind == "text":
        return Reply(reply_id, "text", str(body["text"]["body"]), to=to)
    if kind != "interactive":
        raise ValueError("unsupported message type")
    interactive = body["interactive"]
    text_ = str(interactive["body"]["text"])
    if interactive["type"] == "button":
        options = tuple(
            Option(number, str(b["reply"]["id"]), str(b["reply"]["title"]), "button")
            for number, b in enumerate(interactive["action"]["buttons"], 1)
        )
        return Reply(reply_id, "buttons", text_, options, to=to)
    if interactive["type"] == "list":
        rows = [r for s in interactive["action"]["sections"] for r in s["rows"]]
        options = tuple(
            Option(number, str(r["id"]), str(r["title"]), "list")
            for number, r in enumerate(rows, 1)
        )
        return Reply(
            reply_id,
            "list",
            text_,
            options,
            str(interactive["action"]["button"]),
            to,
        )
    raise ValueError("unsupported interactive type")


def render_reply(reply: Reply) -> list[str]:
    """The lines shown in the terminal. A left edge only: a right edge would not line up
    around Hebrew."""
    lines = ["  ┌─ her ─────────────"]
    lines += [f"  │ {line}" for line in reply.body.splitlines() or [""]]
    if reply.kind == "buttons":
        lines.append("  ├─ reply buttons ───")
        lines += [f"  │ [{o.number}] {o.title}" for o in reply.options]
    elif reply.kind == "list":
        lines.append(f"  ├─ list: ( {reply.list_button} ) ───")
        lines += [f"  │ ({o.number}) {o.title}" for o in reply.options]
    lines.append("  └───────────────────")
    return lines


# --- the transcript -----------------------------------------------------


@dataclass
class Event:
    who: str  # "me", "her" or "note"
    lines: list[str]
    options: tuple[Option, ...] = ()
    list_button: str = ""


def _print(line: str) -> None:
    print(line, flush=True)


@dataclass
class Transcript:
    """Everything shown, kept for the page. `say` prints; `me`, `her` and `note` print
    and keep."""

    events: list[Event] = field(default_factory=list)
    out: Callable[[str], None] = field(default_factory=lambda: _print)

    def say(self, line: str = "") -> None:
        self.out(line)

    def note(self, line: str) -> None:
        self.events.append(Event("note", [line]))
        self.out(f"  # {line}" if line else "")

    def me(self, label: str, *, show: bool = True, page: str | None = None) -> None:
        self.events.append(Event("me", [page or label]))
        if show:
            self.out(f"  me> {label}")

    def her(self, reply: Reply) -> None:
        self.events.append(
            Event("her", reply.body.splitlines(), reply.options, reply.list_button)
        )
        for line in render_reply(reply):
            self.out(line)

    def page(self, title: str) -> str:
        return render_page(title, self.events)


_CSS = """
body{font-family:-apple-system,Helvetica,Arial,sans-serif;background:#efeae2;margin:0;
padding:16px;direction:rtl}
main{max-width:520px;margin:auto}
.b{padding:8px 12px;border-radius:10px;margin:6px 0;max-width:85%;white-space:pre-wrap;
box-shadow:0 1px 1px #0002}
.me{background:#d9fdd3;margin-right:0;margin-left:auto}
.her{background:#fff;margin-left:0;margin-right:auto}
.n{color:#667781;font-size:13px;text-align:center;margin:14px 0 4px}
.o{display:block;margin-top:6px;padding:6px;border-top:1px solid #0001;color:#027eb5;
text-align:center}
.l{color:#667781;font-size:12px;display:block;margin-top:4px}
"""


def render_page(title: str, events: Sequence[Event]) -> str:
    body: list[str] = []
    for event in events:
        text_ = "<br>".join(html.escape(line) for line in event.lines)
        if event.who == "note":
            body.append(f'<div class="n" dir="auto">{text_}</div>')
            continue
        extra = ""
        if event.list_button:
            extra += f'<span class="l">{html.escape(event.list_button)} ▾</span>'
        for option in event.options:
            extra += f'<span class="o" dir="auto">{html.escape(option.title)}</span>'
        body.append(f'<div class="b {event.who}" dir="auto">{text_}{extra}</div>')
    return (
        '<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style>"
        f"<main>{''.join(body)}</main></html>\n"
    )


# --- the window: where her replies arrive -------------------------------


class Window:
    """The listener the simulator's adapter posts to: `POST /v1/<account>/messages` with
    a Graph API send body. It answers as Meta does (`{"messages": [{"id": ...}]}`) and
    hands each message to `on_reply`. A few lines of HTTP, no framework: the adapter is
    the only client."""

    def __init__(
        self,
        account_id: str,
        run: str,
        on_reply: Callable[[Reply], None],
        *,
        port: int = SIM_PORT,
    ) -> None:
        self._account_id = account_id
        self._run = run
        self._on_reply = on_reply
        self._want_port = port
        self._server: asyncio.AbstractServer | None = None
        self._count = 0
        self.port = port

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, SIM_HOST, self._want_port
        )
        self.port = self._server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        status, payload = 400, {"error": "bad request"}
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
            request_line, *header_lines = head.split("\r\n")
            method, path, _ = request_line.split(" ", 2)
            headers = {
                k.strip().lower(): v.strip()
                for k, _, v in (h.partition(":") for h in header_lines if h)
            }
            size = int(headers.get("content-length", "0"))
            if size > 1_000_000:
                raise ValueError("too large")
            raw = await reader.readexactly(size)
            status, payload = self._route(method, path, raw)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            data = json.dumps(payload).encode()
            phrase = "OK" if status == 200 else "Error"
            writer.write(
                f"HTTP/1.1 {status} {phrase}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                + data
            )
            with contextlib.suppress(ConnectionError):
                await writer.drain()
            writer.close()

    def _route(self, method: str, path: str, raw: bytes) -> tuple[int, dict[str, Any]]:
        if method != "POST" or path != f"/v1/{self._account_id}/messages":
            return 404, {"error": "not found"}
        try:
            self._count += 1
            wamid = f"wamid.simout.{self._run}.{self._count}"
            reply = parse_send_body(json.loads(raw), wamid)
        except (ValueError, KeyError, TypeError):
            return 400, {"error": "unsupported body"}
        self._on_reply(reply)
        return 200, {"messaging_product": "whatsapp", "messages": [{"id": wamid}]}


# --- the customer -------------------------------------------------------


@dataclass(frozen=True)
class Timing:
    status_gap: float = 0.4  # between sent, delivered and read
    reply_timeout: float = 90.0  # the first reply of a message may take the model
    settle: float = 2.5  # quiet time after her last part before the next input
    silent_wait: float = 8.0  # how long to watch for a reply that must not come
    burst_gap: float = 0.2  # between messages of a burst, a swap


def _body_of(update: Update) -> str:
    assert update.message is not None
    return str(update.message["text"]["body"])


class Chatter:
    """One customer talking to the salon: sends signed webhooks, receives her replies,
    answers with statuses."""

    def __init__(
        self,
        api: httpx.AsyncClient,
        builder: PayloadBuilder,
        transcript: Transcript,
        timing: Timing,
        *,
        echo: bool = True,
    ) -> None:
        self._echo = echo  # script mode shows what was typed; a prompt already did
        self._api = api
        self._builder = builder
        self._t = transcript
        self._timing = timing
        self.replies: list[Reply] = []
        self.arrivals: list[float] = []  # loop time of each reply, for the delays
        # `/newchat` (T324): ages the customer's newest chat, returns how many it aged.
        self.new_chat: Callable[[], int] | None = None
        self._arrived = asyncio.Event()
        self._last: Delivery | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    # her side

    def receive(self, reply: Reply) -> None:
        self.replies.append(reply)
        self.arrivals.append(asyncio.get_running_loop().time())
        self._t.her(reply)
        self._arrived.set()
        self._spawn(self._statuses(reply.id))

    def _spawn(self, work: Any) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _statuses(self, message_id: str) -> None:
        for state in ("sent", "delivered", "read"):
            await asyncio.sleep(self._timing.status_gap)
            await self._post(
                self._builder.deliver(self._builder.status(message_id, state))
            )

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    # the webhook

    async def _post(self, delivery: Delivery) -> None:
        response = await self._api.post(
            WEBHOOK_PATH, content=delivery.body, headers=delivery.headers
        )
        if response.status_code != 200:
            raise SimError(
                f"The API refused the message ({response.status_code}). "
                "Are the app secrets the same? Restart with:  make start"
            )

    async def _send(
        self,
        label: str,
        *updates: Update,
        plain: bool = False,
        page: str | None = None,
    ) -> None:
        self._t.me(label, show=self._echo or not plain, page=page)
        self._last = self._builder.deliver(*updates)
        await self._post(self._last)

    # what a customer can do; each returns whether a reply is expected

    async def text(self, body: str) -> bool:
        await self._send(body, self._builder.text(body), plain=True)
        return True

    async def tap(self, number: int) -> bool:
        offered = next((r for r in reversed(self.replies) if r.tappable), None)
        if offered is None:
            raise SimError("She has not offered buttons or a list to tap.")
        option = next((o for o in offered.options if o.number == number), None)
        if option is None:
            raise SimError(f"Her last choices are 1 to {len(offered.options)}.")
        make = (
            self._builder.button_reply
            if option.kind == "button"
            else self._builder.list_reply
        )
        await self._send(
            f"[tap {number}] {option.title}",
            make(option.id, option.title, context_id=offered.id),
            page=option.title,
        )
        return True

    async def duplicate(self) -> bool:
        if self._last is None:
            raise SimError("There is no message to send again yet.")
        self._t.me("[the same message again]", show=True)
        await self._post(self._builder.duplicate(self._last))
        return False

    async def voice(self) -> bool:
        await self._send("[voice note]", self._builder.audio())
        return True

    async def image(self, caption: str | None) -> bool:
        await self._send(
            "[image]" + (f" {caption}" if caption else ""), self._builder.image(caption)
        )
        return True

    async def late(self, body: str) -> bool:
        await self._send(f"[sent 25 hours ago] {body}", self._builder.late(body))
        return False

    async def end_chat(self) -> None:
        """`/newchat`: nothing is sent; the window says what changed and what did
        not."""
        if self.new_chat is None:
            raise SimError("/newchat is not available here.")
        aged = await asyncio.to_thread(self.new_chat)
        self._t.note(NEW_CHAT_DONE if aged else NEW_CHAT_NONE)

    async def burst(self, parts: list[str]) -> bool:
        for update in self._builder.burst(parts):
            await self._send(_body_of(update), update, plain=True)
            await asyncio.sleep(self._timing.burst_gap)
        return True

    async def swap(self, first: str, second: str) -> bool:
        for update in self._builder.swapped(first, second):
            await self._send(_body_of(update), update, plain=True)
            await asyncio.sleep(self._timing.burst_gap)
        return True

    # waiting

    async def watch(self, before: int, expect_reply: bool) -> None:
        """After an input: wait for her reply (and the rest of its parts), or, for an
        input that must get none, watch for the quiet time and say so."""
        if not expect_reply:
            await asyncio.sleep(self._timing.silent_wait)
            if len(self.replies) == before:
                self._t.note("no reply, as expected")
            return
        if not await self.await_reply(before):
            self._t.note(NO_REPLY)

    async def await_reply(self, before: int) -> bool:
        """Wait for a reply after the `before` already seen, then for the rest of its
        parts (`settle` of quiet). False when none came within `reply_timeout`."""
        if not await self._until_new(before, self._timing.reply_timeout):
            return False
        seen = len(self.replies)
        while await self._until_new(seen, self._timing.settle):
            seen = len(self.replies)
        return True

    async def _until_new(self, count: int, seconds: float) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while len(self.replies) <= count:
            self._arrived.clear()
            left = end - loop.time()
            if left <= 0:
                return False
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._arrived.wait(), left)
        return True

    async def drain(self, seconds: float) -> None:
        """Wait until no reply has come for `seconds`."""
        while await self._until_new(len(self.replies), seconds):
            pass


class SimError(Exception):
    """Something the owner can act on; the message says what."""


# --- the crowd: /flood and /fast (T320) -----------------------------------------------
#
# Other customers of the same salon, played in the background while you chat. Every
# number is a named constant here and an option of the command line (`--flood-*`,
# `--fast-*`); the limits that stop a flood are the worker's settings, not ours.

FLOOD_LINE_SECONDS = 2.0  # a distinct text line this often (--flood-line-seconds)
FLOOD_VOICE_NOTES = 20  # voice notes spread over the run (--flood-voice-notes)
FLOOD_SPREAD_MINUTES = 30.0  # the length they are spread over when no MINUTES is given
FLOOD_MAX_MINUTES = (
    45.0  # the longest a /flood without MINUTES runs (--flood-max-minutes)
)
FLOOD_TAIL_MINUTES = (
    2.0  # how long it goes on after her contact line (--flood-tail-minutes)
)
MINUTE_SECONDS = 60.0  # the length of a minute of /flood; a test shortens it
FAST_TURNS = 12  # the customer's messages (--fast-turns)
FAST_DELAY_MIN = 5.0  # she answers this long after a reply at the earliest
FAST_DELAY_MAX = 10.0  # ... and at the latest (--fast-delay-min, --fast-delay-max)
FAST_LIMIT_SECONDS = 30.0  # a reply later than this is flagged in the summary
FLOOD_DRAIN_SECONDS = 25.0  # quiet time after the last line before the summary
FLOOD_SHOWN_CHARS = 40  # how much of each reply to the flooder is shown

# `/fast`: what she writes, in order. None is "tap the first thing she offered" (a text
# "yes" when she offered nothing).
FAST_STEPS: tuple[str | None, ...] = (
    "שלום",
    "אני רוצה לקבוע תור לתספורת אישה",
    "מתי יש פנוי ביום שלישי?",
    None,
    "כן, מאשרת",
    "תודה! מה הכתובת של הסלון?",
    "ומה שעות הפתיחה?",
    "כמה עולה תספורת אישה?",
    "אפשר לשנות את התור אם אצטרך?",
    "מעולה, תודה רבה",
    "יש חניה בסביבה?",
    "יום טוב",
)
FAST_YES = "כן, בבקשה"
FLOOD_QUESTIONS = (
    "מה המחיר של תספורת",
    "יש לכם תור פנוי מחר",
    "איפה הסלון נמצא",
    "עד איזו שעה פתוח",
    "אפשר לקבוע צבע לשיער",
    "כמה זמן לוקחת החלקה",
)


@dataclass(frozen=True)
class FloodPlan:
    line_seconds: float = FLOOD_LINE_SECONDS
    voice_notes: int = FLOOD_VOICE_NOTES
    spread_minutes: float = FLOOD_SPREAD_MINUTES
    max_minutes: float = FLOOD_MAX_MINUTES
    tail_minutes: float = FLOOD_TAIL_MINUTES
    minute_seconds: float = MINUTE_SECONDS
    drain_seconds: float = FLOOD_DRAIN_SECONDS

    def voice_every(self, minutes: float | None) -> float:
        """Seconds between voice notes: spread over MINUTES, else over the usual
        length."""
        span = (minutes if minutes is not None else self.spread_minutes) * (
            self.minute_seconds
        )
        return span / max(1, self.voice_notes)

    def done(
        self, elapsed: float, line_at: float | None, minutes: float | None
    ) -> bool:
        """Whether to stop sending, `elapsed` seconds into the run. With MINUTES: at
        that length, whatever happens. Without: `tail_minutes` after her contact line
        arrived (`line_at`, seconds into the run), and at `max_minutes` at the
        latest."""
        if minutes is not None:
            return elapsed >= minutes * self.minute_seconds
        if elapsed >= self.max_minutes * self.minute_seconds:
            return True
        return (
            line_at is not None
            and elapsed - line_at >= self.tail_minutes * self.minute_seconds
        )


@dataclass(frozen=True)
class FastPlan:
    turns: int = FAST_TURNS
    delay_min: float = FAST_DELAY_MIN
    delay_max: float = FAST_DELAY_MAX
    limit_seconds: float = FAST_LIMIT_SECONDS


def flood_line(number: int, rng: random.Random) -> str:
    """A text line no other line equals (the protection ignores a repeated text)."""
    return f"{rng.choice(FLOOD_QUESTIONS)}? (שאלה {number})"


@dataclass
class CrowdTranscript(Transcript):
    """What a background customer shows: one short line per reply, and nothing kept for
    the page."""

    label: str = ""
    on_reply: Callable[[Reply], None] | None = None

    def me(self, label: str, *, show: bool = True, page: str | None = None) -> None:
        return

    def note(self, line: str) -> None:
        self.out(f"  [{self.label}] {line}")

    def her(self, reply: Reply) -> None:
        if self.on_reply is not None:
            self.on_reply(reply)
        first = (reply.body.splitlines() or [""])[0]
        shown = first[:FLOOD_SHOWN_CHARS] + (
            "..." if len(first) > FLOOD_SHOWN_CHARS else ""
        )
        self.out(f"  [{self.label}] her> {shown}")


CROWD_SQL = """\
begin read only;
with who as (
  select i.contact_id from public.contact_identities i
  where i.business_id = :'business' and i.channel = 'whatsapp'
    and i.provider_user_id = :'user_id'
)
select
  (select count(*) from public.conversation_events e
     join public.conversations c
       on c.business_id = e.business_id and c.id = e.conversation_id
    where c.business_id = :'business' and c.contact_id in (select contact_id from who)
      and e.kind = 'customer_message'),
  (select count(*) from (select distinct m.conversation_id, m.turn
     from public.channel_messages m
    where m.business_id = :'business' and m.direction = 'outbound'
      and m.turn is not null and m.delivery_status <> 'failed'
      and m.contact_id in (select contact_id from who)) r),
  (select count(*) from public.channel_messages m
    where m.business_id = :'business' and m.direction = 'outbound'
      and m.turn is not null and m.delivery_status <> 'failed'
      and m.contact_id in (select contact_id from who)),
  (select coalesce(sum(l.cost_usd), 0) from public.llm_calls l
     join public.conversations c
       on c.business_id = l.business_id and c.id = l.conversation_id
    where c.business_id = :'business' and c.contact_id in (select contact_id from who));
commit;
"""


@dataclass(frozen=True)
class CrowdStats:
    """What the flood cost, read (only read) from the local database the way `/newchat`
    reaches it: the same guards. (turns, replies, parts, model spend in USD)."""

    settings: Settings
    business_id: str
    run_sql: Callable[[str, Mapping[str, str]], list[str]] = local_psql
    docker_check: Callable[[], str | None] = _docker_refusal
    refusal: Callable[[Settings], str | None] = lambda s: demo_salon.refusal(s)

    def __call__(self, user_id: str) -> tuple[int, int, int, str]:
        reason = self.refusal(self.settings) or self.docker_check()
        if reason is not None:
            raise SimError(
                f"The counts are read only on this computer's stack. {reason}"
            )
        printed = self.run_sql(
            CROWD_SQL, {"business": self.business_id, "user_id": user_id}
        )
        turns, replies, parts, spend = printed[-1].split("|")
        return int(turns), int(replies), int(parts), spend


def new_customer(rng: random.Random) -> Customer:
    """A customer nobody has seen: her own WhatsApp user id and phone."""
    number = "".join(rng.choice("0123456789") for _ in range(20))
    phone = "9725" + "".join(rng.choice("0123456789") for _ in range(8))
    return Customer(f"IL.{number}", phone)


@dataclass
class _FloodState:
    line_at: float | None = None  # seconds into the run when her contact line came
    contact_lines: int = 0


class Crowd:
    """The other customers: starts them, routes her replies to the right one, waits for
    them or stops them, and prints each one's summary."""

    def __init__(
        self,
        *,
        main: Chatter,
        make_chatter: Callable[[Customer, CrowdTranscript], Chatter],
        out: Callable[[str], None],
        flood: FloodPlan,
        fast: FastPlan,
        stats: Callable[[str], tuple[int, int, int, str]] | None,
        rng: random.Random | None = None,
    ) -> None:
        self._main = main
        self._make = make_chatter
        self._out = out
        self._flood = flood
        self._fast = fast
        self._stats = stats
        self._rng = rng or random.Random()
        self._routes: dict[str, Chatter] = {}
        self._chatters: list[Chatter] = []
        self._tasks: list[asyncio.Task[None]] = []

    def route(self, reply: Reply) -> None:
        self._routes.get(reply.to, self._main).receive(reply)

    def _customer(
        self, label: str, on_reply: Callable[[Reply], None] | None = None
    ) -> tuple[Customer, Chatter]:
        who = new_customer(self._rng)
        transcript = CrowdTranscript(out=self._out, label=label, on_reply=on_reply)
        chatter = self._make(who, transcript)
        self._routes[who.user_id] = chatter
        self._chatters.append(chatter)
        return who, chatter

    # /flood

    def start_flood(self, minutes: float | None) -> None:
        told = (
            f"until her contact line arrives and {self._flood.tail_minutes:g} more "
            "minutes"
            if minutes is None
            else f"for {minutes:g} min"
        )
        self._out(
            f"  [flood] a new customer floods the salon {told}; you can keep chatting."
        )
        self._spawn(self._run_flood(minutes))

    async def _run_flood(self, minutes: float | None) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        state = _FloodState()

        def seen(reply: Reply) -> None:
            if reply.body == texts.CONTACT_LIMIT["he"]:
                state.contact_lines += 1
                if state.line_at is None:
                    state.line_at = loop.time() - started

        who, chatter = self._customer("flood", seen)
        plan = self._flood
        lines = voices = 0
        cancelled = False
        try:
            while not plan.done(loop.time() - started, state.line_at, minutes):
                due = int((loop.time() - started) // plan.voice_every(minutes))
                if voices < min(plan.voice_notes, due):
                    voices += 1
                    await chatter.voice()
                lines += 1
                await chatter.text(flood_line(lines, self._rng))
                await asyncio.sleep(plan.line_seconds)
        except asyncio.CancelledError:
            cancelled = True
        except (SimError, httpx.HTTPError) as problem:
            self._out(f"  [flood] stopped: {problem}")
        # Her last replies: the worker is still answering what she sent.
        if not cancelled:
            await chatter.drain(plan.drain_seconds)
        seconds = loop.time() - started
        self._out(
            f"  [flood] done after {seconds:.0f} s: {lines} lines and {voices} voice "
            f"notes sent; {len(chatter.replies)} messages came back, "
            f"{state.contact_lines} of them her contact line."
        )
        await self._summary(who.user_id)

    async def _summary(self, user_id: str) -> None:
        if self._stats is None:
            return
        try:
            turns, replies, parts, spend = await asyncio.to_thread(self._stats, user_id)
        except SimError as problem:
            self._out(f"  [flood] {problem}")
            return
        self._out(
            f"  [flood] the salon recorded {turns} turns for her, sent {replies} "
            f"replies in {parts} parts; her model spend was {spend} USD."
        )

    # /fast

    def start_fast(self) -> None:
        plan = self._fast
        self._out(
            f"  [fast] a new customer plays a {plan.turns}-turn booking, answering "
            f"{plan.delay_min:g} to {plan.delay_max:g} s after each reply."
        )
        self._spawn(self._run_fast())

    async def _run_fast(self) -> None:
        loop = asyncio.get_running_loop()
        plan = self._fast
        _, chatter = self._customer("fast")
        delays: list[float] = []
        mark = 0  # her replies before this index are older than her last message
        try:
            for turn in range(1, plan.turns + 1):
                step = FAST_STEPS[min(turn, len(FAST_STEPS)) - 1]
                before, sent_at = len(chatter.replies), loop.time()
                offered = any(r.tappable for r in chatter.replies[mark:])
                mark = len(chatter.replies)
                if step is None and offered:
                    await chatter.tap(1)
                else:
                    await chatter.text(FAST_YES if step is None else step)
                if not await chatter.await_reply(before):
                    self._out(f"  [fast] turn {turn}: no reply within the timeout.")
                    continue
                delay = chatter.arrivals[before] - sent_at
                delays.append(delay)
                flag = (
                    ""
                    if delay <= plan.limit_seconds
                    else f"  <-- over {plan.limit_seconds:g} s"
                )
                self._out(f"  [fast] turn {turn}: reply in {delay:.1f} s{flag}")
                since_last = loop.time() - chatter.arrivals[-1]
                await asyncio.sleep(
                    max(
                        0.0,
                        self._rng.uniform(plan.delay_min, plan.delay_max) - since_last,
                    )
                )
        except asyncio.CancelledError:
            pass
        except (SimError, httpx.HTTPError) as problem:
            self._out(f"  [fast] stopped: {problem}")
        if delays:
            worst = max(delays)
            verdict = "within" if worst <= plan.limit_seconds else "OVER"
            self._out(
                f"  [fast] done: {len(delays)} replies, the slowest {worst:.1f} s "
                f"({verdict} {plan.limit_seconds:g} s). Look in the demo calendar for "
                "her booking."
            )

    # lifetime

    def _spawn(self, work: Any) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.append(task)

    async def wait(self) -> None:
        """Script mode: the script is over; wait for the others to finish."""
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for chatter in self._chatters:
            await chatter.close()


# --- one line of input --------------------------------------------------


def split_parts(rest: str, at_least: int) -> list[str]:
    parts = [p.strip() for p in rest.split("|")]
    if len(parts) < at_least or not all(parts):
        raise SimError(
            "Separate the messages with | , for example:  /burst היי | רציתי לקבוע"
        )
    return parts


def flood_minutes(rest: str) -> float | None:
    """`/flood [MINUTES]`: None when no length is given."""
    if not rest:
        return None
    try:
        minutes = float(rest)
    except ValueError:
        minutes = 0.0
    if minutes <= 0:
        raise SimError("/flood takes a number of minutes, for example  /flood 5")
    return minutes


async def run_line(
    customer: Chatter,
    line: str,
    out: Transcript,
    *,
    wait: bool,
    crowd: Crowd | None = None,
) -> bool:
    """Do one line. Returns False to stop."""
    line = line.strip()
    if not line:
        return True
    if line.startswith("#"):
        out.note(line.lstrip("# ").strip())
        return True
    before = len(customer.replies)
    command, _, rest = line.partition(" ")
    rest = rest.strip()
    if not line.startswith("/"):
        expect = await customer.text(line)
    elif command in ("/quit", "/exit"):
        return False
    elif command == "/help":
        out.say(HELP)
        return True
    elif command == "/wait":
        try:
            await asyncio.sleep(float(rest))
        except ValueError:
            raise SimError("/wait takes a number of seconds.") from None
        return True
    elif command == "/tap":
        if not rest.isdigit():
            raise SimError("/tap takes the number of an option, for example  /tap 2")
        expect = await customer.tap(int(rest))
    elif command == "/dup":
        expect = await customer.duplicate()
    elif command == "/voice":
        expect = await customer.voice()
    elif command == "/image":
        expect = await customer.image(rest or None)
    elif command == "/late":
        expect = await customer.late(rest or "היי")
    elif command == "/newchat":
        await customer.end_chat()
        return True
    elif command in ("/flood", "/fast"):
        if crowd is None:
            raise SimError(f"{command} is not available here.")
        if command == "/flood":
            crowd.start_flood(flood_minutes(rest))
        else:
            crowd.start_fast()
        return True
    elif command == "/burst":
        expect = await customer.burst(split_parts(rest, 2))
    elif command == "/swap":
        first, second = split_parts(rest, 2)[:2]
        expect = await customer.swap(first, second)
    else:
        raise SimError(f"Unknown command {command}. Type /help.")
    if wait:
        await customer.watch(before, expect)
    return True


# --- start up -----------------------------------------------------------


@dataclass(frozen=True)
class Options:
    api: str = API_ADDRESS
    business: str | None = None
    phone: str | None = DEFAULT_PHONE
    user_id: str = DEFAULT_USER_ID
    script: Path | None = None
    html: Path | None = None
    port: int = SIM_PORT
    app_secret: str = LOCAL_APP_SECRET
    verify_token: str = LOCAL_VERIFY_TOKEN
    timing: Timing = Timing()
    flood: FloodPlan = FloodPlan()
    fast: FastPlan = FastPlan()
    # Tests only: the clock the customer's messages are stamped with, and a call with
    # the window's port once it listens (`port=0` takes any free one).
    clock: Callable[[], datetime] | None = None
    on_listening: Callable[[int], None] | None = None
    # Tests only: how `/flood` reads the flooder's counts (a throwaway database).
    crowd_stats: Callable[[str], tuple[int, int, int, str]] | None = None


async def tables_exist(factory: SessionFactory) -> bool:
    async with session_scope(factory) as session:
        found = (
            await session.execute(
                text("select to_regclass('public.channel_connections') is not null")
            )
        ).scalar_one()
        return bool(found)


async def check_webhook(api: httpx.AsyncClient, options: Options) -> None:
    """The handshake: proves the API is up, its webhook is on and its verify token is
    ours, before any message is sent."""
    try:
        answer = await api.get(
            WEBHOOK_PATH,
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": options.verify_token,
                "hub.challenge": "sim-check",
            },
        )
    except httpx.TransportError:
        raise SimError(API_DOWN) from None
    if answer.status_code != 200 or answer.text != "sim-check":
        raise SimError(WEBHOOK_OFF)


async def play(
    settings: Settings,
    options: Options,
    out: Transcript,
    *,
    user: UserContext,
    factory: SessionFactory,
    api_transport: httpx.AsyncBaseTransport | None = None,
    read_line: Callable[[], Any] | None = None,
) -> None:
    """Everything after the safety check and the sign-in."""
    if not await tables_exist(factory):
        raise SimError(NO_TABLES)
    name = options.business or demo_salon.load_demo().business.name
    business = await demo_salon.find_salon(factory, user, name)
    if business is None:
        raise SimError(demo_salon.NO_SALON.replace("make demo-salon", "make demo"))
    async with user_session_scope(factory, user) as session:
        connection = await ensure_simulated_connection(session, business.id)
    out.say(
        f"Salon: {business.name}. WhatsApp connection: "
        f"{'made' if connection.created else 'reused'} ({connection.account_id})."
    )
    run = secrets.token_hex(3)
    builder = PayloadBuilder(
        options.app_secret,
        connection.account_id,
        customer=Customer(options.user_id, options.phone),
        id_prefix=f"wamid.sim.{run}",
        clock=options.clock,
    )
    async with httpx.AsyncClient(
        base_url=options.api, transport=api_transport, timeout=20, trust_env=False
    ) as api:
        await check_webhook(api, options)
        customer = Chatter(
            api, builder, out, options.timing, echo=options.script is not None
        )
        customer.new_chat = ChatAger(settings, str(business.id), options.user_id)
        made = 0

        def make_chatter(who: Customer, transcript: CrowdTranscript) -> Chatter:
            nonlocal made
            made += 1
            other = PayloadBuilder(
                options.app_secret,
                connection.account_id,
                customer=who,
                id_prefix=f"wamid.sim.{run}.c{made}",
                clock=options.clock,
            )
            return Chatter(api, other, transcript, options.timing, echo=False)

        crowd = Crowd(
            main=customer,
            make_chatter=make_chatter,
            out=out.say,
            flood=options.flood,
            fast=options.fast,
            stats=options.crowd_stats
            or CrowdStats(settings, str(business.id)).__call__,
        )
        window = Window(connection.account_id, run, crowd.route, port=options.port)
        try:
            await window.start()
        except OSError:
            raise SimError(
                f"Port {options.port} is busy (is another make whatsapp-sim open?)."
            ) from None
        if options.on_listening is not None:
            options.on_listening(window.port)
        try:
            await converse(customer, out, options, read_line, crowd)
        finally:
            await crowd.stop()
            await customer.close()
            await window.close()


async def converse(
    customer: Chatter,
    out: Transcript,
    options: Options,
    read_line: Callable[[], Any] | None,
    crowd: Crowd | None = None,
) -> None:
    if options.script is not None:
        lines = options.script.read_text(encoding="utf-8").splitlines()
        out.say(f"Script: {options.script.name} ({len(lines)} lines)")
        for line in lines:
            try:
                if not await run_line(customer, line, out, wait=True, crowd=crowd):
                    break
            except SimError as problem:
                out.note(str(problem))
        if crowd is not None:
            await crowd.wait()  # a flood or a fast customer started by the script
        return
    out.say(
        "You are a customer of the salon. Type in Hebrew; /help lists the commands."
    )
    while True:
        try:
            line = await (read_line or _prompt)()
        except EOFError:
            return
        try:
            if not await run_line(customer, line, out, wait=False, crowd=crowd):
                return
        except SimError as problem:
            out.say(f"  ! {problem}")


async def _prompt() -> str:
    return await asyncio.to_thread(input, "you> ")


async def command(
    settings: Settings,
    options: Options,
    out: Transcript,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    api_transport: httpx.AsyncBaseTransport | None = None,
    user: UserContext | None = None,
    read_line: Callable[[], Any] | None = None,
) -> None:
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        await demo_salon.check_database(factory)
        if user is None:
            out.say("Signing in as the demo account ...")
            user = await demo_salon.demo_user(settings, transport, may_sign_up=False)
        try:
            await play(
                settings,
                options,
                out,
                user=user,
                factory=factory,
                api_transport=api_transport,
                read_line=read_line,
            )
        finally:
            if options.html is not None and out.events:
                options.html.write_text(out.page("whatsapp-sim"), encoding="utf-8")
                out.say(f"Transcript page: {options.html}")
    finally:
        await engine.dispose()


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """0 when it ran, 1 when the owner has something to do first, 2 when refused."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="whatsapp_sim",
        description="Play a WhatsApp customer of the demo salon (local only).",
    )
    parser.add_argument("--script", type=Path, help="read the lines of this file")
    parser.add_argument(
        "--html",
        type=Path,
        help="where to write the transcript as a page (default: the temp folder)",
    )
    parser.add_argument("--phone", default=DEFAULT_PHONE, help="the customer's number")
    parser.add_argument(
        "--no-phone",
        action="store_true",
        help="a customer whose number WhatsApp does not share",
    )
    parser.add_argument(
        "--user-id", default=DEFAULT_USER_ID, help="the customer's WhatsApp user id"
    )
    parser.add_argument("--business", help="the salon's name (default: the demo salon)")
    crowd = parser.add_argument_group(
        "/flood and /fast (T320)",
        "every number of the two other customers; the defaults are the constants "
        "FLOOD_* and FAST_* of this file",
    )
    for flag, kind, default, what in (
        ("--flood-line-seconds", float, FLOOD_LINE_SECONDS, "seconds between lines"),
        ("--flood-voice-notes", int, FLOOD_VOICE_NOTES, "voice notes in a run"),
        (
            "--flood-spread-minutes",
            float,
            FLOOD_SPREAD_MINUTES,
            "the length the voice notes are spread over when /flood has no MINUTES",
        ),
        (
            "--flood-max-minutes",
            float,
            FLOOD_MAX_MINUTES,
            "the longest a /flood without MINUTES runs",
        ),
        (
            "--flood-tail-minutes",
            float,
            FLOOD_TAIL_MINUTES,
            "how long it goes on after her contact line arrives",
        ),
        ("--fast-turns", int, FAST_TURNS, "messages the fast customer writes"),
        ("--fast-delay-min", float, FAST_DELAY_MIN, "seconds she waits after a reply"),
        ("--fast-delay-max", float, FAST_DELAY_MAX, "at the most"),
        (
            "--fast-limit-seconds",
            float,
            FAST_LIMIT_SECONDS,
            "a reply later than this is flagged",
        ),
    ):
        crowd.add_argument(
            flag, type=kind, default=default, help=f"{what} ({default:g})"
        )
    args = parser.parse_args(argv)
    out = Transcript()
    try:
        settings = settings or load_settings()
    except ValidationError:
        out.say(demo_salon.STACK_DOWN)
        return 1
    reason = demo_salon.refusal(settings)
    if reason is not None:
        out.say("Stopped: the simulator only runs on your own computer's local stack.")
        out.say(f"  {reason}")
        out.say("Nothing was done.")
        return 2
    options = Options(
        business=args.business,
        phone=None if args.no_phone else args.phone,
        user_id=args.user_id,
        script=args.script,
        html=args.html or Path(tempfile.gettempdir()) / "whatsapp-sim-transcript.html",
        flood=FloodPlan(
            line_seconds=args.flood_line_seconds,
            voice_notes=args.flood_voice_notes,
            spread_minutes=args.flood_spread_minutes,
            max_minutes=args.flood_max_minutes,
            tail_minutes=args.flood_tail_minutes,
        ),
        fast=FastPlan(
            turns=args.fast_turns,
            delay_min=args.fast_delay_min,
            delay_max=args.fast_delay_max,
            limit_seconds=args.fast_limit_seconds,
        ),
    )
    try:
        asyncio.run(command(settings, options, out, transport=transport))
    except (SimError, demo_salon.DemoError) as problem:
        out.say()
        out.say(str(problem))
        return 1
    except KeyboardInterrupt:
        out.say()
        out.say("Stopped.")
        return 0
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        out.say(f"\nSomething unexpected went wrong ({type(error).__name__}).")
        out.say(f"Run it again; if it repeats, see {RUNBOOK}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
