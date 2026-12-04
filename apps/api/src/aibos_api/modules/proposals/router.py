"""proposals' HTTP edge. Only `app.py` imports this.

The routes that change the Brain (T102) live here because only this module may write it;
their addresses, bodies and answers are the Brain's, under `/brain` and its tag. Thin:
every rule, refusal and audit event is in `owner`. The four lists have the same three
routes, made from `_LISTS`; a body is the kind's plain `*Data` model, so an error's
`loc` is `["body", "name"]`."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import APIRouter

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.brain.models import (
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
from aibos_api.modules.brain.service import TABLES
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.proposals import owner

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


@router.put("/location", responses=_WRITE)
async def save_location(
    business_id: UUID, data: LocationData, session: UserSessionDep
) -> LocationEntry:
    """Create or replace the location."""
    return await owner.save_location(session, business_id, data)


@router.put("/preferences", responses=_WRITE)
async def save_preferences(
    business_id: UUID, data: PreferencesData, session: UserSessionDep
) -> PreferencesEntry:
    """Create or replace how the receptionist speaks."""
    return await owner.save_preferences(session, business_id, data)


@router.put("/weekly-hours", responses={**_WRITE, **_CONFLICT})
async def save_weekly_hours(
    business_id: UUID, data: WeeklyHoursData, session: UserSessionDep
) -> WeeklyHours:
    """Replace the whole week: a weekday that is not sent is "not known"."""
    return await owner.save_week(session, business_id, data)


@router.put("/policies", responses=_WRITE)
async def save_policies(
    business_id: UUID, data: PoliciesData, session: UserSessionDep
) -> Policies:
    """Replace all the policies: a topic that is not sent is "not known"."""
    return await owner.save_policies(session, business_id, data)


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
    spec = TABLES[made.kind]

    async def create(
        business_id: UUID,
        data: spec.data,  # type: ignore[name-defined]
        session: UserSessionDep,
    ) -> Any:
        return await owner.create_entry(session, business_id, data)

    async def replace(
        business_id: UUID,
        entry_id: UUID,
        data: spec.data,  # type: ignore[name-defined]
        session: UserSessionDep,
    ) -> Any:
        return await owner.update_entry(session, business_id, data, entry_id)

    async def delete(
        business_id: UUID, entry_id: UUID, session: UserSessionDep
    ) -> None:
        await owner.delete_entry(session, business_id, made.kind, entry_id)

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
        description="Delete one entry. The change can be undone.",
        responses=_WRITE,
    )


for _made in _LISTS:
    _add_list(_made)


@router.post(
    "/changes/{change_id}/undo",
    status_code=204,
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "undo_refused, and nothing was written; the detail's type says why: "
                "already_undone, changed_again, key_taken or list_full."
            ),
        },
    },
)
async def undo_brain_change(
    business_id: UUID, change_id: UUID, session: UserSessionDep
) -> None:
    """Take back one owner's or administrator's save: every entry it changed, or
    none."""
    await owner.undo_change(session, business_id, change_id)
