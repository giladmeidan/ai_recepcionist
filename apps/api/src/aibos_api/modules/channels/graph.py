"""The Graph adapter: `MessagingPort` over Meta's WhatsApp Cloud API (T318 step 3,
ADR-031 decisions 1 and 4, ADR-033).

WHAT IT SENDS. Text, up to three reply buttons and a list, to `POST
https://graph.facebook.com/<version>/<number id>/messages` with the business's own token
(`docs/references/whatsapp-cloud-api.md`, "Connecting the test number"). THE HOST IS A
CONSTANT: nothing from a setting, a message or the database ever picks it, the number id
is checked to be digits before it joins the path, and a redirect is never followed. The
HTTP client is INJECTED and must have `trust_env=False` (a proxy variable in the
environment could otherwise carry the token elsewhere); the adapter refuses to be built
with one that has not. A list always carries a section title (Meta marks it required
even for one section): the list's own button text, at most 20 characters, so no new
string.

WHO IT SENDS TO. The contact's VERIFIED phone as `to` when the caller has one, else the
business-scoped user id as `recipient` (BSUID sends, from July 2026). Whether the public
test number accepts `recipient` is not on any Meta page: only the owner's phone run
shows it.

THE TOKEN. It comes from a `TokenSource` the worker builds for ONE connection: it opens
the sealed row in a short job-principal transaction (`token.py`), and the adapter uses
the result for ONE request and drops it. It is never kept on the adapter or the client,
never cached across sends, and appears in no log line, no exception text and no error
code: every failure leaves as a `MessagingError` that holds a code and nothing else,
raised `from None` so no chained exception can carry a header. A connection with no
token that opens (none sealed, a wrong key, a moved row, none on this machine) sends
nothing and is `TOKEN_REFUSED`.

WHAT IT KNOWS OF A FAILURE (ADR-031 decision 4: AT MOST ONCE, never resent). Meta says
to build error handling on `error.code`, and documents no HTTP status for a send error,
so the CODE decides and the status is only a class when the code is absent or not in the
tables below:

- 2xx whose body names a message id: `SendResult`. A 2xx without one is unreadable:
  `UNKNOWN`.
- a code of the REFUSED table (token, permission, parameter, recipient, window, rate,
  account and payment errors): nothing reached the customer. A token or permission
  code (`TOKEN_REFUSED_CODES`, the set the connect check reads) is `TOKEN_REFUSED`; a
  restricted or disabled account, an unregistered number or a payment
  (`ACCOUNT_REFUSED_CODES`) is `ACCOUNT_REFUSED`; every other one `REFUSED`;
- a code of the UNKNOWN table (Meta's "unknown error" and "service temporarily
  unavailable"): `UNKNOWN`, Meta may have accepted it, even on a 4xx;
- a code that is in neither table, or no readable code: a 4xx is `REFUSED`, anything
  else (a 5xx, a redirect, a 2xx we could not read) is `UNKNOWN`;
- a timeout (the whole send has `whatsapp_graph_send_seconds`, under the recovery time
  of a turn) and a connection that broke after the request began (reset, closed, read,
  write): `UNKNOWN`. A connection that could not be made at all (`ConnectError`: no
  route, no DNS, refused) is `REFUSED`, as the simulator's adapter judges it: no byte of
  the request left.

Every code of Meta's tables that is refused is listed with its source in the reference;
a code Meta adds later falls to the status class, which is the safer half for the
unknown ones (a 5xx stays `UNKNOWN`)."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

import httpx
from pydantic import SecretStr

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

__all__ = [
    "ACCOUNT_REFUSED_CODES",
    "GRAPH_HOST",
    "NUMBER_NOT_FOUND_CODES",
    "REFUSED_CODES",
    "TOKEN_REFUSED_CODES",
    "UNKNOWN_CODES",
    "GraphMessaging",
    "NumberError",
    "NumberProof",
    "NumberRefused",
    "TokenSource",
    "outcome_of",
    "read_number",
    "send_body",
]

_log = logging.getLogger("aibos_api.modules.channels")

# The one host the adapter talks to. A constant on purpose (see the module note).
GRAPH_HOST: Final = "https://graph.facebook.com"

type TokenSource = Callable[[], Awaitable[SecretStr | None]]

# Meta's error codes (docs/references/whatsapp-cloud-api.md, "Codes the connect and send
# paths use"). 190 token expired, revoked or invalid; 10 and 200-299 permission; 100 a
# parameter; 131030 recipient not in the allowed list; 131062 BSUID not supported for
# this message; 131047 window over; 131056 pair rate; 130429, 4, 17, 80007 rate limits;
# 131005, 131008, 131009, 131021, 131026, 131037, 131042, 131045, 131048, 131051, 133010
# permission, parameter, number, account and payment errors; 368 and 131031 a restricted
# or disabled account.
REFUSED_CODES: Final = frozenset(
    {
        190,
        10,
        100,
        *range(200, 300),
        131030,
        131062,
        131047,
        131056,
        130429,
        4,
        17,
        80007,
        131005,
        131008,
        131009,
        131021,
        131026,
        131037,
        131042,
        131045,
        131048,
        131051,
        133010,
        368,
        131031,
    }
)
# "Unknown error" and "service temporarily unavailable": Meta may have accepted it.
UNKNOWN_CODES: Final = frozenset({1, 2, 131000, 131016, 133004})
# What a read of a number and a send answer for a token Meta does not accept (190; 10
# and 200-299 the permission).
TOKEN_REFUSED_CODES: Final = frozenset({190, 10, *range(200, 300)})
# The account or the number: 368 and 131031 restricted or disabled, 133010 the number
# is not registered, 131042 payment.
ACCOUNT_REFUSED_CODES: Final = frozenset({368, 131031, 133010, 131042})

_NUMBER_ID: Final = re.compile(r"[0-9]{1,32}")
# A token is printable ASCII with no space: anything else cannot be a header value, and
# is refused before any request is built (an encoding error must never quote it).
_TOKEN: Final = re.compile(r"[\x21-\x7e]{1,4096}")
_MAX_PROVIDER_ID: Final = 256


def _text(message: TextMessage) -> dict[str, Any]:
    return {"type": "text", "text": {"body": message.body}}


def _buttons(message: ButtonsMessage) -> dict[str, Any]:
    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": message.body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": b.id, "title": b.title}}
                    for b in message.buttons
                ]
            },
        },
    }


def _list(message: ListMessage) -> dict[str, Any]:
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": message.body},
            "action": {
                "button": message.button_text,
                # Required even for one section (up to 24 characters; the button text
                # is at most 20, so it always fits).
                "sections": [
                    {
                        "title": message.button_text,
                        "rows": [{"id": r.id, "title": r.title} for r in message.rows],
                    }
                ],
            },
        },
    }


def send_body(
    message: TextMessage | ButtonsMessage | ListMessage,
    *,
    to: str,
    phone: str | None,
) -> dict[str, Any]:
    """The body of one send. `phone` (the contact's verified phone) is `to`; without it
    the business-scoped user id `to` goes as `recipient`."""
    if isinstance(message, TextMessage):
        content = _text(message)
    elif isinstance(message, ButtonsMessage):
        content = _buttons(message)
    else:
        content = _list(message)
    address = {"to": phone} if phone else {"recipient": to}
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **address,
        **content,
    }


def _error_code(response: httpx.Response) -> int | None:
    """Meta's `error.code`, or None when the body does not carry one."""
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def outcome_of(response: httpx.Response) -> SendResult:
    """The result of one send, or the `MessagingError` that says what is known."""
    if 200 <= response.status_code < 300:
        try:
            provider_id = response.json()["messages"][0]["id"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise MessagingError(MessagingCode.UNKNOWN) from None
        if (
            not isinstance(provider_id, str)
            or not 1 <= len(provider_id) <= _MAX_PROVIDER_ID
        ):
            raise MessagingError(MessagingCode.UNKNOWN)
        return SendResult(provider_id)
    code = _error_code(response)
    if code in UNKNOWN_CODES:
        raise MessagingError(MessagingCode.UNKNOWN)
    if code in TOKEN_REFUSED_CODES:
        raise MessagingError(MessagingCode.TOKEN_REFUSED)
    if code in ACCOUNT_REFUSED_CODES:
        raise MessagingError(MessagingCode.ACCOUNT_REFUSED)
    if code in REFUSED_CODES:
        raise MessagingError(MessagingCode.REFUSED)
    # No code, or one Meta's tables do not name: the class decides.
    if 400 <= response.status_code < 500:
        raise MessagingError(MessagingCode.REFUSED)
    raise MessagingError(MessagingCode.UNKNOWN)


class GraphMessaging:
    """One connection's sender (the worker builds one per job, around that connection's
    `token_source`). Holds no secret."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        version: str,
        send_seconds: float,
        connect_seconds: float,
        typing_seconds: float,
        app_secret: str,
        token_source: TokenSource,
        capabilities: MessagingCapabilities | None = None,
    ) -> None:
        if http.trust_env:
            raise ValueError("the Graph client must be built with trust_env=False")
        self._http = http
        self._version = version
        self._send_seconds = send_seconds
        self._timeout = httpx.Timeout(send_seconds, connect=connect_seconds)
        self._typing_seconds = typing_seconds
        self._typing_timeout = httpx.Timeout(
            typing_seconds, connect=min(connect_seconds, typing_seconds)
        )
        self._app_secret = app_secret
        self._token_source = token_source
        self._capabilities = capabilities or MessagingCapabilities()

    @property
    def capabilities(self) -> MessagingCapabilities:
        return self._capabilities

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
        return await self._post(account_id, to, phone, message)

    async def send_buttons(
        self,
        account_id: str,
        to: str,
        message: ButtonsMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_buttons(self._capabilities, message)
        return await self._post(account_id, to, phone, message)

    async def send_list(
        self,
        account_id: str,
        to: str,
        message: ListMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_list(self._capabilities, message)
        return await self._post(account_id, to, phone, message)

    async def show_typing(self, account_id: str, message_id: str) -> None:
        """`POST /<number id>/messages` with `status: read` and a `typing_indicator`
        (T326, the reference's "Typing indicator"): marks the inbound message read and
        shows "typing…" until her next message or 25 seconds. It sends nothing, so
        there is no at-most-once question: every failure is `REFUSED` or `UNKNOWN`
        by the same rules as a send, and the caller only logs it."""
        if not _NUMBER_ID.fullmatch(account_id):
            raise MessagingError(MessagingCode.REFUSED)
        secret = await self._token_source()
        token = None if secret is None else secret.get_secret_value()
        if token is None or not _TOKEN.fullmatch(token):
            raise MessagingError(MessagingCode.REFUSED)
        body = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        }
        url = f"{GRAPH_HOST}/{self._version}/{account_id}/messages"
        try:
            async with asyncio.timeout(self._typing_seconds):
                response = await self._http.post(
                    url,
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self._typing_timeout,
                    follow_redirects=False,
                )
        except httpx.ConnectError:
            raise MessagingError(MessagingCode.REFUSED) from None
        except (httpx.HTTPError, TimeoutError, OSError):
            raise MessagingError(MessagingCode.UNKNOWN) from None
        if 200 <= response.status_code < 300:
            try:
                accepted = response.json()["success"] is True
            except (ValueError, KeyError, TypeError):
                accepted = False
            if accepted:
                return
        # Codes only, as for a send: never the body, the token, the id or an address.
        _log.warning(
            "graph typing not accepted",
            extra={
                "fields": {
                    "http_status": response.status_code,
                    "meta_code": _error_code(response),
                }
            },
        )
        code = _error_code(response)
        if code in UNKNOWN_CODES or response.status_code >= 500:
            raise MessagingError(MessagingCode.UNKNOWN)
        raise MessagingError(MessagingCode.REFUSED)

    async def _post(
        self,
        account_id: str,
        to: str,
        phone: str | None,
        message: TextMessage | ButtonsMessage | ListMessage,
    ) -> SendResult:
        if not _NUMBER_ID.fullmatch(account_id):
            raise MessagingError(MessagingCode.REFUSED)
        # Opened here, for this one request; the transaction that read it is closed
        # before the call (ADR-030).
        secret = await self._token_source()
        token = None if secret is None else secret.get_secret_value()
        if token is None or not _TOKEN.fullmatch(token):
            raise MessagingError(MessagingCode.TOKEN_REFUSED)
        body = send_body(message, to=to, phone=phone)
        url = f"{GRAPH_HOST}/{self._version}/{account_id}/messages"
        try:
            async with asyncio.timeout(self._send_seconds):
                response = await self._http.post(
                    url,
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self._timeout,
                    follow_redirects=False,
                )
        except httpx.ConnectError:
            raise MessagingError(MessagingCode.REFUSED) from None
        except (httpx.HTTPError, TimeoutError, OSError):
            raise MessagingError(MessagingCode.UNKNOWN) from None
        if not 200 <= response.status_code < 300:
            # What the owner needs to see in the terminal when a reply does not reach
            # the phone (131030 "recipient not allowed", 190 "token", ...): the two
            # numbers Meta answered with. Never the body, the token or an address.
            _log.warning(
                "graph send not accepted",
                extra={
                    "fields": {
                        "http_status": response.status_code,
                        "meta_code": _error_code(response),
                    }
                },
            )
        return outcome_of(response)


# --- the read of a number: the proof at connect, and "בדיקת חיבור" ------------------

# What Meta's read of `<number id>` answers for a number the token cannot reach (100,
# subcode 33: one code cannot tell "no such number" from "no permission": forum threads
# only, see the reference). A token it does not accept: `TOKEN_REFUSED_CODES` above.
NUMBER_NOT_FOUND_CODES: Final = frozenset({100})
_DISPLAY_MAX: Final = 32  # the columns' own bounds (`channel_connections` checks)
_NAME_MAX: Final = 256


class NumberRefused(StrEnum):
    """Why a read of a number proved nothing. `UNAVAILABLE` says nothing about the
    token or the number: Meta did not answer, answered 5xx, or answered what we cannot
    read."""

    TOKEN_REFUSED = "token_refused"
    NUMBER_NOT_FOUND = "number_not_found"
    UNAVAILABLE = "unavailable"


class NumberError(Exception):
    """The read proved nothing; the code only, never a body, an address or a header."""

    def __init__(self, code: NumberRefused) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class NumberProof:
    """What Meta says of the number the token reached: how the card shows it."""

    number_id: str
    display_phone_number: str | None
    verified_name: str | None


def _shown(value: object, limit: int) -> str | None:
    return value if isinstance(value, str) and 1 <= len(value) <= limit else None


async def read_number(
    http: httpx.AsyncClient,
    *,
    version: str,
    number_id: str,
    token: SecretStr,
    deadline_seconds: float,
    connect_seconds: float,
) -> NumberProof:
    """`GET https://graph.facebook.com/<version>/<number id>` with the token. A 200
    whose `id` is the number asked for is the proof; its `display_phone_number` and
    `verified_name` are what the card shows. Anything else raises `NumberError`: Meta's
    `error.code` decides (190, 10 and 200-299: `token_refused`; 100:
    `number_not_found`), a 200 for another id is `number_not_found`, and everything
    else (a timeout, a reset, a 5xx, a body we cannot read, a code nobody listed) is
    `unavailable`. The token only ever goes into the one header of this one request;
    nothing here logs or keeps it."""
    if not _NUMBER_ID.fullmatch(number_id):
        raise NumberError(NumberRefused.NUMBER_NOT_FOUND)
    secret = token.get_secret_value()
    if not _TOKEN.fullmatch(secret):
        raise NumberError(NumberRefused.TOKEN_REFUSED)
    url = f"{GRAPH_HOST}/{version}/{number_id}"
    try:
        async with asyncio.timeout(deadline_seconds):
            response = await http.get(
                url,
                headers={"Authorization": f"Bearer {secret}"},
                timeout=httpx.Timeout(deadline_seconds, connect=connect_seconds),
                follow_redirects=False,
            )
    except (httpx.HTTPError, TimeoutError, OSError):
        raise NumberError(NumberRefused.UNAVAILABLE) from None
    if response.status_code == 200:
        try:
            body = response.json()
            answered = body["id"]
        except (ValueError, KeyError, TypeError):
            raise NumberError(NumberRefused.UNAVAILABLE) from None
        if not isinstance(answered, str):
            raise NumberError(NumberRefused.UNAVAILABLE)
        if answered != number_id:
            raise NumberError(NumberRefused.NUMBER_NOT_FOUND)
        return NumberProof(
            number_id,
            _shown(body.get("display_phone_number"), _DISPLAY_MAX),
            _shown(body.get("verified_name"), _NAME_MAX),
        )
    code = _error_code(response)
    if code in TOKEN_REFUSED_CODES:
        raise NumberError(NumberRefused.TOKEN_REFUSED)
    if code in NUMBER_NOT_FOUND_CODES:
        raise NumberError(NumberRefused.NUMBER_NOT_FOUND)
    raise NumberError(NumberRefused.UNAVAILABLE)
