"""The way in for a fact the interview inferred rather than heard (T203 decision 1): it
becomes an `interview` suggestion that waits in "מוח עסקי", never an owner's change.

THIS FILE CANNOT REACH THE OWNER'S PATH: it may not import `proposals.owner`,
`proposals.review` or the Brain's write file, directly or through another file (the
contract `owner-path` in the root `pyproject.toml`). It uses `proposals.suggest` only.

What reaches it (`said.plan`): a fact the model gave without the owner's words, with
words the message does not hold, or with a price the words do not show; and a fact the
owner said that is not a whole entry yet (`owner.say_facts`'s `incomplete`, a phone
before the city). Its quote is the owner's whole message, which is what was said; the
model's words are never kept. A fact that is not valid field by field is refused and
counted, never suggested.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.models import EntryKind, Source
from aibos_api.modules.brain.service import take_write_lock
from aibos_api.modules.onboarding.said import DayCopy, InferredFact
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.reads import read_open_for_rules
from aibos_api.modules.proposals.rules import KnownEntries
from aibos_api.modules.proposals.rules import Suggested as About
from aibos_api.modules.proposals.suggest import Suggestion, suggest


@dataclass(frozen=True)
class Suggested:
    """The suggestions added (their ids), and how many facts were refused."""

    added: list[uuid.UUID]
    refused: int


async def suggest_inferred(
    session: AsyncSession,
    business_id: uuid.UUID,
    facts: Sequence[InferredFact],
    owner_text: str | None,
    source_name: str | None = None,
    source_place: str | None = None,
) -> Suggested:
    """Suggest each fact, as `interview`, with `owner_text` as its quote: the owner's
    message (a turn), or the owner's verified words, or none (T211: a default text,
    which no one said). `source_name` is a fixed code the screen words (T227: the
    owner's description); `source_place` is a fixed code too (T227: the fields
    the agent inferred). In
    the caller's transaction; `suggest` takes the Brain's write lock and checks the
    role (owner and administrator)."""
    made: list[Suggestion] = []
    refused = 0
    for fact in facts:
        try:
            made.append(
                Suggestion(
                    kind=fact.kind,
                    fields=fact.fields,
                    source=Source.INTERVIEW,
                    quote=owner_text,
                    source_name=source_name,
                    source_place=source_place,
                )
            )
        except ValidationError:
            refused += 1
    if not made:
        return Suggested([], refused)
    result = await suggest(session, business_id, made)
    return Suggested(result.added, refused)


# A day's hours, as one whole: what "like another day" copies (never its note).
_DAY_HOURS = (
    "is_closed",
    "opens_at",
    "closes_at",
    "break_starts_at",
    "break_ends_at",
)


@dataclass(frozen=True)
class Blocked:
    """A day copy not made because a value waits for the day it copies: the two days
    and, when exactly one value waits, its id (the one rule C may offer; whether it
    may be offered at all stays rule C's decision)."""

    day: int
    like: int
    suggestion_id: uuid.UUID | None


@dataclass(frozen=True)
class Copied:
    """The suggestions the day copies added, how many were refused, and the copies a
    waiting value stood in the way of, in the order they were said (A4)."""

    added: list[uuid.UUID]
    refused: int
    blocked: tuple[Blocked, ...] = ()


async def suggest_day_copies(
    session: AsyncSession,
    business_id: uuid.UUID,
    copies: Sequence[DayCopy],
    owner_text: str,
) -> Copied:
    """T236 rules 3 and 4: copy one day's hours from the Brain onto another, as an
    `interview` suggestion with the owner's message as its quote. Never the owner's own
    change. Reads under the Brain's write lock, after this turn's own facts. The day to
    change needs no row (A1). Nothing is copied when the copied day has no row, when it
    does not hold what this message said of it, or while a suggestion with another
    value waits for it; a value that differs only in what this message said of the day
    is no longer in the way (A5: the day is settled)."""
    await take_write_lock(session, business_id)
    now = await read_open_for_rules(session, business_id)
    if not now.complete:  # more waiting than can be read: nothing is certain
        return Copied([], len(copies))
    facts: list[InferredFact] = []
    refused = 0
    blocked: list[Blocked] = []
    for copy in copies:
        source = _row(now.known, copy.like)
        if source is None or _differing(copy.stated, source[1]):
            refused += 1
            continue
        source_id, row = source
        others = [
            w.suggested.id
            for w in now.waiting
            if w.suggested.kind == EntryKind.HOURS
            and _about(now.known, w.suggested) == source_id
            and _differing(w.suggested.fields, row) - copy.stated.keys()
        ]
        if others:
            refused += 1
            only = others[0] if len(others) == 1 else None
            blocked.append(Blocked(copy.day, copy.like, only))
            continue
        hours = {name: row.get(name) for name in _DAY_HOURS}
        facts.append(InferredFact(copy.kind, {"weekday": copy.day, **hours}))
    made = await suggest_inferred(session, business_id, facts, owner_text)
    return Copied(made.added, refused + made.refused, tuple(blocked))


def _about(known: KnownEntries, suggested: About) -> uuid.UUID | None:
    entry = known.target(suggested).entry
    return None if entry is None else getattr(entry, "id", None)


def _row(
    known: KnownEntries, weekday: int
) -> tuple[uuid.UUID | None, dict[str, Any]] | None:
    """The Brain's row of this weekday: its id and fields."""
    key = {"weekday": weekday}
    asked = About(
        uuid.uuid4(), EntryKind.HOURS, None, match_key(EntryKind.HOURS, key), key
    )
    entry = known.target(asked).entry
    if entry is None:
        return None
    return _about(known, asked), known.fields(EntryKind.HOURS, entry)


def _differing(said: Mapping[str, Any], row: Mapping[str, Any]) -> set[str]:
    """The times and the open flag stated here that are not the row's."""
    return {name for name in _DAY_HOURS if name in said and said[name] != row.get(name)}
