"""One interview turn, end to end: `finish_turn` and `run_turn` (T203 step 3,
criteria 7 to 10).

A turn is short transactions with NO model call inside one (decision 8):

(a) the claim (`messages.begin_turn`), committed before anything else;
(b) a read: the Brain, the nones, the question the owner has in front of them
    (`question.py`: the same one the screen shows);
(c) `interview-extract`, through `LLMPort`;
(d) ONE write transaction, never cut by the deadline (it is checked before the write
    starts, and a cancel waits for the commit): what the owner said through the
    owner's path (`proposals.owner.say_facts`, `say_none`), what was inferred as
    `interview` suggestions (`inferred.py`). Never `has_sources`: the sources step's
    action writes it (T223). Under the interview lock and only while the turn is still
    open. All of it or nothing: a refused fact is counted and left out (decision 3); a
    failure of the transaction itself writes nothing;
(e) coverage again, and the top three candidates of the session's CHAPTER (T224);
(f) `interview-ask`, streamed: one question about one of them; with no candidate (the
    chapter is done) there is no call and no text: the turn replies with the fallback
    `chapter_done` and the screen shows the chapter's end card;
(g) the ending (`messages.append_ending`): the reply, or a failure code, with what (d)
    recorded either way.

WHAT IS STORED IS WHAT IS TRUE. Whatever happens before the answer is recorded (a
provider error, invalid output, a refusal, the budget, the 90 s deadline, a bug), the
turn ends `turn_failed` with a stable code, the owner's message stays, what (d)
committed is listed on it, and the interview is free again. An exception's text is
never stored, streamed or logged: only its class name.

THE QUESTION NEVER FAILS A TURN WHOSE ANSWER IS IN (the recording run of 2026-12-05).
The question is the question only. One that says it recorded something ("רשמתי",
"קיבלנו": the rows say what was recorded, decision 3), asks more than one thing, asks
nothing while there is something to ask, is empty or invalid, or does not come (a
provider error, the budget, the deadline) is not stored and not streamed: the turn
ends `replied` with a `fallback` code, no text, and the first candidate as `asked`;
the screen shows the catalog's own hint for it.
A stream stops before it shows a claim, a second question or a pick outside the
candidates, and shows nothing until the text holds its question mark; text a provider
error cut short was valid up to there, and the closing event replaces it.

A pick outside the candidates is refused too (`off_list`): the turn falls back to the
first candidate (decision 4), never shows the model's words under another id.

THE DAILY CAP (T230). A business whose interview spend (`llm_calls` rows of
`interview_extract` and `interview_ask`, the spend window, whatever their outcome, read
through `llm.spent_since` in the owner's own session) has reached `SETUP_DAILY_CAP_USD`
(default 0.50) has its next turn refused before any model call: `SetupCapReached`, code
`budget_exhausted`, the turn ends `turn_failed` the ordinary way (the owner's message
stays, nothing is written). The check is made once, at the start of `finish_turn`, in
the same read as the open-turn check. It is check-then-call, which is enough because
turns of one business are serialised (`begin_turn` takes the interview lock and
refuses a new key with 409 while the last turn is open, and a turn closed as stale has
stopped calling: its deadline is 90 s, the staleness 120 s), and each call's
`llm_calls` row is written before the call returns, so the next turn sees it.
THE BOUND: a turn that passes the
check makes at most its two calls, each costing at most its reservation (a cancelled or
cut call is booked at exactly that), so spend never passes
`cap + reservation(extract) + reservation(ask)` of one turn.
At today's `max_tokens` (6,000 and 3,000, priced at the long-prompt output rate
of 2.50 USD per million tokens) that is 0.0163 USD for the extraction (an empty Brain, a
2,000-character message) plus about 0.009 for the question, about 0.026, and about 0.04
with a Brain of 50 KB: 0.50 USD is passed by at most that much. These figures are at
Haiku's prices; a reservation is priced per model, so a larger model's price row makes
the overshoot several times larger.
A cost row that could not be written is not counted (under-count); the SDK's retries of
attempts with no reply write no row (BEFORE_PILOT T080).

The core takes a SCOPE, not a user (a fresh session in its own transaction): a route
builds it from the caller's verified user, a test from a test user.
"""

import asyncio
import datetime
import logging
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Protocol, cast

from pydantic import ValidationError
from pydantic_core import from_json
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError
from aibos_api.modules.audit.service import AuditAction, AuditValue, has_event
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.coverage import Status
from aibos_api.modules.brain.models import Brain, EntryKind, ServiceEntry
from aibos_api.modules.brain.nones import SaidNone, read_nones
from aibos_api.modules.brain.service import (
    read_brain,
    read_entries,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import business_zone, read_time_zone
from aibos_api.modules.llm import (
    AuthenticationFailed,
    BudgetExceeded,
    CallSink,
    InvalidOutput,
    LLMError,
    LLMRequest,
    ModelRefused,
    OutputTruncated,
    ProviderOverloaded,
    ProviderTimeout,
    RateLimited,
    SinkBinder,
    SpendCap,
    SpendLimitReached,
    persisting_sinks,
    spent_since,
)
from aibos_api.modules.onboarding import messages, one_off
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.events import InterviewRecorded
from aibos_api.modules.onboarding.inferred import (
    Blocked,
    suggest_day_copies,
    suggest_inferred,
    suggest_later,
)
from aibos_api.modules.onboarding.left_out import LeftOut, left_out, merged
from aibos_api.modules.onboarding.messages import (
    BegunTurn,
    Ending,
    InterviewTurn,
    append_ending,
    begin_turn,
)
from aibos_api.modules.onboarding.panels import Checked, check
from aibos_api.modules.onboarding.prompts import (
    ASK_PURPOSE,
    CLARIFY_DATE,
    CLARIFY_EXTRA,
    EXTRACT_PURPOSE,
    FOLLOW_UPS,
    WEEKDAYS,
    Asked,
    Candidate,
    ExtractionV10,
    PanelOut,
    Recorded,
    ask_request,
    extract_request,
)
from aibos_api.modules.onboarding.question import (
    prompt_line,
    read_open_question,
    topic_line,
)
from aibos_api.modules.onboarding.said import (
    InferredFact,
    Plan,
    SaidExtra,
    SetAside,
    asks_a_question,
    asks_more_than_one,
    chosen,
    claims_a_record,
    is_off_list,
    of_said,
    plan_by_start,
    shown_text,
)
from aibos_api.modules.onboarding.sessions import (
    Skip,
    get_session,
    pass_requirement,
    skip,
)
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.onboarding.status import (
    candidates_of,
    read_coverage,
    read_focus,
)
from aibos_api.modules.proposals import owner
from aibos_api.modules.proposals.owner import SaidFact, read_changes

_log = logging.getLogger("aibos_api.modules.onboarding")

TURN_DEADLINE_SECONDS = 90.0
# T230, T323: what one business's interview may spend in the rolling spend window:
# `run_turn` and `finish_turn` take it as `cap` (None: no cap, a script run), the route
# passes the settings' (`SETUP_DAILY_CAP_USD`, `LLM_SPEND_WINDOW_SECONDS`).
INTERVIEW_PURPOSES = (EXTRACT_PURPOSE, ASK_PURPOSE)
# A reply with this fallback is the turn of a chapter with nothing left to ask.
CHAPTER_DONE = "chapter_done"
# A reply with this fallback asks which date or which treatment (`prompts.FOLLOW_UPS`,
# T364): the screen has the words (`Catalog.clarify.*`), and no model was asked.
FOLLOW_UP = "follow_up"
# The reply streamer reads no more than this of the JSON.
MAX_RAW_CHARS = 8000
type SessionScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class TurnSink(Protocol):
    """Who hears the reply's text as it is written. The core never knows who."""

    async def partial(self, text: str) -> None: ...

    async def recorded(self, counts: InterviewRecorded) -> None:
        """The answer is written and committed (T224): counts only, once, before the
        question is asked; never called when the extraction failed."""


class TurnClosed(Exception):
    """The turn has an ending already (closed as interrupted): write nothing."""


class SetupCapReached(Exception):
    """The business's interview spend of the spend window has reached its cap: the
    turn is refused before any model call (`failure_code`: `budget_exhausted`)."""


class RefusedQuestion(Exception):
    """The question may not be shown (`code`): it claims a record (only rows may say
    that), asks more than one thing or nothing, is empty, or is about a requirement
    that is not a candidate (`off_list`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def failure_code(error: BaseException) -> str:
    """The stable code a failure ends a turn with. Never the error's text."""
    if isinstance(error, ProviderOverloaded):
        return "model_overloaded"
    if isinstance(error, ProviderTimeout):
        return "model_timeout"
    if isinstance(error, RateLimited):
        return "model_rate_limited"
    if isinstance(error, ModelRefused):
        return "model_refused"
    if isinstance(error, OutputTruncated):
        return "model_truncated"
    if isinstance(error, InvalidOutput):
        return "model_invalid_output"
    if isinstance(error, BudgetExceeded | SpendLimitReached | SetupCapReached):
        return "budget_exhausted"
    if isinstance(error, AuthenticationFailed):
        return "model_unavailable"
    if isinstance(error, LLMError):
        return "model_error"
    if isinstance(error, TimeoutError):
        return "turn_timeout"
    if isinstance(error, TurnClosed):
        return "interrupted"
    return "internal_error"


# --- the stream of the question -------------------------------------------------------


class AskStreamer:
    """Turns the growing JSON of the question into `partial` events: nothing until
    `asks` is complete (the next field began), then the text as it would be stored
    (`shown_text`), only when it grew by a twentieth or the JSON is whole. While there
    are candidates, nothing is sent until the text holds its question mark, so a reply
    with no question (refused `no_question`) never flashes on the screen. A pick outside
    the candidates, a text that says it recorded something, or one that asks a second
    question stops for good: it is never sent, not even in part.

    THE LAST PARTIAL IS THE STORED TEXT. The throttle can hold back the end of the
    text (the recording of 2026-12-05: "...שלא תחוי" was the last thing heard, the
    final delta "ב?\"}" grew it by two characters), so once the question was accepted,
    `finish` sends the stored text if the stream has not sent exactly that."""

    def __init__(self, sink: TurnSink, candidates: Sequence[str] = ()) -> None:
        self._sink = sink
        self._candidates = tuple(candidates)
        self._raw = ""
        self._sent = ""
        self._seen = 0
        self._stopped = False

    async def on_text(self, piece: str) -> None:
        if self._stopped:
            return
        self._raw += piece
        if len(self._raw) > MAX_RAW_CHARS:
            self._stopped = True
            return
        try:
            found = from_json(self._raw.encode(), allow_partial="trailing-strings")
        except ValueError:
            return
        if not isinstance(found, dict) or not isinstance(found.get("text"), str):
            return
        if is_off_list(str(found.get("asks")), self._candidates):
            self._stopped = True
            return
        text = cast(str, found["text"])
        if len(text) < self._seen + max(1, self._seen // 20) and not _whole(self._raw):
            return
        self._seen = len(text)
        shown = shown_text(text)
        if claims_a_record(shown) or asks_more_than_one(shown):
            self._stopped = True
            return
        if self._candidates and not asks_a_question(shown):
            return  # held: a reply with no question is refused, never shown
        if shown and shown != self._sent:
            self._sent = shown
            await self._sink.partial(shown)

    async def finish(self, stored: str) -> None:
        """The accepted question, as stored: sent unless it was the last partial."""
        if stored != self._sent:
            self._sent = stored
            await self._sink.partial(stored)


def _whole(raw: str) -> bool:
    """The JSON is complete: no more text can come."""
    try:
        from_json(raw.encode())
    except ValueError:
        return False
    return True


# --- the turn -------------------------------------------------------------------------


@dataclass
class _Done:
    """What the write transaction committed: listed on the ending, whatever follows."""

    change_ids: list[uuid.UUID] = field(default_factory=list)
    none_ids: list[uuid.UUID] = field(default_factory=list)
    suggestion_ids: list[uuid.UUID] = field(default_factory=list)
    # The topics the owner set aside that the write kept on the session (T234, v2
    # only: a v1 plan has none). Never a Brain row.
    set_aside: list[SetAside] = field(default_factory=list)
    refused: int = 0
    # Day copies a waiting value stood in the way of (T236 A4, v2 only).
    blocked: tuple[Blocked, ...] = ()
    # What the next question must ask about, in the owner's place of a catalog question
    # (T364, v1 only: `prompts.FOLLOW_UPS`).
    follow_ups: frozenset[str] = frozenset()
    # Which details were not recorded, and why (T370).
    left_out: list[LeftOut] = field(default_factory=list)
    # The Brain rows those changes wrote (a week is one change of several rows): what
    # the finished turn lists as `changes`.
    rows: int = 0

    def counts(self) -> InterviewRecorded:
        return InterviewRecorded(
            changes=self.rows,
            nones=len(self.none_ids),
            suggestions=len(self.suggestion_ids),
            refused=self.refused,
        )

    def ending(
        self,
        *,
        body: str | None = None,
        asked: str | None = None,
        failure_code: str | None = None,
        fallback: str | None = None,
        panel: PanelOut | None = None,
        panel_dropped: str | None = None,
    ) -> Ending:
        """At most 50 ids of each (the table's bound): a message rarely says more."""
        return Ending(
            body=body,
            asked=asked,
            failure_code=failure_code,
            fallback=fallback,
            panel=panel,
            panel_dropped=panel_dropped,
            change_ids=tuple(self.change_ids[:50]),
            none_ids=tuple(self.none_ids[:50]),
            suggestion_ids=tuple(self.suggestion_ids[:50]),
            refused=self.refused,
            left_out=tuple(merged(self.left_out)),
        )


async def _context(
    scope: SessionScope, turn: BegunTurn, cap: SpendCap | None
) -> tuple[Brain, list[SaidNone], str | None, str | None, datetime.date]:
    """The Brain, the nones, the question the owner answers (as `prompt_line` words
    it), the follow-up when that is what was asked (T364), and today in the business's
    time zone, in one short transaction. Raises `TurnClosed` when the turn is not
    open and `SetupCapReached` when the business's interview spend of the spend window
    has reached the cap: then no model is asked."""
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
            session, turn.business_id, last, panel=False
        )
        today = await today_of(session, turn.business_id)
    asked = None if question is None else question.requirement
    if question is None and last is not None:
        asked = last.asked  # a follow-up asked where the chapter has nothing left
    follow_up = asked if asked in FOLLOW_UPS else None
    line = prompt_line(question) if follow_up is None else topic_line(follow_up)
    return brain, nones, line, follow_up, today


async def today_of(session: AsyncSession, business_id: uuid.UUID) -> datetime.date:
    """Today in the business's own time zone."""
    zone = business_zone(await read_time_zone(session, business_id))
    return utc_now().astimezone(zone).date()


def utc_now() -> datetime.datetime:
    """The clock a date with no year is read against (a test sets its own)."""
    return datetime.datetime.now(datetime.UTC)


async def _write(scope: SessionScope, turn: BegunTurn, said: Plan, done: _Done) -> None:
    """(d): everything the answer gives, in one transaction under the interview lock,
    and only while the turn is open. `done` is filled only once it committed."""
    found = _Done(refused=said.refused, left_out=list(said.left_out))
    inferred: list[InferredFact] = list(said.inferred)
    async with scope() as session:
        await messages.lock(session, turn.business_id)
        rows = await messages.read_rows(session, turn.business_id)
        if not messages.is_open(rows, turn.turn):
            raise TurnClosed
        partial_days = said.partial_days or (
            bool(said.changes) and await _takes_part_days(session, turn.business_id)
        )
        for change in said.changes:
            result = await owner.say_facts(
                session,
                turn.business_id,
                [SaidFact(f.kind, f.fields, f.quote) for f in change],
                partial_days=partial_days,
            )
            if result.change_id is not None:
                found.change_ids.append(result.change_id)
            found.refused += len(result.refused)
            found.left_out += [of_said(change[i], "unclear") for i in result.refused]
            inferred += [
                InferredFact(change[i].kind, change[i].fields)
                for i in result.incomplete
            ]
        for none in said.nones:
            try:
                written = await owner.say_none(
                    session, turn.business_id, none.target, none.quote
                )
            except AppError:  # a bad quote, a value the Brain has, a gone entry
                found.refused += 1
                found.left_out.append(
                    left_out(
                        none.target.kind,
                        None,
                        () if none.target.field is None else (none.target.field,),
                        "unclear",
                    )
                )
                continue
            if written.created:
                found.none_ids.append(written.none.id)
        await _write_one_offs(session, turn, said, found, inferred)
        if inferred:
            suggested = await suggest_inferred(
                session, turn.business_id, inferred, turn.text
            )
            found.suggestion_ids += suggested.added
            found.refused += suggested.refused
            found.left_out += [of_said(one, "unclear") for one in suggested.left]
        if said.later:  # T370: after this turn's own facts
            waiting = await suggest_later(
                session, turn.business_id, said.later, turn.text
            )
            found.suggestion_ids += waiting.added
            found.refused += waiting.refused
            found.left_out += [of_said(one, "later") for one in waiting.left]
        if said.day_copies:  # T236: after this turn's own facts
            copied = await suggest_day_copies(
                session, turn.business_id, said.day_copies, turn.text
            )
            found.suggestion_ids += copied.added
            found.refused += copied.refused
            found.left_out += [
                left_out(EntryKind.HOURS, WEEKDAYS[day], (), "unclear")
                for day in copied.left
            ]
            found.blocked = copied.blocked
        if said.set_aside:
            found.set_aside = await _set_aside(session, turn, said.set_aside, found)
        found.rows = len(
            await read_changes(session, turn.business_id, found.change_ids)
        )
    done.rows = found.rows
    done.set_aside = found.set_aside
    done.change_ids, done.none_ids = found.change_ids, found.none_ids
    done.suggestion_ids, done.refused = found.suggestion_ids, found.refused
    done.blocked = found.blocked
    done.follow_ups = found.follow_ups
    done.left_out = found.left_out


async def _takes_part_days(session: AsyncSession, business_id: uuid.UUID) -> bool:
    """T370: "בחמישי סוגרים עכשיו ב-18:00" changes a day the Brain has. In the last two
    chapters, and in every chapter once the business was published, nothing asks for the
    missing half, so the write completes it. Before that a chapter that asks still
    asks."""
    setup = await get_session(session, business_id)
    return setup.chapter in (Chapter.REVIEW, Chapter.READY) or await has_event(
        session, business_id, AuditAction.SNAPSHOT_PUBLISHED
    )


async def _write_one_offs(
    session: AsyncSession,
    turn: BegunTurn,
    said: Plan,
    found: _Done,
    inferred: list[InferredFact],
) -> None:
    """The dated days and the extra charges (T364, `one_off.py`), after this turn's own
    facts, so a week or a treatment said in the same message is already there. What
    cannot be stored as it was said is left for the next question to ask."""
    if not (said.dates or said.extras or said.follow_ups):
        return
    refused, listed = said.refused, len(said.left_out)
    for day in said.dates:
        result = await owner.say_facts(
            session,
            turn.business_id,
            [SaidFact(day.kind, day.fields, day.quote)],
            dated_days=True,
        )
        if result.change_id is not None:
            found.change_ids.append(result.change_id)
        found.refused += len(result.refused) + len(result.incomplete)
        if result.refused or result.incomplete:
            found.left_out.append(of_said(day, "unclear"))
        if result.needs_day:
            one_off.ask_about(said, CLARIFY_DATE, of_said(day, "unclear"))
    if said.extras:
        await take_write_lock(session, turn.business_id)
    unsure: dict[str, list[SaidExtra]] = {}
    for extra in said.extras:
        held = await _descriptions(session, turn.business_id)
        name = one_off.treatment_of(extra.service, list(held), said.heard)
        if name is None:
            one_off.ask_about(said, CLARIFY_EXTRA, one_off.of_extra(extra, "unclear"))
            continue
        text, sure = one_off.with_extra(held[name], extra.words, name)
        if text is None:
            continue
        if not (sure and extra.sure):
            unsure.setdefault(name, []).append(extra)
            continue
        result = await owner.say_facts(
            session,
            turn.business_id,
            [
                SaidFact(
                    EntryKind.SERVICE, {"name": name, "description": text}, extra.quote
                )
            ],
        )
        if result.change_id is not None:
            found.change_ids.append(result.change_id)
        found.refused += len(result.refused)
        if result.refused:
            found.left_out.append(one_off.of_extra(extra, "unclear"))
    # One suggestion for a treatment, over what was just written: a suggestion is the
    # whole description, so two would undo each other.
    held = await _descriptions(session, turn.business_id) if unsure else {}
    for name, extras in unsure.items():
        whole = held[name]
        for extra in extras:
            whole = one_off.with_extra(whole, extra.words, name)[0] or whole
        if whole != held[name]:
            inferred.append(
                InferredFact(EntryKind.SERVICE, {"name": name, "description": whole})
            )
    if len(said.follow_ups) > 1:  # one question is asked; the other is not silent
        found.refused += len(said.follow_ups) - 1
        asked = next(f for f in FOLLOW_UPS if f in said.follow_ups)
        found.left_out += [one for f, one in said.unasked.items() if f != asked]
    found.refused += said.refused - refused
    found.left_out += said.left_out[listed:]
    found.follow_ups = frozenset(said.follow_ups)


async def _descriptions(
    session: AsyncSession, business_id: uuid.UUID
) -> dict[str, str | None]:
    services = await read_entries(session, business_id, EntryKind.SERVICE)
    return {s.name: s.description for s in cast(list[ServiceEntry], services)}


async def _set_aside(
    session: AsyncSession, turn: BegunTurn, items: Sequence[SetAside], found: _Done
) -> list[SetAside]:
    """T234, design 4.3: keep on the session what the owner declined or put off, inside
    the turn's one write transaction, after its facts, nones and suggestions. Judged
    HERE, with those in: only a requirement that is still missing and in neither list
    it would go into. An optional one that was declined is passed (and leaves
    `skipped` in the same statement); a critical one, and every "later", is put off
    (`skip` writes nothing for one already passed). Writes no Brain row, no none and no
    suggestion. Returns what it wrote; a refusal of the writer is counted and the turn
    goes on."""
    covered = await read_coverage(session, turn.business_id)
    missing = {r.id for r in covered.requirements if r.status == Status.MISSING}
    setup = await get_session(session, turn.business_id)
    written: list[SetAside] = []
    for item in items:
        if item.requirement not in missing or item.requirement in setup.passed:
            continue
        passing = item.why == "declined" and not item.critical
        if not passing and item.requirement in setup.skipped:
            continue
        try:
            data = Skip(requirement=item.requirement)
        except ValidationError:  # an id of another template: dropped, never fatal
            found.refused += 1
            continue
        # the audit event says it came from the chat, not from the owner's click
        origin: dict[str, AuditValue] = {"source": "interview_turn", "turn": turn.turn}
        try:
            setup = await (
                pass_requirement(session, turn.business_id, data, origin=origin)
                if passing
                else skip(session, turn.business_id, data, origin=origin)
            )
        except AppError:  # not a requirement the setup passes: counted, not fatal
            found.refused += 1
            continue
        written.append(item)
    return written


async def _write_whole(
    scope: SessionScope, turn: BegunTurn, said: Plan, done: _Done
) -> None:
    """`_write`, never cut half way: a cancel (the app shutting down) waits for the
    transaction to commit or roll back, so `done` says what the database holds, and
    then goes on. The deadline is checked before, never during (code m2)."""
    task = asyncio.ensure_future(_write(scope, turn, said, done))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # retrieved: the cancel is what ends the turn
        raise


# The catalog's group of each kind of entry: what a turn that touched the kind follows
# up first.
GROUP_OF: dict[EntryKind, str] = {
    EntryKind.LOCATION: "business",
    EntryKind.HOURS: "hours",
    EntryKind.SERVICE: "services",
    EntryKind.EMPLOYEE: "staff",
    EntryKind.POLICY: "policies",
    EntryKind.FAQ: "policies",
    EntryKind.PREFERENCES: "preferences",
}


def touched(said: Plan) -> frozenset[str]:
    """The groups this answer was about: what it stated, said there is none of, or
    gave as a fact to suggest, whatever became of it."""
    kinds = {f.kind for change in said.changes for f in change}
    kinds |= {n.target.kind for n in said.nones} | {f.kind for f in said.inferred}
    kinds |= {f.kind for f in said.dates} | {f.kind for f in said.later}
    if said.extras:
        kinds.add(EntryKind.SERVICE)
    return frozenset(GROUP_OF[k] for k in kinds)


async def _next(
    scope: SessionScope, turn: BegunTurn, follow_up: frozenset[str]
) -> tuple[Brain, list[SaidNone], OnboardingState, list[Candidate]]:
    """(e): the Brain as it is now and what to ask next: first what follows up what
    the owner just talked about (a service just named, then its price)."""
    async with scope() as session:
        found = await read_coverage(session, turn.business_id, follow_up)
        setup = await get_session(session, turn.business_id)
        brain = await read_brain(session, turn.business_id)
        nones = await read_nones(session, turn.business_id)
        focus = await read_focus(session, turn.business_id, setup)
    picks = candidates_of(found.candidates, setup, focus=focus)
    return brain, nones, setup.state, picks


@dataclass(frozen=True)
class _Asking:
    """What the question is asked from, once the answer is recorded."""

    request: LLMRequest
    candidates: tuple[str, ...]


async def _extract(
    scope: SessionScope, port: SinkBinder, turn: BegunTurn, cap: SpendCap | None
) -> Plan:
    """(b) and (c): read and extract; what code makes of it."""
    brain, nones, last_question, follow_up, today = await _context(scope, turn, cap)
    extracted = await port.complete(
        extract_request(
            brain, nones, last_question, turn.text, business_id=turn.business_id
        )
    )
    extraction, later_days = one_off.without_later_days(
        cast(ExtractionV10, extracted.parsed), turn.text, today
    )
    facts = one_off.without_one_offs(extraction, turn.text, today, answering=follow_up)
    said = plan_by_start(
        extraction.model_copy(update={"facts": facts}), turn.text, brain, today
    )
    said.refused += len(later_days)
    said.left_out += later_days
    return one_off.add(
        said,
        extraction,
        turn.text,
        today,
        answering=follow_up,
        last_question=last_question,
    )


async def _asking(
    scope: SessionScope, turn: BegunTurn, said: Plan, done: _Done
) -> _Asking:
    """(e): what to ask next, once the answer is in. What was not recorded (refused,
    hedged) is not told: the screen says it, and the question never asks to repeat."""
    brain, nones, state, picks = await _next(scope, turn, touched(said))
    recorded = Recorded(
        facts=len(done.change_ids),
        nones=len(done.none_ids),
        waiting=len(done.suggestion_ids),
    )
    request = ask_request(
        brain,
        nones,
        state.value,
        picks,
        recorded,
        turn.text,
        business_id=turn.business_id,
        opens_turn=False,  # the extraction call came first (T323)
    )
    return _Asking(request, tuple(c.id for c in picks))


async def _question(
    port: SinkBinder, asking: _Asking, sink: TurnSink | None, done: _Done
) -> Ending:
    """(f): the question, or `RefusedQuestion` when its text may not be shown."""
    streamer = None if sink is None else AskStreamer(sink, asking.candidates)
    if streamer is None:
        response = await port.complete(asking.request)
    else:
        response = await port.stream(asking.request, streamer.on_text)
    asked = cast(Asked, response.parsed)
    text = shown_text(asked.text)
    if not text:
        raise RefusedQuestion("empty")
    if claims_a_record(text):
        raise RefusedQuestion("claims_a_record")
    if asks_more_than_one(text):
        raise RefusedQuestion("two_questions")
    if asking.candidates and not asks_a_question(text):
        raise RefusedQuestion("no_question")
    if is_off_list(asked.asks, asking.candidates):
        raise RefusedQuestion("off_list")
    if streamer is not None:
        await streamer.finish(text)
    requirement = chosen(asked, list(asking.candidates))
    kept = check(
        asked.panel,
        None if requirement is None else salon_catalog().requirement(requirement),
    )
    if kept.code is not None:
        _log_panel(kept, requirement)
    return done.ending(
        body=text, asked=requirement, panel=kept.panel, panel_dropped=kept.code
    )


def _log_panel(kept: Checked, requirement: str | None) -> None:
    """A panel or an option code refused: the code, the requirement and how many
    options went. Never the model's words."""
    _log.info(
        "interview panel dropped",
        extra={
            "fields": {
                "code": kept.code,
                "requirement": requirement,
                "count": kept.dropped,
            }
        },
    )


def _fallback_code(error: BaseException) -> str:
    if isinstance(error, RefusedQuestion):
        return error.code
    return failure_code(error)


async def finish_turn(
    scope: SessionScope,
    llm: SinkBinder,
    turn: BegunTurn,
    *,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    cap: SpendCap | None,
) -> InterviewTurn:
    """Answer a claimed turn and store its ending; returns the turn as stored. Never
    raises for a failure of the model or of our own code. Before the answer is
    recorded, a failure ends the turn `turn_failed` with a code. After it, the question
    cannot fail the turn: a question that is refused or does not come (a claim of a
    record, two questions, invalid output, a provider error, the deadline) ends it
    `replied` with a `fallback` code, no text and the first candidate as `asked`.
    A cancellation (shutdown) closes it as `interrupted` and is re-raised."""
    done = _Done()
    port = llm.with_sinks([*persisting_sinks(scope), *extra_sinks])
    loop = asyncio.get_running_loop()
    ends_at = loop.time() + deadline_seconds
    try:
        async with asyncio.timeout_at(ends_at):
            said = await _extract(scope, port, turn, cap)
        if loop.time() >= ends_at:
            raise TimeoutError
        await _write_whole(scope, turn, said, done)
        if sink is not None:
            await sink.recorded(done.counts())
        follow_up = next((f for f in FOLLOW_UPS if f in done.follow_ups), None)
        if follow_up is not None:
            # T364: which date, or which treatment. The screen has the question's words,
            # so no model is asked.
            return await append_ending(
                scope, turn, done.ending(asked=follow_up, fallback=FOLLOW_UP)
            )
        async with asyncio.timeout_at(ends_at):
            asking = await _asking(scope, turn, said, done)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.ending(failure_code="interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - every failure becomes a code
        code = failure_code(error)
        _warn("interview turn failed", turn, error, code)
        return await append_ending(scope, turn, done.ending(failure_code=code))
    try:
        if not asking.candidates:
            # D3 (T224): the chapter is done, so nothing is asked and no model text
            # is made; the screen shows the chapter's end card.
            ending = done.ending(fallback=CHAPTER_DONE)
        else:
            async with asyncio.timeout_at(ends_at):
                ending = await _question(port, asking, sink, done)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, done.ending(failure_code="interrupted"))
        )
        raise
    except Exception as error:  # noqa: BLE001 - the answer is in: fall back
        code = _fallback_code(error)
        _warn("interview question refused", turn, error, code)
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
        _warn("interview reply could not be stored", turn, error, "internal_error")
        return await append_ending(
            scope, turn, done.ending(failure_code="internal_error")
        )


def _warn(what: str, turn: BegunTurn, error: BaseException, code: str) -> None:
    """The class name and the code only: an error's text can hold the owner's words."""
    _log.warning(
        what,
        extra={
            "fields": {
                "code": code,
                "error": type(error).__name__,
                "business_id": str(turn.business_id),
                "turn": turn.turn,
            }
        },
    )


async def run_turn(
    scope: SessionScope,
    llm: SinkBinder,
    business_id: uuid.UUID,
    message_key: uuid.UUID,
    owner_text: str,
    *,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    cap: SpendCap | None,
) -> InterviewTurn:
    """Claim and answer one owner's message with no HTTP in between (the tests, the
    recording, the evals). The claim's refusals are raised as `AppError`s."""
    async with scope() as session:
        begun = await begin_turn(session, business_id, message_key, owner_text)
    if begun.stored is not None:
        return begun.stored
    return await finish_turn(
        scope,
        llm,
        begun,
        deadline_seconds=deadline_seconds,
        sink=sink,
        extra_sinks=extra_sinks,
        cap=cap,
    )


# --- shared with the v2 turn (`agent.py`, T233 step 5) --------------------------------
# The v2 turn reuses these unchanged; the aliases only give it names to import.
Done = _Done
write_whole = _write_whole
warn = _warn
log_panel = _log_panel
