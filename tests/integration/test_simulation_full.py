"""The full test of a business that books in our own diary (T387): its booking is asked
for at a time someone of the team works, the run keeps what was chosen in its name, and
the publish gate counts it as before. THROWAWAY ONLY (as `test_simulation_short.py`,
whose salon and diary helpers these use). The choice itself and the names are in
`apps/api/tests/test_simulation_small.py`."""

from datetime import datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.simulation import ScenarioPayload, run_scenario
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    Scenario,
    generate,
)
from aibos_api.modules.simulation.short import TEAM_PREFIX, scenarios_of_run

from tests.integration.test_brain import scope
from tests.integration.test_businesses import bearer
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_turn import answer, asking
from tests.integration.test_simulation_runs import (
    CAP,
    CLOCK,
    WINDOW,
    Salon,
    _booking_call,
    engine,
    salon,
    sessions,
)
from tests.integration.test_simulation_short import (
    TEAM,
    _draft_of,
    finish,
    full,
    gate,
    go_live,
    overview,
    own_diary,
    publish_the_base,
    short,
    why_not,
)
from tests.integration.test_snapshots import CUT, set_price

__all__ = ["built", "engine", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

# The salon's services in its document's order begin with this one; `CUT` comes later.
FIRST = "צבע"
# The clock is Monday 1 March 2027: Thursday is 4 March. The diary's week starts on
# Sunday (0), so 4 is Thursday and 6 is Saturday, on which the salon is closed.
THURSDAY = (4, "12:00", "16:00")
SATURDAY = (6, "10:00", "12:00")


def booking_on(salon: Salon) -> None:
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true) on conflict do nothing"
    )


async def start_full(salon: Salon) -> simulation.RunSummary:
    async with scope(salon.sessions, salon.user) as session:
        return await simulation.start_run(
            session,
            salon.business,
            "text",
            queue=salon.queue,
            model_available=True,
            clock=CLOCK,
            daily_cap=CAP,
            window_seconds=WINDOW,
            team=TEAM,
        )


async def detail_of(salon: Salon, run: simulation.RunSummary) -> simulation.RunDetail:
    async with scope(salon.sessions, salon.user) as session:
        return await simulation.get_run(session, salon.business, run.id)


async def made_for(salon: Salon, name: str) -> dict[str, Scenario]:
    made = scenarios_of_run(name, (await _draft_of(salon)).document, CLOCK)
    assert made is not None
    return {s.key: s for s in made}


def rename(salon: Salon, run: simulation.RunSummary, name: str) -> None:
    salon.target.sql(
        f"update public.simulation_runs set generator_version = '{name}' "
        f"where id = '{run.id}'"
    )


async def test_the_full_run_asks_for_a_time_someone_works_and_a_booking_passes(
    salon: Salon,
) -> None:
    """Nobody does the first service; the second's worker comes on Thursdays."""
    booking_on(salon)
    own_diary(salon, THURSDAY)
    offered = await overview(salon)
    assert offered.nobody_works is False
    run = await start_full(salon)
    assert run.scope == "full" and run.generator_version.startswith(TEAM_PREFIX)
    found = (await made_for(salon, run.generator_version))["booking_free"]
    assert found.subject == CUT and found.start is not None
    zone = business_zone((await _draft_of(salon)).document.business.time_zone)
    assert found.start == datetime(2027, 3, 4, 12, tzinfo=zone)
    # What the screen showed before the start is what the run plays.
    assert [(s.key, s.lines) for s in offered.scenarios] == [
        (s.key, s.lines) for s in (await detail_of(salon, run)).scenarios
    ]
    salon.model.queue.extend(
        [
            scripted_reply(answer("איזה יום ושעה?", outcome="clarify", facts=())),
            scripted_reply(
                answer(
                    f"לאשר {found.subject}, {found.start:%d.%m} בשעה "
                    f"{found.start:%H:%M}, דנה כהן, 050-1234567?",
                    outcome="clarify",
                    facts=(),
                )
            ),
            asking(_booking_call(found)),
            scripted_reply(answer("קבעתי לך.", outcome="booked", facts=())),
        ]
    )
    index = next(
        s.ordinal
        for s in (await detail_of(salon, run)).scenarios
        if s.key == "booking_free"
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    assert shown.scenario.state == "passed", shown.checks


async def test_the_diary_may_change_after_a_full_run_started(salon: Salon) -> None:
    booking_on(salon)
    person = own_diary(salon, THURSDAY)
    run = await start_full(salon)
    before = await detail_of(salon, run)
    salon.target.sql(
        f"delete from public.diary_staff_hours where staff_id = '{person}'"
    )
    assert await detail_of(salon, run) == before
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))  # the job makes them too
    played = await detail_of(salon, run)
    assert played.run.state == "finished"
    assert [(s.key, s.lines) for s in played.scenarios] == [
        (s.key, s.lines) for s in before.scenarios
    ]


async def test_a_full_name_with_a_booking_the_draft_does_not_offer_counts_for_nothing(
    salon: Salon,
) -> None:
    """A name is only a claim. Nor does an older pass take such a run's place."""
    booking_on(salon)
    person = own_diary(salon, THURSDAY)
    await full(salon)
    assert (await gate(salon))[0]
    run = await start_full(salon)
    await finish(salon, run)
    salon.target.sql(
        f"delete from public.diary_staff_hours where staff_id = '{person}'"
    )
    assert await gate(salon) == (True, [])  # the gate asks the draft, not the diary
    name = run.generator_version
    for forged in (f"{TEAM_PREFIX}30a000", f"{TEAM_PREFIX}zz", f"{TEAM_PREFIX}"):
        rename(salon, run, forged)
        assert not (await gate(salon))[0], forged
        assert (await detail_of(salon, run)).scenarios  # its results are still shown
    rename(salon, run, name)
    assert await gate(salon) == (True, [])


async def test_when_nobody_works_the_full_run_still_books_and_it_counts(
    salon: Salon,
) -> None:
    booking_on(salon)
    own_diary(salon, SATURDAY)
    offered = await overview(salon)
    assert offered.nobody_works is True
    usual = generate((await _draft_of(salon)).document, CLOCK)
    assert [(s.key, s.lines) for s in offered.scenarios] == [
        (s.key, list(s.lines)) for s in usual
    ]
    run = await start_full(salon)
    assert run.generator_version == GENERATOR_VERSION
    assert run.scenario_count == len(usual)
    await finish(salon, run, "booking_free")
    shown = await detail_of(salon, run)
    assert (shown.run.failed, shown.run.finished) == (1, len(usual))
    own_diary(salon, THURSDAY)
    assert (await overview(salon)).nobody_works is False


async def test_a_full_run_by_the_team_decides_and_is_a_base(salon: Salon) -> None:
    booking_on(salon)
    own_diary(salon, THURSDAY)
    run = await start_full(salon)
    assert run.generator_version.startswith(TEAM_PREFIX)
    await finish(salon, run)
    assert (await go_live(salon)).created
    set_price(salon.target, salon.business, "190")
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not is None  # counted from that run
    passed = await short(salon)
    await finish(salon, passed)
    assert await gate(salon) == (True, [])
    failed = await start_full(salon)
    assert failed.scope == "full"
    await finish(salon, failed, "safety:booking_free")
    assert not (await gate(salon))[0]
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not == "full_run_on_this_draft"


@pytest.mark.parametrize("diary", ["none", "google"])
async def test_without_our_own_diary_the_full_run_is_as_before(
    salon: Salon, diary: str
) -> None:
    await publish_the_base(salon)
    if diary == "google":
        own_diary(salon, SATURDAY)
        salon.target.sql(
            "update public.diary_settings set mode = 'google' "
            f"where business_id = '{salon.business}'"
        )
    offered = await overview(salon)
    assert offered.nobody_works is False
    usual = generate((await _draft_of(salon)).document, CLOCK)
    assert [(s.key, s.lines) for s in offered.scenarios] == [
        (s.key, list(s.lines)) for s in usual
    ]
    run = await start_full(salon)
    assert (run.generator_version, run.scenario_count) == (
        GENERATOR_VERSION,
        len(usual),
    )


async def test_the_routes_hand_the_team_to_the_full_run(
    salon: Salon, throwaway: Any, auth_users: Any
) -> None:
    booking_on(salon)
    person = own_diary(salon, SATURDAY)
    app = create_app(throwaway.settings)
    app.state.session_factory = salon.sessions
    app.state.job_queue, app.state.llm = salon.queue, salon.model.runner()
    app.state.clock = lambda: CLOCK
    path = f"/v1/businesses/{salon.business}/simulation"
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        headers = bearer(auth_users[0])
        shown = (await http.get(path, headers=headers)).json()
        assert shown["nobody_works"] is True
        salon.target.sql(
            "update public.diary_staff_hours set weekday = 4, ends_at = '16:00' "
            f"where staff_id = '{person}'"
        )
        shown = (await http.get(path, headers=headers)).json()
        assert shown["nobody_works"] is False
        made = await http.post(f"{path}/runs", json={"mode": "text"}, headers=headers)
        assert made.status_code == 202, made.text
        assert made.json()["generator_version"].startswith(TEAM_PREFIX)


async def test_a_full_run_that_cannot_be_made_again_is_no_base_and_no_passing_run(
    salon: Salon,
) -> None:
    """Review R1: what the gate does not count, a short test is not counted from."""
    booking_on(salon)
    own_diary(salon, THURSDAY)
    first = await start_full(salon)
    await finish(salon, first)
    assert (await go_live(salon)).created
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert await gate(salon) == (True, [])
    rename(salon, first, f"{TEAM_PREFIX}30a000")
    # It is the newest full run, so there is no newest passing one ...
    assert await why_not(salon) == "last_full_run_failed"
    assert not (await gate(salon))[0]
    # ... and with a newer pass on a draft nobody published, it is still no base.
    set_price(salon.target, salon.business, "200")
    await full(salon)
    set_price(salon.target, salon.business, "190")
    assert await why_not(salon) == "no_full_pass"
    assert not (await gate(salon))[0]
    rename(salon, first, first.generator_version)
    assert await gate(salon) == (True, [])


async def test_a_short_pass_does_not_take_the_place_of_such_a_run(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    own_diary(salon, THURSDAY)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert await gate(salon) == (True, [])
    run = await start_full(salon)
    await finish(salon, run)
    rename(salon, run, f"{TEAM_PREFIX}30a000")
    assert not (await gate(salon))[0]


@pytest.mark.parametrize("why", ["booking_off", "no_open_start"])
async def test_nobody_is_missed_where_no_booking_is_asked_for(
    salon: Salon, why: str
) -> None:
    own_diary(salon, SATURDAY)
    if why == "no_open_start":  # ten hours, in days of eight
        booking_on(salon)
        salon.target.sql(
            "update public.services set duration_minutes = 600 "
            f"where business_id = '{salon.business}' and duration_minutes > 0"
        )
    offered = await overview(salon)
    assert offered.draft.ready
    assert "booking_free" not in [s.key for s in offered.scenarios]
    assert offered.nobody_works is False


async def test_the_screen_is_told_of_notes_about_the_team_on_our_diary(
    salon: Salon,
) -> None:
    """Review E2: she answers by the notes, the time is chosen by the diary."""
    booking_on(salon)
    own_diary(salon, THURSDAY)
    assert (await overview(salon)).team_notes is False
    salon.target.sql(
        "insert into public.employees (business_id, name, specialties, notes) values "
        f"('{salon.business}', 'טל', 'פן', 'עובדת בימים א׳ ו-ג׳ עד 16:00')"
    )
    assert (await overview(salon)).team_notes is True
    salon.target.sql(
        "update public.diary_settings set mode = 'google' "
        f"where business_id = '{salon.business}'"
    )
    assert (await overview(salon)).team_notes is False
