"""One-off days and extra charges (T364): what code makes of the model's `dates` and
`extras`, with no database and no model."""

import datetime
import uuid
from typing import Any

import pytest
from aibos_api.modules.brain.models import Brain, EntryKind
from aibos_api.modules.onboarding import one_off
from aibos_api.modules.onboarding.prompts import (
    CLARIFY_DATE,
    CLARIFY_EXTRA,
    DateOut,
    ExtractionV10,
    ExtraOut,
    FactOut,
)
from aibos_api.modules.onboarding.said import Plan, plan
from aibos_api.modules.sources import numbers

TODAY = datetime.date(2026, 12, 31)


def day(on_date: str | None, quote: str, **given: Any) -> DateOut:
    fields: dict[str, Any] = {
        "is_closed": False,
        "opens_at": None,
        "closes_at": None,
        "break_starts_at": None,
        "break_ends_at": None,
        "hedged": False,
        **given,
    }
    return DateOut(on_date=on_date, quote=quote, **fields)


def charge(service: str | None, quote: str, hedged: bool = False) -> ExtraOut:
    return ExtraOut(service=service, quote=quote, hedged=hedged)


def fact(kind: str, quote: str, **fields: str) -> FactOut:
    return FactOut.model_validate(
        {
            "kind": kind,
            "quote": quote,
            "hedged": False,
            "fields": [{"name": k, "value": v} for k, v in fields.items()],
        }
    )


def read(
    text: str,
    *,
    dates: list[DateOut] | None = None,
    extras: list[ExtraOut] | None = None,
    facts: list[FactOut] | None = None,
    today: datetime.date = TODAY,
    answering: str | None = None,
) -> Plan:
    said = ExtractionV10(
        facts=facts or [], nones=[], dates=dates or [], extras=extras or []
    )
    kept = said.model_copy(update={"facts": one_off.without_one_offs(said)})
    first = plan(kept, text, Brain(business_id=uuid.uuid4()))
    return one_off.add(first, said, text, today, answering=answering)


def only(found: Plan) -> dict[str, Any]:
    (one,) = found.dates
    assert one.kind == EntryKind.HOURS
    assert not found.inferred and not found.refused and not found.follow_ups
    return one.fields


# --- the date -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (datetime.date(2026, 12, 23), "2026-12-24"),
        (datetime.date(2026, 12, 24), "2026-12-24"),
        (datetime.date(2026, 12, 25), "2027-12-24"),
        (datetime.date(2027, 1, 1), "2027-12-24"),
    ],
)
def test_a_date_with_no_year_is_the_next_time_it_comes(
    today: datetime.date, expected: str
) -> None:
    text = "ב-24 בדצמבר סוגרים ב-14:00"
    found = only(read(text, dates=[day("12-24", text, closes_at="14:00")], today=today))
    assert found == {"on_date": expected, "closes_at": "14:00"}


def test_the_29th_of_february_is_the_next_leap_year_and_no_such_day_is_none() -> None:
    assert numbers.next_date(2, 29, TODAY) == datetime.date(2028, 2, 29)
    assert numbers.next_date(2, 30, TODAY) is None
    text = "ב-30 בפברואר סגור"
    found = read(text, dates=[day("02-30", text, is_closed=True)])
    assert not found.dates and found.refused == 1


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("ב-14.2.2030 סגור", "ב-14.2.2030 סגור", "2030-02-14"),
        ("סגור ב-14.2.30", "סגור ב-14.2.30", "2030-02-14"),
        ("סגור ב-14 בפברואר 2030", "סגור ב-14 בפברואר", "2030-02-14"),
    ],
)
def test_a_year_that_is_said_is_the_year(text: str, quote: str, expected: str) -> None:
    found = only(read(text, dates=[day("02-14", quote, is_closed=True)]))
    assert found == {"on_date": expected, "is_closed": True}


def test_a_day_of_a_past_year_is_not_stored() -> None:
    text = "ב-24.12.2025 היינו סגורים"
    found = read(text, dates=[day("12-24", text, is_closed=True)])
    assert not found.dates and not found.inferred and found.refused == 1


@pytest.mark.parametrize(
    ("month", "number", "quote", "shown"),
    [
        (12, 24, "ב-24 בדצמבר", True),
        (12, 24, "24.12", True),
        (12, 24, "24/12/2026", True),
        (12, 24, "ב-24 וב-25 בדצמבר סגור", True),
        (12, 24, "24-26.12", True),
        (1, 3, "ב-3 לינואר", True),
        (1, 3, "January 3", False),
        (12, 24, "ב-24 לחודש סוגרים ב-12", False),
        (12, 9, "ב-24 בדצמבר פותחים ב-9", False),
        (12, 4, "ב-24 בדצמבר", False),
        (1, 24, "24.12", False),
        (12, 9, "9-12", False),
    ],
)
def test_the_day_and_its_month_must_be_said_together(
    month: int, number: int, quote: str, shown: bool
) -> None:
    assert numbers.date_shown(month, number, quote) is shown


def test_a_month_the_owner_did_not_say_is_never_stored_as_theirs() -> None:
    text = "ב-24 לחודש סוגרים ב-12:00"
    found = read(text, dates=[day("12-24", text, closes_at="12:00")])
    assert not found.dates
    assert [f.fields["on_date"] for f in found.inferred] == ["2027-12-24"]


def test_the_dates_own_numbers_are_no_time() -> None:
    text = "ב-14 בינואר סוגרים מוקדם"
    found = read(text, dates=[day("01-14", text, closes_at="14:00")])
    assert not found.dates and len(found.inferred) == 1
    text = "עד 14 ב-24 בדצמבר"
    assert only(read(text, dates=[day("12-24", text, closes_at="14")])) == {
        "on_date": "2027-12-24",
        "closes_at": "14:00",
    }


def test_a_closed_day_needs_a_word_of_closing() -> None:
    text = "ב-3 בינואר יש לנו אירוע"
    found = read(text, dates=[day("01-03", text, is_closed=True)])
    assert not found.dates and len(found.inferred) == 1


@pytest.mark.parametrize(
    "item",
    [
        day(None, "בערב פסח סוגרים מוקדם"),
        day(None, "בערב פסח סוגרים מוקדם", closes_at="14:00"),
        day("פסח", "בערב פסח סוגרים מוקדם"),
    ],
)
def test_a_day_without_its_date_is_asked_about_once(item: DateOut) -> None:
    text = "בערב פסח סוגרים מוקדם"
    found = read(text, dates=[item])
    assert found.follow_ups == {CLARIFY_DATE}
    assert not found.dates and not found.inferred and found.refused == 0
    again = read(text, dates=[item], answering=CLARIFY_DATE)
    assert not again.follow_ups and again.refused == 1


def test_a_date_with_nothing_said_of_it_is_asked_about() -> None:
    text = "ב-24 בדצמבר סוגרים מוקדם"
    found = read(text, dates=[day("12-24", text)])
    assert found.follow_ups == {CLARIFY_DATE} and not found.dates


def test_doubt_stores_nothing_and_asks_nothing() -> None:
    text = "אולי נסגור מוקדם ב-24 בדצמבר, ב-14:00"
    for item in (
        day("12-24", "ב-24 בדצמבר, ב-14:00", closes_at="14:00"),
        day(None, "נסגור מוקדם"),
        day("12-24", "ב-24 בדצמבר, ב-14:00", closes_at="14:00", hedged=True),
    ):
        found = read(text, dates=[item])
        assert (found.dates, found.inferred, found.follow_ups) == ([], [], set())
        assert found.hedged == 1


def test_a_weekday_fact_that_repeats_the_one_off_day_is_dropped() -> None:
    text = "ביום חמישי, 24.12, סוגרים ב-14:00. בשישי פתוחים 9-13"
    quote = "ביום חמישי, 24.12, סוגרים ב-14:00"
    found = read(
        text,
        dates=[day("12-24", quote, closes_at="14:00")],
        facts=[
            fact("hours", quote, weekday="thursday", closes_at="14:00"),
            fact(
                "hours",
                "בשישי פתוחים 9-13",
                weekday="friday",
                opens_at="9",
                closes_at="13",
            ),
        ],
    )
    assert [[f.fields["weekday"] for f in c] for c in found.changes] == [[5]]
    assert [d.fields["on_date"] for d in found.dates] == ["2027-12-24"]


# --- the extra charge -----------------------------------------------------------------


def test_an_extra_is_the_owners_words_and_nothing_else_of_it_is_stored() -> None:
    text = "צבע עולה 250, ובצבע יש תוספת 50 ש״ח לשיער ארוך"
    words = "תוספת 50 ש״ח לשיער ארוך"
    found = read(
        text,
        extras=[charge("צבע", words)],
        facts=[
            fact(
                "service",
                "צבע עולה 250",
                name="צבע",
                price_kind="fixed",
                price_amount="250",
            ),
            fact("service", words, name="צבע", price_kind="fixed", price_amount="50"),
            fact("service", words, name="צבע", description=words),
            fact(
                "service",
                words,
                name="שיער ארוך",
                price_kind="fixed",
                price_amount="50",
            ),
        ],
    )
    (change,) = found.changes
    assert change[0].fields == {
        "name": "צבע",
        "price_kind": "fixed",
        "price_amount": "250",
    }
    assert [(e.service, e.words, e.sure) for e in found.extras] == [
        ("צבע", words, True)
    ]


def test_an_add_on_with_its_own_price_is_still_a_treatment() -> None:
    text = "להחלקה אפשר להוסיף טיפול קרטין, זה עוד 150 ש״ח"
    found = read(
        text,
        facts=[
            fact(
                "service",
                text,
                name="טיפול קרטין",
                price_kind="fixed",
                price_amount="150",
            )
        ],
    )
    assert [c[0].fields["name"] for c in found.changes] == ["טיפול קרטין"]


@pytest.mark.parametrize(
    ("quote", "hedged", "counted"),
    [
        ("תוספת 70 ש״ח", False, (0, 1)),  # not the owner's words
        ("תוספת 50 ש״ח לשיער ארוך", True, (1, 0)),
    ],
)
def test_an_extra_that_is_not_said_or_not_sure_is_not_kept(
    quote: str, hedged: bool, counted: tuple[int, int]
) -> None:
    found = read("בצבע תוספת 50 ש״ח לשיער ארוך", extras=[charge("צבע", quote, hedged)])
    assert not found.extras and (found.hedged, found.refused) == counted


def test_a_long_text_is_never_an_extra() -> None:
    text = "תוספת 50 " + "לשיער ארוך " * 30
    found = read(text, extras=[charge("צבע", text)])
    assert not found.extras and found.refused == 1


def test_a_bare_amount_is_an_extra_only_after_the_agent_asked_for_one() -> None:
    text = "בצבע, 50 ש״ח לשיער ארוך"
    item = charge("צבע", "50 ש״ח לשיער ארוך")
    (first,) = read(text, extras=[item]).extras
    (asked,) = read(text, extras=[item], answering=CLARIFY_EXTRA).extras
    assert (first.sure, asked.sure) == (False, True)
    assert asked.words == "תוספת: 50 ש״ח לשיער ארוך"


NAMES = ["צבע מלא", "צבע שורשים", "תספורת נשים", "פן"]


@pytest.mark.parametrize(
    ("named", "names", "heard", "expected"),
    [
        ("צבע מלא", NAMES, "בצבע מלא יש תוספת 50", "צבע מלא"),
        ("צבע מלא", NAMES, "בצבע יש תוספת 50", None),  # two colours
        ("תספורת נשים", NAMES, "בתספורות יש תוספת 50", "תספורת נשים"),
        ("פן", NAMES, "לפן יש תוספת 50", "פן"),
        ("פן", NAMES, "יש תוספת 50 לשיער ארוך", None),  # the model chose it
        ("החלקה", NAMES, "בהחלקה תוספת 50", None),
        (None, NAMES, "תוספת 50 לשיער ארוך", None),
        (None, ["צבע"], "תוספת 50 לשיער ארוך", "צבע"),
        ("החלקה", ["צבע"], "בהחלקה תוספת 50", None),
        ("צבע", ["צבע", "צבע שורשים"], "בצבע תוספת 50", "צבע"),
        ("צבע", ["צבע", "צבע שורשים"], "בצבע שורשים תוספת 50", None),
        (None, [], "תוספת 50", None),
    ],
)
def test_the_treatment_is_one_the_owner_spoke_of(
    named: str | None, names: list[str], heard: str, expected: str | None
) -> None:
    assert one_off.treatment_of(named, names, heard) == expected


LONG = "תוספת 50 ש״ח לשיער ארוך"


@pytest.mark.parametrize(
    ("before", "words", "after"),
    [
        (None, LONG, (LONG, True)),
        ("כולל חפיפה", LONG, (f"כולל חפיפה. {LONG}", True)),
        ("כולל חפיפה.", LONG, (f"כולל חפיפה. {LONG}", True)),
        (f"כולל חפיפה. {LONG}", LONG, (None, True)),
        (f"כולל חפיפה. {LONG}", "לשיער ארוך עוד 50", (None, True)),
        (
            f"כולל חפיפה. {LONG}. מתאים לכולן",
            "תוספת 70 ש״ח לשיער ארוך",
            ("כולל חפיפה. תוספת 70 ש״ח לשיער ארוך. מתאים לכולן", True),
        ),
        (LONG, "תוספת 30 ש״ח בשבת", (f"{LONG}. תוספת 30 ש״ח בשבת", True)),
        (
            LONG,
            "תוספת 100 ש״ח לשיער ארוך במיוחד",
            (f"{LONG}. תוספת 100 ש״ח לשיער ארוך במיוחד", False),
        ),
        ("לשיער ארוך 300 ש״ח", LONG, (f"לשיער ארוך 300 ש״ח. {LONG}", False)),
    ],
)
def test_the_description_keeps_what_it_says(
    before: str | None, words: str, after: tuple[str | None, bool]
) -> None:
    assert one_off.with_extra(before, words, "צבע") == after
