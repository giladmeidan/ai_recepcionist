"""Sending what she said, AT MOST ONCE (T315 step 4, ADR-031 decision 4).

The send has no idempotency key and the provider says nothing of a call that timed out,
so a retry after an unknown result can reach the customer twice. Therefore, for each
part of a reply, in order:

1. a row `(conversation, turn, part)` is written FIRST, `pending` (its unique key makes
a second attempt find the first one's row);
2. the port is called with no transaction open (ADR-030);
3. the row records what happened: `sent` with the provider's id; `failed` for a definite
   refusal (nothing reached the customer); `unknown` for anything that may have (a
   timeout, a reset, a bug in the adapter: ANY other exception is unknown too).

A part whose row already exists is never sent again, whatever its status; a `pending`
row that is not ours (a crash between the write and the call) is marked `unknown`. After
a part that did not go through, the later parts are not sent: half a reply followed by
the rest reads worse than a short one. Delivery statuses from the provider move a row
forward later (`store.apply_status`). The row holds no text: her words are in the
conversation's log."""

import logging
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text

from aibos_api.core.jobs.port import SideScope
from aibos_api.modules.billing.usage import (
    SOURCE_CHANNEL_MESSAGE,
    WHATSAPP_OUTBOUND_PART,
    record_chat_usage_kept,
)
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCode,
    MessagingError,
    MessagingPort,
    TextMessage,
)
from aibos_api.modules.channels.render import Outgoing

__all__ = ["Destination", "SendReport", "send_outgoing"]

_log = logging.getLogger("aibos_api.modules.channels")
_GOOD: Final = frozenset({"sent", "delivered", "read"})


@dataclass(frozen=True)
class Destination:
    business_id: uuid.UUID
    connection_id: uuid.UUID
    contact_id: uuid.UUID
    conversation_id: uuid.UUID
    turn: int
    account_id: str  # the provider's number id of the business
    to: str  # the customer's id on the channel


@dataclass
class SendReport:
    sent: int = 0
    failed: int = 0
    unknown: int = 0
    skipped: int = 0  # parts that already had a row

    @property
    def clean(self) -> bool:
        return not (self.failed or self.unknown)


async def send_outgoing(
    side: SideScope,
    port: MessagingPort,
    destination: Destination,
    outgoing: list[Outgoing],
) -> SendReport:
    report = SendReport()
    for part, item in enumerate(outgoing, start=1):
        row = await _claim_part(side, destination, part, item.kind)
        if row is None:
            report.skipped += 1
            if await _stops_here(side, destination, part):
                break
            continue
        provider_id: str | None = None
        status, code = "sent", None
        try:
            provider_id = await _send(port, destination, item)
        except MessagingError as error:
            if error.code is MessagingCode.UNKNOWN:
                status, code = "unknown", "unknown"
            else:
                status, code = "failed", error.code.value
        except Exception as error:  # noqa: BLE001 - it may have been sent: never again
            _log.warning(
                "send raised",
                extra={"fields": {"error": type(error).__name__}},
            )
            status, code = "unknown", "adapter_error"
        await _record(side, destination, row, status, code, provider_id)
        if status == "sent":
            report.sent += 1
            continue
        if status == "failed":
            report.failed += 1
        else:
            report.unknown += 1
        break
    return report


async def _send(port: MessagingPort, destination: Destination, item: Outgoing) -> str:
    message = item.message
    if isinstance(message, TextMessage):
        sent = await port.send_text(destination.account_id, destination.to, message)
    elif isinstance(message, ButtonsMessage):
        sent = await port.send_buttons(destination.account_id, destination.to, message)
    elif isinstance(message, ListMessage):
        sent = await port.send_list(destination.account_id, destination.to, message)
    else:  # pragma: no cover - the union is closed
        raise MessagingError(MessagingCode.BAD_REQUEST)
    return sent.provider_message_id


async def _claim_part(
    side: SideScope, destination: Destination, part: int, kind: str
) -> uuid.UUID | None:
    """The new row's id, or None when this part already has one (then a `pending` row is
    marked `unknown`: whoever wrote it never recorded the result)."""
    async with side() as session:
        made = (
            await session.execute(
                text(
                    "insert into public.channel_messages (business_id, connection_id, "
                    "contact_id, conversation_id, direction, kind, turn, part, "
                    "delivery_status) values (:b, :connection, :contact, "
                    ":conversation, 'outbound', :kind, :turn, :part, 'pending') "
                    "on conflict (business_id, conversation_id, turn, part) "
                    "where direction = 'outbound' do nothing returning id"
                ),
                {
                    "b": destination.business_id,
                    "connection": destination.connection_id,
                    "contact": destination.contact_id,
                    "conversation": destination.conversation_id,
                    "kind": kind,
                    "turn": destination.turn,
                    "part": part,
                },
            )
        ).first()
        if made is not None:
            return uuid.UUID(str(made.id))
        await session.execute(
            text(
                "update public.channel_messages set delivery_status = 'unknown', "
                "delivery_status_at = now(), delivery_error_code = 'interrupted' "
                "where business_id = :b and conversation_id = :conversation "
                "and direction = 'outbound' and turn = :turn and part = :part "
                "and delivery_status = 'pending'"
            ),
            {
                "b": destination.business_id,
                "conversation": destination.conversation_id,
                "turn": destination.turn,
                "part": part,
            },
        )
    return None


async def _stops_here(side: SideScope, destination: Destination, part: int) -> bool:
    """Whether the existing row of `part` says it did not go through."""
    async with side() as session:
        status = (
            await session.execute(
                text(
                    "select delivery_status from public.channel_messages "
                    "where business_id = :b and conversation_id = :conversation "
                    "and direction = 'outbound' and turn = :turn and part = :part"
                ),
                {
                    "b": destination.business_id,
                    "conversation": destination.conversation_id,
                    "turn": destination.turn,
                    "part": part,
                },
            )
        ).scalar_one()
    return status not in _GOOD


async def _record(
    side: SideScope,
    destination: Destination,
    row: uuid.UUID,
    status: str,
    code: str | None,
    provider_id: str | None,
) -> None:
    async with side() as session:
        await session.execute(
            text(
                "update public.channel_messages set delivery_status = :status, "
                "delivery_status_at = now(), delivery_error_code = :code, "
                "provider_message_id = :provider "
                "where business_id = :b and id = :id and delivery_status = 'pending'"
            ),
            {
                "status": status,
                "code": code,
                "provider": provider_id,
                "b": destination.business_id,
                "id": row,
            },
        )
        if status == "sent":
            # The usage ledger (T453): one part the provider accepted, in the
            # transaction that records it as sent, once per row. A part that may have
            # arrived (`unknown`) or did not (`failed`) is not counted. In a savepoint:
            # the provider has the part, so a ledger fault must not undo `sent` and its
            # id (it is logged); a rollback of this transaction still takes the row.
            await record_chat_usage_kept(
                session,
                destination.business_id,
                destination.conversation_id,
                WHATSAPP_OUTBOUND_PART,
                1,
                SOURCE_CHANNEL_MESSAGE,
                str(row),
            )
