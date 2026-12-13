"""Rule C: code offers ONE waiting suggestion in a line it writes, and a bare "yes" from
the owner approves exactly that suggestion if, under the interview lock, nothing changed
since (T235, design 4.5 and 6.3).

KEPT IN ITS OWN FILE so that it can be reviewed alone: it is the only file of
`onboarding` that may import `proposals.review` (the protected contract
`review-importers`), and `reply.py`, which holds model output, cannot import it (the
contract `owner-path`).

THE MODEL PROPOSES, CODE DECIDES. This file holds the pure parts:

- `eligible`: which waiting suggestions a yes may approve, decided from the Brain and
  the other waiting suggestions and the template's `confirmable`, never from a model.
  Fail closed: anything the review screen would ask a person about (a disagreement, a
  duplicate, a near name, a value that is not a whole entry, a field that is not
  listed) is not eligible.
- the LINE, built from the suggestion's own fields, the Brain's old values and the
  template's words, with exactly one question mark, at the end. The model never writes
  it: the stored reply is the model's lead-in, a line break and this line, and the next
  turn's yes is compared with the line recomputed THEN (`matching`), so what the owner
  approves is what they were shown and nothing the model wrote can stand in for it.
- the offer's cooldown (`cooled`, `next_offer`): the same offer is not made again for
  three turns after it was not taken, and at most twice in the window.
- the yes test (`said.is_yes`): the owner's WHOLE message is one entry of the one list,
  `said.YES_WORDS`.

The decision itself (`apply`) runs in the turn's one write transaction under the
interview lock and calls `proposals.review.approve` with no edit and no settle:
`edited` is never passed, so the Brain row keeps the suggestion's own source
(`interview`, `website` or `file`), never the owner's own words. No requirement id, kind
of entry or word of a vertical is written here: the template says which kinds and fields
and in what words (`test_engine_has_no_salon_words.py`).
"""

import datetime
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.catalog import Catalog, ConfirmableKind, ConfirmWords
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.service import DuplicateEntry, EntryLimitReached
from aibos_api.modules.onboarding.messages import Row
from aibos_api.modules.onboarding.said import is_no, is_yes, shown_text
from aibos_api.modules.proposals.entries import KEY_FIELDS
from aibos_api.modules.proposals.reads import OpenOne, read_open_for_rules
from aibos_api.modules.proposals.review import (
    ProposalChanged,
    ProposalDecided,
    ProposalIncomplete,
    approve,
)
from aibos_api.modules.proposals.rules import (
    BulkBlock,
    KnownEntries,
    disagreements,
    duplicates,
    foresee,
    id_of,
    similar_names,
)
from aibos_api.modules.proposals.similar import near_key, plain

__all__ = [
    "BLOCKS",
    "MAX_LINE_CHARS",
    "OFFERS_PER_WINDOW",
    "OFFER_PAUSE_TURNS",
    "Offer",
    "Outcome",
    "apply",
    "cooled",
    "eligible",
    "is_no",
    "is_yes",
    "last_line",
    "looks_like_offer",
    "matching",
    "next_offer",
    "not_applied",
    "read_target",
]

# What `foresee` says that a person decides on the review screen, so a yes never does:
# not a whole entry, its entry deleted, several entries of its name. (A near name is
# `similar_names`, a disagreement and a duplicate are checked as the screen does; a
# replacement of a known value stays eligible: the line shows the old value.)
BLOCKS = frozenset(
    {BulkBlock.INCOMPLETE, BulkBlock.ENTRY_DELETED, BulkBlock.SEVERAL_ENTRIES}
)
# A line longer than this is not offered: it would not read as one line.
MAX_LINE_CHARS = 300
# The name a line is about (page text, up to 120 characters) may not fake the line's own
# structure (T235 S2): no more than this, and none of `HEAD_FORBIDDEN`, a digit or a
# source word; a name that does is decided on the review screen.
MAX_HEAD_CHARS = 40
HEAD_FORBIDDEN = frozenset(":().?؟₪")
# An offer is not made again for this many turns after it was made (the owner answered
# something else), and a suggestion is offered at most this many times in the window.
OFFER_PAUSE_TURNS = 3
OFFERS_PER_WINDOW = 2

# What `approve` raises for a reason of the DATA (decided, changed, not a whole entry,
# the Brain's own refusal): nothing was written and the turn goes on. Anything else of
# `approve` (a viewer's `forbidden`, a database error) is not caught here.
NOT_APPLIED = (
    ProposalDecided,
    ProposalChanged,
    ProposalIncomplete,
    DuplicateEntry,
    EntryLimitReached,
)


def not_applied(error: Exception) -> bool:
    """`approve` refused because of the suggestion or the entry, not the caller. A
    `not_found` counts: the caller's role was checked by the reads before it."""
    return isinstance(error, NOT_APPLIED) or (
        isinstance(error, AppError) and error.code == ErrorCode.NOT_FOUND
    )


@dataclass(frozen=True)
class Offer:
    """One eligible suggestion: its id, the line that asks (stored as the reply's last
    line) and the code sentence that says it was approved."""

    id: uuid.UUID
    line: str
    approved: str
    # What the suggestion is, for the reply's `<recorded>` row once it is approved.
    kind: str = ""
    fields: Mapping[str, Any] = field(default_factory=dict)


# --- the line ---------------------------------------------------------------------


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
        return None
    try:
        found = Decimal(str(value))
    except InvalidOperation:
        return None
    return found if found.is_finite() else None


def _same(before: Any, now: Any, form: str) -> bool:
    if form == "text":
        return bool(before == now)
    a, b = _decimal(before), _decimal(now)
    return a is not None and b is not None and a == b


def _show(value: Any, form: str, words: ConfirmWords) -> str | None:
    """A value as the line says it; None when it cannot be said (then the suggestion is
    not offered)."""
    if form == "text":
        return value.strip() or None if isinstance(value, str) else None
    number = _decimal(value)
    if number is None:
        return None
    shown = str(int(number)) if number == number.to_integral() else f"{number:.2f}"
    return (words.money if form == "money" else words.minutes).replace("{}", shown)


def _head(one: OpenOne, kind: ConfirmableKind, words: ConfirmWords) -> str | None:
    """What the line is about: the entry's name, its weekday in the template's words,
    or the kind's own `subject` when it has no key (the one-row entry)."""
    keys = KEY_FIELDS[one.suggested.kind]
    if not keys:
        return kind.subject
    value = one.suggested.fields.get(keys[0])
    if len(keys) == 1:
        return value.strip() or None if isinstance(value, str) else None
    # a weekday, with no date beside it: a dated day is decided on the review screen
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value < len(words.weekdays)
        and all(one.suggested.fields.get(k) is None for k in keys[1:])
    ):
        return words.weekdays[value]
    return None


def _quoted_the_name(one: OpenOne, head: str) -> bool:
    """An owner's suggestion is offered only when the words it quotes name what the line
    is about (T235 E1): "זה 550 סופי" is a quote, but it does not say which service.
    Compared as `near_key` first reads a name (no vowel points, punctuation or final
    letter forms), as text the quote holds; nothing looser. A head that is not a name
    (a weekday, the one-row entry's subject) has no name to look for: it needs a
    quote."""
    quote = (one.quote or "").strip()
    if not quote:
        return False
    keys = KEY_FIELDS[one.suggested.kind]
    if not keys or not isinstance(one.suggested.fields.get(keys[0]), str):
        return True
    return plain(head) in plain(quote)


def _allowed(value: Any, only: Sequence[Any]) -> bool:
    """`value` is one of `only`, of the same type (False is not 0)."""
    return any(type(value) is type(a) and value == a for a in only)


def _offer(one: OpenOne, known: KnownEntries, catalog: Catalog) -> Offer | None:
    words = catalog.confirm
    kind = catalog.confirmable_kind(one.suggested.kind)
    if words is None or kind is None or one.source not in words.sources:
        return None
    suggested = one.suggested
    changes = suggested.changes
    if not changes or any(name not in kind.fields for name in changes):
        return None
    if any(
        name in changes and not _allowed(changes[name], only)
        for name, only in kind.only.items()
    ):
        return None
    seen = foresee(known, suggested)
    if seen.result is None or BLOCKS.intersection(seen.blocks):
        return None
    head = _head(one, kind, words)
    if head is None or _fakes_the_line(head, words):
        return None
    if one.source == "interview" and not _quoted_the_name(one, head):
        return None  # a guess: nobody quoted the owner saying this about this
    old: dict[str, Any] = (
        {} if seen.entry is None else known.fields(suggested.kind, seen.entry)
    )
    items: list[str] = []
    now_items: list[str] = []
    for name in kind.fields:
        if name not in changes:
            continue
        spec = words.fields[name]
        before, value = old.get(name), changes[name]
        same = before is not None and _same(before, value, spec.format)
        if spec.silent:
            if before is not None and not same:
                return None  # a silent field never changes a value the Brain holds
            continue
        if same:
            continue
        shown = _show(value, spec.format, words)
        was = None if before is None else _show(before, spec.format, words)
        if shown is None or (before is not None and was is None):
            return None
        now_items.append(f"{spec.label} {shown}")
        items.append(
            f"{spec.label} {shown}"
            if before is None
            else f"{spec.label} {words.now} {was}, {words.after} {shown}"
        )
    if not items:
        return None  # the Brain already says all of it
    source = words.sources[one.source]
    line = f"{head}: {', '.join(items)} ({source}). {words.ask}"
    approved = words.approved.replace("{}", f"{head}, {', '.join(now_items)}")
    if not _well_formed(line) or "?" in approved or approved != shown_text(approved):
        return None
    return Offer(
        suggested.id, line, approved, suggested.kind.value, dict(suggested.fields)
    )


def _fakes_the_line(head: str, words: ConfirmWords) -> bool:
    """The name holds a mark of the line's structure, a digit, a word the line says its
    source with, or is long: a name from a page could end the line early and start
    another (review S2)."""
    return (
        len(head) > MAX_HEAD_CHARS
        or any(c in HEAD_FORBIDDEN or c.isdecimal() for c in head)
        or any(source in head for source in words.sources.values())
    )


def _well_formed(line: str) -> bool:
    """One line, one question mark (its last character), no markup or blank run the
    stored reply would change: what is stored is byte for byte what was computed, so
    the next turn can compare them."""
    return (
        len(line) <= MAX_LINE_CHARS
        and line == shown_text(line, MAX_LINE_CHARS)
        and "\n" not in line
        and line.count("?") + line.count("؟") == 1
        and line.endswith(("?", "؟"))
    )


def eligible(
    known: KnownEntries,
    waiting: Sequence[OpenOne],
    catalog: Catalog,
    *,
    complete: bool = True,
) -> list[Offer]:
    """The suggestions a bare "yes" may approve, oldest first, each with its line.

    A suggestion is eligible when it is `proposed`, not the owner's, of a kind and with
    fields the template lists (and values it allows), a whole entry as it is
    (`foresee`), and about something a person would not be asked about: no disagreement
    with another waiting suggestion, no duplicate, no near name, not an entry deleted
    or one of several of its name. A replacement of a known value IS eligible: the line
    shows the old value. `complete` False (more waiting than a read can hold): none."""
    if not complete or catalog.confirm is None:
        return []
    suggestions = [w.suggested for w in waiting]
    differ = disagreements(known, suggestions)
    twins = duplicates(known, suggestions)
    near = similar_names(known, suggestions)
    found: list[Offer] = []
    for one in waiting:
        sid = one.suggested.id
        if differ[sid] or twins[sid] or near[sid]:
            continue
        offer = _offer(one, known, catalog)
        if offer is not None:
            found.append(offer)
    return found


# --- the stored offer, and the next one -------------------------------------------


def last_line(text: str | None) -> str:
    """The last line of a stored reply: where the offer's line is."""
    return "" if not text else text.rsplit("\n", 1)[-1]


def matching(offers: Sequence[Offer], reply_text: str | None) -> Offer | None:
    """The one offer whose line, recomputed now, is exactly the last line of the stored
    reply. None for no match and for TWO (ambiguity fails closed)."""
    last = last_line(reply_text)
    found = [o for o in offers if last and o.line == last]
    return found[0] if len(found) == 1 else None


def cooled(line: str, history: Sequence[tuple[int, str]], turn: int) -> bool:
    """The line was offered within the last `OFFER_PAUSE_TURNS` turns, or has been
    offered `OFFERS_PER_WINDOW` times in `history` (the newest replies as
    `(turn, text)`): not offered again (design 6.3 element 7). Derived from the stored
    replies, never from a column."""
    turns = [t for t, text in history if last_line(text) == line]
    return len(turns) >= OFFERS_PER_WINDOW or any(
        0 < turn - t <= OFFER_PAUSE_TURNS for t in turns
    )


def next_offer(
    offers: Sequence[Offer], history: Sequence[tuple[int, str]], turn: int
) -> Offer | None:
    """The oldest eligible suggestion that is not cooled (`turn` is the one being
    answered)."""
    return next((o for o in offers if not cooled(o.line, history, turn)), None)


# --- the yes ------------------------------------------------------------------------


def looks_like_offer(text: str | None, words: ConfirmWords) -> bool:
    """The stored reply ends with the template's question: a pre-check with no
    authority (it skips the extract call and says which turn is a rule-C turn); the
    decision is `apply`'s, which compares the whole line."""
    return last_line(text).endswith(words.ask)


@dataclass(frozen=True)
class Outcome:
    """What rule C did with one yes: the code's sentence for the owner, and the offer
    it approved (None: nothing was approved, nothing was written)."""

    sentence: str
    approved: Offer | None = None


def read_target(known: KnownEntries, one: OpenOne) -> datetime.datetime | None:
    """The `updated_at` of the entry the suggestion is about, as `approve`'s `seen`
    wants it (None: the suggestion makes a new entry). The seam the stale-read test
    patches."""
    entry = foresee(known, one.suggested).entry
    return None if entry is None else entry.updated_at


class _NearNameAppeared(Exception):
    """A near name stood beside the new entry once the write lock was held."""


async def _near_name_appeared(
    session: AsyncSession, business_id: uuid.UUID, one: OpenOne
) -> bool:
    """After the approval of a NEW entry: another entry of its kind whose name is near
    its own (`similar_names`' rule, the entries half), which a review-screen approval
    may have made between the read and the lock. The approved entry is not its own
    neighbour."""
    name = one.suggested.fields.get("name")
    if not isinstance(name, str):
        return False
    after = await read_open_for_rules(session, business_id)
    mine = id_of(after.known.target(one.suggested).entry)
    person = one.suggested.kind is EntryKind.EMPLOYEE
    wanted = near_key(name, person=person)
    return wanted is not None and any(
        entry_id != mine and near_key(entry_name, person=person) == wanted
        for entry_id, entry_name in after.known.names(one.suggested.kind)
    )


async def apply(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    turn: int,
    rows: Sequence[Row],
    after_turn: int | None,
    catalog: Catalog,
) -> Outcome | None:
    """The decision of one bare yes, in the turn's write transaction, AFTER the
    interview lock is held and the turn was found open (the caller's job), reading
    everything again here. None: rule C does not apply (the newest reply is not an
    offer). Else an `Outcome`: approved, or, when ANYTHING is not exactly as offered,
    the not-applied sentence with nothing written.

    The evidence of the yes is the owner's message, read by the caller from
    `turn.text`; the target is the one eligible suggestion whose line, recomputed now,
    is the last line of the newest stored reply (none or two: no approval). The
    approval is `review.approve` with `seen` and nothing else: no `edited` (that would
    write the row as the owner's own words) and no `settle`, in a savepoint with its
    audit event, so a refusal for a reason of the data leaves nothing behind. A caller
    who may not write (`forbidden`) is not caught."""
    words = catalog.confirm
    # the newest reply row, with text or without (a fallback turn's has none): an older
    # offer behind a later turn is no offer (review S3)
    newest = next((r for r in reversed(rows) if r.kind == "reply"), None)
    if words is None or newest is None or not looks_like_offer(newest.body, words):
        return None
    refused = Outcome(words.not_applied)
    # the offer must be the reply of the turn right before this one, shown to the
    # owner as the newest (`after_turn`), and an offer (no question of its own)
    if (
        after_turn != newest.turn
        or newest.turn != turn - 1
        or newest.asked is not None
        or newest.fallback is not None
    ):
        return refused
    open_ = await read_open_for_rules(session, business_id)
    offers = eligible(open_.known, open_.waiting, catalog, complete=open_.complete)
    found = matching(offers, newest.body)
    if found is None:
        return refused
    one = next(w for w in open_.waiting if w.suggested.id == found.id)
    seen = read_target(open_.known, one)
    try:
        async with session.begin_nested():
            await approve(session, business_id, found.id, seen, edited=None, settle=())
            # `approve` holds the Brain's write lock now: look again for what the
            # review screen would have asked about, in the Brain as it is (review R5).
            if seen is None and await _near_name_appeared(session, business_id, one):
                raise _NearNameAppeared
            await record(
                session,
                business_id=business_id,
                action=AuditAction.ONBOARDING_CONFIRMED,
                target_type=AuditTarget.PROPOSAL,
                target_id=found.id,
                payload={"turn": turn},
            )
    except _NearNameAppeared:
        return refused  # the savepoint is rolled back: the approval wrote nothing
    except Exception as error:
        if not_applied(error):
            return refused
        raise
    return Outcome(found.approved, found)
