"""What happens when her turn for a WhatsApp customer fails (T381 part A). `turn.py`
calls it; nothing here calls a model or a provider.

TRIED AGAIN. A fault that may pass (`receptionist.turn.may_pass`) ends the turn
`turn_failed` with `retry: true`: its messages are not taken (`inbox.NOT_TAKEN_SQL`),
the model's view of the chat leaves the try out (`conversations.without_retried`), and
the job comes back after `gap_seconds`. Nothing new is stored: how many tries there
were and when the first failed are the endings of the turns that took the same messages
(`tries_of`). `notify` says whether this ending sends the one line of the outage.

ONLY WHEN SAFE. A turn that wrote, or may have (a succeeded tool call, an action, a
change the diary was asked for, a booking with an unknown result, a writing call cut by
the deadline), is never tried again.

THEN A PERSON (`hand_to_a_person`), in the transaction of the ending: after
`for_seconds` of tries; at once when a turn that wrote fails in any way; when a message
that was tried ends in anything but an answer (a spending limit too, and `turn.py` does
the same for the endings it writes itself); and at a second failure in a row that is not
tried again. The ending says `handoff: true`, which sends the line that the team will
answer. The chat is paused from there, as any handoff pauses it.

A REPLY META REFUSED for the token or the account has summaries of its own
(`tell_of_refusal`): the owner cannot answer before the connection works.

A spending limit reached by a message that never met a fault, and a blocked contact,
are as before: the ending and nothing else. Nothing here logs a text, a name or a
number."""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.channels.blocks import is_blocked
from aibos_api.modules.receptionist.conversations import (
    EventRow,
    TurnFailure,
    ending_of,
    message_of,
    retried_turns,
)
from aibos_api.modules.receptionist.loop import wrote_something
from aibos_api.modules.tools import (
    handed_off_sql,
    read_chat_handoffs,
    record_code_handoff,
    turn_wrote,
)

__all__ = [
    "ACCOUNT_REFUSED_SUMMARY",
    "FAILED_REASON",
    "FAILED_SUMMARY",
    "JITTER",
    "TOKEN_REFUSED_SUMMARY",
    "UNANSWERED_REFUSED_SUMMARY",
    "RetryPolicy",
    "ending_of_failure",
    "gap_seconds",
    "hand_to_a_person",
    "tell_of_refusal",
    "tries_of",
]

FAILED_REASON: Final = "receptionist_failed"
# The handoff's summary: fixed, from code, never the customer's words or the model's.
# The owner words it (drafted here).
FAILED_SUMMARY: Final = (
    "המזכירה לא הצליחה לענות בשיחה הזאת בגלל תקלה. כדאי לבדוק אם משהו כבר נקבע או "
    "נשמר, ולענות ללקוח."
)
# When WhatsApp refuses the business's messages, the owner cannot answer either: what
# to do first. Her reply did not arrive (the token, or the account), or nothing was
# written because the connection was already marked. Drafted here, as the one above.
TOKEN_REFUSED_SUMMARY: Final = (
    "התשובה האחרונה לא הגיעה ללקוח, כי וואטסאפ מסרב כרגע לשלוח הודעות. קודם חברו "
    "מחדש את וואטסאפ ב״חיבורים״, ואז ענו כאן."
)
ACCOUNT_REFUSED_SUMMARY: Final = (
    "התשובה האחרונה לא הגיעה ללקוח, כי וואטסאפ מסרב כרגע לשלוח הודעות מהחשבון. "
    "קודם צריך לתקן את החשבון ב־Meta, ואז לענות כאן."
)
UNANSWERED_REFUSED_SUMMARY: Final = (
    "ההודעה האחרונה של הלקוח לא נענתה, כי וואטסאפ מסרב כרגע לשלוח הודעות. קודם "
    "חברו מחדש את וואטסאפ ב״חיבורים״, ואז ענו כאן."
)
# A gap is up to this share longer, by the chat and the try, so that all the chats one
# fault hit do not come back in the same second.
JITTER: Final = 0.1
# The failures that are not tried again and that, twice in a row in one chat, ask a
# person.
_NOT_RETRIED: Final = frozenset(
    {
        "model_refused",
        "model_truncated",
        "model_invalid_output",
        "model_error",
        "too_many_steps",
        "unconfirmed_action",
        "internal_error",
    }
)


@dataclass(frozen=True)
class RetryPolicy:
    """The gaps double from `first_seconds` up to `max_gap_seconds`, until
    `for_seconds` after the first failure (the settings `whatsapp_retry_*`)."""

    first_seconds: float = 30.0
    max_gap_seconds: float = 480.0
    for_seconds: float = 3600.0


def gap_seconds(
    policy: RetryPolicy, conversation_id: uuid.UUID, turn: int, attempt: int
) -> float:
    """How long after failed try number `attempt` (turn `turn`) the next one is due.
    The same answer every time it is asked, so nothing is stored."""
    base = min(policy.first_seconds * 2 ** min(attempt - 1, 20), policy.max_gap_seconds)
    spread = hashlib.sha256(f"{conversation_id}|{turn}".encode()).digest()[0] / 255
    return float(base * (1 + JITTER * spread))


def tries_of(rows: Sequence[EventRow], sources: frozenset[str]) -> list[EventRow]:
    """The endings, oldest first, of the failed tries of any of these messages."""
    again = retried_turns(rows)
    found = []
    for row in rows:
        if row.kind != "turn_failed" or row.turn not in again:
            continue
        first = message_of(list(rows), row.turn)
        if first is not None and sources & set(first.payload.get("sources", ())):
            found.append(row)
    return found


def _failed_before(rows: list[EventRow], turn: int) -> bool:
    """Did the turn before this one fail too, in a way that is not tried again? Tries,
    interrupted turns and repeats are looked past."""
    for number in sorted({r.turn for r in rows if r.turn < turn}, reverse=True):
        ending = ending_of(rows, number)
        if ending is None or ending.payload.get("retry") is True:
            continue
        if ending.kind == "reply":
            return False
        code = ending.payload.get("code")
        if code not in ("interrupted", "duplicate"):
            return code in _NOT_RETRIED
    return False


_HANDED = text(f"select {handed_off_sql(':b', ':c')}")
# Did the outage's line go out, or may it have?
_TOLD = text(
    "select exists (select 1 from public.channel_messages m "
    "where m.business_id = :b and m.conversation_id = :c and m.direction = 'outbound' "
    "and m.turn = any(:turns) and m.delivery_status <> 'failed')"
)


async def _handed(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> bool:
    return bool(await session.scalar(_HANDED, {"b": business_id, "c": conversation_id}))


async def hand_to_a_person(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> None:
    """Ask a person for the chat, once: nothing when it has a handoff already."""
    if not await _handed(session, business_id, conversation_id):
        await record_code_handoff(
            session,
            business_id,
            conversation_id,
            reason=FAILED_REASON,
            summary=FAILED_SUMMARY,
        )


async def tell_of_refusal(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    summary: str,
) -> None:
    """Ask a person for the chat with `summary`, one of the refusal ones. Also when it
    has a handoff already (the line that said so was refused too): the newest summary is
    the one the owner reads. Nothing when that is already this one."""
    have = await read_chat_handoffs(session, business_id, conversation_id, 100)
    if not have or have[-1].summary != summary:
        await record_code_handoff(
            session,
            business_id,
            conversation_id,
            reason=FAILED_REASON,
            summary=summary,
        )


async def ending_of_failure(
    session: AsyncSession,
    rows: list[EventRow],
    *,
    failure: TurnFailure,
    policy: RetryPolicy,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    contact_id: uuid.UUID,
    turn: int,
) -> dict[str, object]:
    """What joins the `turn_failed` ending of `turn`, whose chat's rows these are; the
    handoff, when there is one, is written in the same transaction."""
    if await is_blocked(session, business_id, contact_id):
        return {}
    message = message_of(rows, turn)
    sources = frozenset(() if message is None else message.payload.get("sources", ()))
    tries = tries_of(rows, sources)
    wrote = (
        failure.doubt
        or wrote_something(rows, turn)
        or await turn_wrote(session, business_id, conversation_id, turn)
    )
    if failure.retriable:
        since = max((t.age_seconds for t in tries), default=0.0)
        handed = await _handed(session, business_id, conversation_id)
        if not (wrote or handed) and since < policy.for_seconds:
            told = await session.scalar(
                _TOLD,
                {
                    "b": business_id,
                    "c": conversation_id,
                    "turns": [t.turn for t in tries if t.payload.get("notify")],
                },
            )
            return {"retry": True, "notify": not told}
    elif not (
        wrote
        or tries
        or (failure.code != "budget_exhausted" and _failed_before(rows, turn))
    ):
        return {}
    await hand_to_a_person(session, business_id, conversation_id)
    return {"handoff": True}
