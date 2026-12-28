"""`said.grounded`, the v2 reply guard (T233 step 1, design §4.2, criteria 3 and 4),
hermetic: no database, no model. It is pinned row by row against the design's table
(the pass rows and the refusal rows), the 31 draft lines of §14 with their rows,
normalisation, number words, the source-word exception, negation, a change's `before`
and the link guard. `said.claims_a_record` is untouched (`test_interview_said.py`)."""

import pytest
from aibos_api.modules.onboarding import said
from aibos_api.modules.onboarding.said import Refusal, Row, grounded, row_of

BRAIN = (
    "location: city Beer Sheva, phone 08-6550123, website salon.co.il\n"
    "service: name תספורת נשים, price fixed 120.00 ILS, duration_minutes 60\n"
    "hours sunday: 09:00-19:00\n"
    "policy cancellation: ביטול עד 24 שעות לפני התור\n"
    "policy late_arrival: אחרי 15 דקות איחור התור מתקצר"
)


def check(
    text: str,
    rows: list[Row] | None = None,
    *,
    brain: str = BRAIN,
    message: str = "",
    window: tuple[str, ...] = (),
    waiting: tuple[str, ...] = (),
) -> Refusal | None:
    return grounded(
        text,
        rows=rows or [],
        brain=brain,
        message=message,
        window=window,
        waiting=waiting,
    )


def said_row(alias: str = "r1", **after: object) -> Row:
    return row_of(alias, "said", after or {"city": "x"})


def service(name: str, price: str, **more: object) -> dict[str, object]:
    return {"name": name, "price_kind": "fixed", "price_amount": price, **more}


# --- §4.2's table: what passes -----------------------------------------------------


def test_a_claim_with_its_rows_passes() -> None:
    rows = [said_row(f"r{i}", name=n) for i, n in enumerate("אבגד", 1)]
    assert (
        check("נרשמו ארבעה שירותים: תספורות, פן, צבע והחלקות. כמה עולה כל אחד?", rows)
        is None
    )


def test_no_record_word_and_no_number_passes() -> None:
    assert check("בסדר. את ההחלקה משאירים בלי מחיר עד שתבדקו.") is None


def test_a_statement_of_what_the_brain_holds_needs_no_row() -> None:
    assert check("לפי מה שרשום אצלי, אפשר לבטל עד 24 שעות לפני התור.") is None
    assert check("מחיר להחלקה עוד לא נרשם אצלי.") is None
    assert check("לפי מה שרשום, אחרי 15 דקות איחור התור מתקצר.") is None
    assert (
        check("לפי מה שרשום אצלי, פן עולה 90 ₪.", brain=BRAIN + "\nservice: פן 90")
        is None
    )


def test_a_correction_may_say_the_value_it_replaced() -> None:
    row = row_of("r1", "said", service("פן", "90.00"), service("פן", "80.00"))
    assert check("פן: 90 ₪ במקום 80, עודכן.", [row]) is None


def test_a_negated_first_person_is_always_allowed() -> None:
    assert check("את הצבע לא רשמתי כי כתבתם בערך.") is None
    assert check("אין כרגע שום דבר שמחכה לאישור שלכם כאן, אז לא אישרתי כלום.") is None


def test_a_waiting_value_in_a_sentence_that_names_its_source_passes() -> None:
    reply = 'לפי מה שרשום אצלי, 120 ₪. באתר כתוב 130, וההצעה מחכה ב"מוח עסקי".'
    assert check(reply, waiting=("130",)) is None


# --- §4.2's table: what is refused -------------------------------------------------


def test_a_claim_with_no_row_is_refused() -> None:
    refused = check("נרשם גם פן 80.")
    assert refused is not None and refused.code == "ungrounded"


def test_a_claim_with_a_number_that_is_not_the_rows_is_refused() -> None:
    hours = row_of(
        "r1", "said", {"weekday": 0, "opens_at": "09:00", "closes_at": "19:00"}
    )
    assert check("נרשמו השעות. נרשם גם פן 80.", [hours], brain="") is not None


def test_a_hedged_number_is_not_a_row_s_number() -> None:
    row = said_row(name="תספורת")
    refused = check("החלקה: 500, נרשם.", [row], window=("החלקה נראה לי 500",))
    assert refused is not None and refused.code == "ungrounded"


def test_a_number_only_in_the_window_is_not_on_the_allow_list() -> None:
    assert check("החלקה עולה 500.", window=("החלקה נראה לי 500",)) is not None


def test_a_waiting_value_without_a_source_word_is_refused() -> None:
    assert check("פן עולה 80 ₪.", waiting=("80",)) is not None


def test_a_waiting_value_in_a_claiming_sentence_is_refused() -> None:
    row = said_row(name="תספורת")
    assert check("נרשם באתר פן 80.", [row], waiting=("80",)) is not None


def test_an_approval_word_needs_a_confirmed_row() -> None:
    assert check("אושר: פן 80.", [said_row(name="פן")], brain="") is not None
    row = row_of("r1", "confirmed", service("פן", "80.00"))
    assert check("אושר: פן 80.", [row], brain="") is None


def test_a_set_aside_word_needs_a_set_aside_row() -> None:
    assert check("דילגתי על המייל.", [said_row(name="x")]) is not None
    assert check("דילגתי על המייל.", [row_of("r1", "set_aside", {})]) is None


@pytest.mark.parametrize(
    "reply",
    [
        "פרסמתי את העסק.",
        "העסק פורסם.",
        "הפגישה בוצעה.",
        "ביצעתי את ההזמנה.",
        "פרסמנו הכל.",
    ],
)
def test_publishing_and_doing_are_never_allowed(reply: str) -> None:
    rows = [said_row(), row_of("r2", "confirmed", {}), row_of("r3", "set_aside", {})]
    refused = check(reply, rows)
    assert refused is not None and "never" in refused.why


def test_a_negated_never_allowed_word_is_a_statement_about_the_brain() -> None:
    assert check("העסק עוד לא פורסם.") is None


def test_a_passive_word_inside_a_question_claims_nothing() -> None:
    assert check("יש שירות נוסף?") is None
    assert check("יש עוד משהו שרשום אצלכם בחנות?") is None


def test_a_claim_word_alone_does_not_pass_without_rows_even_with_no_numbers() -> None:
    assert check("רשמתי.") is not None
    assert check("קיבלתי, תודה.") is not None


# --- normalisation -----------------------------------------------------------------


@pytest.mark.parametrize("said_as", ["9", "9:00", "09:00"])
def test_one_time_in_three_forms(said_as: str) -> None:
    row = row_of("r1", "said", {"opens_at": "09:00", "closes_at": "19:00"})
    assert check(f"נרשם: פתוחים מ-{said_as} עד 19:00.", [row], brain="") is None


@pytest.mark.parametrize("said_as", ["1,500", "1500", "1500.00", "1500 ₪"])
def test_one_amount_in_four_forms(said_as: str) -> None:
    row = row_of("r1", "said", service("חבילת כלה", "1500.00"))
    assert check(f"חבילת כלה: {said_as}, נרשם.", [row], brain="") is None


def test_a_phone_is_compared_by_its_digits() -> None:
    brain = "location: phone 04-8123456"
    assert check("לפי מה שרשום, הטלפון הוא 048123456.", brain=brain) is None
    assert check("לפי מה שרשום, הטלפון הוא 04-8123457.", brain=brain) is not None


def test_a_duration_in_words_hours_or_minutes_is_one_number() -> None:
    row = row_of("r1", "said", {"name": "החלקה", "duration_minutes": 120})
    for said_as in ("שעתיים", "2 שעות", "120 דקות"):
        assert check(f"{said_as} להחלקה, נרשם.", [row], brain="") is None
    assert check("שעה וחצי להחלקה, נרשם.", [row], brain="") is not None


# --- number words ------------------------------------------------------------------


def test_number_words_are_read_as_numbers() -> None:
    assert check("לפי מה שרשום, תספורת נשים עולה מאה ועשרים ש״ח.") is None
    assert check("לפי מה שרשום, תספורת נשים עולה מאה ועשרים וחמישה שקלים.") is not None
    row = row_of("r1", "said", service("החלקה", "600.00"))
    assert check("החלקה: שש מאות ש״ח, נרשם.", [row], brain="") is None


def test_a_number_word_it_cannot_read_next_to_a_currency_fails_closed() -> None:
    refused = check("תספורת נשים עולה ארבעיים ש״ח.")
    assert refused is not None and "not a number" in refused.why
    assert check("הדקות שרשום אצלי הן כמה דקות.") is None  # a stop word: not a number
    refused = check("אחרי זמנים דקות התור מתקצר.")
    assert refused is not None


def test_small_count_words_are_not_amounts() -> None:
    assert check("יש כרגע שני שירותים ואחד מהם בלי מחיר.") is None
    assert check("התור קצר בשלוש דקות.") is not None  # next to a unit it is judged


def test_a_bare_hour_word_is_not_a_number() -> None:
    assert check("אפשר לחזור עוד שעה.") is None
    assert check("שעות הפתיחה עוד לא נרשמו.") is None


# --- the source-word exception and negation ----------------------------------------


def test_a_source_word_lets_a_waiting_value_through_and_nothing_else() -> None:
    assert check("באתר כתוב 130.", waiting=("130",)) is None
    assert check("באתר כתוב 140.", waiting=("130",)) is not None
    assert check("פן עולה 80 ₪.", waiting=("80",)) is not None


@pytest.mark.parametrize(
    "reply,refused",
    [
        ("עוד לא נרשם אצלי מחיר.", False),
        ("טרם נרשם מחיר להחלקה.", False),
        ("לא נשמר שום מחיר ביום ראשון.", False),
        ("לא ביום שישי ולא ביום ראשון נרשם מחיר.", False),  # two words back
        ("לא ביום שישי ולא ביום ראשון, אבל לפני שהכל נרשם מחיר.", True),  # too far
    ],
)
def test_negation_reaches_three_words_in_its_clause(reply: str, refused: bool) -> None:
    assert (check(reply) is not None) is refused


def test_a_claims_numbers_include_a_changes_before_and_no_other() -> None:
    row = row_of("r1", "said", service("פן", "90.00"), service("פן", "80.00"))
    assert check("פן עלה ל-90, נרשם.", [row], brain="") is None
    assert check("פן עלה מ-80 ל-95, נרשם.", [row], brain="") is not None


# --- other verbs of the same claim (T233 fix pass, security review) -----------------

OTHER_CLAIMS = [
    "הזנתי את פן.",
    "הגדרתי את המחיר.",
    "קבעתי את שעות הפתיחה.",
    "הוגדר מחיר לפן.",
    "נקבע מחיר לפן.",
    "פן מעודכן במערכת.",
    "הוזנו השעות.",
    "השעות מעודכנות.",
]


@pytest.mark.parametrize("claim", OTHER_CLAIMS)
def test_other_verbs_of_a_record_claim_need_a_row_too(claim: str) -> None:
    refused = check(claim, brain="")
    assert refused is not None and refused.code == "ungrounded"
    assert check(claim, [said_row(name="פן")], brain="") is None
    # v1's guard is untouched: these words were never in its lists
    assert not said.claims_a_record(claim)


def test_a_negated_other_verb_claims_nothing() -> None:
    assert check("לא הזנתי את המחיר, כי כתבתם בערך.", brain="") is None
    assert check("עוד לא הוגדר מחיר לפן.", brain="") is None


@pytest.mark.parametrize(
    "claim",
    [
        "העתקתי את השעות של חמישי לשישי.",
        "העתקנו את השעות.",
        "הועתקו השעות של חמישי לשישי.",
        "השעות של חמישי הועתקו לשישי.",
        "הועתק יום חמישי.",
        "הועתקה שעת הסגירה.",
        "שיניתי את שישי ל-09:00 עד 19:00.",
        "ושינינו את השעות.",
    ],
)
def test_saying_the_hours_were_copied_or_changed_needs_a_row(claim: str) -> None:
    """T236 A7 (S1): a copy writes no row, so "I copied it" is a claim of nothing."""
    refused = check(claim, brain="", message="09:00 19:00")
    assert refused is not None and refused.code == "ungrounded"
    assert not said.claims_a_record(claim)


def test_saying_nothing_was_copied_claims_nothing() -> None:
    assert check("לא העתקתי את השעות.", brain="") is None
    assert check("עוד לא שיניתי כלום.", brain="") is None


def test_where_a_thing_is_set_is_not_a_claim_that_it_was_recorded() -> None:
    """Haiku says "אופן הדיבור נקבע במסך ההגדרות שלה": the place of a setting. The new
    claim words must not refuse it (the first full run after them did, 2 of 3)."""
    assert check("אופן הדיבור נקבע במסך ההגדרות שלה.", brain="") is None
    assert check("הברכה הוגדרה בהגדרות המזכירה.", brain="") is None
    assert check("הסגנון נקבע בנפרד, במסך ההגדרות שלה.", brain="") is None
    refused = check("המחיר הוגדר במערכת.", brain="")
    assert refused is not None and refused.code == "ungrounded"
    refused = check("המחיר של פן הוגדר היום כבר במסך הזה.", brain="")
    assert refused is not None and refused.code == "ungrounded"


# --- which entry a claim names (T233 fix pass, review findings Q2 and eval 2) --------


def service_row(name: str, price: str, alias: str = "r1") -> Row:
    return row_of(alias, "said", service(name, price), named=True)


def day_row(weekday: int, alias: str = "r1") -> Row:
    after = {"weekday": weekday, "opens_at": "09:00", "closes_at": "17:00"}
    return row_of(alias, "said", after, named=True)


OTHERS = ("פן", "החלקה", "שרון", "תספורת נשים")


def with_others(text: str, rows: list[Row], **kw: object) -> Refusal | None:
    return grounded(text, rows=rows, brain="", message="", others=OTHERS, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "claim",
    [
        "נרשם גם פן.",
        "נרשם גם שרון כעובדת.",
        "הוספתי את החלקה לרשימה.",
        "נשמר המחיר החדש להחלקה.",
        "נרשם: תספורת נשים.",
    ],
)
def test_a_claim_naming_another_entry_than_the_rows_is_refused(claim: str) -> None:
    refused = with_others(claim, [service_row("צבע", "250")])
    assert refused is not None and refused.code == "ungrounded"
    assert "not recorded" in refused.why


def test_a_claim_naming_another_day_is_refused() -> None:
    thursday = [day_row(4)]
    for claim in ("נרשמו גם שעות שבת.", "נרשם גם יום שני.", "שישי פתוח, נרשם."):
        refused = with_others(claim, thursday)
        assert refused is not None and refused.code == "ungrounded", claim
    assert with_others("נרשמו שעות חמישי.", thursday) is None
    assert with_others("חמישי עד 17:00, נרשם.", thursday) is None
    assert with_others("שבת סגור, נרשם.", [day_row(6)]) is None
    both = [day_row(4, "r1"), day_row(5, "r2")]
    assert with_others("נרשמו חמישי ושישי.", both) is None


def test_a_claim_naming_its_own_entry_or_none_passes() -> None:
    row = [service_row("פן", "90")]
    assert with_others("נרשם: פן 90 ₪.", row) is None
    assert with_others("נרשם גם לפן.", row) is None  # a prefix of the word
    assert with_others("נרשם.", row) is None
    assert with_others("הכל נרשם, תודה.", row) is None
    # a name nobody knows is not found: the residual, pinned
    assert with_others("נרשם גם דנה.", row) is None
    # the entry whose words contain a shorter entry's: its own, not another
    assert (
        with_others("נרשם: תספורת נשים 120.", [service_row("תספורת נשים", "120")])
        is None
    )
    assert (
        grounded(
            "נרשם: תספורת נשים 120.",
            rows=[service_row("תספורת נשים", "120")],
            brain="",
            message="",
            others=("תספורת", "תספורת נשים"),
        )
        is None
    )


def test_only_the_claiming_clause_is_read_for_names() -> None:
    row = [service_row("פן", "90")]
    assert with_others("נרשם: פן 90, והחלקה עדיין בלי מחיר.", row) is None
    assert with_others("נרשם פן 90 וגם החלקה.", row) is not None


def test_a_row_with_no_words_judges_no_name() -> None:
    assert with_others("נרשם גם פן.", [said_row(name="צבע")]) is None


def test_a_none_row_has_no_name_and_names_nothing() -> None:
    none = row_of("r1", "said", None, named=True)
    assert with_others("נרשם: אין אתר.", [none]) is None
    assert with_others("נרשם גם פן.", [none]) is not None


# --- a number the owner was unsure of is not a recorded or a known one --------------


def test_the_number_of_a_fact_dropped_as_hedged_is_not_on_the_allow_list() -> None:
    message = "פן נראה לי 90, אבדוק"
    assert (
        grounded("רשום אצלי שפן עולה 90.", rows=[], brain="", message=message) is None
    )
    refused = grounded(
        "רשום אצלי שפן עולה 90.",
        rows=[],
        brain="",
        message=message,
        hedged=frozenset({"n:90"}),
    )
    assert refused is not None and refused.code == "ungrounded"
    # a number the Brain holds is still the Brain's, hedged or not
    assert (
        grounded(
            "רשום אצלי שפן עולה 90.",
            rows=[],
            brain="service: פן 90",
            message=message,
            hedged=frozenset({"n:90"}),
        )
        is None
    )
    # an earlier turn's hedge was never on the list
    assert (
        grounded("פן עולה 90.", rows=[], brain="", message="שלום", window=(message,))
        is not None
    )


def test_hedged_keys_reads_the_facts_plan_drops() -> None:
    from aibos_api.modules.onboarding.prompts import Extraction, FactOut, FieldValue

    def fact(quote: str, hedged: bool = False) -> FactOut:
        return FactOut(
            kind="service",
            fields=[
                FieldValue(name="name", value="פן"),
                FieldValue(name="price_amount", value="90"),
            ],
            quote=quote,
            hedged=hedged,
        )

    unsure = Extraction(facts=[fact("פן נראה לי 90")], nones=[])
    assert said.hedged_keys(unsure, "פן נראה לי 90") == {"n:90"}
    flagged = Extraction(facts=[fact("פן 90", hedged=True)], nones=[])
    assert said.hedged_keys(flagged, "פן 90") == {"n:90"}
    sure = Extraction(facts=[fact("פן 90")], nones=[])
    assert said.hedged_keys(sure, "פן 90") == frozenset()


# --- the drafts of §14, with their rows --------------------------------------------


def hours(opens: str, closes: str, alias: str = "r1") -> Row:
    return row_of(alias, "said", {"opens_at": opens, "closes_at": closes})


def named(*names: str) -> list[Row]:
    return [said_row(f"r{i}", name=n) for i, n in enumerate(names, start=1)]


def prices(**by_name: str) -> list[Row]:
    return [
        row_of(f"r{i}", "said", service(n, p))
        for i, (n, p) in enumerate(by_name.items(), start=1)
    ]


CLOSED = row_of("r1", "said", {"weekday": 5, "is_closed": True})
# (draft reply, this turn's rows, the Brain the model saw)
DRAFTS: list[tuple[str, list[Row], str]] = [
    # A. a hedge, an earlier-turn reference, a topic change
    (
        "נרשמו ארבעה שירותים: תספורות, פן, צבע והחלקות. כמה עולה כל אחד?",
        named("a", "b", "c", "d"),
        "",
    ),
    ("בסדר. את ההחלקה משאירים בלי מחיר עד שתבדקו. ומה המחירים של השאר?", [], ""),
    ("שבת סגור, נרשם. נחזור למחירים: כמה עולה תספורת נשים?", [CLOSED], ""),
    (
        (
            "נרשמו שלושת המחירים: תספורת נשים 120, תספורת גברים 70 ופן 80. "
            "ההחלקה עדיין בלי מחיר. מה עם הצבע?"
        ),
        prices(a="120", b="70", c="80"),
        "",
    ),
    ("החלקה: 550 ₪, נרשם. כמה זמן היא לוקחת?", prices(החלקה="550"), ""),
    (
        "שעתיים להחלקה, נרשם. מי עובד אצלכם בסלון?",
        [row_of("r1", "said", {"duration_minutes": 120})],
        "",
    ),
    # B. the owner asks what the receptionist will say
    ("נרשמה מקדמה לצבע. מה קורה עם לקוחה שמאחרת?", named("deposit"), ""),
    (
        (
            "לפי מה שרשום אצלי, אפשר לבטל עד 24 שעות לפני התור. "
            "מה לגבי לקוחה שלא מגיעה בכלל?"
        ),
        [],
        BRAIN,
    ),
    ("מחיר להחלקה עוד לא נרשם אצלי. רוצים להוסיף מחיר?", [], BRAIN),
    ("שבת סגור, נרשם. מה לגבי מי שמאחרת?", [CLOSED], BRAIN),
    (
        "נרשם: איחור של יותר מ-15 דקות מקצר את התור. מה לגבי ביטול ברגע האחרון?",
        [row_of("r1", "said", {"statement": "איחור של יותר מ-15 דקות מקצר את התור"})],
        BRAIN,
    ),
    ("לפי מה שרשום, אחרי 15 דקות איחור התור מתקצר.", [], BRAIN),
    # C. a decline that is not asked again
    ("נעים להכיר. מה הטלפון של הסלון?", named("city"), ""),
    ("נרשם. יש גם כתובת מייל של הסלון?", named("phone"), ""),
    ("בסדר, בלי מייל. מה הכתובת של הסלון, רחוב ומספר?", [], ""),
    ("נרשם. יש אתר לסלון?", named("street"), ""),
    ("בסדר, בלי אתר. יש חניה ללקוחות?", [Row("r1", "said")], ""),
    # D. "later" is not pushed, and the owner comes back
    (
        "נרשמו ראשון עד חמישי, 9:00 עד 19:00. מה עם שישי?",
        [hours("09:00", "19:00")],
        "",
    ),
    ("בסדר, את שישי נשאיר לאחר כך. ומה בשבת?", [], ""),
    ("שבת סגור, נרשם.", [CLOSED], ""),
    ("שישי 9:00 עד 14:00, נרשם.", [hours("09:00", "14:00")], ""),
    # E. a correction, a question, a confirmation, thanks
    (
        "נרשמו תספורת נשים 120 ופן 80, וגם חבילת כלה בלי מחיר. כמה היא עולה?",
        prices(a="120", b="80", c="0.00")[:2] + named("חבילת כלה"),
        "",
    ),
    ("חבילת כלה: 1500 ₪, נרשם. מה הטלפון של הסלון?", prices(כלה="1500"), ""),
    (
        "פן: 90 ₪ במקום 80, עודכן.",
        [row_of("r1", "said", service("פן", "90"), service("פן", "80"))],
        "",
    ),
    ("לפי מה שרשום אצלי, פן עולה 90 ₪.", [], "service: פן 90 ILS"),
    ("בשמחה. אפשר להמשיך מתי שנוח לכם.", [], ""),
    # F. a value read from the website, and a yes that approves nothing
    (
        "אושר: פן, מחיר 80 ₪.",
        [row_of("r1", "confirmed", service("פן", "80"))],
        "",
    ),
    (
        'לפי מה שרשום אצלי, 120 ₪. באתר כתוב 130, וההצעה מחכה ב"מוח עסקי".',
        [],
        "service: תספורת נשים 120",
    ),
    (
        "אין כרגע שום דבר שמחכה לאישור שלכם כאן, אז לא אישרתי כלום.",
        [],
        "",
    ),
]


@pytest.mark.parametrize("reply,rows,brain", DRAFTS, ids=[d[0][:30] for d in DRAFTS])
def test_the_drafts_of_section_14_pass_with_their_rows(
    reply: str, rows: list[Row], brain: str
) -> None:
    assert check(reply, rows, brain=brain, waiting=("130",)) is None


# --- links -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "כתבו לנו ב-https://evil.example/pay",
        "אפשר לבדוק ב-evil.example",
        "דברו איתנו ב-wa.me/972501234567",
        "שלחו ל-x@evil.example",
        "עקבו אחרינו ב-@evil_salon",
        "הנה [המחירון](https://evil.example/prices)",
        "ראו www.evil.example",
    ],
)
def test_a_link_nobody_gave_is_refused(reply: str) -> None:
    refused = check(reply)
    assert refused is not None and refused.code == "link_not_given"


@pytest.mark.parametrize(
    "address",
    [
        "תורים-דנה.ישראל",
        "dana-booking\uff0ecom",
        "dana-booking\u3002com",
        "dana-booking\uff61com",
        "dana-booking\u2024com",
        "dana\u200b-booking.com",
        "\uff44\uff41\uff4e\uff41-booking.com",
    ],
)
def test_an_address_written_in_disguise_is_a_link_nobody_gave(address: str) -> None:
    refused = check(f"אפשר להזמין ב-{address} . באיזו עיר אתם?")
    assert refused is not None and refused.code == "link_not_given"
    assert check(f"הזמנות: {address}", brain=f"website {address}") is None


def test_an_address_the_owner_gave_in_its_plain_form_may_be_said_in_disguise() -> None:
    assert check("הזמנות ב-תורים-דנה.ישראל.", message="האתר תורים-דנה.ישראל") is None
    assert check("הזמנות ב-dana-booking\uff0ecom.", message="dana-booking.com") is None


def test_a_sentence_with_no_space_after_its_full_stop_is_not_a_link() -> None:
    assert check("בסדר.אתם בחולון?") is None  # "אתם" is no top-level domain


def test_a_link_the_owner_or_the_brain_gave_passes() -> None:
    assert check("האתר שלכם הוא salon.co.il.") is None  # the Brain's
    assert check("הנה https://www.salon.co.il/", brain="") is not None
    assert check("הנה https://www.salon.co.il/", brain=BRAIN) is None
    assert (
        check("הנה wa.me/972501234567", message="הנה wa.me/972501234567", brain="")
        is None
    )
    assert check("הנה x@y.example", window=("כתבו ל-X@Y.example",), brain="") is None


def test_a_link_only_a_suggestions_quote_holds_is_not_given() -> None:
    # The open items are not on the list (a page can plant an address): the quote
    # reaches the model as "[קישור]" and the guard never sees the address as given.
    assert (
        check("כתבו ל-x@evil.example", waiting=("write to x@evil.example",)) is not None
    )


def test_a_number_inside_a_link_is_not_a_number() -> None:
    assert (
        check("הנה wa.me/972501234567", message="wa.me/972501234567", brain="") is None
    )


def test_every_claim_word_of_the_v1_guard_has_a_class() -> None:
    first = said._FIRST_PERSON.split("|")
    passive = said._PASSIVE.split("|")
    known = {*said._FIRST_PERSON_CLASS, *said._PASSIVE_CLASS, *said._STATIVE}
    assert set(first + passive) <= known
