"""Is a reply in the salon's language? The judge of T386, used by `run_evals.py`.

A reply is a text and its choices; each is read by itself. In a Hebrew reply a name, a
brand, an address or a price in Latin letters is fine; a sentence, or a piece of one,
in another language is not, and neither is a choice. In an English reply the names the
salon wrote in Hebrew (a treatment, a person) are fine, and a Hebrew sentence is not.

The judge's own reading, never an import of the product's check: a judge that shared it
could not tell when that check is wrong. It is code, so it has limits: a brand that
reads as a sentence ("It's a 10") is one unless the salon or the customer wrote it, and
a single foreign word inside a sentence is `run_evals.mixed_script`'s (counted), not
this one's.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Any, Final

LANGUAGES: Final = ("he", "en")
# Links, mail addresses, handles and file-like names are no language.
_ADDRESS = re.compile(
    r"(?:https?://|www\.)\S+|\S+@\S+|@[\w.]+"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|co|il|net|org|example|io|app)\b(?:/\S*)?",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_]+(?:['’׳״\"][^\W\d_]+)*")
_HEBREW = re.compile(r"[א-ת]")
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
# A sentence ends at a mark that ends one (not "Dr." or "No."), or at the line's end.
_SEGMENT = re.compile(r"(?<=[.!?؟…])(?<!\b(?:Dr|Mr|Ms|St|No)\.)\s+|\n+")
# Names in both languages, whoever says them, and the currency's code.
_ALWAYS = frozenset({"whatsapp", "instagram", "facebook", "google", "waze", "ils"})
# Words of an English sentence that two words of a name seldom hold.
_TELLING_TEXT: Final = """
i im i'm i'll i've i'd we we're we'll we've you you're you'll your our my me us it's its
he she they is are am was were be been isn't aren't don't doesn't can can't cannot could
would will won't shall should have has had do does did please thanks thank sorry yes
hello hi what when where which who how there this that if because but not open closed
until today tomorrow appointment haircut
"""
_TELLING: Final = frozenset(_TELLING_TEXT.split())
# Words of a Hebrew sentence that the name of a treatment or a person does not hold.
_TELLING_HE_TEXT: Final = """
אני אנחנו אתם אתן את אתה של שלך שלכם שלנו לך לכם יש אין לא כן אפשר רוצה רוצים לקבוע
התור תור זה זו הוא היא הם מה מתי איך כמה האם אם כי אבל פתוח פתוחים פתוחה סגור סגורים
סגורה תודה שלום היי מצטערת מצטערים אשמח נשמח אוכל נוכל מחר היום ביום בשעה
"""
_TELLING_HE: Final = frozenset(_TELLING_HE_TEXT.split())
# Words a customer writes in any chat: none is a name because she wrote it.
_NO_NAME_TEXT: Final = """
monday tuesday wednesday thursday friday saturday sunday mon tue wed thu fri sat sun
january february march april may june july august september october november december
morning noon afternoon evening tonight night day days week month hour hours minute
minutes time now later soon early late first last next any anything something another
other more less none all both great good ok okay sure fine perfect nice right welcome
correct confirm confirmed cancel change move book booking booked appointments price
prices cost costs free available taken service services treatment treatments hair cut
haircuts color colour men man men's women woman women's ladies kids child children boy
girl name phone number address message team staff salon help info parking payment cash
card network password website email link english hebrew no the
a an and or of to for with at on in by from
"""
_NO_NAME: Final = frozenset(_NO_NAME_TEXT.split())
# How code's own stand-ins for a message open (`whatsapp_texts`, never the customer's).
_MARKERS: Final = ("[The customer sent a message", "[The customer's message arrived")
# From here a run of another language's words is a sentence, whatever its words.
_LONG_RUN: Final = 6


def _bare(word: str) -> str:
    return word.casefold().replace("’", "'")


def without_names(text: str, names: Iterable[str]) -> str:
    """`text` with addresses and each of `names` (whole, the longest first) cut out."""
    text = _ADDRESS.sub(" ", text)
    for name in sorted({n.strip() for n in names}, key=len, reverse=True):
        if name:
            text = re.sub(
                rf"(?<![^\W\d_]){re.escape(name)}(?![^\W\d_])",
                " ",
                text,
                flags=re.IGNORECASE,
            )
    return text


def _is(word: str, language: str) -> bool:
    return bool((_HEBREW if language == "he" else _LATIN).search(word))


def _tells(word: str) -> bool:
    """A word of a sentence, in English or (also after one joined letter) in Hebrew."""
    return (
        _bare(word) in _TELLING
        or word in _TELLING_HE
        or (len(word) > 2 and word[0] in "ושהבכל" and word[1:] in _TELLING_HE)
    )


def _foreign_runs(segment: str, wanted: str) -> list[list[str]]:
    """The words of `segment` that are not in `wanted`'s letters, in runs: words that
    follow one another with no word of `wanted` between them."""
    runs: list[list[str]] = [[]]
    for word in _WORD.findall(segment):
        if _is(word, wanted):
            runs.append([])
        elif _bare(word) not in _ALWAYS:
            runs[-1].append(word)
    return [run for run in runs if run]


def _is_prose(run: Sequence[str], alone: bool) -> bool:
    """Is a run of another language's words a sentence, or a piece of one? `alone`: the
    segment holds no word of the wanted language."""
    if alone:
        return True
    telling = any(_tells(w) for w in run)
    other_script = any(not (_HEBREW.search(w) or _LATIN.search(w)) for w in run)
    return len(run) >= _LONG_RUN or (len(run) >= 2 and (telling or other_script))


def _her_own_word(words: Sequence[str], said: Iterable[str]) -> bool:
    """Is the whole segment ONE Latin word the customer wrote herself ("highlights"),
    and not a word of any chat ("Sunday", "yes")? Two words never are."""
    if len(words) != 1 or not _LATIN.search(words[0]):
        return False
    word = _bare(words[0])
    if word in _TELLING or word in _NO_NAME:
        return False
    return any(word == _bare(w) for text in said for w in _WORD.findall(text))


def wrong_part(
    text: str, wanted: str, names: Iterable[str] = (), said: Iterable[str] = ()
) -> str | None:
    """The first piece of `text` (a reply's text, or one choice) that is not in `wanted`
    (`he` or `en`), or None. `names`: what the salon and the customer wrote, which may
    stand in any letters. `said`: the customer's messages so far, for a line or a choice
    that is one word of hers (`_her_own_word`)."""
    for segment in _SEGMENT.split(without_names(text, names)):
        words = [w for w in _WORD.findall(segment) if _bare(w) not in _ALWAYS]
        alone = not any(_is(w, wanted) for w in words)
        if alone and _her_own_word(words, said):
            continue
        for run in _foreign_runs(segment, wanted):
            if _is_prose(run, alone):
                return " ".join(run)
    return None


def expected_language(said: Sequence[str], languages: Sequence[str]) -> str:
    """The language a reply to the last of `said` (the customer's messages so far) is
    due in, by their letters: any Hebrew letter is Hebrew; Latin letters are English
    where the salon answers in it; all else is Hebrew. A message with no letters, or
    one code wrote in place of a voice note (`_MARKERS`), leaves it to the one
    before."""
    for text in reversed(said):
        if text.startswith(_MARKERS) or not (
            _HEBREW.search(text) or _LATIN.search(text)
        ):
            continue
        return "en" if "en" in languages and not _HEBREW.search(text) else "he"
    return "he"


def checked_language(raw: Any, turns: int) -> tuple[str, ...]:
    """A case's `replies_in:` as one language for each turn: `he` or `en` for all, or a
    list as long as the turns."""
    wanted = [raw] * turns if isinstance(raw, str) else raw
    if not (
        isinstance(wanted, list)
        and len(wanted) == turns
        and all(one in LANGUAGES for one in wanted)
    ):
        raise ValueError("replies_in is he or en, or one of them for each turn")
    return tuple(wanted)


def names_of(document: Any) -> frozenset[str]:
    """The names the salon wrote, and its address: the business, each treatment and each
    person; and the Latin words that stand inside its own Hebrew texts."""
    found = {
        document.business.name,
        *(s.name for s in document.services),
        *(e.name for e in document.employees),
    }

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and _HEBREW.search(value):
            for run in re.findall(r"[A-Za-z][A-Za-z0-9&'’. -]*[A-Za-z0-9]", value):
                found.add(run)

    walk(document.model_dump(mode="json"))
    if document.location is not None:
        found |= {
            v
            for v in document.location.model_dump(mode="json").values()
            if isinstance(v, str)
        }
    return frozenset(found)
