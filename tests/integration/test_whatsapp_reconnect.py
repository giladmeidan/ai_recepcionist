# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""Meta refuses the token or the account (T381 part B; brief criteria 6 and 11), on a
throwaway database against the fake Graph.

Pinned: a refused token on a send marks the card within the job, after the same free
read as "בדיקת חיבור" confirms it; a refusal of one recipient or a rate limit marks
nothing; the chat goes to a person; while marked, a new message makes no model call;
a token that reads fine clears the mark; Meta not answering stores nothing; a token the
owner replaced meanwhile is never marked by the old one's result; only the job's own
business is marked."""

import uuid
from collections.abc import Iterator

import pytest
from aibos_api.modules.channels.fake_graph import FakeGraph

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (  # noqa: F401 - fixtures
    OWNER_TEXT,
    Api,
    api,
)
from tests.integration.test_whatsapp_graph import (  # noqa: F401 - fixtures
    NUMBER,
    TOKEN,
    Worker,
    chat,
    delivery_of,
    forget_config,
    graph,
    seal,
    worker,
)
from tests.integration.test_whatsapp_pause import handed_off
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    Chat,
    api_engine,
    engine,
    said,
)
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

NEW_TOKEN = "EAAB-integration-second-token-1a2b3c"


@pytest.fixture(autouse=True)
def job_may_mark(throwaway: Target, built: tuple[str, JobPrincipal]) -> Iterator[None]:
    """The grant and the policy of T381's migration, which another branch holds: added
    here only when this database has them not, and then taken away again."""
    role = built[1].role
    (has,) = throwaway.sql(
        f"select has_column_privilege('{role}', 'public.channel_connections', "
        "'last_check_code', 'update')"
    )
    if has == "t":
        yield
        return
    own = "business_id = (select private.job_business_id())"
    throwaway.sql(
        "grant update (last_checked_at, last_check_code, updated_at) on "
        f"public.channel_connections to {role}; create policy t381_test_job_update "
        f"on public.channel_connections for update to {role} using ({own}) "
        f"with check ({own})"
    )
    try:
        yield
    finally:
        throwaway.sql(
            "drop policy t381_test_job_update on public.channel_connections; revoke "
            "update (last_checked_at, last_check_code, updated_at) on "
            f"public.channel_connections from {role}"
        )


def mark(world: Chat) -> str:
    (found,) = world.table(
        "select coalesce(last_check_code, '-') from public.channel_connections "
        f"where id = '{world.connection}'"
    )
    return found


def marks(world: Chat) -> list[str]:
    return world.table(
        "select payload ->> 'code' from public.audit_events "
        f"where business_id = '{world.business}' "
        "and action = 'channel.needs_reconnect' order by created_at"
    )


def handoffs(world: Chat) -> list[str]:
    return world.table(
        f"select reason from public.handoffs where business_id = '{world.business}'"
    )


def marked_already(world: Chat) -> None:
    """A check found the token refused a while ago, as `postgres`."""
    world.table(
        "update public.channel_connections set last_check_code = 'token_refused', "
        f"last_checked_at = now() where id = '{world.connection}'"
    )


def token_stops_working(graph: FakeGraph) -> None:
    graph.numbers[NUMBER].token = "no longer this one"


def answers(world: Chat, text: str = "תספורת עולה 120 שקלים") -> None:
    world.model.queue.append(said(text, outcome="answered"))


async def test_a_refused_token_marks_the_card_and_asks_a_person_within_the_job(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    chat.inbound("כמה עולה תספורת?")
    answers(chat)
    token_stops_working(graph)

    await worker.run()

    assert delivery_of(chat) == ["1.1:failed:token_refused:"]
    assert graph.calls == ["typing", "send", "read"]
    assert mark(chat) == "token_refused"
    assert marks(chat) == ["token_refused"]
    assert handoffs(chat) == ["receptionist_failed"]
    # the job again sends nothing and records nothing twice
    await worker.run()
    assert graph.calls == ["typing", "send", "read"]
    assert marks(chat) == ["token_refused"] and len(handoffs(chat)) == 1


@pytest.mark.parametrize("refusal", ["recipient_not_allowed", "rate_limit"])
async def test_a_refusal_of_one_send_marks_nothing_and_asks_nobody(
    chat: Chat, worker: Worker, graph: FakeGraph, refusal: str
) -> None:
    chat.inbound("שלום")
    answers(chat)
    graph.fail("send", refusal)

    await worker.run()

    assert delivery_of(chat) == ["1.1:failed:refused:"]
    assert graph.calls == ["typing", "send"]
    assert mark(chat) == "-" and marks(chat) == [] and handoffs(chat) == []


async def test_an_account_refusal_asks_a_person_and_marks_nothing(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    chat.inbound("שלום")
    answers(chat)
    graph.fail("send", "account")

    await worker.run()

    assert delivery_of(chat) == ["1.1:failed:account_refused:"]
    assert "read" not in graph.calls and mark(chat) == "-"
    assert handoffs(chat) == ["receptionist_failed"]


async def test_a_refusal_that_the_read_does_not_confirm_marks_nothing(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    chat.inbound("שלום")
    answers(chat)
    graph.fail("send", "token")  # the read still accepts the token

    await worker.run()

    assert graph.calls == ["typing", "send", "read"]
    assert mark(chat) == "-" and marks(chat) == []
    # the reply was refused all the same
    assert handoffs(chat) == ["receptionist_failed"]


async def test_meta_not_answering_the_read_stores_nothing(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    chat.inbound("שלום")
    answers(chat)
    graph.fail("send", "token")
    graph.fail("read", "server_error")

    await worker.run()

    assert mark(chat) == "-" and marks(chat) == []


async def test_while_marked_a_new_message_makes_no_model_call_and_goes_to_a_person(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    marked_already(chat)
    token_stops_working(graph)
    chat.inbound("יש תור מחר?")

    await worker.run()

    assert chat.model.requests == [] and graph.calls == ["read"]
    assert delivery_of(chat) == []
    assert handoffs(chat) == ["receptionist_failed"]
    assert marks(chat) == []  # it was marked already
    # her next message is a record of the paused chat: no model, no second handoff
    chat.inbound("הלו?")
    await worker.run()
    assert chat.model.requests == [] and len(handoffs(chat)) == 1


async def test_a_marked_connection_that_reads_ok_is_cleared_and_she_answers(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    marked_already(chat)
    chat.inbound("שלום")
    answers(chat)

    await worker.run()

    assert mark(chat) == "ok" and len(chat.model.requests) == 1
    assert [d.split(":")[1] for d in delivery_of(chat)] == ["sent"]
    assert handoffs(chat) == []


async def test_a_marked_connection_while_meta_does_not_answer_is_tried_as_usual(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    marked_already(chat)
    chat.inbound("שלום")
    answers(chat)
    graph.fail("read", "server_error")

    await worker.run()

    assert mark(chat) == "token_refused" and len(chat.model.requests) == 1
    assert [d.split(":")[1] for d in delivery_of(chat)] == ["sent"]


async def test_a_token_replaced_while_the_old_one_was_read_is_not_marked(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    chat.inbound("שלום")
    answers(chat)
    token_stops_working(graph)

    async def owner_reconnects(operation: str) -> None:
        if operation != "read":
            return
        # the read in flight carries the old token and is refused; meanwhile the owner
        # saved a new one
        graph.numbers[NUMBER].token = NEW_TOKEN
        chat.table(
            "delete from public.channel_credentials "
            f"where connection_id = '{chat.connection}'"
        )
        seal(chat, NEW_TOKEN)

    graph.before = owner_reconnects

    await worker.run()

    assert graph.calls == ["typing", "send", "read"]
    assert mark(chat) == "-" and marks(chat) == []


async def test_a_token_that_does_not_open_is_marked_without_a_read(
    chat: Chat, graph: FakeGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    seal(chat, bound_to=uuid.uuid4())  # a moved row: it does not open here
    chat.inbound("שלום")
    answers(chat)

    await Worker(chat, graph, monkeypatch).run()

    assert graph.calls == []
    assert delivery_of(chat) == ["1.1:failed:token_refused:"]
    assert mark(chat) == "unreadable" and marks(chat) == ["unreadable"]
    assert handoffs(chat) == ["receptionist_failed"]


async def test_a_refused_staff_reply_marks_the_card_too(
    chat: Chat, api: Api, graph: FakeGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    seal(chat)
    worker = Worker(chat, graph, monkeypatch)
    await handed_off(chat)
    (chat_id,) = chat.chats()
    assert (await api.reply(chat_id)).status_code == 201
    token_stops_working(graph)

    await worker.run()

    assert graph.calls == ["send", "read"]
    assert mark(chat) == "token_refused" and marks(chat) == ["token_refused"]
    assert len(handoffs(chat)) == 1  # the chat has its person already


async def test_the_job_marks_only_its_own_business(
    chat: Chat, worker: Worker, graph: FakeGraph, auth_users: AuthUsers
) -> None:
    (theirs,) = seed(chat.target, Seed(auth_users[1].id, "B"))
    (other,) = chat.table(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) select '{theirs}', channel, provider, "
        "'104000000000999' from public.channel_connections "
        f"where id = '{chat.connection}' returning id"
    )
    chat.inbound("שלום")
    answers(chat)
    token_stops_working(graph)

    await worker.run()

    assert mark(chat) == "token_refused"
    assert chat.table(
        "select coalesce(last_check_code, '-') from public.channel_connections "
        f"where id = '{other}'"
    ) == ["-"]
