"""The tools' input rules (T105 step 2), hermetic: text, phone and the registry shape.

What is pinned: a name, message or summary is trimmed and free of control characters;
a phone is read to E.164 from the Israeli local forms and from international ones, and
is accepted from the model only when its digits are in the customer's own messages
(spread over spaces, dashes or two messages included); the registry holds two tools
with the contract's fields; and a refusal never carries the model's text.
"""

import pytest
from aibos_api.modules.tools import (
    REGISTRY,
    HandoffInput,
    TakeMessageInput,
    describe_tools,
    normalize_phone,
    phone_in_texts,
)
from aibos_api.modules.tools.booking import event_description
from aibos_api.modules.tools.validation import clean_text, display_phone
from pydantic import ValidationError

# --- text ---------------------------------------------------------------------------


def test_text_is_trimmed_and_its_whitespace_collapsed() -> None:
    assert clean_text("  דנה \n  כהן\t") == "דנה כהן"


@pytest.mark.parametrize(
    "bad",
    [
        "a\x00b",
        "a\x07b",
        "a\x1bb",
        "a" + chr(0x202E) + "b",  # a right-to-left override
        "a" + chr(0x2067) + "b",  # a right-to-left isolate
        "a\ud800b",
        "   ",
        "",
    ],
)
def test_text_refuses_control_characters_and_blank(bad: str) -> None:
    with pytest.raises(ValueError) as caught:
        clean_text(bad)
    assert str(caught.value) in {
        "the text is blank",
        "the text holds a character that is not allowed",
    }


def test_a_hebrew_mark_is_not_a_control_character() -> None:
    mark = "שלום" + chr(0x200F)
    assert clean_text(mark) == mark


def test_the_inputs_bound_every_text() -> None:
    ok = {"name": "דנה", "phone": "050-1234567", "message": "תחזרו אליי"}
    assert TakeMessageInput.model_validate(ok).name == "דנה"
    for field, limit in (("name", 100), ("message", 1000)):
        with pytest.raises(ValidationError):
            TakeMessageInput.model_validate({**ok, field: "א" * (limit + 1)})
        TakeMessageInput.model_validate({**ok, field: "א" * limit})
    with pytest.raises(ValidationError):
        TakeMessageInput.model_validate({**ok, "extra": "x"})
    with pytest.raises(ValidationError):
        HandoffInput.model_validate({"reason": "customer_requested", "summary": ""})
    with pytest.raises(ValidationError):
        HandoffInput.model_validate({"reason": "Not A Code", "summary": "x"})
    with pytest.raises(ValidationError):
        HandoffInput.model_validate({"reason": "other", "summary": "א" * 501})


def test_a_validation_error_never_holds_the_input() -> None:
    secret = "SECRET-NAME-\x00"
    with pytest.raises(ValidationError) as caught:
        TakeMessageInput.model_validate({"name": secret, "phone": None, "message": "x"})
    assert "SECRET-NAME" not in str(caught.value)
    assert "SECRET-NAME" not in repr(caught.value.errors(include_input=False))


# --- phone --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("written", "e164"),
    [
        ("050-1234567", "+972501234567"),
        ("0501234567", "+972501234567"),
        ("050 123 4567", "+972501234567"),
        ("050.123.4567", "+972501234567"),
        ("(050) 123-4567", "+972501234567"),
        ("+972501234567", "+972501234567"),
        ("+972 50-123-4567", "+972501234567"),
        ("972501234567", "+972501234567"),
        ("00972501234567", "+972501234567"),
        ("+972 (0)50 123 4567", "+972501234567"),
        ("03-5551234", "+97235551234"),
        ("02 5551234", "+97225551234"),
        ("0722345678", "+972722345678"),
        ("+1 415 555 2671", "+14155552671"),
        ("0044 20 7946 0958", "+442079460958"),
    ],
)
def test_a_phone_is_read_to_e164(written: str, e164: str) -> None:
    assert normalize_phone(written) == e164


@pytest.mark.parametrize(
    "written",
    [
        "",
        "123",
        "050-123",  # too short
        "05012345678901",  # too long for a local number
        "0001234567",
        "+0501234567",
        "phone",
        "050-123-4567 or 052-111-2222",  # two numbers is not one
        "+972 0 50",
        "1234567",  # no country, no leading zero: not a number we can place
        "+972501234567890123",
        # A digit missing (C5): a mobile or 07x number has nine national digits, a
        # landline eight, and a number nobody can call is not valid.
        "050-123456",
        "05012345",
        "072-123456",
        "0355512345",  # nine digits is too many for a landline
        "0212345",
    ],
)
def test_a_text_that_is_not_one_phone_is_refused(written: str) -> None:
    assert normalize_phone(written) is None


@pytest.mark.parametrize(
    ("e164", "shown"),
    [
        ("+972501234567", "050-123-4567"),  # a 9-digit national number: 0NN-NNN-NNNN
        ("+972771234567", "077-123-4567"),
        ("+97231234567", "03-123-4567"),  # an 8-digit one: 0N-NNN-NNNN
        ("+972721234567", "072-123-4567"),
        ("+14155550123", "+14155550123"),  # any other number, as stored
        ("+442071234567", "+442071234567"),
    ],
)
def test_a_phone_is_shown_as_the_owner_dials_it(e164: str, shown: str) -> None:
    assert display_phone(e164) == shown


def test_the_event_description_is_the_phone_line_or_none() -> None:
    assert event_description("+972501234567") == "טלפון: 050-123-4567"
    assert event_description("+14155550123") == "טלפון: +14155550123"
    assert event_description("") is None


def test_the_phone_must_be_in_the_customers_own_messages() -> None:
    texts = ["שלום, אני דנה", "הטלפון שלי 050-1234567 תודה"]
    assert phone_in_texts("+972501234567", texts)
    assert not phone_in_texts("+972501234568", texts)
    assert not phone_in_texts("+972501234567", [])
    assert not phone_in_texts("+972501234567", ["שלום", "תודה"])


DASHES = {
    "en dash": chr(0x2013),
    "non-breaking hyphen": chr(0x2011),
    "Hebrew maqaf": chr(0x05BE),
    "minus sign": chr(0x2212),
    "figure dash": chr(0x2012),
}
LRM, RLM, RLE = chr(0x200E), chr(0x200F), chr(0x202B)


@pytest.mark.parametrize("dash", DASHES.values(), ids=DASHES.keys())
def test_a_pasted_number_with_another_dash_is_read_like_any_other(dash: str) -> None:
    assert normalize_phone(f"050{dash}1234567") == "+972501234567"
    assert phone_in_texts("+972501234567", [f"המספר 050{dash}123{dash}4567 תודה"])


@pytest.mark.parametrize("mark", [LRM, RLM, RLE], ids=["lrm", "rlm", "rle"])
def test_a_number_that_starts_with_a_direction_mark_is_read_as_written(
    mark: str,
) -> None:
    """The model copies the number 'exactly as written', and a phone pasted from a
    right-to-left page carries such a mark in front."""
    assert normalize_phone(f"{mark}050-1234567") == "+972501234567"
    assert normalize_phone(f"050-1234567{mark}") == "+972501234567"
    assert phone_in_texts("+972501234567", [f"{mark}050-1234567{mark}"])


def test_nine_digits_after_a_landline_prefix_are_not_found_in_a_longer_figure() -> None:
    texts = ["03-5551234 5 בבוקר"]
    assert not phone_in_texts("+972355512345", texts)  # was accepted before
    assert phone_in_texts("+97235551234", texts)


@pytest.mark.parametrize(
    "texts",
    [
        ["0501234567"],
        ["050 123 4567"],
        ["+972 50 123 4567"],
        ["00972-50-123-4567"],
        ["(050) 123 4567."],
        ["הנה: 050-123-4567, תתקשרו"],
        ["050 1234567", "זה המספר"],
        ["המספר שלי 050", "1234567"],  # spread over two messages
        ["050-123", "4567 ."],
        ["מספר 0501234567 ושם דנה"],
    ],
)
def test_local_and_international_forms_are_the_same_number(texts: list[str]) -> None:
    assert phone_in_texts("+972501234567", texts)


def test_digits_that_are_only_part_of_a_longer_number_or_two_numbers_do_not_count() -> (
    None
):
    # The model's number is a slice of a longer figure the customer wrote.
    assert not phone_in_texts("+972501234567", ["קוד 972501234567890"])
    # Digits split by words are two different numbers.
    assert not phone_in_texts("+972501234567", ["050 ואחר כך 1234567"])
    # The price of a haircut is not a phone.
    assert not phone_in_texts("+972501234567", ["כמה עולה 120 או 50 ו 1234567"])


def test_a_prefix_of_the_next_message_does_not_join_unless_it_starts_it() -> None:
    assert not phone_in_texts("+972501234567", ["המספר 050 הוא", "1234567 שקל"])


# --- the registry -------------------------------------------------------------------


def test_the_registry_holds_the_two_tools_with_the_contract_fields() -> None:
    assert sorted(REGISTRY) == ["handoff_to_human", "take_message"]
    take, handoff = REGISTRY["take_message"], REGISTRY["handoff_to_human"]
    assert (take.version, handoff.version) == (1, 1)
    assert take.idempotency == "input" and handoff.idempotency == "conversation"
    assert take.runs_in_simulation and handoff.runs_in_simulation
    assert take.permission != handoff.permission
    assert take.audit_action.value == "message.taken"
    assert handoff.audit_action.value == "handoff.requested"
    assert take.outcome == "message_taken" and handoff.outcome == "handed_off"
    for definition in REGISTRY.values():
        assert definition.input_model and definition.output_model
        assert definition.description.endswith(".")


def test_the_descriptions_for_the_model_are_stable_and_sorted() -> None:
    first, again = describe_tools(), describe_tools()
    assert first == again
    assert [d.name for d in first] == ["handoff_to_human", "take_message"]
    for described in first:
        assert described.input_schema["type"] == "object"
        assert described.input_schema["additionalProperties"] is False
