"""What a suggestion may hold, and what it would do to the Brain (T201 step 3): the pure
parts of `proposals`. What is written, and when, is
`tests/integration/test_suggestions.py`."""

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.brain.models import Entry, EntryKind
from aibos_api.modules.brain.service import TABLES, entry_of
from aibos_api.modules.proposals.amounts import AmountMismatch, price_mismatch
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.rules import (
    BulkBlock,
    KnownEntries,
    NearName,
    Suggested,
    disagreements,
    duplicates,
    foresee,
    id_of,
    similar_names,
)
from aibos_api.modules.proposals.suggest import Suggestion
from pydantic import ValidationError

Json = dict[str, Any]
CLOSED = {
    "is_closed": True,
    "opens_at": None,
    "closes_at": None,
    "break_starts_at": None,
    "break_ends_at": None,
}
OPEN = {**CLOSED, "is_closed": False, "opens_at": "09:00", "closes_at": "17:00"}


def made(kind: str, fields: Json, **found: Any) -> Suggestion:
    # Preferences come only from the interview (T206); everything else from a site.
    source = "interview" if kind == "preferences" else "website"
    return Suggestion.model_validate(
        {"kind": kind, "fields": fields, "source": source, **found}
    )


# --- what it may hold -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "given", "kept"),
    [
        # Only what is stated: no null for the others.
        ("service", {"name": " \u200fצבע "}, {"name": "צבע"}),
        (
            "service",
            {"name": "צבע", "duration_minutes": 30, "description": None},
            {"name": "צבע", "duration_minutes": 30},
        ),
        # Kind and amount go together, the amount in the form the Brain holds.
        (
            "service",
            {"name": "צבע", "price_kind": "from", "price_amount": 120},
            {"name": "צבע", "price_kind": "from", "price_amount": "120.00"},
        ),
        (
            "service",
            {"name": "צבע", "price_kind": "on_consultation"},
            {"name": "צבע", "price_kind": "on_consultation", "price_amount": None},
        ),
        # All that says when a day is open goes together.
        (
            "hours",
            {"weekday": 5, "opens_at": "09:00", "closes_at": "17:00"},
            {"weekday": 5, **OPEN},
        ),
        (
            "hours",
            {"on_date": "2027-04-22", "is_closed": True},
            {"on_date": "2027-04-22", **CLOSED},
        ),
        ("hours", {"weekday": 0, "note": "חג"}, {"weekday": 0, "note": "חג"}),
        # Part of an entry that needs more: it can fill one that is there.
        ("location", {"phone": "04-1"}, {"phone": "04-1"}),
        ("preferences", {"tone": "חם"}, {"tone": "חם"}),
        (
            "policy",
            {"topic": "no_show", "statement": "a\r\nb"},
            {"topic": "no_show", "statement": "a\nb"},
        ),
    ],
)
def test_a_suggestion_keeps_only_what_is_stated_cleaned_as_the_brain_does(
    kind: str, given: Json, kept: Json
) -> None:
    assert made(kind, given).fields == kept


@pytest.mark.parametrize(
    ("kind", "fields", "place"),
    [
        # An unknown field, a null one too, and what only the server makes.
        ("service", {"name": "צבע", "status": "approved"}, ("fields", "status")),
        ("service", {"name": "צבע", "source": None}, ("fields", "source")),
        ("service", {"price_kind": "on_consultation"}, ("fields", "name")),
        ("policy", {"topic": "parking", "statement": "x"}, ("fields", "topic")),
        ("service", {"name": "x" * 121}, ("fields", "name")),
        (
            "service",
            {"name": "x", "duration_minutes": 0},
            ("fields", "duration_minutes"),
        ),
        # Half a price, half a day, two days, no day.
        ("service", {"name": "x", "price_amount": 5}, ("fields",)),
        ("service", {"name": "x", "price_kind": "fixed"}, ("fields",)),
        ("hours", {"weekday": 1, "opens_at": "09:00"}, ("fields",)),
        ("hours", {"weekday": 1, "on_date": "2027-04-22", **CLOSED}, ("fields",)),
        ("hours", {"note": "x"}, ("fields",)),
        ("preferences", {"languages": ["en"]}, ("fields",)),
        # A name and nothing about it; nothing at all.
        ("faq", {"question": "x"}, ("fields",)),
        ("policy", {"topic": "pets"}, ("fields",)),
        ("hours", {"weekday": 1}, ("fields",)),
        ("location", {}, ("fields",)),
        ("preferences", {"tone": None}, ("fields",)),
        ("knowledge", {"x": 1}, ("kind",)),
    ],
)
def test_a_bad_suggestion_is_refused_by_its_place_and_never_quoted(
    kind: str, fields: Json, place: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError) as refused:
        made(kind, fields)
    assert [error["loc"] for error in refused.value.errors()] == [place]
    assert "x" * 121 not in str(refused.value)


@pytest.mark.parametrize(
    ("found", "place"),
    [
        ({"source": "owner"}, ("source",)),
        ({"status": "approved"}, ("status",)),
        ({"decided_by": str(uuid.uuid4())}, ("decided_by",)),
        ({"confidence": "certain"}, ("confidence",)),
        ({"quote": "x" * 2001}, ("quote",)),
        ({"quote": "a\x00b"}, ("quote",)),
        ({"source_name": "a\nb"}, ("source_name",)),
        ({"source_place": "x" * 2001}, ("source_place",)),
        ({"source_date": "2026-12-04"}, ()),
        ({"source_date_kind": "read"}, ()),
        ({"source_date": "1999-12-31", "source_date_kind": "read"}, ("source_date",)),
    ],
)
def test_where_it_was_found_is_bounded_and_is_never_the_owner(
    found: Json, place: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError) as refused:
        made("service", {"name": "צבע"}, **found)
    assert [error["loc"] for error in refused.value.errors()] == [place]


# --- what it would do -----------------------------------------------------------------


def entry(kind: str, **fields: Any) -> Entry:
    common = {
        "source": "owner",
        "updated_at": datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC),
    }
    key = {"id": uuid.uuid4()} if TABLES[EntryKind(kind)].keyed_by_id else {}
    return entry_of(TABLES[EntryKind(kind)], {**common, **key, **fields})


def known(kind: str, *entries: Entry) -> KnownEntries:
    return KnownEntries({EntryKind(kind): entries})


def suggested(
    kind: str, fields: Json, about: Entry | uuid.UUID | None = None
) -> Suggested:
    """As `suggest` stores it; `about` is the entry it was about then."""
    kept = made(kind, fields).fields
    return Suggested(
        id=uuid.uuid4(),
        kind=EntryKind(kind),
        entry_id=about if isinstance(about, uuid.UUID) else id_of(about),
        match_key=match_key(EntryKind(kind), kept),
        fields=kept,
    )


def blocks(known: KnownEntries, one: Suggested) -> list[str]:
    return [block.value for block in foresee(known, one).blocks]


def test_the_entry_it_is_about_is_found_live() -> None:
    gel, cut = entry("service", name="Gel"), entry("service", name="תספורת")
    here = known("service", gel, cut)
    price = {"price_kind": "fixed", "price_amount": 90}

    def found(one: Suggested) -> Entry | None:
        return foresee(here, one).entry

    # By the row, also when it was renamed since; else by the same words; else new.
    assert found(suggested("service", {"name": "שם ישן", **price}, cut)) is cut
    assert found(suggested("service", {"name": " gel", **price})) is gel
    assert found(suggested("service", {"name": "gel", **price}, uuid.uuid4())) is gel
    new = suggested("service", {"name": "גל", **price})
    assert (found(new), blocks(here, new)) == (None, [])
    gone = suggested("service", {"name": "גל", **price}, uuid.uuid4())
    assert (found(gone), blocks(here, gone)) == (None, ["entry_deleted"])


def test_a_day_that_was_moved_is_not_the_day_the_fact_is_about() -> None:
    moved = entry("hours", on_date=datetime.date(2027, 4, 23), is_closed=True)
    one = suggested("hours", {"on_date": "2027-04-22", "is_closed": True}, moved)
    now = foresee(known("hours", moved), one)
    assert (now.entry, now.blocks) == (None, (BulkBlock.ENTRY_DELETED,))


def test_of_several_entries_with_one_name_none_is_taken_unless_the_letters_say() -> (
    None
):
    upper, title = entry("service", name="GEL"), entry("service", name="Gel")
    here = known("service", upper, title)
    assert foresee(here, suggested("service", {"name": "Gel"})).entry is title
    two = known(
        "employee", entry("employee", name="דנה"), entry("employee", name="דנה")
    )
    for kind, at, fields in (
        ("service", here, {"name": "gel"}),
        ("employee", two, {"name": "דנה", "role": "מעצבת"}),
    ):
        one = suggested(kind, fields)
        now = foresee(at, one)
        assert (now.entry, now.blocks) == (None, (BulkBlock.SEVERAL_ENTRIES,))
        assert now.result is not None  # decided alone, it is a new entry
    # One of the two says it already: there is nothing to suggest.
    assert here.says(suggested("service", {"name": "gel"}))
    assert not two.says(suggested("employee", {"name": "דנה", "role": "מעצבת"}))


def test_only_the_suggested_fields_change_and_never_the_name() -> None:
    cut = entry(
        "service",
        name="Cut",
        description="a\x1bb",
        price_kind="fixed",
        price_amount="90",
    )
    fields = {"name": "CUT", "duration_minutes": 30}
    now = foresee(known("service", cut), suggested("service", fields))
    # What is not known is filled; the rest stays, also from before the text rules.
    assert now.blocks == () and now.result is not None
    assert now.result.model_dump(mode="json") == {
        "name": "Cut",
        "description": "a\x1bb",
        "price_kind": "fixed",
        "price_amount": "90.00",
        "duration_minutes": 30,
    }


@pytest.mark.parametrize(
    ("kind", "now", "fields", "expected"),
    [
        (
            "service",
            {"name": "a", "price_kind": "fixed", "price_amount": "90"},
            {"name": "a", "price_kind": "from", "price_amount": 90},
            ["replaces_value"],
        ),
        (
            "service",
            {"name": "a", "price_kind": "fixed", "price_amount": "90"},
            {"name": "a", "price_kind": "fixed", "price_amount": 90},
            [],
        ),
        # A break that the source does not have is a value that would go.
        (
            "hours",
            {
                "weekday": 1,
                **OPEN,
                "break_starts_at": "12:00",
                "break_ends_at": "13:00",
            },
            {"weekday": 1, "opens_at": "09:00", "closes_at": "17:00"},
            ["replaces_value"],
        ),
        ("location", {"city": "a"}, {"phone": "1"}, []),
        ("location", None, {"phone": "1"}, ["incomplete"]),
        ("hours", None, {"weekday": 1, "note": "x"}, ["incomplete"]),
        ("preferences", None, {"tone": "x"}, []),
    ],
)
def test_what_may_not_go_with_many_others(
    kind: str, now: Json | None, fields: Json, expected: list[str]
) -> None:
    here = known(kind, *([] if now is None else [entry(kind, **now)]))
    assert blocks(here, suggested(kind, fields)) == expected


def test_two_suggestions_differ_when_they_state_another_value_for_one_field() -> None:
    renamed = entry("service", name="תספורת אישה")
    here = known("service", renamed)

    def service(minutes: int | None, name: str = "תספורת", **more: Any) -> Suggested:
        about = more.pop("about", None)
        fields = {"name": name, "duration_minutes": minutes, **more}
        return suggested("service", fields, about)

    a, same, b = service(30), service(30, description="x"), service(45)
    other_field, other_name = service(None, description="x"), service(60, "צבע")
    # About one entry under two names: the row says so.
    by_row, by_name = service(30, "ישן", about=renamed), service(45, "תספורת אישה")
    found = disagreements(here, [a, same, b, other_field, other_name, by_row, by_name])
    assert found == {
        a.id: [b.id],
        same.id: [b.id],
        b.id: [a.id, same.id],
        other_field.id: [],
        other_name.id: [],
        by_row.id: [by_name.id],
        by_name.id: [by_row.id],
    }


# --- the same fact twice (T209) -------------------------------------------------------


def test_the_same_fact_from_two_places_lists_each_other_not_a_different_one() -> None:
    renamed = entry("service", name="תספורת אישה")
    here = known("service", renamed)

    def service(name: str, about: Entry | None = None, **more: Any) -> Suggested:
        return suggested("service", {"name": name, **price("fixed", 80), **more}, about)

    def price(kind: str, amount: int) -> Json:
        return {"price_kind": kind, "price_amount": amount}

    a, b, c = service("תספורת"), service(" תספורת"), service("תספורת")
    cheaper = suggested("service", {"name": "תספורת", **price("fixed", 70)})
    more = service("תספורת", duration_minutes=30)  # says more: not the same
    by_row, by_name = service("ישן", renamed), service("תספורת אישה")
    other = service("צבע")  # another key
    found = duplicates(here, [a, b, c, cheaper, more, by_row, by_name, other])
    assert found == {
        a.id: [b.id, c.id],
        b.id: [a.id, c.id],
        c.id: [a.id, b.id],
        cheaper.id: [],
        more.id: [],
        by_row.id: [by_name.id],
        by_name.id: [by_row.id],
        other.id: [],
    }
    # Two that are the same are not two that differ.
    assert disagreements(here, [a, b])[a.id] == []


def test_a_lone_suggestion_and_one_of_another_kind_have_no_duplicate() -> None:
    one = suggested("service", {"name": "צבע", "duration_minutes": 30})
    ask = suggested("employee", {"name": "צבע", "role": "x"})
    assert duplicates(KnownEntries({}), [one, ask]) == {one.id: [], ask.id: []}


# --- near names (T209) ---------------------------------------------------------


def named(kind: str, name: str, about: Entry | uuid.UUID | None = None) -> Suggested:
    return suggested(kind, {"name": name}, about)


def test_a_new_name_near_an_entry_or_another_suggestion_is_asked_about() -> None:
    men = entry("service", name="תספורת גבר")
    men_id = id_of(men)
    assert men_id is not None
    here = known("service", men)
    plural = named("service", "תספורת גברים")
    again = named("service", "תספורת-גברים")
    other = named("service", "תספורת ילדים")
    found = similar_names(here, [plural, again, other])
    assert found == {
        plural.id: [
            NearName("entry", men_id, "תספורת גבר"),
            NearName("suggestion", again.id, "תספורת-גברים"),
        ],
        again.id: [
            NearName("entry", men_id, "תספורת גבר"),
            NearName("suggestion", plural.id, "תספורת גברים"),
        ],
        other.id: [],
    }


def test_a_name_that_has_its_entry_is_not_near_anything() -> None:
    men, women = (
        entry("service", name="תספורת גבר"),
        entry("service", name="תספורת נשים"),
    )
    here = known("service", men, women)
    exact = named("service", "תספורת  גבר")  # the same words
    by_row = named("service", "תספורת גברים", men)  # a person linked it
    # Of two entries with one name, it may be about either: it is not near, it is that.
    twins = known(
        "employee", entry("employee", name="דנה"), entry("employee", name="דנה")
    )
    assert similar_names(here, [exact, by_row]) == {exact.id: [], by_row.id: []}
    (only,) = similar_names(twins, [named("employee", "דנה")]).values()
    assert only == []


def test_only_services_and_employees_have_near_names() -> None:
    here = known("employee", entry("employee", name="מיכל"))
    ask = [
        named("employee", "מיכל"),  # its own entry
        named("employee", "הדנה"),  # a person's name keeps its first letter
        suggested("faq", {"question": "יש חניה?", "answer": "כן"}),
        suggested("faq", {"question": "יש חניה", "answer": "לא"}),
        suggested("policy", {"topic": "pets", "statement": "x"}),
        suggested("hours", {"weekday": 1, "is_closed": True}),
    ]
    assert all(found == [] for found in similar_names(here, ask).values())
    dana = known("employee", entry("employee", name="דנה כהן"))
    (near,) = similar_names(dana, [named("employee", "דנה-כהן")]).values()
    assert [(one.type, one.name) for one in near] == [("entry", "דנה כהן")]
    (not_near,) = similar_names(
        known("employee", entry("employee", name="דנה")), [named("employee", "הדנה")]
    ).values()
    assert not_near == []


# --- an amount in the description that is not the price (T209, retro P2) --------------


@pytest.mark.parametrize(
    ("description", "kind", "amount", "expected"),
    [
        ("כולל פן בתוספת 50 ש״ח", "fixed", 80, ("50", "80")),
        ('כולל פן בתוספת 50 ש"ח', "from", 80, ("50", "80")),
        ("בתוספת ₪50", "fixed", 80, ("50", "80")),
        ("בתוספת ₪ 50", "fixed", 80, ("50", "80")),
        ("שווה 50 שקלים", "fixed", 80, ("50", "80")),
        ("שווה 1 שקל", "fixed", 80, ("1", "80")),
        ("שירות של 45 דקות ו־30 ש״ח נוספים", "fixed", 80, ("30", "80")),
        ("₪80 במקום ₪100", "fixed", 80, ("100", "80")),
        ("12.5 ש״ח", "fixed", 80, ("12.5", "80")),
        ("1,200 ש״ח", "fixed", 80, ("1200", "80")),
        # No warning: the amounts agree, or there is no price to disagree with.
        ("מחיר 80 ש״ח", "fixed", 80, None),
        ("₪80.00", "fixed", 80, None),
        ("250.00 ש״ח כולל הכל", "fixed", 250, None),
        ("1,200 ₪", "fixed", 1200, None),
        ("בתוספת 50 ש״ח", None, None, None),
        ("בתוספת 50 ש״ח", "on_consultation", None, None),
        ("שירות של 45 דקות", "fixed", 80, None),  # a number that is not money
        ("כולל פן", "fixed", 80, None),
        (None, "fixed", 80, None),
    ],
)
def test_an_amount_in_the_description_other_than_the_price_is_named(
    description: str | None, kind: str | None, amount: int | None, expected: Any
) -> None:
    found = price_mismatch(
        description, kind, None if amount is None else Decimal(amount)
    )
    want = None if expected is None else AmountMismatch(*map(Decimal, expected))
    assert found == want
