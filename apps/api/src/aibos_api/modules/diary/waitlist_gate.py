"""One user looks over at most `LOOKS_AT_ONCE` waiting lists at the same moment (T394);
more wait here, before they take a database connection. A look is a part of a second of
pure work for a full salon, so without it one person's script holds every core.

The pattern and its reasons are `channels/inbox_gate.py`'s (T380): by user and not by
business, and per API process on purpose. The screens ask for one count after each draw
of "יומן" or "סקירה" and for the list on its own page, so many open tabs only wait a
little; the numbers leave room for a dozen at the same moment."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Final
from weakref import WeakValueDictionary

from fastapi import Depends

from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES
from aibos_api.modules.identity.service import UserContext, get_current_user

LOOKS_AT_ONCE: Final = 2
# Then a 503. Less than the web waits for an answer (8 s), so that no place goes to a
# browser that has given up.
WAIT_SECONDS: Final = 5.0
# More than this waiting for one user is a 503 at once.
WAITING_AT_MOST: Final = 20


class _Places:
    def __init__(self) -> None:
        self.free = asyncio.Semaphore(LOOKS_AT_ONCE)
        self.waiting = 0


# An entry lives as long as a request holds it.
_places: WeakValueDictionary[uuid.UUID, _Places] = WeakValueDictionary()


def _busy() -> AppError:
    return AppError(ErrorCode.UNAVAILABLE, 503, "Too many lists are being read.")


async def one_waitlist_look(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> AsyncIterator[None]:
    places = _places.get(user.user_id)
    if places is None:
        places = _places[user.user_id] = _Places()
    if places.waiting >= WAITING_AT_MOST:
        raise _busy()
    places.waiting += 1
    try:
        await asyncio.wait_for(places.free.acquire(), WAIT_SECONDS)
    except TimeoutError:
        raise _busy() from None
    finally:
        places.waiting -= 1
    try:
        yield
    finally:
        places.free.release()


# `function`, as the session's own: the place is free once the session has closed.
OneWaitlistLook = Annotated[None, Depends(one_waitlist_look, scope="function")]
LOOK_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    **BUSINESS_RESPONSES,
    503: {
        "model": ErrorEnvelope,
        "description": (
            "auth_unavailable or database_unavailable; unavailable: this user is "
            "reading too many lists at the same moment."
        ),
    },
}
