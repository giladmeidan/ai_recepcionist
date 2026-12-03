"""What a tool accepts: clean text and a phone number in E.164.

Tool input is model output, and the model is repeating what a customer wrote, so every
value is checked before it is stored. Nothing here logs, and no error carries the value
it refused: a `ValueError` holds one fixed sentence.

PHONE. The model hands over a phone as the customer wrote it. `normalize_phone` reads it
to E.164 (Israeli local forms such as `050-1234567`, spaces, dashes and dots, `+972`,
`972` and `00972`, other dashes and direction marks of a pasted number, and other
countries with an explicit `+` or `00`; an Israeli number has the digits its prefix
needs), and refuses
anything that is not exactly one number. `phone_in_texts` then asks whether the customer
really wrote that number in this chat: the number must be read from the customer's own
messages, in the local or the international form (they are the same number), with
digits split by spaces or dashes, or split over two messages when the first ends with
the start of the number and the second begins with the rest. A number the model
invented, or completed from a half, is not found.
"""

import itertools
import re
import unicodedata
from collections.abc import Sequence

# A control character, a lone surrogate, a private-use or unassigned character, and the
# bidirectional overrides and isolates that can reorder what a person reads. The Hebrew
# marks (U+200E, U+200F) are ordinary formatting and stay.
_BIDI_OVERRIDES = frozenset(
    chr(code)
    for code in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069)
)
_REFUSED_CATEGORIES = frozenset({"Cc", "Cs", "Co", "Cn"})

_E164 = re.compile(r"\+[1-9][0-9]{6,14}")
_PHONE_CHARS = re.compile(r"\+?\(?[0-9][0-9\s\-.()]*")
_ISRAEL = "972"
# Nine national digits for a mobile (5x) or a 07x number, eight for a landline (2, 3, 4,
# 8, 9): one digit too few or too many is a number nobody can call (review C5).
_ISRAELI_NATIONAL = re.compile(r"[2-489][0-9]{7}|[57][0-9]{8}")

# What a pasted number carries besides digits: other dashes (en dash, the non-breaking
# hyphen, the Hebrew maqaf, the minus sign) read as the plain one, and the invisible
# direction marks a right-to-left page puts in front of a number are dropped.
_DASHES = dict.fromkeys(
    [*range(0x2010, 0x2016), 0x2212, 0x05BE, 0xFE58, 0xFE63, 0xFF0D], "-"
)
_MARKS = dict.fromkeys(
    [*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF],
    None,
)
_PASTED = str.maketrans({**_DASHES, **_MARKS})


def is_unsafe_character(character: str) -> bool:
    """A character a person could not safely read: control, a lone surrogate, private
    use, unassigned, or a bidirectional override or isolate. Line breaks are control
    characters too; a caller that keeps them says so."""
    return (
        unicodedata.category(character) in _REFUSED_CATEGORIES
        or character in _BIDI_OVERRIDES
    )


def clean_text(value: str) -> str:
    """The text trimmed, its runs of whitespace (a line break included) made one
    space. `ValueError` when it is blank or holds a character a person could not safely
    read."""
    collapsed = " ".join(value.split())
    if not collapsed:
        raise ValueError("the text is blank")
    if any(is_unsafe_character(character) for character in collapsed):
        raise ValueError("the text holds a character that is not allowed")
    return collapsed


def normalize_phone(written: str) -> str | None:
    """`+<country><number>` for a phone number written by a person, or None."""
    text = " ".join(written.translate(_PASTED).split()).replace("(0)", "")
    if not _PHONE_CHARS.fullmatch(text):
        return None
    plus = text.startswith("+")
    digits = "".join(re.findall(r"[0-9]", text))
    return _to_e164(digits, plus)


def _to_e164(digits: str, plus: bool) -> str | None:
    if plus:
        international = digits
    elif digits.startswith("00"):
        international = digits[2:]
    elif digits.startswith("0"):
        international = _ISRAEL + digits[1:]  # a local Israeli number
    elif digits.startswith(_ISRAEL):
        international = digits
    else:
        return None  # no country and no leading zero: we cannot place it
    if international.startswith(_ISRAEL) and not _ISRAELI_NATIONAL.fullmatch(
        international[len(_ISRAEL) :]
    ):
        return None
    candidate = "+" + international
    return candidate if _E164.fullmatch(candidate) else None


# One group of a text: digits with spaces, dashes, dots and brackets between them. A
# word ends it. `lead` is whether the group starts the text, `trail` whether it ends it.
_GROUP = re.compile(r"\+?[0-9][0-9\s\-.()]*")
_CHUNK = re.compile(r"[0-9]+")
_MAX_DIGITS = 15


class _Group:
    def __init__(self, plus: bool, chunks: list[str], lead: bool, trail: bool) -> None:
        self.plus, self.chunks, self.lead, self.trail = plus, chunks, lead, trail


def _groups(text: str) -> list[_Group]:
    stripped = text.translate(_PASTED).replace("(0)", "").strip()
    found: list[_Group] = []
    for match in _GROUP.finditer(stripped):
        found.append(
            _Group(
                match.group().startswith("+"),
                _CHUNK.findall(match.group()),
                match.start() == 0,
                match.end() == len(stripped),
            )
        )
    return found


def _candidates(group: _Group) -> set[str]:
    """Every phone the group's digits can be read as: any run of its consecutive chunks
    (so two numbers on one line are each found), as long as it can still be a number."""
    found: set[str] = set()
    chunks = group.chunks
    for start in range(len(chunks)):
        joined = ""
        for end in range(start, len(chunks)):
            joined += chunks[end]
            if len(joined) > _MAX_DIGITS + 2:  # `00` and a country code at most
                break
            phone = _to_e164(joined, group.plus and start == 0)
            if phone is not None:
                found.add(phone)
    return found


def phone_in_texts(phone: str, texts: Sequence[str]) -> bool:
    """Whether the customer wrote `phone` (E.164) in any of `texts`, which are their
    messages in order."""
    per_text = [_groups(text) for text in texts]
    for groups in per_text:
        if any(phone in _candidates(group) for group in groups):
            return True
    for earlier, later in itertools.pairwise(per_text):
        if not earlier or not later:
            continue
        tail, head = earlier[-1], later[0]
        if tail.trail and head.lead:
            joined = _Group(tail.plus, tail.chunks + head.chunks, True, True)
            if phone in _candidates(joined):
                return True
    return False
