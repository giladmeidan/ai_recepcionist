"""The owner's path: every save a person makes in the Brain, and its undo.

THIS IS THE ONLY WAY A PERSON'S EDIT REACHES THE BRAIN, and an extracted fact never
comes through here: `sources` and the worker cannot import this file, directly or
through another (the contract `owner-path`; T201 decision 7, ADR-024).

Every function takes the user's session (`UserSessionDep`) and never opens or commits
one. Owner and administrator save and undo (`begin_write`: the role, then the Brain's
write lock); a stranger gets `not_found`, another role `forbidden`.

A SAVE leaves one `proposals` row per Brain row it changed: source `owner`, `approved`,
made and decided by the caller, with the whole entry before and after. The rows of one
save share a `change_id` (a week and all the policies are one change). The Brain rows,
their audit events and the `proposals` rows are one savepoint: all of them, or nothing,
even if the caller carries on in the same transaction. A row that changes gets the
source `owner`; a save that changes nothing writes nothing and keeps the source.

AN UNDO (`undo_change`) takes a whole change back, or nothing. Every row must still be
what the change left, in its fields and its source (`updated_at` does not count); then
each is put back with its old id and its old source. So the newest change goes first,
and undoing it makes the one before it undoable. An undo leaves no `proposals` row of
its own: it marks the change's rows `undone`, with who and when, and is not itself
undone. It touches the Brain only: a published version is not changed. Two things of a
deleted row that the Brain does not show are new when it comes back: `created_at` and
who wrote it.

WHAT THE OWNER SAID THERE IS NONE OF (`say_none`, `undo_none`; T203) takes this path
too: the same roles and the same write lock, an audit event each way. It leaves no
`proposals` row (a none is not an entry); undoing it deletes it.

WHAT THE OWNER SAID IN THE INTERVIEW (`say_facts`; T203 decisions 1 and 2) is a save
like any other, with the owner's words kept on each `proposals` row (`quote`). It
changes only what was stated: the entry is found by its match key (as an approval finds
it, `rules.KnownEntries`), the stated fields go over it, and nothing unmentioned is
emptied or deleted. A price's kind and amount go together, and so do a day's open or
closed and its times (`suggest.stated_fields`). The caller decides what is one change.

A PARTIAL DAY (T236, the owner's Q1) is the one thing that may be completed from the
Brain, and only for a caller that asks (`partial_days`, the v2 turn; without it, as
before): a weekday's `opens_at`, `closes_at` or both ends of its break go over the row
as it is under the write lock, and the rest of the day stays. Nothing is added to what
was said. With no row, a closed day or a merged day that is not valid, the fact is
refused.

A DATED DAY (T364, `dated_days`, the v1 turn) that states only some of its times is
completed the same way: from the row of that date when it is open, else from the regular
hours of its weekday. A break that no longer fits is left out. With no open day to take
the rest from, nothing is written and the caller is told (`needs_day`). The weekday's
own row is never touched.
"""

import datetime
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, cast

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import (
    ConfigurationData,
    ConfigurationEntry,
    Entry,
    EntryData,
    EntryKind,
    HoursData,
    HoursEntry,
    LocationData,
    LocationEntry,
    Policies,
    PoliciesData,
    PolicyEntry,
    PreferencesData,
    PreferencesEntry,
    Source,
    WeeklyHours,
    WeeklyHoursData,
)
from aibos_api.modules.brain.nones import ONE_ROW, NoneQuote, NoneTarget, SaidNone
from aibos_api.modules.brain.service import (
    READERS,
    TABLES,
    DuplicateEntry,
    EntryLimitReached,
    data_of,
    read_entries,
)
from aibos_api.modules.brain.writes import (
    Change,
    begin_write,
    delete_none,
    find_entry,
    insert_entry,
    insert_none,
    remove_entry,
    replace_entry,
    replace_set,
)
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.proposals.entries import (
    entry_from,
    entry_json,
    json_text,
    match_key,
    same_entry,
)
from aibos_api.modules.proposals.rules import KnownEntries, Suggested, foresee, id_of
from aibos_api.modules.proposals.suggest import stated_fields


class UndoReason(StrEnum):
    """Why a change cannot be undone (the `type` of the refusal's one detail)."""

    ALREADY_UNDONE = "already_undone"
    CHANGED_AGAIN = "changed_again"
    KEY_TAKEN = "key_taken"
    LIST_FULL = "list_full"


_REASONS = {
    UndoReason.ALREADY_UNDONE: "The change was already undone.",
    UndoReason.CHANGED_AGAIN: "An entry was changed again after this change.",
    UndoReason.KEY_TAKEN: "Another entry has the old name or day now.",
    UndoReason.LIST_FULL: "The list is full, so the entry has no place to come back.",
}


class UndoRefused(AppError):
    """The change cannot be undone any more. Nothing was written."""

    def __init__(self, reason: UndoReason) -> None:
        message = _REASONS[reason]
        super().__init__(
            ErrorCode.UNDO_REFUSED,
            409,
            message,
            details=[ErrorDetail(loc=[], msg=message, type=reason.value)],
        )
        self.reason = reason


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "Not found.")


# The server makes `id`, `created_by` (`auth.uid()`) and `created_at`.
_INSERT = text(
    "insert into public.proposals (business_id, kind, entry_id, status, source, "
    "before, after, change_id, match_key, quote, decided_by, decided_at) "
    "values (:business_id, :kind, :entry_id, 'approved', 'owner', "
    "cast(:before as jsonb), cast(:after as jsonb), :change_id, :match_key, :quote, "
    "(select auth.uid()), clock_timestamp())"
)


async def _record(
    session: AsyncSession,
    business_id: uuid.UUID,
    changes: Sequence[Change],
    *,
    change_id: uuid.UUID | None = None,
    quotes: Sequence[str | None] = (),
) -> bool:
    """One `proposals` row per changed row, all with one `change_id` (a new one unless
    given). `quotes`, beside `changes`, are the owner's words of each (T203: what the
    interview heard); a save from a form has none. True when a row was written."""
    change_id = change_id or uuid.uuid4()
    rows: list[dict[str, Any]] = []
    for index, change in enumerate(changes):
        if not change.changed:
            continue
        before = None if change.before is None else entry_json(change.before)
        after = None if change.after is None else entry_json(change.after)
        rows.append(
            {
                "business_id": business_id,
                "kind": change.kind.value,
                "entry_id": change.entry_id,
                "before": json_text(before),
                "after": json_text(after),
                "change_id": change_id,
                "match_key": match_key(change.kind, after or before or {}),
                "quote": quotes[index] if index < len(quotes) else None,
            }
        )
    if rows:
        await session.execute(_INSERT, rows)
    return bool(rows)


@asynccontextmanager
async def _saving(
    session: AsyncSession, business_id: uuid.UUID
) -> AsyncIterator[list[Change]]:
    """One save: the role and the lock, then one savepoint around what the block writes
    (it appends each `Change`) and the `proposals` rows of it."""
    await begin_write(session, business_id)
    changes: list[Change] = []
    async with session.begin_nested():
        yield changes
        await _record(session, business_id, changes)


async def create_entry(
    session: AsyncSession, business_id: uuid.UUID, data: EntryData
) -> Entry:
    """Add one entry (`data` is the model of one table).

    `DuplicateEntry` when the table's unique key is taken (for the one-row kinds: the
    business already has it). `EntryLimitReached` when the list is full."""
    async with _saving(session, business_id) as changes:
        change = await insert_entry(session, business_id, data, source=Source.OWNER)
        changes.append(change)
    return cast(Entry, change.after)


async def update_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: EntryData,
    entry_id: uuid.UUID | None = None,
) -> Entry:
    """Replace the entry's fields with `data`: a field left None becomes "not known".

    `entry_id` names the row for the five kinds that have an id and is `None` for the
    location and preferences, which are one row per business. `not_found` for an entry
    that does not exist or belongs to another business. `DuplicateEntry` when the new
    values take another row's unique key. Nothing changed: nothing written."""
    async with _saving(session, business_id) as changes:
        change = await replace_entry(
            session, business_id, data, source=Source.OWNER, entry_id=entry_id
        )
        if change is None:
            raise _not_found()
        changes.append(change)
    return cast(Entry, change.after)


async def delete_entry(
    session: AsyncSession, business_id: uuid.UUID, kind: EntryKind, entry_id: uuid.UUID
) -> None:
    """Delete one entry of a kind that has ids. `not_found` for an entry that does not
    exist, is already deleted or is another business's."""
    if not TABLES[kind].keyed_by_id:
        raise ValueError("this kind has one row per business and is not deleted")
    async with _saving(session, business_id) as changes:
        change = await remove_entry(session, business_id, kind, entry_id)
        if change is None:
            raise _not_found()
        changes.append(change)


async def save_location(
    session: AsyncSession, business_id: uuid.UUID, data: LocationData
) -> LocationEntry:
    """Create or replace the one location."""
    return cast(LocationEntry, await _save_one(session, business_id, data))


async def save_preferences(
    session: AsyncSession, business_id: uuid.UUID, data: PreferencesData
) -> PreferencesEntry:
    """Create or replace the one row of preferences."""
    return cast(PreferencesEntry, await _save_one(session, business_id, data))


async def save_configuration(
    session: AsyncSession, business_id: uuid.UUID, data: ConfigurationData
) -> ConfigurationEntry:
    """Create or replace the one row of the receptionist's configuration (T301). One
    change with its undo and its audit event, like every save here. It is written only
    here: a suggestion never reaches this kind (`brain.models.OWNER_ONLY`)."""
    return cast(ConfigurationEntry, await _save_one(session, business_id, data))


async def _save_one(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: LocationData | PreferencesData | ConfigurationData,
) -> Entry:
    async with _saving(session, business_id) as changes:
        change = await replace_entry(session, business_id, data, source=Source.OWNER)
        if change is None:
            change = await insert_entry(session, business_id, data, source=Source.OWNER)
        changes.append(change)
    return cast(Entry, change.after)


async def save_week(
    session: AsyncSession, business_id: uuid.UUID, week: WeeklyHoursData
) -> WeeklyHours:
    """Make the weekly days exactly `week`: a weekday that is not in it loses its row.
    Dated days are not touched."""
    async with _saving(session, business_id) as changes:
        changes += await replace_set(
            session, business_id, EntryKind.HOURS, week.days, source=Source.OWNER
        )
    days = [change.after for change in changes if change.after is not None]
    return WeeklyHours(days=cast(list[HoursEntry], days))


async def save_policies(
    session: AsyncSession, business_id: uuid.UUID, policies: PoliciesData
) -> Policies:
    """Make the policies exactly `policies`: a topic that is not in it loses its row."""
    async with _saving(session, business_id) as changes:
        changes += await replace_set(
            session,
            business_id,
            EntryKind.POLICY,
            policies.policies,
            source=Source.OWNER,
        )
    rows = [change.after for change in changes if change.after is not None]
    return Policies(policies=cast(list[PolicyEntry], rows))


# --- undo -----------------------------------------------------------------------------


@dataclass(frozen=True)
class OwnerChange:
    """What one owner's change did to one entry."""

    change_id: uuid.UUID
    before: Entry | None
    after: Entry | None


async def newest_change_of(
    session: AsyncSession,
    business_id: uuid.UUID,
    kind: EntryKind,
    entry_id: uuid.UUID | None,
) -> OwnerChange | None:
    """The owner's newest change of this entry that was not undone. Right after a save,
    in its transaction, it is that save. Any member may read it."""
    await require_role(session, business_id, READERS)
    result = await session.execute(
        text(
            "select change_id, before, after from public.proposals "
            "where business_id = :business_id and kind = :kind "
            "and entry_id is not distinct from :entry_id "
            "and source = 'owner' and status = 'approved' "
            "order by created_at desc, id limit 1"
        ),
        {"business_id": business_id, "kind": kind.value, "entry_id": entry_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        return None
    return OwnerChange(
        row["change_id"],
        entry_from(kind, row["before"]),
        entry_from(kind, row["after"]),
    )


async def undo_change(
    session: AsyncSession, business_id: uuid.UUID, change_id: uuid.UUID
) -> None:
    """Put back every entry of one owner's change (see the module docstring) and write
    `brain_change.undone` beside the entries' own events.

    `not_found` for a change that is nowhere or another business's. `UndoRefused`, and
    nothing written, when it was already undone, an entry was changed since, the old
    name or day is taken, or the list is full."""
    await begin_write(session, business_id)
    result = await session.execute(
        text(
            "select kind, entry_id, status, before, after from public.proposals "
            "where business_id = :business_id and change_id = :change_id "
            "order by created_at, id"
        ),
        {"business_id": business_id, "change_id": change_id},
    )
    rows = result.mappings().all()
    if not rows:
        raise _not_found()
    if any(row["status"] != "approved" for row in rows):
        raise UndoRefused(UndoReason.ALREADY_UNDONE)
    changes = []
    for row in rows:
        kind = EntryKind(row["kind"])
        change = Change(
            kind, entry_from(kind, row["before"]), entry_from(kind, row["after"])
        )
        now = await find_entry(session, business_id, kind, row["entry_id"])
        if not same_entry(now, change.after):
            raise UndoRefused(UndoReason.CHANGED_AGAIN)
        changes.append(change)
    try:
        async with session.begin_nested():
            await _put_back(session, business_id, changes)
            await session.execute(
                text(
                    "update public.proposals set status = 'undone', "
                    "decided_by = (select auth.uid()), decided_at = clock_timestamp() "
                    "where business_id = :business_id and change_id = :change_id"
                ),
                {"business_id": business_id, "change_id": change_id},
            )
            await record(
                session,
                business_id=business_id,
                action=AuditAction.BRAIN_CHANGE_UNDONE,
                target_type=AuditTarget.BRAIN_CHANGE,
                target_id=change_id,
                payload={"kind": changes[0].kind.value, "entries": len(changes)},
            )
    except DuplicateEntry:
        raise UndoRefused(UndoReason.KEY_TAKEN) from None
    except EntryLimitReached:
        raise UndoRefused(UndoReason.LIST_FULL) from None


async def _put_back(
    session: AsyncSession, business_id: uuid.UUID, changes: Sequence[Change]
) -> None:
    """Deletes, then updates, then inserts: a place or a key that the change itself took
    is free before the row that had it comes back."""
    for change in changes:
        if change.before is None:
            await remove_entry(session, business_id, change.kind, change.entry_id)
    for change in changes:
        if change.before is not None and change.after is not None:
            await replace_entry(
                session,
                business_id,
                data_of(TABLES[change.kind], change.before),
                source=change.before.source,
                entry_id=change.entry_id,
            )
    for change in changes:
        if change.before is not None and change.after is None:
            await insert_entry(
                session,
                business_id,
                data_of(TABLES[change.kind], change.before),
                source=change.before.source,
                entry_id=change.entry_id,
            )


# --- the owner said none (T203) -------------------------------------------------------


class NoneRefused(AppError):
    """409: the Brain already has a value where the owner said there is none (a value
    always wins, so the none would say nothing). Nothing was written."""

    def __init__(self) -> None:
        message = "The Brain already has a value for this."
        super().__init__(
            ErrorCode.NONE_REFUSED,
            409,
            message,
            details=[ErrorDetail(loc=[], msg=message, type="has_value")],
        )


@dataclass(frozen=True)
class NoneSaid:
    """The record, and whether this call made it (False: it was already there)."""

    none: SaidNone
    created: bool


_QUOTE: TypeAdapter[str] = TypeAdapter(NoneQuote)


def _quote(quote: str) -> str:
    """The owner's words, cleaned; a 422 that names `quote` and never holds it."""
    try:
        return _QUOTE.validate_python(quote)
    except ValidationError:
        message = "The quote must be the owner's words, 1 to 2,000 characters."
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            422,
            message,
            details=[ErrorDetail(loc=["quote"], msg=message, type="invalid_quote")],
        ) from None


async def _has_value(
    session: AsyncSession, business_id: uuid.UUID, target: NoneTarget
) -> bool:
    """Whether the Brain already answers what the none is about: the field of the
    one-row entry or of the named entry, any entry of a section, or the field of every
    entry (a none about all of them still covers those that lack it)."""
    if target.kind in ONE_ROW or target.entry_id is not None:
        entry = await find_entry(session, business_id, target.kind, target.entry_id)
        if entry is None:
            if target.entry_id is not None:
                raise _not_found()
            return False
        return getattr(entry, cast(str, target.field)) is not None
    entries = await read_entries(session, business_id, target.kind)
    if target.field is None:
        return bool(entries)
    return bool(entries) and all(
        getattr(entry, target.field) is not None for entry in entries
    )


async def say_none(
    session: AsyncSession,
    business_id: uuid.UUID,
    target: NoneTarget,
    quote: str,
) -> NoneSaid:
    """Record that the owner said there is none of `target`, with their words. Owner
    and administrator; a stranger gets `not_found`, another role `forbidden`.
    `not_found` too when `target` names an entry the business does not have; a quote
    that is blank or too long is a 422; `NoneRefused` when the Brain already has the
    value. Saying it again returns the first record, `created` False, and writes
    nothing."""
    await begin_write(session, business_id)
    words = _quote(quote)
    if await _has_value(session, business_id, target):
        raise NoneRefused()
    said, created = await insert_none(session, business_id, target, words)
    return NoneSaid(said, created)


async def undo_none(
    session: AsyncSession, business_id: uuid.UUID, none_id: uuid.UUID
) -> None:
    """Take back what the owner said there is none of: the record is deleted, with an
    audit event. `not_found` for one that is nowhere, already undone, or another
    business's; `forbidden` for a role that may not write."""
    await begin_write(session, business_id)
    if await delete_none(session, business_id, none_id) is None:
        raise _not_found()


# --- what the owner said in the interview (T203) --------------------------------------


@dataclass(frozen=True)
class SaidFact:
    """One fact the owner said about one entry: the fields stated, the key included, in
    the JSON form of the kind's `*Data` model, and the owner's words (verbatim from
    their message: the caller checked it, decision 1)."""

    kind: EntryKind
    fields: Mapping[str, Any]
    quote: str


@dataclass(frozen=True)
class FactsSaid:
    """What `say_facts` did with each fact, by its position. `change_id` is None when
    nothing changed. `incomplete` facts are valid field by field but not a whole entry
    yet (a phone before the city): they are not the owner's path (decision 1), and the
    caller may suggest them. `refused` ones are invalid, or would take a key or a place
    that is not there (a name several entries have, a full list)."""

    change_id: uuid.UUID | None
    written: tuple[int, ...]
    incomplete: tuple[int, ...]
    refused: tuple[int, ...]
    # Dated days (T364) that state part of the day, with no open day to complete it.
    needs_day: tuple[int, ...] = ()


@dataclass(frozen=True)
class _Planned:
    index: int
    entry: Entry | None
    data: EntryData
    quote: str


_DAY_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")


def _day_change(kind: EntryKind, given: Mapping[str, Any]) -> dict[str, Any]:
    """The stated fields of a change of part of a weekday (module docstring), the note
    cleaned; the times are checked with the merged day. `ValueError` or
    `ValidationError` when `given` is not one: no time stated, one end of a break, a
    day said closed, or a dated day."""
    stated = {name: v for name, v in given.items() if v is not None}
    times = {name: stated.pop(name) for name in _DAY_TIMES if name in stated}
    if (
        kind is not EntryKind.HOURS
        or not times
        or ("break_starts_at" in times) != ("break_ends_at" in times)
        or stated.pop("is_closed", False) is not False
        or "weekday" not in stated
    ):
        raise ValueError("not a change of part of a weekday")
    rest = HoursData.model_validate({**stated, "is_closed": True})
    return {**rest.model_dump(mode="json", include=set(stated)), **times}


def _open_day(known: KnownEntries, key: Mapping[str, Any]) -> dict[str, Any] | None:
    about = Suggested(
        uuid.uuid4(), EntryKind.HOURS, None, match_key(EntryKind.HOURS, key), dict(key)
    )
    entry = known.target(about).entry
    if not isinstance(entry, HoursEntry) or entry.is_closed:
        return None
    return known.fields(EntryKind.HOURS, entry)


def _is_part_of_a_date(kind: EntryKind, given: Mapping[str, Any]) -> bool:
    return (
        kind is EntryKind.HOURS
        and given.get("on_date") is not None
        and given.get("is_closed") is not True
        and (given.get("opens_at") is None or given.get("closes_at") is None)
        and any(given.get(name) is not None for name in _DAY_TIMES)
    )


def _whole_date(known: KnownEntries, given: Mapping[str, Any]) -> dict[str, Any] | None:
    """A dated day's stated times over the day it changes (module docstring); None when
    there is no open day to take the rest from."""
    on_date = datetime.date.fromisoformat(str(given["on_date"]))
    weekday = (on_date.weekday() + 1) % 7
    base = _open_day(known, {"on_date": given["on_date"]})
    base = base or _open_day(known, {"weekday": weekday})
    if base is None:
        return None
    stated = {name: v for name, v in given.items() if v is not None}
    whole = {**{name: base.get(name) for name in _DAY_TIMES}, **stated}
    starts, ends = whole["break_starts_at"], whole["break_ends_at"]
    if (
        "break_starts_at" not in stated
        and "break_ends_at" not in stated
        and starts is not None
        and ends is not None
        and not whole["opens_at"] < starts < ends < whole["closes_at"]
    ):
        whole["break_starts_at"] = whole["break_ends_at"] = None
    return whole


async def say_facts(
    session: AsyncSession,
    business_id: uuid.UUID,
    facts: Sequence[SaidFact],
    *,
    partial_days: bool = False,
    dated_days: bool = False,
) -> FactsSaid:
    """Write what the owner said as ONE change (one `change_id`, undone together by
    `undo_change`), each Brain row with its quote. Owner and administrator; a stranger
    gets `not_found`, another role `forbidden`.

    Each fact is merged over the entry it names (see the module docstring). Two facts
    about one entry: the second is refused (the caller merges them first). The whole
    change is one savepoint: a duplicate key or a full list refuses every fact of it
    and writes nothing. Never raises for a fact: it says what became of each.

    `partial_days`: a change of part of a day is completed from the Brain (module
    docstring); False (the default) refuses it. `dated_days`: the same for a dated day
    (`needs_day` when there is nothing to complete it from)."""
    await begin_write(session, business_id)
    kinds = sorted({fact.kind for fact in facts})
    known = KnownEntries(
        {kind: await read_entries(session, business_id, kind) for kind in kinds}
    )
    planned: list[_Planned] = []
    incomplete: list[int] = []
    refused: list[int] = []
    needs_day: list[int] = []
    seen: set[tuple[EntryKind, str | None]] = set()
    for index, fact in enumerate(facts):
        partial = False
        try:
            words = _QUOTE.validate_python(fact.quote)
            given: Mapping[str, Any] | None = fact.fields
            if dated_days and _is_part_of_a_date(fact.kind, fact.fields):
                given = _whole_date(known, fact.fields)
            if given is None:
                needs_day.append(index)
                continue
            try:
                fields = stated_fields(fact.kind, given)
            except (ValidationError, ValueError):
                if not partial_days:
                    raise
                fields, partial = _day_change(fact.kind, fact.fields), True
        except (ValidationError, ValueError):
            refused.append(index)
            continue
        key = match_key(fact.kind, fields)
        about = Suggested(uuid.uuid4(), fact.kind, None, key, fields)
        target = known.target(about)
        if target.candidates or (fact.kind, key) in seen:
            refused.append(index)
            continue
        seen.add((fact.kind, key))
        foreseen = foresee(known, about)
        if partial and (
            not isinstance(foreseen.entry, HoursEntry)
            or foreseen.entry.is_closed
            or foreseen.result is None
        ):
            refused.append(index)  # never a suggestion: only a whole day can be one
            continue
        if foreseen.result is None:
            incomplete.append(index)
            continue
        planned.append(_Planned(index, foreseen.entry, foreseen.result, words))
    if not planned:
        return FactsSaid(None, (), tuple(incomplete), tuple(refused), tuple(needs_day))
    change_id = uuid.uuid4()
    try:
        async with session.begin_nested():
            changes = [await _apply_said(session, business_id, one) for one in planned]
            wrote = await _record(
                session,
                business_id,
                changes,
                change_id=change_id,
                quotes=[one.quote for one in planned],
            )
    except (DuplicateEntry, EntryLimitReached):
        refused += [one.index for one in planned]
        return FactsSaid(
            None, (), tuple(incomplete), tuple(sorted(refused)), tuple(needs_day)
        )
    return FactsSaid(
        change_id if wrote else None,
        tuple(one.index for one in planned),
        tuple(incomplete),
        tuple(refused),
        tuple(needs_day),
    )


async def _apply_said(
    session: AsyncSession, business_id: uuid.UUID, one: _Planned
) -> Change:
    if one.entry is None:
        return await insert_entry(session, business_id, one.data, source=Source.OWNER)
    change = await replace_entry(
        session, business_id, one.data, source=Source.OWNER, entry_id=id_of(one.entry)
    )
    if change is None:  # the write lock is held since the read: it is still there
        raise RuntimeError("an entry read under the write lock is gone")
    return change


@dataclass(frozen=True)
class ChangeRow:
    """One Brain row of an owner's change, as the interview echoes it (decision 3): what
    the row became (`after`; None when the change deleted it), the owner's words, and
    whether the change was undone since."""

    change_id: uuid.UUID
    kind: EntryKind
    entry_id: uuid.UUID | None
    after: dict[str, Any] | None
    quote: str | None
    undone: bool


async def read_changes(
    session: AsyncSession, business_id: uuid.UUID, change_ids: Sequence[uuid.UUID]
) -> list[ChangeRow]:
    """The rows of these owner's changes, in the order written. Any member."""
    await require_role(session, business_id, READERS)
    if not change_ids:
        return []
    result = await session.execute(
        text(
            "select change_id, kind, entry_id, after, quote, status "
            "from public.proposals where business_id = :business_id "
            "and source = 'owner' and change_id = any(:ids) "
            "order by created_at, id"
        ),
        {"business_id": business_id, "ids": list(change_ids)},
    )
    return [
        ChangeRow(
            row["change_id"],
            EntryKind(row["kind"]),
            row["entry_id"],
            row["after"],
            row["quote"],
            row["status"] == "undone",
        )
        for row in result.mappings().all()
    ]
