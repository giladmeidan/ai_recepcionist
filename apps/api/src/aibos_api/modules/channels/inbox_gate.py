"""One user reads at most `LISTS_AT_ONCE` pages of "שיחות" at the same moment, the
search included (T380); more wait here, before they take a database connection. Without
it, 30 lists of a very big salon hold every connection and every core, and the small
requests of the other salons wait behind them.

By user and not by business: a stranger who names another salon's id only fills a place
of their own. Per API process, like the other limits (T383 is about a second one)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Final
from weakref import WeakValueDictionary

from fastapi import Depends

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.identity.service import UserContext, get_current_user

LISTS_AT_ONCE: Final = 3
# Then a 503, as for a pool that stays full: a browser has stopped waiting by then.
WAIT_SECONDS: Final = 10.0

# An entry lives as long as a request holds it.
_places: WeakValueDictionary[uuid.UUID, asyncio.Semaphore] = WeakValueDictionary()


async def one_list_read(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> AsyncIterator[None]:
    places = _places.get(user.user_id)
    if places is None:
        places = _places[user.user_id] = asyncio.Semaphore(LISTS_AT_ONCE)
    try:
        await asyncio.wait_for(places.acquire(), WAIT_SECONDS)
    except TimeoutError:
        raise AppError(
            ErrorCode.UNAVAILABLE, 503, "Too many lists are being read."
        ) from None
    try:
        yield
    finally:
        places.release()


# `function`, as the session's own: the place is free once the session has closed.
OneListRead = Annotated[None, Depends(one_list_read, scope="function")]
