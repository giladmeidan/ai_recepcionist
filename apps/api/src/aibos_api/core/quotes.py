"""Whether words a model quotes are really the owner's words (T211, shared since T351).

`onboarding` (the interview and the preferences suggestion) and `diary` (the reading
of the team's notes) both keep a model's value only with the words it came from, so the
check is here, once.
"""

import re
import unicodedata
from collections.abc import Sequence

_SIMPLE = str.maketrans(
    {
        "״": '"',
        "”": '"',
        "“": '"',
        "„": '"',
        "׳": "'",
        "’": "'",
        "‘": "'",
        "־": "-",
        "–": "-",
        "—": "-",
    }
)
_ENTITY = re.compile(r"&(lt|amp);")


def normal(text: str) -> str:
    """The form a quote and a message are compared in."""
    kept = "".join(
        c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c) != "Cf"
    )
    return " ".join(kept.split())


def escape(value: str) -> str:
    """Text we did not write, made safe to place inside a delimiter. `&` goes first, so
    a literal "&lt;" the owner typed is not the same bytes as an escaped tag (T211
    review S4)."""
    return value.replace("&", "&amp;").replace("<", "&lt;")


def loose(value: str) -> tuple[str, str, list[int]]:
    """`value` as `normal` reads it, and in a looser form for comparing: niqqud and
    cantillation gone, the Hebrew and typographic quote marks and dashes made plain,
    lower case. Also, for each character of the loose form, its place in the first."""
    flat = normal(value)
    folded: list[str] = []
    origin: list[int] = []
    for place, char in enumerate(flat):
        if unicodedata.category(char) == "Mn":
            continue
        for one in char.translate(_SIMPLE).casefold():
            folded.append(one)
            origin.append(place)
    return flat, "".join(folded), origin


def owner_words(
    quote: str | None, texts: Sequence[str], *, min_words: int, min_chars: int
) -> str | None:
    """The owner's words, as one text holds them, when the model's quote is found in
    it: at least `min_words` words and `min_chars` characters, between word boundaries,
    in the loose form. What is returned is the text's own slice (verbatim), so a
    gershayim the model changed does not change what is shown."""
    if quote is None:
        return None
    given = _ENTITY.sub(lambda m: "<" if m.group(1) == "lt" else "&", quote)
    needle = re.sub(r"^\W+|\W+$", "", loose(given)[1])
    if len(needle) < min_chars or len(needle.split()) < min_words:
        return None
    pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)")
    for one in texts:
        flat, folded, origin = loose(one)
        found = pattern.search(folded)
        if found:
            return flat[origin[found.start()] : origin[found.end() - 1] + 1]
    return None
