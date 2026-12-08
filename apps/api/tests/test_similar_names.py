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
        ("תספורת פן", "תספורת הפן"),  # a leading ה, in a name of two words
        ("תספורת ומניקור", "תספורת מניקור"),  # a leading ו, three letters remain
        ("צבע מניקור", "צבע למניקור"),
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
        # A name that begins with ה, ו or ל is a name (T209 review); so is a one-word
        # service; a plural needs three letters left.
        ("לירון", "ירון"),
        ("הילה", "ילה"),
        ("ליאור", "יאור"),
        ("הדר", "דר"),
        ("פן", "פנים"),
        ("פן", "הפן"),
        ("תספורת", "ותספורת"),
    ],
)
def test_other_names_are_never_offered_as_the_same(one: str, other: str) -> None:
    assert not near(one, other)


def test_the_name_of_a_person_never_loses_its_first_letter_even_after_a_space() -> None:
    assert near_key("דנה הדר", person=True) != near_key("דנה דר", person=True)
    assert near_key("דנה הדר") == near_key("דנה דר")  # a service: two words, a prefix


@pytest.mark.parametrize("name", ["", "   ", "-", "״'׳", "\u200f"])
def test_a_name_with_nothing_to_compare_has_no_key(name: str) -> None:
    assert near_key(name) is None
