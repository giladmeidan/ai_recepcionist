"""The events of one streamed turn, and the way to the browser (T105 step 3).

`POST .../messages` answers as a server-sent-event stream (`text/event-stream`). Every
event has a name (`event:`) and one JSON line of data (`data:`), and the data is one of
the typed models below; the web app's types are generated from them
(`packages/api-contracts`):

    partial  the text of the reply so far, WHOLE (not a piece): the page replaces what
    it
             shows. Only ever the text of a reply that code will accept (see `loop.py`).
    action   a tool call that did its work, sent after the transaction that made its row
             committed: `ActionRecord`.
    done     the end, once: the turn as stored (`state: replied`), with the facts it
    used. failed   the end, once: the turn as stored (`state: failed`, with a
    `failure_code`).

Exactly one `done` or `failed` closes a stream, and nothing follows it. A `partial` that
turns out to belong to a call that then asked for a tool stays on the page until the
next `partial`, `done` or `failed` replaces it; there is no event that withdraws text.
A comment line (`: ping`) is sent now and then while the model thinks, so that a proxy
does not cut an idle connection. Error bodies are not events: a refusal before the
stream starts is the ordinary JSON error envelope.

`EventChannel` (`core.streams`, shared with the setup interview since T203) carries
events from the turn's own task to the response. It never blocks the turn: a reader
that went away only means that events are dropped.
"""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, RootModel

from aibos_api.core.streams import PING, PING_SECONDS, EventChannel, encode
from aibos_api.modules.receptionist.models import ActionRecord, TurnView

# Re-exported: the router and the tests read them here.
__all__ = [
    "PING",
    "PING_SECONDS",
    "ActionEvent",
    "ChannelSink",
    "ChatEvent",
    "DoneEvent",
    "EventChannel",
    "FailedEvent",
    "PartialEvent",
    "TurnSink",
    "encode",
]


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PartialEvent(_Event):
    type: Literal["partial"] = "partial"
    text: str


class ActionEvent(_Event):
    type: Literal["action"] = "action"
    action: ActionRecord


class DoneEvent(_Event):
    type: Literal["done"] = "done"
    turn: TurnView


class FailedEvent(_Event):
    type: Literal["failed"] = "failed"
    turn: TurnView


type Event = PartialEvent | ActionEvent | DoneEvent | FailedEvent


class ChatEvent(
    RootModel[
        Annotated[
            PartialEvent | ActionEvent | DoneEvent | FailedEvent,
            Field(discriminator="type"),
        ]
    ]
):
    """The schema of every event of the stream (what the OpenAPI document declares as
    the body of `text/event-stream`)."""


class TurnSink(Protocol):
    """Where the turn tells what is happening. The core never knows who listens."""

    async def partial(self, text: str) -> None: ...

    async def action(self, action: ActionRecord) -> None: ...


class ChannelSink:
    """A `TurnSink` that puts the turn's events on a channel."""

    def __init__(self, channel: EventChannel) -> None:
        self._channel = channel

    async def partial(self, text: str) -> None:
        self._channel.put(PartialEvent(text=text))

    async def action(self, action: ActionRecord) -> None:
        self._channel.put(ActionEvent(action=action))
