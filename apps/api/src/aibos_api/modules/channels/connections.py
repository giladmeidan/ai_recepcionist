"""The webhook's one lookup (T315, ADR-032 decision 1): from the provider and its
account id to the business and the connection, before any business is known.

It calls `private.channel_connection_for_webhook`, a definer function that returns the
two ids of an ACTIVE connection and nothing else. It runs on the worker's login
(`aibos_worker`, the only role that may execute it since T043, ADR-044 decision 5),
which the webhook door holds on an engine of its own; never as a user and never with
the service-role key. What happens after it, under the business's job principal, is the
webhook's (step 3)."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.identity.businesses import Role, require_role

__all__ = [
    "SIMULATED_PROVIDER",
    "ConnectionRef",
    "SimulatedConnection",
    "connection_for_webhook",
    "connection_is_simulated",
    "ensure_simulated_connection",
]

# The provider name of a Cloud API connection; the simulator posts the same body to the
# same route, so its connection has this provider too (ADR-021 decision 12). The
# webhook's `PROVIDER` is this value.
SIMULATED_PROVIDER = "whatsapp_cloud"


@dataclass(frozen=True)
class ConnectionRef:
    business_id: uuid.UUID
    connection_id: uuid.UUID


async def connection_for_webhook(
    session: AsyncSession, provider: str, account_id: str
) -> ConnectionRef | None:
    row = (
        await session.execute(
            text(
                "select business_id, connection_id "
                "from private.channel_connection_for_webhook(:provider, :account)"
            ),
            {"provider": provider, "account": account_id},
        )
    ).first()
    return None if row is None else ConnectionRef(row.business_id, row.connection_id)


async def connection_is_simulated(
    session: AsyncSession, business_id: uuid.UUID, connection_id: uuid.UUID
) -> bool | None:
    """Whether the connection is the simulator's (T318 step 2: the generated column
    `simulated`, true for an account id that starts `sim.`, which nobody can set), or
    None when the business has no such connection. The worker chooses its adapter by
    this one answer: a simulated connection never reaches Meta, a real one never reaches
    the simulator's window."""
    row = (
        await session.execute(
            text(
                "select simulated from public.channel_connections "
                "where business_id = :b and id = :id"
            ),
            {"b": business_id, "id": connection_id},
        )
    ).first()
    return None if row is None else bool(row.simulated)


@dataclass(frozen=True)
class SimulatedConnection:
    connection_id: uuid.UUID
    account_id: str  # the number id the webhook carries as `phone_number_id`
    created: bool


async def ensure_simulated_connection(
    session: AsyncSession, business_id: uuid.UUID
) -> SimulatedConnection:
    """The business's WhatsApp connection for the simulator: its active SIMULATED one,
    else a new one with the account id `sim.<business id>` (an id nobody else can hold).
    Runs on the OWNER's own session, never as a job or the service role: RLS shows the
    caller only their own business, and only an owner or an administrator may connect
    (ADR-019). A business's real number (T318) is never returned and never touched: the
    simulator must not post as it, so it sees only the connections the database marks
    `simulated`, and a business with a real number gets its own simulated one."""
    await require_role(
        session, business_id, frozenset({Role.OWNER, Role.ADMINISTRATOR})
    )
    found = (
        await session.execute(
            text(
                "select id, provider_account_id from public.channel_connections "
                "where business_id = :b and channel = 'whatsapp' and status = 'active' "
                "and simulated order by created_at, id limit 1"
            ),
            {"b": business_id},
        )
    ).first()
    if found is not None:
        return SimulatedConnection(found.id, found.provider_account_id, False)
    made = (
        await session.execute(
            text(
                "insert into public.channel_connections "
                "(business_id, channel, provider, provider_account_id) "
                "values (:b, 'whatsapp', :provider, :account) returning id"
            ),
            {
                "b": business_id,
                "provider": SIMULATED_PROVIDER,
                "account": f"sim.{business_id}",
            },
        )
    ).one()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CHANNEL_CONNECTED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"channel": "whatsapp", "simulated": True},
    )
    return SimulatedConnection(made.id, f"sim.{business_id}", True)
