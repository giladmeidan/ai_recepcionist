"""The match key of a proposal (T201): what two sources are compared by. The JSON form
of an entry is proved by `tests/integration/test_owner_changes.py`, which undoes every
kind."""

import re
from typing import Any

import pytest
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.proposals.entries import match_key

SAME: list[tuple[str, str]] = [
    ("תספורת  אישה", "תספורת\u00a0אישה"),  # any run of any space
    ("\u200fצבע\u200d", "צבע"),  # invisible marks
    ("Gel", "gel"),
    ("\ufb2a", "ש\u05c1"),  # one letter with its dot, and the two written apart
    ("caf\u00e9", "cafe\u0301"),
    ("a\nb", "a b"),
]


@pytest.mark.parametrize(("one", "other"), SAME)
def test_the_same_words_give_the_same_key(one: str, other: str) -> None:
    def key(name: str) -> str | None:
        return match_key(EntryKind.SERVICE, {"name": name, "duration_minutes": 5})

    assert key(one) == key(other) is not None
    assert key(one) != key(one + " x")


@pytest.mark.parametrize(
    ("kind", "fields", "key"),
    [
        (EntryKind.LOCATION, {"city": "חיפה"}, "location"),
        (EntryKind.PREFERENCES, {}, "preferences"),
        (EntryKind.HOURS, {"weekday": 0, "on_date": None}, "0"),
        (EntryKind.HOURS, {"weekday": None, "on_date": "2027-04-22"}, "2027-04-22"),
        (EntryKind.EMPLOYEE, {"name": "דנה", "role": "x"}, "דנה"),
        (EntryKind.POLICY, {"topic": "no_show", "statement": "x"}, "no_show"),
        (EntryKind.FAQ, {"question": "יש חניה?", "answer": "x"}, "יש חניה?"),
        # Nothing left to compare: a name stored before the text rules, or no key.
        (EntryKind.SERVICE, {"name": "\u200b"}, None),
        (EntryKind.SERVICE, {"price_kind": "fixed"}, None),
    ],
)
def test_the_key_of_each_kind(
    kind: EntryKind, fields: dict[str, Any], key: str | None
) -> None:
    assert match_key(kind, fields) == key


def test_the_longest_question_still_fits_the_column() -> None:
    """Each of these letters is three once it is normalised: 300 of them are over the
    600 the `proposals.match_key` check allows, and a cut key must not end in a
    space."""
    for letter in ("\ufb2c", "\ufb03", "\ufb2c "):
        key = match_key(EntryKind.FAQ, {"question": (letter * 300)[:300]})
        assert key is not None and len(key) <= 600
        assert re.fullmatch(r"\S([^\r\n]*\S)?", key)
