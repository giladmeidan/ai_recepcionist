"""Conversations and the claim of a turn: start, read, `begin_turn` (T105, ADR-023).

A conversation pins one snapshot for good: the live version, or the one named when the
chat starts (decision 12). Its history is `conversation_events`, append-only. A TURN IS
RUNNING while its customer message has no ending (a `reply` or a `turn_failed`) after
it.

EVERY EVENT WRITE TAKES THE CONVERSATION'S LOCK. `pg_advisory_xact_lock` on the
conversation id, like a publish takes its business's (ADR-022 decision 7), then reads
the events and writes. So two sends at once take turns: the second sees the first's
message and is refused `turn_in_progress`; a late writer (a turn that was closed as
`interrupted` meanwhile, a tool call included) sees the ending and writes nothing. The
unique indexes of the table (one message and one ending per turn, one key per message)
are the backstop, and the sequence number is `max + 1` under the lock. This amends the
brief's "the keys are the lock" (ADR-023): the keys alone leave a late action writable
at a higher `seq`.

`begin_turn` runs in the caller's session and commits with it, before any model call or
stream starts; `finish_turn` (`turn.py`) and the tool calls (`loop.py`) use short
scopes of their own. Nothing here holds a connection while a model works.
"""

import json
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.receptionist import texts
from aibos_api.modules.receptionist.models import (
    MAX_TURNS,
    ActionRecord,
    AvailabilityRead,
    Channel,
    ConversationStart,
    ConversationView,
    Inbound,
    StoredReply,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import Entry, entry_index
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.snapshots.service import (
    Snapshot,
    get_live_snapshot,
    get_snapshot,
    list_snapshots,
)

READERS = frozenset(Role)
# A chat is busy while its last turn has no ending and is younger than this; an older
# open turn is closed as `interrupted` by the next claim (decision 2).
STALE_TURN_SECONDS = 120.0

type SessionScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

_ENDINGS = ("reply", "turn_failed")
_NOT_FOUND = "Not found."


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, _NOT_FOUND)


async def require_member(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Any member may. A non-member and a missing business get the one answer every
    receptionist lookup gives for "not yours or not there": the same text as a missing
    conversation, so no message tells them apart."""
    try:
        await require_role(session, business_id, READERS)
    except AppError as error:
        if error.code != ErrorCode.NOT_FOUND:
            raise
        failure = _not_found()
    else:
        return
    raise failure


def greeting_of(document: SnapshotDocument) -> str:
    preferences = document.preferences
    if preferences is not None and preferences.greeting:
        return preferences.greeting
    return texts.DEFAULT_GREETING_HE.format(name=document.business.name)


async def start_conversation(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    channel: Channel,
    version: int | None = None,
) -> ConversationStart:
    """Start a chat on the live version, or on `version`, for good. Any member may.
    `not_found` for a version the business does not have (and for a non-member),
    409 `not_published` when no version is live and none was named."""
    await require_member(session, business_id)
    if version is None:
        snapshot = await get_live_snapshot(session, business_id)
        if snapshot is None:
            raise AppError(
                ErrorCode.NOT_PUBLISHED, 409, "The salon has not published a version."
            )
    else:
        named = next(
            (
                s
                for s in await list_snapshots(session, business_id)
                if s.version == version
            ),
            None,
        )
        if named is None:
            raise _not_found()
        snapshot = await get_snapshot(session, business_id, named.id)
    made = (
        await session.execute(
            text(
                "insert into public.conversations (business_id, snapshot_id, channel) "
                "values (:b, :s, :channel) returning id"
            ),
            {"b": business_id, "s": snapshot.id, "channel": channel},
        )
    ).scalar_one()
    return ConversationStart(
        conversation_id=made,
        version=snapshot.version,
        greeting=greeting_of(snapshot.document),
        channel=channel,
    )


# --- the events of a conversation -----------------------------------------------------


@dataclass(frozen=True)
class EventRow:
    seq: int
    turn: int
    kind: str
    payload: dict[str, Any]
    message_key: uuid.UUID | None
    age_seconds: float


async def lock_conversation(session: AsyncSession, conversation_id: uuid.UUID) -> None:
    """Wait for the conversation's event lock; held until the transaction ends. The
    two-int key cannot clash with the publish lock or the job queue's one-int locks."""
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('conversations.events'), "
            "hashtext(:c))"
        ),
        {"c": str(conversation_id)},
    )


async def read_events(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> list[EventRow]:
    result = await session.execute(
        text(
            "select seq, turn, kind, payload, message_key, "
            "extract(epoch from (now() - created_at))::float8 as age "
            "from public.conversation_events "
            "where business_id = :b and conversation_id = :c order by seq"
        ),
        {"b": business_id, "c": conversation_id},
    )
    return [
        EventRow(r.seq, r.turn, r.kind, r.payload, r.message_key, r.age) for r in result
    ]


async def write_event(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    seq: int,
    turn: int,
    kind: str,
    payload: dict[str, Any],
    message_key: uuid.UUID | None = None,
) -> None:
    await session.execute(
        text(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) values (:b, :c, :seq, :turn, "
            ":kind, cast(:payload as jsonb), :key)"
        ),
        {
            "b": business_id,
            "c": conversation_id,
            "seq": seq,
            "turn": turn,
            "kind": kind,
            "payload": json.dumps(payload, ensure_ascii=False),
            "key": message_key,
        },
    )


def ending_of(rows: list[EventRow], turn: int) -> EventRow | None:
    return next((r for r in rows if r.turn == turn and r.kind in _ENDINGS), None)


def message_of(rows: list[EventRow], turn: int) -> EventRow | None:
    return next(
        (r for r in rows if r.turn == turn and r.kind == "customer_message"), None
    )


def is_open(rows: list[EventRow], turn: int) -> bool:
    """The turn has its own customer message and no ending yet: the only state in which
    anything may be written for it. A turn whose message is not there (a member removed
    after the claim: Row-Level Security shows nothing) or that was closed meanwhile is
    not open."""
    return message_of(rows, turn) is not None and ending_of(rows, turn) is None


def turn_views(
    rows: list[EventRow], stale_seconds: float = STALE_TURN_SECONDS
) -> list[TurnView]:
    """The events grouped by turn, in order. A turn with no ending that is older than
    `stale_seconds` is a dead one (a crash, a restart): it reads as `failed` with the
    code `interrupted`, as the next claim will close it in the log, so a page never
    shows a spinner for ever (on turn 40 no claim can follow)."""
    views: list[TurnView] = []
    for number in sorted({r.turn for r in rows}):
        mine = [r for r in rows if r.turn == number]
        message = next((r for r in mine if r.kind == "customer_message"), None)
        ending = ending_of(rows, number)
        dead = (
            ending is None
            and message is not None
            and message.age_seconds >= stale_seconds
        )
        reply = (
            StoredReply.model_validate(ending.payload)
            if ending is not None and ending.kind == "reply"
            else None
        )
        views.append(
            TurnView(
                turn=number,
                customer_text="" if message is None else str(message.payload["text"]),
                state=(
                    ("failed" if dead else "running")
                    if ending is None
                    else ("replied" if reply is not None else "failed")
                ),
                reply=reply,
                failure_code=(
                    ending.payload["code"]
                    if ending is not None and ending.kind == "turn_failed"
                    else ("interrupted" if dead else None)
                ),
                actions=[
                    ActionRecord.model_validate(r.payload)
                    for r in mine
                    if r.kind == "action" and "read" not in r.payload
                ],
                reads=[
                    AvailabilityRead.model_validate(r.payload["read"])
                    for r in mine
                    if r.kind == "action" and "read" in r.payload
                ],
            )
        )
    return views


def with_facts(view: TurnView, index: Mapping[str, Entry]) -> TurnView:
    """The turn with the entries its reply's facts point at, read from the pinned
    snapshot's index (they are never stored in a turn). A fact the snapshot lacks was
    dropped when the reply was made, so none is missing here."""
    if view.reply is None:
        return view
    found = [index[f.key].view() for f in view.reply.facts if f.key in index]
    return view.model_copy(update={"facts_used": found})


def is_running(rows: list[EventRow], stale_seconds: float = STALE_TURN_SECONDS) -> bool:
    """The last turn has no ending and is younger than the staleness limit."""
    if not rows:
        return False
    last = rows[-1].turn
    if ending_of(rows, last) is not None:
        return False
    message = next(
        (r for r in rows if r.turn == last and r.kind == "customer_message"), None
    )
    return message is not None and message.age_seconds < stale_seconds


async def _conversation_row(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> Any:
    row = (
        await session.execute(
            text(
                "select snapshot_id, channel, created_at from public.conversations "
                "where business_id = :b and id = :c"
            ),
            {"b": business_id, "c": conversation_id},
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    return row


async def get_conversation(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> ConversationView:
    """The chat as a page reads it. `not_found` for a conversation that is nowhere, is
    another business's, or is read by a non-member: one answer for all three."""
    await require_member(session, business_id)
    row = await _conversation_row(session, business_id, conversation_id)
    snapshot: Snapshot = await get_snapshot(session, business_id, row.snapshot_id)
    rows = await read_events(session, business_id, conversation_id)
    index = entry_index(snapshot.document)
    return ConversationView(
        conversation_id=conversation_id,
        channel=row.channel,
        version=snapshot.version,
        greeting=greeting_of(snapshot.document),
        started_at=row.created_at,
        turns=[with_facts(v, index) for v in turn_views(rows)],
        running=is_running(rows),
    )


# --- the claim of a turn --------------------------------------------------------------


@dataclass(frozen=True)
class BegunTurn:
    """A turn claimed, or an old one found again. `stored` is the turn as it already
    ended (a retried send): the model is not asked again. Otherwise `turn` is the new
    turn and `finish_turn` answers it."""

    business_id: uuid.UUID
    conversation_id: uuid.UUID
    turn: int
    snapshot_id: uuid.UUID
    channel: Channel
    text: str
    contact_phone: str | None
    contact_name: str | None
    stored: TurnView | None = None


def _busy() -> AppError:
    return AppError(
        ErrorCode.TURN_IN_PROGRESS, 409, "The receptionist is still answering."
    )


async def begin_turn(
    session: AsyncSession,
    business_id: uuid.UUID,
    inbound: Inbound,
    *,
    stale_seconds: float = STALE_TURN_SECONDS,
) -> BegunTurn:
    """Claim a turn: store the customer's message, or find the one this key already is.

    Runs in the caller's session, which commits before the model is called. Any member
    may. `not_found` for a conversation that is not this business's, or whose channel is
    not `inbound.channel`. A retried key returns its stored ending (`stored`), and 409
    `turn_in_progress` while that turn runs. A new key meets 409 `turn_in_progress`
    while the last turn runs (younger than `stale_seconds`), 409 `conversation_full`
    after `MAX_TURNS` turns; an older open turn is closed as `interrupted` first."""
    await require_member(session, business_id)
    row = await _conversation_row(session, business_id, inbound.conversation_id)
    if row.channel != inbound.channel:
        raise _not_found()
    await lock_conversation(session, inbound.conversation_id)
    rows = await read_events(session, business_id, inbound.conversation_id)

    def begun(turn: int, stored: TurnView | None = None) -> BegunTurn:
        contact = inbound.contact
        return BegunTurn(
            business_id=business_id,
            conversation_id=inbound.conversation_id,
            turn=turn,
            snapshot_id=row.snapshot_id,
            channel=inbound.channel,
            text=inbound.text,
            contact_phone=None if contact is None else contact.phone,
            contact_name=None if contact is None else contact.name,
            stored=stored,
        )

    async def close_if_stale(turn: int) -> list[EventRow]:
        """The turn has no ending: busy while young, else closed as interrupted."""
        message = message_of(rows, turn)
        assert message is not None  # a turn of `rows` has its message
        if message.age_seconds < stale_seconds:
            raise _busy()
        await write_event(
            session,
            business_id,
            inbound.conversation_id,
            seq=rows[-1].seq + 1,
            turn=turn,
            kind="turn_failed",
            payload={"code": "interrupted"},
        )
        return await read_events(session, business_id, inbound.conversation_id)

    retried = next((r for r in rows if r.message_key == inbound.message_key), None)
    if retried is not None:
        if ending_of(rows, retried.turn) is None:
            rows = await close_if_stale(retried.turn)
        view = next(v for v in turn_views(rows) if v.turn == retried.turn)
        if view.state == "replied":
            # The same turn a first send returns: with the entries its facts point at.
            snapshot = await get_snapshot(session, business_id, row.snapshot_id)
            view = with_facts(view, entry_index(snapshot.document))
        return begun(retried.turn, stored=view)

    last_turn = rows[-1].turn if rows else 0
    if last_turn and ending_of(rows, last_turn) is None:
        rows = await close_if_stale(last_turn)
    if last_turn >= MAX_TURNS:
        raise AppError(
            ErrorCode.CONVERSATION_FULL, 409, "This conversation has reached its limit."
        )
    try:
        async with session.begin_nested():
            await write_event(
                session,
                business_id,
                inbound.conversation_id,
                seq=(rows[-1].seq + 1) if rows else 1,
                turn=last_turn + 1,
                kind="customer_message",
                payload={"text": inbound.text},
                message_key=inbound.message_key,
            )
    except IntegrityError:
        # The lock makes this unreachable unless another writer got past it; the keys
        # still refuse the second claim.
        raise _busy() from None
    return begun(last_turn + 1)


async def append_ending(
    scope: SessionScope, turn: BegunTurn, kind: str, payload: dict[str, Any]
) -> TurnView:
    """Store a turn's ending in its own short transaction, unless it already has one
    (a late writer after `interrupted`): then nothing is written. Returns the turn as
    stored, so a caller always reports what is true. A turn whose own customer message
    is not there writes nothing either, and is reported as `interrupted` without having
    been stored."""
    async with scope() as session:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if message_of(rows, turn.turn) is None:
            return TurnView(
                turn=turn.turn,
                customer_text=turn.text,
                state="failed",
                failure_code="interrupted",
            )
        if ending_of(rows, turn.turn) is None:
            await write_event(
                session,
                turn.business_id,
                turn.conversation_id,
                seq=rows[-1].seq + 1,
                turn=turn.turn,
                kind=kind,
                payload=payload,
            )
            rows = await read_events(session, turn.business_id, turn.conversation_id)
        return next(v for v in turn_views(rows) if v.turn == turn.turn)
