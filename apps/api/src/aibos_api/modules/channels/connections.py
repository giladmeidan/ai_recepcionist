"""The webhook's one lookup (T315, ADR-032 decision 1): from the provider and its
account id to the business and the connection, before any business is known.

It calls `private.channel_connection_for_webhook`, a definer function that returns the
two ids of an ACTIVE connection and nothing else. It runs on the API's own login
(`aibos_api`, the only role that may execute it), never as a user and never with the
service-role key. What happens after it, under the business's job principal, is the
webhook's (step 3)."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["ConnectionRef", "connection_for_webhook"]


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
