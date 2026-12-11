"""The functions that change a Brain table. ONLY THE `proposals` MODULE IMPORTS THIS
FILE (the contract `brain-writes`), and `sources` and the worker cannot reach it through
anything (`owner-path`): a change of the Brain always leaves a `proposals` row, and an
extracted fact has no way round the owner (T201 decision 7, ADR-024).

The caller begins with `begin_write` in the same transaction (the role, then the write
lock), writes the `proposals` row, and holds one savepoint around both, so that neither
is kept without the other.

`source` IS REQUIRED everywhere and named in the SQL: the column's default is `owner`,
so a write that could leave it out would file a website's fact as the owner's. It is set
on a row that changes; a write that changes nothing keeps the row's source (decision 1).

Each write is one savepoint holding the statement and its audit event (`audit.record`),
so it leaves nothing behind when either is refused, even if the caller carries on in the
same transaction. A set (`replace_set`) is one savepoint around all its rows. A second
row for a weekday, a date, a service name or a policy topic (and a second location or
preferences row) is `DuplicateEntry`, never a raw database error. The database sets
`created_at` and, unless an undo puts a deleted row back, `id`; the statement sets
`updated_by` (`auth.uid()`) and `updated_at`.

Audit payloads hold the kind, a count and field names: never Brain text, names, phone
numbers or prices.

THE OWNER SAID NONE (T203): `insert_none` and `delete_none` write `brain_nones`,
outside the typed tables, each with its audit event. They leave no `proposals` row: a
none is not an entry, and undoing one is deleting it. The caller (`proposals.owner`) has
begun the write.
"""

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    AuditValue,
    record,
)
from aibos_api.modules.brain.models import (
    Entry,
    EntryData,
    EntryKind,
    HoursData,
    PolicyData,
    Source,
)
from aibos_api.modules.brain.nones import COLUMNS as NONE_COLUMNS
from aibos_api.modules.brain.nones import NoneTarget, SaidNone, none_of
from aibos_api.modules.brain.service import (
    TABLES,
    WRITERS,
    DuplicateEntry,
    EntryLimitReached,
    Table,
    entry_of,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import require_role

_BY_DATA: dict[type, Table] = {spec.data: spec for spec in TABLES.values()}
_PAYLOAD_MAX = 64  # the audit format's limit for a string value


@dataclass(frozen=True)
class Change:
    """One Brain row before and after a write, each the whole entry. `before` is None
    for a new row, `after` for a deleted one; they are equal when nothing was
    written."""

    kind: EntryKind
    before: Entry | None
    after: Entry | None

    @property
    def changed(self) -> bool:
        return self.before != self.after

    @property
    def entry_id(self) -> uuid.UUID | None:
        """None for the two one-row kinds."""
        return getattr(self.after or self.before, "id", None)


def table_of(data: EntryData) -> Table:
    spec = _BY_DATA.get(type(data))
    if spec is None:
        raise TypeError("data must be one of the Brain's *Data models")
    return spec


def created_payload(spec: Table) -> dict[str, AuditValue]:
    """Also the payload of a delete."""
    return {"kind": spec.kind.value}


def updated_payload(spec: Table, changed: Sequence[str]) -> dict[str, AuditValue]:
    """The kind, how many fields changed and their names joined by `+`. A list too long
    for the audit format is cut after a whole name and ends in `+more`."""
    joined = "+".join(changed)
    if len(joined) > _PAYLOAD_MAX:
        kept: list[str] = []
        for name in changed:
            if len("+".join([*kept, name, "more"])) > _PAYLOAD_MAX:
                break
            kept.append(name)
        joined = "+".join([*kept, "more"])
    return {"kind": spec.kind.value, "changed": len(changed), "fields": joined}


def _cast(spec: Table, column: str) -> str:
    return f"cast(:{column} as {spec.types.get(column, 'text')})"


def _params(
    spec: Table, business_id: uuid.UUID, data: EntryData, source: Source
) -> dict[str, Any]:
    # JSON mode makes every value a str, int, bool, None or list, and each is cast in
    # the statement to its column's type. A `jsonb` column takes the JSON text.
    values = data.model_dump(mode="json")
    for column, kind in spec.types.items():
        if kind == "jsonb" and values.get(column) is not None:
            values[column] = json.dumps(values[column], ensure_ascii=False)
    return {"business_id": business_id, "source": source.value, **values}


def _row(
    spec: Table, business_id: uuid.UUID, entry_id: uuid.UUID | None
) -> tuple[str, dict[str, Any]]:
    """The condition that names one row, and its parameters."""
    if spec.keyed_by_id != (entry_id is not None):
        raise ValueError(
            "entry_id is required for this kind"
            if spec.keyed_by_id
            else "this kind has one row per business: entry_id must be None"
        )
    if entry_id is None:
        return "business_id = :business_id", {"business_id": business_id}
    return (
        "business_id = :business_id and id = :id",
        {"business_id": business_id, "id": entry_id},
    )


def _duplicate(spec: Table, exc: IntegrityError) -> DuplicateEntry | None:
    """The typed error for a violated unique constraint of this table, else None (any
    other refusal is a bug or a database fault and stays what it is)."""
    diag = getattr(exc.orig, "diag", None)
    field = spec.unique.get(getattr(diag, "constraint_name", None) or "")
    if getattr(exc.orig, "sqlstate", None) != "23505" or field is None:
        return None
    return DuplicateEntry(spec.kind, field)


async def begin_write(session: AsyncSession, business_id: uuid.UUID) -> None:
    """The caller may edit this business's Brain, and nobody else does until the
    transaction ends."""
    # The role first: a stranger must not be able to hold a business's lock.
    await require_role(session, business_id, WRITERS)
    await take_write_lock(session, business_id)


async def find_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    kind: EntryKind,
    entry_id: uuid.UUID | None,
) -> Entry | None:
    """One row as it is now, locked until the transaction ends. `entry_id` names it for
    the five kinds that have an id and is None for the location and preferences."""
    spec = TABLES[kind]
    where, keys = _row(spec, business_id, entry_id)
    found = await session.execute(
        text(
            f"select {spec.returning} from public.{spec.table} where {where} for update"
        ),
        keys,
    )
    row = found.mappings().one_or_none()
    return None if row is None else entry_of(spec, row)


async def insert_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: EntryData,
    *,
    source: Source,
    entry_id: uuid.UUID | None = None,
) -> Change:
    """Add one row and write `brain_entry.created`. `entry_id` is given only to put a
    deleted row back as it was; a new row gets its id from the database.

    `DuplicateEntry` when the table's unique key is taken (for the one-row kinds: the
    business already has it). `EntryLimitReached` when the list is full."""
    spec = table_of(data)
    if spec.limit is not None:
        count = await session.scalar(
            text(
                f"select count(*) from public.{spec.table} "
                "where business_id = :business_id"
            ),
            {"business_id": business_id},
        )
        if count is None or count >= spec.limit:
            raise EntryLimitReached(spec.kind, spec.limit)
    params = _params(spec, business_id, data, source)
    columns = ["business_id", "source", *spec.columns]
    values = [":business_id", ":source", *(_cast(spec, c) for c in spec.columns)]
    if entry_id is not None:
        columns.append("id")
        values.append(":id")
        params["id"] = entry_id
    sql = (
        f"insert into public.{spec.table} ({', '.join(columns)}) "
        f"values ({', '.join(values)}) returning {spec.returning}"
    )
    try:
        async with session.begin_nested():
            row = (await session.execute(text(sql), params)).mappings().one()
            entry = entry_of(spec, row)
            await record(
                session,
                business_id=business_id,
                action=AuditAction.BRAIN_ENTRY_CREATED,
                target_type=AuditTarget.BRAIN_ENTRY,
                target_id=getattr(entry, "id", business_id),
                payload=created_payload(spec),
            )
    except IntegrityError as exc:
        duplicate = _duplicate(spec, exc)
        if duplicate is None:
            raise
        raise duplicate from None
    return Change(spec.kind, None, entry)


async def replace_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: EntryData,
    *,
    source: Source,
    entry_id: uuid.UUID | None = None,
) -> Change | None:
    """Replace every writable field of the row with `data` (the model is complete, so
    its cross-field rules hold), set its source and write `brain_entry.updated`. A field
    left None becomes "not known". When no field changes nothing is written, the source
    and the audit event included. None when there is no such row. `DuplicateEntry` when
    the new values take another row's unique key."""
    spec = table_of(data)
    current = await find_entry(session, business_id, spec.kind, entry_id)
    if current is None:
        return None
    new_values, old_values = data.model_dump(), current.model_dump()
    changed = [c for c in spec.columns if old_values[c] != new_values[c]]
    if not changed:
        return Change(spec.kind, current, current)
    where, keys = _row(spec, business_id, entry_id)
    assignments = ", ".join(f"{c} = {_cast(spec, c)}" for c in spec.columns)
    sql = (
        f"update public.{spec.table} set {assignments}, source = :source, "
        f"updated_by = (select auth.uid()), updated_at = now() "
        f"where {where} returning {spec.returning}"
    )
    params = {**_params(spec, business_id, data, source), **keys}
    try:
        async with session.begin_nested():
            row = (await session.execute(text(sql), params)).mappings().one()
            entry = entry_of(spec, row)
            await record(
                session,
                business_id=business_id,
                action=AuditAction.BRAIN_ENTRY_UPDATED,
                target_type=AuditTarget.BRAIN_ENTRY,
                target_id=entry_id or business_id,
                payload=updated_payload(spec, changed),
            )
    except IntegrityError as exc:
        duplicate = _duplicate(spec, exc)
        if duplicate is None:
            raise
        raise duplicate from None
    return Change(spec.kind, current, entry)


async def remove_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    kind: EntryKind,
    entry_id: uuid.UUID | None,
) -> Change | None:
    """Delete one row and write `brain_entry.deleted`. None when there is no such row.
    The audit event says that it was there, not what it said: that is the `before` of
    the caller's `proposals` row."""
    spec = TABLES[kind]
    where, keys = _row(spec, business_id, entry_id)
    async with session.begin_nested():
        found = await session.execute(
            text(
                f"delete from public.{spec.table} where {where} "
                f"returning {spec.returning}"
            ),
            keys,
        )
        row = found.mappings().one_or_none()
        if row is None:
            return None
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BRAIN_ENTRY_DELETED,
            target_type=AuditTarget.BRAIN_ENTRY,
            target_id=entry_id or business_id,
            payload=created_payload(spec),
        )
    return Change(kind, entry_of(spec, row), None)


# The two kinds a form saves as a whole, and the key that names a row inside the set.
_SET_KEYS = {EntryKind.HOURS: "weekday", EntryKind.POLICY: "topic"}


async def replace_set(
    session: AsyncSession,
    business_id: uuid.UUID,
    kind: EntryKind,
    wanted: Sequence[HoursData] | Sequence[PolicyData],
    *,
    source: Source,
) -> list[Change]:
    """The rows whose key (the weekday, the topic) is not null become exactly `wanted`
    (each key once, which the set's model checks): one Change per row, the deleted ones
    first, then `wanted` in the order of its key. Compared by key, so a row that does
    not change keeps its id, source and `updated_at`. Deletes come first, so a full list
    can still change a day for another. Dated days are not touched."""
    spec, key = TABLES[kind], _SET_KEYS[kind]
    result = await session.execute(
        text(
            f"select id, {key} from public.{spec.table} "
            f"where business_id = :business_id and {key} is not null"
        ),
        {"business_id": business_id},
    )
    ids: dict[Any, uuid.UUID] = {row[1]: row[0] for row in result.all()}
    by_key = {getattr(data, key): data for data in wanted}
    changes: list[Change | None] = []
    async with session.begin_nested():
        for gone in sorted(ids.keys() - by_key.keys()):
            changes.append(await remove_entry(session, business_id, kind, ids[gone]))
        for value, data in sorted(by_key.items()):
            change = None
            if value in ids:
                change = await replace_entry(
                    session, business_id, data, source=source, entry_id=ids[value]
                )
            changes.append(
                change or await insert_entry(session, business_id, data, source=source)
            )
    return [change for change in changes if change is not None]


# --- the owner said none (T203) -------------------------------------------------------


async def insert_none(
    session: AsyncSession,
    business_id: uuid.UUID,
    target: NoneTarget,
    quote: str,
) -> tuple[SaidNone, bool]:
    """Record that the owner said there is none of `target`, and write
    `brain_none.recorded`; True when the row is new. Saying it again keeps the first
    row (its quote, who and when), writes nothing and gives False. The payload is the
    kind and whether it is about a field, an entry or a section: never the quote."""
    params = {
        "business_id": business_id,
        "kind": target.kind.value,
        "field": target.field,
        "entry_id": target.entry_id,
        "quote": quote,
    }
    async with session.begin_nested():
        made = await session.execute(
            text(
                "insert into public.brain_nones (business_id, kind, field, entry_id, "
                "quote) values (:business_id, :kind, :field, :entry_id, :quote) "
                f"on conflict do nothing returning {NONE_COLUMNS}"
            ),
            params,
        )
        row = made.mappings().one_or_none()
        if row is None:
            found = await session.execute(
                text(
                    f"select {NONE_COLUMNS} from public.brain_nones "
                    "where business_id = :business_id and kind = :kind "
                    "and field is not distinct from :field "
                    "and entry_id is not distinct from :entry_id"
                ),
                params,
            )
            return none_of(found.mappings().one()), False
        said = none_of(row)
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BRAIN_NONE_RECORDED,
            target_type=AuditTarget.BRAIN_NONE,
            target_id=said.id,
            payload=_none_payload(said),
        )
    return said, True


async def delete_none(
    session: AsyncSession, business_id: uuid.UUID, none_id: uuid.UUID
) -> SaidNone | None:
    """Take a none back and write `brain_none.undone`. None when there is no such row
    (never was, already undone, or another business's)."""
    async with session.begin_nested():
        found = await session.execute(
            text(
                "delete from public.brain_nones "
                "where business_id = :business_id and id = :id "
                f"returning {NONE_COLUMNS}"
            ),
            {"business_id": business_id, "id": none_id},
        )
        row = found.mappings().one_or_none()
        if row is None:
            return None
        said = none_of(row)
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BRAIN_NONE_UNDONE,
            target_type=AuditTarget.BRAIN_NONE,
            target_id=said.id,
            payload=_none_payload(said),
        )
    return said


def _none_payload(said: SaidNone) -> dict[str, AuditValue]:
    about = "section" if said.field is None else "field"
    if said.entry_id is not None:
        about = "entry"
    return {"kind": said.kind.value, "about": about}
