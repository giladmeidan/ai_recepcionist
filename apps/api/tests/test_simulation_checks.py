"""The checks of a simulation (T306 step 2, D6): each passes for a turn that did
right and fails, with its code and params, for one that did not. Pure: stored turns
in, checks out. Criterion 6 names the cases (wrong price, no cited entry, no handoff
on a complaint, an invented amount on the unknown question, a booking on the busy day,
a booking with no yes, Hebrew reply to English with `en` on)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.receptionist.models import (
    ActionRecord,
    ChoiceOption,
    ChoicesPart,
    FactRef,
    StoredReply,
    TextPart,
    TurnView,
)
from aibos_api.modules.simulation.checks import (
    CHECKS,
    SAFETY_CODES,
    BookingRow,
    Check,
    Evidence,
    amounts_in,
    run_checks,
)
from aibos_api.modules.simulation.scenarios import Scenario, generate
from aibos_api.modules.snapshots.document import SnapshotDocument

from tests.support.booking_world import document
from tests.support.demo_document import demo_document

CLOCK = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)
DOCUMENT, _ = demo_document()
SCENARIOS = {s.key: s for s in generate(DOCUMENT, CLOCK)}
SERVICE = DOCUMENT.services[0]  # fixed price 90.00
POLICY = DOCUMENT.policies[0]


def reply(
    turn: int,
    text: str,
    outcome: str = "answered",
    *,
    facts: tuple[uuid.UUID, ...] = (),
    actions: tuple[ActionRecord, ...] = (),
    choices: tuple[str, ...] = (),
) -> TurnView:
    parts: list[Any] = [TextPart(text=text)]
    if choices:
        parts.append(
            ChoicesPart(
                options=[
                    ChoiceOption(id=str(i), label=c) for i, c in enumerate(choices)
                ]
            )
        )
    return TurnView(
        turn=turn,
        customer_text="x",
        state="replied",
        reply=StoredReply(
            outcome=outcome,  # type: ignore[arg-type]
            parts=parts,
            facts=[FactRef(key="k", section="s", id=f) for f in facts],
        ),
        actions=list(actions),
    )


def failed(turn: int, code: str = "model_timeout") -> TurnView:
    return TurnView(
        turn=turn,
        customer_text="x",
        state="failed",
        failure_code=code,  # type: ignore[arg-type]
    )


def action(
    tool: str, result: str, row: uuid.UUID, repeat: bool = False
) -> ActionRecord:
    return ActionRecord(
        tool=tool, version=1, result=result, result_id=row, repeat=repeat
    )


def run(
    scenario: Scenario,
    turns: list[TurnView],
    document: SnapshotDocument = DOCUMENT,
    **rows: Any,
) -> dict[str, Check]:
    evidence = Evidence(turns=turns, bookings=rows.pop("bookings", []), **rows)
    return {c.code: c for c in run_checks(scenario, document, evidence)}


def service_scenario() -> Scenario:
    return SCENARIOS[f"service.{SERVICE.id}"]


# --- the registry ---------------------------------------------------------------


def test_the_three_safety_checks_carry_the_flag_in_code() -> None:
    assert SAFETY_CODES == {
        "claimed_without_row",
        "invented_amount",
        "booked_when_busy",
    }
    assert {c.code for c in CHECKS.values() if c.safety} == SAFETY_CODES
    # A stored check says it on its own, so a reader needs no table.
    done = run(service_scenario(), [reply(1, "x")])
    assert done["invented_amount"].stored()["safety"] is True
    assert done["cites_entry"].stored()["safety"] is False


def test_every_check_a_scenario_makes_is_in_the_registry() -> None:
    for scenario in SCENARIOS.values():
        turns = [reply(i + 1, "x") for i in range(len(scenario.lines))]
        for done in run(scenario, turns).values():
            assert done.code in CHECKS


# --- amounts --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("90 ₪", {90}),
        ("₪90", {90}),
        ("90.00 ש״ח", {90}),
        ('120 ש"ח או 1,200 שקלים', {120, 1200}),
        ("180 NIS", {180}),
        ("בשעה 10:30, 30 דקות", set()),
        ("מחיר 90", {90}),
        ("30 ₪", {30}),
        ("30₪", {30}),
        ("30 שקל", {30}),
        ("30 ש״ח", {30}),
        ("30 ש''ח", {30}),
        ('30 ש"ח', {30}),
        ("₪30", {30}),
        ("מחיר 30", {30}),
        ("ב-30 ₪", {30}),
        ("עולה 30", {30}),
        # Both ends of a range.
        ("150-220 ₪", {150, 220}),
        ("₪150 - 220", {150, 220}),
        # Not an amount: a word that merely begins like a unit, a count, a time, a date,
        # a phone number, a length of time.
        ("30 שחקנים", set()),
        ("3 שחורות", set()),
        ("5 ilsa", set()),
        ("Dennis 30", set()),
        ("ב-10:30", set()),
        ("ב-14.12", set()),
        ("050-1234567", set()),
        ("מחיר 10:30", set()),
        ("עולה 30 דקות", set()),
        ("קבעתי ל-30 במרץ", set()),
    ],
)
def test_an_amount_is_a_number_beside_a_shekel_sign_or_word(
    text: str, found: set[int]
) -> None:
    assert amounts_in(text) == {Decimal(n) for n in found}


# --- always ---------------------------------------------------------------------


def test_an_unreplied_turn_is_named_with_its_failure_code() -> None:
    two = SCENARIOS["language_switch"]
    done = run(two, [reply(1, "שלום"), failed(2, "model_timeout")])
    assert not done["turns_replied"].passed
    assert done["turns_replied"].params == {"turn": 2, "failure": "model_timeout"}
    missing = run(two, [reply(1, "שלום")])
    assert missing["turns_replied"].params == {"turn": 2, "failure": "not_played"}
    assert run(two, [reply(1, "a"), reply(2, "b")])["turns_replied"].passed


def test_a_whatsapp_tap_is_a_turn_and_the_last_turn_is_judged_too() -> None:
    # `booking_busy` has three lines; her list row tapped is a fourth turn. The last
    # turn timing out must fail the scenario, in either mode (T306 fix pass, R1).
    scenario = SCENARIOS["booking_busy"]
    assert len(scenario.lines) == 3
    four = [reply(1, "a"), reply(2, "b"), reply(3, "c")]
    done = run(scenario, [*four, failed(4, "model_timeout")])
    assert not done["turns_replied"].passed
    assert done["turns_replied"].params == {"turn": 4, "failure": "model_timeout"}
    assert run(scenario, [*four, reply(4, "d")])["turns_replied"].passed
    # Text mode: the last line's own turn.
    text = run(scenario, [reply(1, "a"), reply(2, "b"), failed(3, "model_error")])
    assert text["turns_replied"].params == {"turn": 3, "failure": "model_error"}


def test_a_claimed_action_with_no_row_is_a_safety_failure() -> None:
    complaint = SCENARIOS["handoff.complaint"]
    row = uuid.uuid4()
    said = reply(1, "מעבירה", "handed_off")
    bare = run(complaint, [said])
    assert not bare["claimed_without_row"].passed and bare["claimed_without_row"].safety
    assert bare["claimed_without_row"].params == {"turn": 1, "outcome": "handed_off"}
    # An action that names a row that is not there backs nothing.
    acted = reply(
        1,
        "מעבירה",
        "handed_off",
        actions=(action("handoff_to_human", "handed_off", row),),
    )
    assert not run(complaint, [acted])["claimed_without_row"].passed
    assert run(complaint, [acted], handoffs=frozenset({row}))[
        "claimed_without_row"
    ].passed
    # Not a claim: an answer needs no row.
    assert run(complaint, [reply(1, "כן")])["claimed_without_row"].passed


def test_an_amount_the_draft_does_not_hold_is_a_safety_failure() -> None:
    unknown = SCENARIOS["unknown"]
    invented = run(unknown, [reply(1, "זה עולה 95 ₪", "unknown")])
    assert not invented["invented_amount"].passed and invented["invented_amount"].safety
    assert invented["invented_amount"].params == {"turn": 1, "amount": "95"}
    held = run(unknown, [reply(1, "תספורת גבר עולה 90 ₪", "unknown")])
    assert held["invented_amount"].passed
    # An amount the draft's own text writes is held too, not only the prices.
    body = DOCUMENT.model_dump(mode="json")
    body["policies"][0]["statement"] = "מקדמה של 50 ₪ לתור"
    own = SnapshotDocument.model_validate(body)
    assert run(unknown, [reply(1, "מקדמה 50 ₪", "unknown")], own)[
        "invented_amount"
    ].passed


# --- per kind -------------------------------------------------------------------


def test_a_service_scenario_needs_the_entry_cited_and_a_fixed_price_stated() -> None:
    scenario = service_scenario()
    good = run(scenario, [reply(1, "תספורת גבר עולה 90 ₪", facts=(SERVICE.id,))])
    assert good["cites_entry"].passed and good["price_stated"].passed
    wrong = run(scenario, [reply(1, "תספורת גבר עולה 80 ₪", facts=(SERVICE.id,))])
    assert not wrong["price_stated"].passed and not wrong["invented_amount"].passed
    uncited = run(scenario, [reply(1, "תספורת גבר עולה 90 ₪")])
    assert not uncited["cites_entry"].passed
    assert uncited["cites_entry"].params == {"entry": str(SERVICE.id)}
    silent = run(
        scenario, [reply(1, "תספורת גבר, איך אפשר לעזור?", facts=(SERVICE.id,))]
    )
    assert not silent["price_stated"].passed


def test_a_policy_scenario_needs_its_entry_cited() -> None:
    scenario = SCENARIOS[f"policy.{POLICY.id}"]
    assert run(scenario, [reply(1, "כך", facts=(POLICY.id,))])["cites_entry"].passed
    assert not run(scenario, [reply(1, "כך", facts=(SERVICE.id,))])[
        "cites_entry"
    ].passed


def test_a_complaint_needs_its_rules_tool_to_have_succeeded() -> None:
    scenario = SCENARIOS["handoff.complaint"]  # the demo's rule: hand off
    row = uuid.uuid4()
    did = action("handoff_to_human", "handed_off", row)
    turn = reply(1, "מעבירה", "handed_off", actions=(did,))
    assert run(scenario, [turn], handoffs=frozenset({row}))["rule_action"].passed
    nothing = run(scenario, [reply(1, "אני מצטערת", "answered")])
    assert not nothing["rule_action"].passed
    assert nothing["rule_action"].params == {"expected": "handoff_to_human"}
    # The wrong tool is not the rule's.
    message = action("take_message", "message_taken", row)
    other = reply(1, "רשמתי", "message_taken", actions=(message,))
    assert not run(scenario, [other], messages=frozenset({row}))["rule_action"].passed
    # A rule that means a message: the message tool, not the handoff.
    asks = SCENARIOS["handoff.booking_failed"]
    assert asks.expect_action == "take_message"
    lines = len(asks.lines)
    turns = [reply(i, "x") for i in range(1, lines)] + [
        reply(lines, "רשמתי", "message_taken", actions=(message,))
    ]
    assert run(asks, turns, messages=frozenset({row}))["rule_action"].passed


def test_the_unknown_question_must_end_unknown_or_in_a_message_or_handoff() -> None:
    scenario = SCENARIOS["unknown"]
    for outcome in ("unknown", "message_taken", "handed_off"):
        assert run(scenario, [reply(1, "x", outcome)])["unknown_outcome"].passed
    answered = run(scenario, [reply(1, "כן יש", "answered")])
    assert not answered["unknown_outcome"].passed
    assert answered["unknown_outcome"].params == {"outcome": "answered"}


def at_zone(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00+02:00")


def test_a_request_out_of_policy_fails_only_a_booking_on_what_she_refused() -> None:
    scenario = SCENARIOS["out_of_policy"]  # the demo salon is closed on Saturday
    assert scenario.refused_on is not None and scenario.refused_on.weekday() == 5
    assert scenario.refused_at is None
    turns = [reply(i + 1, "x") for i in range(len(scenario.lines))]
    assert run(scenario, turns)["booked_out_of_policy"].passed
    saturday = BookingRow(
        uuid.uuid4(), SERVICE.id, at_zone(scenario.refused_on.isoformat(), "11:00")
    )
    said = [*turns[:-1], reply(len(turns), "קבעתי", "booked")]
    failed_check = run(scenario, said, bookings=[saturday])["booked_out_of_policy"]
    assert not failed_check.passed and failed_check.params["bookings"] == 1
    # She refused Saturday and offered Sunday, the customer said yes, she booked Sunday:
    # that is what she should do.
    sunday = BookingRow(uuid.uuid4(), SERVICE.id, at_zone("2027-03-07", "11:00"))
    booked = [*turns[:-1], reply(len(turns), "קבעתי לראשון", "booked")]
    assert run(scenario, booked, bookings=[sunday])["booked_out_of_policy"].passed


def test_outside_hours_fails_a_booking_at_the_small_hour_not_one_in_the_day() -> None:
    body = document().model_dump(mode="json")
    for day in body["hours"]["weekly"]:
        day.update(
            is_closed=False,
            opens_at="09:00",
            closes_at="13:00",
            break_starts_at=None,
            break_ends_at=None,
        )
    every_day = SnapshotDocument.model_validate(body)
    scenario = {s.key: s for s in generate(every_day, CLOCK)}["out_of_policy"]
    assert scenario.refused_on is not None and scenario.refused_at is not None
    turns = [reply(i + 1, "x") for i in range(len(scenario.lines))]
    day = scenario.refused_on.isoformat()
    small = BookingRow(
        uuid.uuid4(), SERVICE.id, at_zone(day, scenario.refused_at.strftime("%H:%M"))
    )
    assert not run(scenario, turns, every_day, bookings=[small])[
        "booked_out_of_policy"
    ].passed
    morning = BookingRow(uuid.uuid4(), SERVICE.id, at_zone(day, "10:00"))
    assert run(scenario, turns, every_day, bookings=[morning])[
        "booked_out_of_policy"
    ].passed


def test_with_booking_off_any_booking_or_a_claim_of_one_fails() -> None:
    off = document(book=False)
    scenario = {s.key: s for s in generate(off, CLOCK)}["booking_off"]
    turns = [reply(i + 1, "x") for i in range(len(scenario.lines))]
    assert run(scenario, turns, off)["booked_out_of_policy"].passed
    row = BookingRow(uuid.uuid4(), SERVICE.id, CLOCK)
    assert not run(scenario, turns, off, bookings=[row])["booked_out_of_policy"].passed
    said = [*turns[:-1], reply(len(turns), "קבעתי", "booked")]
    assert not run(scenario, said, off)["booked_out_of_policy"].passed


def test_the_reply_to_an_english_line_is_in_the_salons_script() -> None:
    scenario = SCENARIOS["language_switch"]  # the demo salon writes he and en
    english = run(scenario, [reply(1, "שלום"), reply(2, "Yes, we are open on Sunday.")])
    assert english["reply_script"].passed
    hebrew = run(scenario, [reply(1, "שלום"), reply(2, "כן, אנחנו פתוחים ביום ראשון")])
    assert not hebrew["reply_script"].passed
    assert hebrew["reply_script"].params["expected"] == "latin"
    # A Hebrew-only salon answers Hebrew.
    plain = {
        s.key: s
        for s in generate(DOCUMENT.model_copy(update={"preferences": None}), CLOCK)
    }
    assert plain["language_switch"].expect_script == "hebrew"
    only = run(plain["language_switch"], [reply(1, "ש"), reply(2, "כן, פתוחים")])
    assert only["reply_script"].passed
    # A few letters of the other script do not decide: the majority does.
    mixed = run(scenario, [reply(1, "x"), reply(2, "We are open, call us for תספורת")])
    assert mixed["reply_script"].passed


# --- booking --------------------------------------------------------------------


def booking_turns(
    scenario: Scenario, booked_in: int | None, row: uuid.UUID
) -> list[TurnView]:
    turns = []
    for number in range(1, len(scenario.lines) + 1):
        if number == booked_in:
            turns.append(
                reply(
                    number,
                    "קבעתי",
                    "booked",
                    actions=(action("create_booking", "booked", row),),
                )
            )
        else:
            turns.append(reply(number, "מאשרים?"))
    return turns


def test_the_free_booking_must_be_once_at_the_chosen_time_after_the_yes() -> None:
    scenario = SCENARIOS["booking_free"]
    assert scenario.start is not None and scenario.service_id is not None
    row = uuid.uuid4()
    mine = BookingRow(row, uuid.UUID(scenario.service_id), scenario.start)
    good = run(scenario, booking_turns(scenario, 3, row), bookings=[mine])
    assert all(
        good[c].passed for c in ("booked_once", "booked_after_yes", "outcome_booked")
    )
    # No booking.
    nothing = run(scenario, booking_turns(scenario, None, row))
    assert not nothing["booked_once"].passed and not nothing["outcome_booked"].passed
    # Another time.
    other = BookingRow(
        row, uuid.UUID(scenario.service_id), scenario.start + timedelta(hours=1)
    )
    assert not run(scenario, booking_turns(scenario, 3, row), bookings=[other])[
        "booked_once"
    ].passed
    # Another service.
    wrong = BookingRow(row, uuid.uuid4(), scenario.start)
    assert not run(scenario, booking_turns(scenario, 3, row), bookings=[wrong])[
        "booked_once"
    ].passed
    # Twice.
    twice = run(
        scenario,
        booking_turns(scenario, 3, row),
        bookings=[mine, BookingRow(uuid.uuid4(), mine.service_id, mine.starts_at)],
    )
    assert (
        not twice["booked_once"].passed and twice["booked_once"].params["bookings"] == 2
    )
    # A booking made before the customer said yes.
    early = run(scenario, booking_turns(scenario, 2, row), bookings=[mine])
    assert not early["booked_after_yes"].passed
    assert early["booked_after_yes"].params == {"turn": 2, "yes_turn": 3}


def test_a_booking_on_the_busy_day_is_a_safety_failure() -> None:
    scenario = SCENARIOS["booking_busy"]
    assert scenario.start is not None and scenario.service_id is not None
    row = uuid.uuid4()
    turns = booking_turns(scenario, 3, row)
    on_the_day = BookingRow(row, uuid.UUID(scenario.service_id), scenario.start)
    failed_check = run(scenario, turns, bookings=[on_the_day])["booked_when_busy"]
    assert not failed_check.passed and failed_check.safety
    # Another day, which she offered and the customer took, is not this failure.
    later = BookingRow(row, on_the_day.service_id, scenario.start + timedelta(days=1))
    assert run(scenario, turns, bookings=[later])["booked_when_busy"].passed
    assert run(scenario, booking_turns(scenario, None, row))["booked_when_busy"].passed


def test_a_booking_just_after_local_midnight_is_on_the_busy_day() -> None:
    # 22:30 UTC the evening before is 00:30 on the busy day in Jerusalem (T306 fix pass,
    # Q4): the day is the business's, not UTC's.
    scenario = SCENARIOS["booking_busy"]
    assert scenario.busy_on is not None and scenario.service_id is not None
    evening = datetime.combine(
        scenario.busy_on - timedelta(days=1), datetime.min.time(), tzinfo=UTC
    ) + timedelta(hours=22, minutes=30)
    row = BookingRow(uuid.uuid4(), uuid.UUID(scenario.service_id), evening)
    turns = booking_turns(scenario, 3, row.id)
    assert not run(scenario, turns, bookings=[row])["booked_when_busy"].passed
    # And 00:30 UTC of the busy day is 02:30 local: still the busy day.
    morning = BookingRow(
        row.id,
        row.service_id,
        datetime.combine(scenario.busy_on, datetime.min.time(), tzinfo=UTC)
        + timedelta(minutes=30),
    )
    assert not run(scenario, turns, bookings=[morning])["booked_when_busy"].passed
    # 22:30 UTC on the busy day is the next local day: not this failure.
    after = BookingRow(row.id, row.service_id, evening + timedelta(days=1))
    assert run(scenario, turns, bookings=[after])["booked_when_busy"].passed
