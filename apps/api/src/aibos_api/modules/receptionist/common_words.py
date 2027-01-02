"""Words of a language that are never a name (T386): function words, weekdays, months,
greetings, and what a salon and its customers say to each other most. `language_check`
takes none of them for a brand; `language` takes a message without one ("Dana Levi")
for no sentence of any language."""

from aibos_api.modules.tools.confirmation import normalised


def listed(*lines: str) -> frozenset[str]:
    """The words of `lines`, in the form words are compared in."""
    return frozenset(normalised(word) for line in lines for word in line.split())


COMMON_WORDS = listed(
    # English
    "a an the and or but if so as at by for from in into of on to up with without ",
    "is are am was were be been being do does did done have has had will would ",
    "can could may might must shall should not no yes i me my mine we us our ours you ",
    "your yours he him his she her hers it its they them their this that these ",
    "those there here what which who when where why how any some all each every ",
    "more most other another only also just then than too very about after before ",
    "until till between during within per im ill ive were youre dont cant thats ",
    "hi hello hey dear thanks thank please sorry welcome sure great okay ",
    "today tomorrow tonight morning noon afternoon evening night week month day ",
    "days hour hours minute minutes time times sunday monday tuesday wednesday ",
    "thursday friday saturday january february march april june july august ",
    "september october november december sun mon tue wed thu fri sat ",
    "open opens opened opening close closes closed closing available free book ",
    "booked booking appointment appointments price prices cost costs speak ",
    "call name phone number message team salon help like want need know let ",
    # said alone, on a line of their own
    "good great perfect wonderful excellent absolutely certainly definitely lovely ",
    "nice cool awesome alright right fine noted done confirmed confirm cancel ",
    "cancelled bye goodbye cheers regards congratulations sounds maybe next back ",
    "later soon earlier anything something none weekend weekday ",
    # Hebrew
    "אני אנחנו אתה את אתם אתן הוא היא הם הן זה זו זאת אלה של שלי שלך שלנו שלכם לי ",
    "לך לנו לכם אותי אותך אותו אותה על עם אל מן עד אם או גם רק כי אבל אז כל יותר ",
    "לא כן אין יש היה הייתה יהיה תהיה להיות מה מי איך מתי איפה למה כמה איזה איזו ",
    "שלום היי תודה בבקשה סליחה מצטערת מצטערים בשמחה בסדר מעולה מצוין ברוכים ",
    "היום מחר הערב בוקר צהריים ערב לילה שבוע חודש יום ימים שעה שעות דקה דקות בשעה ",
    "ראשון שני שלישי רביעי חמישי שישי שבת ",
    "פתוח פתוחה פתוחים סגור סגורה סגורים פנוי פנויה פנויים תור תורים לקבוע לבטל ",
    "מחיר עולה עולים שם שמך טלפון מספר הודעה צוות סלון אפשר רוצה רוצים תרצו לעזור",
)
