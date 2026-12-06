"""The question the owner has in front of them now (T203 end review, code M1): ONE
answer, computed on the server, for the screen (`InterviewView.open_question`) and for
the extraction (`<last_question>`), so the model is told the question the owner sees.

The rules, in order:

- no candidate in the session's step: there is no open question (None);
- the setup has not started: the step it will start in (`discovery`);
- the last REPLY's requirement, with its text, while that requirement is still a
  candidate of the step and the session has not changed since the reply (a "לא עכשיו",
  a move of step, the answer about sources): the owner answers that. A reply that fell
  back has no text: the screen shows the catalog's hint for its requirement, and the
  model is told its topic (`prompt_line`);
- a failed turn changes nothing: the question is the one that turn was answering;
- else (no reply yet, a skip or a move since, the asked requirement answered or gone
  from the step): the step's FIRST candidate, with no text. Before the first answer that
  is `setup.sources` (decision 5).
"""

import datetime
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.onboarding.prompts import TOPICS
from aibos_api.modules.onboarding.sessions import changed_at, get_session
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.onboarding.status import candidates_of, read_coverage


class OpenQuestion(BaseModel):
    """`requirement`: a catalog id, or `setup.sources`. `text`: the reply's words when
    the question is the model's; null when the screen shows the catalog's hint."""

    model_config = ConfigDict(frozen=True)

    requirement: str
    text: str | None


@dataclass(frozen=True)
class LastReply:
    asked: str | None
    body: str | None
    at: datetime.datetime


def open_question(
    last: LastReply | None,
    candidates: Sequence[str],
    session_changed_at: datetime.datetime | None,
) -> OpenQuestion | None:
    """See the module docstring. `candidates`: the step's, ranked, all of them."""
    if not candidates:
        return None
    stands = (
        last is not None
        and last.asked in candidates
        and (session_changed_at is None or session_changed_at <= last.at)
    )
    if last is not None and stands:
        return OpenQuestion(requirement=str(last.asked), text=last.body)
    return OpenQuestion(requirement=candidates[0], text=None)


async def read_open_question(
    session: AsyncSession, business_id: uuid.UUID, last: LastReply | None
) -> OpenQuestion | None:
    """The open question of the business now, given its last reply. Any member."""
    found = await read_coverage(session, business_id)
    setup = await get_session(session, business_id)
    state = setup.state
    if state == OnboardingState.CREATED:
        state = OnboardingState.DISCOVERY
    picks = candidates_of(found.candidates, state, setup.has_sources, None)
    return open_question(
        last, [p.id for p in picks], await changed_at(session, business_id)
    )


def prompt_line(question: OpenQuestion | None) -> str | None:
    """What `<last_question>` holds: the reply's words, or the topic of the fixed
    question the screen shows; None when nothing is asked."""
    if question is None:
        return None
    if question.text:
        return question.text
    return f"(a question about {TOPICS[question.requirement]})"
