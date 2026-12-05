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
"""

import uuid
from collections.abc import AsyncIterator, Sequence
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
    Entry,
    EntryData,
    EntryKind,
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
    "before, after, change_id, match_key, decided_by, decided_at) "
    "values (:business_id, :kind, :entry_id, 'approved', 'owner', "
    "cast(:before as jsonb), cast(:after as jsonb), :change_id, :match_key, "
    "(select auth.uid()), clock_timestamp())"
)


async def _record(
    session: AsyncSession, business_id: uuid.UUID, changes: Sequence[Change]
) -> None:
    """One `proposals` row per changed row, all with one new `change_id`."""
    change_id = uuid.uuid4()
    rows: list[dict[str, Any]] = []
    for change in changes:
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
            }
        )
    if rows:
        await session.execute(_INSERT, rows)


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


async def _save_one(
    session: AsyncSession, business_id: uuid.UUID, data: LocationData | PreferencesData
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
