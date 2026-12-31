"""The inbox's pure parts (T309 step 3, ADR-042): which outcome a chat gets, the list's
cursor, the page size's bounds and what an owner's reply may hold. No database: the
routes, the grouping of chats by contact and what they write are
`tests/integration/test_conversations_inbox.py`."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.channels.inbox_reads import (
    CursorError,
    decode_cursor,
    encode_cursor,
    outcome_of,
)
from aibos_api.modules.channels.staff import ReplyRequest, clean_reply_text
from pydantic import ValidationError

NONE = {
    "handoffs": 0,
    "bookings": 0,
    "messages_taken": 0,
    "leads": 0,
    "unanswered": 0,
    "failures": 0,
}


def outcome(
    counts: dict[str, int] | None = None,
    *,
    paused: bool = False,
    answered: bool = False,
) -> str:
    return outcome_of(paused=paused, answered=answered, **{**NONE, **(counts or {})})


# --- the outcome: the first that holds, in the brief's order ------------------------


def test_an_empty_chat_is_answered() -> None:
    assert outcome() == "answered"


def test_each_outcome_wins_over_every_one_below_it() -> None:
    order = [
        ("handoffs", "handed_off"),
        ("bookings", "booked"),
        ("messages_taken", "message_taken"),
        ("leads", "lead"),
        ("unanswered", "unanswered"),
        ("failures", "failed"),
    ]
    assert outcome({k: 1 for k, _ in order}, paused=True) == "paused"
    for position, (key, expected) in enumerate(order):
        # this one and all below it are set: it is the first that holds
        counts = {k: 3 for k, _ in order[position:]}
        assert outcome(counts) == expected, key
        assert outcome({key: 1}) == expected, key


def test_a_paused_chat_is_paused_even_with_no_other_row() -> None:
    assert outcome(paused=True) == "paused"


def test_a_paused_chat_the_team_answered_says_so_and_only_a_paused_one() -> None:
    assert outcome({"bookings": 1}, paused=True, answered=True) == "staff_answered"
    assert outcome({"bookings": 1}, answered=True) == "booked"


# --- the cursor ---------------------------------------------------------------------


def test_a_cursor_round_trips_with_the_microseconds() -> None:
    when = datetime(2026, 12, 17, 9, 30, 15, 123456, tzinfo=UTC)
    contact = uuid.uuid4()
    for rank in (0, 1, 2):
        found = decode_cursor(encode_cursor(rank, when, contact))
        assert (found.rank, found.at, found.contact_id) == (rank, when, contact)


@pytest.mark.parametrize(
    "bad",
    ["", "not base64!", "e30", "W10", "WzEsIjIwMjYiLCJ4Il0"],
)
def test_a_cursor_that_is_not_ours_is_refused(bad: str) -> None:
    with pytest.raises(CursorError):
        decode_cursor(bad)


def test_a_cursor_without_a_zone_is_refused() -> None:
    import base64
    import json

    naked = base64.urlsafe_b64encode(
        json.dumps([0, "2026-12-17T09:30:00", str(uuid.uuid4())]).encode()
    ).decode()
    with pytest.raises(CursorError):
        decode_cursor(naked)


# --- the page size is a bounded setting ---------------------------------------------


def test_the_page_size_defaults_to_25_and_is_bounded_from_10_to_100(
    make_settings: Callable[..., Settings],
) -> None:
    assert make_settings().inbox_page_size == 25
    for good in (10, 100, 40):
        assert make_settings(inbox_page_size=good).inbox_page_size == good
    for bad in (9, 101, 0, -5):
        with pytest.raises(ValidationError, match="inbox_page_size"):
            make_settings(inbox_page_size=bad)


def test_the_detail_limits_are_bounded_settings_with_the_old_values_as_defaults(
    make_settings: Callable[..., Settings],
) -> None:
    """The longest list inside one chat's detail (200) and the bookings listed (50) were
    code constants; each is a setting with bounds now."""
    assert make_settings().inbox_detail_limit == 200
    assert make_settings().inbox_bookings_limit == 50
    for good in (20, 1000, 300):
        assert make_settings(inbox_detail_limit=good).inbox_detail_limit == good
    for bad in (19, 1001, 0, -1):
        with pytest.raises(ValidationError, match="inbox_detail_limit"):
            make_settings(inbox_detail_limit=bad)
    for good in (5, 200, 80):
        assert make_settings(inbox_bookings_limit=good).inbox_bookings_limit == good
    for bad in (4, 201, 0, -1):
        with pytest.raises(ValidationError, match="inbox_bookings_limit"):
            make_settings(inbox_bookings_limit=bad)


def test_env_example_lists_the_inbox_settings() -> None:
    from pathlib import Path

    example = (Path(__file__).resolve().parents[3] / ".env.example").read_text(
        encoding="utf-8"
    )
    for name in ("INBOX_PAGE_SIZE", "INBOX_DETAIL_LIMIT", "INBOX_BOOKINGS_LIMIT"):
        assert f"# {name}=" in example


# --- what an owner's reply may hold -------------------------------------------------


def test_a_line_break_is_kept_and_a_windows_one_is_folded() -> None:
    assert clean_reply_text("שלום\r\nמה שלומך\nבסדר") == "שלום\nמה שלומך\nבסדר"


def test_the_edges_are_trimmed() -> None:
    assert clean_reply_text("  \n היי \n ") == "היי"


@pytest.mark.parametrize("bad", ["", "   ", "\n\n", "\r\n"])
def test_an_empty_reply_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="empty"):
        clean_reply_text(bad)


def test_the_limit_is_4096_characters_after_the_fold() -> None:
    assert len(clean_reply_text("א" * 4096)) == 4096
    with pytest.raises(ValueError, match="long"):
        clean_reply_text("א" * 4097)


@pytest.mark.parametrize(
    "bad", ["a\tb", "a\rb", "a\x00b", "a\x1bb", "a\x7fb", "a\x85b", "a\x0bb"]
)
def test_any_other_control_character_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="control"):
        clean_reply_text(bad)


@pytest.mark.parametrize("bad", ["a\ud800b", "\udfff", "x\udc00"])
def test_a_lone_surrogate_is_refused_not_stored(bad: str) -> None:
    """It cannot be written as UTF-8 (the database or the provider would fail on it)."""
    with pytest.raises(ValueError, match="valid text"):
        clean_reply_text(bad)
    with pytest.raises(ValidationError) as caught:
        ReplyRequest(text=bad, client_key="k")
    assert bad not in str(caught.value)


def test_the_request_checks_the_text_and_the_key() -> None:
    made = ReplyRequest(text="שלום\r\nעולם", client_key="abc-123_X")
    assert made.text == "שלום\nעולם"
    for bad_key in ("", "a b", "א", "x" * 65, "a/b"):
        with pytest.raises(ValidationError):
            ReplyRequest(text="hi", client_key=bad_key)
    with pytest.raises(ValidationError):
        ReplyRequest(text="hi", client_key="k", extra="x")  # type: ignore[call-arg]
    with pytest.raises(ValidationError) as caught:
        ReplyRequest(text="a\tb", client_key="k")
    assert "a\tb" not in str(caught.value)  # never the owner's text in an error
