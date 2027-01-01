"""A detail the owner gave that was not recorded, by name (T370). Pure.

The turn keeps, beside its count, WHICH details were left out: the kind of entry, what
names it, the fields and a reason code. The name is the model's reading of the owner's
words, so it is text to show and nothing else: cleaned, clipped, never looked up and
never a link. The values are not kept: the owner's message is right above the list.
"""

import unicodedata
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from aibos_api.core.quotes import normal
from aibos_api.modules.brain.models import EntryKind, ReviewKind

type Reason = Literal["unsure", "unclear", "later"]

MAX_LEFT_OUT = 50  # the table's bound
MAX_NAME_CHARS = 80
MAX_FIELDS = 12


class LeftOut(BaseModel):
    """`name`: a service's or a person's name, a policy's topic code, a question, a
    weekday ("friday") or a date ("2027-02-01"); null when the kind has one row or
    nothing names it. `reason`: `unsure` (the owner was not sure), `unclear` (it could
    not be read, or the Brain could not take it), `later` (true only from a later
    date, and it could not wait as a suggestion)."""

    model_config = ConfigDict(frozen=True)

    kind: ReviewKind
    name: str | None
    fields: list[str]
    reason: Reason


def left_out(
    kind: EntryKind, name: str | None, fields: Iterable[str], reason: Reason
) -> LeftOut:
    return LeftOut(
        kind=ReviewKind(kind.value),
        name=_shown(name),
        fields=list(dict.fromkeys(fields))[:MAX_FIELDS],
        reason=reason,
    )


def _shown(name: str | None) -> str | None:
    if name is None:
        return None
    plain = "".join(
        " " if unicodedata.category(c)[0] in "CZ" else c for c in normal(name)
    )
    return " ".join(plain.split())[:MAX_NAME_CHARS].strip() or None


def merged(items: Sequence[LeftOut]) -> list[LeftOut]:
    """One line for each detail: the same entry left out twice for the same reason is
    one, with the fields of both. At most `MAX_LEFT_OUT`."""
    found: dict[tuple[ReviewKind, str | None, Reason], LeftOut] = {}
    for one in items:
        key = (one.kind, one.name, one.reason)
        seen = found.get(key)
        if seen is not None:
            names = list(dict.fromkeys([*seen.fields, *one.fields]))[:MAX_FIELDS]
            one = one.model_copy(update={"fields": names})
        found[key] = one
    return list(found.values())[:MAX_LEFT_OUT]
