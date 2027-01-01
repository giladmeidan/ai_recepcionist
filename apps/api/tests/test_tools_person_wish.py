"""Did the customer ask for a person, complain, or write of something urgent (T353)?
Code holds a hand-over once only where they did none of these, so every doubt is a yes.
No database, no model."""

import pytest
from aibos_api.modules.tools import person_wished


@pytest.mark.parametrize(
    "text",
    [
        "תני לי לדבר עם דנה",
        "אפשר נציג?",
        "אני רוצה בן אדם",
        "תעבירי אותי למישהי מהצוות",
        "שמישהו יתקשר אליי",
        "דנה יכולה להתקשר?",
        "תחזרו אליי בבקשה",
        "יש מספר טלפון?",
        "איפה המנהלת",
        "אני ממש כועסת",
        "זו חוצפה",
        "שירות גרוע",
        "אני רוצה החזר כספי",
        "זה לא מקובל עליי",
        "יש לי תלונה",
        "מה זה!!",
        "יש לי כוויה מהצבע",
        "הקרקפת שלי שורפת",
        "יש לי תגובה אלרגית",
        "זה דחוף",
        "חייבתם אותי על ביטול",
        "אני כבר שעה מנסה לבטל ולא עובד",
        "אתם לא עונים",
        "יורד לי דם",
        "can I speak to a human",
        "please call me",
        "this is unacceptable",
        "I have a rash after the colour",
        "Позвоните мне",
        "😡",
    ],
)
def test_a_wish_for_a_person_or_any_doubt(text: str) -> None:
    assert person_wished(["אפשר לבטל את התור?", text])


@pytest.mark.parametrize(
    "text",
    [
        "אפשר לבטל את התור שלי מחר? שמי תמר לוי",
        "אז תעבירי להם הודעה בבקשה שלא אגיע",
        "היי, אפשר להעביר את התור שלי ביום שלישי לדנה, באותה שעה?",
        "אני צריכה לבטל את התור",
        "כן תבטלי",
        "אני חולה, תבטלו בבקשה",  # a message for the team, no pause of the chat
        "אני לא אגיע, תודה",
        "אז תשאירי הודעה",
        "Can I cancel my appointment tomorrow?",
        "אדם כהן, לבטל בבקשה",
    ],
)
def test_asking_to_change_or_to_leave_a_message_is_none(text: str) -> None:
    assert not person_wished([text])
