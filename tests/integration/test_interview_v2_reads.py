"""The reads behind the v2 setup agent's context (T233 step 3, criteria 5 and 15,
design 4.1, 8.1a): `messages.read_recent`, `proposals.reads.read_pending` and
`read_befores`, and `messages.read_recorded`, on a throwaway database.

What is pinned: eight exchanges and 6,000 characters, clips marked, oldest dropped
whole, a failed turn marked not processed, the claimed turn left out; at most ten
waiting suggestions with a count of all and the conflicts by field names; each change's
`before`; and, for each read, a direct call with ANOTHER business's id. The user of the
isolation tests belongs to both businesses, so the policy lets every row through: the
predicate in each query is what keeps them apart. A stranger gets nothing (a read of
the messages) or `not_found` (a role check)."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.onboarding import messages
from aibos_api.modules.onboarding.context import CLIP_MARK, Exchange
from aibos_api.modules.onboarding.messages import Ending, begin_turn
from aibos_api.modules.proposals import reads
from aibos_api.modules.proposals.suggest import Suggestion, suggest

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import (
    PRICE,
    PRICE_FACT,
    Rig,
    asked,
    extracted,
    fact,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t233r_"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> Rig:
    return Rig(salon, sessions)


async def talk(
    salon: Salon,
    sessions: SessionFactory,
    owner: str,
    ending: Ending | None = None,
) -> int:
    """One turn, claimed and (when `ending` is given) ended, with no model."""
    async with scope(sessions, salon.user.id) as session:
        begun = await begin_turn(session, salon.id, uuid.uuid4(), owner)
    if ending is not None:
        await messages.append_ending(
            lambda: scope(sessions, salon.user.id), begun, ending
        )
    return begun.turn


async def recent(
    salon: Salon, sessions: SessionFactory, before: int, user: uuid.UUID | None = None
) -> list[Exchange]:
    async with scope(sessions, user or salon.user.id) as session:
        return await messages.read_recent(session, salon.id, before)


# --- read_recent ----------------------------------------------------------------------


async def test_read_recent_keeps_the_last_eight_turns_before_the_claimed_one(
    salon: Salon, sessions: SessionFactory
) -> None:
    for n in range(1, 11):
        await talk(salon, sessions, f"הודעה {n}", Ending(body=f"תשובה {n}"))
    found = await recent(salon, sessions, 11)
    assert [e.turn for e in found] == [3, 4, 5, 6, 7, 8, 9, 10]
    assert (found[0].owner, found[0].reply, found[0].processed) == (
        "הודעה 3",
        "תשובה 3",
        True,
    )
    # the turn being claimed is not part of its own window
    assert [e.turn for e in await recent(salon, sessions, 10)][-1] == 9


async def test_a_long_message_and_reply_are_clipped_and_marked(
    salon: Salon, sessions: SessionFactory
) -> None:
    await talk(
        salon, sessions, "א" * 2000, Ending(body="ב" * 1000, asked="location.city")
    )
    (one,) = await recent(salon, sessions, 2)
    assert len(one.owner) == 600 and one.owner.endswith(CLIP_MARK)
    assert one.reply is not None
    assert len(one.reply) == 400 and one.reply.endswith(CLIP_MARK)


async def test_the_texts_total_at_most_6000_characters_and_the_oldest_go_whole(
    salon: Salon, sessions: SessionFactory
) -> None:
    for _ in range(8):
        await talk(salon, sessions, "א" * 700, Ending(body="ב" * 500))
    found = await recent(salon, sessions, 9)
    assert [e.turn for e in found] == [3, 4, 5, 6, 7, 8]
    assert sum(e.size for e in found) == 6000
    assert all(len(e.owner) == 600 for e in found)  # whole turns, none cut in half


async def test_a_failed_turn_is_marked_not_processed_and_a_fallback_has_no_text(
    salon: Salon, sessions: SessionFactory
) -> None:
    await talk(salon, sessions, "נראה לי 500", Ending(failure_code="turn_timeout"))
    await talk(
        salon,
        sessions,
        "תודה",
        Ending(fallback="ungrounded", asked="location.city", refused=2),
    )
    failed, fell = await recent(salon, sessions, 3)
    assert (failed.processed, failed.reply, failed.failure_code) == (
        False,
        None,
        "turn_timeout",
    )
    assert (fell.processed, fell.reply, fell.asked, fell.fallback, fell.refused) == (
        True,
        None,
        "location.city",
        "ungrounded",
        2,
    )


async def test_read_recent_of_another_business_holds_only_that_business(
    salon: Salon,
    sessions: SessionFactory,
    http: Any,
    throwaway: Target,
    auth_users: AuthUsers,
) -> None:
    other = Salon(
        http, throwaway, auth_users[0], "owner"
    )  # the same user, owner of both
    await talk(salon, sessions, "של א", Ending(body="תשובה של א"))
    await talk(other, sessions, "של ב", Ending(body="תשובה של ב"))
    mine = await recent(salon, sessions, 2)
    theirs = await recent(other, sessions, 2)
    assert [e.owner for e in mine] == ["של א"]
    assert [e.owner for e in theirs] == ["של ב"]
    # asked for A's id through the session of the user who belongs to both: still A's
    async with scope(sessions, salon.user.id) as session:
        direct = await messages.read_recent(session, other.id, 99)
    assert [e.owner for e in direct] == ["של ב"] and all(
        "של א" not in (e.reply or "") for e in direct
    )


async def test_a_stranger_reads_no_turn_of_a_business(
    salon: Salon, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    await talk(salon, sessions, "פרטי", Ending(body="פרטי"))
    assert await recent(salon, sessions, 2, user=auth_users[1].id) == []


# --- read_pending and read_befores ------------------------------------------------


def waiting(name: str, price: str, **kw: Any) -> Suggestion:
    return Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": name, "price_kind": "fixed", "price_amount": price},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote=f"{name} {price} ש״ח",
        **kw,
    )


async def put_waiting(
    salon: Salon, sessions: SessionFactory, suggestions: list[Suggestion]
) -> None:
    async with scope(sessions, salon.user.id) as session:
        await suggest(session, salon.id, suggestions)


async def test_read_pending_lists_ten_of_them_with_the_count_of_all(
    salon: Salon, sessions: SessionFactory
) -> None:
    await put_waiting(
        salon, sessions, [waiting(f"שירות {n}", str(10 + n)) for n in range(12)]
    )
    async with scope(sessions, salon.user.id) as session:
        found = await reads.read_pending(session, salon.id)
    assert found.total == 12 and len(found.items) == reads.PENDING_MAX == 10
    first = found.items[0]
    assert (first.kind, first.source, first.source_name) == (
        "service",
        "website",
        "dana-salon.example",
    )
    assert first.fields["name"] == "שירות 0" and first.quote == "שירות 0 10 ש״ח"
    assert found.conflicts == ()


async def test_a_value_the_brain_has_is_a_conflict_named_by_its_fields_only(
    rig: Rig,
) -> None:
    await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    await put_waiting(rig.salon, rig.sessions, [waiting("תספורת נשים", "130")])
    async with rig.scope()() as session:
        found = await reads.read_pending(session, rig.salon.id)
    (conflict,) = found.conflicts
    assert (conflict.kind, conflict.about) == ("service", None)
    assert "price_amount" in conflict.fields
    assert "130" not in repr(conflict) and "120" not in repr(conflict)


async def test_read_pending_of_another_business_holds_only_that_business(
    salon: Salon,
    sessions: SessionFactory,
    http: Any,
    throwaway: Target,
    auth_users: AuthUsers,
) -> None:
    other = Salon(http, throwaway, auth_users[0], "owner")
    await put_waiting(salon, sessions, [waiting("רק של א", "10")])
    await put_waiting(other, sessions, [waiting("רק של ב", "20")])
    async with scope(sessions, salon.user.id) as session:
        of_a = await reads.read_pending(session, salon.id)
        of_b = await reads.read_pending(session, other.id)
    assert [i.fields["name"] for i in of_a.items] == ["רק של א"]
    assert [i.fields["name"] for i in of_b.items] == ["רק של ב"]
    assert (of_a.total, of_b.total) == (1, 1)


async def test_a_stranger_cannot_read_pending_suggestions_or_befores(
    salon: Salon, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    await put_waiting(salon, sessions, [waiting("סודי", "10")])
    async with scope(sessions, auth_users[1].id) as session:
        with pytest.raises(AppError) as pending:
            await reads.read_pending(session, salon.id)
    async with scope(sessions, auth_users[1].id) as session:
        with pytest.raises(AppError) as befores:
            await reads.read_befores(session, salon.id, [uuid.uuid4()])
    assert (pending.value.status_code, befores.value.status_code) == (404, 404)


# --- read_recorded ---------------------------------------------------------------


async def test_the_rows_of_a_turn_carry_their_before_and_their_aliases(
    rig: Rig,
) -> None:
    await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    again = fact(
        "service",
        "תספורת נשים 90",
        name="תספורת נשים",
        price_kind="fixed",
        price_amount="90",
    )
    none = {
        "kind": "location",
        "field": "website",
        "entry_name": None,
        "quote": "אין לנו אתר",
        "hedged": False,
    }
    turn = await rig.turn(
        "תספורת נשים 90. אין לנו אתר", extracted([again], [none]), asked()
    )
    async with rig.scope()() as session:
        rows = await messages.read_recorded(
            session,
            rig.salon.id,
            [c.change_id for c in turn.changes],
            [n.id for n in turn.nones],
        )
    price, no_site = rows
    assert (price.alias, price.cls, price.kind) == ("r1", "said", "service")
    assert price.after is not None and price.after["price_amount"] == "90.00"
    assert price.before is not None and price.before["price_amount"] == "120.00"
    assert (no_site.alias, no_site.none, no_site.kind, no_site.field) == (
        "r2",
        True,
        "location",
        "website",
    )


async def test_read_recorded_for_another_business_finds_none_of_the_rows(
    rig: Rig, http: Any, throwaway: Target, auth_users: AuthUsers
) -> None:
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    other = Salon(http, throwaway, auth_users[0], "owner")  # the same user, both owners
    ids = [c.change_id for c in turn.changes]
    async with rig.scope()() as session:
        assert await messages.read_recorded(session, other.id, ids, []) == []
        assert await reads.read_befores(session, other.id, ids) == {}
        assert len(await messages.read_recorded(session, rig.salon.id, ids, [])) == 1
