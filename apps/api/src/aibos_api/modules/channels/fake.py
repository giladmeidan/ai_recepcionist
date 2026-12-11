"""`FakeMessaging`: an in-memory `MessagingPort` for tests and the simulator's tests.

It keeps what was sent, in order, and refuses a message over the channel's limits as the
real adapter will. A test scripts a failure with `fail_next`; the failure is raised
BEFORE the message is recorded for `REFUSED` and `BAD_REQUEST`, and AFTER it for
`UNKNOWN` (a timeout that did reach the customer is the case the caller must survive),
so a test can tell the two apart."""

from dataclasses import dataclass

from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCapabilities,
    MessagingCode,
    MessagingError,
    SendResult,
    TextMessage,
    check_buttons,
    check_list,
    check_text,
)
from aibos_api.modules.channels.signature import verify_signature

__all__ = ["FakeMessaging", "Sent"]


@dataclass(frozen=True)
class Sent:
    account_id: str
    to: str
    message: TextMessage | ButtonsMessage | ListMessage
    provider_message_id: str


class FakeMessaging:
    def __init__(
        self,
        app_secret: str = "fake-app-secret",
        capabilities: MessagingCapabilities | None = None,
    ) -> None:
        self._app_secret = app_secret
        self._capabilities = capabilities or MessagingCapabilities()
        self.sent: list[Sent] = []
        self._failures: list[MessagingCode] = []

    @property
    def capabilities(self) -> MessagingCapabilities:
        return self._capabilities

    def fail_next(self, code: MessagingCode) -> None:
        """The next call raises `code` (see the module's note on `UNKNOWN`)."""
        self._failures.append(code)

    def verify_signature(self, body: bytes, header: str | None) -> bool:
        return verify_signature(self._app_secret, body, header)

    async def send_text(
        self, account_id: str, to: str, message: TextMessage
    ) -> SendResult:
        check_text(self._capabilities, message)
        return self._record(account_id, to, message)

    async def send_buttons(
        self, account_id: str, to: str, message: ButtonsMessage
    ) -> SendResult:
        check_buttons(self._capabilities, message)
        return self._record(account_id, to, message)

    async def send_list(
        self, account_id: str, to: str, message: ListMessage
    ) -> SendResult:
        check_list(self._capabilities, message)
        return self._record(account_id, to, message)

    def _record(
        self,
        account_id: str,
        to: str,
        message: TextMessage | ButtonsMessage | ListMessage,
    ) -> SendResult:
        failure = self._failures.pop(0) if self._failures else None
        if failure in (MessagingCode.REFUSED, MessagingCode.BAD_REQUEST):
            raise MessagingError(failure)
        provider_id = f"wamid.fake.{len(self.sent) + 1}"
        self.sent.append(Sent(account_id, to, message, provider_id))
        if failure is MessagingCode.UNKNOWN:
            raise MessagingError(failure)
        return SendResult(provider_id)
