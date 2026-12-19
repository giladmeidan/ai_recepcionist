# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The WhatsApp webhook end to end on a throwaway database (T315 step 3): a signed POST
through the real route, the real two doors (the API login's lookup, the job principal's
transaction), the real queue's enqueue, and the rows and jobs it leaves.

THROWAWAY ONLY: `t315_*` from every migration with the job role, as
`test_channel_tables.py` (whose fixtures and `World` this file reuses). Nothing is
applied to the shared stack. The turn itself (the worker's handler) is step 4: here a
stored message is proven to wake exactly one `channels.whatsapp_turn` job and the
handler is not run."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine
from aibos_api.core.jobs.port import (
    JobDefinition,
    JobId,
    JobQueueUnavailable,
)
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    ConnectionRef,
    Customer,
    Delivery,
    PayloadBuilder,
)
from aibos_api.modules.channels.door import DatabaseDoor, WebhookDoor
from pydantic import BaseModel, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_businesses import AuthUsers, Target, worker_settings
from tests.integration.test_channel_tables import (  # noqa: F401 - fixtures
    PROVIDER,
    World,
    built,
    throwaway,
)
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

SECRET = "integration-app-secret"
TOKEN = "integration-verify-token"
HEBREW = "רציתי לקבוע תור לתספורת"
PATH = "/v1/webhooks/whatsapp"
SIGNATURE = "X-Hub-Signature-256"
# Whole seconds, so the stored `provider_timestamp` can be compared exactly.
NOW = datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> Iterator[World]:
    made = World(throwaway, auth_users)
    try:
        yield made
    finally:
        throwaway.sql("delete from procrastinate.procrastinate_jobs")


class Rig:
    """The app on the throwaway database, a client for it and what to ask afterwards."""

    def __init__(
        self,
        world: World,
        client: httpx.AsyncClient,
        queue: ProcrastinateJobQueue,
        door: WebhookDoor,
    ) -> None:
        self.world = world
        self.client = client
        self.queue = queue
        self.door = door

    def sender(self, number: str = "acc-a", **values: Any) -> PayloadBuilder:
        values.setdefault("clock", lambda: NOW)
        return PayloadBuilder(SECRET, number, **values)

    async def post(self, delivery: Delivery) -> httpx.Response:
        return await self.client.post(
            PATH, content=delivery.body, headers=delivery.headers
        )

    def rows(self, business: uuid.UUID, columns: str, where: str = "true") -> list[str]:
        return self.world.target.sql(
            f"select {columns} from public.channel_messages "
            f"where business_id = '{business}' and {where} "
            "order by provider_timestamp, provider_message_id"
        )

    def count(self, table: str, business: uuid.UUID | None = None) -> int:
        where = f" where business_id = '{business}'" if business else ""
        return int(self.world.target.sql(f"select count(*) from {table}{where}")[0])

    def jobs(self) -> list[dict[str, Any]]:
        lines = self.world.target.sql(
            "select args::text from procrastinate.procrastinate_jobs "
            "where task_name = 'channels.whatsapp_turn' order by id"
        )
        return [json.loads(line) for line in lines]

    def everything(self) -> tuple[int, int, int, int, int]:
        return (
            self.count("public.channel_messages"),
            self.count("public.contacts"),
            self.count("public.contact_identities"),
            self.count("procrastinate.procrastinate_jobs"),
            self.count("public.audit_events"),
        )


def door_engine(throwaway: Target, built: tuple[str, JobPrincipal]) -> AsyncEngine:
    """The door's own engine, on the worker's login (T043, ADR-044 decision 2): the
    API's login can neither run the lookup nor become the job role."""
    return create_engine(
        worker_settings(throwaway.settings, built[0], built[1]), login="worker"
    )


@pytest.fixture
async def rig(
    world: World, throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[Rig]:
    engine = door_engine(throwaway, built)
    queue = ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS)
    door = DatabaseDoor(engine, job_role=built[1].role)
    app = create_app(
        webhook_settings(throwaway.settings), jobs=queue, webhook_door=door
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield Rig(world, c, queue, door)
    finally:
        await engine.dispose()


def webhook_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "whatsapp_webhook_enabled": True,
            "whatsapp_app_secret": SecretStr(SECRET),
            "whatsapp_verify_token": SecretStr(TOKEN),
        }
    )


# --- storing once and waking one turn ---


async def test_a_signed_text_is_stored_once_with_its_contact_and_wakes_one_turn(
    rig: Rig,
) -> None:
    world = rig.world
    sender = rig.sender(customer=Customer("IL.1111", "972501234567"))
    delivery = sender.deliver(sender.text(HEBREW))

    response = await rig.post(delivery)

    assert response.status_code == 200 and response.json() == {"status": "ok"}
    (row,) = rig.rows(
        world.a,
        "direction, kind, handled_as, body, reply_id, connection_id, "
        "conversation_id is null, provider_timestamp = "
        f"to_timestamp({int(NOW.timestamp())})",
    )
    assert row.split("|") == [
        "inbound",
        "text",
        "turn",
        HEBREW,
        "",
        str(world.connection_a),
        "t",
        "t",
    ]
    contact = world.target.sql(
        "select c.phone, c.phone_verified from public.contact_identities i "
        "join public.contacts c "
        "on c.business_id = i.business_id and c.id = i.contact_id "
        f"where i.business_id = '{world.a}' and i.provider_user_id = 'IL.1111'"
    )
    assert contact == ["+972501234567|t"]
    (job,) = rig.jobs()
    assert job["business_id"] == str(world.a)
    assert set(job["payload"]) == {"contact_id", "connection_id"}  # ids, never text
    assert job["payload"]["connection_id"] == str(world.connection_a)
    assert HEBREW not in json.dumps(job, ensure_ascii=False)
    # Another business has nothing of it.
    assert rig.count("public.channel_messages", world.b) == 0
    assert rig.count("public.contacts", world.b) == 1  # the seeded one only


async def test_the_apps_own_door_logs_in_as_the_worker_and_stores_and_queues_once(
    rig: Rig,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T043 criterion 10: no door is handed over, so the lifespan builds the real one,
    on its own engine on the worker's login (`WORKER_DATABASE_URL`), while the API's
    engine stays on `DATABASE_URL`. The one thing a test changes is the job role's name
    (a stand-in before the window)."""
    from aibos_api import app as app_module

    made: list[Any] = []

    def door_for(engine: AsyncEngine) -> DatabaseDoor:
        made.append(engine)
        return DatabaseDoor(engine, job_role=built[1].role)

    monkeypatch.setattr(app_module, "DatabaseDoor", door_for)
    settings = webhook_settings(throwaway.settings).model_copy(
        update={
            "worker_database_url": worker_settings(
                throwaway.settings, built[0], built[1]
            ).worker_database_url
        }
    )
    app = create_app(settings, jobs=rig.queue)
    sender = rig.sender(customer=Customer("IL.1111", "972501234567"))
    delivery = sender.deliver(sender.text(HEBREW))
    async with app.router.lifespan_context(app):
        (door_engine_,) = made
        assert door_engine_.url.username == built[1].login
        assert app.state.engine.url.username != built[1].login
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            first = await client.post(
                PATH, content=delivery.body, headers=delivery.headers
            )
            again = await client.post(
                PATH, content=delivery.body, headers=delivery.headers
            )
    assert first.status_code == 200 and again.status_code == 200
    assert len(rig.rows(rig.world.a, "id")) == 1  # stored once, the retry a no-op
    assert len(rig.jobs()) == 1  # and one turn woken


async def test_a_tap_is_stored_with_its_id_and_title_for_the_turn(rig: Rig) -> None:
    sender = rig.sender()
    delivery = sender.deliver(
        sender.button_reply("slot:1", "מחר 10:00", context_id="wamid.out.1"),
        sender.list_reply("slot:2", "מחר 11:00", "יום שישי"),
    )
    assert (await rig.post(delivery)).status_code == 200
    rows = rig.rows(rig.world.a, "kind, body, reply_id, handled_as")
    assert sorted(rows) == [
        "button_reply|מחר 10:00|slot:1|turn",
        "list_reply|מחר 11:00|slot:2|turn",
    ]


async def test_the_same_delivery_again_is_a_no_op_also_after_its_turn_and_a_week_later(
    rig: Rig,
) -> None:
    world = rig.world
    sender = rig.sender()
    delivery = sender.deliver(sender.text("א"), sender.text("ב"))
    await rig.post(delivery)
    assert len(rig.jobs()) == 1
    before = rig.everything()

    # The retry, at once.
    assert (await rig.post(sender.duplicate(delivery))).status_code == 200
    # After its turn: a reply was sent for it (its outbound row), and its job ran.
    world.target.sql(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status) select "
        f"'{world.a}', '{world.connection_a}', contact_id, '{world.conv_a}', "
        "'outbound', 'text', 1, 1, 'sent' from public.channel_messages "
        f"where business_id = '{world.a}' limit 1"
    )
    world.target.sql("delete from procrastinate.procrastinate_jobs")
    outbound = rig.count("public.channel_messages")
    assert (await rig.post(sender.duplicate(delivery))).status_code == 200
    # Seven days later: the same bytes again.
    assert (await rig.post(sender.duplicate(delivery))).status_code == 200

    assert rig.everything()[1:3] == before[1:3]  # no new contact or identity
    assert rig.count("public.channel_messages") == outbound  # one row per message
    assert rig.jobs() == []  # and no second turn: the duplicates woke nothing
    assert len(rig.rows(world.a, "id", "direction = 'inbound'")) == 2


async def test_a_burst_in_one_body_is_three_rows_and_one_job_and_one_by_one_three_jobs(
    rig: Rig,
) -> None:
    sender = rig.sender()
    burst = sender.burst(["היי", "רציתי לקבוע", "תספורת מחר"])
    await rig.post(sender.deliver(*burst))
    assert len(rig.rows(rig.world.a, "id")) == 3
    assert len(rig.jobs()) == 1
    # Delivered one by one, each finds the job that is already waiting for this
    # customer and joins it: the one job reads all five when it runs.
    more = sender.burst(["ב", "ג"])
    for update in more:
        await rig.post(sender.deliver(update))
    assert len(rig.rows(rig.world.a, "id")) == 5
    assert len(rig.jobs()) == 1


async def test_a_customer_who_writes_every_two_seconds_has_one_waiting_job_only(
    rig: Rig,
) -> None:
    sender = rig.sender()
    for number in range(30):
        await rig.post(sender.deliver(sender.text(f"הודעה {number}")))
    assert len(rig.rows(rig.world.a, "id")) == 30
    assert len(rig.jobs()) == 1  # one waiting job for the contact, not thirty
    # The job is fetched (running): the next message must wake a NEW one, or the
    # message the running job has already looked past would be lost.
    rig.world.target.sql(
        "update procrastinate.procrastinate_jobs set status = 'doing' "
        "where task_name = 'channels.whatsapp_turn'"
    )
    await rig.post(sender.deliver(sender.text("אחרונה")))
    await rig.post(sender.deliver(sender.text("עוד אחת")))
    assert len(rig.jobs()) == 2


@pytest.mark.parametrize("bad", ["a\u0000b", "a\ud800b", "\u0000", "\ud83d"])
async def test_a_nul_or_a_lone_surrogate_is_dropped_and_never_a_500(
    rig: Rig, bad: str
) -> None:
    """T315 review S2: both are valid JSON; neither can be stored as text. The
    delivery is signed and 200, the clean message beside it is stored."""
    sender = rig.sender(escape=True)
    delivery = sender.deliver(sender.text(bad), sender.text(HEBREW))
    assert b"\\u0000" in delivery.body or b"\\ud8" in delivery.body

    response = await rig.post(delivery)

    assert response.status_code == 200
    bodies = rig.rows(rig.world.a, "coalesce(body, '-')", "handled_as = 'turn'")
    assert HEBREW in bodies and not any("\x00" in b for b in bodies)
    # "a\u0000b" is kept without its NUL; a text that was only the bad character is a
    # message we cannot read (the fixed line), never a crash
    if bad.startswith("a"):
        assert "ab" in bodies
    else:
        assert rig.rows(rig.world.a, "kind", "handled_as = 'fixed_reply'") == [
            "unsupported"
        ]


async def test_two_simultaneous_identical_posts_store_one_row_and_never_a_500(
    rig: Rig,
) -> None:
    """T315 review QA 7: the same delivery twice at the same moment (Meta's retry
    racing the first). One row, one waiting job, both answered 200."""
    sender = rig.sender()
    delivery = sender.deliver(sender.text(HEBREW))

    responses = await asyncio.gather(
        rig.post(delivery), rig.post(sender.duplicate(delivery))
    )

    assert [r.status_code for r in responses] == [200, 200]
    assert len(rig.rows(rig.world.a, "id", "direction = 'inbound'")) == 1
    assert len(rig.jobs()) == 1


async def test_two_customers_have_each_their_own_waiting_job_under_their_business(
    rig: Rig,
) -> None:
    first = rig.sender(customer=Customer("IL.1111", None))
    second = rig.sender(customer=Customer("IL.2222", None), id_prefix="wamid.second")
    await rig.post(first.deliver(first.text("היי")))
    await rig.post(second.deliver(second.text("היי")))
    await rig.post(first.deliver(first.text("עוד")))
    assert len(rig.jobs()) == 2
    locks = rig.world.target.sql(
        "select queueing_lock from procrastinate.procrastinate_jobs "
        "where task_name = 'channels.whatsapp_turn'"
    )
    # The business id is in front of the lock: another business cannot block it.
    assert all(lock.startswith(f"{rig.world.a}:whatsapp_turn:") for lock in locks)


async def test_two_messages_swapped_in_delivery_are_stored_with_their_sent_times(
    rig: Rig,
) -> None:
    sender = rig.sender()
    delivered_first, delivered_second = sender.swapped("ראשון", "שני")
    await rig.post(sender.deliver(delivered_first))
    await rig.post(sender.deliver(delivered_second))
    # `rows` orders by the provider's timestamp: the order they were SENT.
    assert rig.rows(rig.world.a, "body") == ["ראשון", "שני"]


async def test_a_message_older_than_the_window_is_stored_and_woken_for_the_guard(
    rig: Rig,
) -> None:
    sender = rig.sender()
    await rig.post(sender.deliver(sender.late()))
    assert len(rig.rows(rig.world.a, "id")) == 1
    assert len(rig.jobs()) == 1  # the worker's window guard decides, not the webhook


async def test_voice_image_and_unsupported_wake_a_fixed_reply_and_a_reaction_nothing(
    rig: Rig,
) -> None:
    sender = rig.sender()
    await rig.post(
        sender.deliver(sender.audio(), sender.image("caption"), sender.unsupported())
    )
    assert sorted(rig.rows(rig.world.a, "kind, handled_as, body is null")) == [
        "audio|fixed_reply|t",
        "image|fixed_reply|t",
        "unsupported|fixed_reply|t",
    ]
    assert len(rig.jobs()) == 1
    rig.world.target.sql("delete from procrastinate.procrastinate_jobs")
    await rig.post(sender.deliver(sender.reaction("wamid.out.1", None)))
    assert rig.rows(rig.world.a, "kind, handled_as", "kind = 'reaction'") == [
        "reaction|ignored"
    ]
    assert rig.jobs() == []


# --- the contact ---


async def test_one_user_is_one_contact_and_a_phone_learnt_later_stays_on_it(
    rig: Rig,
) -> None:
    world = rig.world
    quiet = Customer("IL.2222", None)
    sender = rig.sender(customer=quiet)
    await rig.post(sender.deliver(sender.text("א")))
    await rig.post(sender.deliver(sender.text("ב")))

    def contacts() -> list[str]:
        return world.target.sql(
            "select i.contact_id, c.phone, c.phone_verified "
            "from public.contact_identities i join public.contacts c "
            "on c.business_id = i.business_id and c.id = i.contact_id "
            f"where i.business_id = '{world.a}' and i.provider_user_id = 'IL.2222'"
        )

    (first,) = contacts()
    assert first.endswith("||f")  # no phone, not verified
    shared = Customer("IL.2222", "972507654321")
    await rig.post(sender.deliver(sender.text("ג", customer=shared)))
    (later,) = contacts()
    assert later.split("|")[0] == first.split("|")[0]  # the same contact
    assert later.endswith("|+972507654321|t")
    await rig.post(sender.deliver(sender.text("ד", customer=quiet)))
    assert contacts() == [later]  # a message without the phone does not erase it
    assert rig.count("public.contact_identities", world.a) == 1


# --- several businesses in one body ---


async def test_a_body_for_two_numbers_writes_each_business_its_own_and_only_its_own(
    rig: Rig,
) -> None:
    world = rig.world
    sender = rig.sender()
    same_user = Customer("IL.3333", "972503333333")
    delivery = sender.deliver(
        sender.text("for a", customer=same_user),
        sender.text("for b", customer=same_user, phone_number_id="acc-b"),
        sender.text("for nobody", phone_number_id="acc-unknown"),
    )
    assert (await rig.post(delivery)).status_code == 200
    assert rig.rows(world.a, "body") == ["for a"]
    assert rig.rows(world.b, "body") == ["for b"]
    assert rig.rows(world.a, "connection_id") == [str(world.connection_a)]
    assert rig.rows(world.b, "connection_id") == [str(world.connection_b)]
    # The same BSUID is a different contact in each business.
    ids = world.target.sql(
        "select business_id, contact_id from public.contact_identities "
        "where provider_user_id = 'IL.3333' order by business_id"
    )
    assert len({line.split("|")[1] for line in ids}) == 2
    assert {job["business_id"] for job in rig.jobs()} == {str(world.a), str(world.b)}
    assert len(rig.jobs()) == 2


async def test_a_message_id_another_business_holds_is_stored_for_this_one_only(
    rig: Rig,
) -> None:
    world = rig.world
    sender_b = rig.sender("acc-b", id_prefix="wamid.shared")
    sender_a = rig.sender("acc-a", id_prefix="wamid.shared")
    await rig.post(sender_b.deliver(sender_b.text("b first")))
    await rig.post(sender_a.deliver(sender_a.text("a second")))  # the same id
    assert rig.rows(world.a, "body") == ["a second"]
    assert rig.rows(world.b, "body") == ["b first"]


# --- unknown numbers and shapes ---


async def test_an_unknown_or_disabled_number_is_200_and_stores_nothing(
    rig: Rig,
) -> None:
    world = rig.world
    world.target.sql(
        "update public.channel_connections set status = 'disabled' "
        f"where id = '{world.connection_b}'"
    )
    before = rig.everything()
    for number in ("acc-unknown", "acc-b", "ACC-A", "acc-a "):
        sender = rig.sender(number)
        response = await rig.post(sender.deliver(sender.text("שלום")))
        assert response.status_code == 200, number
    assert rig.everything() == before
    assert rig.jobs() == []


# --- statuses ---


def outbound(world: World, message_id: str, status: str, business: uuid.UUID) -> None:
    connection = world.connection_a if business == world.a else world.connection_b
    contact = world.contact_a if business == world.a else world.contact_b
    conversation = world.conv_a if business == world.a else world.conv_b
    part = int(
        world.target.sql(
            "select coalesce(max(part), 0) + 1 from public.channel_messages "
            f"where business_id = '{business}' and direction = 'outbound'"
        )[0]
    )
    world.target.sql(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status, "
        f"provider_message_id) values ('{business}', '{connection}', '{contact}', "
        f"'{conversation}', 'outbound', 'text', 1, {part}, '{status}', '{message_id}')"
    )


def status_of(rig: Rig, business: uuid.UUID, message_id: str) -> str:
    return rig.rows(
        business,
        "delivery_status || '/' || coalesce(delivery_error_code, '-')",
        f"provider_message_id = '{message_id}'",
    )[0]


async def test_statuses_only_move_forward_and_a_repeat_changes_nothing(
    rig: Rig,
) -> None:
    world = rig.world
    outbound(world, "wamid.out.1", "sent", world.a)
    sender = rig.sender()

    async def send(state: str, **values: Any) -> None:
        response = await rig.post(
            sender.deliver(sender.status("wamid.out.1", state, **values))
        )
        assert response.status_code == 200

    await send("read")
    assert status_of(rig, world.a, "wamid.out.1") == "read/-"
    stamp = rig.rows(
        world.a, "delivery_status_at", "provider_message_id = 'wamid.out.1'"
    )
    await send("delivered")  # late: `read` stays
    await send("sent")
    await send("read")  # a repeat
    await send("failed", error_code=131047)  # behind `read` too
    assert status_of(rig, world.a, "wamid.out.1") == "read/-"
    assert (
        rig.rows(world.a, "delivery_status_at", "provider_message_id = 'wamid.out.1'")
        == stamp
    )


async def test_a_failed_status_keeps_its_code_and_a_late_sent_does_not_undo_it(
    rig: Rig,
) -> None:
    world = rig.world
    outbound(world, "wamid.out.2", "sent", world.a)
    sender = rig.sender()
    await rig.post(
        sender.deliver(sender.status("wamid.out.2", "failed", error_code=131047))
    )
    await rig.post(sender.deliver(sender.status("wamid.out.2", "sent")))
    assert status_of(rig, world.a, "wamid.out.2") == "failed/131047"


async def test_a_status_for_an_unknown_or_another_businesss_message_is_ignored(
    rig: Rig,
) -> None:
    world = rig.world
    outbound(world, "wamid.out.b", "sent", world.b)
    sender = rig.sender()  # business A's number
    before = rig.everything()
    await rig.post(sender.deliver(sender.status("wamid.out.b", "read")))
    await rig.post(sender.deliver(sender.status("wamid.never", "delivered")))
    assert status_of(rig, world.b, "wamid.out.b") == "sent/-"
    assert rig.everything() == before
    assert rig.jobs() == []


# --- refusals store nothing ---


async def test_a_refused_request_stores_nothing_and_queues_nothing(rig: Rig) -> None:
    sender = rig.sender()
    delivery = sender.deliver(sender.text(HEBREW))
    before = rig.everything()
    refused = [
        await rig.post(delivery.without_signature()),
        await rig.post(delivery.tampered()),
        await rig.client.post(
            PATH,
            content=b"x" * (3 * 1024 * 1024 + 64 * 1024 + 1),
            headers=delivery.headers,
        ),
        await rig.client.get(
            PATH,
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "123",
            },
        ),
    ]
    assert [r.status_code for r in refused] == [403, 403, 413, 403]
    assert rig.everything() == before
    ok = await rig.client.get(
        PATH,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": TOKEN,
            "hub.challenge": "123",
        },
    )
    assert (ok.status_code, ok.text) == (200, "123")


# --- failures are 5xx and leave nothing half done ---


class RefusingQueue:
    """A queue that cannot take the job, as a dropped connection would."""

    async def enqueue[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: uuid.UUID,
        payload: P,
    ) -> JobId:
        raise JobQueueUnavailable("the queue is down")

    async def enqueue_once[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: uuid.UUID,
        payload: P,
        queueing_lock: str,
        delay_seconds: float = 0.0,
    ) -> JobId | None:
        raise JobQueueUnavailable("the queue is down")


async def test_a_queue_that_cannot_take_the_job_is_503_and_the_retry_stores_it_once(
    rig: Rig, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    sender = rig.sender()
    delivery = sender.deliver(sender.text(HEBREW))
    before = rig.everything()
    engine = door_engine(throwaway, built)
    try:
        app = create_app(
            webhook_settings(throwaway.settings),
            jobs=RefusingQueue(),
            webhook_door=DatabaseDoor(engine, job_role=built[1].role),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            down = await client.post(
                PATH, content=delivery.body, headers=delivery.headers
            )
    finally:
        await engine.dispose()
    assert down.status_code == 503
    assert rig.everything() == before  # the message was rolled back with the job
    assert (await rig.post(sender.duplicate(delivery))).status_code == 200
    assert len(rig.rows(rig.world.a, "id")) == 1
    assert len(rig.jobs()) == 1


async def test_an_unreachable_database_is_503_so_meta_retries(
    rig: Rig, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    alive = worker_settings(throwaway.settings, built[0], built[1])
    dead = alive.model_copy(
        update={
            "worker_database_url": SecretStr(
                alive.worker_engine_url.set(port=1).render_as_string(
                    hide_password=False
                )
            )
        }
    )
    engine = create_engine(dead, login="worker")
    try:
        app = create_app(
            webhook_settings(throwaway.settings),
            jobs=rig.queue,
            webhook_door=DatabaseDoor(engine),
        )
        sender = rig.sender()
        delivery = sender.deliver(sender.text(HEBREW))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                PATH, content=delivery.body, headers=delivery.headers
            )
    finally:
        await engine.dispose()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert rig.count("public.channel_messages") == 0


# --- the principal, and what is logged ---


class SpyDoor:
    """The real door, noting who the transaction runs as."""

    def __init__(self, inner: DatabaseDoor) -> None:
        self.inner = inner
        self.roles: list[tuple[str, str]] = []

    async def connection_for(
        self, provider: str, account_id: str
    ) -> ConnectionRef | None:
        return await self.inner.connection_for(provider, account_id)

    def business_session(
        self, business_id: uuid.UUID
    ) -> AbstractAsyncContextManager[AsyncSession]:
        @asynccontextmanager
        async def spy() -> AsyncIterator[AsyncSession]:
            async with self.inner.business_session(business_id) as session:
                row = (
                    await session.execute(
                        text(
                            "select current_user, session_user, "
                            "current_setting('aibos.job_business_id')"
                        )
                    )
                ).one()
                self.roles.append((row[0], row[1]))
                assert row[2] == str(business_id)
                yield session

        return spy()


async def test_the_transaction_runs_as_the_job_principal_never_a_service_or_a_user_role(
    rig: Rig, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    spy = SpyDoor(DatabaseDoor(door_engine(throwaway, built), job_role=built[1].role))
    app = create_app(
        webhook_settings(throwaway.settings), jobs=rig.queue, webhook_door=spy
    )
    sender = rig.sender()
    delivery = sender.deliver(sender.text(HEBREW))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            PATH, content=delivery.body, headers=delivery.headers
        )
    assert response.status_code == 200
    assert spy.roles == [(built[1].role, built[1].login)]
    assert "service_role" not in {r for pair in spy.roles for r in pair}


async def test_no_text_user_id_or_phone_reaches_the_logs_or_the_audit(
    rig: Rig, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    sender = rig.sender(customer=Customer("IL.7777000088889999", "972501112233"))
    delivery = sender.deliver(sender.text(HEBREW), sender.audio())
    caplog.set_level(logging.DEBUG)
    before = rig.count("public.audit_events")
    assert (await rig.post(delivery)).status_code == 200
    written = caplog.text + capsys.readouterr().out
    for secret in (HEBREW, "7777000088889999", "972501112233", delivery.message_ids[0]):
        assert secret not in written
    assert "whatsapp webhook" in written  # it did log, as counts
    assert rig.count("public.audit_events") == before
