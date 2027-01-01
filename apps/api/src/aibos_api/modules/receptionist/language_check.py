"""Is a finished reply in the language code chose (T386)? Read from its letters.

`language.reply_language` chooses the language and the prompt says it; on 1 January 2027
a salon that answers only in Hebrew still answered an English customer in English. So
the reply itself is read before anyone sees it: `loop.py` asks once for it again, and
then sends a fixed line (`language_lines.py`).

WHAT MAY STAND IN ANOTHER ALPHABET. A Hebrew reply may hold "Olaplex", "Dana", an
address, a URL, a price; an English one the Hebrew names of services, people and
streets. A word is a NAME when it is one of the salon's own (its name, its services, its
team, its address), a word the salon writes in the other alphabet inside a text of its
own ("אנחנו עובדים עם Olaplex"), or the customer's own name. Words of a whole text in
the other language (an English FAQ) and the customer's other words explain a word only
inside a sentence that is otherwise in the right language, and so does a capital letter:
a brand the salon did not write is a name too ("Redken"). A function word, a weekday or
a greeting (`_COMMON_WORDS`) is explained by nothing but a whole name that holds it
("The Beauty Room"): a customer who wrote "are you open on Sunday" has not made "we are
open on Sunday" Hebrew.

WHAT IS WRONG. A sentence, a line or a choice with no letter of the right alphabet and
one word that is no name; or a mixed sentence with three unexplained words, or with as
many of them as words of the right language; beside two of them a word only quoted
counts as well. A single stray word passes: it is no reply in another language.

LIMIT. Only alphabets are told apart: French for English is not seen."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from aibos_api.modules.receptionist.language import (
    SCRIPT_AND_NAME,
    reply_language,
)
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools.confirmation import _is_word, normalised

_SCRIPT_OF_NAME = {name: script for script, name in SCRIPT_AND_NAME.values()}

# What is the same in every language: a web address, an email, a handle.
_ADDRESSES = re.compile(
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|@[\w.]+"
    r"|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|example|shop|site|(?:co|org)\.il)"
    r"\b(?:/\S*)?",
    re.IGNORECASE,
)
# A sentence's end with the space behind it, or a line's. "Dr. Brown" ends none.
_SEGMENT = re.compile(
    r"(?<=[.!?\u061f\u2026])(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bSt\.)\s+"
    r"|\n+"
)
_CAPITALISED = re.compile(r"\b[A-Z\u00c0-\u00de][^\W\d_]*")
# A word in one alphabet ("הwella" is two), in the plain form.
_LETTERS = {
    "HEBREW": r"\u05d0-\u05ea",
    "LATIN": r"a-z\u00c0-\u024f",
    "CYRILLIC": r"\u0400-\u052f",
    "ARABIC": r"\u0620-\u06ff",
}
_WORD = re.compile(
    "|".join(f"[{letters}]+" for letters in _LETTERS.values())
    + rf"|[^\W\d_{''.join(_LETTERS.values())}]+"
)


def _listed(*lines: str) -> frozenset[str]:
    return frozenset(normalised(word) for line in lines for word in line.split())


_COMMON_WORDS = _listed(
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
# Known to every reader, whatever the language.
_EVERYWHERE = _listed(
    "whatsapp sms email mail google waze instagram facebook tiktok bit paybox ",
    "zoom ok vip ils nis usd eur cm mm ml gr kg min uv led 3d diy app pdf qr gps ",
    "iphone android visa mastercard isracard apple pay paypal ",
    "המזכירה הדיגיטלית",  # what she is called, in every language (rule 5)
)
# "My name is Kate Brown", "שמי דנה".
_SAYS_NAME = re.compile(
    r"(?:\b(?:my name(?:'s| is)|name\s*[:\-]|i am|i'm|this is|call me|under the name"
    r"(?: of)?)|(?<![א-ת])(?:שמי|קוראים לי|ה?שם(?: שלי)?\s*[:\-]?|על שם|אני))"
    r"\s+(?P<name>[^\W\d_][^\n,.;!?\d]*)",
    re.IGNORECASE,
)
_NAME_WORDS = 3  # a name given alone, or after "my name is"
# So many of the customer's or a text's words, and more than the sentence has of the
# right language, are no longer a word quoted in it.
_QUOTED_WORDS = 3
_STRAY_WORDS = 3


def _plain(text: str) -> str:
    """The form words are compared in: the booking guard's, with no apostrophe."""
    return normalised(text).replace("'", "").replace('"', "")


def _runs(text: str) -> list[str]:
    """The words of a plain text, each in one alphabet."""
    return _WORD.findall(text)


@dataclass
class _Words:
    """What explains a word of another alphabet than the reply's."""

    right: re.Pattern[str]  # a word in the alphabet of the reply's language
    phrases: dict[str, list[list[str]]] = field(default_factory=dict)
    names: set[str] = field(default_factory=set)
    texts: set[str] = field(default_factory=set)

    def foreign(self, word: str) -> bool:
        return self.right.match(word) is None

    def add_name(self, value: str | None) -> None:
        """A value that is a name as a whole."""
        words = [w for w in _runs(_plain(value or "")) if self.foreign(w)]
        if not words:
            return
        self.phrases.setdefault(words[0], []).append(words)
        self.names |= {w for w in words if w not in _COMMON_WORDS}

    def add_text(self, value: str | None) -> None:
        """A text: its words of another alphabet are names where the rest of it is in
        the reply's, and only words of a text where it is not."""
        words = _runs(_plain(_ADDRESSES.sub(" ", value or "")))
        foreign = [w for w in words if self.foreign(w)]
        kept = {w for w in foreign if w not in _COMMON_WORDS}
        if len(foreign) * 2 < len(words):
            self.names |= kept
        else:
            self.texts |= kept

    def add_said(self, text: str) -> None:
        """A message of the customer's."""
        self.add_text(text)
        plain = _runs(_plain(text))
        if len(plain) <= _NAME_WORDS and not _COMMON_WORDS & set(plain):
            self.names |= {w for w in plain if self.foreign(w)}
        for found in _SAYS_NAME.finditer(text.replace("\u2019", "'")):
            for word in _runs(_plain(found["name"]))[:_NAME_WORDS]:
                if word in _COMMON_WORDS:
                    break
                if self.foreign(word):
                    self.names.add(word)

    def unexplained(
        self, words: Sequence[str], capitalised: set[str]
    ) -> tuple[int, int]:
        """Of a segment's words of another alphabet that are no name: how many nothing
        explains, and how many are only a text's, the customer's or `capitalised`."""
        hard = soft = at = 0
        while at < len(words):
            longest = 0
            for stem in _stems(words[at]):
                for phrase in self.phrases.get(stem, ()):
                    size = len(phrase)
                    if size > longest and words[at + 1 : at + size] == phrase[1:]:
                        longest = size
            if longest:
                at += longest
                continue
            word = words[at]
            at += 1
            if _in(word, self.names) or _in(word, _EVERYWHERE):
                continue
            if word not in _COMMON_WORDS and (
                word in capitalised or _in(word, self.texts)
            ):
                soft += 1
            else:
                hard += 1
        return hard, soft


def _stems(word: str) -> Iterable[str]:
    """A word, and a Hebrew one without its prefix letters ("לתספורת")."""
    yield word
    for cut in range(1, 4):
        if len(word) - cut >= 2 and _is_word(word, word[cut:], reply=True):
            yield word[cut:]


def _in(word: str, known: Iterable[str]) -> bool:
    return any(stem in known for stem in _stems(word))


@dataclass(frozen=True)
class Tongue:
    """The language of one turn's replies, and what may stand in them in another
    alphabet."""

    name: str  # as the prompt says it: "Hebrew"
    words: _Words

    @property
    def code(self) -> str:
        """`he` or `en`: the language of the lines code writes beside hers."""
        return "en" if self.name == "English" else "he"

    def _segment_is_wrong(self, segment: str, *, growing: bool = False) -> bool:
        """`growing`: more of it may follow, so what is not explained yet waits."""
        kept = _ADDRESSES.sub(" ", segment)
        words = _runs(_plain(kept))
        foreign = [w for w in words if self.words.foreign(w)]
        if not foreign:
            return False
        capitalised = set(_runs(_plain(" ".join(_CAPITALISED.findall(kept)))))
        hard, soft = self.words.unexplained(foreign, capitalised)
        right = len(words) - len(foreign)
        if growing:
            return hard + soft > 0 or right == 0
        if right == 0:
            return hard + soft > 0
        if hard > 1 or (soft > _QUOTED_WORDS and soft > right):
            hard += soft
        # A lone prefix letter ("ב-Wella") is no word of a sentence.
        whole = sum(len(w) > 1 for w in words if not self.words.foreign(w))
        return hard >= min(_STRAY_WORDS, max(whole, 1))

    def is_wrong(self, text: str, choices: Iterable[str] = ()) -> bool:
        """Is the reply, its text or a choice, in another language?"""
        return any(self._segment_is_wrong(s) for s in (*_SEGMENT.split(text), *choices))

    def not_yet(self, text: str) -> bool:
        """Of a text still being written: may it be in another language? Then no part
        of it is shown yet."""
        *done, last = _SEGMENT.split(text)
        return any(map(self._segment_is_wrong, done)) or self._segment_is_wrong(
            last, growing=True
        )

    def right_part(self, text: str) -> str:
        """The sentences of `text` that are not in another language."""
        kept = [s for s in _SEGMENT.split(text) if not self._segment_is_wrong(s)]
        return " ".join(s.strip() for s in kept if s.strip())


def tongue_of(
    document: SnapshotDocument,
    customer_texts: Sequence[str],
    names: Iterable[str | None] = (),
) -> Tongue:
    """The language `reply_language` chooses for the last of `customer_texts`, with the
    pinned version's names and texts, the customer's words, and `names`: of people and
    services the turn knows from elsewhere (the channel, the calendar)."""
    wishes = document.preferences
    language = reply_language(
        customer_texts, wishes.languages if wishes is not None else ["he"]
    )
    words = _Words(re.compile(f"[{_LETTERS[_SCRIPT_OF_NAME[language]]}]"))
    place = document.location
    for value in (
        document.business.name,
        *(s.name for s in document.services),
        *(p for e in document.employees for p in (e.name, e.specialties)),
        *((place.city, place.street) if place is not None else ()),
        *names,
    ):
        words.add_name(value)
    texts: list[str | None] = [
        *(s.description for s in document.services),
        *(p for e in document.employees for p in (e.role, e.notes)),
        *(p.statement for p in document.policies),
        *(t for f in document.faqs for t in (f.question, f.answer)),
        *(d.note for d in (*document.hours.weekly, *document.hours.dates)),
    ]
    if place is not None:
        texts += [place.arrival_notes, place.email, place.website]
    if wishes is not None:
        texts.append(wishes.greeting)
    for text in texts:
        words.add_text(text)
    for said in customer_texts:
        words.add_said(said)
    return Tongue(language, words)


__all__ = ["Tongue", "tongue_of"]
