"""T383: two copies of the server share every limit.

A copy is a `create_app` with its own engine; both are on one throwaway database, so
what one counts the other sees, and a "restarted" copy is a new app with a new engine
(it holds nothing of the old one's). Requests are sent at the same moment, spread over
the copies. Time passes by ageing the rows: the database's clock is the only one.

THROWAWAY ONLY: the fixtures of `test_businesses.py`."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Annotated, Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.identity.service import (
    UserContext,
    get_current_user,
    get_user_session,
    user_session_scope,
)
from aibos_api.modules.llm import ProviderUnavailable, ScriptedLLM
from aibos_api.modules.llm.runner import CallRunner
from fastapi import Depends, Request
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_brain_routes import PUBLISH, Salon
from tests.integration.test_businesses import (  # noqa: F401 - fixtures
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
    throwaway_db,
)
from tests.integration.test_interview import (
    MESSAGES,
    PRICE,
    PRICE_FACT,
    asked,
    extracted,
)
from tests.integration.test_limit_functions import admin
from tests.integration.test_preferences import CASUAL, ROUTE, interview
from tests.integration.test_preferences import answer as preference
from tests.integration.test_receptionist_routes import StreamingModel, names, parse
from tests.integration.test_receptionist_turn import publish_as_postgres
from tests.integration.test_snapshots import fill

pytestmark = pytest.mark.anyio

# Small numbers, the default windows: the numbers themselves are settings, and the load
# test (`tests/load/two_copies.py`) uses the real ones.
LIMITS = {
    "brain_write_rate_limit": 6,
    "publish_rate_limit": 4,
    "draft_start_rate_limit": 3,
}
# kind -> (the request, its body, what an allowed one answers, the limit, the window)
KINDS: dict[str, tuple[tuple[str, str], Any, int, int, int]] = {
    "changes": (
        ("PUT", "/brain/location"),
        {"city": "c"},
        200,
        LIMITS["brain_write_rate_limit"],
        60,
    ),
    # Counted, then refused by the publish gate: there is no simulation of the draft.
    "publishes": (PUBLISH[:2], PUBLISH[2], 409, LIMITS["publish_rate_limit"], 600),
    "practice starts": (
        ("POST", "/conversations"),
        {"draft": True},
        201,
        LIMITS["draft_start_rate_limit"],
        600,
    ),
}


class Copy:
    """One copy of the server, and a client that reaches only it."""

    def __init__(
        self,
        target: Target,
        stack: AsyncExitStack,
        connections: int | None,
        llm: CallRunner | None,
    ) -> None:
        settings = target.settings.model_copy(update=LIMITS)
        self.app = create_app(settings, llm=llm)
        engine = create_engine(settings, connections=connections)
        stack.push_async_callback(engine.dispose)
        self.factory = create_session_factory(engine)
        self.app.state.session_factory = self.factory
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://t")
        stack.push_async_callback(self.client.aclose)
        stack.push_async_callback(self.app.state.turn_runner.shutdown, 0.1)


Start = Callable[..., Awaitable[Copy]]


@pytest.fixture
async def start() -> AsyncIterator[Callable[..., Copy]]:
    """`start(target)`: one more copy, on an engine of its own."""
    async with AsyncExitStack() as stack:

        def make(
            target: Target,
            connections: int | None = None,
            llm: CallRunner | None = None,
        ) -> Copy:
            return Copy(target, stack, connections, llm)

        yield make


def filled(
    copy: Copy,
    target: Target,
    users: AuthUsers,
) -> Salon:
    """A salon of user A whose draft is ready to chat with."""
    salon = Salon(copy.client, target, users[0], "owner")
    fill(target, salon.id)
    return salon


async def send(salon: Salon, copy: Copy, kind: str) -> httpx.Response:
    (method, path), body, _, _, _ = KINDS[kind]
    salon.http = copy.client
    return await salon.call(method, path, body)


async def at_once(
    salon: Salon, copies: list[Copy], kind: str, count: int
) -> list[httpx.Response]:
    """`count` requests at the same moment, one copy after the other."""
    return list(
        await asyncio.gather(
            *(send(salon, copies[n % len(copies)], kind) for n in range(count))
        )
    )


def time_passes(target: Target, seconds: float) -> None:
    target.sql(
        "update private.limit_uses "
        f"set expires_at = expires_at - make_interval(secs => {seconds})"
    )


@pytest.mark.parametrize("kind", KINDS)
async def test_a_user_gets_exactly_the_allowed_number_across_two_copies(
    kind: str,
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    copies = [start(throwaway), start(throwaway)]
    salon = filled(copies[0], throwaway, auth_users)
    _, _, allowed, limit, window = KINDS[kind]

    answers = await at_once(salon, copies, kind, 2 * limit)
    passed = [a for a in answers if a.status_code != 429]
    assert [a.status_code for a in passed] == [allowed] * limit, [
        a.text for a in passed
    ]
    waits = [int(a.headers["retry-after"]) for a in answers if a.status_code == 429]
    assert len(waits) == limit
    assert all(window - 30 <= wait <= window for wait in waits), waits

    # the waiting time is true, on either copy: short of it still refused, after it not
    time_passes(throwaway, min(waits) - 10)
    early = await send(salon, copies[1], kind)
    assert early.status_code == 429
    wait = int(early.headers["retry-after"])
    assert 1 <= wait <= 20
    time_passes(throwaway, wait)
    assert (await send(salon, copies[0], kind)).status_code == allowed


async def test_a_restarted_copy_gives_nobody_a_new_allowance(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    old = [start(throwaway), start(throwaway)]
    salon = filled(old[0], throwaway, auth_users)
    for kind, (_, _, _, limit, _) in KINDS.items():
        answers = await at_once(salon, old, kind, limit)
        assert 429 not in [a.status_code for a in answers], kind

    new = [start(throwaway), start(throwaway)]  # both restarted
    for kind in KINDS:
        answers = await at_once(salon, new, kind, 2)
        assert [a.status_code for a in answers] == [429, 429], kind


async def test_a_change_and_a_practice_start_need_one_connection_each(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The count is a transaction of its own, over before the route's session opens: a
    request that held both would wait for a second connection and answer 503."""
    copy = start(throwaway, connections=1)
    salon = filled(copy, throwaway, auth_users)
    for kind, (_, _, allowed, _, _) in KINDS.items():
        answer = await send(salon, copy, kind)
        assert answer.status_code == allowed, (kind, answer.text)


async def test_a_place_taken_through_one_copy_is_counted_by_the_other(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The port's two calls for places, on the real functions."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    copies = [start(throwaway), start(throwaway)]

    def scope(copy: Copy) -> Any:
        return lambda: user_session_scope(copy.factory, UserContext(user_id=owner))

    async def take(copy: Copy) -> uuid.UUID | None:
        store = copy.app.state.limits.store
        made: uuid.UUID | None = await store.take_place(
            scope(copy), "turn", business, limit=1, lease_seconds=120
        )
        return made

    place = await take(copies[0])
    assert place is not None
    assert await take(copies[1]) is None
    await copies[1].app.state.limits.store.leave_place(scope(copies[1]), place)
    assert await take(copies[1]) is not None


# --- a salon's places (criterion 3) ---------------------------------------------------


def places(target: Target) -> list[str]:
    """The kinds of the places held now (lease not over)."""
    return target.sql(
        "select kind from private.limit_uses where kind in "
        "('turn', 'preferences_suggest') and expires_at > clock_timestamp()"
    )


async def until(done: Callable[[], bool]) -> None:
    async with asyncio.timeout(20):
        while not done():
            await asyncio.sleep(0.02)


async def idle(*copies: Copy) -> None:
    await until(lambda: all(c.app.state.turn_runner.running == 0 for c in copies))


def live_salon(copy: Copy, target: Target, users: AuthUsers) -> Salon:
    """A salon of user A with a published version to chat on."""
    salon = Salon(copy.client, target, users[0], "owner")
    publish_as_postgres(target, salon.id, users[0].id, 1, "120.00")
    return salon


async def post(salon: Salon, copy: Copy, path: str, body: Any) -> httpx.Response:
    return await copy.client.post(
        f"/v1/businesses/{salon.id}{path}", json=body, headers=bearer(salon.user)
    )


async def chat(salon: Salon, copy: Copy) -> str:
    made = await post(salon, copy, "/conversations", {})
    assert made.status_code == 201, made.text
    return f"/conversations/{made.json()['conversation_id']}/messages"


def message(text: str = PRICE, key: str | None = None) -> dict[str, str]:
    return {"message_key": key or str(uuid.uuid4()), "text": text}


def ending(answered: httpx.Response) -> str:
    assert answered.status_code == 200, answered.text
    return names(parse(answered.text)[0])[-1]


def refusal(answered: httpx.Response) -> tuple[int, str]:
    return answered.status_code, answered.json()["error"]["code"]


async def test_five_answers_of_a_salon_run_across_two_copies_and_the_sixth_is_busy(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    model = StreamingModel()
    model.hold = True
    copies = [start(throwaway, llm=model.runner()) for _ in range(2)]
    salon = live_salon(copies[0], throwaway, auth_users)
    chats = [await chat(salon, copies[0]) for _ in range(6)]

    sends = [
        asyncio.create_task(post(salon, copies[n % 2], path, message()))
        for n, path in enumerate(chats)
    ]
    await until(lambda: len(model.requests) == 5 and any(s.done() for s in sends))
    ((n, busy),) = [(n, s.result()) for n, s in enumerate(sends) if s.done()]
    assert refusal(busy) == (429, "receptionist_busy")
    assert busy.headers["retry-after"] == "5"
    assert throwaway.sql(
        "select count(*) from public.conversation_events where conversation_id = "
        f"'{chats[n].split('/')[2]}'"
    ) == ["0"]
    # Each is held for the time limit of an answer, by the database's clock.
    left = throwaway.sql(
        "select extract(epoch from expires_at - clock_timestamp()) "
        "from private.limit_uses where kind = 'turn'"
    )
    assert len(left) == 5 and all(100 < float(s) <= 120 for s in left), left
    # A chat one copy is answering is read through the other (criterion 7).
    other = (n + 1) % 6
    view = chats[other].removesuffix("/messages")
    read = await copies[(other + 1) % 2].client.get(
        f"/v1/businesses/{salon.id}{view}", headers=bearer(salon.user)
    )
    assert read.status_code == 200 and read.json()["running"] is True, read.text

    model.release.set()
    answers = await asyncio.gather(*sends)
    assert sorted(a.status_code for a in answers) == [200] * 5 + [429]
    await idle(*copies)
    assert places(throwaway) == [] and len(model.requests) == 5


async def test_a_dead_copys_places_are_free_after_the_time_limit_of_an_answer(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    dead = start(throwaway)
    copy = start(throwaway, llm=StreamingModel().runner())
    salon = live_salon(copy, throwaway, auth_users)
    path = await chat(salon, copy)

    def scope() -> Any:
        return user_session_scope(dead.factory, UserContext(user_id=salon.user.id))

    for _ in range(5):  # answers it was giving when it stopped: never given back
        assert await dead.app.state.limits.store.take_place(
            scope, "turn", salon.id, limit=5, lease_seconds=120
        )
    assert refusal(await post(salon, copy, path, message()))[0] == 429
    time_passes(throwaway, 110)
    assert refusal(await post(salon, copy, path, message()))[0] == 429
    time_passes(throwaway, 10)
    assert ending(await post(salon, copy, path, message())) == "done"


@pytest.mark.parametrize("route", ["practice", "setup"])
async def test_a_place_is_given_back_however_the_answer_ends(
    route: str,
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    copy = start(throwaway)
    salon = live_salon(copy, throwaway, auth_users)
    path = MESSAGES if route == "setup" else await chat(salon, copy)
    state = copy.app.state
    state.llm = (
        ScriptedLLM([extracted([PRICE_FACT]), asked()])
        if route == "setup"
        else StreamingModel().runner()
    )

    key = str(uuid.uuid4())
    assert ending(await post(salon, copy, path, message(key=key))) == "done"
    await idle(copy)
    assert places(throwaway) == []
    # A repeated key asks no model: given back at once, not by a task.
    assert ending(await post(salon, copy, path, message(key=key))) == "done"
    assert places(throwaway) == []

    state.llm = ScriptedLLM([ProviderUnavailable("boom")])
    assert ending(await post(salon, copy, path, message("עוד"))) == "failed"
    await idle(copy)
    assert places(throwaway) == []

    held = StreamingModel()
    held.hold = True
    state.llm = held.runner()
    running = asyncio.create_task(post(salon, copy, path, message("ועוד")))
    await asyncio.wait_for(held.entered.wait(), 10)
    assert places(throwaway) == ["turn"]
    # A claim that fails (an answer is running in this chat) gives its own back.
    second = await post(salon, copy, path, message("שוב"))
    assert refusal(second) == (409, "turn_in_progress")
    assert places(throwaway) == ["turn"]
    await state.turn_runner.shutdown(0.1)  # the answer is cancelled
    assert ending(await running) == "failed"
    assert places(throwaway) == [] and state.turn_runner._held == 0


async def test_an_answer_and_a_suggestion_need_one_connection_each(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The place is a transaction of its own, over before the claim or the route's
    session opens: a request that held two would answer 503."""
    copy = start(throwaway, connections=1)
    salon = live_salon(copy, throwaway, auth_users)
    path = await chat(salon, copy)
    state = copy.app.state
    for where, llm in (
        (path, StreamingModel().runner()),
        (MESSAGES, ScriptedLLM([extracted([PRICE_FACT]), asked()])),
    ):
        state.llm = llm
        assert ending(await post(salon, copy, where, message())) == "done"
        await idle(copy)
        assert places(throwaway) == [], where

    state.llm = ScriptedLLM([preference(tone="חם")])
    suggested = await post(salon, copy, ROUTE, None)
    assert suggested.status_code == 200, suggested.text
    assert suggested.json()["reason"] == "suggested"
    assert places(throwaway) == []


async def test_a_salon_has_one_suggestion_at_a_time_across_two_copies(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    model = StreamingModel()
    model.hold = True
    model.queue = [preference(tone="חם")]
    copies = [start(throwaway, llm=model.runner()) for _ in range(2)]
    salon = Salon(copies[0].client, throwaway, auth_users[0], "owner")
    interview(salon, CASUAL)

    first = asyncio.create_task(post(salon, copies[0], ROUTE, None))
    await asyncio.wait_for(model.entered.wait(), 10)
    assert places(throwaway) == ["preferences_suggest"]
    second = await post(salon, copies[1], ROUTE, None)
    assert refusal(second) == (429, "preferences_suggest_busy")
    model.release.set()
    assert (await first).status_code == 200
    assert places(throwaway) == [] and len(model.requests) == 1


# --- a count that cannot be made, a send whose request fails, a stop ------------------


def location(salon: Salon) -> list[str]:
    return salon.target.sql(
        f"select city from public.business_locations where business_id = '{salon.id}'"
    )


async def test_while_the_count_is_locked_elsewhere_it_is_503_and_nothing_is_written(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The count waits for the lock of its own user or salon; the database ends the
    statement after 3 s, and the change is refused, never let through."""
    model = StreamingModel()
    copy = start(throwaway, llm=model.runner())
    salon = live_salon(copy, throwaway, auth_users)
    path = await chat(salon, copy)
    before = location(salon)
    holder = admin(throwaway)
    try:
        for key in (f"brain_write:{salon.user.id}", f"turn:{salon.id}"):
            holder.execute(
                "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"limits:{key}",),
            )
        change = await copy.client.put(
            f"/v1/businesses/{salon.id}/brain/location",
            json={"city": "c"},
            headers=bearer(salon.user),
        )
        answer = await post(salon, copy, path, message())
    finally:
        holder.close()
    assert refusal(change) == (503, "database_unavailable")
    assert refusal(answer) == (503, "database_unavailable")
    assert location(salon) == before and model.requests == []
    assert throwaway.sql("select count(*) from private.limit_uses") == ["0"]
    events = "select count(*) from public.conversation_events where conversation_id"
    assert throwaway.sql(f"{events} = '{path.split('/')[2]}'") == ["0"]
    assert copy.app.state.turn_runner._held == 0


def hold(llm: ScriptedLLM) -> tuple[asyncio.Event, asyncio.Event]:
    """The setup's scripted model waits: (a call is in, let the calls go)."""
    entered, release = asyncio.Event(), asyncio.Event()
    script = llm._script
    answer = script.send

    async def held(request: Any, model: str) -> Any:
        entered.set()
        await release.wait()
        return await answer(request, model)

    script.send = held  # type: ignore[method-assign]
    return entered, release


def own_session_fails_once(copy: Copy) -> None:
    """The session of the route itself (`UserSessionDep`) is unavailable, once."""
    left = [True]

    async def session(
        request: Request, user: Annotated[UserContext, Depends(get_current_user)]
    ) -> AsyncIterator[AsyncSession]:
        if left:
            left.pop()
            raise AppError(ErrorCode.DATABASE_UNAVAILABLE, 503, "unavailable")
        factory = request.app.state.session_factory
        async with user_session_scope(factory, user) as made:
            yield made

    copy.app.dependency_overrides[get_user_session] = session


def stored(salon: Salon, route: str, path: str) -> list[str]:
    """The kinds of what the chat holds, in order."""
    if route == "setup":
        return salon.target.sql(
            "select kind from public.onboarding_messages "
            f"where business_id = '{salon.id}' order by seq"
        )
    return salon.target.sql(
        "select kind from public.conversation_events "
        f"where conversation_id = '{path.split('/')[2]}' order by seq"
    )


@pytest.mark.parametrize("route", ["practice", "setup"])
async def test_a_send_whose_own_session_fails_is_answered_once_by_the_same_key(
    route: str,
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """The answer starts before the route's own session opens, so a 503 from it does
    not mean that nothing was stored: the page sends the same key again."""
    copy = start(throwaway)
    salon = live_salon(copy, throwaway, auth_users)
    path = MESSAGES if route == "setup" else await chat(salon, copy)
    state = copy.app.state
    body = message()
    if route == "setup":
        scripted = ScriptedLLM([extracted([PRICE_FACT]), asked()])
        entered, release = hold(scripted)
        state.llm = scripted
    else:
        model = StreamingModel()
        model.hold = True
        entered, release = model.entered, model.release
        state.llm = model.runner()

    # A key whose send stored nothing (no database at all) is sent as usual later.
    factory = state.session_factory

    def no_database() -> Any:
        raise PoolTimeoutError()

    state.session_factory = no_database
    refused = await post(salon, copy, path, body)
    assert refusal(refused) == (503, "database_unavailable")
    state.session_factory = factory
    assert stored(salon, route, path) == []

    own_session_fails_once(copy)
    first = await post(salon, copy, path, body)
    assert refusal(first) == (503, "database_unavailable")
    await asyncio.wait_for(entered.wait(), 10)
    early = await post(salon, copy, path, body)
    assert refusal(early) == (409, "turn_in_progress")
    release.set()
    await idle(copy)
    assert ending(await post(salon, copy, path, body)) == "done"

    wanted = (
        ["owner_message", "reply"]
        if route == "setup"
        else ["customer_message", "reply"]
    )
    assert [k for k in stored(salon, route, path) if k in wanted] == wanted
    assert places(throwaway) == []


async def test_a_stop_waits_for_the_place_of_a_cancelled_suggestion(
    start: Callable[..., Copy],
    throwaway: Target,  # noqa: F811
    auth_users: AuthUsers,
) -> None:
    """uvicorn cancels the requests still running, then runs the app's shutdown, which
    disposes of the engine: the place is given back before that."""
    model = StreamingModel()
    model.hold = True
    copy = start(throwaway, llm=model.runner())
    salon = Salon(copy.client, throwaway, auth_users[0], "owner")
    interview(salon, CASUAL)
    async with copy.app.router.lifespan_context(copy.app):
        press = asyncio.create_task(post(salon, copy, ROUTE, None))
        await asyncio.wait_for(model.entered.wait(), 10)
        assert places(throwaway) == ["preferences_suggest"]
        press.cancel()
    assert places(throwaway) == []
    with pytest.raises(asyncio.CancelledError):
        await press
