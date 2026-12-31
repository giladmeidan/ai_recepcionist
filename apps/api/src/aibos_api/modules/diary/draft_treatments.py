"""Whether a person's own words name the treatments the model chose for them (T351,
review S2). Pure. A treatment is kept when a word of its name is in the words, with a
Hebrew prefix or a plain plural or feminine form, or when the words say "everything";
a "not" or "except" before it takes it away. When unsure it is left out.
"""

import re
from collections.abc import Iterator, Sequence

from aibos_api.core.quotes import loose

_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_PREFIXES = "והבלמשכ"
_DOUBLED = re.compile("([וי])\\1+")
_WORD = re.compile(r"[א-ת]+(?:[\"'][א-ת]+)*|[a-z]+")
_ALL = re.compile(
    r"(?<!\w)[ושב]?(?:הכל|הכול|כל (?:השיער|הטיפולים|השירותים|העבודות))(?!\w)"
)
_NOT_WORDS = "לא ולא אין ואין בלי ובלי ללא וללא חוץ וחוץ מלבד ומלבד למעט ולמעט פרט ופרט"
_NOT = frozenset(_NOT_WORDS.split())
# Where what a "not" takes away ends.
_ENDS = re.compile(r"[,;.!?\n\r]|(?<!\w)(?:אבל|רק|ו(?:עושה|מבצעת?|מתמחה))(?!\w)")
# Words of a name that many names share: they name nothing by themselves.
_TOO_WIDE = "עיצוב טיפול שיער לשיער"
# These tell one treatment from another only when taken away ("not men").
_WHOM = "אישה נשים גבר גברים ילד ילדה ילדים"
_PLAIN = "ארוך ארוכה קצר קצרה מלא מלאה ערב בוקר של עם ללא"
_WOMEN, _MEN = "אישה נשים", "גבר גברים"


def _plain(word: str) -> str:
    """One spelling: final letters as others, no quote marks, one "ו" and one "י"."""
    word = word.replace('"', "").replace("'", "").translate(_FINALS)
    return _DOUBLED.sub(r"\1", word)


def _stem(word: str) -> str:
    """Without a plural or feminine ending, when three letters are left."""
    for ending in ("ות", "ימ", "ה", "ת"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    # "צביעה" and "צבע".
    if len(word) >= 4:
        word = word[0] + word[1:-1].replace("י", "") + word[-1]
    return word


def _forms(word: str) -> set[str]:
    return {word, _stem(word)}


def _said(text: str) -> Iterator[set[str]]:
    """Each word of a text, with and without its prefixes."""
    for found in _WORD.findall(text):
        word = _plain(found)
        forms = _forms(word)
        while len(word) > 2 and word[0] in _PREFIXES:
            word = word[1:]
            forms |= _forms(word)
        yield forms


def _name_words(name: str, *, but: str) -> list[set[str]]:
    words = [_plain(one) for one in _WORD.findall(loose(name)[1])]
    skip = {_plain(one) for one in but.split()}
    return [_forms(one) for one in words if one not in skip] or [
        _forms(one) for one in words
    ]


def _any_of(words: str) -> list[set[str]]:
    return [_forms(_plain(one)) for one in words.split()]


def _names(text: str, words: Sequence[set[str]]) -> bool:
    return any(forms & wanted for forms in _said(text) for wanted in words)


def _split(text: str) -> Iterator[tuple[str, str]]:
    """Each part of a text as what it says, and what a "not" or "except" in it takes
    away."""
    for part in _ENDS.split(loose(text)[1]):
        found = _WORD.findall(part)
        at = next((n for n, word in enumerate(found) if word in _NOT), len(found))
        yield " ".join(found[:at]), " ".join(found[at + 1 :])


def named(name: str, words: str, texts: Sequence[str]) -> bool:
    """Whether the treatment called `name` is one the person's `words` speak of, and
    none of their `texts` takes away."""
    away = _name_words(name, but=f"{_TOO_WIDE} {_PLAIN}")
    if any(_names(taken, away) for text in texts for _, taken in _split(text)):
        return False
    shown = loose(words)[1]
    # "Men's haircuts" is not the haircut for women, and the other way round.
    said = " ".join(kept for kept, _ in _split(words))
    for theirs, others in ((_WOMEN, _MEN), (_MEN, _WOMEN)):
        if (
            _names(name, _any_of(theirs))
            and _names(said, _any_of(others))
            and not _names(said, _any_of(theirs))
        ):
            return False
    if _ALL.search(shown):
        return True
    return _names(shown, _name_words(name, but=f"{_TOO_WIDE} {_PLAIN} {_WHOM}"))
