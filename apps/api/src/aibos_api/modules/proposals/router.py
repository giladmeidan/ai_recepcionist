"""proposals' HTTP edge. Only `app.py` imports this. Thin: every rule, refusal and audit
event is in `owner` and `review`.

`brain_router`: the routes that change the Brain (T102) live here because only this
module may write it; their addresses, bodies and answers are the Brain's, under `/brain`
and its tag. The four lists have the same three routes, made from `_LISTS`.

`router`: what was suggested, read and decided (T201). No route makes a suggestion. To
approve an edited one there is a route for each kind, so that its body is the kind's
plain `*Data` model, as in the forms, and an error's `loc` is `["body", "name"]`."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import (
    BUSINESS_RESPONSES,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
)
from aibos_api.modules.brain.models import (
    OWNER_ONLY,
    ConfigurationData,
    ConfigurationEntry,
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
from aibos_api.modules.identity.limits import brain_write_limit
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.proposals import owner, review
from aibos_api.modules.proposals.review import Shown
from aibos_api.modules.proposals.schemas import (
    BulkAnswer,
    BulkApproval,
    LinkTo,
    ProposalsView,
    WaitingCount,
)

# T051: every route here changes the Brain, so every one counts against the account's
# Brain-write limit (`identity/limits.py`), after sign-in and before the transaction.
_LIMITED = [Depends(brain_write_limit)]

brain_router = APIRouter(
    prefix="/v1/businesses/{business_id}/brain", tags=["brain"], dependencies=_LIMITED
)

_WRITE: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    **RATE_LIMIT_RESPONSES,
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "entry_limit_reached (the list is full) or duplicate_entry (the detail's "
            "loc names the field that is taken)."
        ),
    }
}


@brain_router.put("/location", responses=_WRITE)
async def save_location(
    business_id: UUID, data: LocationData, session: UserSessionDep
) -> LocationEntry:
    """Create or replace the location."""
    return await owner.save_location(session, business_id, data)


@brain_router.put("/preferences", responses=_WRITE)
async def save_preferences(
    business_id: UUID, data: PreferencesData, session: UserSessionDep
) -> PreferencesEntry:
    """Create or replace how the receptionist speaks."""
    return await owner.save_preferences(session, business_id, data)


@brain_router.put("/configuration", responses=_WRITE)
async def save_configuration(
    business_id: UUID, data: ConfigurationData, session: UserSessionDep
) -> ConfigurationEntry:
    """Create or replace what the receptionist may do and when she hands over (T301).
    Owner and administrator. One change, with an undo."""
    return await owner.save_configuration(session, business_id, data)


@brain_router.put("/weekly-hours", responses={**_WRITE, **_CONFLICT})
async def save_weekly_hours(
    business_id: UUID, data: WeeklyHoursData, session: UserSessionDep
) -> WeeklyHours:
    """Replace the whole week: a weekday that is not sent is "not known"."""
    return await owner.save_week(session, business_id, data)


@brain_router.put("/policies", responses=_WRITE)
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

    brain_router.add_api_route(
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
    brain_router.add_api_route(
        one,
        replace,
        methods=["PUT"],
        response_model=spec.entry,
        operation_id=f"update_{made.name}",
        name=f"update_{made.name}",
        description="Replace every field: one that is left out becomes null.",
        responses={**_WRITE, **_CONFLICT},
    )
    brain_router.add_api_route(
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


@brain_router.post(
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


@brain_router.post("/nones/{none_id}/undo", status_code=204, responses=_WRITE)
async def undo_brain_none(
    business_id: UUID, none_id: UUID, session: UserSessionDep
) -> None:
    """Take back what the owner said there is none of (T203): the record is deleted,
    and the setup asks it again. 404 for one that is gone or another business's."""
    await owner.undo_none(session, business_id, none_id)


# --- what was suggested ---------------------------------------------------------------

router = APIRouter(prefix="/v1/businesses/{business_id}/proposals", tags=["proposals"])

Seen = Annotated[
    datetime | Literal["none"],
    Query(
        description=(
            "What the caller was shown: the `updated_at` of `before`, exactly as it "
            "was given, or `none` when `before` was null. Always sent: an approval "
            "that does not say what it saw could replace what nobody looked at."
        )
    ),
]


AlsoClose = Annotated[
    list[UUID],
    Query(
        default_factory=list,
        max_length=review.SETTLE_MAX,
        description=(
            "The other suggestions of the set the caller was shown (T209): decided in "
            "the same transaction, each approved with no change when the entry now "
            "says all of it, else rejected. A suggestion that is not named is not "
            "touched."
        ),
    ),
]


def _seen(value: datetime | Literal["none"]) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _refusals(description: str) -> dict[int | str, dict[str, Any]]:
    return {**_WRITE, 409: {"model": ErrorEnvelope, "description": description}}


_DECIDED = (
    "proposal_decided: it was already decided; the detail's type is its status "
    "(approved, rejected or superseded)"
)
_CHANGED = "proposal_changed: the entry is not what `seen_updated_at` says any more"
_CHANGED_SET = (
    "proposal_changed: an id of the set is not about what the first one is about"
)
_BRAIN = "entry_limit_reached: the list is full, or duplicate_entry: the name is taken"


@router.get("", responses=BUSINESS_RESPONSES)
async def list_proposals(business_id: UUID, session: UserSessionDep) -> ProposalsView:
    """What waits for a decision, where the Brain's entries came from, and the last
    changes a person made."""
    return await review.read_proposals(session, business_id)


@router.get("/count", responses=BUSINESS_RESPONSES)
async def count_proposals(business_id: UUID, session: UserSessionDep) -> WaitingCount:
    """How many suggestions wait for a decision."""
    return WaitingCount(waiting=await review.count_waiting(session, business_id))


@router.post("/bulk-approve", responses=_WRITE, dependencies=_LIMITED)
async def bulk_approve_proposals(
    business_id: UUID, data: BulkApproval, session: UserSessionDep
) -> BulkAnswer:
    """Approve many as they are. One that has to be decided alone stays as it is and
    says why; the others are approved."""
    return await review.approve_many(session, business_id, data.proposal_ids)


@router.post(
    "/{proposal_id}/approve",
    status_code=204,
    dependencies=_LIMITED,
    responses=_refusals(
        f"Nothing was written. {_DECIDED}. {_CHANGED}. {_CHANGED_SET}. "
        f"proposal_incomplete: it can only be approved edited. {_BRAIN}."
    ),
)
async def approve_proposal(
    business_id: UUID,
    proposal_id: UUID,
    seen_updated_at: Seen,
    also_close: AlsoClose,
    session: UserSessionDep,
) -> None:
    """Put one suggestion in the Brain as it is, and settle the others of its set."""
    await review.approve(
        session,
        business_id,
        proposal_id,
        _seen(seen_updated_at),
        settle=also_close,
    )


@router.post(
    "/{proposal_id}/reject",
    status_code=204,
    dependencies=_LIMITED,
    responses=_refusals(f"Nothing was written. {_DECIDED}. {_CHANGED_SET}."),
)
async def reject_proposal(
    business_id: UUID,
    proposal_id: UUID,
    also_close: AlsoClose,
    session: UserSessionDep,
    seen_updated_at: Annotated[
        datetime | Literal["none"] | None,
        Query(
            description=(
                "What the caller was shown of the entry, as an approval's: when sent, "
                "`proposal_changed` if it is not that any more. Sent by "
                '"keep what is in the Brain".'
            )
        ),
    ] = None,
) -> None:
    """Close one suggestion, and with `also_close` the others of its set. The Brain is
    not touched."""
    shown = None if seen_updated_at is None else Shown(_seen(seen_updated_at))
    await review.reject(session, business_id, proposal_id, also_close, shown)


@router.post(
    "/{proposal_id}/link",
    status_code=204,
    dependencies=_LIMITED,
    responses=_refusals(
        f"Nothing was written. {_DECIDED}, also of the suggestion it is linked to. "
        f"{_CHANGED_SET}."
    ),
)
async def link_proposal(
    business_id: UUID, proposal_id: UUID, data: LinkTo, session: UserSessionDep
) -> None:
    """Say a near name is the same service or employee: the suggestion, and the rest of
    its line (`also_link`), take the key of the entry (`entry_id`) or of the other
    suggestion (`proposal_id`) and are compared as if they had that name. 404: not of
    its kind in this business. 422: not a service or an employee suggestion, or it has
    an entry of its own name. 409 `proposal_changed`: an id of `also_link` is not about
    the same thing."""
    await review.link(
        session,
        business_id,
        proposal_id,
        data.entry_id,
        data.proposal_id,
        data.also_link,
    )


def _add_edited(kind: EntryKind) -> None:
    spec = TABLES[kind]

    async def approve_edited(
        business_id: UUID,
        proposal_id: UUID,
        seen_updated_at: Seen,
        also_close: AlsoClose,
        data: spec.data,  # type: ignore[name-defined]
        session: UserSessionDep,
    ) -> None:
        seen = _seen(seen_updated_at)
        await review.approve(
            session, business_id, proposal_id, seen, data, settle=also_close
        )

    router.add_api_route(
        f"/{{proposal_id}}/approve/{kind.value}",
        approve_edited,
        methods=["POST"],
        status_code=204,
        dependencies=_LIMITED,
        operation_id=f"approve_edited_{kind.value}",
        name=f"approve_edited_{kind.value}",
        description=(
            "Put the whole entry that is sent in the Brain instead of the suggestion. "
            "404 when the suggestion is of another kind."
        ),
        responses=_refusals(
            f"Nothing was written. {_DECIDED}. {_CHANGED}. {_CHANGED_SET}. {_BRAIN}."
        ),
    )


# A kind that is never suggested has no approval to edit (`OWNER_ONLY`).
for _kind in EntryKind:
    if _kind not in OWNER_ONLY:
        _add_edited(_kind)
