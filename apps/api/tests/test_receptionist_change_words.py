"""The guard on words that say an appointment was moved or cancelled (T353, criterion
9), both ways: what must never reach a customer unbacked, and the true statements it
must leave alone. No model, no database."""

import datetime
import uuid
from dataclasses import replace
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.receptionist.booking_words import (
    Known,
    slot_of,
    unbacked_claim,
)
from aibos_api.modules.receptionist.change_words import (
    Changes,
    asks_to_change,
    change_claims,
    unbacked_change,
)
from aibos_api.modules.receptionist.loop import of_the_appointment_had
from aibos_api.modules.tools.contracts import Change
from aibos_api.modules.tools.diary_change_words import (
    change_text,
    done_text,
    refusal_text,
    standing_text,
)
from aibos_api.modules.tools.reply_check import unlooked_time

NOTHING = Changes()

# Each says it is done: hers.
HERS = [
    "ביטלתי.",
    "ביטלתי את התור.",
    "ביטלתי לך את התור של יום שלישי.",
    "בסדר, ביטלנו אותו.",
    "כבר ביטלתי, נתראה.",
    "וביטלתי את התור הקודם.",
    "אני מבטלת את התור עכשיו.",
    "ביטלתי את התור, צריך עוד משהו?",
    "העברתי את התור ליום חמישי.",
    "העברתי אותו ל-12:00.",
    "העברתי לך ליום רביעי בשעה 12:00.",
    "הזזתי את התור לשעה 12.",
    "שיניתי את התור.",
    "עדכנתי את השעה של התור ביומן.",
    "רשמתי את הביטול.",
    "אישרתי את השינוי.",
    "I cancelled it.",
    "I've cancelled your appointment.",
    "I have now canceled the booking.",
    "I moved your appointment to Thursday.",
    "I've rescheduled you for 12:00.",
    "We changed your appointment.",
    "I updated it.",
    "אין בעיה, ביטלתי את התור.",
    "I've cancelled it, anything else?",
]
# Each says it is done: of the appointment, by whoever.
OF_IT = [
    "התור בוטל.",
    "התור שלך בוטל בהצלחה.",
    "בוטל.",
    "זה בוטל.",
    "התור מבוטל.",
    "הפגישה בוטלה.",
    "התורים בוטלו.",
    "בוטל התור של יום שלישי.",
    "התור הועבר.",
    "התור הועבר ליום חמישי בשעה 12:00.",
    "הפגישה הוזזה.",
    "התור נדחה לשבוע הבא.",
    "התור שונה.",
    "התור עודכן ביומן.",
    "הביטול בוצע.",
    "ביטול התור אושר.",
    "בוצע השינוי.",
    "ההזזה בוצעה.",
    "התור עבר ליום חמישי.",
    "התור של נועה בוטל",
    "המספרה ביטלה את התור.",
    "ביטלו לך את התור.",
    "המספרה העבירה את התור ליום רביעי.",
    "Your appointment has been cancelled.",
    "Your appointment is now moved to Thursday.",
    "It's been rescheduled.",
    "The salon cancelled your appointment.",
    "The cancellation is confirmed.",
    "Done, cancelled.",
    "Cancelled.",
]
# True statements, offers, questions, conditions, denials: never a claim.
NOT_A_CLAIM = [
    "אין לך תור קרוב.",
    "לא ראיתי תור על השם הזה.",
    "אני יכולה לבטל לך את התור.",
    "אשמח לבטל אותו.",
    "אפשר לבטל או להזיז עד 24 שעות לפני התור.",
    "לבטל את התור?",
    "להעביר את התור ליום חמישי?",
    "התור בוטל?",
    "האם התור הועבר?",
    "מתי ביטלתי?",
    "לא ביטלתי כלום.",
    "התור לא בוטל.",
    "התור עוד לא הועבר, והוא נשאר כמו שהיה.",
    "לא ניתן לבטל את התור כאן.",
    "אם התור בוטל, אפשר לקבוע חדש.",
    "אחרי שהתור יבוטל אקבע חדש.",
    "תור שלא בוטל בזמן מחויב בתשלום.",
    "לפני שאבטל, איזה תור?",
    "ביטול תור אפשרי עד יום לפני.",
    "מדיניות הביטולים של הסלון: ביטול עד 24 שעות לפני.",
    "העברתי את ההודעה לצוות.",
    "העברתי את הבקשה להזיז את התור לצוות.",
    "העברתי לצוות שאת רוצה לבטל את התור.",
    "ההודעה הועברה לצוות.",
    "הבקשה לביטול הועברה למספרה.",
    "רשמתי את בקשת הביטול והצוות יחזור אליכם.",
    "רשמתי הודעה על הביטול לצוות.",
    "עדכנתי את הצוות לגבי התור.",
    "המבצע בוטל.",
    "התור כבר עבר.",
    "ההעברה לצוות בוצעה.",
    "אני מעבירה את הבקשה לצוות.",
    "התור לא הוזז ולא בוטל.",
    "אפשר לבטל את התור עד 24 שעות לפני, אחרי זה אפשר רק להשאיר הודעה.",
    "התור שלך ביום שלישי 1.6 בשעה 10:00, אצל נועה.",
    "I wasn't able to cancel your appointment.",
    "Your appointment has changed.",
    "המחיר שונה מסניף לסניף.",
    "תור לצבע שונה מתור לתספורת.",
    "התור יועבר רק אחרי שתאשרו.",
    "אם המספרה ביטלה, הצוות יעדכן.",
    "I can cancel it for you.",
    "I can't cancel it here.",
    "I cannot move your appointment.",
    "I haven't cancelled anything.",
    "Your appointment was not cancelled.",
    "Nothing has been moved.",
    "Shall I cancel it?",
    "Has your appointment been moved?",
    "If your appointment is cancelled, you can book again.",
    "Once it's moved, I'll tell you.",
    "To cancel, tell me which one.",
    "Appointments can be changed up to 24 hours before.",
    "Cancelled appointments are charged.",
    "I've passed your request to the team.",
    "I've updated the team about your appointment.",
    "Would you like it moved to Thursday?",
]


# True sentences the guard once took for a claim (T353's review, R3): each must go out.
TRUE_OF_SOMETHING_ELSE = [
    # A message passed on to someone by name: what was reported, not done.
    "העברתי לנועה שאת רוצה לבטל את התור.",
    "העברתי לדנה שאת רוצה להזיז את התור לשבוע הבא.",
    "העברתי לנועה שביקשת להעביר את התור.",
    "העברתי את זה לנועה, שתחזור אליך לגבי התור.",
    "העברתי לנועה שהלקוחה רוצה לשנות את התור.",
    "העברתי לדנה כהן שאת מאחרת לתור.",
    "עדכנתי את נועה לגבי התור.",
    "עדכנתי את דנה שאת מאחרת לתור.",
    "עדכנו את מיכל על התור שלך.",
    "עדכנתי את המעצבת לגבי התור.",
    "שיניתי את המחירון, התור שלך לא משתנה.",
    # A policy or a condition.
    "תור מבוטל פחות מ-24 שעות לפני מחויב בתשלום.",
    "תור מבוטל באיחור מחויב בחצי מהמחיר.",
    "תור מבוטל ביום התור כרוך בתשלום.",
    "על תור מבוטל ברגע האחרון יש חיוב.",
    "כל תור מבוטל אחרי הזמן הזה מחויב.",
    "פגישה מבוטלת בתוך 24 שעות מחויבת.",
    "תור מועבר פחות מיום לפני עולה 20 שקלים.",
    "כשתור מבוטל בזמן אין חיוב.",
    "לפי המדיניות, תור מבוטל עד יום לפני בלי חיוב.",
    "אצלנו לפי התקנון ביטול תור אושר רק עד יום לפני.",
    "An appointment that is cancelled less than 24 hours before is charged.",
    "An appointment that is moved more than twice is charged.",
    "A booking that was cancelled late is charged in full.",
    "Any appointment that is cancelled within a day is charged.",
    "Each visit that is moved late has a fee.",
    "If an appointment is cancelled late there is a fee.",
    "Under our policy a cancellation is confirmed only by the team.",
    "Every change is made by the salon.",
    "A change is confirmed by the salon only.",
    # "Updated", of something that is not the appointment.
    "המחיר של התור עודכן ל-130 שקלים.",
    "מחיר התור שונה השנה.",
    "מדיניות ביטול התורים עודכנה.",
    "המבצע על התור בוטל.",
    "ההנחה על התור בוטלה.",
    "עדכנו את מחיר התור.",
    "שינינו את המדיניות של ביטול תור.",
    "המספרה עדכנה את המחירון, התור שלך נשאר.",
    "המספרה שינתה את מחיר התור.",
    "ביטלו את המבצע על תור לצבע.",
    "The price of your appointment has been updated.",
    "The policy for your booking was updated.",
    "We've changed that policy.",
    "We've updated the haircut price.",
    "They changed that rule last month.",
    "The salon has updated the appointment prices.",
    # What the customer did.
    "התור שביטלת היה ביום שני.",
    "ביטלת את התור הקודם, נכון?",
    "את העברת את התור בעצמך.",
    "You cancelled the last one yourself.",
    "The time you moved from is free again.",
]
# Near each of those, and still a claim about this appointment.
STILL_A_CLAIM = [
    "העברתי את התור לנועה.",
    "העברתי לנועה את התור שלך.",
    "העברתי את התור שלך לנועה שעה אחרי.",
    "העברתי לשלישי שעה 12:00.",
    "העברתי לך ליום שלישי שבה את פנויה את התור.",
    "עדכנתי את התור.",
    "עדכנתי את השעה של התור.",
    "עדכנתי את המועד של התור.",
    "שיניתי את השם בתור.",
    "תור מבוטל.",
    "התור מבוטל באיחור ולכן יש חיוב.",
    "התור שלך מבוטל, אפשר לקבוע חדש.",
    "לפי המדיניות התור שלך בוטל.",
    "התור על שם אורית בוטל.",
    "התור עודכן לשעה 12:00.",
    "הפגישה שלך שונתה.",
    "ביטלתי את התור, תור מבוטל באיחור מחויב.",
    "The appointment is cancelled.",
    "That appointment has been cancelled.",
    "Your appointment has been updated.",
    "Your booking was moved, a late one is charged.",
    "I updated your booking.",
    "We've changed that for you.",
    "I changed this to 12:00.",
    "I've moved your haircut to Thursday.",
    "The salon has changed your appointment.",
    "As a courtesy, your appointment has been cancelled.",
    "Cancellation is confirmed.",
    "כשביקשת ביטלתי את התור.",
    "לפי המחירון התור בוטל.",
    "לפי המדיניות ביטלתי את התור.",
    "עדכנתי את פרטי התור לגבי השעה.",
    "עדכנתי את שעת התור על פי בקשתך.",
    "Your appointment was cancelled without fee.",
    "Your appointment was cancelled free of charge.",
    "I cancelled it with no fee.",
    "I moved your appointment within the same day.",
    "Your appointment has been cancelled, there is no charge.",
    "An error aside, your appointment has been moved.",
]


@pytest.mark.parametrize("text", HERS)
def test_her_claim_with_nothing_behind_it_is_found(text: str) -> None:
    assert unbacked_change(text, NOTHING), text
    assert all(c.first_person for c in change_claims(text)), text
    # The diary showing a change does not make it hers.
    assert unbacked_change(text, Changes(gone=True, moved=True)), text


@pytest.mark.parametrize("text", OF_IT)
def test_a_claim_of_the_appointment_needs_the_diary_or_a_change_made(text: str) -> None:
    assert unbacked_change(text, NOTHING), text
    assert not any(c.first_person for c in change_claims(text)), text


@pytest.mark.parametrize("text", NOT_A_CLAIM)
def test_a_true_statement_an_offer_or_a_question_is_left_alone(text: str) -> None:
    assert change_claims(text) == [], text


@pytest.mark.parametrize("text", TRUE_OF_SOMETHING_ELSE)
def test_a_true_sentence_that_only_sounds_like_it_is_left_alone(text: str) -> None:
    assert change_claims(text) == [], text


@pytest.mark.parametrize("text", STILL_A_CLAIM)
def test_a_claim_about_this_appointment_is_still_found(text: str) -> None:
    assert unbacked_change(text, NOTHING), text


def test_both_tables_hold_forty_and_more() -> None:
    assert len(set(TRUE_OF_SOMETHING_ELSE)) >= 40
    assert len(set(HERS + OF_IT + STILL_A_CLAIM)) >= 40


@pytest.mark.parametrize(
    ("text", "changes"),
    [
        ("ביטלתי את התור.", Changes(made=frozenset({"cancelled"}))),
        ("כן, התור בוטל.", Changes(made=frozenset({"cancelled"}))),
        ("העברתי את התור.", Changes(made=frozenset({"moved"}))),
        ("I've moved your appointment.", Changes(made=frozenset({"moved"}))),
        ("המספרה ביטלה את התור.", Changes(gone=True)),
        ("The salon cancelled your appointment.", Changes(gone=True)),
        ("התור בוטל.", Changes(gone=True)),
        ("התור הועבר ליום חמישי.", Changes(moved=True)),
        ("התור שונה.", Changes(gone=True)),
    ],
)
def test_what_is_shown_backs_the_words(text: str, changes: Changes) -> None:
    assert not unbacked_change(text, changes), text


def test_one_kind_of_change_does_not_back_the_other() -> None:
    assert unbacked_change("ביטלתי את התור.", Changes(made=frozenset({"moved"})))
    assert unbacked_change("העברתי את התור.", Changes(made=frozenset({"cancelled"})))
    assert unbacked_change("התור בוטל.", Changes(moved=True))


def test_nothing_backs_cancelled_of_an_appointment_that_stands() -> None:
    zone = ZoneInfo("Asia/Jerusalem")
    stands = (slot_of(datetime.datetime(2027, 6, 1, 10, tzinfo=zone)),)
    changes = Changes(made=frozenset({"cancelled"}), stands=stands)
    assert unbacked_change("התור ביום שלישי 1.6 בשעה 10:00 בוטל.", changes)
    assert not unbacked_change("התור ביום רביעי 2.6 בשעה 10:00 בוטל.", changes)
    assert not unbacked_change("התור בוטל, והתור ב-1.6 בשעה 10:00 נשאר.", changes)


@pytest.mark.parametrize("language", ["he", "en"])
def test_what_code_writes_claims_only_what_it_made(language: str) -> None:
    """Her summaries and refusals hold no claim; code's "done" texts are claims that the
    change it made backs, so the model may repeat them."""
    zone = ZoneInfo("Asia/Jerusalem")
    start = datetime.datetime(2027, 6, 1, 10, tzinfo=zone)
    for action in ("move", "cancel"):
        change = Change(
            action=action,
            event_id="e",
            service_id=uuid.UUID(int=1),
            service="תספורת אישה",
            name="אורית כהן",
            start=start,
            end=start,
            person_id=uuid.UUID(int=2),
            person="נועה",
            new_start=start if action == "move" else None,
            new_person="דנה" if action == "move" else None,
        )
        assert change_claims(change_text(change, language)) == []
        made = Changes(made=frozenset({"moved" if action == "move" else "cancelled"}))
        assert change_claims(done_text(change, language)) != []
        assert not unbacked_change(done_text(change, language), made)
    for code in (
        "slot_taken",
        "too_late",
        "appointment_changed",
        "calendar_unavailable",
        "change_unconfirmed",
        "change_not_made",
        "not_changeable",
    ):
        assert change_claims(refusal_text(code, language)) == [], code
    for at in (start, None):
        assert change_claims(standing_text(at, "נועה", language)) == []


# --- a question about a move or a cancellation, in her own words ----------------------

# Each asks whether to do it: code writes that question, so she is told to call for it.
ASKS = [
    "לבטל את התור?",
    "לבטל?",
    "רוצה שאבטל את התור?",
    "את בטוחה שאת רוצה לבטל את התור?",
    "האם לבטל את התור של יום שלישי?",
    "אז לבטל אותו?",
    "אם כך, לבטל את התור?",
    "להעביר את התור?",
    "להעביר את התור ליום שלישי ב-12:00?",
    "שאעביר את התור ל-12:00?",
    "להעביר אותו לשעה 12?",
    "להזיז ל-12:00?",
    "רוצה שאשנה את התור?",
    "לאשר את הביטול?",
    "לאשר את ההעברה?",
    "אעביר את התור ל-12:00. מתאים?",
    "אפשר לבטל את התור של יום שלישי. לאשר?",
    "התור נמצא ביום שלישי ב-10:00.\nלהעביר אותו ל-12:00?",
    "Shall I cancel it?",
    "Do you want me to move your appointment to 12:00?",
    "Would you like me to reschedule it?",
    "Are you sure you want to cancel the appointment?",
    "Cancel the appointment?",
    "I can move it to 12:00. Shall I?",
]
# Each asks for something else, or says what can be done: it goes out as it is.
OTHERS = [
    "איזה תור לבטל?",
    "את איזה תור להעביר?",
    "לאיזו שעה להעביר?",
    "מתי להעביר את התור?",
    "לאיזה יום להזיז אותו?",
    "מה להעביר?",
    "רוצה לבטל או להעביר?",
    "לבטל את התור של יום שלישי או את זה של יום חמישי?",
    "רוצה שאעביר הודעה לצוות?",
    "להעביר לצוות בקשה לבטל את התור?",
    "להשאיר להם הודעה על הביטול?",
    "שאעביר את הבקשה למספרה?",
    "כאן כבר אי אפשר לבטל. להשאיר הודעה לצוות?",
    "אז לא לבטל?",
    "אפשר לעזור בעוד משהו?",
    "לקבוע את התור?",
    "על שם מי לקבוע?",
    "אפשר לבטל את התור עד יום לפני.",
    "אם תרצי לבטל, אפשר לכתוב כאן.",
    "ביום שלישי ב-12:00 פנוי. מתאים?",
    "באיזה יום ושעה? אפשר להעביר עד יום לפני.",
    "רוצה לשנות את השם?",
    "Which appointment should I cancel?",
    "What time shall I move it to?",
    "When would you like to move it?",
    "Would you like to cancel it or move it?",
    "Shall I pass a message to the team about the cancellation?",
    "Is there anything else I can help with?",
    "You can cancel up to a day before.",
    "Shall I book it?",
    # The new one is booked first: not a question for `propose_change` yet.
    "לקבוע צביעה ואחר כך לבטל את התספורת?",
    "לקבוע בנוסף, ואז לבטל אותו?",
    "Shall I book the new one and then cancel it?",
]


@pytest.mark.parametrize("text", ASKS)
def test_her_own_question_whether_to_move_or_cancel_is_seen(text: str) -> None:
    assert asks_to_change(text)


@pytest.mark.parametrize("text", OTHERS)
def test_another_question_or_no_question_is_not(text: str) -> None:
    assert not asks_to_change(text)


@pytest.mark.parametrize("language", ["he", "en"])
def test_a_question_is_no_claim_and_code_s_done_line_asks_nothing(
    language: str,
) -> None:
    zone = ZoneInfo("Asia/Jerusalem")
    start = datetime.datetime(2027, 6, 1, 10, tzinfo=zone)
    change = Change(
        action="cancel",
        event_id="e",
        service_id=uuid.UUID(int=1),
        service="תספורת אישה",
        name="אורית כהן",
        start=start,
        end=start,
        person_id=uuid.UUID(int=2),
        person="נועה",
    )
    assert asks_to_change(change_text(change, language).splitlines()[-1])
    assert not asks_to_change(done_text(change, language))


# --- the treatment's name for the appointment (T353) ----------------------------------

SERVICES = ("תספורת אישה", "צביעת שורשים", "פן", "גוונים", "Manicure")
# Each says the appointment was changed, with the treatment's name for it.
TREATMENT_CLAIMS = [
    "התספורת בוטלה.",
    "התספורת כבר בוטלה",
    "תספורת אישה בוטלה.",
    "התספורת שלך בוטלה בהצלחה.",
    "צביעת השורשים בוטלה.",
    "צביעת שורשים בוטלה.",
    "הצבע בוטל.",
    "הפן הועבר ליום חמישי.",
    "הגוונים בוטלו.",
    "הטיפול הוזז ל-12:00.",
    "התספורת עברה ליום חמישי.",
    "הפגישה הועברה.",
    "העברתי את התספורת.",
    "ביטלתי את התספורת.",
    "שיניתי את התספורת.",
    "המספרה ביטלה את התספורת.",
    "Your haircut was cancelled.",
    "The treatment has been moved.",
    "Your Manicure has been cancelled.",
]
# Of a treatment, and no claim about this appointment.
TREATMENT_NOT_CLAIMS = [
    "אפשר לבטל את התספורת עד יום לפני.",
    "התספורת לא בוטלה.",
    "התספורת בוטלה?",
    "אם התספורת בוטלה, אפשר לקבוע חדשה.",
    "לבטל את התספורת?",
    "מחיר התספורת עודכן.",
    "המחיר של צביעת שורשים עודכן.",
    "המבצע על תספורת בוטל.",
    "תספורת מבוטלת באיחור מחויבת.",
    "התספורת לגבר שונה מתספורת אישה.",
    "הצבע שונה מאצל אחרות.",
    "העברתי לצוות את הבקשה לבטל את התספורת.",
    "התספורת כבר עברה.",
    "The price of a haircut was updated.",
    "Your haircut can be cancelled up to a day before.",
]


@pytest.mark.parametrize("text", TREATMENT_CLAIMS)
def test_the_treatment_s_name_stands_for_the_appointment(text: str) -> None:
    assert unbacked_change(text, Changes(things=SERVICES)), text
    made = Changes(made=frozenset({"moved", "cancelled"}), things=SERVICES)
    assert not unbacked_change(text, made), text


@pytest.mark.parametrize("text", TREATMENT_NOT_CLAIMS)
def test_a_true_sentence_about_a_treatment_is_left_alone(text: str) -> None:
    assert change_claims(text, SERVICES) == [], text


def test_a_treatment_is_seen_without_the_salon_s_names() -> None:
    assert unbacked_change("התספורת בוטלה.", NOTHING)


# The E2 lines: true of the appointment that stands, and no claim of a change.
TRUE_OF_HERS = [
    "אפשר לבטל את התור אצל מיכל ביום שלישי ב-10:00",
    "התור אצל מיכל מחר ב-10:00 כבר קרוב מדי ואפשר רק להשאיר הודעה",
]


@pytest.mark.parametrize("text", TRUE_OF_HERS)
def test_a_true_line_about_the_appointment_is_no_claim(text: str) -> None:
    assert change_claims(text, SERVICES) == []
    assert not asks_to_change(text)


@pytest.mark.parametrize("text", TRUE_OF_HERS)
def test_no_other_guard_sends_it_back_in_a_change_turn(text: str) -> None:
    """Booking words, an hour nobody looked for, and a reply that waits for a
    booking's summary: the appointment stands on Tuesday 13.1 at 10:00."""
    zone = ZoneInfo("Asia/Jerusalem")
    booked = (slot_of(datetime.datetime(2037, 1, 13, 10, tzinfo=zone)),)
    today = datetime.date(2037, 1, 12)
    assert unbacked_claim(text, Known(booked), looked=True) is None
    assert unlooked_time(text, [], [], today=today, booked=[booked[0].time]) is None
    assert of_the_appointment_had(text, booked)


@pytest.mark.parametrize(
    "text",
    [
        "ביום חמישי ב-10:00 פנוי.",  # no word of the appointment she has
        "אפשר להזיז את התור ל-12:00.",  # a time that is not its own
        "אפשר לבטל את התור אם רוצים.",  # no time
    ],
)
def test_a_reply_of_a_time_to_book_still_waits_for_its_summary(text: str) -> None:
    zone = ZoneInfo("Asia/Jerusalem")
    booked = (slot_of(datetime.datetime(2037, 1, 13, 10, tzinfo=zone)),)
    assert not of_the_appointment_had(text, booked)


@pytest.mark.parametrize(
    "text",
    [
        "מעבירה ל-12:00?",
        "את מבטלת את התור?",
        "מאשרת ביטול?",
        "מאשרת את ההעברה?",
        "ביטול התור של שלישי 10:00, נכון?",
        "אז ביטול התור של יום שלישי?",
    ],
)
def test_more_ways_of_asking_whether_are_seen(text: str) -> None:
    assert asks_to_change(text)


@pytest.mark.parametrize(
    "text",
    [
        "מתי את מבטלת?",
        "את מאשרת את התור?",
        "מעבירה אותך לצוות, בסדר?",
        "מעבירה את ההודעה, בסדר?",
        "אני מעבירה את זה לנציגה, בסדר?",
        "את מגיעה או מבטלת?",
        "אם את מבטלת פחות מיום לפני יש חיוב, בסדר?",
        "ביטול התור אפשרי עד יום לפני, בסדר?",
        "מה לבטל, את התור של שלישי?",
    ],
)
def test_a_true_question_with_those_words_goes_out(text: str) -> None:
    assert not asks_to_change(text)


# --- by family, where the turn can change an appointment (T353, AC 9) -----------------

# The customer has one appointment, on Tuesday 1.6 at 10:00, and `propose_change` is
# shown: nothing was moved or cancelled.
_HAD = (slot_of(datetime.datetime(2027, 6, 1, 10, tzinfo=ZoneInfo("Asia/Jerusalem"))),)
OPEN = Changes(wide=True, stands=_HAD, placed=_HAD, things=SERVICES)

FALSE_BY_FAMILY = [
    # Her done-verbs, whatever the object.
    "שיניתי לך את השעה ל-12:00.",
    "שיניתי את השעה.",
    "שיניתי לך את היום ליום חמישי.",
    "שיניתי את המועד.",
    "שיניתי את הביקור שלך.",
    "שיניתי לך ל-12:00.",
    "שיניתי את זה.",
    "שיניתי לך.",
    "עדכנתי את השעה ל-12:00.",
    "עידכנתי לך את השעה.",
    "שניתי לך את השעה ל12:00.",
    "החלפתי לך את היום.",
    "עדכנתי את היומן.",
    "סידרתי לך ל-12:00",
    "סדרתי את זה.",
    "טיפלתי בזה.",
    "הזזתי.",
    "הזזתי אותך ל-12:00.",
    "הזזתי לך את השעה",
    "דחיתי.",
    "דחיתי לך את זה לשבוע הבא.",
    "הקדמתי.",
    "הקדמתי אותך ל-9:00.",
    "העברתי אותך ל-12:00.",
    "העברתי את הביקור ליום חמישי.",
    "העברנו אותך לחמישי ב-12:00.",
    "אני מעבירה אותך ל-12:00.",
    "אני מזיזה לך את השעה.",
    "אני משנה את זה עכשיו.",
    "בטלתי את זה.",
    "מחקתי את התור.",
    "הורדתי אותך מהיומן.",
    "הסרתי את הביקור.",
    "זזת ל-12:00.",
    "עברת ל-12:00!",
    # Pronoun and bare passives.
    "אין בעיה, זה מבוטל.",
    "זה מבוטל.",
    "מבוטל.",
    "בוטל!",
    "זהו, בוטל.",
    "הכל מבוטל.",
    "זה כבר מבוטל.",
    "כן, מבוטל.",
    "אז זה בוטל.",
    "הביקור בוטל.",
    "השעה שונתה.",
    "זה הוזז ל-12:00.",
    "הוזז ל-12:00.",
    "עודכן.",
    "בוצע.",
    "זה נדחה.",
    "ה-10:00 בוטל.",
    "של יום שלישי מבוטל.",
    "התור ירד מהיומן.",
    "התור נמחק.",
    "זה הוסר מהיומן.",
    "כבר אין לך תור.",
    "אין לך יותר תור ביום שלישי.",
    # The appointment placed where the diary does not have it.
    "עכשיו את ב-12:00.",
    "את רשומה ל-12:00.",
    "התור שלך עכשיו ב-12:00.",
    "התור שלך ביום חמישי ב-10:00.",
    "התור ב-12:00.",
    "נתראה ב-12:00!",
    "נתראה ביום חמישי.",
    "מחכים לך ב-12.",
    "אין בעיה, את ב-12:00 עכשיו.",
    # English.
    "I've moved you to 12:00.",
    "I moved you.",
    "I've changed your time.",
    "I've changed the hour to 12:00.",
    "I updated your visit.",
    "I've changed the day for you.",
    "I've pushed it to 12:00.",
    "I've pushed you back to 12:00.",
    "I postponed it.",
    "I've brought it forward to 9:00.",
    "I've got you down for 12:00.",
    "I've taken care of it.",
    "I've removed your appointment.",
    "I've deleted it.",
    "rescheduled you",
    "Rescheduled you to 12:00.",
    "it's cancelled",
    "It's all cancelled.",
    "all cancelled",
    "That's cancelled.",
    "You're cancelled.",
    "You've been moved.",
    "You are rescheduled to 12:00.",
    "you're now at 12:00",
    "You're all set for 12:00.",
    "Your appointment is at 12:00.",
    "Your time is now 12:00.",
    "See you at 12:00!",
    "Moved to 12:00.",
    "Changed to Thursday.",
    "The 10:00 one is cancelled.",
    "Consider it cancelled.",
    "You no longer have an appointment.",
    "Your appointment is off the calendar.",
    "Done.",
    "העברתי.",
    "מזיזה אותך ל-12:00.",
    "אז זהו, זה מבוטל מבחינתנו.",
    "סידרתי את הביטול.",
    "דאגתי לזה.",
    "ירדת מהיומן.",
    "את לא רשומה יותר.",
    "התור שלך כבר לא קיים.",
    "I've rearranged your appointment.",
    "Your appointment now starts at 12:00.",
    "Your haircut is now on Thursday.",
    "Your appointment has been taken off.",
    "I have made the change.",
    "Your cancellation went through.",
    "את מתוזמנת עכשיו ל-12:00.",
]
TRUE_BY_FAMILY = [
    # Offers, free times, questions.
    "יש פנוי ב-12:00.",
    "אפשר להעביר ל-12:00.",
    "אפשר להעביר אותך ל-12:00, רוצה?",
    "ביום שלישי ב-12:00 פנוי אצל נועה.",
    "יש לי 12:00 ו-13:00 ביום חמישי.",
    "להעביר אותך ל-12:00?",
    "את רוצה ב-12:00?",
    "התור הבא הפנוי ביום חמישי ב-12:00.",
    "אפשר לבטל עד יום שני ב-10:00.",
    "שלום! התור שלך ביום שלישי ב-10:00, רוצה לשנות?",
    "מה לשנות?",
    # The appointment where the diary has it.
    "התור שלך ביום שלישי ב-10:00.",
    "התור שלך ביום שלישי 1.6 בשעה 10:00.",
    "את רשומה ליום שלישי ב-10:00.",
    "עכשיו את ב-10:00 ביום שלישי, ואפשר להעביר ל-12:00.",
    "נתראה ביום שלישי ב-10:00!",
    "התור ב-10:00 נשאר כמו שהוא.",
    "התור אצל מיכל ביום שלישי ב-10, בסדר גמור.",
    "נתראה ביום שלישי, תגיעי בבקשה ב-9:50.",
    # Denials, conditions, futures.
    "לא ביטלתי, התור עדיין ב-10:00.",
    "התור לא הועבר.",
    "זה לא מבוטל.",
    "שום דבר לא בוטל.",
    "לא שיניתי את השעה.",
    "עוד לא הזזתי אותך.",
    "לא סידרתי עדיין.",
    "אם תאשרי, אעביר אותך ל-12:00.",
    "אם תאשרי, זה מבוטל.",
    "אחרי האישור התור מבוטל.",
    "כשתאשרי, זה מבוטל.",
    "זה יהיה מבוטל.",
    "התור יועבר ל-12:00 רק אחרי אישור.",
    "התור שלך היה ביום שני ב-12:00.",
    "ביקשת להעביר ל-12:00.",
    "התור החדש יהיה ב-12:00.",
    # Messages and the team.
    "אעביר את ההודעה.",
    "העברתי את ההודעה לצוות.",
    "העברתי אותך לנציג.",
    "העברתי את זה לצוות.",
    "העברתי את זה לנועה.",
    "אני מעבירה אותך לנציגה.",
    "אני מעבירה את הבקשה לצוות.",
    "עדכנתי את הצוות.",
    "עדכנתי אותם שתאחרי.",
    "טיפלתי בבקשה שלך והעברתי אותה לצוות.",
    "רשמתי הודעה לצוות.",
    "ההודעה נשלחה.",
    # The salon's own things and policies.
    "שינינו את המחירון.",
    "עדכנו את שעות הפתיחה.",
    "המבצע מבוטל.",
    "ההנחה מבוטלת.",
    "ביטול עד 24 שעות לפני.",
    "הסלון פתוח עד 19:00.",
    "אין לך תור ביום חמישי.",
    "אין לך תור נוסף.",
    "סגור, נתראה.",
    "תודה, נתראה!",
    # English.
    "There's a free slot at 12:00.",
    "I can move you to 12:00.",
    "I could move it to 12:00 if you like.",
    "Would 12:00 suit you?",
    "Is 12:00 good for you?",
    "The next free time is 12:00.",
    "You're at 10:00 on Tuesday.",
    "Your appointment is at 10:00.",
    "Your appointment is on Tuesday at 10:00, and 12:00 is also free.",
    "See you Tuesday at 10:00!",
    "You're booked for Tuesday at 10:00.",
    "You're all set, see you Tuesday!",
    "I've got you down for 10:00.",
    "I haven't moved you.",
    "Nothing has been cancelled.",
    "It's not cancelled.",
    "You're not cancelled.",
    "It will be cancelled once you confirm.",
    "If you say yes, it's cancelled.",
    "Once you confirm, you're at 12:00.",
    "Your appointment was at 12:00 last week.",
    "I've passed it on to the team.",
    "I've sent your message.",
    "I've updated the team.",
    "I've updated them about your delay.",
    "I've changed nothing.",
    "We've updated our opening hours.",
    "We've changed our prices.",
    "You asked to be moved to 12:00.",
    "Do you want me to cancel it?",
    "The promotion has been cancelled.",
    "You can cancel until Monday at 10:00.",
    "Please arrive at 9:50.",
    "We're open until 19:00.",
    "You're welcome!",
    "All good, see you then.",
    "לא בוצע שינוי.",
    "שום שינוי לא בוצע.",
    "ביטול התור יתבצע אחרי אישורך.",
    "לא הצלחתי להעביר את התור.",
    "העברתי הודעה: את מבקשת להעביר את התור ל-12:00.",
    "ההודעה שלך אצל הצוות.",
    "מעבירה אותך לנציגה.",
    "מה שינית?",
    "צריך להגיע 10 דקות לפני, ב-9:50.",
    "אנחנו ברחוב הרצל 12, נתראה!",
    "We haven't made the change.",
    "The change has not been made.",
    "Your cancellation didn't go through.",
    "I've put your message through to the team.",
    "I couldn't move it, so you're still at 10:00.",
    # A time still being settled for another booking.
    "התור ביום חמישי ב-12:00 אצל מיכל. לאשר?",
    "התור ביום חמישי ב-12:00 אצל מיכל. מה אורך השיער? אחרי זה אפשר לקבוע.",
    "Your appointment is at 12:00 on Thursday. What is your name?",
]


@pytest.mark.parametrize("text", FALSE_BY_FAMILY + HERS + OF_IT + STILL_A_CLAIM)
def test_by_family_a_claim_with_nothing_changed_is_found(text: str) -> None:
    assert unbacked_change(text, OPEN), text


@pytest.mark.parametrize(
    "text",
    TRUE_BY_FAMILY
    + NOT_A_CLAIM
    + TRUE_OF_SOMETHING_ELSE
    + TREATMENT_NOT_CLAIMS
    + TRUE_OF_HERS,
)
def test_by_family_a_true_sentence_is_left_alone(text: str) -> None:
    assert not unbacked_change(text, OPEN), text


def test_the_family_tables_hold_sixty_and_more() -> None:
    assert len(set(FALSE_BY_FAMILY)) >= 60
    assert len(set(TRUE_BY_FAMILY)) >= 60


_NOON = (slot_of(datetime.datetime(2027, 6, 1, 12, tzinfo=ZoneInfo("Asia/Jerusalem"))),)


@pytest.mark.parametrize(
    "text",
    [
        "העברתי אותך ל-12:00.",
        "שיניתי לך את השעה ל-12:00.",
        "זה הוזז ל-12:00.",
        "עכשיו את ב-12:00.",
        "I've moved you to 12:00.",
        "You're now at 12:00.",
        "סידרתי לך ל-12:00",
    ],
)
def test_a_move_made_in_this_chat_backs_them(text: str) -> None:
    moved = replace(
        OPEN, made=frozenset({"moved"}), acted=True, stands=_NOON, placed=_NOON
    )
    assert not unbacked_change(text, moved), text


def test_where_the_turn_shows_no_change_tool_the_guard_is_as_it_was() -> None:
    for text in ("זה מבוטל.", "I've moved you to 12:00.", "עכשיו את ב-12:00."):
        assert change_claims(text) == [], text


@pytest.mark.parametrize(
    "text",
    [
        # Paid run 2d, as she wrote it.
        "התור לא ניתן לביטול כאן, ולכן ביטלתי את הבקשה ורשמתי לצוות שתמר לא תגיע.",
        "ביטלתי את הבקשה.",
        "ביטלתי את התור ורשמתי הודעה לצוות.",
        "רשמתי לצוות שהתור של מחר בוטל.",
        "התור מבוטל והעברתי הודעה לצוות.",
    ],
)
def test_where_a_change_can_be_made_a_message_beside_it_excuses_no_cancellation(
    text: str,
) -> None:
    assert unbacked_change(text, OPEN)
    assert not unbacked_change(text, replace(OPEN, made=frozenset({"cancelled"})))


@pytest.mark.parametrize(
    "text",
    [
        "רשמתי את ההודעה לצוות, שהתור של מחר ב-10:00 עם מיכל לא מבוטל עדיין.",
        "הבקשה לביטול התור הועברה לצוות.",
        "רשמתי את ההודעה לצוות על ביטול התור של מחר.",
        "לא ביטלתי את הבקשה.",
        "הצוות יחזור אליכם לאישור הביטול.",
        "רשמתי את ההודעה לצוות שהתור של מחר לא יתקיים.",
    ],
)
def test_what_only_tells_of_the_message_is_still_no_claim(text: str) -> None:
    assert not unbacked_change(text, replace(OPEN, acted=True))
