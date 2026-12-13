"""One v2 interview turn: the ORDER of its steps (T233 step 5, design 2).

The same claim, the same lock, the same 90 s deadline, the same cap check, the same
`said.plan` on this message only, the same write transaction and the same endings as
`interview.finish_turn` (shared, not copied: `interview.write_whole`, `Done`); what is
new is that each call sees the last turns (`messages.read_recent`), that the second is
a REPLY that may answer, say what was recorded or ask nothing (`reply.py`), and that a
bare yes or no is read against the question asked and never against the window.

    (a) read, one short transaction: the cap, the Brain, the nones, the question the
        owner has in front of them, the recent turns;
    (b) `interview-extract-v8` through `LLMPort`, unless the message is a bare yes or no
        and nothing was asked (then nothing reads it: no call, nothing written);
    (c) `said.plan(extraction, turn.text, brain)` on THIS message only, then
        `drop_window_numbers`; the set-asides pass `said.set_aside` (T234), again on
        this message only;
    (d) ONE write transaction, never cut by the deadline (`interview.write_whole`);
    (e) `recorded`, then a read of what the reply is told and judged against: the
        candidates, the rows this turn wrote (a set-aside the write kept is a row of
        class `set_aside`), the waiting suggestions, what the owner put off or passed;
    (f) with no candidate the chapter is done: no call, `chapter_done` (chapters are
        V4's); else `interview-reply-v4`, judged whole by `reply.py`; in (e) code
        also picks the ONE waiting suggestion the reply may offer (`confirm`, rule C,
        T235) and writes its line: the model only lead-ins it;
    (g) the ending (`messages.append_ending`): the reply, or a failure code, with what
        (d) recorded either way.

THE WINDOW, THE OPEN ITEMS AND THE BRAIN RENDER ARE NEVER EVIDENCE (design 6.2).
`said.plan` is called with `turn.text` only; the extract call never sees an agent reply
(its window holds the owner's messages and the topic of each question); a number that
is in the window but not in this message cannot come back as a suggestion.

WHAT IS STORED IS WHAT IS TRUE, as in v1: a failure before the answer is recorded ends
the turn `turn_failed`; after it, the reply cannot fail the turn: a reply a guard
refuses, one that does not come, the deadline: `replied` with a `fallback` code, no text
and the first candidate as `asked`. The flag is read once, at the claim, by the router,
which calls this function or v1's: a turn in flight finishes on the path it began. No
requirement id, kind of entry or word of a vertical is written here: the catalog is an
argument (`test_engine_has_no_salon_words.py`).
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from aibos_api.modules.brain.catalog import Catalog
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.brain.nones import SaidNone, read_nones
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.llm import (
    CallSink,
    LLMRequest,
    SinkBinder,
    persisting_sinks,
    spent_since,
)
from aibos_api.modules.onboarding import confirm, context, messages, reply
from aibos_api.modules.onboarding.interview import (
    CHAPTER_DONE,
    INTERVIEW_PURPOSES,
    SETUP_DAILY_CAP_USD,
    SPEND_WINDOW,
    TURN_DEADLINE_SECONDS,
    Done,
    SessionScope,
    SetupCapReached,
    TurnClosed,
    TurnSink,
    failure_code,
    log_panel,
    warn,
    write_whole,
)
from aibos_api.modules.onboarding.messages import (
    BegunTurn,
    Ending,
    InterviewTurn,
    append_ending,
    begin_turn,
)
from aibos_api.modules.onboarding.prompts import (
    CONFIRM_ALIAS,
    ExtractionV8,
    extract_request_v2,
    render_brain,
    reply_request,
)
from aibos_api.modules.onboarding.question import read_open_question
from aibos_api.modules.onboarding.said import (
    InferredFact,
    Plan,
    hedged_keys,
    is_bare_answer,
    number_keys,
    plan,
    row_of,
    set_aside,
)
from aibos_api.modules.onboarding.sessions import get_session
from aibos_api.modules.onboarding.status import (
    COOLDOWN_REPLIES,
    candidates_of,
    cooled,
    read_coverage,
    read_focus,
)
from aibos_api.modules.proposals.reads import read_open_for_rules, read_pending

# What the reply is told when the owner sent only a yes or a no and nothing was waiting
# for it: a code of the system's own, never owner text.
BARE_ANSWER_NOTE = "bare_answer_without_question"
# How many of the newest stored replies the offer's cooldown looks at.
OFFER_HISTORY = 8


# --- code's decisions about the window ------------------------------------------------


def drop_window_numbers(
    inferred: Sequence[InferredFact], window: Sequence[str], text: str
) -> list[InferredFact]:
    """Design 6.2: an inferred fact whose digit-bearing value appears in an owner
    message of the window but NOT in this message is dropped: a hedged "נראה לי 500" of
    turn 2 cannot return at turn 3 as a suggestion with no quote. A value that is in no
    message (arithmetic: 70 from 120 minus 50) or in this one is unaffected. `plan` is
    not changed: this runs after it."""
    now = number_keys(text)
    earlier = frozenset(k for message in window for k in number_keys(message))
    kept: list[InferredFact] = []
    for fact in inferred:
        keys = row_of("x", "said", fact.fields).keys
        if any(k in earlier and k not in now for k in keys):
            continue
        kept.append(fact)
    return kept


def touched(said: Plan, catalog: Catalog) -> frozenset[str]:
    """The groups this answer was about (what a turn that touched them follows up
    first), by the template's `kind_group`."""
    kinds = {f.kind for change in said.changes for f in change}
    kinds |= {n.target.kind for n in said.nones} | {f.kind for f in said.inferred}
    return frozenset(catalog.kind_group[k] for k in kinds if k in catalog.kind_group)


# --- (a) the first read ---------------------------------------------------------------


@dataclass(frozen=True)
class _Read:
    brain: Brain
    nones: list[SaidNone]
    window: list[context.Exchange]
    # The topic line of the question the owner has in front of them; None when nothing
    # is asked: no question is standing, or the last reply asked none (the screen hides
    # its bubble, so the owner is not answering anything).
    last_question: str | None
    bare: bool
    # What the two latest stored replies asked, for the cooldown (T234): a requirement
    # asked a moment ago is not offered again while the owner talks of something else.
    recent_asked: tuple[str, ...] = ()
    # The newest stored replies as `(turn, text)`, for the offer's cooldown (T235).
    history: tuple[tuple[int, str], ...] = ()

    @property
    def skips_extract(self) -> bool:
        """A bare yes or no when nothing was asked: nothing reads it."""
        return self.bare and self.last_question is None


async def _read(
    scope: SessionScope, catalog: Catalog, turn: BegunTurn, daily_cap_usd: Decimal
) -> _Read:
    """Raises `TurnClosed` when the turn is not open and `SetupCapReached` when the
    business's interview spend of the last 24 hours has reached the cap: then no model
    is asked (the cap is checked before any call, as in v1)."""
    async with scope() as session:
        rows = await messages.read_rows(session, turn.business_id)
        if not messages.is_open(rows, turn.turn):
            raise TurnClosed
        spent = await spent_since(
            session, turn.business_id, INTERVIEW_PURPOSES, SPEND_WINDOW
        )
        if spent >= daily_cap_usd:
            raise SetupCapReached
        brain = await read_brain(session, turn.business_id)
        nones = await read_nones(session, turn.business_id)
        last = messages.last_reply(rows)
        question = await read_open_question(
            session, turn.business_id, last, panel=False
        )
        window = await messages.read_recent(session, turn.business_id, turn.turn)
    replies = [r for r in rows if r.kind == "reply"]
    # A turn between the last reply and this one ended without a reply (failed, or
    # died): the screen draws the open question again under it (`view.ts`), so the owner
    # answers a question they see and a reply that asked nothing is not "the last word".
    failed_since = bool(replies) and replies[-1].turn < turn.turn - 1
    no_question = (
        last is not None
        and last.body is not None
        and last.asked is None
        and not failed_since
    )
    asked = None if no_question or question is None else question.requirement
    bare = is_bare_answer(turn.text)
    about = context.question_about(catalog, asked)
    # A bare yes or no means what the question said, so it alone is sent with the
    # words of the question (as v1 does), never with the window.
    words = (
        context.question_words(question.text)
        if bare and about is not None and question is not None
        else None
    )
    return _Read(
        brain,
        nones,
        window,
        about if words is None else f"{about}: {words}",
        bare,
        tuple(r.asked for r in replies[-COOLDOWN_REPLIES:] if r.asked),
        tuple((r.turn, r.body) for r in replies[-OFFER_HISTORY:] if r.body),
    )


# --- (b), (c) the extraction ----------------------------------------------------------


async def _extract(
    scope: SessionScope,
    port: SinkBinder,
    catalog: Catalog,
    turn: BegunTurn,
    daily_cap_usd: Decimal,
) -> tuple[_Read, Plan, frozenset[str]]:
    got = await _read(scope, catalog, turn, daily_cap_usd)
    if got.skips_extract:
        return got, Plan(), frozenset()
    shown = None if got.bare else context.extract_window(got.window, catalog)
    extracted = await port.complete(
        extract_request_v2(
            catalog,
            got.brain,
            got.nones,
            got.last_question,
            shown,
            turn.text,
            business_id=turn.business_id,
        )
    )
    parsed = cast(ExtractionV8, extracted.parsed)
    said = plan(parsed, turn.text, got.brain)
    hedged = hedged_keys(parsed, turn.text)
    said.set_aside = set_aside(parsed.set_aside, turn.text, catalog)
    if not got.bare:
        said.inferred = drop_window_numbers(
            said.inferred, context.owner_window(got.window), turn.text
        )
    return got, said, hedged


# --- (e) what the reply is told -------------------------------------------------------


@dataclass(frozen=True)
class _Asking:
    """What the reply is asked from, once the answer is recorded."""

    request: LLMRequest
    basis: reply.Basis
    candidates: tuple[str, ...]
    # The suggestion this reply may offer, if any (T235); step 3's yes compares a stored
    # line with it only after `confirm` recomputes it under the lock.
    offer: confirm.Offer | None = None


async def _asking(
    scope: SessionScope,
    catalog: Catalog,
    turn: BegunTurn,
    got: _Read,
    said: Plan,
    hedged: frozenset[str],
    done: Done,
) -> _Asking:
    """(e): the Brain as it is now, what to ask, the rows written, the waiting
    suggestions. What was not recorded (unsure, refused, waiting) is counted, never
    quoted."""
    async with scope() as session:
        found = await read_coverage(session, turn.business_id, touched(said, catalog))
        setup = await get_session(session, turn.business_id)
        brain = await read_brain(session, turn.business_id)
        nones = await read_nones(session, turn.business_id)
        focus = await read_focus(session, turn.business_id, setup)
        pending = await read_pending(session, turn.business_id)
        waiting = await read_open_for_rules(session, turn.business_id)
        rows = await messages.read_recorded(
            session, turn.business_id, done.change_ids, done.none_ids
        )
    # what the write put aside is a row too, of its own class: the reply may say
    # "דילגתי" only with one (`said.grounded`)
    rows = [*rows, *context.set_aside_rows(done.set_aside, catalog, len(rows) + 1)]
    ranked = candidates_of(found.candidates, setup, limit=None, focus=focus)
    picks = cooled(ranked, got.recent_asked, touched(said, catalog), focus=focus)
    offer = confirm.next_offer(
        confirm.eligible(
            waiting.known, waiting.waiting, catalog, complete=waiting.complete
        ),
        got.history,
        turn.turn,
    )
    previous = got.window[-1] if got.window else None
    if previous is not None and previous.turn != turn.turn - 1:
        previous = None
    request = reply_request(
        catalog,
        brain,
        nones,
        picks,
        context.reply_window(got.window, catalog),
        context.open_items(
            pending,
            skipped=setup.skipped,
            passed=setup.passed,
            missing_critical=len(found.missing_critical),
            previous=previous,
            confirm=None if offer is None else (CONFIRM_ALIAS, offer.line),
        ),
        context.recorded_block(
            rows,
            hedged=said.hedged,
            refused=done.refused,
            waiting=len(done.suggestion_ids),
        ),
        turn.text,
        system_note=BARE_ANSWER_NOTE if got.skips_extract else None,
        business_id=turn.business_id,
    )
    ids = tuple(c.id for c in picks)
    basis = reply.Basis(
        candidates=ids,
        rows=tuple(context.grounding_rows(rows)),
        brain=render_brain(brain, nones),
        message=turn.text,
        window=tuple(context.owner_window(got.window)),
        waiting=tuple(context.waiting_values(pending)),
        others=tuple(context.other_entries(brain, pending)),
        hedged=hedged,
        confirm_alias=None if offer is None else CONFIRM_ALIAS,
        confirm_line=None if offer is None else offer.line,
    )
    return _Asking(request, basis, ids, offer)


# --- (f) the reply --------------------------------------------------------------------


async def _reply(
    port: SinkBinder,
    catalog: Catalog,
    asking: _Asking,
    sink: TurnSink | None,
    done: Done,
) -> Ending:
    """The reply, or `reply.Refused`. A refused reply is never stored or shown."""
    accepted = await reply.reply(port, asking.request, asking.basis, catalog, sink)
    if accepted.checked.code is not None:
        log_panel(accepted.checked, accepted.asked)
    return done.ending(
        body=accepted.text,
        asked=accepted.asked,
        panel=accepted.checked.panel,
        panel_dropped=accepted.checked.code,
    )


# --- the turn -------------------------------------------------------------------------


async def finish_turn_v2(
    scope: SessionScope,
    llm: SinkBinder,
    turn: BegunTurn,
    catalog: Catalog,
    *,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    daily_cap_usd: Decimal = SETUP_DAILY_CAP_USD,
) -> InterviewTurn:
    """Answer a claimed turn and store its ending; returns the turn as stored. Never
    raises for a failure of the model or of our own code (see the module's docstring).
    A cancellation (shutdown) closes the turn as `interrupted` and is re-raised."""
    done = Done()
    port = llm.with_sinks([*persisting_sinks(scope), *extra_sinks])
    loop = asyncio.get_running_loop()
    ends_at = loop.time() + deadline_seconds
    try:
        async with asyncio.timeout_at(ends_at):
            got, said, hedged = await _extract(
                scope, port, catalog, turn, daily_cap_usd
            )
        if loop.time() >= ends_at:
            raise TimeoutError
        await write_whole(scope, turn, said, done)
        if sink is not None:
            await sink.recorded(done.counts())
        async with asyncio.timeout_at(ends_at):
            asking = await _asking(scope, catalog, turn, got, said, hedged, done)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.ending(failure_code="interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - every failure becomes a code
        code = failure_code(error)
        warn("interview turn failed", turn, error, code)
        return await append_ending(scope, turn, done.ending(failure_code=code))
    try:
        if not asking.candidates:
            # The chapter is done: nothing is asked and no model text is made (chapters
            # are V4's; v2 keeps v1's end of a chapter).
            ending = done.ending(fallback=CHAPTER_DONE)
        else:
            async with asyncio.timeout_at(ends_at):
                ending = await _reply(port, catalog, asking, sink, done)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.ending(failure_code="interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - the answer is in: fall back
        code = error.code if isinstance(error, reply.Refused) else failure_code(error)
        warn("interview reply refused", turn, error, code)
        first = asking.candidates[0] if asking.candidates else None
        ending = done.ending(asked=first, fallback=code)
    try:
        return await append_ending(scope, turn, ending)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.ending(failure_code="interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - the reply could not be stored
        warn("interview reply could not be stored", turn, error, "internal_error")
        return await append_ending(
            scope, turn, done.ending(failure_code="internal_error")
        )


async def run_turn_v2(
    scope: SessionScope,
    llm: SinkBinder,
    catalog: Catalog,
    business_id: uuid.UUID,
    message_key: uuid.UUID,
    owner_text: str,
    *,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    daily_cap_usd: Decimal = SETUP_DAILY_CAP_USD,
) -> InterviewTurn:
    """Claim and answer one owner's message with no HTTP in between (the tests, the
    evals): `interview.run_turn`'s twin on the v2 path."""
    async with scope() as session:
        begun = await begin_turn(session, business_id, message_key, owner_text)
    if begun.stored is not None:
        return begun.stored
    return await finish_turn_v2(
        scope,
        llm,
        begun,
        catalog,
        deadline_seconds=deadline_seconds,
        sink=sink,
        extra_sinks=extra_sinks,
        daily_cap_usd=daily_cap_usd,
    )
