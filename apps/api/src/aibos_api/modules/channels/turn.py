"""The worker's turn for a WhatsApp customer (T315 step 4; ADR-021 decisions 4 to 6,
ADR-023, ADR-031, ADR-032 decision 6): everything the job `channels.whatsapp_turn` does,
with every outside thing handed in (`TurnDeps`), so a test drives it with the fake port,
a scripted model, a fixed clock and no real wait. The worker (`aibos_workers.whatsapp`)
only builds the deps.

THE ROUND. For the contact the job names, until nothing is left (at most `MAX_ROUNDS`):

1. CLAIM, in ONE transaction that holds the CONTACT's lock (the webhook takes the same
   lock before it wakes the contact, so a message and its wake-up are never apart):
   - a chat whose last turn is still running (ADR-023's open-turn rule) is WAITED FOR; a
     dead one is closed as `interrupted`, which hands its messages back;
   - read what is unanswered (`inbox`); nothing: done;
   - the QUIET GAP: a reply starts when the customer has been quiet for
     `quiet_gap_seconds` (3), by the database's clock, so a burst is one turn; one who
     goes on writing is answered after `max_quiet_seconds` (20) all the same;
   - start or continue the chat, fold the messages into one text, apply the guards and
     write the turn's first event, with the folded provider ids in it. The lock is what
     makes two jobs for one contact take turns: the second finds nothing left.
   A WAIT (the quiet gap, a running turn) NEVER SLEEPS in the job: the worker is one
   process for every business, so the job schedules ITSELF again after the wait
   (`deps.defer`, one waiting job per contact, `JobQueuePort.enqueue_once`) and ends. A
   message that arrives during a turn is therefore taken by the next one, never lost and
   never taken twice;
2. ask the model (`receptionist.finish_turn`, as the job principal, no transaction open
   while it works) or, for the guards below, write the ending directly;
3. DELIVER (`deliver_turn`): render what the turn stored and send it, at most once
   (`outbox`).
After `MAX_ROUNDS` turns in one job the job schedules itself again at once, so one
chatty customer never keeps the worker from another business.

THE BLOCK (T321, ADR-043) comes FIRST, before the open-turn wait, the pause, the
protection decision and the non-text line: a contact with an open block is answered
nothing (no model, no tool, no line, no wait, no event of the chat), and one
`channel.message_skipped` with the code `contact_blocked` and the contact's id is
written when something waited. A turn already RUNNING when the block is placed finishes
and its one reply is sent (it was claimed before). What she wrote while blocked, or was
waiting when the block was placed, is never answered after an unblock, also through a
retry or `recover` (`channels.blocks`: the unanswered read leaves out what arrived
before her latest unblock). `recover` sends nothing to a blocked contact either.

THE PAUSE (T309, ADR-042), decided here and nowhere else: a WhatsApp chat is paused when
it has a `handoffs` row (the model's, the contact-limit line's or the owner's take-over)
and no `conversation_resumes` row. It is read under the contact's lock, after the
open-turn wait, the quiet gap and the choice of the chat and BEFORE every guard below:
the batch is taken as ONE silent closed turn with the code `paused` (no model call, no
fixed line, no cap or contact line, no apology, no audit), whatever it holds. The
handoff turn's own reply still goes out: that is the one time she tells the customer.
A paused chat is never left for a new one because of its 40 turns (silent records do
not end it, up to the log's own bound); it ends only when she has written nothing for
24 hours (the chat choice below), or when the owner resumes it. The 24 hours are
measured from the customer's last message: her silent `paused` records are events of
the chat and each restarts them. After a resume the chat is over: a message the job has
not claimed yet (it reads the pause under the contact's lock, after the resume) is
answered by her in a NEW chat on the live version, and one claimed before it is already
a silent record of the old chat. Nothing written during the pause is ever read by
her.

THE OWNER'S REPLIES (T309, ADR-042 decision 4): before each claim the job sends the
contact's staff replies that have no outbound row yet (`_staff_round`), oldest first,
each as one text, at most once (`outbox.send_staff_replies`). They are not hers: no
protection count, no turn, no model. Nothing goes ahead of a reply in flight, so the
job waits (like for a running turn) while any recent turn of the chat (not only the
last: a silent `paused` record can follow a handoff turn that is still sending) has
parts not all out (a reply goes between no two parts of hers), while an earlier staff
reply may still be sending, and while the last turn runs.

THE GUARDS, in the order they apply, each leaving a record:
- the 24-hour window: a message older than the window (a 7-day retry) is not answered
  and no model is asked: it is TAKEN ONCE, listed in the `sources` of the turn that
  finds it (or, when nothing else is waiting, of a closed record), with one audit event
  with a code; and nothing is SENT when a turn finishes past the window: an audit
  event, no message;
- the PROTECTION DECISION (T320, `protect.py`, plan section 3), from counts read under
  the contact's lock by the database's clock: the business's daily spend cap (Q2: no
  model call; the turn is written closed `budget_exhausted` and the fixed "not
  available" line goes out once per chat per day), this contact's own spend, outbound
  parts and replies in the roll (a closed turn `contact_budget`, `contact_parts` or
  `contact_cap`: no model call, and ONE polite line per roll, then silence), the same
  typed text again soon after a reply (a silent closed turn `duplicate`), and too many
  turns in the short window (a WAIT: the job schedules itself for when the oldest turn
  leaves it, nothing is lost). Every limit is a setting (`TurnDeps.limits`), none a
  number here. Each stop and wait writes `channel.message_skipped` with its code and the
  counts, never the text;
- a message that is not text: no model call, one fixed line, written as a closed turn so
  the log says it happened; mixed with text, the line is added after her answer. It
  comes AFTER the decision, so a voice-note flood is counted and capped like the rest.

NEW CHAT: the contact's last chat is idle over 24 hours or has 40 turns: a new one on
the version live now (ADR-005). With no live version the messages stay stored and
nothing is answered.

THE GREETING (T313): no screen shows it on WhatsApp, so code puts the pinned version's
greeting on the first message she sends in a chat, whatever that message is (an answer,
a fixed line, an apology), as one text with it. `_greeting_due` decides at the claim,
under the contact's lock, and the turn's first event keeps the text: the delivery, its
retry and "שיחות" read it there, and the model never does. A chat whose first message
was refused by the provider is greeted by the next one.

THE PHONE the core is given is the contact's VERIFIED phone, only (`contact_for_core`).

A TRIED MESSAGE IS NEVER DROPPED (T381 part A; the rules are `faults.py`). One that
was tried and now ends with no answer, in a turn this module closes itself or because
the window closed while she worked, asks a person, with the team's line where one can
be sent.

A REFUSED TOKEN OR ACCOUNT (T381 part B). Meta refusing the token on any send, the
owner's replies included, makes the job confirm it with the free read of the number and
mark the card (`reconnect.ConnectionWatch`). A reply of hers that Meta refused for the
token or the account asks a person for the chat (`receptionist_failed`). While the card
is marked, a new message first repeats the read: still refused, no model call, a silent
record and a person is asked; "ok" clears the mark and she answers. Meta not answering
the read leaves the mark and she tries as usual. The simulator's connection has none of
this.

A LOST SEND IS RECOVERED, A SENT ONE NEVER REPEATED: delivery is a pure function of what
the turn stored, and each part has its own row first, so running it again sends only the
parts that never had a row. The recovery of a turn whose process died between the ending
and the send is the same call at the start of the next job (`recover`), for a turn that
ended over `RECOVER_AFTER_SECONDS` ago: the job's own retry waits longer than that
(`jobs.py`), so a crash between the ending and the send is repaired by the retry. A
stored reply is sent late only while it is still the last word: when the customer has
written since, the new answer replaces it. Nothing here logs a message's text, a name or
a number."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import transaction_deadline
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.jobs.port import SideScope
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.entitlements import (
    Event,
    record_would_limit,
    would_limit_each,
)
from aibos_api.modules.channels.blocks import CONTACT_BLOCKED, is_blocked
from aibos_api.modules.channels.faults import (
    ACCOUNT_REFUSED_SUMMARY,
    TOKEN_REFUSED_SUMMARY,
    UNANSWERED_REFUSED_SUMMARY,
    RetryPolicy,
    ending_of_failure,
    gap_seconds,
    hand_to_a_person,
    tell_of_refusal,
    tries_of,
)
from aibos_api.modules.channels.inbox import (
    Pending,
    PreviousOptions,
    fold,
    options_of,
    read_unanswered,
    taken_ids,
    typed_by_hand,
)
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS, WhatsappTurnPayload
from aibos_api.modules.channels.outbox import (
    Destination,
    SendReport,
    send_outgoing,
    send_staff_replies,
    settle_staff_rows,
    unsent_staff_replies,
)
from aibos_api.modules.channels.port import (
    MessagingCapabilities,
    MessagingCode,
    MessagingError,
    MessagingPort,
)
from aibos_api.modules.channels.protect import (
    BUDGET_EXHAUSTED,
    CONTACT_CODES,
    DUPLICATE,
    NOT_ANSWERED,
    PAUSED,
    ContactCounts,
    Duplicate,
    ProtectionLimits,
    Stop,
    Wait,
    protect,
)
from aibos_api.modules.channels.reconnect import ConnectionWatch
from aibos_api.modules.channels.render import (
    Outgoing,
    choice_style,
    render_reply,
)
from aibos_api.modules.channels.whatsapp_connect import NEEDS_RECONNECT_CODES
from aibos_api.modules.integrations.calendar_choice import DiaryRecord
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.receptionist import (
    BegunTurn,
    ContactChat,
    Inbound,
    SimpleSettings,
    SinkBinder,
    StoredReply,
    begin_turn_as_job,
    contact_for_core,
    finish_turn,
    latest_contact_chat,
    read_events,
    settle_open_turn,
    start_contact_conversation,
    turn_views,
    write_closed_turn,
)
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.contacts import ContactRecord
from aibos_api.modules.receptionist.conversations import (
    EventRow,
    OnFailure,
    TurnFailure,
    append_ending,
    asks_a_change,
    ending_of,
    greeting_to_send,
    lock_conversation,
    message_of,
    salon_languages,
    shows_a_summary,
    without_retried,
)
from aibos_api.modules.receptionist.models import MAX_LOGGED_TURNS, MAX_TURNS, TextPart
from aibos_api.modules.tools import handed_off_sql, record_code_handoff

__all__ = [
    "CONTACT_LIMIT_SUMMARY",
    "MAX_ROUNDS",
    "RECOVER_AFTER_SECONDS",
    "SOURCES_PER_TURN",
    "TurnDeps",
    "TurnReport",
    "burst_ages",
    "chat_reusable",
    "read_contact_counts",
    "run_whatsapp_turn",
    "window_open",
]

_log = logging.getLogger("aibos_api.modules.channels")

CHANNEL: Final = "whatsapp"
WINDOW: Final = timedelta(hours=24)
IDLE_SECONDS: Final = 24 * 3600.0
# How many rounds one job answers, and how many messages one turn takes (the first
# event's payload is bounded at 32 KB; a provider id is up to 256 characters, in
# practice 60).
MAX_ROUNDS: Final = 5
SOURCES_PER_TURN: Final = 100
# The summary of the handoff the contact-limit line writes (T309, Q4): fixed, from code,
# never the customer's words or the model's. The owner words it (drafted here).
CONTACT_LIMIT_SUMMARY: Final = (
    "הלקוח הגיע למגבלת ההודעות האוטומטית, והמזכירה הפסיקה לענות בשיחה הזאת. "
    "היא ממתינה לתשובה מהצוות."
)
# `RECOVER_AFTER_SECONDS` (`jobs.py`): a turn that ended less ago may still be sending.
# A messaging adapter's own timeout must stay under it; the job's retry waits over it.
_KEY_NAMESPACE: Final = uuid.UUID("7d2c1a5e-4b3f-4f0e-9a1c-2b6e5d8f9a10")

type Clock = Callable[[], datetime]
# Schedule this contact's turn job again after that many seconds (and end this one).
type Defer = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class TurnDeps:
    """Everything a turn needs from outside. `side` opens a short transaction of the job
    principal for the one business; `calendar` gives this business's calendar (or none)
    when asked, once per turn; `defer` schedules the contact's turn job again."""

    side: SideScope
    messaging: MessagingPort
    llm: SinkBinder | None
    calendar: Callable[[], Awaitable[CalendarPort | None]]
    clock: Clock
    defer: Defer
    # Every protection limit, from the settings (T320): no default, so no number lives
    # in the turn.
    limits: ProtectionLimits
    # T323: whether the platform's spend cap is reached, asked only for a message with
    # no text (it makes no model call, so nothing else tells the claim). No default (a
    # worker that forgot it would answer a voice note with the wrong line at the cap):
    # None means not asked (a test, a script); a read that fails counts as "not
    # reached" (no model is called either way).
    platform_reached: Callable[[], Awaitable[bool]] | None
    quiet_gap_seconds: float = 3.0
    max_quiet_seconds: float = 20.0
    turn_deadline_seconds: float = 90.0
    poll_seconds: float = 3.0
    # T458: `off` (the default, and what every existing caller gets) does nothing;
    # `shadow` records, once the job's last reply is delivered, what the plan would
    # have limited (`_shadow`), within `shadow_timeout_seconds` for the whole job.
    # `enforce` does not exist: the setting refuses it.
    billing_enforcement: Literal["off", "shadow"] = "off"
    shadow_timeout_seconds: float = 2.0
    # T344: the second receptionist's settings when its switch is on; none means v1.
    simple: SimpleSettings | None = None
    # T381: how a failed turn is tried again and when a person is asked (`faults.py`).
    # None, as every caller but the worker leaves it: a failure is the apology, as
    # before, and nothing waits an hour.
    faults: RetryPolicy | None = None
    # T381: the read that marks a connection whose token Meta refuses
    # (`reconnect.py`). None for the simulator's connection, a test or a script.
    connection: ConnectionWatch | None = None
    # T354: what our own diary has of an earlier booking, whatever `calendar` gives.
    # None: only a calendar that brings it is asked (a test, a script).
    diary: DiaryRecord | None = None


@dataclass
class TurnReport:
    """What a job did, for a test and for the one log line: counts only."""

    turns: int = 0
    closed_turns: int = 0
    skipped: int = 0
    deferred_seconds: float | None = None  # the job scheduled itself again, after this
    sent: SendReport = field(default_factory=SendReport)


@dataclass(frozen=True)
class _Claim:
    """What a claim wrote: the turn's destination, and for a model turn the claimed turn
    to answer (None: a closed turn, already written) and the line added after her
    answer."""

    destination: Destination
    begun: BegunTurn | None
    extra_text: str | None
    silent: bool = False  # a record only: nothing to send
    again: bool = False  # T381: its messages were tried before


@dataclass(frozen=True)
class _Wait:
    """Nothing to do yet: the customer is still writing, or the chat's turn runs."""

    seconds: float


@dataclass(frozen=True)
class _Recheck:
    """Nothing written yet: the connection is marked, and is read again first."""


# --- the job -----------------------------------------------------------------------


async def run_whatsapp_turn(
    deps: TurnDeps, business_id: uuid.UUID, payload: WhatsappTurnPayload
) -> TurnReport:
    report = TurnReport()
    checked: list[Destination] = []  # the turns `shadow` looks at, once the job is done
    await recover(deps, business_id, payload, report)
    await _rounds(deps, business_id, payload, report, checked)
    if checked and deps.billing_enforcement == "shadow":
        await _shadow(deps, checked)
    return report


async def _rounds(
    deps: TurnDeps,
    business_id: uuid.UUID,
    payload: WhatsappTurnPayload,
    report: TurnReport,
    checked: list[Destination],
) -> None:
    for _ in range(MAX_ROUNDS):
        waited = await _staff_round(deps, business_id, payload, report)
        if waited is not None:
            report.deferred_seconds = waited.seconds
            await deps.defer(waited.seconds)
            return
        claim = await _claim(deps, business_id, payload, None)
        if isinstance(claim, _Recheck):
            assert deps.connection is not None
            refused = await deps.connection.confirm(clear=True)
            claim = await _claim(deps, business_id, payload, refused)
        assert not isinstance(claim, _Recheck)
        if claim is None:
            return
        if isinstance(claim, _Wait):
            report.deferred_seconds = claim.seconds
            await deps.defer(claim.seconds)
            return
        if claim.begun is not None:
            report.turns += 1
            await _ask(deps, claim)
        else:
            report.closed_turns += 1
        skipped_before = report.skipped
        if not claim.silent:
            sent = await deliver_turn(deps, claim.destination, report)
            _add(report.sent, sent)
            await _after_refusal(deps, claim.destination, sent, hers=True)
        if claim.again and report.skipped > skipped_before:
            # T381: the window closed while she worked on a message that was tried.
            async with deps.side() as session:
                await lock_conversation(session, claim.destination.conversation_id)
                await hand_to_a_person(
                    session, business_id, claim.destination.conversation_id
                )
        # A reply the window kept back was never sent: it is no turn the customer had.
        if claim.begun is not None and report.skipped == skipped_before:
            checked.append(claim.destination)
    # Rounds used up: whatever is left is the next job's, so others get the worker.
    report.deferred_seconds = 0.0
    await deps.defer(0.0)


def _add(total: SendReport, more: SendReport) -> None:
    total.sent += more.sent
    total.failed += more.failed
    total.unknown += more.unknown
    total.skipped += more.skipped
    total.refused |= more.refused


# Refusals after which a person must act before anything more can be sent (T381).
_STUCK: Final = frozenset({MessagingCode.TOKEN_REFUSED, MessagingCode.ACCOUNT_REFUSED})


async def _after_refusal(
    deps: TurnDeps, destination: Destination, sent: SendReport, *, hers: bool
) -> None:
    """T381: what follows a send Meta refused for the token or the account. A reply of
    hers (`hers`) that did not arrive for that reason asks a person for the chat, once;
    the owner's own reply needs none. A refused token is confirmed, the card marked."""
    if not sent.refused & _STUCK:
        return
    if hers:
        async with deps.side() as session:
            await lock_conversation(session, destination.conversation_id)
            await tell_of_refusal(
                session,
                destination.business_id,
                destination.conversation_id,
                TOKEN_REFUSED_SUMMARY
                if MessagingCode.TOKEN_REFUSED in sent.refused
                else ACCOUNT_REFUSED_SUMMARY,
            )
    if deps.connection is not None and MessagingCode.TOKEN_REFUSED in sent.refused:
        await deps.connection.confirm(clear=False)


# --- the owner's replies (T309) ----------------------------------------------------

_PARTS_OUT = text(
    "select m.delivery_status from public.channel_messages m "
    "where m.business_id = :b and m.conversation_id = :c and m.turn = :turn "
    "and m.direction = 'outbound'"
)


async def _reply_in_flight(
    deps: TurnDeps,
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    rows: list[EventRow],
) -> bool:
    """Whether a turn of the chat ended a moment ago with parts still to go out (or one
    being sent): another process of this contact is between its parts, and an owner's
    text must not land between them. Every recent turn is looked at, newest first, not
    only the last: a silent `paused` record (nothing to send) can follow a handoff turn
    that is still sending. A turn older than `RECOVER_AFTER_SECONDS` is `recover`'s
    (already tried at the start of the job), and so is every turn before it; a part that
    failed or may have gone out ends that reply: nothing more of it is sent. A chat with
    no event (the claim made it and stopped) has nothing in flight."""
    if not rows:
        return False
    for turn in sorted({r.turn for r in rows}, reverse=True):
        ending = ending_of(rows, turn)
        if ending is None:
            continue  # still running: `settle_open_turn` decides that, not this
        if ending.age_seconds >= RECOVER_AFTER_SECONDS:
            return False  # and every earlier turn ended even longer ago
        outgoing, _ = _outgoing(
            ending,
            turn,
            deps.messaging.capabilities,
            await _line_language(
                session, business_id, conversation_id, _chat_texts(rows)
            ),
            deps.limits.reply_max_parts,
            greeting=greeting_carried(rows, turn),
            cap_told=await cap_line_told(
                session, business_id, conversation_id, deps.limits.day_seconds, turn
            ),
        )
        states = [
            r.delivery_status
            for r in await session.execute(
                _PARTS_OUT, {"b": business_id, "c": conversation_id, "turn": turn}
            )
        ]
        if any(s in ("failed", "unknown") for s in states):
            continue
        if len(states) < len(outgoing) or "pending" in states:
            return True
    return False


async def _staff_round(
    deps: TurnDeps,
    business_id: uuid.UUID,
    payload: WhatsappTurnPayload,
    report: TurnReport,
) -> _Wait | None:
    """Send the contact's unsent staff replies (nothing, when there are none). A `_Wait`
    when one must go after something still in flight; the job schedules itself again."""
    async with deps.side() as session:
        await session.execute(
            text(
                "select pg_advisory_xact_lock(hashtext('channels.contact'), "
                "hashtext(:c))"
            ),
            {"c": str(payload.contact_id)},
        )
        unsent = await unsent_staff_replies(session, business_id, payload.contact_id)
        in_flight = await settle_staff_rows(
            session, business_id, payload.contact_id, RECOVER_AFTER_SECONDS
        )
        if not unsent:
            return None
        row = (
            await session.execute(
                _LOAD,
                {
                    "b": business_id,
                    "contact": payload.contact_id,
                    "connection": payload.connection_id,
                },
            )
        ).first()
        if row is None or row.status != "active":
            return None
        chat = await latest_contact_chat(
            session, business_id, payload.contact_id, CHANNEL
        )
        if in_flight or (
            chat is not None
            and (
                await settle_open_turn(session, business_id, chat.conversation_id)
                or await _reply_in_flight(
                    deps,
                    session,
                    business_id,
                    chat.conversation_id,
                    await read_events(session, business_id, chat.conversation_id),
                )
            )
        ):
            return _Wait(deps.poll_seconds)
    destination = Destination(
        business_id=business_id,
        connection_id=payload.connection_id,
        contact_id=payload.contact_id,
        conversation_id=unsent[0].conversation_id,
        turn=0,
        account_id=row.provider_account_id,
        to=row.provider_user_id,
        phone=row.phone if row.phone_verified else None,
    )
    sent = await send_staff_replies(
        deps.side,
        deps.messaging,
        destination,
        unsent,
        window_hours=deps.messaging.capabilities.window_hours,
    )
    _add(report.sent, sent)
    await _after_refusal(deps, destination, sent, hers=False)
    return None


# --- the claim ---------------------------------------------------------------------

_LOAD = text(
    "select c.provider_account_id, c.status, c.last_check_code, "
    "i.provider_user_id, k.phone, k.phone_verified from public.channel_connections c "
    "join public.contacts k on k.business_id = c.business_id and k.id = :contact "
    "join public.contact_identities i on i.business_id = c.business_id "
    "and i.contact_id = k.id and i.channel = 'whatsapp' "
    "where c.business_id = :b and c.id = :connection "
    "order by i.created_at limit 1"
)
_SPENT = text(
    "select coalesce(sum(l.cost_usd), 0) from public.llm_calls l "
    "join public.conversations v on v.business_id = l.business_id "
    "and v.id = l.conversation_id "
    "where l.business_id = :b and v.channel = 'whatsapp' "
    "and l.created_at > now() - make_interval(secs => :day)"
)
# T381: a failed try that is repeated counts toward no limit of the customer's.
_TRIES: Final = (
    "select 1 from public.conversation_events t "
    "where t.business_id = {a}.business_id and t.conversation_id = {a}.conversation_id "
    "and t.turn = {a}.turn and t.kind = 'turn_failed' "
    "and t.payload ->> 'retry' = 'true'"
)
# The counts of `protect` for one contact, by the database's clock (T320). :day and
# :window are the settings' roll and short window in seconds; every statement is
# filtered by the business AND the contact. A stop turn's codes are in :stopped (a
# stop notice is not a reply), and :uncounted (a stop, a duplicate, a record) is every
# turn that did not answer, which the short window does not count. `pending` counts the
# contact's turns that ended within :recover seconds with something to send (an answer,
# or a stop that carries its line) and have no outbound row yet: another worker is
# between the ending and the send, so `read_contact_counts` reserves a reply's most
# parts for each (S1: two jobs of one contact cannot both pass the parts limit).
# A staff reply (T309: an outbound row with no turn) is a person's, not a part or a
# reply of hers: it counts toward none of the limits.
_OUTBOUND = (
    "m.business_id = :b and m.contact_id = :c and m.direction = 'outbound' "
    "and m.turn is not null and m.delivery_status <> 'failed' "
    "and m.received_at > now() - make_interval(secs => :day) "
    f"and not exists ({_TRIES.format(a='m')})"
)
_COUNTS = text(
    "select "
    f"(select count(*) from public.channel_messages m where {_OUTBOUND}) as parts, "
    "(select count(*) from (select distinct m.conversation_id, m.turn "
    f"from public.channel_messages m where {_OUTBOUND} "
    "and not exists (select 1 from public.conversation_events x "
    "where x.business_id = m.business_id and x.conversation_id = m.conversation_id "
    "and x.turn = m.turn and x.kind = 'turn_failed' "
    "and x.payload ->> 'code' = any(:stopped))) r) as replies, "
    "(select coalesce(sum(l.cost_usd), 0) from public.llm_calls l "
    "join public.conversations v on v.business_id = l.business_id "
    "and v.id = l.conversation_id where l.business_id = :b and v.contact_id = :c "
    "and l.created_at > now() - make_interval(secs => :day)) as spent, "
    "(select count(*) from public.conversation_events e "
    "join public.conversations v on v.business_id = e.business_id "
    "and v.id = e.conversation_id where e.business_id = :b and v.contact_id = :c "
    "and e.kind = 'customer_message' "
    "and e.created_at > now() - make_interval(secs => :window) "
    f"and not exists ({_TRIES.format(a='e')}) "
    "and exists (select 1 from public.conversation_events x "
    "where x.business_id = e.business_id and x.conversation_id = e.conversation_id "
    "and x.turn = e.turn and (x.kind = 'reply' or (x.kind = 'turn_failed' "
    "and not (x.payload ->> 'code' = any(:uncounted)))))) as turns, "
    "(select max(extract(epoch from (now() - e.created_at)))::float8 "
    "from public.conversation_events e "
    "join public.conversations v on v.business_id = e.business_id "
    "and v.id = e.conversation_id where e.business_id = :b and v.contact_id = :c "
    "and e.kind = 'customer_message' "
    "and e.created_at > now() - make_interval(secs => :window) "
    f"and not exists ({_TRIES.format(a='e')}) "
    "and exists (select 1 from public.conversation_events x "
    "where x.business_id = e.business_id and x.conversation_id = e.conversation_id "
    "and x.turn = e.turn and (x.kind = 'reply' or (x.kind = 'turn_failed' "
    "and not (x.payload ->> 'code' = any(:uncounted)))))) as oldest, "
    "exists (select 1 from public.conversation_events e "
    "join public.conversations v on v.business_id = e.business_id "
    "and v.id = e.conversation_id where e.business_id = :b and v.contact_id = :c "
    "and e.kind = 'turn_failed' and e.payload ->> 'code' = any(:stopped) "
    "and e.payload ->> 'notify' = 'true' "
    "and e.created_at > now() - make_interval(secs => :day)) as told, "
    "(select count(*) from public.conversation_events x "
    "join public.conversations v on v.business_id = x.business_id "
    "and v.id = x.conversation_id where x.business_id = :b and v.contact_id = :c "
    "and x.created_at > now() - make_interval(secs => :recover) "
    "and (x.kind = 'reply' or (x.kind = 'turn_failed' "
    "and x.payload ->> 'code' <> all(:silent) "
    "and x.payload ->> 'retry' is distinct from 'true' "
    "and (x.payload ->> 'code' <> all(:notified) "
    "or x.payload ->> 'notify' = 'true'))) "
    "and not exists (select 1 from public.channel_messages m "
    "where m.business_id = x.business_id and m.conversation_id = x.conversation_id "
    "and m.turn = x.turn and m.direction = 'outbound')) as pending"
)
# The customer's words of the contact's latest :n turns whose reply was sent within the
# repeated-text window, newest first (a turn with two parts is one).
_LAST_REPLIES = text(
    "select e.payload ->> 'text' as said from public.channel_messages m "
    "join public.conversation_events e on e.business_id = m.business_id "
    "and e.conversation_id = m.conversation_id and e.turn = m.turn "
    "and e.kind = 'customer_message' "
    "where m.business_id = :b and m.contact_id = :c and m.direction = 'outbound' "
    "and m.turn is not null and m.delivery_status in ('sent', 'delivered', 'read') "
    "and m.received_at > now() - make_interval(secs => :dup) "
    "and not exists (select 1 from public.conversation_events x "
    "where x.business_id = m.business_id and x.conversation_id = m.conversation_id "
    "and x.turn = m.turn and x.kind = 'turn_failed' "
    "and x.payload ->> 'code' = any(:stopped)) "
    f"and not exists ({_TRIES.format(a='m')}) "
    "group by m.conversation_id, m.turn, e.payload ->> 'text' "
    "order by max(m.received_at) desc limit :n"
)
# The ONE definition of "the cap line was already told in this chat in this roll"
# (T323 review M2), used at the claim (the business's cap, a message with no text at the
# platform's cap) and at the send (the platform's refusal): an earlier turn of the chat
# (`:turn` null at the claim, where every ending is an earlier one) ended
# `budget_exhausted` inside the roll with its line not held back (`notify` is not
# false), unless its line was tried and every try failed (it never reached her; a line
# never tried, or pending or unknown, counts as told).
_CAP_TOLD = text(
    "select exists (select 1 from public.conversation_events e "
    "where e.business_id = :b and e.conversation_id = :c and e.kind = 'turn_failed' "
    "and e.payload ->> 'code' = 'budget_exhausted' "
    "and coalesce(e.payload ->> 'notify', 'true') <> 'false' "
    "and (cast(:turn as integer) is null or e.turn < :turn) "
    "and e.created_at > now() - make_interval(secs => :day) "
    "and not (exists (select 1 from public.channel_messages m "
    "where m.business_id = e.business_id and m.conversation_id = e.conversation_id "
    "and m.turn = e.turn and m.direction = 'outbound') "
    "and not exists (select 1 from public.channel_messages m "
    "where m.business_id = e.business_id and m.conversation_id = e.conversation_id "
    "and m.turn = e.turn and m.direction = 'outbound' "
    "and m.delivery_status <> 'failed')))"
)


# Whether the chat has a handoff, and whether the owner gave it back (T309, ADR-042).
_PAUSE = text(
    f"select {handed_off_sql(':b', ':c')} as handed, "
    "exists (select 1 from public.conversation_resumes r where r.business_id = :b "
    "and r.conversation_id = :c) as resumed"
)


async def _pause_state(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> tuple[bool, bool]:
    """(paused, resumed) of one chat: paused is a handoff and no resume. Under the
    contact's lock, which a resume takes too, so a message is taken silently before the
    resume or answered after it, never lost or taken twice."""
    row = (
        await session.execute(_PAUSE, {"b": business_id, "c": conversation_id})
    ).one()
    return bool(row.handed) and not row.resumed, bool(row.resumed)


async def cap_line_told(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    day_seconds: float,
    turn: int | None = None,
) -> bool:
    return bool(
        (
            await session.execute(
                _CAP_TOLD,
                {
                    "b": business_id,
                    "c": conversation_id,
                    "day": day_seconds,
                    "turn": turn,
                },
            )
        ).scalar_one()
    )


# Whether the chat's customer already has its greeting, or may have (T313): any message
# of hers that went out and was not refused, or an earlier turn that carries the
# greeting, ended within :recover seconds and has no outbound row (another job is
# between its ending and its send).
_GREETED = text(
    "select exists (select 1 from public.channel_messages m "
    "where m.business_id = :b and m.conversation_id = :c "
    "and m.direction = 'outbound' and m.turn is not null "
    "and m.delivery_status <> 'failed') "
    "or exists (select 1 from public.conversation_events e "
    "join public.conversation_events x on x.business_id = e.business_id "
    "and x.conversation_id = e.conversation_id and x.turn = e.turn "
    "and (x.kind = 'reply' or (x.kind = 'turn_failed' "
    "and x.payload ->> 'code' <> 'interrupted' "
    # T381: a try that says nothing carries its greeting to nobody.
    "and (x.payload ->> 'retry' is distinct from 'true' "
    "or x.payload ->> 'notify' = 'true'))) "
    "where e.business_id = :b and e.conversation_id = :c "
    "and e.kind = 'customer_message' and e.payload ->> 'greeting' is not null "
    "and x.created_at > now() - make_interval(secs => :recover) "
    "and not exists (select 1 from public.channel_messages m "
    "where m.business_id = e.business_id and m.conversation_id = e.conversation_id "
    "and m.turn = e.turn and m.direction = 'outbound'))"
)


async def _greeting_due(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> str | None:
    """The greeting the next reply of the chat opens with, or None when she has greeted.
    Read under the contact's lock and kept in the turn's first event, so a retry or a
    recovery of that turn renders the same message."""
    greeted = (
        await session.execute(
            _GREETED,
            {
                "b": business_id,
                "c": conversation_id,
                "recover": RECOVER_AFTER_SECONDS,
            },
        )
    ).scalar_one()
    if greeted:
        return None
    return await greeting_to_send(session, business_id, conversation_id)


def greeting_carried(rows: list[EventRow], turn: int) -> str | None:
    """The greeting the turn's first message opens with, as its claim stored it."""
    first = message_of(rows, turn)
    return None if first is None else first.payload.get("greeting")


def window_open(now: datetime, sent_at: datetime) -> bool:
    """A message is answerable for 24 hours after the customer sent it (the provider's
    customer-service window, ADR-021 decision 11)."""
    return now - sent_at <= WINDOW


def chat_reusable(
    chat: ContactChat | None, *, paused: bool = False, resumed: bool = False
) -> bool:
    """The contact's last chat goes on unless it is idle over 24 hours or full. A chat
    the owner gave back (`resumed`) is over: her next message starts a new one on the
    version live then. A PAUSED chat is never full (its silent records do not end it,
    T309) and ends only by the 24 hours (Q3)."""
    return (
        chat is not None
        and not resumed
        and (paused or (chat.turns < MAX_TURNS and chat.logged < MAX_LOGGED_TURNS))
        and chat.idle_seconds <= IDLE_SECONDS
    )


def burst_ages(ages: list[float], gap: float) -> tuple[float, float]:
    """(how long since the newest message, how long since the burst began), from the
    messages' ages in seconds. A burst is a run of messages no further apart than `gap`,
    ending at the newest: older messages (kept while no version was live, say) are not
    part of what the customer is writing now."""
    ordered = sorted(ages)
    start = ordered[0]
    for age in ordered[1:]:
        if age - start > gap:
            break
        start = age
    return ordered[0], start


def _key(conversation: uuid.UUID, turn: int, sources: tuple[str, ...]) -> uuid.UUID:
    """The turn's idempotency key, made from the turn's number and the folded messages'
    provider ids. The number is there because the same messages can be taken again by a
    LATER turn (the first one ended `interrupted`) and must not find that turn's key."""
    return uuid.uuid5(_KEY_NAMESPACE, f"{conversation}|{turn}|" + "|".join(sources))


async def _skip(session: AsyncSession, business_id: uuid.UUID, reason: str) -> None:
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CHANNEL_MESSAGE_SKIPPED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"channel": CHANNEL, "reason": reason},
    )


def _previous_options(
    rows: list[EventRow], caps: MessagingCapabilities
) -> PreviousOptions:
    views = [v for v in turn_views(rows) if v.reply is not None]
    by_id: dict[tuple[int, str], str] = {}
    for view in views:
        assert view.reply is not None
        by_id |= options_of(list(view.reply.parts), view.turn)
    numbered: tuple[str, ...] = ()
    if rows and views and views[-1].turn == rows[-1].turn:
        reply = views[-1].reply
        assert reply is not None
        labels = list(options_of(list(reply.parts), views[-1].turn).values())
        if labels and choice_style(labels, caps) == "numbered":
            numbered = tuple(labels)
    return PreviousOptions(by_id, numbered)


def _chat_texts(rows: list[EventRow]) -> list[str]:
    return [
        str(r.payload["text"])
        for r in rows
        if r.kind == "customer_message"
        and r.payload["text"] not in (texts.NON_TEXT_MARKER, texts.WINDOW_CLOSED_MARKER)
    ]


async def _line_language(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    customer_texts: list[str],
) -> str:
    """The language of what code itself writes in the chat (T386): the customer's, when
    the salon speaks it. The version is read only for a customer who writes English."""
    if texts.language_of(customer_texts) == "he":
        return "he"
    allowed = await salon_languages(session, business_id, conversation_id)
    return texts.language_of(customer_texts, allowed)


async def read_contact_counts(
    session: AsyncSession,
    business_id: uuid.UUID,
    contact_id: uuid.UUID,
    conversation_id: uuid.UUID,
    limits: ProtectionLimits,
    *,
    typed_text: str | None,
) -> ContactCounts:
    """Everything `protect` needs, for ONE contact of ONE business, by the database's
    clock, in the roll and the short window of `limits` (call it under the contact's
    lock). `conversation_id` is the chat the turn goes in (whether it was told the
    business is at its cap today); `typed_text` is what the customer typed, if she typed
    it (`inbox.typed_by_hand`)."""
    spent = Decimal(
        (
            await session.execute(_SPENT, {"b": business_id, "day": limits.day_seconds})
        ).scalar_one()
    )
    told = False
    if spent >= limits.business_cap_usd:
        told = await cap_line_told(
            session, business_id, conversation_id, limits.day_seconds
        )
    row = (
        await session.execute(
            _COUNTS,
            {
                "b": business_id,
                "c": contact_id,
                "day": limits.day_seconds,
                "window": limits.window_seconds,
                "stopped": list(CONTACT_CODES),
                "uncounted": list(NOT_ANSWERED),
                "recover": RECOVER_AFTER_SECONDS,
                "silent": ["interrupted", DUPLICATE, PAUSED],
                "notified": [BUDGET_EXHAUSTED, *CONTACT_CODES],
            },
        )
    ).one()
    said: tuple[str, ...] = ()
    if typed_text is not None and limits.duplicate_window_seconds > 0:
        said = tuple(
            r.said
            for r in (
                await session.execute(
                    _LAST_REPLIES,
                    {
                        "b": business_id,
                        "c": contact_id,
                        "dup": limits.duplicate_window_seconds,
                        "stopped": list(CONTACT_CODES),
                        "n": limits.duplicate_repeats,
                    },
                )
            )
        )
    return ContactCounts(
        business_spent_usd=spent,
        cap_told=told,
        contact_spent_usd=Decimal(row.spent),
        # What another job's unsent endings will add is counted at its largest.
        parts=row.parts + row.pending * limits.reply_max_parts,
        replies=row.replies,
        turns_in_window=row.turns,
        oldest_turn_age_seconds=row.oldest,
        contact_line_told=bool(row.told),
        typed_text=typed_text,
        last_reply_texts=said,
    )


async def _audit_limit(
    session: AsyncSession,
    business_id: uuid.UUID,
    contact_id: uuid.UUID,
    code: str,
    counts: ContactCounts,
) -> None:
    """One `channel.message_skipped` per stop and per wait: the code, the counts and
    the contact's id. Never the text, the phone or the business-scoped user id."""
    payload: dict[str, str | int | bool | None] = {
        "channel": CHANNEL,
        "reason": code,
        "contact_id": str(contact_id),
        "parts": counts.parts,
        "replies": counts.replies,
        "turns_in_window": counts.turns_in_window,
        "contact_spent_usd": str(counts.contact_spent_usd),
    }
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CHANNEL_MESSAGE_SKIPPED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload=payload,
    )
    _log.info(
        "whatsapp contact limited",
        extra={"fields": {"code": code, "parts": counts.parts}},
    )


async def _audit_blocked(
    session: AsyncSession, business_id: uuid.UUID, contact_id: uuid.UUID
) -> None:
    """One `channel.message_skipped` for a claim that held a blocked contact's messages:
    the code and the contact's id, never the text, the phone or the user id."""
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CHANNEL_MESSAGE_SKIPPED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={
            "channel": CHANNEL,
            "reason": CONTACT_BLOCKED,
            "contact_id": str(contact_id),
        },
    )


async def _claim(
    deps: TurnDeps,
    business_id: uuid.UUID,
    payload: WhatsappTurnPayload,
    refused: bool | None,
) -> _Claim | _Wait | _Recheck | None:
    """`refused`: what this job's read of a marked connection said (None: not read)."""
    caps = deps.messaging.capabilities
    async with deps.side() as session:
        await session.execute(
            text(
                "select pg_advisory_xact_lock(hashtext('channels.contact'), "
                "hashtext(:c))"
            ),
            {"c": str(payload.contact_id)},
        )
        if await is_blocked(session, business_id, payload.contact_id):
            # T321, FIRST of all: a blocked contact is answered nothing, whatever else
            # is true of her chat. One audit event when something waited (ids only); no
            # event of the chat, no model call, no line, no wait, no new chat.
            if await read_unanswered(session, business_id, payload.contact_id):
                await _audit_blocked(session, business_id, payload.contact_id)
            return None
        row = (
            await session.execute(
                _LOAD,
                {
                    "b": business_id,
                    "contact": payload.contact_id,
                    "connection": payload.connection_id,
                },
            )
        ).first()
        if row is None or row.status != "active":
            return None
        chat = await latest_contact_chat(
            session, business_id, payload.contact_id, CHANNEL
        )
        if chat is not None and await settle_open_turn(
            session, business_id, chat.conversation_id
        ):
            return _Wait(deps.poll_seconds)  # her last turn is still running
        pending = await read_unanswered(session, business_id, payload.contact_id)
        if not pending:
            return None
        newest, burst = burst_ages(
            [m.age_seconds for m in pending], deps.quiet_gap_seconds
        )
        if newest < deps.quiet_gap_seconds and burst < deps.max_quiet_seconds:
            return _Wait(deps.quiet_gap_seconds - newest)  # still writing
        now = deps.clock()
        fresh = [m for m in pending if window_open(now, m.at)]
        stale = [m for m in pending if not window_open(now, m.at)]
        batch = fresh[:SOURCES_PER_TURN]
        # Messages past the window are taken (once, by this turn) and never read.
        late = tuple(
            m.provider_message_id for m in stale[: SOURCES_PER_TURN - len(batch)]
        )

        rows: list[EventRow] = []
        paused = resumed = False
        if chat is not None:
            paused, resumed = await _pause_state(
                session, business_id, chat.conversation_id
            )
        reusable = chat_reusable(chat, paused=paused, resumed=resumed)
        held = paused and reusable  # a paused chat idle for a day is over (Q3)
        if chat is not None and reusable:
            conversation = chat.conversation_id
            rows = await read_events(session, business_id, conversation)
        else:
            started = await start_contact_conversation(
                session, business_id, payload.contact_id, channel=CHANNEL
            )
            if started is None:  # no live version: stored, not answered
                return None
            conversation = started.conversation_id

        seen = without_retried(rows)  # T381: the chat as if no try had failed
        folded = fold(batch, _previous_options(seen, caps))
        sources = (*late, *folded.sources)
        turn_number = (rows[-1].turn if rows else 0) + 1
        destination = Destination(
            business_id=business_id,
            connection_id=payload.connection_id,
            contact_id=payload.contact_id,
            conversation_id=conversation,
            turn=0,
            account_id=row.provider_account_id,
            to=row.provider_user_id,
            phone=row.phone if row.phone_verified else None,
        )
        contact = contact_for_core(
            ContactRecord(payload.contact_id, row.phone, row.phone_verified)
        )
        language_texts = [*_chat_texts(seen), folded.text]
        tries = tries_of(rows, frozenset(sources))

        async def non_text_line() -> str:
            language = await _line_language(
                session, business_id, conversation, language_texts
            )
            return texts.NON_TEXT[language]

        async def closed(
            text_: str,
            kind: str,
            ending: dict[str, object],
            *,
            silent: bool = False,
            max_turns: int = MAX_TURNS,
            own_line: bool = False,
        ) -> _Claim | None:
            # T381: a message that was tried and now ends with no answer goes to a
            # person, with the team's line where one can be sent. A paused chat has its
            # person, and her own limit's line hands over itself (`own_line`).
            gave_up = (
                bool(tries)
                and kind == "turn_failed"
                and ending.get("code") != PAUSED
                and not own_line
            )
            if gave_up and "skipped" not in ending:
                ending = {**ending, "notify": True, "handoff": True}
                silent = False
            inbound = Inbound(
                conversation_id=conversation,
                channel=CHANNEL,
                message_key=_key(conversation, turn_number, sources),
                text=text_,
                contact=contact,
                sources=sources,
                greeting=None
                if silent
                else await _greeting_due(session, business_id, conversation),
            )
            begun = await write_closed_turn(
                session,
                business_id,
                conversation,
                inbound,
                kind,
                ending,
                max_turns=max_turns,
            )
            if gave_up:
                await hand_to_a_person(session, business_id, conversation)
            if begun is None:
                return None
            return _Claim(_with_turn(destination, begun.turn), None, None, silent)

        if held:
            # The chat is paused (T309): ALL these messages, the late ones too, are
            # taken as one silent record. Before the window skip and every limit, so
            # nothing is said, counted against her or audited. Never a new chat for
            # its 40 turns: only the log's own bound ends the records.
            return await closed(
                folded.text
                or (texts.NON_TEXT_MARKER if batch else texts.WINDOW_CLOSED_MARKER),
                "turn_failed",
                {"code": PAUSED},
                silent=True,
                max_turns=MAX_LOGGED_TURNS,
            )
        if not batch:
            # Only messages past the window: a record that they were taken, no answer.
            if late:
                await _skip(session, business_id, "window_closed")
            return await closed(
                texts.WINDOW_CLOSED_MARKER,
                "turn_failed",
                {"code": "interrupted", "skipped": "window_closed"},
                silent=True,
            )
        marked = (
            deps.connection is not None and row.last_check_code in NEEDS_RECONNECT_CODES
        )
        if marked and refused is None:
            return _Recheck()
        if marked and refused:
            # T381: nothing she wrote could be answered: no model call, a person.
            stuck = await closed(
                folded.text or texts.NON_TEXT_MARKER,
                "turn_failed",
                {"code": PAUSED},
                silent=True,
                max_turns=MAX_LOGGED_TURNS,
            )
            await tell_of_refusal(
                session, business_id, conversation, UNANSWERED_REFUSED_SUMMARY
            )
            return stuck
        if deps.faults is not None and tries:
            # T381: a message being tried again waits its gap, however the job was
            # woken (a new message's job runs after the quiet gap).
            left = (
                gap_seconds(deps.faults, conversation, tries[-1].turn, len(tries))
                - tries[-1].age_seconds
            )
            if left > 0:
                return _Wait(left)
        # The protection decision (T320). A repeat can only be of typed words.
        typed = (
            folded.text
            if folded.text
            and not folded.non_text
            and all(typed_by_hand(m) for m in batch)
            else None
        )
        counts = await read_contact_counts(
            session,
            business_id,
            payload.contact_id,
            conversation,
            deps.limits,
            typed_text=typed,
        )
        decision = protect(counts, deps.limits)
        if isinstance(decision, Wait):
            # Nothing is taken: the job comes back when the window frees.
            await _audit_limit(
                session, business_id, payload.contact_id, decision.code, counts
            )
            return _Wait(decision.seconds)
        if late:
            await _skip(session, business_id, "window_closed")
        if isinstance(decision, Stop):
            await _audit_limit(
                session, business_id, payload.contact_id, decision.code, counts
            )
            stopped = await closed(
                folded.text or texts.NON_TEXT_MARKER,
                "turn_failed",
                {"code": decision.code, "notify": decision.notify},
                silent=not decision.notify,
                own_line=decision.notify and decision.code in CONTACT_CODES,
            )
            if (
                stopped is not None
                and decision.notify
                and decision.code in CONTACT_CODES
            ):
                # The line that tells her goes out once per roll, and a person is asked
                # in the same transaction (T309, Q4): the chat is paused from here, so
                # the owner can answer. Not for the business's own cap, and never for a
                # chat that is paused already (it never reaches a limit: `held`).
                await record_code_handoff(
                    session,
                    business_id,
                    conversation,
                    reason="contact_limit",
                    summary=CONTACT_LIMIT_SUMMARY,
                )
            return stopped
        if isinstance(decision, Duplicate):
            await _audit_limit(
                session, business_id, payload.contact_id, decision.code, counts
            )
            return await closed(
                folded.text,
                "turn_failed",
                {"code": decision.code},
                silent=True,
            )
        if not folded.text and await _platform_capped(deps):
            # The platform's cap is reached (T323): a voice note or a picture is told
            # the "not available" line once per chat per roll, like a typed message.
            told = await cap_line_told(
                session, business_id, conversation, deps.limits.day_seconds
            )
            return await closed(
                texts.NON_TEXT_MARKER,
                "turn_failed",
                {"code": BUDGET_EXHAUSTED, "notify": not told},
                silent=told,
            )
        if not folded.text:
            # Nothing a model can read: one fixed line, no model call.
            line = await non_text_line()
            reply = StoredReply(
                outcome="declined", parts=[TextPart(text=line)], facts=[]
            )
            return await closed(
                texts.NON_TEXT_MARKER, "reply", reply.model_dump(mode="json")
            )

        # T344 and T353, what only the channel knows: was she sent the last reply, and
        # was all of this read? Kept for v2 and for a chat whose last reply asks about
        # a change or ends with a booking's summary (T386); every other row of v1's
        # stays as it was.
        keeps = deps.simple is not None or asks_a_change(seen) or shows_a_summary(seen)
        inbound = Inbound(
            conversation_id=conversation,
            channel=CHANNEL,
            message_key=_key(conversation, turn_number, sources),
            text=folded.text,
            contact=contact,
            sources=sources,
            tapped_turns=folded.tapped_turns,
            reply_seen=keeps
            and await _reply_seen(
                deps, session, business_id, conversation, rows, batch
            ),
            unread=keeps and (folded.non_text or folded.cut),
            greeting=await _greeting_due(session, business_id, conversation),
        )
        try:
            begun = await begin_turn_as_job(session, business_id, inbound)
        except AppError as error:
            if error.code != ErrorCode.TURN_IN_PROGRESS:
                raise
            # Not reachable under the contact's lock, unless a writer outside it (the
            # same chat from another door) holds the turn: wait like for a running one.
            return _Wait(deps.poll_seconds)
        extra = await non_text_line() if folded.non_text else None
        return _Claim(
            _with_turn(destination, begun.turn), begun, extra, again=bool(tries)
        )


_PARTS_SENT = text(
    "select m.delivery_status, m.delivery_status_at, "
    "extract(epoch from (now() - m.delivery_status_at))::float8 as age "
    "from public.channel_messages m "
    "where m.business_id = :b and m.conversation_id = :c and m.turn = :turn "
    "and m.direction = 'outbound'"
)


async def _reply_seen(
    deps: TurnDeps,
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    rows: list[EventRow],
    batch: list[Pending],
) -> bool:
    """Had the customer been sent the chat's last reply when they wrote all of `batch`
    (T344)? "Stored" is not "received": every part of it must have gone out, and every
    message must be later than the last part. A part still `sent` is compared on our
    clock (when we recorded the send; when we received the message) AND by when the
    provider says the message was written, which must be after our send: one written
    before the card and delivered to us late is no answer to it. One `delivered` or
    `read` is compared on the provider's clock (when it says so; when the customer sent
    the message), because its status replaced our time. False for anything else: a
    failed or unknown
    send, a part with no row (a split card half sent, a closed window, a crash before
    the send), or the apology sent in place of a reply with too many parts. A tap on
    the reply proves it without this (`receptionist.loop`)."""
    turn = max((r.turn for r in rows if r.kind == "reply"), default=None)
    ending = None if turn is None else ending_of(rows, turn)
    if turn is None or ending is None:
        return False
    outgoing, refused = _outgoing(
        ending,
        turn,
        deps.messaging.capabilities,
        await _line_language(session, business_id, conversation_id, _chat_texts(rows)),
        deps.limits.reply_max_parts,
        greeting=greeting_carried(rows, turn),
        cap_told=False,  # read for a failed turn's line only, never for a reply
    )
    parts = list(
        await session.execute(
            _PARTS_SENT, {"b": business_id, "c": conversation_id, "turn": turn}
        )
    )
    if refused is not None or not outgoing or len(parts) < len(outgoing):
        return False
    for part in parts:
        if part.delivery_status == "sent":
            later = all(
                m.age_seconds < part.age and m.at > part.delivery_status_at
                for m in batch
            )
        elif part.delivery_status in ("delivered", "read"):
            later = all(m.at > part.delivery_status_at for m in batch)
        else:
            return False
        if not later:
            return False
    return True


async def _platform_capped(deps: TurnDeps) -> bool:
    if deps.platform_reached is None:
        return False
    try:
        return await deps.platform_reached()
    except Exception as error:  # noqa: BLE001 - no model is called either way
        _log.warning(
            "the platform cap could not be read for a message with no text",
            extra={"fields": {"error": type(error).__name__}},
        )
        return False


def _with_turn(destination: Destination, turn: int) -> Destination:
    return replace(destination, turn=turn)


# --- the model ---------------------------------------------------------------------


# The provider id of the newest message (by when the customer SENT it) among those a
# turn took: its `sources`, read from the turn's own first event. One narrow row, not
# the chat's whole log (T326).
_NEWEST_SOURCE = text(
    "select m.provider_message_id from public.channel_messages m "
    "where m.business_id = :b and m.direction = 'inbound' "
    "and m.provider_message_id in (select jsonb_array_elements_text(e.payload -> "
    "'sources') from public.conversation_events e where e.business_id = :b "
    "and e.conversation_id = :c and e.turn = :t and e.kind = 'customer_message') "
    "order by m.provider_timestamp desc, m.received_at desc, "
    "m.provider_message_id desc limit 1"
)


async def _show_typing(deps: TurnDeps, claim: _Claim) -> None:
    """T326: before the model runs, show "typing…" on the customer's phone (and mark
    their newest message read) so the screen is not empty while she works. ONE call per
    turn that asks the model, for the newest message the turn took (a folded burst gets
    it on its last one). Best effort: any failure, including a failed read of the id,
    is logged as a code and the turn goes on exactly as without it. Never the phone, the
    text, the message id or the token. Cost before the model: one narrow read and, on a
    real connection, the sealed token's open; neither has a deadline of its own beyond
    the database's, as in the rest of the turn, and only the HTTP call has
    `WHATSAPP_GRAPH_TYPING_SECONDS`."""
    begun = claim.begun
    assert begun is not None
    try:
        async with deps.side() as session:
            newest = (
                await session.execute(
                    _NEWEST_SOURCE,
                    {
                        "b": begun.business_id,
                        "c": begun.conversation_id,
                        "t": begun.turn,
                    },
                )
            ).scalar()
        if newest is None:
            return
        await deps.messaging.show_typing(claim.destination.account_id, newest)
    except Exception as error:  # noqa: BLE001 - best effort: the reply never depends on it
        _gives_up_if_cancelled()
        code = error.code.value if isinstance(error, MessagingError) else None
        _log.warning(
            "typing indicator not shown",
            extra={"fields": {"error": type(error).__name__, "code": code}},
        )


def _on_failure(deps: TurnDeps, claim: _Claim) -> OnFailure | None:
    begun = claim.begun
    assert begun is not None
    if deps.faults is None:
        return None
    return partial(
        ending_of_failure,
        policy=deps.faults,
        business_id=begun.business_id,
        conversation_id=begun.conversation_id,
        contact_id=claim.destination.contact_id,
        turn=begun.turn,
    )


async def _ask(deps: TurnDeps, claim: _Claim) -> None:
    begun = claim.begun
    assert begun is not None
    on_failure = _on_failure(deps, claim)
    if deps.llm is None:
        # No key in this process: the turn ends honestly, the customer is told.
        code = "model_unavailable"
        await append_ending(
            deps.side,
            begun,
            "turn_failed",
            {"code": code},
            more=None
            if on_failure is None
            else partial(on_failure, failure=TurnFailure(code, retriable=True)),
        )
        return
    if not claim.again:  # T381: a try after the first is silent
        await _show_typing(deps, claim)
    try:
        calendar = await deps.calendar()
    except Exception as error:  # noqa: BLE001 - a turn goes on without a calendar
        _log.warning(
            "calendar could not be prepared",
            extra={"fields": {"error": type(error).__name__}},
        )
        calendar = None
    await finish_turn(
        deps.side,
        deps.llm,
        begun,
        clock=deps.clock,
        deadline_seconds=deps.turn_deadline_seconds,
        calendar=calendar,
        as_job=True,
        extra_text=claim.extra_text,
        simple=deps.simple,
        on_failure=on_failure,
        diary=deps.diary,
    )


# --- the plan's limits, in shadow (T458) -------------------------------------------

# The database stops a statement of the check first; the job-wide deadline
# (`TurnDeps.shadow_timeout_seconds`) is the second line, for a database that goes
# silent and a read that hangs for another reason.
_SHADOW_STATEMENT_MS: Final = 1500


def _gives_up_if_cancelled() -> None:
    """A cancel of the job that a library turned into another error on its way out is
    still a cancel (the worker's rule, `aibos_workers.worker.run`): the check must not
    log it as its own fault and let the job go on. `cancelling()` counts what is
    pending, the deadline's own cancels included, which `transaction_deadline` takes
    back and turns into `TransactionDeadlineExceeded`."""
    task = asyncio.current_task()
    if task is not None and task.cancelling() > 0:
        raise asyncio.CancelledError from None


def _shadow_failed(error: Exception, business_id: uuid.UUID) -> None:
    _gives_up_if_cancelled()
    _log.warning(
        "the billing shadow check did not finish cleanly",
        extra={
            "fields": {
                "error": type(error).__name__,
                "business_id": str(business_id),
            }
        },
    )


async def _shadow(deps: TurnDeps, destinations: Sequence[Destination]) -> None:
    """After the job's last reply was delivered, record what the plan would have
    limited (`billing.entitlements`, T458): for each model turn the job answered, one
    record when its reply would have been limited and one for each booking it made. It
    runs ONCE, at the end of the job, never between rounds, so it can neither change nor
    delay anything a customer gets, and a customer's next round never waits for it. All
    the job's checks share ONE budget, `deps.shadow_timeout_seconds`, held by
    `core.db.transaction_deadline` (a plain timeout is not enough: a silent database
    answers the first cancel only after about ten seconds), and each statement is held
    by `statement_timeout`. ANY fault (a lost price, a database error, a refused
    payload, a hang past the budget) ends in a warning line (the class and business id:
    no chat, no contact, no text) and no record for the turn it hit. Only a cancellation
    of the job itself goes on. A deadline that falls during a commit leaves the outcome
    unknown: the line says "did not finish", and a record may exist all the same."""
    business_id = destinations[0].business_id
    try:
        async with transaction_deadline(deps.shadow_timeout_seconds):
            for destination in destinations:
                try:
                    await _shadow_check(deps, destination)
                except Exception as error:  # noqa: BLE001 - the customer's turn must not feel it
                    _shadow_failed(error, destination.business_id)
    except Exception as error:  # noqa: BLE001 - the deadline itself
        _shadow_failed(error, business_id)


async def _shadow_check(deps: TurnDeps, destination: Destination) -> None:
    """One turn's records, in one transaction of their own."""
    business_id = destination.business_id
    conversation = destination.conversation_id
    async with deps.side() as session:
        await session.execute(
            text(f"set local statement_timeout = {_SHADOW_STATEMENT_MS}")
        )
        rows = await read_events(session, business_id, conversation)
        view = next((v for v in turn_views(rows) if v.turn == destination.turn), None)
        if view is None or view.reply is None:
            return  # a turn that failed or was closed is not one the plan counts
        # The turn, then each booking it made (a repeat of one is no new booking). All
        # are in the ledger already: each is judged by the count at that booking.
        events: list[Event] = ["turn"]
        made: list[uuid.UUID | None] = [None]  # the booking each event is about
        for action in view.actions:
            if action.result == "booked" and not action.repeat:
                events.append("booking")
                made.append(action.result_id)
        verdicts = await would_limit_each(
            session, business_id, conversation, events=events, now=deps.clock()
        )
        for event, verdict, booking_id in zip(events, verdicts, made, strict=True):
            if verdict is not None:
                await record_would_limit(
                    session,
                    business_id,
                    verdict,
                    event=event,
                    conversation_id=conversation,
                    booking_id=booking_id,
                )


# --- delivery ----------------------------------------------------------------------


async def deliver_turn(
    deps: TurnDeps,
    destination: Destination,
    report: TurnReport | None = None,
    *,
    min_age_seconds: float = 0.0,
) -> SendReport:
    """Send what turn `destination.turn` stored, at most once per part. Nothing when the
    turn has no ending (yet), ended less than `min_age_seconds` ago, or has nothing to
    say (an interrupted turn, a cap line already told today)."""
    caps = deps.messaging.capabilities
    async with deps.side() as session:
        rows = await read_events(
            session, destination.business_id, destination.conversation_id
        )
        ending = ending_of(rows, destination.turn)
        first = message_of(rows, destination.turn)
        if ending is None or first is None or ending.age_seconds < min_age_seconds:
            return SendReport()
        sources = tuple(first.payload.get("sources", ()))
        sent_at = [
            t for _, t in await taken_ids(session, destination.business_id, sources)
        ]
        if sent_at and not window_open(deps.clock(), max(sent_at)):
            # The window closed while she worked (or the turn is a very old one): no
            # message, a record. A recovery looks again quietly, one record is enough.
            if min_age_seconds == 0.0:
                await _skip(session, destination.business_id, "window_closed_at_send")
            if report is not None:
                report.skipped += 1
            return SendReport()
        language = await _line_language(
            session,
            destination.business_id,
            destination.conversation_id,
            _chat_texts(rows),
        )
        cap_told = await cap_line_told(
            session,
            destination.business_id,
            destination.conversation_id,
            deps.limits.day_seconds,
            destination.turn,
        )
    outgoing, refused = _outgoing(
        ending,
        destination.turn,
        caps,
        language,
        deps.limits.reply_max_parts,
        greeting=greeting_carried(rows, destination.turn),
        cap_told=cap_told,
    )
    if refused is not None and min_age_seconds == 0.0:
        # A recovery renders the same and finds the same: one record is enough.
        async with deps.side() as session:
            await _skip(session, destination.business_id, refused)
    if not outgoing:
        return SendReport()
    return await send_outgoing(deps.side, deps.messaging, destination, outgoing)


def _outgoing(
    ending: EventRow,
    turn: int,
    caps: MessagingCapabilities,
    language: str,
    max_parts: int,
    *,
    cap_told: bool,
    greeting: str | None = None,
) -> tuple[list[Outgoing], str | None]:
    """What to send for a turn's ending, and the audit code when a reply was refused
    for being longer than `max_parts` messages (the one-part apology goes instead).
    `cap_told`: the "not available" line already went in this chat in this roll.
    `language`: of the lines code writes (`_line_language`).
    `greeting`: what the first message opens with, whatever the ending says."""
    if ending.kind == "reply":
        reply = StoredReply.model_validate(ending.payload)
        rendered = render_reply(reply.parts, turn, caps, language, greeting=greeting)
        if len(rendered) > max_parts:
            return _apology(turn, caps, language, greeting), "reply_too_many_parts"
        return rendered, None
    code = ending.payload.get("code")
    if code == "interrupted":
        return [], None  # another turn answers, or nobody does: never a guess
    if ending.payload.get("handoff"):  # T381: a person has it now
        line = texts.TEAM_WILL_ANSWER[language]
        return _line(line, turn, caps, language, greeting), None
    if ending.payload.get("retry"):  # T381: one line an outage, then silence
        if not ending.payload.get("notify"):
            return [], None
        return _line(texts.HOLDING[language], turn, caps, language, greeting), None
    if code == "budget_exhausted":
        if not ending.payload.get("notify", True):
            return [], None
        if "notify" not in ending.payload and cap_told:
            return [], None  # the port's refusal (T323): the line went already
        return _line(texts.CAP_REACHED[language], turn, caps, language, greeting), None
    if code == "duplicate":
        return [], None  # the same words again: no answer, on purpose
    if code == PAUSED:
        return [], None  # a person has the chat (T309): never a line, never an apology
    if code in CONTACT_CODES:
        # One polite line per roll (`notify`), then silence.
        if not ending.payload.get("notify", False):
            return [], None
        line = texts.CONTACT_LIMIT[language]
        return _line(line, turn, caps, language, greeting), None
    return _apology(turn, caps, language, greeting), None


def _line(
    line: str,
    turn: int,
    caps: MessagingCapabilities,
    language: str,
    greeting: str | None,
) -> list[Outgoing]:
    return render_reply([TextPart(text=line)], turn, caps, language, greeting=greeting)


def _apology(
    turn: int, caps: MessagingCapabilities, language: str, greeting: str | None
) -> list[Outgoing]:
    return _line(texts.FAILURE[language], turn, caps, language, greeting)


async def recover(
    deps: TurnDeps,
    business_id: uuid.UUID,
    payload: WhatsappTurnPayload,
    report: TurnReport,
) -> None:
    """Send what the contact's newest chat's last turn stored and never sent (the
    process died between the ending and the send). Parts that have a row are never
    sent again. Only while that reply is still the last word: when the customer has
    written since (something is unanswered), the answer to that replaces it and the old
    one is not sent ahead of it."""
    async with deps.side() as session:
        if await is_blocked(session, business_id, payload.contact_id):
            return  # T321: nothing is sent to a blocked contact, not even a lost send
        chat = await latest_contact_chat(
            session, business_id, payload.contact_id, CHANNEL
        )
        if chat is None:
            return
        rows = await read_events(session, business_id, chat.conversation_id)
        row = (
            await session.execute(
                _LOAD,
                {
                    "b": business_id,
                    "contact": payload.contact_id,
                    "connection": payload.connection_id,
                },
            )
        ).first()
        superseded = bool(
            await read_unanswered(session, business_id, payload.contact_id)
        )
    if not rows or row is None or row.status != "active" or superseded:
        return
    destination = Destination(
        business_id,
        payload.connection_id,
        payload.contact_id,
        chat.conversation_id,
        rows[-1].turn,
        row.provider_account_id,
        row.provider_user_id,
        row.phone if row.phone_verified else None,
    )
    sent = await deliver_turn(
        deps, destination, report, min_age_seconds=RECOVER_AFTER_SECONDS
    )
    _add(report.sent, sent)
    await _after_refusal(deps, destination, sent, hers=True)
