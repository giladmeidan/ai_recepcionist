"""`public.llm_calls` (T104 stage 2): the migration, its grants and policies, and the
database sink.

THROWAWAY ONLY. The migration is not on the shared database until the orchestrator's
window (the brief: never applied by the builder), so these tests run on a fresh database
`t104_*` built from every migration (`tests/support/throwaway_db.py`) and never touch
the shared one. The isolation matrix and the self-check's column-grant rule are in
`tests/tenant-isolation`; the unit half of the sink is `apps/api/tests/llm`.

Setup and read-backs go through `throwaway.sql` (`postgres`), by business id only.
"""

import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.logs import configure_logging
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import (
    DatabaseCallSink,
    LLMCallRecord,
    LLMError,
    LLMRequest,
    Message,
    ProviderUnavailable,
    ScriptedLLM,
    Usage,
    persisting_sinks,
    scripted_reply,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    refusal,
    refusal_detail,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t104_"
GRANTED_COLUMNS = (
    "business_id",
    "cache_creation_tokens",
    "cache_read_tokens",
    "conversation_id",
    "cost_usd",
    "input_tokens",
    "latency_ms",
    "outcome",
    "output_tokens",
    "prompt_version",
    "provider",
    "provider_request_id",
    "purpose",
    "reported_model",
    "requested_model",
    "stop_reason",
)
SERVER_MADE = ("created_at", "id")


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t104_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def logged(
    capsys: pytest.CaptureFixture[str],
) -> Iterator[Callable[[], list[dict[str, object]]]]:
    """The JSON log lines written so far; restores the root logger afterwards."""
    root = logging.getLogger()
    saved = (root.level, list(root.handlers))

    def read() -> list[dict[str, object]]:
        return [json.loads(x) for x in capsys.readouterr().out.splitlines() if x]

    yield read
    root.setLevel(saved[0])
    root.handlers[:] = saved[1]


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    engine = create_engine(throwaway.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def count(target: Target, business: uuid.UUID) -> int:
    return int(
        target.sql(
            f"select count(*) from public.llm_calls where business_id = '{business}'"
        )[0]
    )


ROW: dict[str, str] = {
    "business_id": ":business",
    "provider": "'scripted'",
    "requested_model": "'claude-haiku-5-5'",
    "prompt_version": "'v1'",
    "purpose": "'test'",
    "input_tokens": "1",
    "output_tokens": "1",
    "cache_read_tokens": "0",
    "cache_creation_tokens": "0",
    "cost_usd": "0.000001",
    "latency_ms": "1",
    "outcome": "'ok'",
}


def insert_sql(**changes: str) -> str:
    """An insert of one row; `changes` set or add a column to a SQL literal."""
    row = {**ROW, **changes}
    return (
        f"insert into public.llm_calls ({', '.join(row)}) "
        f"values ({', '.join(row.values())})"
    )


INSERT = insert_sql()


def make_conversation(
    target: Target, business: uuid.UUID, owner: uuid.UUID
) -> uuid.UUID:
    """A snapshot and a conversation of `business`, as `postgres`: since T105 a cost
    row's conversation must exist, in the same business."""
    snapshot, conversation = uuid.uuid4(), uuid.uuid4()
    target.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{snapshot}', '{business}', 1, 1, '{{}}', repeat('a', 64), 2, '{owner}'); "
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"values ('{conversation}', '{business}', '{snapshot}', 'playground')"
    )
    return conversation


def seed_call(target: Target, business: uuid.UUID) -> None:
    target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome) values "
        f"('{business}', 'scripted', 'claude-haiku-5-5', 'v1', 'seed', 1, 1, 0, 0, "
        "0.000001, 1, 'ok')"
    )


# --- S1: the shape -------------------------------------------------------------------


def test_llm_calls_shape_row_security_and_policies(throwaway: Target) -> None:
    assert throwaway.sql(
        "select column_name, data_type, is_nullable, column_default is not null "
        "from information_schema.columns where table_schema = 'public' "
        "and table_name = 'llm_calls' order by ordinal_position"
    ) == [
        "id|uuid|NO|t",
        "business_id|uuid|NO|f",
        "conversation_id|uuid|YES|f",
        "provider|text|NO|f",
        "requested_model|text|NO|f",
        "reported_model|text|YES|f",
        "prompt_version|text|NO|f",
        "purpose|text|NO|f",
        "input_tokens|integer|NO|f",
        "output_tokens|integer|NO|f",
        "cache_read_tokens|integer|NO|f",
        "cache_creation_tokens|integer|NO|f",
        "cost_usd|numeric|NO|f",
        "latency_ms|integer|NO|f",
        "outcome|text|NO|f",
        "stop_reason|text|YES|f",
        "provider_request_id|text|YES|f",
        "created_at|timestamp with time zone|NO|t",
    ]
    assert throwaway.sql(
        "select pg_get_expr(adbin, adrelid) from pg_attrdef "
        "where adrelid = 'public.llm_calls'::regclass order by 1"
    ) == ["gen_random_uuid()", "now()"]
    assert throwaway.sql(
        "select relrowsecurity, relforcerowsecurity, relowner::regrole::text "
        "from pg_class where oid = 'public.llm_calls'::regclass"
    ) == ["t|t|postgres"]
    assert throwaway.sql(
        "select policyname, cmd, roles::text, permissive from pg_policies "
        "where schemaname = 'public' and tablename = 'llm_calls' "
        "and roles::text = '{authenticated}' order by 1"
    ) == [
        "llm_calls_insert|INSERT|{authenticated}|PERMISSIVE",
        "llm_calls_select|SELECT|{authenticated}|PERMISSIVE",
    ]
    # T206: the job role inserts too, through one policy of its own shape.
    assert throwaway.sql(
        "select policyname, cmd, permissive from pg_policies "
        "where schemaname = 'public' and tablename = 'llm_calls' "
        "and roles::text <> '{authenticated}' order by 1"
    ) == [
        "llm_calls_insert_job|INSERT|PERMISSIVE",
        "llm_calls_select_job|SELECT|PERMISSIVE",  # T315: the daily spend sums it
    ]
    assert throwaway.sql(
        "select pg_get_indexdef(indexrelid) from pg_index "
        "where indrelid = 'public.llm_calls'::regclass and not indisprimary order by 1"
    ) == [
        (
            "CREATE INDEX llm_calls_business_id_created_at_idx "
            "ON public.llm_calls USING btree (business_id, created_at)"
        ),
        # T309: the inbox sums a chat's model cost.
        (
            "CREATE INDEX llm_calls_conversation_idx "
            "ON public.llm_calls USING btree (business_id, conversation_id)"
        ),
        # T323: the platform's sum reads by time alone (ADR-039).
        (
            "CREATE INDEX llm_calls_created_at_idx "
            "ON public.llm_calls USING btree (created_at)"
        ),
    ]
    assert throwaway.sql(
        "select confrelid::regclass::text, confdeltype::text from pg_constraint "
        "where conrelid = 'public.llm_calls'::regclass and contype = 'f' order by 1"
    ) == ["businesses|c", "conversations|a"]  # T105 added the conversation key
    assert throwaway.sql(
        "select count(*) from pg_trigger "
        "where tgrelid = 'public.llm_calls'::regclass and not tgisinternal"
    ) == ["0"]


def test_llm_calls_the_migration_holds_no_content_column(throwaway: Target) -> None:
    columns = throwaway.sql(
        "select column_name from information_schema.columns "
        "where table_schema = 'public' and table_name = 'llm_calls'"
    )
    forbidden = ("text", "content", "message", "prompt", "response", "input", "body")
    assert [
        c for c in columns if c in forbidden or c.endswith(("_text", "_content"))
    ] == []


OTHER_ROLES = ("anon", "service_role", "authenticator", "aibos_api", "aibos_queue")
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES")


def test_llm_calls_grants_are_exact_and_the_job_role_may_only_insert_the_same_columns(
    throwaway: Target,
) -> None:
    # The job role is `aibos_job`, or its stand-in before T043's window (`t043j_...`).
    acl = throwaway.sql(
        "select relacl::text from pg_class where oid = 'public.llm_calls'::regclass"
    )
    assert [re.sub(r"t04[37]j_[0-9a-f]+", "aibos_job", line) for line in acl] == [
        "{postgres=arwdDxtm/postgres,authenticated=r/postgres,aibos_job=r/postgres}"
    ]
    held = throwaway.sql(
        "select a.attname from pg_attribute a "
        "where a.attrelid = 'public.llm_calls'::regclass and a.attnum > 0 "
        "and not a.attisdropped and has_column_privilege("
        "'authenticated', a.attrelid, a.attnum, 'INSERT') order by 1"
    )
    assert held == list(GRANTED_COLUMNS) and not set(held) & set(SERVER_MADE)
    for privilege in ("UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
        function = (
            "has_any_column_privilege"
            if privilege in ("UPDATE", "REFERENCES")
            else "has_table_privilege"
        )
        assert throwaway.sql(
            f"select {function}('authenticated', 'public.llm_calls', '{privilege}')"
        ) == ["f"], privilege
    # PUBLIC (grantee 0) holds nothing, on the table or on any column.
    assert throwaway.sql(
        "select count(*) from pg_class c, aclexplode(c.relacl) a "
        "where c.oid = 'public.llm_calls'::regclass and a.grantee = 0"
    ) == ["0"]
    assert throwaway.sql(
        "select count(*) from pg_attribute t, aclexplode(t.attacl) a "
        "where t.attrelid = 'public.llm_calls'::regclass and a.grantee = 0"
    ) == ["0"]
    # The role this database's grant went to (T043: a stand-in before the window, and
    # then `aibos_job` is on the cluster but holds nothing here).
    job_role = throwaway.sql(
        "select a.grantee::regrole::text from pg_class c, aclexplode(c.relacl) a "
        "where c.oid = 'public.llm_calls'::regclass "
        "and a.grantee::regrole::text not in ('postgres', 'authenticated')"
    )
    for role in (*OTHER_ROLES, *job_role):
        for privilege in TABLE_PRIVILEGES:
            # T315: the job role reads the table (the WhatsApp spend cap sums it).
            wanted = "t" if (role, privilege) == (job_role[0], "SELECT") else "f"
            assert throwaway.sql(
                f"select has_table_privilege('{role}', 'public.llm_calls', "
                f"'{privilege}')"
            ) == [wanted], (role, privilege)
    for role in OTHER_ROLES:
        assert throwaway.sql(
            f"select has_any_column_privilege('{role}', 'public.llm_calls', 'INSERT')"
        ) == ["f"], role
    # T206 (owner, 2026-12-06, question 1): the job role inserts the very columns a user
    # does, so a job that calls a model can keep its cost row; nothing else.
    (role,) = job_role
    assert throwaway.sql(
        "select a.attname from pg_attribute a "
        "where a.attrelid = 'public.llm_calls'::regclass and a.attnum > 0 "
        f"and not a.attisdropped and has_column_privilege('{role}', a.attrelid, "
        "a.attnum, 'INSERT') order by 1"
    ) == list(GRANTED_COLUMNS)
    # T315 (owner, 2026-12-11, question 1): and it reads the table, for the WhatsApp
    # spend cap; it still cannot change a row.
    for privilege in ("UPDATE", "REFERENCES"):
        assert throwaway.sql(
            f"select has_any_column_privilege('{role}', 'public.llm_calls', "
            f"'{privilege}')"
        ) == ["f"], privilege


# --- who may write and read ----------------------------------------------------------


async def test_every_member_role_may_insert_and_read_its_business_only(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A", role="viewer"))
    (business_b,) = seed(throwaway, Seed(user_b.id, "B"))
    seed_call(throwaway, business_b)

    # A viewer inserts (Q3a) and reads what it wrote.
    async with user_session_scope(sessions, UserContext(user_id=user_a.id)) as db:
        await db.execute(text(INSERT), {"business": business_a})
        seen = (
            await db.execute(text("select business_id from public.llm_calls"))
        ).all()
    assert [row[0] for row in seen] == [business_a]
    # B's business is neither readable nor writable by A; A's by B.
    assert await refusal(sessions, user_a.id, INSERT, business=business_b) == "42501"
    assert await refusal(sessions, user_b.id, INSERT, business=business_a) == "42501"
    assert count(throwaway, business_a) == 1 and count(throwaway, business_b) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "update public.llm_calls set purpose = 'x' where business_id = :business",
        (
            "update public.llm_calls set created_at = created_at "
            "where business_id = :business"
        ),
        "delete from public.llm_calls where business_id = :business",
        "truncate public.llm_calls",
    ],
)
async def test_llm_calls_are_append_only(
    sql: str, throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A"))
    seed_call(throwaway, business_a)
    before = throwaway.sql(
        "select md5(t::text) from public.llm_calls t "
        f"where business_id = '{business_a}'"
    )
    # Always rolled back by `refusal`'s own scope, so a regression cannot commit.
    assert await refusal(sessions, user_a.id, sql, business=business_a) == "42501"
    assert (
        throwaway.sql(
            "select md5(t::text) from public.llm_calls t "
            f"where business_id = '{business_a}'"
        )
        == before
    )


async def test_llm_calls_the_server_makes_id_and_created_at(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A"))
    seed_call(throwaway, business_a)
    existing = throwaway.sql(
        f"select id from public.llm_calls where business_id = '{business_a}'"
    )[0]
    messages = []
    for chosen in (existing, str(uuid.uuid4())):
        state, message = await refusal_detail(
            sessions, user_a.id, insert_sql(id=f"'{chosen}'"), business=business_a
        )
        assert state == "42501"
        messages.append(message)
    assert messages[0] == messages[1]  # a held id reveals nothing
    assert messages[0] is not None
    assert "permission denied for table llm_calls" in messages[0]
    backdated = insert_sql(created_at="now()")
    assert await refusal(sessions, user_a.id, backdated, business=business_a) == "42501"
    # The control: without them the row gets a v4 id and this transaction's `now()`.
    async with user_session_scope(sessions, UserContext(user_id=user_a.id)) as db:
        await db.execute(text(INSERT), {"business": business_a})
        now = (await db.execute(text("select now()"))).scalar_one()
    rows = throwaway.sql(
        "select id, created_at = "
        f"'{now.isoformat()}'::timestamptz from public.llm_calls "
        f"where business_id = '{business_a}' and purpose = 'test'"
    )
    (made, same) = rows[0].split("|")
    assert uuid.UUID(made).version == 4 and same == "t"


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("input_tokens", "-1"),
        ("output_tokens", "-1"),
        ("cache_read_tokens", "-1"),
        ("cache_creation_tokens", "-1"),
        ("cost_usd", "-0.000001"),
        ("latency_ms", "-1"),
        ("outcome", "'Bad Outcome'"),
        ("outcome", "'" + "a" * 65 + "'"),
        ("purpose", "''"),
        ("provider", "'" + "a" * 65 + "'"),
    ],
)
async def test_llm_calls_checks_refuse_a_bad_row(
    column: str,
    value: str,
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A"))
    sql = insert_sql(**{column: value})
    assert await refusal(sessions, user_a.id, sql, business=business_a) == "23514"
    assert count(throwaway, business_a) == 0


# --- S3 to S5: the database sink -----------------------------------------------------


def request_for(
    business: uuid.UUID | None, conversation: uuid.UUID | None
) -> LLMRequest:
    return LLMRequest(
        max_tokens=100,
        messages=(Message(role="user", content="PRIVATE-CUSTOMER-TEXT"),),
        purpose="greet",
        prompt_version="greet-v2",
        business_id=business,
        conversation_id=conversation,
    )


def own_scope(sessions: SessionFactory, user: uuid.UUID) -> Callable[[], Any]:
    """What the caller hands the sink: a fresh user session in its own transaction."""
    return lambda: user_session_scope(sessions, UserContext(user_id=user))


async def test_the_sink_writes_one_row_matching_the_log_line(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    user_a, _ = auth_users
    (business,) = seed(throwaway, Seed(user_a.id, "A", role="viewer"))
    conversation = make_conversation(throwaway, business, user_a.id)
    configure_logging("INFO")
    port = ScriptedLLM(
        [
            scripted_reply(
                text="PRIVATE-REPLY",
                usage=Usage(input_tokens=1000, output_tokens=200, cache_read_tokens=50),
                request_id="req_db",
                model="claude-haiku-5-5",
            )
        ],
        sinks=persisting_sinks(own_scope(sessions, user_a.id)),
    )
    await port.complete(request_for(business, conversation))

    (line,) = [x for x in logged() if x["message"] == "llm call"]
    assert line["persisted"] is True
    (row,) = throwaway.sql(
        "select provider, requested_model, reported_model, prompt_version, purpose, "
        "conversation_id, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, outcome, stop_reason, provider_request_id "
        f"from public.llm_calls where business_id = '{business}'"
    )
    fields = row.split("|")
    assert fields[:6] == [
        "scripted",
        "claude-haiku-5-5",
        "claude-haiku-5-5",
        "greet-v2",
        "greet",
        str(conversation),
    ]
    assert [int(x) for x in fields[6:10]] == [1000, 200, 50, 0]
    assert Decimal(fields[10]) == Decimal(str(line["cost_usd"]))
    assert fields[11:] == ["ok", "end_turn", "req_db"]
    assert count(throwaway, business) == 1
    # No content anywhere in the row.
    assert (
        "PRIVATE"
        not in throwaway.sql(
            f"select t::text from public.llm_calls t where business_id = '{business}'"
        )[0]
    )


async def test_a_call_without_a_business_writes_no_row_and_the_line_says_so(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    user_a, _ = auth_users
    (business,) = seed(throwaway, Seed(user_a.id, "A"))
    configure_logging("INFO")
    port = ScriptedLLM(
        [scripted_reply(text="x")],
        sinks=persisting_sinks(own_scope(sessions, user_a.id)),
    )
    await port.complete(request_for(None, None))
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    assert line["persisted"] is False and line["business_id"] is None
    assert not [x for x in logged() if x["message"] == "llm call sink failed"]
    assert throwaway.sql("select count(*) from public.llm_calls") == ["0"]
    assert count(throwaway, business) == 0


async def test_a_failing_database_keeps_the_result_and_logs_the_error(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A"))
    configure_logging("INFO")
    # B is not a member of A's business, so the policy refuses the sink's insert.
    port = ScriptedLLM(
        [scripted_reply(text="PRIVATE-REPLY"), ProviderUnavailable("down")],
        sinks=persisting_sinks(own_scope(sessions, user_b.id)),
    )
    response = await port.complete(request_for(business_a, None))
    assert response.text == "PRIVATE-REPLY"
    with pytest.raises(LLMError):
        await port.complete(request_for(business_a, None))
    lines = logged()
    kept = [x for x in lines if x["message"] == "llm call"]
    assert len(kept) == 2  # the JSON line is kept
    assert [x["persisted"] for x in kept] == [False, False]  # and tells the truth
    errors = [x for x in lines if x["message"] == "llm call sink failed"]
    assert len(errors) == 2 and all(e["level"] == "ERROR" for e in errors)
    assert errors[0]["sink"] == "PersistingCallSink"
    assert errors[0]["purpose"] == "greet" and errors[0]["outcome"] == "ok"
    assert "PRIVATE" not in json.dumps(lines)
    assert count(throwaway, business_a) == 0


async def test_a_row_written_in_its_own_scope_survives_the_callers_rollback(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    """The property belongs to the scope the caller hands the sink (T105 wires the real
    one): a scope that opens its own session keeps the row; one that hands back the
    turn's own session loses it, as the second half shows."""
    user_a, _ = auth_users
    (business,) = seed(throwaway, Seed(user_a.id, "A"))
    port = ScriptedLLM(
        [scripted_reply(text="x")],
        sinks=[DatabaseCallSink(own_scope(sessions, user_a.id))],
    )

    class TurnFailed(Exception): ...

    with pytest.raises(TurnFailed):
        async with user_session_scope(sessions, UserContext(user_id=user_a.id)) as turn:
            await turn.execute(text("select 1"))
            await port.complete(request_for(business, None))  # its own transaction
            raise TurnFailed  # the turn's transaction rolls back
    assert count(throwaway, business) == 1  # the money was spent: the row stays

    # The contrast: a caller that wrongly hands the sink the turn's own session.
    business_two = seed(throwaway, Seed(user_a.id, "A2"))[0]
    with pytest.raises(TurnFailed):
        async with user_session_scope(sessions, UserContext(user_id=user_a.id)) as turn:

            @asynccontextmanager
            async def the_turns_session() -> AsyncIterator[AsyncSession]:
                yield turn

            shared = ScriptedLLM(
                [scripted_reply(text="x")], sinks=[DatabaseCallSink(the_turns_session)]
            )
            await shared.complete(request_for(business_two, None))
            raise TurnFailed
    assert count(throwaway, business_two) == 0  # lost with the turn: do not do this


async def test_the_sink_cannot_write_for_another_business(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(throwaway, Seed(user_a.id, "A"))
    record = LLMCallRecord(
        provider="scripted",
        requested_model="claude-haiku-5-5",
        reported_model=None,
        prompt_version="v",
        purpose="p",
        business_id=business_a,
        conversation_id=None,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        cost_usd=Decimal(0),
        latency_ms=0,
        outcome="ok",
        stop_reason=None,
        provider_request_id=None,
    )
    with pytest.raises(DBAPIError, match="row-level security"):
        await DatabaseCallSink(own_scope(sessions, user_b.id)).record(record)
    assert count(throwaway, business_a) == 0
    await DatabaseCallSink(own_scope(sessions, user_a.id)).record(record)  # the control
    assert count(throwaway, business_a) == 1
