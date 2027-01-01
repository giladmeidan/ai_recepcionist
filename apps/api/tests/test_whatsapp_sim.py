"""The WhatsApp simulator's parts that need no database (T315 step 5): the adapter's
local-only gate and its failure codes, the window's rendering of her messages, the
customer's inputs as signed webhooks, and the start script's agreement with the window.
The whole conversation, through the webhook and the worker's turn, is
`tests/integration/test_whatsapp_sim.py`."""

import json
import random
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api import app as api_app
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.channels import (
    ButtonsMessage,
    Choice,
    ListMessage,
    MessagingCode,
    MessagingError,
    PayloadBuilder,
    SimulatorMessaging,
    TextMessage,
    simulator_messaging,
    verify_signature,
)
from aibos_api.modules.channels.simulator import cloud_body
from pydantic import SecretStr, ValidationError

from tests.support.whatsapp_sim_script import load_sim

sim: Any = load_sim()

REPO = Path(__file__).resolve().parents[3]
DB = "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
AUTH = "SUPABASE_URL=http://127.0.0.1:54321\n"

BUTTONS = ButtonsMessage(
    "איזה תור מתאים?", (Choice("1:c1", "ב-10:00"), Choice("1:c2", "ב-11:30"))
)
LIST = ListMessage(
    "יש לי כמה שעות פנויות",
    "בחירה",
    tuple(Choice(f"2:c{n}", f"יום שלישי {n}:00") for n in range(1, 5)),
)


# --- criterion 12: the flag without an explicit local APP_ENV stops both processes ---


def _load(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    extra: str,
    **environ: str,
) -> Settings:
    for name in ("APP_ENV", "WHATSAPP_SIM", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    env = tmp_path / ".env"
    env.write_text(DB + AUTH + extra)
    return load_settings(env_file=env)


def test_the_simulator_flag_needs_an_explicit_local_app_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert _load(monkeypatch, tmp_path, "").whatsapp_sim is False
    assert _load(monkeypatch, tmp_path, "WHATSAPP_SIM=1\nAPP_ENV=local\n").whatsapp_sim
    for extra in (
        "WHATSAPP_SIM=1\n",  # APP_ENV left at its default: a hosted stack never sets it
        "WHATSAPP_SIM=1\nAPP_ENV=staging\n",
        "WHATSAPP_SIM=1\nAPP_ENV=production\n",
    ):
        with pytest.raises(ValidationError) as caught:
            _load(monkeypatch, tmp_path, extra)
        assert "APP_ENV=local" in str(caught.value)
    # The environment counts the same as the file.
    with pytest.raises(ValidationError):
        _load(monkeypatch, tmp_path, "", WHATSAPP_SIM="1")
    assert _load(monkeypatch, tmp_path, "", WHATSAPP_SIM="1", APP_ENV="local")


def test_the_api_refuses_to_start_with_the_flag_and_no_local_app_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        api_app,
        "load_settings",
        lambda: _load(monkeypatch, tmp_path, "WHATSAPP_SIM=1\nAPP_ENV=production\n"),
    )
    with pytest.raises(ValidationError, match="WHATSAPP_SIM is on"):
        api_app.create_app()


def test_only_a_settings_object_with_the_flag_gets_the_adapter(
    make_settings: Callable[..., Settings],
) -> None:
    assert simulator_messaging(make_settings()) is None
    adapter = simulator_messaging(
        make_settings(
            app_env="local",
            whatsapp_sim=True,
            whatsapp_app_secret=SecretStr("s"),
        )
    )
    assert isinstance(adapter, SimulatorMessaging)
    assert adapter.verify_signature(b"x", None) is False
    forged = make_settings(app_env="production").model_copy(
        update={"whatsapp_sim": True}  # past the validator, as a bug would be
    )
    with pytest.raises(RuntimeError):
        simulator_messaging(forged)


# --- the adapter: what it posts and what each failure means ---


def _adapter(handler: Callable[[httpx.Request], httpx.Response]) -> SimulatorMessaging:
    return SimulatorMessaging("secret", transport=httpx.MockTransport(handler))


def _accepted(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"messages": [{"id": "wamid.simout.1"}]})


@pytest.mark.anyio
async def test_it_posts_the_graph_api_body_of_each_kind_to_the_accounts_path() -> None:
    seen: list[httpx.Request] = []

    def take(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _accepted(request)

    port = _adapter(take)
    await port.send_text("acc", "IL.1", TextMessage("שלום"))
    await port.send_buttons("acc", "IL.1", BUTTONS)
    sent = await port.send_list("acc", "IL.1", LIST)
    assert sent.provider_message_id == "wamid.simout.1"
    assert {r.url.path for r in seen} == {"/v1/acc/messages"}
    assert str(seen[0].url.host) == "127.0.0.1"
    text, buttons, rows = (json.loads(r.content) for r in seen)
    assert text["text"] == {"body": "שלום"}
    assert text["recipient"] == "IL.1" and text["messaging_product"] == "whatsapp"
    assert buttons["interactive"]["type"] == "button"
    assert buttons["interactive"]["action"]["buttons"][1] == {
        "type": "reply",
        "reply": {"id": "1:c2", "title": "ב-11:30"},
    }
    assert rows["interactive"]["type"] == "list"
    assert rows["interactive"]["action"]["button"] == "בחירה"
    assert len(rows["interactive"]["action"]["sections"][0]["rows"]) == 4


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("handler", "code"),
    [
        (lambda r: httpx.Response(404), MessagingCode.REFUSED),
        (lambda r: httpx.Response(400), MessagingCode.REFUSED),
        (lambda r: httpx.Response(500), MessagingCode.UNKNOWN),
        (lambda r: httpx.Response(200, text="not json"), MessagingCode.UNKNOWN),
        (lambda r: httpx.Response(200, json={"messages": []}), MessagingCode.UNKNOWN),
    ],
    ids=["404", "400", "500", "not-json", "no-id"],
)
async def test_an_answer_that_is_not_an_id_is_a_refusal_or_unknown_never_a_success(
    handler: Callable[[httpx.Request], httpx.Response], code: MessagingCode
) -> None:
    with pytest.raises(MessagingError) as caught:
        await _adapter(handler).send_text("acc", "IL.1", TextMessage("שלום"))
    assert caught.value.code is code


@pytest.mark.anyio
async def test_nothing_listening_is_a_refusal_a_timeout_may_have_shown_it() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nobody", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(MessagingError) as refused:
        await _adapter(down).send_text("acc", "IL.1", TextMessage("שלום"))
    assert refused.value.code is MessagingCode.REFUSED
    with pytest.raises(MessagingError) as unknown:
        await _adapter(slow).send_text("acc", "IL.1", TextMessage("שלום"))
    assert unknown.value.code is MessagingCode.UNKNOWN
    assert "שלום" not in str(unknown.value)  # the error carries the code only


@pytest.mark.anyio
async def test_a_message_over_the_channels_limits_is_refused_before_any_call() -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call may be made")

    long_title = ButtonsMessage("x", (Choice("a", "ת" * 21),))
    with pytest.raises(MessagingError) as caught:
        await _adapter(never).send_buttons("acc", "IL.1", long_title)
    assert caught.value.code is MessagingCode.BAD_REQUEST


# --- the window shows her messages as WhatsApp would ---


def _reply_of(message: TextMessage | ButtonsMessage | ListMessage) -> Any:
    return sim.parse_send_body(cloud_body("IL.1", message), "wamid.simout.x.1")


def test_a_text_is_shown_as_it_is() -> None:
    reply = _reply_of(TextMessage("שלום!\nאיך אפשר לעזור?"))
    assert reply.kind == "text" and not reply.tappable
    assert sim.render_reply(reply) == [
        "  ┌─ her ─────────────",
        "  │ שלום!",
        "  │ איך אפשר לעזור?",
        "  └───────────────────",
    ]


def test_reply_buttons_are_numbered_and_carry_her_ids() -> None:
    reply = _reply_of(BUTTONS)
    assert [(o.number, o.id, o.title) for o in reply.options] == [
        (1, "1:c1", "ב-10:00"),
        (2, "1:c2", "ב-11:30"),
    ]
    shown = sim.render_reply(reply)
    assert "  │ [1] ב-10:00" in shown and "  │ [2] ב-11:30" in shown
    assert any("reply buttons" in line for line in shown)


def test_a_list_shows_its_button_and_its_rows() -> None:
    reply = _reply_of(LIST)
    assert reply.kind == "list" and reply.list_button == "בחירה"
    shown = sim.render_reply(reply)
    assert "  ├─ list: ( בחירה ) ───" in shown
    assert "  │ (4) יום שלישי 4:00" in shown
    assert [o.kind for o in reply.options] == ["list"] * 4


def test_a_body_that_is_not_text_buttons_or_a_list_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        sim.parse_send_body({"type": "image"}, "wamid.x")


def test_the_page_escapes_everything_and_leaves_the_direction_to_the_text() -> None:
    reply = _reply_of(ButtonsMessage("<b>שלום</b>", (Choice("1:c1", "כן & לא"),)))
    transcript = sim.Transcript(out=lambda line: None)
    transcript.me("<script>alert(1)</script>")
    transcript.her(reply)
    transcript.note("# heading")
    page = transcript.page("t")
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "&lt;b&gt;שלום&lt;/b&gt;" in page and "כן &amp; לא" in page
    assert page.count('dir="auto"') >= 3 and 'dir="rtl"' in page


# --- the customer: each input is the signed body the brief names ---


class Posts:
    """What the customer posted to the API, decoded; every post is checked against the
    app secret first."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.raw: list[bytes] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert verify_signature(
            "s", request.content, request.headers["x-hub-signature-256"]
        )
        self.raw.append(request.content)
        self.bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "ok"})

    def messages(self) -> list[dict[str, Any]]:
        return [
            m
            for body in self.bodies
            for entry in body["entry"]
            for change in entry["changes"]
            for m in change["value"].get("messages", [])
        ]


def _chatter(posts: Posts, *, timing: Any = None) -> tuple[Any, Any, list[str]]:
    shown: list[str] = []
    transcript = sim.Transcript(out=shown.append)
    api = httpx.AsyncClient(
        transport=httpx.MockTransport(posts.handle), base_url="http://api"
    )
    builder = PayloadBuilder("s", "acc", id_prefix="wamid.sim.t")
    quick = sim.Timing(
        status_gap=0.01, reply_timeout=0.3, settle=0.05, silent_wait=0.05, burst_gap=0
    )
    return sim.Chatter(api, builder, transcript, timing or quick), transcript, shown


async def _say(chatter: Any, transcript: Any, line: str) -> bool:
    return bool(await sim.run_line(chatter, line, transcript, wait=False))


@pytest.mark.anyio
async def test_a_tap_sends_her_id_and_title_in_a_button_or_list_reply() -> None:
    posts = Posts()
    chatter, transcript, _ = _chatter(posts)
    chatter.receive(_reply_of(BUTTONS))
    await _say(chatter, transcript, "/tap 2")
    chatter.receive(_reply_of(LIST))
    await _say(chatter, transcript, "/tap 4")
    await chatter.close()
    button, row = [m["interactive"] for m in posts.messages() if "interactive" in m]
    assert button == {
        "type": "button_reply",
        "button_reply": {"id": "1:c2", "title": "ב-11:30"},
    }
    assert row["type"] == "list_reply"
    assert row["list_reply"] == {"id": "2:c4", "title": "יום שלישי 4:00"}
    contexts = [m["context"]["id"] for m in posts.messages() if "context" in m]
    assert contexts == ["wamid.simout.x.1", "wamid.simout.x.1"]


@pytest.mark.anyio
async def test_a_tap_with_nothing_to_tap_says_so_and_sends_nothing() -> None:
    posts = Posts()
    chatter, transcript, _ = _chatter(posts)
    with pytest.raises(sim.SimError, match="not offered"):
        await _say(chatter, transcript, "/tap 1")
    chatter.receive(_reply_of(BUTTONS))
    with pytest.raises(sim.SimError, match="1 to 2"):
        await _say(chatter, transcript, "/tap 3")
    with pytest.raises(sim.SimError, match="number of an option"):
        await _say(chatter, transcript, "/tap two")
    await chatter.close()
    assert posts.messages() == []


@pytest.mark.anyio
async def test_dup_posts_the_same_bytes_again_and_expects_no_reply() -> None:
    posts = Posts()
    chatter, transcript, _ = _chatter(posts)
    with pytest.raises(sim.SimError, match="no message"):
        await _say(chatter, transcript, "/dup")
    await _say(chatter, transcript, "שלום")
    assert await chatter.duplicate() is False
    await chatter.close()
    assert len(posts.raw) == 2 and posts.raw[0] == posts.raw[1]


@pytest.mark.anyio
async def test_swap_delivers_the_second_first_and_burst_keeps_the_order() -> None:
    posts = Posts()
    chatter, transcript, _ = _chatter(posts)
    await _say(chatter, transcript, "/swap רציתי לקבוע | תספורת")
    delivered = [m["text"]["body"] for m in posts.messages()]
    stamps = [int(m["timestamp"]) for m in posts.messages()]
    assert delivered == ["תספורת", "רציתי לקבוע"] and stamps[0] > stamps[1]
    posts.bodies.clear()
    await _say(chatter, transcript, "/burst היי | רציתי לקבוע | תספורת מחר")
    await chatter.close()
    sent = [(m["text"]["body"], int(m["timestamp"])) for m in posts.messages()]
    assert [b for b, _ in sent] == ["היי", "רציתי לקבוע", "תספורת מחר"]
    assert sent == sorted(sent, key=lambda pair: pair[1])
    ids = {m["id"] for m in posts.messages()}
    assert len(ids) == 3 and all(i.startswith("wamid.sim.t.") for i in ids)


@pytest.mark.anyio
async def test_voice_image_late_are_the_bodies_the_brief_names() -> None:
    posts = Posts()
    chatter, transcript, _ = _chatter(posts)
    await _say(chatter, transcript, "/voice")
    await _say(chatter, transcript, "/image הנה התמונה")
    expected = await chatter.late("היי")
    await chatter.close()
    voice, image, late = posts.messages()
    assert voice["type"] == "audio" and voice["audio"]["voice"] is True
    assert image["type"] == "image" and image["image"]["caption"] == "הנה התמונה"
    assert late["type"] == "text" and expected is False
    assert int(late["timestamp"]) < int(voice["timestamp"]) - 24 * 3600


@pytest.mark.anyio
async def test_a_reply_is_answered_with_sent_delivered_read_in_that_order() -> None:
    posts = Posts()
    chatter, _, _ = _chatter(posts)
    chatter.receive(_reply_of(TextMessage("שלום")))
    await sim.asyncio.sleep(0.2)
    await chatter.close()
    states = [
        s["status"]
        for body in posts.bodies
        for entry in body["entry"]
        for change in entry["changes"]
        for s in change["value"].get("statuses", [])
    ]
    assert states == ["sent", "delivered", "read"]


@pytest.mark.anyio
async def test_a_rejected_post_says_what_to_check() -> None:
    api = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(403)),
        base_url="http://api",
    )
    transcript = sim.Transcript(out=lambda line: None)
    chatter = sim.Chatter(
        api, PayloadBuilder("s", "acc"), transcript, sim.Timing(), echo=False
    )
    with pytest.raises(sim.SimError, match="app secrets"):
        await chatter.text("שלום")


@pytest.mark.anyio
async def test_a_script_line_that_starts_with_a_hash_is_a_heading_not_a_message() -> (
    None
):
    posts = Posts()
    chatter, transcript, shown = _chatter(posts)
    await _say(chatter, transcript, "# ברכה")
    await _say(chatter, transcript, "")
    assert await sim.run_line(chatter, "/quit", transcript, wait=False) is False
    with pytest.raises(sim.SimError, match="Unknown command"):
        await _say(chatter, transcript, "/bogus")
    await chatter.close()
    assert posts.messages() == [] and shown == ["  # ברכה"]


# --- /newchat: the contact's last chat ends (T324, D6) ---

LOCAL = Settings(
    app_env="local",
    database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
    supabase_url="http://127.0.0.1:54321",
)
BUSINESS = "00000000-0000-4000-8000-0000000000b1"


class Runs:
    """A stand-in for `docker exec psql`: what it was asked, and what it prints."""

    def __init__(self, *printed: str) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.printed = list(printed)

    def __call__(self, sql: str, variables: dict[str, str]) -> list[str]:
        self.calls.append((sql, dict(variables)))
        return self.printed


def _ager(runs: Runs, settings: Settings = LOCAL, docker: str | None = None) -> Any:
    return sim.ChatAger(
        settings,
        BUSINESS,
        "IL.1111",
        run_sql=runs,
        docker_check=lambda: docker,
    )


@pytest.mark.anyio
async def test_newchat_ages_the_last_chat_sends_nothing_and_says_what_it_left() -> None:
    posts = Posts()
    runs = Runs("1")
    chatter, transcript, shown = _chatter(posts)
    chatter.new_chat = _ager(runs)
    assert await sim.run_line(chatter, "/newchat", transcript, wait=True) is True
    await chatter.close()
    assert posts.messages() == []  # nothing goes to the API: no message, no reply
    assert len(runs.calls) == 1
    said = " ".join(shown)
    assert "25 hours" in said and "new chat" in said
    assert "Bookings, the calendar and the clock are untouched" in said


@pytest.mark.anyio
async def test_newchat_with_no_chat_yet_or_no_ager_says_so() -> None:
    posts = Posts()
    chatter, transcript, shown = _chatter(posts)
    with pytest.raises(sim.SimError, match="not available"):
        await _say(chatter, transcript, "/newchat")
    chatter.new_chat = _ager(Runs("0"))
    await _say(chatter, transcript, "/newchat")
    await chatter.close()
    assert any("no chat yet" in line for line in shown)


def test_the_ager_names_the_business_and_the_customer_only_as_psql_variables() -> None:
    runs = Runs("1")
    assert _ager(runs)() == 1
    ((sql, variables),) = runs.calls
    assert variables == {"business": BUSINESS, "user_id": "IL.1111"}
    assert sql == sim.NEW_CHAT_SQL
    assert ":'business'" in sql and ":'user_id'" in sql
    assert BUSINESS not in sql and "IL.1111" not in sql
    # what it moves: one chat's row and its events, 25 hours back; nothing else
    assert "interval '25 hours'" in sql
    assert "bookings" not in sql and "channel_messages" not in sql


def test_the_ager_refuses_unless_the_stack_and_docker_are_this_computers() -> None:
    remote = Settings(
        app_env="local",
        database_url=SecretStr("postgresql://u:pw@db.example.com:5432/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    hosted = LOCAL.model_copy(update={"app_env": "production"})
    for settings, docker in (
        (remote, None),
        (hosted, None),
        (LOCAL, "DOCKER_HOST names a Docker that is not a local socket."),
    ):
        runs = Runs("1")
        with pytest.raises(sim.SimError, match="Nothing was changed"):
            _ager(runs, settings, docker)()
        assert runs.calls == []


def test_psql_gets_the_variables_as_arguments_and_the_script_on_stdin() -> None:
    seen: list[Any] = []

    def run(args: list[str], **kwargs: Any) -> Any:
        seen.append((args, kwargs))
        return sim.subprocess.CompletedProcess(args, 0, stdout="1\n", stderr="")

    lines = sim.local_psql(
        "select :'user_id';", {"user_id": "x'; drop table y; --"}, run=run
    )
    assert lines == ["1"]
    ((args, kwargs),) = seen
    assert args[:3] == ["docker", "exec", "-i"]
    assert ["-v", "user_id=x'; drop table y; --"] == args[-4:-2]
    assert args[-2:] == ["-f", "-"] and kwargs["input"] == "select :'user_id';"

    def broken(args: list[str], **kwargs: Any) -> Any:
        return sim.subprocess.CompletedProcess(args, 3, stdout="", stderr="boom")

    with pytest.raises(sim.SimError, match="make up"):
        sim.local_psql("select 1;", {}, run=broken)


# --- the window's own listener ---


@pytest.mark.anyio
async def test_the_listener_takes_the_adapters_post_and_answers_with_an_id() -> None:
    got: list[Any] = []
    window = sim.Window("acc", "r1", got.append, port=0)
    await window.start()
    try:
        adapter = SimulatorMessaging("s", port=window.port)
        first = await adapter.send_buttons("acc", "IL.1", BUTTONS)
        second = await adapter.send_text("acc", "IL.1", TextMessage("שלום"))
        assert (first.provider_message_id, second.provider_message_id) == (
            "wamid.simout.r1.1",
            "wamid.simout.r1.2",
        )
        assert [r.kind for r in got] == ["buttons", "text"]
        # Another account's path is not ours: refused, nothing shown.
        with pytest.raises(MessagingError) as caught:
            await adapter.send_text("other", "IL.1", TextMessage("x"))
        assert caught.value.code is MessagingCode.REFUSED
        assert len(got) == 2
    finally:
        await window.close()


# --- the refusal and the agreement with the start script ---


def test_the_window_stops_before_anything_is_sent_unless_the_stack_is_local(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Boom(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise AssertionError("nothing may be sent")

    settings = Settings(
        app_env="production",
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    assert sim.main([], settings=settings, transport=Boom()) == 2
    out = capsys.readouterr().out
    assert "only runs on your own computer" in out and "Nothing was done" in out
    remote = Settings(
        app_env="local",
        database_url=SecretStr("postgresql://u:pw@db.example.com:5432/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    assert sim.main([], settings=remote, transport=Boom()) == 2


def test_start_sh_gives_the_api_and_the_worker_the_windows_secrets() -> None:
    script = (REPO / "scripts" / "start.sh").read_text()
    line = re.search(r'^WHATSAPP_ENV="([^"]+)"', script, re.MULTILINE)
    assert line is not None
    values = dict(pair.split("=", 1) for pair in line.group(1).split())
    assert values == {
        "WHATSAPP_WEBHOOK_ENABLED": "1",
        "WHATSAPP_SIM": "1",
        "WHATSAPP_APP_SECRET": sim.LOCAL_APP_SECRET,
        "WHATSAPP_VERIFY_TOKEN": sim.LOCAL_VERIFY_TOKEN,
    }
    # The API's start line and both workers' carry it, with APP_ENV=local.
    starts = re.findall(r"^env (APP_ENV=local .*)$", script, re.MULTILINE)
    assert len(starts) == 3 and all("$WHATSAPP_ENV" in s for s in starts)


def test_start_sh_runs_a_worker_for_each_lane_and_ends_when_either_does() -> None:
    """T379: with one of the two missing, its lane's jobs would only wait."""
    script = (REPO / "scripts" / "start.sh").read_text()
    workers = re.findall(
        r"^env (APP_ENV=local [^&]*-m aibos_workers) --lane (\w+) &\n(\w+)=\$!$",
        script,
        re.MULTILINE,
    )
    assert [lane for _, lane, _ in workers] == ["background", "customers"]
    assert len({line for line, _, _ in workers}) == 1  # they differ by the lane alone
    stop = re.search(r"^  pids=.*$", script, re.MULTILINE)
    watch = re.search(r"^while kill -0 .*?; do$", script, re.MULTILINE | re.DOTALL)
    assert stop is not None and watch is not None
    for _, _, pid in workers:
        assert f"${pid} " in stop.group(0) and f'kill -0 "${pid}"' in watch.group(0)


# --- /flood and /fast (T320): the rules that need no database ---


def test_a_reply_knows_whom_it_was_sent_to() -> None:
    assert _reply_of(TextMessage("שלום")).to == "IL.1"
    assert _reply_of(BUTTONS).to == "IL.1" and _reply_of(LIST).to == "IL.1"


def test_a_flood_without_minutes_ends_after_her_contact_line_and_the_tail() -> None:
    plan = sim.FloodPlan(minute_seconds=1.0, tail_minutes=2.0, max_minutes=45.0)
    assert not plan.done(30.0, None, None)  # no line yet: it goes on
    assert not plan.done(30.0, 29.0, None)  # the line came a second ago
    assert plan.done(31.0, 29.0, None)  # two (tiny) minutes after it
    assert plan.done(45.0, None, None)  # never past the longest
    assert not plan.done(44.9, None, None)


def test_a_flood_with_minutes_runs_exactly_that_long_whatever_happens() -> None:
    plan = sim.FloodPlan(minute_seconds=60.0)
    assert not plan.done(299.0, 10.0, 5.0)  # her line came, the length decides
    assert plan.done(300.0, None, 5.0)
    assert plan.done(300.0, 10.0, 5.0)


def test_the_voice_notes_are_spread_over_the_run() -> None:
    plan = sim.FloodPlan(voice_notes=20, spread_minutes=30.0, minute_seconds=60.0)
    assert plan.voice_every(None) == 90.0  # 20 notes over the usual 30 minutes
    assert plan.voice_every(10.0) == 30.0  # over the given 10
    assert plan.voice_every(0.001) > 0  # never zero, never a division by it


def test_every_number_of_the_crowd_is_an_option_with_the_constants_as_defaults() -> (
    None
):
    plan, fast = sim.FloodPlan(), sim.FastPlan()
    assert (plan.line_seconds, plan.voice_notes, plan.max_minutes) == (
        sim.FLOOD_LINE_SECONDS,
        sim.FLOOD_VOICE_NOTES,
        sim.FLOOD_MAX_MINUTES,
    )
    assert (plan.tail_minutes, plan.spread_minutes) == (
        sim.FLOOD_TAIL_MINUTES,
        sim.FLOOD_SPREAD_MINUTES,
    )
    assert (fast.turns, fast.delay_min, fast.delay_max) == (
        sim.FAST_TURNS,
        sim.FAST_DELAY_MIN,
        sim.FAST_DELAY_MAX,
    )
    source = (REPO / "scripts" / "whatsapp_sim.py").read_text(encoding="utf-8")
    for flag in (
        "--flood-line-seconds",
        "--flood-voice-notes",
        "--flood-spread-minutes",
        "--flood-max-minutes",
        "--flood-tail-minutes",
        "--fast-turns",
        "--fast-delay-min",
        "--fast-delay-max",
        "--fast-limit-seconds",
    ):
        assert flag in source


def test_flood_lines_are_never_the_same_text_twice() -> None:
    rng = random.Random(1)
    lines = [sim.flood_line(n, rng) for n in range(1, 400)]
    assert len(set(lines)) == len(lines)
    assert all(len(line) >= 20 for line in lines)  # long enough for the repeat check


def test_a_new_customer_is_a_user_nobody_has_seen() -> None:
    rng = random.Random(2)
    first, second = sim.new_customer(rng), sim.new_customer(rng)
    assert first.user_id != second.user_id != sim.DEFAULT_USER_ID
    assert re.fullmatch(r"IL\.\d{20}", first.user_id)


@pytest.mark.parametrize("rest", ["0", "-2", "abc"])
def test_flood_takes_a_positive_number_of_minutes(rest: str) -> None:
    with pytest.raises(sim.SimError, match="minutes"):
        sim.flood_minutes(rest)
    assert sim.flood_minutes("") is None and sim.flood_minutes("1.5") == 1.5


def test_the_flood_counts_are_refused_off_this_computer() -> None:
    elsewhere = Settings(
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    stats = sim.CrowdStats(
        elsewhere,
        "b",
        run_sql=lambda sql, values: pytest.fail("no sql"),
        docker_check=lambda: None,
    )
    with pytest.raises(sim.SimError, match="this computer"):
        stats("IL.1")  # APP_ENV was not given: the guard of every local command
