"""Append-only history of a business: the one function every mutating service calls.

`record` writes one `public.audit_events` row in the CALLER's transaction. It takes the
caller's session (`UserSessionDep`, ADR-017) and never opens one, so Row-Level Security
decides, and a failed audit write fails the request and keeps nothing (architecture
invariant 13). The actor is `auth.uid()` in the database, never an argument that
could be forged; the database also makes the row's `id` and `created_at`.

THE PAYLOAD RULE. A payload carries codes, ids, counts and flags, never secrets, tokens,
names, contact details or message text. This module checks FORMAT, not meaning. `record`
refuses, before any SQL:

- more than 8 keys, or a key that is not `^[a-z][a-z0-9_]{0,39}$`;
- a value that is not `str`, `int`, `bool` or `None` (a float, list, dict, bytes or UUID
  object is refused: the caller passes `str(uuid)`);
- a `str` value that is not `^[A-Za-z0-9_./:+-]{1,64}$`: ASCII only, no space, no
  Hebrew, no `@`, at most 64 characters;
- compact JSON over 1,024 bytes (reachable only through large integers).

WHAT THIS DOES NOT STOP. The format guard keeps sentences, Hebrew text and email
addresses out. It does not keep out anything that looks like a code: a phone number
(`+972501234567`, or an `int`), a transliterated name (`Dana_Cohen`) or a short token
passes. So the rule is also a review rule: every caller passes only enum values, ids,
counts and flags, and the reviewer of the task that adds a caller checks what goes in. A
caller that needs more widens this module in its own task, reviewed by
`security-reviewer`.

An error names the rule and, for a value, the key; it never contains the refused value,
and for a bad key it gives the key's position, not its text. `record` writes no log
line: the row is the record.

This module imports no other module (overview section 3).
"""

import datetime
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class AuditAction(StrEnum):
    """`noun.verb`, the format of the `audit_events_action_check` constraint. The only
    source of `action` values: a later module adds its own here."""

    BUSINESS_CREATED = "business.created"
    BUSINESS_MEMBER_ADDED = "business_member.added"
    # T384: written by `private.erase_customer` (SQL, no actor), never through `record`.
    CUSTOMER_ERASED = "customer.erased"
    BRAIN_ENTRY_CREATED = "brain_entry.created"
    BRAIN_ENTRY_UPDATED = "brain_entry.updated"
    BRAIN_ENTRY_DELETED = "brain_entry.deleted"
    BRAIN_CHANGE_UNDONE = "brain_change.undone"
    BRAIN_NONE_RECORDED = "brain_none.recorded"
    BRAIN_NONE_UNDONE = "brain_none.undone"
    PROPOSAL_SUGGESTED = "proposal.suggested"
    PROPOSAL_SUPERSEDED = "proposal.superseded"
    PROPOSAL_APPROVED = "proposal.approved"
    PROPOSAL_REJECTED = "proposal.rejected"
    # T209: a person said a near name is the same service or employee.
    PROPOSAL_LINKED = "proposal.linked"
    SNAPSHOT_PUBLISHED = "snapshot.published"
    SNAPSHOT_ROLLED_BACK = "snapshot.rolled_back"
    MESSAGE_TAKEN = "message.taken"
    HANDOFF_REQUESTED = "handoff.requested"
    # T301: the booking tools. Codes and ids only: never a name, a phone or a note.
    BOOKING_CREATED = "booking.created"
    LEAD_CAPTURED = "lead.captured"
    # T315: a customer's WhatsApp message that was not answered on purpose (outside the
    # 24-hour window). A code only, never the text.
    CHANNEL_MESSAGE_SKIPPED = "channel.message_skipped"
    # A business got its WhatsApp connection (T315: the simulator's, made by the CLI as
    # the owner; T318: Meta's).
    CHANNEL_CONNECTED = "channel.connected"
    # T318: the owner removed the number ("ניתוק"), or a check found it refused (a
    # code).
    # Ids and codes only: never the token, the number or the name Meta shows.
    CHANNEL_DISCONNECTED = "channel.disconnected"
    CHANNEL_NEEDS_RECONNECT = "channel.needs_reconnect"
    # T303 (ADR-034): a business's Google Calendar connection made, removed, or found
    # expired or revoked (by whichever process saw it; the job has no actor). Ids and
    # codes only: never a token, a code, a state or an address.
    INTEGRATION_CONNECTED = "integration.connected"
    INTEGRATION_DISCONNECTED = "integration.disconnected"
    INTEGRATION_NEEDS_RECONNECT = "integration.needs_reconnect"
    # T306 (ADR-036): an owner or administrator started a simulation of the draft. Ids,
    # the mode and counts only.
    SIMULATION_RUN_STARTED = "simulation.run_started"
    # T452 (ADR-038): a business's billing details saved by an owner or administrator
    # (the count of fields only), and a subscription started or moved along its state
    # machine (codes and ids only: never a name, a tax id or an address).
    BILLING_ACCOUNT_UPDATED = "billing_account.updated"
    BILLING_SUBSCRIPTION_STARTED = "billing_subscription.started"
    BILLING_SUBSCRIPTION_MOVED = "billing_subscription.moved"
    # T455 (ADR-040): a discount an operator added (its kind and the amount or basis
    # points, never its reason text), a period closed into a statement (ids, totals and
    # counts), and a period that could not be rated (a code; retried an hour later).
    BILLING_ADJUSTMENT_ADDED = "billing_adjustment.added"
    BILLING_PERIOD_CLOSED = "billing_period.closed"
    BILLING_PERIOD_CLOSE_FAILED = "billing_period.close_failed"
    # T457 (ADR-041): a card put on file (the provider and whether it replaced one:
    # never a token, a number or a date), a statement held for review and released,
    # and the charges: paid, declined, refused before any provider call, or still not
    # known after a day of looking (codes, ids and amounts only).
    BILLING_PAYMENT_METHOD_SAVED = "billing_payment_method.saved"
    BILLING_STATEMENT_HELD = "billing_statement.held"
    BILLING_STATEMENT_RELEASED = "billing_statement.released"
    BILLING_CHARGE_SUCCEEDED = "billing_charge.succeeded"
    BILLING_CHARGE_FAILED = "billing_charge.failed"
    BILLING_CHARGE_REFUSED = "billing_charge.refused"
    BILLING_CHARGE_UNRESOLVED = "billing_charge.unresolved"
    # T460 (ADR-041 note): an owner or administrator agreed to be charged automatically
    # and started adding a card (the wording's version only; the actor and the time are
    # the row's), came back from the card page (the attempt's one job is queued), and
    # an attempt that ended with no card saved (a code; the job has no actor). All
    # target the card the attempt would save.
    BILLING_CARD_CONSENTED = "billing_card.consent_given"
    BILLING_CARD_RETURNED = "billing_card.returned"
    BILLING_CARD_SETUP_FAILED = "billing_card.setup_failed"
    # T458 (ADR-038 note, plan 3.8): in shadow, a customer's turn or booking the plan
    # would have limited (a reason, a metric, counts and the chat's id; never a phone,
    # a contact id, a name or text). The job principal writes it, with no actor.
    BILLING_ENTITLEMENT_WOULD_LIMIT = "billing_entitlement.would_limit"
    # T309 (ADR-042): an owner or administrator wrote to a customer from "שיחות" (the
    # chat's id only: never the text) and gave a paused chat back to the receptionist.
    STAFF_REPLY_CREATED = "staff_reply.created"
    CONVERSATION_RESUMED = "conversation.resumed"
    # T321 (ADR-043): an owner or administrator blocked or unblocked a contact (the
    # block's id as the target; the contact's id, the chat's id and the reason's code in
    # the payload: never a phone, a name or a word she wrote).
    CONTACT_BLOCKED = "contact.blocked"
    CONTACT_UNBLOCKED = "contact.unblocked"
    # T367: an owner or administrator opened a customer's full number (the chat as the
    # target, the contact's id in the payload: never a digit of the number).
    CONTACT_PHONE_VIEWED = "contact.phone_viewed"
    ONBOARDING_STARTED = "onboarding.started"
    ONBOARDING_STATE_MOVED = "onboarding.state_moved"
    ONBOARDING_SOURCES_SAID = "onboarding.sources_said"
    ONBOARDING_SKIPPED = "onboarding.skipped"
    # T224: an optional question the owner went past on purpose with "ממשיכים".
    ONBOARDING_PASSED = "onboarding.passed"
    # T235 (ADR-035, rule C): a bare "yes" approved the one suggestion the setup
    # agent offered. The turn and the proposal's id only.
    ONBOARDING_CONFIRMED = "onboarding.confirmed"
    # T206 (ADR-026): an uploaded document, added or put in the queue again by a person;
    # read or failed by the job, which has no actor. T378: "finished" of an upload,
    # which is what starts the reading, by the person who sent it.
    KNOWLEDGE_SOURCE_ADDED = "knowledge_source.added"
    KNOWLEDGE_SOURCE_UPLOAD_FINISHED = "knowledge_source.upload_finished"
    KNOWLEDGE_SOURCE_QUEUED_AGAIN = "knowledge_source.queued_again"
    KNOWLEDGE_SOURCE_READ = "knowledge_source.read"
    KNOWLEDGE_SOURCE_FAILED = "knowledge_source.failed"
    # T331 (ADR-030): the calendar reconciler removed an event our booking made in the
    # owner's Google Calendar with no `bookings` row behind it (the job has no actor).
    # `reason` and `provider` codes only: never an event id, a key, a time or text.
    CALENDAR_EVENT_REMOVED = "calendar_event.removed"
    # T347 (ADR-046): our own diary. Ids, codes, counts and flags only: never a name, a
    # phone, a time or an owner's question.
    DIARY_RULES_UPDATED = "diary_rules.updated"
    DIARY_MODE_CHANGED = "diary_mode.changed"
    # T354: the pause in which the diary's appointments are copied back to Google began
    # (how many are ahead), and the owner stayed (how many copies to take back). Google
    # as the calendar again is `diary_mode.changed`.
    DIARY_COPY_STARTED = "diary_copy.started"
    DIARY_COPY_STOPPED = "diary_copy.stopped"
    DIARY_STAFF_CREATED = "diary_staff.created"
    DIARY_STAFF_UPDATED = "diary_staff.updated"
    DIARY_TIME_OFF_ADDED = "diary_time_off.added"
    DIARY_TIME_OFF_REMOVED = "diary_time_off.removed"
    DIARY_APPOINTMENT_ADDED = "diary_appointment.added"
    DIARY_APPOINTMENT_MOVED = "diary_appointment.moved"
    DIARY_APPOINTMENT_CANCELLED = "diary_appointment.cancelled"
    DIARY_APPOINTMENT_NO_SHOW = "diary_appointment.no_show"
    DIARY_APPOINTMENT_NO_SHOW_UNDONE = "diary_appointment.no_show_undone"
    # T373: the gift of a regular customer. Numbers and flags only: never its words.
    DIARY_GIFT_RULE_SAVED = "diary_gift.rule_saved"
    DIARY_GIFT_GIVEN = "diary_gift.given"
    DIARY_GIFT_UNDONE = "diary_gift.undone"
    # T394: the salon's waiting list. Ids, the kind and flags: never who waits.
    DIARY_WAITLIST_ADDED = "diary_waitlist.added"
    DIARY_WAITLIST_CALLED = "diary_waitlist.called"
    DIARY_WAITLIST_REMOVED = "diary_waitlist.removed"
    DIARY_WAITLIST_SWITCHED = "diary_waitlist.switched"
    # T351: the draft the setup offers. The target is the business.
    DIARY_DRAFT_MADE = "diary_draft.made"
    DIARY_DRAFT_ANSWERED = "diary_draft.item_answered"
    DIARY_DRAFT_PERSON_SET = "diary_draft.person_set"
    DIARY_DRAFT_DECLINED = "diary_draft.declined"
    DIARY_DRAFT_DISCARDED = "diary_draft.discarded"
    DIARY_DRAFT_CONFIRMED = "diary_draft.confirmed"


class AuditTarget(StrEnum):
    """What `target_id` names, the format of the `audit_events_target_type_check`
    constraint."""

    BUSINESS = "business"
    USER = "user"
    BRAIN_ENTRY = "brain_entry"
    BRAIN_CHANGE = "brain_change"  # the `change_id` of one owner's save
    BRAIN_NONE = "brain_none"  # a row of `brain_nones`
    PROPOSAL = "proposal"
    SNAPSHOT = "snapshot"
    MESSAGE_TAKEN = "message_taken"
    HANDOFF = "handoff"
    BOOKING = "booking"
    LEAD = "lead"
    ONBOARDING_SESSION = "onboarding_session"  # its id is the business's
    KNOWLEDGE_SOURCE = "knowledge_source"
    INTEGRATION = "integration"  # a row of `integrations`
    CHANNEL_CONNECTION = "channel_connection"  # a row of `channel_connections` (T318)
    SIMULATION_RUN = "simulation_run"  # a row of `simulation_runs`
    DIARY_STAFF = "diary_staff"  # a row of `diary_staff`
    DIARY_TIME_OFF = "diary_time_off"  # a row of `diary_time_off`
    DIARY_APPOINTMENT = "diary_appointment"  # a row of `diary_appointments`
    DIARY_WAITLIST = "diary_waitlist"  # a row of `diary_waitlist`
    BILLING_ACCOUNT = "billing_account"  # a business's row of `billing_accounts`
    BILLING_SUBSCRIPTION = "billing_subscription"  # a row of `billing_subscriptions`
    BILLING_ADJUSTMENT = "billing_adjustment"  # a row of `billing_adjustments`
    BILLING_STATEMENT = "billing_statement"  # a row of `billing_statements`
    BILLING_PAYMENT_METHOD = "billing_payment_method"  # `billing_payment_methods`
    BILLING_CHARGE = "billing_charge"  # a row of `billing_charges`
    STAFF_REPLY = "staff_reply"  # a row of `staff_replies` (T309)
    CONVERSATION = "conversation"  # a row of `conversations` (T309)
    CONTACT_BLOCK = "contact_block"  # a row of `contact_blocks` (T321)
    BOOKING_CLAIM = (
        "booking_claim"  # a row of `booking_claims` (T331: the orphan's claim)
    )


AuditValue = str | int | bool | None


class AuditPayloadError(ValueError):
    """The payload broke the rule in the module docstring. The text never holds the
    refused value."""


_MAX_KEYS = 8
_MAX_BYTES = 1024
_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")
_CODE = re.compile(r"[A-Za-z0-9_./:+-]{1,64}")

# Named columns only: the server makes `id`, `actor_user_id` and `created_at`.
_INSERT_SQL = (
    "insert into public.audit_events "
    "(business_id, action, target_type, target_id, payload) "
    "values (:business_id, :action, :target_type, :target_id, cast(:payload as jsonb))"
)


def _compact(payload: Mapping[str, AuditValue] | None) -> str:
    """The payload as compact JSON text, or `AuditPayloadError`."""
    if payload is None:
        return "{}"
    if not isinstance(payload, Mapping):
        raise AuditPayloadError("payload must be a mapping of keys to codes")
    if len(payload) > _MAX_KEYS:
        raise AuditPayloadError(f"payload has more than {_MAX_KEYS} keys")
    for position, (key, value) in enumerate(payload.items(), start=1):
        if not isinstance(key, str) or _KEY.fullmatch(key) is None:
            raise AuditPayloadError(
                f"payload key #{position} must match {_KEY.pattern}"
            )
        if value is None or isinstance(value, bool | int):
            continue
        if not isinstance(value, str):
            raise AuditPayloadError(
                f"payload value of key {key} must be str, int, bool or None"
            )
        if _CODE.fullmatch(value) is None:
            raise AuditPayloadError(
                f"payload value of key {key} must match {_CODE.pattern}"
            )
    try:
        compact = json.dumps(dict(payload), separators=(",", ":"), ensure_ascii=True)
    except ValueError:  # an integer with too many digits to write out
        raise AuditPayloadError(f"payload is over {_MAX_BYTES} bytes") from None
    if len(compact.encode("ascii")) > _MAX_BYTES:
        raise AuditPayloadError(f"payload is over {_MAX_BYTES} bytes")
    return compact


async def record(
    session: AsyncSession,
    *,
    business_id: uuid.UUID,
    action: AuditAction,
    target_type: AuditTarget,
    target_id: uuid.UUID,
    payload: Mapping[str, AuditValue] | None = None,
) -> None:
    """Write one event in the caller's transaction. Refuses a bad `action`,
    `target_type` or payload before any SQL (`AuditPayloadError`). The insert policy
    needs the caller to be a member of `business_id`, so a first event for a new
    business comes after its membership insert."""
    if not isinstance(action, AuditAction):
        raise AuditPayloadError("action must be an AuditAction")
    if not isinstance(target_type, AuditTarget):
        raise AuditPayloadError("target_type must be an AuditTarget")
    body = _compact(payload)
    await session.execute(
        text(_INSERT_SQL),
        {
            "business_id": business_id,
            "action": action.value,
            "target_type": target_type.value,
            "target_id": target_id,
            "payload": body,
        },
    )


_SELECT_EVENT_TIME = (
    "select min(created_at) from public.audit_events where business_id = :business_id "
    "and action = :action and target_id = :target_id"
)


async def event_time(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    target_id: uuid.UUID,
) -> datetime.datetime | None:
    """When the business's first event of `action` about `target_id` was written, or
    None with none. Read in the caller's session, so Row-Level Security decides (T460:
    how the billing screen learns where a card attempt stands)."""
    found = await session.execute(
        text(_SELECT_EVENT_TIME),
        {
            "business_id": business_id,
            "action": action.value,
            "target_id": target_id,
        },
    )
    at: datetime.datetime | None = found.scalar_one()
    return at


async def has_event(
    session: AsyncSession, business_id: uuid.UUID, action: AuditAction
) -> bool:
    """Whether the business has any event of `action`. Read in the caller's session, so
    Row-Level Security decides (T370: whether the business was ever published)."""
    found = await session.execute(
        text(
            "select exists (select 1 from public.audit_events "
            "where business_id = :business_id and action = :action)"
        ),
        {"business_id": business_id, "action": action.value},
    )
    return bool(found.scalar_one())


@dataclass(frozen=True)
class StateMoveEvent:
    """One `onboarding.state_moved` event as the setup screen reads it: when, the
    state it went to, the chapter it went to (None on an event written before
    chapters existed) and the requirement it opened (None unless it had one). Codes
    only: nothing else of the payload is returned."""

    at: datetime.datetime
    to_state: str | None
    chapter: str | None
    requirement: str | None


# The newest `MAX_MOVES` events, oldest first: the chat needs which chapter each recent
# turn was in, and a session that moved back and forth for years must not grow a read.
MAX_MOVES = 200
_SELECT_MOVES = (
    "select created_at, to_state, chapter, requirement from ("
    "select created_at, id, payload ->> 'to' as to_state, "
    "payload ->> 'chapter' as chapter, payload ->> 'requirement' as requirement "
    "from public.audit_events "
    "where business_id = :business_id and action = :action "
    "order by created_at desc, id desc limit :limit"
    ") newest order by created_at, id"
)


def _code(value: object) -> str | None:
    """A payload value that is a code, else None (the format `record` enforces)."""
    return value if isinstance(value, str) and _CODE.fullmatch(value) else None


async def read_state_moves(
    session: AsyncSession, business_id: uuid.UUID
) -> list[StateMoveEvent]:
    """This business's newest `onboarding.state_moved` events (`MAX_MOVES`), oldest
    first, with codes only (T224: the chat's chapters and the requirement a move
    opened). Read in the caller's session, so Row-Level Security decides: a member
    sees their own business's events, a stranger none. `authenticated` already holds
    SELECT on `audit_events` under the membership policy; nothing is granted."""
    found = await session.execute(
        text(_SELECT_MOVES),
        {
            "business_id": business_id,
            "action": AuditAction.ONBOARDING_STATE_MOVED.value,
            "limit": MAX_MOVES,
        },
    )
    return [
        StateMoveEvent(
            at=row["created_at"],
            to_state=_code(row["to_state"]),
            chapter=_code(row["chapter"]),
            requirement=_code(row["requirement"]),
        )
        for row in found.mappings().all()
    ]


_SELECT_BY_DAY = (
    "select (created_at at time zone :zone)::date as day, "
    "payload ->> 'event' as event, payload ->> 'reason' as reason, count(*) as n "
    "from public.audit_events where business_id = :business_id and action = :action "
    "and created_at >= :start and created_at < :end group by 1, 2, 3"
)


async def count_by_day(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    start: datetime.datetime,
    end: datetime.datetime,
    time_zone: str,
) -> dict[tuple[datetime.date, str, str], int]:
    """How many events of `action` the business has in `[start, end)` (aware instants),
    by local day of `time_zone` (an IANA name) and the `event` and `reason` codes of
    the payload (an empty string when a payload lacks one). Counts only, for a person's
    own screen or script (T458: the would-limit records of `make billing-shadow`).
    Read in the caller's session, so Row-Level Security decides: a member sees their
    own business's events. `authenticated` already holds SELECT under the membership
    policy; nothing is granted."""
    found = await session.execute(
        text(_SELECT_BY_DAY),
        {
            "business_id": business_id,
            "action": action.value,
            "start": start,
            "end": end,
            "zone": time_zone,
        },
    )
    return {
        (row["day"], row["event"] or "", row["reason"] or ""): int(row["n"])
        for row in found.mappings().all()
    }
