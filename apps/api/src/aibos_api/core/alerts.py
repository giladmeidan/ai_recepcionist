"""Telling the operator that something stopped working (T381, ADR-051).

An alert is a kind, since when, and a count: never a name, a phone number, a message's
text, an id in the mail, or a key. Every alert is a log line at ERROR with a fixed name,
which any log service can be told to watch; where a mail server is configured it is also
a mail, behind `AlertPort`. A server that is down or slow is `AlertNotSent`: the caller
tries again later and nothing else waits for it.
"""

import asyncio
import contextlib
import logging
import smtplib
import ssl
import threading
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import SecretStr

from aibos_api.core.settings import Settings

logger = logging.getLogger(__name__)

# The kinds the watch raises: the names in the database, the log, the mail and the
# headings of `docs/runbooks/alerts.md`.
ALERT_KINDS = (
    "customers_lane_silent",
    "background_lane_silent",
    "message_unanswered",
    "model_failing",
    "spend_cap_reached",
    "connection_refused",
    "turn_job_failed",
    "job_failed",
    "watch_stale",
)
RUNBOOK = "docs/runbooks/alerts.md"

TlsMode = Literal["starttls", "tls", "none"]


class AlertPhase(StrEnum):
    STARTED = "started"
    REMINDER = "reminder"
    ENDED = "ended"


@dataclass(frozen=True)
class Alert:
    kind: str
    phase: AlertPhase
    since: datetime
    count: int
    until: datetime | None = None  # when it ended


class AlertNotSent(Exception):
    """The mail server did not take it. No text of the server's is carried."""


class AlertPort(Protocol):
    async def send(self, alert: Alert) -> None:
        """Deliver one alert, or raise `AlertNotSent`."""


class FakeAlerts:
    def __init__(self) -> None:
        self.sent: list[Alert] = []
        self.down = False

    async def send(self, alert: Alert) -> None:
        if self.down:
            raise AlertNotSent
        self.sent.append(alert)


def log_alert(
    alert: Alert, *, business_id: str | None = None, connection_id: str | None = None
) -> None:
    """The fixed line: `alert_started`, `alert_reminder` or `alert_ended`, with the
    kind, the count, since when, and for a connection its two ids."""
    fields = {
        "alert": alert.kind,
        "count": alert.count,
        "since": alert.since.isoformat(),
        **({} if business_id is None else {"business_id": business_id}),
        **({} if connection_id is None else {"connection_id": connection_id}),
    }
    logger.error(f"alert_{alert.phase}", extra={"fields": fields})


def _time(moment: datetime) -> str:
    return f"{moment:%Y-%m-%d %H:%M} UTC"


def compose(alert: Alert, sender: str, to: str) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = f"[AI Business OS] Alert {alert.phase}: {alert.kind}"
    message["From"] = sender
    message["To"] = to
    lines = [
        f"Alert: {alert.kind}",
        f"State: {alert.phase}",
        f"Since: {_time(alert.since)}",
        *([] if alert.until is None else [f"Ended: {_time(alert.until)}"]),
        f"Count: {alert.count}",
        f'What to do: {RUNBOOK}, section "{alert.kind}".',
    ]
    message.set_content("\n".join(lines) + "\n")
    return message


class SmtpAlerts:
    """One mail per alert over SMTP, with the standard library. The talking is done on a
    thread of its own, so a slow server holds neither the loop nor the process's end."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        user: str,
        password: SecretStr,
        sender: str,
        to: str,
        tls: TlsMode,
        timeout: float,
    ) -> None:
        self._host, self._port, self._tls = host, port, tls
        self._user, self._password = user, password
        self._sender, self._to = sender, to
        self._timeout = timeout

    async def send(self, alert: Alert) -> None:
        message = compose(alert, self._sender, self._to)
        loop = asyncio.get_running_loop()
        done: asyncio.Future[str | None] = loop.create_future()

        def finish(failure: str | None) -> None:
            if not done.done():
                done.set_result(failure)

        def talk() -> None:
            failure: str | None = None
            try:
                self._deliver(message)
            # The class only: the server's text may name the login.
            except (OSError, smtplib.SMTPException, ValueError) as exc:
                failure = type(exc).__name__
            with contextlib.suppress(RuntimeError):  # the loop has closed
                loop.call_soon_threadsafe(finish, failure)

        threading.Thread(target=talk, name="alert-mail", daemon=True).start()
        try:
            # The socket's own timeout bounds each step; this bounds the whole.
            async with asyncio.timeout(self._timeout * 2):
                failure = await done
        except TimeoutError:
            failure = "TimeoutError"
        if failure is not None:
            logger.warning("alert mail failed", extra={"fields": {"error": failure}})
            raise AlertNotSent

    def _deliver(self, message: EmailMessage) -> None:
        context = ssl.create_default_context()
        client: smtplib.SMTP
        if self._tls == "tls":
            client = smtplib.SMTP_SSL(
                self._host, self._port, timeout=self._timeout, context=context
            )
        else:
            client = smtplib.SMTP(self._host, self._port, timeout=self._timeout)
        with client:
            if self._tls == "starttls":
                client.starttls(context=context)  # raises when it is not offered
            if self._user:
                client.login(self._user, self._password.get_secret_value())
            client.send_message(message)


def build_alerts(settings: Settings) -> AlertPort | None:
    """The mail adapter the settings describe, or None: no server named, mail is off and
    the log line is all there is."""
    if not settings.alert_smtp_host:
        return None
    return SmtpAlerts(
        host=settings.alert_smtp_host,
        port=settings.alert_smtp_port,
        user=settings.alert_smtp_user,
        password=settings.alert_smtp_password,
        sender=settings.alert_mail_from,
        to=settings.alert_mail_to,
        tls=settings.alert_smtp_tls,
        timeout=settings.alert_smtp_timeout_seconds,
    )
