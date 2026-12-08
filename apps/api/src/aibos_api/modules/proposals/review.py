"""A person decides what was suggested: read, approve, approve edited, reject, in bulk.

AN EXTRACTED FACT REACHES THE BRAIN ONLY HERE, and only because an owner or an
administrator said so: `sources` and the worker cannot import this file (the contract
`owner-path`; T201 decision 7). Every function takes the user's session
(`UserSessionDep`) and never opens or commits one. Any member reads. A decision begins
with `begin_write` (the role, then the Brain's write lock: a stranger gets `not_found`,
another role `forbidden`) and reads the suggestion and the Brain again under the lock.

AN APPROVAL writes the Brain row, its `brain_entry.*` event, the suggestion (`entry_id`,
`before`, `after`, who and when) and `proposal.approved` in one savepoint: all or
nothing. What it would do is `rules.foresee`, the same function the read shows.

- The row's source is the suggestion's when it is applied as suggested, `owner` when the
  person edited it. An "edit" that says exactly what approving as it is would have done
  is not one. The suggestion itself is never changed: its source, fields and quote stay.
- Approving what the Brain already says writes nothing to the row, which keeps its
  source: `before` and `after` are the same entry.
- The caller sends what it was shown: the entry's `updated_at`, or None when there was
  no entry. Anything else now is `ProposalChanged` and nothing is written.

IN BULK there is no such check, because what may go in bulk replaces no known value:
each one is looked at again under the lock, after the ones before it were applied. One
that may not go (a `BulkBlock`, the Brain's own refusal, already decided) stays as it is
with its reason, and the others are approved. An id that is not a suggestion of this
business refuses the whole call. Which suggestions differ is settled before any is
applied: of two that differ neither goes.

A suggestion that was decided stays decided; approvals and rejections have no undo.
"""

import datetime
import hashlib
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.coverage import OpenSuggestion
from aibos_api.modules.brain.models import (
    Entry,
    EntryData,
    EntryKind,
    ServiceData,
    Source,
)
from aibos_api.modules.brain.service import (
    READERS,
    TABLES,
    DuplicateEntry,
    EntryLimitReached,
    read_entries,
)
from aibos_api.modules.brain.writes import (
    Change,
    begin_write,
    insert_entry,
    replace_entry,
)
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.proposals.amounts import price_mismatch
from aibos_api.modules.proposals.entries import (
    KEY_FIELDS,
    entry_from,
    entry_json,
    json_text,
    match_key,
    same_entry,
)
from aibos_api.modules.proposals.rules import (
    BulkBlock,
    Foreseen,
    KnownEntries,
    Suggested,
    disagreements,
    duplicates,
    foresee,
    id_of,
    lines,
    similar_names,
)
from aibos_api.modules.proposals.schemas import (
    BulkAnswer,
    NotApproved,
    NotApprovedReason,
    ProposalsView,
)

# The most suggestions one settle names besides the one it starts from: a set is a
# handful (a key holds five open suggestions at most; a near name adds a few).
SETTLE_MAX = 50
# The kinds a person can say "this is the same one" of: the ones with a near name.
LINKABLE = (EntryKind.SERVICE, EntryKind.EMPLOYEE)

# The most suggestions one read gives (`more` says there are others): deciding some
# shows the rest. A cap on how many may be open is T206's.
WAITING_MAX = 200
CHANGES_MAX = 5
# No save changes more entries than this: all twelve policies (a week is seven).
_CHANGE_ROWS_MAX = 12


class ProposalDecided(AppError):
    """Approved, rejected or closed before this call: the detail's `type` says which."""

    def __init__(self, status: str) -> None:
        message = "The suggestion was already decided."
        super().__init__(
            ErrorCode.PROPOSAL_DECIDED,
            409,
            message,
            details=[ErrorDetail(loc=[], msg=message, type=status)],
        )


class ProposalChanged(AppError):
    """The entry is not the one the caller was shown any more."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.PROPOSAL_CHANGED,
            409,
            "The entry changed since the suggestion was shown.",
        )


class ProposalIncomplete(AppError):
    """As it is, it is not a whole entry: it can only be approved edited."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.PROPOSAL_INCOMPLETE,
            409,
            "The suggestion is not a whole entry. Edit it to approve it.",
        )


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "Not found.")


# --- reading --------------------------------------------------------------------------

_FOUND = (
    "source, source_name, source_place, quote, source_date, source_date_kind, "
    "confidence, suggested"
)


def _found(row: RowMapping) -> dict[str, Any]:
    return {name: row[name] for name in _FOUND.split(", ")}


def _suggested(row: RowMapping) -> Suggested:
    return Suggested(
        id=row["id"],
        kind=EntryKind(row["kind"]),
        entry_id=row["entry_id"],
        match_key=row["match_key"],
        fields=row["suggested"],
    )


async def _known(
    session: AsyncSession, business_id: uuid.UUID, kinds: Iterable[EntryKind]
) -> KnownEntries:
    return KnownEntries(
        {kind: await read_entries(session, business_id, kind) for kind in kinds}
    )


async def count_waiting(session: AsyncSession, business_id: uuid.UUID) -> int:
    """How many lines wait for a decision: a set of duplicates counts once (T209). Any
    member."""
    await require_role(session, business_id, READERS)
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, suggested from public.proposals "
            "where business_id = :business_id and status = 'proposed' "
            "order by created_at, id"
        ),
        {"business_id": business_id},
    )
    waiting = [_suggested(row) for row in result.mappings().all()]
    if not waiting:
        return 0
    known = await _known(session, business_id, sorted({one.kind for one in waiting}))
    return lines(duplicates(known, waiting))


async def open_suggestions(
    session: AsyncSession, business_id: uuid.UUID
) -> list[OpenSuggestion]:
    """The waiting suggestions as coverage reads them (T203): the kind, the entry each
    is about now (found live, as an approval would find it; None for a new one or a
    one-row kind) and the fields it states. Any member."""
    await require_role(session, business_id, READERS)
    known = await _known(session, business_id, TABLES)
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, suggested from public.proposals "
            "where business_id = :business_id and status = 'proposed' "
            "order by created_at, id"
        ),
        {"business_id": business_id},
    )
    found = []
    for row in result.mappings().all():
        suggested = _suggested(row)
        entry = known.target(suggested).entry
        found.append(OpenSuggestion(suggested.kind, id_of(entry), suggested.fields))
    return found


async def read_proposals(
    session: AsyncSession, business_id: uuid.UUID
) -> ProposalsView:
    """What waits (with what approving it would do now), where the entries of the Brain
    came from, and the last changes a person made. Any member.

    The number of statements is fixed. Each is its own look at the database, so a
    decision that commits between two of them can show in one part and not in another:
    an approval checks everything again. The waiting are in the order of kind and key,
    so suggestions about one entry are neighbours. When there are `more` than
    `WAITING_MAX`, the last ones listed may not show a difference with one that is
    not."""
    await require_role(session, business_id, READERS)
    known = await _known(session, business_id, TABLES)
    result = await session.execute(
        text(
            f"select id, kind, entry_id, match_key, created_at, note, {_FOUND} "
            "from public.proposals "
            "where business_id = :business_id and status = 'proposed' "
            "order by kind, match_key, created_at, id limit :limit"
        ),
        {"business_id": business_id, "limit": WAITING_MAX + 1},
    )
    rows = result.mappings().all()
    listed = [(row, _suggested(row)) for row in rows[:WAITING_MAX]]
    shown = [suggested for _, suggested in listed]
    differ = disagreements(known, shown)
    same = duplicates(known, shown)
    near = similar_names(known, shown)
    waiting = []
    for row, suggested in listed:
        now = foresee(known, suggested)
        blocks = _blocks(now, bool(differ[suggested.id]), bool(near[suggested.id]))
        waiting.append(
            {
                **_found(row),
                "id": suggested.id,
                "kind": suggested.kind,
                "entry_id": id_of(now.entry),
                "note": row["note"],
                "before": None if now.entry is None else entry_json(now.entry),
                "after": None
                if now.result is None
                else now.result.model_dump(mode="json"),
                "blocks": blocks,
                "disagrees_with": differ[suggested.id],
                "same_as": same[suggested.id],
                "similar": [asdict(one) for one in near[suggested.id]],
                "created_at": row["created_at"],
                **_warning(now),
            }
        )
    return ProposalsView.model_validate(
        {
            "waiting": waiting,
            "more": len(rows) > WAITING_MAX,
            "origins": await _origins(session, business_id, known),
            "changes": await _last_changes(session, business_id, known),
        },
        context={"stored": True},
    )


def _blocks(now: Foreseen, differs: bool, near: bool) -> list[BulkBlock]:
    found = {
        *now.blocks,
        *([BulkBlock.SUGGESTIONS_DIFFER] if differs else []),
        *([BulkBlock.SIMILAR_NAME] if near else []),
    }
    return [block for block in BulkBlock if block in found]


def _warning(now: Foreseen) -> dict[str, Any]:
    """Only a service has one: its description names an amount that is not its price."""
    if not isinstance(now.result, ServiceData):
        return {}
    found = price_mismatch(
        now.result.description, now.result.price_kind, now.result.price_amount
    )
    return {"price_warning": None if found is None else asdict(found)}


async def _origins(
    session: AsyncSession, business_id: uuid.UUID, known: KnownEntries
) -> list[dict[str, Any]]:
    """For each entry of the Brain, the last approved suggestion that changed it. One
    that found the Brain already saying it changed nothing, so it is no origin. An entry
    that was deleted and typed in again is another entry, with no origin; one that an
    undo brought back is the same one."""
    result = await session.execute(
        text(
            "select distinct on (kind, entry_id) id, kind, entry_id, decided_at, "
            f"{_FOUND} from public.proposals "
            "where business_id = :business_id and status = 'approved' "
            "and source <> 'owner' and before is distinct from after "
            "and (entry_id is null or entry_id = any(:ids)) "
            "order by kind, entry_id, decided_at desc, id"
        ),
        {"business_id": business_id, "ids": known.ids()},
    )
    origins = []
    for row in result.mappings().all():
        entry = known.entry(EntryKind(row["kind"]), row["entry_id"])
        if entry is None:
            continue
        origins.append(
            {
                **_found(row),
                "kind": row["kind"],
                "entry_id": row["entry_id"],
                "proposal_id": row["id"],
                "edited": entry.source is Source.OWNER,
                "approved_at": row["decided_at"],
            }
        )
    return origins


async def _last_changes(
    session: AsyncSession, business_id: uuid.UUID, known: KnownEntries
) -> list[dict[str, Any]]:
    """The last `CHANGES_MAX` saves that were not undone, newest first. The rows of one
    save follow each other in time, because saves take turns (`begin_write`), so the
    newest rows hold them whole."""
    result = await session.execute(
        text(
            "select change_id, kind, entry_id, before, after, created_by, created_at "
            "from public.proposals where business_id = :business_id "
            "and source = 'owner' and status = 'approved' "
            "order by created_at desc, id limit :limit"
        ),
        {"business_id": business_id, "limit": CHANGES_MAX * _CHANGE_ROWS_MAX},
    )
    changes: dict[uuid.UUID, dict[str, Any]] = {}
    for row in result.mappings().all():
        if row["change_id"] not in changes and len(changes) == CHANGES_MAX:
            break
        kind, entry_id = EntryKind(row["kind"]), row["entry_id"]
        change = changes.setdefault(
            row["change_id"],
            {
                "change_id": row["change_id"],
                "kind": kind,
                "entries": [],
                "changed_by": row["created_by"],
                "changed_at": row["created_at"],
                "undoable": True,
            },
        )
        before, after = row["before"], row["after"]
        stated = after or before
        what = "added" if before is None else "deleted" if after is None else "changed"
        change["entries"].insert(
            0,
            {
                "entry_id": entry_id,
                "what": what,
                **{name: stated.get(name) for name in KEY_FIELDS[kind]},
            },
        )
        if not same_entry(known.entry(kind, entry_id), entry_from(kind, after)):
            change["undoable"] = False
    return list(changes.values())


# --- deciding -------------------------------------------------------------------------


async def _open_one(
    session: AsyncSession,
    business_id: uuid.UUID,
    proposal_id: uuid.UUID,
    kind: EntryKind | None = None,
) -> RowMapping:
    """An undecided suggestion (of `kind`, when one is given). An owner's change is not
    a suggestion: `not_found`."""
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, status, source, suggested "
            "from public.proposals where business_id = :business_id "
            "and id = :id and source <> 'owner'"
        ),
        {"business_id": business_id, "id": proposal_id},
    )
    row = result.mappings().one_or_none()
    if row is None or (kind is not None and row["kind"] != kind.value):
        raise _not_found()
    if row["status"] != "proposed":
        raise ProposalDecided(row["status"])
    return row


@dataclass(frozen=True)
class Shown:
    """What a caller that rejects was shown: the `updated_at` of the entry (None: it was
    shown none). Sent, it is checked as an approval's is."""

    updated_at: datetime.datetime | None


async def _others(
    session: AsyncSession,
    business_id: uuid.UUID,
    chosen: uuid.UUID,
    kind: EntryKind,
    ids: Iterable[uuid.UUID],
) -> list[RowMapping]:
    """The other suggestions of the set a person was shown, oldest first, each open and
    of `kind`, none of them `chosen`. `not_found` when one is no suggestion of this
    business or of another kind; `ProposalDecided` when one is decided. Nothing is read
    that the person named and that is not theirs: a foreign id is as missing as a
    random one."""
    named = [one for one in dict.fromkeys(ids) if one != chosen]
    if not named:
        return []
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, status, source, suggested "
            "from public.proposals where business_id = :business_id "
            "and id = any(:ids) and source <> 'owner' order by created_at, id"
        ),
        {"business_id": business_id, "ids": named},
    )
    rows = list(result.mappings().all())
    if len(rows) != len(named) or any(row["kind"] != kind.value for row in rows):
        raise _not_found()
    for row in rows:
        if row["status"] != "proposed":
            raise ProposalDecided(row["status"])
    return rows


def _in_the_set(
    known: KnownEntries, chosen: Suggested, others: Sequence[RowMapping]
) -> None:
    """Each of `others` is about what `chosen` is about: the same stored key, or the
    same entry now. A person was shown a set of those (a conflict card, a line of
    duplicates); an id that is not one is a page that no longer says what is true, and a
    request
    cannot use a settle to close any suggestion of the business: `ProposalChanged`,
    nothing written."""
    entry = id_of(known.target(chosen).entry)
    for row in others:
        then = _suggested(row)
        about = then.match_key == chosen.match_key or (
            entry is not None and id_of(known.target(then).entry) == entry
        )
        if not about:
            raise ProposalChanged


async def approve(
    session: AsyncSession,
    business_id: uuid.UUID,
    proposal_id: uuid.UUID,
    seen: datetime.datetime | None,
    edited: EntryData | None = None,
    settle: Sequence[uuid.UUID] = (),
) -> None:
    """Apply one suggestion: as it is, or the whole entry `edited`, which may rename.

    `seen` is the `updated_at` of the entry the caller was shown, None when it was shown
    none. `not_found`: no such suggestion here, or not one of `edited`'s kind.
    `ProposalDecided`, `ProposalChanged`, `ProposalIncomplete` (not when edited),
    `DuplicateEntry` and `EntryLimitReached`: nothing was written.

    `settle` is the other suggestions of the set the person was shown (T209), and it is
    one transaction with the approval: each is approved with no change when the entry
    now says all of it, else rejected, and each has its event naming this one
    (`chosen`). Only those named are touched: one that arrived after the page was drawn
    stays open."""
    await begin_write(session, business_id)
    kind = None if edited is None else _kind_of(edited)
    row = await _open_one(session, business_id, proposal_id, kind)
    suggested = _suggested(row)
    others = await _others(session, business_id, proposal_id, suggested.kind, settle)
    known = await _known(session, business_id, [suggested.kind])
    _in_the_set(known, suggested, others)
    now = foresee(known, suggested)
    if seen != (None if now.entry is None else now.entry.updated_at):
        raise ProposalChanged
    data = edited or now.result
    if data is None:
        raise ProposalIncomplete
    as_suggested = now.result is not None and data.model_dump() == (
        now.result.model_dump()
    )
    source = Source(row["source"]) if as_suggested else Source.OWNER
    chosen = str(proposal_id) if others else None
    async with session.begin_nested():
        change = await _apply(session, business_id, now.entry, data, source)
        approved = [
            _Approved(
                proposal_id,
                row["source"],
                change,
                edited=not as_suggested,
                chosen=chosen,
            )
        ]
        rejected: list[RowMapping] = []
        if change.after is not None:
            known.put(suggested.kind, change.after, also_key=suggested.match_key)
        for other in others:
            then = _suggested(other)
            found = foresee(known, then)
            if (
                found.entry is not None
                and found.result is not None
                and known.says(then)
            ):
                same = await _apply(
                    session,
                    business_id,
                    found.entry,
                    found.result,
                    Source(other["source"]),
                )
                approved.append(
                    _Approved(other["id"], other["source"], same, False, chosen)
                )
            else:
                rejected.append(other)
        await _record_approved(session, business_id, approved)
        await _record_rejected(session, business_id, rejected, chosen)


def _kind_of(data: EntryData) -> EntryKind:
    return next(kind for kind, spec in TABLES.items() if spec.data is type(data))


async def reject(
    session: AsyncSession,
    business_id: uuid.UUID,
    proposal_id: uuid.UUID,
    settle: Sequence[uuid.UUID] = (),
    shown: Shown | None = None,
) -> None:
    """Close one suggestion. `not_found` and `ProposalDecided` as `approve`.

    With `settle` it closes the whole set the person was shown, in one transaction:
    "keep what is in the Brain" (T209), or a line of duplicates rejected. `shown`, when
    sent, is what the person saw of the entry: `ProposalChanged` when it is not that
    any more. Each event says `chosen: none`."""
    await begin_write(session, business_id)
    row = await _open_one(session, business_id, proposal_id)
    others = await _others(
        session, business_id, proposal_id, EntryKind(row["kind"]), settle
    )
    if shown is not None or others:
        known = await _known(session, business_id, [EntryKind(row["kind"])])
        _in_the_set(known, _suggested(row), others)
        entry = foresee(known, _suggested(row)).entry
        if shown is not None and shown.updated_at != (
            None if entry is None else entry.updated_at
        ):
            raise ProposalChanged
    async with session.begin_nested():
        await _record_rejected(
            session, business_id, [row, *others], "none" if others else None
        )


async def _record_rejected(
    session: AsyncSession,
    business_id: uuid.UUID,
    rows: Sequence[RowMapping],
    chosen: str | None,
) -> None:
    """The person closes each of `rows`; `chosen` is who was picked instead, if the
    rejection is part of a settle."""
    for row in rows:
        await session.execute(
            text(
                "update public.proposals set status = 'rejected', "
                "decided_by = (select auth.uid()), decided_at = clock_timestamp() "
                "where business_id = :business_id and id = :id"
            ),
            {"business_id": business_id, "id": row["id"]},
        )
        await record(
            session,
            business_id=business_id,
            action=AuditAction.PROPOSAL_REJECTED,
            target_type=AuditTarget.PROPOSAL,
            target_id=row["id"],
            payload={
                "kind": row["kind"],
                "source": row["source"],
                **({} if chosen is None else {"chosen": chosen}),
            },
        )


async def link(
    session: AsyncSession,
    business_id: uuid.UUID,
    proposal_id: uuid.UUID,
    entry_id: uuid.UUID | None,
    other_id: uuid.UUID | None,
    also: Sequence[uuid.UUID] = (),
) -> None:
    """A person says this suggestion is the same service or employee as an entry of the
    Brain (`entry_id`) or as another suggestion (`other_id`): it takes that one's entry
    and key, so it is compared as if it had that name (a conflict, a duplicate, or
    already said). An approval still never renames (ADR-024 decision 10). Nothing else
    changes; "not the same" stores nothing.

    `also` is the rest of its line: the suggestions that say the same thing, which the
    person was shown as one line and answers for as one. They move together, in one
    transaction, each with its event.

    `not_found`: no such suggestion, or the entry or the other suggestion is not of its
    kind in this business. `ProposalDecided`: one of them, or the other one, is decided.
    A kind that has no near name, itself, or a suggestion that already has an entry of
    its own name: `validation_error`. An id of `also` that is not about what the first
    one is about: `ProposalChanged`. Nothing was written."""
    await begin_write(session, business_id)
    row = await _open_one(session, business_id, proposal_id)
    kind = EntryKind(row["kind"])
    if kind not in LINKABLE or other_id == proposal_id or other_id in also:
        raise _not_linkable()
    moved = [
        row,
        *await _others(session, business_id, proposal_id, kind, also),
    ]
    known = await _known(session, business_id, [kind])
    _in_the_set(known, _suggested(row), moved[1:])
    for one in moved:
        target = known.target(_suggested(one))
        if target.entry is not None or target.candidates:
            raise _not_linkable("It already has an entry of its own name.")
    if entry_id is not None:
        entry = known.entry(kind, entry_id)
        if entry is None:
            raise _not_found()
        found, key, to = entry_id, match_key(kind, entry_json(entry)), "entry"
    else:
        if other_id is None:
            raise _not_linkable()
        other = await _open_one(session, business_id, other_id, kind)
        found, key, to = other["entry_id"], other["match_key"], "suggestion"
    async with session.begin_nested():
        for one in moved:
            await session.execute(
                text(
                    "update public.proposals set entry_id = :entry_id, "
                    "match_key = :key where business_id = :business_id "
                    "and id = :id and status = 'proposed'"
                ),
                {
                    "business_id": business_id,
                    "id": one["id"],
                    "entry_id": found,
                    "key": key,
                },
            )
            await record(
                session,
                business_id=business_id,
                action=AuditAction.PROPOSAL_LINKED,
                target_type=AuditTarget.PROPOSAL,
                target_id=one["id"],
                payload={
                    "kind": kind.value,
                    "to": to,
                    "target_id": str(entry_id or other_id),
                    "from_entry_id": None
                    if one["entry_id"] is None
                    else str(one["entry_id"]),
                    "from_match_key": _digest(one["match_key"]),
                },
            )


def _digest(key: str | None) -> str | None:
    """The audit holds codes, never a name: the key a suggestion had before a link is
    its SHA-256 digest (16 hex digits), enough to tell it from another key."""
    if key is None:
        return None
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _not_linkable(
    message: str = "Only a service or an employee suggestion can be linked.",
) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        422,
        message,
        details=[ErrorDetail(loc=["body"], msg=message, type="not_linkable")],
    )


async def approve_many(
    session: AsyncSession, business_id: uuid.UUID, proposal_ids: Sequence[uuid.UUID]
) -> BulkAnswer:
    """Approve as they are all of `proposal_ids` that may go together (see the module
    docstring), oldest first. An id given twice counts once. `not_found`, and nothing
    written, when one of them is not a suggestion of this business."""
    await begin_write(session, business_id)
    ids = list(dict.fromkeys(proposal_ids))
    result = await session.execute(
        text(
            "select id, kind, entry_id, match_key, status, source, suggested "
            "from public.proposals "
            "where business_id = :business_id and source <> 'owner' "
            "and (id = any(:ids) or (status = 'proposed' and kind in ("
            "select kind from public.proposals "
            "where business_id = :business_id and id = any(:ids)))) "
            "order by created_at, id"
        ),
        {"business_id": business_id, "ids": ids},
    )
    rows = {row["id"]: row for row in result.mappings().all()}
    if not rows.keys() >= set(ids):
        raise _not_found()
    waiting = {
        one: _suggested(row) for one, row in rows.items() if row["status"] == "proposed"
    }
    known = await _known(
        session, business_id, sorted({one.kind for one in waiting.values()})
    )
    differ = disagreements(known, list(waiting.values()))
    near = similar_names(known, list(waiting.values()))
    reasons = dict.fromkeys(ids, NotApprovedReason.DECIDED)
    applied: list[_Approved] = []
    asked = set(ids)
    async with session.begin_nested():
        for one, suggested in waiting.items():
            if one not in asked:
                continue
            now = foresee(known, suggested)
            blocks = _blocks(now, bool(differ[one]), bool(near[one]))
            if blocks or now.result is None:
                reasons[one] = NotApprovedReason(blocks[0].value)
                continue
            source = rows[one]["source"]
            try:
                change = await _apply(
                    session, business_id, now.entry, now.result, Source(source)
                )
            except (DuplicateEntry, EntryLimitReached) as refusal:
                reasons[one] = NotApprovedReason(refusal.code.value)
                continue
            if change.after is not None:
                known.put(suggested.kind, change.after, also_key=suggested.match_key)
            del reasons[one]
            applied.append(_Approved(one, source, change, edited=False))
        await _record_approved(session, business_id, applied)
    return BulkAnswer(
        approved=[one.proposal_id for one in applied],
        not_approved=[NotApproved(id=i, reason=why) for i, why in reasons.items()],
    )


async def _apply(
    session: AsyncSession,
    business_id: uuid.UUID,
    entry: Entry | None,
    data: EntryData,
    source: Source,
) -> Change:
    if entry is None:
        return await insert_entry(session, business_id, data, source=source)
    change = await replace_entry(
        session, business_id, data, source=source, entry_id=id_of(entry)
    )
    if change is None:
        raise RuntimeError("the entry went away under the write lock")
    return change


@dataclass(frozen=True)
class _Approved:
    proposal_id: uuid.UUID
    source: str
    change: Change
    edited: bool
    chosen: str | None = None


async def _record_approved(
    session: AsyncSession, business_id: uuid.UUID, approved: Sequence[_Approved]
) -> None:
    """Never `source`, `suggested`, the quote or the key: what was suggested stays."""
    if not approved:
        return
    await session.execute(
        text(
            "update public.proposals set status = 'approved', entry_id = :entry_id, "
            "before = cast(:before as jsonb), after = cast(:after as jsonb), "
            "decided_by = (select auth.uid()), decided_at = clock_timestamp() "
            "where business_id = :business_id and id = :id"
        ),
        [
            {
                "business_id": business_id,
                "id": one.proposal_id,
                "entry_id": one.change.entry_id,
                "before": _stored(one.change.before),
                "after": _stored(one.change.after),
            }
            for one in approved
        ],
    )
    for one in approved:
        await record(
            session,
            business_id=business_id,
            action=AuditAction.PROPOSAL_APPROVED,
            target_type=AuditTarget.PROPOSAL,
            target_id=one.proposal_id,
            payload={
                "kind": one.change.kind.value,
                "source": one.source,
                "edited": one.edited,
                "changed": one.change.changed,
                **({} if one.chosen is None else {"chosen": one.chosen}),
            },
        )


def _stored(entry: Entry | None) -> str | None:
    return None if entry is None else json_text(entry_json(entry))
