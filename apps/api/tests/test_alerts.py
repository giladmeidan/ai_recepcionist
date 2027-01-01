"""Alerts to the operator (T381, ADR-051): the fixed log line, the mail and its
settings. The mail server is a small sink of this file; nothing leaves the machine."""

import asyncio
import contextlib
import logging
import socket
import socketserver
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import message_from_bytes, policy
from typing import Any

import pytest
from aibos_api.core.alerts import (
    ALERT_KINDS,
    Alert,
    AlertNotSent,
    AlertPhase,
    FakeAlerts,
    SmtpAlerts,
    build_alerts,
    log_alert,
)
from aibos_api.core.settings import ENV_FILE, Settings
from pydantic import SecretStr, ValidationError

pytestmark = pytest.mark.anyio

DATABASE = "postgresql://u:pw@127.0.0.1:1/db"
SINCE = datetime(2027, 1, 1, 8, 30, tzinfo=UTC)
PASSWORD = "sentinel-mail-password"


def settings(**values: Any) -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(DATABASE),
        supabase_url="http://127.0.0.1:54321",
        **values,
    )


MAIL = {
    "alert_smtp_host": "127.0.0.1",
    "alert_smtp_tls": "none",
    "alert_mail_from": "watch@aibos.invalid",
    "alert_mail_to": "owner@aibos.invalid",
}


@dataclass
class Sink:
    """What a mail server got. `extensions` are the lines it offers after EHLO."""

    port: int = 0
    extensions: tuple[str, ...] = ()
    commands: list[str] = field(default_factory=list)
    mails: list[bytes] = field(default_factory=list)


@contextlib.contextmanager
def mail_server(sink: Sink) -> Iterator[Sink]:
    class Session(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.say("220 sink")
            while line := self.rfile.readline():
                command = line.decode("utf-8", "replace").strip()
                sink.commands.append(command)
                verb = command.split(" ", 1)[0].upper()
                if verb == "EHLO":
                    offered = ("sink", *sink.extensions)
                    for number, extension in enumerate(offered, 1):
                        dash = " " if number == len(offered) else "-"
                        self.say(f"250{dash}{extension}")
                elif verb == "AUTH":
                    self.say("235 ok")
                elif verb == "DATA":
                    self.say("354 go on")
                    mail = b""
                    while (part := self.rfile.readline()) not in (b".\r\n", b""):
                        mail += part
                    sink.mails.append(mail)
                    self.say("250 ok")
                elif verb == "QUIT":
                    self.say("221 bye")
                    return
                else:
                    self.say("250 ok")

        def say(self, line: str) -> None:
            self.wfile.write(line.encode() + b"\r\n")

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Server(("127.0.0.1", sink.port), Session) as server:
        sink.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield sink
        finally:
            server.shutdown()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def started(kind: str = "message_unanswered", count: int = 3) -> Alert:
    return Alert(kind=kind, phase=AlertPhase.STARTED, since=SINCE, count=count)


def body_of(mail: bytes) -> tuple[str, str, str]:
    message = message_from_bytes(mail, policy=policy.default)
    return str(message["Subject"]), str(message["To"]), message.get_content()


# The mail -----------------------------------------------------------------------------


async def test_the_mail_says_the_kind_since_when_the_count_and_where_to_read() -> None:
    with mail_server(Sink()) as sink:
        alerts = build_alerts(settings(**MAIL, alert_smtp_port=sink.port))
        assert alerts is not None
        await alerts.send(started())
        await alerts.send(
            Alert(
                kind="message_unanswered",
                phase=AlertPhase.ENDED,
                since=SINCE,
                count=3,
                until=SINCE.replace(hour=9),
            )
        )
    subject, to, text = body_of(sink.mails[0])
    assert subject == "[AI Business OS] Alert started: message_unanswered"
    assert to == "owner@aibos.invalid"
    for line in (
        "Alert: message_unanswered",
        "State: started",
        "Since: 2027-01-01 08:30 UTC",
        "Count: 3",
        'docs/runbooks/alerts.md, section "message_unanswered"',
    ):
        assert line in text, line
    subject, _, text = body_of(sink.mails[1])
    assert subject == "[AI Business OS] Alert ended: message_unanswered"
    assert "Ended: 2027-01-01 09:30 UTC" in text


def test_every_kind_has_a_section_of_the_runbook() -> None:
    runbook = (ENV_FILE.parent / "docs/runbooks/alerts.md").read_text("utf-8")
    for kind in ALERT_KINDS:
        assert f"\n### {kind}\n" in runbook, kind


async def test_a_server_that_is_down_is_said_and_nothing_else() -> None:
    alerts = build_alerts(settings(**MAIL, alert_smtp_port=free_port()))
    assert alerts is not None
    with pytest.raises(AlertNotSent):
        await alerts.send(started())


async def test_a_server_that_never_answers_is_given_up_without_holding_the_loop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        alerts = SmtpAlerts(
            host="127.0.0.1",
            port=silent.getsockname()[1],
            user="",
            password=SecretStr(""),
            sender=MAIL["alert_mail_from"],
            to=MAIL["alert_mail_to"],
            tls="none",
            timeout=1,
        )
        ticks = 0

        async def tick() -> None:
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        beside = asyncio.ensure_future(tick())
        before = time.monotonic()
        with pytest.raises(AlertNotSent):
            await alerts.send(started())
        beside.cancel()
    assert time.monotonic() - before < 4
    assert ticks > 5  # the loop went on


async def test_starttls_is_never_skipped_when_the_server_does_not_offer_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    with mail_server(Sink(extensions=("AUTH PLAIN",))) as sink:
        alerts = build_alerts(
            settings(
                **{**MAIL, "alert_smtp_tls": "starttls"},
                alert_smtp_port=sink.port,
                alert_smtp_user="watch",
                alert_smtp_password=PASSWORD,
            )
        )
        assert alerts is not None
        with pytest.raises(AlertNotSent):
            await alerts.send(started())
    assert not sink.mails
    assert not [c for c in sink.commands if c.upper().startswith(("AUTH", "MAIL"))]
    assert PASSWORD not in caplog.text


async def test_the_login_is_used_and_never_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    with mail_server(Sink(extensions=("AUTH PLAIN",))) as sink:
        given = settings(
            **MAIL,
            alert_smtp_port=sink.port,
            alert_smtp_user="watch",
            alert_smtp_password=PASSWORD,
        )
        alerts = build_alerts(given)
        assert alerts is not None
        await alerts.send(started())
    assert [c for c in sink.commands if c.upper().startswith("AUTH")]
    assert sink.mails
    for said in (caplog.text, repr(given), repr(alerts)):
        assert PASSWORD not in said


# The log line -------------------------------------------------------------------------


def test_the_log_line_has_a_fixed_name_and_codes_and_counts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for phase in AlertPhase:
        log_alert(Alert("connection_refused", phase, SINCE, 2), connection_id="c-1")
    assert [r.getMessage() for r in caplog.records] == [
        "alert_started",
        "alert_reminder",
        "alert_ended",
    ]
    assert {r.levelname for r in caplog.records} == {"ERROR"}
    assert caplog.records[0].__dict__["fields"] == {
        "alert": "connection_refused",
        "count": 2,
        "since": "2027-01-01T08:30:00+00:00",
        "connection_id": "c-1",
    }


async def test_the_fake_keeps_what_it_was_given_or_is_down() -> None:
    fake = FakeAlerts()
    await fake.send(started())
    fake.down = True
    with pytest.raises(AlertNotSent):
        await fake.send(started(count=9))
    assert fake.sent == [started()]


# The settings -------------------------------------------------------------------------


def test_mail_is_off_unless_a_server_is_named() -> None:
    assert build_alerts(settings()) is None


@pytest.mark.parametrize(
    "values",
    [
        {**MAIL, "alert_mail_to": ""},
        {**MAIL, "alert_mail_from": ""},
        {**MAIL, "alert_mail_to": "a@b.invalid\r\nBcc: x@y.invalid"},
        {**MAIL, "alert_mail_from": "a@b.invalid\nSubject: no"},
        {**MAIL, "alert_smtp_user": "a\r\nb"},
        {**MAIL, "alert_smtp_host": "mail.example.invalid"},  # clear text, not local
        {**MAIL, "alert_smtp_host": "a b"},
        {**MAIL, "alert_smtp_port": 0},
        {**MAIL, "alert_smtp_timeout_seconds": 31},
        {"watch_interval_seconds": 0},
        {"watch_lane_silent_seconds": 60},  # under two ticks
        {"watch_unanswered_seconds": 30},
        {"watch_model_min_failures": 0},
        {"watch_model_failure_share": 0},
        {"watch_reminder_seconds": 60},
        {"watch_pickup_max": 11},
        {"watch_model_window_seconds": 600, "watch_model_quiet_seconds": 60},
        {"health_service_key": "too-short"},
    ],
)
def test_a_value_out_of_bounds_is_refused_and_never_echoed(
    values: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError) as refused:
        settings(**values, alert_smtp_password=PASSWORD)
    assert PASSWORD not in str(refused.value)


def test_a_server_elsewhere_takes_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    for tls in ("starttls", "tls"):
        made = settings(
            **{**MAIL, "alert_smtp_host": "mail.example.invalid", "alert_smtp_tls": tls}
        )
        assert build_alerts(made) is not None


def test_env_example_points_at_the_local_mailbox_and_lists_every_limit() -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    lines = example.splitlines()
    for line in (
        "ALERT_SMTP_HOST=127.0.0.1",
        "ALERT_SMTP_PORT=54325",
        "ALERT_SMTP_TLS=none",
    ):
        assert line in lines
    for name, made in Settings.model_fields.items():
        if name.startswith(("watch_", "health_service_")) and "key" not in name:
            assert f"# {name.upper()}={made.default}" in lines, name
    for name in (
        "ALERT_MAIL_FROM",
        "ALERT_MAIL_TO",
        "ALERT_SMTP_USER",
        "ALERT_SMTP_PASSWORD",
        "ALERT_SMTP_TIMEOUT_SECONDS",
        "HEALTH_SERVICE_KEY",
    ):
        assert any(line.lstrip("# ").startswith(f"{name}=") for line in lines), name
