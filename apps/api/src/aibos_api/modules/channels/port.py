"""`MessagingPort`: how application code sends to a customer on a messaging channel and
checks that a webhook is the provider's (T315, ADR-031, ADR-021 decision 8).

THREE KINDS OF MESSAGE and no more: text, up to three reply buttons, a list. The limits
of the channel are `MessagingCapabilities`, data the renderer reads, never owner
settings (ADR-031 decision 5). An adapter refuses a message over them with
`BAD_REQUEST`; it never cuts one.

TWO REFUSALS ARE NAMED (T381), because no later send can pass until a person acts:
`TOKEN_REFUSED` (the business's token is not accepted, or does not open here) and
`ACCOUNT_REFUSED` (its account or number is restricted, disabled, unregistered or
unpaid). Nothing reached the customer, as with `REFUSED`.

A SEND IS AT MOST ONCE (ADR-031 decision 4). The provider takes no idempotency key and
says nothing of a timed-out call, so the port raises `MessagingError` with a code that
says what is known: `REFUSED` (a definite refusal: nothing reached the customer) or
`UNKNOWN` (a timeout, a reset, a 5xx: it may have). The caller writes its outbound row
first, marks `unknown` on `UNKNOWN` and never resends it. The error carries the code
only: no body, no recipient.

NO TRANSACTION IS OPEN DURING A CALL, as for every port (ADR-030).

`account_id` is the provider's number id of the business's connection; `to` is the
recipient's id on the channel (a WhatsApp user id), never a phone number the model
wrote. `phone` is the contact's VERIFIED phone when the channel gave it (T318): an
adapter that can address a phone sends to it, and to `to` only when there is none; one
that cannot (the fake, the simulator) ignores it."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

__all__ = [
    "ButtonsMessage",
    "Choice",
    "ListMessage",
    "MessagingCapabilities",
    "MessagingCode",
    "MessagingError",
    "MessagingPort",
    "SendResult",
    "TextMessage",
    "check_buttons",
    "check_list",
    "check_text",
]


class MessagingCode(StrEnum):
    REFUSED = "refused"  # the provider said no: nothing was sent
    TOKEN_REFUSED = "token_refused"  # nothing was sent, and nothing will be
    ACCOUNT_REFUSED = "account_refused"  # the same, for the account or the number
    UNKNOWN = "unknown"  # no answer, or an error that may have sent it: never resend
    BAD_REQUEST = "bad_request"  # over the channel's limits: nothing was sent


class MessagingError(Exception):
    """What a port raises on purpose. The message is the code."""

    def __init__(self, code: MessagingCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class MessagingCapabilities:
    """What the channel allows (docs/references/whatsapp-cloud-api.md). Lengths count
    characters; whether the provider counts code points or UTF-16 units is not verified
    (the reference says so), and a title near the limit is the renderer's to avoid."""

    max_buttons: int = 3
    button_title_chars: int = 20
    max_list_rows: int = 10
    row_title_chars: int = 24
    list_button_chars: int = 20
    body_chars: int = 1024  # the smaller bound; a list body allows 4,096
    text_chars: int = 4096
    button_id_chars: int = 256
    row_id_chars: int = 200
    window_hours: int = 24


@dataclass(frozen=True)
class Choice:
    """A button or a list row: the id the customer's tap returns, and its title."""

    id: str
    title: str


@dataclass(frozen=True)
class TextMessage:
    body: str


@dataclass(frozen=True)
class ButtonsMessage:
    body: str
    buttons: tuple[Choice, ...]


@dataclass(frozen=True)
class ListMessage:
    body: str
    button_text: str
    rows: tuple[Choice, ...]


@dataclass(frozen=True)
class SendResult:
    """The provider's id of the message it accepted."""

    provider_message_id: str


def _refuse() -> MessagingError:
    return MessagingError(MessagingCode.BAD_REQUEST)


def check_text(caps: MessagingCapabilities, message: TextMessage) -> None:
    if not 1 <= len(message.body) <= caps.text_chars:
        raise _refuse()


def check_buttons(caps: MessagingCapabilities, message: ButtonsMessage) -> None:
    if not 1 <= len(message.body) <= caps.body_chars:
        raise _refuse()
    if not 1 <= len(message.buttons) <= caps.max_buttons:
        raise _refuse()
    _check_choices(message.buttons, caps.button_title_chars, caps.button_id_chars)


def check_list(caps: MessagingCapabilities, message: ListMessage) -> None:
    if not 1 <= len(message.body) <= caps.body_chars:
        raise _refuse()
    if not 1 <= len(message.button_text) <= caps.list_button_chars:
        raise _refuse()
    if not 1 <= len(message.rows) <= caps.max_list_rows:
        raise _refuse()
    _check_choices(message.rows, caps.row_title_chars, caps.row_id_chars)


def _check_choices(choices: tuple[Choice, ...], title_max: int, id_max: int) -> None:
    ids = [choice.id for choice in choices]
    if len(set(ids)) != len(ids):
        raise _refuse()
    for choice in choices:
        if not 1 <= len(choice.title) <= title_max:
            raise _refuse()
        if not 1 <= len(choice.id) <= id_max:
            raise _refuse()


class MessagingPort(Protocol):
    """A messaging provider: Meta's Graph adapter (T318, `graph.py`), the fake and the
    simulator's local adapter (ADR-021 decision 12)."""

    @property
    def capabilities(self) -> MessagingCapabilities: ...

    def verify_signature(self, body: bytes, header: str | None) -> bool:
        """True only when `header` is the provider's signature of the raw `body`."""
        ...

    async def send_text(
        self,
        account_id: str,
        to: str,
        message: TextMessage,
        *,
        phone: str | None = None,
    ) -> SendResult: ...

    async def send_buttons(
        self,
        account_id: str,
        to: str,
        message: ButtonsMessage,
        *,
        phone: str | None = None,
    ) -> SendResult: ...

    async def send_list(
        self,
        account_id: str,
        to: str,
        message: ListMessage,
        *,
        phone: str | None = None,
    ) -> SendResult: ...

    async def show_typing(self, account_id: str, message_id: str) -> None:
        """T326: show "typing…" on the customer's phone and mark the inbound message
        `message_id` (the provider's id) read. Best effort and no send: the indicator
        ends on her next message or after 25 seconds. Raises `MessagingError` when
        the provider does not accept it; the caller logs the code and goes on."""
        ...
