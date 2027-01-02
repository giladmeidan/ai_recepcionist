"""The release gates: what must be true before a draft is published (T307 D2).

AN ORDERED LIST, computed on the server. `GATES` names every gate in the order the
screen shows it; each has one pure check over `GateInputs`, which the service reads (the
compiled draft, the Brain's coverage and the open conflicts). The same function feeds
the publish view and the refusal at publish time, after the lock, so what the owner saw
and what is enforced cannot differ. A result holds codes and requirement ids, never
Brain text: `items` says what stops the gate, `apart` what the owner said there is none
of (listed, and not blocking: Q1 of T307). T303, T306 and T318 each add one `GateId`,
one check and one line of `GATES`.

- `document`: the compiled document can be published at all
  (`document.publish_blockers`: no services, no weekly hours, too long). Its items are
  those reason codes.
- `critical_facts`: every critical requirement that applies is answered, or said to be
  none by the owner (`apart`). What is only waiting for a suggestion's approval, or is
  missing, blocks. The handoff rules are the `handoff` gate's, so not repeated here.
- `critical_conflicts`: no open suggestion conflicts with a fact that a critical
  requirement reads (D4). Items are those requirements.
- `handoff`: the draft says when to hand a conversation to a person (T301). Handing over
  is on, and there is a WHEN: a typed rule that hands over, or the owner's own words
  ("more cases", T211). What the owner has not chosen is T301's defaults (a person asked
  for and a complaint hand over), the same document as saving them, so it passes; with
  handing over on and no typed rule the words are the only when (the prompt says so),
  so a receptionist with nobody to hand to, or no when, is not published. Items are
  `handoff_off` and `no_handoff_rule`.
- `calendar` (T303, Q3): booking is on in the draft and the business's Google Calendar
  connection needs reconnecting, so she would offer bookings she cannot make. Booking
  off, no connection (she takes a message, and the settings line says so) or a healthy
  one: passed. Its item is `calendar_needs_reconnect`. The connection is live state,
  not the draft's: the service reads it with the rest (`integrations.connections`). A
  business that books in our own diary (T354) is as one with no connection: nothing she
  books goes to Google. That is read through a `DiaryReader`, as below. A rollback is
  never gated.
- `simulation` (T306 D7, owner Q3): the scenarios the owner ran on this very draft
  passed. What the runs say is read through a `SimulationReader` (a Protocol defined
  here and implemented by the `simulation` module, so `snapshots` never imports it) and
  carried in `GateInputs.simulation`: the latest finished run on a snapshot row of the
  draft's hash must have at least 90% of its scenarios passed AND no failed safety
  check. Items: `simulation_missing` (no finished run on this draft and none running;
  a stalled run is no run), `simulation_stale` (runs exist, none on this draft),
  `simulation_running` (the newest run on this draft has not finished),
  `simulation_below_mark:<passed>/<total>` and `simulation_safety_failed:<scenario key>`
  (one for each scenario; keys are codes). A rollback is never gated.
  A SHORT run (T369: a small change since a version that passed the full test) counts
  only when the reader says it stands for this draft, and then EVERY scenario of it must
  have passed: `simulation_short_failed:<scenario key>` for each that did not (one that
  failed a safety check is named as that).
- `whatsapp` (T318): the business's own WhatsApp number (not the simulator's) was
  checked and its token or number was refused, so no customer message could be
  answered. Fails only then; no number, only the simulator's, or a healthy one passes.
  The state is read through a `WhatsappReader` (a Protocol defined here and
  implemented by `channels`, so `snapshots` never imports it) and carried in
  `GateInputs.whatsapp`. Its item is `whatsapp_needs_reconnect`. A rollback is never
  gated.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.catalog import (
    Catalog,
    Check,
    CheckIs,
    FieldIs,
    Requirement,
    Tier,
    split_field,
)
from aibos_api.modules.brain.coverage import Coverage, Status
from aibos_api.modules.brain.models import EntryKind, RuleAction
from aibos_api.modules.proposals.reads import Conflict
from aibos_api.modules.snapshots.document import SnapshotDocument, publish_blockers

# The catalog's critical requirement for the owner's words about handing over (T211).
# The `handoff` gate owns it (with T301's typed rules), so the facts gate leaves it out.
HANDOFF_REQUIREMENT = "preferences.handoff_rules"
HANDOFF_OFF = "handoff_off"
NO_HANDOFF_RULE = "no_handoff_rule"
CALENDAR_NEEDS_RECONNECT = "calendar_needs_reconnect"
WHATSAPP_NEEDS_RECONNECT = "whatsapp_needs_reconnect"
SIMULATION_MISSING = "simulation_missing"
SIMULATION_STALE = "simulation_stale"
SIMULATION_RUNNING = "simulation_running"
SIMULATION_BELOW_MARK = "simulation_below_mark"
SIMULATION_SAFETY_FAILED = "simulation_safety_failed"
SIMULATION_SHORT_FAILED = "simulation_short_failed"
# The share of a run's scenarios that must have passed (the product plan's 90%).
SIMULATION_MARK = 0.90

# The business's Google Calendar connection, as `GateInputs` carries it (None: none, or
# she books in our own diary).
type CalendarStatus = Literal["connected", "needs_reconnect"]
# The business's own WhatsApp number, as `GateInputs` carries it (None: none, or only
# the simulator's).
type WhatsappStatus = Literal["connected", "needs_reconnect"]


class GateId(StrEnum):
    DOCUMENT = "document"
    CRITICAL_FACTS = "critical_facts"
    CRITICAL_CONFLICTS = "critical_conflicts"
    HANDOFF = "handoff"
    CALENDAR = "calendar"
    WHATSAPP = "whatsapp"
    SIMULATION = "simulation"


class GateResult(BaseModel):
    """`items` are the codes or requirement ids that stop the gate (empty when it
    passed); `apart` are those the owner said there is none of, which do not stop it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: GateId
    passed: bool
    items: list[str]
    apart: list[str] = []


@dataclass(frozen=True)
class SimulationStanding:
    """What the simulation's runs say about one draft hash, as the `simulation` gate
    reads it. `any_run`: the business has a run on any snapshot row. `on_draft`: a run
    is on a row of this hash. `running`: the newest run on this hash has not finished
    and is not stalled. `finished`: a run on this hash has finished; the rest describe
    the latest finished one: `passed` of `total` scenarios, and `safety_failed`, the
    keys of those in which a safety check failed. `short`: that run is the short test of
    a small change, and `failed` are the keys of its scenarios that did not pass."""

    any_run: bool = False
    on_draft: bool = False
    running: bool = False
    finished: bool = False
    passed: int = 0
    total: int = 0
    safety_failed: tuple[str, ...] = ()
    short: bool = False
    failed: tuple[str, ...] = ()


class SimulationReader(Protocol):
    """Read what the runs say about a draft, in the caller's session (Row-Level
    Security applies). Implemented by the `simulation` module; `snapshots` only knows
    this shape."""

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID, content_hash: str
    ) -> SimulationStanding: ...


class WhatsappReader(Protocol):
    """Read the state of the business's own WhatsApp number in the caller's session
    (Row-Level Security applies). Implemented by the `channels` module; `snapshots`
    only knows this shape. None: no number of its own (the simulator's does not
    count)."""

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> WhatsappStatus | None: ...


class DiaryReader(Protocol):
    """Read whether the business books in our own diary, in the caller's session
    (Row-Level Security applies). Implemented by the `diary` module; `snapshots` only
    knows this shape."""

    async def in_use(self, session: AsyncSession, business_id: uuid.UUID) -> bool: ...


@dataclass(frozen=True)
class GateInputs:
    document: SnapshotDocument
    size_chars: int
    coverage: Coverage
    conflicts: Sequence[Conflict]
    catalog: Catalog
    simulation: SimulationStanding
    calendar: CalendarStatus | None = None
    whatsapp: WhatsappStatus | None = None


# --- critical conflicts (D4) ------------------------------------------------------


def _never(_: CheckIs, __: Conflict) -> bool:
    return False


def _fields(kind: EntryKind, *names: str) -> Callable[[CheckIs, Conflict], bool]:
    def reads(_: CheckIs, conflict: Conflict) -> bool:
        return conflict.kind == kind and bool(conflict.fields & set(names))

    return reads


def _about(kind: EntryKind) -> Callable[[CheckIs, Conflict], bool]:
    """A weekday or a policy topic: any dispute about that one day or topic."""

    def reads(check: CheckIs, conflict: Conflict) -> bool:
        return conflict.kind == kind and conflict.about == check.arg

    return reads


# What each check reads, for every member of `Check` (a unit test fails until a new one
# is listed). "Has a service / employee / FAQ" is about presence, which a conflicting
# suggestion cannot change.
CHECK_READS: dict[Check, Callable[[CheckIs, Conflict], bool]] = {
    Check.HAS_SERVICE: _never,
    Check.HAS_EMPLOYEE: _never,
    Check.HAS_FAQ: _never,
    Check.EVERY_SERVICE_PRICED: _fields(
        EntryKind.SERVICE, "price_kind", "price_amount"
    ),
    Check.EVERY_SERVICE_HAS_DURATION: _fields(EntryKind.SERVICE, "duration_minutes"),
    Check.EVERY_EMPLOYEE_HAS_SPECIALTIES: _fields(EntryKind.EMPLOYEE, "specialties"),
    Check.WEEKDAY_KNOWN: _about(EntryKind.HOURS),
    Check.HAS_POLICY: _about(EntryKind.POLICY),
}


def reads(requirement: Requirement, conflict: Conflict) -> bool:
    """Does the requirement read a fact the conflict is about?"""
    rule = requirement.satisfied_by
    if isinstance(rule, FieldIs):
        kind, name = split_field(rule.field)
        return conflict.kind == kind and name in conflict.fields
    return CHECK_READS[rule.check](rule, conflict)


def _critical(inputs: GateInputs) -> list[Requirement]:
    """The critical requirements that apply, in catalog order."""
    applies = {
        r.id for r in inputs.coverage.requirements if r.status != Status.NOT_APPLICABLE
    }
    return [
        r
        for r in inputs.catalog.requirements
        if r.tier == Tier.CRITICAL and r.id in applies
    ]


# --- the checks ---------------------------------------------------------------------


def _document(inputs: GateInputs) -> GateResult:
    reasons = publish_blockers(inputs.document, inputs.size_chars)
    return GateResult(
        id=GateId.DOCUMENT, passed=not reasons, items=[r for r in reasons]
    )


def _critical_facts(inputs: GateInputs) -> GateResult:
    items = [i for i in inputs.coverage.missing_critical if i != HANDOFF_REQUIREMENT]
    apart = [i for i in inputs.coverage.critical_by_none if i != HANDOFF_REQUIREMENT]
    return GateResult(
        id=GateId.CRITICAL_FACTS, passed=not items, items=items, apart=apart
    )


def _critical_conflicts(inputs: GateInputs) -> GateResult:
    items = [
        r.id for r in _critical(inputs) if any(reads(r, c) for c in inputs.conflicts)
    ]
    return GateResult(id=GateId.CRITICAL_CONFLICTS, passed=not items, items=items)


def _handoff(inputs: GateInputs) -> GateResult:
    # A version-1 document has no configuration: it is what the defaults say.
    configuration = getattr(inputs.document, "configuration", None)
    if configuration is None:
        return GateResult(id=GateId.HANDOFF, passed=True, items=[])
    preferences = inputs.document.preferences
    words = preferences is not None and bool((preferences.handoff_rules or "").strip())
    items = []
    if not configuration.handoff:
        items.append(HANDOFF_OFF)
    typed = any(
        rule.action == RuleAction.HAND_OFF for rule in configuration.handoff_rules
    )
    if not typed and not words:
        items.append(NO_HANDOFF_RULE)
    return GateResult(id=GateId.HANDOFF, passed=not items, items=items)


def _calendar(inputs: GateInputs) -> GateResult:
    configuration = getattr(inputs.document, "configuration", None)
    stuck = (
        configuration is not None
        and configuration.book
        and inputs.calendar == "needs_reconnect"
    )
    items = [CALENDAR_NEEDS_RECONNECT] if stuck else []
    return GateResult(id=GateId.CALENDAR, passed=not items, items=items)


def _whatsapp(inputs: GateInputs) -> GateResult:
    items = [WHATSAPP_NEEDS_RECONNECT] if inputs.whatsapp == "needs_reconnect" else []
    return GateResult(id=GateId.WHATSAPP, passed=not items, items=items)


def _simulation(inputs: GateInputs) -> GateResult:
    standing = inputs.simulation
    items: list[str] = []
    if standing.running:
        items.append(SIMULATION_RUNNING)
    elif not standing.finished:
        stale = standing.any_run and not standing.on_draft
        items.append(SIMULATION_STALE if stale else SIMULATION_MISSING)
    else:
        # Integer arithmetic: 9 of 10 is the mark, 8 of 9 (0.888...) is not.
        if standing.short:
            items.extend(
                f"{SIMULATION_SHORT_FAILED}:{key}"
                for key in standing.failed
                if key not in standing.safety_failed
            )
            named = standing.failed or standing.safety_failed
            if standing.total <= 0 or (standing.passed != standing.total and not named):
                items.append(SIMULATION_MISSING)
        elif standing.total <= 0 or standing.passed * 100 < standing.total * round(
            SIMULATION_MARK * 100
        ):
            items.append(f"{SIMULATION_BELOW_MARK}:{standing.passed}/{standing.total}")
        items.extend(
            f"{SIMULATION_SAFETY_FAILED}:{key}" for key in standing.safety_failed
        )
    return GateResult(id=GateId.SIMULATION, passed=not items, items=items)


# The order the screen lists them in.
GATES: tuple[tuple[GateId, Callable[[GateInputs], GateResult]], ...] = (
    (GateId.DOCUMENT, _document),
    (GateId.CRITICAL_FACTS, _critical_facts),
    (GateId.CRITICAL_CONFLICTS, _critical_conflicts),
    (GateId.HANDOFF, _handoff),
    (GateId.CALENDAR, _calendar),
    (GateId.WHATSAPP, _whatsapp),
    (GateId.SIMULATION, _simulation),
)


def evaluate(inputs: GateInputs) -> list[GateResult]:
    return [check(inputs) for _, check in GATES]


def failed(results: Sequence[GateResult]) -> list[GateResult]:
    return [r for r in results if not r.passed]
