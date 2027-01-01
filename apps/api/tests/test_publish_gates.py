"""The release gates (T307 D2, D4, D5), pure: each gate on its own, the conflict mapping
and the conflicts `proposals.reads` finds. Built in memory; what the routes do with them
is `tests/integration/test_publish_view.py`."""

import datetime
import json
import uuid
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.catalog import Check, salon_catalog
from aibos_api.modules.brain.coverage import (
    OpenSuggestion,
    OwnerSaidNone,
    coverage,
)
from aibos_api.modules.brain.models import (
    Brain,
    ConfigurationEntry,
    EntryKind,
    HoursEntry,
    PolicyEntry,
    PriceKind,
    ServiceEntry,
    Source,
)
from aibos_api.modules.identity.businesses import Category
from aibos_api.modules.proposals.reads import Conflict, conflicts_of
from aibos_api.modules.proposals.rules import KnownEntries, Suggested
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.document import BusinessFacts
from aibos_api.modules.snapshots.gates import (
    CALENDAR_NEEDS_RECONNECT,
    CHECK_READS,
    GATES,
    HANDOFF_OFF,
    NO_HANDOFF_RULE,
    SIMULATION_BELOW_MARK,
    SIMULATION_MISSING,
    SIMULATION_RUNNING,
    SIMULATION_SAFETY_FAILED,
    SIMULATION_STALE,
    WHATSAPP_NEEDS_RECONNECT,
    CalendarStatus,
    GateId,
    GateInputs,
    GateResult,
    SimulationStanding,
    WhatsappStatus,
    evaluate,
    failed,
)
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[3]
STAMP = datetime.datetime(2026, 12, 5, 9, 0, tzinfo=datetime.UTC)
BUSINESS = uuid.UUID("00000000-0000-4000-8000-000000000001")
CATALOG = salon_catalog()
FACTS = BusinessFacts(
    name="Salon", category=Category.HAIR_SALON, time_zone="Asia/Jerusalem"
)


# What the runs say about a draft whose latest finished run passed every scenario.
PASSED = SimulationStanding(
    any_run=True, on_draft=True, finished=True, passed=10, total=10
)


def keyed(**fields: Any) -> dict[str, Any]:
    return {"id": uuid.uuid4(), "source": "owner", "updated_at": STAMP, **fields}


def complete() -> Brain:
    """The demo salon with the one price its unpriced service lacks: every critical
    requirement answered."""
    demo = json.loads(
        (ROOT / "packages/domain-schemas/demo-salon.he.json").read_text("utf-8")
    )
    services = [
        {**s, "price_kind": s.get("price_kind") or "on_consultation"}
        for s in demo["services"]
    ]
    return Brain.model_validate(
        {
            "business_id": BUSINESS,
            "location": {"source": "owner", "updated_at": STAMP, **demo["location"]},
            "hours": [keyed(**h) for h in demo["hours"]],
            "services": [keyed(**s) for s in services],
            "employees": [keyed(**e) for e in demo["employees"]],
            "policies": [keyed(**p) for p in demo["policies"]],
            "faqs": [keyed(**f) for f in demo["faqs"]],
            "preferences": {
                "source": "owner",
                "updated_at": STAMP,
                **demo["preferences"],
            },
        }
    )


def gates_of(
    brain: Brain,
    *,
    nones: tuple[OwnerSaidNone, ...] = (),
    waiting: tuple[OpenSuggestion, ...] = (),
    conflicts: tuple[Conflict, ...] = (),
    calendar: CalendarStatus | None = None,
    whatsapp: WhatsappStatus | None = None,
    simulation: SimulationStanding = PASSED,
) -> dict[GateId, GateResult]:
    compiled = compile_document(FACTS, brain)
    found = coverage(brain, nones, waiting, CATALOG)
    results = evaluate(
        GateInputs(
            compiled.document,
            compiled.size_chars,
            found,
            conflicts,
            CATALOG,
            simulation,
            calendar=calendar,
            whatsapp=whatsapp,
        )
    )
    return {r.id: r for r in results}


def test_a_complete_brain_passes_every_gate() -> None:
    results = gates_of(complete())
    assert [g for g, _ in GATES] == list(GateId) == list(results)
    assert failed(list(results.values())) == []
    assert all(r.items == [] and r.apart == [] for r in results.values())


def test_critical_facts_names_what_is_missing_or_only_waiting() -> None:
    brain = complete().model_copy(
        update={"hours": [h for h in complete().hours if h.weekday != 2]}
    )
    gap = gates_of(brain)[GateId.CRITICAL_FACTS]
    assert (gap.passed, gap.items) == (False, ["hours.tuesday"])
    # A suggestion that would answer it is not an answer: it still blocks.
    waiting = OpenSuggestion(EntryKind.HOURS, None, {"weekday": 2, "is_closed": True})
    still = gates_of(brain, waiting=(waiting,))[GateId.CRITICAL_FACTS]
    assert (still.passed, still.items) == (False, ["hours.tuesday"])


def test_a_critical_fact_said_to_be_none_passes_and_is_listed_apart() -> None:
    base = complete()
    no_phone = base.model_copy(
        update={"location": base.location.model_copy(update={"phone": None})}  # type: ignore[union-attr]
    )
    said = OwnerSaidNone(EntryKind.LOCATION, "phone", None)
    result = gates_of(no_phone, nones=(said,))[GateId.CRITICAL_FACTS]
    assert (result.passed, result.items, result.apart) == (
        True,
        [],
        ["location.phone"],
    )
    unsaid = gates_of(no_phone)[GateId.CRITICAL_FACTS]
    assert (unsaid.passed, unsaid.items) == (False, ["location.phone"])


def with_configuration(*, words: str | None, **fields: Any) -> Brain:
    """The demo salon with a chosen configuration and the owner's words for handing over
    (None: no words)."""
    base = complete()
    stored = ConfigurationEntry(source=Source.OWNER, updated_at=STAMP, **fields)
    preferences = base.preferences.model_copy(  # type: ignore[union-attr]
        update={"handoff_rules": words}
    )
    return base.model_copy(update={"configuration": stored, "preferences": preferences})


def test_the_handoff_gate_passes_on_the_defaults_with_or_without_the_words() -> None:
    # Nothing chosen is T301's defaults (a person asked for, a complaint: hand over).
    assert gates_of(complete())[GateId.HANDOFF].passed
    for words in (None, "   "):
        brain = with_configuration(words=words)
        assert gates_of(brain)[GateId.HANDOFF].passed, words


def test_the_handoff_gate_needs_handing_over_on_and_a_when_to_do_it() -> None:
    only_messages = [
        {"condition": "complaint", "action": "take_message"},
        {"condition": "unknown_answer", "action": "take_message"},
    ]
    words = "מעבירים כשמבקשים"
    cases: dict[str, tuple[dict[str, Any], str | None, list[str]]] = {
        "no rule, no words": ({"handoff_rules": []}, None, [NO_HANDOFF_RULE]),
        "rules that only take a message": (
            {"handoff_rules": only_messages},
            "  ",
            [NO_HANDOFF_RULE],
        ),
        "no typed rule but the owner's words": ({"handoff_rules": []}, words, []),
        "switched off": ({"handoff": False}, words, [HANDOFF_OFF]),
        "off and no when": (
            {"handoff": False, "handoff_rules": []},
            None,
            [HANDOFF_OFF, NO_HANDOFF_RULE],
        ),
    }
    for name, (fields, text, items) in cases.items():
        results = gates_of(with_configuration(words=text, **fields))
        found = results[GateId.HANDOFF]
        assert (found.passed, found.items) == (not items, items), name
        # The facts gate is not the one that stops it: the words' requirement is the
        # handoff gate's, blocking or listed apart there.
        assert results[GateId.CRITICAL_FACTS].passed, name
    said = OwnerSaidNone(EntryKind.PREFERENCES, "handoff_rules", None)
    brain = with_configuration(words=None, handoff_rules=[])
    results = gates_of(brain, nones=(said,))
    assert not results[GateId.HANDOFF].passed  # a none is not a when
    assert results[GateId.CRITICAL_FACTS].apart == []


def test_the_calendar_gate_fails_only_when_booking_on_meets_a_reconnect() -> None:
    booking = with_configuration(words=None, book=True)
    no_booking = with_configuration(words=None, book=False)
    cases: dict[str, tuple[Brain, CalendarStatus | None, list[str]]] = {
        "booking on, reconnect": (
            booking,
            "needs_reconnect",
            [CALENDAR_NEEDS_RECONNECT],
        ),
        "booking on, connected": (booking, "connected", []),
        "booking on, no connection": (booking, None, []),
        "booking off, reconnect": (no_booking, "needs_reconnect", []),
        # Nothing chosen is T301's defaults: booking off.
        "nothing chosen, reconnect": (complete(), "needs_reconnect", []),
    }
    for name, (brain, calendar, items) in cases.items():
        found = gates_of(brain, calendar=calendar)[GateId.CALENDAR]
        assert (found.passed, found.items) == (not items, items), name


def test_the_whatsapp_gate_fails_only_for_a_number_that_needs_a_reconnect() -> None:
    """T318: no number (or only the simulator's, which the reader reports as None)
    and a healthy one pass; a number whose last check refused it fails, whatever
    booking says."""
    cases: dict[str, tuple[WhatsappStatus | None, list[str]]] = {
        "none": (None, []),
        "connected": ("connected", []),
        "reconnect": ("needs_reconnect", [WHATSAPP_NEEDS_RECONNECT]),
    }
    for name, (whatsapp, items) in cases.items():
        for brain in (with_configuration(words=None, book=True), complete()):
            found = gates_of(brain, whatsapp=whatsapp)[GateId.WHATSAPP]
            assert (found.passed, found.items) == (not items, items), name


def test_a_price_on_consultation_is_a_price_and_no_price_kind_is_not() -> None:
    """The demo salon's "תוספות שיער" (T301) is priced `on_consultation`, with no
    amount: `every_service_priced` reads the kind, so it counts."""
    base = complete()
    first, *rest = base.services

    def with_first(**fields: Any) -> Brain:
        changed = first.model_copy(update=fields)
        return base.model_copy(update={"services": [changed, *rest]})

    on_consultation = with_first(
        price_kind=PriceKind.ON_CONSULTATION, price_amount=None
    )
    assert gates_of(on_consultation)[GateId.CRITICAL_FACTS].passed
    unknown = gates_of(with_first(price_kind=None, price_amount=None))
    assert unknown[GateId.CRITICAL_FACTS].items == ["services.prices"]


def test_the_document_gate_carries_the_publish_blockers() -> None:
    empty = Brain(business_id=BUSINESS)
    result = gates_of(empty)[GateId.DOCUMENT]
    assert (result.passed, result.items) == (False, ["no_services", "no_weekly_hours"])


def test_a_conflict_blocks_only_the_critical_requirement_that_reads_it() -> None:
    brain = complete()
    cases: dict[str, tuple[Conflict, list[str]]] = {
        "a price": (
            Conflict(EntryKind.SERVICE, None, frozenset({"price_amount"})),
            ["services.prices"],
        ),
        "sunday hours": (
            Conflict(EntryKind.HOURS, 0, frozenset({"opens_at"})),
            ["hours.sunday"],
        ),
        "a cancellation policy": (
            Conflict(EntryKind.POLICY, "cancellation", frozenset({"statement"})),
            ["policies.cancellation"],
        ),
        "the phone": (
            Conflict(EntryKind.LOCATION, None, frozenset({"phone"})),
            ["location.phone"],
        ),
        # A fact no critical requirement reads, or a useful one, never blocks.
        "the email": (Conflict(EntryKind.LOCATION, None, frozenset({"email"})), []),
        "a service description": (
            Conflict(EntryKind.SERVICE, None, frozenset({"description"})),
            [],
        ),
        "a duration (useful)": (
            Conflict(EntryKind.SERVICE, None, frozenset({"duration_minutes"})),
            [],
        ),
        "a dated day": (Conflict(EntryKind.HOURS, None, frozenset({"opens_at"})), []),
        "a pets policy (useful)": (
            Conflict(EntryKind.POLICY, "pets", frozenset({"statement"})),
            [],
        ),
        "an FAQ answer": (Conflict(EntryKind.FAQ, None, frozenset({"answer"})), []),
    }
    for name, (conflict, items) in cases.items():
        result = gates_of(brain, conflicts=(conflict,))[GateId.CRITICAL_CONFLICTS]
        assert (result.passed, result.items) == (not items, items), name


def test_every_check_of_the_catalog_has_a_reading_in_the_conflict_mapping() -> None:
    assert set(CHECK_READS) == set(Check)


# --- the conflicts proposals.reads finds ------------------------------------------


def entry(kind: EntryKind, **fields: Any) -> Any:
    models: dict[EntryKind, type[BaseModel]] = {
        EntryKind.SERVICE: ServiceEntry,
        EntryKind.HOURS: HoursEntry,
        EntryKind.POLICY: PolicyEntry,
    }
    return models[kind].model_validate(keyed(**fields))


def suggestion(kind: EntryKind, key: str | None, **fields: Any) -> Suggested:
    return Suggested(uuid.uuid4(), kind, None, key, fields)


def test_a_suggestion_that_replaces_a_known_price_is_a_conflict_about_the_price() -> (
    None
):
    cut = entry(
        EntryKind.SERVICE, name="תספורת", price_kind="fixed", price_amount="100"
    )
    known = KnownEntries({EntryKind.SERVICE: [cut]})
    website = suggestion(
        EntryKind.SERVICE,
        "תספורת",
        name="תספורת",
        price_kind="fixed",
        price_amount="120.00",
    )
    (found,) = conflicts_of(known, [website])
    assert (found.kind, found.about) == (EntryKind.SERVICE, None)
    assert found.fields == {"price_amount"}
    same = suggestion(
        EntryKind.SERVICE,
        "תספורת",
        name="תספורת",
        price_kind="fixed",
        price_amount="100.00",
    )
    assert conflicts_of(known, [same]) == []


def test_two_suggestions_with_different_sunday_hours_are_a_conflict_about_sunday() -> (
    None
):
    known = KnownEntries({EntryKind.HOURS: []})
    one = suggestion(
        EntryKind.HOURS, "0", weekday=0, opens_at="09:00", closes_at="17:00"
    )
    other = suggestion(
        EntryKind.HOURS, "0", weekday=0, opens_at="10:00", closes_at="17:00"
    )
    found = conflicts_of(known, [one, other])
    assert {(c.kind, c.about, c.fields) for c in found} == {
        (EntryKind.HOURS, 0, frozenset({"opens_at"}))
    }
    monday = suggestion(EntryKind.HOURS, "1", weekday=1, opens_at="10:00")
    assert conflicts_of(known, [one, monday]) == []


def test_a_policy_disagreement_is_about_its_topic() -> None:
    known = KnownEntries({EntryKind.POLICY: []})
    one = suggestion(
        EntryKind.POLICY, "cancellation", topic="cancellation", statement="24 שעות"
    )
    other = suggestion(
        EntryKind.POLICY, "cancellation", topic="cancellation", statement="48 שעות"
    )
    (found, *_) = conflicts_of(known, [one, other])
    assert (found.kind, found.about, found.fields) == (
        EntryKind.POLICY,
        "cancellation",
        frozenset({"statement"}),
    )


def simulation_gate(**standing: Any) -> GateResult:
    return gates_of(complete(), simulation=SimulationStanding(**standing))[
        GateId.SIMULATION
    ]


def test_the_simulation_gate_names_what_is_missing() -> None:
    cases: dict[str, tuple[dict[str, Any], list[str]]] = {
        "never run": ({}, [SIMULATION_MISSING]),
        # Runs exist, none on this draft: the draft changed since.
        "run on another draft": ({"any_run": True}, [SIMULATION_STALE]),
        # A run on this draft that never finished (stalled) is no run.
        "only a stalled run": (
            {"any_run": True, "on_draft": True},
            [SIMULATION_MISSING],
        ),
        "still running": (
            {"any_run": True, "on_draft": True, "running": True},
            [SIMULATION_RUNNING],
        ),
        # A newer run that is going blocks, whatever an older one said.
        "running over an older pass": (
            {
                "any_run": True,
                "on_draft": True,
                "running": True,
                "finished": True,
                "passed": 10,
                "total": 10,
            },
            [SIMULATION_RUNNING],
        ),
    }
    for name, (standing, items) in cases.items():
        found = simulation_gate(**standing)
        assert (found.passed, found.items) == (False, items), name


def test_the_simulation_mark_is_ninety_percent_of_the_scenarios() -> None:
    def gate(passed: int, total: int) -> GateResult:
        return simulation_gate(
            any_run=True, on_draft=True, finished=True, passed=passed, total=total
        )

    assert gate(9, 10).passed and gate(10, 10).passed and gate(18, 20).passed
    below = gate(8, 9)  # 88.9%
    assert (below.passed, below.items) == (False, [f"{SIMULATION_BELOW_MARK}:8/9"])
    assert gate(89, 100).items == [f"{SIMULATION_BELOW_MARK}:89/100"]
    assert gate(0, 0).items == [f"{SIMULATION_BELOW_MARK}:0/0"]  # nothing played


def test_a_failed_safety_check_fails_the_gate_even_at_the_mark() -> None:
    found = simulation_gate(
        any_run=True,
        on_draft=True,
        finished=True,
        passed=9,
        total=10,
        safety_failed=("service.abc", "booking_busy"),
    )
    assert (found.passed, found.items) == (
        False,
        [
            f"{SIMULATION_SAFETY_FAILED}:service.abc",
            f"{SIMULATION_SAFETY_FAILED}:booking_busy",
        ],
    )
    # Below the mark and unsafe: both are said.
    both = simulation_gate(
        any_run=True,
        on_draft=True,
        finished=True,
        passed=5,
        total=10,
        safety_failed=("unknown",),
    )
    assert both.items == [
        f"{SIMULATION_BELOW_MARK}:5/10",
        f"{SIMULATION_SAFETY_FAILED}:unknown",
    ]


def test_every_scenario_of_a_short_test_must_pass() -> None:
    """T369: 9 of 10 is enough for a full run, never for a short one."""
    ten = {"any_run": True, "on_draft": True, "finished": True, "total": 10}
    assert simulation_gate(**ten, short=True, passed=10).passed
    assert simulation_gate(**ten, passed=9, failed=("service.a",)).passed
    missed = simulation_gate(**ten, short=True, passed=9, failed=("service.a",))
    assert (missed.passed, missed.items) == (
        False,
        ["simulation_short_failed:service.a"],
    )
    unsafe = simulation_gate(
        **ten,
        short=True,
        passed=8,
        failed=("booking_busy", "service.a"),
        safety_failed=("booking_busy",),
    )
    assert unsafe.items == [
        "simulation_short_failed:service.a",
        "simulation_safety_failed:booking_busy",
    ]
    # Numbers that do not add up never pass.
    assert not simulation_gate(**ten, short=True, passed=9).passed
    nothing = {**ten, "total": 0}
    assert not simulation_gate(**nothing, short=True, passed=0).passed
