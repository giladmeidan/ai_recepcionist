"""snapshots' HTTP edge. Only `app.py` imports this."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import (
    BUSINESS_RESPONSES,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
)
from aibos_api.modules.identity.limits import publish_limit
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.snapshots import service
from aibos_api.modules.snapshots.gates import (
    DiaryReader,
    SimulationReader,
    WhatsappReader,
)
from aibos_api.modules.snapshots.service import (
    LiveSnapshot,
    PublishRequest,
    PublishResult,
    PublishView,
    RollbackRequest,
    RollbackResult,
    SnapshotVersions,
)

router = APIRouter(prefix="/v1/businesses/{business_id}/snapshots", tags=["snapshots"])


def _simulation(request: Request) -> SimulationReader:
    """What the runs say, wired by `app.py` (T306 D7): `snapshots` never imports the
    module that implements it."""
    reader: SimulationReader = request.app.state.simulation_reader
    return reader


def _whatsapp(request: Request) -> WhatsappReader:
    """The state of the business's own number, wired by `app.py` (T318)."""
    reader: WhatsappReader = request.app.state.whatsapp_reader
    return reader


def _diary(request: Request) -> DiaryReader:
    """Whether the business books in our own diary, wired by `app.py` (T354)."""
    reader: DiaryReader = request.app.state.diaries
    return reader


@router.get("", responses=BUSINESS_RESPONSES)
async def list_snapshot_versions(
    business_id: UUID, session: UserSessionDep
) -> SnapshotVersions:
    """The versions, newest first, with the live one marked and when each was
    published: no document, hash or user. At most 50 newest, plus the live one if it is
    older; `truncated` says that some were left out."""
    return await service.list_versions(session, business_id)


@router.get("/live", responses=BUSINESS_RESPONSES)
async def get_live_snapshot(business_id: UUID, session: UserSessionDep) -> LiveSnapshot:
    """The version the receptionist answers from, or null before the first publish."""
    return await service.get_live_summary(session, business_id)


@router.get("/publish", responses=BUSINESS_RESPONSES)
async def get_publish_view(
    business_id: UUID, request: Request, session: UserSessionDep
) -> PublishView:
    """What the owner sees before publishing: the draft's hash, each release gate as the
    server computes it, what changes from the live version (null before the first
    publish) and the history. Any member. The draft is the compiled Brain and is not
    stored; publish takes this hash."""
    return await service.publish_view(
        session,
        business_id,
        _simulation(request),
        _whatsapp(request),
        _diary(request),
    )


@router.post(
    "",
    dependencies=[Depends(publish_limit)],
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        **RATE_LIMIT_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "publish_refused: one detail per reason, its type the code: a gate "
                "that is not passed, or draft_changed (the hash is not the draft's)."
            ),
        },
    },
)
async def publish_snapshot(
    business_id: UUID, body: PublishRequest, request: Request, session: UserSessionDep
) -> PublishResult:
    """Publish the draft the owner approved (`approved_hash`). `created` is false when
    nothing changed since the live version. Owner only."""
    return await service.publish(
        session,
        business_id,
        body.approved_hash,
        _simulation(request),
        _whatsapp(request),
        _diary(request),
    )


@router.post(
    "/rollback",
    dependencies=[Depends(publish_limit)],
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES, **RATE_LIMIT_RESPONSES},
)
async def rollback_snapshot(
    business_id: UUID, body: RollbackRequest, session: UserSessionDep
) -> RollbackResult:
    """Make an earlier version live. Never gated. `changed` is false when that version
    was already live; `not_found` for a version the business does not have. Owner
    only."""
    return await service.rollback(session, business_id, body.version)
