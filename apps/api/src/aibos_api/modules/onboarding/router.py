"""onboarding's HTTP edge (T203). Only `app.py` imports this. Thin: the rules, refusals
and audit events are in `sessions` and `status`.

Owner and administrator start the setup and move it; operator and viewer read; a
stranger gets 404 and a caller who is signed out 401 (decision 9).

THE SEND (`POST .../onboarding/messages`) is the receptionist's (ADR-023, T105): the
claim runs in its OWN transaction, committed before the turn's task starts, so every
refusal is an ordinary JSON error and nothing is stored for one. The role is checked
first, then a slot of the app's `core.turns.TurnRunner` is taken (429, nothing stored),
then the message is stored. All of it runs in a dependency before `UserSessionDep`
opens, so the request holds one connection at a time (T383). The turn runs in a task the
app holds, up to 90 s; the stream only listens to it, so a browser that leaves cancels
nothing. A repeated `message_key` never asks the model again: its stream is the one
closing event. The stream never raises and never carries exception text."""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import (
    BUSINESS_RESPONSES,
    EVENT_STREAM,
    ROLE_RESPONSES,
    event_stream_response,
)
from aibos_api.core.rate_limit import LimitStore
from aibos_api.core.settings import Settings
from aibos_api.core.streams import PING_SECONDS, EventChannel
from aibos_api.core.turns import Slot, TurnRunner
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.service import WRITERS
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.identity.service import UserScope, UserScopeDep, UserSessionDep
from aibos_api.modules.llm import SinkBinder, SpendCap
from aibos_api.modules.onboarding import (
    agent,
    interview,
    messages,
    preferences,
    sessions,
    status,
)
from aibos_api.modules.onboarding.events import (
    InterviewDone,
    InterviewEvent,
    InterviewFailed,
    InterviewPartial,
    InterviewRecorded,
    closing,
    failed,
)
from aibos_api.modules.onboarding.messages import BegunTurn, InterviewView, OwnerText
from aibos_api.modules.onboarding.preferences import (
    PreferencesAsk,
    PreferencesDefaults,
    PreferencesSuggestion,
    Prepared,
)
from aibos_api.modules.onboarding.sessions import (
    ChapterMove,
    OnboardingSession,
    Skip,
    SourcesAnswer,
)
from aibos_api.modules.onboarding.status import (
    OnboardingStatus,
    read_coverage,
)

_log = logging.getLogger("aibos_api.modules.onboarding")

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["onboarding"])

_WRITE: dict[int | str, dict[str, Any]] = {**BUSINESS_RESPONSES, **ROLE_RESPONSES}


@router.get("/onboarding/session", responses=BUSINESS_RESPONSES)
async def get_onboarding_session(
    business_id: UUID, session: UserSessionDep
) -> OnboardingSession:
    """The setup's session: its state and chapter (`created` before it starts),
    whether the owner has a website or business documents, what they put off and what
    they passed."""
    return await sessions.get_session(session, business_id)


@router.post("/onboarding/session", responses=_WRITE)
async def start_onboarding(
    business_id: UUID, session: UserSessionDep
) -> OnboardingSession:
    """Start the setup in `sources`, or return the session that is already there.
    Safe to repeat."""
    return await sessions.start_session(session, business_id)


@router.post(
    "/onboarding/session/state",
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "state_move_refused, and nothing was written; the detail's type says "
                "why: not_started, stale (the chapter is not from_chapter any more) or "
                "not_allowed (a jump: the states must be one step apart or a step "
                "back, or both chapters asking)."
            ),
        },
    },
)
async def move_onboarding_state(
    business_id: UUID, data: ChapterMove, session: UserSessionDep
) -> OnboardingSession:
    """Move the setup from the chapter the caller saw to another. A `requirement`
    (asked by the chapter moved to) opens first there and leaves `skipped` and
    `passed`; `passing` (optional requirements of the chapter moved from) are passed in
    the same transaction, on a move forward only, and only those the chapter still asks.
    A requirement outside its chapter, a critical or a settings one in `passing`, or
    `passing` on a move that does not go forward: 422, nothing written."""

    async def still_asked(_: OnboardingSession) -> frozenset[str]:
        # Still missing (and not hidden): one put off with "לא עכשיו" is, one answered
        # meanwhile is not.
        found = await read_coverage(session, business_id)
        return frozenset(found.candidates)

    return await sessions.move_chapter(session, business_id, data, still_asked)


@router.post(
    "/onboarding/session/sources",
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "state_move_refused, and nothing was written; the detail's type says "
                "why: not_started, or stale (the setup is not in `sources`)."
            ),
        },
    },
)
async def choose_onboarding_sources(
    business_id: UUID, data: SourcesAnswer, session: UserSessionDep
) -> OnboardingSession:
    """The sources step's answer: whether the owner gave a website or files. Keeps it
    and moves the setup to `discovery` in one step, only from `sources`. The one place
    that writes `has_sources`. Owner and administrator."""
    return await sessions.choose_sources(session, business_id, data)


@router.post("/onboarding/session/skip", responses=_WRITE)
async def skip_requirement(
    business_id: UUID, data: Skip, session: UserSessionDep
) -> OnboardingSession:
    """Put one requirement off ("לא עכשיו"): it stays missing and is asked last. Starts
    the setup if it had not started. Safe to repeat."""
    return await sessions.skip(session, business_id, data)


@router.get("/onboarding-status", responses=BUSINESS_RESPONSES)
async def get_onboarding_status(
    business_id: UUID, session: UserSessionDep
) -> OnboardingStatus:
    """How ready the Brain is: the percent, per group, and what is still missing (the
    critical ones apart, for the publish warning)."""
    return await status.read_status(session, business_id)


# --- the interview's turns (step 3) ---------------------------------------------------


class InterviewMessage(BaseModel):
    """`message_key` is the caller's idempotency key: the same key never asks the model
    again. The text is 1 to 2,000 characters, not blank, with no control character
    other than a line break or a tab."""

    model_config = ConfigDict(extra="forbid")

    message_key: UUID
    text: OwnerText
    # T235 (rule C, v2 only): the number of the newest turn the owner's screen showed
    # when they answered. A bare "yes" may approve an offer only if it was made in that
    # turn; the v1 path and every other message ignore it.
    after_turn: Annotated[StrictInt, Field(ge=0, le=1_000_000)] | None = None


def setup_cap(settings: Settings) -> SpendCap:
    """The setup turn's cap, from the settings' two numbers (T323)."""
    return SpendCap.of(settings.setup_daily_cap_usd, settings.llm_spend_window_seconds)


def preferences_cap(settings: Settings) -> SpendCap:
    """The preferences suggestion's cap, from the settings' two numbers (T323)."""
    return SpendCap.of(
        settings.preferences_daily_cap_usd, settings.llm_spend_window_seconds
    )


async def get_llm(request: Request) -> SinkBinder:
    """The process's model; 503 `model_unavailable` before anything is stored when
    none is wired (an app given settings, or a process without a key)."""
    llm: SinkBinder | None = getattr(request.app.state, "llm", None)
    if llm is None:
        raise AppError(
            ErrorCode.MODEL_UNAVAILABLE,
            503,
            "The setup agent's model is not available.",
        )
    return llm


LLMDep = Annotated[SinkBinder, Depends(get_llm)]

_SEND: dict[int | str, dict[str, Any]] = {
    **_WRITE,
    409: {
        "model": ErrorEnvelope,
        "description": (
            "turn_in_progress: the setup agent is still answering the last message "
            "(or this one), or conversation_full."
        ),
    },
    429: {
        "model": ErrorEnvelope,
        "description": (
            "receptionist_busy: too many turns (the receptionist's and the setup "
            "agent's) are running for this business or in this process. Nothing was "
            "stored; try again shortly (`Retry-After`)."
        ),
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "model_unavailable (no model is wired into this process), auth_unavailable "
            "or database_unavailable."
        ),
    },
}


@router.get("/onboarding/messages", responses=BUSINESS_RESPONSES)
async def get_interview(
    business_id: UUID, request: Request, session: UserSessionDep
) -> InterviewView:
    """The interview: each turn's message, the reply and the requirement it asked, or
    the failure code, and what the turn recorded, read from the records."""
    # T237: the flag is read per request; with the v2 agent a question taken back to
    # another chapter stands in `open_question`. (A comment, not the docstring: the
    # docstring is the OpenAPI description and `packages/api-contracts` stays as it is.)
    v2 = bool(request.app.state.settings.setup_agent_v2)
    return await messages.read_interview(session, business_id, v2=v2)


async def answer_interview_message(
    business_id: UUID,
    body: InterviewMessage,
    request: Request,
    scope: UserScopeDep,
    llm: LLMDep,
) -> EventChannel:
    """The claim and the start of the turn's task, a dependency that runs before
    `UserSessionDep`; the answer is the channel the stream listens to. The body is this
    dependency's, so a body that is wrong is a 422 before anything here runs."""
    runner: TurnRunner = request.app.state.turn_runner
    store = request.app.state.limits.store
    begun, slot = await _claim(scope, store, runner, business_id, body)
    channel = EventChannel()
    if begun.stored is not None:
        await slot.release()
        channel.put(closing(begun.stored))
        channel.close()
    else:
        settings = request.app.state.settings
        cap = setup_cap(settings)
        # T233 (ADR-035 D7): the flag is read once, here, and passed down: a turn in
        # flight finishes on the path it began, the next claim reads it again.
        v2 = bool(settings.setup_agent_v2)
        runner.start(_run(scope, llm, begun, channel, cap, v2, body.after_turn), slot)
    return channel


@router.post(
    "/onboarding/messages",
    response_class=StreamingResponse,
    openapi_extra=EVENT_STREAM,
    responses={
        **event_stream_response(
            InterviewEvent,
            "A stream of server-sent events: `recorded` (counts of what the answer "
            "wrote, once), `partial` (the question so far), then "
            "one `done` or `failed` with the stored turn.",
        ),
        **_SEND,
    },
)
async def send_interview_message(
    channel: Annotated[EventChannel, Depends(answer_interview_message)],
    _session: UserSessionDep,
) -> StreamingResponse:
    """One owner's answer, recorded, then the next question as an event stream.
    Starts the setup if it had not started."""
    return StreamingResponse(
        _body(channel),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def _claim(
    scope: UserScope,
    store: LimitStore,
    runner: TurnRunner,
    business_id: UUID,
    body: InterviewMessage,
) -> tuple[BegunTurn, Slot]:
    """The claim in a transaction of its own, COMMITTED before the turn's task starts.
    The role is checked before a slot is taken, in a transaction of its own, so a
    stranger's answer is the 404 and a reader's the 403 whatever the load; the slot is
    given back if anything fails."""
    slot: Slot | None = None
    try:
        async with scope() as check:
            await require_role(check, business_id, WRITERS)
        slot = await runner.reserve(store, scope, business_id)
        async with scope() as claim:
            await require_role(claim, business_id, WRITERS)
            begun = await messages.begin_turn(
                claim, business_id, body.message_key, body.text
            )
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


class _ChannelSink:
    def __init__(self, channel: EventChannel) -> None:
        self._channel = channel

    async def partial(self, text: str) -> None:
        self._channel.put(InterviewPartial(text=text))

    async def recorded(self, counts: InterviewRecorded) -> None:
        self._channel.put(counts)


async def _run(
    scope: UserScope,
    llm: SinkBinder,
    begun: BegunTurn,
    channel: EventChannel,
    cap: SpendCap,
    v2: bool = False,
    after_turn: int | None = None,
) -> None:
    """The turn, in its own task. Whatever happens, the channel gets one closing event
    and is closed. `v2`: the setup agent's v2 path (the flag as it was at the claim)."""
    ending: InterviewDone | InterviewFailed
    try:
        if v2:
            view = await agent.finish_turn_v2(
                scope,
                llm,
                begun,
                salon_catalog(),
                sink=_ChannelSink(channel),
                cap=cap,
                after_turn=after_turn,
            )
        else:
            view = await interview.finish_turn(
                scope,
                llm,
                begun,
                sink=_ChannelSink(channel),
                cap=cap,
            )
        ending = closing(view)
    except asyncio.CancelledError:
        channel.put(failed(begun.turn, begun.text, "interrupted"))
        channel.close()
        raise
    except Exception as error:  # noqa: BLE001 - nothing here may reach the stream
        _log.warning(
            "interview task failed",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(begun.business_id),
                }
            },
        )
        ending = failed(begun.turn, begun.text, "internal_error")
    channel.put(ending)
    channel.close()


async def _body(channel: EventChannel) -> AsyncIterator[bytes]:
    """The response body. It never raises, and it lets the channel know when nobody
    listens any more."""
    try:
        async for chunk in channel.read(PING_SECONDS):
            yield chunk
    except Exception as error:  # noqa: BLE001 - the stream ends quietly
        _log.warning(
            "event stream failed", extra={"fields": {"error": type(error).__name__}}
        )
    finally:
        channel.abandon()


# --- the receptionist's settings, suggested (T211) -----------------------------------


async def read_suggestion(
    business_id: UUID,
    request: Request,
    scope: UserScopeDep,
    ask: PreferencesAsk | None = None,
) -> AsyncIterator[Prepared]:
    """The suggestion's long phase, a dependency that runs BEFORE `UserSessionDep`
    opens (as the upload's does, `sources.router`): the model works for seconds and the
    user transaction ends at 4 s. The role is checked first in a short scope (a
    stranger gets 404, a reader 403, before anything is asked), then the business's one
    slot is taken (a second press gets 429, T211 review S3) and held until the route is
    done; a model is needed only when there is something to ask.

    THE OPTIONAL BODY (T227) is a parameter of THIS dependency, not of the route: a
    description that is too short or too long is a 422 before anything here runs (a
    route's own body is checked only after its dependencies ran, which would ask the
    model first)."""
    llm: SinkBinder | None = getattr(request.app.state, "llm", None)
    settings = request.app.state.settings
    cap = preferences_cap(settings)
    description = None if ask is None else ask.description
    store = request.app.state.limits.store
    async with preferences.pressing(scope, store, business_id):
        yield await preferences.prepare(scope, llm, business_id, description, cap=cap)


@router.get("/onboarding/preferences-suggestion", responses=BUSINESS_RESPONSES)
async def get_preference_defaults(
    business_id: UUID, session: UserSessionDep
) -> PreferencesDefaults:
    """The two fixed texts a suggestion holds for a field the owner said nothing about
    (handoff, topics), so the screen can mark such a field "a common default" after a
    reload. Any member."""
    return await preferences.read_defaults(session, business_id)


@router.post(
    "/onboarding/preferences-suggestion",
    responses={
        **_WRITE,
        429: {
            "model": ErrorEnvelope,
            "description": (
                "preferences_suggest_busy: a suggestion for this business is still "
                "being made. Nothing was asked or written; try again shortly "
                "(`Retry-After`)."
            ),
        },
        502: {
            "model": ErrorEnvelope,
            "description": (
                "model_failed: the model could not answer (the detail's type says why: "
                "model_timeout, budget_exhausted, model_invalid_output, ...). Nothing "
                "was written; the owner may try again."
            ),
        },
        503: {
            "model": ErrorEnvelope,
            "description": (
                "model_unavailable (no model is wired into this process, and one was "
                "needed), auth_unavailable or database_unavailable."
            ),
        },
    },
)
async def suggest_preferences(
    prepared: Annotated[Prepared, Depends(read_suggestion, scope="function")],
    business_id: UUID,
    session: UserSessionDep,
) -> PreferencesSuggestion:
    """Ask the setup agent how the receptionist should speak: from the interview, or,
    with a body `{"description": ...}` (2 to 2,000 characters), from the owner's own
    description alone. One model call; code checks every field. What is left becomes ONE
    open `interview` suggestion of kind `preferences`, to approve, edit or reject like
    any other (from a description its `source_name` is `owner_description`, and a field
    the Brain already holds may be in it only when the description asks for it in its
    own words: `replaces`). With no interview and no description, or every field filled
    or covered, no model is asked and nothing is written: `reason` says so. Owner and
    administrator."""
    return await preferences.write(session, business_id, prepared)
