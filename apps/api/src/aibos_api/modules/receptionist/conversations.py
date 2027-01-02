"""Conversations and the claim of a turn: start, read, `begin_turn` (T105, ADR-023).

A conversation pins one snapshot for good: the live version, the one named when the
chat starts (decision 12), or, in the playground, the draft as stored then (T368,
ADR-036). EVERY READ OF A CHAT'S SNAPSHOT goes through `chat_snapshot`, which alone
says who may see a draft. Its history is `conversation_events`, append-only. A TURN IS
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
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.receptionist import texts
from aibos_api.modules.receptionist.language import HEBREW
from aibos_api.modules.receptionist.models import (
    MAX_LOGGED_TURNS,
    MAX_TURNS,
    ActionRecord,
    AvailabilityRead,
    Channel,
    ConversationStart,
    ConversationView,
    FailedBooking,
    Inbound,
    SimulationTranscript,
    StoredReply,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import Entry, entry_index
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.snapshots.service import (
    DRAFT_WRITERS,
    DraftNotReady,
    PinnedSnapshot,
    Snapshot,
    SnapshotCorrupt,
    get_live_snapshot,
    get_live_snapshot_for_job,
    get_pinned_snapshot,
    get_snapshot,
    get_snapshot_for_job,
    hold_snapshots,
    list_snapshots,
    store_draft,
)
from aibos_api.modules.tools import ATTEMPT, CHANGE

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


async def chat_snapshot(
    session: AsyncSession,
    business_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    *,
    channel: str,
    as_job: bool = False,
) -> PinnedSnapshot:
    """The snapshot a chat of `channel` pins, for whoever reads it (T368): a signed-in
    member, or with `as_job` the worker's job principal.

    A VERSION is any member's. A STORED DRAFT (no version) is given only to a
    `playground` chat whose reader may write a draft (owner, administrator), and to the
    job's `simulation` chat; anything else gets the usual `not_found`. The database
    cannot refuse a customer's chat pinned to a draft, so this is what keeps a draft
    off a customer channel."""
    if as_job:
        snapshot = await get_snapshot_for_job(session, business_id, snapshot_id)
        if snapshot.version is None and channel != "simulation":
            raise _not_found()
        return snapshot
    snapshot = await get_pinned_snapshot(session, business_id, snapshot_id)
    if snapshot.version is None:
        member = await require_role(session, business_id, READERS)
        if channel != "playground" or member.role not in DRAFT_WRITERS:
            raise _not_found()
    return snapshot


async def greeting_to_send(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> str | None:
    """The greeting of the version the chat is pinned to, as a message carries it:
    through the rule of every reply (`replies.shown_text`: no hidden character, no
    Markdown). None when nothing is left. For a session of the JOB principal."""
    row = await _conversation_row(session, business_id, conversation_id)
    snapshot = await chat_snapshot(
        session, business_id, row.snapshot_id, channel=row.channel, as_job=True
    )
    return shown_text(greeting_of(snapshot.document)) or None


def languages_of(document: SnapshotDocument) -> list[str]:
    """The languages the salon answers in, as the prompt reads them."""
    wishes = document.preferences
    return wishes.languages if wishes is not None else [HEBREW]


async def salon_languages(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> list[str] | None:
    """The languages of the version the chat is pinned to, or None when it cannot be
    read. For a session of the JOB principal: the channel's own lines (T386)."""
    try:
        row = await _conversation_row(session, business_id, conversation_id)
        snapshot = await chat_snapshot(
            session, business_id, row.snapshot_id, channel=row.channel, as_job=True
        )
    except (AppError, SnapshotCorrupt, ValidationError):
        return None
    return languages_of(snapshot.document)


async def start_conversation(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    channel: Channel,
    version: int | None = None,
    draft: bool = False,
) -> ConversationStart:
    """Start a chat on the live version, on `version`, or with `draft` on the Brain as
    it is now (T368, playground only), for good. Any member may, but `draft`.
    `not_found` for a version the business does not have (and for a non-member),
    409 `not_published` when no version is live and none was named."""
    await require_member(session, business_id)
    snapshot: PinnedSnapshot | Snapshot | None
    if draft:
        snapshot = await _draft_to_try(session, business_id, channel)
    elif version is None:
        snapshot = await get_live_snapshot(session, business_id)
        if snapshot is None:
            raise AppError(
                ErrorCode.NOT_PUBLISHED, 409, "The salon has not published a version."
            )
    else:
        await hold_snapshots(session, business_id)  # an old one may be due to go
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


async def _draft_to_try(
    session: AsyncSession, business_id: uuid.UUID, channel: Channel
) -> PinnedSnapshot:
    """The draft stored for a practice chat, in the caller's transaction: the published
    row when one already holds the same document (`store_draft`). 403 `forbidden`
    unless owner or administrator, 409 `draft_not_ready` with one detail per reason."""
    try:
        stored = await store_draft(session, business_id)
    except DraftNotReady as error:
        raise AppError(
            ErrorCode.DRAFT_NOT_READY,
            409,
            "The draft cannot be tried yet.",
            details=[
                ErrorDetail(loc=["draft"], msg="The draft is not ready.", type=code)
                for code in error.blockers
            ],
        ) from None
    return await chat_snapshot(
        session, business_id, stored.snapshot_id, channel=channel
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


def retried_turns(rows: Sequence[EventRow]) -> frozenset[int]:
    """The turns that failed and are tried again (T381: `turn_failed` with `retry`).
    Their messages are not taken: a later turn takes them."""
    return frozenset(
        r.turn
        for r in rows
        if r.kind == "turn_failed" and r.payload.get("retry") is True
    )


def without_retried(rows: Sequence[EventRow]) -> list[EventRow]:
    """The chat's rows as if the failed tries had not happened: what the model, the
    guards and the reading of a yes see. Never for writing: `seq` counts every row."""
    again = retried_turns(rows)
    return [r for r in rows if r.turn not in again]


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


# An `action` event whose payload has one of these keys is a record code keeps with the
# chat, not an action: `read` is what `check_availability` found (T301), `bookings_read`
# what the calendar said of the contact's earlier bookings (T324, `earlier.py`),
# `failed` a booking the calendar did not let through (T330), `proposal` what v2's
# `propose_booking` accepted (T344), which `confirm_booking` alone may book, `change`
# what `propose_change` accepted (T353), which only the customer's yes makes. None backs
# a claim; `bookings_read`, `proposal` and `change` are never shown to the model or a
# page.
BOOKINGS_READ = "bookings_read"
FAILED = "failed"
PROPOSAL = "proposal"


def asks_a_change(rows: Sequence[EventRow]) -> bool:
    """Does the chat's last reply hold a move or a cancellation to say yes to (T353)?"""
    answered = max((r.turn for r in rows if r.kind == "reply"), default=None)
    return any(
        r.turn == answered and r.kind == "action" and CHANGE in r.payload for r in rows
    )


def shows_a_summary(rows: Sequence[EventRow]) -> bool:
    """Does the chat's last reply end with a booking summary to say yes to (T386)?"""
    last = next((r for r in reversed(rows) if r.kind == "reply"), None)
    return last is not None and last.payload.get("card") is not None


_RECORD_KEYS = ("read", BOOKINGS_READ, FAILED, PROPOSAL, CHANGE, ATTEMPT)


def is_record(payload: Mapping[str, Any]) -> bool:
    return any(key in payload for key in _RECORD_KEYS)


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
                    if r.kind == "action" and not is_record(r.payload)
                ],
                reads=[
                    AvailabilityRead.model_validate(r.payload["read"])
                    for r in mine
                    if r.kind == "action" and "read" in r.payload
                ],
                failed=[
                    FailedBooking.model_validate(r.payload[FAILED])
                    for r in mine
                    if r.kind == "action" and FAILED in r.payload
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
                "select snapshot_id, channel, created_at, contact_id "
                "from public.conversations where business_id = :b and id = :c"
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
    snapshot = await chat_snapshot(
        session, business_id, row.snapshot_id, channel=row.channel
    )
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
    # T324: the contact the CONVERSATION's own row names (a WhatsApp chat's), read in
    # the claim's transaction; never the channel's `Inbound`. None for the playground
    # and a simulation. The core reads the contact's earlier bookings by it (ADR-037).
    contact_id: uuid.UUID | None = None


def _claim_payload(inbound: Inbound) -> dict[str, Any]:
    """What a turn's first event holds: the words, the channel's ids of the messages
    they are made of, which reply each tap answered, and the greeting its reply opens
    with (each only when there is one, so a playground turn is unchanged)."""
    payload: dict[str, Any] = {"text": inbound.text}
    if inbound.sources:
        payload["sources"] = list(inbound.sources)
    if inbound.tapped_turns:
        payload["tapped_turns"] = list(inbound.tapped_turns)
    if inbound.greeting:
        payload["greeting"] = inbound.greeting
    if inbound.reply_seen:
        payload["reply_seen"] = True
    if inbound.unread:
        payload["unread"] = True
    return payload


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
    """Claim a turn for a signed-in member: store the customer's message, or find the
    one this key already is.

    Runs in the caller's session, which commits before the model is called. Any member
    may. `not_found` for a conversation that is not this business's, or whose channel is
    not `inbound.channel`. A retried key returns its stored ending (`stored`), and 409
    `turn_in_progress` while that turn runs. A new key meets 409 `turn_in_progress`
    while the last turn runs (younger than `stale_seconds`), 409 `conversation_full`
    after `MAX_TURNS` turns; an older open turn is closed as `interrupted` first."""
    await require_member(session, business_id)
    return await _claim(session, business_id, inbound, stale_seconds, as_job=False)


async def begin_turn_as_job(
    session: AsyncSession,
    business_id: uuid.UUID,
    inbound: Inbound,
    *,
    stale_seconds: float = STALE_TURN_SECONDS,
) -> BegunTurn:
    """`begin_turn` for a session of the job principal (T315, ADR-032): a channel's
    worker has no member to check, and the session's business is the job's own, so
    Row-Level Security already shows it nothing else. Same claim, same lock, same
    refusals. Never call it with a user's session."""
    return await _claim(session, business_id, inbound, stale_seconds, as_job=True)


async def _claim(
    session: AsyncSession,
    business_id: uuid.UUID,
    inbound: Inbound,
    stale_seconds: float,
    *,
    as_job: bool,
) -> BegunTurn:
    row = await _conversation_row(session, business_id, inbound.conversation_id)
    if row.channel != inbound.channel:
        raise _not_found()
    # Before anything is stored: a draft this caller may not read takes no message.
    snapshot = await chat_snapshot(
        session, business_id, row.snapshot_id, channel=row.channel, as_job=as_job
    )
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
            contact_id=row.contact_id,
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
            view = with_facts(view, entry_index(snapshot.document))
        return begun(retried.turn, stored=view)

    last_turn = rows[-1].turn if rows else 0
    if last_turn and ending_of(rows, last_turn) is None:
        rows = await close_if_stale(last_turn)
    if _full(rows, MAX_TURNS):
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
                payload=_claim_payload(inbound),
                message_key=inbound.message_key,
            )
    except IntegrityError:
        # The lock makes this unreachable unless another writer got past it; the keys
        # still refuse the second claim.
        raise _busy() from None
    return begun(last_turn + 1)


@dataclass(frozen=True)
class TurnFailure:
    """Why a turn is about to end `turn_failed` (T381), for a channel that decides what
    follows. `retriable`: the fault may pass (the model down, slow or busy, its key
    refused, no answer in time). `doubt`: a call that writes was cut or raised, so no
    row says whether it wrote."""

    code: str
    retriable: bool
    doubt: bool = False


# What a channel adds to a failed turn's ending, inside the transaction that writes it
# and under the conversation's lock: `(session, the chat's rows, failure=TurnFailure)`.
type OnFailure = Callable[..., Awaitable[Mapping[str, Any]]]


async def append_ending(
    scope: SessionScope,
    turn: BegunTurn,
    kind: str,
    payload: dict[str, Any],
    *,
    also: Callable[[AsyncSession], Awaitable[None]] | None = None,
    more: Callable[[AsyncSession, list[EventRow]], Awaitable[Mapping[str, Any]]]
    | None = None,
) -> TurnView:
    """Store a turn's ending in its own short transaction, unless it already has one
    (a late writer after `interrupted`): then nothing is written. Returns the turn as
    stored, so a caller always reports what is true. A turn whose own customer message
    is not there writes nothing either, and is reported as `interrupted` without having
    been stored.

    `also` runs in the same transaction, right after the ending was written, and only
    then (never for a late writer): what must happen exactly when this ending was stored
    and never when it was not (T453: the turn's usage row). If it raises, the ending is
    not stored either. `more` runs in it too, just before the write, and what it returns
    joins the payload (T381: whether the turn is tried again, or a person is asked)."""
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
            if more is not None:
                payload = {**payload, **await more(session, rows)}
            await write_event(
                session,
                turn.business_id,
                turn.conversation_id,
                seq=rows[-1].seq + 1,
                turn=turn.turn,
                kind=kind,
                payload=payload,
            )
            if also is not None:
                await also(session)
            rows = await read_events(session, turn.business_id, turn.conversation_id)
        return next(v for v in turn_views(rows) if v.turn == turn.turn)


# --- a channel's contact and its chats (T315, ADR-021 decisions 5 and 6)
# ----------------- These run in a session of the JOB principal (ADR-032): a channel's
# worker has no member. Row-Level Security shows the session its own business only;
# every statement names it too.


async def start_contact_conversation(
    session: AsyncSession,
    business_id: uuid.UUID,
    contact_id: uuid.UUID,
    *,
    channel: Channel,
) -> ConversationStart | None:
    """A new chat of the contact on the version live NOW, for good (a chat pins its
    version, ADR-005). None when no version is live: the customer's message stays stored
    and she has no Brain to answer from."""
    snapshot = await get_live_snapshot_for_job(session, business_id)
    if snapshot is None:
        return None
    made = (
        await session.execute(
            text(
                "insert into public.conversations "
                "(business_id, snapshot_id, channel, contact_id) "
                "values (:b, :s, :channel, :contact) returning id"
            ),
            {
                "b": business_id,
                "s": snapshot.id,
                "channel": channel,
                "contact": contact_id,
            },
        )
    ).scalar_one()
    return ConversationStart(
        conversation_id=made,
        version=snapshot.version,
        greeting=greeting_of(snapshot.document),
        channel=channel,
    )


@dataclass(frozen=True)
class SimulationChat:
    """A simulated customer's chat, as a scenario starts it: its id, the version it pins
    (None: a stored draft) and the greeting a customer would see first."""

    conversation_id: uuid.UUID
    version: int | None
    greeting: str


async def start_simulation_chat(
    session: AsyncSession,
    business_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    *,
    conversation_id: uuid.UUID | None = None,
) -> SimulationChat:
    """A new `simulation` chat pinned to exactly `snapshot_id`, published or a stored
    draft (T306, ADR-036 decision 1), for a session of the JOB principal: a scenario
    runs in the worker, which has no member. `not_found` for a snapshot that is not this
    business's. The chat belongs to no contact and is never on the live version unless
    that is the one named.

    With a `conversation_id` the chat has that id, and asking again finds the chat that
    is there: a retried job goes on in its own chat instead of starting a second one.
    `not_found` when that id is a chat of another channel or another snapshot."""
    snapshot = await get_snapshot_for_job(session, business_id, snapshot_id)
    made = (
        await session.execute(
            text(
                "insert into public.conversations (id, business_id, snapshot_id, "
                "channel) values (coalesce(:id, gen_random_uuid()), :b, :s, "
                "'simulation') on conflict (business_id, id) do nothing returning id"
            ),
            {"id": conversation_id, "b": business_id, "s": snapshot.id},
        )
    ).scalar_one_or_none()
    if made is None:  # a chat of this id is there already: it must be ours
        assert conversation_id is not None  # a generated id never collides
        row = await _conversation_row(session, business_id, conversation_id)
        if row.channel != "simulation" or row.snapshot_id != snapshot.id:
            raise _not_found()
        made = conversation_id
    return SimulationChat(made, snapshot.version, greeting_of(snapshot.document))


async def read_simulation_chat(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> SimulationTranscript:
    """A simulated chat as a member reads it (the simulation screen), on the version or
    the stored draft it pinned. Any member; `not_found` for a chat that is nowhere, is
    another business's, is not a simulation's or is read by a non-member."""
    await require_member(session, business_id)
    row = await _conversation_row(session, business_id, conversation_id)
    if row.channel != "simulation":
        raise _not_found()
    snapshot = await get_pinned_snapshot(session, business_id, row.snapshot_id)
    rows = await read_events(session, business_id, conversation_id)
    index = entry_index(snapshot.document)
    return SimulationTranscript(
        conversation_id=conversation_id,
        version=snapshot.version,
        content_hash=snapshot.content_hash,
        greeting=greeting_of(snapshot.document),
        turns=[with_facts(v, index) for v in turn_views(rows)],
    )


def _full(rows: Sequence[EventRow], max_turns: int) -> bool:
    """A chat takes no further turn: `max_turns` real ones (a try that is repeated is
    not one, T381), or the log itself is full."""
    last = rows[-1].turn if rows else 0
    return last - len(retried_turns(rows)) >= max_turns or last >= MAX_LOGGED_TURNS


@dataclass(frozen=True)
class ContactChat:
    """The contact's newest chat on a channel: its id, its turns so far and how long ago
    anything was written in it (the database's clock). `turns` are the real ones: a
    try that is repeated (T381) is not one; `logged` are all the log holds."""

    conversation_id: uuid.UUID
    turns: int
    idle_seconds: float
    logged: int = 0


async def latest_contact_chat(
    session: AsyncSession,
    business_id: uuid.UUID,
    contact_id: uuid.UUID,
    channel: Channel,
) -> ContactChat | None:
    row = (
        await session.execute(
            text(
                "select c.id, "
                "coalesce((select max(e.turn) from public.conversation_events e "
                "where e.business_id = c.business_id and e.conversation_id = c.id), 0) "
                "as logged, "
                "(select count(*) from public.conversation_events r "
                "where r.business_id = c.business_id and r.conversation_id = c.id "
                "and r.kind = 'turn_failed' and r.payload ->> 'retry' = 'true') "
                "as tries, "
                "extract(epoch from (now() - coalesce((select max(e.created_at) "
                "from public.conversation_events e "
                "where e.business_id = c.business_id and e.conversation_id = c.id), "
                "c.created_at)))::float8 as idle "
                "from public.conversations c "
                "where c.business_id = :b and c.contact_id = :contact "
                "and c.channel = :channel order by c.created_at desc, c.id desc limit 1"
            ),
            {"b": business_id, "contact": contact_id, "channel": channel},
        )
    ).first()
    if row is None:
        return None
    return ContactChat(row.id, row.logged - row.tries, row.idle, row.logged)


async def settle_open_turn(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    stale_seconds: float = STALE_TURN_SECONDS,
) -> bool:
    """The open-turn rule (ADR-023 decision 4) for a caller that must not raise: True
    when the chat's last turn is still running (no ending, younger than `stale_seconds`:
    wait for it), False when there is none, or when it was dead and is now closed as
    `interrupted` (a crash, a restart). Under the conversation's lock."""
    await lock_conversation(session, conversation_id)
    rows = await read_events(session, business_id, conversation_id)
    if not rows:
        return False
    last_turn = rows[-1].turn
    if ending_of(rows, last_turn) is not None:
        return False
    message = message_of(rows, last_turn)
    assert message is not None
    if message.age_seconds < stale_seconds:
        return True
    await write_event(
        session,
        business_id,
        conversation_id,
        seq=rows[-1].seq + 1,
        turn=last_turn,
        kind="turn_failed",
        payload={"code": "interrupted"},
    )
    return False


async def write_closed_turn(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    inbound: Inbound,
    ending_kind: str,
    ending_payload: dict[str, Any],
    *,
    max_turns: int = MAX_TURNS,
) -> BegunTurn | None:
    """A turn that is claimed and ended in one transaction with no model call (a voice
    note, a day's spend cap: T315): the customer's message and its ending, so the
    chat's log says what happened and the channel's messages in `inbound.sources` count
    as taken. Under the conversation's lock and the open-turn rule (409
    `turn_in_progress` while a turn runs). None when the chat is full (`max_turns`: a
    paused chat's silent records go on past the usual 40, T309) or the key is already
    there (a repeat writes nothing)."""
    await lock_conversation(session, conversation_id)
    rows = await read_events(session, business_id, conversation_id)
    if any(r.message_key == inbound.message_key for r in rows):
        return None
    last_turn = rows[-1].turn if rows else 0
    if last_turn and ending_of(rows, last_turn) is None:
        # The open-turn rule (ADR-023 decision 4): a running turn is waited for, a dead
        # one is closed.
        message = message_of(rows, last_turn)
        assert message is not None
        if message.age_seconds < STALE_TURN_SECONDS:
            raise _busy()
        await write_event(
            session,
            business_id,
            conversation_id,
            seq=rows[-1].seq + 1,
            turn=last_turn,
            kind="turn_failed",
            payload={"code": "interrupted"},
        )
        rows = await read_events(session, business_id, conversation_id)
    if _full(rows, max_turns):
        return None
    row = await _conversation_row(session, business_id, conversation_id)
    seq = (rows[-1].seq + 1) if rows else 1
    await write_event(
        session,
        business_id,
        conversation_id,
        seq=seq,
        turn=last_turn + 1,
        kind="customer_message",
        payload=_claim_payload(inbound),
        message_key=inbound.message_key,
    )
    await write_event(
        session,
        business_id,
        conversation_id,
        seq=seq + 1,
        turn=last_turn + 1,
        kind=ending_kind,
        payload=ending_payload,
    )
    contact = inbound.contact
    return BegunTurn(
        business_id=business_id,
        conversation_id=conversation_id,
        turn=last_turn + 1,
        snapshot_id=row.snapshot_id,
        channel=inbound.channel,
        text=inbound.text,
        contact_phone=None if contact is None else contact.phone,
        contact_name=None if contact is None else contact.name,
        contact_id=row.contact_id,
    )
