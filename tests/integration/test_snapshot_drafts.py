"""A stored draft and the readers that never show one (T306 step 1, ADR-036 decision 1):
`store_draft`, the filters of history, the picker, `list_snapshots`, the playground and
the next version number, the pinned read, and a simulation chat started on a draft by
the job principal. Criterion 3 of the brief. THROWAWAY ONLY (the T315 database with the
job role).
"""

import uuid
from collections.abc import AsyncIterator

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.business import business_scope
from aibos_api.modules.receptionist import (
    get_conversation,
    start_conversation,
    start_simulation_chat,
)
from aibos_api.modules.snapshots.service import (
    DraftNotReady,
    get_live_snapshot,
    get_live_summary,
    get_pinned_snapshot,
    get_snapshot,
    list_snapshots,
    list_versions,
    publish,
    publish_view,
    rollback,
    store_draft,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_brain import scope
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_snapshots import fill, set_price
from tests.support.publishable import READER, publish_draft, run_on_draft
from tests.support.throwaway_db import JobPrincipal

__all__ = ["built", "throwaway"]

pytestmark = pytest.mark.anyio


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The job scope's engine, on the worker login (T043)."""
    made = worker_engine(throwaway.settings, built[0], built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    """The owner's sessions, on the API login."""
    made = create_engine(throwaway.settings)
    try:
        yield create_session_factory(made)
    finally:
        await made.dispose()


def rows(target: Target, business: uuid.UUID) -> list[str]:
    return target.sql(
        "select coalesce(version::text, 'draft') from public.snapshots "
        f"where business_id = '{business}' order by version nulls last"
    )


async def test_a_draft_is_stored_once_and_a_second_simulation_of_it_reuses_the_row(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        first = await store_draft(session, business)
    async with scope(sessions, owner) as session:
        again = await store_draft(session, business)
    assert (first.created, first.version) == (True, None)
    assert (again.created, again.snapshot_id, again.version) == (
        False,
        first.snapshot_id,
        None,
    )
    assert rows(throwaway, business) == ["draft"]
    async with scope(sessions, owner) as session:
        view = await publish_view(session, business, READER)
    assert first.content_hash == view.draft_hash
    # A changed Brain is another draft; the first is kept for its runs.
    set_price(throwaway, business, "190")
    async with scope(sessions, owner) as session:
        other = await store_draft(session, business)
    assert other.snapshot_id != first.snapshot_id and other.created
    assert rows(throwaway, business) == ["draft", "draft"]
    # Storing writes no audit event: the run that pins it does.
    assert throwaway.sql(
        f"select count(*) from public.audit_events where business_id = '{business}' "
        "and action like 'snapshot.%'"
    ) == ["0"]


async def test_a_draft_is_in_no_history_picker_list_playground_or_version_number(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    set_price(throwaway, business, "190")
    async with scope(sessions, owner) as session:
        draft = await store_draft(session, business)
    # Version 1 was simulated before it was published: its draft row stays beside it.
    assert rows(throwaway, business) == ["1", "draft", "draft"]
    async with scope(sessions, owner) as session:
        listed = await list_snapshots(session, business)
        picker = await list_versions(session, business)
        live = await get_live_summary(session, business)
        live_full = await get_live_snapshot(session, business)
        view = await publish_view(session, business, READER)
    assert [s.version for s in listed] == [1]
    assert [v.version for v in picker.versions] == [1] and not picker.truncated
    assert live.live is not None and live.live.version == 1
    assert live_full is not None and live_full.id == v1.id
    assert [h.version for h in view.history] == [1] and view.next_version == 2
    assert view.draft_hash == draft.content_hash
    # By its id, to a member: nothing. The playground can neither start nor read one.
    async with scope(sessions, owner) as session:
        with pytest.raises(AppError) as refused:
            await get_snapshot(session, business, draft.snapshot_id)
        assert refused.value.status_code == 404
    async with scope(sessions, owner) as session:
        with pytest.raises(AppError) as refused:
            await rollback(session, business, 2)
        assert refused.value.status_code == 404
    # The next publish is version 2 and a NEW row: the draft is never promoted.
    await run_on_draft(sessions, throwaway.database, business)
    async with scope(sessions, owner) as session:
        v2 = (await publish(session, business, draft.content_hash, READER)).snapshot
    assert v2.version == 2 and v2.id != draft.snapshot_id and v2.is_live
    assert rows(throwaway, business) == ["1", "2", "draft", "draft"]
    # Once published, the same draft is the published row: no second draft appears.
    async with scope(sessions, owner) as session:
        reused = await store_draft(session, business)
    assert (reused.snapshot_id, reused.version, reused.created) == (v2.id, 2, False)
    assert rows(throwaway, business) == ["1", "2", "draft", "draft"]
    # The pointer is still on v2; the database refuses a pointer at the draft.
    assert throwaway.sqlstates(
        {
            "point_at_draft": (
                "update public.active_snapshots set snapshot_id = "
                f"'{draft.snapshot_id}' where business_id = '{business}'"
            )
        }
    ) == {"point_at_draft": "23503"}


async def test_only_an_owner_or_an_administrator_stores_a_draft_a_bad_one_nothing(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, stranger = auth_users[0].id, auth_users[1].id
    admin, operator, viewer, empty = seed(
        throwaway,
        Seed(user, "Ad", role="administrator"),
        Seed(user, "Op", role="operator"),
        Seed(user, "V", role="viewer"),
        Seed(user, "Empty", role="owner"),
    )
    for business in (admin, operator, viewer):
        fill(throwaway, business)
    async with scope(sessions, user) as session:
        assert (await store_draft(session, admin)).created
    for business, code in ((operator, 403), (viewer, 403)):
        async with scope(sessions, user) as session:
            with pytest.raises(AppError) as refused:
                await store_draft(session, business)
            assert refused.value.status_code == code
    async with scope(sessions, stranger) as session:
        with pytest.raises(AppError) as refused:
            await store_draft(session, admin)
        assert refused.value.status_code == 404
    # No services and no hours: the `document` gate is not passed; nothing is written.
    async with scope(sessions, user) as session:
        with pytest.raises(DraftNotReady) as not_ready:
            await store_draft(session, empty)
    assert not_ready.value.blockers
    assert [rows(throwaway, b) for b in (operator, viewer, empty)] == [[], [], []]
    assert rows(throwaway, admin) == ["draft"]


async def test_a_member_reads_the_pinned_draft_and_nobody_else_does(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, stranger = auth_users[0].id, auth_users[1].id
    a, b = seed(throwaway, Seed(owner, "A"), Seed(stranger, "B"))
    fill(throwaway, a)
    async with scope(sessions, owner) as session:
        draft = await store_draft(session, a)
    async with scope(sessions, owner) as session:
        pinned = await get_pinned_snapshot(session, a, draft.snapshot_id)
    assert pinned.version is None and pinned.content_hash == draft.content_hash
    for who, business in ((stranger, a), (owner, b), (stranger, b)):
        async with scope(sessions, who) as session:
            with pytest.raises(AppError) as refused:
                await get_pinned_snapshot(session, business, draft.snapshot_id)
            assert refused.value.status_code == 404


async def test_the_job_starts_a_simulation_chat_on_a_draft_the_playground_cannot_read(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    owner, stranger = auth_users[0].id, auth_users[1].id
    a, b = seed(throwaway, Seed(owner, "A"), Seed(stranger, "B"))
    fill(throwaway, a)
    fill(throwaway, b)
    async with scope(sessions, owner) as session:
        draft = await store_draft(session, a)
    async with scope(sessions, stranger) as session:
        theirs = await store_draft(session, b)
    job = business_scope(engine, job_role=built[1].role)
    async with job(a) as session:
        chat = await start_simulation_chat(session, a, draft.snapshot_id)
    assert chat.version is None and chat.greeting
    assert throwaway.sql(
        "select channel || '|' || (snapshot_id = "
        f"'{draft.snapshot_id}')::text from public.conversations "
        f"where id = '{chat.conversation_id}'"
    ) == ["simulation|true"]
    # Another business's snapshot, and a snapshot that is nowhere: `not_found`, no chat.
    for snapshot in (theirs.snapshot_id, uuid.uuid4()):
        async with job(a) as session:
            with pytest.raises(AppError) as refused:
                await start_simulation_chat(session, a, snapshot)
            assert refused.value.status_code == 404
    assert throwaway.sql(
        f"select count(*) from public.conversations where business_id in ('{a}', '{b}')"
    ) == ["1"]
    # A member's playground read of that chat finds nothing: a draft is not a version.
    async with scope(sessions, owner) as session:
        with pytest.raises(AppError) as refused:
            await get_conversation(session, a, chat.conversation_id)
        assert refused.value.status_code == 404
    # The playground cannot start a chat on a version that is only a draft.
    async with scope(sessions, owner) as session:
        with pytest.raises(AppError) as refused:
            await start_conversation(session, a, channel="playground", version=1)
        assert refused.value.status_code == 404
