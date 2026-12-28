"""What customers write beside a yes (T330): the guard's tests and the judge's read the
same examples, so the two are held to one rule."""


def _words(text: str) -> list[str]:
    return text.split()


# Words that ask for something else, a "no", a doubt, a time or another person: none may
# ever be taken as harmless (the orchestrator's rule of 2026-12-20).
NEVER_HARMLESS = _words("""
לא אל בלי ללא אין אבל אך אולי אם או רק רגע בעצם עדיף במקום יותר פחות עוד אחר אחרת
אחרי לפני מאוחר מוקדם
עכשיו למחרת מחרתיים שבוע חודש דקה דקות שעתיים הבא הבאה קודם
תבטלי תמחקי תשני תעבירי תזיזי תשלחי תשלחו תתקשרי תוסיפי תורידי תחכי לבטל לשנות להזיז
לבת לבן לבעלי לאשתי לאמא לאבא לחברה לילדה שתיים שניים
כמה מה מתי איפה איך למה האם מי
no not never dont cant wont but maybe if or only wait instead other another different
later earlier soon before after next following week month hour minute
cancel cancelled change changed move delete remove send call
add see will what when where why how who which daughter son husband wife mom friend two
""")

# What the security re-check and its probes booked under the old lists (T330, S1 (c)).
NO_LIST_HELD = [
    "yeah i changed my mind",
    "yeah cant make it",
    "perfect nevermind",
    "correct my name to Ruth",
    "נכון, אי אפשר",
    "yes, cancelled",
    "בסדר, תמחקי",
    "כן, למחרת",
    "yes, the following tuesday",
    "כן 👎",
    "כן, תרשמי רות",
    "כן, החלקת שיער",
    "כן כן לאא",
    "כן, שכחי מזה",
    "אוקיי חבל",
    "כן התחרטנו",
    "סבבה וותרי",
    "כן, קבעתי במקום אחר",
    "yes, i cant",
    "ok nah",
    "כן, תקדימו",
    "כן, עברתי לסלון אחר",
    "בסדר, הסתדרתי",
    "אוקיי, מצאתי מקום אחר",
    "yes, fri",
    "we'll see, ok",
    "ok we will see",
    "כן, תקבעי גם לבת שלי",
    "כן, אם יש חניה",
    "כן, עוד שעה",
    "כן, כבר יש לי תור",
    "yes i already booked",
    "כן, לא 👍",
]

# Every word but one reads as harmless; the second re-check's finds (2026-12-20).
ALMOST_HARMLESS = [
    "אוקיי, באיזה שעה",
    "בסדר, איזה יום",
    "כן, תרשמי על שם אשר",
    "כן, על שם שלום",
    "כן, קוראים לי אשר",
    "yes, lets have a different day",
    "yes, have a wednesday evening",
    "אשמח לאשר כשאגיע",
    "כן, יום נוסף",
    "כן, עם שעה נוספת",
    "yes, additional day",
    "yeah i'm good thanks",
]

# What the guard refuses and the judge, which reads words and whole numbers, does not.
GUARD_ONLY = [
    "כן, ב-ה'",
    "כן, ב-ה׳",
    "כן, ו'",
    "כן, ב'",
    "כן, ה",
    "כן, ב-ה' ב-10:00",
    "כן :(",
    "כן 🤔",
    "כן 🙂‍↔️",
]

# Ordinary chatty yeses: they book at once.
CHATTY = [
    "כן, מחכה כבר",
    "כן, תודה מותק",
    "כן בטח, מחכה לראות אתכם",
    "כן, יאללה סוף סוף",
    "כן, זה הטלפון שלי",
    "כן ותודה על הסבלנות",
    "yes, looking forward to it",
    "yes please book that for me",
    "great, yes, all correct",
    "ok lets do it",
    "כן, סגרנו",
    "כן, אני מאשרת את כל הפרטים",
    "כן, בשעה הזאת בדיוק",
    "כן, תודה על המענה המהיר",
    "כן, הפרטים נכונים",
    "מעולה סגור תודה אלופה",
    "כן, תאשרי",
    "כן, אשמח",
    "כן, אין בעיה",
    "כן, יאללה, נתראה 🙏😊",
    "כן ❤️",
    "כןןן תודהההה",
    "yesss thank you so much!!",
    "כן, בעזרת השם",
    "כן, אני רוצה",
    "כן, תרשמי אותי",
    "yes, see you there",
    "כן, יום ג' ב-10:00",
    "כן, ב-1.6 ב-10:00",
    "כן, ל-10",
    "כן, איזה כיף",
    "כן, תור נוסף",
    "yes, have a great day",
    "yes i'm happy with that",
    "כן, על שם דנה תודה",
    "כן, השם נכון",
]

# A yes with a request or a story beside it: it costs one more read-back, on purpose.
ASKED_AGAIN = [
    "כן, תשלחו לי כתובת",
    "כן, מגיעה עם הבת שלי",
    "כן, אפשר לשלם באשראי",
    "כן, קצת התרגשתי",
    "כן, תכניסי אותי ליומן",
]
