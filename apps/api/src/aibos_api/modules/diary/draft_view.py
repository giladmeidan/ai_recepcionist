"""The draft as it stands now (T351): the stored items over the Brain and the diary as
they are, and what is still to check. Apart from `draft.py`, which writes, so that
`staff.set_mode` can ask without the two importing each other."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.brain.models import (
    EmployeeEntry,
    EntryKind,
    PolicyEntry,
    PolicyTopic,
)
from aibos_api.modules.brain.service import read_entries
from aibos_api.modules.diary.draft_models import (
    DraftCancel,
    DraftHours,
    DraftLength,
    DraftPerson,
    DraftReading,
    DraftServices,
    DraftState,
    DraftTreatment,
    DraftView,
    ItemKind,
    ItemSource,
    OpenItem,
    Stored,
    StoredCancel,
    StoredItems,
    StoredPerson,
    text_basis,
)
from aibos_api.modules.diary.store import read_services


@dataclass(frozen=True)
class Draft:
    """A business's row of `diary_drafts`."""

    state: DraftState
    template: str | None = None
    reading: DraftReading = DraftReading.NOTHING
    items: StoredItems = field(default_factory=StoredItems)


async def read_draft(session: AsyncSession, business_id: uuid.UUID) -> Draft | None:
    row = (
        await session.execute(
            text(
                "select state, template, reading, items from public.diary_drafts "
                "where business_id = :b"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    if row is None:
        return None
    return Draft(
        DraftState(row.state),
        row.template,
        DraftReading(row.reading),
        StoredItems.model_validate(row.items),
    )


async def read_employees(
    session: AsyncSession, business_id: uuid.UUID
) -> list[EmployeeEntry]:
    rows = await read_entries(session, business_id, EntryKind.EMPLOYEE)
    return [row for row in rows if isinstance(row, EmployeeEntry)]


def _name(value: str) -> str:
    return " ".join(value.split()).casefold()


async def read_cancellation(
    session: AsyncSession, business_id: uuid.UUID
) -> str | None:
    """The Brain's cancellation policy, if it has one (one statement per topic)."""
    for policy in await read_entries(session, business_id, EntryKind.POLICY):
        if isinstance(policy, PolicyEntry) and policy.topic is PolicyTopic.CANCELLATION:
            return policy.statement
    return None


async def in_the_diary(
    session: AsyncSession, business_id: uuid.UUID, employees: list[EmployeeEntry]
) -> set[uuid.UUID]:
    """The employees the diary has: by the link, or by the name of a person who is
    linked to nobody."""
    rows = await session.execute(
        text("select name, employee_id from public.diary_staff where business_id = :b"),
        {"b": business_id},
    )
    ids = {employee.id for employee in employees}
    linked: set[uuid.UUID] = set()
    unlinked: set[str] = set()
    for name, employee_id in rows:
        if employee_id in ids:
            linked.add(employee_id)
        else:
            unlinked.add(_name(name))
    return linked | {e.id for e in employees if _name(e.name) in unlinked}


def as_now[Item: Stored](item: Item | None, basis: str) -> Item | None:
    """The item over the texts as they are now (`basis`, `text_basis` of them). When
    they changed, a read item is no more, and the owner's answer is to check again;
    a cancel limit is no more either way, so nothing asks about the old number."""
    if item is None or item.basis in (None, basis):
        return item
    if item.source is ItemSource.OWNER and not isinstance(item, StoredCancel):
        return item.model_copy(update={"words": None, "to_check": True, "basis": None})
    return None


async def build_view(
    session: AsyncSession, business_id: uuid.UUID, draft: Draft
) -> DraftView:
    """An item whose employee, treatment or policy left the Brain is not there, so it
    blocks nothing; neither is a length for a treatment that has one by now."""
    employees = await read_employees(session, business_id)
    services = await read_services(session, business_id)
    statement = await read_cancellation(session, business_id)
    there = await in_the_diary(session, business_id, employees)
    stored = {person.employee_id: person for person in draft.items.people}
    open_items: list[OpenItem] = []

    def check(item_id: str, kind: ItemKind, to_check: bool) -> None:
        if to_check:
            open_items.append(OpenItem(id=item_id, kind=kind))

    people = []
    for employee in employees:
        kept = stored.get(employee.id) or StoredPerson(employee_id=employee.id)
        known = employee.id in there
        hours = chosen = None
        if not known:
            own = text_basis(employee.notes, employee.specialties)
            said = as_now(kept.hours, own)
            value = said.value if said else []
            hours = DraftHours(
                id=f"hours:{employee.id}",
                source=said.source if said else None,
                words=said.words if said else None,
                to_check=said is None
                or said.to_check
                or not value
                or any(shift.starts_at is None for shift in value),
                value=value,
            )
            if kept.included:
                check(hours.id, ItemKind.HOURS, hours.to_check)
        if not known and services:
            own = text_basis(employee.notes, employee.specialties)
            picked = as_now(kept.services, own)
            ids = [one for one in picked.value if one in services] if picked else []
            chosen = DraftServices(
                id=f"services:{employee.id}",
                source=picked.source if picked else None,
                words=picked.words if picked else None,
                to_check=picked is None or picked.to_check or not ids,
                value=ids,
            )
            if kept.included:
                check(chosen.id, ItemKind.SERVICES, chosen.to_check)
        people.append(
            DraftPerson(
                employee_id=employee.id,
                name=employee.name,
                role=employee.role,
                specialties=employee.specialties,
                notes=employee.notes,
                already_there=known,
                included=kept.included,
                hours=hours,
                services=chosen,
            )
        )
    cancel = None
    if statement is not None:
        limit = as_now(draft.items.cancel, text_basis(statement))
        cancel = DraftCancel(
            id="cancel",
            source=limit.source if limit else None,
            words=limit.words if limit else None,
            to_check=limit is None or limit.to_check or limit.value is None,
            value=limit.value if limit else None,
            statement=statement,
        )
        check(cancel.id, ItemKind.CANCEL, cancel.to_check)
    lengths = []
    by_service = {length.service_id: length for length in draft.items.lengths}
    for service_id, service in services.items():
        if service.duration_minutes is not None:
            continue
        length = by_service.get(service_id)
        item = DraftLength(
            id=f"length:{service_id}",
            service_id=service_id,
            source=length.source if length else None,
            words=length.words if length else None,
            to_check=length is None or length.to_check,
            value=length.value if length else None,
        )
        check(item.id, ItemKind.LENGTH, item.to_check)
        lengths.append(item)
    return DraftView(
        state=draft.state,
        template=draft.template,
        reading=draft.reading,
        people=people,
        treatments=[
            DraftTreatment(
                service_id=service_id,
                name=service.name,
                duration_minutes=service.duration_minutes,
            )
            for service_id, service in services.items()
        ],
        cancel=cancel,
        lengths=lengths,
        open_items=open_items if draft.state is DraftState.OPEN else [],
    )


def unchecked(items: list[OpenItem]) -> AppError:
    """409 with the open items' ids and kinds, never a text of the owner's."""
    return AppError(
        ErrorCode.DIARY_DRAFT_UNCHECKED,
        409,
        "Some items of the draft are still to check.",
        details=[
            ErrorDetail(
                loc=["body", "items", item.id], msg="To check.", type=item.kind.value
            )
            for item in items
        ],
    )


async def require_checked(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Refuse while an open draft has an item to check."""
    draft = await read_draft(session, business_id)
    if draft is None or draft.state is not DraftState.OPEN:
        return
    view = await build_view(session, business_id, draft)
    if view.open_items:
        raise unchecked(view.open_items)
