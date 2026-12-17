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
    phone: str | None = None  # the verified phone the caller had (T318); never used


class FakeMessaging:
    def __init__(
        self,
        app_secret: str = "fake-app-secret",
        capabilities: MessagingCapabilities | None = None,
        id_prefix: str = "wamid.fake",
    ) -> None:
        """`id_prefix` starts the ids it hands back (`<prefix>.<n>`): the provider's id
        is unique per business, so a run that plays several fakes on one business (the
        evals) gives each its own."""
        self._app_secret = app_secret
        self._id_prefix = id_prefix
        self._capabilities = capabilities or MessagingCapabilities()
        self.sent: list[Sent] = []
        # T326: the typing calls, (account id, inbound message id); `events` is every
        # call in order ("typing:<id>", "send:<provider id>") for a test of the order.
        self.typing: list[tuple[str, str]] = []
        self.events: list[str] = []
        self._failures: list[MessagingCode] = []
        self._typing_failures: list[MessagingCode] = []

    @property
    def capabilities(self) -> MessagingCapabilities:
        return self._capabilities

    def fail_next(self, code: MessagingCode) -> None:
        """The next call raises `code` (see the module's note on `UNKNOWN`)."""
        self._failures.append(code)

    def fail_typing_next(self, code: MessagingCode) -> None:
        """The next typing call raises `code` (T326). Apart from `fail_next`, which is
        for the next SEND and which a typing call never consumes."""
        self._typing_failures.append(code)

    def verify_signature(self, body: bytes, header: str | None) -> bool:
        return verify_signature(self._app_secret, body, header)

    async def send_text(
        self,
        account_id: str,
        to: str,
        message: TextMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_text(self._capabilities, message)
        return self._record(account_id, to, message, phone)

    async def send_buttons(
        self,
        account_id: str,
        to: str,
        message: ButtonsMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_buttons(self._capabilities, message)
        return self._record(account_id, to, message, phone)

    async def send_list(
        self,
        account_id: str,
        to: str,
        message: ListMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_list(self._capabilities, message)
        return self._record(account_id, to, message, phone)

    async def show_typing(self, account_id: str, message_id: str) -> None:
        """Recorded in `typing` (and in `events`, with the sends, for the order). A
        failure scripted with `fail_typing_next` raises BEFORE it is recorded; the
        sends' `fail_next` queue is never touched by it."""
        failure = self._typing_failures.pop(0) if self._typing_failures else None
        if failure is not None:
            raise MessagingError(failure)
        self.typing.append((account_id, message_id))
        self.events.append(f"typing:{message_id}")

    def _record(
        self,
        account_id: str,
        to: str,
        message: TextMessage | ButtonsMessage | ListMessage,
        phone: str | None = None,
    ) -> SendResult:
        failure = self._failures.pop(0) if self._failures else None
        if failure in (MessagingCode.REFUSED, MessagingCode.BAD_REQUEST):
            raise MessagingError(failure)
        provider_id = f"{self._id_prefix}.{len(self.sent) + 1}"
        self.sent.append(Sent(account_id, to, message, provider_id, phone))
        self.events.append(f"send:{provider_id}")
        if failure is MessagingCode.UNKNOWN:
            raise MessagingError(failure)
        return SendResult(provider_id)
