"""A phone number as a person types it, as E.164 (T347).

The answers are those of `tools.validation.normalize_phone`, which this module may not
import (`diary` sits below `tools`: its imports are identity, audit, brain and
integrations). A test runs both on
the same numbers, so they cannot drift apart unseen.
"""

import re

__all__ = ["normalize_phone"]

_E164 = re.compile(r"\+[1-9][0-9]{6,14}")
_WRITTEN = re.compile(r"\+?\(?[0-9][0-9\s\-.()]*")
_ISRAEL = "972"
_ISRAELI_NATIONAL = re.compile(r"[2-489][0-9]{7}|[57][0-9]{8}")
# What a pasted number carries: other dashes read as the plain one, invisible direction
# marks are dropped.
_PASTED = str.maketrans(
    {
        **dict.fromkeys(
            [*range(0x2010, 0x2016), 0x2212, 0x05BE, 0xFE58, 0xFE63, 0xFF0D], "-"
        ),
        **dict.fromkeys(
            [
                *range(0x200B, 0x2010),
                *range(0x202A, 0x202F),
                *range(0x2066, 0x206A),
                0xFEFF,
            ],
            None,
        ),
    }
)


def normalize_phone(written: str) -> str | None:
    """`+<country><number>`, or None for something nobody can call."""
    text = " ".join(written.translate(_PASTED).split()).replace("(0)", "")
    if not _WRITTEN.fullmatch(text):
        return None
    digits = "".join(re.findall(r"[0-9]", text))
    if not text.startswith("+"):
        if digits.startswith("00"):
            digits = digits[2:]
        elif digits.startswith("0"):
            digits = _ISRAEL + digits[1:]
        elif not digits.startswith(_ISRAEL):
            return None
    if digits.startswith(_ISRAEL) and not _ISRAELI_NATIONAL.fullmatch(
        digits[len(_ISRAEL) :]
    ):
        return None
    number = "+" + digits
    return number if _E164.fullmatch(number) else None
