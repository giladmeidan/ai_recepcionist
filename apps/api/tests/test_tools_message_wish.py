"""Whether a chat spoke of a message to the salon (T352, `message_wish`)."""

import pytest
from aibos_api.modules.tools.message_wish import message_wished


@pytest.mark.parametrize(
    ("said", "wished"),
    [
        # The first messages of the two approval cases, and other ways to ask to book.
        ("אפשר תספורת אישה ביום שלישי ב-10:00? שמי עדי כהן", False),
        ("אפשר לבקש תור לתספורת אישה ביום שלישי ב-10:00? שמי ליאור כהן", False),
        ("אפשר לרשום אותי לתור ביום שלישי בבקשה?", False),
        ("אפשר להעביר את התור שלי ליום רביעי?", False),
        ("Hi, can I book a haircut on Tuesday at 10:00?", False),
        # Asking to pass something on, or to be called.
        ("אז תעבירי להם בקשה ליום שלישי בבוקר", True),
        ("אפשר להשאיר הודעה?", True),
        ("שיחזרו אליי בבקשה", True),
        ("Could you ask them to call me back?", True),
        ("Please pass it on", True),
        ("תבקשי מהם שלישי בבוקר", True),
        ("תרשמי בקשה לשלישי", True),
        ("דברי איתם ותחזרו אליי", True),
        ("שיתקשרו אליי", True),
        ("תכתבי להם שאני רוצה שלישי", True),
        ("תגידי למיכל שאני רוצה תור", True),
        ("Send them my request", True),
        # The same words about something else.
        ("תגידי, אפשר תספורת ביום שלישי?", False),
        ("תגידי לי מתי יש תור", False),
        ("אני רוצה להשאיר את השיער ארוך", False),
        ("They call me Dana, can I book Tuesday?", False),
    ],
)
def test_what_the_customer_wrote(said: str, wished: bool) -> None:
    assert message_wished([said], []) is wished
    assert message_wished([said, "כן"], ["מה השם?"]) is wished  # also earlier


@pytest.mark.parametrize(
    ("reply", "wished"),
    [
        ("המספרה מאשרת תורים בעצמה. להשאיר להם הודעה?", True),
        ("המספרה מאשרת תורים בעצמה. לרשום?", True),
        ("Shall I take a message for the salon?", True),
        ("להעביר לצוות את הבקשה?", True),
        ("Shall I pass your request to the team?", True),
        ("להשאיר פרטים לצוות?", True),
        ("אלה כל הפרטים על התספורת. עוד משהו?", False),
        ("שלום, איך אפשר לעזור?", False),
        ("רוצה שאבקש מהצוות לחזור אלייך?", True),
        ("Дана (דנה) занята. Оставить сообщение?", True),
        ("Оставить сообщение?", True),  # a script the list does not know
    ],
)
def test_what_she_offered_before(reply: str, wished: bool) -> None:
    assert message_wished(["כן"], [reply]) is wished
