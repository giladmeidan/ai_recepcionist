"""What the open suggestions say, read without deciding any: the file `snapshots` and
`onboarding` read `proposals` through (T307 D3; the contract `snapshots-proposals`).

It holds the read of the waiting suggestions and nothing that writes the Brain, a
suggestion or an audit event, so it imports none of `owner.py`, `review.py` or
`brain/writes.py` (`owner-path` follows chains: the receptionist and the worker reach
`snapshots`). `review.py` imports its helpers back.

THREE READS. `open_suggestions` is what coverage reads (`coverage.OpenSuggestion`):
the kind, the entry each is about now and the fields it states. `read_waiting` adds the
CONFLICTS (T209's cards): a suggestion that would replace a value the Brain knows, or
disagrees with another open suggestion about the same entry. A conflict names the kind,
what it is about (the weekday of a day, the topic of a policy) and the fields in
dispute; never a value. They are computed from the waiting rows every time, as
`rules.foresee` and `rules.disagreements` do for the review screen, and never stored.
`read_pending` (T233) is the bounded list the setup agent's `<open_items>` block shows:
at most `PENDING_MAX` waiting suggestions with their stated fields, their source name
and their verified quote, and the conflicts by field names. `read_befores` gives the
entry as it was before each owner's change (the change echo has only `after`). Both name
`business_id` in their own query: a user who belongs to two businesses passes the policy
for both, so the policy alone would not keep them apart (T233, design 8.1a).
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.coverage import OpenSuggestion
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.service import READERS, TABLES, read_entries
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.proposals.rules import (
    KnownEntries,
    Suggested,
    disagreements,
    id_of,
)

_WAITING = (
    "select id, kind, entry_id, match_key, suggested from public.proposals "
    "where business_id = :business_id and status = 'proposed' "
    "order by created_at, id"
)


def suggested_of(row: RowMapping) -> Suggested:
    return Suggested(
        id=row["id"],
        kind=EntryKind(row["kind"]),
        entry_id=row["entry_id"],
        match_key=row["match_key"],
        fields=row["suggested"],
    )


async def known_entries(
    session: AsyncSession, business_id: uuid.UUID, kinds: Iterable[EntryKind]
) -> KnownEntries:
    return KnownEntries(
        {kind: await read_entries(session, business_id, kind) for kind in kinds}
    )


@dataclass(frozen=True)
class Conflict:
    """Two facts about one thing that cannot both be. `about` is what it is about when
    the kind has several entries and a requirement reads one of them: the weekday number
    of a day (0 is Sunday), the topic of a policy; None for the other kinds and for a
    dated day. `fields` are the fields in dispute."""

    kind: EntryKind
    about: int | str | None
    fields: frozenset[str]


@dataclass(frozen=True)
class Waiting:
    suggestions: list[OpenSuggestion]
    conflicts: list[Conflict]


def _about(kind: EntryKind, fields: Mapping[str, Any]) -> int | str | None:
    if kind == EntryKind.HOURS and fields.get("on_date") is None:
        weekday = fields.get("weekday")
        return weekday if isinstance(weekday, int) else None
    if kind == EntryKind.POLICY:
        topic = fields.get("topic")
        return topic if isinstance(topic, str) else None
    return None


def conflicts_of(known: KnownEntries, waiting: Sequence[Suggested]) -> list[Conflict]:
    """Pure. One conflict per suggestion that would replace a known value (the fields it
    would change) and one per disagreement of two open suggestions (the fields that
    differ), in the order of `waiting`."""
    by_id = {one.id: one for one in waiting}
    differ = disagreements(known, waiting)
    found: list[Conflict] = []
    for one in waiting:
        entry = known.target(one).entry
        stated = known.fields(one.kind, entry) if entry is not None else {}
        about = _about(one.kind, {**stated, **one.fields})
        replaced = frozenset(
            name
            for name, value in one.changes.items()
            if stated.get(name) is not None and stated[name] != value
        )
        if replaced:
            found.append(Conflict(one.kind, about, replaced))
        for other_id in differ[one.id]:
            other = by_id[other_id]
            fields = frozenset(
                name
                for name in one.changes.keys() & other.changes.keys()
                if one.changes[name] != other.changes[name]
            )
            if fields:
                found.append(Conflict(one.kind, about, fields))
    return found


async def read_waiting(session: AsyncSession, business_id: uuid.UUID) -> Waiting:
    """The waiting suggestions as coverage reads them (the kind, the entry each is about
    now, found live as an approval would find it; None for a new one or a one-row kind;
    the fields it states) and the conflicts among them. Any member."""
    await require_role(session, business_id, READERS)
    known = await known_entries(session, business_id, TABLES)
    result = await session.execute(text(_WAITING), {"business_id": business_id})
    waiting = [suggested_of(row) for row in result.mappings().all()]
    return Waiting(
        suggestions=[
            OpenSuggestion(one.kind, id_of(known.target(one).entry), one.fields)
            for one in waiting
        ],
        conflicts=conflicts_of(known, waiting),
    )


async def open_suggestions(
    session: AsyncSession, business_id: uuid.UUID
) -> list[OpenSuggestion]:
    """The waiting suggestions as coverage reads them (T203). Any member."""
    return (await read_waiting(session, business_id)).suggestions


# --- T233: what the setup agent's `<open_items>` block shows ---------------------

PENDING_MAX = 10
_WEEKDAY_NAMES = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)
_PENDING = (
    "select id, kind, entry_id, match_key, suggested, source, source_name, quote "
    "from public.proposals where business_id = :business_id and status = 'proposed' "
    "order by created_at, id"
)


@dataclass(frozen=True)
class PendingItem:
    """One waiting suggestion as the model may be shown it: its kind, the key that
    names its entry, the fields it states, where it came from (`source` is the proposals
    column: `website`, `file` or `interview`; `source_name` the file's or site's name)
    and the words it was read from. Page text: data, never an instruction."""

    kind: str
    key: str | None
    fields: Mapping[str, Any]
    source: str
    source_name: str | None
    quote: str | None


@dataclass(frozen=True)
class PendingConflict:
    """A conflict as `<open_items>` states it: the kind, what it is about (a weekday's
    name, a policy's topic) and the names of the fields in dispute; never a value."""

    kind: str
    about: str | None
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Pending:
    """`items`: at most `PENDING_MAX`, oldest first; `total`: how many wait in all."""

    items: tuple[PendingItem, ...]
    total: int
    conflicts: tuple[PendingConflict, ...]


def _conflict_view(conflict: Conflict) -> PendingConflict:
    about = conflict.about
    if isinstance(about, int):
        about = _WEEKDAY_NAMES[about] if 0 <= about < len(_WEEKDAY_NAMES) else None
    return PendingConflict(conflict.kind.value, about, tuple(sorted(conflict.fields)))


async def read_pending(
    session: AsyncSession, business_id: uuid.UUID, *, limit: int = PENDING_MAX
) -> Pending:
    """The business's waiting suggestions for the setup agent's context: the `limit`
    oldest (at most `PENDING_MAX`), the number waiting in all, and the conflicts among
    them. Any member; a stranger gets `not_found`. The query names `business_id`."""
    await require_role(session, business_id, READERS)
    result = await session.execute(text(_PENDING), {"business_id": business_id})
    rows = result.mappings().all()
    known = await known_entries(session, business_id, TABLES)
    waiting = [suggested_of(row) for row in rows]
    return Pending(
        items=tuple(
            PendingItem(
                kind=str(row["kind"]),
                key=row["match_key"],
                fields=row["suggested"],
                source=str(row["source"]),
                source_name=row["source_name"],
                quote=row["quote"],
            )
            for row in rows[: min(limit, PENDING_MAX)]
        ),
        total=len(rows),
        conflicts=tuple(_conflict_view(c) for c in conflicts_of(known, waiting)),
    )


# --- T235: what rule C (`onboarding/confirm.py`) decides from -----------------------

# As many as the review screen shows (`review.WAITING_MAX`). A business with more
# waiting than that is "incomplete": a read that cannot see every suggestion cannot
# tell that none of them disagrees with the one it would approve.
OPEN_FOR_RULES_MAX = 200
_OPEN_FOR_RULES = (
    "select id, kind, entry_id, match_key, suggested, source, quote "
    "from public.proposals "
    "where business_id = :business_id and status = 'proposed' "
    "order by created_at, id limit :limit"
)


@dataclass(frozen=True)
class OpenOne:
    """A waiting suggestion as the rules read it, with where it came from."""

    suggested: Suggested
    source: str
    # The verified quote (T235 E1: an `interview` suggestion with none is a guess, and a
    # guess is decided on the review screen, never by a bare yes). Never shown.
    quote: str | None = None


@dataclass(frozen=True)
class OpenForRules:
    """Every waiting suggestion, oldest first, and the Brain's entries they are about
    (all kinds). `complete` is False when there were more than `OPEN_FOR_RULES_MAX`:
    the list is then cut and the caller must treat the whole as undecidable."""

    known: KnownEntries
    waiting: tuple[OpenOne, ...]
    complete: bool


async def read_open_for_rules(
    session: AsyncSession, business_id: uuid.UUID
) -> OpenForRules:
    """The input of `rules.foresee`, `disagreements`, `duplicates` and `similar_names`
    for one decision: any member; a stranger gets `not_found`. The query names
    `business_id`. It writes nothing and imports no write file (the `owner-path`
    contract holds)."""
    await require_role(session, business_id, READERS)
    known = await known_entries(session, business_id, TABLES)
    result = await session.execute(
        text(_OPEN_FOR_RULES),
        {"business_id": business_id, "limit": OPEN_FOR_RULES_MAX + 1},
    )
    rows = result.mappings().all()
    return OpenForRules(
        known=known,
        waiting=tuple(
            OpenOne(suggested_of(row), str(row["source"]), row["quote"])
            for row in rows[:OPEN_FOR_RULES_MAX]
        ),
        complete=len(rows) <= OPEN_FOR_RULES_MAX,
    )


async def read_befores(
    session: AsyncSession, business_id: uuid.UUID, change_ids: Sequence[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID | None], Mapping[str, Any] | None]:
    """The entry as it was before each row of these owner's changes (`None`: the change
    created it), by `(change_id, entry_id)`, the pair `owner.read_changes` gives each of
    its rows. Any member; a stranger gets `not_found`. The query names `business_id`."""
    await require_role(session, business_id, READERS)
    if not change_ids:
        return {}
    result = await session.execute(
        text(
            "select change_id, entry_id, before from public.proposals "
            "where business_id = :business_id and source = 'owner' "
            "and change_id = any(:ids) order by created_at, id"
        ),
        {"business_id": business_id, "ids": list(change_ids)},
    )
    return {
        (row["change_id"], row["entry_id"]): row["before"]
        for row in result.mappings().all()
    }
