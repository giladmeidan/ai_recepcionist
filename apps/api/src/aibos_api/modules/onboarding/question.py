"""The question the owner has in front of them now (T203 end review, code M1): ONE
answer, computed on the server, for the screen (`InterviewView.open_question`) and for
the extraction (`<last_question>`), so the model is told the question the owner sees.

The rules, in order:

- no candidate in the session's chapter: there is no open question (None);
- the setup has not started: no question (the first chapter, `sources`, asks nothing);
- the last REPLY's requirement, with its text, while that requirement is still a
  candidate of the step and the session has not changed since the reply (a "לא עכשיו",
  a move of step): the owner answers that. A reply that fell
  back has no text: the screen shows the catalog's hint for its requirement, and the
  model is told its topic (`prompt_line`);
- a follow-up (T364, v1: `prompts.FOLLOW_UPS`, "which date?") stands the same way while
  the chapter has candidates; it is no requirement, and the screen has its words;
- a failed turn changes nothing: the question is the one that turn was answering;
- else (no reply yet, a skip or a move since, the asked requirement answered or gone
  from the chapter): the chapter's FIRST candidate, with no text.

V2 (T237, the flag read per request): the second rule reads "while that requirement is
still a v2 candidate in ANY chapter" (`status.askable_v2`: not passed, put off only in
`later`), so a question the agent took back to an earlier chapter stands and a bare
answer to it is read against it; the first and the last rule are the chapter's, so a
chapter with nothing left and no standing question has none (the end card).

THE PANEL (T225, P3 to P5) is part of the question the screen draws, built here from the
catalog and the Brain, never by the model: the model's question has the panel code kept
for it (none when the model turned it off or code dropped it; the catalog's does not
come back); a question with no text of the model's (a hint) has the catalog's, with no
extras; no question, no panel. A `week` is filled from the Brain's weekday hours, a
`services` panel from the services that lack the value asked.
"""

import datetime
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.catalog import PanelKind, PanelOption, salon_catalog
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.onboarding.prompts import FOLLOW_UPS, TOPICS, PanelOut
from aibos_api.modules.onboarding.sessions import changed_at, get_session
from aibos_api.modules.onboarding.status import (
    askable_v2,
    candidates_of,
    read_coverage,
    read_focus,
)


class _View(BaseModel):
    model_config = ConfigDict(frozen=True)


class WeekRow(_View):
    """One weekday of a `week` panel, from the Brain's weekly hours: `unset` is a day
    nobody described (never "closed")."""

    weekday: int
    state: Literal["open", "closed", "unset"]
    opens_at: str | None = None
    closes_at: str | None = None


class ServiceRow(_View):
    """One row of a `services` panel. `name` is the service the row is about (shown as
    text) when the Brain has it; null for a row the owner fills in."""

    name: str | None


class PanelView(_View):
    """The answer panel the screen draws under the question. `options`: the catalog's
    (ids and detail fields; the labels are the web app's text). `extra_options`: the
    model's kept names, for a `multi`. `week` and `services` only for those kinds."""

    kind: PanelKind
    options: list[PanelOption]
    extra_options: list[str]
    week: list[WeekRow] | None = None
    services: list[ServiceRow] | None = None


class OpenQuestion(_View):
    """`requirement`: a catalog id. `text`: the reply's words when
    the question is the model's; null when the screen shows the catalog's hint.
    `panel`: see the module docstring."""

    requirement: str
    text: str | None
    panel: PanelView | None = None


@dataclass(frozen=True)
class LastReply:
    asked: str | None
    body: str | None
    at: datetime.datetime
    panel: PanelOut | None = None


MAX_SERVICE_ROWS = 6


def _week(brain: Brain | None) -> list[WeekRow]:
    days = {} if brain is None else {h.weekday: h for h in reversed(brain.hours)}
    rows: list[WeekRow] = []
    for weekday in range(7):
        found = days.get(weekday)
        if found is None:
            rows.append(WeekRow(weekday=weekday, state="unset"))
        elif found.is_closed:
            rows.append(WeekRow(weekday=weekday, state="closed"))
        else:
            rows.append(
                WeekRow(
                    weekday=weekday,
                    state="open",
                    opens_at=found.opens_at,
                    closes_at=found.closes_at,
                )
            )
    return rows


def _service_rows(requirement: str, brain: Brain | None) -> list[ServiceRow]:
    if requirement == "services.any":
        return [ServiceRow(name=None)]
    services = [] if brain is None else brain.services
    if requirement == "services.prices":
        lacking = [s for s in services if s.price_kind is None]
    else:
        lacking = [s for s in services if s.duration_minutes is None]
    return [ServiceRow(name=s.name) for s in lacking[:MAX_SERVICE_ROWS]]


def panel_view(
    requirement: str,
    brain: Brain | None,
    stored: PanelOut | None,
    models_own: bool,
) -> PanelView | None:
    """The panel of one question. `models_own`: the question is the model's (its stored
    panel is the one drawn, and only if it is still the catalog's kind); otherwise the
    catalog's, with no extras."""
    spec = salon_catalog().panel_of(requirement)
    if spec is None:
        return None
    extras: list[str] = []
    if models_own:
        if stored is None or stored.kind != spec.kind.value:
            return None
        extras = list(stored.extra_options)
    return PanelView(
        kind=spec.kind,
        options=list(spec.options),
        extra_options=extras,
        week=_week(brain) if spec.kind == PanelKind.WEEK else None,
        services=(
            _service_rows(requirement, brain)
            if spec.kind == PanelKind.SERVICES
            else None
        ),
    )


def _standing(
    last: LastReply | None,
    candidates: Sequence[str],
    session_changed_at: datetime.datetime | None,
    anywhere: Sequence[str] | None = None,
) -> tuple[str, bool] | None:
    """The requirement the screen asks now and whether the question is the model's own
    (the last reply's, still standing) rather than the catalog's hint. `anywhere` is
    v2's (T237): the reply's question stands while it is any of THESE (every
    requirement a v2 reply may ask, in whatever chapter), not only a candidate of the
    chapter; the hint is still the chapter's first candidate, and none left is none.
    Without it, v1's rule."""
    pool = candidates if anywhere is None else anywhere
    stands = (
        last is not None
        and last.asked is not None
        and (
            last.asked in pool
            or (anywhere is None and bool(candidates) and last.asked in FOLLOW_UPS)
        )
        and (session_changed_at is None or session_changed_at <= last.at)
    )
    if last is not None and stands:
        return str(last.asked), True
    if not candidates:
        return None
    return candidates[0], False


def open_question(
    last: LastReply | None,
    candidates: Sequence[str],
    session_changed_at: datetime.datetime | None,
    brain: Brain | None = None,
    anywhere: Sequence[str] | None = None,
) -> OpenQuestion | None:
    """See the module docstring. `candidates`: the step's, ranked, all of them.
    `brain`: what a `week` or `services` panel is filled from. `anywhere`: v2's pool
    of standing questions (`_standing`)."""
    found = _standing(last, candidates, session_changed_at, anywhere)
    if found is None:
        return None
    requirement, models_own = found
    if last is not None and models_own:
        return OpenQuestion(
            requirement=requirement,
            text=last.body,
            panel=panel_view(requirement, brain, last.panel, last.body is not None),
        )
    return OpenQuestion(
        requirement=requirement,
        text=None,
        panel=panel_view(requirement, brain, None, False),
    )


async def read_open_question(
    session: AsyncSession,
    business_id: uuid.UUID,
    last: LastReply | None,
    *,
    panel: bool = True,
    v2: bool = False,
) -> OpenQuestion | None:
    """The open question of the business now, given its last reply. Any member.
    `panel=False` leaves the panel out (the extraction needs only the words); the Brain
    is read only for a panel the Brain fills (`week`, `services`). `v2` (T237, the flag
    as the caller read it): the reply's question stands while it is still a v2
    candidate in any chapter (`status.askable_v2`); the hint and the end card are the
    chapter's, as in v1."""
    found = await read_coverage(session, business_id)
    setup = await get_session(session, business_id)
    focus = await read_focus(session, business_id, setup)
    picks = candidates_of(found.candidates, setup, None, focus=focus)
    changed = await changed_at(session, business_id)
    ids = [p.id for p in picks]
    anywhere = askable_v2(found.candidates, setup) if v2 else None
    standing = _standing(last, ids, changed, anywhere)
    if standing is None:
        return None
    if not panel:
        question = open_question(last, ids, changed, anywhere=anywhere)
        return None if question is None else question.model_copy(update={"panel": None})
    spec = salon_catalog().panel_of(standing[0])
    fills = spec is not None and spec.kind in (PanelKind.WEEK, PanelKind.SERVICES)
    brain = await read_brain(session, business_id) if fills else None
    return open_question(last, ids, changed, brain, anywhere)


def prompt_line(question: OpenQuestion | None) -> str | None:
    """What `<last_question>` holds: the reply's words, or the topic of the fixed
    question the screen shows; None when nothing is asked."""
    if question is None:
        return None
    if question.text:
        return question.text
    return topic_line(question.requirement)


def topic_line(asked: str) -> str:
    return f"(a question about {FOLLOW_UPS.get(asked) or TOPICS[asked]})"
