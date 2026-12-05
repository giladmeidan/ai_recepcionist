"""Server-sent events from a turn's own task to the response (T105 step 3). Moved here
from `receptionist.events` by T203 (decision 8), so the setup interview streams its
turns the same way; only the event models stay with each module.

Every event has a name (`event:`, the model's `type`) and one JSON line of data
(`data:`). An event whose `type` is `partial` holds the WHOLE text so far, so a
`partial` that is still waiting is replaced by a newer one and nothing is lost. A
comment line (`: ping`) is sent now and then while the model thinks, so that a proxy
does not cut an idle connection.

`EventChannel` never blocks the turn: a reader that went away only means that events
are dropped.
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from typing import Protocol

PING_SECONDS = 10.0
PING = b": ping\n\n"


class StreamEvent(Protocol):
    """A typed event model: its `type` is the event's name."""

    @property
    def type(self) -> str: ...

    def model_dump_json(self) -> str: ...


def encode(event: StreamEvent) -> bytes:
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n".encode()


class EventChannel:
    """Events from the turn's task to the response, in order. A `partial` that is still
    waiting is replaced by a newer one (each holds the whole text, so nothing is
    lost)."""

    def __init__(self) -> None:
        self._items: deque[StreamEvent] = deque()
        self._wake = asyncio.Event()
        self._closed = False
        self._abandoned = False

    def put(self, event: StreamEvent) -> None:
        if self._abandoned:
            return
        if (
            event.type == "partial"
            and self._items
            and self._items[-1].type == "partial"
        ):
            self._items[-1] = event
        else:
            self._items.append(event)
        self._wake.set()

    def close(self) -> None:
        """No more events: the reader ends after the ones waiting."""
        self._closed = True
        self._wake.set()

    def abandon(self) -> None:
        """The reader is gone: drop what waits and everything that comes."""
        self._abandoned = True
        self._items.clear()

    async def read(self, ping_seconds: float = PING_SECONDS) -> AsyncIterator[bytes]:
        """The wire form of every event, and a comment line whenever `ping_seconds` pass
        with nothing to send."""
        while True:
            while self._items:
                yield encode(self._items.popleft())
            if self._closed:
                return
            self._wake.clear()
            if self._items or self._closed:
                continue
            try:
                await asyncio.wait_for(self._wake.wait(), ping_seconds)
            except TimeoutError:
                yield PING
