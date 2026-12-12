"""Publish the Brain as an immutable snapshot, roll back to one, and read them.

Every function takes the user's session (`UserSessionDep`) and never opens or commits
one, so Row-Level Security applies and the caller's transaction is the unit of work
(ADR-017, ADR-019, ADR-022). Any member reads. Only the owner publishes and rolls back
(`forbidden` for the other roles); a caller who is not a member, or names a business
that does not exist, gets `not_found` from every function.

TWO PUBLISHES TAKE TURNS. `publish` and `rollback` of one business begin with the same
advisory lock (`take_publish_lock`; ADR-022 decision 7, and why `select ... for update`
cannot do it). The lock lasts until the caller's transaction ends, so a caller that
catches a refusal and carries on keeps it for the rest of its transaction. A second
publish waits for the first inside the user transaction's 3 s statement timeout. A wait
that long is cancelled by the server (SQLSTATE 57014, `OperationalError`), which
`core.db.is_database_unavailable` counts as unavailable, so a route answers
503 `database_unavailable` and nothing is written; this module does not catch it. After
the lock every statement sees what the other publish committed: with the same Brain the
second publish returns the first one's version, with a changed Brain it gets the next
number.

"NOTHING CHANGED" compares the new document's hash with the LIVE version's, not with
the newest one: after a rollback to v1 with a Brain equal to v2's, publishing creates
v3. A version number is `max + 1` and is never reused; a rollback moves the pointer
and changes no snapshot.

The snapshot, the pointer move and the audit event are one savepoint: a refused audit
write leaves no snapshot and no pointer move, even if the caller carries on. Audit
payloads hold versions, sizes and codes, never Brain text.

The Brain is read after the lock, table by table (`brain.service.read_brain`). An edit
committed in the middle of a publish may show in one table and not in another. That is
accepted: every row is an approved fact, so the snapshot holds only true facts, and the
next publish picks the edit up.

A refusal (`PublishRefused`) is a 409 with one detail per reason, and writes nothing.

THE OWNER PUBLISHES WHAT SHE SAW (T307). The draft is the compiled Brain, named by its
content hash and never stored. `publish_view` gives its hash, the gates (`gates.py`),
what changes from the live version (`changes.py`) and the history; `publish` takes the
hash the owner approved, compiles again under the lock and refuses (`draft_changed`)
when it is another, then checks the same gates again (one detail per failed gate), and
only then writes. `rollback` is never gated: it is the way back from a bad publish.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.coverage import coverage
from aibos_api.modules.brain.nones import read_nones
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity.businesses import Role, get_business, require_role
from aibos_api.modules.integrations.connections import connection_status
from aibos_api.modules.proposals.reads import read_waiting
from aibos_api.modules.snapshots.changes import Changes, diff_documents
from aibos_api.modules.snapshots.compiler import CompiledSnapshot, compile_document
from aibos_api.modules.snapshots.document import (
    SCHEMA_VERSION,
    BusinessFacts,
    SnapshotDocument,
    canonical_text,
    content_hash_of,
)
from aibos_api.modules.snapshots.gates import (
    GateInputs,
    GateResult,
    evaluate,
    failed,
)

PUBLISHERS = frozenset({Role.OWNER})
READERS = frozenset(Role)

_NOT_FOUND = "Not found."
HASH_PATTERN = r"^[0-9a-f]{64}$"
DRAFT_CHANGED = "draft_changed"


class _Model(BaseModel):
    # A refused value is salon text or a phone number: an error that reaches a log must
    # not carry it (the message names the field and the rule, never the input).
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class SnapshotSummary(_Model):
    """A snapshot without its document. `is_live` says whether the pointer is on it.
    `published_by_you` says whether the caller published it: another member's user id
    never leaves the API (T307)."""

    id: uuid.UUID
    version: int
    schema_version: int
    content_hash: str
    size_chars: int
    published_by_you: bool
    created_at: datetime
    is_live: bool


class Snapshot(SnapshotSummary):
    """A snapshot with its typed document, checked against its stored hash and size."""

    document: SnapshotDocument


class SnapshotVersion(_Model):
    """One entry of the version picker: the number, whether it is live and when it was
    published. No document, hash or user."""

    version: int
    is_live: bool
    published_at: datetime


class SnapshotVersions(_Model):
    """The newest versions first. `truncated` is True when older ones are left out (the
    live version is never left out)."""

    versions: list[SnapshotVersion]
    truncated: bool


class PublishResult(_Model):
    """`created` is False when nothing changed: `snapshot` is then the live version."""

    snapshot: SnapshotSummary
    created: bool


class RollbackResult(_Model):
    """`changed` is False when the version asked for was already live."""

    snapshot: SnapshotSummary
    changed: bool


class LiveSnapshot(_Model):
    """The live version without its document, or `None`: never published."""

    live: SnapshotSummary | None


class PublishRequest(_Model):
    """The hash of the draft the owner was shown (`PublishView.draft_hash`)."""

    approved_hash: str = Field(pattern=HASH_PATTERN)


class RollbackRequest(_Model):
    version: int = Field(ge=1, le=2_147_483_647)


class LiveVersion(_Model):
    """The live version as a person sees it: who is "you" or "another member"."""

    version: int
    published_at: datetime
    published_by_you: bool


class HistoryEntry(_Model):
    version: int
    is_live: bool
    published_at: datetime
    published_by_you: bool


class PublishView(_Model):
    """What the publish screen shows. `draft_hash` is the compiled Brain's content hash,
    and is what `publish` must be given. `unchanged` is True when the draft equals the
    live version (nothing to publish). `changes` is None before the first publish. The
    history is newest first, at most `MAX_LISTED_VERSIONS` and the live one."""

    draft_hash: str
    next_version: int
    live: LiveVersion | None
    unchanged: bool
    gates: list[GateResult]
    changes: Changes | None
    history: list[HistoryEntry]
    history_truncated: bool


class PublishRefused(AppError):
    """The draft cannot be published. One detail per reason, its `type` the code: a gate
    that failed (`GateId`, its `loc` the gate and the codes that stop it) or
    `draft_changed` (the hash approved is not the draft's any more). Nothing was
    written. The message holds codes only, never Brain text."""

    def __init__(self, details: list[ErrorDetail]) -> None:
        super().__init__(
            ErrorCode.PUBLISH_REFUSED,
            409,
            "Publish refused: " + ", ".join(d.type for d in details),
            details=details,
        )

    @classmethod
    def draft_changed(cls) -> "PublishRefused":
        return cls(
            [
                ErrorDetail(
                    loc=[],
                    msg="The draft changed since it was shown.",
                    type=DRAFT_CHANGED,
                )
            ]
        )

    @classmethod
    def gates(cls, results: list[GateResult]) -> "PublishRefused":
        return cls(
            [
                ErrorDetail(
                    loc=[r.id.value, *r.items],
                    msg="A release gate is not passed.",
                    type=r.id.value,
                )
                for r in results
            ]
        )


class SnapshotCorrupt(RuntimeError):
    """A stored snapshot does not match its own hash or size. Nothing in the API can
    cause it; it is read as a fault, never served."""


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, _NOT_FOUND)


async def take_publish_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Wait for the business's publish lock, then hold it until the transaction ends.
    The two-int key cannot clash with the job queue's one-int advisory locks."""
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('snapshots.publish'), hashtext(:b))"
        ),
        {"b": str(business_id)},
    )


_SUMMARY = (
    "s.id, s.version, s.schema_version, s.content_hash, s.size_chars, "
    "coalesce(s.published_by = (select auth.uid()), false) as published_by_you, "
    "s.created_at, (a.snapshot_id is not null) as is_live"
)
_FROM = (
    "from public.snapshots s left join public.active_snapshots a "
    "on a.business_id = s.business_id and a.snapshot_id = s.id "
)


async def _summary(
    session: AsyncSession, business_id: uuid.UUID, where: str, **params: Any
) -> SnapshotSummary | None:
    row = (
        (
            await session.execute(
                text(f"select {_SUMMARY} {_FROM} where s.business_id = :b and {where}"),
                {"b": business_id, **params},
            )
        )
        .mappings()
        .one_or_none()
    )
    return None if row is None else SnapshotSummary.model_validate(dict(row))


# The job principal cannot run `auth.uid()` (no USAGE on schema `auth`), and a job is
# nobody's "you": the same summary with that column false.
_JOB_SUMMARY = _SUMMARY.replace(
    "coalesce(s.published_by = (select auth.uid()), false)", "false"
)


async def _full(
    session: AsyncSession,
    business_id: uuid.UUID,
    where: str,
    *,
    summary: str = _SUMMARY,
    **params: Any,
) -> Snapshot | None:
    row = (
        (
            await session.execute(
                text(
                    f"select {summary}, s.document {_FROM} "
                    f"where s.business_id = :b and {where}"
                ),
                {"b": business_id, **params},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    stored = dict(row)
    # `jsonb` keeps neither key order nor spacing: the hash is of the parsed value in
    # its canonical form, as at publish.
    written = canonical_text(stored["document"])
    if (
        content_hash_of(written) != stored["content_hash"]
        or len(written) != stored["size_chars"]
    ):
        raise SnapshotCorrupt("A stored snapshot does not match its hash or size.")
    return Snapshot.model_validate(stored)


async def get_live_snapshot(
    session: AsyncSession, business_id: uuid.UUID
) -> Snapshot | None:
    """The live snapshot, or `None` when the business has never published."""
    await require_role(session, business_id, READERS)
    return await _full(session, business_id, "a.snapshot_id is not null")


async def get_live_snapshot_for_job(
    session: AsyncSession, business_id: uuid.UUID
) -> Snapshot | None:
    """`get_live_snapshot` for a session of the job principal (T315, ADR-032): the
    business is the job's own and Row-Level Security already shows it nothing else, so
    no membership is asked for (a job has none). Never call it with a user's session: it
    would skip the member check."""
    return await _full(
        session, business_id, "a.snapshot_id is not null", summary=_JOB_SUMMARY
    )


async def get_snapshot_for_job(
    session: AsyncSession, business_id: uuid.UUID, snapshot_id: uuid.UUID
) -> Snapshot:
    """`get_snapshot` for a job principal's session (`get_live_snapshot_for_job`)."""
    found = await _full(
        session, business_id, "s.id = :id", summary=_JOB_SUMMARY, id=snapshot_id
    )
    if found is None:
        raise _not_found()
    return found


async def get_live_summary(
    session: AsyncSession, business_id: uuid.UUID
) -> LiveSnapshot:
    """The live version without its document."""
    await require_role(session, business_id, READERS)
    return LiveSnapshot(
        live=await _summary(session, business_id, "a.snapshot_id is not null")
    )


async def get_snapshot(
    session: AsyncSession, business_id: uuid.UUID, snapshot_id: uuid.UUID
) -> Snapshot:
    """One snapshot of the business, live or not. `not_found` for an id that is nowhere
    or belongs to another business."""
    await require_role(session, business_id, READERS)
    found = await _full(session, business_id, "s.id = :id", id=snapshot_id)
    if found is None:
        raise _not_found()
    return found


async def list_snapshots(
    session: AsyncSession, business_id: uuid.UUID
) -> list[SnapshotSummary]:
    """Every version, newest first, without documents."""
    await require_role(session, business_id, READERS)
    result = await session.execute(
        text(
            f"select {_SUMMARY} {_FROM} "
            "where s.business_id = :b order by s.version desc"
        ),
        {"b": business_id},
    )
    return [SnapshotSummary.model_validate(dict(r)) for r in result.mappings().all()]


MAX_LISTED_VERSIONS = 50


class _Listed(Protocol):
    @property
    def is_live(self) -> bool: ...


def _keep[L: _Listed](newest_first: list[L], limit: int) -> list[L]:
    """The `limit` newest, and the live one even when it is older."""
    return [x for i, x in enumerate(newest_first) if i < limit or x.is_live]


def pick_versions(
    newest_first: list[SnapshotSummary], limit: int = MAX_LISTED_VERSIONS
) -> SnapshotVersions:
    """The `limit` newest versions, and the live one even when it is older (a rollback
    can leave the pointer far behind). Nothing else of a summary is kept."""
    kept = _keep(newest_first, limit)
    return SnapshotVersions(
        versions=[
            SnapshotVersion(
                version=s.version, is_live=s.is_live, published_at=s.created_at
            )
            for s in kept
        ],
        truncated=len(kept) < len(newest_first),
    )


async def list_versions(
    session: AsyncSession, business_id: uuid.UUID, limit: int = MAX_LISTED_VERSIONS
) -> SnapshotVersions:
    """What the playground's version picker shows, over `list_snapshots`. Any member."""
    return pick_versions(await list_snapshots(session, business_id), limit)


_MOVE_POINTER = (
    "insert into public.active_snapshots (business_id, snapshot_id) "
    "values (:b, :s) on conflict (business_id) do update set "
    "snapshot_id = excluded.snapshot_id, updated_by = (select auth.uid()), "
    "updated_at = now()"
)


@dataclass(frozen=True)
class _Draft:
    compiled: CompiledSnapshot
    gates: list[GateResult]


async def _draft(session: AsyncSession, business_id: uuid.UUID) -> _Draft:
    """The compiled Brain and every gate over it, from what the database says now. The
    view and the publish both call this, so they cannot differ."""
    view = await get_business(session, business_id)
    brain = await read_brain(session, business_id)
    compiled = compile_document(
        BusinessFacts(name=view.name, category=view.category, time_zone=view.time_zone),
        brain,
    )
    nones = await read_nones(session, business_id)
    waiting = await read_waiting(session, business_id)
    catalog = salon_catalog()
    found = coverage(
        brain, [n.for_coverage() for n in nones], waiting.suggestions, catalog
    )
    gates = evaluate(
        GateInputs(
            document=compiled.document,
            size_chars=compiled.size_chars,
            coverage=found,
            conflicts=waiting.conflicts,
            catalog=catalog,
            calendar=await connection_status(session, business_id),
        )
    )
    return _Draft(compiled, gates)


async def _history(
    session: AsyncSession, business_id: uuid.UUID
) -> tuple[list[HistoryEntry], bool, int]:
    """The versions newest first (the newest `MAX_LISTED_VERSIONS` and the live one),
    whether older ones were left out, and the highest version number (0: none)."""
    rows = (
        (
            await session.execute(
                text(
                    "select s.version, (a.snapshot_id is not null) as is_live, "
                    "s.created_at as published_at, "
                    "coalesce(s.published_by = (select auth.uid()), false) "
                    "as published_by_you "
                    f"{_FROM} where s.business_id = :b order by s.version desc"
                ),
                {"b": business_id},
            )
        )
        .mappings()
        .all()
    )
    entries = [HistoryEntry.model_validate(dict(r)) for r in rows]
    kept = _keep(entries, MAX_LISTED_VERSIONS)
    return kept, len(kept) < len(entries), max((e.version for e in entries), default=0)


async def publish_view(session: AsyncSession, business_id: uuid.UUID) -> PublishView:
    """What the owner is shown before publishing: the draft's hash, each gate, what
    changes from the live version, and the history. Any member (a stranger gets
    `not_found`); nothing is written and no lock is taken, so the answer is the draft at
    the moment of the read, which `publish` checks again."""
    await require_role(session, business_id, READERS)
    draft = await _draft(session, business_id)
    live = await _full(session, business_id, "a.snapshot_id is not null")
    history, truncated, newest = await _history(session, business_id)
    return PublishView(
        draft_hash=draft.compiled.content_hash,
        next_version=newest + 1,
        live=None
        if live is None
        else LiveVersion(
            version=live.version,
            published_at=live.created_at,
            published_by_you=next(h for h in history if h.is_live).published_by_you,
        ),
        unchanged=live is not None and live.content_hash == draft.compiled.content_hash,
        gates=draft.gates,
        changes=diff_documents(
            None if live is None else live.document.model_dump(mode="json"),
            draft.compiled.document.model_dump(mode="json"),
        ),
        history=history,
        history_truncated=truncated,
    )


async def publish(
    session: AsyncSession, business_id: uuid.UUID, approved_hash: str
) -> PublishResult:
    """Compile the Brain and, unless it equals the live version, store it as the next
    version, make it live and write `snapshot.published`.

    Owner only. `approved_hash` is the draft the owner was shown: compiled again under
    the lock, another hash is `PublishRefused` (`draft_changed`), and so is any gate
    that does not pass now (one detail per gate); nothing is written either way. The
    document that equals the live one is not published again: `created` is False and
    nothing is written."""
    await require_role(session, business_id, PUBLISHERS)
    await take_publish_lock(session, business_id)
    draft = await _draft(session, business_id)
    compiled = draft.compiled
    if compiled.content_hash != approved_hash:
        raise PublishRefused.draft_changed()
    if blocked := failed(draft.gates):
        raise PublishRefused.gates(blocked)
    live = await _summary(session, business_id, "a.snapshot_id is not null")
    if live is not None and live.content_hash == compiled.content_hash:
        return PublishResult(snapshot=live, created=False)
    async with session.begin_nested():
        snapshot_id, version = (
            await session.execute(
                text(
                    "insert into public.snapshots (business_id, version, "
                    "schema_version, document, content_hash, size_chars) values "
                    "(:b, (select coalesce(max(version), 0) + 1 from public.snapshots "
                    "where business_id = :b), :schema_version, "
                    "cast(:document as jsonb), :hash, :size) returning id, version"
                ),
                {
                    "b": business_id,
                    "schema_version": SCHEMA_VERSION,
                    "document": compiled.text,
                    "hash": compiled.content_hash,
                    "size": compiled.size_chars,
                },
            )
        ).one()
        await session.execute(text(_MOVE_POINTER), {"b": business_id, "s": snapshot_id})
        await record(
            session,
            business_id=business_id,
            action=AuditAction.SNAPSHOT_PUBLISHED,
            target_type=AuditTarget.SNAPSHOT,
            target_id=snapshot_id,
            payload={
                "version": version,
                "previous_version": None if live is None else live.version,
                "schema_version": SCHEMA_VERSION,
                "size_chars": compiled.size_chars,
            },
        )
    created = await _summary(session, business_id, "s.id = :id", id=snapshot_id)
    if created is None:  # the policy hid what was just written: never answer a guess
        raise RuntimeError("published snapshot is not visible to its publisher")
    return PublishResult(snapshot=created, created=True)


async def rollback(
    session: AsyncSession, business_id: uuid.UUID, version: int
) -> RollbackResult:
    """Make an earlier (or any existing) version live and write `snapshot.rolled_back`.

    Owner only. `not_found` for a version the business does not have. The version that
    is already live changes nothing and writes nothing. No snapshot row is touched; the
    next publish still takes `max + 1`."""
    await require_role(session, business_id, PUBLISHERS)
    await take_publish_lock(session, business_id)
    target = await _summary(session, business_id, "s.version = :v", v=version)
    if target is None:
        raise _not_found()
    if target.is_live:
        return RollbackResult(snapshot=target, changed=False)
    live = await _summary(session, business_id, "a.snapshot_id is not null")
    async with session.begin_nested():
        await session.execute(text(_MOVE_POINTER), {"b": business_id, "s": target.id})
        await record(
            session,
            business_id=business_id,
            action=AuditAction.SNAPSHOT_ROLLED_BACK,
            target_type=AuditTarget.SNAPSHOT,
            target_id=target.id,
            payload={
                "from_version": None if live is None else live.version,
                "to_version": target.version,
            },
        )
    return RollbackResult(
        snapshot=target.model_copy(update={"is_live": True}), changed=True
    )
