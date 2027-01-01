"""What a simulation does for a person (T306 D2, D9, ADR-036): start a run, and read
runs, results and transcripts. Every function takes the caller's session
(`UserSessionDep`): Row-Level Security applies and the caller's transaction is the unit
of work. Any member reads; only an owner or an administrator starts a run (it costs
money, as the playground's chat does).

STARTING A RUN is one transaction: a lock per business (two requests at once take
turns), the role, whether a model is wired, one unfinished run at a time, the day's
cost, then the draft is stored (`snapshots.store_draft`, or the row of its hash is
reused), the run is written with its frozen clock, the audit event, and the first
scenario is queued. Every refusal comes before the first write or rolls the
transaction back, so it writes nothing. The scenarios themselves are not stored: they
are made again from the run's snapshot, clock and name (`short.scenarios_of_run`)
whenever they are needed.

WHO WORKS WHEN (T385, T387). In a business that books in our own diary, the bookings a
run asks for are chosen by the team's hours (`scenarios.TeamPicks`), once, when it
starts; what was chosen is in the run's name.

A RUN'S STATE IS DERIVED, never stored (the tables are append-only): finished when its
results equal its scenario count; stalled when it is not finished and nothing has been
written for `STALLED_MINUTES` (its worker died); otherwise running. The database's
clock decides. One unfinished and not stalled run per business: a stalled one does not
block a new run.

THE SHORT TEST (T369). A small change (`small.small_change`) may be tested by a short
run. What it is compared with is THE BASE: the newest published version whose latest
finished FULL run, on her current prompt, met the mark with no failed safety check. Not
the live version: small changes published one after another are all counted from the
base, so they cannot pile up untested. `short_offer` decides whether a short run may
start, and `RunsReader` decides again, at publish time, whether one counts."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.core.jobs.port import JobQueuePort, JobQueueUnavailable
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.integrations.team_hours import PersonHours, TeamHoursPort
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.receptionist import (
    PROMPT_VERSION,
    SIMPLE_PROMPT_VERSION,
    SimulationTranscript,
    read_simulation_chat,
)
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.receptionist.conversations import languages_of
from aibos_api.modules.simulation.jobs import (
    SIMULATION_SCENARIO,
    ScenarioPayload,
    spent_today,
)
from aibos_api.modules.simulation.scenarios import (
    Place,
    Scenario,
    TeamPicks,
    generate,
    generate_short,
)
from aibos_api.modules.simulation.short import (
    SHORT_MARK,
    SHORT_PREFIX,
    TEAM_PREFIX,
    base_id,
    base_version_of,
    full_generator,
    is_full_name,
    scenarios_of_run,
    short_generator,
)
from aibos_api.modules.simulation.small import NotSmall, small_change
from aibos_api.modules.simulation.whatsapp import WhatsappMessage, render_transcript
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.snapshots.gates import SimulationStanding
from aibos_api.modules.snapshots.service import (
    DraftNotReady,
    get_draft,
    get_pinned_snapshot,
    store_draft,
)
from aibos_api.modules.tools.booking import HORIZON_DAYS
from aibos_api.modules.tools.contracts import ToolRefusal
from aibos_api.modules.tools.policy import outside_hours_refusal

__all__ = [
    "MARK",
    "STALLED_MINUTES",
    "CheckView",
    "RunDetail",
    "RunSummary",
    "RunsReader",
    "ScenarioDetail",
    "ScenarioInfo",
    "ShortOffer",
    "ShortTest",
    "SimulationOverview",
    "StartRun",
    "Why",
    "agent_prompt_version",
    "get_overview",
    "get_run",
    "get_scenario",
    "short_offer",
    "start_run",
]

READERS: Final = frozenset(Role)
WRITERS: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})
# A run nothing has written to for this long, and not finished, is stalled.
STALLED_MINUTES: Final = 30
# The mark the publish gate asks of the latest run (D7); shown beside the counters.
MARK: Final = 0.90
# The last 24 hours of the lock are the transaction's own.
_LOCK = text(
    "select pg_advisory_xact_lock(hashtext('simulation.run'), hashtext(:business))"
)

Mode = Literal["text", "whatsapp"]
Scope = Literal["full", "short"]
State = Literal["running", "finished", "stalled"]
TeamNote = Literal["opening_hours", "diary"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StartRun(_Model):
    """`scope` short is the short test of a small change (T369)."""

    mode: Mode
    scope: Scope = "full"


class RunSummary(_Model):
    """One run, as the screen shows it. `version` is None for a draft kept only for
    simulation (the label is "טיוטה"). `matches_draft` says the run is on the draft the
    Brain compiles to now. `safety_failed` counts the scenarios in which a safety check
    failed."""

    id: uuid.UUID
    mode: Mode
    scope: Scope
    state: State
    version: int | None
    content_hash: str
    matches_draft: bool
    scenario_count: int
    finished: int
    passed: int
    failed: int
    safety_failed: int
    cost_usd: float
    generator_version: str
    prompt_version: str
    created_at: datetime
    started_by_you: bool


class ScenarioInfo(_Model):
    """A scenario as the generator made it: its key, kind and title (a code the web app
    writes in Hebrew), the draft's own name for its subject and what the customer
    says."""

    key: str
    ordinal: int
    kind: str
    title: str
    subject: str | None
    lines: list[str]


class ScenarioStatus(ScenarioInfo):
    """A scenario of a run: `state` is `pending` until its result is written."""

    state: Literal["pending", "passed", "failed"]
    checks_passed: int
    checks_total: int
    safety_failed: bool
    cost_usd: float


class DraftInfo(_Model):
    content_hash: str
    ready: bool
    blockers: list[str]


class Why(StrEnum):
    """Why a draft cannot have a short test. Codes, never Brain text; the first four are
    `small.NotSmall`'s."""

    NOTHING_CHANGED = "nothing_changed"
    TOO_MANY = "too_many_changes"
    OTHER_DETAIL = "other_detail_changed"
    HOURS_WITHOUT_BOOKING = "hours_without_booking"
    NO_FULL_PASS = "no_full_pass"
    NOT_TESTABLE = "change_cannot_be_tried"
    FULL_RUN_DECIDES = "full_run_on_this_draft"
    LAST_FULL_FAILED = "last_full_run_failed"
    CLOSED_NOW = "closed_now"
    FULL_RUN_GOING = "full_run_going"
    NOBODY_WORKS_THEN = "nobody_works_then"


class ShortTest(_Model):
    """The short test of this draft (T369): `why_not` says why only the full test will
    do (None: a short one may start), `base_version` is the version the change is
    counted from, and `scenarios` are what a short test would play. `team_note`: a
    changed day is tried while the team has notes, which she reads and code does not, so
    she may rightly refuse (T385). `opening_hours`: the time is by these alone;
    `diary`: it is by the diary, which the notes may contradict."""

    why_not: Why | None
    base_version: int | None
    scenarios: list[ScenarioInfo]
    team_note: TeamNote | None


class SimulationOverview(_Model):
    """`nobody_works` (T387): the business books in our own diary and nobody of its
    team works at any time the full test could ask for, so its booking scenario asks as
    it would with no team, and she may rightly refuse it. `team_notes`: on our diary,
    the draft has notes about the team, which she answers by and which may disagree
    with the diary that chooses the time."""

    draft: DraftInfo
    mark: float
    scenarios: list[ScenarioInfo]
    nobody_works: bool
    team_notes: bool
    short: ShortTest | None
    latest_on_draft: RunSummary | None
    latest: RunSummary | None
    can_run: bool
    daily_cap_usd: float
    spent_today_usd: float


class RunDetail(_Model):
    run: RunSummary
    scenarios: list[ScenarioStatus]


class CheckView(_Model):
    code: str
    passed: bool
    safety: bool
    params: dict[str, str | int | bool | list[str] | None]


class ScenarioDetail(_Model):
    run: RunSummary
    scenario: ScenarioStatus
    checks: list[CheckView]
    transcript: SimulationTranscript | None
    # A WhatsApp run only: her replies as WhatsApp carries them (buttons, list rows),
    # re-rendered on every read from the stored replies, so none of it is stored.
    whatsapp: list[WhatsappMessage] | None = None


_RUNS = (
    "select r.id, r.mode, r.scenario_count, r.generator_version, r.prompt_version, "
    "r.clock_at, r.created_at, r.snapshot_id, s.version, s.content_hash, "
    "(r.started_by = (select auth.uid())) as by_you, "
    "x.finished, x.passed, x.safety_failed, x.cost, "
    "(x.finished >= r.scenario_count) as is_finished, "
    "(x.finished < r.scenario_count and now() - coalesce(x.last_at, r.created_at) "
    "> make_interval(mins => :stalled)) as is_stalled, "
    # T386: made before a draft that books had a prompt of its own, for a business she
    # answers on that prompt now: every calendar but our own diary, whose prompt did
    # not change. Read in SQL: this module may not import `diary`.
    "(r.prompt_version = :unbooked "
    "and coalesce((s.document #>> '{configuration,book}')::boolean, false) "
    "and not exists (select 1 from public.diary_settings d "
    "where d.business_id = r.business_id and d.mode = 'own')) as outdated "
    "from public.simulation_runs r "
    "join public.snapshots s on s.business_id = r.business_id and s.id = r.snapshot_id "
    "cross join lateral (select count(*)::int as finished, "
    "count(*) filter (where y.passed)::int as passed, "
    "count(*) filter (where exists (select 1 from jsonb_array_elements(y.checks) c "
    "where (c ->> 'safety')::boolean and not (c ->> 'passed')::boolean))::int "
    "as safety_failed, "
    "coalesce(sum(y.cost_usd), 0) as cost, max(y.created_at) as last_at "
    "from public.simulation_results y "
    "where y.business_id = r.business_id and y.run_id = r.id) x "
    "where r.business_id = :b"
)


_FULL = " and strpos(r.generator_version, :short_mark) = 0"

# The base of a short test: the newest published version whose latest finished full run
# on this prompt passed as the gate asks. A run is a version's by the content: it was
# made on the draft's row, and publishing wrote another row with the same hash.
# `last_passed` is about the newest full run of the business, on any snapshot: one that
# did not pass leaves no base, so a small edit never makes a failed full run forgotten
# (review S1). A run that stopped halfway with a failure is one too (S2). One row per
# version that passed, newest first, each with its run's id and name, beside the newest
# run's; always a row. `_base` leaves out a run that cannot be made again (T387) and
# stops at an outdated one (T386).
_BASE = text(
    "with full_runs as (" + _RUNS + _FULL + " and r.prompt_version = any(:prompts)), "
    "newest as (select * from full_runs where is_finished or finished > passed "
    "order by created_at desc, id limit 1), "
    "latest as (select distinct on (content_hash) * from full_runs "
    "where is_finished order by content_hash, created_at desc, id) "
    "select b.id, b.version, b.run_id, b.run_name, b.outdated, "
    "n.id as newest_id, n.generator_version as newest_name, "
    "coalesce(n.is_finished and n.safety_failed = 0 "
    "and n.passed * 100 >= n.scenario_count * :mark, true) as last_passed, "
    "coalesce(not n.is_finished and not n.is_stalled, false) as going "
    "from (select 1) one left join newest n on true left join ("
    "select p.id, p.version, l.id as run_id, l.generator_version as run_name, "
    "l.outdated "
    "from latest l join public.snapshots p "
    "on p.business_id = :b and p.content_hash = l.content_hash "
    "and p.version is not null "
    "where l.safety_failed = 0 and l.passed * 100 >= l.scenario_count * :mark"
    ") b on true order by b.version desc nulls last"
)


def _prompts(prompt_version: str) -> list[str]:
    """What the runs of this receptionist are stored with: v1 has a prompt for a draft
    that books and one for a draft that does not (T386)."""
    if prompt_version == PROMPT_VERSION:
        return [PROMPT_VERSION, BOOKING_PROMPT_VERSION]
    return [prompt_version]


def _played_on(prompt_version: str, document: SnapshotDocument) -> str:
    """The prompt the scenarios of this draft are played with. They are played in a
    calendar of their own, also in a business that books in our own diary."""
    books = document.configuration is not None and document.configuration.book
    return (
        BOOKING_PROMPT_VERSION
        if books and prompt_version == PROMPT_VERSION
        else prompt_version
    )


def _summary(r: Any, draft_hash: str | None) -> RunSummary:
    state: State = (
        "finished" if r.is_finished else "stalled" if r.is_stalled else "running"
    )
    return RunSummary(
        id=r.id,
        mode=r.mode,
        scope="short" if SHORT_MARK in r.generator_version else "full",
        state=state,
        version=r.version,
        content_hash=r.content_hash,
        matches_draft=draft_hash is not None and r.content_hash == draft_hash,
        scenario_count=r.scenario_count,
        finished=r.finished,
        passed=r.passed,
        failed=r.finished - r.passed,
        safety_failed=r.safety_failed,
        cost_usd=float(r.cost),
        generator_version=r.generator_version,
        prompt_version=r.prompt_version,
        created_at=r.created_at,
        started_by_you=bool(r.by_you),
    )


async def _runs(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    run_id: uuid.UUID | None = None,
    content_hash: str | None = None,
    prompt_version: str | None = None,
    finished_only: bool = False,
    scope: Scope | None = None,
    limit: int = 1,
) -> list[Any]:
    """Runs of the business, newest first, with their counters and derived state.
    `scope`: full ones only, or only the short ones of this code's generator."""
    sql = _RUNS
    params: dict[str, Any] = {
        "b": business_id,
        "stalled": STALLED_MINUTES,
        "unbooked": PROMPT_VERSION,
    }
    if run_id is not None:
        sql += " and r.id = :run"
        params["run"] = run_id
    if content_hash is not None:
        sql += " and s.content_hash = :hash"
        params["hash"] = content_hash
    if prompt_version is not None:
        sql += " and r.prompt_version = any(:prompts)"
        params["prompts"] = _prompts(prompt_version)
    if finished_only:
        sql += " and x.finished >= r.scenario_count"
    if scope == "full":
        sql += _FULL
        params["short_mark"] = SHORT_MARK
    elif scope == "short":
        sql += " and starts_with(r.generator_version, :short_prefix)"
        params["short_prefix"] = SHORT_PREFIX
    sql += " order by r.created_at desc, r.id limit :limit"
    params["limit"] = limit
    return list((await session.execute(text(sql), params)).all())


def _info(scenario: Scenario) -> ScenarioInfo:
    return ScenarioInfo(
        key=scenario.key,
        ordinal=scenario.ordinal,
        kind=scenario.kind,
        title=scenario.title,
        subject=scenario.subject,
        lines=list(scenario.lines),
    )


async def _people(
    session: AsyncSession,
    business_id: uuid.UUID,
    document: SnapshotDocument,
    clock: datetime,
    team: TeamHoursPort | None,
) -> Sequence[PersonHours] | None:
    """Who works when over the days a booking can be asked for, or None: nothing typed
    says it. Read once for a request; the caller has checked the membership."""
    if team is None:
        return None
    today = clock.astimezone(business_zone(document.business.time_zone)).date()
    return await team.team_hours(
        session, business_id, now=clock, last_day=today + timedelta(days=HORIZON_DAYS)
    )


def _team_noted(document: SnapshotDocument) -> bool:
    return any(e.notes for e in document.employees)


def _full_test(
    document: SnapshotDocument,
    clock: datetime,
    people: Sequence[PersonHours] | None,
) -> tuple[list[Scenario], TeamPicks | None]:
    """The full run's scenarios, and what chose its booking."""
    picks = None if people is None else TeamPicks(people, document, clock)
    return generate(document, clock, picks=picks), picks


async def get_overview(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    clock: datetime,
    daily_cap: Decimal,
    window_seconds: int,
    prompt_version: str = PROMPT_VERSION,
    team: TeamHoursPort | None = None,
) -> SimulationOverview:
    """What the screen opens with: the draft's hash, the scenarios the draft would be
    played with and whether a short test will do (none while it is not ready), the
    latest run on this draft and the latest run at all, and what the day has cost. Any
    member."""
    member = await require_role(session, business_id, READERS)
    draft = await get_draft(session, business_id)
    on_draft = await _runs(session, business_id, content_hash=draft.content_hash)
    latest = await _runs(session, business_id)
    people: Sequence[PersonHours] | None = None
    whole: list[Scenario] = []
    picks: TeamPicks | None = None
    if draft.ready:
        people = await _people(session, business_id, draft.document, clock, team)
        whole, picks = _full_test(draft.document, clock, people)
    offer = (
        await short_offer(
            session,
            business_id,
            document=draft.document,
            content_hash=draft.content_hash,
            clock=clock,
            prompt_version=prompt_version,
            people=people,
        )
        if draft.ready
        else None
    )
    return SimulationOverview(
        draft=DraftInfo(
            content_hash=draft.content_hash, ready=draft.ready, blockers=draft.blockers
        ),
        mark=MARK,
        scenarios=[_info(s) for s in whole],
        nobody_works=picks is not None and picks.nobody,
        team_notes=people is not None and _team_noted(draft.document),
        short=None
        if offer is None
        else ShortTest(
            why_not=offer.why,
            base_version=offer.base_version,
            scenarios=[_info(s) for s in offer.scenarios],
            team_note=offer.team_note,
        ),
        latest_on_draft=_summary(on_draft[0], draft.content_hash) if on_draft else None,
        latest=_summary(latest[0], draft.content_hash) if latest else None,
        can_run=member.role in WRITERS,
        daily_cap_usd=float(daily_cap),
        spent_today_usd=float(await spent_today(session, business_id, window_seconds)),
    )


def _status(
    scenario: Scenario | None, result: Any | None, key: str, kind: str, ordinal: int
) -> ScenarioStatus:
    """A scenario with its result, if there is one. `scenario` is None when this code
    can no longer make the run's scenarios (a newer generator): the result alone."""
    info = (
        _info(scenario)
        if scenario is not None
        else ScenarioInfo(
            key=key, ordinal=ordinal, kind=kind, title=kind, subject=None, lines=[]
        )
    )
    if result is None:
        return ScenarioStatus(
            **info.model_dump(),
            state="pending",
            checks_passed=0,
            checks_total=0,
            safety_failed=False,
            cost_usd=0.0,
        )
    checks = result.checks
    return ScenarioStatus(
        **info.model_dump(),
        state="passed" if result.passed else "failed",
        checks_passed=sum(1 for c in checks if c["passed"]),
        checks_total=len(checks),
        safety_failed=any(c["safety"] and not c["passed"] for c in checks),
        cost_usd=float(result.cost_usd),
    )


_RESULTS = text(
    "select scenario_key, ordinal, kind, conversation_id, passed, checks, cost_usd "
    "from public.simulation_results where business_id = :b and run_id = :r "
    "order by ordinal"
)


async def _scenarios_of(
    session: AsyncSession, business_id: uuid.UUID, run: Any
) -> list[Scenario] | None:
    """The scenarios of the run, made again from its snapshot and clock, or None when
    this code cannot make the run's (another generator, or a name that holds a booking
    the draft does not offer)."""
    base: SnapshotDocument | None = None
    if (version := base_version_of(run.generator_version)) is not None:
        found = await base_id(session, business_id, version)
        if found is not None:
            base = (await get_pinned_snapshot(session, business_id, found)).document
    elif not is_full_name(run.generator_version):
        return None
    snapshot = await get_pinned_snapshot(session, business_id, run.snapshot_id)
    made = scenarios_of_run(
        run.generator_version, snapshot.document, run.clock_at, base
    )
    return made if made is not None and len(made) == run.scenario_count else None


async def get_run(
    session: AsyncSession, business_id: uuid.UUID, run_id: uuid.UUID
) -> RunDetail:
    """One run with every scenario: its result, or `pending`. Any member; `not_found`
    for a run that is nowhere or another business's."""
    await require_role(session, business_id, READERS)
    found = await _runs(session, business_id, run_id=run_id)
    if not found:
        raise _not_found()
    run = found[0]
    draft = await get_draft(session, business_id)
    results = {
        r.scenario_key: r
        for r in (
            await session.execute(_RESULTS, {"b": business_id, "r": run_id})
        ).all()
    }
    made = await _scenarios_of(session, business_id, run)
    if made is not None:
        rows = [_status(s, results.get(s.key), s.key, s.kind, s.ordinal) for s in made]
    else:
        rows = [
            _status(None, r, r.scenario_key, r.kind, r.ordinal)
            for r in results.values()
        ]
    return RunDetail(run=_summary(run, draft.content_hash), scenarios=rows)


async def get_scenario(
    session: AsyncSession, business_id: uuid.UUID, run_id: uuid.UUID, key: str
) -> ScenarioDetail:
    """One scenario of a run: its checks and its transcript. Any member; `not_found`
    for a key the run does not have, a run that is nowhere or another business's."""
    detail = await get_run(session, business_id, run_id)
    status = next((s for s in detail.scenarios if s.key == key), None)
    if status is None:
        raise _not_found()
    result = (
        await session.execute(
            text(
                "select conversation_id, checks from public.simulation_results "
                "where business_id = :b and run_id = :r and scenario_key = :k"
            ),
            {"b": business_id, "r": run_id, "k": key},
        )
    ).one_or_none()
    checks: list[CheckView] = []
    transcript: SimulationTranscript | None = None
    if result is not None:
        checks = [CheckView.model_validate(c) for c in result.checks]
        if result.conversation_id is not None:
            transcript = await read_simulation_chat(
                session, business_id, result.conversation_id
            )
    shown: list[WhatsappMessage] | None = None
    if transcript is not None and detail.run.mode == "whatsapp":
        (run,) = await _runs(session, business_id, run_id=run_id)
        draft = await get_pinned_snapshot(session, business_id, run.snapshot_id)
        shown = render_transcript(transcript.turns, languages_of(draft.document))
    return ScenarioDetail(
        run=detail.run,
        scenario=status,
        checks=checks,
        transcript=transcript,
        whatsapp=shown,
    )


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "Not found.")


def agent_prompt_version(*, receptionist_v2: bool) -> str:
    """The prompt version of the receptionist that answers (T344): a run stores it, and
    the publish gate counts only the runs of the one that is on."""
    return SIMPLE_PROMPT_VERSION if receptionist_v2 else PROMPT_VERSION


# --- the short test of a small change (T369) ----------------------------------------


@dataclass(frozen=True)
class ShortOffer:
    """Whether a draft may have a short test: `why` says why not (None: it may), and
    `scenarios` is what would be played, with the bookings chosen by the diary's team
    (`places`, for the run's name). `team_note` is `ShortTest`'s."""

    why: Why | None
    base_version: int | None = None
    scenarios: tuple[Scenario, ...] = ()
    places: tuple[Place, ...] = ()
    team_note: TeamNote | None = None


async def _stands(
    session: AsyncSession, business_id: uuid.UUID, run_id: uuid.UUID, name: str
) -> bool:
    """A full run whose name holds the team's choice (T387) counts only if its
    scenarios can be made again: a name is only a claim. Other names are not asked, and
    cost no read."""
    if not name.startswith(TEAM_PREFIX):
        return True
    (run,) = await _runs(session, business_id, run_id=run_id)
    return await _scenarios_of(session, business_id, run) is not None


async def _base(
    session: AsyncSession, business_id: uuid.UUID, prompt_version: str
) -> tuple[uuid.UUID, int] | Why:
    """The version a small change is counted from now, or why there is none."""
    rows = (
        await session.execute(
            _BASE,
            {
                "b": business_id,
                "stalled": STALLED_MINUTES,
                "short_mark": SHORT_MARK,
                "prompts": _prompts(prompt_version),
                "unbooked": PROMPT_VERSION,
                "mark": round(MARK * 100),
            },
        )
    ).all()
    newest = rows[0]
    if not newest.last_passed or (
        newest.newest_id is not None
        and not await _stands(
            session, business_id, newest.newest_id, newest.newest_name
        )
    ):
        # One still running with a failure stops a short test too, and is not yet "the
        # last full test did not pass" (T385).
        return Why.FULL_RUN_GOING if newest.going else Why.LAST_FULL_FAILED
    for row in rows:
        if row.outdated:
            # No older version instead: it was never the base while this one was.
            return Why.NO_FULL_PASS
        if row.id is not None and await _stands(
            session, business_id, row.run_id, row.run_name
        ):
            return (row.id, row.version)
    return Why.NO_FULL_PASS


async def short_offer(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    document: SnapshotDocument,
    content_hash: str,
    clock: datetime,
    prompt_version: str = PROMPT_VERSION,
    people: Sequence[PersonHours] | None = None,
) -> ShortOffer:
    """May this draft be published after a short test, and which scenarios would it
    play at this clock? `people`: the team's hours (`_people`). Any member."""
    await require_role(session, business_id, READERS)
    base = await _base(session, business_id, prompt_version)
    full = await _runs(
        session,
        business_id,
        content_hash=content_hash,
        prompt_version=prompt_version,
        finished_only=True,
        scope="full",
    )
    if full and full[0].outdated:
        # It decides nothing (`RunsReader`), and a short run is not enough after it.
        return ShortOffer(base if isinstance(base, Why) else Why.NO_FULL_PASS)
    decided = bool(full)
    if isinstance(base, Why):
        return ShortOffer(Why.FULL_RUN_DECIDES if decided else base)
    row, version = base
    before = (await get_pinned_snapshot(session, business_id, row)).document
    change = small_change(before, document)
    if decided and change is not NotSmall.NOTHING_CHANGED:
        return ShortOffer(Why.FULL_RUN_DECIDES, version)
    if isinstance(change, NotSmall):
        return ShortOffer(Why(change.value), version)
    picks = None if people is None else TeamPicks(people, document, clock)
    made = generate_short(before, document, change, clock, picks)
    if made is None:
        nobody = picks is not None and picks.nobody
        return ShortOffer(
            Why.NOBODY_WORKS_THEN if nobody else Why.NOT_TESTABLE, version
        )
    if any(s.kind == "booking_free" for s in made):
        # "Only a message while closed": she would refuse every booking, and rightly.
        try:
            outside_hours_refusal(document, clock)
        except ToolRefusal:
            return ShortOffer(Why.CLOSED_NOW, version)
    days = {f"booking_free.{day}" for day in (*change.weekdays, *change.dates)}
    noted = _team_noted(document) and any(s.key in days for s in made)
    return ShortOffer(
        None,
        version,
        tuple(made),
        places=() if picks is None else tuple(picks.places),
        team_note=None if not noted else "opening_hours" if picks is None else "diary",
    )


class RunsReader:
    """What the publish gate asks of the runs (`snapshots.gates.SimulationReader`),
    read in the caller's session, so Row-Level Security applies and any member reads.
    Runs on a snapshot row of the draft's hash count, a published row's included (a
    version that was published is also a draft of its hash), and only those made on the
    receptionist's current prompt version (an older one reads as stale, and so does one
    that is `outdated`, T386); a stalled
    run is never finished and so never passes (D7).

    THE LATEST FINISHED FULL RUN DECIDES when there is one, so a short pass never hides
    a full run that failed. One whose name holds a booking the draft does not offer
    (T387) counts for nothing, and no older run or short one takes its place. Else the
    latest finished short run counts (T369), if it still stands: its base is the base
    now, the change is still small against it, and its results are of exactly the
    scenarios that gives. All of it is computed here, from the stored documents, never
    believed from the run's row; a short run that does
    not stand is not a run of this draft."""

    def __init__(self, prompt_version: str = PROMPT_VERSION) -> None:
        self.prompt_version = prompt_version

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID, content_hash: str
    ) -> SimulationStanding:
        any_run = bool(await _runs(session, business_id, limit=1))
        # A run made on another version of her prompt says nothing of how she behaves
        # now: it is not a run of this draft as far as the gate goes (review R3).
        newest = await _runs(
            session,
            business_id,
            content_hash=content_hash,
            prompt_version=self.prompt_version,
        )
        latest = await _runs(
            session,
            business_id,
            content_hash=content_hash,
            prompt_version=self.prompt_version,
            finished_only=True,
            scope="full",
        )
        short = False
        running = bool(newest) and not (newest[0].is_finished or newest[0].is_stalled)
        if latest and (
            latest[0].outdated
            or not await _stands(
                session, business_id, latest[0].id, latest[0].generator_version
            )
        ):
            return SimulationStanding(any_run=any_run, on_draft=False, running=running)
        if not latest:
            latest = await self._standing_short(session, business_id, content_hash)
            short = bool(latest)
        if not latest:
            # A finished short run that does not stand says nothing of this draft.
            on_draft = bool(newest) and not newest[0].is_finished
            return SimulationStanding(
                any_run=any_run, on_draft=on_draft, running=running
            )
        run = latest[0]
        results = (
            await session.execute(_RESULTS, {"b": business_id, "r": run.id})
        ).all()
        return SimulationStanding(
            any_run=any_run,
            on_draft=True,
            running=running,
            finished=True,
            passed=run.passed,
            total=run.scenario_count,
            safety_failed=tuple(
                y.scenario_key
                for y in results
                if any(c["safety"] and not c["passed"] for c in y.checks)
            ),
            short=short,
            failed=tuple(y.scenario_key for y in results if not y.passed),
        )

    async def _standing_short(
        self, session: AsyncSession, business_id: uuid.UUID, content_hash: str
    ) -> list[Any]:
        """The latest finished short run on this draft, alone in a list, if it stands
        for it now; else none."""
        latest = await _runs(
            session,
            business_id,
            content_hash=content_hash,
            prompt_version=self.prompt_version,
            finished_only=True,
            scope="short",
        )
        if not latest or latest[0].outdated:
            return []
        run = latest[0]
        base = await _base(session, business_id, self.prompt_version)
        if isinstance(base, Why) or base[1] != base_version_of(run.generator_version):
            return []
        made = await _scenarios_of(session, business_id, run)
        if made is None:
            return []
        played = (
            await session.execute(_RESULTS, {"b": business_id, "r": run.id})
        ).all()
        if [(y.ordinal, y.scenario_key) for y in played] != [
            (s.ordinal, s.key) for s in made
        ]:
            return []
        return latest


async def start_run(
    session: AsyncSession,
    business_id: uuid.UUID,
    mode: Mode,
    *,
    queue: JobQueuePort | None,
    model_available: bool,
    clock: datetime,
    daily_cap: Decimal,
    window_seconds: int,
    prompt_version: str = PROMPT_VERSION,
    scope: Scope = "full",
    team: TeamHoursPort | None = None,
) -> RunSummary:
    """Start a simulation of the draft: every scenario, or (`scope` short, T369) the
    short test of a small change. See the module docstring. Raises, with nothing
    written: `not_found` (a stranger), `forbidden` (an operator or a viewer),
    503 `model_unavailable`, 409 `simulation_running`, 429 `simulation_cap_reached`,
    409 `simulation_not_ready` (the `document` gate; its reasons are the details. Or a
    short test that is not allowed: one detail at `short` with the reason),
    503 `unavailable` (the queue)."""
    await require_role(session, business_id, WRITERS)
    await session.execute(_LOCK, {"business": str(business_id)})
    if not model_available:
        raise AppError(
            ErrorCode.MODEL_UNAVAILABLE,
            503,
            "The receptionist's model is not available.",
        )
    unfinished = await _runs(session, business_id, limit=1)
    if unfinished and not (unfinished[0].is_finished or unfinished[0].is_stalled):
        raise AppError(
            ErrorCode.SIMULATION_RUNNING,
            409,
            "A simulation of this business is running.",
        )
    if await spent_today(session, business_id, window_seconds) >= daily_cap:
        raise AppError(
            ErrorCode.SIMULATION_CAP_REACHED,
            429,
            "The day's cost of simulations is reached.",
        )
    try:
        stored = await store_draft(session, business_id)
    except DraftNotReady as error:
        raise AppError(
            ErrorCode.SIMULATION_NOT_READY,
            409,
            "The draft cannot be simulated yet.",
            details=[
                ErrorDetail(loc=["draft"], msg="The draft is not ready.", type=code)
                for code in error.blockers
            ],
        ) from None
    snapshot = await get_pinned_snapshot(session, business_id, stored.snapshot_id)
    people = await _people(session, business_id, snapshot.document, clock, team)
    if scope == "short":
        offer = await short_offer(
            session,
            business_id,
            document=snapshot.document,
            content_hash=snapshot.content_hash,
            clock=clock,
            prompt_version=prompt_version,
            people=people,
        )
        if offer.why is not None or offer.base_version is None:
            raise AppError(
                ErrorCode.SIMULATION_NOT_READY,
                409,
                "This draft needs the full test.",
                details=[
                    ErrorDetail(
                        loc=["short"],
                        msg="A short test is not enough.",
                        type=(offer.why or Why.NO_FULL_PASS).value,
                    )
                ],
            )
        generator = short_generator(offer.base_version, offer.places)
        count = len(offer.scenarios)
    else:
        whole, picks = _full_test(snapshot.document, clock, people)
        generator = full_generator(() if picks is None else picks.places)
        count = len(whole)
    run_id = (
        await session.execute(
            text(
                "insert into public.simulation_runs (business_id, snapshot_id, mode, "
                "scenario_count, generator_version, prompt_version, clock_at) values "
                "(:b, :s, :mode, :count, :generator, :prompt, :clock) returning id"
            ),
            {
                "b": business_id,
                "s": stored.snapshot_id,
                "mode": mode,
                "count": count,
                "generator": generator,
                "prompt": _played_on(prompt_version, snapshot.document),
                "clock": clock,
            },
        )
    ).scalar_one()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.SIMULATION_RUN_STARTED,
        target_type=AuditTarget.SIMULATION_RUN,
        target_id=run_id,
        payload={
            "mode": mode,
            "scenario_count": count,
            "version": stored.version,
            "draft": stored.version is None,
            "generator_version": generator,
        },
    )
    if queue is None:
        raise _unavailable()
    try:
        await enqueue_from_user_transaction(
            queue,
            session,
            SIMULATION_SCENARIO,
            business_id=business_id,
            payload=ScenarioPayload(run_id=run_id, index=1),
        )
    except JobQueueUnavailable:
        raise _unavailable() from None
    return _summary(
        (await _runs(session, business_id, run_id=run_id))[0], snapshot.content_hash
    )


def _unavailable() -> AppError:
    return AppError(
        ErrorCode.UNAVAILABLE, 503, "The job queue is not available right now."
    )
