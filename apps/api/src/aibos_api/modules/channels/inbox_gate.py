"""One user reads at most `LISTS_AT_ONCE` pages of "שיחות" at the same moment, the
search included (T380); more wait here, before they take a database connection. Without
it, 30 lists of a very big salon hold every connection and every core, and the small
requests of the other salons wait behind them.

By user and not by business: a stranger who names another salon's id only fills a place
of their own. Per API process on purpose: it guards one copy's connections and cores, so
it is not one of the limits the copies share (T383)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Final
from weakref import WeakValueDictionary

from fastapi import Depends

from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES
from aibos_api.modules.identity.service import UserContext, get_current_user

LISTS_AT_ONCE: Final = 3
# Then a 503, as for a pool that stays full. Less than the web waits for an answer
# (8 s), so that no place goes to a browser that has given up.
WAIT_SECONDS: Final = 5.0
# More than this waiting for one user is a 503 at once: a waiting search holds its body.
WAITING_AT_MOST: Final = 40


class _Places:
    def __init__(self) -> None:
        self.free = asyncio.Semaphore(LISTS_AT_ONCE)
        self.waiting = 0


# An entry lives as long as a request holds it.
_places: WeakValueDictionary[uuid.UUID, _Places] = WeakValueDictionary()


def _busy() -> AppError:
    return AppError(ErrorCode.UNAVAILABLE, 503, "Too many lists are being read.")


async def one_list_read(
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
OneListRead = Annotated[None, Depends(one_list_read, scope="function")]
LIST_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    **BUSINESS_RESPONSES,
    503: {
        "model": ErrorEnvelope,
        "description": (
            "auth_unavailable or database_unavailable; unavailable: this user is "
            "reading too many lists at the same moment."
        ),
    },
}
