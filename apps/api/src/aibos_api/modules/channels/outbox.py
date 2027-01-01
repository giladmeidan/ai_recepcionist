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
conversation's log.

A STAFF REPLY (T309, ADR-042 decision 4) is a person's text, written in "שיחות" to a
paused chat. It goes through the same three steps, with a row of its own: no turn, no
part, the `staff_reply_id` that names it, which is unique, so it is sent at most once
whatever retries. The row is written under the contact's lock, after the window is
read AGAIN by the database's clock: a window that closed between the owner's write and
this send leaves a `failed` row with the code `window_closed_at_send` and an audit
event, and sends nothing (the screen shows it). A contact BLOCKED at that moment
(T321) gets the same: a `failed` row with `contact_blocked_at_send`, one audit event,
nothing sent. A row left `pending` by a process that
died is settled `unknown` after `RECOVER_AFTER_SECONDS` and never sent again. The
caller (`turn._staff_round`) decides WHEN: never while the same contact's automatic
reply is between two parts, and one reply at a time, oldest first."""

import logging
import uuid
from dataclasses import dataclass, field, replace
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.jobs.port import SideScope
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.usage import (
    SOURCE_CHANNEL_MESSAGE,
    WHATSAPP_OUTBOUND_PART,
    record_chat_usage_kept,
)
from aibos_api.modules.channels.blocks import CONTACT_BLOCKED_AT_SEND, is_blocked
from aibos_api.modules.channels.inbox import newest_answerable_sql
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCode,
    MessagingError,
    MessagingPort,
    TextMessage,
)
from aibos_api.modules.channels.render import Outgoing

__all__ = [
    "STAFF_WINDOW_CLOSED",
    "Destination",
    "SendReport",
    "StaffReply",
    "send_outgoing",
    "send_staff_replies",
    "settle_staff_rows",
    "unsent_staff_replies",
]

_log = logging.getLogger("aibos_api.modules.channels")
_GOOD: Final = frozenset({"sent", "delivered", "read"})
# The error code of a staff reply the window kept back (its row is `failed`).
STAFF_WINDOW_CLOSED: Final = "window_closed_at_send"


@dataclass(frozen=True)
class Destination:
    business_id: uuid.UUID
    connection_id: uuid.UUID
    contact_id: uuid.UUID
    conversation_id: uuid.UUID
    turn: int
    account_id: str  # the provider's number id of the business
    to: str  # the customer's id on the channel
    # The contact's VERIFIED phone, when the channel gave it (T318): the Graph adapter
    # addresses it, and `to` only when there is none. Never a phone nobody verified.
    phone: str | None = None


@dataclass
class SendReport:
    sent: int = 0
    failed: int = 0
    unknown: int = 0
    skipped: int = 0  # parts that already had a row
    # T381: the codes of the definite refusals, so the caller can act on the token's
    # and the account's.
    refused: set[MessagingCode] = field(default_factory=set)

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
                report.refused.add(error.code)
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
        sent = await port.send_text(
            destination.account_id, destination.to, message, phone=destination.phone
        )
    elif isinstance(message, ButtonsMessage):
        sent = await port.send_buttons(
            destination.account_id, destination.to, message, phone=destination.phone
        )
    elif isinstance(message, ListMessage):
        sent = await port.send_list(
            destination.account_id, destination.to, message, phone=destination.phone
        )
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


# --- an owner's reply (T309) -------------------------------------------------------


@dataclass(frozen=True)
class StaffReply:
    id: uuid.UUID
    conversation_id: uuid.UUID
    body: str


_UNSENT = text(
    "select r.id, r.conversation_id, r.body from public.staff_replies r "
    "join public.conversations c on c.business_id = r.business_id "
    "and c.id = r.conversation_id where r.business_id = :b and c.contact_id = :contact "
    "and c.channel = 'whatsapp' "
    "and not exists (select 1 from public.channel_messages m "
    "where m.business_id = r.business_id and m.staff_reply_id = r.id) "
    "order by r.created_at, r.id"
)
# A row `pending` for longer than a send may take is the trace of a process that died
# between the row and the call: it may have reached the customer, so it is `unknown`.
_STALE = text(
    "update public.channel_messages set delivery_status = 'unknown', "
    "delivery_status_at = now(), delivery_error_code = 'interrupted' "
    "where business_id = :b and contact_id = :contact and direction = 'outbound' "
    "and staff_reply_id is not null and delivery_status = 'pending' "
    "and received_at < now() - make_interval(secs => :stale)"
)
_IN_FLIGHT = text(
    "select count(*) from public.channel_messages where business_id = :b "
    "and contact_id = :contact and direction = 'outbound' "
    "and staff_reply_id is not null and delivery_status = 'pending'"
)
_LOCK = text(
    "select pg_advisory_xact_lock(hashtext('channels.contact'), hashtext(:contact))"
)
_WINDOW = text(
    "select coalesce(now() - l.sent_at <= make_interval(hours => :hours), false) "
    "from (select 1) one left join lateral "
    f"{newest_answerable_sql(':b', ':contact')} l on true"
)
_STAFF_ROW = text(
    "insert into public.channel_messages (business_id, connection_id, contact_id, "
    "conversation_id, direction, kind, staff_reply_id, delivery_status, "
    "delivery_status_at, delivery_error_code) values (:b, :connection, :contact, "
    ":conversation, 'outbound', 'text', :reply, cast(:status as text), "
    "case when cast(:status as text) = 'pending' then null else now() end, "
    "cast(:code as text)) "
    "on conflict (business_id, staff_reply_id) where staff_reply_id is not null "
    "do nothing returning id"
)


async def unsent_staff_replies(
    session: AsyncSession, business_id: uuid.UUID, contact_id: uuid.UUID
) -> list[StaffReply]:
    """The contact's staff replies that have no outbound row yet, oldest first."""
    rows = await session.execute(_UNSENT, {"b": business_id, "contact": contact_id})
    return [StaffReply(r.id, r.conversation_id, r.body) for r in rows]


async def settle_staff_rows(
    session: AsyncSession,
    business_id: uuid.UUID,
    contact_id: uuid.UUID,
    stale_seconds: float,
) -> bool:
    """Mark the contact's stale `pending` staff rows `unknown`; True when a younger one
    is left (a send may be in flight: nothing goes ahead of it)."""
    given = {"b": business_id, "contact": contact_id}
    await session.execute(_STALE, {**given, "stale": stale_seconds})
    return bool((await session.execute(_IN_FLIGHT, given)).scalar_one())


async def send_staff_replies(
    side: SideScope,
    port: MessagingPort,
    destination: Destination,
    replies: list[StaffReply],
    *,
    window_hours: int,
) -> SendReport:
    """Send each reply as one text, in the order given, at most once. One that did not
    go through does not hold back the next: each is its own message with its own row and
    status (`destination.turn` is unused). `skipped` counts the replies the window
    kept back."""
    report = SendReport()
    for reply in replies:
        here = replace(destination, conversation_id=reply.conversation_id)
        claimed = await _claim_staff(side, here, reply, window_hours)
        if claimed is None:
            report.skipped += 1  # it has a row already: not ours to send
            continue
        row, open_ = claimed
        if not open_:
            report.skipped += 1
            continue
        provider_id: str | None = None
        status, code = "sent", None
        try:
            sent = await port.send_text(
                destination.account_id,
                destination.to,
                TextMessage(reply.body),
                phone=destination.phone,
            )
            provider_id = sent.provider_message_id
        except MessagingError as error:
            if error.code is MessagingCode.UNKNOWN:
                status, code = "unknown", "unknown"
            else:
                status, code = "failed", error.code.value
                report.refused.add(error.code)
        except Exception as error:  # noqa: BLE001 - it may have been sent: never again
            _log.warning(
                "send raised",
                extra={"fields": {"error": type(error).__name__}},
            )
            status, code = "unknown", "adapter_error"
        await _record(side, here, row, status, code, provider_id)
        if status == "sent":
            report.sent += 1
        elif status == "failed":
            report.failed += 1
        else:
            report.unknown += 1
    return report


async def _claim_staff(
    side: SideScope, destination: Destination, reply: StaffReply, window_hours: int
) -> tuple[uuid.UUID, bool] | None:
    """Under the contact's lock: re-read the window, then write the reply's row FIRST,
    `pending` when the window is open, `failed` with `STAFF_WINDOW_CLOSED` (and an audit
    event) when it is not. None when the reply has a row already."""
    async with side() as session:
        await session.execute(_LOCK, {"contact": str(destination.contact_id)})
        # T321: a contact blocked since the owner wrote this is sent nothing. Read
        # first, under the lock the block's own write takes: the row is `failed` with
        # its own code (the screen says so) and nothing goes out.
        blocked = await is_blocked(
            session, destination.business_id, destination.contact_id
        )
        window = not blocked and bool(
            (
                await session.execute(
                    _WINDOW,
                    {
                        "b": destination.business_id,
                        "contact": destination.contact_id,
                        "hours": window_hours,
                    },
                )
            ).scalar_one()
        )
        refusal = CONTACT_BLOCKED_AT_SEND if blocked else STAFF_WINDOW_CLOSED
        made = (
            await session.execute(
                _STAFF_ROW,
                {
                    "b": destination.business_id,
                    "connection": destination.connection_id,
                    "contact": destination.contact_id,
                    "conversation": destination.conversation_id,
                    "reply": reply.id,
                    "status": "pending" if window else "failed",
                    "code": None if window else refusal,
                },
            )
        ).first()
        if made is None:
            return None
        if not window:
            await record(
                session,
                business_id=destination.business_id,
                action=AuditAction.CHANNEL_MESSAGE_SKIPPED,
                target_type=AuditTarget.STAFF_REPLY,
                target_id=reply.id,
                payload={
                    "channel": "whatsapp",
                    "reason": refusal,
                    "conversation_id": str(destination.conversation_id),
                },
            )
        return uuid.UUID(str(made.id)), window
