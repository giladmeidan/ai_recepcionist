"""receptionist's HTTP edge: the chat of the playground (T105 step 3). Only `app.py`
imports this.

Three routes under `/v1/businesses/{business_id}`; every member role may use them (a
chat on the draft: owner and administrator only, T368) and a non-member gets the same
404 as for a missing id:

    POST /conversations                          start a chat (201), on the live
                                                 version, the one named or the draft,
                                                 for good
    GET  /conversations/{conversation_id}        the chat, as a page (re)loads it
    POST /conversations/{conversation_id}/messages
                                                 one turn, answered as an event stream

`channel` is `playground`, set here and never read from a body. Permissions come from
the code of `tools`, never from a body.

THE SEND. The claim (the customer's message) runs in its OWN `async with scope()` block,
which has COMMITTED before the turn's task is started (T105 review C1): every refusal,
and a claim that cannot commit, is an ordinary JSON error, nothing is stored for one and
no model is asked. All of it, the task's start included, runs in a dependency BEFORE
`UserSessionDep` opens, so the request holds one connection at a time (T383).
(`UserSessionDep` stays in the signature: it checks the token and keeps every route
under the rule that it is served through the user's session. If it then fails, the turn
still runs and is stored, and the same `message_key` returns it.) After the member is
known and before anything is stored, the turn takes a slot of `core.turns.TurnRunner`:
at most `MAX_RUNNING_PER_BUSINESS` turns per business, over every copy of the API, and
`MAX_RUNNING_TURNS` per process, else 429 `receptionist_busy` and nothing is stored
(review S1). The model is checked first (`LLMDep`: 503 `model_unavailable`, nothing
stored). The turn then runs in a task the app holds (`core.turns.TurnRunner`), up to
90 s, which the stream only listens to: a browser that leaves cancels nothing. Its
events reach the response through an `EventChannel`. A repeated `message_key` never
asks the model again: its stream is just the one closing event with the stored turn.

THE STREAM never raises and never carries exception text: whatever goes wrong inside it
ends the body quietly (the class name is logged), and the turn's own failure is the
`failed` event.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import (
    AUTH_RESPONSES,
    EVENT_STREAM,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
    event_stream_response,
)
from aibos_api.core.rate_limit import LimitStore
from aibos_api.core.settings import Settings
from aibos_api.core.turns import Slot, TurnRunner
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.limits import take_draft_start
from aibos_api.modules.identity.service import (
    UserContext,
    UserScope,
    UserScopeDep,
    UserSessionDep,
    get_current_user,
)
from aibos_api.modules.llm import SinkBinder, SpendCap
from aibos_api.modules.receptionist import events
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    append_ending,
    begin_turn,
    get_conversation,
    require_member,
    start_conversation,
)
from aibos_api.modules.receptionist.deps import LLMDep
from aibos_api.modules.receptionist.events import (
    ChannelSink,
    ChatEvent,
    DoneEvent,
    EventChannel,
    FailedEvent,
)
from aibos_api.modules.receptionist.models import (
    ConversationStart,
    ConversationView,
    CustomerText,
    Inbound,
    TurnView,
)
from aibos_api.modules.receptionist.simple import SimpleSettings, simple_settings
from aibos_api.modules.receptionist.spend import playground_cap_reached
from aibos_api.modules.receptionist.turn import finish_turn
from aibos_api.modules.tools import (
    CalendarDirectory,
    CalendarEvent,
    CalendarPort,
    booked_events,
)

_log = logging.getLogger("aibos_api.modules.receptionist")

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["receptionist"])


def playground_cap(settings: Settings) -> SpendCap:
    """The playground's cap, from the settings' two numbers (T323)."""
    return SpendCap.of(
        settings.playground_daily_cap_usd, settings.llm_spend_window_seconds
    )


_VALIDATION: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorEnvelope, "description": "The input is not valid."}
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ErrorEnvelope,
        "description": (
            "No such business, chat or version, or not the caller's: one answer."
        ),
    }
}
_NOT_PUBLISHED: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "error.code is not_published: nothing is live to chat with. Or, for a "
            "draft, draft_not_ready: one detail per reason."
        ),
    }
}
_BUSY: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "error.code is turn_in_progress (the chat is busy with another message, or "
            "this message is still being answered) or conversation_full."
        ),
    },
    429: {
        "model": ErrorEnvelope,
        "description": (
            "error.code is receptionist_busy: too many turns are running for this "
            "business or in this process. Nothing was stored; try again shortly "
            "(`Retry-After`)."
        ),
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "error.code is model_unavailable (no model is wired into this process), "
            "auth_unavailable or database_unavailable."
        ),
    },
}


class StartConversationRequest(BaseModel):
    """`version` None means the live one. `draft` asks for the Brain as it is now
    (T368: owner or administrator), and then no version may be named."""

    model_config = ConfigDict(extra="forbid")

    version: int | None = Field(default=None, ge=1, le=2_147_483_647)
    draft: bool = False

    @model_validator(mode="after")
    def _one_or_the_other(self) -> "StartConversationRequest":
        if self.draft and self.version is not None:
            raise ValueError("a draft chat names no version")
        return self


class SendMessageRequest(BaseModel):
    """`message_key` is the caller's idempotency key: the same key never asks the model
    again. The text is at most 2,000 characters, not blank, with no control character
    other than a line break."""

    model_config = ConfigDict(extra="forbid")

    message_key: uuid.UUID
    text: CustomerText


async def count_draft_start(
    business_id: uuid.UUID,
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
    scope: UserScopeDep,
    body: StartConversationRequest | None = None,
) -> StartConversationRequest:
    """The start's count (T383), a dependency that runs BEFORE `UserSessionDep` opens,
    so the request never holds two connections. The body is a parameter of THIS
    dependency, so a body that is not valid is a 422 before anything is counted (so is
    `business_id`, which is here for that). Only a start on the draft is counted, and
    one that then fails has counted."""
    wanted = body or StartConversationRequest()
    if wanted.draft:
        await take_draft_start(request, scope, user)
    return wanted


@router.post(
    "/conversations",
    status_code=201,
    responses={
        **AUTH_RESPONSES,
        **ROLE_RESPONSES,
        **RATE_LIMIT_RESPONSES,
        **_NOT_FOUND,
        **_NOT_PUBLISHED,
        **_VALIDATION,
    },
)
async def start_chat(
    business_id: uuid.UUID,
    wanted: Annotated[StartConversationRequest, Depends(count_draft_start)],
    session: UserSessionDep,
) -> ConversationStart:
    """Start a chat with the receptionist: on the live version, on `version`, or on the
    draft. Starts on the draft are limited per account (429)."""
    return await start_conversation(
        session,
        business_id,
        channel="playground",
        version=wanted.version,
        draft=wanted.draft,
    )


@router.get(
    "/conversations/{conversation_id}",
    responses={**AUTH_RESPONSES, **_NOT_FOUND, **_VALIDATION},
)
async def read_chat(
    business_id: uuid.UUID, conversation_id: uuid.UUID, session: UserSessionDep
) -> ConversationView:
    """The chat: its turns with the reply, the facts and actions of each, or the failure
    code, and whether a turn is running."""
    return await get_conversation(session, business_id, conversation_id)


async def answer_chat_message(
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    body: SendMessageRequest,
    request: Request,
    scope: UserScopeDep,
    llm: LLMDep,
) -> EventChannel:
    """The claim and the start of the turn's task, a dependency that runs before
    `UserSessionDep`; the answer is the channel the stream listens to. The body is this
    dependency's, so a body that is wrong is a 422 before anything here runs."""
    simple = simple_settings(request.app.state.settings)
    inbound = Inbound(
        conversation_id=conversation_id,
        channel="playground",
        message_key=body.message_key,
        text=body.text,
        # T344 (v2): a turn that runs refuses a new message, so the customer had
        # the last reply when they wrote this one.
        reply_seen=simple is not None,
    )
    runner: TurnRunner = request.app.state.turn_runner
    store = request.app.state.limits.store
    begun, slot = await _claim(scope, store, runner, business_id, inbound)
    channel = EventChannel()
    if begun.stored is not None:
        # A retried key: the stored ending, and the model is not asked again.
        await slot.release()
        channel.put(_closing(begun.stored))
        channel.close()
    else:
        settings = request.app.state.settings
        runner.start(
            _run(
                scope,
                llm,
                begun,
                channel,
                clock=request.app.state.clock,
                calendars=request.app.state.calendars,
                cap=playground_cap(settings),
                simple=simple,
            ),
            slot,
        )
    return channel


@router.post(
    "/conversations/{conversation_id}/messages",
    response_class=StreamingResponse,
    openapi_extra=EVENT_STREAM,
    responses={
        **event_stream_response(
            ChatEvent,
            "A stream of server-sent events: `partial` (the text so far), `action` "
            "(after its commit), then one `done` or `failed` with the stored turn.",
        ),
        **AUTH_RESPONSES,
        **_NOT_FOUND,
        **_BUSY,
        **_VALIDATION,
    },
)
async def send_chat_message(
    channel: Annotated[EventChannel, Depends(answer_chat_message)],
    _session: UserSessionDep,
) -> StreamingResponse:
    """One customer message, answered as an event stream (see `events.py`)."""
    return StreamingResponse(
        _body(channel),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def _claim(
    scope: UserScope,
    store: LimitStore,
    runner: TurnRunner,
    business_id: uuid.UUID,
    inbound: Inbound,
) -> tuple[BegunTurn, Slot]:
    """Claim the turn in a transaction of its own and COMMIT it before returning, so the
    turn's task starts only on a claim that is stored. Before anything is stored a slot
    is taken (429 `receptionist_busy` when the business or the process is at its limit);
    a member is checked first, in a transaction of its own, so a stranger's answer is
    the 404 whatever the load. The slot is given back if anything fails. A database that
    cannot be used is the same 503 every user route gives; anything else is raised as it
    is."""
    slot: Slot | None = None
    try:
        async with scope() as check:
            await require_member(check, business_id)
        slot = await runner.reserve(store, scope, business_id)
        async with scope() as claim:
            await require_member(claim, business_id)
            begun = await begin_turn(claim, business_id, inbound)
        return begun, slot
    except BaseException as error:
        if slot is not None:
            await slot.release()
        if isinstance(error, AppError) or not isinstance(error, Exception):
            raise
        if is_database_unavailable(error):
            _log.warning(
                "database unavailable",
                extra={"fields": {"error": type(error).__name__}},
            )
            raise AppError(
                ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
            ) from None
        raise


def _closing(view: TurnView) -> DoneEvent | FailedEvent:
    return DoneEvent(turn=view) if view.state == "replied" else FailedEvent(turn=view)


async def _run(
    scope: Any,
    llm: SinkBinder,
    begun: BegunTurn,
    channel: EventChannel,
    *,
    clock: Callable[[], datetime],
    calendars: CalendarDirectory,
    cap: SpendCap,
    simple: SimpleSettings | None,
) -> None:
    """The turn, in its own task. Whatever happens, the channel gets one closing event
    and is closed.

    THE BUSINESS'S CAP (T323, ADR-039): before anything is asked, the turn is refused
    `budget_exhausted` when this business's playground turns have spent `cap` in its
    window; nothing is asked, the customer message stays."""
    closing: DoneEvent | FailedEvent
    try:
        async with scope() as session:
            over = await playground_cap_reached(session, begun.business_id, cap)
        if over:
            view = await append_ending(
                scope, begun, "turn_failed", {"code": "budget_exhausted"}
            )
        else:
            calendar = await _calendar_of(scope, calendars, begun.business_id)
            view = await finish_turn(
                scope,
                llm,
                begun,
                sink=ChannelSink(channel),
                clock=clock,
                calendar=calendar,
                simple=simple,
            )
        closing = _closing(view)
    except asyncio.CancelledError:
        # Shutdown: `finish_turn` stored `interrupted` before it re-raised.
        channel.put(_failed(begun, "interrupted"))
        channel.close()
        raise
    except Exception as error:  # noqa: BLE001 - nothing here may reach the stream
        # The ending could not even be stored (the database went away): the turn stays
        # open and the next claim closes it. The class only; never the text.
        _log.warning(
            "turn task failed",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(begun.business_id),
                    "conversation_id": str(begun.conversation_id),
                }
            },
        )
        closing = _failed(begun, "internal_error")
    channel.put(closing)
    channel.close()


# Who may book into a REAL calendar from the playground (ADR-030 S3, T303 criterion
# 11): an operator or a viewer chatting there gets no calendar and she takes a message.
# The demo calendar keeps T301's rule (any member).
PLAYGROUND_WRITERS = frozenset({Role.OWNER, Role.ADMINISTRATOR})
# Our own diary is the desk's: an operator books there too, a viewer does not (T352).
PLAYGROUND_DIARY_WRITERS = PLAYGROUND_WRITERS | {Role.OPERATOR}


async def _calendar_of(
    scope: Any, calendars: CalendarDirectory, business_id: uuid.UUID
) -> CalendarPort | None:
    """This business's calendar for this turn: our own diary when it books in it (for
    the desk's roles, T352); else its Google connection when it is connected (only for
    an owner or an administrator), else the demo calendar seeded from its booking rows
    (review R3), else none. A database that cannot be read, or a
    lookup that fails, leaves no calendar for this turn: booking is off and she takes a
    message, rather than offering a time that may already be booked."""

    async def load() -> list[CalendarEvent]:
        async with scope() as session:
            return await booked_events(session, business_id)

    try:
        async with scope() as session:
            member = await require_role(session, business_id, frozenset(Role))
        return await calendars.prepare(
            business_id,
            load,
            scope=scope,
            writer=member.role in PLAYGROUND_WRITERS,
            diary_writer=member.role in PLAYGROUND_DIARY_WRITERS,
        )
    except Exception as error:  # noqa: BLE001 - a turn goes on without a calendar
        _log.warning(
            "calendar could not be prepared",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(business_id),
                }
            },
        )
        return None


def _failed(begun: BegunTurn, code: Any) -> FailedEvent:
    return FailedEvent(
        turn=TurnView(
            turn=begun.turn,
            customer_text=begun.text,
            state="failed",
            failure_code=code,
        )
    )


async def _body(channel: EventChannel) -> AsyncIterator[bytes]:
    """The response body. It never raises (an exception in a generator is logged with
    its text by the server), and it lets the channel know when nobody listens any
    more."""
    try:
        async for chunk in channel.read(events.PING_SECONDS):
            yield chunk
    except Exception as error:  # noqa: BLE001 - the stream ends quietly
        _log.warning(
            "event stream failed", extra={"fields": {"error": type(error).__name__}}
        )
    finally:
        channel.abandon()
