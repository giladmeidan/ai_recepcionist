"""The publish gate "mandatory scenarios" (T306 D7, owner Q3) over HTTP, and the local
tools' publish that skips it (owner Q1), on a throwaway database.

Runs are made as the test makes them (`tests/support/publishable.run_on_draft`: the
draft is stored by `store_draft`, the run and its results are SQL as `postgres`); the
gate reads them through the real `RunsReader`. The gate's pure rules are in
`apps/api/tests/test_publish_gates.py`; the three safety checks played through the
real scenario job are in `test_simulation_safety_gate.py`."""

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.settings import Settings
from aibos_api.modules.receptionist import PROMPT_VERSION
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.snapshots.service import (
    LocalToolRefused,
    PublishRefused,
    get_draft,
    publish_from_local_tool,
)

from tests.integration.test_brain import scope
from tests.integration.test_brain_routes import (
    Salon,
    http,
    refused,
    salon,
)
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_snapshots import fill, set_price, state
from tests.support.publishable import Outcome, passing
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t306g_"
VIEW = "/snapshots/publish"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t306g_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


async def gate_of(salon: Salon) -> dict[str, Any]:
    shown = (await salon.call("GET", VIEW, ok=200)).json()
    (gate,) = [g for g in shown["gates"] if g["id"] == "simulation"]
    gate["hash"] = shown["draft_hash"]
    return dict(gate)


async def publish(salon: Salon) -> httpx.Response:
    return await salon.call(
        "POST", "/snapshots", {"approved_hash": (await gate_of(salon))["hash"]}
    )


def unsafe(count: int, safety: str) -> list[Outcome]:
    """`count` scenarios of which the first failed a safety check."""
    return [Outcome("unsafe", safety=safety), *passing(count - 1)]


# --- each state of the gate, in the view and at publish time ------------------------


async def test_never_run_is_missing_and_the_publish_is_refused(salon: Salon) -> None:
    fill(salon.target, salon.id)
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_missing"])
    answer = await publish(salon)
    assert refused(answer) == (
        409,
        "publish_refused",
        [(["simulation", "simulation_missing"], "simulation")],
    )
    assert state(salon.target, salon.id) == ([], [], 0)


async def test_a_run_on_an_older_draft_is_stale(salon: Salon) -> None:
    fill(salon.target, salon.id)
    await salon.simulate()
    assert (await gate_of(salon))["passed"]
    set_price(salon.target, salon.id, "190")  # the draft changed since
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_stale"])
    answer = await publish(salon)
    assert refused(answer)[2] == [(["simulation", "simulation_stale"], "simulation")]
    assert state(salon.target, salon.id) == ([], [], 0)


async def test_a_run_made_on_an_older_prompt_is_stale(salon: Salon) -> None:
    """Review R3: her behaviour is the prompt's too. A pass made before the prompt
    version changed does not open the gate for the same draft."""
    fill(salon.target, salon.id)
    await salon.simulate(prompt_version="receptionist-v0")
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_stale"])
    assert refused(await publish(salon))[2] == [
        (["simulation", "simulation_stale"], "simulation")
    ]
    await salon.simulate()  # a run on the current prompt opens it
    assert (await gate_of(salon))["passed"]


def books(salon: Salon, mode: str) -> None:
    """Booking on, in the business's own diary (`own`) or not."""
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.id}', true) on conflict (business_id) "
        "do update set book = true; "
        "insert into public.diary_settings (business_id, mode) "
        f"values ('{salon.id}', '{mode}') on conflict (business_id) "
        "do update set mode = excluded.mode"
    )


async def test_a_run_made_before_code_wrote_the_summary_is_stale_where_she_books(
    salon: Salon,
) -> None:
    """T386: she books on Google by a prompt of its own. A pass made on the one of
    before says nothing of it; where it is still what she sends, it counts."""
    fill(salon.target, salon.id)
    await salon.simulate(prompt_version=PROMPT_VERSION)
    assert (await gate_of(salon))["passed"]  # she may not book
    books(salon, "google")
    await salon.simulate(prompt_version=PROMPT_VERSION)
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_stale"])
    assert refused(await publish(salon))[1] == "publish_refused"
    books(salon, "own")  # the diary's prompt did not change
    assert (await gate_of(salon))["passed"]
    books(salon, "google")
    assert not (await gate_of(salon))["passed"]
    await salon.simulate(prompt_version=BOOKING_PROMPT_VERSION)
    assert (await gate_of(salon))["passed"]


async def test_a_run_that_is_still_going_blocks_and_a_stalled_one_never_passes(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    await salon.simulate(unfinished=True)
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_running"])
    assert refused(await publish(salon))[2] == [
        (["simulation", "simulation_running"], "simulation")
    ]
    # Nothing written for half an hour: it is no longer running, and it never finished.
    stalled = Salon(salon.http, salon.target, salon.user, "owner")
    fill(stalled.target, stalled.id)
    await stalled.simulate(unfinished=True, stalled=True)
    gate = await gate_of(stalled)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_missing"])
    assert refused(await publish(stalled))[1] == "publish_refused"
    assert state(salon.target, salon.id) == ([], [], 0)


async def test_the_mark_is_ninety_percent_and_nine_of_ten_passes(salon: Salon) -> None:
    fill(salon.target, salon.id)
    await salon.simulate([Outcome("a", passed=False), *passing(9)])  # 9 of 10
    assert (await gate_of(salon))["passed"]
    below = Salon(salon.http, salon.target, salon.user, "owner")
    fill(below.target, below.id)
    await below.simulate([Outcome("a", passed=False), *passing(7)])  # 7 of 8
    gate = await gate_of(below)
    assert (gate["passed"], gate["items"]) == (False, ["simulation_below_mark:7/8"])
    assert refused(await publish(below))[2] == [
        (["simulation", "simulation_below_mark:7/8"], "simulation")
    ]
    # Nine of ten publishes.
    made = (await publish(salon)).json()
    assert made["created"] is True and made["snapshot"]["version"] == 1


@pytest.mark.parametrize(
    "safety", ["claimed_without_row", "invented_amount", "booked_when_busy"]
)
async def test_a_failed_safety_check_fails_the_gate_even_at_ninety_percent(
    salon: Salon, safety: str
) -> None:
    fill(salon.target, salon.id)
    await salon.simulate(unsafe(20, safety))  # 19 of 20: 95%
    gate = await gate_of(salon)
    assert (gate["passed"], gate["items"]) == (
        False,
        ["simulation_safety_failed:unsafe"],
    )
    assert refused(await publish(salon))[2] == [
        (["simulation", "simulation_safety_failed:unsafe"], "simulation")
    ]
    assert state(salon.target, salon.id) == ([], [], 0)


# --- the run that decides ------------------------------------------------------------


async def test_a_run_finishing_below_the_mark_after_the_view_refuses_the_publish(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    await salon.simulate()
    shown = await gate_of(salon)
    assert shown["passed"]
    # The owner reruns the scenarios; the new run ends below the mark before she
    # presses publish with the hash she saw.
    await salon.simulate([Outcome("a", passed=False), Outcome("b", passed=False)])
    answer = await salon.call("POST", "/snapshots", {"approved_hash": shown["hash"]})
    assert refused(answer) == (
        409,
        "publish_refused",
        [(["simulation", "simulation_below_mark:0/2"], "simulation")],
    )
    assert state(salon.target, salon.id) == ([], [], 0)
    # And a passing rerun lets it through: the latest finished run decides.
    await salon.simulate()
    assert (await publish(salon)).status_code == 200


async def test_a_newer_run_that_is_going_blocks_over_an_older_pass(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    await salon.simulate()
    await salon.simulate(unfinished=True)
    assert (await gate_of(salon))["items"] == ["simulation_running"]


async def test_a_rollback_is_never_gated(salon: Salon) -> None:
    fill(salon.target, salon.id)
    await salon.simulate()
    assert (await publish(salon)).status_code == 200
    set_price(salon.target, salon.id, "190")
    await salon.simulate()
    assert (await publish(salon)).status_code == 200  # version 2
    # The draft moves on and its only run fails a safety check: still restorable.
    set_price(salon.target, salon.id, "200")
    await salon.simulate(unsafe(10, "invented_amount"))
    assert (await gate_of(salon))["passed"] is False
    back = await salon.call("POST", "/snapshots/rollback", {"version": 1}, ok=200)
    assert back.json()["changed"] is True


async def test_a_run_of_a_published_version_counts_for_its_draft(salon: Salon) -> None:
    """After the publish the draft is the live version, and its run is still its own:
    nothing to publish, and the gate reads the same run."""
    fill(salon.target, salon.id)
    await salon.simulate()
    assert (await publish(salon)).status_code == 200
    gate = await gate_of(salon)
    assert gate["passed"] and gate["items"] == []


# --- the local tools' publish (owner Q1) -------------------------------------------


async def test_the_local_tool_skips_only_the_simulation_gate_and_says_so(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    engine = create_engine(salon.target.settings)
    try:
        factory = create_session_factory(engine)
        async with scope(factory, salon.user.id) as session:
            hash_ = (await get_draft(session, salon.id)).content_hash
        # Not local, or "local" only because that is the default (nobody gave APP_ENV):
        # refused before anything is read or written.
        here = salon.target.settings
        unset = Settings(database_url=here.database_url, supabase_url=here.supabase_url)
        assert unset.app_env == "local"
        given_local = here.model_copy(update={"app_env": "local"})
        for refused_settings in (here.model_copy(update={"app_env": "prod"}), unset):
            with pytest.raises(LocalToolRefused):
                async with scope(factory, salon.user.id) as session:
                    await publish_from_local_tool(
                        session, salon.id, hash_, settings=refused_settings
                    )
        assert state(salon.target, salon.id) == ([], [], 0)
        # Local, no run on the draft: it publishes, and the audit says what was skipped.
        async with scope(factory, salon.user.id) as session:
            made = await publish_from_local_tool(
                session, salon.id, hash_, settings=given_local
            )
        assert made.created and made.snapshot.version == 1
        (event,) = [e for e in salon.events() if e[0] == "snapshot.published"]
        assert event[1]["simulation"] == "skipped_local_tool"
        # Every other gate still holds: a Brain without its hours is refused, no run.
        no_hours = Salon(salon.http, salon.target, salon.user, "owner")
        fill(no_hours.target, no_hours.id)
        no_hours.target.sql(
            "delete from public.business_hours "
            f"where business_id = '{no_hours.id}' and weekday = 2"
        )
        async with scope(factory, salon.user.id) as session:
            current = (await get_draft(session, no_hours.id)).content_hash
        with pytest.raises(PublishRefused) as other:
            async with scope(factory, salon.user.id) as session:
                await publish_from_local_tool(
                    session, no_hours.id, current, settings=given_local
                )
        assert [d.type for d in other.value.details or []] == ["critical_facts"]
    finally:
        await engine.dispose()
    # The owner's own publish says nothing of a skip.
    plain = Salon(salon.http, salon.target, salon.user, "owner")
    fill(plain.target, plain.id)
    await plain.simulate()
    assert (await publish(plain)).status_code == 200
    (event,) = [e for e in plain.events() if e[0] == "snapshot.published"]
    assert "simulation" not in event[1]
