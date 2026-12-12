"""Signed Cloud-API-shaped webhook bodies, for the simulator, the tests and the evals
(T315 step 3, ADR-021 decision 12).

Nothing here talks to a network or reads a setting: a `PayloadBuilder` is built with the
platform's app secret, the business number's `phone_number_id` and a clock, and each
call returns a `Delivery`, the exact bytes of a POST body and the headers Meta would
send, with `X-Hub-Signature-256` computed by `signature.sign` over those bytes. The
shapes are the reference's (`docs/references/whatsapp-cloud-api.md`, "Webhooks"): the
BSUID is always there (`contacts[].user_id`, `messages[].from_user_id`,
`statuses[].recipient_user_id`), the phone (`wa_id`, `from`) only when the `Customer`
has one, a `failed` status carries no `contacts`, a reaction may omit its emoji, and an
`unsupported` message carries `errors`.

An `Update` is one message or one status. `deliver(*updates)` makes ONE body from any
number of them, over several business numbers if they name several (one `entry` per
number), which is how a test builds Meta's batches. The named shapes of the brief are
methods: `duplicate` (the same bytes again), `swapped` (two messages whose delivery
order is the reverse of their send order), `burst`, `late` (older than the 24-hour
window).

Ids are `wamid.sim.<n>`, counted per builder, so two builders on one database must be
given different `id_prefix`es. A body is JSON with the non-ASCII text written as it is
(`ensure_ascii=False`) or escaped as `\\uXXXX` (`escape=True`): the receiver verifies
the raw bytes, so both must pass."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from aibos_api.modules.channels.signature import sign

__all__ = [
    "SIGNATURE_HEADER",
    "Customer",
    "Delivery",
    "PayloadBuilder",
    "Update",
]

SIGNATURE_HEADER = "X-Hub-Signature-256"
_OLDER_THAN_WINDOW = timedelta(hours=25)


@dataclass(frozen=True)
class Customer:
    """Who writes. `user_id` is the BSUID (country code, a dot, an id); `phone` is
    `None` for a user whose number WhatsApp does not share."""

    user_id: str = "IL.13491208655302741918"
    phone: str | None = "972501234567"
    name: str | None = None


@dataclass(frozen=True)
class Update:
    """One message or one status, for the number it belongs to."""

    phone_number_id: str
    customer: Customer | None
    message: dict[str, Any] | None = None
    status: dict[str, Any] | None = None


@dataclass(frozen=True)
class Delivery:
    """One POST: the raw body, and the headers that go with it."""

    body: bytes
    headers: dict[str, str]
    message_ids: tuple[str, ...] = field(default=())

    def tampered(self) -> "Delivery":
        """The same headers over a body that changed by one byte: a bad signature."""
        return Delivery(self.body + b" ", self.headers, self.message_ids)

    def without_signature(self) -> "Delivery":
        kept = {k: v for k, v in self.headers.items() if k != SIGNATURE_HEADER}
        return Delivery(self.body, kept, self.message_ids)


class PayloadBuilder:
    def __init__(
        self,
        app_secret: str,
        phone_number_id: str,
        *,
        clock: Callable[[], datetime] | None = None,
        customer: Customer | None = None,
        id_prefix: str = "wamid.sim",
        waba_id: str = "100000000000001",
        display_phone: str = "15550000001",
        escape: bool = False,
    ) -> None:
        self._secret = app_secret
        self.phone_number_id = phone_number_id
        self._clock = clock or (lambda: datetime.now(UTC))
        self.customer = customer or Customer()
        self._prefix = id_prefix
        self._waba_id = waba_id
        self._display_phone = display_phone
        self._escape = escape
        self._count = 0

    # --- ids and time ---

    def next_id(self) -> str:
        self._count += 1
        return f"{self._prefix}.{self._count}"

    def _stamp(self, at: datetime | None) -> str:
        return str(int((at or self._clock()).timestamp()))

    # --- messages (each is an Update; `deliver` signs them) ---

    def _message(
        self,
        kind: str,
        content: dict[str, Any],
        *,
        message_id: str | None,
        at: datetime | None,
        customer: Customer | None,
        phone_number_id: str | None,
    ) -> Update:
        who = customer or self.customer
        message: dict[str, Any] = {
            "from_user_id": who.user_id,
            "id": message_id or self.next_id(),
            "timestamp": self._stamp(at),
            "type": kind,
            **content,
        }
        if who.phone is not None:
            message["from"] = who.phone
        return Update(phone_number_id or self.phone_number_id, who, message=message)

    def text(
        self,
        body: str,
        *,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
        phone_number_id: str | None = None,
    ) -> Update:
        return self._message(
            "text",
            {"text": {"body": body}},
            message_id=message_id,
            at=at,
            customer=customer,
            phone_number_id=phone_number_id,
        )

    def button_reply(
        self,
        reply_id: str,
        title: str,
        *,
        context_id: str | None = None,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        return self._tap(
            "button_reply",
            {"id": reply_id, "title": title},
            context_id=context_id,
            message_id=message_id,
            at=at,
            customer=customer,
        )

    def list_reply(
        self,
        reply_id: str,
        title: str,
        description: str | None = None,
        *,
        context_id: str | None = None,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        reply: dict[str, Any] = {"id": reply_id, "title": title}
        if description is not None:
            reply["description"] = description
        return self._tap(
            "list_reply",
            reply,
            context_id=context_id,
            message_id=message_id,
            at=at,
            customer=customer,
        )

    def _tap(
        self,
        tap: str,
        reply: dict[str, Any],
        *,
        context_id: str | None,
        message_id: str | None,
        at: datetime | None,
        customer: Customer | None,
    ) -> Update:
        content: dict[str, Any] = {"interactive": {"type": tap, tap: reply}}
        if context_id is not None:
            content["context"] = {"from": self._display_phone, "id": context_id}
        return self._message(
            "interactive",
            content,
            message_id=message_id,
            at=at,
            customer=customer,
            phone_number_id=None,
        )

    def audio(
        self,
        *,
        voice: bool = True,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        """A voice note (`voice: true`, OGG/Opus) or an audio file."""
        return self._media(
            "audio",
            {
                "id": "media.1",
                "mime_type": "audio/ogg; codecs=opus" if voice else "audio/mpeg",
                "voice": voice,
            },
            message_id,
            at,
            customer,
        )

    def image(
        self,
        caption: str | None = None,
        *,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        media: dict[str, Any] = {"id": "media.2", "mime_type": "image/jpeg"}
        if caption is not None:
            media["caption"] = caption
        return self._media("image", media, message_id, at, customer)

    def _media(
        self,
        kind: str,
        media: dict[str, Any],
        message_id: str | None,
        at: datetime | None,
        customer: Customer | None,
    ) -> Update:
        return self._message(
            kind,
            {kind: {**media, "sha256": "0" * 44}},
            message_id=message_id,
            at=at,
            customer=customer,
            phone_number_id=None,
        )

    def reaction(
        self,
        message_id_reacted_to: str,
        emoji: str | None = "👍",
        *,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        """A reaction; with `emoji=None` the key is absent, as when it is removed."""
        reaction: dict[str, Any] = {"message_id": message_id_reacted_to}
        if emoji is not None:
            reaction["emoji"] = emoji
        return self._message(
            "reaction",
            {"reaction": reaction},
            message_id=message_id,
            at=at,
            customer=customer,
            phone_number_id=None,
        )

    def unsupported(
        self,
        *,
        message_id: str | None = None,
        at: datetime | None = None,
        customer: Customer | None = None,
    ) -> Update:
        return self._message(
            "unsupported",
            {"errors": [{"code": 131051, "title": "Message type is not supported"}]},
            message_id=message_id,
            at=at,
            customer=customer,
            phone_number_id=None,
        )

    def late(self, body: str = "היי", *, customer: Customer | None = None) -> Update:
        """A text whose provider time is older than the 24-hour window."""
        return self.text(body, at=self._clock() - _OLDER_THAN_WINDOW, customer=customer)

    def burst(
        self, bodies: list[str], *, customer: Customer | None = None
    ) -> list[Update]:
        """Messages sent one second apart, in order, as a customer types three at
        once; deliver them together or one by one."""
        start = self._clock()
        return [
            self.text(body, at=start + timedelta(seconds=index), customer=customer)
            for index, body in enumerate(bodies)
        ]

    def swapped(
        self, first: str, second: str, *, customer: Customer | None = None
    ) -> tuple[Update, Update]:
        """Two texts SENT in the order (first, second), returned in the order they are
        DELIVERED: second, then first. Meta does not promise order."""
        start = self._clock()
        sent_first = self.text(first, at=start, customer=customer)
        sent_second = self.text(
            second, at=start + timedelta(seconds=1), customer=customer
        )
        return sent_second, sent_first

    # --- statuses ---

    def status(
        self,
        message_id: str,
        state: str,
        *,
        at: datetime | None = None,
        error_code: int | None = None,
        customer: Customer | None = None,
    ) -> Update:
        """A status of a message we sent. `failed` carries `errors` and no customer
        block (the reference); the others carry the recipient's BSUID."""
        who = customer or self.customer
        status: dict[str, Any] = {
            "id": message_id,
            "status": state,
            "timestamp": self._stamp(at),
            "recipient_user_id": who.user_id,
        }
        if who.phone is not None:
            status["recipient_id"] = who.phone
        if state == "failed":
            status["errors"] = [
                {"code": error_code or 131047, "title": "Re-engagement message"}
            ]
        return Update(
            self.phone_number_id,
            None if state == "failed" else who,
            status=status,
        )

    # --- bodies ---

    def deliver(self, *updates: Update, one_change_each: bool = False) -> Delivery:
        """ONE signed POST holding all of `updates`, grouped by number: one `entry` per
        `phone_number_id`. `one_change_each` puts every update in its own `change`
        (Meta may do either)."""
        entries: list[dict[str, Any]] = []
        for number in dict.fromkeys(u.phone_number_id for u in updates):
            mine = [u for u in updates if u.phone_number_id == number]
            groups = [[u] for u in mine] if one_change_each else [mine]
            entries.append(
                {
                    "id": self._waba_id,
                    "changes": [
                        {"field": "messages", "value": self._value(number, group)}
                        for group in groups
                    ],
                }
            )
        body = {"object": "whatsapp_business_account", "entry": entries}
        return self._sign(
            body,
            tuple(u.message["id"] for u in updates if u.message is not None),
        )

    def _value(self, number: str, updates: list[Update]) -> dict[str, Any]:
        contacts: dict[str, dict[str, Any]] = {}
        for update in updates:
            if update.customer is None:
                continue
            who = update.customer
            contact: dict[str, Any] = {"user_id": who.user_id}
            if who.phone is not None:
                contact["wa_id"] = who.phone
            if who.name is not None:
                contact["profile"] = {"name": who.name}
            contacts.setdefault(who.user_id, contact)
        value: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "metadata": {
                "display_phone_number": self._display_phone,
                "phone_number_id": number,
            },
        }
        if contacts:
            value["contacts"] = list(contacts.values())
        messages = [u.message for u in updates if u.message is not None]
        statuses = [u.status for u in updates if u.status is not None]
        if messages:
            value["messages"] = messages
        if statuses:
            value["statuses"] = statuses
        return value

    def _sign(self, body: dict[str, Any], message_ids: tuple[str, ...]) -> Delivery:
        raw = json.dumps(
            body, ensure_ascii=self._escape, separators=(",", ":")
        ).encode()
        return Delivery(
            raw,
            {
                "Content-Type": "application/json",
                SIGNATURE_HEADER: sign(self._secret, raw),
            },
            message_ids,
        )

    def duplicate(self, delivery: Delivery) -> Delivery:
        """The same bytes and headers again, as Meta's retry or a replay delivers it."""
        return Delivery(delivery.body, dict(delivery.headers), delivery.message_ids)
