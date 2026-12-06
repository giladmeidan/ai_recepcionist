"""What the requirement catalog says about one Brain: `coverage` (T203, D1). Pure: no
SQL, no clock, nothing stored. It feeds the readiness meter, "עדיין חסר", the publish
warning and the next question's candidates, and is computed again every time.

ITS INPUTS. The Brain as read; what the owner said there is none of (`OwnerSaidNone`,
the rows of the "owner said none" table); the open suggestions (`OpenSuggestion`, the
waiting `proposals` rows, which `brain` may not import, so the caller maps them); and
the catalog. A caller that has an onboarding session adds the requirements the owner
skipped and whether the owner has a website or business documents.

ONE REQUIREMENT'S STATUS, the first that holds:

1. `not_applicable`: a dependency does not apply, or (its dependencies met) its
   `applies_if` is false. It leaves every count.
2. Its own status from the data: `answered` (a value), `none` (no value, the owner
   said none: a value always beats a none), `waiting` (an open suggestion would answer
   it) or `missing`.
3. A `missing` one whose dependency is not yet answered or none is hidden: still
   `missing` and counted, but `blocked_by` names the dependencies and it is never a
   candidate. ("How long is each treatment" waits for "which treatments".)

A requirement over every entry of a list ("every service has a price") is about each
entry: each has its value, a none for that entry, or a none for the whole field
(`entry_id` null); an open suggestion about the entry (`entry_id`) makes it wait. With
no entry at all it is `missing`, never true of nothing.

WHICH NONE COVERS WHAT: a field of a one-row entry, `(kind, field, null)`; "has a
service / employee / FAQ", `(kind, null, null)` (the whole section); "every entry has
X", `(kind, X, entry id)` or `(kind, X, null)`. A weekday is open or closed, a policy
is a statement ("אין מקדמה") and a price is an amount or "on consultation", so nothing
is a none for those (a price none given here is ignored).

READINESS is answered or none over every requirement that applies, also per group
(decision 10). CANDIDATES are the `missing` ones that are not hidden, ranked: first
those of a group the owner just talked about (`follow_up`: a service just named, so
its price; T203's first eval run), then the rest; when the owner has a source, those a
source usually answers after them; those the owner skipped last of all; within each,
critical before useful, then catalog order. Waiting ones are never asked
(decision 6). Filtering by the onboarding state is the caller's.
"""

import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from aibos_api.modules.brain.catalog import (
    Catalog,
    Check,
    CheckIs,
    FieldEquals,
    FieldIs,
    Predicate,
    Requirement,
    Tier,
    split_field,
)
from aibos_api.modules.brain.models import Brain, Entry, EntryKind


@dataclass(frozen=True)
class OwnerSaidNone:
    """The owner said there is none. `field` None: the whole section; `entry_id` None:
    not about one entry (always None for the one-row kinds and a section)."""

    kind: EntryKind
    field: str | None
    entry_id: uuid.UUID | None


@dataclass(frozen=True)
class OpenSuggestion:
    """An open suggestion as coverage reads it: its kind, the entry it is about now
    (None: a new one, or a one-row kind) and the fields it states, in JSON form."""

    kind: EntryKind
    entry_id: uuid.UUID | None
    fields: Mapping[str, Any] = field(hash=False)


class Status(StrEnum):
    ANSWERED = "answered"
    NONE = "none"
    WAITING = "waiting"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"


DONE = frozenset({Status.ANSWERED, Status.NONE})


@dataclass(frozen=True)
class RequirementCoverage:
    id: str
    tier: Tier
    group: str
    status: Status
    blocked_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class GroupCoverage:
    group: str
    done: int
    total: int


@dataclass(frozen=True)
class Coverage:
    """`requirements` and `groups` in catalog order; `candidates` ranked."""

    requirements: tuple[RequirementCoverage, ...]
    groups: tuple[GroupCoverage, ...]
    candidates: tuple[str, ...]

    @property
    def done(self) -> int:
        return sum(g.done for g in self.groups)

    @property
    def total(self) -> int:
        return sum(g.total for g in self.groups)

    @property
    def percent(self) -> int:
        """Rounded down, so 100 means every requirement that applies is done."""
        return 100 if self.total == 0 else self.done * 100 // self.total

    @property
    def critical_by_none(self) -> tuple[str, ...]:
        """Critical requirements that are done because the owner said there is none,
        not by a value (wholly, or for some entries): the publish warning lists them
        as "you said there is none" (T203 fix pass; decision 10 still counts them)."""
        return tuple(
            r.id
            for r in self.requirements
            if r.tier == Tier.CRITICAL and r.status == Status.NONE
        )

    @property
    def missing_critical(self) -> tuple[str, ...]:
        """What the publish warning lists: critical, applies, not answered or none."""
        return tuple(
            r.id
            for r in self.requirements
            if r.tier == Tier.CRITICAL and r.status in (Status.MISSING, Status.WAITING)
        )


@dataclass(frozen=True)
class _Facts:
    brain: Brain
    nones: frozenset[OwnerSaidNone]
    suggestions: tuple[OpenSuggestion, ...]

    def none(self, kind: EntryKind, name: str | None, entry: uuid.UUID | None) -> bool:
        return OwnerSaidNone(kind, name, entry) in self.nones

    def suggested(
        self, kind: EntryKind, about: Callable[[OpenSuggestion], bool]
    ) -> bool:
        return any(s.kind == kind and about(s) for s in self.suggestions)


def _one_row(brain: Brain, kind: EntryKind) -> Entry | None:
    return brain.location if kind == EntryKind.LOCATION else brain.preferences


def _entries(brain: Brain, kind: EntryKind) -> Sequence[Entry]:
    lists: dict[EntryKind, Sequence[Entry]] = {
        EntryKind.SERVICE: brain.services,
        EntryKind.EMPLOYEE: brain.employees,
        EntryKind.FAQ: brain.faqs,
    }
    return lists[kind]


def _field_status(facts: _Facts, path: str) -> Status:
    kind, name = split_field(path)
    entry = _one_row(facts.brain, kind)
    if entry is not None and getattr(entry, name) is not None:
        return Status.ANSWERED
    if facts.none(kind, name, None):
        return Status.NONE
    if facts.suggested(kind, lambda s: s.fields.get(name) is not None):
        return Status.WAITING
    return Status.MISSING


def _section_status(facts: _Facts, kind: EntryKind) -> Status:
    if _entries(facts.brain, kind):
        return Status.ANSWERED
    if facts.none(kind, None, None):
        return Status.NONE
    if facts.suggested(kind, lambda s: True):
        return Status.WAITING
    return Status.MISSING


def _every_status(
    facts: _Facts, kind: EntryKind, name: str, *, none_counts: bool = True
) -> Status:
    entries = _entries(facts.brain, kind)
    if not entries:
        return Status.MISSING
    each: list[Status] = []
    for entry in entries:
        entry_id = getattr(entry, "id", None)  # every list kind has one
        if getattr(entry, name) is not None:
            each.append(Status.ANSWERED)
        elif none_counts and (
            facts.none(kind, name, entry_id) or facts.none(kind, name, None)
        ):
            each.append(Status.NONE)
        elif any(
            s.kind == kind and s.entry_id == entry_id and s.fields.get(name) is not None
            for s in facts.suggestions
        ):
            each.append(Status.WAITING)
        else:
            each.append(Status.MISSING)
    for status in (Status.MISSING, Status.WAITING, Status.NONE):
        if status in each:
            return status
    return Status.ANSWERED


def _keyed_status(facts: _Facts, kind: EntryKind, key: str, value: Any) -> Status:
    """A weekday or a policy topic: a row of it, else an open suggestion of it."""
    rows: Sequence[Entry] = (
        facts.brain.hours if kind == EntryKind.HOURS else facts.brain.policies
    )
    if any(getattr(row, key) == value for row in rows):
        return Status.ANSWERED
    if facts.suggested(kind, lambda s: s.fields.get(key) == value):
        return Status.WAITING
    return Status.MISSING


def _check_status(facts: _Facts, check: CheckIs) -> Status:
    match check.check:
        case Check.HAS_SERVICE:
            return _section_status(facts, EntryKind.SERVICE)
        case Check.HAS_EMPLOYEE:
            return _section_status(facts, EntryKind.EMPLOYEE)
        case Check.HAS_FAQ:
            return _section_status(facts, EntryKind.FAQ)
        case Check.EVERY_SERVICE_PRICED:
            # A price is an amount or "on consultation", never "none".
            return _every_status(
                facts, EntryKind.SERVICE, "price_kind", none_counts=False
            )
        case Check.EVERY_SERVICE_HAS_DURATION:
            return _every_status(facts, EntryKind.SERVICE, "duration_minutes")
        case Check.EVERY_EMPLOYEE_HAS_SPECIALTIES:
            return _every_status(facts, EntryKind.EMPLOYEE, "specialties")
        case Check.WEEKDAY_KNOWN:
            return _keyed_status(facts, EntryKind.HOURS, "weekday", check.arg)
        case Check.HAS_POLICY:
            return _keyed_status(facts, EntryKind.POLICY, "topic", check.arg)


def _applies(brain: Brain, requirement: Requirement) -> bool:
    rule = requirement.applies_if
    if rule is None:
        return True
    if isinstance(rule, FieldEquals):
        kind, name = split_field(rule.field)
        entry = _one_row(brain, kind)
        return entry is not None and bool(
            entry.model_dump(mode="json")[name] == rule.equals
        )
    match rule.predicate:
        case Predicate.HAS_SERVICE:
            return bool(brain.services)
        case Predicate.HAS_EMPLOYEE:
            return bool(brain.employees)


def _own_status(facts: _Facts, requirement: Requirement) -> Status:
    rule = requirement.satisfied_by
    if isinstance(rule, FieldIs):
        return _field_status(facts, rule.field)
    return _check_status(facts, rule)


def coverage(
    brain: Brain,
    nones: Iterable[OwnerSaidNone],
    open_suggestions: Iterable[OpenSuggestion],
    catalog: Catalog,
    *,
    skipped: frozenset[str] = frozenset(),
    holds_back_sources: bool = False,
    follow_up: frozenset[str] = frozenset(),
) -> Coverage:
    """See the module's docstring. The order of `nones` and `open_suggestions` does
    not matter. `follow_up` names groups the owner just talked about: their
    candidates come first (a service just named, then its price)."""
    facts = _Facts(brain, frozenset(nones), tuple(open_suggestions))
    found: dict[str, RequirementCoverage] = {}

    def of(requirement: Requirement) -> RequirementCoverage:
        # The catalog refuses a cycle, so this recursion ends.
        if requirement.id in found:
            return found[requirement.id]
        dependencies = [of(catalog.requirement(d)) for d in requirement.depends_on]
        status = _own_status(facts, requirement)
        blocked: tuple[str, ...] = ()
        if any(d.status == Status.NOT_APPLICABLE for d in dependencies):
            status = Status.NOT_APPLICABLE
        else:
            unmet = tuple(d.id for d in dependencies if d.status not in DONE)
            if unmet and status == Status.MISSING:
                blocked = unmet
            elif not unmet and not _applies(brain, requirement):
                status = Status.NOT_APPLICABLE
        result = RequirementCoverage(
            requirement.id, requirement.tier, requirement.group, status, blocked
        )
        found[requirement.id] = result
        return result

    requirements = tuple(of(r) for r in catalog.requirements)
    groups = tuple(
        GroupCoverage(
            g.id,
            done=sum(1 for r in requirements if r.group == g.id and r.status in DONE),
            total=sum(
                1
                for r in requirements
                if r.group == g.id and r.status != Status.NOT_APPLICABLE
            ),
        )
        for g in catalog.groups
    )

    def rank(index: int) -> tuple[int, int, int]:
        requirement = catalog.requirements[index]
        if requirement.id in skipped:
            later = 3
        elif requirement.group in follow_up:
            later = 0
        elif holds_back_sources and requirement.source_usually_answers:
            later = 2
        else:
            later = 1
        return (later, 0 if requirement.tier == Tier.CRITICAL else 1, index)

    asked = [
        i
        for i, r in enumerate(requirements)
        if r.status == Status.MISSING and not r.blocked_by
    ]
    candidates = tuple(requirements[i].id for i in sorted(asked, key=rank))
    return Coverage(requirements, groups, candidates)
