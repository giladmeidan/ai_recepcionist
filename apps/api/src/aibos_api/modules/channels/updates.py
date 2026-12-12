"""What a WhatsApp webhook body says, read tolerantly (T315 step 3, ADR-031, the
reference's "Webhooks" section).

A POST can batch up to 1,000 updates over several `entry` and `changes` elements and
several `phone_number_id`s, so `parse_body` walks all of them and returns ONE
`NumberBatch` per number. An element that is not the shape we know is dropped by itself,
never the whole body: the webhook answers 200 for an unknown shape and stores nothing
for it (Meta would retry a refusal for a week).

THE USER IS THE BSUID (`contacts[].user_id`, `messages[].from_user_id`,
`statuses[].recipient_user_id`), the one id always present. `from` and `wa_id` are the
phone and are optional: they are read as the phone, never as the identity, and a message
with no BSUID is dropped (ADR-031 decision 3). A `failed` status has no `contacts`
block; a reaction may have no `emoji`; an `unsupported` message carries `errors`: none
of that is needed here.

HOW A MESSAGE IS CLASSIFIED (`handled_as`, stored at insert and never updated): `turn`
(text, a button or list tap: the model answers it), `fixed_reply` (voice, audio, image,
video, sticker, document, location, contacts, `unsupported` and any type we do not know:
one fixed text-only line, no model call) or `ignored` (a reaction, a system notice: no
reply). Nothing here logs: a body holds what a customer wrote."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

__all__ = [
    "BODY_MAX_CHARS",
    "HANDLED_FIXED_REPLY",
    "HANDLED_IGNORED",
    "HANDLED_TURN",
    "InboundMessage",
    "NumberBatch",
    "StatusUpdate",
    "parse_body",
]

HANDLED_TURN = "turn"
HANDLED_FIXED_REPLY = "fixed_reply"
HANDLED_IGNORED = "ignored"

# The provider's own limit for a text; a longer value cannot be a real message.
BODY_MAX_CHARS = 4096
_ID_MAX = 256
_USER_MAX = 128
_ACCOUNT_MAX = 128
_ERROR_CODE_MAX = 64

# The media and other types the receptionist does not read (the brief, "Non-text").
_FIXED_REPLY_TYPES = frozenset(
    {"audio", "image", "video", "sticker", "document", "location", "contacts"}
)
_IGNORED_TYPES = frozenset({"reaction", "system"})
_STATUSES = frozenset({"sent", "delivered", "read", "failed"})


@dataclass(frozen=True)
class InboundMessage:
    """One customer message, ready to store."""

    provider_message_id: str
    user_id: str  # the BSUID
    phone: str | None  # what WhatsApp sent, untouched; the contacts service checks it
    at: datetime  # the provider's timestamp (whole seconds)
    kind: str
    handled_as: str
    body: str | None = None
    reply_id: str | None = None


@dataclass(frozen=True)
class StatusUpdate:
    """The delivery status of a message we sent."""

    provider_message_id: str
    status: str  # sent, delivered, read, failed
    at: datetime
    error_code: str | None = None


@dataclass(frozen=True)
class NumberBatch:
    """Everything a body says for one business number, in the order it arrived."""

    phone_number_id: str
    messages: tuple[InboundMessage, ...]
    statuses: tuple[StatusUpdate, ...]


# A NUL (Postgres text cannot hold one) and a lone UTF-16 surrogate (a JSON `\ud800` is
# valid JSON, but its Python string cannot be encoded to UTF-8): either one would turn
# a signed delivery into a 500, and Meta would retry it for days (T315 review S2).
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def _text(value: Any, limit: int, *, drop: bool = True) -> str | None:
    """A non-empty string of at most `limit` characters, else None. A NUL or a lone
    surrogate is dropped from a text a customer wrote (`drop`); an id that holds one is
    refused, since a changed id would no longer be the provider's."""
    if not isinstance(value, str):
        return None
    if _UNSTORABLE.search(value):
        if not drop:
            return None
        value = _UNSTORABLE.sub("", value)
    return value if 1 <= len(value) <= limit else None


def _when(value: Any) -> datetime | None:
    """The provider's `timestamp`: epoch seconds as a string (or a number)."""
    try:
        seconds = int(str(value)) if not isinstance(value, bool) else None
    except ValueError:
        return None
    if seconds is None or not 0 < seconds < 253_402_300_800:  # up to year 9999
        return None
    return datetime.fromtimestamp(seconds, UTC)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _phones_by_user(contacts: list[Any]) -> dict[str, str]:
    """`wa_id` of each `contacts[]` element by its BSUID. Only what WhatsApp sent."""
    found: dict[str, str] = {}
    for item in contacts:
        contact = _dict(item)
        user = _text(contact.get("user_id"), _USER_MAX, drop=False)
        phone = _text(contact.get("wa_id"), _USER_MAX, drop=False)
        if user is not None and phone is not None:
            found[user] = phone
    return found


def _classify(message: dict[str, Any]) -> tuple[str, str, str | None, str | None]:
    """(kind, handled_as, body, reply_id) of one message element."""
    kind = message.get("type")
    if kind == "text":
        body = _text(_dict(message.get("text")).get("body"), BODY_MAX_CHARS)
        if body is not None:
            return "text", HANDLED_TURN, body, None
        return "unsupported", HANDLED_FIXED_REPLY, None, None
    if kind == "interactive":
        interactive = _dict(message.get("interactive"))
        tap_type = interactive.get("type")
        if tap_type in ("button_reply", "list_reply"):
            tap = _dict(interactive.get(tap_type))
            reply_id = _text(tap.get("id"), _ID_MAX, drop=False)
            title = _text(tap.get("title"), BODY_MAX_CHARS)
            if reply_id is not None and title is not None:
                return str(tap_type), HANDLED_TURN, title, reply_id
        return "unsupported", HANDLED_FIXED_REPLY, None, None
    if isinstance(kind, str) and kind in _IGNORED_TYPES:
        return kind, HANDLED_IGNORED, None, None
    if isinstance(kind, str) and kind in _FIXED_REPLY_TYPES:
        return kind, HANDLED_FIXED_REPLY, None, None
    # `unsupported`, and a type this version does not know: the customer sent
    # something we cannot read, so they get the one fixed line.
    return "unsupported", HANDLED_FIXED_REPLY, None, None


def _message(item: Any, phones: dict[str, str]) -> InboundMessage | None:
    message = _dict(item)
    message_id = _text(message.get("id"), _ID_MAX, drop=False)
    user = _text(message.get("from_user_id"), _USER_MAX, drop=False)
    at = _when(message.get("timestamp"))
    if message_id is None or user is None or at is None:
        return None
    kind, handled_as, body, reply_id = _classify(message)
    phone = phones.get(user) or _text(message.get("from"), _USER_MAX, drop=False)
    return InboundMessage(
        provider_message_id=message_id,
        user_id=user,
        phone=phone,
        at=at,
        kind=kind,
        handled_as=handled_as,
        body=body,
        reply_id=reply_id,
    )


def _status(item: Any) -> StatusUpdate | None:
    status = _dict(item)
    message_id = _text(status.get("id"), _ID_MAX, drop=False)
    state = status.get("status")
    at = _when(status.get("timestamp"))
    if message_id is None or state not in _STATUSES or at is None:
        return None
    code: str | None = None
    if state == "failed":
        errors = _list(status.get("errors"))
        raw = _dict(errors[0]).get("code") if errors else None
        if isinstance(raw, int | str) and not isinstance(raw, bool):
            code = str(raw)[:_ERROR_CODE_MAX] or None
    return StatusUpdate(message_id, str(state), at, code)


def parse_body(body: Any) -> list[NumberBatch]:
    """The batches of a decoded webhook body, one per `phone_number_id`, in first-seen
    order. Anything that is not the shape we know yields nothing for that element."""
    batches: dict[str, tuple[list[InboundMessage], list[StatusUpdate]]] = {}
    root = _dict(body)
    if root.get("object") != "whatsapp_business_account":
        return []
    for entry in _list(root.get("entry")):
        for change in _list(_dict(entry).get("changes")):
            change_element = _dict(change)
            if change_element.get("field") != "messages":
                continue
            value = _dict(change_element.get("value"))
            number = _text(
                _dict(value.get("metadata")).get("phone_number_id"),
                _ACCOUNT_MAX,
                drop=False,
            )
            if number is None:
                continue
            messages, statuses = batches.setdefault(number, ([], []))
            phones = _phones_by_user(_list(value.get("contacts")))
            for item in _list(value.get("messages")):
                if (parsed := _message(item, phones)) is not None:
                    messages.append(parsed)
            for item in _list(value.get("statuses")):
                if (state := _status(item)) is not None:
                    statuses.append(state)
    return [
        NumberBatch(number, tuple(messages), tuple(statuses))
        for number, (messages, statuses) in batches.items()
        if messages or statuses
    ]
