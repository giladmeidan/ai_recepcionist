"""The conversation tables (T105 step 1): what the database itself refuses.

THROWAWAY ONLY: a fresh database `t105_*`, never the shared one (the migration is not
applied there until the orchestrator's window). The isolation matrix, the job matrix and
the schema self-check (grants, policies, append-only) are in `tests/tenant-isolation`;
the turn's own behaviour is in `test_receptionist_turn.py`.

Every case that names another business is run as `postgres`, which no policy constrains:
the refusal there is the composite foreign key, not row-level security (criterion 1).
"""

import uuid
from collections.abc import Iterator

import pytest

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

DB_PREFIX = "t105_"
CHECK, UNIQUE, FOREIGN_KEY = "23514", "23505", "23503"
HASH = "a" * 64


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t105_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def make_snapshot(target: Target, business: uuid.UUID, owner: uuid.UUID) -> uuid.UUID:
    made = uuid.uuid4()
    target.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{made}', '{business}', 1, 1, '{{}}', '{HASH}', 2, '{owner}')"
    )
    return made


def make_conversation(
    target: Target, business: uuid.UUID, snapshot: uuid.UUID
) -> uuid.UUID:
    made = uuid.uuid4()
    target.sql(
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"values ('{made}', '{business}', '{snapshot}', 'playground')"
    )
    return made


class World:
    """Two businesses, each with a snapshot and a conversation, as `postgres`."""

    def __init__(self, target: Target, auth_users: AuthUsers) -> None:
        self.target = target
        user_a, user_b = auth_users
        self.a, self.b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
        self.snap_a = make_snapshot(target, self.a, user_a.id)
        self.snap_b = make_snapshot(target, self.b, user_b.id)
        self.conv_a = make_conversation(target, self.a, self.snap_a)
        self.conv_b = make_conversation(target, self.b, self.snap_b)

    def event(
        self,
        business: uuid.UUID,
        conversation: uuid.UUID,
        seq: int,
        turn: int,
        kind: str,
        key: str | None = "gen_random_uuid()",
        payload: str = "'{}'",
    ) -> str:
        key_sql = key if kind == "customer_message" else "null"
        return (
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) values "
            f"('{business}', '{conversation}', {seq}, {turn}, '{kind}', "
            f"{payload}::jsonb, {key_sql})"
        )


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


def test_a_conversation_pins_a_snapshot_of_its_own_business_for_every_role(
    world: World,
) -> None:
    cases = {
        "own": (
            "insert into public.conversations (business_id, snapshot_id, channel) "
            f"values ('{world.a}', '{world.snap_a}', 'simulation')"
        ),
        # The snapshot exists, but in another business: refused even for `postgres`.
        "another_businesses_snapshot": (
            "insert into public.conversations (business_id, snapshot_id, channel) "
            f"values ('{world.a}', '{world.snap_b}', 'playground')"
        ),
        "a_snapshot_nobody_has": (
            "insert into public.conversations (business_id, snapshot_id, channel) "
            f"values ('{world.a}', '{uuid.uuid4()}', 'playground')"
        ),
        "a_channel_that_does_not_exist": (
            "insert into public.conversations (business_id, snapshot_id, channel) "
            f"values ('{world.a}', '{world.snap_a}', 'whatsapp')"
        ),
    }
    assert world.target.sqlstates(cases) == {
        "own": None,
        "another_businesses_snapshot": FOREIGN_KEY,
        "a_snapshot_nobody_has": FOREIGN_KEY,
        "a_channel_that_does_not_exist": CHECK,
    }


def test_nothing_hangs_off_another_businesss_conversation(world: World) -> None:
    a, b, conv_b = world.a, world.b, world.conv_b
    not_mine = {
        "event": world.event(a, conv_b, 1, 1, "customer_message"),
        "invocation": (
            "insert into public.tool_invocations (business_id, conversation_id, "
            f"turn, status, error_code) values ('{a}', '{conv_b}', 1, 'refused', 'x')"
        ),
        "message": (
            "insert into public.messages_taken (business_id, conversation_id, "
            f"customer_name, phone, message) values ('{a}', '{conv_b}', 'D', "
            "'+972501234567', 'm')"
        ),
        "handoff": (
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary) values ('{a}', '{conv_b}', 'r', 's')"
        ),
        # `llm_calls` (T104 N3): the cost row of another business's conversation.
        "llm_call": (
            "insert into public.llm_calls (business_id, conversation_id, provider, "
            "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome) "
            f"values ('{a}', '{conv_b}', 'scripted', 'm', 'v', 'p', 1, 1, 0, 0, 0, 1, "
            "'ok')"
        ),
    }
    assert world.target.sqlstates(not_mine) == dict.fromkeys(not_mine, FOREIGN_KEY)
    # The control: the same statements naming the right pair work, and a cost row with
    # no conversation at all is still allowed.
    own = {
        "event": world.event(b, conv_b, 1, 1, "customer_message"),
        "llm_call_own": not_mine["llm_call"].replace(
            f"'{a}', '{conv_b}'", f"'{b}', '{conv_b}'"
        ),
        "llm_call_none": not_mine["llm_call"].replace(
            f"'{a}', '{conv_b}'", f"'{a}', null"
        ),
    }
    assert world.target.sqlstates(own) == dict.fromkeys(own)


def test_a_turn_has_one_message_one_ending_and_a_message_key_used_once(
    world: World,
) -> None:
    a, conv = world.a, world.conv_a
    key = f"'{uuid.uuid4()}'"
    first = {
        "message_one": world.event(a, conv, 1, 1, "customer_message", key),
        "action": world.event(a, conv, 2, 1, "action"),
        "reply": world.event(a, conv, 3, 1, "reply"),
    }
    assert world.target.sqlstates(first) == dict.fromkeys(first)
    refused = {
        "same_seq": (world.event(a, conv, 3, 2, "customer_message"), UNIQUE),
        "second_message_in_the_turn": (
            world.event(a, conv, 4, 1, "customer_message"),
            UNIQUE,
        ),
        "second_ending_in_the_turn": (
            world.event(a, conv, 5, 1, "turn_failed"),
            UNIQUE,
        ),
        "the_same_key_again": (
            world.event(a, conv, 6, 2, "customer_message", key),
            UNIQUE,
        ),
        "a_message_with_no_key": (
            world.event(a, conv, 7, 2, "customer_message", "null"),
            CHECK,
        ),
        "a_reply_that_has_a_key": (
            world.event(a, conv, 8, 2, "reply").replace("null)", f"{key})"),
            CHECK,
        ),
        "an_unknown_kind": (world.event(a, conv, 9, 2, "thought"), CHECK),
        "turn_zero": (world.event(a, conv, 10, 0, "action"), CHECK),
        "a_payload_that_is_an_array": (
            world.event(a, conv, 11, 2, "action", payload="'[]'"),
            CHECK,
        ),
        "a_payload_over_32_kb": (
            world.event(
                a,
                conv,
                12,
                2,
                "action",
                payload="jsonb_build_object('x', repeat('y', 33000))",
            ),
            CHECK,
        ),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in refused.items()}) == {
        k: state for k, (_, state) in refused.items()
    }
    # Turn 2 can have its own message, its own ending, and the same key in another
    # conversation is a different key.
    other = make_conversation(world.target, a, world.snap_a)
    later = {
        "message_two": world.event(a, conv, 4, 2, "customer_message"),
        "ending_two": world.event(a, conv, 5, 2, "turn_failed"),
        "same_key_other_conversation": world.event(
            a, other, 1, 1, "customer_message", key
        ),
    }
    assert world.target.sqlstates(later) == dict.fromkeys(later)


def tool_row(world: World, **changes: str) -> str:
    row = {
        "business_id": f"'{world.a}'",
        "conversation_id": f"'{world.conv_a}'",
        "turn": "1",
        "tool": "'take_message'",
        "version": "1",
        "status": "'succeeded'",
        "error_code": "null",
        "idempotency_key": "'k1'",
        "result_id": "gen_random_uuid()",
        **changes,
    }
    return (
        f"insert into public.tool_invocations ({', '.join(row)}) "
        f"values ({', '.join(row.values())})"
    )


def test_a_tool_invocation_holds_no_input_and_a_success_has_one_key_per_conversation(
    world: World,
) -> None:
    assert world.target.sql(
        "select column_name from information_schema.columns "
        "where table_schema = 'public' and table_name = 'tool_invocations' "
        "order by ordinal_position"
    ) == [
        "id",
        "business_id",
        "conversation_id",
        "turn",
        "tool",
        "version",
        "status",
        "error_code",
        "idempotency_key",
        "result_id",
        "created_at",
    ]
    ok = {
        "success": tool_row(world),
        # A refusal of an unknown tool has no name, version, key or row.
        "unknown_tool": tool_row(
            world,
            tool="null",
            version="null",
            status="'refused'",
            error_code="'unknown_tool'",
            idempotency_key="null",
            result_id="null",
        ),
        "another_key": tool_row(world, idempotency_key="'k2'"),
    }
    assert world.target.sqlstates(ok) == dict.fromkeys(ok)
    bad = {
        "the_same_success_again": (tool_row(world), UNIQUE),
        "a_success_with_no_row": (
            tool_row(world, idempotency_key="'k3'", result_id="null"),
            CHECK,
        ),
        "a_success_with_an_error_code": (
            tool_row(world, idempotency_key="'k4'", error_code="'x'"),
            CHECK,
        ),
        "a_refusal_with_no_code": (
            tool_row(
                world, status="'refused'", idempotency_key="null", result_id="null"
            ),
            CHECK,
        ),
        "a_name_that_is_not_a_code": (
            tool_row(world, idempotency_key="'k5'", tool="'Take Message'"),
            CHECK,
        ),
        "another_status": (
            tool_row(world, idempotency_key="'k6'", status="'pending'"),
            CHECK,
        ),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in bad.items()}) == {
        k: state for k, (_, state) in bad.items()
    }
    # The same key may succeed once in each conversation.
    other = make_conversation(world.target, world.a, world.snap_a)
    assert world.target.sqlstates(
        {"other": tool_row(world, conversation_id=f"'{other}'")}
    ) == {"other": None}


def test_a_message_and_a_handoff_are_bounded(world: World) -> None:
    def message(**changes: str) -> str:
        row = {
            "business_id": f"'{world.a}'",
            "conversation_id": f"'{world.conv_a}'",
            "customer_name": "'Dana'",
            "phone": "'+972501234567'",
            "message": "'call me'",
            **changes,
        }
        return (
            f"insert into public.messages_taken ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    def handoff(**changes: str) -> str:
        row = {
            "business_id": f"'{world.a}'",
            "conversation_id": f"'{world.conv_a}'",
            "reason": "'asked_for_person'",
            "summary": "'wants a person'",
            **changes,
        }
        return (
            f"insert into public.handoffs ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    cases = {
        "message_ok": (message(), None),
        "phone_without_plus": (message(phone="'0501234567'"), CHECK),
        "phone_with_letters": (message(phone="'+97250abc'"), CHECK),
        "phone_too_short": (message(phone="'+12345'"), CHECK),
        "name_empty": (message(customer_name="''"), CHECK),
        "name_too_long": (message(customer_name="repeat('n', 101)"), CHECK),
        "text_too_long": (message(message="repeat('m', 1001)"), CHECK),
        "handoff_ok": (handoff(), None),
        "reason_not_a_code": (handoff(reason="'Asked For A Person'"), CHECK),
        "summary_too_long": (handoff(summary="repeat('s', 501)"), CHECK),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }
