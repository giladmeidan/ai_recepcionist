"""The events of one streamed interview turn (T203 step 3), on the wire as the
receptionist's (`core.streams`): `recorded` (T224: the answer is in the Brain; counts
only, once, before the first `partial`, never when the extraction failed), `partial`
(the question so far, WHOLE: the page replaces what it shows; only text the stored
reply may also say), then exactly one
`done` or `failed` with the turn as stored. A refusal before the stream starts is the
ordinary JSON error envelope."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel

from aibos_api.modules.onboarding.messages import InterviewTurn


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _no_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


class InterviewRecorded(_Event):
    """What the answer's write committed, as counts: `changes` is the number of Brain
    rows the answer wrote (the `done` turn's `changes`), `nones` the "has none" notes,
    `suggestions` the facts left for review, `refused` what the checks turned away,
    `confirmations` (T235, rule C) the suggestions a bare "yes" approved (0 or 1);
    ON THE WIRE it is left out when it is 0 (absent means 0), so a turn that
    confirmed nothing (and every v1 turn) sends the four counts it always sent.
    Never a word the owner said."""

    type: Literal["recorded"] = "recorded"
    changes: int = Field(ge=0)
    nones: int = Field(ge=0)
    suggestions: int = Field(ge=0)
    refused: int = Field(ge=0)
    # Not required and no `default` in the schema: the wire leaves it out at 0,
    # and a `default` would make the generated TS type require it. Absent = 0.
    confirmations: int = Field(default=0, ge=0, json_schema_extra=_no_default)

    def model_dump_json(self, **kwargs: Any) -> str:
        if not self.confirmations:
            kwargs["exclude"] = {"confirmations"}
        return super().model_dump_json(**kwargs)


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
            InterviewRecorded | InterviewPartial | InterviewDone | InterviewFailed,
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
