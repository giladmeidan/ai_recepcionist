"""The way in for an extracted fact: a suggestion that waits for a person.

THIS IS THE FILE OF `proposals` THAT `sources` AND THE WORKER USE. It reaches neither
the owner's path (`owner`), nor an approval (`review`), nor the file that writes the
Brain (the contract `owner-path`; T201 decision 7, ADR-024). It writes the literal
`proposed`; `Suggestion` has no status, no owner and no id. Nothing here changes the
Brain or what the receptionist says. No route calls it.

WHAT A SUGGESTION IS. Only the fields the source states, in the form of the kind's
`*Data` model, and always what names the entry (service, employee, question, topic,
weekday or date). Every field is checked and cleaned by that same model, so what waits
is valid field by field; it may still be too little for a new entry (a question with no
answer is refused, an address with no city is not). Two things go together: a price's
kind and amount, and whether a day is closed with all its times. A null is "the source
does not say". WEB PAGES, FILES AND WORDS ARE DATA: the quote and the place are cleaned
plain text of bounded length. A place may be an address; nobody opens it here.

WHAT HAPPENS TO IT (`suggest`). It is not added when the Brain already says all of it,
or when an open suggestion from the same place (source, name and place) does. An older
open one from the same place, with the same key and exactly the same fields but another
value, is closed (`superseded`): the page changed. One from anywhere else stays open and
the two are shown as differing (decision 5, ADR-010). "Older" is older than the call:
two values from one page in one call both wait, because the page itself disagrees. One
that was rejected is suggested again.
"""

import datetime
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import EntryKind, Source, block, line
from aibos_api.modules.brain.service import (
    TABLES,
    WRITERS,
    read_entries,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.proposals.entries import KEY_FIELDS, json_text, match_key
from aibos_api.modules.proposals.rules import KnownEntries, Suggested, id_of


class DateKind(StrEnum):
    """What `source_date` is: the document's own date, or the day it was read."""

    DOCUMENT = "document"
    READ = "read"


class Confidence(StrEnum):
    """A hint that is shown. No rule reads it."""

    HIGH = "high"
    CHECK = "check"


# Stated together or not at all (the rules are the models' own).
_TOGETHER: dict[EntryKind, tuple[str, ...]] = {
    EntryKind.SERVICE: ("price_kind", "price_amount"),
    EntryKind.HOURS: (
        "is_closed",
        "opens_at",
        "closes_at",
        "break_starts_at",
        "break_ends_at",
    ),
}
# What a whole entry needs besides its key. A value that stands in for one the source
# does not state, so that the model can check the others; it is never kept.
_STAND_INS: dict[EntryKind, dict[str, Any]] = {
    EntryKind.LOCATION: {"city": "x"},
    EntryKind.HOURS: {"is_closed": True},
    EntryKind.POLICY: {"statement": "x"},
    EntryKind.FAQ: {"answer": "x"},
}


def stated_fields(kind: EntryKind, given: Mapping[str, Any]) -> dict[str, Any]:
    """The fields the source states, checked and cleaned, in their JSON form. Also what
    the owner's path reads from a fact the owner said (`owner.say_facts`, T203). Raises
    `ValidationError` or `ValueError`, naming fields and never values."""
    data = TABLES[kind].data
    # A null of a known field is "not stated". An unknown field is for the model to
    # refuse.
    stated = {
        name: v
        for name, v in given.items()
        if v is not None or name not in data.model_fields
    }
    group = _TOGETHER.get(kind, ())
    if not any(name in stated for name in group):
        group = ()
    stand_ins = {} if group else _STAND_INS.get(kind, {})
    whole = data.model_validate({**stand_ins, **stated})
    names = {*stated, *group}
    # A name on its own says something only where it can be a whole entry.
    if not names - set(KEY_FIELDS[kind]) and (stand_ins or not names):
        raise ValueError("must state something besides what names the entry")
    return whole.model_dump(mode="json", include=names)


class Suggestion(BaseModel):
    """One suggested fact and where it was found (see the module docstring).

    `Suggestion(kind="service", fields={"name": "תספורת", "price_kind": "fixed",
    "price_amount": "140"}, source="website", source_name="dana-salon.example",
    source_place="https://dana-salon.example/prices", quote="תספורת 140 ש״ח",
    source_date=date(2026, 12, 4), source_date_kind="read", confidence="high")`.

    A refused one is a `ValidationError` that names the field and never the value."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    kind: EntryKind
    fields: dict[str, Any]
    source: Literal[Source.WEBSITE, Source.FILE, Source.INTERVIEW]
    source_name: Annotated[StrictStr, line(300)] | None = None
    source_place: Annotated[StrictStr, line(2000)] | None = None
    quote: Annotated[StrictStr, block(2000)] | None = None
    source_date: (
        Annotated[
            datetime.date,
            Field(ge=datetime.date(2000, 1, 1), le=datetime.date(2100, 12, 31)),
        ]
        | None
    ) = None
    source_date_kind: DateKind | None = None
    confidence: Confidence | None = None

    @field_validator("fields")
    @classmethod
    def _only_what_is_stated(
        cls, value: dict[str, Any], info: ValidationInfo
    ) -> dict[str, Any]:
        kind = info.data.get("kind")  # absent when it was refused itself
        return value if kind is None else stated_fields(kind, value)

    @model_validator(mode="after")
    def _a_date_says_what_it_is(self) -> Self:
        if (self.source_date is None) != (self.source_date_kind is None):
            raise ValueError("source_date and source_date_kind go together")
        return self

    @property
    def place(self) -> tuple[str, str | None, str | None]:
        return self.source.value, self.source_name, self.source_place


@dataclass(frozen=True)
class SuggestResult:
    """What `suggest` did, in the order given: every suggestion is in one of `added`,
    `waiting` and `known`."""

    added: list[uuid.UUID]  # the new suggestions
    waiting: list[uuid.UUID]  # for each that was already waiting, the open one
    known: int  # how many the Brain already says
    superseded: list[uuid.UUID]  # the older ones that `added` closed


@dataclass(frozen=True)
class _Open:
    """An open suggestion and where it is from. `new` is one of this call."""

    suggested: Suggested
    place: tuple[str, str | None, str | None]
    new: bool


_INSERT = text(
    "insert into public.proposals (business_id, id, kind, entry_id, status, source, "
    "suggested, match_key, source_name, source_place, quote, source_date, "
    "source_date_kind, confidence, created_by) "
    "values (:business_id, :id, :kind, :entry_id, 'proposed', :source, "
    "cast(:suggested as jsonb), :match_key, :source_name, :source_place, :quote, "
    ":source_date, :source_date_kind, :confidence, :created_by)"
)


async def suggest(
    session: AsyncSession, business_id: uuid.UUID, suggestions: Sequence[Suggestion]
) -> SuggestResult:
    """Add what is new among `suggestions` (see the module docstring), with one audit
    event for each one added or closed. All of it or nothing: one savepoint.

    It takes the Brain's write lock until the caller's transaction ends, so a job calls
    it last, in a short transaction of its own: an owner's save waits for it.

    WHO MAY. In a user's session (the role `authenticated`) the owner and an
    administrator: a stranger gets `not_found`, another role `forbidden`. Any other
    session is a job's, which has no user: then nothing here asks for one, and only the
    grants and policies decide. THE JOB'S MIGRATION (T206, `20261206100000`) brings, for
    `aibos_job`:
    - SELECT on the seven Brain tables and on `proposals`
    - INSERT of the columns `business_id, id, kind, entry_id, source, suggested,
      match_key, source_name, source_place, quote, source_date, source_date_kind,
      confidence, note`, with a policy that demands source `file` or `website`, status
      `proposed` (the default: `status` is not a granted column) and no `created_by`,
      `decided_by`, `before` or `after`
    - UPDATE of `status` and `decided_at` only, with a policy that reaches only an open
      suggestion from `file` or `website` and demands the new status `superseded`
      with no `decided_by` (not a granted column). A person's decision, an owner's
      row, the interview's suggestions and a closed one are out of its reach.
    So a job's call names neither `status` nor `created_by` in its INSERT, and sets no
    `decided_by` in its supersede UPDATE (step 3 builds that statement for a job). Still
    to come with the extraction: an audit event without a user, and the cap on how many
    suggestions may be open."""
    user = None
    if await session.scalar(text("select current_user::text")) == "authenticated":
        user = (await require_role(session, business_id, WRITERS)).user_id
    await take_write_lock(session, business_id)
    kinds = sorted({one.kind for one in suggestions})
    known = KnownEntries(
        {kind: await read_entries(session, business_id, kind) for kind in kinds}
    )
    open_ones = await _open_ones(session, business_id, kinds)
    already_known = 0
    already_waiting: list[uuid.UUID] = []
    rows: list[dict[str, Any]] = []
    closed: dict[uuid.UUID, _Open] = {}
    for one in suggestions:
        suggested = Suggested(
            id=uuid.uuid4(),
            kind=one.kind,
            entry_id=None,
            match_key=match_key(one.kind, one.fields),
            fields=one.fields,
        )
        if known.says(suggested):
            already_known += 1
            continue
        same_place = [
            other
            for other in open_ones
            if other.place == one.place
            and (other.suggested.kind, other.suggested.match_key)
            == (suggested.kind, suggested.match_key)
        ]
        said = next((o for o in same_place if _says(o.suggested, suggested)), None)
        if said is not None:
            already_waiting.append(said.suggested.id)
            continue
        for other in same_place:
            if not other.new and other.suggested.changes.keys() == (
                suggested.changes.keys()
            ):
                closed[other.suggested.id] = other
                open_ones.remove(other)
        open_ones.append(_Open(suggested, one.place, new=True))
        rows.append(
            {
                "business_id": business_id,
                "id": suggested.id,
                "kind": one.kind.value,
                "entry_id": id_of(known.target(suggested).entry),
                "source": one.source.value,
                "suggested": json_text(one.fields),
                "match_key": suggested.match_key,
                "source_name": one.source_name,
                "source_place": one.source_place,
                "quote": one.quote,
                "source_date": one.source_date,
                "source_date_kind": one.source_date_kind,
                "confidence": one.confidence,
                "created_by": user,
            }
        )
    async with session.begin_nested():
        if closed:
            await session.execute(
                text(
                    "update public.proposals set status = 'superseded', "
                    "decided_by = :user, decided_at = clock_timestamp() "
                    "where business_id = :business_id and id = any(:ids)"
                ),
                {"user": user, "business_id": business_id, "ids": list(closed)},
            )
        if rows:
            await session.execute(_INSERT, rows)
        for action, of in (
            (
                AuditAction.PROPOSAL_SUPERSEDED,
                [(i, o.suggested.kind.value, o.place[0]) for i, o in closed.items()],
            ),
            (
                AuditAction.PROPOSAL_SUGGESTED,
                [(row["id"], row["kind"], row["source"]) for row in rows],
            ),
        ):
            for proposal_id, kind, source in of:
                await record(
                    session,
                    business_id=business_id,
                    action=action,
                    target_type=AuditTarget.PROPOSAL,
                    target_id=proposal_id,
                    payload={"kind": kind, "source": source},
                )
    return SuggestResult(
        added=[row["id"] for row in rows],
        waiting=already_waiting,
        known=already_known,
        superseded=list(closed),
    )


def _says(other: Suggested, one: Suggested) -> bool:
    """`other` already states everything `one` does."""
    theirs = other.changes
    return all(name in theirs and theirs[name] == v for name, v in one.changes.items())


async def _open_ones(
    session: AsyncSession, business_id: uuid.UUID, kinds: Sequence[EntryKind]
) -> list[_Open]:
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, suggested, source, source_name, "
            "source_place from public.proposals "
            "where business_id = :business_id and status = 'proposed' "
            "and kind = any(:kinds) order by created_at, id"
        ),
        {"business_id": business_id, "kinds": [kind.value for kind in kinds]},
    )
    return [
        _Open(
            Suggested(
                id=row["id"],
                kind=EntryKind(row["kind"]),
                entry_id=row["entry_id"],
                match_key=row["match_key"],
                fields=row["suggested"],
            ),
            (row["source"], row["source_name"], row["source_place"]),
            new=False,
        )
        for row in result.mappings().all()
    ]
