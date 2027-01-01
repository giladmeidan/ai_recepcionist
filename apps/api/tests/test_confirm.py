"""Rule C, the pure parts (T235 step 1, design 6.3 elements 1, 2, 3 and 7): the yes
list, `eligible` row by row, the line, the offer's cooldown, and the shape of what the
decision may call. What is decided under the lock, and what is written, is
`tests/integration/test_interview_v2_confirm.py`."""

import ast
import dataclasses
import datetime
import inspect
import uuid
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import Catalog, salon_catalog
from aibos_api.modules.brain.models import Entry, EntryKind
from aibos_api.modules.brain.service import TABLES, entry_of
from aibos_api.modules.onboarding import confirm, said
from aibos_api.modules.onboarding.said import YES_WORDS, shown_text
from aibos_api.modules.proposals.entries import KEY_FIELDS, match_key
from aibos_api.modules.proposals.reads import OpenOne
from aibos_api.modules.proposals.rules import KnownEntries, Suggested, id_of
from aibos_api.modules.proposals.suggest import Suggestion

Json = dict[str, Any]
QUOTE = "כך אמרתי"  # an interview suggestion with no quote is a guess (T235 E1)


def quote_of(kind: str, fields: Any) -> str:
    """What the owner said: the entry's name, then QUOTE (E1: it names the entry)."""
    key = fields.get(next(iter(KEY_FIELDS[EntryKind(kind)]), ""))
    return f"{key} {QUOTE}" if isinstance(key, str) else QUOTE


CATALOG = salon_catalog()
OPEN_DAY = {
    "is_closed": False,
    "opens_at": "09:00",
    "closes_at": "13:00",
    "break_starts_at": None,
    "break_ends_at": None,
}


def entry(kind: str, **fields: Any) -> Entry:
    common = {
        "source": "owner",
        "updated_at": datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC),
    }
    key = {"id": uuid.uuid4()} if TABLES[EntryKind(kind)].keyed_by_id else {}
    return entry_of(TABLES[EntryKind(kind)], {**common, **key, **fields})


def known(*entries: Entry) -> KnownEntries:
    found: dict[EntryKind, list[Entry]] = {}
    for one in entries:
        kind = next(k for k, t in TABLES.items() if isinstance(one, t.entry))
        found.setdefault(kind, []).append(one)
    return KnownEntries(found)


def waiting(
    kind: str, fields: Json, source: str = "interview", about: Entry | None = None
) -> OpenOne:
    """A waiting suggestion as `suggest` stores it."""
    made = Suggestion.model_validate({"kind": kind, "fields": fields, "source": source})
    return OpenOne(
        Suggested(
            id=uuid.uuid4(),
            kind=EntryKind(kind),
            entry_id=getattr(about, "id", None),
            match_key=match_key(EntryKind(kind), made.fields),
            fields=made.fields,
        ),
        source,
        quote_of(kind, fields),
    )


def raw(
    kind: str, fields: Json, source: str = "interview", about: Entry | None = None
) -> OpenOne:
    """A suggestion `suggest` would have refused: rows are stored as it checked them,
    but a row older than a rule, or one written by hand, may be anything."""
    return OpenOne(
        Suggested(
            id=uuid.uuid4(),
            kind=EntryKind(kind),
            entry_id=getattr(about, "id", None),
            match_key=match_key(EntryKind(kind), fields),
            fields=fields,
        ),
        source,
        quote_of(kind, fields),
    )


def price(name: str, amount: int = 70, source: str = "interview") -> OpenOne:
    return waiting(
        "service",
        {"name": name, "price_kind": "fixed", "price_amount": amount},
        source,
    )


def lines(found: list[confirm.Offer]) -> list[str]:
    return [o.line for o in found]


# --- the yes list (element 3) -----------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["כן", "כן!", "כן בבקשה 🙂", " כן  ", "Yes.", "נכון", "בדיוק", "כן\n"],
)
def test_the_closed_yes_list_accepts_the_whole_message(text: str) -> None:
    assert confirm.is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "כן אבל",
        "כן, ובשישי 16",
        "אוקיי נראה",
        "אולי",
        "לא",
        "",
        "כן כן",
        "כן 75",
        "yes please do",
    ],
)
def test_anything_else_is_not_a_yes(text: str) -> None:
    assert not confirm.is_yes(text)


def test_the_yes_list_is_the_one_list_of_said() -> None:
    """No second copy: every word of `said.YES_WORDS` is a yes, and the module holds no
    list of its own."""
    assert all(confirm.is_yes(word) for word in YES_WORDS)
    assert not any(confirm.is_no(word) for word in YES_WORDS)
    assert confirm.is_yes is said.is_yes
    tree = ast.parse(inspect.getsource(confirm))
    strings = {
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value
    }
    assert not strings & set(YES_WORDS), "a second copy of the list"


def test_what_starts_later_is_not_offered_for_a_bare_yes() -> None:
    """T370: approving it now would make it true from the next publish."""
    later = dataclasses.replace(price("תספורת גברים"), quote="מהחודש הבא 70")
    assert confirm.eligible(known(), [later], CATALOG) == []


# --- the line (element 2) ---------------------------------------------------------


def test_a_new_entry_has_the_template_line_and_one_question_mark() -> None:
    [offer] = confirm.eligible(known(), [price("תספורת גברים")], CATALOG)
    assert offer.line == "תספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?"
    assert offer.line.count("?") == 1 and offer.line.endswith("?")
    assert offer.approved == "אושר: תספורת גברים, מחיר 70 ₪."
    assert offer.line == shown_text(offer.line)


def test_a_replacement_shows_the_old_value_and_the_source_word() -> None:
    old = entry(
        "service", name="תספורת נשים", price_kind="fixed", price_amount="120.00"
    )
    one = waiting(
        "service",
        {"name": "תספורת נשים", "price_kind": "fixed", "price_amount": 130},
        "website",
        about=old,
    )
    [offer] = confirm.eligible(known(old), [one], CATALOG)
    assert offer.line == (
        "תספורת נשים: מחיר עכשיו 120 ₪, אחרי האישור 130 ₪ (מהאתר). לאשר?"
    )
    assert offer.approved == "אושר: תספורת נשים, מחיר 130 ₪."


def test_an_hours_replacement_names_the_weekday_and_only_what_changes() -> None:
    old = entry("hours", weekday=5, **OPEN_DAY)
    one = waiting(
        "hours",
        {"weekday": 5, "opens_at": "09:00", "closes_at": "17:00"},
        "file",
        about=old,
    )
    [offer] = confirm.eligible(known(old), [one], CATALOG)
    assert offer.line == "שישי: סגירה עכשיו 13:00, אחרי האישור 17:00 (מהקובץ). לאשר?"
    assert offer.approved == "אושר: שישי, סגירה 17:00."


def test_a_phone_on_the_one_row_entry_is_named_by_the_templates_subject() -> None:
    old = entry("location", city="חיפה", phone="04-1")
    one = waiting("location", {"phone": "04-8123456"}, "website", about=old)
    [offer] = confirm.eligible(known(old), [one], CATALOG)
    assert offer.line == (
        "פרטי העסק: טלפון עכשיו 04-1, אחרי האישור 04-8123456 (מהאתר). לאשר?"
    )


def test_a_duration_is_said_in_minutes() -> None:
    one = waiting("service", {"name": "החלקה", "duration_minutes": 120})
    [offer] = confirm.eligible(known(), [one], CATALOG)
    assert offer.line == "החלקה: משך 120 דקות (מחושב ממה שאמרתם). לאשר?"


def test_the_lines_words_are_the_templates_not_the_codes() -> None:
    """The same eligible suggestion, another template's words, another line."""
    data = CATALOG.model_dump(mode="json")
    data["confirm"]["fields"]["price_amount"]["label"] = "FEE"
    data["confirm"]["money"] = "{} EUR"
    data["confirm"]["ask"] = "OK?"
    data["confirm"]["sources"]["interview"] = "worked out"
    other = Catalog.model_validate(data)
    [offer] = confirm.eligible(known(), [price("Cut")], other)
    assert offer.line == "Cut: FEE 70 EUR (worked out). OK?"


# --- who is eligible (element 1), row by row --------------------------------------


def test_the_owners_own_source_and_an_unknown_source_are_never_offered() -> None:
    fields = {"name": "א", "price_kind": "fixed", "price_amount": "70.00"}
    for source in ("owner", "somewhere"):
        assert (
            confirm.eligible(known(), [raw("service", fields, source)], CATALOG) == []
        )


def test_free_text_and_unlisted_fields_make_a_suggestion_ineligible() -> None:
    free = waiting("service", {"name": "ב", "description": "טקסט חופשי"})
    policy = waiting("policy", {"topic": "cancellation", "statement": "עד 24 שעות"})
    note = waiting("hours", {"weekday": 0, "note": "חג"})
    plus_free = waiting(
        "service",
        {"name": "ג", "price_kind": "fixed", "price_amount": 5, "description": "x"},
    )
    assert confirm.eligible(known(), [free, policy, note, plus_free], CATALOG) == []


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "א", "price_kind": "from", "price_amount": 70},
        {"name": "א", "price_kind": "on_consultation"},
    ],
)
def test_a_price_that_is_not_fixed_is_decided_on_the_review_screen(
    fields: Json,
) -> None:
    assert confirm.eligible(known(), [waiting("service", fields)], CATALOG) == []


def test_a_closed_day_and_a_dated_day_and_a_break_are_not_offered() -> None:
    closed = waiting("hours", {"weekday": 6, "is_closed": True})
    dated = waiting(
        "hours", {"on_date": "2027-04-22", "opens_at": "09:00", "closes_at": "12:00"}
    )
    broken = waiting(
        "hours",
        {
            "weekday": 1,
            "opens_at": "09:00",
            "closes_at": "17:00",
            "break_starts_at": "12:00",
            "break_ends_at": "13:00",
        },
    )
    assert confirm.eligible(known(), [closed, dated, broken], CATALOG) == []


def test_a_silent_field_never_changes_a_value_the_brain_holds() -> None:
    old = entry("service", name="א", price_kind="from", price_amount="50.00")
    one = waiting(
        "service",
        {"name": "א", "price_kind": "fixed", "price_amount": 70},
        about=old,
    )
    assert confirm.eligible(known(old), [one], CATALOG) == []


def test_a_suggestion_that_is_not_a_whole_entry_is_not_offered() -> None:
    """A price with no name of an entry that does not exist is not an entry."""
    one = raw("hours", {"weekday": 2, "closes_at": "17:00"})
    assert confirm.eligible(known(), [one], CATALOG) == []


def test_an_entry_deleted_since_is_not_offered() -> None:
    gone = entry("service", name="א", price_kind="fixed", price_amount="10.00")
    made = price("א")
    one = OpenOne(
        Suggested(
            made.suggested.id,
            made.suggested.kind,
            id_of(gone),
            made.suggested.match_key,
            made.suggested.fields,
        ),
        "interview",
    )
    assert confirm.eligible(known(), [one], CATALOG) == []


def test_several_entries_of_the_name_is_not_offered() -> None:
    """Two entries one key finds ("Gel", "GEL"), neither the exact name: it may be about
    either, so a person decides."""
    a = entry("service", name="Gel", price_kind="fixed", price_amount="10.00")
    b = entry("service", name="GEL", price_kind="fixed", price_amount="10.00")
    assert confirm.eligible(known(a, b), [price("gel", 99)], CATALOG) == []


def test_a_disagreement_a_duplicate_and_a_near_name_are_decided_by_a_person() -> None:
    a, b = price("פן", 80), price("פן", 90)
    assert confirm.eligible(known(), [a, b], CATALOG) == []  # they disagree
    same = price("תספורת", 70, "website"), price("תספורת", 70, "file")
    assert confirm.eligible(known(), list(same), CATALOG) == []  # the same fact twice
    near = entry("service", name="תספורת גברים", price_kind="fixed", price_amount="1")
    only = price("תספורת גבר", 70)
    assert confirm.eligible(known(near), [only], CATALOG) == []  # maybe the same one


def test_one_decided_by_others_does_not_block_a_clean_neighbour() -> None:
    a, b, clean = price("פן", 80), price("פן", 90), price("צבע", 200)
    assert lines(confirm.eligible(known(), [a, b, clean], CATALOG)) == [
        "צבע: מחיר 200 ₪ (מחושב ממה שאמרתם). לאשר?"
    ]


def test_a_value_the_brain_already_holds_is_nothing_to_confirm() -> None:
    old = entry("service", name="א", price_kind="fixed", price_amount="70.00")
    one = waiting(
        "service", {"name": "א", "price_kind": "fixed", "price_amount": 70}, about=old
    )
    assert confirm.eligible(known(old), [one], CATALOG) == []


def test_a_replacement_of_a_known_value_stays_eligible() -> None:
    old = entry("service", name="א", price_kind="fixed", price_amount="50.00")
    one = waiting(
        "service", {"name": "א", "price_kind": "fixed", "price_amount": 70}, about=old
    )
    assert len(confirm.eligible(known(old), [one], CATALOG)) == 1


@pytest.mark.parametrize(
    "name",
    ["שאלה?", "שורה\nשנייה", "כוכב *מודגש*", "קו_תחתון", "א" * 300, "  "],
)
def test_a_name_that_would_change_or_add_a_question_is_not_offered(name: str) -> None:
    """The stored reply is what the next yes is compared with: the line must survive
    `shown_text` byte for byte and hold one question mark."""
    fields = {"name": name, "price_kind": "fixed", "price_amount": "70.00"}
    assert confirm.eligible(known(), [raw("service", fields)], CATALOG) == []


@pytest.mark.parametrize(
    "name",
    [
        "פן: מחיר 50 ₪ (מחושב ממה שאמרתם). ובנוסף פן ארוך",  # S2's probe
        "פן (חדש)",
        "פן.",
        "פן ₪",
        "פן 2",
        "פן מהאתר",  # a source word of the template
        "פן מחושב ממה שאמרתם",
        "פן מהקובץ",
        "ש" * 41,
    ],
)
def test_a_name_that_could_fake_the_lines_structure_is_decided_on_the_review_screen(
    name: str,
) -> None:
    fields = {"name": name, "price_kind": "fixed", "price_amount": "70.00"}
    for source in ("website", "interview"):
        one = raw("service", fields, source)
        assert confirm.eligible(known(), [one], CATALOG) == []


def test_a_plain_name_up_to_forty_characters_is_offered() -> None:
    name = "ש" * 40
    fields = {"name": name, "price_kind": "fixed", "price_amount": "70.00"}
    assert len(confirm.eligible(known(), [raw("service", fields)], CATALOG)) == 1


def test_an_interview_suggestion_with_no_quote_is_a_guess_and_is_not_offered() -> None:
    """Review E1: the extractor guessed ("זה 550 סופי" after hedged services); a guess
    is decided on the review screen. One from a page or a file has its own check."""
    fields = {"name": "החלקה", "price_kind": "fixed", "price_amount": "550.00"}
    made = raw("service", fields)
    for blank in (None, "", "   "):
        one = OpenOne(made.suggested, "interview", blank)
        assert confirm.eligible(known(), [one], CATALOG) == []
    assert len(confirm.eligible(known(), [made], CATALOG)) == 1  # a real quote
    from_site = OpenOne(made.suggested, "website", None)
    assert len(confirm.eligible(known(), [from_site], CATALOG)) == 1


@pytest.mark.parametrize(
    ("name", "quote", "offered"),
    [
        ("החלקה", "זה 550 סופי", False),  # a real quote that does not name the service
        ("תספורת גברים", "ותספורת גברים … פחות 50", True),
        ("פן", "פן עולה שמונים שקל", True),
        ("פן", "פֶּן עולה שמונים שקל", True),  # vowel points do not matter
        ("תספורת גברים", "תספורת  גברים (ם)", True),  # spaces and marks do not matter
    ],
)
def test_an_owner_suggestion_is_offered_only_when_its_quote_names_the_entry(
    name: str, quote: str, offered: bool
) -> None:
    fields = {"name": name, "price_kind": "fixed", "price_amount": "50.00"}
    made = raw("service", fields)
    one = OpenOne(made.suggested, "interview", quote)
    assert (len(confirm.eligible(known(), [one], CATALOG)) == 1) is offered
    # a suggestion from a page or a file has its own check, not this one
    site = OpenOne(made.suggested, "website", quote)
    assert len(confirm.eligible(known(), [site], CATALOG)) == 1


def test_more_waiting_than_a_read_holds_offers_nothing() -> None:
    assert confirm.eligible(known(), [price("א")], CATALOG, complete=False) == []


def test_a_template_with_no_words_offers_nothing() -> None:
    data = CATALOG.model_dump(mode="json")
    data["confirmable"], data["confirm"] = [], None
    assert confirm.eligible(known(), [price("א")], Catalog.model_validate(data)) == []


def test_the_order_is_the_order_given() -> None:
    first, second = price("א", 1), price("ב", 2)
    assert [o.id for o in confirm.eligible(known(), [first, second], CATALOG)] == [
        first.suggested.id,
        second.suggested.id,
    ]


# --- the stored offer and its cooldown (elements 4 and 7) -------------------------


def test_the_stored_reply_must_end_with_exactly_one_recomputed_line() -> None:
    a, b = price("א", 1), price("ב", 2)
    offers = confirm.eligible(known(), [a, b], CATALOG)
    stored = f"אם הבנתי נכון:\n{offers[1].line}"
    assert confirm.matching(offers, stored) == offers[1]
    assert confirm.matching(offers, offers[0].line) == offers[0]
    # a lookalike in the middle, the real line not last, a line changed since
    assert confirm.matching(offers, f"{offers[0].line}\nועוד משהו") is None
    assert confirm.matching(offers, "אם הבנתי נכון:") is None
    assert confirm.matching(offers, None) is None
    assert confirm.matching(offers, "") is None
    assert confirm.matching([], stored) is None


def test_two_equal_lines_match_nothing() -> None:
    [one] = confirm.eligible(known(), [price("א")], CATALOG)
    assert confirm.matching([one, one], one.line) is None


def test_an_offer_is_not_repeated_for_three_turns_and_at_most_twice() -> None:
    line = "א: מחיר 1 ₪ (מחושב ממה שאמרתם). לאשר?"
    history = [(5, f"אם הבנתי נכון:\n{line}")]
    assert [confirm.cooled(line, history, t) for t in (6, 7, 8, 9)] == [
        True,
        True,
        True,
        False,
    ]
    twice = [(2, line), (5, line)]
    assert confirm.cooled(line, twice, 20)  # never a third time in the window
    assert not confirm.cooled(line, [(5, "no offer here")], 6)


def test_the_next_offer_is_the_oldest_that_is_not_cooled() -> None:
    a, b = price("א", 1), price("ב", 2)
    offers = confirm.eligible(known(), [a, b], CATALOG)
    assert confirm.next_offer(offers, [], 3) == offers[0]
    assert confirm.next_offer(offers, [(2, offers[0].line)], 3) == offers[1]
    both = [(1, offers[0].line), (2, offers[1].line)]
    assert confirm.next_offer(offers, both, 3) is None
    assert confirm.next_offer([], [], 3) is None


# --- what the decision may call (elements 4, 5) -----------------------------------


def test_what_approve_may_refuse_is_the_data_and_never_the_caller() -> None:
    from aibos_api.core.errors import AppError, ErrorCode
    from aibos_api.modules.proposals.review import ProposalChanged, ProposalDecided

    assert confirm.not_applied(ProposalDecided("approved"))
    assert confirm.not_applied(ProposalChanged())
    assert confirm.not_applied(AppError(ErrorCode.NOT_FOUND, 404, "x"))
    assert not confirm.not_applied(AppError(ErrorCode.FORBIDDEN, 403, "x"))
    assert not confirm.not_applied(RuntimeError("the database"))


# --- the decision (T235 step 3): what `apply` may and may not do ----------------


def test_apply_has_no_edit_and_no_settle_and_never_passes_one_to_approve() -> None:
    names = set(inspect.signature(confirm.apply).parameters)
    assert not names & {"edited", "settle"}
    # the call to `approve` names `edited=None` and `settle=()`: the Brain row keeps the
    # suggestion's source, and no other suggestion is settled
    tree = ast.parse(inspect.getsource(confirm.apply))
    (call,) = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "approve"
    ]
    given = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert given == {"edited": "None", "settle": "()"}


def test_a_reply_that_ends_with_the_templates_question_looks_like_an_offer() -> None:
    words = salon_catalog().confirm
    assert words is not None
    assert confirm.looks_like_offer(
        f"אם הבנתי נכון:\nפן: מחיר 130 ₪. {words.ask}", words
    )
    assert not confirm.looks_like_offer("באיזו עיר נמצא הסלון?", words)
    assert not confirm.looks_like_offer(None, words)
    assert not confirm.looks_like_offer(
        f"{words.ask}\nבסדר.", words
    )  # not the last line


def test_recorded_leaves_confirmations_off_the_wire_when_it_is_zero() -> None:
    from aibos_api.core.streams import encode
    from aibos_api.modules.onboarding.events import InterviewRecorded

    none = InterviewRecorded(changes=1, nones=0, suggestions=0, refused=0)
    assert b"confirmations" not in encode(none)  # v1's four counts, as they were
    one = InterviewRecorded(
        changes=0, nones=0, suggestions=0, refused=0, confirmations=1
    )
    assert b'"confirmations":1' in encode(one)
