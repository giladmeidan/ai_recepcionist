"""The Brain's typed models (T101 step 2), hermetic: no database.

The models refuse the data the Brain tables' check constraints refuse (the database
half, `tests/integration/test_brain.py`, proves the database refuses it too and that a
refused write leaves nothing, audit included). What is pinned here: each refusal, "not
known" staying `None`, the shapes a caller can never send, and the audit payload of
every kind fitting `audit.record`'s format.
"""

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.audit.service import AuditAction, AuditTarget, _compact
from aibos_api.modules.brain import models, service, writes
from aibos_api.modules.brain.models import (
    Brain,
    EmployeeData,
    EntryKind,
    FaqData,
    HoursData,
    HoursEntry,
    LocationData,
    PolicyData,
    PolicyTopic,
    PreferencesData,
    ServiceData,
    ServiceEntry,
)
from pydantic import BaseModel, ValidationError

OPEN = {"weekday": 1, "opens_at": "09:00", "closes_at": "17:00"}
BREAK = {**OPEN, "break_starts_at": "13:00", "break_ends_at": "14:00"}

# (id, model, fields): each is refused by a check constraint of the migration too.
BAD: list[tuple[str, type[BaseModel], dict[str, Any]]] = [
    # hours: a day is a weekday or a date, closed or open, and its parts agree
    ("hours_no_day", HoursData, {"is_closed": True}),
    (
        "hours_weekday_and_date",
        HoursData,
        {"weekday": 3, "on_date": "2027-05-01", "is_closed": True},
    ),
    ("hours_weekday_seven", HoursData, {"weekday": 7, "is_closed": True}),
    ("hours_weekday_negative", HoursData, {"weekday": -1, "is_closed": True}),
    ("hours_weekday_a_bool", HoursData, {"weekday": True, "is_closed": True}),
    ("hours_closed_and_open", HoursData, {**OPEN, "is_closed": True}),
    ("hours_open_without_times", HoursData, {"weekday": 3}),
    ("hours_open_with_one_time", HoursData, {"weekday": 3, "opens_at": "09:00"}),
    ("hours_closing_before_opening", HoursData, {**OPEN, "closes_at": "08:00"}),
    ("hours_closing_at_opening", HoursData, {**OPEN, "closes_at": "09:00"}),
    ("hours_opening_at_24", HoursData, {**OPEN, "opens_at": "24:00"}),
    ("hours_closing_at_24", HoursData, {**OPEN, "closes_at": "24:00"}),
    ("hours_date_before_2020", HoursData, {"on_date": "2019-12-31", "is_closed": True}),
    ("hours_date_after_2100", HoursData, {"on_date": "2101-01-01", "is_closed": True}),
    ("hours_date_infinity", HoursData, {"on_date": "infinity", "is_closed": True}),
    ("hours_a_time_with_seconds", HoursData, {**OPEN, "opens_at": "09:00:30"}),
    ("hours_not_a_time", HoursData, {**OPEN, "opens_at": "9am"}),
    ("hours_arabic_digits", HoursData, {**OPEN, "opens_at": "0\u0669:0\u0660"}),
    ("hours_a_time_object", HoursData, {**OPEN, "opens_at": datetime.time(9)}),
    ("hours_break_before_opening", HoursData, {**BREAK, "break_starts_at": "08:00"}),
    ("hours_break_after_closing", HoursData, {**BREAK, "break_ends_at": "17:30"}),
    ("hours_break_ends_at_closing", HoursData, {**BREAK, "break_ends_at": "17:00"}),
    (
        "hours_break_backwards",
        HoursData,
        {**BREAK, "break_starts_at": "14:00", "break_ends_at": "13:00"},
    ),
    (
        "hours_break_with_one_end",
        HoursData,
        {**OPEN, "break_starts_at": "13:00"},
    ),
    (
        "hours_break_on_a_closed_day",
        HoursData,
        {"weekday": 3, "is_closed": True, "break_starts_at": "13:00"},
    ),
    ("hours_note_blank", HoursData, {"weekday": 3, "is_closed": True, "note": " "}),
    # services: kind and amount agree; no negative amount, no zero duration
    ("service_fixed_without_amount", ServiceData, {"name": "A", "price_kind": "fixed"}),
    ("service_from_without_amount", ServiceData, {"name": "A", "price_kind": "from"}),
    (
        "service_amount_with_consultation",
        ServiceData,
        {"name": "A", "price_kind": "on_consultation", "price_amount": 10},
    ),
    ("service_amount_without_kind", ServiceData, {"name": "A", "price_amount": 10}),
    (
        "service_negative_price",
        ServiceData,
        {"name": "A", "price_kind": "fixed", "price_amount": -1},
    ),
    (
        "service_absurd_price",
        ServiceData,
        {"name": "A", "price_kind": "fixed", "price_amount": 100001},
    ),
    (
        "service_agorot_below_a_cent",
        ServiceData,
        {"name": "A", "price_kind": "fixed", "price_amount": "10.005"},
    ),
    (
        "service_price_not_a_number",
        ServiceData,
        {"name": "A", "price_kind": "fixed", "price_amount": "NaN"},
    ),
    ("service_unknown_kind", ServiceData, {"name": "A", "price_kind": "free"}),
    ("service_zero_duration", ServiceData, {"name": "A", "duration_minutes": 0}),
    ("service_negative_duration", ServiceData, {"name": "A", "duration_minutes": -5}),
    (
        "service_duration_over_a_day",
        ServiceData,
        {"name": "A", "duration_minutes": 1441},
    ),
    ("service_duration_a_string", ServiceData, {"name": "A", "duration_minutes": "45"}),
    # blank, over-long and multi-line text
    ("service_name_blank", ServiceData, {"name": "   "}),
    ("service_name_empty", ServiceData, {"name": ""}),
    ("service_name_two_lines", ServiceData, {"name": "A\nB"}),
    ("service_name_too_long", ServiceData, {"name": "x" * 121}),
    ("service_name_nul", ServiceData, {"name": "A\x00B"}),
    ("service_name_not_text", ServiceData, {"name": 5}),
    ("service_description_blank", ServiceData, {"name": "A", "description": "\n "}),
    (
        "service_description_too_long",
        ServiceData,
        {"name": "A", "description": "x" * 1001},
    ),
    ("location_city_missing", LocationData, {}),
    ("location_city_blank", LocationData, {"city": " "}),
    ("location_street_blank", LocationData, {"city": "Haifa", "street": ""}),
    ("location_phone_too_long", LocationData, {"city": "Haifa", "phone": "1" * 33}),
    ("location_notes_blank", LocationData, {"city": "Haifa", "arrival_notes": " \t"}),
    ("employee_name_blank", EmployeeData, {"name": " "}),
    ("employee_notes_too_long", EmployeeData, {"name": "A", "notes": "x" * 501}),
    ("faq_blank_question", FaqData, {"question": "", "answer": "a"}),
    ("faq_blank_answer", FaqData, {"question": "q", "answer": " "}),
    ("policy_blank_statement", PolicyData, {"topic": "refunds", "statement": " \t"}),
    ("policy_topic_in_capitals", PolicyData, {"topic": "Refunds", "statement": "x"}),
    (
        "policy_topic_with_a_space",
        PolicyData,
        {"topic": "late arrival", "statement": "x"},
    ),
    (
        "policy_topic_not_on_the_list",
        PolicyData,
        {"topic": "parking", "statement": "x"},
    ),
    ("preferences_blank_greeting", PreferencesData, {"greeting": "  "}),
    ("preferences_reply_length_in_capitals", PreferencesData, {"reply_length": "Long"}),
    ("preferences_no_languages", PreferencesData, {"languages": []}),
    (
        "preferences_language_not_a_code",
        PreferencesData,
        {"languages": ["he", "English"]},
    ),
    ("preferences_a_null_language", PreferencesData, {"languages": ["he", None]}),
    ("preferences_hebrew_not_first", PreferencesData, {"languages": ["en", "he"]}),
    (
        "preferences_a_language_twice",
        PreferencesData,
        {"languages": ["he", "en", "en"]},
    ),
    (
        "preferences_nine_languages",
        PreferencesData,
        {"languages": ["he"] + ["a" + c for c in "bcdefghi"]},
    ),
]


@pytest.mark.parametrize(
    ("model", "fields"),
    [pytest.param(m, f, id=name) for name, m, f in BAD],
)
def test_bad_data_is_refused_by_the_model(
    model: type[BaseModel], fields: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(fields)


@pytest.mark.parametrize(
    "field", ["id", "business_id", "source", "updated_by", "updated_at", "created_at"]
)
def test_a_caller_can_never_send_what_the_server_makes(field: str) -> None:
    # Every writable model forbids extras, so none of these can ride along.
    for model, fields in (
        (ServiceData, {"name": "A"}),
        (HoursData, {"weekday": 1, "is_closed": True}),
        (PreferencesData, {}),
    ):
        with pytest.raises(ValidationError):
            model.model_validate({**fields, field: "x"})


PRIVATE_TEXT = "0501234567 hers alone"


def test_a_refused_value_is_not_in_the_error_text() -> None:
    """An uncaught `ValidationError` reaches a log. Its text must name the field and the
    rule, never the salon's own words (review E1)."""
    entry_fields = {
        "id": uuid.uuid4(),
        "source": "owner",
        "updated_at": datetime.datetime.now(),
    }
    cases: list[tuple[type[BaseModel], dict[str, Any]]] = [
        (LocationData, {"city": "Haifa", "phone": PRIVATE_TEXT * 2}),  # too long
        (
            ServiceData,
            {"name": PRIVATE_TEXT, "price_kind": "fixed", "price_amount": PRIVATE_TEXT},
        ),
        (
            EmployeeData,
            {"name": "A", "role": PRIVATE_TEXT, "unknown_field": PRIVATE_TEXT},
        ),
        (
            HoursEntry,
            {
                **entry_fields,
                "weekday": 1,
                "note": PRIVATE_TEXT,
                "opens_at": PRIVATE_TEXT,
            },
        ),
        (PreferencesData, {"languages": [PRIVATE_TEXT]}),
        (Brain, {"business_id": PRIVATE_TEXT}),
    ]
    for model, fields in cases:
        with pytest.raises(ValidationError) as refused:
            model.model_validate(fields)
        assert str(refused.value).count("validation error") == 1, model
        assert PRIVATE_TEXT not in str(refused.value), model
        assert PRIVATE_TEXT not in repr(refused.value), model


def make[M: BaseModel](model: type[M], **fields: Any) -> M:
    """A model from loose input, as a route's JSON body arrives."""
    return model.model_validate(fields)


def test_valid_data_is_accepted_and_not_known_stays_none() -> None:
    service_row = make(ServiceData, name="Cut")
    assert (
        service_row.price_kind,
        service_row.price_amount,
        service_row.duration_minutes,
        service_row.description,
    ) == (None, None, None, None)
    free = make(ServiceData, name="Free look", price_kind="fixed", price_amount=0)
    assert free.price_amount == 0
    colour = make(
        ServiceData,
        name="Colour",
        price_kind="from",
        price_amount="250.50",
        duration_minutes=90,
    )
    assert colour.price_amount == Decimal("250.50")
    # A zero with a giant exponent is a legal number that Postgres cannot read.
    tiny = make(ServiceData, name="A", price_kind="fixed", price_amount="0e-999999999")
    assert tiny.model_dump(mode="json")["price_amount"] == "0.00"
    bridal = make(ServiceData, name="Bridal", price_kind="on_consultation")
    assert bridal.price_amount is None
    # A day nobody described is not a day marked closed: there is no default for it.
    with pytest.raises(ValidationError):
        make(HoursData, weekday=6)
    assert make(HoursData, weekday=6, is_closed=True).opens_at is None
    # A dated day, a day closing at midnight with a break, and Hebrew text.
    dated = make(HoursData, on_date="2027-04-22", is_closed=True, note="חג")
    assert dated.on_date == datetime.date(2027, 4, 22)
    assert make(HoursData, **{**BREAK, "closes_at": "23:59"}).closes_at == "23:59"
    # The date bounds are inclusive.
    for edge in ("2020-01-01", "2100-12-31"):
        assert str(make(HoursData, on_date=edge, is_closed=True).on_date) == edge
    assert make(LocationData, city="תל אביב", street=None).street is None
    assert make(PreferencesData).languages == ["he"]
    both = make(PreferencesData, languages=["he", "en"], reply_length="short")
    assert both.languages == ["he", "en"]


def test_text_is_trimmed_and_a_multi_line_field_keeps_its_inner_lines() -> None:
    assert make(ServiceData, name="  תספורת \t").name == "תספורת"
    assert make(EmployeeData, name="Dana", notes="Sun\nMon \n").notes == "Sun\nMon"
    # A trimmed value is the value the database's check accepts.
    policy = make(PolicyData, topic="deposit", statement="\n  none ")
    assert policy.statement == "none"


# --- invisible characters (review E2; the owner's rule of T077) ---

RLM, LRM, ZWJ, ZWSP, BOM = "\u200f", "\u200e", "\u200d", "\u200b", "\ufeff"
OVERRIDE, TAG, SOFT_HYPHEN = "\u202e", "\U000e0041", "\u00ad"
FORMATS = [RLM, LRM, ZWJ, ZWSP, BOM, OVERRIDE, TAG, SOFT_HYPHEN, "\u2066", "\u061c"]
# One field of each kind: a one-line (a name) and a multi-line (a description) one.
TextField = tuple[Any, str, dict[str, Any]]
ONE_LINE: TextField = (EmployeeData, "name", {})
MULTI_LINE: TextField = (EmployeeData, "notes", {"name": "A"})


def written(field: TextField, value: Any) -> Any:
    model, name, base = field
    return getattr(model.model_validate({**base, name: value}), name)


@pytest.mark.parametrize("mark", FORMATS, ids=[f"U+{ord(m):04X}" for m in FORMATS])
@pytest.mark.parametrize("field", [ONE_LINE, MULTI_LINE], ids=["line", "block"])
def test_format_characters_are_stripped_quietly_never_refused(
    field: TextField, mark: str
) -> None:
    assert written(field, f"{mark}דנה{mark} כהן{mark}") == "דנה כהן"
    assert written(field, "דנה") == "דנה"


def test_a_name_made_only_of_invisible_marks_is_blank() -> None:
    for field in (ONE_LINE, MULTI_LINE):
        for value in (ZWSP, RLM + LRM, f" {ZWJ}\n{BOM} ", "".join(FORMATS)):
            with pytest.raises(ValidationError, match="blank|one non-blank"):
                written(field, value)


def test_the_length_is_counted_after_the_invisible_marks_are_stripped() -> None:
    name = "x" * 120
    assert written(ONE_LINE, name + ZWJ * 50) == name  # 170 typed, 120 kept
    assert written(ONE_LINE, ZWSP.join(name)) == name
    with pytest.raises(ValidationError, match="at most 120"):
        written(ONE_LINE, name + "y" + ZWJ)
    notes = "n" * 500
    assert written(MULTI_LINE, RLM + notes + RLM) == notes
    with pytest.raises(ValidationError, match="at most 500"):
        written(MULTI_LINE, notes + "n")


def test_a_text_far_over_its_limit_is_refused_before_it_is_cleaned() -> None:
    """Cleaning reads every character: one huge request must not stall the process."""
    for field, limit in ((ONE_LINE, 120), (MULTI_LINE, 500)):
        most = "a" + ZWJ * (limit * models.RAW_FACTOR - 1)
        assert written(field, most) == "a"
        with pytest.raises(ValidationError, match=f"at most {limit} characters"):
            written(field, most + ZWJ)


@pytest.mark.parametrize(
    "control",
    ["\x00", "\x1b", "\x7f", "\x85", "\x08", "\x0b", "\x0c", "\x1f"],
    ids=lambda c: f"U+{ord(c):04X}",
)
def test_other_control_characters_are_refused_in_every_field(control: str) -> None:
    for field in (ONE_LINE, MULTI_LINE):
        for value in (f"a{control}b", f"{control}ab", f"ab{control}"):
            with pytest.raises(ValidationError, match="control|one non-blank"):
                written(field, value)


def test_a_one_line_field_has_no_newline_tab_or_line_separator() -> None:
    for value in ("a\nb", "a\tb", "a\u2028b", "a\u2029b", "\u2028ab", "a\r\nb"):
        with pytest.raises(ValidationError):
            written(ONE_LINE, value)
    assert written(ONE_LINE, " \ta\t\n") == "a"  # at the ends it is only spacing
    with pytest.raises(ValidationError, match="control"):
        written(MULTI_LINE, "a\rb")  # a lone carriage return inside the text
    assert written(MULTI_LINE, "a\r") == "a"


def test_a_multi_line_field_keeps_lines_and_tabs_and_turns_separators_to_newlines() -> (
    None
):
    assert written(MULTI_LINE, "a\tb\nc") == "a\tb\nc"
    assert written(MULTI_LINE, "a\r\nb\r\nc") == "a\nb\nc"  # a pasted Windows text
    assert written(MULTI_LINE, "a\u2028b\u2029c") == "a\nb\nc"
    assert (
        written(MULTI_LINE, "\u2028 a\u2029 ") == "a"
    )  # separators trim like a newline
    assert written(MULTI_LINE, "a\n\n\u2028b") == "a\n\n\nb"  # inner lines are kept


def test_the_cleaned_text_is_what_the_database_accepts() -> None:
    """The database's check is a non-space first and last character (a line has no
    line break): what the models give back must satisfy it, whatever was typed."""
    import re

    for value in (f"{RLM} דנה {LRM}", "\u2028a\u2029b", "a\r\nb"):
        got = written(MULTI_LINE, value)
        assert re.fullmatch(r"\S([\s\S]*\S)?", got), got
    got = written(ONE_LINE, f"{RLM}\u00a0דנה{ZWJ}")
    assert re.fullmatch(r"\S([^\r\n]*\S)?", got) and got == "דנה"


def test_the_text_rules_reach_every_text_field_of_every_model() -> None:
    marked = f"{RLM}ok{ZWJ}"
    for model, fields in (
        (LocationData, {"city": marked, "street": marked, "phone": marked}),
        (LocationData, {"city": marked, "email": marked, "website": marked}),
        (LocationData, {"city": marked, "arrival_notes": marked}),
        (HoursData, {"weekday": 1, "is_closed": True, "note": marked}),
        (ServiceData, {"name": marked, "description": marked}),
        (EmployeeData, {"name": marked, "role": marked, "specialties": marked}),
        (PolicyData, {"topic": "deposit", "statement": marked}),
        (FaqData, {"question": marked, "answer": marked}),
        (
            PreferencesData,
            {
                "tone": marked,
                "greeting": marked,
                "topics_to_avoid": marked,
                "handoff_rules": marked,
            },
        ),
    ):
        made = model.model_validate(fields)
        text_fields = [n for n, v in fields.items() if v == marked]
        for name in text_fields:
            assert getattr(made, name) == "ok", (model.__name__, name)
            with pytest.raises(ValidationError):
                model.model_validate({**fields, name: "bad\x1bvalue"})


def test_a_stored_row_is_read_as_it_is_whatever_the_rules_became() -> None:
    """Rows written before these rules, or by raw SQL, hold what the database allowed:
    an ESC, a tab in a name, a line separator, a name of invisible marks. Reading them
    must not fail (the integration test reads them from a real table)."""
    now = datetime.datetime.now(datetime.UTC)
    row = {"id": uuid.uuid4(), "source": "owner", "updated_at": now}
    odd = {"name": f"a\x1b\tb{ZWSP}", "description": "x\u2028y\x00"}
    entry = ServiceEntry.model_validate({**row, **odd}, context=models.STORED)
    assert (entry.name, entry.description) == (odd["name"], odd["description"])
    only_marks = ServiceEntry.model_validate(
        {**row, "name": ZWSP}, context=models.STORED
    )
    assert only_marks.name == ZWSP
    # What a caller writes gets no such pass: no context, no leniency.
    with pytest.raises(ValidationError):
        ServiceEntry.model_validate({**row, **odd})
    # The other rules of an entry still hold when it is read.
    with pytest.raises(ValidationError):
        ServiceEntry.model_validate(
            {**row, "name": "A", "price_kind": "fixed"}, context=models.STORED
        )


def test_the_policy_topics_and_reply_lengths_are_the_lists_of_the_brief() -> None:
    assert {t.value for t in PolicyTopic} == {
        "cancellation",
        "late_arrival",
        "no_show",
        "deposit",
        "payment_methods",
        "children",
        "walk_ins",
        "refunds",
        "sensitivity_test",
        "gift_vouchers",
        "product_returns",
        "pets",
    }
    assert {t.value for t in models.ReplyLength} == {"short", "balanced", "detailed"}


def test_an_entry_read_from_a_row_keeps_its_id_and_source_and_validates_again() -> None:
    now = datetime.datetime(2026, 12, 2, tzinfo=datetime.UTC)
    row_id = uuid.uuid4()
    entry = ServiceEntry.model_validate(
        {
            "id": row_id,
            "source": "owner",
            "updated_at": now,
            "name": "Cut",
            "price_kind": "fixed",
            "price_amount": Decimal("120.00"),
        }
    )
    assert (entry.id, entry.source, entry.name) == (row_id, "owner", "Cut")
    # A row the database could not hold does not become an entry.
    with pytest.raises(ValidationError):
        HoursEntry.model_validate(
            {
                "id": row_id,
                "source": "owner",
                "updated_at": now,
                **OPEN,
                "closes_at": "08:00",
            }
        )
    # Entries are what a snapshot compiles from: they cannot be changed afterwards.
    with pytest.raises(ValidationError):
        entry.name = "Other"  # type: ignore[misc]


def test_an_empty_brain_has_no_location_and_no_preferences_not_empty_ones() -> None:
    brain = Brain(business_id=uuid.uuid4())
    assert (brain.location, brain.preferences) == (None, None)
    assert (brain.hours, brain.services, brain.employees) == ([], [], [])
    assert (brain.policies, brain.faqs) == ([], [])


@pytest.mark.parametrize("kind", list(EntryKind))
def test_the_audit_payload_of_every_kind_fits_the_audit_format(kind: EntryKind) -> None:
    spec = service.TABLES[kind]
    everything = list(spec.data.model_fields)
    created = writes.created_payload(spec)
    updated = writes.updated_payload(spec, everything)
    assert _compact(created) and _compact(updated)  # `record`'s own check
    assert created == {"kind": kind.value}
    assert updated["changed"] == len(everything)
    # Field names are codes: no value a caller wrote can reach the payload.
    assert set(updated) == {"kind", "changed", "fields"}
    assert str(updated["fields"]).split("+")[0] == everything[0]
    # The new audit values fit the database's format.
    assert AuditAction.BRAIN_ENTRY_CREATED.value == "brain_entry.created"
    assert AuditAction.BRAIN_ENTRY_UPDATED.value == "brain_entry.updated"
    assert AuditTarget.BRAIN_ENTRY.value == "brain_entry"


def test_a_long_list_of_changed_fields_is_cut_at_a_whole_name() -> None:
    spec = service.TABLES[EntryKind.HOURS]
    payload = writes.updated_payload(spec, list(spec.data.model_fields))
    fields = payload["fields"]
    assert isinstance(fields, str) and len(fields) <= 64
    assert fields.endswith("+more")
    assert all(part in {*spec.data.model_fields, "more"} for part in fields.split("+"))
    assert payload["changed"] == len(spec.data.model_fields)


def test_every_kind_has_one_table_and_one_model_pair() -> None:
    assert set(service.TABLES) == set(EntryKind)
    names = {spec.table for spec in service.TABLES.values()}
    assert names == {
        "business_locations",
        "business_hours",
        "services",
        "employees",
        "policies",
        "faqs",
        "preferences",
        "receptionist_configuration",
    }


# The receptionist's configuration (T301) ---------------------------------------


def _rule(condition: str, action: str = "hand_off") -> dict[str, str]:
    return {"condition": condition, "action": action}


def test_the_configuration_defaults_are_what_the_owner_gets_before_choosing() -> None:
    config = models.ConfigurationData()
    assert (config.take_message, config.handoff) == (True, True)
    assert (config.capture_lead, config.book, config.upselling) == (False, False, False)
    assert config.outside_hours is models.OutsideHours.AS_USUAL
    assert [(r.condition.value, r.action.value) for r in config.handoff_rules] == [
        ("asks_for_person", "hand_off"),
        ("complaint", "hand_off"),
    ]
    # Each caller gets its own list: one save never changes another's defaults.
    assert models.ConfigurationData().handoff_rules is not config.handoff_rules


CONFIGURATION_REFUSED: dict[str, dict[str, Any]] = {
    "message_off": {"take_message": False},
    "message_a_string": {"take_message": "true"},
    "unknown_outside_hours": {"outside_hours": "closed"},
    "a_switch_that_is_text": {"book": "yes"},
    "a_switch_that_is_a_number": {"capture_lead": 1},
    "unknown_condition": {"handoff_rules": [_rule("whenever")]},
    "unknown_action": {"handoff_rules": [_rule("complaint", "ignore")]},
    "a_rule_without_action": {"handoff_rules": [{"condition": "complaint"}]},
    "a_rule_with_more": {"handoff_rules": [{**_rule("complaint"), "note": "x"}]},
    "one_condition_twice": {
        "handoff_rules": [_rule("complaint"), _rule("complaint", "take_message")]
    },
    "eleven_rules": {"handoff_rules": [_rule("complaint")] * 11},
    "an_unknown_field": {"voice": True},
}


@pytest.mark.parametrize("name", list(CONFIGURATION_REFUSED))
def test_a_configuration_the_database_would_refuse_is_refused_first(name: str) -> None:
    with pytest.raises(ValidationError):
        models.ConfigurationData.model_validate(CONFIGURATION_REFUSED[name])


def test_every_condition_may_have_its_one_rule_and_none_is_allowed() -> None:
    every = [_rule(c.value, "take_message") for c in models.HandoffCondition]
    assert len(models.ConfigurationData(handoff_rules=every).handoff_rules) == 4  # type: ignore[arg-type]
    assert models.ConfigurationData(handoff_rules=[]).handoff_rules == []


def test_a_configuration_error_names_the_rule_and_never_carries_its_value() -> None:
    with pytest.raises(ValidationError) as refused:
        models.ConfigurationData.model_validate(
            CONFIGURATION_REFUSED["one_condition_twice"]
        )
    assert refused.value.errors()[0]["loc"] == ("handoff_rules", 1, "condition")


def test_a_configuration_is_owner_only() -> None:
    assert models.OWNER_ONLY == {EntryKind.CONFIGURATION}
    # The kinds a suggestion or the interview can be about are the others, no more.
    assert {kind.value for kind in models.ReviewKind} == {
        kind.value for kind in EntryKind if kind not in models.OWNER_ONLY
    }
