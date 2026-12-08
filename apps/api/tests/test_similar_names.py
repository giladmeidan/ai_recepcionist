"""Near names (T209): which two names of a service or an employee a person is asked
about ("maybe the same?"). Pure code, no model. What the answer does to a suggestion
(the list `similar`, the bulk block) is in `test_suggestion_rules.py` and the
integration tests."""

import pytest
from aibos_api.modules.proposals.similar import near_key


def near(one: str, other: str) -> bool:
    key = near_key(one)
    return key is not None and key == near_key(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        # The brief's pairs: a plural, an irregular plural, a prefix, another plural,
        # a hyphen, a geresh against an apostrophe.
        ("תספורת גבר", "תספורת גברים"),
        ("תספורת אישה", "תספורת נשים"),
        ("צבע שורשים", "צבע לשורשים"),
        ("גוון", "גוונים"),
        ("החלקה יפנית", "החלקה-יפנית"),
        ("בלייאז׳", "בלייאז'"),
        # The rest of what is ignored.
        ("החלקה יפנית", "החלקה־יפנית"),  # maqaf
        ("ת״א", "תא"),  # gershayim
        ('בלייאז"', "בלייאז"),
        ("פן", "הפן"),  # a leading ה
        ("תספורת", "ותספורת"),  # a leading ו, three letters remain
        ("מניקור", "למניקור"),
        ("ילדות", "ילד"),  # ות
        ("אישה", "אשה"),  # the two spellings
        ("תספורת נשים", "תספורת האישה"),
        ("ילדים", "ילד"),
        ("בנות", "בת"),
        ("צבע  שורשים.", "צבע שורשים"),  # spaces and a stop
        ("Gel Nails", "gel nails"),
        ("תספורת\u200f גבר", "תספורת גבר"),  # an invisible mark
        ("מספרים", "מספר"),  # the final mem before it is cut
    ],
)
def test_near_names_are_the_same_name_to_a_person(one: str, other: str) -> None:
    assert near(one, other)
    assert near(other, one)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("החלקה יפנית", "החלקה אורגנית"),
        ("תספורת נשים", "תספורת ילדים"),
        ("צבע", "צבע שורשים"),
        ("פן", "פן קצר"),
        ("מיכל", "מיכאל"),
        ("דנה", "דנית"),
        # A one- or two-letter rest is a word, not a prefix and a word.
        ("לק", "ק"),
        ("ורד", "רד"),
        ("בן", "ב"),
        ("גבר", "גברת"),
        ("תספורת", "ספורת"),  # ת is not a prefix we cut
    ],
)
def test_other_names_are_never_offered_as_the_same(one: str, other: str) -> None:
    assert not near(one, other)


@pytest.mark.parametrize("name", ["", "   ", "-", "״'׳", "\u200f"])
def test_a_name_with_nothing_to_compare_has_no_key(name: str) -> None:
    assert near_key(name) is None
