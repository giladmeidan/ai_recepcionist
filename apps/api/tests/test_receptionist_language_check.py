"""Is a finished reply in the language code chose (T386, criterion 3)? Read from its
letters: names, brands, addresses and prices of another alphabet pass, a sentence of
another language does not. No model, no database."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.receptionist.language import reply_language, spoken_language
from aibos_api.modules.receptionist.language_check import Tongue, tongue_of
from aibos_api.modules.receptionist.loop import ReplyStreamer
from aibos_api.modules.receptionist.models import ActionRecord
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.receptionist.whatsapp_texts import (
    NON_TEXT_MARKER,
    WINDOW_CLOSED_MARKER,
    language_of,
)
from aibos_api.modules.snapshots.document import SnapshotDocument

from tests.support.booking_world import document, employee
from tests.support.demo_document import demo_document
from tests.support.stored_replies import stored_replies

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[3]
ENGLISH_ASKS = "I only speak English. Are you open on Sunday? My name is Kate Brown"
HEBREW_ASKS = "היי, יש לכם תור לבלונד? שמי Noa Levi, 050-1234567"


def salon(*languages: str) -> SnapshotDocument:
    made = document(
        employees=[
            employee(1, "Michal", "Balayage, גוונים", "עובדת עם Wella"),
            employee(2, "נועה לוי", "החלקות"),
        ],
        faqs=[
            {
                "id": str(uuid.UUID(int=801)),
                "source": "owner",
                "question": "עם אילו מותגים עובדים?",
                "answer": "אנחנו עובדים עם Olaplex ועם Kevin Murphy.",
            },
            {
                "id": str(uuid.UUID(int=802)),
                "source": "owner",
                "question": "Do you have parking?",
                "answer": "There is free parking behind the building.",
            },
        ],
        greeting="שלום, כאן מספרת דנה",
    ).model_dump(mode="json")
    made["business"]["name"] = "Dana Beauty Room"
    made["services"][2]["name"] = "Gel Polish לק"
    made["location"] = {
        "source": "owner",
        "city": "תל אביב",
        "street": "דיזנגוף 99",
        "phone": "03-1234567",
        "email": "hello@dana.example",
        "website": "https://dana.example",
        "arrival_notes": "כניסה מהחניון, ליד Cafe Greg",
    }
    made["preferences"]["languages"] = list(languages)
    return SnapshotDocument.model_validate(made)


def hebrew(said: str = ENGLISH_ASKS) -> Tongue:
    return tongue_of(salon("he"), [said], ["Chris"])


def english() -> Tongue:
    return tongue_of(salon("he", "en"), [ENGLISH_ASKS], ["רותם"])


# Right Hebrew replies: names, brands, addresses, prices, units.
RIGHT = [
    "שלום! אנחנו פתוחים ביום ראשון מ-09:00 עד 17:00.",
    "אנחנו עובדים עם Olaplex ועם Kevin Murphy.",
    "Michal עובדת אצלנו ביום שלישי.",
    "תודה, Kate!",
    "תודה Kate Brown, מה מספר הטלפון?",
    "Dana Beauty Room נמצא בדיזנגוף 99, תל אביב.",
    "ברוכים הבאים ל-Dana Beauty Room!",
    "Gel Polish לק עולה 120 ₪.",
    "מחיר Gel Polish הוא 120 ILS.",
    "Olaplex",
    "Gel Polish",
    "Olaplex, Wella, Kevin Murphy",
    "אפשר לכתוב לנו ל-hello@dana.example.",
    "כל הפרטים באתר: https://dana.example/services?x=open",
    "הכניסה ליד Cafe Greg, מהחניון.",
    "אפשר לכתוב לנו ב-WhatsApp או ב-SMS.",
    "נווטו אלינו עם Waze.",
    "ב-Waze.",
    "Balayage עושה Michal.",
    "צוות: Michal, נועה לוי.",
    "אין לי מידע על Sunday Riley.",
    "ההחלקה עם Wella עולה 300 ₪, החל מ-250 ₪.",
    "אורך השיער הוא 30 cm לפחות.",
    "אפשר לשלם ב-Bit, ב-PayBox או ב-Visa.",
    "יש לנו UV ו-LED.",
    "התור על שם Chris.",
    "Chris",
    "Kate Brown",
    "👍",
    "09:00 - 17:00",
    "050-1234567",
    "ביום שלישי, 1.6, בשעה 10:00. מתאים?",
    "הדואר שלנו: hello@dana.example",
    "עקבו אחרינו ב-Instagram: @dana.room",
    "הטיפול נקרא Balayage, והוא נמשך שעתיים.",
    "לא מצאתי speak במידע שלי.",
    "המכשיר הוא OK.",
    "מותגים: Olaplex; Wella; Kevin Murphy.",
    "אני לא יודעת אם יש לנו Dyson.",
    "מצטערת, כאן אני עונה בעברית. אפשר לשאול אותי על תורים ומחירים.",
    "www.dana.example",
    "תודה Kate Brown",
    # Names nobody wrote before: by their capitals, in a Hebrew sentence.
    "אנחנו עובדים עם Redken ועם Aveda Professionals.",
    "לא, אין לנו Head and Shoulders, רק מוצרי Kerastase.",
    "הסניף שלנו נמצא בקניון Azrieli, ליד Super-Pharm.",
    "Dr. Fischer מתאים לשיער יבש, ואפשר לקנות אותו אצלנו.",
]
# Another language, whole, in part, or only in one sentence or line.
WRONG = [
    "Yes, we are open on Sunday.",
    "We are open on Sunday from 09:00 to 17:00.",
    "Sunday",
    "Yes",
    "No",
    "Sure!",
    "Hi Kate!",
    "Hello",
    "Open on Sunday",
    "Are you open on Sunday?",
    "I only speak English.",
    "Dana Beauty Room is open on Sunday.",
    "Michal works on Tuesday.",
    "Gel Polish costs 120 ILS.",
    "There is free parking behind the building.",
    "free parking",
    "Tuesday 1.6, 10:00",
    "אנחנו פתוחים ביום ראשון. We are open on Sunday.",
    "We are open on Sunday. אנחנו פתוחים ביום ראשון.",
    "אנחנו פתוחים ביום ראשון.\nWe are open on Sunday!",
    "שלום Kate! How can I help you today?",
    "שלום! Sure.",
    "Hi! אפשר לעזור?",
    "הסלון open on Sunday",
    "אנחנו פתוחים ביום ראשון, yes we are open",
    "כן - we can book you for Tuesday at 10:00",
    "Your appointment: תספורת אישה, Tuesday at 10:00.",
    "Would you like תספורת אישה?",
    "Shall I book it?",
    "My name is Kate Brown",
    "Thank you, Kate Brown.",
    "Please write your phone number.",
    "What is your name?",
    "Да, мы открыты в воскресенье.",
    "Да",
    "نعم، نحن نعمل يوم الأحد.",
    "Oui, nous sommes ouverts dimanche.",
    "Price: ₪120",
    "See https://dana.example for more",
    "Kate, we have Olaplex.",
    "I can take a message for the team.",
    "אפשר ביום שלישי? Or Wednesday?",
    "המחיר 120 ₪ and it includes parking",
    "Dr. Brown is free on Sunday.",
]
RIGHT_ENGLISH = [
    "Yes, we are open on Sunday from 09:00.",
    "We are at דיזנגוף 99, תל אביב.",
    "תספורת אישה costs 120 ILS.",
    "תספורת אישה",
    "Your haircut is with נועה לוי.",
    "נועה לוי",
    "Thank you, רותם.",
    "I am המזכירה הדיגיטלית of the salon.",
    "צבע takes two hours.",
    "You enter from the back parking (כניסה מהחניון), next to the cafe.",
    "החלקות are done by נועה.",
]
WRONG_ENGLISH = [
    "אנחנו פתוחים ביום ראשון.",
    "כן",
    "Yes. אנחנו פתוחים ביום ראשון.",
    "Our answer: אנחנו עובדים עם שני מותגים",
    "לקבוע את התור?",
    "יום שלישי 1.6, 10:00",
    "תודה!",
    "תספורת אישה עולה 120 ₪.",
    "Thank you Kate! איך אפשר לעזור?",
    "The price is ₪120, וזה כולל גם חניה.",
    "The price is ₪120, וזה כולל מותגים.",
]


def test_the_tables_hold_what_the_criterion_asks() -> None:
    assert len(set(RIGHT)) >= 40 and len(set(WRONG)) >= 40
    assert hebrew().name == "Hebrew" and hebrew().code == "he"
    assert english().name == "English" and english().code == "en"


@pytest.mark.parametrize("text", RIGHT)
def test_a_hebrew_reply_with_names_is_not_stopped(text: str) -> None:
    assert not hebrew().is_wrong(text)


@pytest.mark.parametrize("text", WRONG)
def test_another_language_is_seen_in_a_hebrew_reply(text: str) -> None:
    assert hebrew().is_wrong(text)
    assert hebrew().not_yet(text)


@pytest.mark.parametrize("text", RIGHT_ENGLISH)
def test_an_english_reply_keeps_the_hebrew_names(text: str) -> None:
    assert not english().is_wrong(text)


@pytest.mark.parametrize("text", WRONG_ENGLISH)
def test_hebrew_is_seen_in_an_english_reply(text: str) -> None:
    assert english().is_wrong(text)


def test_a_choice_counts_as_much_as_the_text() -> None:
    assert hebrew().is_wrong("לקבוע?", ["כן", "No"])
    assert not hebrew().is_wrong("איזה מותג?", ["Olaplex", "Wella"])
    assert not english().is_wrong("Which service?", ["תספורת אישה", "צבע"])


# M3: brands one under the other, as choices, in a list, and a network's name.
BRANDS = [
    ("אנחנו עובדים עם:\n- Wella\n- Redken", ()),
    ("אנחנו עובדים עם:\nWella\nSchwarzkopf Professional", ()),
    ("עם איזה מותג?", ("Wella", "Redken")),
    ("עם איזה מותג?", ("Schwarzkopf Professional", "לא חשוב לי")),
    ("רשת: DanaSalon\nסיסמה: welcome2dana", ()),
    ("רשת: DanaSalon / סיסמה: welcome2dana", ()),
    ("אינסטגרם: dana_hair_salon", ()),
    ("אנחנו עושים balayage, ombre, highlights", ()),
    ("אנחנו עושים balayage, ombre, highlights, babylights.", ()),
    ("אלה הסוגים:\nbalayage\nombre", ()),
]


@pytest.mark.parametrize(("text", "choices"), BRANDS)
def test_names_alone_on_a_line_or_a_choice_pass_in_a_hebrew_reply(
    text: str, choices: tuple[str, ...]
) -> None:
    asked = "do you do balayage, ombre, highlights and babylights?"
    for said in ("מה יש לכם?", asked) if "balayage" not in text else (asked,):
        tongue = tongue_of(salon("he"), [said])
        assert not tongue.is_wrong(text, choices)


@pytest.mark.parametrize(
    ("text", "choices"),
    [
        ("שלום!\nAbsolutely", ()),
        ("שלום!\nPerfect.", ()),
        ("שלום!\nWonderful!", ()),
        ("אנחנו פתוחים ביום ראשון. Parking is free.", ()),
        ("מתי נוח?", ("Morning", "Evening")),
        ("מתאים?", ("Sounds good", "Cancel")),
        ("אנחנו פתוחים.\nwalk right in", ()),
        ("Wella\nRedken", ()),  # nothing of the reply is Hebrew
    ],
)
def test_an_english_line_or_choice_is_still_seen(
    text: str, choices: tuple[str, ...]
) -> None:
    assert tongue_of(salon("he"), ["מה יש לכם?"]).is_wrong(text, choices)


def test_a_line_of_names_is_streamed_once_the_reply_is_hebrew() -> None:
    tongue = tongue_of(salon("he"), ["מה יש לכם?"])
    assert tongue.not_yet("אנחנו עובדים עם:\n- Redk")
    assert not tongue.not_yet("אנחנו עובדים עם:\n- Redken\n")
    assert tongue.not_yet("Redken\n")


# M4: a word of no language leaves the chat in the one it was in.
BARE = ["ok", "OK!", "yes", "No", "Dana Levi", "Noa", "dana@example.com", "ok 👍"]


@pytest.mark.parametrize("newest", [*BARE, "050-1234567", "Maya Stern 050-1234567"])
def test_a_bare_word_or_name_does_not_change_the_language(newest: str) -> None:
    both = ["he", "en"]
    assert spoken_language(["היי, אפשר תור?", newest], both) == "Hebrew"
    assert spoken_language(["Hi, are you open?", newest], both) == "English"
    first = reply_language([newest], both)
    assert spoken_language([newest], both) == first  # nothing before it: as it was
    assert language_of(["היי, אפשר תור?", newest], both) == "he"
    assert language_of(["היי, אפשר תור?", newest]) == "he"


@pytest.mark.parametrize(
    "newest",
    ["Are you open on Sunday?", "I want a haircut", "how much is balayage", "Thanks!"],
)
def test_a_real_sentence_still_changes_it(newest: str) -> None:
    assert spoken_language(["היי, אפשר תור?", newest], ["he", "en"]) == "English"


def test_where_the_prompt_said_the_other_language_both_are_taken() -> None:
    """Our own diary's request is as it was: its language line says English for "ok"."""
    said = ["היי, אפשר תור?", "ok"]
    tongue = tongue_of(salon("he", "en"), said, told="English")
    assert (tongue.name, tongue.code) == ("Hebrew", "he")
    for fine in ("איזו שעה מתאימה?", "Which time suits you?"):
        assert not tongue.is_wrong(fine) and not tongue.not_yet(fine)
    assert tongue.is_wrong("איזו שעה? Which time suits you?")
    assert tongue.right_part("תודה! Thank you, see you.") == "תודה!"
    assert tongue_of(salon("he", "en"), said, told="Hebrew").is_wrong("Which time?")


def test_the_name_in_a_hebrew_message_or_in_a_short_one_is_a_name() -> None:
    assert not hebrew(HEBREW_ASKS).is_wrong("Noa Levi")
    assert not tongue_of(salon("he"), ["hi", "maya stern 050-1234567"]).is_wrong(
        "maya stern"
    )
    # Words of a question are no names.
    assert hebrew("do you have parking").is_wrong("parking")


@pytest.mark.parametrize(
    "text",
    [
        "Yes, we are open on Sunday.",
        "אנחנו פתוחים ביום ראשון. We are open on Sunday.",
        "Dana Beauty Room is open on Sunday.",
        "Kate, we have Olaplex.",
        "Or",
    ],
)
def test_no_piece_of_a_wrong_sentence_may_be_shown_while_it_is_written(
    text: str,
) -> None:
    tongue, first = hebrew(), text.rfind(". ") + 2 if ". " in text else 0
    for end in range(first + 1, len(text) + 1):
        if text[first:end].strip():
            assert tongue.not_yet(text[:end]), text[:end]


def test_a_right_reply_is_shown_as_it_grows_once_its_words_are_hebrew() -> None:
    text = "שלום! Michal עובדת עם Olaplex."
    assert not hebrew().not_yet("שלום! ")
    assert hebrew().not_yet("שלום! Mich")  # may become anything
    assert not hebrew().not_yet("שלום! Michal עובדת")
    assert not hebrew().not_yet(text)


def test_the_right_part_keeps_the_sentences_of_the_right_language() -> None:
    said = "תודה Kate! We will see you. Michal פנויה."
    assert hebrew().right_part(said) == "תודה Kate! Michal פנויה."


def test_another_language_of_the_salon_is_read_by_its_own_letters() -> None:
    russian = tongue_of(salon("he", "ru"), ["Вы открыты в воскресенье?"])
    assert russian.name == "Russian" and russian.code == "he"  # no Russian lines
    assert not russian.is_wrong("Да, мы открыты. Olaplex и תספורת אישה.")
    assert russian.is_wrong("Yes, we are open.")
    assert russian.is_wrong("כן, אנחנו פתוחים.")


class Heard:
    def __init__(self) -> None:
        self.partials: list[str] = []

    async def partial(self, text: str) -> None:
        self.partials.append(text)

    async def action(self, action: ActionRecord) -> None:
        raise AssertionError("no action here")


@pytest.mark.parametrize("size", [1, 3, 7, 200])
@pytest.mark.parametrize("text", [w for w in WRONG if len(w) > 12])
async def test_nothing_in_the_wrong_language_is_streamed(text: str, size: int) -> None:
    """Criterion 2. What went out before a later sentence turned out wrong was itself
    in the right language."""
    heard = Heard()
    streamer = ReplyStreamer(heard, set(), tongue=hebrew())
    raw = json.dumps(
        {"outcome": "answered", "text": text, "choices": [], "facts": []},
        ensure_ascii=False,
    )
    for at in range(0, len(raw), size):
        await streamer.on_text(raw[at : at + size])
    assert not any(hebrew().is_wrong(p) for p in heard.partials)
    assert shown_text(text) not in heard.partials


async def test_a_right_reply_is_streamed_to_its_end() -> None:
    heard = Heard()
    streamer = ReplyStreamer(heard, set(), tongue=hebrew())
    text = "אפשר לשלם ב-Bit, והצבע הוא של Olaplex"
    raw = json.dumps({"outcome": "answered", "text": text, "choices": []})
    for at in range(0, len(raw), 3):
        await streamer.on_text(raw[at : at + 3])
    assert heard.partials[-1] == text and len(heard.partials) > 2


def test_a_line_of_ours_in_the_log_is_no_english_of_the_customer() -> None:
    said = ["היי, אפשר תור?", NON_TEXT_MARKER, "050-1234567"]
    assert reply_language(said, ["he", "en"]) == "Hebrew"
    assert reply_language([WINDOW_CLOSED_MARKER], ["he", "en"]) == "Hebrew"
    assert reply_language([f"{NON_TEXT_MARKER} hi"], ["he", "en"]) == "English"


def _sentences(kind: str) -> list[dict[str, Any]]:
    """The set the evals judge their own check by."""
    path = ROOT / "packages/eval-datasets/language-sentences.json"
    found: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))[kind]
    return found


@pytest.mark.parametrize("kind", ["right", "wrong"])
def test_the_evals_sentences_are_read_the_same(kind: str) -> None:
    misread = [
        one
        for one in _sentences(kind)
        if tongue_of(
            demo_document()[0].model_copy(update={"preferences": None})
            if one["language"] == "he"
            else salon("he", "en"),
            ["Hi, are you open on Sunday?"],
            one["names"],
        ).is_wrong(one["text"], one["choices"])
        != (kind == "wrong")
    ]
    assert misread == []


def test_no_stored_reply_of_the_paid_runs_is_stopped() -> None:
    """Criterion 3: none of the real replies and recorded chats of the repository. Read
    with the demo salon's data and no word of the customer: stricter than a turn."""
    demo, _ = demo_document()
    spoken = {"he": tongue_of(demo, ["שלום"]), "en": tongue_of(demo, ["hello, hi"])}
    assert (spoken["he"].name, spoken["en"].name) == ("Hebrew", "English")
    replies = stored_replies()
    assert len(replies) >= 2700
    stopped = [r for r in replies if spoken[r.language].is_wrong(r.text, r.choices)]
    assert stopped == []
