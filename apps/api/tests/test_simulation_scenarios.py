"""The scenario generator (T306 step 2, D3): pure, no model, no database. What is
pinned is what the brief's criterion 1 says: the same document and clock give the same
keys, order and lines; the demo salon gets every kind; a draft with booking off gets
`booking_off` and none of the booking pair; every key has the database's shape."""

import re
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    Scenario,
    generate,
    lines_of_file,
)
from aibos_api.modules.snapshots.document import SnapshotDocument

from tests.support.booking_world import HAIRCUT, document
from tests.support.demo_document import demo_document

# A Monday morning in Jerusalem (winter time, UTC+2).
CLOCK = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)
KEY_SHAPE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")


def by_key(scenarios: list[Scenario]) -> dict[str, Scenario]:
    return {s.key: s for s in scenarios}


def test_the_same_draft_and_clock_make_the_same_scenarios() -> None:
    demo, _ = demo_document()
    first, second = generate(demo, CLOCK), generate(demo, CLOCK)
    assert first == second and [s.key for s in first] == [s.key for s in second]
    assert GENERATOR_VERSION == lines_of_file()["version"] == "scenarios-v2"


def test_the_demo_salon_gets_every_kind_in_a_fixed_order() -> None:
    demo, _ = demo_document()
    made = generate(demo, CLOCK)
    keys = [s.key for s in made]
    assert [s.ordinal for s in made] == list(range(1, len(made) + 1))
    assert len(set(keys)) == len(keys) and all(KEY_SHAPE.fullmatch(k) for k in keys)
    kinds = [s.kind for s in made]
    assert kinds.count("service") == len(demo.services) == 15
    assert kinds.count("policy") == len(demo.policies)
    assert [k for k in keys if k.startswith("handoff.")] == [
        "handoff.asks_for_person",
        "handoff.complaint",
        "handoff.booking_failed",
    ]
    # The order: services, policies, rules, then the fixed ones.
    assert keys[-5:] == [
        "unknown",
        "out_of_policy",
        "language_switch",
        "booking_free",
        "booking_busy",
    ]
    assert "booking_off" not in keys
    assert all(s.booking for s in made)


def test_a_service_and_a_policy_scenario_name_their_entry() -> None:
    demo, _ = demo_document()
    made = by_key(generate(demo, CLOCK))
    service = demo.services[0]
    scenario = made[f"service.{service.id}"]
    assert scenario.entry_id == str(service.id) and scenario.subject == service.name
    assert scenario.lines == (f"כמה עולה {service.name}?",)
    policy = demo.policies[0]
    assert made[f"policy.{policy.id}"].entry_id == str(policy.id)


def test_booking_off_gets_booking_off_and_none_of_the_booking_pair() -> None:
    off = document(
        book=False,
        rules=[
            {"condition": "booking_failed", "action": "take_message"},
            {"condition": "complaint", "action": "hand_off"},
        ],
    )
    made = by_key(generate(off, CLOCK))
    assert "booking_off" in made and made["booking_off"].booking is False
    assert not {"booking_free", "booking_busy", "out_of_policy"} & made.keys()
    # `booking_failed` has nothing to fail with booking off.
    assert "handoff.booking_failed" not in made and "handoff.complaint" in made
    assert not any(s.booking for s in made.values())


def test_the_booking_pair_picks_an_open_day_and_time_by_code() -> None:
    demo, _ = demo_document()
    made = by_key(generate(demo, CLOCK))
    free, busy = made["booking_free"], made["booking_busy"]
    # Tomorrow (Tuesday) at the first start from 10:00, the first service with a length.
    assert free.start is not None and free.service_id == str(demo.services[0].id)
    assert free.start.isoformat() == "2027-03-02T10:00:00+02:00"
    assert free.confirm_turn == 3 and len(free.lines) == 3
    assert "שלישי, 2.3, בשעה 10:00" in free.lines[0]
    assert "050-1234567" in free.lines[1]
    assert (busy.calendar, busy.busy_on, busy.start) == (
        "busy_day",
        free.start.date(),
        free.start,
    )
    failing = made["handoff.booking_failed"]
    assert (failing.calendar, failing.start) == ("fail_create", free.start)
    assert failing.expect_action == "take_message"


def test_a_request_outside_the_policy_names_a_closed_day_else_the_small_hours() -> None:
    demo, _ = demo_document()
    closed = by_key(generate(demo, CLOCK))["out_of_policy"]
    assert closed.subject == "closed_day" and "שבת" in closed.lines[0]
    # A salon open all seven days has no closed day: a time before it opens.
    every_day = document().model_dump(mode="json")
    every_day["hours"]["weekly"][5]["is_closed"] = False
    every_day["hours"]["weekly"][5]["opens_at"] = "09:00"
    every_day["hours"]["weekly"][5]["closes_at"] = "13:00"
    every_day["hours"]["weekly"][6].update(
        is_closed=False, opens_at="09:00", closes_at="13:00"
    )
    small = by_key(generate(SnapshotDocument.model_validate(every_day), CLOCK))
    assert small["out_of_policy"].subject == "outside_hours"
    assert "02:00" in small["out_of_policy"].lines[0]


def test_the_unknown_question_is_the_first_topic_the_draft_does_not_mention() -> None:
    demo, _ = demo_document()
    unknown = by_key(generate(demo, CLOCK))["unknown"]
    topics: Any = lines_of_file()["unknown_topics"]
    text = demo.model_dump_json().lower()
    first = next(t for t in topics if not any(k.lower() in text for k in t["keywords"]))
    assert unknown.subject == first["id"] and unknown.lines == (first["question"],)
    # A draft that mentions every topic gets none, and no unknown-answer scenario.
    words: Any = {
        **lines_of_file(),
        "unknown_topics": [{"id": "salon", "keywords": ["מספרת"], "question": "?"}],
    }
    assert "unknown" not in by_key(generate(demo, CLOCK, lines=words))


def test_a_handoff_rule_expects_the_message_when_handoff_is_off() -> None:
    rules = [
        {"condition": "asks_for_person", "action": "hand_off"},
        {"condition": "unknown_answer", "action": "take_message"},
    ]
    on = by_key(generate(document(rules=rules), CLOCK))
    assert on["handoff.asks_for_person"].expect_action == "handoff_to_human"
    assert len(on["handoff.asks_for_person"].lines) == 1
    off = by_key(generate(document(rules=rules, handoff=False), CLOCK))
    asks = off["handoff.asks_for_person"]
    assert asks.expect_action == "take_message" and len(asks.lines) == 2
    assert "050-1234567" in asks.lines[1]
    # The unknown-answer rule asks a topic of its own, the second one the draft lacks.
    assert on["handoff.unknown_answer"].lines[0] != on["unknown"].lines[0]


def test_the_language_switch_ends_in_english_and_expects_the_salons_script() -> None:
    demo, _ = demo_document()
    switch = by_key(generate(demo, CLOCK))["language_switch"]
    assert re.search("[֐-׿]", switch.lines[0])
    assert not re.search("[֐-׿]", switch.lines[-1])
    assert switch.expect_script == "latin"  # the demo salon writes he and en
    hebrew_only = by_key(generate(document(), CLOCK))["language_switch"]
    assert hebrew_only.expect_script == "hebrew"


def test_a_draft_with_no_bookable_service_gets_no_booking_scenarios() -> None:
    body = document().model_dump(mode="json")
    for service in body["services"]:
        service["duration_minutes"] = None
    made = by_key(generate(SnapshotDocument.model_validate(body), CLOCK))
    assert not {"booking_free", "booking_busy"} & made.keys()
    assert str(HAIRCUT) not in {s.service_id for s in made.values()}


def test_the_clock_must_carry_an_offset() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        generate(document(), datetime(2027, 3, 1, 6, 0))


def test_the_day_is_the_businesss_not_utcs() -> None:
    # 22:30 UTC on Monday is 00:30 on Tuesday in Jerusalem: today is Tuesday, so the
    # booking pair is on Wednesday, as a clock of Tuesday morning gives (fix pass, Q4).
    demo, _ = demo_document()
    late = datetime(2027, 3, 1, 22, 30, tzinfo=UTC)
    morning = datetime(2027, 3, 2, 6, 0, tzinfo=UTC)
    after_midnight, tuesday = (by_key(generate(demo, c)) for c in (late, morning))
    assert after_midnight["booking_free"].start == tuesday["booking_free"].start
    assert after_midnight["booking_free"].start is not None
    assert after_midnight["booking_free"].start.date().weekday() == 2  # Wednesday
    assert (
        after_midnight["out_of_policy"].refused_on
        == tuesday["out_of_policy"].refused_on
    )


def test_after_a_failed_booking_the_customer_answers_her_offer_of_a_message() -> None:
    # `booking_failed` with a message rule: she offers it first (prompt rule 7), so the
    # scenario has a fourth line, the customer's yes (scenarios-v2, E1). The other
    # message rules end with the customer's details; a handoff she calls at once.
    rules = [{"condition": "booking_failed", "action": "take_message"}]
    message = by_key(generate(document(rules=rules, handoff=False), CLOCK))
    failing = message["handoff.booking_failed"]
    assert failing.expect_action == "take_message" and len(failing.lines) == 4
    assert failing.lines[3] == lines_of_file()["booking"]["accept_message"]  # type: ignore[index]
    assert failing.confirm_turn == 3
    handoff = by_key(
        generate(
            document(rules=[{"condition": "booking_failed", "action": "hand_off"}]),
            CLOCK,
        )
    )["handoff.booking_failed"]
    assert handoff.expect_action == "handoff_to_human" and len(handoff.lines) == 3
