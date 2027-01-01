"""One v2 interview turn: the ORDER of its steps (T233 step 5, design 2).

The same claim, the same lock, the same 90 s deadline, the same cap check, the same
`said.plan` on this message only, the same write transaction and the same endings as
`interview.finish_turn` (shared, not copied: `interview.write_whole`, `Done`); what is
new is that each call sees the last turns (`messages.read_recent`), that the second is
a REPLY that may answer, say what was recorded or ask nothing (`reply.py`), and that a
bare yes or no is read against the question asked and never against the window.

    (a) read, one short transaction: the cap, the Brain, the nones, the question the
        owner has in front of them, the recent turns;
    (b) `interview-extract-v9` through `LLMPort`, unless the message is a bare yes or no
        and nothing was asked (then nothing reads it: no call, nothing written);
    (c) `said.without_echoes` (T236: a value the model copied from the Brain is taken
        out), then `said.plan(extraction, turn.text, brain)` on THIS message only, the
        days said to be like another (`said.add_day_copies`, T236) and
        `drop_window_numbers`; the set-asides pass `said.set_aside` (T234), again on
        this message only;
    (d) ONE write transaction, never cut by the deadline (`interview.write_whole`); on a
        rule-C turn (a bare yes after an offer, T235) the plan is empty and the one
        transaction is `confirm.apply`, under the same lock, after the same open check.
        In it a change of part of a day is completed from the Brain (the owner's own),
        and a day copy reads the Brain and only suggests (`inferred`, T236). A copy a
        waiting value stood in the way of is closed by code: its own sentence, then,
        when rule C allows it, that value's offer line and NO reply call (A4); else
        the sentence, then the reply as usual with no offer;
    (e) `recorded`, then a read of what the reply is told and judged against: the
        candidates, the rows this turn wrote (a set-aside the write kept is a row of
        class `set_aside`), the waiting suggestions, what the owner put off or passed;
    (f) `interview-reply-v7`, judged whole by `reply.py`; in (e) code also picks the
        ONE waiting suggestion the reply may offer (`confirm`, rule C, T235) and writes
        its line: the model only lead-ins it. THE CHAPTERS (T237, design 4.6): they stay
        on the screen but the server does not hold the agent to them. The candidates are
        `status.candidates_v2` (the follow-up's, the chapter's, a few of other parts',
        each marked "this part" or "another part"). When the chapter's OWN candidates
        (v1's rule, the cooldown not applied) are none after this turn's write, the
        reply call still runs, with no candidates and the note `chapter_end`: it
        answers and asks nothing (`asks` is none: an id is `off_list`, a "?" is
        `question_when_none`), and the screen shows the end card. A reply refused after
        its one retry, or failed, ends `chapter_done` with no text. A chapter that never
        asks (sources, review, ready) makes no call, as before; a rule-C turn at a
        chapter's end is code's sentence alone;
    (g) the ending (`messages.append_ending`): the reply, or a failure code, with what
        (d) recorded either way.

THE WINDOW, THE OPEN ITEMS AND THE BRAIN RENDER ARE NEVER EVIDENCE (design 6.2).
`said.plan` is called with `turn.text` only; the extract call never sees an agent reply
(its window holds the owner's messages and the topic of each question); a number that
is in the window but not in this message cannot come back as a suggestion.

A RULE-C TURN. The owner's WHOLE message is a yes of `said.YES_WORDS` and the newest
stored reply ends with the template's question (a pre-check with no authority: it only
skips the extract call). The decision is `confirm.apply`'s, under the lock: approved, or
the not-applied sentence, nothing written. The stored reply starts with that code
sentence; the reply call adds the next question after it if a candidate is left, and
fails into the code sentence alone (never `chapter_done`, never a bare hint). A bare
"no" after an offer writes nothing and says so in code's sentence too.

WHAT IS STORED IS WHAT IS TRUE, as in v1: a failure before the answer is recorded ends
the turn `turn_failed`; after it, the reply cannot fail the turn: a reply a guard
refuses, one that does not come, the deadline: `replied` with a `fallback` code, no text
and the first candidate as `asked`. The flag is read once, at the claim, by the router,
which calls this function or v1's: a turn in flight finishes on the path it began. No
requirement id, kind of entry or word of a vertical is written here: the catalog is an
argument (`test_engine_has_no_salon_words.py`).
"""

import asyncio
import datetime
import logging
import uuid
from collections.abc import Callable, Sequence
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
    SpendCap,
    persisting_sinks,
    spent_since,
)
from aibos_api.modules.onboarding import chapters, confirm, context, messages, reply
from aibos_api.modules.onboarding.events import InterviewRecorded
from aibos_api.modules.onboarding.inferred import Blocked
from aibos_api.modules.onboarding.interview import (
    CHAPTER_DONE,
    INTERVIEW_PURPOSES,
    TURN_DEADLINE_SECONDS,
    Done,
    SessionScope,
    SetupCapReached,
    TurnClosed,
    TurnSink,
    failure_code,
    log_panel,
    today_of,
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
    ExtractionV9,
    extract_request_v2,
    render_brain,
    reply_request,
)
from aibos_api.modules.onboarding.question import read_open_question
from aibos_api.modules.onboarding.said import (
    InferredFact,
    Plan,
    add_day_copies,
    hedged_keys,
    is_bare_answer,
    number_keys,
    plan_by_start,
    row_of,
    set_aside,
    without_echoes,
)
from aibos_api.modules.onboarding.sessions import get_session
from aibos_api.modules.onboarding.status import (
    COOLDOWN_REPLIES,
    candidates_of,
    candidates_v2,
    read_coverage,
    read_focus,
)
from aibos_api.modules.proposals.reads import read_open_for_rules, read_pending

_log = logging.getLogger("aibos_api.modules.onboarding")

# What the reply is told when the owner sent only a yes or a no and nothing was waiting
# for it: a code of the system's own, never owner text.
BARE_ANSWER_NOTE = "bare_answer_without_question"
# Rule C (T235): what the reply is told after a yes or a no to an offer; code's own
# sentence is shown before its text.
CONFIRMED_NOTE = "confirmed_by_code"
NOT_APPLIED_NOTE = "confirm_not_applied"
OFFER_DECLINED_NOTE = "offer_not_taken"
# The reply a guard refused is asked for ONCE more (T235), with the refusal's code in
# the note and never its text, if at least this many seconds of the turn's deadline are
# left (the retry is a whole model call) and the business is under the day's cap.
RETRY_NOTE = "previous_reply_refused"
# T237: the chapter has nothing left to ask after this turn's write: the reply answers
# and asks nothing (a code of the system's own, never owner text).
CHAPTER_END_NOTE = "chapter_end"
RETRY_MIN_SECONDS = 30.0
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
    kinds |= {c.kind for c in said.day_copies} | {f.kind for f in said.later}
    return frozenset(catalog.kind_group[k] for k in kinds if k in catalog.kind_group)


# --- (a) the first read ---------------------------------------------------------------


@dataclass
class V2Done(Done):
    """`interview.Done` plus the one thing rule C adds: how many suggestions a yes
    approved (`recorded.confirmations`). `interview.py` stays as it was."""

    confirmations: int = 0
    # Code's sentence of an approval that COMMITTED (set by `_decide` after it did):
    # whatever fails later in the turn, that sentence is the reply, because the Brain
    # already holds the row and the owner must be told (review R1).
    said: str | None = None

    def interrupted_or_said(self, code: str) -> Ending:
        """The ending of a turn that failed or was cut short: failed with `code`, unless
        a yes was already approved, then replied with the sentence that says so."""
        if self.said is not None:
            return self.ending(body=self.said)
        return self.ending(failure_code=code)

    def counts(self) -> InterviewRecorded:
        counted = super().counts()
        return InterviewRecorded(
            changes=counted.changes,
            nones=counted.nones,
            suggestions=counted.suggestions,
            refused=counted.refused,
            confirmations=self.confirmations,
        )


@dataclass(frozen=True)
class _Read:
    brain: Brain
    nones: list[SaidNone]
    today: datetime.date  # in the business's time zone (T370)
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
    # Rule C (T235): a bare yes (`confirming`) or no (`declined`) to a reply that ends
    # with the template's question. A pre-check with no authority.
    confirming: bool = False
    declined: bool = False

    @property
    def skips_extract(self) -> bool:
        """A bare yes or no when nothing was asked, or one that answers an offer:
        nothing reads it."""
        return self.bare and (
            self.last_question is None or self.confirming or self.declined
        )


async def _read(
    scope: SessionScope, catalog: Catalog, turn: BegunTurn, cap: SpendCap | None
) -> _Read:
    """Raises `TurnClosed` when the turn is not open and `SetupCapReached` when the
    business's interview spend of the spend window has reached the cap: then no model
    is asked (the cap is checked before any call, as in v1)."""
    async with scope() as session:
        rows = await messages.read_rows(session, turn.business_id)
        if not messages.is_open(rows, turn.turn):
            raise TurnClosed
        if cap is not None and cap.reached(
            await spent_since(session, turn.business_id, INTERVIEW_PURPOSES, cap.window)
        ):
            raise SetupCapReached
        brain = await read_brain(session, turn.business_id)
        nones = await read_nones(session, turn.business_id)
        last = messages.last_reply(rows)
        question = await read_open_question(
            session, turn.business_id, last, panel=False, v2=True
        )
        window = await messages.read_recent(session, turn.business_id, turn.turn)
        today = await today_of(session, turn.business_id)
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
    words_c = catalog.confirm
    # An offer stands only as the NEWEST reply row (with text or without: a fallback
    # turn's row has none) of the turn right before this one, one that asked nothing of
    # its own and did not fall back: a model question that ends "לאשר?", or a hint after
    # a failed reply, is not an offer, and a "yes" to it is an ordinary answer (S3, R4).
    newest = replies[-1] if replies else None
    offered = (
        words_c is not None
        and newest is not None
        and newest.turn == turn.turn - 1
        and newest.asked is None
        and newest.fallback is None
        and confirm.looks_like_offer(newest.body, words_c)
    )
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
        today,
        window,
        about if words is None else f"{about}: {words}",
        bare,
        tuple(r.asked for r in replies[-COOLDOWN_REPLIES:] if r.asked),
        tuple((r.turn, r.body) for r in replies[-OFFER_HISTORY:] if r.body),
        confirming=offered and confirm.is_yes(turn.text),
        declined=offered and confirm.is_no(turn.text),
    )


# --- (b), (c) the extraction ----------------------------------------------------------


async def _extract(
    scope: SessionScope,
    port: SinkBinder,
    catalog: Catalog,
    turn: BegunTurn,
    cap: SpendCap | None,
) -> tuple[_Read, Plan, frozenset[str]]:
    got = await _read(scope, catalog, turn, cap)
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
    # T236: a value the model copied from the Brain is taken out before it is read
    raw = cast(ExtractionV9, extracted.parsed)
    parsed = without_echoes(raw, got.brain)
    said = plan_by_start(parsed, turn.text, got.brain, got.today)
    # T236: "this day is like that day": checked here, copied at the write
    add_day_copies(said, parsed.like_days, turn.text, raw.facts)
    # T236 (the owner's Q1): on this path a change of part of a day is completed from
    # the Brain at the write
    said.partial_days = True
    hedged = hedged_keys(raw, turn.text)
    said.set_aside = set_aside(parsed.set_aside, turn.text, catalog)
    if not got.bare:
        said.inferred = drop_window_numbers(
            said.inferred, context.owner_window(got.window), turn.text
        )
    return got, said, hedged


# --- (d) rule C's decision ------------------------------------------------------------


@dataclass(frozen=True)
class _Code:
    """Code's own sentence at the head of a reply: of a rule-C turn, or of a day copy
    a waiting value stood in the way of (T236 A4). With it, the note the reply is given
    (if any), the offer that was approved (None when nothing was) and the one waiting
    suggestion whose offer line may follow the sentence, when rule C allows it."""

    sentence: str
    note: str | None = None
    approved: confirm.Offer | None = None
    may_offer: uuid.UUID | None = None


async def _decide(
    scope: SessionScope,
    turn: BegunTurn,
    catalog: Catalog,
    after_turn: int | None,
    done: V2Done,
) -> confirm.Outcome | None:
    """`confirm.apply` in the turn's one write transaction: the interview lock first,
    then the open check (a turn closed meanwhile approves nothing), then the decision,
    which re-reads everything. `done` is filled only once it committed."""
    async with scope() as session:
        await messages.lock(session, turn.business_id)
        rows = await messages.read_rows(session, turn.business_id)
        if not messages.is_open(rows, turn.turn):
            raise TurnClosed
        outcome = await confirm.apply(
            session,
            turn.business_id,
            turn=turn.turn,
            rows=rows,
            after_turn=after_turn,
            catalog=catalog,
        )
    if outcome is not None and outcome.approved is not None:
        done.confirmations = 1
        done.said = outcome.sentence
    return outcome


async def _decide_whole(
    scope: SessionScope,
    turn: BegunTurn,
    catalog: Catalog,
    after_turn: int | None,
    done: V2Done,
) -> confirm.Outcome | None:
    """`_decide`, never cut half way (as `interview.write_whole`): a cancel waits for
    the transaction to commit or roll back, so `done` says what the database holds."""
    task = asyncio.ensure_future(_decide(scope, turn, catalog, after_turn, done))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # retrieved: the cancel is what ends the turn
        raise


def _code_of(
    got: _Read,
    outcome: confirm.Outcome | None,
    blocked: Sequence[Blocked],
    catalog: Catalog,
) -> _Code | None:
    """What code says on a turn that answered an offer, or whose day copy a waiting
    value stood in the way of (A4: one sentence, the first copy's days); None on any
    other turn."""
    if outcome is not None:
        note = CONFIRMED_NOTE if outcome.approved is not None else NOT_APPLIED_NOTE
        return _Code(outcome.sentence, note, outcome.approved)
    words = catalog.confirm
    if words is None:
        return None
    if got.declined:
        return _Code(words.offer_declined, OFFER_DECLINED_NOTE)
    if blocked:
        first = blocked[0]
        sentence = words.not_copied.format(
            day=words.weekdays[first.day], like=words.weekdays[first.like]
        )
        return _Code(sentence, may_offer=first.suggestion_id)
    return None


class _Prefixed:
    """The reply's partials after code's sentence: each is the sentence, a line break
    and the text so far, so every partial is a prefix of the stored reply."""

    def __init__(self, sink: TurnSink, sentence: str) -> None:
        self._sink, self._sentence = sink, sentence

    async def partial(self, text: str) -> None:
        await self._sink.partial(f"{self._sentence}\n{text}")


# --- (e) what the reply is told -------------------------------------------------------


@dataclass(frozen=True)
class _Asking:
    """What the reply is asked from, once the answer is recorded."""

    request: LLMRequest
    basis: reply.Basis
    candidates: tuple[str, ...]
    # The same request with a refusal's code in its note (T235: the one retry).
    again: Callable[[str], LLMRequest] | None = None
    # The suggestion this reply may offer, if any (T235); step 3's yes compares a stored
    # line with it only after `confirm` recomputes it under the lock.
    offer: confirm.Offer | None = None
    # T237: the session's chapter asks and has nothing left to ask after the write: the
    # reply is made with no candidates and may not ask. False for a chapter that never
    # asks (no call at all) and for a chapter with something left.
    chapter_end: bool = False
    # What a reply that fell back asks, as the hint the screen shows: the first
    # candidate of THIS part (the chapter the owner is in), else the first of any; None
    # when nothing may be asked (T237: the follow-up of another part may rank first, but
    # a hint that takes the owner out of the chapter is never the safe fallback).
    fallback_hint: str | None = None


async def _asking(
    scope: SessionScope,
    catalog: Catalog,
    turn: BegunTurn,
    got: _Read,
    said: Plan,
    hedged: frozenset[str],
    done: Done,
    code: _Code | None = None,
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
    if code is not None and code.approved is not None:
        # what the approval wrote: a row of class `confirmed`, so a model text may
        # repeat its numbers and nothing else may claim an approval
        rows.append(
            context.RecordedRow(
                f"r{len(rows) + 1}",
                "confirmed",
                code.approved.kind,
                after=code.approved.fields,
            )
        )
    # the chapter's own end is v1's rule with no cooldown: a list the cooldown emptied
    # is never read as one (`cooled` keeps what it would empty)
    own = candidates_of(found.candidates, setup, limit=None, focus=focus)
    chapter_end = chapters.is_asking(setup.chapter) and not own
    picks = (
        []
        if not own
        else candidates_v2(
            found.candidates,
            setup,
            got.recent_asked,
            touched=touched(said, catalog),
            focus=focus,
        )
    )
    # a turn that answered an offer makes no new one; after a day copy was refused
    # only the value that stood in its way may be offered (T236 A4)
    offer = None
    if code is None or code.may_offer is not None:
        offers = confirm.eligible(
            waiting.known, waiting.waiting, catalog, complete=waiting.complete
        )
        if code is not None:
            offers = [o for o in offers if o.id == code.may_offer]
        offer = confirm.next_offer(offers, got.history, turn.turn)
    previous = got.window[-1] if got.window else None
    if previous is not None and previous.turn != turn.turn - 1:
        previous = None
    window = context.reply_window(got.window, catalog)
    items = context.open_items(
        pending,
        skipped=setup.skipped,
        passed=setup.passed,
        missing_critical=len(found.missing_critical),
        previous=previous,
        confirm=None if offer is None else (CONFIRM_ALIAS, offer.line),
    )
    recorded = context.recorded_block(
        rows, hedged=said.hedged, refused=done.refused, waiting=len(done.suggestion_ids)
    )
    note = (
        code.note
        if code is not None and code.note is not None
        else BARE_ANSWER_NOTE
        if got.skips_extract
        else None
    )
    if chapter_end:
        note = CHAPTER_END_NOTE if note is None else f"{note}; {CHAPTER_END_NOTE}"

    def build(system_note: str | None, *, retry: bool = False) -> LLMRequest:
        return reply_request(
            catalog,
            brain,
            nones,
            picks,
            window,
            items,
            recorded,
            turn.text,
            system_note=system_note,
            business_id=turn.business_id,
            # the first call of the turn only when no extraction came before it (T323)
            opens_turn=got.skips_extract and not retry,
        )

    def again(why: str) -> LLMRequest:
        # a code of ours: a guard's name, never what the model wrote
        both = f"{RETRY_NOTE}: {why}"
        return build(both if note is None else f"{note}; {both}", retry=True)

    request = build(note)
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
    hint = next((c.id for c in picks if not c.other), ids[0] if ids else None)
    return _Asking(request, basis, ids, again, offer, chapter_end, hint)


# --- (f) the reply --------------------------------------------------------------------


async def _may_retry(
    scope: SessionScope, turn: BegunTurn, ends_at: float, cap: SpendCap | None
) -> bool:
    """A refused reply is asked for once more only with time left for a whole call and
    under the day's cap (the same sum `_read` checks before the first call). Any
    doubt, a failed read included, is a no."""
    if asyncio.get_running_loop().time() + RETRY_MIN_SECONDS > ends_at:
        return False
    try:
        async with scope() as session:
            spent = (
                await spent_since(
                    session, turn.business_id, INTERVIEW_PURPOSES, cap.window
                )
                if cap is not None
                else Decimal(0)
            )
    except Exception:  # noqa: BLE001 - no retry on a doubt
        return False
    return cap is None or not cap.reached(spent)


async def _reply(
    scope: SessionScope,
    port: SinkBinder,
    catalog: Catalog,
    turn: BegunTurn,
    asking: _Asking,
    sink: TurnSink | None,
    done: Done,
    sentence: str | None,
    ends_at: float,
    cap: SpendCap | None,
) -> Ending:
    """The reply, or `reply.Refused`. A refused reply is never stored or shown. After
    code's `sentence` (rule C) the stored text is the sentence, a line break and the
    reply, and what is streamed is the same, prefixed.

    ONE RETRY (T235, BEFORE_PILOT T234 `ai`): a reply a GUARD refused (`Refused`, never
    a provider error, which is raised as it is) is asked for once more when
    `_may_retry` says there is time and budget, the refusal's code in the note and
    never its text. The retry's partials replace the first attempt's on the screen
    (each holds the whole text so far), and a sentence the guards refused was never
    sent by either. A second refusal is raised: the turn falls back as before."""
    heard = None if sink is None or sentence is None else _Prefixed(sink, sentence)
    voice = sink if heard is None else heard
    try:
        accepted = await reply.reply(port, asking.request, asking.basis, catalog, voice)
    except reply.Refused as refusal:
        if asking.again is None or not await _may_retry(scope, turn, ends_at, cap):
            raise
        _log.warning(
            "interview reply retried",
            extra={
                "fields": {
                    "code": refusal.code,
                    "retries": 1,
                    "business_id": str(turn.business_id),
                    "turn": turn.turn,
                }
            },
        )
        accepted = await reply.reply(
            port, asking.again(refusal.code), asking.basis, catalog, voice
        )
    if accepted.checked.code is not None:
        log_panel(accepted.checked, accepted.asked)
    return done.ending(
        body=accepted.text if sentence is None else f"{sentence}\n{accepted.text}",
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
    cap: SpendCap | None,
    after_turn: int | None = None,
) -> InterviewTurn:
    """Answer a claimed turn and store its ending; returns the turn as stored. Never
    raises for a failure of the model or of our own code (see the module's docstring).
    A cancellation (shutdown) closes the turn as `interrupted` and is re-raised."""
    done = V2Done()
    port = llm.with_sinks([*persisting_sinks(scope), *extra_sinks])
    loop = asyncio.get_running_loop()
    ends_at = loop.time() + deadline_seconds
    try:
        async with asyncio.timeout_at(ends_at):
            got, said, hedged = await _extract(scope, port, catalog, turn, cap)
        if loop.time() >= ends_at:
            raise TimeoutError
        decided = None
        if got.confirming:
            decided = await _decide_whole(scope, turn, catalog, after_turn, done)
        else:
            await write_whole(scope, turn, said, done)
        code = _code_of(got, decided, done.blocked, catalog)
        if sink is not None:
            await sink.recorded(done.counts())
            if code is not None:
                await sink.partial(code.sentence)
        async with asyncio.timeout_at(ends_at):
            asking = await _asking(scope, catalog, turn, got, said, hedged, done, code)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.interrupted_or_said("interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - every failure becomes a code
        failed = failure_code(error)
        warn("interview turn failed", turn, error, failed)
        return await append_ending(scope, turn, done.interrupted_or_said(failed))
    sentence = None if code is None else code.sentence
    try:
        if sentence is not None and asking.offer is not None:
            # A4: the sentence and the offer's line are the whole reply: no model
            # writes a word of it, and the line stays last for the yes (rule C)
            ending = done.ending(body=f"{sentence}\n{asking.offer.line}")
        elif not asking.candidates and (not asking.chapter_end or sentence is not None):
            # A chapter that never asks, or a rule-C turn at a chapter's end: nothing is
            # asked and no model text is made. After a rule-C sentence that sentence is
            # the whole reply.
            ending = (
                done.ending(fallback=CHAPTER_DONE)
                if sentence is None
                else done.ending(body=sentence)
            )
        else:
            async with asyncio.timeout_at(ends_at):
                ending = await _reply(
                    scope,
                    port,
                    catalog,
                    turn,
                    asking,
                    sink,
                    done,
                    sentence,
                    ends_at,
                    cap,
                )
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.interrupted_or_said("interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - the answer is in: fall back
        why = error.code if isinstance(error, reply.Refused) else failure_code(error)
        warn("interview reply refused", turn, error, why)
        first = asking.fallback_hint
        # after a rule-C sentence the screen must say what was decided: the sentence
        # alone is the reply (a bare hint would look as if nothing happened). At a
        # chapter's end (T237, R6) there is no hint to fall back to: today's end card,
        # with the real code only in the log.
        if sentence is not None:
            ending = done.ending(body=sentence)
        elif asking.chapter_end:
            ending = done.ending(fallback=CHAPTER_DONE)
        else:
            ending = done.ending(asked=first, fallback=why)
    try:
        return await append_ending(scope, turn, ending)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.interrupted_or_said("interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - the reply could not be stored
        warn("interview reply could not be stored", turn, error, "internal_error")
        return await append_ending(
            scope, turn, done.interrupted_or_said("internal_error")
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
    cap: SpendCap | None,
    after_turn: int | None = None,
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
        cap=cap,
        after_turn=after_turn,
    )
