"""The worker marks a connection that needs a new token (T381 part B, ADR-031).

Before, only "בדיקת חיבור" did: a token that stopped working was silence until a person
pressed it. Now a send Meta refused for the token makes the worker ask the same free
read (`whatsapp_connect.check_number`) and store what it found, so "חיבורים" and
"סקירה" say so by themselves.

WHAT IT STORES, only `last_checked_at` and `last_check_code` (the job principal's column
grant), with `channel.needs_reconnect` once, as the button does. A refusal the read does
not confirm stores nothing; Meta not answering stores nothing. After a send (`clear`
false) only a code that needs a reconnect is stored; before a new message on a marked
connection (`clear` true) "ok" is stored too, which takes the mark away.

AN OWNER WHO RECONNECTED MEANWHILE IS NOT MARKED: the connection's row is locked, the
sealed token is read again, and a result is stored only while it is still the one the
read was made with. A reconnect writes the same row first, so it either committed before
the lock (a newer token is seen) or waits for it (and then stores "ok").

No transaction is open during the call to Meta (ADR-030). Nothing here logs a token, a
number or a name. A database that refuses the write is logged by its class and changes
nothing for the customer."""

import logging
import uuid
from dataclasses import dataclass

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.jobs.port import SideScope
from aibos_api.modules.channels.token import open_sealed, read_sealed
from aibos_api.modules.channels.whatsapp_connect import (
    NEEDS_RECONNECT_CODES,
    CheckCode,
    audit_needs_reconnect,
    check_number,
)

__all__ = ["ConnectionWatch"]

_log = logging.getLogger("aibos_api.modules.channels")

_NUMBER = text(
    "select provider_account_id from public.channel_connections "
    "where business_id = :b and id = :id and status = 'active'"
)
_LOCKED = text(
    "select last_check_code from public.channel_connections "
    "where business_id = :b and id = :id and status = 'active' for update"
)
_STORE = text(
    "update public.channel_connections set last_checked_at = now(), "
    "last_check_code = :code, updated_at = now() "
    "where business_id = :b and id = :id"
)


@dataclass(frozen=True)
class ConnectionWatch:
    """One real connection of one business, as the job sees it."""

    side: SideScope
    business_id: uuid.UUID
    connection_id: uuid.UUID
    keyring: CredentialKeyring
    http: httpx.AsyncClient
    version: str
    deadline_seconds: float
    connect_seconds: float

    async def confirm(self, *, clear: bool) -> bool:
        """Read the number with the stored token and keep what it says. True when the
        connection needs a new token."""
        if not self.keyring.configured:
            return False  # this machine's fault, not the connection's
        try:
            return await self._confirm(clear)
        except SQLAlchemyError as error:
            _log.warning(
                "the connection's check could not be stored",
                extra={"fields": {"error": type(error).__name__}},
            )
            return False

    async def _confirm(self, clear: bool) -> bool:
        given = {"b": self.business_id, "id": self.connection_id}
        async with self.side() as session:
            number = await session.scalar(_NUMBER, given)
            sealed = await read_sealed(session, self.business_id, self.connection_id)
        if number is None:
            return False  # disconnected meanwhile
        code, _ = await check_number(
            self.http,
            version=self.version,
            number_id=number,
            token=open_sealed(
                self.keyring, self.business_id, self.connection_id, sealed
            ),
            deadline_seconds=self.deadline_seconds,
            connect_seconds=self.connect_seconds,
        )
        refused = code.value in NEEDS_RECONNECT_CODES
        if code is CheckCode.UNAVAILABLE or not (refused or clear):
            return False
        async with self.side() as session:
            before = (await session.execute(_LOCKED, given)).first()
            if before is None or sealed != await read_sealed(
                session, self.business_id, self.connection_id
            ):
                return False
            await session.execute(_STORE, {**given, "code": code.value})
            marked = await audit_needs_reconnect(
                session,
                self.business_id,
                self.connection_id,
                code,
                before.last_check_code,
            )
        if marked:
            _log.warning(
                "whatsapp connection needs reconnect",
                extra={
                    "fields": {
                        "business_id": str(self.business_id),
                        "connection_id": str(self.connection_id),
                        "code": code.value,
                    }
                },
            )
        return refused
