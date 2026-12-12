"""`MessagingPort`, its fake, the signature checks and the phone rule (T315 step 2)."""

import uuid

import pytest
from aibos_api.modules.channels import (
    ButtonsMessage,
    Choice,
    FakeMessaging,
    ListMessage,
    MessagingCapabilities,
    MessagingCode,
    MessagingError,
    TextMessage,
    sign,
    verify_signature,
    verify_token_matches,
)
from aibos_api.modules.receptionist import ContactRecord, contact_for_core
from aibos_api.modules.receptionist.contacts import normalize_phone
from aibos_api.modules.receptionist.models import Contact

pytestmark = pytest.mark.anyio

SECRET = "test-app-secret"
BODY = b'{"entry": [{"id": "1"}]}'
ACCOUNT = "104000000000001"
USER = "BSUID.1"


def choices(count: int, title: str = "תספורת") -> tuple[Choice, ...]:
    return tuple(Choice(f"c{n}", f"{title}{n}") for n in range(count))


# --- the signature and the verify token ---


def test_a_signature_of_the_raw_bytes_verifies() -> None:
    header = sign(SECRET, BODY)
    assert header.startswith("sha256=") and len(header) == len("sha256=") + 64
    assert verify_signature(SECRET, BODY, header)


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "sha256=",
        "sha256=" + "0" * 64,
        "sha1=" + sign(SECRET, BODY)[7:],
        sign(SECRET, BODY)[7:],  # no prefix
        sign(SECRET, BODY).upper(),
        sign("another-secret", BODY),
        sign(SECRET, BODY + b" "),  # another body
    ],
)
def test_a_missing_malformed_or_wrong_signature_is_refused(header: str | None) -> None:
    assert not verify_signature(SECRET, BODY, header)


def test_a_process_with_no_secret_verifies_nothing() -> None:
    """An empty secret signs everything the same way: it must refuse, not accept."""
    assert not verify_signature("", BODY, sign("", BODY))


def test_a_non_ascii_header_is_refused_not_raised() -> None:
    assert not verify_signature(SECRET, BODY, "sha256=" + "é" * 64)


def test_the_verify_token_matches_only_itself() -> None:
    assert verify_token_matches("tok", "tok")
    assert not verify_token_matches("tok", "tok ")
    assert not verify_token_matches("tok", None)
    assert not verify_token_matches("tok", "")
    assert not verify_token_matches("", "")
    assert not verify_token_matches("", None)


# --- the fake and the limits ---


async def test_the_fake_records_what_it_sends_in_order() -> None:
    port = FakeMessaging(SECRET)
    first = await port.send_text(ACCOUNT, USER, TextMessage("היי"))
    second = await port.send_buttons(ACCOUNT, USER, ButtonsMessage("בחרו", choices(3)))
    third = await port.send_list(
        ACCOUNT, USER, ListMessage("שעות", "בחירה", choices(10))
    )
    assert [s.provider_message_id for s in port.sent] == [
        first.provider_message_id,
        second.provider_message_id,
        third.provider_message_id,
    ]
    assert len({first.provider_message_id, second.provider_message_id}) == 2
    assert [type(s.message) for s in port.sent] == [
        TextMessage,
        ButtonsMessage,
        ListMessage,
    ]
    assert port.verify_signature(BODY, sign(SECRET, BODY))
    assert not port.verify_signature(BODY, None)


@pytest.mark.parametrize(
    "make",
    [
        lambda: TextMessage(""),
        lambda: TextMessage("א" * 4097),
        lambda: ButtonsMessage("x", ()),
        lambda: ButtonsMessage("x", choices(4)),
        lambda: ButtonsMessage("x" * 1025, choices(1)),
        lambda: ButtonsMessage("x", (Choice("a", "א" * 21),)),
        lambda: ButtonsMessage("x", (Choice("a", ""),)),
        lambda: ButtonsMessage("x", (Choice("a" * 257, "ok"),)),
        lambda: ButtonsMessage("x", (Choice("a", "one"), Choice("a", "two"))),
        lambda: ListMessage("x", "בחירה", choices(11)),
        lambda: ListMessage("x", "בחירה", ()),
        lambda: ListMessage("x", "ב" * 21, choices(2)),
        lambda: ListMessage("x", "בחירה", (Choice("a", "א" * 25),)),
        lambda: ListMessage("x", "בחירה", (Choice("a" * 201, "ok"),)),
        lambda: ListMessage("x" * 1025, "בחירה", choices(2)),
    ],
)
async def test_a_message_over_the_channels_limits_is_refused_and_not_recorded(
    make: object,
) -> None:
    message = make()  # type: ignore[operator]
    port = FakeMessaging(SECRET)
    with pytest.raises(MessagingError) as raised:
        if isinstance(message, TextMessage):
            await port.send_text(ACCOUNT, USER, message)
        elif isinstance(message, ButtonsMessage):
            await port.send_buttons(ACCOUNT, USER, message)
        else:
            await port.send_list(ACCOUNT, USER, message)
    assert raised.value.code is MessagingCode.BAD_REQUEST
    assert port.sent == []


async def test_the_limits_are_inclusive_and_come_from_the_capabilities() -> None:
    port = FakeMessaging(SECRET)
    caps = port.capabilities
    assert (caps.max_buttons, caps.button_title_chars, caps.max_list_rows) == (
        3,
        20,
        10,
    )
    assert (caps.row_title_chars, caps.body_chars, caps.window_hours) == (24, 1024, 24)
    await port.send_buttons(
        ACCOUNT, USER, ButtonsMessage("x" * 1024, (Choice("a" * 256, "ת" * 20),))
    )
    await port.send_list(
        ACCOUNT, USER, ListMessage("x", "ת" * 20, (Choice("a" * 200, "ת" * 24),))
    )
    tight = FakeMessaging(SECRET, MessagingCapabilities(max_buttons=1))
    with pytest.raises(MessagingError):
        await tight.send_buttons(ACCOUNT, USER, ButtonsMessage("x", choices(2)))


async def test_a_refusal_sends_nothing_and_an_unknown_result_may_have_sent_it() -> None:
    port = FakeMessaging(SECRET)
    port.fail_next(MessagingCode.REFUSED)
    port.fail_next(MessagingCode.UNKNOWN)
    with pytest.raises(MessagingError) as refused:
        await port.send_text(ACCOUNT, USER, TextMessage("a"))
    assert refused.value.code is MessagingCode.REFUSED and port.sent == []
    with pytest.raises(MessagingError) as unknown:
        await port.send_text(ACCOUNT, USER, TextMessage("b"))
    assert unknown.value.code is MessagingCode.UNKNOWN
    assert [s.message for s in port.sent] == [TextMessage("b")]  # it did reach her
    await port.send_text(ACCOUNT, USER, TextMessage("c"))  # the script is used up


# --- the phone ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("972501234567", "+972501234567"),
        ("+972501234567", "+972501234567"),
        (" 972501234567 ", "+972501234567"),
        (None, None),
        ("", None),
        ("0501234567", None),  # a local number is not E.164, never repaired
        ("97250abc", None),
        ("+0501234567", None),
        ("123456", None),
        ("1" * 16, None),
        ("+972 50 123 4567", None),
    ],
)
def test_a_phone_is_e164_or_nothing(raw: str | None, expected: str | None) -> None:
    assert normalize_phone(raw) == expected


def test_the_core_is_told_a_phone_only_when_the_channel_verified_it() -> None:
    contact = uuid.uuid4()
    assert contact_for_core(ContactRecord(contact, "+972501234567", True)) == Contact(
        phone="+972501234567"
    )
    assert contact_for_core(ContactRecord(contact, "+972501234567", False)) == Contact()
    assert contact_for_core(ContactRecord(contact, None, False)) == Contact()
