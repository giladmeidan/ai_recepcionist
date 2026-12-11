"""What readers and writers of the Brain share: the tables, the refusals, the write lock
and `read_brain`.

NOTHING HERE WRITES. The functions that change a Brain table are in `brain.writes`,
which only the `proposals` module may import (T201, ADR-024; the contracts
`brain-writes` and `owner-path` in the root `pyproject.toml`), so every change of the
Brain leaves a `proposals` row. Never import `writes` here: every reader would then
reach it.

Every function takes the caller's session (`UserSessionDep`) and never opens or commits
one, so Row-Level Security applies and the caller's transaction is the unit of work
(ADR-017, ADR-019). Owner and administrator write (`WRITERS`); any member reads. A
caller who is not a member, or names a business that does not exist, gets `not_found`; a
member whose role may not write gets `forbidden` (`require_role`).

WRITES OF ONE BUSINESS TAKE TURNS. Whoever changes the Brain or decides something from
what it holds takes the business's advisory lock first (`take_write_lock`: the pattern
of the publish lock, with its own key) and holds it until the transaction ends. What is
read after it is therefore still true at the write. Reading and publishing do not take
it. A wait longer than the statement timeout is the typed 503.

A refusal here is an `AppError`, so a route needs no `try`: `DuplicateEntry` and
`EntryLimitReached` are 409s.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.brain.models import (
    STORED,
    Brain,
    ConfigurationData,
    ConfigurationEntry,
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
    PolicyData,
    PolicyEntry,
    PreferencesData,
    PreferencesEntry,
    ServiceData,
    ServiceEntry,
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
    """What differs between the eight tables; everything else is shared code. `table`,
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
        Table(
            EntryKind.CONFIGURATION,
            "receptionist_configuration",
            ConfigurationData,
            ConfigurationEntry,
            "business_id",
            {
                "take_message": "boolean",
                "handoff": "boolean",
                "capture_lead": "boolean",
                "book": "boolean",
                "upselling": "boolean",
                "handoff_rules": "jsonb",
            },
            {"receptionist_configuration_pkey": "business"},
            keyed_by_id=False,
        ),
    )
}


async def take_write_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Wait for the business's write lock, then hold it until the transaction ends."""
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext('brain.write'), hashtext(:b))"),
        {"b": str(business_id)},
    )


def entry_of(spec: Table, row: Any) -> Entry:
    # A stored row is read as it is: the text rules apply to what is written, so a row
    # that was legal before them (or came from raw SQL) never breaks reading the Brain.
    return cast(Entry, spec.entry.model_validate(dict(row), context=STORED))


def data_of(spec: Table, entry: Entry) -> EntryData:
    """An entry as the data to write back, untouched: the text rules do not apply to
    what is already stored (`entry_of`)."""
    fields = entry.model_dump(include=set(spec.columns))
    return cast(EntryData, spec.data.model_validate(fields, context=STORED))


async def read_entries(
    session: AsyncSession, business_id: uuid.UUID, kind: EntryKind
) -> list[Entry]:
    """The rows of one kind, in the order of `Brain`. IT CHECKS NO ROLE: only Row-Level
    Security limits it, so the caller has checked the membership (or is a job, which has
    no user and reads what its own policy lets it)."""
    spec = TABLES[kind]
    result = await session.execute(
        text(
            f"select {spec.returning} from public.{spec.table} "
            f"where business_id = :business_id order by {spec.order}"
        ),
        {"business_id": business_id},
    )
    return [entry_of(spec, row) for row in result.mappings().all()]


async def read_brain(session: AsyncSession, business_id: uuid.UUID) -> Brain:
    """The whole Brain of a business the caller belongs to, in a stable order (see
    `Brain`). Each table is read by its own statement, so a write that commits between
    two of them can show in one table and not another."""
    await require_role(session, business_id, READERS)
    rows = {kind: await read_entries(session, business_id, kind) for kind in TABLES}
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
            "configuration": singles[EntryKind.CONFIGURATION],
        }
    )
