"""What a suggestion would do to the Brain as it is now. Pure: no SQL, nothing stored.

`suggest`, the read and every approval ask these same functions, so what a person is
shown and what an approval does cannot differ (T201 decisions 3 and 4).

WHICH ENTRY A SUGGESTION IS ABOUT is found live, every time (`KnownEntries.target`):

1. The entry `entry_id` names, if it is still there. A day or a policy must also still
   be that day or that topic: when the owner moved a dated day to another date, the fact
   is not about the new date.
2. Else the entry with the same `match_key` (the same words: case, spaces and invisible
   marks do not count). The key compared is the stored one, which T209 may move.
3. Several entries with that key (two employees of one name, "Gel" and "GEL"): the one
   whose name is the same letter for letter, if it is the only one. Else NONE of them:
   it may be about any, so it is a new entry, shown as one (`several_entries`), and it
   never overwrites one of them. To change one, a person edits that entry.
4. Else a new entry.

WHAT IT WOULD BE. The fields of the suggestion over the entry as it is, without the key:
an approval never renames and never empties a field the source did not mention. A price
(kind and amount) and the times of a day are whole in `suggested`, so a null there is
part of what the source said: "closed" has no times.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, cast

from pydantic import ValidationError

from aibos_api.modules.brain.models import STORED, Entry, EntryData, EntryKind
from aibos_api.modules.brain.service import TABLES
from aibos_api.modules.proposals.entries import KEY_FIELDS, entry_json, match_key
from aibos_api.modules.proposals.similar import near_key


class BulkBlock(StrEnum):
    """Why a suggestion cannot be approved with many others: a person decides it alone,
    with before and after in front of them. Computed, never stored. In the order in
    which one of them is given as THE reason."""

    INCOMPLETE = "incomplete"  # not a whole entry: only editing it can approve it
    ENTRY_DELETED = "entry_deleted"  # its entry is gone: approving adds it again
    SEVERAL_ENTRIES = "several_entries"  # several have its name: it would be a new one
    SIMILAR_NAME = "similar_name"  # a near name: a person says if it is the same one
    SUGGESTIONS_DIFFER = "suggestions_differ"  # another open one has another value
    REPLACES_VALUE = "replaces_value"  # a value that is known would change


@dataclass(frozen=True)
class Suggested:
    """The part of an open suggestion that the rules read."""

    id: uuid.UUID
    kind: EntryKind
    entry_id: uuid.UUID | None
    match_key: str | None
    fields: Mapping[str, Any]

    @property
    def changes(self) -> dict[str, Any]:
        """What it says about the entry: its fields without the key."""
        key = KEY_FIELDS[self.kind]
        return {name: v for name, v in self.fields.items() if name not in key}


@dataclass(frozen=True)
class _Known:
    entry: Entry
    fields: dict[str, Any]
    key: str | None


@dataclass(frozen=True)
class Target:
    """`entry` is None for a new one; `candidates` are the several it could be."""

    entry: Entry | None = None
    candidates: Sequence[Entry] = field(default=())
    deleted: bool = False


# The kinds whose key is what the fact is about, not only its name.
_ABOUT_ITS_KEY = (EntryKind.HOURS, EntryKind.POLICY)


def id_of(entry: Entry | None) -> uuid.UUID | None:
    """None for no entry, and for the two kinds that have one row and no id."""
    return getattr(entry, "id", None)


class KnownEntries:
    """The Brain's entries of some kinds, as the rules look them up."""

    def __init__(self, entries: Mapping[EntryKind, Iterable[Entry]]) -> None:
        self._rows: dict[tuple[EntryKind, uuid.UUID | None], _Known] = {}
        self._same: dict[tuple[EntryKind, str | None], list[uuid.UUID | None]] = (
            defaultdict(list)
        )
        for kind, found in entries.items():
            for entry in found:
                self.put(kind, entry)

    def put(
        self, kind: EntryKind, entry: Entry, *, also_key: str | None = None
    ) -> None:
        """A new entry, or the same entry after an approval (which keeps its key).
        `also_key` is the stored key of the suggestion that made it: a suggestion that a
        person linked onto another one has that one's key, not the new entry's own, and
        the other one must find the entry it was said to be the same as (T209)."""
        fields = entry_json(entry)
        known = _Known(entry, fields, match_key(kind, fields))
        if (kind, id_of(entry)) not in self._rows:
            self._same[(kind, known.key)].append(id_of(entry))
        self._rows[(kind, id_of(entry))] = known
        if also_key is not None and id_of(entry) not in self._same[(kind, also_key)]:
            self._same[(kind, also_key)].append(id_of(entry))

    def names(self, kind: EntryKind) -> list[tuple[uuid.UUID, str]]:
        """The id and the name of each entry of a kind that is named by `name`."""
        return [
            (entry_id, str(known.fields["name"]))
            for (one, entry_id), known in self._rows.items()
            if one is kind and entry_id is not None and known.fields.get("name")
        ]

    def ids(self) -> list[uuid.UUID]:
        return [entry_id for _, entry_id in self._rows if entry_id is not None]

    def entry(self, kind: EntryKind, entry_id: uuid.UUID | None) -> Entry | None:
        known = self._rows.get((kind, entry_id))
        return None if known is None else known.entry

    def fields(self, kind: EntryKind, entry: Entry) -> dict[str, Any]:
        return self._rows[(kind, id_of(entry))].fields

    def target(self, suggested: Suggested) -> Target:
        """See the module docstring."""
        kind = suggested.kind
        if suggested.entry_id is not None:
            named = self._rows.get((kind, suggested.entry_id))
            if named is not None and (
                kind not in _ABOUT_ITS_KEY or named.key == suggested.match_key
            ):
                return Target(named.entry)
        ids = self._same.get((kind, suggested.match_key), ())
        same = [self._rows[(kind, one)] for one in ids]
        if len(same) > 1:
            exact = [
                known
                for known in same
                if all(
                    known.fields[name] == suggested.fields.get(name)
                    for name in KEY_FIELDS[kind]
                )
            ]
            same = exact if len(exact) == 1 else same
        if len(same) == 1:
            return Target(same[0].entry)
        if same:
            return Target(candidates=[known.entry for known in same])
        return Target(deleted=suggested.entry_id is not None)

    def says(self, suggested: Suggested) -> bool:
        """The Brain already says all of it (of several entries, one of them does)."""
        target = self.target(suggested)
        found = [target.entry] if target.entry else target.candidates
        changes = suggested.changes
        return any(
            all(self.fields(suggested.kind, one)[f] == v for f, v in changes.items())
            for one in found
        )


@dataclass(frozen=True)
class Foreseen:
    """What approving it as it is would do now. `result` is None when it would not be a
    valid entry. `blocks` has everything but `suggestions_differ`, which needs the other
    suggestions (`disagreements`)."""

    entry: Entry | None
    result: EntryData | None
    blocks: tuple[BulkBlock, ...]


def foresee(known: KnownEntries, suggested: Suggested) -> Foreseen:
    spec = TABLES[suggested.kind]
    target = known.target(suggested)
    blocks: list[BulkBlock] = []
    if target.entry is None:
        fields, context = dict(suggested.fields), None
        if target.deleted:
            blocks.append(BulkBlock.ENTRY_DELETED)
        if target.candidates:
            blocks.append(BulkBlock.SEVERAL_ENTRIES)
    else:
        now = known.fields(suggested.kind, target.entry)
        changes = suggested.changes
        fields = {column: now[column] for column in spec.columns} | changes
        # The rest of the entry may be older than the text rules (`brain.service`).
        context = STORED
        if any(now[f] is not None and now[f] != v for f, v in changes.items()):
            blocks.append(BulkBlock.REPLACES_VALUE)
    try:
        result = cast(EntryData, spec.data.model_validate(fields, context=context))
    except ValidationError:
        return Foreseen(target.entry, None, (BulkBlock.INCOMPLETE, *blocks))
    return Foreseen(target.entry, result, tuple(blocks))


def disagreements(
    known: KnownEntries, waiting: Sequence[Suggested]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """For each suggestion, the others about the same entry (the same key, or the same
    entry now) that have another value for a field both of them state. Two that state
    different fields, or the same values, do not disagree."""
    about: dict[Any, list[Suggested]] = defaultdict(list)
    for one in waiting:
        about[(one.kind, "key", one.match_key)].append(one)
        entry = known.target(one).entry
        if entry is not None:
            about[(one.kind, "entry", id_of(entry))].append(one)
    found: dict[uuid.UUID, dict[uuid.UUID, None]] = {one.id: {} for one in waiting}
    for group in about.values():
        for one in group:
            for other in group:
                if _differ(one.changes, other.changes):
                    found[one.id][other.id] = None
    return {one: list(others) for one, others in found.items()}


def _differ(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    return any(one[name] != other[name] for name in one.keys() & other.keys())


def duplicates(
    known: KnownEntries, waiting: Sequence[Suggested]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """For each suggestion, the others about the same entry (the same key, or the same
    entry now) that state the same fields with the same values: the same fact found
    twice (a price list as PDF and as CSV; a file and the website). They are shown as
    one line and decided together. Never stored."""
    about: dict[Any, list[Suggested]] = defaultdict(list)
    for one in waiting:
        about[(one.kind, "key", one.match_key)].append(one)
        entry = known.target(one).entry
        if entry is not None:
            about[(one.kind, "entry", id_of(entry))].append(one)
    found: dict[uuid.UUID, dict[uuid.UUID, None]] = {one.id: {} for one in waiting}
    for group in about.values():
        for one in group:
            for other in group:
                if one.id != other.id and one.changes == other.changes:
                    found[one.id][other.id] = None
    return {one: list(others) for one, others in found.items()}


@dataclass(frozen=True)
class NearName:
    """What a suggestion's name is near: an entry, or another suggestion."""

    type: Literal["entry", "suggestion"]
    id: uuid.UUID
    name: str


# The kinds that a near name is asked about: a name a person says one way or another.
# A question, a topic or a day is matched exactly (hours and policies by day and topic).
_NEAR_NAMES = (EntryKind.SERVICE, EntryKind.EMPLOYEE)


def near_entries(known: KnownEntries, one: Suggested) -> list[uuid.UUID]:
    """The entries of the Brain whose name is near this suggestion's (`similar_names`'
    rule, the entries half), the suggestion's own entry included when it has one: the
    caller leaves out the one it means. Nothing for a kind a near name is not asked
    about."""
    name = one.fields.get("name")
    if one.kind not in _NEAR_NAMES or not isinstance(name, str):
        return []
    person = one.kind is EntryKind.EMPLOYEE
    wanted = near_key(name, person=person)
    if wanted is None:
        return []
    return [
        entry_id
        for entry_id, entry_name in known.names(one.kind)
        if near_key(entry_name, person=person) == wanted
    ]


def similar_names(
    known: KnownEntries, waiting: Sequence[Suggested]
) -> dict[uuid.UUID, list[NearName]]:
    """For each service or employee suggestion that has NO entry of its own name (see
    `KnownEntries.target`), the entries of the Brain and the other waiting suggestions
    of the kind whose name is near its own (`similar.near_key`): "maybe the same?". A
    near
    entry is never the target until a person links the suggestion (ADR-024 decision 10),
    so this only asks. Entries first, then suggestions, each in the order given."""
    entries: dict[tuple[EntryKind, str], list[NearName]] = defaultdict(list)
    for kind in _NEAR_NAMES:
        for entry_id, entry_name in known.names(kind):
            entry_near = near_key(entry_name, person=kind is EntryKind.EMPLOYEE)
            if entry_near is not None:
                entries[(kind, entry_near)].append(
                    NearName("entry", entry_id, entry_name)
                )
    named: dict[uuid.UUID, tuple[tuple[EntryKind, str], str]] = {}
    suggestions: dict[tuple[EntryKind, str], list[Suggested]] = defaultdict(list)
    for one in waiting:
        name = one.fields.get("name")
        if one.kind not in _NEAR_NAMES or not isinstance(name, str):
            continue
        near = near_key(name, person=one.kind is EntryKind.EMPLOYEE)
        if near is not None:
            named[one.id] = ((one.kind, near), name)
            suggestions[(one.kind, near)].append(one)
    found: dict[uuid.UUID, list[NearName]] = {one.id: [] for one in waiting}
    for one in waiting:
        if one.id not in named:
            continue
        target = known.target(one)
        if target.entry is not None or target.candidates:
            continue
        group = named[one.id][0]
        found[one.id] = [
            *entries[group],
            *[
                NearName("suggestion", other.id, named[other.id][1])
                for other in suggestions[group]
                if other.id != one.id and other.match_key != one.match_key
            ],
        ]
    return found


def lines(same_as: Mapping[uuid.UUID, Sequence[uuid.UUID]]) -> int:
    """How many lines a person reads: a set of duplicates counts once."""
    seen: set[uuid.UUID] = set()
    found = 0
    for start in same_as:
        if start in seen:
            continue
        found += 1
        pending = [start]
        while pending:
            one = pending.pop()
            if one not in seen:
                seen.add(one)
                pending.extend(same_as[one])
    return found
