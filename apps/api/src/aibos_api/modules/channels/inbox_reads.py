"""What "שיחות" reads (T309 step 3, ADR-042): the owner's list of customers and the
detail
of one chat. Any member reads (BEFORE_PILOT "Who may read chats"); every statement
runs in
the caller's own session, so Row-Level Security decides, and every one is filtered by
the
business as well.

ONE ROW PER CONTACT. The rows are WhatsApp chats only (`conversations.channel =
'whatsapp'` with a contact): the playground's chats and a simulation's never appear, and
because every count and the cost are read through those chats, a simulated booking,
handoff or model call can change none of them (`bookings.simulated` is also checked, as
a second line). The row's OUTCOME is the contact's NEWEST chat's, by the priority in
`outcome_of`; its counts and cost are over all the contact's chats. A chat is PAUSED by
`chat_state`'s rule; a contact is paused when its newest chat is. A paused contact WAITS
(T360) until a person of the business answers her (`chat_state`'s ANSWERED): then the
outcome is `staff_answered`, `paused` still true. A blocked contact never waits.

COUNTS (per chat, then summed): `handoffs`, `bookings`, `messages_taken` (the tool that
takes a message), `leads`, `unanswered` (turns whose reply was the outcome `unknown`: a
question she could not answer), `failed_turns` (a turn that ended in a failure that
reached the customer's chat: not the silent records `paused`, `duplicate` and
`interrupted`, and not a try that is repeated, T381) and `refused_tools` (a tool call
the code refused). The OUTCOME `failed`
is either of the last two, or a chat whose message waits for its next try. Cost is the
sum of `llm_calls.cost_usd` of the contact's chats, in USD.

ORDER AND PAGES: those who wait, then the paused ones already answered, then the rest;
in each the newest message first, then the contact's id (a total order). A page is
`INBOX_PAGE_SIZE` rows; the cursor is the last row's sort key (with that rank),
opaque to the caller, so a contact that moves between two requests is seen at most once
more or once less, never twice in a page. The filters are `paused` ("ממתינות לך": those
who wait),
`unanswered` ("שאלה ללא מענה", any chat of the contact) and `blocked` ("חסומים", T321).
A BLOCKED contact (an open `contact_blocks` row, ADR-043, the owner's Q2) is listed
ONLY under `blocked`: she is out of `all`, `paused` and `unanswered` and of their
totals, so a spammer never climbs the list; `totals.blocked` counts her. `totals`
counts the unfiltered list of the others.

HOW IT IS READ (T380), so that a business with many customers opens as fast as one with
few: first WHO is on the page (`_find`), then the counts, the cost, the name and the
last message of those customers only. The whole list walks the newest messages in an
index and stops when the page is full; a filter looks at the customers it may hold. The
numbers of `totals`, and the badge's (`count_waiting`), are counts of their own.

SEARCH (T367) finds its page among all the customers of the filter with one more
condition, so its order, cursor, filters and blocked rule are the list's: a blocked
contact is found only under `blocked`. It matches, over every contact: a name she gave
(any of them), the words of her last message, and digits (`number_terms`) in her
WhatsApp number or a number she left. The words arrive in a body, are bound as values
and compared as plain text, and are never logged.

NUMBERS. Her WhatsApp number is never sent whole in the list, a search or a chat, to
any role: its last four digits only (`phone_reveal` opens it, and records that). A
number she left in a message or a lead goes whole to an owner or an administrator only,
and not even then when it is her WhatsApp number (which is what the tools store on
WhatsApp). The name is the newest one she gave (`tools.customer_name_sql`). Nothing here
is logged."""

import base64
import binascii
import json
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Final, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import Row, TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.channels.blocks import held_sql, open_block_sql
from aibos_api.modules.channels.chat_state import (
    WINDOW_HOURS,
    ChatState,
    read_chat_state,
    staff_answered_sql,
)
from aibos_api.modules.channels.inbox import NOT_TAKEN_SQL
from aibos_api.modules.channels.turn import IDLE_SECONDS, greeting_carried
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.receptionist import TurnView, read_events, turn_views
from aibos_api.modules.receptionist.conversations import (
    EventRow,
    message_of,
    retried_turns,
)
from aibos_api.modules.receptionist.models import ActionRecord, FailureCode, StoredReply
from aibos_api.modules.receptionist.whatsapp_texts import WINDOW_CLOSED_MARKER
from aibos_api.modules.tools import (
    chat_tool_counts_sql,
    customer_name_sql,
    given_matches_sql,
    handed_off_sql,
    number_matches_sql,
    read_chat_handoffs,
    read_chat_leads,
    read_chat_messages_taken,
    read_contact_bookings,
)

__all__ = [
    "MANAGERS",
    "Cursor",
    "CursorError",
    "InboxDetail",
    "InboxFilter",
    "InboxPage",
    "InboxRow",
    "NumberTerms",
    "SearchRequest",
    "WaitingChats",
    "count_waiting",
    "decode_cursor",
    "encode_cursor",
    "number_terms",
    "outcome_of",
    "read_detail",
    "read_page",
]

READERS: Final = frozenset(Role)
# Who reads a full number (T367-1); the list and the chat mask it from the others.
MANAGERS: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})
MAX_QUERY_CHARS: Final = 100
Outcome = Literal[
    "paused",
    "staff_answered",
    "handed_off",
    "booked",
    "message_taken",
    "lead",
    "unanswered",
    "failed",
    "answered",
]
InboxFilter = Literal["all", "paused", "unanswered", "blocked"]
DeliveryState = Literal[
    "queued", "pending", "sent", "unknown", "failed", "delivered", "read"
]
# Turn endings that are records and not failures: the chat is paused, the same words
# again, a turn handed back to be answered by the next one.
_QUIET_CODES: Final = ("paused", "duplicate", "interrupted")
PREVIEW_CHARS: Final = 120


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InboxCounts(_Model):
    chats: int
    handoffs: int
    bookings: int
    messages_taken: int
    leads: int
    unanswered: int
    failed_turns: int
    refused_tools: int


class InboxRow(_Model):
    """One customer. `conversation_id` is her newest chat (the detail's key)."""

    contact_id: uuid.UUID
    conversation_id: uuid.UUID
    customer_name: str | None  # the newest name she gave; None: none
    phone_last4: str | None  # None: no number; the screen says so
    started_at: datetime  # the newest chat's
    last_message_at: datetime
    last_message_kind: str | None  # `text`, `audio`, `image`...; None: nothing yet
    last_message_preview: str | None  # None for a message with no text
    outcome: Outcome
    paused: bool
    blocked: bool  # an open block (T321): listed under the filter `blocked` only
    counts: InboxCounts
    cost_usd: float


class InboxTotals(_Model):
    """The three counts are of the contacts that are not blocked; `blocked` counts the
    blocked ones."""

    contacts: int
    waiting: int  # paused and not answered yet
    unanswered: int  # contacts with a question she could not answer
    blocked: int


class WaitingChats(_Model):
    """How many customers wait for a person: `totals.waiting` of the list."""

    waiting: int


class InboxPage(_Model):
    rows: list[InboxRow]
    next_cursor: str | None
    totals: InboxTotals


class InboxTurn(_Model):
    """A turn as the owner reads it. A turn whose `failure_code` is `paused` is a silent
    record: she did not answer it, the customer wrote while she was paused."""

    turn: int
    at: datetime
    customer_text: str
    # What code put before her reply in the chat's first message (T313): the salon's
    # greeting, only when that message went out. Never part of `reply`.
    greeting: str | None
    state: Literal["running", "replied", "failed"]
    reply: StoredReply | None
    failure_code: FailureCode | None
    actions: list[ActionRecord]


class StaffReplyView(_Model):
    """What a person of the business wrote, and how far its delivery is: `queued` until
    the worker has a row for it, then the provider's status, forward only."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    created_at: datetime
    text: str
    author_id: uuid.UUID
    delivery_status: DeliveryState
    delivery_status_at: datetime | None
    delivery_error_code: str | None


class HandoffView(_Model):
    id: uuid.UUID
    reason: str
    summary: str
    created_at: datetime


class MessageTakenView(_Model):
    id: uuid.UUID
    customer_name: str
    phone: str | None  # a number she left, whole: see NUMBERS above
    phone_last4: str
    message: str
    created_at: datetime


class LeadView(_Model):
    id: uuid.UUID
    customer_name: str
    phone: str | None  # a number she left, whole: see NUMBERS above
    phone_last4: str
    service_name: str | None
    note: str
    created_at: datetime


class BookingView(_Model):
    """`conversation_id` is None once the chat it was made in was deleted (T384)."""

    id: uuid.UUID
    conversation_id: uuid.UUID | None
    service_name: str
    starts_at: datetime
    ends_at: datetime
    customer_name: str
    created_at: datetime


class BlockView(_Model):
    """One block period of the contact (T321). `unblocked_at` is None while it is open.
    `*_by_you`: the caller did it; no member's name exists, so the screen says "you" or
    "another user of the business". `reason` is one of four codes or None."""

    id: uuid.UUID
    reason: str | None
    blocked_at: datetime
    blocked_by_you: bool
    unblocked_at: datetime | None
    unblocked_by_you: bool | None


class HeldMessageView(_Model):
    """A message she sent that no turn took because she was blocked (or it was waiting
    when she was): never answered, readable here. `text` is None for a voice note or a
    picture."""

    id: uuid.UUID
    at: datetime  # when she sent it
    kind: str
    text: str | None


class ChatSummary(_Model):
    conversation_id: uuid.UUID
    started_at: datetime
    outcome: Outcome
    current: bool  # the one being read


class InboxDetail(_Model):
    conversation_id: uuid.UUID
    contact_id: uuid.UUID
    customer_name: str | None  # the newest name she gave; None: none
    phone_last4: str | None
    started_at: datetime
    version: int | None  # the version this chat is pinned to
    outcome: Outcome
    paused: bool
    blocked: bool  # the contact has an open block (T321); `block` is it
    block: BlockView | None
    block_history: list[BlockView]  # every period, newest first, the open one included
    # Oldest sent first, the newest `limit` of them. They are the CONTACT's, not this
    # chat's (an inbound message has no chat: `store.py`), so a screen shows them in a
    # chat's timeline only when `newest_chat` is true (T321 review R2); the fold in the
    # details stays contact-wide.
    held_messages: list[HeldMessageView]
    newest_chat: bool  # this is the contact's newest chat
    resumed: bool
    live: bool  # the contact's newest chat, not given back, not gone quiet for a day
    window_open: bool
    window_closes_at: datetime | None
    turns: list[InboxTurn]
    staff_replies: list[StaffReplyView]
    handoffs: list[HandoffView]
    messages_taken: list[MessageTakenView]
    leads: list[LeadView]
    bookings: list[BookingView]  # the contact's, in every chat, never a simulated one
    other_chats: list[ChatSummary]
    cost_usd: float  # this chat's


# --- the search ---------------------------------------------------------------------


def _words(value: str) -> str:
    """Refuses what no database text holds: a NUL or a lone surrogate. The message
    never holds the words."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("the search is not valid text") from None
    if "\x00" in value:
        raise ValueError("the search is not valid text")
    return value


class SearchRequest(BaseModel):
    """`query` is trimmed, 1 to 100 characters, and read as plain text. `filter` and
    `cursor` are the list's."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS
        ),
        AfterValidator(_words),
    ]
    filter: InboxFilter = "all"
    cursor: Annotated[str, StringConstraints(max_length=300)] | None = None


@dataclass(frozen=True)
class NumberTerms:
    """The digits a search asks numbers for; None asks for nothing. `full`: anywhere in
    a number; `local`: at its start (`050...` as `97250...`); `tail`: in its last four
    digits only."""

    full: str | None
    local: str | None
    tail: str | None


_NO_NUMBER: Final = NumberTerms(None, None, None)
# ASCII digits only, on purpose: any other digit is a word, never a number.
_NUMBER: Final = re.compile(r"[0-9+()\-]*")
_LAST: Final = 4
# From how many digits a leading 00 is the international prefix, not part of a run.
_WHOLE: Final = 10


def number_terms(query: str, *, manager: bool) -> NumberTerms:
    """Which numbers `query` asks for. Only a query of digits, spaces and `+ - ( )`
    asks for any (spaces of any kind, and the invisible direction marks a copied number
    carries, are dropped first). A manager asks for the digits anywhere, and may write
    a whole number as `+972 (0)...` or `00972...`; anyone else asks for at most four,
    against the last four only: five or more ask for none."""
    kept = "".join(
        c for c in query if not c.isspace() and unicodedata.category(c) != "Cf"
    )
    if not _NUMBER.fullmatch(kept):
        return _NO_NUMBER
    digits = "".join(c for c in kept if c not in "+()-")
    if not digits:
        return _NO_NUMBER
    if manager:
        bare = "".join(c for c in kept.replace("(0)", "") if c not in "+()-")
        digits = bare or digits  # "(0)" typed alone is the digit
        if digits.startswith("00") and len(digits) >= _WHOLE:
            digits = digits[2:]
        local = "972" + digits[1:] if digits.startswith("0") else None
        return NumberTerms(full=digits, local=local, tail=None)
    if len(digits) > _LAST:
        return _NO_NUMBER
    return NumberTerms(full=None, local=None, tail=digits)


# --- the outcome ---------------------------------------------------------------------


def outcome_of(
    *,
    paused: bool,
    answered: bool,
    handoffs: int,
    bookings: int,
    messages_taken: int,
    leads: int,
    unanswered: int,
    failures: int,
) -> Outcome:
    """The first that holds: paused (`staff_answered` when a person answered her),
    handed off, booked, message taken, lead, unanswered, failed, answered."""
    if paused:
        return "staff_answered" if answered else "paused"
    if handoffs:
        return "handed_off"
    if bookings:
        return "booked"
    if messages_taken:
        return "message_taken"
    if leads:
        return "lead"
    if unanswered:
        return "unanswered"
    if failures:
        return "failed"
    return "answered"


# --- the cursor ---------------------------------------------------------------------


class CursorError(ValueError):
    """The cursor is not one this API gave."""


# The list's ranks, highest first: waiting, paused and answered, the rest.
_RANKS: Final = (0, 1, 2)


class Cursor(_Model):
    rank: int
    at: datetime
    contact_id: uuid.UUID


def encode_cursor(rank: int, at: datetime, contact_id: uuid.UUID) -> str:
    raw = json.dumps([rank, at.isoformat(), str(contact_id)])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(value: str) -> Cursor:
    try:
        padded = value + "=" * (-len(value) % 4)
        found = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        if (
            not isinstance(found, list)
            or len(found) != 3
            or found[0] not in _RANKS
            or not isinstance(found[1], str)
            or not isinstance(found[2], str)
        ):
            raise CursorError("shape")
        at = datetime.fromisoformat(found[1])
        if at.tzinfo is None:
            raise CursorError("zone")
        # In UTC: Python reads offsets that Postgres refuses (`+23:00`).
        at = at.astimezone(UTC)
        return Cursor(rank=int(found[0]), at=at, contact_id=uuid.UUID(found[2]))
    except CursorError:
        raise
    except (ValueError, OverflowError, binascii.Error, TypeError):
        raise CursorError("cursor") from None


def _bad_cursor(where: Literal["query", "body"]) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        422,
        "The cursor is not valid.",
        details=[ErrorDetail(loc=[where, "cursor"], msg="invalid", type="cursor")],
    )


# --- the statements -----------------------------------------------------------------


def _count(table: str, extra: str = "") -> str:
    return (
        f"(select count(*) from public.{table} x where x.business_id = c.business_id "
        f"and x.conversation_id = c.id{extra})"
    )


_UNKNOWN = " and x.kind = 'reply' and x.payload ->> 'outcome' = 'unknown'"
_FAILED = (
    " and x.kind = 'turn_failed' and x.payload ->> 'code' <> all(:quiet) "
    "and x.payload ->> 'retry' is distinct from 'true'"
)

# T381: the chat's last turn is a try that will be repeated: nothing answered it yet.
_RETRYING = (
    "exists (select 1 from public.conversation_events x "
    "where x.business_id = c.business_id and x.conversation_id = c.id "
    "and x.kind = 'turn_failed' and x.payload ->> 'retry' = 'true' "
    "and x.turn = (select max(y.turn) from public.conversation_events y "
    "where y.business_id = c.business_id and y.conversation_id = c.id))"
)

# Per chat, one row: the counts, the cost, whether it was given back and how long it has
# been quiet. `rn` = 1 is the contact's newest chat.
_STATS = (
    "select c.id as chat_id, c.contact_id, c.created_at as started_at, "
    "row_number() over (partition by c.contact_id order by c.created_at desc, c.id "
    "desc) as rn, "
    f"{chat_tool_counts_sql('c')}, "
    "exists (select 1 from public.conversation_resumes r "
    "where r.business_id = c.business_id and r.conversation_id = c.id) as resumed, "
    f"{_count('conversation_events', _UNKNOWN)}"
    " as unanswered, "
    f"{_count('conversation_events', _FAILED)}"
    " as failed_turns, "
    f"{_RETRYING} as retrying, "
    "(select coalesce(sum(x.cost_usd), 0) from public.llm_calls x "
    "where x.business_id = c.business_id and x.conversation_id = c.id) as cost, "
    "extract(epoch from (now() - coalesce((select max(e.created_at) "
    "from public.conversation_events e where e.business_id = c.business_id "
    "and e.conversation_id = c.id), c.created_at)))::float8 as idle "
    "from public.conversations c "
    "where c.business_id = :b and c.channel = 'whatsapp' and c.contact_id is not null"
)
# The contacts whose newest chat is PAUSED, one row each, found from what happened in
# the last day (a chat quiet for longer is not paused): the business's whole history is
# not read. A chat with no event at all is as old as its start. A contact with a chat is
# a WhatsApp customer (`conversations_contact_channel_check`).
_IN_A_DAY = f"created_at >= now() - interval '{IDLE_SECONDS} seconds'"
_PAUSED_ROWS = (
    "recent as materialized ("
    "select e.conversation_id as id from public.conversation_events e "
    f"where e.business_id = :b and e.{_IN_A_DAY} "
    "union select c.id from public.conversations c "
    f"where c.business_id = :b and c.contact_id is not null and c.{_IN_A_DAY} "
    "and not exists (select 1 from public.conversation_events e "
    "where e.business_id = :b and e.conversation_id = c.id)), "
    "paused as materialized (select q.*, case when q.answered or q.blocked then 1 "
    "else 2 end as rank from (select c.contact_id, "
    f"{staff_answered_sql(':b', 'c.id', 'c.contact_id')} as answered, "
    f"{open_block_sql(':b', 'c.contact_id')} as blocked "
    # `limit 1`: each chat is read by its key, never all of them for a few.
    "from recent x cross join lateral (select n.* from public.conversations n "
    "where n.business_id = :b and n.id = x.id limit 1) c "
    "where c.channel = 'whatsapp' and c.contact_id is not null "
    f"and {handed_off_sql(':b', 'c.id')} "
    "and not exists (select 1 from public.conversation_resumes r "
    "where r.business_id = :b and r.conversation_id = c.id) "
    "and c.id = (select n.id from public.conversations n "
    "where n.business_id = :b and n.contact_id = c.contact_id "
    "order by n.created_at desc, n.id desc limit 1)) q)"
)
# The open blocks, and the contacts with a question she could not answer (an index holds
# those replies alone: its condition is the one written here).
_BLOCKED_ROWS = (
    "blocked as materialized (select k.contact_id from public.contact_blocks k "
    "where k.business_id = :b and k.unblocked_at is null "
    "and exists (select 1 from public.conversations c "
    "where c.business_id = :b and c.contact_id = k.contact_id))"
)
_UNKNOWN_CONTACTS = (
    "select distinct c.contact_id from public.conversation_events x "
    "join public.conversations c on c.business_id = :b and c.id = x.conversation_id "
    f"where x.business_id = :b{_UNKNOWN} "
    "and c.channel = 'whatsapp' and c.contact_id is not null"
)


def _answerable(alias: str) -> str:
    """A message of the business a turn answers: an index holds these alone."""
    return (
        f"{alias}.business_id = :b and {alias}.direction = 'inbound' "
        f"and {alias}.handled_as in ('turn', 'fixed_reply')"
    )


def _newest_message(contact: str) -> str:
    """Her newest such message, for `join lateral`."""
    return (
        "(select i.id, i.kind, i.body, i.received_at from public.channel_messages i "
        f"where {_answerable('i')} and i.contact_id = {contact} "
        "order by i.received_at desc, i.provider_timestamp desc, i.id desc limit 1)"
    )


_NEWEST_CHAT_AT = (
    "(select max(c.created_at) from public.conversations c "
    "where c.business_id = :b and c.contact_id = {contact})"
)
# After the cursor; the first page's is above every row (`_page_binds`).
_AFTER = (
    "(w.rank, w.last_at, w.contact_id) "
    "< (:cr, cast(:ct as timestamptz), cast(:cid as uuid))"
)
_IN_ORDER = "order by w.rank desc, w.last_at desc, w.contact_id desc limit :n"

# THE WHOLE LIST finds its page without looking at the other customers: the paused ones
# are few, and the rest is read newest message first, from the index, until the page is
# full; a message counts when it is its contact's newest. `chat_only` is a contact with
# a chat and no such message (none in a real chat, which a message starts): her chat's
# start is her time, so only chats as new as the page's last row are looked at.
_FIND_ALL = (
    "walk as materialized (select m.contact_id, m.received_at as last_at "
    "from public.channel_messages m "
    f"cross join lateral {_newest_message('m.contact_id')} l "
    f"where {_answerable('m')} and l.id = m.id "
    "and (m.received_at, m.contact_id) "
    "< (cast(:wt as timestamptz), cast(:wid as uuid)) "
    "and m.contact_id <> all(array(select contact_id from paused)) "
    "and m.contact_id <> all(array(select contact_id from blocked)) "
    "and exists (select 1 from public.conversations c "
    "where c.business_id = :b and c.contact_id = m.contact_id) "
    "order by m.received_at desc, m.contact_id desc limit :n), "
    "chat_only as (select c.contact_id, max(c.created_at) as last_at "
    "from public.conversations c "
    f"left join lateral {_newest_message('c.contact_id')} l on true "
    "where c.business_id = :b and l.id is null "
    "and c.contact_id is not null and c.created_at >= coalesce((select min(last_at) "
    "from walk having count(*) = :n), '-infinity') "
    "and not exists (select 1 from paused p where p.contact_id = c.contact_id) "
    "and not exists (select 1 from blocked k where k.contact_id = c.contact_id) "
    "group by c.contact_id), "
    "page as materialized (select * from ("
    "select p.contact_id, p.rank, coalesce(l.received_at, "
    f"{_NEWEST_CHAT_AT.format(contact='p.contact_id')}) as last_at "
    f"from paused p left join lateral {_newest_message('p.contact_id')} l on true "
    "where not p.blocked "
    "union all select contact_id, 0, last_at from walk "
    "union all select contact_id, 0, last_at from chat_only) w "
    f"where {_AFTER} {_IN_ORDER})"
)
# A FILTER OR A SEARCH looks at each customer it may hold: a search at all of them.
_CANDIDATES: Final[dict[InboxFilter, str]] = {
    "all": (
        "select distinct c.contact_id from public.conversations c "
        "where c.business_id = :b and c.contact_id is not null "
        "and not exists (select 1 from blocked k where k.contact_id = c.contact_id)"
    ),
    "paused": "select contact_id from paused where rank = 2",
    "unanswered": (
        f"select u.contact_id from ({_UNKNOWN_CONTACTS}) u where not exists "
        "(select 1 from blocked k where k.contact_id = u.contact_id)"
    ),
    "blocked": "select contact_id from blocked",
}
# The search's condition (T367): the words of her last message (its white space as the
# row shows it), her WhatsApp number, and what she gave.
_MATCHES = (
    r"(strpos(lower(regexp_replace(w.last_body, '\s+', ' ', 'g')), "
    "lower(cast(:q as text))) > 0 "
    f"or {number_matches_sql('w.phone')} "
    f"or {given_matches_sql(':b', 'w.contact_id')})"
)


def _find(filter_: InboxFilter, *, search: bool) -> str:
    if filter_ == "all" and not search:
        return _FIND_ALL
    return (
        "page as materialized (select w.contact_id, w.rank, w.last_at from ("
        "select t.contact_id, k.phone, l.body as last_body, "
        "coalesce(p.rank, 0) as rank, coalesce(l.received_at, "
        f"{_NEWEST_CHAT_AT.format(contact='t.contact_id')}) as last_at "
        f"from ({_CANDIDATES[filter_]}) t "
        "join public.contacts k on k.business_id = :b and k.id = t.contact_id "
        "left join paused p on p.contact_id = t.contact_id "
        f"left join lateral {_newest_message('t.contact_id')} l on true) w "
        f"where {_AFTER}{f' and {_MATCHES}' if search else ''} {_IN_ORDER})"
    )


# The list's four numbers, one row; they are the unfiltered list's, whatever is asked.
# One pass over the chats counts the contacts and those with an unanswered question.
_TOTALS = (
    "totals as (select a.all_contacts, a.all_unanswered, "
    "(select count(*) from paused where rank = 2)::int as all_waiting, "
    "(select count(*) from blocked)::int as all_blocked from ("
    "select count(*)::int as all_contacts, "
    "(count(*) filter (where u.unknown))::int as all_unanswered from ("
    "select c.contact_id, bool_or(x.conversation_id is not null) as unknown "
    "from public.conversations c left join (select distinct x.conversation_id "
    f"from public.conversation_events x where x.business_id = :b{_UNKNOWN}) x "
    "on x.conversation_id = c.id "
    "where c.business_id = :b and c.channel = 'whatsapp' "
    "and c.contact_id is not null group by c.contact_id) u "
    "where not exists (select 1 from blocked k where k.contact_id = u.contact_id)) a)"
)


def _page_sql(filter_: InboxFilter, *, search: bool) -> TextClause:
    """One page and the four numbers: who is on it (`page`), then the counts, the cost,
    the name and the last message of those customers only. The numbers are on every row,
    and on the one row (its `contact_id` null) of a page with nobody on it."""
    return text(
        f"with {_PAUSED_ROWS}, {_BLOCKED_ROWS}, {_find(filter_, search=search)}, "
        f"{_TOTALS}, stats as ({_STATS} "
        "and c.contact_id = any(array(select contact_id from page))), "
        "total as (select contact_id, count(*)::int as chats, "
        "sum(handoffs)::int as handoffs, sum(bookings)::int as bookings, "
        "sum(messages)::int as messages, sum(leads)::int as leads, "
        "sum(unanswered)::int as unanswered, sum(failed_turns)::int as failed_turns, "
        "sum(refused_tools)::int as refused_tools, sum(cost) as cost "
        "from stats group by contact_id), "
        # Materialized, so that a name is looked for once per customer.
        "names as materialized (select contact_id, "
        f"{customer_name_sql(':b', 'page.contact_id')} as customer_name from page), "
        "listed as (select g.contact_id, g.rank, g.last_at, n.chat_id, n.started_at, "
        "g.rank > 0 as paused, coalesce(p.answered, false) as answered, "
        "n.handoffs as n_handoffs, n.bookings as n_bookings, "
        "n.messages as n_messages, n.leads as n_leads, n.unanswered as n_unanswered, "
        "n.failed_turns + n.refused_tools + n.retrying::int as n_failures, "
        "t.chats, t.handoffs, t.bookings, t.messages, t.leads, t.unanswered, "
        "t.failed_turns, t.refused_tools, t.cost, k.phone, "
        "exists (select 1 from blocked o where o.contact_id = g.contact_id) "
        "as blocked, l.kind as last_kind, l.body as last_body, y.customer_name "
        "from page g join stats n on n.contact_id = g.contact_id and n.rn = 1 "
        "join names y on y.contact_id = g.contact_id "
        "join total t on t.contact_id = g.contact_id "
        "join public.contacts k on k.business_id = :b and k.id = g.contact_id "
        "left join paused p on p.contact_id = g.contact_id "
        f"left join lateral {_newest_message('g.contact_id')} l on true) "
        "select * from totals left join listed on true "
        "order by rank desc, last_at desc, contact_id desc"
    )


_PAGES: Final = {
    (f, search): _page_sql(f, search=search)
    for f in _CANDIDATES
    for search in (False, True)
}
_WAITING = text(
    f"with {_PAUSED_ROWS} select count(*)::int as waiting from paused where rank = 2"
)
# Above every row: a page's first bind values. The uuid is the largest one.
_TOP: Final = ("infinity", str(uuid.UUID(int=2**128 - 1)))


def _page_binds(after: Cursor | None) -> dict[str, Any]:
    """The cursor for the page (`c*`), and for the walk of the customers of rank 0
    (`w*`), which starts at its top while the cursor is still among the paused."""
    at, contact = _TOP
    if after is not None:
        at, contact = after.at.isoformat(), str(after.contact_id)
    rank = _RANKS[-1] + 1 if after is None else after.rank
    walk_at, walk_contact = (at, contact) if rank == 0 else _TOP
    return {"cr": rank, "ct": at, "cid": contact, "wt": walk_at, "wid": walk_contact}


def _last4(phone: str | None) -> str | None:
    return None if phone is None else phone[-4:]


def _preview(body: str | None) -> str | None:
    shown = " ".join((body or "").split())[:PREVIEW_CHARS]
    return shown or None


async def read_page(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    page_size: int,
    filter_: InboxFilter = "all",
    cursor: str | None = None,
    query: str | None = None,
) -> InboxPage:
    """One page of customers, or of those a search's `query` matches (see the module
    docstring). Any member; a stranger or another business's id is 404."""
    member = await require_role(session, business_id, READERS)
    terms = (
        _NO_NUMBER
        if query is None
        else number_terms(query, manager=member.role in MANAGERS)
    )
    after: Cursor | None = None
    if cursor is not None:
        try:
            after = decode_cursor(cursor)
        except CursorError:
            raise _bad_cursor("query" if query is None else "body") from None
    binds: dict[str, Any] = {
        "b": business_id,
        "quiet": list(_QUIET_CODES),
        "n": page_size + 1,
    }
    if query is not None:
        binds |= {
            "q": query,
            "full": terms.full,
            "local": terms.local,
            "tail": terms.tail,
        }
    statement = _PAGES[filter_, query is not None]
    answer = list(await session.execute(statement, {**binds, **_page_binds(after)}))
    totals = answer[0]
    found = [r for r in answer if r.contact_id is not None]
    shown = found[:page_size]
    rows = [_row(r) for r in shown]
    more = len(found) > page_size
    return InboxPage(
        rows=rows,
        next_cursor=(
            encode_cursor(shown[-1].rank, shown[-1].last_at, shown[-1].contact_id)
            if more
            else None
        ),
        totals=InboxTotals(
            contacts=totals.all_contacts,
            waiting=totals.all_waiting,
            unanswered=totals.all_unanswered,
            blocked=totals.all_blocked,
        ),
    )


async def count_waiting(session: AsyncSession, business_id: uuid.UUID) -> WaitingChats:
    """The badge's number (T380), with no page, no name and no cost read. Any member; a
    stranger or another business's id is 404."""
    await require_role(session, business_id, READERS)
    found = await session.execute(_WAITING, {"b": business_id})
    return WaitingChats(waiting=found.scalar_one())


def _row(r: Row[Any]) -> InboxRow:
    return InboxRow(
        contact_id=r.contact_id,
        conversation_id=r.chat_id,
        customer_name=r.customer_name,
        phone_last4=_last4(r.phone),
        started_at=r.started_at,
        last_message_at=r.last_at,
        last_message_kind=r.last_kind,
        last_message_preview=_preview(r.last_body),
        outcome=outcome_of(
            paused=r.paused,
            answered=r.answered,
            handoffs=r.n_handoffs,
            bookings=r.n_bookings,
            messages_taken=r.n_messages,
            leads=r.n_leads,
            unanswered=r.n_unanswered,
            failures=r.n_failures,
        ),
        paused=r.paused,
        blocked=r.blocked,
        counts=InboxCounts(
            chats=r.chats,
            handoffs=r.handoffs,
            bookings=r.bookings,
            messages_taken=r.messages,
            leads=r.leads,
            unanswered=r.unanswered,
            failed_turns=r.failed_turns,
            refused_tools=r.refused_tools,
        ),
        cost_usd=float(Decimal(r.cost)),
    )


# --- the detail ---------------------------------------------------------------------

_CHATS_OF = text(
    f"select * from ({_STATS} and c.contact_id = :contact) s order by rn limit :n"
)
# The chat being read, by its id (not by its place among the contact's newest chats).
_CHAT_BY_ID = text(f"select * from ({_STATS} and c.id = :chat) s")
_HEAD = text(
    "select s.version, k.phone, "
    f"{customer_name_sql('c.business_id', 'c.contact_id')} as customer_name "
    "from public.conversations c "
    "left join public.snapshots s on s.business_id = c.business_id "
    "and s.id = c.snapshot_id "
    "join public.contacts k on k.business_id = c.business_id and k.id = c.contact_id "
    "where c.business_id = :b and c.id = :c"
)
_BLOCKS = text(
    "select k.id, k.reason, k.blocked_at, "
    "(k.blocked_by = (select auth.uid())) as by_you, k.unblocked_at, "
    "(k.unblocked_by = (select auth.uid())) as lifted_by_you "
    "from public.contact_blocks k where k.business_id = :b and k.contact_id = :contact "
    "order by k.blocked_at desc, k.id desc limit :n"
)
# Her messages no turn took that were written while she was blocked or were waiting when
# the block was placed (`blocks.held_sql`): the newest `n`, listed oldest sent first.
_HELD = text(
    "select h.* from (select m.id, m.provider_timestamp as at, m.kind, m.body, "
    "m.received_at, m.provider_message_id from public.channel_messages m "
    "where m.business_id = :b and m.contact_id = :contact "
    "and m.direction = 'inbound' and m.handled_as in ('turn', 'fixed_reply') "
    f"and {NOT_TAKEN_SQL} "
    f"and {held_sql('m.received_at', 'm.business_id', 'm.contact_id')} "
    "order by m.provider_timestamp desc, m.received_at desc, "
    "m.provider_message_id desc limit :n) h "
    "order by h.at, h.received_at, h.provider_message_id"
)
# The turns whose first message reached the provider (or may have): what the greeting in
# a turn's first event became.
_OPENED = text(
    "select turn from public.channel_messages where business_id = :b "
    "and conversation_id = :c and direction = 'outbound' and part = 1 "
    "and turn is not null and delivery_status <> 'failed'"
)
_TURN_TIMES = text(
    "select turn, min(created_at) as at from public.conversation_events "
    "where business_id = :b and conversation_id = :c group by turn"
)
_REPLIES = text(
    "select r.id, r.created_at, r.body, r.author_id, m.delivery_status, "
    "m.delivery_status_at, m.delivery_error_code "
    "from public.staff_replies r left join public.channel_messages m "
    "on m.business_id = r.business_id and m.staff_reply_id = r.id "
    "where r.business_id = :b and r.conversation_id = :c "
    "order by r.created_at, r.id limit :n"
)


def _shown_turns(
    rows: list[EventRow], opened: set[int]
) -> list[tuple[TurnView, str | None]]:
    """The chat's turns as the owner reads them, each with the greeting its first
    message opens with. T381: a try that a later turn took again (and shows) is not
    listed, so a message answered on its third try is read once; one still waiting for
    its next try is listed as it is. A greeting that went out with a dropped try goes
    to the turn that took its messages."""
    views = turn_views(rows)
    retried = retried_turns(rows)
    taken: dict[int, frozenset[str]] = {}
    for v in views:
        first = message_of(rows, v.turn)
        taken[v.turn] = frozenset(
            () if first is None else first.payload.get("sources", ())
        )
    shown: list[tuple[TurnView, str | None]] = []
    carried: str | None = None
    for v in views:
        greeting = greeting_carried(rows, v.turn) if v.turn in opened else None
        if v.turn in retried and any(
            later.turn > v.turn
            and taken[later.turn] >= taken[v.turn]
            and later.customer_text != WINDOW_CLOSED_MARKER
            for later in views
        ):
            carried = carried or greeting
            continue
        shown.append((v, greeting or carried))
        carried = None
    return shown


async def read_detail(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    list_limit: int,
    bookings_limit: int,
) -> InboxDetail:
    """One WhatsApp chat as the owner reads it. 404 for another business's chat, a
    playground's or a simulation's, a chat that is nowhere, and a non-member.
    `list_limit` bounds every list inside it (`INBOX_DETAIL_LIMIT`), `bookings_limit`
    the bookings (`INBOX_BOOKINGS_LIMIT`). The chat itself is read by its id: a chat
    older than the contact's newest `list_limit` is still read, and listed beside
    them."""
    member = await require_role(session, business_id, READERS)
    manager = member.role in MANAGERS
    state = await read_chat_state(session, business_id, conversation_id)
    if state is None:
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.")
    where = {"b": business_id, "c": conversation_id, "n": list_limit}
    head = (
        await session.execute(_HEAD, {"b": business_id, "c": conversation_id})
    ).one()
    chats = list(
        await session.execute(
            _CHATS_OF,
            {
                "b": business_id,
                "contact": state.contact_id,
                "quiet": list(_QUIET_CODES),
                "n": list_limit,
            },
        )
    )
    mine = (
        await session.execute(
            _CHAT_BY_ID,
            {"b": business_id, "chat": conversation_id, "quiet": list(_QUIET_CODES)},
        )
    ).one()
    if all(c.chat_id != conversation_id for c in chats):
        chats.append(mine)  # older than the newest `list_limit`: still listed, last
    outcomes = [
        ChatSummary(
            conversation_id=c.chat_id,
            started_at=c.started_at,
            outcome=_chat_outcome(c, state),
            current=c.chat_id == conversation_id,
        )
        for c in chats
    ]
    history = [
        BlockView(
            id=r.id,
            reason=r.reason,
            blocked_at=r.blocked_at,
            blocked_by_you=bool(r.by_you),
            unblocked_at=r.unblocked_at,
            unblocked_by_you=r.lifted_by_you,
        )
        for r in await session.execute(
            _BLOCKS, {"b": business_id, "contact": state.contact_id, "n": list_limit}
        )
    ]
    open_block = next((b for b in history if b.unblocked_at is None), None)
    held = [
        HeldMessageView(id=r.id, at=r.at, kind=r.kind, text=r.body)
        for r in await session.execute(
            _HELD, {"b": business_id, "contact": state.contact_id, "n": list_limit}
        )
    ]
    rows = await read_events(session, business_id, conversation_id)
    times = {r.turn: r.at for r in await session.execute(_TURN_TIMES, where)}
    opened = {r.turn for r in await session.execute(_OPENED, where)}
    return InboxDetail(
        conversation_id=conversation_id,
        contact_id=state.contact_id,
        customer_name=head.customer_name,
        phone_last4=_last4(head.phone),
        started_at=mine.started_at,
        version=head.version,
        outcome=_chat_outcome(mine, state),
        paused=state.paused,
        blocked=open_block is not None,
        block=open_block,
        block_history=history,
        held_messages=held,
        newest_chat=state.is_newest,
        resumed=state.resumed,
        live=state.live,
        window_open=state.window_open,
        window_closes_at=_closes_at(state),
        turns=[
            InboxTurn(
                turn=v.turn,
                at=times[v.turn],
                customer_text=v.customer_text,
                greeting=greeting,
                state=v.state,
                reply=v.reply,
                failure_code=v.failure_code,
                actions=v.actions,
            )
            for v, greeting in _shown_turns(rows, opened)
        ],
        staff_replies=[
            StaffReplyView(
                id=r.id,
                conversation_id=conversation_id,
                created_at=r.created_at,
                text=r.body,
                author_id=r.author_id,
                delivery_status=r.delivery_status or "queued",
                delivery_status_at=r.delivery_status_at,
                delivery_error_code=r.delivery_error_code,
            )
            for r in await session.execute(_REPLIES, where)
        ],
        handoffs=[
            HandoffView(
                id=r.id, reason=r.reason, summary=r.summary, created_at=r.created_at
            )
            for r in await read_chat_handoffs(
                session, business_id, conversation_id, list_limit
            )
        ],
        messages_taken=[
            MessageTakenView(
                id=r.id,
                customer_name=r.customer_name,
                phone=_left_number(r.phone, head.phone, manager),
                phone_last4=r.phone[-4:],
                message=r.message,
                created_at=r.created_at,
            )
            for r in await read_chat_messages_taken(
                session, business_id, conversation_id, list_limit
            )
        ],
        leads=[
            LeadView(
                id=r.id,
                customer_name=r.customer_name,
                phone=_left_number(r.phone, head.phone, manager),
                phone_last4=r.phone[-4:],
                service_name=r.service_name,
                note=r.note,
                created_at=r.created_at,
            )
            for r in await read_chat_leads(
                session, business_id, conversation_id, list_limit
            )
        ],
        bookings=[
            BookingView(
                id=r.id,
                conversation_id=r.conversation_id,
                service_name=r.service_name,
                starts_at=r.starts_at,
                ends_at=r.ends_at,
                customer_name=r.customer_name,
                created_at=r.created_at,
            )
            for r in await read_contact_bookings(
                session, business_id, state.contact_id, bookings_limit
            )
        ],
        other_chats=outcomes,
        cost_usd=float(Decimal(mine.cost)),
    )


def _left_number(left: str, whatsapp: str | None, manager: bool) -> str | None:
    """A number she left, whole for a manager only, and never her WhatsApp number."""
    return left if manager and left != whatsapp else None


def _chat_outcome(c: Row[Any], state: ChatState) -> Outcome:
    """A listed chat's outcome. Only the chat being read can be paused, and only by the
    state read for it."""
    is_this = c.chat_id == state.conversation_id
    return outcome_of(
        paused=is_this and state.paused,
        answered=state.answered,
        handoffs=c.handoffs,
        bookings=c.bookings,
        messages_taken=c.messages,
        leads=c.leads,
        unanswered=c.unanswered,
        failures=c.failed_turns + c.refused_tools + c.retrying,
    )


def _closes_at(state: ChatState) -> datetime | None:
    if state.window_opened_at is None:
        return None
    return state.window_opened_at + timedelta(hours=WINDOW_HOURS)
