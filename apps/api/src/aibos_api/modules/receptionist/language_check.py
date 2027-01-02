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
a greeting (`common_words`) is explained by nothing but a whole name that holds it
("The Beauty Room"): a customer who wrote "are you open on Sunday" has not made "we are
open on Sunday" Hebrew.

WHAT IS WRONG. A sentence, a line or a choice with no letter of the right alphabet and
one word that is no name; or a mixed sentence with three unexplained words, or with as
many of them as words of the right language; beside two of them a word only quoted
counts as well. A single stray word passes: it is no reply in another language. Nor is a
line or a choice that holds only names, brands one under the other, where the rest of
the reply is Hebrew: there a capital letter and the words of a text are enough.

WHERE THE PROMPT SAYS ANOTHER LANGUAGE (our own diary, whose request is pinned) than
`spoken_language` chooses, a reply wholly in either passes (`Tongue.told`).

LIMIT. Only alphabets are told apart: French for English is not seen."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from aibos_api.modules.receptionist.common_words import COMMON_WORDS, listed
from aibos_api.modules.receptionist.language import (
    ADDRESSES,
    SCRIPT_AND_NAME,
    spoken_language,
)
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools.confirmation import _is_word, normalised

_SCRIPT_OF_NAME = {name: script for script, name in SCRIPT_AND_NAME.values()}

# A sentence's end with the space behind it, or a line's. "Dr. Brown" ends none.
_SEGMENT = re.compile(
    r"(?<=[.!?\u061f\u2026])(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bSt\.)\s+"
    r"|\n+"
)
# A list: brands or services one after the other.
_ITEMS = re.compile(r"[,;/|•·:]|\s[-\u2013]\s")
_CAPITALISED = re.compile(r"\b[A-Z\u00c0-\u00de][^\W\d_]*")
# A word in one alphabet ("הwella" is two), in the plain form.
_LETTERS = {
    "HEBREW": r"\u05d0-\u05ea",
    "LATIN": r"a-z\u00c0-\u024f",
    "CYRILLIC": r"\u0400-\u052f",
    "ARABIC": r"\u0620-\u06ff",
}
_LATIN = re.compile(f"[{_LETTERS['LATIN']}]+")
_WORD = re.compile(
    "|".join(f"[{letters}]+" for letters in _LETTERS.values())
    + rf"|[^\W\d_{''.join(_LETTERS.values())}]+"
)


# Known to every reader, whatever the language.
_EVERYWHERE = listed(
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
        self.names |= {w for w in words if w not in COMMON_WORDS}

    def add_text(self, value: str | None) -> None:
        """A text: its words of another alphabet are names where the rest of it is in
        the reply's, and only words of a text where it is not."""
        words = _runs(_plain(ADDRESSES.sub(" ", value or "")))
        foreign = [w for w in words if self.foreign(w)]
        kept = {w for w in foreign if w not in COMMON_WORDS}
        if len(foreign) * 2 < len(words):
            self.names |= kept
        else:
            self.texts |= kept

    def add_said(self, text: str) -> None:
        """A message of the customer's."""
        self.add_text(text)
        plain = _runs(_plain(text))
        if len(plain) <= _NAME_WORDS and not COMMON_WORDS & set(plain):
            self.names |= {w for w in plain if self.foreign(w)}
        for found in _SAYS_NAME.finditer(text.replace("\u2019", "'")):
            for word in _runs(_plain(found["name"]))[:_NAME_WORDS]:
                if word in COMMON_WORDS:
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
            if word not in COMMON_WORDS and (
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


# What a sentence, a line or a choice is: `names`, of another alphabet alone.
type _Reading = Literal["right", "wrong", "names", "nothing"]


@dataclass(frozen=True)
class Tongue:
    """The language of one turn's replies, and what may stand in them in another
    alphabet."""

    name: str  # as the prompt says it: "Hebrew"
    words: _Words
    told: "Tongue | None" = None  # the one the prompt says, where it is another

    @property
    def code(self) -> str:
        """`he` or `en`: the language of the lines code writes beside hers."""
        return "en" if self.name == "English" else "he"

    def _read(self, segment: str, *, growing: bool = False) -> _Reading:
        """`growing`: more of it may follow, so what is not explained yet waits."""
        kept = ADDRESSES.sub(" ", segment)
        words = _runs(_plain(kept))
        foreign = [w for w in words if self.words.foreign(w)]
        right = len(words) - len(foreign)
        if not foreign:
            return "right" if right else "nothing"
        capitalised = set(_runs(_plain(" ".join(_CAPITALISED.findall(kept)))))
        hard, soft = self.words.unexplained(foreign, capitalised)
        if growing:
            return "wrong" if hard + soft or not right else "right"
        if not right:
            if hard:
                return "wrong"
            names = not soft or (
                self.name == "Hebrew"
                and not kept.rstrip().endswith(("!", "?"))
                and all(map(_LATIN.fullmatch, foreign))
            )
            # By names the salon or the customer gave, or only as `soft` explains.
            return "wrong" if not names else "names" if soft else "nothing"
        if hard > 1 or (
            soft > _QUOTED_WORDS
            and soft > right
            and (hard or self._longest_item(kept) > _NAME_WORDS)
        ):
            hard += soft
        # A lone prefix letter ("ב-Wella") is no word of a sentence.
        whole = sum(len(w) > 1 for w in words if not self.words.foreign(w))
        return "wrong" if hard >= min(_STRAY_WORDS, max(whole, 1)) else "right"

    def _longest_item(self, segment: str) -> int:
        """Of a list of names: how many words of another alphabet its longest has."""
        return max(
            sum(map(self.words.foreign, _runs(_plain(item))))
            for item in _ITEMS.split(segment)
        )

    def _readings(self, segments: Sequence[str]) -> list[_Reading]:
        """Each segment of one reply: names alone are right beside a right one."""
        found = [self._read(s) for s in segments]
        alone: _Reading = "right" if "right" in found else "wrong"
        return [alone if one == "names" else one for one in found]

    def in_another(self, text: str, choices: Iterable[str] = ()) -> bool:
        """`is_wrong`, whatever the prompt said."""
        return "wrong" in self._readings([*_SEGMENT.split(text), *choices])

    def is_wrong(self, text: str, choices: Iterable[str] = ()) -> bool:
        """Is the reply, its text or a choice, in another language?"""
        choices = list(choices)
        return self.in_another(text, choices) and (
            self.told is None or self.told.in_another(text, choices)
        )

    def not_yet(self, text: str) -> bool:
        """Of a text still being written: may it be in another language? Then no part
        of it is shown yet."""
        *done, last = _SEGMENT.split(text)
        waits = "wrong" in self._readings(done) or (
            self._read(last, growing=True) == "wrong"
        )
        return waits and (self.told is None or self.told.not_yet(text))

    def right_part(self, text: str) -> str:
        """The sentences of `text` that are not in another language."""
        segments = _SEGMENT.split(text)
        read = self._readings(segments)
        kept = zip(segments, read, strict=True)
        return " ".join(s.strip() for s, one in kept if one != "wrong" and s.strip())


def tongue_of(
    document: SnapshotDocument,
    customer_texts: Sequence[str],
    names: Iterable[str | None] = (),
    told: str | None = None,
) -> Tongue:
    """The language `spoken_language` chooses for the last of `customer_texts`, with the
    pinned version's names and texts, the customer's words, and `names`: of people and
    services the turn knows from elsewhere (the channel, the calendar). `told`: the
    language the prompt says, where that is another."""
    wishes = document.preferences
    language = spoken_language(
        customer_texts, wishes.languages if wishes is not None else ["he"]
    )
    names = list(names)

    def of(name: str) -> Tongue:
        return Tongue(name, _explained(document, customer_texts, names, name))

    if told is None or told == language:
        return of(language)
    return replace(of(language), told=of(told))


def _explained(
    document: SnapshotDocument,
    customer_texts: Sequence[str],
    names: Iterable[str | None],
    language: str,
) -> _Words:
    """What explains a word of another alphabet than `language`'s."""
    wishes = document.preferences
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
    return words


__all__ = ["Tongue", "tongue_of"]
