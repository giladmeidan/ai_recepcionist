"""What a short test builds on outlives the clean-up (T384, review C3): the app's own
`_base` and the publish gate say the same of a small change before and after a year of
old data goes. THROWAWAY ONLY. The rule on invented rows is `test_retention.py`'s."""

from typing import Any

import pytest
from aibos_api.core import retention_store
from aibos_api.modules.receptionist import PROMPT_VERSION
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.snapshots.service import get_draft

from tests.integration.test_brain import scope
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_simulation_runs import Salon, engine, salon, sessions
from tests.integration.test_simulation_short import (
    READER,
    close_at,
    finish,
    full,
    gate,
    go_live,
    publish_the_base,
    short,
)
from tests.integration.test_snapshots import set_price
from tests.support.retention_world import DAYS

__all__ = ["built", "engine", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


async def standing(salon: Salon) -> tuple[Any, list[Any], tuple[bool, list[str]]]:
    """The base, the short run that stands for the draft, and the gate."""
    async with scope(salon.sessions, salon.user) as session:
        draft = (await get_draft(session, salon.business)).content_hash
        return (
            await simulation._base(session, salon.business, PROMPT_VERSION),
            [
                r.id
                for r in await READER._standing_short(session, salon.business, draft)
            ],
            await gate(salon),
        )


async def a_year_later(salon: Salon) -> dict[str, int]:
    """Everything is 400 days older, and what is old goes."""
    for table in (
        "snapshots",
        "simulation_runs",
        "simulation_results",
        "audit_events",
    ):
        salon.rows(
            f"update public.{table} set created_at = created_at - interval '400 days' "
            f"where business_id = '{salon.business}'"
        )
    salon.rows("insert into private.retention_switch default values")
    gone = {}
    try:
        for kind in ("simulations", "drafts", "versions"):
            async with salon.scope(salon.business) as session:
                gone[kind] = await retention_store.delete(session, kind, DAYS, 100)
    finally:
        salon.rows("delete from private.retention_switch")
    return gone


async def test_after_a_year_of_short_runs_the_next_one_still_has_its_base(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    for price in ("190", "195"):
        set_price(salon.target, salon.business, price)
        await finish(salon, await short(salon))
        assert (await go_live(salon)).created
    set_price(salon.target, salon.business, "200")
    await finish(salon, await short(salon))
    before = await standing(salon)
    assert before[0][1] == 1 and len(before[1]) == 1 and before[2] == (True, [])
    # Version 2 goes with its run; version 1, replaced as long ago, does not.
    assert (await a_year_later(salon))["versions"] == 1
    assert await standing(salon) == before


async def test_a_newer_full_run_on_a_draft_nobody_published_does_not_take_the_base(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert (await go_live(salon)).created
    for weekday in range(3):
        close_at(salon, weekday, "15:00")
    await full(salon)  # it passed, and the owner changed their mind
    for weekday in range(3):
        close_at(salon, weekday, "17:00")
    set_price(salon.target, salon.business, "195")
    await finish(salon, await short(salon))
    before = await standing(salon)
    assert before[0][1] == 1 and len(before[1]) == 1 and before[2] == (True, [])
    # Each of the four runs has its reason: the base's is neither the newest nor live.
    assert await a_year_later(salon) == {"simulations": 0, "drafts": 0, "versions": 0}
    assert await standing(salon) == before
