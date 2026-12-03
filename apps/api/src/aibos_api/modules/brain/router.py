"""brain's HTTP edge. Only `app.py` imports this.

Thin: every rule, refusal and audit event is in the service. The four lists have the
same three routes, made from `_LISTS`; a body is the kind's plain `*Data` model, so an
error's `loc` is `["body", "name"]`.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import APIRouter

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.brain import service
from aibos_api.modules.brain.models import (
    Brain,
    EntryKind,
    LocationData,
    LocationEntry,
    Policies,
    PoliciesData,
    PreferencesData,
    PreferencesEntry,
    WeeklyHours,
    WeeklyHoursData,
)
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}/brain", tags=["brain"])

_WRITE: dict[int | str, dict[str, Any]] = {**BUSINESS_RESPONSES, **ROLE_RESPONSES}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "entry_limit_reached (the list is full) or duplicate_entry (the detail's "
            "loc names the field that is taken)."
        ),
    }
}


@router.get("", responses=BUSINESS_RESPONSES)
async def get_brain(business_id: UUID, session: UserSessionDep) -> Brain:
    """Everything the business has told us. A null is "not known"."""
    return await service.read_brain(session, business_id)


@router.put("/location", responses=_WRITE)
async def save_location(
    business_id: UUID, data: LocationData, session: UserSessionDep
) -> LocationEntry:
    """Create or replace the location."""
    return await service.save_location(session, business_id, data)


@router.put("/preferences", responses=_WRITE)
async def save_preferences(
    business_id: UUID, data: PreferencesData, session: UserSessionDep
) -> PreferencesEntry:
    """Create or replace how the receptionist speaks."""
    return await service.save_preferences(session, business_id, data)


@router.put("/weekly-hours", responses={**_WRITE, **_CONFLICT})
async def save_weekly_hours(
    business_id: UUID, data: WeeklyHoursData, session: UserSessionDep
) -> WeeklyHours:
    """Replace the whole week: a weekday that is not sent is "not known"."""
    return await service.save_week(session, business_id, data)


@router.put("/policies", responses=_WRITE)
async def save_policies(
    business_id: UUID, data: PoliciesData, session: UserSessionDep
) -> Policies:
    """Replace all the policies: a topic that is not sent is "not known"."""
    return await service.save_policies(session, business_id, data)


@dataclass(frozen=True)
class _List:
    """`name` is one entry's name in the operation ids (`create_service`)."""

    path: str
    name: str
    kind: EntryKind


_LISTS = (
    _List("/services", "service", EntryKind.SERVICE),
    _List("/employees", "employee", EntryKind.EMPLOYEE),
    _List("/faqs", "faq", EntryKind.FAQ),
    _List("/hours", "hours", EntryKind.HOURS),
)


def _add_list(made: _List) -> None:
    spec = service.TABLES[made.kind]

    async def create(
        business_id: UUID,
        data: spec.data,  # type: ignore[name-defined]
        session: UserSessionDep,
    ) -> Any:
        return await service.create_entry(session, business_id, data)

    async def replace(
        business_id: UUID,
        entry_id: UUID,
        data: spec.data,  # type: ignore[name-defined]
        session: UserSessionDep,
    ) -> Any:
        return await service.update_entry(session, business_id, data, entry_id)

    async def delete(
        business_id: UUID, entry_id: UUID, session: UserSessionDep
    ) -> None:
        await service.delete_entry(session, business_id, made.kind, entry_id)

    router.add_api_route(
        made.path,
        create,
        methods=["POST"],
        status_code=201,
        response_model=spec.entry,
        operation_id=f"create_{made.name}",
        name=f"create_{made.name}",
        description="Add one entry.",
        responses={**_WRITE, **_CONFLICT},
    )
    one = made.path + "/{entry_id}"
    router.add_api_route(
        one,
        replace,
        methods=["PUT"],
        response_model=spec.entry,
        operation_id=f"update_{made.name}",
        name=f"update_{made.name}",
        description="Replace every field: one that is left out becomes null.",
        responses={**_WRITE, **_CONFLICT},
    )
    router.add_api_route(
        one,
        delete,
        methods=["DELETE"],
        status_code=204,
        operation_id=f"delete_{made.name}",
        name=f"delete_{made.name}",
        description="Delete one entry for good.",
        responses=_WRITE,
    )


for _made in _LISTS:
    _add_list(_made)
