"""The receptionist's turn on a real database and a scripted model (T105 step 1).

THROWAWAY ONLY: a fresh database `t105t_*`; the migration is not on the shared
database. The model is `CallRunner` over a small gated backend, so the real runner,
budget and `llm_calls` sink are exercised and nothing leaves this machine. A snapshot
is inserted as `postgres` from a typed document (`publish_as_postgres`), so these tests
do not depend on the Brain.

What is pinned (criteria 2 to 6, 10 and 11, the parts step 1 can meet): a chat keeps
the version it started on; one send at a time; a repeated key never asks the model
again; an open turn older than 120 s is closed and its late writer writes nothing; no
connection is held while the model works; every failure ends the turn with a code,
keeps the customer's message and frees the chat, without any exception text; a
refusal writes nothing and calls no model; `run_turn` needs no HTTP.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Any, Literal

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.logs import configure_logging
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import (
    Budget,
    Capabilities,
    LLMError,
    LLMRequest,
    ProviderOverloaded,
    ProviderTimeout,
    RateLimited,
    Reply,
    Usage,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner
from aibos_api.modules.receptionist import (
    Inbound,
    begin_turn,
    get_conversation,
    run_turn,
    start_conversation,
)
from aibos_api.modules.receptionist.conversations import (
    append_ending,
    read_events,
)
from aibos_api.modules.snapshots.document import (
    SnapshotDocument,
    canonical_text,
    content_hash_of,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t105t_"
SERVICE_ID = uuid.UUID(int=7)
SECRET = "PRIVATE-EXCEPTION-TEXT"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


# --- a model that can be held, and the data -------------------------------------------


def answer(
    text: str = "תספורת אישה עולה 120 שקלים.",
    *,
    outcome: str = "answered",
    facts: tuple[str, ...] = ("services/1",),
) -> str:
    return json.dumps(
        {"outcome": outcome, "text": text, "choices": [], "facts": list(facts)},
        ensure_ascii=False,
    )


class Model:
    """A backend for the real `CallRunner`: it records every request, answers from a
    queue (the default answer when empty), can wait for a release, and can raise."""

    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    def __init__(self) -> None:
        self.requests: list[LLMRequest] = []
        self.queue: list[Reply | BaseException] = []
        self.hold = False
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.pause_seconds = 0.0

    async def send(self, request: LLMRequest, model: str) -> Reply:
        self.requests.append(request)
        self.entered.set()
        if self.hold:
            await self.release.wait()
        if self.pause_seconds:
            await asyncio.sleep(self.pause_seconds)
        item = self.queue.pop(0) if self.queue else scripted_reply(answer())
        if isinstance(item, BaseException):
            raise item
        return item

    def runner(self, budget: Budget | None = None) -> CallRunner:
        return CallRunner(
            self,
            default_model="claude-haiku-5-5",
            budget=budget or Budget(Decimal("1.00")),
            sinks=(),
        )

    @property
    def system_texts(self) -> list[str]:
        return [
            "".join(block.text for block in request.system) for request in self.requests
        ]


def document_dict(price: str) -> dict[str, Any]:
    day = {
        "id": str(uuid.UUID(int=3)),
        "source": "owner",
        "is_closed": False,
        "opens_at": "09:00",
        "closes_at": "17:00",
        "break_starts_at": None,
        "break_ends_at": None,
        "note": None,
        "day": "sunday",
    }
    return {
        "schema_version": 1,
        "business": {
            "name": "מספרת דנה",
            "category": "hair_salon",
            "time_zone": "Asia/Jerusalem",
        },
        "location": None,
        "hours": {"weekly": [day], "dates": []},
        "services": [
            {
                "id": str(SERVICE_ID),
                "source": "owner",
                "name": "תספורת אישה",
                "description": None,
                "price": {"kind": "fixed", "amount": price, "currency": "ILS"},
                "duration_minutes": None,
            }
        ],
        "employees": [],
        "policies": [],
        "faqs": [],
        "preferences": None,
    }


def publish_as_postgres(
    target: Target, business: uuid.UUID, owner: uuid.UUID, version: int, price: str
) -> None:
    """Insert version `version` and make it live, as `postgres`."""
    typed = SnapshotDocument.model_validate(document_dict(price))
    written = canonical_text(typed.model_dump(mode="json"))
    made = uuid.uuid4()
    target.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{made}', '{business}', {version}, 1, $doc${written}$doc$::jsonb, "
        f"'{content_hash_of(written)}', {len(written)}, '{owner}'); "
        "insert into public.active_snapshots (business_id, snapshot_id) "
        f"values ('{business}', '{made}') on conflict (business_id) do update "
        "set snapshot_id = excluded.snapshot_id"
    )


def scope_for(
    sessions: SessionFactory, user: uuid.UUID
) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    return lambda: user_session_scope(sessions, UserContext(user_id=user))


class World:
    def __init__(
        self,
        target: Target,
        sessions: SessionFactory,
        users: AuthUsers,
        model: Model,
    ) -> None:
        self.target, self.sessions, self.model = target, sessions, model
        self.user_a, self.user_b = users[0].id, users[1].id
        self.a, self.b = seed(target, Seed(self.user_a, "A"), Seed(self.user_b, "B"))
        publish_as_postgres(target, self.a, self.user_a, 1, "120.00")
        publish_as_postgres(target, self.b, self.user_b, 1, "99.00")
        self.llm = model.runner()
        self.scope = scope_for(sessions, self.user_a)

    async def start(
        self,
        version: int | None = None,
        channel: Literal["playground", "simulation"] = "playground",
    ) -> uuid.UUID:
        async with self.scope() as session:
            made = await start_conversation(
                session,
                self.a,
                channel=channel,
                version=version,
            )
        return made.conversation_id

    def inbound(
        self,
        conversation: uuid.UUID,
        text: str = "כמה עולה תספורת אישה?",
        key: uuid.UUID | None = None,
        channel: Literal["playground", "simulation"] = "playground",
    ) -> Inbound:
        return Inbound(
            conversation_id=conversation,
            channel=channel,
            message_key=key or uuid.uuid4(),
            text=text,
        )

    async def say(self, conversation: uuid.UUID, **kwargs: Any) -> Any:
        return await run_turn(
            self.scope, self.llm, self.a, self.inbound(conversation, **kwargs)
        )

    def events(self, conversation: uuid.UUID) -> list[str]:
        return self.target.sql(
            "select turn || ':' || kind || ':' || coalesce(payload->>'code', '') "
            "from public.conversation_events "
            f"where conversation_id = '{conversation}' order by seq"
        )

    def calls(self, conversation: uuid.UUID) -> list[str]:
        return self.target.sql(
            "select purpose || ':' || prompt_version || ':' || outcome "
            f"from public.llm_calls where conversation_id = '{conversation}' "
            "order by created_at"
        )


@pytest.fixture
def model() -> Model:
    return Model()


@pytest.fixture
def world(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers, model: Model
) -> World:
    return World(throwaway, sessions, auth_users, model)


# --- a chat and its version -----------------------------------------------------------


async def test_a_turn_answers_from_the_pinned_version_and_logs_its_cost(
    world: World,
) -> None:
    conversation = await world.start()
    turn = await world.say(conversation)
    assert turn.state == "replied" and turn.reply is not None
    assert turn.reply.outcome == "answered"
    assert [(f.key, f.section, f.id) for f in turn.reply.facts] == [
        ("services/1", "services", SERVICE_ID)
    ]
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]
    # One cost row, with the conversation (the foreign key of T104 N3), no content.
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v1:ok"]
    request = world.model.requests[0]
    assert request.business_id == world.a and request.conversation_id == conversation
    assert "120.00" in world.model.system_texts[0]
    view = await get_conversation_view(world, conversation)
    assert [t.turn for t in view.turns] == [1] and view.running is False
    assert view.version == 1 and view.greeting.startswith("שלום")


async def get_conversation_view(world: World, conversation: uuid.UUID) -> Any:
    async with world.scope() as session:
        return await get_conversation(session, world.a, conversation)


async def test_a_chat_keeps_its_version_after_a_newer_one_is_published(
    world: World,
) -> None:
    old = await world.start()
    await world.say(old)
    publish_as_postgres(world.target, world.a, world.user_a, 2, "150.00")
    new, named = await world.start(), await world.start(version=1)
    await world.say(old)
    await world.say(new)
    await world.say(named)
    texts = world.model.system_texts
    # The old chat answers from v1 on both turns, byte for byte; the new one from v2; a
    # chat started with `version: 1` is v1 again.
    assert texts[0] == texts[1] == texts[3]
    assert "120.00" in texts[0] and "150.00" not in texts[0]
    assert "150.00" in texts[2] and "120.00" not in texts[2]
    assert (await get_conversation_view(world, old)).version == 1
    assert (await get_conversation_view(world, new)).version == 2


async def test_starting_a_chat_refuses_an_unknown_version_and_an_unpublished_business(
    world: World, auth_users: AuthUsers
) -> None:
    async with world.scope() as session:
        with pytest.raises(AppError) as unknown:
            await start_conversation(session, world.a, channel="playground", version=9)
    assert (unknown.value.code, unknown.value.status_code) == (ErrorCode.NOT_FOUND, 404)
    (empty,) = seed(world.target, Seed(auth_users[0].id, "Empty"))
    async with world.scope() as session:
        with pytest.raises(AppError) as unpublished:
            await start_conversation(session, empty, channel="playground")
    assert (unpublished.value.code, unpublished.value.status_code) == (
        ErrorCode.NOT_PUBLISHED,
        409,
    )
    assert world.target.sql("select count(*) from public.conversations") == ["0"]


@pytest.mark.parametrize("role", ["owner", "administrator", "operator", "viewer"])
async def test_every_member_role_can_chat(
    role: str,
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    model: Model,
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, "R", role=role))
    publish_as_postgres(throwaway, business, auth_users[0].id, 1, "120.00")
    scope = scope_for(sessions, auth_users[0].id)
    async with scope() as session:
        started = await start_conversation(session, business, channel="playground")
    inbound = Inbound(
        conversation_id=started.conversation_id,
        channel="playground",
        message_key=uuid.uuid4(),
        text="שלום",
    )
    done = await run_turn(scope, model.runner(), business, inbound)
    assert done.state == "replied"


async def test_run_turn_needs_no_http_and_works_for_the_simulation_channel(
    world: World,
) -> None:
    conversation = await world.start(channel="simulation")
    turn = await world.say(conversation, channel="simulation")
    assert turn.state == "replied"
    # A playground message into a simulation chat is not that chat.
    with pytest.raises(AppError) as refused:
        await world.say(conversation, channel="playground")
    assert refused.value.status_code == 404


async def test_another_member_gets_the_same_404_for_a_foreign_and_a_missing_chat(
    world: World,
) -> None:
    mine = await world.start()
    their_scope = scope_for(world.sessions, world.user_b)
    answers = []
    for business, conversation in (
        (world.a, mine),  # B is not a member of A's business
        (world.b, mine),  # B's own business, A's conversation id
        (world.b, uuid.uuid4()),  # B's own business, a random id
    ):
        with pytest.raises(AppError) as refused:
            await run_turn(
                their_scope,
                world.llm,
                business,
                world.inbound(conversation),
            )
        answers.append(
            (refused.value.code, refused.value.status_code, str(refused.value))
        )
        async with their_scope() as session:
            with pytest.raises(AppError) as read:
                await get_conversation(session, business, conversation)
        assert (read.value.code, read.value.status_code) == (ErrorCode.NOT_FOUND, 404)
    assert answers[0] == answers[1] == answers[2]
    assert world.model.requests == []  # the model was not called
    assert world.events(mine) == []  # and nothing was written


# --- one send at a time ---------------------------------------------------------------


async def test_two_sends_at_once_give_one_answer_one_409_and_one_model_call(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.hold = True
    first = asyncio.create_task(world.say(conversation, text="ראשונה"))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    # While the model works the chat is busy: the second send is refused at once.
    with pytest.raises(AppError) as busy:
        await world.say(conversation, text="שנייה")
    assert (busy.value.code, busy.value.status_code) == (
        ErrorCode.TURN_IN_PROGRESS,
        409,
    )
    assert (await get_conversation_view(world, conversation)).running is True
    world.model.release.set()
    assert (await first).state == "replied"
    assert len(world.model.requests) == 1
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]


async def test_two_claims_at_the_same_instant_take_turns(world: World) -> None:
    conversation = await world.start()

    async def claim() -> Any:
        async with world.scope() as session:
            return await begin_turn(session, world.a, world.inbound(conversation))

    results = await asyncio.gather(claim(), claim(), return_exceptions=True)
    refused = [r for r in results if isinstance(r, AppError)]
    claimed = [r for r in results if not isinstance(r, BaseException)]
    assert len(claimed) == 1 and len(refused) == 1
    assert refused[0].code == ErrorCode.TURN_IN_PROGRESS
    assert world.events(conversation) == ["1:customer_message:"]


async def test_a_repeated_key_gives_the_stored_reply_and_asks_no_model(
    world: World,
) -> None:
    conversation = await world.start()
    key = uuid.uuid4()
    first = await world.say(conversation, key=key)
    again = await world.say(conversation, key=key, text="something else entirely")
    assert again == first
    assert len(world.model.requests) == 1
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]
    # A failed turn is also stored: the same key gives the failure, not a second try.
    world.model.queue.append(ProviderOverloaded("x"))
    failing = uuid.uuid4()
    failed = await world.say(conversation, key=failing)
    assert failed.failure_code == "model_overloaded"
    assert (
        await world.say(conversation, key=failing)
    ).failure_code == "model_overloaded"
    assert len(world.model.requests) == 2
    # While it runs, the same key is 409, not a second model call.
    world.model.hold = True
    world.model.entered.clear()
    running_key = uuid.uuid4()
    task = asyncio.create_task(world.say(conversation, key=running_key))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    with pytest.raises(AppError) as busy:
        await world.say(conversation, key=running_key)
    assert busy.value.code == ErrorCode.TURN_IN_PROGRESS
    world.model.release.set()
    await task


async def test_an_open_turn_older_than_120_s_is_closed_and_a_late_reply_writes_nothing(
    world: World,
) -> None:
    conversation = await world.start()
    async with world.scope() as session:
        stuck = await begin_turn(
            session, world.a, world.inbound(conversation, text="תקועה")
        )
    # Younger than 120 s: busy.
    with pytest.raises(AppError) as busy:
        await world.say(conversation)
    assert busy.value.code == ErrorCode.TURN_IN_PROGRESS
    world.target.sql(
        "update public.conversation_events "
        "set created_at = now() - interval '121 seconds' "
        f"where conversation_id = '{conversation}'"
    )
    fresh = await world.say(conversation, text="חדשה")
    assert fresh.turn == 2 and fresh.state == "replied"
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
        "2:customer_message:",
        "2:reply:",
    ]
    # The first turn's model answers at last: nothing is written, and the caller is told
    # what is true (the turn is closed).
    late = await append_ending(world.scope, stuck, "reply", {"outcome": "answered"})
    assert late.state == "failed" and late.failure_code == "interrupted"
    assert world.events(conversation)[-1] == "2:reply:"
    assert len(world.events(conversation)) == 4


async def test_the_chat_is_full_after_forty_turns(world: World) -> None:
    conversation = await world.start()
    rows = ", ".join(
        f"('{world.a}', '{conversation}', {2 * n - 1}, {n}, 'customer_message', "
        f'\'{{"text": "x"}}\', gen_random_uuid()), '
        f"('{world.a}', '{conversation}', {2 * n}, {n}, 'turn_failed', "
        '\'{"code": "model_error"}\', null)'
        for n in range(1, 41)
    )
    world.target.sql(
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        f"turn, kind, payload, message_key) values {rows}"
    )
    with pytest.raises(AppError) as full:
        await world.say(conversation)
    assert (full.value.code, full.value.status_code) == (
        ErrorCode.CONVERSATION_FULL,
        409,
    )
    assert world.model.requests == []
    assert len(world.events(conversation)) == 80


# --- no connection while the model works ----------------------------------------------


async def test_no_connection_is_held_while_the_model_works_and_a_6_s_answer_works(
    world: World, engine: AsyncEngine
) -> None:
    conversation = await world.start()
    world.model.pause_seconds = 6.0
    task = asyncio.create_task(world.say(conversation))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    await asyncio.sleep(0.5)
    assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
    turn = await asyncio.wait_for(task, 30)
    assert turn.state == "replied"  # beyond the 4 s of one user transaction: not one tx


async def test_a_cancelled_turn_is_closed_and_its_cost_row_is_kept(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.hold = True
    task = asyncio.create_task(world.say(conversation))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
    ]
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v1:cancelled"]
    world.model.hold = False
    assert (await world.say(conversation)).state == "replied"  # the chat is free


# --- every failure ends the turn ------------------------------------------------------


def stop(reason: str) -> Reply:
    return scripted_reply(text=answer(), stop_reason=reason)


FAILURES = [
    ("overloaded", ProviderOverloaded("x"), "model_overloaded"),
    ("timeout", ProviderTimeout("x"), "model_timeout"),
    ("rate_limit", RateLimited("x"), "model_rate_limited"),
    ("refusal", stop("refusal"), "model_refused"),
    ("cut_off", stop("max_tokens"), "model_truncated"),
    (
        "invalid_json",
        scripted_reply(text="{not json " + SECRET),
        "model_invalid_output",
    ),
    (
        "wrong_shape",
        scripted_reply(text=json.dumps({"outcome": "answered", "text": SECRET})),
        "model_invalid_output",
    ),
    ("plain_exception", RuntimeError(SECRET), "internal_error"),
    ("llm_error", LLMError(SECRET), "model_error"),
]


@pytest.mark.parametrize(
    ("item", "code"), [(i, c) for _, i, c in FAILURES], ids=[n for n, _, _ in FAILURES]
)
async def test_a_failure_ends_the_turn_with_a_code_and_frees_the_chat(
    item: Reply | BaseException,
    code: str,
    world: World,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    conversation = await world.start()
    world.model.queue.append(item)
    failed = await world.say(conversation, text="הודעה שחייבת להישמר")
    assert failed.state == "failed" and failed.failure_code == code
    assert failed.customer_text == "הודעה שחייבת להישמר"  # the message is kept
    assert world.events(conversation) == [
        "1:customer_message:",
        f"1:turn_failed:{code}",
    ]
    # The chat is free again: the next message is answered.
    assert (await world.say(conversation)).state == "replied"
    # No exception or model text anywhere: not in the rows, not in a log line.
    stored = world.target.sql(
        f"select string_agg(payload::text, ' ') from public.conversation_events "
        f"where conversation_id = '{conversation}'"
    )[0]
    assert SECRET not in stored and SECRET not in capsys.readouterr().out


async def test_the_spent_budget_ends_the_turn_and_a_deadline_ends_it_too(
    world: World,
) -> None:
    conversation = await world.start()
    spent = Budget(Decimal("0.000001"))  # less than one call may cost at most
    broke = await run_turn(
        world.scope, world.model.runner(spent), world.a, world.inbound(conversation)
    )
    assert broke.failure_code == "budget_exhausted"
    assert world.model.requests == []
    world.model.hold = True
    slow = await run_turn(
        world.scope,
        world.llm,
        world.a,
        world.inbound(conversation),
        deadline_seconds=0.3,
    )
    assert slow.failure_code == "turn_timeout"
    assert world.events(conversation)[-1] == "2:turn_failed:turn_timeout"
    # The slow call was cancelled, and its (full) reservation is counted as spent.
    assert world.calls(conversation)[-1].endswith(":cancelled")


async def test_a_turn_that_failed_keeps_its_completed_work_in_the_history(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue.append(ProviderOverloaded("x"))
    await world.say(conversation, text="ראשונה")
    await world.say(conversation, text="שנייה")
    sent = world.model.requests[1].messages
    assert [m.role for m in sent] == ["user", "user"]
    assert "ראשונה" in str(sent[0].content) and "שנייה" in str(sent[1].content)


async def test_the_model_gets_the_usage_it_reports_on_the_cost_row(
    world: World,
) -> None:
    conversation = await world.start()
    usage = Usage(input_tokens=900, output_tokens=40, cache_read_tokens=7000)
    world.model.queue.append(scripted_reply(answer(), usage=usage))
    await world.say(conversation)
    assert world.target.sql(
        "select input_tokens || ',' || output_tokens || ',' || cache_read_tokens "
        f"from public.llm_calls where conversation_id = '{conversation}'"
    ) == ["900,40,7000"]


async def test_events_are_read_in_order_for_a_conversation(world: World) -> None:
    conversation = await world.start()
    await world.say(conversation)
    await world.say(conversation)
    async with world.scope() as session:
        rows = await read_events(session, world.a, conversation)
    assert [(r.seq, r.turn, r.kind) for r in rows] == [
        (1, 1, "customer_message"),
        (2, 1, "reply"),
        (3, 2, "customer_message"),
        (4, 2, "reply"),
    ]


async def test_a_conversation_cannot_be_started_by_a_non_member(
    world: World,
) -> None:
    their_scope = scope_for(world.sessions, world.user_b)
    async with their_scope() as session:
        with pytest.raises(AppError) as refused:
            await start_conversation(session, world.a, channel="playground")
    assert refused.value.status_code == 404
    assert world.target.sql("select count(*) from public.conversations") == ["0"]
