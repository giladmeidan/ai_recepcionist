"""What the open suggestions say, read without deciding any: the file `snapshots` and
`onboarding` read `proposals` through (T307 D3; the contract `snapshots-proposals`).

It holds the read of the waiting suggestions and nothing that writes the Brain, a
suggestion or an audit event, so it imports none of `owner.py`, `review.py` or
`brain/writes.py` (`owner-path` follows chains: the receptionist and the worker reach
`snapshots`). `review.py` imports its helpers back.

TWO READS. `open_suggestions` is what coverage reads (`brain.coverage.OpenSuggestion`):
the kind, the entry each is about now and the fields it states. `read_waiting` adds the
CONFLICTS (T209's cards): a suggestion that would replace a value the Brain knows, or
disagrees with another open suggestion about the same entry. A conflict names the kind,
what it is about (the weekday of a day, the topic of a policy) and the fields in
dispute; never a value. They are computed from the waiting rows every time, as
`rules.foresee` and `rules.disagreements` do for the review screen, and never stored.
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
