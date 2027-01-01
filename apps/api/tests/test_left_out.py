"""Which details of a message were not recorded, and what starts later (T370)."""

import datetime
import uuid
from typing import Any

import pytest
from aibos_api.modules.brain.models import Brain, EntryKind
from aibos_api.modules.onboarding import one_off
from aibos_api.modules.onboarding.later import says_later, starts_later
from aibos_api.modules.onboarding.left_out import LeftOut, left_out, merged
from aibos_api.modules.onboarding.prompts import (
    CLARIFY_DATE,
    DateOut,
    Extraction,
    ExtractionV10,
    ExtraOut,
    FactOut,
    NoneOut,
)
from aibos_api.modules.onboarding.said import Plan, plan_by_start

TODAY = datetime.date(2027, 1, 1)


def fact(kind: str, quote: str, hedged: bool = False, **fields: str) -> FactOut:
    return FactOut.model_validate(
        {
            "kind": kind,
            "quote": quote,
            "hedged": hedged,
            "fields": [{"name": k, "value": v} for k, v in fields.items()],
        }
    )


def read(
    text: str, *facts: FactOut, nones: list[NoneOut] | None = None, **more: Any
) -> Plan:
    given = Extraction(facts=list(facts), nones=nones or [])
    return plan_by_start(given, text, Brain(business_id=uuid.uuid4()), TODAY)


def listed(found: Plan) -> list[tuple[str, str | None, list[str], str]]:
    return [(x.kind.value, x.name, x.fields, x.reason) for x in found.left_out]


# --- by name --------------------------------------------------------------------------


def test_an_unsure_price_is_listed_by_the_service_and_recorded_nowhere() -> None:
    text = "פן נראה לי 90"
    price = fact("service", "פן נראה לי 90", name="פן", price_amount="90")
    found = read(text, price)
    assert not found.changes and not found.inferred
    assert (found.hedged, found.refused) == (1, 0)  # `refused` keeps its meaning
    assert listed(found) == [("service", "פן", ["price_amount"], "unsure")]


def test_a_value_that_cannot_be_read_is_listed_and_the_rest_is_recorded() -> None:
    text = "תספורת 120, נמשכת קצת"
    found = read(
        text,
        fact(
            "service",
            "תספורת 120",
            name="תספורת",
            price_kind="fixed",
            price_amount="120",
            duration_minutes="קצת",
        ),
    )
    assert len(found.changes) == 1 and found.refused == 1
    assert listed(found) == [("service", "תספורת", ["duration_minutes"], "unclear")]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            fact("hours", "בשישי", weekday="friday", opens_at="בבוקר"),
            ("hours", "friday", ["opens_at"], "unclear"),
        ),
        # a weekday or a topic the model made up names nothing
        (
            fact("hours", "בשישי", weekday="<b>", opens_at="9"),
            ("hours", None, ["opens_at"], "unclear"),
        ),
        (
            fact("service", "בשישי", price_amount="9"),
            ("service", None, ["price_amount"], "unclear"),
        ),
        (
            fact("policy", "בשישי אולי", hedged=True, topic="deposit", statement="x"),
            ("policy", "deposit", ["statement"], "unsure"),
        ),
    ],
)
def test_the_name_is_the_entrys_or_a_known_code(
    given: FactOut, expected: tuple[Any, ...]
) -> None:
    assert listed(read("בשישי אולי" if given.hedged else "בשישי", given)) == [expected]


def test_a_name_is_clean_text_of_bounded_length_and_one_line_is_one_detail() -> None:
    one = left_out(EntryKind.SERVICE, "פן\x00\nארוך " + "א" * 200, ["name"], "unsure")
    assert one.name is not None and len(one.name) <= 80
    assert one.name.startswith("פן ארוך") and one.name.isprintable()
    assert left_out(EntryKind.SERVICE, " \n ", [], "unsure").name is None
    price = left_out(EntryKind.SERVICE, "פן", ["price_amount"], "unsure")
    length = left_out(EntryKind.SERVICE, "פן", ["duration_minutes"], "unsure")
    assert [x.fields for x in merged([price, length, price])] == [
        ["price_amount", "duration_minutes"]
    ]
    many = [left_out(EntryKind.SERVICE, f"s{i}", [], "unsure") for i in range(70)]
    assert len(merged(many)) == 50


def test_a_one_off_day_still_unclear_after_our_question_is_listed() -> None:
    day = DateOut(
        on_date=None,
        is_closed=True,
        opens_at=None,
        closes_at=None,
        break_starts_at=None,
        break_ends_at=None,
        quote="בערב חג סגור",
        hedged=False,
    )
    given = ExtractionV10(facts=[], nones=[], dates=[day], extras=[])
    asked = one_off.add(Plan(), given, "בערב חג סגור", TODAY)
    assert asked.follow_ups == {CLARIFY_DATE} and not asked.left_out
    again = one_off.add(Plan(), given, "בערב חג סגור", TODAY, answering=CLARIFY_DATE)
    assert listed(again) == [("hours", None, [], "unclear")]


# --- what starts later ----------------------------------------------------------------

NEXT_MONTH = "מהחודש הבא סוגרים ב-18:00"


@pytest.mark.parametrize(
    ("quote", "message"),
    [
        (NEXT_MONTH, NEXT_MONTH),
        ("סוגרים ב-18:00", "מהחודש הבא אנחנו סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "סוגרים ב-18:00 החל מהחודש הבא"),
        ("סוגרים ב-18:00", "סוגרים ב-18:00, החל מהחודש הבא"),
        ("שני 9-17", "מהחודש הבא:\nראשון 9-18\nשני 9-17"),
        ("סוגרים ב-18", "החל מ-1.2 סוגרים ב-18"),
        ("סוגרים ב-18", "מ-1 בפברואר סוגרים ב-18"),
        ("סוגרים ב-18", "ממאי סוגרים ב-18"),
        ("סוגרים ב-18", "מ-1.11.2027 סוגרים ב-18"),
        ("פתוחים ב-8", "מיום ראשון הבא פתוחים ב-8"),
        ("140", "תספורת 120, ומהחודש הבא 140"),
        ("close at 18", "starting February 1 we close at 18"),
        ("close at 18", "From next month we close at 18"),
        # the review's wordings
        ("בשישי פתוחים 9-12.", "מהחודש הבא בשישי פתוחים 9-12."),
        ("סוגרים ב-18:00", "החל מ־1.2 סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "מהחודש הקרוב סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "מיום ראשון הקרוב סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "מה-1 לחודש הבא סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "מה-1 לחודש סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "החל ב-1.2 סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "החל מהחודש הבא יש לנו שעות חדשות. סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "אנחנו סוגרים ב-18:00. זה מהחודש הבא"),
        ("סוגרים ב-18:00", "החל מ-1.9 סוגרים ב-18:00"),
        ("סוגרים ב-14:00", "בשישי סוגרים ב-14:00. מהחודש הבא גם בחמישי סוגרים ב-14:00"),
        ("סוגרים ב-18:00", "סוגרים ב-18:00. מהחודש הבא"),
        ("סוגרים ב-18:00", "החל מיום 1.2 סוגרים ב-18:00"),
        ("סוגרים ב-18:00", "מ-1.2 ועד הודעה חדשה סוגרים ב-18:00"),
        ("we close at 18:00", "from 1 february we close at 18:00"),
        ("we close at 18:00", "From the 1st of February we close at 18:00"),
        ("we close at 18:00", "starting on February 1 we close at 18:00"),
        ("פן 100", "מה-1.2: פן 100"),
        ("פן 100", "מחירון חדש מ-1.2:\nפן 100"),
        ("פן 100", "from 1.2: פן 100"),
        ("בחמישי סוגרים ב-18:00", "בחמישי סוגרים ב-18:00, זה יהיה ככה מהחודש הבא"),
        ("בחמישי סוגרים ב-18:00", "בחמישי סוגרים ב-18:00. זה מתחיל מהחודש הבא"),
        ("בחמישי סוגרים ב-18:00", "בחמישי סוגרים ב-18:00\nהחל מהחודש הבא"),
        ("100", "עכשיו פן 90 ומהחודש הבא 100"),
        ("פן 100", "אחרי החגים פן 100"),
        ("שני 9-17", "ראשון 9-18\nמהחודש הבא:\nשני 9-17"),
        ("סוגרים", "מהחודש הבא עד 18:00 סוגרים"),
        ("סוגרים", "מ-1.2 - סוגרים"),
    ],
)
def test_it_starts_later(quote: str, message: str) -> None:
    assert starts_later(quote, message, TODAY)


@pytest.mark.parametrize(
    ("quote", "message"),
    [
        ("פן החל מ-90", "פן החל מ-90"),
        ("פן מ-90.50", "פן מ-90.50"),
        ("פתוח מ-9:30", "פתוח מ-9:30 עד 18:00"),
        ("מ-8.10 עד 14", "פתוח מ-8.10 עד 14"),
        ("בחופש", "מ-1.3 עד 10.3 בחופש"),
        ("סוגרים ב-18", "מעכשיו סוגרים ב-18"),
        ("סוגרים ב-18", "מנובמבר סוגרים ב-18"),  # since November
        ("סוגרים ב-18", "מ-1.1.2027 סוגרים ב-18"),  # today
        ("מיום ראשון עד חמישי", "פתוחים מיום ראשון עד חמישי"),
        ("120", "תספורת 120, ומהחודש הבא 140"),
        ("הטלפון 03-5551234", "הטלפון 03-5551234, ומהחודש הבא סוגרים ב-18:00"),
        ("blow dry from 90", "blow dry from 90"),
        ("open from 9 to 18", "open from 9 to 18"),
        ("לא נאמר", NEXT_MONTH),
        ("", NEXT_MONTH),
        # the review's wordings
        ("סגורים", "סגורים מ-1.2.2027 עד 10.2.2027"),
        ("closed", "closed from february 1 to february 5"),
        ("closed", "closed from february 10 to 12"),
        ("סגורים", "סגורים ממחר עד יום חמישי"),
        ("סגורים", "סגורים מ-1.2 ל-10.2"),
        ("סגורים", "סגורים מהחודש הבא עד אפריל"),
        ("תספורת 120", "התחלנו ממאי ועכשיו תספורת 120"),
        ("פן 90", "עכשיו פן 90 ומהחודש הבא 100"),
        ("ראשון 9-18", "ראשון 9-18\nמהחודש הבא:\nשני 9-17"),
        ("open", "open from may to june"),
        ("פן החל ב-90", "פן החל ב-90"),
        ("פתוחים", "פתוחים מראשון עד חמישי"),
        ("תספורת 120", "תספורת 120. מהחודש הבא נגבה 140"),
    ],
)
def test_it_is_true_now(quote: str, message: str) -> None:
    assert not starts_later(quote, message, TODAY)


def test_a_stored_quote_says_a_start_whatever_today_is() -> None:
    assert says_later(NEXT_MONTH) and says_later("מנובמבר סוגרים ב-18")
    assert not says_later("פן החל מ-90")


def test_another_facts_sentence_keeps_its_start_to_itself() -> None:
    text = "הטלפון 03. מהחודש הבא אין לנו אתר"
    assert not starts_later("הטלפון 03", text, TODAY, ["הטלפון 03", "אין לנו אתר"])


def test_a_message_full_of_dates_is_read() -> None:
    assert starts_later("א 1", "מ-1.2 " * 330 + "א 1", TODAY)


def test_a_one_off_day_with_its_own_date_stays_beside_a_start() -> None:
    def day(on_date: str, quote: str) -> DateOut:
        return DateOut(
            on_date=on_date,
            is_closed=True,
            opens_at=None,
            closes_at=None,
            break_starts_at=None,
            break_ends_at=None,
            quote=quote,
            hedged=False,
        )

    own = day("02-14", "ב-14.2 סגור")
    lasting = day("02-01", "מ-1.2 סגור")
    for text, item, kept in (
        ("מהחודש הבא סוגרים ב-18:00, וב-14.2 סגור", own, True),
        ("מ-1.2 סגור", lasting, False),
    ):
        given = ExtractionV10(facts=[], nones=[], dates=[item], extras=[])
        found, left = one_off.without_later_days(given, text, TODAY)
        assert (found.dates == [item], left == []) == (kept, kept)


def test_a_later_price_waits_and_todays_price_is_recorded() -> None:
    def price(amount: str, quote: str) -> FactOut:
        return fact(
            "service", quote, name="תספורת", price_kind="fixed", price_amount=amount
        )

    text = "תספורת 120, ומהחודש הבא 140"
    found = read(text, price("120", "תספורת 120"), price("140", "ומהחודש הבא 140"))
    ((now,),) = found.changes
    (then,) = found.later
    assert now.fields["price_amount"] == "120" and then.fields["price_amount"] == "140"
    assert not found.left_out and not found.refused


def test_a_none_that_starts_later_is_listed_not_recorded() -> None:
    text = "מהחודש הבא אין לנו אתר"
    none = NoneOut(
        kind="location",
        field="website",
        entry_name=None,
        quote="אין לנו אתר",
        hedged=False,
    )
    found = read(text, nones=[none])
    assert not found.nones and found.refused == 1
    assert listed(found) == [("location", None, ["website"], "later")]
    assert len(read("אין לנו אתר", nones=[none]).nones) == 1


def test_a_start_read_as_a_one_off_day_is_taken_out() -> None:
    text = "מ-1.2 סוגרים ב-18:00"
    day = DateOut(
        on_date="02-01",
        is_closed=False,
        opens_at=None,
        closes_at="18:00",
        break_starts_at=None,
        break_ends_at=None,
        quote=text,
        hedged=False,
    )
    alone = ExtractionV10(facts=[], nones=[], dates=[day], extras=[])
    left, items = one_off.without_later_days(alone, text, TODAY)
    assert left.dates == []
    assert items == [
        LeftOut.model_validate(
            {
                "kind": "hours",
                "name": "2027-02-01",
                "fields": ["closes_at"],
                "reason": "later",
            }
        )
    ]
    week = alone.model_copy(
        update={"facts": [fact("hours", text, weekday="monday", closes_at="18:00")]}
    )
    assert one_off.without_later_days(week, text, TODAY)[1] == []
    once = "ב-1.2 סוגרים ב-18:00"
    same = alone.model_copy(update={"dates": [day.model_copy(update={"quote": once})]})
    assert one_off.without_later_days(same, once, TODAY) == (same, [])


def test_an_extra_that_starts_later_is_never_sure() -> None:
    text = "מהחודש הבא בצבע תוספת 50 ש״ח לשיער ארוך"
    extra = ExtraOut(service="צבע", quote="תוספת 50 ש״ח לשיער ארוך", hedged=False)
    given = ExtractionV10(facts=[], nones=[], dates=[], extras=[extra])
    (found,) = one_off.add(Plan(), given, text, TODAY).extras
    assert not found.sure
