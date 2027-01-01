"""The interview's turns: the claim, the ending, and the chat as a page reads it (T203
decision 8, the machinery of ADR-023 without importing `receptionist`).

`onboarding_messages` is append-only. A TURN IS RUNNING while its `owner_message` has
no ending (a `reply` or a `turn_failed`) after it. EVERY WRITE TAKES THE BUSINESS'S
INTERVIEW LOCK (`pg_advisory_xact_lock`), then reads the rows and writes: two sends at
once take turns, and the second is refused `turn_in_progress`; a late writer (a turn
closed as `interrupted` meanwhile) finds the ending and writes nothing. The table's
unique keys (one message and one ending per turn, one `message_key` per business) are
the backstop.

`begin_turn` runs in the caller's session and commits with it, before any model call;
`append_ending` uses a short scope of its own. Nothing here holds a connection while a
model works.

WHAT WAS RECORDED is read from rows (decision 3): each `change_id` from `proposals`
(the entry as the change left it, the owner's words, whether it was undone), each none
from `brain_nones` (gone: undone). The model's words never say it.
"""

import datetime
import json
import unicodedata
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import StateMoveEvent, read_state_moves
from aibos_api.modules.brain.models import ReviewKind
from aibos_api.modules.brain.nones import read_nones
from aibos_api.modules.brain.service import READERS, WRITERS
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.context import (
    OWNER_CLIP,
    RECENT_CHARS,
    RECENT_EXCHANGES,
    REPLY_CLIP,
    Exchange,
    RecordedRow,
    aliases,
    clip,
    fit,
)
from aibos_api.modules.onboarding.later import says_later
from aibos_api.modules.onboarding.left_out import LeftOut
from aibos_api.modules.onboarding.prompts import PanelOut
from aibos_api.modules.onboarding.question import (
    LastReply,
    OpenQuestion,
    read_open_question,
)
from aibos_api.modules.onboarding.sessions import start_session
from aibos_api.modules.proposals.owner import read_changes
from aibos_api.modules.proposals.reads import read_befores

# An open turn older than this is a dead one (a crash, a restart): the next claim
# closes it as `interrupted`, and a page reads it as failed.
STALE_TURN_SECONDS = 120.0
MAX_TEXT_CHARS = 2000
MAX_TURNS = 10000  # the table's bound

type SessionScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]
State = Literal["running", "replied", "failed"]
_ENDINGS = ("reply", "turn_failed")


def clean_owner_text(value: str) -> str:
    """The owner's message as it is stored: line endings `\\n`, trimmed. Refused (422 at
    the edge): blank, over 2,000 characters, a control character other than a line
    break or a tab, or a lone surrogate."""
    text_ = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text_:
        raise ValueError("the message is blank")
    if len(text_) > MAX_TEXT_CHARS:
        raise ValueError(f"the message is longer than {MAX_TEXT_CHARS} characters")
    if any(c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cs") for c in text_):
        raise ValueError("the message holds a control character")
    return text_


OwnerText = Annotated[str, AfterValidator(clean_owner_text)]


class _View(BaseModel):
    model_config = ConfigDict(frozen=True)


class RecordedChange(_View):
    """One Brain row an owner's change of this turn wrote: the entry as the change left
    it (`after`), the owner's words, and whether the change was undone since."""

    change_id: uuid.UUID
    kind: ReviewKind
    entry_id: uuid.UUID | None
    after: dict[str, Any] | None
    quote: str | None
    undone: bool


class RecordedNone(_View):
    """A none this turn wrote. `undone`: it is gone (its kind and field with it)."""

    id: uuid.UUID
    kind: ReviewKind | None
    field: str | None
    entry_id: uuid.UUID | None
    quote: str | None
    undone: bool


class InterviewTurn(_View):
    """One turn as stored. `reply` and `asked` when it replied; `failure_code` when it
    failed. A reply with `fallback` (a code) has no text: the model's question was
    refused or did not come, and the screen shows the catalog's own hint for `asked`
    (none: nothing is left to ask in this step). What it recorded is in `changes` and
    `nones` (read from their rows), and `suggestions` (waiting in "מוח עסקי") and
    `refused` are counts. `suggestions_later`: something waits, and the message says a
    later start (T370). `left_out`: which details were not recorded, and why (T370);
    empty with a `refused` above 0 for a turn from before it was kept. `at` is when
    the turn ended (a running turn: when it began), so a screen can put what else
    happened meanwhile, a document read, in order with it (T207); None for a turn made
    up in memory after a failure. `panel`: the answer panel the reply's question
    carries, as code accepted it (T225); None when it asked for none, or it was
    dropped (the drop's code stays on the row, never on a screen)."""

    turn: int
    owner_text: str
    state: State
    reply: str | None = None
    asked: str | None = None
    failure_code: str | None = None
    fallback: str | None = None
    changes: list[RecordedChange] = []
    nones: list[RecordedNone] = []
    suggestions: int = 0
    suggestions_later: bool = False
    refused: int = 0
    left_out: list[LeftOut] = []
    at: datetime.datetime | None = None
    panel: PanelOut | None = None


class ChapterMoveView(_View):
    """One move of the setup's chapter, as the chat groups its turns (T224): when it
    was made and the chapter it went to. `chapter` is null for a move written before
    chapters existed that went into `discovery` (it does not say which chapter); one
    into `sources`, `review` or `ready` names that chapter."""

    at: datetime.datetime
    chapter: Chapter | None


class InterviewView(_View):
    """`open_question`: what the owner is asked now, the one the next answer is read
    against (`question.py`); null when the chapter has nothing left to ask. `moves`:
    the chapter moves, oldest first, from the audit events (codes only)."""

    turns: list[InterviewTurn]
    running: bool
    open_question: OpenQuestion | None
    moves: list[ChapterMoveView]


@dataclass(frozen=True)
class Row:
    seq: int
    turn: int
    kind: str
    message_key: uuid.UUID | None
    body: str | None
    asked: str | None
    change_ids: list[uuid.UUID]
    none_ids: list[uuid.UUID]
    suggestion_ids: list[uuid.UUID]
    refused: int
    failure_code: str | None
    fallback: str | None
    panel: dict[str, Any] | None
    panel_dropped: str | None
    left_out: list[dict[str, Any]] | None
    age_seconds: float
    created_at: datetime.datetime


async def lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """The business's interview lock, held until the transaction ends. Its two-int key
    cannot clash with a conversation's or a publish's."""
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('onboarding.messages'), "
            "hashtext(:b))"
        ),
        {"b": str(business_id)},
    )


async def read_rows(session: AsyncSession, business_id: uuid.UUID) -> list[Row]:
    result = await session.execute(
        text(
            "select seq, turn, kind, message_key, body, asked, change_ids, none_ids, "
            "suggestion_ids, refused, failure_code, fallback, panel, panel_dropped, "
            "left_out, extract(epoch from (now() - created_at))::float8 as age, "
            "created_at "
            "from public.onboarding_messages where business_id = :b order by seq"
        ),
        {"b": business_id},
    )
    return [
        Row(
            r.seq,
            r.turn,
            r.kind,
            r.message_key,
            r.body,
            r.asked,
            list(r.change_ids),
            list(r.none_ids),
            list(r.suggestion_ids),
            r.refused,
            r.failure_code,
            r.fallback,
            r.panel,
            r.panel_dropped,
            r.left_out,
            r.age,
            r.created_at,
        )
        for r in result
    ]


async def read_recent(
    session: AsyncSession,
    business_id: uuid.UUID,
    before_turn: int,
    *,
    exchanges: int = RECENT_EXCHANGES,
    chars: int = RECENT_CHARS,
) -> list[Exchange]:
    """The turns before `before_turn` (the one being claimed) for the v2 agent's window
    (T233, design 4.1): at most `exchanges` of them, newest kept, in order, oldest
    first. The owner's text is clipped to `OWNER_CLIP` characters and a reply to
    `REPLY_CLIP`, each clip marked; the texts together are at most `chars` characters
    and older exchanges are dropped whole (`context.fit`). A turn that failed or never
    ended is `processed=False`. Reads only this business's rows: the query names
    `business_id`, because a user in two businesses passes the policy for both.
    A stranger gets nothing."""
    result = await session.execute(
        text(
            "select turn, kind, body, asked, failure_code, fallback, refused "
            "from public.onboarding_messages "
            "where business_id = :b and turn in ("
            "select distinct turn from public.onboarding_messages "
            "where business_id = :b and turn < :before order by turn desc limit :k) "
            "order by seq"
        ),
        {"b": business_id, "before": before_turn, "k": exchanges},
    )
    rows = result.all()
    found: list[Exchange] = []
    for number in sorted({r.turn for r in rows}):
        mine = [r for r in rows if r.turn == number]
        message = next((r for r in mine if r.kind == "owner_message"), None)
        ending = next((r for r in mine if r.kind in _ENDINGS), None)
        if message is None:
            continue
        replied = ending is not None and ending.kind == "reply"
        found.append(
            Exchange(
                turn=number,
                owner=clip(message.body or "", OWNER_CLIP),
                processed=replied,
                reply=(
                    clip(ending.body, REPLY_CLIP)
                    if replied and ending is not None and ending.body
                    else None
                ),
                asked=ending.asked if replied and ending is not None else None,
                fallback=ending.fallback if replied and ending is not None else None,
                failure_code=(
                    ending.failure_code if ending is not None and not replied else None
                ),
                refused=ending.refused if replied and ending is not None else 0,
            )
        )
    return fit(found, chars)


def message_of(rows: Sequence[Row], turn: int) -> Row | None:
    return next((r for r in rows if r.turn == turn and r.kind == "owner_message"), None)


def ending_of(rows: Sequence[Row], turn: int) -> Row | None:
    return next((r for r in rows if r.turn == turn and r.kind in _ENDINGS), None)


def is_open(rows: Sequence[Row], turn: int) -> bool:
    """Its own message is there and it has no ending: the only state in which anything
    may be written for it."""
    return message_of(rows, turn) is not None and ending_of(rows, turn) is None


def last_reply(rows: Sequence[Row]) -> LastReply | None:
    """The newest reply: what it asked, its text and when."""
    replies = [r for r in rows if r.kind == "reply"]
    if not replies:
        return None
    last = replies[-1]
    return LastReply(
        last.asked,
        last.body,
        last.created_at,
        None if last.panel is None else PanelOut.model_validate(last.panel),
    )


def _turn(
    rows: Sequence[Row], number: int, stale_seconds: float = STALE_TURN_SECONDS
) -> tuple[InterviewTurn, Row | None]:
    message = message_of(rows, number)
    ending = ending_of(rows, number)
    dead = (
        ending is None and message is not None and message.age_seconds >= stale_seconds
    )
    state: State
    if ending is None:
        state = "failed" if dead else "running"
    else:
        state = "replied" if ending.kind == "reply" else "failed"
    view = InterviewTurn(
        turn=number,
        owner_text="" if message is None or message.body is None else message.body,
        state=state,
        reply=ending.body if ending is not None and ending.kind == "reply" else None,
        asked=ending.asked if ending is not None else None,
        failure_code=(
            ending.failure_code
            if ending is not None
            else ("interrupted" if dead else None)
        ),
        fallback=ending.fallback if ending is not None else None,
        panel=(
            PanelOut.model_validate(ending.panel)
            if ending is not None and ending.panel is not None
            else None
        ),
        suggestions=len(ending.suggestion_ids) if ending is not None else 0,
        suggestions_later=(
            ending is not None
            and bool(ending.suggestion_ids)
            and message is not None
            and says_later(message.body or "")
        ),
        refused=ending.refused if ending is not None else 0,
        left_out=[
            LeftOut.model_validate(one)
            for one in (ending.left_out if ending is not None else None) or ()
        ],
        at=(
            ending.created_at
            if ending is not None
            else (None if message is None else message.created_at)
        ),
    )
    return view, ending


async def _with_records(
    session: AsyncSession,
    business_id: uuid.UUID,
    turns: Sequence[tuple[InterviewTurn, Row | None]],
) -> list[InterviewTurn]:
    """The turns with what they recorded, read from the rows."""
    change_ids = [i for _, e in turns if e is not None for i in e.change_ids]
    changes = await read_changes(session, business_id, change_ids)
    present = {n.id: n for n in await read_nones(session, business_id)}
    out: list[InterviewTurn] = []
    for view, ending in turns:
        if ending is None:
            out.append(view)
            continue
        mine = set(ending.change_ids)
        recorded = [
            RecordedChange(
                change_id=c.change_id,
                kind=ReviewKind(c.kind.value),
                entry_id=c.entry_id,
                after=c.after,
                quote=c.quote,
                undone=c.undone,
            )
            for c in changes
            if c.change_id in mine
        ]
        nones = []
        for none_id in ending.none_ids:
            found = present.get(none_id)
            nones.append(
                RecordedNone(
                    id=none_id,
                    kind=None if found is None else ReviewKind(found.kind.value),
                    field=None if found is None else found.field,
                    entry_id=None if found is None else found.entry_id,
                    quote=None if found is None else found.quote,
                    undone=found is None,
                )
            )
        out.append(view.model_copy(update={"changes": recorded, "nones": nones}))
    return out


async def read_recorded(
    session: AsyncSession,
    business_id: uuid.UUID,
    change_ids: Sequence[uuid.UUID],
    none_ids: Sequence[uuid.UUID],
) -> list[RecordedRow]:
    """The rows a turn wrote, for the reply stage (T233, design 4.2): each change as the
    entry it left with its `before`, then each none still standing, aliased `r1`, `r2`
    ... in that order, all class `said`. Read from the database in the caller's own
    session, never from what the model said it recorded. An undone change or none is
    not a row. Any member."""
    changes = await read_changes(session, business_id, change_ids)
    befores = await read_befores(session, business_id, change_ids)
    present = {n.id: n for n in await read_nones(session, business_id)}
    gone = [c for c in changes if not c.undone]
    nones = [present[i] for i in none_ids if i in present]
    names = aliases(len(gone) + len(nones))
    rows = [
        RecordedRow(
            names[i],
            "said",
            c.kind.value,
            after=c.after,
            before=befores.get((c.change_id, c.entry_id)),
        )
        for i, c in enumerate(gone)
    ]
    rows += [
        RecordedRow(
            names[len(gone) + i], "said", n.kind.value, none=True, field=n.field
        )
        for i, n in enumerate(nones)
    ]
    return rows


_LEGACY_CHAPTER = {
    "sources": Chapter.SOURCES,
    "review": Chapter.REVIEW,
    "ready": Chapter.READY,
}


def _move_view(event: StateMoveEvent) -> ChapterMoveView:
    """The chapter a move went to: the one it names; else (an event of before chapters)
    the one its state is, `discovery` being none in particular."""
    chapter: Chapter | None = None
    if event.chapter is not None and event.chapter in Chapter:
        chapter = Chapter(event.chapter)
    elif event.to_state is not None:
        chapter = _LEGACY_CHAPTER.get(event.to_state)
    return ChapterMoveView(at=event.at, chapter=chapter)


def _is_running(rows: Sequence[Row], stale_seconds: float = STALE_TURN_SECONDS) -> bool:
    if not rows:
        return False
    last = rows[-1].turn
    message = message_of(rows, last)
    return (
        ending_of(rows, last) is None
        and message is not None
        and message.age_seconds < stale_seconds
    )


async def read_interview(
    session: AsyncSession, business_id: uuid.UUID, *, v2: bool = False
) -> InterviewView:
    """The whole interview, as a page (re)loads it. Any member; a stranger gets
    `not_found`. `v2`: the setup agent's v2 flag (T237), for the open question."""
    await require_role(session, business_id, READERS)
    rows = await read_rows(session, business_id)
    numbers = sorted({r.turn for r in rows})
    turns = await _with_records(session, business_id, [_turn(rows, n) for n in numbers])
    return InterviewView(
        turns=turns,
        running=_is_running(rows),
        open_question=await read_open_question(
            session, business_id, last_reply(rows), v2=v2
        ),
        moves=[_move_view(m) for m in await read_state_moves(session, business_id)],
    )


async def read_turn(
    session: AsyncSession, business_id: uuid.UUID, number: int
) -> InterviewTurn:
    rows = await read_rows(session, business_id)
    (view,) = await _with_records(session, business_id, [_turn(rows, number)])
    return view


# --- the claim ------------------------------------------------------------------------


@dataclass(frozen=True)
class BegunTurn:
    """A turn claimed, or an old one found again (`stored`: the model is not asked)."""

    business_id: uuid.UUID
    turn: int
    text: str
    stored: InterviewTurn | None = None


def _busy() -> AppError:
    return AppError(
        ErrorCode.TURN_IN_PROGRESS, 409, "The setup agent is still answering."
    )


async def _write(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    seq: int,
    turn: int,
    kind: str,
    message_key: uuid.UUID | None = None,
    body: str | None = None,
    asked: str | None = None,
    change_ids: Sequence[uuid.UUID] = (),
    none_ids: Sequence[uuid.UUID] = (),
    suggestion_ids: Sequence[uuid.UUID] = (),
    refused: int = 0,
    failure_code: str | None = None,
    fallback: str | None = None,
    panel: PanelOut | None = None,
    panel_dropped: str | None = None,
    left_out: Sequence[LeftOut] = (),
) -> None:
    await session.execute(
        text(
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            "message_key, body, asked, change_ids, none_ids, suggestion_ids, refused, "
            "failure_code, fallback, panel, panel_dropped, left_out) "
            "values (:b, :seq, :turn, "
            ":kind, :key, :body, :asked, :change_ids, :none_ids, :suggestion_ids, "
            ":refused, :failure_code, :fallback, cast(:panel as jsonb), "
            ":panel_dropped, cast(:left_out as jsonb))"
        ),
        {
            "b": business_id,
            "seq": seq,
            "turn": turn,
            "kind": kind,
            "key": message_key,
            "body": body,
            "asked": asked,
            "change_ids": list(change_ids),
            "none_ids": list(none_ids),
            "suggestion_ids": list(suggestion_ids),
            "refused": refused,
            "failure_code": failure_code,
            "fallback": fallback,
            "panel": None if panel is None else json.dumps(panel.model_dump()),
            "panel_dropped": panel_dropped,
            "left_out": (
                json.dumps([one.model_dump(mode="json") for one in left_out])
                if left_out
                else None
            ),
        },
    )


async def begin_turn(
    session: AsyncSession,
    business_id: uuid.UUID,
    message_key: uuid.UUID,
    owner_text: str,
    *,
    stale_seconds: float = STALE_TURN_SECONDS,
) -> BegunTurn:
    """Claim a turn: store the owner's message, or find the one this key already is.

    Runs in the caller's session, which commits before the model is called. Owner and
    administrator (the setup starts if it had not). A retried key returns its turn as
    stored (`stored`), and 409 `turn_in_progress` while it runs. A new key meets 409
    `turn_in_progress` while the last turn runs (younger than `stale_seconds`); an older
    open turn is closed as `interrupted` first."""
    await require_role(session, business_id, WRITERS)
    await start_session(session, business_id)
    await lock(session, business_id)
    rows = await read_rows(session, business_id)

    async def close_if_stale(turn: int) -> list[Row]:
        message = message_of(rows, turn)
        assert message is not None
        if message.age_seconds < stale_seconds:
            raise _busy()
        await _write(
            session,
            business_id,
            seq=rows[-1].seq + 1,
            turn=turn,
            kind="turn_failed",
            failure_code="interrupted",
        )
        return await read_rows(session, business_id)

    retried = next((r for r in rows if r.message_key == message_key), None)
    if retried is not None:
        if ending_of(rows, retried.turn) is None:
            rows = await close_if_stale(retried.turn)
        stored = await _with_records(
            session, business_id, [_turn(rows, retried.turn, stale_seconds)]
        )
        return BegunTurn(business_id, retried.turn, owner_text, stored=stored[0])
    last = rows[-1].turn if rows else 0
    if last and ending_of(rows, last) is None:
        rows = await close_if_stale(last)
    if last >= MAX_TURNS:
        raise AppError(
            ErrorCode.CONVERSATION_FULL, 409, "The interview has reached its limit."
        )
    try:
        async with session.begin_nested():
            await _write(
                session,
                business_id,
                seq=(rows[-1].seq + 1) if rows else 1,
                turn=last + 1,
                kind="owner_message",
                message_key=message_key,
                body=owner_text,
            )
    except IntegrityError:
        raise _busy() from None  # past the lock only if another writer got by it
    return BegunTurn(business_id, last + 1, owner_text)


@dataclass(frozen=True)
class Ending:
    """What a turn's ending holds: a reply (`body`, or a `fallback` code and no text)
    or a failure (`failure_code`), and what the turn recorded either way."""

    body: str | None = None
    asked: str | None = None
    failure_code: str | None = None
    fallback: str | None = None
    change_ids: tuple[uuid.UUID, ...] = ()
    none_ids: tuple[uuid.UUID, ...] = ()
    suggestion_ids: tuple[uuid.UUID, ...] = ()
    refused: int = 0
    panel: PanelOut | None = None
    panel_dropped: str | None = None
    left_out: tuple[LeftOut, ...] = ()


async def append_ending(
    scope: SessionScope, begun: BegunTurn, ending: Ending
) -> InterviewTurn:
    """Store a turn's ending in its own short transaction, unless it already has one
    (a late writer after `interrupted`): then nothing is written. Returns the turn as
    stored. A turn whose own message is not there (a member removed after the claim)
    writes nothing and is reported `interrupted`."""
    async with scope() as session:
        await lock(session, begun.business_id)
        rows = await read_rows(session, begun.business_id)
        if message_of(rows, begun.turn) is None:
            return InterviewTurn(
                turn=begun.turn,
                owner_text=begun.text,
                state="failed",
                failure_code="interrupted",
            )
        if ending_of(rows, begun.turn) is None:
            await _write(
                session,
                begun.business_id,
                seq=rows[-1].seq + 1,
                turn=begun.turn,
                kind="reply" if ending.failure_code is None else "turn_failed",
                body=ending.body,
                asked=ending.asked,
                change_ids=ending.change_ids,
                none_ids=ending.none_ids,
                suggestion_ids=ending.suggestion_ids,
                refused=min(ending.refused, 100),
                failure_code=ending.failure_code,
                fallback=ending.fallback,
                panel=ending.panel,
                panel_dropped=ending.panel_dropped,
                left_out=ending.left_out,
            )
        return await read_turn(session, begun.business_id, begun.turn)
