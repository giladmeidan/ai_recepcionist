"""One turn, end to end: `finish_turn` and `run_turn` (T105 decisions 1, 4 and 5).

A turn is short transactions with NO model call inside one: (a) claim and store the
customer message (`begin_turn`); (b) one per tool call (`loop.run_tool_call`); (c) the
ending, written by `append_ending`. In between, the model works while no connection is
checked out: the context is read in one short scope, each call goes through `LLMPort`,
and its cost row is written by the port's own sink, in its own scope, even if this task
is cancelled.

The core takes a SCOPE, not a user: a function that returns a fresh async session in its
own transaction (`llm.SessionScope`). A route builds it from the caller's verified user
(`identity`), a test from a test user; the core never sees a token. No code here uses
the service role. The tools get the session of their transaction, never the scope.

What is stored is what is true. Whatever happens (a provider error, a refusal, invalid
output, the deadline, a bug, too many steps, a reply that claims an action no tool
confirmed), the turn ends with a `turn_failed` event holding a stable code, the
customer's message and any completed action stay, and the chat is free again. An
exception's text is never stored, streamed or logged: only its class name.

The loop of model calls and tool calls, and the rule that no success is claimed without
a row, are in `loop.py`, and so is the streaming of the text (`ReplyStreamer`): with a
`TurnSink` the model is asked through `stream()`, and only text that the stored reply
may also say goes out. The events and the way to the browser are in `events.py`; the
route that runs a turn in a task of its own is `router.py`.

OUR OWN DIARY (T352). A calendar that knows people is the turn's only where she can use
it: the second receptionist does not, and one whose rules cannot be read is none at all
(she takes a message). Its rules are read once, before the prompt.

A MOVE OR A CANCELLATION (T353). On our own diary, for a chat with a contact: first, is
the message a yes to the change her last reply asked about? Then code makes it and words
the whole reply; no model is asked. Else the contact's appointments are read from the
diary as they stand now. Where one is ahead and she may book, the turn shows the change
tool and that list, which takes the place of the earlier bookings; either way an
appointment the diary no longer shows is not listed, and known to no guard.

A RETURNING CUSTOMER (T324, ADR-037). For a conversation whose own row names a contact,
the context's short read also takes that contact's upcoming bookings from its other
chats (`tools.upcoming_bookings`); `earlier.py` checks them against the calendar with no
transaction open (once per chat, kept with it) and the prompt lists them in the last
message. A playground or simulation chat has no contact: no read and no calendar call.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.billing.usage import (
    RECEPTIONIST_TURN,
    SOURCE_CONVERSATION_TURN,
    record_chat_usage,
)
from aibos_api.modules.llm import (
    AuthenticationFailed,
    BudgetExceeded,
    CallSink,
    InvalidOutput,
    LLMError,
    ModelRefused,
    OutputTruncated,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    SinkBinder,
    SpendLimitReached,
    persisting_sinks,
)
from aibos_api.modules.receptionist.booking_words import (
    Known,
    Slot,
    slot_of,
    slots_in,
    starts_then,
)
from aibos_api.modules.receptionist.change_words import Changes
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    EventRow,
    OnFailure,
    SessionScope,
    TurnFailure,
    append_ending,
    begin_turn,
    chat_snapshot,
    is_open,
    read_events,
    turn_views,
    without_retried,
)
from aibos_api.modules.receptionist.earlier import (
    Earlier,
    checked_against_calendar,
    heard_of,
    stored_checks,
)
from aibos_api.modules.receptionist.events import TurnSink
from aibos_api.modules.receptionist.language_check import tongue_of
from aibos_api.modules.receptionist.language_lines import Speech
from aibos_api.modules.receptionist.loop import (
    DOUBTFUL_WRITES,
    UNCONFIRMED,
    Surroundings,
    TooManySteps,
    TurnClosed,
    UnconfirmedAction,
    book_it_now,
    confirm_pending_change,
    converse,
    listed_appointments,
    newest_proposal,
    says_no,
    summary_agreed,
)
from aibos_api.modules.receptionist.models import (
    FactView,
    FailureCode,
    Inbound,
    StoredReply,
    TextPart,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import build_prompt
from aibos_api.modules.receptionist.replies import build_reply
from aibos_api.modules.receptionist.simple import SimpleSettings, answer_simply
from aibos_api.modules.receptionist.summary_turn import SummaryTurn, times_of
from aibos_api.modules.receptionist.summary_turn import book_it_now as book_the_summary
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.snapshots.service import PinnedSnapshot
from aibos_api.modules.tools import (
    CARD_ANSWERS,
    PERMISSION_BOOK,
    BookingCheck,
    CalendarError,
    CalendarPort,
    DiaryRecord,
    EarlierBooking,
    LookedTime,
    PeopleRules,
    PresentAppointments,
    Upcoming,
    agreed_time,
    chat_permissions,
    holds_summary,
    knows_people,
    looked_times,
    team_names,
    upcoming_bookings,
)

_log = logging.getLogger("aibos_api.modules.receptionist")

_DECLINES = frozenset(no.casefold() for _, no in CARD_ANSWERS.values())
# The `action` results that say an appointment was changed (T353).
_CHANGED_RESULTS = frozenset({"moved", "cancelled"})
# The whole turn after the claim, model included (decision 4). Beyond it the turn ends
# `turn_timeout`.
TURN_DEADLINE_SECONDS = 90.0
type Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def failure_code(error: BaseException) -> FailureCode:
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
    if isinstance(error, BudgetExceeded | SpendLimitReached):
        return "budget_exhausted"
    if isinstance(error, AuthenticationFailed):
        return "model_unavailable"
    if isinstance(error, LLMError):
        # Unavailable, rejected, a missing recording, an empty script: the provider
        # side.
        return "model_error"
    if isinstance(error, TimeoutError):
        return "turn_timeout"
    if isinstance(error, TooManySteps):
        return "too_many_steps"
    if isinstance(error, UnconfirmedAction):
        return "unconfirmed_action"
    if isinstance(error, TurnClosed):
        return "interrupted"
    return "internal_error"


def may_pass(error: BaseException) -> bool:
    """Is it a fault that may pass by itself, so that the same message can be tried
    again later (T381)? The model's provider overloaded, slow, limiting us, refusing
    the key or not reachable, and the turn's own deadline. A refused request, a missing
    recording, an empty script and a reached spending limit are not."""
    return isinstance(
        error,
        ProviderOverloaded
        | ProviderTimeout
        | RateLimited
        | AuthenticationFailed
        | ProviderUnavailable
        | TimeoutError,
    )


@dataclass(frozen=True)
class TurnContext:
    """What a turn reads before the model: the pinned snapshot, the turns before this
    one, and (T324) the contact's upcoming bookings from other chats with the chat's
    stored read-back of them (`earlier.py`)."""

    snapshot: PinnedSnapshot
    history: list[TurnView]
    upcoming: Upcoming = field(default_factory=Upcoming)
    stored: dict[uuid.UUID, BookingCheck] | None = None
    rows: Sequence[EventRow] = ()  # the chat's events, as `history` was read from them


async def read_context(
    scope: SessionScope,
    turn: BegunTurn,
    *,
    now: datetime,
    as_job: bool = False,
    in_diary: bool = False,
) -> TurnContext:
    """The pinned snapshot and the turns before this one, in one short transaction, and
    in the same one, for a conversation with a contact, that contact's upcoming bookings
    made in its other chats (ADR-037 decision 2: by the conversation, in the turn's own
    scope; `now` is the turn's clock; `in_diary`: it books in our own diary). Raises
    `TurnClosed` when the turn is not open (S3): its own customer message is not there
    (the member was removed after the claim) or it has an ending already. Then no
    model is asked."""
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(rows, turn.turn):
            raise TurnClosed
        snapshot = await chat_snapshot(
            session,
            turn.business_id,
            turn.snapshot_id,
            channel=turn.channel,
            as_job=as_job,
        )
        upcoming = Upcoming()
        if turn.contact_id is not None:
            upcoming = await upcoming_bookings(
                session,
                turn.business_id,
                turn.conversation_id,
                turn.contact_id,
                now,
                in_diary=in_diary,
            )
    rows = without_retried(rows)  # T381: a try that is repeated never happened
    return TurnContext(
        snapshot,
        [v for v in turn_views(rows) if v.turn < turn.turn],
        upcoming,
        stored_checks(rows),
        rows,
    )


def known_bookings(
    history: Sequence[TurnView], earlier: Sequence[EarlierBooking], zone: ZoneInfo
) -> Known:
    """What the customer already has, for the guard on booking words (`booking_words`):
    the slots of her upcoming bookings from other chats (the stated start and the row's
    own), the slots her own `booked` replies of this chat named, whether a booking was
    made in this chat and whether a look at the calendar came after the last one, and
    whether a booking tried since the last one made has an unknown result (T330)."""
    slots = [
        slot_of(start.astimezone(zone))
        for b in earlier
        for start in (b.start, b.booked_start)
    ]
    mine: list[Slot] = []  # named by her own `booked` replies
    own = False
    last_booked = 0
    for view in history:
        # T352: the salon cancelled or changed what this chat booked, so her earlier
        # words about it back nothing.
        if any(f.error == "booking_changed" for f in view.failed):
            mine, own = [], False
        if not any(a.tool == "create_booking" for a in view.actions):
            continue
        own, last_booked = True, view.turn
        if view.reply is not None and view.reply.outcome == "booked":
            for part in view.reply.parts:
                if isinstance(part, TextPart):
                    mine += slots_in(part.text)
    looked = own and any(v.reads for v in history if v.turn > last_booked)
    unknown = any(
        f.error == UNCONFIRMED
        for v in history
        if v.turn > last_booked
        for f in v.failed
    )
    return Known((*slots, *mine), own, looked, unknown)


def as_the_diary_has_it(
    earlier: Earlier, upcoming: Upcoming, present: PresentAppointments
) -> Earlier:
    """The earlier bookings of our own diary as it has them now (T353): one it no longer
    shows as booked and ahead is not listed, and one that moved is stated where it
    stands. The chat's stored read-back of them may be older than a change. A booking of
    another calendar is as it was read."""
    of_diary = {r.booking_id for r in upcoming.rows if r.provider == "diary"}
    stands = {a.booking_id: a.start for a in present.items}
    listed: list[EarlierBooking] = []
    for booking in earlier.bookings:
        if booking.booking_id in stands:
            start = stands[booking.booking_id]
            booking = replace(booking, start=start, held=True)
        elif booking.booking_id in of_diary and not present.more:
            continue
        listed.append(booking)
    return replace(earlier, bookings=tuple(listed))


def changes_known(
    known: Known,
    present: PresentAppointments | None,
    history: Sequence[TurnView],
    others: Sequence[EarlierBooking],
    zone: ZoneInfo,
    *,
    made_here: bool = False,
) -> tuple[Known, Changes]:
    """What the two guards on her words know on our own diary (T353). Words about a
    booking are backed only by an appointment that stands now or has just passed (and
    `others`, bookings of another calendar): not by one that was cancelled or moved
    away. `made_here`: one of `others` was booked in this chat (T354). Words of a change
    are backed by what this chat changed and by what the diary shows. `present` None (no
    contact, or the diary cannot say): the chat's own record only."""
    made = frozenset(a.result for v in history for a in v.actions) & _CHANGED_RESULTS
    if present is None:
        return known, Changes(made=made)
    stands = tuple(slot_of(a.start.astimezone(zone)) for a in present.items)
    kept = stands
    if not present.more:
        passed = tuple(slot_of(start.astimezone(zone)) for start in present.passed)
        kept = (
            *stands,
            *passed,
            *(slot_of(b.start.astimezone(zone)) for b in others),
        )
        known = replace(
            known,
            slots=(
                *(
                    slot
                    for slot in known.slots
                    if any(
                        slot.time == s.time
                        and slot.weekday in (None, s.weekday)
                        and slot.date in (None, s.date)
                        for s in kept
                    )
                ),
                *stands,
                *passed,
            ),
            own=known.own and bool(present.items or present.passed or made_here),
        )
    return known, Changes(
        made=made,
        gone=bool(present.gone),
        moved=any(
            a.booked_start is not None and a.booked_start != a.start
            for a in present.items
        ),
        stands=stands,
        placed=() if present.more else kept,
    )


def said_yes_to(
    document: SnapshotDocument,
    context: TurnContext,
    turn: BegunTurn,
    looked: Sequence[LookedTime],
    known: Known,
    now: datetime,
) -> LookedTime | None:
    """The time her last reply asked to book, when the customer's message is a yes to
    it (`tools.agreed_time`, our own diary only). None where that time is booked
    already: her reply said so, a turn after it made the booking, or one of the
    customer's bookings (`known`) starts then."""
    said = [n for n, view in enumerate(context.history) if view.reply is not None]
    if not said:
        return None
    last = context.history[said[-1]]
    assert last.reply is not None
    after = context.history[said[-1] + 1 :]
    if last.reply.outcome == "booked" or any(
        a.tool == "create_booking" for view in after for a in view.actions
    ):
        return None
    zone = ZoneInfo(document.business.time_zone)
    agreed = agreed_time(
        "\n".join(p.text for p in last.reply.parts if isinstance(p, TextPart)),
        turn.text,
        [view.customer_text for view in after],
        looked,
        today=now.astimezone(zone).date(),
        services={s.id: s.name for s in document.services},
        business_name=document.business.name,
    )
    if agreed is None:
        return None
    booked = starts_then(known.slots, agreed.start.astimezone(zone))
    return None if booked else agreed


def summary_open(history: Sequence[TurnView], message: str) -> bool:
    """Did her last reply end with the booking summary code writes, and is the
    customer's message something else than its "no"? Our own diary only."""
    last = next((v.reply for v in reversed(history) if v.reply is not None), None)
    if last is None or message.strip().casefold() in _DECLINES:
        return False
    return any(isinstance(p, TextPart) and holds_summary(p.text) for p in last.parts)


def summary_shown(history: Sequence[TurnView]) -> bool:
    """Did a reply of this chat end with a booking summary whose yes books it (T386)?"""
    return any(v.reply is not None and v.reply.card is not None for v in history)


async def _shown_with(scope: SessionScope, turn: BegunTurn) -> int | None:
    """The `seq` of the proposal this turn's reply ends with (T386): the next
    `create_booking` books that one, and no other."""
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    found = newest_proposal(rows)
    return found.seq if found is not None and found.turn == turn.turn else None


async def _usable(
    calendar: CalendarPort | None, simple: SimpleSettings | None
) -> tuple[CalendarPort | None, PeopleRules | None]:
    """The turn's calendar and, where it is the salon's own diary, its rules as they
    are now (T352 point 14). Any other calendar is as it was."""
    if not knows_people(calendar):
        return calendar, None
    if simple is not None:
        return None, None
    try:
        return calendar, await calendar.rules()
    except CalendarError:
        return None, None


async def _ask(
    scope: SessionScope,
    llm: SinkBinder,
    turn: BegunTurn,
    clock: Clock,
    permissions: frozenset[str] | None,
    sink: TurnSink | None,
    extra_sinks: Sequence[CallSink],
    calendar: CalendarPort | None,
    as_job: bool,
    extra_text: str | None,
    simple: SimpleSettings | None,
    deadline_seconds: float,
    diary: DiaryRecord | None,
) -> tuple[dict[str, object], list[FactView]]:
    """Everything between the claim and the ending: read, prompt, model and tools,
    reply. Returns the payload of a `reply` event and the entries its facts point at
    (read from the pinned snapshot, never stored). Raises whatever fails."""
    now = clock()
    context = await read_context(
        scope,
        turn,
        now=now,
        as_job=as_job,
        in_diary=simple is None and knows_people(calendar),
    )
    document = context.snapshot.document

    def allowed_with(found: CalendarPort | None) -> frozenset[str]:
        """What the pinned configuration allows, with the calendar there is. A caller
        may grant less (a channel that must not take messages), never more."""
        allowed = chat_permissions(document, found)
        return allowed if permissions is None else permissions & allowed

    # T353 point 6: a yes to the change she asked about is code's to make, with the
    # calendar as it is (also one that is no diary any more), before any model.
    if simple is None and turn.contact_id is not None:
        answered = await confirm_pending_change(
            scope,
            turn,
            allowed_with(calendar),
            Surroundings(document, clock, calendar),
        )
        if answered is not None:
            # A yes beside something unread is no yes: no fixed line to add here.
            reply = StoredReply(
                outcome="answered", parts=[TextPart(text=answered.text)], facts=[]
            )
            return reply.model_dump(mode="json"), []
    calendar, people = await _usable(calendar, simple)
    # The calendar, with no transaction open, only on the turns ADR-037 decision 3
    # names; never for a chat with no contact.
    earlier = await checked_against_calendar(
        scope, turn, context.upcoming, calendar, now, context.stored, diary
    )
    if earlier is None:
        raise TurnClosed
    granted = allowed_with(calendar)
    port = llm.with_sinks([*persisting_sinks(scope), *extra_sinks])
    if simple is not None:
        return await answer_simply(
            scope,
            port,
            turn,
            context.history,
            earlier,
            now=now,
            permissions=granted,
            sink=sink,
            world=Surroundings(document, clock, calendar),
            settings=simple,
            extra_text=extra_text,
            deadline_seconds=deadline_seconds,
        )
    zone = ZoneInfo(document.business.time_zone)
    present: PresentAppointments | None = None
    if people is not None and turn.contact_id is not None:
        present = await listed_appointments(
            scope, turn, granted, Surroundings(document, clock, calendar)
        )
    changing = bool(present and present.items and PERMISSION_BOOK in granted)
    others: tuple[EarlierBooking, ...] = ()
    gone = made_here = False
    if present is not None:
        of_diary = {
            r.booking_id for r in context.upcoming.rows if r.provider == "diary"
        }
        earlier = as_the_diary_has_it(earlier, context.upcoming, present)
        others = tuple(b for b in earlier.bookings if b.booking_id not in of_diary)
        made_here = any(
            r.own and r.booking_id in {b.booking_id for b in others}
            for r in context.upcoming.rows
        )
        # Nothing ahead, and this chat spoke of one that no longer stands: its own
        # booking, or one its earlier list held.
        heard = heard_of(context.rows)
        gone = not present.items and (
            any(g.own or g.booking_id in heard for g in present.gone)
            or any(
                r.booking_id in earlier.gone and (r.own or r.booking_id in heard)
                for r in context.upcoming.rows
                if r.provider != "diary"
            )
        )
    known = known_bookings(context.history, earlier.bookings, zone)
    changes = Changes()
    if people is not None:
        known, changes = changes_known(
            known, present, context.history, others, zone, made_here=made_here
        )
        changes = replace(
            changes,
            things=tuple(s.name for s in document.services),
            wide=changing,
            acted=any(view.actions for view in context.history),
        )
    looked: tuple[LookedTime, ...] = ()
    agreed = None
    if people is not None:
        looked = looked_times(
            read.model_dump(mode="json")
            for view in context.history
            for read in view.reads
        )
        agreed = (
            None
            if known.unknown
            else said_yes_to(document, context, turn, looked, known, now)
        )
    world = Surroundings(
        document,
        clock,
        calendar,
        appointments=present.items if present and changing else (),
    )
    # T386: where code writes the summary on a calendar that knows no people.
    sums: SummaryTurn | None = None
    if calendar is not None and people is None and PERMISSION_BOOK in granted:
        yes = summary_agreed(turn, context.rows, granted, world)
        sums = SummaryTurn(
            document,
            now,
            known,
            times_of([read for view in context.history for read in view.reads]),
            agreed=yes,
            left_open=yes is None
            and summary_open(context.history, turn.text)
            and not says_no(turn.text),
            saved=any(view.actions for view in context.history),
        )
    book_now = None
    if agreed is not None:
        book_now = book_it_now(agreed, {s.id: s.name for s in document.services})
    elif sums is not None and sums.agreed is not None:
        book_now = book_the_summary(sums.agreed)
    prompt = build_prompt(
        document,
        context.history,
        turn.text,
        now=now,
        calendar=calendar,
        phone_known=turn.contact_phone is not None,
        # Where the diary's list is shown, it holds the bookings of other calendars.
        earlier=others if changing else earlier.bookings,
        more_earlier=earlier.more,
        people=people,
        agreed=book_now,
        appointments=present.items if present and changing else (),
        more_appointments=bool(present and present.more),
        gone=gone,
        summary_shown=summary_shown(context.history),
    )
    customer_texts = [*(v.customer_text for v in context.history), turn.text]
    team = await team_names(calendar, now) if changing else None
    # T386: what names may stand in a reply beside the pinned version's.
    names = [
        turn.contact_name,
        *(name for b in earlier.bookings for name in (b.service_name, b.customer_name)),
        *(t.person for t in looked),
        *(team or ()),
    ]
    if present is not None:
        names += [n for a in present.items for n in (a.service, a.person, a.name)]
    answer = await converse(
        scope,
        port,
        turn,
        prompt,
        permissions=granted,
        sink=sink,
        world=replace(world, team=team),
        known=known,
        looked=looked,
        agreed=agreed,
        saved=any(view.actions for view in context.history),
        customer_texts=customer_texts,
        open_summary=people is not None
        and agreed is None
        and summary_open(context.history, turn.text),
        changes=changes,
        speech=Speech(
            tongue_of(document, customer_texts, names, prompt.language), document
        ),
        sums=sums,
    )
    reply, found = build_reply(answer.output, prompt.index)
    reply = reply.model_copy(update={"held_back": answer.held_back})
    if sums is not None and answer.ends_with_summary:
        reply = reply.model_copy(update={"card": await _shown_with(scope, turn)})
    if extra_text:
        # A line the channel adds after her words (T315: "I read written messages
        # only"): stored with the reply, so what the customer saw is what the log says.
        # Before them where they end with a summary (T353, T386): her reply must
        # end with it for the yes to be read.
        line = TextPart(text=extra_text)
        parts = (
            [line, *reply.parts] if answer.ends_with_summary else [*reply.parts, line]
        )
        reply = reply.model_copy(update={"parts": parts})
    return reply.model_dump(mode="json"), found


def _bill_turn(turn: BegunTurn) -> Callable[[AsyncSession], Awaitable[None]]:
    """The usage row of a completed turn (T453), written by `append_ending` in the
    transaction of the reply. One per conversation and turn number (the database allows
    one ending per turn), whatever channel the customer is on: she records a turn, never
    a channel's part. The owner's playground and a simulation record nothing."""

    async def record(session: AsyncSession) -> None:
        await record_chat_usage(
            session,
            turn.business_id,
            turn.conversation_id,
            RECEPTIONIST_TURN,
            1,
            SOURCE_CONVERSATION_TURN,
            f"{turn.conversation_id}:{turn.turn}",
        )

    return record


async def finish_turn(
    scope: SessionScope,
    llm: SinkBinder,
    turn: BegunTurn,
    *,
    clock: Clock = utc_now,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    permissions: frozenset[str] | None = None,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    calendar: CalendarPort | None = None,
    as_job: bool = False,
    extra_text: str | None = None,
    simple: SimpleSettings | None = None,
    on_failure: OnFailure | None = None,
    diary: DiaryRecord | None = None,
) -> TurnView:
    """Answer a claimed turn and store its ending. Returns the turn as stored, with the
    entries its facts point at (`facts_used`) when it replied. With a `sink` the model
    is streamed and the sink hears the text and the actions as they happen.
    `extra_sinks` hear every model call's record (a harness reads tokens, cost and
    latency per call there); they come after the one that writes `llm_calls`, which is
    always there. `as_job` is for a session scope of the job principal (T315): the
    pinned version is read without a member check. `extra_text` is a fixed line a
    channel adds after the reply. `permissions` None is what the pinned configuration
    allows; a set is what the caller grants, cut to that. `calendar` is the one behind
    booking, if any (none: booking is off at run time and she takes a message). `diary`
    is our own diary's record, to state an earlier booking by when the calendar cannot
    (T354: a pause, Google left or expired).
    `simple` makes it the second receptionist's turn (`simple.py`); none means v1.
    `on_failure` adds to a failed turn's ending, in its transaction (T381: a channel
    that tries again says so there); an `interrupted` one does not call it.

    Never raises for a failure of the model or of our own code: the turn ends
    `turn_failed` with a code. A cancellation (shutdown) closes the turn as
    `interrupted` and is re-raised. A turn that was closed as `interrupted` while the
    model worked keeps that ending: the late reply, and a late tool call, write
    nothing."""
    doubtful: list[str] = []
    DOUBTFUL_WRITES.set(doubtful)

    async def failed(code: str, retriable: bool) -> TurnView:
        more = None
        if on_failure is not None:
            failure = TurnFailure(code, retriable, bool(doubtful))
            more = partial(on_failure, failure=failure)
        return await append_ending(
            scope, turn, "turn_failed", {"code": code}, more=more
        )

    try:
        async with asyncio.timeout(deadline_seconds):
            payload, found = await _ask(
                scope,
                llm,
                turn,
                clock,
                permissions,
                sink,
                extra_sinks,
                calendar,
                as_job,
                extra_text,
                simple,
                deadline_seconds,
                diary,
            )
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, "turn_failed", {"code": "interrupted"})
        )
        raise
    except Exception as error:  # noqa: BLE001 - every failure becomes a code
        code = failure_code(error)
        # The class name only: the text of a provider or database error can hold the
        # customer's words or the salon's.
        _log.warning(
            "turn failed",
            extra={
                "fields": {
                    "code": code,
                    "error": type(error).__name__,
                    "business_id": str(turn.business_id),
                    "conversation_id": str(turn.conversation_id),
                    "turn": turn.turn,
                }
            },
        )
        return await failed(code, may_pass(error))
    try:
        stored = await append_ending(
            scope, turn, "reply", payload, also=_bill_turn(turn)
        )
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, "turn_failed", {"code": "interrupted"})
        )
        raise
    except Exception as error:  # noqa: BLE001 - the reply could not be stored
        # A reply the database refuses (or a database that blinked) must not leave the
        # chat busy for 120 s (review C3): close the turn with a code instead.
        _log.warning(
            "reply could not be stored",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(turn.business_id),
                    "conversation_id": str(turn.conversation_id),
                    "turn": turn.turn,
                }
            },
        )
        return await failed("internal_error", False)
    # Only a reply that is the stored ending: a late writer (closed as `interrupted`
    # meanwhile) gets what is true.
    if stored.state == "replied":
        return stored.model_copy(update={"facts_used": found})
    return stored


async def run_turn(
    scope: SessionScope,
    llm: SinkBinder,
    business_id: uuid.UUID,
    inbound: Inbound,
    *,
    clock: Clock = utc_now,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
    permissions: frozenset[str] | None = None,
    sink: TurnSink | None = None,
    extra_sinks: Sequence[CallSink] = (),
    calendar: CalendarPort | None = None,
    simple: SimpleSettings | None = None,
) -> TurnView:
    """Claim and answer one inbound message with no HTTP in between: the call T108's
    simulation and the tests make. The claim's refusals (`turn_in_progress`,
    `conversation_full`, `not_found`) are raised as `AppError`s."""
    async with scope() as session:
        begun = await begin_turn(session, business_id, inbound)
    if begun.stored is not None:
        return begun.stored
    return await finish_turn(
        scope,
        llm,
        begun,
        clock=clock,
        deadline_seconds=deadline_seconds,
        permissions=permissions,
        sink=sink,
        extra_sinks=extra_sinks,
        calendar=calendar,
        simple=simple,
    )
