"""The Brain's services: read it whole; create, update and delete an entry; save a
one-row section, the whole week or all the policies.

Every function takes the user's session (`UserSessionDep`) and never opens or commits
one, so Row-Level Security applies and the caller's transaction is the unit of work
(ADR-017, ADR-019). Owner and administrator write; any member reads. A caller who is not
a member, or names a business that does not exist, gets `not_found` from every function;
a member whose role may not write gets `forbidden` (`require_role`).

WRITES OF ONE BUSINESS TAKE TURNS. Every write, once the role is checked, takes the
business's advisory lock (`take_write_lock`: the pattern of the publish lock, with its
own key) and holds it until the caller's transaction ends. What a write reads after it
(the count for the cap, whether the one row exists, the days of the week) is therefore
still true when it writes. Reading and publishing do not take it. A wait longer than the
statement timeout is the typed 503.

A write is one savepoint holding the statement and its audit event (`audit.record`), so
it leaves nothing behind when either is refused, even if the caller carries on in the
same transaction. A set (`save_week`, `save_policies`) is one savepoint around all its
rows: one whole set, or nothing. A second row for a weekday, a date, a service name or a
policy topic (and a second location or preferences row) is `DuplicateEntry`, never a raw
database error. The database sets `id`, `source` and `created_at`; the statement sets
`updated_by` (`auth.uid()`) and `updated_at`; a caller supplies none of them.

`update_entry` REPLACES every writable field of the entry with the given model (the
model is complete, so its cross-field rules hold): a field left `None` becomes "not
known". An update that changes nothing writes nothing, audit included. A set compares by
weekday or topic, so a row that did not change keeps its `id` and `updated_at`.

A refusal here is an `AppError`, so a route needs no `try`: `DuplicateEntry` and
`EntryLimitReached` are 409s.

Audit payloads hold the kind, a count and field names: never Brain text, names, phone
numbers or prices.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    AuditValue,
    record,
)
from aibos_api.modules.brain.models import (
    STORED,
    Brain,
    EmployeeData,
    EmployeeEntry,
    Entry,
    EntryData,
    EntryKind,
    FaqData,
    FaqEntry,
    HoursData,
    HoursEntry,
    LocationData,
    LocationEntry,
    Policies,
    PoliciesData,
    PolicyData,
    PolicyEntry,
    PreferencesData,
    PreferencesEntry,
    ServiceData,
    ServiceEntry,
    WeeklyHours,
    WeeklyHoursData,
)
from aibos_api.modules.identity.businesses import Role, require_role

WRITERS = frozenset({Role.OWNER, Role.ADMINISTRATOR})
READERS = frozenset(Role)


class DuplicateEntry(AppError):
    """The Brain already has this: a row for the weekday or date, a service of the name,
    a policy for the topic, or (for the two one-row kinds) the row itself. The message
    and the detail name the kind and the field, never a value."""

    def __init__(self, kind: EntryKind, field: str) -> None:
        message = f"A {kind.value} with the same {field} already exists."
        code = ErrorCode.DUPLICATE_ENTRY
        super().__init__(
            code,
            409,
            message,
            details=[ErrorDetail(loc=["body", field], msg=message, type=code.value)],
        )
        self.kind = kind
        self.field = field


class EntryLimitReached(AppError):
    """The business has as many entries of this kind as it may have (`Table.limit`)."""

    def __init__(self, kind: EntryKind, limit: int) -> None:
        super().__init__(
            ErrorCode.ENTRY_LIMIT_REACHED,
            409,
            f"A business has at most {limit} entries of the kind {kind.value}.",
        )
        self.kind = kind
        self.limit = limit


@dataclass(frozen=True)
class Table:
    """What differs between the seven tables; everything else is shared code. `table`,
    the column names and the types below are ours, never a caller's, so they may be
    written into SQL text; every value is a bound parameter."""

    kind: EntryKind
    table: str
    data: type[BaseModel]
    entry: type[BaseModel]
    order: str
    # Writable columns that are not `text` (every `*Data` field is a column).
    types: Mapping[str, str]
    # Violated unique constraint -> the field to name in `DuplicateEntry`.
    unique: Mapping[str, str]
    keyed_by_id: bool = True
    # The most rows a business may have; None where a unique key already bounds them.
    limit: int | None = None

    @property
    def columns(self) -> list[str]:
        return list(self.data.model_fields)

    @property
    def returning(self) -> str:
        """The columns of an entry. Times come back as `HH:MM` text, the form the
        models hold."""
        parts = [
            f"left({c}::text, 5) as {c}" if self.types.get(c) == "time" else c
            for c in self.columns
        ]
        key = ["id"] if self.keyed_by_id else []
        return ", ".join([*key, "source", "updated_at", *parts])


_HOURS_TYPES = {
    "weekday": "smallint",
    "on_date": "date",
    "is_closed": "boolean",
    "opens_at": "time",
    "closes_at": "time",
    "break_starts_at": "time",
    "break_ends_at": "time",
}
_BYTES = 'collate "C"'  # byte order: the same on every machine and locale

TABLES: dict[EntryKind, Table] = {
    spec.kind: spec
    for spec in (
        Table(
            EntryKind.LOCATION,
            "business_locations",
            LocationData,
            LocationEntry,
            "business_id",
            {},
            {"business_locations_pkey": "business"},
            keyed_by_id=False,
        ),
        Table(
            EntryKind.HOURS,
            "business_hours",
            HoursData,
            HoursEntry,
            "weekday, on_date, id",
            _HOURS_TYPES,
            {
                "business_hours_weekday_key": "weekday",
                "business_hours_on_date_key": "on_date",
            },
            limit=100,
        ),
        Table(
            EntryKind.SERVICE,
            "services",
            ServiceData,
            ServiceEntry,
            f"name {_BYTES}, id",
            {
                "price_amount": "numeric",
                "duration_minutes": "integer",
            },
            {"services_name_key": "name"},
            limit=200,
        ),
        Table(
            EntryKind.EMPLOYEE,
            "employees",
            EmployeeData,
            EmployeeEntry,
            f"name {_BYTES}, id",
            {},
            {},
            limit=50,
        ),
        Table(
            EntryKind.POLICY,
            "policies",
            PolicyData,
            PolicyEntry,
            f"topic {_BYTES}",
            {},
            {"policies_topic_key": "topic"},
        ),
        Table(
            EntryKind.FAQ,
            "faqs",
            FaqData,
            FaqEntry,
            f"question {_BYTES}, id",
            {},
            {},
            limit=100,
        ),
        Table(
            EntryKind.PREFERENCES,
            "preferences",
            PreferencesData,
            PreferencesEntry,
            "business_id",
            {"languages": "text[]"},
            {"preferences_pkey": "business"},
            keyed_by_id=False,
        ),
    )
}
_BY_DATA: dict[type, Table] = {spec.data: spec for spec in TABLES.values()}

_NOT_FOUND = "Not found."
_PAYLOAD_MAX = 64  # the audit format's limit for a string value


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, _NOT_FOUND)


def _table_of(data: EntryData) -> Table:
    spec = _BY_DATA.get(type(data))
    if spec is None:
        raise TypeError("data must be one of the Brain's *Data models")
    return spec


def _cast(spec: Table, column: str) -> str:
    return f"cast(:{column} as {spec.types.get(column, 'text')})"


async def take_write_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Wait for the business's write lock, then hold it until the transaction ends."""
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext('brain.write'), hashtext(:b))"),
        {"b": str(business_id)},
    )


async def _begin_write(session: AsyncSession, business_id: uuid.UUID) -> None:
    # The role first: a stranger must not be able to hold a business's lock.
    await require_role(session, business_id, WRITERS)
    await take_write_lock(session, business_id)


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


def _entry(spec: Table, row: Any) -> Entry:
    # A stored row is read as it is: the text rules apply to what is written, so a row
    # that was legal before them (or came from raw SQL) never breaks reading the Brain.
    return cast(Entry, spec.entry.model_validate(dict(row), context=STORED))


def _duplicate(spec: Table, exc: IntegrityError) -> DuplicateEntry | None:
    """The typed error for a violated unique constraint of this table, else None (any
    other refusal is a bug or a database fault and stays what it is)."""
    diag = getattr(exc.orig, "diag", None)
    field = spec.unique.get(getattr(diag, "constraint_name", None) or "")
    if getattr(exc.orig, "sqlstate", None) != "23505" or field is None:
        return None
    return DuplicateEntry(spec.kind, field)


def _params(business_id: uuid.UUID, data: EntryData) -> dict[str, Any]:
    # JSON mode makes every value a str, int, bool, None or list, and each is cast in
    # the statement to its column's type.
    return {"business_id": business_id, **data.model_dump(mode="json")}


async def read_brain(session: AsyncSession, business_id: uuid.UUID) -> Brain:
    """The whole Brain of a business the caller belongs to, in a stable order (see
    `Brain`). Each table is read by its own statement, so a write that commits between
    two of them can show in one table and not another."""
    await require_role(session, business_id, READERS)
    rows: dict[EntryKind, list[Entry]] = {}
    for kind, spec in TABLES.items():
        result = await session.execute(
            text(
                f"select {spec.returning} from public.{spec.table} "
                f"where business_id = :business_id order by {spec.order}"
            ),
            {"business_id": business_id},
        )
        rows[kind] = [_entry(spec, row) for row in result.mappings().all()]
    singles = {kind: found[0] if found else None for kind, found in rows.items()}
    return Brain.model_validate(
        {
            "business_id": business_id,
            "location": singles[EntryKind.LOCATION],
            "hours": rows[EntryKind.HOURS],
            "services": rows[EntryKind.SERVICE],
            "employees": rows[EntryKind.EMPLOYEE],
            "policies": rows[EntryKind.POLICY],
            "faqs": rows[EntryKind.FAQ],
            "preferences": singles[EntryKind.PREFERENCES],
        }
    )


async def create_entry(
    session: AsyncSession, business_id: uuid.UUID, data: EntryData
) -> Entry:
    """Add one entry (`data` is the model of one table) and write `brain_entry.created`.

    `DuplicateEntry` when the table's unique key is taken (for the one-row kinds: the
    business already has it). `EntryLimitReached` when the list is full."""
    spec = _table_of(data)
    await _begin_write(session, business_id)
    return await _insert(session, business_id, spec, data)


async def _insert(
    session: AsyncSession, business_id: uuid.UUID, spec: Table, data: EntryData
) -> Entry:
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
    columns = spec.columns
    sql = (
        f"insert into public.{spec.table} (business_id, {', '.join(columns)}) "
        f"values (:business_id, {', '.join(_cast(spec, c) for c in columns)}) "
        f"returning {spec.returning}"
    )
    try:
        async with session.begin_nested():
            row = (
                (await session.execute(text(sql), _params(business_id, data)))
                .mappings()
                .one()
            )
            entry = _entry(spec, row)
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
    return entry


async def update_entry(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: EntryData,
    entry_id: uuid.UUID | None = None,
) -> Entry:
    """Replace the entry's fields with `data` and write `brain_entry.updated`.

    `entry_id` names the row for the five kinds that have an id and is `None` for the
    location and preferences, which are one row per business. `not_found` for an entry
    that does not exist or belongs to another business. `DuplicateEntry` when the new
    values take another row's unique key. Nothing changed: nothing written."""
    spec = _table_of(data)
    if spec.keyed_by_id != (entry_id is not None):
        raise ValueError(
            "entry_id is required for this kind"
            if spec.keyed_by_id
            else "this kind has one row per business: entry_id must be None"
        )
    await _begin_write(session, business_id)
    entry = await _replace(session, business_id, spec, data, entry_id)
    if entry is None:
        raise _not_found()
    return entry


async def _replace(
    session: AsyncSession,
    business_id: uuid.UUID,
    spec: Table,
    data: EntryData,
    entry_id: uuid.UUID | None,
) -> Entry | None:
    """`None` when there is no such row."""
    where = "business_id = :business_id" + (" and id = :id" if spec.keyed_by_id else "")
    keys: dict[str, Any] = {"business_id": business_id}
    if entry_id is not None:
        keys["id"] = entry_id
    current_row = (
        (
            await session.execute(
                text(
                    f"select {spec.returning} from public.{spec.table} "
                    f"where {where} for update"
                ),
                keys,
            )
        )
        .mappings()
        .one_or_none()
    )
    if current_row is None:
        return None
    current = _entry(spec, current_row)
    new_values = data.model_dump()
    old_values = current.model_dump()
    changed = [c for c in spec.columns if old_values[c] != new_values[c]]
    if not changed:
        return current
    assignments = ", ".join(f"{c} = {_cast(spec, c)}" for c in spec.columns)
    sql = (
        f"update public.{spec.table} set {assignments}, "
        f"updated_by = (select auth.uid()), updated_at = now() "
        f"where {where} returning {spec.returning}"
    )
    try:
        async with session.begin_nested():
            row = (
                (
                    await session.execute(
                        text(sql), {**_params(business_id, data), **keys}
                    )
                )
                .mappings()
                .one()
            )
            entry = _entry(spec, row)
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
    return entry


async def delete_entry(
    session: AsyncSession, business_id: uuid.UUID, kind: EntryKind, entry_id: uuid.UUID
) -> None:
    """Delete one entry of a kind that has ids and write `brain_entry.deleted`. The row
    is gone for good: the audit event says that it was there, not what it said.
    `not_found` for an entry that does not exist, is already deleted or is another
    business's."""
    spec = TABLES[kind]
    if not spec.keyed_by_id:
        raise ValueError("this kind has one row per business and is not deleted")
    await _begin_write(session, business_id)
    if not await _remove(session, business_id, spec, entry_id):
        raise _not_found()


async def _remove(
    session: AsyncSession, business_id: uuid.UUID, spec: Table, entry_id: uuid.UUID
) -> bool:
    async with session.begin_nested():
        removed = await session.scalar(
            text(
                f"delete from public.{spec.table} "
                "where business_id = :business_id and id = :id returning id"
            ),
            {"business_id": business_id, "id": entry_id},
        )
        if removed is None:
            return False
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BRAIN_ENTRY_DELETED,
            target_type=AuditTarget.BRAIN_ENTRY,
            target_id=entry_id,
            payload=created_payload(spec),
        )
    return True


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
    session: AsyncSession, business_id: uuid.UUID, data: EntryData
) -> Entry:
    spec = _table_of(data)
    await _begin_write(session, business_id)
    found = await _replace(session, business_id, spec, data, None)
    return found or await _insert(session, business_id, spec, data)


async def save_week(
    session: AsyncSession, business_id: uuid.UUID, week: WeeklyHoursData
) -> WeeklyHours:
    """Make the weekly days exactly `week`: a weekday that is not in it loses its row.
    Dated days are not touched."""
    rows = await _save_set(session, business_id, EntryKind.HOURS, "weekday", week.days)
    return WeeklyHours(days=cast(list[HoursEntry], rows))


async def save_policies(
    session: AsyncSession, business_id: uuid.UUID, policies: PoliciesData
) -> Policies:
    """Make the policies exactly `policies`: a topic that is not in it loses its row."""
    rows = await _save_set(
        session, business_id, EntryKind.POLICY, "topic", policies.policies
    )
    return Policies(policies=cast(list[PolicyEntry], rows))


async def _save_set(
    session: AsyncSession,
    business_id: uuid.UUID,
    kind: EntryKind,
    key: str,
    wanted: Sequence[HoursData] | Sequence[PolicyData],
) -> list[Entry]:
    """The rows whose `key` is not null become exactly `wanted` (each key once, which
    the set's model checks), returned in the order of `key`. Deletes come first, so a
    full list can still change a day for another."""
    spec = TABLES[kind]
    await _begin_write(session, business_id)
    result = await session.execute(
        text(
            f"select id, {key} from public.{spec.table} "
            f"where business_id = :business_id and {key} is not null"
        ),
        {"business_id": business_id},
    )
    ids: dict[Any, uuid.UUID] = {row[1]: row[0] for row in result.all()}
    by_key = {getattr(data, key): data for data in wanted}
    saved: list[Entry] = []
    async with session.begin_nested():
        for gone in sorted(ids.keys() - by_key.keys()):
            await _remove(session, business_id, spec, ids[gone])
        for value, data in sorted(by_key.items()):
            entry = None
            if value in ids:
                entry = await _replace(session, business_id, spec, data, ids[value])
            saved.append(entry or await _insert(session, business_id, spec, data))
    return saved
