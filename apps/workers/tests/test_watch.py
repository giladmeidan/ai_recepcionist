"""What the watch decides (T381): the pure function, every database number given."""

import asyncio
import uuid
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.alerts import ALERT_KINDS
from aibos_api.core.settings import Settings
from aibos_api.core.watch_store import Incident, Numbers
from aibos_workers.watch import State, decide
from aibos_workers.worker import tick_forever
from pydantic import SecretStr

SETTINGS = Settings(
    _env_file=None,
    database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
    supabase_url="http://127.0.0.1:54321",
)
CAP = Decimal(10)
BOTH = ("customers", "background")

QUIET = Numbers(
    lanes={"customers": 5.0, "background": 5.0},
    model_calls=0,
    model_failures=0,
    auth_failures=0,
    cap_refusals=0,
    recent_failure=False,
    ok_since_failure=False,
    ok_since_auth_failure=False,
    turn_jobs_failed=0,
    jobs_failed=0,
    connections=(),
    connections_cut=False,
)


def states(
    numbers: Numbers | None = QUIET,
    *,
    waiting: int | None = 0,
    served: tuple[str, ...] = ("customers",),
    uptime: float = 1000.0,
    spend: Decimal | None = Decimal(0),
    since_look: float = 30.0,
    open_: tuple[Incident, ...] = (),
) -> dict[str, State]:
    found = decide(
        numbers,
        waiting,
        SETTINGS,
        served=served,
        uptime=uptime,
        spend=spend,
        cap=CAP,
        since_look=since_look,
        open_incidents=open_,
    )
    return {one.incident.kind: one.state for one in found}


def test_a_quiet_system_raises_nothing() -> None:
    assert set(states().values()) == {State.CLEAR}
    assert set(states()) == set(ALERT_KINDS) - {"connection_refused"}


@pytest.mark.parametrize(
    ("served", "silent"),
    [(("customers",), "background"), (("background",), "customers")],
)
def test_the_other_lane_is_accused_when_its_beat_is_old_or_was_never_there(
    served: tuple[str, ...], silent: str
) -> None:
    for lanes in ({served[0]: 1.0, silent: 121.0}, {served[0]: 1.0}):
        found = states(replace(QUIET, lanes=lanes), served=served)
        assert found[f"{silent}_lane_silent"] is State.ACTIVE
        assert found[f"{served[0]}_lane_silent"] is State.CLEAR
    at_the_limit = states(replace(QUIET, lanes={silent: 120.0}), served=served)
    assert at_the_limit[f"{silent}_lane_silent"] is State.CLEAR


def test_a_lane_just_started_does_not_accuse_the_other_for_two_minutes() -> None:
    old = replace(QUIET, lanes={"background": 5000.0})
    early = states(old, served=("background",), uptime=119)
    assert early["customers_lane_silent"] is State.UNKNOWN  # neither opens nor closes
    late = states(old, served=("background",), uptime=121)
    assert late["customers_lane_silent"] is State.ACTIVE
    # One that is back within the grace is clear at once.
    assert states(uptime=1)["background_lane_silent"] is State.CLEAR


def test_one_process_of_both_lanes_accuses_neither() -> None:
    found = states(replace(QUIET, lanes={}), served=BOTH)
    assert found["customers_lane_silent"] is found["background_lane_silent"]
    assert found["customers_lane_silent"] is State.CLEAR


def test_any_number_of_waiting_messages_is_one_alert() -> None:
    found = decide(
        QUIET,
        200,
        SETTINGS,
        served=BOTH,
        uptime=1000,
        spend=Decimal(0),
        cap=CAP,
        since_look=30,
        open_incidents=(),
    )
    (active,) = [one for one in found if one.state is State.ACTIVE]
    assert active.incident == Incident("message_unanswered", None, None)
    assert active.count == 200


def model(**numbers: Any) -> State:
    return states(replace(QUIET, **numbers))["model_failing"]


def test_the_model_is_failing_at_three_failures_and_half_the_calls() -> None:
    failing = {"recent_failure": True}
    assert model(model_calls=6, model_failures=3, **failing) is State.ACTIVE
    # Two failures are not three, and three of seven are not half: neither opens, and
    # with no answer since, neither closes an open one.
    assert model(model_calls=2, model_failures=2, **failing) is State.UNKNOWN
    assert model(model_calls=7, model_failures=3, **failing) is State.UNKNOWN
    assert (
        model(model_calls=7, model_failures=3, ok_since_failure=True, **failing)
        is State.CLEAR
    )
    # No failure for the quiet time: over.
    assert model() is State.CLEAR


def test_one_refused_key_is_an_alert_at_once_until_a_call_is_answered() -> None:
    refused = {"model_calls": 1, "model_failures": 1, "auth_failures": 1}
    assert model(**refused, recent_failure=True) is State.ACTIVE
    assert (
        model(
            **refused,
            recent_failure=True,
            ok_since_failure=True,
            ok_since_auth_failure=True,
        )
        is State.CLEAR
    )


def test_the_spend_cap_is_reached_by_the_sum_or_by_refusals_near_it() -> None:
    def spend(spent: str | None, refusals: int = 0) -> State:
        return states(
            replace(QUIET, cap_refusals=refusals),
            spend=None if spent is None else Decimal(spent),
        )["spend_cap_reached"]

    assert spend("10") is State.ACTIVE
    assert spend("9.5", 4) is State.ACTIVE  # the next call's reservation does not fit
    assert spend("9.5") is State.UNKNOWN
    assert spend("3", 4) is State.CLEAR  # a budget of one business or conversation
    assert spend("8.9") is State.CLEAR
    assert spend(None, 4) is State.UNKNOWN  # the sum could not be read


def test_a_job_failed_for_good_is_an_alert_while_the_hour_holds_it() -> None:
    assert states(replace(QUIET, jobs_failed=2))["job_failed"] is State.ACTIVE
    assert states()["job_failed"] is State.CLEAR


def test_a_customer_s_turn_that_failed_is_a_kind_of_its_own() -> None:
    other = states(replace(QUIET, jobs_failed=1))
    assert other["turn_job_failed"] is State.CLEAR
    turn = states(replace(QUIET, turn_jobs_failed=1))
    assert turn["turn_job_failed"] is State.ACTIVE
    assert turn["job_failed"] is State.CLEAR


def test_what_could_not_be_read_is_left_as_it_was_and_the_rest_is_decided() -> None:
    no_waiting = states(replace(QUIET, jobs_failed=1), waiting=None)
    assert no_waiting["message_unanswered"] is State.UNKNOWN
    assert no_waiting["job_failed"] is State.ACTIVE
    no_numbers = states(None, waiting=4, open_=(Incident("job_failed", None, None),))
    assert no_numbers == {
        "message_unanswered": State.ACTIVE,
        "watch_stale": State.UNKNOWN,
    }


@pytest.mark.parametrize("unread", ["numbers", "waiting", "spend"])
def test_a_watch_that_has_not_read_everything_for_five_minutes_says_so(
    unread: str,
) -> None:
    missing: Any = {unread: None}
    assert states(since_look=301, **missing)["watch_stale"] is State.ACTIVE
    assert states(since_look=300, **missing)["watch_stale"] is State.UNKNOWN
    # A look that reads everything ends it, however long it was.
    assert states(since_look=9000)["watch_stale"] is State.CLEAR


def test_by_default_a_deploy_is_silent_and_a_dead_lane_is_told_in_three_minutes() -> (
    None
):
    # A deploy under 2 minutes, counted from the clean stop's beat, is within the limit.
    assert SETTINGS.watch_lane_silent_seconds >= 120
    # A dead lane: its last beat is at most a beat old, the other looks once an
    # interval, and the mail leaves at once (`worker.watch_loops`).
    assert (
        SETTINGS.watch_lane_silent_seconds
        + SETTINGS.watch_interval_seconds
        + 2 * SETTINGS.alert_smtp_timeout_seconds
        <= 180
    )
    assert SETTINGS.watch_beat_seconds <= 15


def test_each_refused_connection_is_one_alert_and_closes_when_it_is_fine() -> None:
    first = (uuid.uuid4(), uuid.uuid4())
    second = (uuid.uuid4(), uuid.uuid4())
    fine = Incident("connection_refused", uuid.uuid4(), uuid.uuid4())

    def found(cut: bool) -> list[tuple[Any, State]]:
        return [
            (one.incident.connection_id, one.state)
            for one in decide(
                replace(QUIET, connections=(first, second), connections_cut=cut),
                0,
                SETTINGS,
                served=BOTH,
                uptime=1000,
                spend=Decimal(0),
                cap=CAP,
                since_look=30,
                open_incidents=(fine,),
            )
            if one.incident.kind == "connection_refused"
        ]

    assert found(cut=False) == [
        (first[1], State.ACTIVE),
        (second[1], State.ACTIVE),
        (fine.connection_id, State.CLEAR),
    ]
    assert found(cut=True)[2] == (fine.connection_id, State.UNKNOWN)


@pytest.mark.anyio
async def test_what_a_look_raises_wakes_the_mail_loop_and_a_stop_still_ends_it() -> (
    None
):
    stop, wake = asyncio.Event(), asyncio.Event()
    ran: asyncio.Queue[None] = asyncio.Queue()

    async def send() -> None:
        wake.clear()
        ran.put_nowait(None)

    loop = asyncio.ensure_future(
        tick_forever(send, 3600, stop, what="alert mail", wake=wake)
    )
    async with asyncio.timeout(5):
        await ran.get()
        wake.set()
        await ran.get()  # long before the hour
        stop.set()
        await loop
    assert ran.empty()
