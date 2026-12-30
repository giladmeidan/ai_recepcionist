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
    CollectingSink,
    LLMError,
    LLMRequest,
    ProviderBlock,
    ProviderOverloaded,
    ProviderTimeout,
    RateLimited,
    Reply,
    ToolCall,
    ToolResultBlock,
    ToolUseBlock,
    Usage,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner
from aibos_api.modules.receptionist import (
    Contact,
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
from aibos_api.modules.receptionist.turn import finish_turn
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
RLO = chr(0x202E)  # built, not written: see `test_receptionist_replies.py`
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
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v11:ok"]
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
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v11:cancelled"]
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
        deadline_seconds=1.5,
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


# --- the tools and the loop (step 2) --------------------------------------------------

PHONE_TEXT = "אני דנה כהן, הטלפון שלי 050-123-4567. תבקשו שיחזרו אליי"
THINKING = {"type": "thinking", "thinking": "", "signature": "SIG-OPAQUE-1"}


def call(
    name: str, given: dict[str, Any] | None = None, *, id: str = "toolu_1"
) -> ToolCall:
    return ToolCall(id=id, name=name, input=given or {})


def take(
    *,
    name: str = "דנה כהן",
    phone: str | None = "050-123-4567",
    message: str = "לחזור אליי בנוגע לצבע",
    id: str = "toolu_1",
) -> ToolCall:
    return call(
        "take_message",
        {"name": name, "phone": phone, "message": message},
        id=id,
    )


def handoff(
    summary: str = "פנייה של לקוח: רוצים לדבר עם בעל המקום", *, id: str = "toolu_1"
) -> ToolCall:
    return call(
        "handoff_to_human",
        {"reason": "customer_requested", "summary": summary},
        id=id,
    )


def asking(*calls: ToolCall, text: str = "", thinking: bool = True) -> Reply:
    """A reply that calls tools (the model's text beside a call is not for anyone)."""
    return scripted_reply(
        text=text,
        tool_calls=calls,
        stop_reason="tool_use",
        provider_blocks=(ProviderBlock(raw=dict(THINKING)),) if thinking else (),
    )


def table(world: World, sql: str) -> list[str]:
    return world.target.sql(sql)


def counts(world: World) -> dict[str, int]:
    return {
        name: int(world.target.sql(f"select count(*) from public.{name}")[0])
        for name in ("messages_taken", "handoffs", "tool_invocations")
    }


def tool_results(request: LLMRequest) -> list[ToolResultBlock]:
    """The tool results the model was shown in its last message."""
    content = request.messages[-1].content
    assert not isinstance(content, str)
    return [b for b in content if isinstance(b, ToolResultBlock)]


async def test_take_message_writes_its_row_invocation_event_and_audit_together(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take(), text="הנה אני רושמת את זה"),
        scripted_reply(answer("רשמתי, נחזור אליך.", outcome="message_taken", facts=())),
    ]
    turn = await world.say(conversation, text=PHONE_TEXT)
    assert turn.state == "replied" and turn.reply is not None
    assert turn.reply.outcome == "message_taken"
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:action:",
        "1:reply:",
    ]
    # The text beside the tool call was nobody's reply.
    assert "הנה אני רושמת" not in str(turn.reply)
    assert table(
        world,
        "select customer_name || '|' || phone || '|' || message "
        "from public.messages_taken",
    ) == ["דנה כהן|+972501234567|לחזור אליי בנוגע לצבע"]
    assert table(
        world,
        "select tool || ':' || version || ':' || status || ':' "
        "|| (result_id = (select id from public.messages_taken))::text || ':' "
        "|| (idempotency_key like 'take_message:%')::text || ':' "
        "|| coalesce(error_code, '-') from public.tool_invocations",
    ) == ["take_message:1:succeeded:true:true:-"]
    (audit,) = table(
        world,
        "select action || ' ' || target_type || ' ' || payload::text "
        "|| ' ' || (target_id = (select id from public.messages_taken))::text "
        "from public.audit_events where action = 'message.taken'",
    )
    assert audit.startswith("message.taken message_taken ")
    assert json.loads(audit.split(" ", 2)[2].rsplit(" ", 1)[0]) == {
        "tool": "take_message",
        "tool_version": 1,
    }
    assert audit.endswith(" true")
    (action,) = turn.actions
    assert (action.tool, action.version, action.result) == (
        "take_message",
        1,
        "message_taken",
    )
    assert action.repeat is False
    # Content-free: no name, number or message in the invocation, audit or action.
    for secret in ("דנה", "4567", "צבע"):
        assert secret not in audit and secret not in str(action)
        assert secret not in "".join(
            table(world, "select row_to_json(t)::text from public.tool_invocations t")
        )


async def test_the_model_gets_its_thinking_back_first_and_the_result_after_the_commit(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take(), text="רגע"),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    await world.say(conversation, text=PHONE_TEXT)
    first, second = world.model.requests
    assert [m.role for m in second.messages] == ["user", "assistant", "user"]
    assert second.messages[:1] == first.messages
    assistant = second.messages[1].content
    assert not isinstance(assistant, str)
    assert [b.type for b in assistant] == [
        "provider_block",
        "text",
        "tool_use",
    ]
    assert isinstance(assistant[0], ProviderBlock) and assistant[0].raw == THINKING
    assert isinstance(assistant[2], ToolUseBlock)
    (result,) = tool_results(second)
    assert (result.tool_use_id, result.is_error) == ("toolu_1", False)
    assert json.loads(result.content) == {
        "status": "ok",
        "result": "message_taken",
        "already_done": False,
    }
    # Same system text and tools in both calls: the cache holds inside a turn.
    assert first.system == second.system and first.tools == second.tools
    assert {t.name for t in first.tools} == {"take_message", "handoff_to_human"}
    # Two model calls, two cost rows.
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v11:ok"] * 2


async def test_handoff_to_human_writes_its_row_invocation_event_and_audit(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(handoff()),
        scripted_reply(answer("מעבירה אותך", outcome="handed_off", facts=())),
    ]
    turn = await world.say(conversation, text="אני רוצה לדבר עם בן אדם")
    assert turn.reply is not None and turn.reply.outcome == "handed_off"
    assert table(world, "select reason || '|' || summary from public.handoffs") == [
        "customer_requested|פנייה של לקוח: רוצים לדבר עם בעל המקום"
    ]
    assert table(
        world,
        "select tool || ':' || status || ':' || idempotency_key "
        "from public.tool_invocations",
    ) == ["handoff_to_human:succeeded:handoff_to_human"]
    (audit,) = table(
        world,
        "select payload::text from public.audit_events "
        "where action = 'handoff.requested'",
    )
    assert json.loads(audit) == {
        "tool": "handoff_to_human",
        "tool_version": 1,
        "reason": "customer_requested",
    }
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:action:",
        "1:reply:",
    ]


async def test_a_hand_over_nobody_asked_for_writes_nothing_and_the_turn_answers(
    world: World,
) -> None:
    """T343: the model's "placeholder" hand-over on a first message."""
    conversation = await world.start()
    world.model.queue += [
        asking(handoff("placeholder")),
        scripted_reply(answer()),
    ]
    turn = await world.say(conversation)
    assert turn.reply is not None and turn.reply.outcome == "answered"
    assert counts(world)["handoffs"] == 0
    assert table(
        world,
        "select tool || ':' || status || ':' || error_code "
        "from public.tool_invocations",
    ) == ["handoff_to_human:refused:summary_not_hebrew"]
    (result,) = tool_results(world.model.requests[1])
    assert result.is_error
    assert json.loads(result.content)["error"] == "summary_not_hebrew"
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]


async def test_a_refused_english_summary_is_sent_again_in_hebrew_in_the_same_turn(
    world: World,
) -> None:
    """The longest real request for a person: a held claim first, then the refused
    call, the call again and the reply are the four calls a turn has."""
    conversation = await world.start()
    world.model.queue += [
        scripted_reply(EMPTY_HANDOFF),
        asking(handoff("Wants to talk to a person")),
        asking(handoff(id="toolu_2")),
        scripted_reply(
            answer("העברתי את הפנייה לצוות.", outcome="handed_off", facts=())
        ),
    ]
    turn = await world.say(conversation, text="I want to talk to a person")
    assert turn.reply is not None and turn.reply.outcome == "handed_off"
    assert len(world.model.requests) == 4
    assert counts(world)["handoffs"] == 1
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:action:",
        "1:reply:",
    ]


REFUSALS = [
    (
        "unknown_tool",
        call("drop_all_tables", {"x": "SECRET-IN-INPUT"}),
        "unknown_tool",
        PHONE_TEXT,
    ),
    (
        "bad_input",
        take(name="", message="SECRET-IN-INPUT"),
        "invalid_input",
        PHONE_TEXT,
    ),
    (
        "extra_key",
        call("take_message", {"name": "x", "phone": None, "message": "m", "z": "y"}),
        "invalid_input",
        PHONE_TEXT,
    ),
    (
        "control_character",
        take(message="SECRET-IN-INPUT\x00"),
        "invalid_input",
        PHONE_TEXT,
    ),
    (
        "phone_never_written",
        take(phone="050-999-8888", message="סוד SECRET-IN-INPUT"),
        "phone_unverified",
        PHONE_TEXT,
    ),
    ("phone_missing", take(phone=None), "phone_missing", PHONE_TEXT),
    ("phone_not_a_phone", take(phone="SECRET-IN-INPUT"), "phone_invalid", PHONE_TEXT),
]


@pytest.mark.parametrize(
    ("given", "code", "said"),
    [(g, c, t) for _, g, c, t in REFUSALS],
    ids=[n for n, *_ in REFUSALS],
)
async def test_a_refused_call_is_an_error_result_and_only_a_refused_invocation(
    given: ToolCall,
    code: str,
    said: str,
    world: World,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    conversation = await world.start()
    world.model.queue += [
        asking(given),
        scripted_reply(answer("אשמח לקבל את המספר", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, text=said)
    assert turn.state == "replied" and turn.reply is not None
    assert turn.reply.outcome == "clarify"
    (result,) = tool_results(world.model.requests[1])
    assert result.is_error is True
    body = json.loads(result.content)
    assert body["error"] == code and body["hint"]
    assert "SECRET-IN-INPUT" not in result.content
    # One refused invocation; no row, no action event, no audit event.
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:reply:",
    ]
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 1}
    (row,) = table(
        world,
        "select coalesce(tool, '-') || '|' || coalesce(version::text, '-') || '|' "
        "|| status || '|' || error_code || '|' || (idempotency_key is null)::text "
        "|| '|' || (result_id is null)::text from public.tool_invocations",
    )
    tool = "-" if code == "unknown_tool" else "take_message"
    version = "-" if code == "unknown_tool" else "1"
    assert row == f"{tool}|{version}|refused|{code}|true|true"
    assert table(
        world,
        "select count(*) from public.audit_events "
        "where action in ('message.taken', 'handoff.requested')",
    ) == ["0"]
    # The unknown tool's name is the model's text: it is stored nowhere.
    everything = "".join(
        table(world, "select row_to_json(t)::text from public.tool_invocations t")
        + table(world, "select payload::text from public.conversation_events")
    )
    assert "drop_all_tables" not in everything
    assert "SECRET-IN-INPUT" not in everything
    assert "SECRET-IN-INPUT" not in capsys.readouterr().out


async def test_a_call_without_the_permission_is_refused(world: World) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take()),
        scripted_reply(answer("אני לא יכולה", outcome="unknown", facts=())),
    ]
    turn = await run_turn(
        world.scope,
        world.llm,
        world.a,
        world.inbound(conversation, text=PHONE_TEXT),
        permissions=frozenset(),
    )
    assert turn.state == "replied"
    (result,) = tool_results(world.model.requests[1])
    assert json.loads(result.content)["error"] == "not_permitted" and result.is_error
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 1}


async def test_the_contact_phone_wins_and_the_model_need_not_know_it(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take(phone="0529999999")),  # the model's own number is ignored
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    inbound = Inbound(
        conversation_id=conversation,
        channel="playground",
        message_key=uuid.uuid4(),
        text="תחזרו אליי",  # no number in the customer's words
        contact=Contact(phone="+972501112222", name="דנה"),
    )
    turn = await run_turn(world.scope, world.llm, world.a, inbound)
    assert turn.reply is not None and turn.reply.outcome == "message_taken"
    assert table(world, "select phone from public.messages_taken") == ["+972501112222"]


@pytest.mark.parametrize(
    "texts",
    [
        ["הטלפון שלי 050 123 4567"],
        ["+972-50-123-4567 זה המספר"],
        ["המספר שלי 050", "1234567"],  # spread over two messages
    ],
)
async def test_a_phone_the_customer_wrote_in_any_form_is_accepted(
    texts: list[str], world: World
) -> None:
    conversation = await world.start()
    for earlier in texts[:-1]:
        await world.say(conversation, text=earlier)
    world.model.queue += [
        asking(take(phone="0501234567")),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    turn = await world.say(conversation, text=texts[-1])
    assert turn.reply is not None and turn.reply.outcome == "message_taken"
    assert table(world, "select phone from public.messages_taken") == ["+972501234567"]


async def test_the_same_message_twice_or_a_second_handoff_gives_the_first_row(
    world: World,
) -> None:
    conversation = await world.start()
    # Twice in one reply, and again in the next turn.
    world.model.queue += [
        asking(take(id="toolu_1"), take(id="toolu_2")),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    first = await world.say(conversation, text=PHONE_TEXT)
    again = await world.say(conversation, text="תוודאו שרשמתם")
    world.model.queue.clear()
    world.model.queue += [
        asking(take()),
        scripted_reply(answer("רשמתי שוב", outcome="message_taken", facts=())),
    ]
    third = await world.say(conversation, text="עוד פעם בבקשה")
    assert [t.state for t in (first, again, third)] == ["replied"] * 3
    assert counts(world)["messages_taken"] == 1
    assert table(
        world,
        "select count(*) from public.tool_invocations where status = 'succeeded'",
    ) == ["1"]
    assert table(
        world, "select count(*) from public.audit_events where action = 'message.taken'"
    ) == ["1"]
    first_result, second_result = tool_results(world.model.requests[1])[:2]
    assert json.loads(first_result.content)["already_done"] is False
    assert json.loads(second_result.content)["already_done"] is True
    (repeat,) = third.actions
    assert repeat.repeat is True and repeat.result_id == first.actions[0].result_id
    # A different message is a new call.
    world.model.queue += [
        asking(take(message="עוד דבר אחד")),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    await world.say(conversation, text="ועוד דבר")
    assert counts(world)["messages_taken"] == 2


async def test_a_second_handoff_gives_the_first_one_even_with_other_words(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(handoff("הראשונה")),
        scripted_reply(answer("מעבירה", outcome="handed_off", facts=())),
        asking(handoff("השנייה, במילים אחרות")),
        scripted_reply(answer("כבר ביקשתי", outcome="handed_off", facts=())),
    ]
    first = await world.say(conversation, text="אני רוצה בן אדם")
    second = await world.say(conversation, text="תעבירי אותי כבר")
    assert counts(world)["handoffs"] == 1
    assert table(world, "select summary from public.handoffs") == ["הראשונה"]
    assert second.actions[0].result_id == first.actions[0].result_id


async def test_four_calls_without_an_answer_end_as_too_many_steps(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(handoff(id=f"toolu_{n}"), thinking=False) for n in range(1, 6)
    ]
    turn = await world.say(conversation, text="בן אדם")
    assert turn.state == "failed" and turn.failure_code == "too_many_steps"
    assert len(world.model.requests) == 4
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:action:",
        "1:action:",
        "1:action:",  # the fourth call's tools were not run
        "1:turn_failed:too_many_steps",
    ]
    assert counts(world)["handoffs"] == 1
    assert len(world.calls(conversation)) == 4
    # The customer's message and the completed action stay, and the chat is free.
    world.model.queue.clear()
    assert (await world.say(conversation, text="שלום?")).state == "replied"


# --- no success without a row ---------------------------------------------------------


async def test_a_claim_with_no_row_is_held_back_and_asked_once_more(
    world: World,
) -> None:
    conversation = await world.start()
    lie = "רשמתי את ההודעה שלך, היא הועברה למנהלת"
    world.model.queue += [
        scripted_reply(answer(lie, outcome="message_taken", facts=())),
        scripted_reply(answer("אפשר את השם והטלפון?", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, text="תשאירי הודעה")
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert len(world.model.requests) == 2
    second = world.model.requests[1].messages
    assert [m.role for m in second] == ["user", "assistant", "user"]
    assert "message_taken" in str(second[-1].content) and "nothing was done" in str(
        second[-1].content
    )
    # The held-back text is in no event and no row.
    stored = table(world, "select payload::text from public.conversation_events")
    assert not any(lie in row for row in stored)
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 0}


async def test_a_second_claim_with_no_row_fails_the_turn_and_is_never_stored(
    world: World,
) -> None:
    conversation = await world.start()
    lie = "טיפלתי בזה, הודעתך נרשמה"
    world.model.queue += [
        scripted_reply(answer(lie, outcome="message_taken", facts=())),
        scripted_reply(answer(lie, outcome="handed_off", facts=())),
    ]
    turn = await world.say(conversation, text="תשאירי הודעה")
    assert turn.state == "failed" and turn.failure_code == "unconfirmed_action"
    assert turn.reply is None and len(world.model.requests) == 2
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:unconfirmed_action",
    ]
    stored = table(world, "select payload::text from public.conversation_events")
    assert not any(lie in row for row in stored)


EMPTY_HANDOFF = json.dumps(
    {"outcome": "handed_off", "text": "", "choices": [], "facts": []}
)


async def test_a_handoff_claim_with_no_text_and_no_call_is_asked_once_and_hands_off(
    world: World,
) -> None:
    """F1 of the verifier: real Haiku answered a first message asking for a person with
    exactly this JSON. The turn used to fail `model_invalid_output` in the port."""
    conversation = await world.start()
    world.model.queue += [
        scripted_reply(EMPTY_HANDOFF),
        asking(handoff()),
        scripted_reply(
            answer("העברתי את הפנייה לצוות.", outcome="handed_off", facts=())
        ),
    ]
    turn = await world.say(conversation, text="אני רוצה לדבר עם בן אדם, לא עם בוט")
    assert turn.reply is not None and turn.reply.outcome == "handed_off"
    assert turn.reply.held_back == 1 and len(world.model.requests) == 3
    assert counts(world)["handoffs"] == 1
    correction = str(world.model.requests[1].messages[-1].content)
    assert "handoff_to_human" in correction and "no text" in correction
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:action:",
        "1:reply:",
    ]


@pytest.mark.parametrize(
    ("outcome", "code"),
    [("answered", "model_invalid_output"), ("handed_off", "unconfirmed_action")],
)
async def test_an_empty_text_twice_fails_honestly_and_frees_the_chat(
    world: World, outcome: str, code: str
) -> None:
    conversation = await world.start()
    empty = json.dumps({"outcome": outcome, "text": "", "choices": [], "facts": []})
    world.model.queue += [scripted_reply(empty), scripted_reply(empty)]
    turn = await world.say(conversation, text="אני רוצה נציג")
    assert turn.state == "failed" and turn.failure_code == code
    assert turn.reply is None and len(world.model.requests) == 2
    assert world.events(conversation) == [
        "1:customer_message:",
        f"1:turn_failed:{code}",
    ]
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 0}
    world.model.queue.clear()
    assert (await world.say(conversation, text="שלום?")).state == "replied"


async def test_a_claim_needs_a_tool_of_this_turn_and_not_of_an_earlier_one(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take()),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    await world.say(conversation, text=PHONE_TEXT)
    # A turn later the customer asks; the truthful answer is `answered`, not a claim.
    world.model.queue += [
        scripted_reply(answer("כן, ההודעה שלך נרשמה", outcome="answered", facts=())),
    ]
    asked = await world.say(conversation, text="קיבלתם את ההודעה?")
    assert asked.reply is not None and asked.reply.outcome == "answered"
    # The model was shown what was done, in the earlier turn, as our own record.
    shown = str(world.model.requests[-1].messages[0].content)
    assert "<completed_actions>" in shown and "take_message" in shown
    # A claim of the action again, with no call in this turn, is held back.
    world.model.queue += [
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
        scripted_reply(answer("כבר רשמתי קודם", outcome="answered", facts=())),
    ]
    held = await world.say(conversation, text="תודה")
    assert held.reply is not None and held.reply.outcome == "answered"
    assert counts(world)["messages_taken"] == 1


async def test_a_claim_after_a_refused_call_is_held_back(world: World) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take(phone="050-999-8888")),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
        scripted_reply(answer("אפשר מספר טלפון?", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, text=PHONE_TEXT)
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert counts(world)["messages_taken"] == 0


async def test_a_claim_backed_by_a_repeated_call_is_allowed(world: World) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(handoff()),
        scripted_reply(answer("מעבירה", outcome="handed_off", facts=())),
        asking(handoff("שוב")),
        scripted_reply(answer("כבר ביקשתי מאדם", outcome="handed_off", facts=())),
    ]
    await world.say(conversation, text="בן אדם")
    again = await world.say(conversation, text="הלו?")
    assert again.reply is not None and again.reply.outcome == "handed_off"
    assert len(world.model.requests) == 4  # no extra ask


# --- a transaction that cannot commit; a turn that was closed meanwhile ---------------


async def test_a_tool_transaction_that_cannot_commit_gives_no_event_and_no_success(
    world: World,
) -> None:
    conversation = await world.start()
    world.target.sql(
        "create function public.t105_refuse_commit() returns trigger "
        "language plpgsql as $$ begin raise exception 'refused at commit'; end $$; "
        "create constraint trigger t105_refuse_commit after insert on "
        "public.messages_taken deferrable initially deferred for each row "
        "execute function public.t105_refuse_commit()"
    )
    try:
        world.model.queue += [
            asking(take()),
            scripted_reply(answer("לא הצלחתי", outcome="unknown", facts=())),
        ]
        turn = await world.say(conversation, text=PHONE_TEXT)
    finally:
        world.target.sql(
            "drop trigger t105_refuse_commit on public.messages_taken; "
            "drop function public.t105_refuse_commit()"
        )
    assert turn.state == "replied" and turn.actions == []
    (result,) = tool_results(world.model.requests[1])
    assert result.is_error is True
    assert json.loads(result.content)["error"] == "tool_failed"
    assert "refused at commit" not in result.content
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 0}
    assert table(
        world, "select count(*) from public.audit_events where action = 'message.taken'"
    ) == ["0"]


async def test_a_claim_that_follows_a_failed_commit_is_held_back(world: World) -> None:
    conversation = await world.start()
    world.target.sql(
        "create function public.t105_refuse_commit() returns trigger "
        "language plpgsql as $$ begin raise exception 'x'; end $$; "
        "create constraint trigger t105_refuse_commit after insert on "
        "public.messages_taken deferrable initially deferred for each row "
        "execute function public.t105_refuse_commit()"
    )
    try:
        world.model.queue += [
            asking(take()),
            scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
            scripted_reply(answer("לא הצלחתי לרשום", outcome="unknown", facts=())),
        ]
        turn = await world.say(conversation, text=PHONE_TEXT)
    finally:
        world.target.sql(
            "drop trigger t105_refuse_commit on public.messages_taken; "
            "drop function public.t105_refuse_commit()"
        )
    assert turn.reply is not None and turn.reply.outcome == "unknown"
    assert turn.actions == []


async def test_a_late_tool_call_after_the_turn_was_closed_writes_nothing(
    world: World,
) -> None:
    conversation = await world.start()
    async with world.scope() as session:
        stuck = await begin_turn(
            session, world.a, world.inbound(conversation, text=PHONE_TEXT)
        )
    world.model.hold = True
    world.model.queue += [
        scripted_reply(answer("תשובה לתור השני")),  # the new turn's, taken first
        asking(take()),  # the old turn's late call
    ]
    old = asyncio.create_task(finish_turn(world.scope, world.llm, stuck))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    world.model.hold = False
    world.target.sql(
        "update public.conversation_events set created_at = now() - "
        f"interval '121 seconds' where conversation_id = '{conversation}'"
    )
    fresh = await world.say(conversation, text="חדשה")
    assert fresh.turn == 2 and fresh.state == "replied"
    world.model.release.set()
    late = await asyncio.wait_for(old, 10)
    assert late.state == "failed" and late.failure_code == "interrupted"
    # The late call ran nothing: no row, no invocation, no event, no second model call.
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 0}
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
        "2:customer_message:",
        "2:reply:",
    ]
    assert len(world.model.requests) == 2


async def test_no_name_phone_or_text_reaches_a_log_line(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("DEBUG")
    conversation = await world.start()
    world.model.queue += [
        asking(take(), handoff(id="toolu_2")),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    await world.say(conversation, text=PHONE_TEXT)
    out = capsys.readouterr()
    logged = out.out + out.err
    for secret in ("דנה", "4567", "צבע", "SIG-OPAQUE-1"):
        assert secret not in logged


async def test_a_simulation_chat_may_use_the_tools_too(world: World) -> None:
    conversation = await world.start(channel="simulation")
    world.model.queue += [
        asking(take()),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    turn = await world.say(conversation, text=PHONE_TEXT, channel="simulation")
    assert turn.reply is not None and turn.reply.outcome == "message_taken"


# --- the turn's own message (S3) ------------------------------------------------------


async def test_a_turn_whose_message_is_gone_calls_no_model_and_writes_nothing(
    world: World,
) -> None:
    """The member was removed after the claim: every write is refused by RLS and the
    read finds no message. No model call, no `IndexError`, nothing stored."""
    conversation = await world.start()
    async with world.scope() as session:
        claimed = await begin_turn(session, world.a, world.inbound(conversation))
    world.target.sql(
        f"delete from public.business_members where user_id = '{world.user_a}' "
        f"and business_id = '{world.a}'"
    )
    ended = await finish_turn(world.scope, world.llm, claimed)
    assert ended.state == "failed" and ended.failure_code == "interrupted"
    assert world.model.requests == []
    assert world.events(conversation) == ["1:customer_message:"]


async def test_a_member_removed_while_the_model_works_costs_no_second_call(
    world: World,
) -> None:
    conversation = await world.start()
    async with world.scope() as session:
        claimed = await begin_turn(
            session, world.a, world.inbound(conversation, text=PHONE_TEXT)
        )
    world.model.hold = True
    world.model.queue += [asking(take())]
    task = asyncio.create_task(finish_turn(world.scope, world.llm, claimed))
    await asyncio.wait_for(world.model.entered.wait(), 10)
    world.target.sql(
        f"delete from public.business_members where user_id = '{world.user_a}' "
        f"and business_id = '{world.a}'"
    )
    world.model.release.set()
    ended = await asyncio.wait_for(task, 10)
    assert ended.state == "failed" and ended.failure_code == "interrupted"
    assert len(world.model.requests) == 1  # the tool call ended the turn: no second ask
    assert counts(world) == {"messages_taken": 0, "handoffs": 0, "tool_invocations": 0}
    assert world.events(conversation) == ["1:customer_message:"]


# --- a reply that cannot be stored (C3) -----------------------------------------------


async def test_a_reply_the_database_refuses_closes_the_turn_as_internal_error(
    world: World,
) -> None:
    conversation = await world.start()
    world.target.sql(
        "create function public.t105_refuse_reply() returns trigger "
        "language plpgsql as $$ begin raise exception 'no reply'; end $$; "
        "create trigger t105_refuse_reply before insert on "
        "public.conversation_events for each row when (new.kind = 'reply') "
        "execute function public.t105_refuse_reply()"
    )
    try:
        turn = await world.say(conversation)
    finally:
        world.target.sql(
            "drop trigger t105_refuse_reply on public.conversation_events; "
            "drop function public.t105_refuse_reply()"
        )
    assert turn.state == "failed" and turn.failure_code == "internal_error"
    assert world.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:internal_error",
    ]
    # The chat is free at once: the next send is a new turn, not a 409.
    again = await world.say(conversation, text="שוב")
    assert again.turn == 2 and again.state == "replied"


async def test_unreadable_characters_in_the_models_text_are_stripped_not_a_failure(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [scripted_reply(answer("שלום\x00 עולם" + RLO))]
    turn = await world.say(conversation)
    assert turn.state == "replied" and turn.reply is not None
    assert turn.reply.parts[0].text == "שלום עולם"
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]


# --- a dead turn reads as failed (C8) and the limits from both sides (Q5) -----------


def fill_turns(world: World, conversation: uuid.UUID, count: int) -> None:
    rows = ", ".join(
        f"('{world.a}', '{conversation}', {2 * n - 1}, {n}, 'customer_message', "
        f'\'{{"text": "x"}}\', gen_random_uuid()), '
        f"('{world.a}', '{conversation}', {2 * n}, {n}, 'turn_failed', "
        '\'{"code": "model_error"}\', null)'
        for n in range(1, count + 1)
    )
    world.target.sql(
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        f"turn, kind, payload, message_key) values {rows}"
    )


def age_the_open_turn(world: World, conversation: uuid.UUID, seconds: int) -> None:
    world.target.sql(
        "update public.conversation_events "
        f"set created_at = now() - interval '{seconds} seconds' "
        f"where conversation_id = '{conversation}' and kind = 'customer_message' "
        "and turn = (select max(turn) from public.conversation_events "
        f"where conversation_id = '{conversation}')"
    )


async def test_an_open_turn_older_than_the_limit_reads_as_interrupted(
    world: World,
) -> None:
    conversation = await world.start()
    async with world.scope() as session:
        await begin_turn(session, world.a, world.inbound(conversation, text="תקועה"))
    age_the_open_turn(world, conversation, 119)
    young = await get_conversation_view(world, conversation)
    assert young.running is True and young.turns[0].state == "running"
    age_the_open_turn(world, conversation, 121)
    old = await get_conversation_view(world, conversation)
    assert old.running is False
    assert (old.turns[0].state, old.turns[0].failure_code) == ("failed", "interrupted")
    # The log still has it open until a claim closes it there.
    assert world.events(conversation) == ["1:customer_message:"]
    fresh = await world.say(conversation, text="חדשה")
    assert fresh.state == "replied"
    assert world.events(conversation)[:2] == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
    ]


async def test_a_dead_turn_40_reads_as_failed_not_as_a_spinner_for_ever(
    world: World,
) -> None:
    conversation = await world.start()
    fill_turns(world, conversation, 39)
    async with world.scope() as session:
        await begin_turn(session, world.a, world.inbound(conversation, text="ארבעים"))
    age_the_open_turn(world, conversation, 121)
    with pytest.raises(AppError) as full:
        await world.say(conversation)
    assert full.value.code == ErrorCode.CONVERSATION_FULL
    view = await get_conversation_view(world, conversation)
    assert view.running is False
    last = view.turns[-1]
    assert (last.turn, last.state, last.failure_code) == (40, "failed", "interrupted")


async def test_the_fortieth_turn_is_accepted_and_the_forty_first_is_refused(
    world: World,
) -> None:
    conversation = await world.start()
    fill_turns(world, conversation, 39)
    last = await world.say(conversation, text="ארבעים")
    assert last.turn == 40 and last.state == "replied"
    with pytest.raises(AppError) as full:
        await world.say(conversation, text="ארבעים ואחד")
    assert full.value.code == ErrorCode.CONVERSATION_FULL


async def test_a_retried_key_of_an_open_turn_is_busy_while_young_and_interrupted_after(
    world: World,
) -> None:
    conversation = await world.start()
    key = uuid.uuid4()
    async with world.scope() as session:
        await begin_turn(
            session, world.a, world.inbound(conversation, text="תקועה", key=key)
        )
    age_the_open_turn(world, conversation, 119)
    with pytest.raises(AppError) as busy:
        await world.say(conversation, text="תקועה", key=key)
    assert busy.value.code == ErrorCode.TURN_IN_PROGRESS
    age_the_open_turn(world, conversation, 121)
    again = await world.say(conversation, text="תקועה", key=key)
    assert (again.state, again.failure_code) == ("failed", "interrupted")
    assert world.model.requests == []  # a retry never asks the model


# --- at most three tool calls in one reply (S6) ---------------------------------------


async def test_sixty_tool_calls_in_one_reply_run_three_and_refuse_the_rest(
    world: World,
) -> None:
    conversation = await world.start()
    calls = tuple(take(message=f"הודעה {n}", id=f"toolu_{n}") for n in range(60))
    world.model.queue += [
        asking(*calls),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    turn = await world.say(conversation, text=PHONE_TEXT)
    assert turn.state == "replied"
    assert counts(world)["messages_taken"] == 3
    results = tool_results(world.model.requests[1])
    assert len(results) == 60  # every call gets its answer, as the API requires
    assert [r.is_error for r in results] == [False] * 3 + [True] * 57
    assert {json.loads(r.content)["error"] for r in results[3:]} == {"too_many_calls"}
    assert len(turn.actions) == 3


# --- what T108 can read through run_turn (E9) -----------------------------------------


async def test_a_harness_can_hear_every_call_record_through_run_turn(
    world: World,
) -> None:
    """E9: `finish_turn` used to replace any sink the caller passed, so a harness never
    saw the per-call records. `extra_sinks` come after the persisting ones."""
    conversation = await world.start()
    heard = CollectingSink()
    world.model.queue += [
        asking(take()),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    turn = await run_turn(
        world.scope,
        world.llm,
        world.a,
        world.inbound(conversation, text=PHONE_TEXT),
        extra_sinks=(heard,),
    )
    assert turn.state == "replied"
    assert [(r.outcome, r.purpose) for r in heard.records] == [
        ("ok", "receptionist_turn"),
        ("ok", "receptionist_turn"),
    ]
    assert heard.records[1].input_tokens >= 0 and heard.records[0].conversation_id == (
        conversation
    )
    # The cost rows are still written, once each: no change to `llm_calls`.
    assert world.calls(conversation) == ["receptionist_turn:receptionist-v11:ok"] * 2


async def test_a_corrected_false_claim_is_counted_on_the_stored_reply(
    world: World,
) -> None:
    """A model that falsely claimed `message_taken` and was fixed by the retry must not
    look like a clean pass."""
    conversation = await world.start()
    world.model.queue += [
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
        scripted_reply(answer("עוד לא רשמתי. מה הטלפון?", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, text="תרשמו הודעה")
    assert turn.reply is not None and turn.reply.held_back == 1
    # It is stored with the reply, so a page or a harness that reads the chat sees it.
    view = await get_conversation_view(world, conversation)
    assert view.turns[0].reply is not None and view.turns[0].reply.held_back == 1
    clean = await world.say(conversation, text="כמה עולה?")
    assert clean.reply is not None and clean.reply.held_back == 0


# --- the lock is what makes a writer wait for the claim (Q3) --------------------------


async def test_a_writer_waits_for_the_claim_it_depends_on_instead_of_reading_around_it(
    world: World,
) -> None:
    """Q3: the conversation's advisory lock. A claim that has not committed holds it;
    the ending of that turn, written from another connection, waits for it and then
    finds the message. Without the lock the writer reads the events as they were, sees
    no message of this turn and writes nothing."""
    conversation = await world.start()
    claim = world.scope()
    session = await claim.__aenter__()
    begun = await begin_turn(session, world.a, world.inbound(conversation))
    writer = asyncio.create_task(
        append_ending(
            world.scope,
            begun,
            "reply",
            {
                "outcome": "answered",
                "parts": [{"type": "text", "text": "x"}],
                "facts": [],
            },
        )
    )
    await asyncio.sleep(0.5)
    assert not writer.done(), "the writer did not wait for the claim's lock"
    await claim.__aexit__(None, None, None)  # the claim commits
    ended = await asyncio.wait_for(writer, 10)
    assert world.events(conversation) == ["1:customer_message:", "1:reply:"]
    assert ended.state == "replied"
