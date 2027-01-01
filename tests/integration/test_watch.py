"""The watch's database side (T381, ADR-051): who may call its functions, what counts
as a message left waiting, how often one is picked up, one open incident however many
watch, and the job role's two "last check" columns. On a throwaway database with every
migration; rows are aged, nothing waits."""

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from aibos_api.core.jobs.port import JobDefinition
from aibos_api.modules.channels.inbox import NOT_TAKEN_SQL
from aibos_api.modules.channels.jobs import WHATSAPP_TURN
from aibos_api.modules.simulation.jobs import SIMULATION_SCENARIO
from aibos_api.modules.sources.jobs import EXTRACT, READ_WEBSITE

from tests.integration.test_businesses import AuthUsers
from tests.integration.test_queue_schema import set_job_business_sql
from tests.support.throwaway_db import (
    JobPrincipal,
    login_connection,
    throwaway_database_with_principal,
)
from tests.support.watch_world import PLANTED, Salon, World

NUMBERS = "select private.watch_numbers(3600, 600, 3600)"
UNANSWERED = "select private.watch_waiting(300)"
PICKUP = "select contact_id from private.watch_pickup(300, 3, 100)"
WORKER_CALLS = (
    "select private.watch_beat(array['customers', 'background', 'look'])",
    "select private.watch_look_age()",
    UNANSWERED,
    NUMBERS,
    PICKUP,
    "select * from private.watch_incidents()",
    "select private.watch_open('job_failed', null, null, 1, 21600)",
    "select * from private.watch_close('job_failed', null)",
    "select * from private.watch_remind(21600)",
    "select * from private.watch_claim_mail(300)",
    f"select private.watch_mail_done(array['{uuid.uuid4()}']::uuid[], 'started', true)",
)
HEALTH = "select private.service_health(120, 300)"
TABLES = ("watch_beats", "watch_incidents", "watch_pickups")


@pytest.fixture(scope="module")
def principal_db(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        "t381_", auth_user_ids=[user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def world(
    principal_db: tuple[str, JobPrincipal], auth_users: AuthUsers
) -> Iterator[World]:
    made = World(principal_db[0], auth_users[0].id)
    made.clear()
    yield made
    made.clear()


@pytest.fixture
def worker(
    principal_db: tuple[str, JobPrincipal],
) -> Iterator[psycopg.Connection[Any]]:
    with login_connection(*principal_db) as connection:
        connection.autocommit = True
        yield connection


@pytest.fixture
def api(principal_db: tuple[str, JobPrincipal]) -> Iterator[psycopg.Connection[Any]]:
    with login_connection(*principal_db, api=True) as connection:
        connection.autocommit = True
        yield connection


def one(connection: psycopg.Connection[Any], statement: str) -> Any:
    row = connection.execute(statement).fetchone()
    assert row is not None
    return row[0]


def every(connection: psycopg.Connection[Any], statement: str) -> list[tuple[Any, ...]]:
    return connection.execute(statement).fetchall()


def refused(connection: psycopg.Connection[Any], statement: str, code: str) -> None:
    with pytest.raises(psycopg.Error) as error:
        connection.execute(statement)
    assert error.value.sqlstate == code, statement


def unanswered(worker: psycopg.Connection[Any]) -> int:
    return int(one(worker, UNANSWERED))


# Who may call what --------------------------------------------------------------------


def test_the_worker_s_login_alone_calls_the_watch_s_functions(
    world: World,
    worker: psycopg.Connection[Any],
    api: psycopg.Connection[Any],
) -> None:
    for statement in WORKER_CALLS:
        worker.execute(statement)
        refused(api, statement, "42501")
    api.execute(HEALTH)
    refused(worker, HEALTH, "42501")
    # The definition the functions share is nobody's to call.
    for connection in (worker, api):
        refused(connection, "select * from private.watch_unanswered(300)", "42501")
        for table in TABLES:
            refused(connection, f"select * from private.{table}", "42501")
            refused(connection, f"delete from private.{table}", "42501")


def test_a_job_and_a_signed_in_user_may_call_none_of_them(
    world: World,
    principal_db: tuple[str, JobPrincipal],
) -> None:
    for api_login, role in ((False, principal_db[1].role), (True, "authenticated")):
        with login_connection(*principal_db, api=api_login) as connection:
            connection.autocommit = True
            connection.execute(f"set role {role}")
            for statement in (*WORKER_CALLS, HEALTH):
                refused(connection, statement, "42501")


SOME_ID = uuid.UUID(int=1)


@pytest.mark.parametrize(
    "statement",
    [
        "select private.watch_beat(array['everything'])",
        "select private.watch_beat(array[]::text[])",
        "select private.watch_beat(null)",
        "select private.watch_waiting(0)",
        "select private.watch_waiting(null)",
        "select private.watch_numbers(30, 600, 3600)",
        "select private.watch_numbers(100000, 600, 3600)",
        "select private.watch_numbers(3600, 7200, 7200)",
        "select private.watch_numbers(3600, 600, 60)",
        "select private.watch_numbers(3600, null, 3600)",
        "select * from private.watch_pickup(0, 3, 100)",
        "select * from private.watch_pickup(300, 11, 100)",
        "select * from private.watch_pickup(300, 3, 100000)",
        "select private.watch_open('anything', null, null, 1, 21600)",
        "select private.watch_open(null, null, null, 1, 21600)",
        "select private.watch_open('job_failed', null, null, -1, 21600)",
        "select private.watch_open('job_failed', null, null, null, 21600)",
        "select private.watch_open('job_failed', null, null, 1, 1)",
        f"select private.watch_open('job_failed', '{SOME_ID}', '{SOME_ID}', 1, 21600)",
        "select private.watch_open('connection_refused', null, null, 1, 21600)",
        f"select private.watch_open('connection_refused', null, '{SOME_ID}', 1, 21600)",
        "select * from private.watch_close('anything', null)",
        f"select * from private.watch_close('job_failed', '{SOME_ID}')",
        "select * from private.watch_close('connection_refused', null)",
        "select * from private.watch_remind(1)",
        "select * from private.watch_claim_mail(1)",
        "select private.watch_mail_done(null, 'started', true)",
        "select private.watch_mail_done(array[]::uuid[], 'started', true)",
        f"select private.watch_mail_done(array['{SOME_ID}']::uuid[], 'sometime', true)",
        "select private.service_health(1, 300)",
        "select private.service_health(120, 1)",
    ],
)
def test_an_argument_out_of_range_is_refused(
    statement: str,
    worker: psycopg.Connection[Any],
    api: psycopg.Connection[Any],
) -> None:
    connection = api if "service_health" in statement else worker
    refused(connection, statement, "22023")


# What waits for an answer -------------------------------------------------------------


def waiting(world: World, **salon: Any) -> tuple[Salon, uuid.UUID, str]:
    made = world.salon(**salon)
    contact = world.customer(made)
    return made, contact, world.message(made, contact)


def test_a_message_nobody_answered_for_five_minutes_is_counted(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    world.message(salon, contact, age=60)  # not waiting long enough
    assert unanswered(worker) == 1


def _blocked(world: World) -> None:
    salon, contact, _ = waiting(world)
    world.block(salon, contact)


def _written_while_blocked(world: World) -> None:
    salon, contact, _ = waiting(world)
    world.block(salon, contact, unblocked=100)


def _disabled_connection(world: World) -> None:
    waiting(world, status="disabled")


def _no_live_version(world: World) -> None:
    waiting(world, live=False)


def _waiting_for_a_person(world: World) -> None:
    salon = world.salon()
    contact = world.customer(salon)
    chat = world.conversation(salon, contact, age=1000)
    first = world.message(salon, contact, age=900)
    world.turn(salon, chat, [first], age=890)
    world.handoff(salon, chat)
    world.message(salon, contact)


def _outside_the_window(world: World) -> None:
    salon = world.salon()
    contact = world.customer(salon)
    world.message(salon, contact, age=90_000)
    world.message(salon, contact, age=400, sent=90_000)  # delivered a day late


def _never_to_be_answered(world: World) -> None:
    salon = world.salon()
    world.message(salon, world.customer(salon), handled="blocked")


def _put_off_by_the_limit(world: World) -> None:
    salon, contact, _ = waiting(world)
    world.job(salon, contact, delay=400)


@pytest.mark.parametrize(
    "case",
    [
        _blocked,
        _written_while_blocked,
        _disabled_connection,
        _no_live_version,
        _waiting_for_a_person,
        _outside_the_window,
        _never_to_be_answered,
        _put_off_by_the_limit,
    ],
)
def test_what_nobody_is_meant_to_answer_now_is_not_counted(
    case: Any, world: World, worker: psycopg.Connection[Any]
) -> None:
    case(world)
    assert unanswered(worker) == 0
    assert every(worker, PICKUP) == []


def test_a_job_that_is_due_and_not_running_does_not_hide_the_message(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    world.job(salon, contact, delay=-200)
    assert unanswered(worker) == 1


def test_a_job_queued_to_run_now_does_not_hide_the_message(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    world.job(salon, contact)  # as the pick-up queues it
    assert unanswered(worker) == 1


@pytest.mark.parametrize(
    ("failed", "counted"),
    [
        (None, 0),
        ({"code": "unavailable"}, 0),
        ({"code": "unavailable", "retry": True}, 1),
        ({"code": "unavailable", "retry": False}, 0),
        ({"code": "interrupted"}, 1),
        ({"code": "interrupted", "skipped": True}, 0),
    ],
)
def test_only_a_turn_that_took_nothing_leaves_its_message_waiting(
    failed: dict[str, Any] | None,
    counted: int,
    world: World,
    worker: psycopg.Connection[Any],
) -> None:
    salon, contact, wamid = waiting(world)
    chat = world.conversation(salon, contact)
    world.turn(salon, chat, [wamid], failed=failed)
    assert unanswered(worker) == counted


def test_a_message_waiting_for_its_retry_counts_although_its_job_is_put_off(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, wamid = waiting(world)
    chat = world.conversation(salon, contact)
    world.turn(salon, chat, [wamid], failed={"code": "overloaded", "retry": True})
    world.job(salon, contact, delay=600)
    assert unanswered(worker) == 1
    assert every(worker, PICKUP) == []  # it has a job


def test_a_chat_given_back_or_gone_quiet_is_waiting_again(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon = world.salon()
    contact = world.customer(salon)
    chat = world.conversation(salon, contact, age=100_000)
    world.handoff(salon, chat)
    world.message(salon, contact)
    assert unanswered(worker) == 1


def test_the_watch_and_the_worker_agree_on_which_messages_no_turn_took(
    world: World,
) -> None:
    """The SQL of the watch is a copy of `inbox.NOT_TAKEN_SQL` in another shape (once
    per contact, not once per message): on the same rows they answer the same."""
    salon = world.salon()
    expected: set[str] = set()

    def chat(*turns: dict[str, Any] | str | None) -> str:
        """A contact's message and the turns that took it, in one chat; "answered" or
        the payload of `turn_failed`."""
        contact = world.customer(salon)
        wamid = world.message(salon, contact)
        conversation = world.conversation(salon, contact)
        for number, end in enumerate(turns, 1):
            failed = None if end == "answered" else end
            assert failed is None or isinstance(failed, dict)
            world.turn(salon, conversation, [wamid], failed=failed, turn=number)
        return wamid

    interrupted = {"code": "interrupted"}
    retried = {"code": "unavailable", "retry": True}
    expected.add(chat())
    chat("answered")
    chat({"code": "unavailable"})
    chat({"code": "unavailable", "retry": False})
    expected.add(chat(retried))
    expected.add(chat(interrupted))
    chat({"code": "interrupted", "skipped": True})
    chat(retried, "answered")
    chat(interrupted, "answered")
    chat(retried, {"code": "internal_error"})
    expected.add(chat(retried, interrupted))

    # Answered in one chat of hers, interrupted in another.
    contact = world.customer(salon)
    wamid = world.message(salon, contact)
    for failed in (interrupted, None):
        world.turn(salon, world.conversation(salon, contact), [wamid], failed=failed)
    # Another contact's turn names her message: it took nothing of hers.
    contact = world.customer(salon)
    expected.add(wamid := world.message(salon, contact))
    world.turn(salon, world.conversation(salon, world.customer(salon)), [wamid])
    # Two of her messages, one taken.
    contact = world.customer(salon)
    taken, left = world.message(salon, contact), world.message(salon, contact)
    expected.add(left)
    world.turn(salon, world.conversation(salon, contact), [taken])
    # A payload a member could write: a lone value, and no list at all.
    for sources, answers in (("to_jsonb('{}'::text)", False), ("'7'::jsonb", True)):
        contact = world.customer(salon)
        wamid = world.message(salon, contact)
        if answers:
            expected.add(wamid)
        world.turn(salon, world.conversation(salon, contact), [wamid])
        world.sql(
            "update public.conversation_events set payload = jsonb_build_object("
            f"'sources', {sources.format(wamid)}) where kind = 'customer_message' "
            f"and payload -> 'sources' ? '{wamid}'"
        )

    worker_says = world.sql(
        "select m.provider_message_id from public.channel_messages m "
        f"where m.direction = 'inbound' and {NOT_TAKEN_SQL}"
    )
    watch_says = world.sql(
        "select m.provider_message_id from private.watch_unanswered(300) u "
        "join public.channel_messages m on m.id = u.message_id"
    )
    assert set(watch_says) == set(worker_says) == expected
    assert len(watch_says) == len(expected)


def a_long_history(world: World, contacts: int, messages: int, turns: int) -> None:
    """`contacts` with `messages` of the last day each, all but the first hundred of
    each taken by one of her `turns`."""
    salon = world.salon()
    per_turn = messages // turns
    for _ in range(contacts):
        contact = world.customer(salon)
        chat = world.conversation(salon, contact, age=80_000)
        world.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            f"provider_timestamp, received_at) select '{salon.business}', "
            f"'{salon.connection}', '{contact}', 'inbound', 'w.{contact}.' || g, "
            "'text', 'turn', 'x', now() - make_interval(secs => 400 + g * 3), "
            f"now() - make_interval(secs => 400 + g * 3) from "
            f"generate_series(1, {messages}) g"
        )
        world.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key, created_at) "
            f"select '{salon.business}', '{chat}', t * 2 - 1, t, 'customer_message', "
            "jsonb_build_object('sources', (select coalesce(jsonb_agg('w."
            f"{contact}.' || g), '[]') from generate_series((t - 1) * {per_turn} + 1, "
            f"t * {per_turn}) g where g > 100), 'text', 'x'), gen_random_uuid(), "
            f"now() - interval '200 seconds' from generate_series(1, {turns}) t; "
            "insert into public.conversation_events (business_id, conversation_id, "
            f"seq, turn, kind, payload, created_at) select '{salon.business}', "
            f"'{chat}', t * 2, t, 'reply', '{{\"text\": \"x\"}}', "
            f"now() - interval '200 seconds' from generate_series(1, {turns}) t"
        )


@pytest.mark.parametrize("analysed", [False, True])
def test_the_read_of_who_waits_grows_with_the_day_not_with_its_square(
    analysed: bool, world: World, worker: psycopg.Connection[Any]
) -> None:
    a_long_history(world, contacts=3, messages=20_000, turns=1_000)
    if analysed:
        world.sql("analyze public.channel_messages, public.conversation_events")
    for statement, answer in (
        (UNANSWERED, 300),
        (PICKUP.replace("contact_id", "count(*)"), 3),
    ):
        started = time.monotonic()
        assert one(worker, statement) == answer
        took = time.monotonic() - started
        print(f"{statement.split('(')[0]} analysed={analysed}: {took:.2f} s")
        # Measured well under a second; the watch gives a read 8 s.
        assert took < 4, statement


def test_the_read_of_who_waits_grows_with_the_contacts_not_with_their_square(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    """Ten thousand contacts, on tables the planner has no statistics of yet: a plan
    that joins one contact's rows to every contact's takes many seconds here."""
    salon = world.salon()
    b, each = salon.business, "generate_series(1, 10000) g"
    world.sql(
        "insert into public.contacts (id, business_id, phone, phone_verified) "
        f"select md5('c' || g)::uuid, '{b}', '+9725' || lpad(g::text, 8, '0'), true "
        f"from {each}; "
        "insert into public.conversations (id, business_id, snapshot_id, channel, "
        f"contact_id) select md5('v' || g)::uuid, '{b}', '{salon.snapshot}', "
        f"'whatsapp', md5('c' || g)::uuid from {each}; "
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "direction, provider_message_id, kind, handled_as, body, provider_timestamp, "
        f"received_at) select '{b}', '{salon.connection}', md5('c' || g)::uuid, "
        "'inbound', 'w.' || g || '.' || m, 'text', 'turn', 'x', "
        "now() - make_interval(secs => 400 + g), "
        f"now() - make_interval(secs => 400 + g) from {each}, generate_series(1, 2) m; "
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        f"turn, kind, payload, message_key) select '{b}', md5('v' || g)::uuid, 1, 1, "
        "'customer_message', jsonb_build_object('sources', "
        "jsonb_build_array('w.' || g || '.1')), gen_random_uuid() "
        f"from {each}"
    )
    started = time.monotonic()
    assert unanswered(worker) == 10_000
    assert time.monotonic() - started < 4


# Picking up ---------------------------------------------------------------------------


def age_pickups(world: World, seconds: int = 301) -> None:
    world.sql(
        "update private.watch_pickups set picked_at = picked_at "
        f"- interval '{seconds} seconds'"
    )


def test_a_waiting_message_gets_its_job_at_most_three_times(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    assert every(worker, PICKUP) == [(contact,)]
    assert every(worker, PICKUP) == []  # not twice within five minutes
    for _attempt in (2, 3):
        age_pickups(world)
        assert every(worker, PICKUP) == [(contact,)]
    age_pickups(world)
    assert every(worker, PICKUP) == []
    assert unanswered(worker) == 1  # still counted: somebody must look
    # A newer message of hers does not start the count again while the old one waits.
    world.message(salon, contact, age=301)
    assert every(worker, PICKUP) == []


def test_a_message_answered_in_between_starts_its_own_count(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, first = waiting(world)
    for _attempt in range(3):
        age_pickups(world)
        assert every(worker, PICKUP) == [(contact,)]
    chat = world.conversation(salon, contact)
    world.turn(salon, chat, [first])
    world.message(salon, contact, age=302)
    age_pickups(world)
    assert every(worker, PICKUP) == [(contact,)]
    assert world.sql("select attempts from private.watch_pickups") == ["1"]


@pytest.mark.parametrize("status", ["todo", "doing"])
def test_a_contact_whose_job_waits_or_runs_is_left_alone(
    status: str, world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    world.job(salon, contact, status=status, delay=-100)
    assert every(worker, PICKUP) == []


def test_two_watchers_at_once_pick_a_message_up_once(
    world: World, principal_db: tuple[str, JobPrincipal]
) -> None:
    for _ in range(5):
        waiting(world)
    found: list[list[tuple[Any, ...]]] = []

    def watch() -> None:
        with login_connection(*principal_db) as connection:
            connection.autocommit = True
            barrier.wait()
            found.append(every(connection, PICKUP))

    barrier = threading.Barrier(2)
    threads = [threading.Thread(target=watch) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sum(len(rows) for rows in found) == 5
    assert len({row for rows in found for row in rows}) == 5


def test_the_pickup_names_the_connection_her_newest_message_came_to(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world)
    rows = every(worker, "select * from private.watch_pickup(300, 3, 100)")
    assert rows == [(salon.business, salon.connection, contact)]


# The numbers --------------------------------------------------------------------------


def test_the_lanes_ages_are_read_from_their_beats(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    assert one(worker, NUMBERS)["lanes"] == {}
    worker.execute("select private.watch_beat(array['customers', 'background'])")
    world.sql(
        "update private.watch_beats set beat_at = now() - interval '200 seconds' "
        "where lane = 'background'"
    )
    lanes = one(worker, NUMBERS)["lanes"]
    assert float(lanes["customers"]) < 30
    assert float(lanes["background"]) >= 200
    worker.execute("select private.watch_beat(array['background'])")
    assert float(one(worker, NUMBERS)["lanes"]["background"]) < 30


def test_the_model_s_calls_of_the_window_are_counted(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon = world.salon()
    world.llm(salon, "ok", age=120, times=2)
    world.llm(salon, "overloaded", age=60, times=3)
    world.llm(salon, "cancelled", times=4)  # not the model's fault, not a call
    world.llm(salon, "budget_exceeded")
    world.llm(salon, "timeout", age=900)  # older than the window
    model = one(worker, NUMBERS)["model"]
    assert (model["calls"], model["failures"], model["cap_refusals"]) == (5, 3, 1)
    assert model["auth_failures"] == 0 and model["recent_failure"]
    assert not model["ok_since_failure"]
    world.llm(salon, "ok", age=1)
    assert one(worker, NUMBERS)["model"]["ok_since_failure"]


def test_a_refused_key_is_counted_and_a_later_answer_says_so(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon = world.salon()
    world.llm(salon, "auth_error", age=60)
    model = one(worker, NUMBERS)["model"]
    assert model["auth_failures"] == 1 and not model["ok_since_auth_failure"]
    world.llm(salon, "ok", age=30)
    assert one(worker, NUMBERS)["model"]["ok_since_auth_failure"]


def failed(worker: psycopg.Connection[Any]) -> tuple[int, int]:
    """(customers' turns, other jobs) that failed for good."""
    numbers = one(worker, NUMBERS)
    return numbers["turn_jobs_failed"], numbers["jobs_failed"]


def test_a_job_that_failed_for_good_in_the_last_hour_is_counted(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon = world.salon()
    contact = world.customer(salon)
    world.job(salon, contact, status="failed")
    (job,) = world.sql("select id from procrastinate.procrastinate_jobs")
    assert failed(worker) == (0, 0)  # no event says when
    world.sql(
        "insert into procrastinate.procrastinate_events (job_id, type, at) values "
        f"({job}, 'failed', now()), ({job}, 'failed', now())"
    )
    assert failed(worker) == (0, 1)
    world.sql(
        "update procrastinate.procrastinate_events set at = now() - interval '2 hours'"
    )
    assert failed(worker) == (0, 0)


def test_a_customer_s_turn_is_counted_apart_from_every_other_job(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    world.failed_job(WHATSAPP_TURN.name, attempts=1)  # also one given up at once
    assert failed(worker) == (1, 0)
    world.failed_job("billing.collect", attempts=1)
    assert failed(worker) == (1, 1)


@pytest.mark.parametrize(
    "job", [EXTRACT, READ_WEBSITE, SIMULATION_SCENARIO], ids=lambda job: job.name
)
def test_a_reading_or_a_simulation_counts_only_when_it_used_up_its_attempts(
    job: JobDefinition[Any], world: World, worker: psycopg.Connection[Any]
) -> None:
    world.failed_job(job.name, attempts=job.max_attempts - 1)
    assert failed(worker) == (0, 0)  # given up by its handler: by design
    world.failed_job(job.name, attempts=job.max_attempts)
    assert failed(worker) == (0, 1)  # it ran out: a crash


def test_a_job_with_junk_for_arguments_stops_no_read(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    world.failed_job(
        READ_WEBSITE.name,
        attempts=2,
        args='{"business_id": "junk", "payload": {"source_id": 7}}',
    )
    assert failed(worker) == (0, 1)


def test_only_a_real_active_connection_that_was_refused_is_listed(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    refused_salon = world.salon(simulated=False)
    fine = world.salon(simulated=False)
    local = world.salon()
    off = world.salon(simulated=False, status="disabled")
    for salon, code in (
        (refused_salon, "token_refused"),
        (fine, "ok"),
        (local, "token_refused"),
        (off, "number_not_found"),
    ):
        world.sql(
            "update public.channel_connections set last_checked_at = now(), "
            f"last_check_code = '{code}' where id = '{salon.connection}'"
        )
    assert one(worker, NUMBERS)["connections"] == [
        {
            "business_id": str(refused_salon.business),
            "connection_id": str(refused_salon.connection),
        }
    ]


def test_the_numbers_hold_no_name_phone_text_or_key(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon, contact, _ = waiting(world, simulated=False)
    world.llm(salon, "auth_error")
    said = str(one(worker, NUMBERS))
    assert not any(value in said for value in PLANTED)
    assert str(contact) not in said


# Incidents ----------------------------------------------------------------------------


def opened(connection: psycopg.Connection[Any], kind: str, count: int = 1) -> bool:
    return bool(
        one(
            connection,
            f"select private.watch_open('{kind}', null, null, {count}, 21600)",
        )
    )


def refused_again(connection: psycopg.Connection[Any], salon: Salon) -> bool:
    return bool(
        one(
            connection,
            "select private.watch_open('connection_refused', "
            f"'{salon.business}', '{salon.connection}', 1, 21600)",
        )
    )


def fine_again(
    connection: psycopg.Connection[Any], salon: Salon
) -> list[tuple[Any, ...]]:
    return every(
        connection,
        "select * from private.watch_close("
        f"'connection_refused', '{salon.connection}')",
    )


CLAIM = "select ids, phase, kind, count from private.watch_claim_mail(300)"


def sent(
    connection: psycopg.Connection[Any], ids: list[uuid.UUID], phase: str, ok: bool
) -> None:
    connection.execute(
        "select private.watch_mail_done(%s::uuid[], %s, %s)", (ids, phase, ok)
    )


def test_one_open_incident_however_many_watch(
    world: World,
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
) -> None:
    with login_connection(*principal_db) as other:
        # The first has not committed: the second waits for it, then finds it open.
        assert opened(other, "message_unanswered", 3)
        answers: list[bool] = []
        thread = threading.Thread(
            target=lambda: answers.append(opened(worker, "message_unanswered", 200))
        )
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive()
        other.commit()
        thread.join(timeout=30)
    assert answers == [False]
    assert world.sql("select count(*), max(count) from private.watch_incidents") == [
        "1|200"
    ]


def test_an_incident_closes_once_and_the_next_fault_is_a_new_one(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    assert opened(worker, "job_failed")
    closed = every(worker, "select count from private.watch_close('job_failed', null)")
    assert closed == [(1,)]
    assert every(worker, "select * from private.watch_close('job_failed', null)") == []
    assert opened(worker, "job_failed")
    assert world.sql("select count(*) from private.watch_incidents") == ["2"]


def test_a_reminder_is_due_once_in_its_time(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    remind = "select kind from private.watch_remind(21600)"
    assert opened(worker, "job_failed")
    assert every(worker, remind) == []
    world.sql(
        "update private.watch_incidents "
        "set last_alerted_at = now() - interval '7 hours'"
    )
    assert every(worker, remind) == [("job_failed",)]
    assert every(worker, remind) == []


def test_a_mail_is_owed_until_it_is_sent_and_leased_to_one_sender(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    assert opened(worker, "job_failed")
    ((ids, phase, kind, count),) = every(worker, CLAIM)
    assert (phase, kind, count) == ("started", "job_failed", 1)
    assert every(worker, CLAIM) == []  # leased
    sent(worker, ids, "started", False)  # the server was down: owed again
    assert [row[:2] for row in every(worker, CLAIM)] == [(ids, "started")]
    # It ended while the start was being sent: the end is still owed.
    worker.execute("select * from private.watch_close('job_failed', null)")
    sent(worker, ids, "started", True)
    assert [row[:2] for row in every(worker, CLAIM)] == [(ids, "ended")]
    sent(worker, ids, "ended", True)
    assert every(worker, CLAIM) == []


def test_a_mail_a_day_old_is_not_sent(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    assert opened(worker, "job_failed")
    world.sql(
        "update private.watch_incidents set last_alerted_at = now() - interval '2 days'"
    )
    assert every(worker, CLAIM) == []


def test_refused_connections_are_one_mail_and_the_platform_s_faults_go_first(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salons = [world.salon(simulated=False) for _ in range(3)]
    for salon in salons:
        assert refused_again(worker, salon)
    assert opened(worker, "job_failed")  # the newest of all, and first out
    ((_, _, kind, _),) = every(worker, CLAIM)
    assert kind == "job_failed"
    ((ids, phase, kind, count),) = every(worker, CLAIM)
    assert (phase, kind, count, len(ids)) == ("started", "connection_refused", 3, 3)
    assert every(worker, CLAIM) == []
    sent(worker, ids, "started", True)
    assert every(worker, CLAIM) == []


def test_a_connection_refused_again_within_the_reminder_time_is_not_told_again(
    world: World, worker: psycopg.Connection[Any]
) -> None:
    salon = world.salon(simulated=False)
    assert refused_again(worker, salon)
    ((ids, _, _, _),) = every(worker, CLAIM)
    sent(worker, ids, "started", True)
    assert len(fine_again(worker, salon)) == 1
    ((ids, _, _, _),) = every(worker, CLAIM)
    sent(worker, ids, "ended", True)
    for _flap in range(3):
        assert not refused_again(worker, salon)  # kept, not told
        assert every(worker, CLAIM) == []
        assert fine_again(worker, salon) == []  # nor its end
        assert every(worker, CLAIM) == []
    # Still refused when the reminder is due: told, and its end too.
    assert not refused_again(worker, salon)
    world.sql(
        "update private.watch_incidents "
        "set last_alerted_at = last_alerted_at - interval '7 hours'"
    )
    remind = "select kind from private.watch_remind(21600)"
    assert every(worker, remind) == [("connection_refused",)]
    assert [row[1] for row in every(worker, CLAIM)] == ["reminder"]
    assert len(fine_again(worker, salon)) == 1
    # Long after, it is a new fault.
    world.sql(
        "update private.watch_incidents "
        "set last_alerted_at = last_alerted_at - interval '7 hours'"
    )
    assert refused_again(worker, salon)


# The address an outside monitor asks --------------------------------------------------


def test_the_health_parts_are_names_only(
    world: World,
    worker: psycopg.Connection[Any],
    api: psycopg.Connection[Any],
) -> None:
    def parts() -> list[str]:
        return [row[0] for row in every(api, HEALTH)]

    assert parts() == [
        "background_lane_silent",
        "customers_lane_silent",
        "watch_stale",
    ]
    worker.execute(
        "select private.watch_beat(array['customers', 'background', 'look'])"
    )
    assert parts() == []
    salon = world.salon(simulated=False)
    assert opened(worker, "model_failing")
    assert refused_again(worker, salon)
    # A salon's own refused token does not turn the service red.
    assert parts() == ["model_failing"]
    world.sql(
        "update private.watch_beats set beat_at = now() - interval '3 minutes' "
        "where lane = 'customers'"
    )
    assert parts() == ["customers_lane_silent", "model_failing"]
    worker.execute("select * from private.watch_close('model_failing', null)")
    assert parts() == ["customers_lane_silent"]
    # Both lanes beat and nothing is open, but nobody has looked for five minutes.
    worker.execute("select private.watch_beat(array['customers'])")
    world.sql(
        "update private.watch_beats set beat_at = now() - interval '6 minutes' "
        "where lane = 'look'"
    )
    assert parts() == ["watch_stale"]
    assert float(one(worker, "select private.watch_look_age()")) > 350


# The job role marks its own business's connection -------------------------------------


def test_a_job_marks_its_own_business_s_connection_and_no_other(
    world: World, principal_db: tuple[str, JobPrincipal]
) -> None:
    own, other = world.salon(simulated=False), world.salon(simulated=False)
    mark = (
        "update public.channel_connections set last_checked_at = now(), "
        "last_check_code = 'token_refused', updated_at = now() where id = '{}'"
    )
    with login_connection(*principal_db) as connection:

        def as_job() -> None:
            connection.rollback()
            connection.execute(
                set_job_business_sql(str(own.business), "pg_current_xact_id()::text")
            )
            connection.execute(f"set local role {principal_db[1].role}")

        as_job()
        assert connection.execute(mark.format(own.connection)).rowcount == 1
        assert connection.execute(mark.format(other.connection)).rowcount == 0
        connection.execute("reset role")
        connection.commit()
        for statement in (
            "update public.channel_connections set status = 'disabled'",
            "update public.channel_connections set business_id = business_id",
            "update public.channel_connections set provider_account_id = '1'",
            "delete from public.channel_connections",
            (
                "insert into public.channel_connections (business_id, channel, "
                f"provider, provider_account_id) values ('{own.business}', "
                "'whatsapp', 'whatsapp_cloud', '5')"
            ),
        ):
            as_job()
            refused(connection, statement, "42501")
    assert world.sql(
        "select last_check_code from public.channel_connections "
        f"where id = '{own.connection}'"
    ) == ["token_refused"]
    assert world.sql(
        "select coalesce(last_check_code, '-') from public.channel_connections "
        f"where id = '{other.connection}'"
    ) == ["-"]
