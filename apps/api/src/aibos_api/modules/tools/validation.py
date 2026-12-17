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
# T315 (BEFORE_PILOT, "Phase 1 security pass, chat" 3): ONE rule for characters nobody
# sees. The Unicode tag letters (they can hide a sentence inside a name), the zero-width
# space and its kin (word joiner, the invisible operators, the byte-order mark). The
# joiner and non-joiner (emoji sequences, Persian and Hebrew shaping) and the direction
# MARKS stay.
_INVISIBLE = frozenset(
    chr(code)
    for code in (
        0x200B,
        0x2060,
        0x2061,
        0x2062,
        0x2063,
        0x2064,
        0xFEFF,
        *range(0xE0000, 0xE0080),
    )
)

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
    use, unassigned, a bidirectional override or isolate, or an invisible one (a tag
    letter, a zero-width space). Line breaks are control characters too; a caller that
    keeps them says so."""
    return (
        unicodedata.category(character) in _REFUSED_CATEGORIES
        or character in _BIDI_OVERRIDES
        or character in _INVISIBLE
    )


def strip_invisible(value: str) -> str:
    """`value` without the invisible characters and the bidirectional overrides and
    isolates, quietly: what a customer pastes is not an error (T077's rule). Control
    characters are not touched here: the caller decides what a line break or a tab
    is."""
    return "".join(c for c in value if c not in _INVISIBLE and c not in _BIDI_OVERRIDES)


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


def display_phone(e164: str) -> str:
    """A stored E.164 number as the owner dials it (T328): an Israeli 9-digit national
    number as `0NN-NNN-NNNN`, an 8-digit one as `0N-NNN-NNNN`, any other as stored."""
    if e164.startswith("+" + _ISRAEL):
        national = e164[len(_ISRAEL) + 1 :]
        if _ISRAELI_NATIONAL.fullmatch(national):
            if len(national) == 9:
                return f"0{national[:2]}-{national[2:5]}-{national[5:]}"
            return f"0{national[0]}-{national[1:4]}-{national[4:]}"
    return e164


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


def _spellings(phone: str) -> tuple[frozenset[str], frozenset[str]]:
    """The digit strings `_to_e164` reads as `phone` (E.164): with a leading `+`, and
    without one (`00` and the country code, or an Israeli local number with its `0`).
    The few spellings of the wanted number are compared, not every number a long run of
    digits could be read as (T315, BEFORE_PILOT: 40 messages of "0 0 0 ..." froze the
    event loop for 0.7 s a call)."""
    digits = phone[1:]
    plain = {"00" + digits}
    if digits.startswith(_ISRAEL):
        plain |= {digits, "0" + digits[len(_ISRAEL) :]}
    return frozenset(plain), frozenset({digits})


def _group_has(spellings: tuple[frozenset[str], frozenset[str]], group: _Group) -> bool:
    """Whether some run of the group's consecutive chunks is one of the spellings (the
    `+` spelling from the group's first chunk when it starts with `+`, the others
    anywhere).
    A run stops as soon as it is no longer the start of any spelling, so the work is
    linear in the group's chunks."""
    plain, plus = spellings
    chunks = group.chunks
    for start in range(len(chunks)):
        # A `+` belongs to the first chunk only; there the digits are the whole number.
        wanted = plus if group.plus and start == 0 else plain
        joined = ""
        for end in range(start, len(chunks)):
            joined += chunks[end]
            if not any(s.startswith(joined) for s in wanted):
                break
            if joined in wanted:
                return True
    return False


def phone_in_texts(phone: str, texts: Sequence[str]) -> bool:
    """Whether the customer wrote `phone` (E.164) in any of `texts`, which are their
    messages in order."""
    if _to_e164(phone[1:], True) != phone:
        return False  # not a number we would accept (a wrong Israeli length)
    spellings = _spellings(phone)
    per_text = [_groups(text) for text in texts]
    for groups in per_text:
        if any(_group_has(spellings, group) for group in groups):
            return True
    for earlier, later in itertools.pairwise(per_text):
        if not earlier or not later:
            continue
        tail, head = earlier[-1], later[0]
        if tail.trail and head.lead:
            joined = _Group(tail.plus, tail.chunks + head.chunks, True, True)
            if _group_has(spellings, joined):
                return True
    return False


# At most this many chunks of a group are read when asking whether a phone was written
# at all: no phone is longer, and a long run of digits must not cost more than that.
_MAX_CHUNKS = 20


def phone_written(texts: Sequence[str]) -> bool:
    """Whether any of `texts` holds something that reads as a phone number: one group of
    digits that is a number as a whole. A hint for the model, never a check of a number
    (`phone_in_texts` is that), so a miss only makes the hint a little more careful."""
    for text in texts:
        for group in _groups(text):
            digits = "".join(group.chunks[:_MAX_CHUNKS])
            if _to_e164(digits, group.plus) is not None:
                return True
    return False
