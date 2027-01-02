"""The short test of a small change on a throwaway database (T369): when it may start,
that the real job plays it, and when its result opens the publish gate. The base is a
version published after a full run that passed; the drafts are changed in SQL, as the
Brain's screens change them. The pure rule and the scenarios are in
`apps/api/tests/test_simulation_small.py`."""

import json
import uuid
from datetime import datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.diary.team_hours import DiaryTeamHours
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.llm import ToolCall, scripted_reply
from aibos_api.modules.receptionist import PROMPT_VERSION
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.simulation import ScenarioPayload, run_scenario
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.simulation.scenarios import GENERATOR_VERSION
from aibos_api.modules.simulation.short import short_generator
from aibos_api.modules.snapshots.service import (
    PublishRefused,
    PublishResult,
    get_draft,
    publish,
    publish_view,
)

from tests.integration.test_brain import scope
from tests.integration.test_businesses import bearer
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_turn import answer, asking
from tests.integration.test_simulation_runs import (
    CAP,
    CLOCK,
    WINDOW,
    Salon,
    count,
    engine,
    salon,
    sessions,
)
from tests.integration.test_snapshots import CUT, set_price
from tests.support.booking_world import NO_RULE
from tests.support.publishable import Outcome, passing, run_on_draft

__all__ = ["built", "engine", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

READER = simulation.RunsReader()
TEAM = DiaryTeamHours()  # as `app.py` hands it over


async def gate(salon: Salon) -> tuple[bool, list[str]]:
    async with scope(salon.sessions, salon.user) as session:
        view = await publish_view(session, salon.business, READER)
    (found,) = [g for g in view.gates if g.id.value == "simulation"]
    return found.passed, found.items


async def go_live(salon: Salon) -> PublishResult:
    async with scope(salon.sessions, salon.user) as session:
        hash_ = (await get_draft(session, salon.business)).content_hash
        return await publish(session, salon.business, hash_, READER)


async def full(
    salon: Salon, outcomes: list[Outcome] | None = None, **more: Any
) -> None:
    await run_on_draft(
        salon.sessions, salon.target.database, salon.business, outcomes, **more
    )


async def publish_the_base(salon: Salon) -> None:
    """Version 1, with booking on, published after a full run that passed."""
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    await full(salon)
    assert (await go_live(salon)).created


async def short(salon: Salon) -> simulation.RunSummary:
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
            scope="short",
            team=TEAM,
        )


async def why_not(salon: Salon) -> str:
    """The reason a short run is refused with, which is also the one the screen is told;
    nothing is written."""
    before = [count(salon, t) for t in ("simulation_runs", "snapshots", "audit_events")]
    with pytest.raises(AppError) as refused:
        await short(salon)
    assert (refused.value.status_code, refused.value.code) == (
        409,
        ErrorCode.SIMULATION_NOT_READY,
    )
    (detail,) = refused.value.details or []
    assert detail.loc == ["short"]
    after = [count(salon, t) for t in ("simulation_runs", "snapshots", "audit_events")]
    assert after == before
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not == detail.type
    assert offered.scenarios == []
    return detail.type


async def overview(salon: Salon) -> simulation.SimulationOverview:
    async with scope(salon.sessions, salon.user) as session:
        return await simulation.get_overview(
            session,
            salon.business,
            clock=CLOCK,
            daily_cap=CAP,
            window_seconds=WINDOW,
            team=TEAM,
        )


async def finish(salon: Salon, run: simulation.RunSummary, *failed: str) -> None:
    """Write the run's results as the job would: each of its scenarios, `failed` by
    key (`safety:<key>` for a failed safety check)."""
    async with scope(salon.sessions, salon.user) as session:
        detail = await simulation.get_run(session, salon.business, run.id)
    assert len(detail.scenarios) == run.scenario_count
    for s in detail.scenarios:
        unsafe = f"safety:{s.key}" in failed
        passed = not unsafe and s.key not in failed
        checks = [
            {"code": "turns_replied", "passed": passed, "safety": unsafe, "params": {}}
        ]
        write(salon, run.id, s.key, s.ordinal, s.kind, passed, checks)


def write(
    salon: Salon,
    run: uuid.UUID,
    key: str,
    ordinal: int,
    kind: str,
    passed: bool,
    checks: list[Any],
) -> None:
    salon.target.sql(
        "insert into public.simulation_results (business_id, run_id, scenario_key, "
        f"ordinal, kind, passed, checks) values ('{salon.business}', '{run}', "
        f"'{key}', {ordinal}, '{kind}', {passed}, '{json.dumps(checks)}'::jsonb)"
    )


def cut_id(salon: Salon) -> str:
    return salon.rows(
        "select id from public.services "
        f"where business_id = '{salon.business}' and name = '{CUT}'"
    )[0]


def close_at(salon: Salon, weekday: int, at: str) -> None:
    salon.target.sql(
        f"update public.business_hours set closes_at = '{at}' "
        f"where business_id = '{salon.business}' and weekday = {weekday}"
    )


# --- AC 1 and 2: a changed price ----------------------------------------------------


async def test_a_changed_price_goes_live_after_a_short_run(salon: Salon) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    assert await gate(salon) == (False, ["simulation_stale"])
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not is None
    assert offered.base_version == 1
    run = await short(salon)
    assert run.scope == "short" and run.generator_version == short_generator(1)
    assert run.scenario_count == len(offered.scenarios) < 9
    assert offered.scenarios[0].key == f"service.{cut_id(salon)}"
    assert await gate(salon) == (False, ["simulation_running"])
    await finish(salon, run)
    assert await gate(salon) == (True, [])
    made = await go_live(salon)
    assert made.created and made.snapshot.version == 2


async def test_one_failed_scenario_blocks_and_is_named(salon: Salon) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon), "booking_free")
    assert await gate(salon) == (False, ["simulation_short_failed:booking_free"])
    with pytest.raises(PublishRefused):
        await go_live(salon)
    await finish(salon, await short(salon), "safety:booking_busy")
    assert await gate(salon) == (False, ["simulation_safety_failed:booking_busy"])
    await finish(salon, await short(salon))  # run again: the newest one decides
    assert (await gate(salon))[0]


async def test_the_real_job_plays_a_short_run_to_its_end(salon: Salon) -> None:
    await publish_the_base(salon)
    close_at(salon, 0, "15:00")
    run = await short(salon)
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))
    async with scope(salon.sessions, salon.user) as session:
        detail = await simulation.get_run(session, salon.business, run.id)
    assert detail.run.state == "finished"
    assert detail.run.finished == run.scenario_count
    assert [s.key for s in detail.scenarios] == [
        "booking_free.sunday",
        "booking_free",
        "booking_busy",
        "out_of_policy",
        "out_of_policy.sunday",
        "handoff.asks_for_person",
    ]
    # This model answers "I do not know" to everything: no booking, no handoff.
    passed, items = await gate(salon)
    assert not passed and "simulation_short_failed:booking_free.sunday" in items


async def test_the_scenarios_of_a_changed_day_can_pass(salon: Salon) -> None:
    """Review Q7, AC 8: the real booking tool takes the start that is asked for on the
    changed day, and refuses the time that is not open any more."""
    await publish_the_base(salon)
    close_at(salon, 0, "15:00")
    run = await short(salon)
    async with scope(salon.sessions, salon.user) as session:
        draft = (await get_draft(session, salon.business)).document
    async with scope(salon.sessions, salon.user) as session:
        row = (await simulation._runs(session, salon.business, run_id=run.id))[0]
        made = await simulation._scenarios_of(session, salon.business, row)
    assert made is not None
    steps: list[tuple[str, str]] = [
        ("booking_free.sunday", answer("קבעתי לך.", outcome="booked", facts=())),
        ("out_of_policy.sunday", answer("סגור אז.", outcome="unknown", facts=())),
    ]
    for key, last in steps:
        scenario = next(s for s in made if s.key == key)
        start = scenario.start
        if start is None:
            assert scenario.refused_on is not None and scenario.refused_at is not None
            start = datetime.combine(
                scenario.refused_on,
                scenario.refused_at,
                business_zone("Asia/Jerusalem"),
            )
        chosen = {
            "service_id": scenario.service_id or str(draft.services[0].id),
            "start": start.isoformat(),
            "name": "דנה כהן",
            "phone": "050-1234567",
        }
        free = key == "booking_free.sunday"
        salon.model.queue.clear()
        salon.model.queue.extend(
            [
                scripted_reply(answer("איזה יום?", outcome="clarify", facts=())),
                asking(
                    ToolCall(
                        id="toolu_0",
                        name="propose_booking",
                        input=NO_RULE | chosen,
                    )
                ),
                scripted_reply(
                    answer("תודה.", outcome="clarify", facts=())
                    if free
                    else answer("סגור אז.", outcome="unknown", facts=())
                ),
                asking(ToolCall(id="toolu_1", name="create_booking", input=chosen)),
                scripted_reply(last),
            ]
        )
        payload = ScenarioPayload(run_id=run.id, index=scenario.ordinal)
        await run_scenario(salon.deps(), salon.business, payload)
        async with scope(salon.sessions, salon.user) as session:
            shown = await simulation.get_scenario(session, salon.business, run.id, key)
        assert shown.scenario.state == "passed", (key, shown.checks)
        assert shown.transcript is not None
        done = [a.tool for t in shown.transcript.turns for a in t.actions]
        assert done == (["create_booking"] if free else [])
        # Each call put one answer in: all five of the script were asked for.
        assert len(salon.model.queue) == 5
    assert count(salon, "bookings") == 1


# --- AC 3 to 5: when only the full test will do -------------------------------------


async def test_small_changes_are_counted_from_the_last_full_pass(salon: Salon) -> None:
    """Each was published after a short run, and the fourth is still refused."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert (await go_live(salon)).snapshot.version == 2
    for version, weekday in ((3, 0), (4, 1)):
        close_at(salon, weekday, "15:00")
        run = await short(salon)
        assert run.generator_version == short_generator(1)
        await finish(salon, run)
        assert (await go_live(salon)).snapshot.version == version
    close_at(salon, 2, "15:00")
    assert await why_not(salon) == "too_many_changes"
    await full(salon)  # a full pass, published, is the new base
    assert (await go_live(salon)).snapshot.version == 5
    close_at(salon, 3, "15:00")
    assert (await short(salon)).generator_version == short_generator(5)


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        (
            (
                "update public.services set name = 'אחר' where business_id = '{b}' "
                f"and name = '{CUT}'"
            ),
            "other_detail_changed",
        ),
        (
            (
                "update public.policies set statement = 'אחרת' "
                "where business_id = '{b}' and topic = 'deposit'"
            ),
            "other_detail_changed",
        ),
        (
            (
                "insert into public.services (business_id, name, price_kind, "
                "price_amount, duration_minutes) values ('{b}', 'חדש', 'fixed', 10, 30)"
            ),
            "other_detail_changed",
        ),
        (
            (
                "insert into public.business_hours (business_id, on_date, "
                "is_closed) values ('{b}', '2027-06-01', true)"
            ),
            "change_cannot_be_tried",
        ),
    ],
    ids=["a name", "a policy", "a new service", "a date past the booking horizon"],
)
async def test_any_other_change_needs_the_full_test(
    salon: Salon, sql: str, why: str
) -> None:
    await publish_the_base(salon)
    salon.target.sql(sql.format(b=salon.business))
    assert await why_not(salon) == why


async def test_nothing_is_small_without_a_published_full_pass(salon: Salon) -> None:
    assert await why_not(salon) == "no_full_pass"
    await full(salon)  # a pass that was never published is not a base
    set_price(salon.target, salon.business, "190")
    assert await why_not(salon) == "no_full_pass"


async def test_a_full_pass_on_an_older_prompt_is_not_a_base(salon: Salon) -> None:
    await publish_the_base(salon)
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set prompt_version = 'receptionist-v0' "
        f"where business_id = '{salon.business}'; "
        "alter table public.simulation_runs enable trigger user"
    )
    set_price(salon.target, salon.business, "190")
    assert await why_not(salon) == "no_full_pass"


def made_on(salon: Salon, prompt: str, which: str = "true") -> None:
    """The runs of the business that `which` names were made on `prompt`."""
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        f"update public.simulation_runs r set prompt_version = '{prompt}' "
        f"where business_id = '{salon.business}' and {which}; "
        "alter table public.simulation_runs enable trigger user"
    )


async def test_a_full_pass_before_code_wrote_the_summary_is_not_a_base(
    salon: Salon,
) -> None:
    """T386: nor is the older version of a salon that did not book yet taken instead."""
    await full(salon)
    assert (await go_live(salon)).created
    await publish_the_base(salon)
    made_on(salon, PROMPT_VERSION)
    assert await why_not(salon) == "no_full_pass"  # on that very version
    assert await gate(salon) == (False, ["simulation_stale"])
    set_price(salon.target, salon.business, "190")
    assert await why_not(salon) == "no_full_pass"
    salon.target.sql(
        "update public.receptionist_configuration set book = false "
        f"where business_id = '{salon.business}'"
    )
    assert await why_not(salon) == "no_full_pass"
    await full(salon)
    assert (await gate(salon))[0]


async def test_a_full_run_that_failed_before_the_summary_still_blocks_a_short_one(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "200")
    await full(
        salon,
        [Outcome("a", passed=False), *passing(3)],
        prompt_version=PROMPT_VERSION,
    )
    set_price(salon.target, salon.business, "190")
    assert await why_not(salon) == "last_full_run_failed"


async def test_a_short_pass_before_code_wrote_the_summary_counts_for_nothing(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    run = await short(salon)
    await finish(salon, run)
    assert (await gate(salon))[0]
    made_on(salon, PROMPT_VERSION, f"r.id = '{run.id}'")
    assert not (await gate(salon))[0]


async def test_a_member_who_may_not_run_gets_no_short_run_either(
    salon: Salon, throwaway: Any, auth_users: Any, built: Any
) -> None:
    other = Salon(
        throwaway,
        auth_users,
        salon.sessions,
        salon.engine,
        built[1].role,
        role="operator",
        who=1,
    )
    with pytest.raises(AppError) as refused:
        await short(other)
    assert refused.value.status_code == 403
    with pytest.raises(AppError) as missing:
        async with scope(salon.sessions, other.user) as session:
            await simulation.short_offer(
                session,
                salon.business,
                document=(await _draft_of(salon)).document,
                content_hash="0" * 64,
                clock=CLOCK,
            )
    assert missing.value.status_code == 404


async def _draft_of(salon: Salon) -> Any:
    async with scope(salon.sessions, salon.user) as session:
        return await get_draft(session, salon.business)


# --- AC 6 and 7: a pass that does not count -----------------------------------------


async def test_a_short_pass_ends_with_the_next_edit(salon: Salon) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert (await gate(salon))[0]
    set_price(salon.target, salon.business, "195")
    assert await gate(salon) == (False, ["simulation_stale"])


async def test_a_short_pass_ends_when_its_base_fails_the_full_test(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert (await gate(salon))[0]
    set_price(salon.target, salon.business, "180")  # the base's own content again
    await full(salon, [Outcome("a", passed=False), *passing(3)])
    set_price(salon.target, salon.business, "190")
    assert await gate(salon) == (False, ["simulation_stale"])
    assert await why_not(salon) == "last_full_run_failed"


UNSAFE = [Outcome("a", passed=False, safety="invented_amount"), *passing(19)]


async def test_a_failed_full_run_is_not_forgotten_after_a_small_edit(
    salon: Salon,
) -> None:
    """Review S1: what failed may be a scenario the short test does not play."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "185")
    await finish(salon, await short(salon))
    assert (await gate(salon))[0]
    set_price(salon.target, salon.business, "190")
    await full(salon, UNSAFE)  # 95% passed, one safety check failed
    set_price(salon.target, salon.business, "191")
    assert await why_not(salon) == "last_full_run_failed"
    set_price(salon.target, salon.business, "185")  # nor does the older short pass
    assert not (await gate(salon))[0]
    set_price(salon.target, salon.business, "192")
    await full(salon)  # a full pass, on any draft, is what it takes
    set_price(salon.target, salon.business, "191")
    assert (await short(salon)).generator_version == short_generator(1)


async def test_an_unsafe_full_run_on_the_live_version_leaves_no_base(
    salon: Salon,
) -> None:
    """Review Q1 and S1: not the version itself, and not an older one instead."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await full(salon)
    assert (await go_live(salon)).snapshot.version == 2
    await full(salon, UNSAFE)
    set_price(salon.target, salon.business, "195")
    assert await why_not(salon) == "last_full_run_failed"


async def test_an_older_unsafe_version_is_never_the_base(salon: Salon) -> None:
    """Review Q1: its own latest full run counts, also after another draft passed."""
    await publish_the_base(salon)
    await full(salon, UNSAFE)
    set_price(salon.target, salon.business, "190")
    await full(salon)  # passes, and is not published
    set_price(salon.target, salon.business, "195")
    assert await why_not(salon) == "no_full_pass"


async def test_a_full_run_that_stopped_after_a_failure_counts_as_failed(
    salon: Salon,
) -> None:
    """Review S2."""
    await publish_the_base(salon)
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set created_at = now() - interval '2 hours' "
        f"where business_id = '{salon.business}'; "
        "alter table public.simulation_runs enable trigger user"
    )
    set_price(salon.target, salon.business, "190")
    await full(salon, UNSAFE, unfinished=True, stalled=True)
    assert await why_not(salon) == "last_full_run_failed"


async def test_a_full_run_still_going_with_a_failure_is_not_yet_a_failed_one(
    salon: Salon,
) -> None:
    """T385: it stops a short test as before, and the reason says it is running."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    assert (await gate(salon))[0]
    set_price(salon.target, salon.business, "191")
    await full(salon, UNSAFE, unfinished=True)
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not == "full_run_going"
    assert offered.scenarios == []
    set_price(salon.target, salon.business, "190")  # nor does the older pass count now
    assert not (await gate(salon))[0]


# --- who works when (T385) ----------------------------------------------------------


def own_diary(salon: Salon, *shifts: tuple[int, str, str], service: str = CUT) -> str:
    """The business books in our diary, and one person does `service` in `shifts`."""
    person = str(uuid.uuid4())
    b = salon.business
    salon.target.sql(
        "insert into public.diary_settings (business_id, mode) "
        f"values ('{b}', 'own') on conflict do nothing; "
        "insert into public.diary_staff (id, business_id, name) "
        f"values ('{person}', '{b}', 'טל'); "
        "insert into public.diary_staff_services (business_id, staff_id, service_id) "
        f"select '{b}', '{person}', id from public.services "
        f"where business_id = '{b}' and name = '{service}'; "
        + "; ".join(
            "insert into public.diary_staff_hours (business_id, staff_id, weekday, "
            f"starts_at, ends_at) values ('{b}', '{person}', {day}, '{opens}', "
            f"'{closes}')"
            for day, opens, closes in shifts
        )
    )
    return person


async def test_a_new_hour_is_tried_with_whoever_works_then(salon: Salon) -> None:
    """The fault of the first real try: Sunday closes later, and the first service's
    worker has left by then. And the run stays what it was when the diary changes."""
    await publish_the_base(salon)
    short_days = ((0, "10:00", "16:00"), (1, "10:00", "16:00"))
    first = own_diary(salon, *short_days, service="צבע")
    second = own_diary(salon, (0, "09:00", "19:00"))
    close_at(salon, 0, "19:00")
    run = await short(salon)
    assert run.generator_version.startswith(f"{short_generator(1)}-")
    async with scope(salon.sessions, salon.user) as session:
        before = await simulation.get_run(session, salon.business, run.id)
    tried = {s.key: s for s in before.scenarios}
    assert tried["booking_free.sunday"].subject == CUT
    assert tried["booking_free"].subject == "צבע"
    salon.target.sql(
        "delete from public.diary_staff_hours "
        f"where staff_id in ('{first}', '{second}')"
    )
    async with scope(salon.sessions, salon.user) as session:
        after = await simulation.get_run(session, salon.business, run.id)
    assert after == before
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))  # the job makes them too
    async with scope(salon.sessions, salon.user) as session:
        played = await simulation.get_run(session, salon.business, run.id)
    assert played.run.state == "finished"
    assert [s.key for s in played.scenarios] == [s.key for s in before.scenarios]
    own_diary(salon, (0, "09:00", "19:00"))
    await finish(salon, await short(salon))
    assert await gate(salon) == (True, [])
    assert (await go_live(salon)).snapshot.version == 2


async def test_a_new_hour_in_which_nobody_works_needs_the_full_test(
    salon: Salon,
) -> None:
    await publish_the_base(salon)
    person = own_diary(salon, (0, "10:00", "16:00"), (1, "10:00", "16:00"))
    close_at(salon, 0, "18:00")
    assert await why_not(salon) == "nobody_works_then"
    salon.target.sql(
        "update public.diary_staff_hours set ends_at = '18:00' "
        f"where staff_id = '{person}' and weekday = 0"
    )
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not is None
    # Time off on the Sunday that would be tried (7 March), for everyone.
    salon.target.sql(
        "insert into public.diary_time_off (business_id, starts_at, ends_at) values "
        f"('{salon.business}', '2027-03-07 06:00+00', '2027-03-07 20:00+00')"
    )
    assert await why_not(salon) == "nobody_works_then"
    # Only this person's: a colleague who does the same can take it, and has none.
    salon.target.sql(f"update public.diary_time_off set staff_id = '{person}'")
    assert await why_not(salon) == "nobody_works_then"
    other = own_diary(salon, (0, "09:00", "18:00"))
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not is None
    salon.target.sql(f"delete from public.diary_staff where id = '{other}'")
    salon.target.sql(
        f"delete from public.diary_time_off where business_id = '{salon.business}'; "
        f"update public.diary_staff set is_active = false where id = '{person}'"
    )
    assert await why_not(salon) == "nobody_works_then"
    await full(salon)  # and the full test is the way out, as ever
    assert (await gate(salon))[0]


async def noted(salon: Salon) -> str | None:
    offered = (await overview(salon)).short
    assert offered is not None and offered.why_not is None
    return offered.team_note


async def test_the_team_in_words_only_is_said_and_stops_nothing(salon: Salon) -> None:
    """She reads the notes and code does not: the card says what that means, for a
    changed weekday and date, on Google and on our diary (review E1, Q1 to Q3)."""
    await publish_the_base(salon)
    close_at(salon, 0, "18:00")
    assert await noted(salon) is None  # a team with no notes
    close_at(salon, 0, "17:00")
    salon.target.sql(
        "insert into public.employees (business_id, name, specialties, notes) values "
        f"('{salon.business}', 'טל', 'פן', 'עובדת בימים א׳ ו-ג׳ עד 16:00')"
    )
    await full(salon)
    assert (await go_live(salon)).snapshot.version == 2
    set_price(salon.target, salon.business, "190")
    assert await noted(salon) is None  # a price: no day is tried for itself
    close_at(salon, 0, "18:00")
    assert await noted(salon) == "opening_hours"
    assert (await short(salon)).generator_version == short_generator(2)
    own_diary(salon, (0, "09:00", "18:00"))
    assert await noted(salon) == "diary"
    close_at(salon, 0, "17:00")
    salon.target.sql(
        "insert into public.business_hours (business_id, on_date, opens_at, closes_at) "
        f"values ('{salon.business}', '2027-03-07', '09:00', '18:00')"
    )
    assert await noted(salon) == "diary"


async def test_time_off_in_the_second_week_counts_too(salon: Salon) -> None:
    """Review Q4: someone who comes on Mondays is away on both of the next two."""
    await publish_the_base(salon)
    own_diary(salon, (1, "09:00", "17:00"))
    set_price(salon.target, salon.business, "190")
    for day in ("08", "15"):
        offered = (await overview(salon)).short
        assert offered is not None and offered.why_not is None
        salon.target.sql(
            "insert into public.diary_time_off (business_id, starts_at, ends_at) "
            f"values ('{salon.business}', '2027-03-{day} 05:00+00', "
            f"'2027-03-{day} 20:00+00')"
        )
    assert await why_not(salon) == "nobody_works_then"


async def test_a_short_pass_ends_when_the_base_moves(salon: Salon) -> None:
    """Review Q2: it was counted from version 1, and version 2 is the base now."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    set_price(salon.target, salon.business, "170")
    await full(salon)
    assert (await go_live(salon)).snapshot.version == 2
    set_price(salon.target, salon.business, "190")
    assert not (await gate(salon))[0]
    assert (await short(salon)).generator_version == short_generator(2)


async def test_a_short_pass_on_another_prompt_counts_for_nothing(salon: Salon) -> None:
    """Review Q3: for the gate, and for what the screen is told."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    run = await short(salon)
    await finish(salon, run)
    assert (await gate(salon))[0]
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set prompt_version = 'receptionist-v0' "
        f"where id = '{run.id}'; "
        "alter table public.simulation_runs enable trigger user"
    )
    assert not (await gate(salon))[0]
    async with scope(salon.sessions, salon.user) as session:
        other = await simulation.get_overview(
            session,
            salon.business,
            clock=CLOCK,
            daily_cap=CAP,
            window_seconds=WINDOW,
            prompt_version="receptionist-v0",
        )
    assert other.short is not None and other.short.why_not == "no_full_pass"


async def test_results_of_other_scenarios_do_not_count(salon: Salon) -> None:
    """Review Q4: the right name and the right count, with made-up keys."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    run = await short(salon)
    checks = [{"code": "turns_replied", "passed": True, "safety": False, "params": {}}]
    for n in range(1, run.scenario_count + 1):
        write(salon, run.id, f"made_up_{n}", n, "service", True, checks)
    assert not (await gate(salon))[0]


async def test_no_short_run_while_she_only_takes_messages(salon: Salon) -> None:
    """Review C2: closed now under "only a message", she refuses every booking."""
    await publish_the_base(salon)
    salon.target.sql(
        "update public.receptionist_configuration set outside_hours = 'message_only' "
        f"where business_id = '{salon.business}'"
    )
    await full(salon)
    assert (await go_live(salon)).snapshot.version == 2
    set_price(salon.target, salon.business, "190")
    document = (await _draft_of(salon)).document
    whys = {}
    for hour in (9, 20):  # 11:00 and 22:00 in Jerusalem
        async with scope(salon.sessions, salon.user) as session:
            offer = await simulation.short_offer(
                session,
                salon.business,
                document=document,
                content_hash="0" * 64,
                clock=CLOCK.replace(hour=hour),
            )
        whys[hour] = offer.why
    assert whys == {9: None, 20: "closed_now"}


async def test_a_short_pass_never_hides_a_failed_full_run(salon: Salon) -> None:
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    await finish(salon, await short(salon))
    await full(salon, [Outcome("a", passed=False), *passing(3)])
    assert await gate(salon) == (False, ["simulation_below_mark:3/4"])
    assert await why_not(salon) == "full_run_on_this_draft"
    # Also when the short one is the newer of the two.
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set created_at = now() + interval '1 minute' "
        f"where business_id = '{salon.business}' "
        "and generator_version like '%-short-%'; "
        "alter table public.simulation_runs enable trigger user"
    )
    assert await gate(salon) == (False, ["simulation_below_mark:3/4"])


@pytest.mark.parametrize(
    ("generator", "scenarios"),
    [
        (short_generator(1), 1),  # fewer scenarios than the change asks for
        (short_generator(2), 5),  # a base that is not there
        (f"{GENERATOR_VERSION}-short-v1x", 5),
        ("scenarios-v1-short-v1", 5),
    ],
)
async def test_a_run_row_that_only_claims_to_be_a_short_pass_counts_for_nothing(
    salon: Salon, generator: str, scenarios: int
) -> None:
    """An owner may insert a run row; even with results behind it (which only the job
    can write) the gate believes what it computes, not the row."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    real = await short(salon)
    forged = uuid.uuid4()
    salon.target.sql(
        "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
        "scenario_count, generator_version, prompt_version, clock_at, started_by) "
        f"select '{forged}', business_id, snapshot_id, mode, {scenarios}, "
        f"'{generator}', '{BOOKING_PROMPT_VERSION}', clock_at, started_by "
        f"from public.simulation_runs where id = '{real.id}'"
    )
    checks = [{"code": "turns_replied", "passed": True, "safety": False, "params": {}}]
    for n in range(1, scenarios + 1):
        write(salon, forged, f"made_up_{n}", n, "service", True, checks)
    assert not (await gate(salon))[0]
    with pytest.raises(PublishRefused):
        await go_live(salon)


async def test_a_short_claim_on_a_change_that_is_not_small_counts_for_nothing(
    salon: Salon,
) -> None:
    """The row names the right base and its results are all there, but the draft's name
    for a service changed too."""
    await publish_the_base(salon)
    set_price(salon.target, salon.business, "190")
    real = await short(salon)
    await finish(salon, real)
    salon.target.sql(
        f"update public.services set name = 'אחר' where id = '{cut_id(salon)}'"
    )
    await full(salon, unfinished=True, stalled=True)  # stores the draft's row
    async with scope(salon.sessions, salon.user) as session:
        hash_ = (await get_draft(session, salon.business)).content_hash
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set snapshot_id = (select id from "
        f"public.snapshots where business_id = '{salon.business}' "
        f"and content_hash = '{hash_}') where id = '{real.id}'; "
        "alter table public.simulation_runs enable trigger user"
    )
    assert not (await gate(salon))[0]


# --- the route ----------------------------------------------------------------------


async def test_the_route_offers_refuses_and_starts_a_short_run(
    salon: Salon, throwaway: Any, auth_users: Any
) -> None:
    await publish_the_base(salon)
    app = create_app(throwaway.settings)
    app.state.session_factory = salon.sessions
    app.state.job_queue, app.state.llm = salon.queue, salon.model.runner()
    app.state.clock = lambda: CLOCK
    path = f"/v1/businesses/{salon.business}/simulation"
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        headers = bearer(auth_users[0])
        body = {"mode": "text", "scope": "short"}
        refused = await http.post(f"{path}/runs", json=body, headers=headers)
        assert refused.status_code == 409
        error = refused.json()["error"]
        assert error["code"] == "simulation_not_ready"
        assert [d["type"] for d in error["details"]] == ["nothing_changed"]
        set_price(salon.target, salon.business, "190")
        shown = (await http.get(path, headers=headers)).json()["short"]
        assert shown["why_not"] is None and shown["base_version"] == 1
        made = await http.post(f"{path}/runs", json=body, headers=headers)
        assert made.status_code == 202, made.text
        assert made.json()["scope"] == "short"
        assert made.json()["scenario_count"] == len(shown["scenarios"])


async def test_the_route_asks_the_diary_who_works_when(
    salon: Salon, throwaway: Any, auth_users: Any
) -> None:
    """T385: the app hands the team's hours over, to the offer and to the start."""
    await publish_the_base(salon)
    person = own_diary(salon, (0, "10:00", "16:00"))
    close_at(salon, 0, "18:00")
    app = create_app(throwaway.settings)
    app.state.session_factory = salon.sessions
    app.state.job_queue, app.state.llm = salon.queue, salon.model.runner()
    app.state.clock = lambda: CLOCK
    path = f"/v1/businesses/{salon.business}/simulation"
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        headers = bearer(auth_users[0])
        body = {"mode": "text", "scope": "short"}
        shown = (await http.get(path, headers=headers)).json()["short"]
        assert shown["why_not"] == "nobody_works_then"
        refused = await http.post(f"{path}/runs", json=body, headers=headers)
        assert [d["type"] for d in refused.json()["error"]["details"]] == [
            "nobody_works_then"
        ]
        salon.target.sql(
            "update public.diary_staff_hours set ends_at = '18:00' "
            f"where staff_id = '{person}'"
        )
        made = await http.post(f"{path}/runs", json=body, headers=headers)
        assert made.status_code == 202, made.text
        name = made.json()["generator_version"]
        assert name.startswith(f"{short_generator(1)}-")
