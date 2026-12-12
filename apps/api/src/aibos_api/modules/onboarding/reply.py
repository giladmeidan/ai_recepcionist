"""The v2 reply: one model call after the answer is recorded, and the guards that decide
whether its text may be shown (T233 step 5, design 2 step T8 and T9, 4.2, 4.3, 4.4).

A reply may answer the owner from `<brain>`, say what was recorded (only what the rows
listed in `<recorded>` say), ask one question about a candidate, or ask nothing at all
(`asks: "none"`). Nothing here writes: this file imports neither the owner's path nor an
approval nor the Brain's write file, and the `owner-path` contract (`pyproject.toml`)
makes that a failing check, not a review remark. `agent.py` holds the turn's order and
reads the rows this file judges against.

THE MODEL PROPOSES, CODE DECIDES. The reply's own fields are never evidence: `asks` is
checked against the candidates code listed, `acknowledges` is ignored (code grades the
text against the rows it read itself, `said.grounded`), the panel against the catalog
(`panels.check`). A reply the guards refuse is not stored and not shown: `Refused` with
a stable code, and the turn falls back the way v1's does (the echo of what was
recorded and the catalog's hint). The codes: `empty`, `question_when_none` (`asks` is
"none" and the text asks), `two_questions`, `off_list`, `no_question` (it names a
candidate and asks nothing), `ungrounded`, `link_not_given`.

The reply is judged WHOLE and shown at the end as one `partial` (step 6 turns this into
a sentence-by-sentence stream with the same guards; a partial is then always a prefix
of the stored reply). The catalog is an argument: this file holds no requirement id and
no word of a vertical.
"""

from dataclasses import dataclass
from typing import Protocol, cast

from aibos_api.modules.brain.catalog import Catalog
from aibos_api.modules.llm import LLMRequest, SinkBinder
from aibos_api.modules.onboarding.panels import Checked, check
from aibos_api.modules.onboarding.prompts import (
    MAX_REPLY_CHARS,
    NO_QUESTION,
    Reply,
)
from aibos_api.modules.onboarding.said import (
    Row,
    asks_a_question,
    asks_more_than_one,
    grounded,
    shown_text,
)


class PartialSink(Protocol):
    """Who hears the reply's text. The core never knows who."""

    async def partial(self, text: str) -> None: ...


class Refused(Exception):
    """The reply may not be shown (`code`). Never carries the model's words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Basis:
    """What a reply is judged against, all of it read by code before the call.

    `candidates`: the ids the reply may ask about. `rows`: the rows this turn wrote
    (`context.grounding_rows`). `brain`: the render the model was shown (the numbers
    and links it holds may be repeated). `message`: the owner's message of this turn.
    `window`: the owner's messages of the recent turns (a link the owner gave may be
    repeated; their numbers never). `waiting`: the values of waiting suggestions (a
    sentence that names its source may repeat them)."""

    candidates: tuple[str, ...]
    rows: tuple[Row, ...]
    brain: str
    message: str
    window: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()


@dataclass(frozen=True)
class Replied:
    """An accepted reply: the text as stored, the requirement it asks (None when it
    asks nothing) and the panel code kept (`panels.check`)."""

    text: str
    asked: str | None
    checked: Checked


def judge(reply: Reply, basis: Basis, catalog: Catalog) -> Replied:
    """The guards, in order; `Refused` with the first one the reply breaks."""
    text = shown_text(reply.text, MAX_REPLY_CHARS)
    if not text:
        raise Refused("empty")
    if reply.asks == NO_QUESTION:
        if asks_a_question(text):
            raise Refused("question_when_none")
        asked: str | None = None
    else:
        if asks_more_than_one(text):
            raise Refused("two_questions")
        if reply.asks not in basis.candidates:
            raise Refused("off_list")
        if not asks_a_question(text):
            raise Refused("no_question")
        asked = reply.asks
    refusal = grounded(
        text,
        rows=basis.rows,
        brain=basis.brain,
        message=basis.message,
        window=basis.window,
        waiting=basis.waiting,
    )
    if refusal is not None:
        raise Refused(refusal.code)
    requirement = None if asked is None else catalog.requirement(asked)
    return Replied(text, asked, check(reply.panel, requirement))


async def reply(
    port: SinkBinder,
    request: LLMRequest,
    basis: Basis,
    catalog: Catalog,
    sink: PartialSink | None = None,
) -> Replied:
    """The reply call and its guards: `Replied`, or `Refused`; any failure of the call
    itself is raised as it is (the turn turns it into a fallback code). `sink` hears the
    accepted text once, whole."""
    response = await port.complete(request)
    accepted = judge(cast(Reply, response.parsed), basis, catalog)
    if sink is not None:
        await sink.partial(accepted.text)
    return accepted
