"""What a customer has written and nobody has answered yet, and how it becomes ONE
message for the receptionist (T315 step 4, ADR-021 decision 4, ADR-031 decision 7).

UNANSWERED is derived, never marked: no UPDATE of an inbound row exists (ADR-032
decision 3). A message is answered when the first event of one of the contact's turns
(`customer_message`) lists its provider id in `sources`, whether the turn then replied
or failed: a turn that has taken a message has dealt with it, and a failure is answered
by its fixed apology, never by asking again. TWO exceptions, both turns that stored no
answer and said nothing: a turn that ended `interrupted` (a crash, a restart: nobody
answered, and the customer must not be left waiting, so the next turn takes its messages
again), unless it is the record of messages that arrived after the 24-hour window, which
ended `interrupted` with `skipped` set on purpose (they are taken, once). AND (T381) a
turn that failed and is tried again (`retry`, `faults.py`): the next try takes its
messages. A THIRD,
T321's: what the contact wrote before her latest unblock was held while she was blocked
(or was waiting when the block was placed) and is never answered late
(`channels.blocks`). Only the last 30 days are looked at.

THE FOLD. Everything unanswered (voice notes and pictures included, they are only
counted) becomes one text in the order the customer SENT it (the provider's
timestamp, then the time we received it, then its id): a burst of three messages
is one turn, and two messages that arrived swapped are read in the order they were
written. A tap is the
option's stored label, found by the id we gave the button (`render.tap_id`), not by the
title WhatsApp echoes; an id we do not know (an old chat, a forged one) is plain text. A
bare number answering numbered text is that option's label. All of it is customer text:
data, never instructions, cleaned of what a person could not read
(`receptionist.sanitize_customer_text`) and cut to the core's limit."""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.channels.blocks import received_after_unblock_sql
from aibos_api.modules.channels.render import parse_tap_id
from aibos_api.modules.receptionist import sanitize_customer_text
from aibos_api.modules.receptionist.models import MAX_TEXT_CHARS, ChoicesPart

__all__ = [
    "NOT_TAKEN_SQL",
    "UNKNOWN_TURN",
    "Folded",
    "Pending",
    "PreviousOptions",
    "fold",
    "newest_answerable_sql",
    "read_unanswered",
    "taken_ids",
    "typed_by_hand",
]

# Messages older than this are not looked at (Meta retries for 7 days; nothing older can
# be answered in the 24-hour window anyway).
LOOK_BACK_DAYS: Final = 30
_BARE_NUMBER: Final = re.compile(r"^\s*([1-9][0-9]?)\s*[.)]?\s*$")
HANDLED_FIXED_REPLY: Final = "fixed_reply"
_AFTER_UNBLOCK: Final = received_after_unblock_sql(
    "m.received_at", "m.business_id", "m.contact_id"
)


# A message (alias `m`, a row of `channel_messages`) that no turn has taken: the one
# definition of "unanswered" (the read below), shared with the owner's list of held
# messages (`inbox_reads`, T321).
NOT_TAKEN_SQL: Final = (
    "not exists ("
    "select 1 from public.conversation_events e "
    "join public.conversations v "
    "on v.business_id = e.business_id and v.id = e.conversation_id "
    "where e.business_id = m.business_id and v.contact_id = m.contact_id "
    "and e.kind = 'customer_message' "
    "and (e.payload -> 'sources') @> to_jsonb(m.provider_message_id) "
    "and not exists (select 1 from public.conversation_events x "
    "where x.business_id = e.business_id "
    "and x.conversation_id = e.conversation_id and x.turn = e.turn "
    "and x.kind = 'turn_failed' and (x.payload ->> 'retry' = 'true' "
    "or (x.payload ->> 'code' = 'interrupted' "
    "and x.payload ->> 'skipped' is null))))"
)


def newest_answerable_sql(business: str, contact: str) -> str:
    """The subquery that finds the contact's newest message a turn answers (typed text,
    a tap, a voice note or a picture: `handled_as` `turn` or `fixed_reply`; a reaction
    opens nothing): `(sent_at, connection_id)`, for `left join lateral ... on true`.
    THE ONE definition of "the customer-service window is open" (T309): the routes
    (`chat_state`) and the worker's delivery of an owner's reply (`outbox`) both say it
    here, each by the database's clock. `business` and `contact` are SQL expressions (a
    column or a bind name)."""
    return (
        "(select m.provider_timestamp as sent_at, m.connection_id "
        "from public.channel_messages m "
        f"where m.business_id = {business} and m.contact_id = {contact} "
        "and m.direction = 'inbound' and m.handled_as in ('turn', 'fixed_reply') "
        "order by m.provider_timestamp desc, m.received_at desc limit 1)"
    )


@dataclass(frozen=True)
class Pending:
    provider_message_id: str
    kind: str
    handled_as: str
    body: str | None
    reply_id: str | None
    at: datetime  # the provider's timestamp: when the customer sent it
    age_seconds: float  # since we received it, by the database's clock


async def read_unanswered(
    session: AsyncSession, business_id: uuid.UUID, contact_id: uuid.UUID
) -> list[Pending]:
    """The contact's inbound messages that a turn has not taken, oldest sent first."""
    rows = await session.execute(
        text(
            "select m.provider_message_id, m.kind, m.handled_as, m.body, m.reply_id, "
            "m.provider_timestamp, "
            "extract(epoch from (now() - m.received_at))::float8 as age "
            "from public.channel_messages m "
            "where m.business_id = :b and m.contact_id = :c "
            "and m.direction = 'inbound' and m.handled_as in ('turn', 'fixed_reply') "
            "and m.received_at > now() - make_interval(days => :days) "
            # T321: what she wrote before her latest unblock was held, never answered.
            f"and {_AFTER_UNBLOCK} "
            f"and {NOT_TAKEN_SQL} "
            "order by m.provider_timestamp, m.received_at, m.provider_message_id"
        ),
        {"b": business_id, "c": contact_id, "days": LOOK_BACK_DAYS},
    )
    return [
        Pending(
            r.provider_message_id,
            r.kind,
            r.handled_as,
            r.body,
            r.reply_id,
            r.provider_timestamp,
            r.age,
        )
        for r in rows
    ]


async def taken_ids(
    session: AsyncSession, business_id: uuid.UUID, ids: tuple[str, ...]
) -> list[tuple[str, datetime]]:
    """(provider id, sent at) of the given messages, oldest first: what a turn's
    `sources` point at."""
    if not ids:
        return []
    rows = await session.execute(
        text(
            "select provider_message_id, provider_timestamp "
            "from public.channel_messages "
            "where business_id = :b and direction = 'inbound' "
            "and provider_message_id = any(:ids) "
            "order by provider_timestamp, received_at, provider_message_id"
        ),
        {"b": business_id, "ids": list(ids)},
    )
    return [(r.provider_message_id, r.provider_timestamp) for r in rows]


@dataclass(frozen=True)
class PreviousOptions:
    """What the chat last offered: every option of every reply by (turn, option id), and
    the options of the LAST reply when it went out as numbered text (a bare number may
    answer those and nothing else)."""

    by_id: dict[tuple[int, str], str]
    numbered: tuple[str, ...] = ()


NO_OPTIONS: Final = PreviousOptions({})
# Turns count from 1: 0 is a tap that answers no reply of this chat.
UNKNOWN_TURN: Final = 0


def options_of(parts: list[Any], turn: int) -> dict[tuple[int, str], str]:
    return {
        (turn, option.id): option.label
        for part in parts
        if isinstance(part, ChoicesPart)
        for option in part.options
    }


@dataclass(frozen=True)
class Folded:
    """The messages as one turn's input. `text` is empty when nothing readable came
    (voice notes only); `sources` are all the provider ids taken, in order;
    `non_text` is whether any of them was not text. `tapped_turns` has one entry per tap
    among them, in order: the turn of the reply the tap was made on, or `UNKNOWN_TURN`
    when the id is not one of this chat's or the echoed title is not that option's
    (T330 review S3: the booking guard reads a tap on an older reply as no yes). `cut`
    when words the customer wrote are not in `text`, being over the limit (T344: the
    second receptionist books nothing on a message it did not read whole)."""

    text: str
    sources: tuple[str, ...]
    non_text: bool
    tapped_turns: tuple[int, ...] = ()
    cut: bool = False


def _bare_number(value: str) -> int | None:
    found = _BARE_NUMBER.match(value)
    return None if found is None else int(found.group(1))


def typed_by_hand(message: Pending) -> bool:
    """Did the customer type these words? Not a tap, not a bare number (it may answer
    numbered text), not a voice note or a picture. Only typed text can be a repeat
    (T320, owner's Q2): a second "כן" or a second tap is a new answer."""
    return (
        message.handled_as == "turn"
        and message.kind == "text"
        and message.reply_id is None
        and _bare_number(message.body or "") is None
    )


def _words_of(message: Pending, previous: PreviousOptions) -> str:
    body = message.body or ""
    if message.reply_id is not None:
        tap = parse_tap_id(message.reply_id)
        if tap is not None and tap in previous.by_id:
            return previous.by_id[tap]
        return body  # an id we do not know: what WhatsApp showed, as plain text
    number = _bare_number(body)
    if number is not None and 1 <= number <= len(previous.numbered):
        return previous.numbered[number - 1]
    return body


def _same_title(echoed: str, label: str) -> bool:
    """The title WhatsApp echoed is the option's label as we sent it (titles are never
    shortened: a label that does not fit goes out as numbered text), up to spaces."""

    def plain(value: str) -> str:
        return " ".join(unicodedata.normalize("NFC", value).split())

    return plain(echoed) == plain(label)


def _tapped_turn(message: Pending, previous: PreviousOptions) -> int | None:
    """None when `message` is not a tap; else the turn of the reply it was made on, or
    `UNKNOWN_TURN` for an id we did not give (an old chat's can collide with this
    chat's, so the echoed title must be the option's too)."""
    if message.reply_id is None:
        return None
    tap = parse_tap_id(message.reply_id)
    if tap is None or tap not in previous.by_id:
        return UNKNOWN_TURN
    if not _same_title(message.body or "", previous.by_id[tap]):
        return UNKNOWN_TURN
    return tap[0]


def fold(messages: list[Pending], previous: PreviousOptions) -> Folded:
    """Everything in `messages` (already in the order it was sent) as one customer
    text. The text is cut to the core's limit by dropping the OLDEST lines first: the
    newest words are the ones to answer, and the ids of all of them are kept."""
    lines: list[str] = []
    taps: list[int] = []
    non_text = cut = False
    for message in messages:
        if message.handled_as == HANDLED_FIXED_REPLY:
            non_text = True
            continue
        tapped = _tapped_turn(message, previous)
        if tapped is not None:
            taps.append(tapped)
        words = sanitize_customer_text(_words_of(message, previous))
        line, cut = words[:MAX_TEXT_CHARS], cut or len(words) > MAX_TEXT_CHARS
        if line:
            lines.append(line)
        else:
            non_text = True  # nothing a person could read was in it
    while len("\n".join(lines)) > MAX_TEXT_CHARS:
        lines.pop(0)
        cut = True
    return Folded(
        "\n".join(lines),
        tuple(m.provider_message_id for m in messages),
        non_text,
        tuple(taps),
        cut,
    )
