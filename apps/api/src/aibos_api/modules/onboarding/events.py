"""The events of one streamed interview turn (T203 step 3), on the wire as the
receptionist's (`core.streams`): `partial` (the question so far, WHOLE: the page
replaces what it shows; only text the stored reply may also say), then exactly one
`done` or `failed` with the turn as stored. A refusal before the stream starts is the
ordinary JSON error envelope."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel

from aibos_api.modules.onboarding.messages import InterviewTurn


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InterviewPartial(_Event):
    type: Literal["partial"] = "partial"
    text: str


class InterviewDone(_Event):
    type: Literal["done"] = "done"
    turn: InterviewTurn


class InterviewFailed(_Event):
    type: Literal["failed"] = "failed"
    turn: InterviewTurn


class InterviewEvent(
    RootModel[
        Annotated[
            InterviewPartial | InterviewDone | InterviewFailed,
            Field(discriminator="type"),
        ]
    ]
):
    """The schema of every event of the stream."""


def closing(view: InterviewTurn) -> InterviewDone | InterviewFailed:
    return (
        InterviewDone(turn=view)
        if view.state == "replied"
        else InterviewFailed(turn=view)
    )


def failed(turn: int, owner_text: str, code: str) -> InterviewFailed:
    return InterviewFailed(
        turn=InterviewTurn(
            turn=turn, owner_text=owner_text, state="failed", failure_code=code
        )
    )
