"""The simulator's `MessagingPort` (T315 step 5, ADR-021 decision 12): her replies go to
the window of `make whatsapp-sim`, not to Meta.

LOCAL ONLY. The adapter is built only when `WHATSAPP_SIM` is on, and the settings accept
that flag only with an explicit `APP_ENV=local` (`core/settings.py`): with any other
value neither the API nor the worker starts, so a hosted process cannot hold this
adapter by accident. It talks to one address, `127.0.0.1` on `SIM_PORT`, never to a
name from a setting or from a message, and never to a proxy (`trust_env=False`).

WHAT IT SENDS. The body the Graph API takes for a text, an interactive reply-button
message or an interactive list (`docs/references/whatsapp-cloud-api.md`, "Sending"), to
`/v1/<account_id>/messages`, with `recipient` (the customer's BSUID) in place of `to`.
The window answers `{"messages": [{"id": ...}]}` as Meta does, and later posts signed
status webhooks to the API for that id.

WHAT IT KNOWS OF A FAILURE. The same codes as every adapter (`MessagingCode`): nothing
listening on the port is a definite refusal (no byte reached a window, so nothing was
shown), a 4xx the same; a timeout, a reset or a 5xx may have been shown, so it is
`UNKNOWN` and the caller never resends it (ADR-031 decision 4). The error carries the
code only: no body, no recipient."""

from typing import Any

import httpx

from aibos_api.core.settings import Settings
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
    "SIM_HOST",
    "SIM_PORT",
    "SimulatorMessaging",
    "cloud_body",
    "simulator_messaging",
]

SIM_HOST = "127.0.0.1"
SIM_PORT = 8765
_TIMEOUT_SECONDS = 10.0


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
                "sections": [
                    {"rows": [{"id": r.id, "title": r.title} for r in message.rows]}
                ],
            },
        },
    }


def cloud_body(
    recipient: str, message: TextMessage | ButtonsMessage | ListMessage
) -> dict[str, Any]:
    """The Graph API's send body for `message`, to the user id `recipient`."""
    if isinstance(message, TextMessage):
        content = _text(message)
    elif isinstance(message, ButtonsMessage):
        content = _buttons(message)
    else:
        content = _list(message)
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "recipient": recipient,
        **content,
    }


class SimulatorMessaging:
    def __init__(
        self,
        app_secret: str,
        *,
        port: int = SIM_PORT,
        transport: httpx.AsyncBaseTransport | None = None,
        capabilities: MessagingCapabilities | None = None,
    ) -> None:
        self._app_secret = app_secret
        self._base = f"http://{SIM_HOST}:{port}"
        self._transport = transport
        self._capabilities = capabilities or MessagingCapabilities()
        self.typing: list[tuple[str, str]] = []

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
        return await self._post(account_id, to, message)

    async def send_buttons(
        self,
        account_id: str,
        to: str,
        message: ButtonsMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_buttons(self._capabilities, message)
        return await self._post(account_id, to, message)

    async def send_list(
        self,
        account_id: str,
        to: str,
        message: ListMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        check_list(self._capabilities, message)
        return await self._post(account_id, to, message)

    async def show_typing(self, account_id: str, message_id: str) -> None:
        """T326: the simulator's window shows no indicator; the call is only kept, so a
        test can see it was made."""
        self.typing.append((account_id, message_id))

    async def _post(
        self,
        account_id: str,
        to: str,
        message: TextMessage | ButtonsMessage | ListMessage,
    ) -> SendResult:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=_TIMEOUT_SECONDS, trust_env=False
            ) as http:
                response = await http.post(
                    f"{self._base}/v1/{account_id}/messages",
                    json=cloud_body(to, message),
                )
        except httpx.ConnectError:
            raise MessagingError(MessagingCode.REFUSED) from None
        except httpx.HTTPError:
            raise MessagingError(MessagingCode.UNKNOWN) from None
        if 400 <= response.status_code < 500:
            raise MessagingError(MessagingCode.REFUSED)
        if response.status_code != 200:
            raise MessagingError(MessagingCode.UNKNOWN)
        try:
            provider_id = str(response.json()["messages"][0]["id"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise MessagingError(MessagingCode.UNKNOWN) from None
        return SendResult(provider_id)


def simulator_messaging(settings: Settings) -> SimulatorMessaging | None:
    """The adapter for a process started with `WHATSAPP_SIM=1`, else None. The settings
    have already refused the flag outside an explicit `APP_ENV=local`."""
    if not settings.whatsapp_sim:
        return None
    if settings.app_env != "local":  # the settings refused it already; belt and braces
        raise RuntimeError("the WhatsApp simulator is for APP_ENV=local only")
    return SimulatorMessaging(settings.whatsapp_app_secret.get_secret_value())
