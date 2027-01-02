"""The draft of our diary that the setup offers (T351, ADR-046): the offer, the draft,
the owner's answers and the confirm. Owner and administrator only, as Row-Level Security
says. Nothing here writes the diary until the confirm, which writes it through the
diary's own services in the request's one transaction. Every write takes the diary's
write lock, so two requests are one after the other.

Making a draft has two phases, as the preferences suggestion does: `reading` asks the
model with no transaction held (`draft_read`), then `make` stores what code keeps of the
answer, in the request's short transaction.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from weakref import WeakValueDictionary

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    AuditValue,
    record,
)
from aibos_api.modules.brain.models import STORED, EmployeeEntry, ServiceEntry
from aibos_api.modules.diary.draft_models import (
    DraftConfirmed,
    DraftPersonRef,
    DraftReading,
    DraftRequest,
    DraftState,
    DraftStatus,
    DraftView,
    ItemAnswer,
    ItemKind,
    ItemSource,
    PendingLength,
    StoredCancel,
    StoredHours,
    StoredItems,
    StoredLength,
    StoredPerson,
    StoredServices,
    text_basis,
)
from aibos_api.modules.diary.draft_read import (
    NotesOut,
    Numbered,
    ask,
    checked,
    notes_request,
)
from aibos_api.modules.diary.draft_view import (
    Draft,
    as_now,
    build_view,
    in_the_diary,
    read_cancellation,
    read_draft,
    read_employees,
    unchecked,
)
from aibos_api.modules.diary.models import Mode, Rules, StaffRequest
from aibos_api.modules.diary.staff import allowed_here, save_rules, save_staff
from aibos_api.modules.diary.store import (
    MANAGERS,
    invalid,
    not_found,
    read_services,
    read_settings,
    refused,
    take_write_lock,
)
from aibos_api.modules.diary.templates import BookingTemplate, load_templates
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.identity.service import UserScope
from aibos_api.modules.llm import SinkBinder, SpendCap

_FIELD = {
    ItemKind.HOURS: "hours",
    ItemKind.SERVICES: "service_ids",
    ItemKind.CANCEL: "minutes",
    ItemKind.LENGTH: "minutes",
}
_OFFER_FROM = 2  # people: with one, Google's one booking an hour is enough
_KEPT = (DraftState.OPEN, DraftState.CONFIRMED)  # a draft that is there as it is


def _require_allowed(settings: Settings) -> None:
    if not allowed_here(settings):
        raise refused(
            ErrorCode.DIARY_MODE_REFUSED, "Our diary cannot be switched on here yet."
        )


async def _audit(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    payload: dict[str, AuditValue] | None = None,
) -> None:
    await record(
        session,
        business_id=business_id,
        action=action,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload=payload or {},
    )


async def _save(session: AsyncSession, business_id: uuid.UUID, draft: Draft) -> None:
    await session.execute(
        text(
            "insert into public.diary_drafts "
            "(business_id, state, template, reading, items) values "
            "(:b, :state, :template, :reading, cast(:items as jsonb)) "
            "on conflict (business_id) do update set state = excluded.state, "
            "template = excluded.template, reading = excluded.reading, "
            "items = excluded.items, updated_at = now()"
        ),
        {
            "b": business_id,
            "state": draft.state.value,
            "template": draft.template,
            "reading": draft.reading.value,
            "items": draft.items.model_dump_json(),
        },
    )


async def status(
    session: AsyncSession, business_id: uuid.UUID, *, settings: Settings
) -> DraftStatus:
    """The offer is made by this rule alone: two or more people, a business on Google,
    our diary allowed here, and never a draft or a "no" before."""
    await require_role(session, business_id, MANAGERS)
    allowed = allowed_here(settings)
    draft = await read_draft(session, business_id)
    offer = (
        allowed
        and draft is None
        and (await read_settings(session, business_id)).mode is Mode.GOOGLE
        and len(await read_employees(session, business_id)) >= _OFFER_FROM
    )
    shown = draft is not None and draft.state in _KEPT
    return DraftStatus(
        offer=offer,
        allowed=allowed,
        state=draft.state if draft else None,
        draft=await build_view(session, business_id, draft)
        if draft and shown
        else None,
    )


def _template(template_id: str | None) -> BookingTemplate | None:
    if template_id is None:
        return None
    return next((t for t in load_templates().templates if t.id == template_id), None)


def _suggested(
    request: DraftRequest, services: dict[uuid.UUID, ServiceEntry]
) -> list[StoredLength]:
    """The template's lengths for treatments that have none. Only a template of the
    file and minutes it lists: the label says "the template's"."""
    template = _template(request.template)
    if request.template is not None and template is None:
        raise invalid("template", "unknown", "no such template")
    listed = {t.minutes for t in template.treatments} if template else set()
    seen: set[uuid.UUID] = set()
    for one in request.lengths:
        if template is None or one.service_id not in services or one.service_id in seen:
            raise invalid("lengths", "unknown", "not a treatment and a template")
        if one.minutes not in listed:
            raise invalid("lengths", "not_in_template", "the template lists no such")
        seen.add(one.service_id)
    return [
        StoredLength(
            service_id=one.service_id,
            source=ItemSource.TEMPLATE,
            value=one.minutes,
            to_check=False,
        )
        for one in request.lengths
        if services[one.service_id].duration_minutes is None
    ]


# --- the reading, before the transaction ---------------------------------------------

# One press of a business at a time in this process: a second one waits, then finds the
# draft and asks nothing.
_PRESSES: WeakValueDictionary[uuid.UUID, asyncio.Lock] = WeakValueDictionary()


@dataclass(frozen=True)
class Read:
    """What the first phase found: how the reading went and, if the model answered, its
    answer with what its numbers stand for. Nothing of it is checked yet."""

    request: DraftRequest
    reading: DraftReading = DraftReading.NOTHING
    numbered: Numbered = field(default_factory=Numbered)
    notes: NotesOut | None = None


async def _people(
    session: AsyncSession, business_id: uuid.UUID
) -> dict[uuid.UUID, EmployeeEntry]:
    """The employees a draft has items for: those the diary does not have."""
    employees = await read_employees(session, business_id)
    there = await in_the_diary(session, business_id, employees)
    return {one.id: one for one in employees if one.id not in there}


async def _read(
    scope: UserScope,
    llm: SinkBinder | None,
    business_id: uuid.UUID,
    request: DraftRequest,
    settings: Settings,
) -> Read:
    async with scope() as session:
        draft = await read_draft(session, business_id)
        if draft and draft.state in _KEPT:
            return Read(request)
        services = await read_services(session, business_id)
        _suggested(request, services)  # a request to refuse is refused before a call
        people = [
            one
            for one in (await _people(session, business_id)).values()
            if one.notes or one.specialties
        ]
        policy = await read_cancellation(session, business_id)
    if not people and policy is None:
        return Read(request)
    reading_, notes = await ask(
        scope,
        llm,
        notes_request(
            people,
            {service_id: one.name for service_id, one in services.items()},
            policy,
            business_id=business_id,
        ),
        business_id,
        cap=SpendCap.of(
            settings.diary_draft_daily_cap_usd, settings.llm_spend_window_seconds
        ),
    )
    numbered = Numbered(tuple(one.id for one in people), tuple(services))
    return Read(request, reading_, numbered, notes)


@asynccontextmanager
async def reading(
    scope: UserScope,
    llm: SinkBinder | None,
    business_id: uuid.UUID,
    request: DraftRequest,
    *,
    settings: Settings,
) -> AsyncIterator[Read]:
    """The first phase of a press, with no transaction held while the model works. The
    business's turn is kept until the caller leaves the block, so the draft it stores is
    there for the next press. An open or confirmed draft asks no model."""
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
    _require_allowed(settings)
    async with _PRESSES.setdefault(business_id, asyncio.Lock()):
        yield await _read(scope, llm, business_id, request, settings)


# --- the draft ------------------------------------------------------------------------


async def make(
    session: AsyncSession,
    business_id: uuid.UUID,
    read: Read,
    *,
    settings: Settings,
) -> tuple[DraftView, bool]:
    """A new draft, and True; or the open or confirmed one as it is, and False. The
    model's answer is checked here, against the Brain as it is now."""
    await require_role(session, business_id, MANAGERS)
    _require_allowed(settings)
    await take_write_lock(session, business_id)
    draft = await read_draft(session, business_id)
    if draft and draft.state in _KEPT:
        return await build_view(session, business_id, draft), False
    request = read.request
    services = await read_services(session, business_id)
    # A treatment gone while the model worked takes only its own length with it.
    lengths = [one for one in request.lengths if one.service_id in services]
    request = request.model_copy(update={"lengths": lengths})
    items = StoredItems()
    if read.notes is not None:
        items = checked(
            read.notes,
            read.numbered,
            await _people(session, business_id),
            {service_id: one.name for service_id, one in services.items()},
            await read_cancellation(session, business_id),
        )
    draft = Draft(
        DraftState.OPEN,
        request.template,
        read.reading,
        items.model_copy(update={"lengths": _suggested(request, services)}),
    )
    await _save(session, business_id, draft)
    said: dict[str, AuditValue] = {"reading": draft.reading.value}
    if draft.template is not None:
        said = {"template": draft.template, **said}
    await _audit(session, business_id, AuditAction.DIARY_DRAFT_MADE, said)
    return await build_view(session, business_id, draft), True


async def _open_draft(
    session: AsyncSession, business_id: uuid.UUID
) -> tuple[Draft, DraftView]:
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    draft = await read_draft(session, business_id)
    if draft is None or draft.state is not DraftState.OPEN:
        raise not_found()
    return draft, await build_view(session, business_id, draft)


def _with(
    items: StoredItems, view: DraftView, **changed: StoredPerson | StoredLength
) -> StoredItems:
    """`items` with one person or length replaced, and without what the Brain no
    longer has: a person, a treatment, or an item whose text changed."""
    people = {person.employee_id: person for person in items.people}
    lengths = {length.service_id: length for length in items.lengths}
    for one in changed.values():
        if isinstance(one, StoredPerson):
            people[one.employee_id] = one
        else:
            lengths[one.service_id] = one
    texts = {p.employee_id: text_basis(p.notes, p.specialties) for p in view.people}
    treatments = {treatment.service_id for treatment in view.treatments}
    statement = view.cancel.statement if view.cancel else None
    return StoredItems(
        people=[
            p.model_copy(
                update={
                    "hours": as_now(p.hours, texts[key]),
                    "services": as_now(p.services, texts[key]),
                }
            )
            for key, p in people.items()
            if key in texts
        ],
        cancel=as_now(items.cancel, text_basis(statement)),
        lengths=[one for key, one in lengths.items() if key in treatments],
    )


def _person(items: StoredItems, employee_id: uuid.UUID) -> StoredPerson:
    return next(
        (p for p in items.people if p.employee_id == employee_id),
        StoredPerson(employee_id=employee_id),
    )


async def answer(
    session: AsyncSession, business_id: uuid.UUID, item_id: str, data: ItemAnswer
) -> DraftView:
    """ "Right" and "fix": the owner's whole value for one item, which keeps the words
    it was read from."""
    draft, view = await _open_draft(session, business_id)
    # Each item's kind, subject, words, and the texts it is answered against.
    targets: dict[str, tuple[ItemKind, uuid.UUID | None, str | None, str | None]] = {}
    for person in view.people:
        own = text_basis(person.notes, person.specialties)
        for kind, item in (
            (ItemKind.HOURS, person.hours),
            (ItemKind.SERVICES, person.services),
        ):
            if item:
                targets[item.id] = (kind, person.employee_id, item.words, own)
    if view.cancel:
        statement = text_basis(view.cancel.statement)
        targets[view.cancel.id] = (ItemKind.CANCEL, None, view.cancel.words, statement)
    for length in view.lengths:
        targets[length.id] = (
            ItemKind.LENGTH,
            length.service_id,
            length.words,
            None,
        )
    if item_id not in targets:
        raise not_found()
    kind, subject, words, basis = targets[item_id]
    field = _FIELD[kind]
    if data.model_fields_set != {field}:
        raise invalid(field, "wrong_field", f"this item takes {field}")
    mine = {
        "source": ItemSource.OWNER,
        "words": words,
        "to_check": False,
        "basis": basis,
    }
    items = draft.items
    if kind is ItemKind.HOURS:
        assert subject is not None and data.hours is not None
        shifts = sorted(data.hours, key=lambda s: (s.weekday, s.starts_at))
        hours = StoredHours.model_validate(
            {**mine, "value": [shift.model_dump() for shift in shifts]}
        )
        kept = _person(items, subject).model_copy(update={"hours": hours})
        items = _with(items, view, one=kept)
    elif kind is ItemKind.SERVICES:
        assert subject is not None and data.service_ids is not None
        known = {treatment.service_id for treatment in view.treatments}
        if any(one not in known for one in data.service_ids):
            raise invalid("service_ids", "unknown", "a treatment is not in the Brain")
        services = StoredServices.model_validate({**mine, "value": data.service_ids})
        kept = _person(items, subject).model_copy(update={"services": services})
        items = _with(items, view, one=kept)
    elif kind is ItemKind.CANCEL:
        if data.minutes is None:
            raise invalid("minutes", "incomplete", "say until when")
        items = _with(items, view).model_copy(
            update={
                "cancel": StoredCancel.model_validate({**mine, "value": data.minutes})
            }
        )
    else:
        assert subject is not None
        if data.minutes is not None and not 1 <= data.minutes <= 1440:
            raise invalid("minutes", "range", "must be 1 to 1440")
        chosen = StoredLength.model_validate(
            {**mine, "service_id": subject, "value": data.minutes}
        )
        items = _with(items, view, one=chosen)
    draft = Draft(draft.state, draft.template, draft.reading, items)
    await _save(session, business_id, draft)
    await _audit(
        session, business_id, AuditAction.DIARY_DRAFT_ANSWERED, {"kind": kind.value}
    )
    return await build_view(session, business_id, draft)


async def set_person(
    session: AsyncSession,
    business_id: uuid.UUID,
    employee_id: uuid.UUID,
    included: bool,
) -> DraftView:
    draft, view = await _open_draft(session, business_id)
    if not any(
        p.employee_id == employee_id and not p.already_there for p in view.people
    ):
        raise not_found()
    person = _person(draft.items, employee_id)
    person = person.model_copy(update={"included": included})
    draft = Draft(
        draft.state,
        draft.template,
        draft.reading,
        _with(draft.items, view, one=person),
    )
    await _save(session, business_id, draft)
    await _audit(
        session,
        business_id,
        AuditAction.DIARY_DRAFT_PERSON_SET,
        {"included": included},
    )
    return await build_view(session, business_id, draft)


async def decline(session: AsyncSession, business_id: uuid.UUID) -> None:
    """ "Stay with Google": remembered, and the offer never returns by itself. An open
    draft is left as it is: an old page must not wipe it (discard does that)."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    draft = await read_draft(session, business_id)
    if draft and draft.state in (DraftState.DECLINED, *_KEPT):
        return
    await _save(session, business_id, Draft(DraftState.DECLINED))
    await _audit(session, business_id, AuditAction.DIARY_DRAFT_DECLINED)


async def discard(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Throw the open draft away, with every word in it. Nothing waits for it after."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    draft = await read_draft(session, business_id)
    if draft is None:
        raise not_found()
    if draft.state is not DraftState.OPEN:
        return
    await _save(session, business_id, Draft(DraftState.DISCARDED))
    await _audit(session, business_id, AuditAction.DIARY_DRAFT_DISCARDED)


def merge_rules(
    current: Rules,
    templates: Sequence[BookingTemplate],
    template_id: str | None,
    *,
    cancel: int | None,
) -> Rules:
    """The rules a confirm writes: the template's when the business has chosen none,
    then the checked cancel limit; never over a rule the owner set. "Set" is the web's
    `planOf` (T350): it differs from the template chosen before, or from the default
    when none was."""
    by_id = {template.id: template for template in templates}
    chosen_before = by_id.get(current.template or "")
    before = chosen_before.rules if chosen_before else Rules()
    changed: dict[str, object] = {}
    offered = by_id.get(template_id or "")
    if offered and current.template is None:
        for key in Rules.model_fields:
            if key != "template" and getattr(current, key) == getattr(before, key):
                changed[key] = getattr(offered.rules, key)
        changed["template"] = offered.id
    if cancel is not None and current.cancel_until_minutes == (
        before.cancel_until_minutes
    ):
        changed["cancel_until_minutes"] = cancel
    return current.model_copy(update=changed)


def _unquoted(items: StoredItems) -> StoredItems:
    """The same items with none of the owner's words, and no fingerprint of them."""
    document = items.model_dump()
    found = [document["cancel"], *document["lengths"]]
    for person in document["people"]:
        found += [person["hours"], person["services"]]
    for item in found:
        if item:
            item["words"] = item["basis"] = None
    return StoredItems.model_validate(document)


async def confirm(
    session: AsyncSession,
    business_id: uuid.UUID,
    now: datetime,
    *,
    settings: Settings,
) -> DraftConfirmed:
    """Write the team, their treatments and hours and the rules. The mode does not
    change. A person the diary has by now is left as they are. Again: nothing is added,
    and the lengths not yet in the Brain are listed once more."""
    await require_role(session, business_id, MANAGERS)
    _require_allowed(settings)
    await take_write_lock(session, business_id)
    draft = await read_draft(session, business_id)
    if draft is None or draft.state not in _KEPT:
        raise not_found()
    view = await build_view(session, business_id, draft)
    lengths = [
        PendingLength(service_id=one.service_id, minutes=one.value)
        for one in view.lengths
        if one.value is not None
    ]
    if draft.state is DraftState.CONFIRMED:
        return DraftConfirmed(
            added=[], already_there=[], rules_changed=[], lengths=lengths
        )
    if view.open_items:
        raise unchecked(view.open_items)
    added: list[DraftPersonRef] = []
    already: list[DraftPersonRef] = []
    for person in view.people:
        ref = DraftPersonRef(employee_id=person.employee_id, name=person.name)
        if person.already_there:
            already.append(ref)
            continue
        if not person.included:
            continue
        assert person.hours is not None
        whole = StaffRequest.model_validate(
            {
                "name": person.name,
                "employee_id": person.employee_id,
                "service_ids": person.services.value if person.services else [],
                "hours": [
                    {
                        "weekday": shift.weekday,
                        "starts_at": shift.starts_at,
                        "ends_at": shift.ends_at,
                    }
                    for shift in person.hours.value
                ],
            },
            context=STORED,  # the name is the Brain's, cleaned when it was written
        )
        await save_staff(
            session,
            business_id,
            None,
            whole,
            now,
            limit=settings.diary_staff_limit,
        )
        added.append(ref)
    stored = await read_settings(session, business_id)
    current = Rules.model_validate(
        stored.model_dump(include=set(Rules.model_fields)), context=STORED
    )
    merged = merge_rules(
        current,
        load_templates().templates,
        draft.template,
        cancel=view.cancel.value if view.cancel else None,
    )
    changed = sorted(
        key
        for key in Rules.model_fields
        if getattr(merged, key) != getattr(current, key)
    )
    if changed:
        await save_rules(session, business_id, merged)
    await _save(
        session,
        business_id,
        Draft(
            DraftState.CONFIRMED,
            draft.template,
            draft.reading,
            _unquoted(draft.items),
        ),
    )
    await _audit(
        session,
        business_id,
        AuditAction.DIARY_DRAFT_CONFIRMED,
        {"added": len(added), "already_there": len(already), "rules": len(changed)},
    )
    return DraftConfirmed(
        added=added, already_there=already, rules_changed=changed, lengths=lengths
    )
