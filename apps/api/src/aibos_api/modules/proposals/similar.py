"""Near names (T209): "תספורת גבר" and "תספורת גברים" are one service to a person.
Pure code: no model, no SQL, nothing stored. A model that matched names is out of
scope (a page's text could steer which entry a fact is about; ADR-024 decision 10).

`near_key` is a name in the form two near names share. It is looser than `match_key`
(which says "the same words") and is used only to ASK a person ("maybe the same?"): a
near name is never an entry's target until the person links it.

What is ignored, word by word:

- case, invisible marks, vowel points, and every punctuation mark: a quote mark, a
  geresh or a gershayim is cut out of its word; a hyphen, a maqaf, or any other mark
  separates two words;
- the final letter forms (ם is מ, ן is נ, and the others);
- one leading ה ("the", two letters or more remain), or ו ("and") or ל ("to", three
  letters or more remain), but only in a name of two words or more and never in a
  person's name: "הדר" is not "דר", "לירון" is not "ירון", "הילה" is not "ילה" (a name
  that begins with those letters is a name, not a prefix and a word);
- a plural ending ים or ות, when three letters or more remain ("פנים" is not "פן"), and
  a short list of irregular forms (`_IRREGULAR`).

Nothing else is: no edit distance, no word order, no ending ה or ת. "מיכל" and "מיכאל",
"דנה" and "דנית", "צבע" and "צבע שורשים" are different names.
"""

import re
import unicodedata

_FINAL = str.maketrans("ךםןףץ", "כמנפצ")
# A quote mark is cut out of its word; any other mark is a separator.
_QUOTES = {"'", '"', "`", "׳", "״", "‘", "’", "“", "”"}
# A prefix and how many letters must remain after cutting it.
_PREFIXES = {"ה": 2, "ו": 3, "ל": 3}
# Plural endings, spelled after the final forms (the final ם is already מ).
_PLURALS = ("ימ", "ות")
_REST_MIN = 3
# Spelled out, after the final forms: every spelling of the word, to one.
_IRREGULAR = {
    "אישה": "אשה",
    "אשה": "אשה",
    "נשימ": "אשה",
    "בת": "בת",
    "בנות": "בת",
    "איש": "איש",
    "אנשימ": "איש",
}
_SPACES = re.compile(r"\s+")


def _clean(name: str) -> str:
    kept = []
    for char in unicodedata.normalize("NFC", name.casefold()):
        if char in _QUOTES:
            continue
        category = unicodedata.category(char)
        if category in ("Cf", "Mn"):
            continue
        kept.append(char if category[0] in "LN" else " ")
    return _SPACES.sub(" ", "".join(kept).translate(_FINAL)).strip()


def plain(text: str) -> str:
    """`text` as `near_key` first reads it, before any word is cut: case, vowel points
    and punctuation gone, final letter forms folded, one space between words. For asking
    whether one text holds another's words; nothing else is ignored."""
    return _clean(text)


def _word(word: str, prefixes: bool) -> str:
    rest = _PREFIXES.get(word[0]) if prefixes else None
    if rest is not None and len(word) - 1 >= rest:
        word = word[1:]
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    for ending in _PLURALS:
        if word.endswith(ending) and len(word) - len(ending) >= _REST_MIN:
            return word[: -len(ending)]
    return word


def near_key(name: str, *, person: bool = False) -> str | None:
    """The name in the form near names share, or None when nothing is left. `person`:
    the name of a person, whose first letters are never cut."""
    found = [word for word in _clean(name).split(" ") if word]
    prefixes = len(found) > 1 and not person
    words = [_word(word, prefixes) for word in found]
    return " ".join(words) or None
