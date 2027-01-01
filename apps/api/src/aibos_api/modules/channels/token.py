"""A WhatsApp connection's sealed access token, read and opened for ONE send (T318,
ADR-033).

The token lives in the table of the sealed connection credentials (purpose
`whatsapp.access_token`), sealed with `core/credentials.py` and bound to the business,
the connection and the purpose, so a ciphertext moved to another row does not open. The
owner or an administrator writes it (connect, reconnect). Since T043 (ADR-044 decision
7) the job role has no SELECT on that table: it reads the ciphertext through
`private.job_channel_token(business, connection, purpose)`, a definer function that
answers only for the business of the job's own scope, and that is the one read this file
does (`tests/test_channels_token.py` fails if it goes back to the table).

`open_whatsapp_token` is what the worker hands the Graph adapter as its `TokenSource`: a
short transaction of the job principal for the one business reads the row and closes
BEFORE any call to Meta (ADR-030); the key opens it in memory; the result is a
`SecretStr` for one request. Nothing is cached: the next send reads and opens again, so
a "ניתוק" or a new token takes effect at the next send. A missing row, a machine with no
key, a wrong key and a moved or altered row all give None, and the adapter then sends
nothing. Nothing here logs, and no exception leaves with a value in it
(`CredentialsError` holds a code only)."""

import uuid
from typing import Final

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsError,
    SealedCredential,
)
from aibos_api.core.jobs.port import SideScope

__all__ = [
    "WHATSAPP_TOKEN_PURPOSE",
    "open_sealed",
    "open_whatsapp_token",
    "read_sealed",
]

WHATSAPP_TOKEN_PURPOSE: Final = "whatsapp.access_token"

_SEALED = text(
    "select key_id, nonce, ciphertext from private.job_channel_token(:b, :c, :p)"
)


async def open_whatsapp_token(
    side: SideScope,
    keyring: CredentialKeyring,
    business_id: uuid.UUID,
    connection_id: uuid.UUID,
) -> SecretStr | None:
    """The connection's token, opened in memory, or None when it cannot be."""
    if not keyring.configured:
        return None
    async with side() as session:
        sealed = await read_sealed(session, business_id, connection_id)
    return open_sealed(keyring, business_id, connection_id, sealed)


async def read_sealed(
    session: AsyncSession, business_id: uuid.UUID, connection_id: uuid.UUID
) -> SealedCredential | None:
    """The connection's sealed token as the job principal's session sees it."""
    row = (
        await session.execute(
            _SEALED,
            {"b": business_id, "c": connection_id, "p": WHATSAPP_TOKEN_PURPOSE},
        )
    ).first()
    if row is None:
        return None
    return SealedCredential(row.key_id, bytes(row.nonce), bytes(row.ciphertext))


def open_sealed(
    keyring: CredentialKeyring,
    business_id: uuid.UUID,
    connection_id: uuid.UUID,
    sealed: SealedCredential | None,
) -> SecretStr | None:
    """The token `sealed` holds, or None when there is none or it does not open."""
    if sealed is None:
        return None
    try:
        return keyring.open(
            CredentialBinding(business_id, connection_id, WHATSAPP_TOKEN_PURPOSE),
            sealed,
        )
    except CredentialsError:
        return None
