# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""The routes of "שיחות" (T309 step 3, ADR-042) over HTTP, on a throwaway database: the
list of customers, the detail of a chat, the owner's reply, resume and take-over. The
real app, the real job queue (a reply queues the contact's turn job) and the real turn.

THROWAWAY ONLY (`t315_*`; the migration is not on the shared database). Time is the
database's clock: a window "closes" by ageing the rows a test wrote.

What is pinned (the brief's criteria): 7 the route parts (one row, one audit event,
a job
queued, the same client key the same reply), 8 the refusals (409 `not_paused`,
409 `window_closed`, 422, 403, 404), 10 resume (one row and one event, again no change,
409, 403, 404, a customer message after it starts a new chat), 11 take-over (a handoff
with its reason and audit, the next batch silent), 12 the list (one row per customer,
paused first, counts and cost for a seeded mix, filters, cursor pages), 13 the detail,
14 simulated and playground rows change nothing, 17 no text, phone or id of the customer
in a log or an audit payload. The worker's delivery of a reply is
`test_whatsapp_staff_delivery.py`."""

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Self

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.channels import CHANNEL_JOBS
from aibos_api.modules.channels.chat_state import read_chat_state
from aibos_api.modules.channels.turn import _pause_state, chat_reusable
from aibos_api.modules.receptionist import latest_contact_chat
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_tables import make_snapshot
from tests.integration.test_whatsapp_pause import (
    WANT_A_PERSON,
    handed_off,
    paused_turns,
    spent_rows,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    Chat,
    api_engine,
    chat,
    engine,
    said,
)

pytestmark = pytest.mark.anyio

OWNER_TEXT = "שלום דנה, אשמח לעזור, תשובה פרטית מהבעלים 7788"
CUSTOMER_TEXT = WANT_A_PERSON
PHONE = "+972501234567"
Json = dict[str, Any]


class Api:
    """The app on the throwaway database with its real job queue, the chat's owner as
    user A and another business as user B."""

    def __init__(
        self,
        world: Chat,
        engine: AsyncEngine,
        users: AuthUsers,
        target: Target,
        **settings: Any,
    ) -> None:
        self.world, self.target = world, target
        self.a, self.b = users
        (self.other,) = seed(target, Seed(self.b.id, "B"))
        self.queue = ProcrastinateJobQueue(target.settings, CHANNEL_JOBS)
        self.app = create_app(
            target.settings.model_copy(update=settings), jobs=self.queue
        )
        self.app.state.session_factory = create_session_factory(engine)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
            base_url="http://t",
        )
        world.now = datetime.now(UTC)  # the routes read the database's clock

    @property
    def business(self) -> uuid.UUID:
        return self.world.business

    def role(self, role: str) -> None:
        self.target.sql(
            f"update public.business_members set role = '{role}' where "
            f"business_id = '{self.business}' and user_id = '{self.a.id}'"
        )

    async def call(
        self,
        method: str,
        path: str,
        body: Json | None = None,
        *,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
    ) -> httpx.Response:
        return await self.client.request(
            method,
            f"/v1/businesses/{business or self.business}{path}",
            json=body,
            headers=bearer(user or self.a),
        )

    async def reply(
        self, chat_id: str, text: str = OWNER_TEXT, key: str = "k1", **kw: Any
    ) -> httpx.Response:
        return await self.call(
            "POST",
            f"/conversations/{chat_id}/replies",
            {"text": text, "client_key": key},
            **kw,
        )

    def rows(self, sql: str) -> list[str]:
        return self.world.table(sql)

    def count(self, table: str, where: str = "true") -> int:
        return self.world.number(
            f"select count(*) from public.{table} where business_id = "
            f"'{self.business}' and {where}"
        )

    def jobs(self) -> int:
        return self.world.number(
            "select count(*) from procrastinate.procrastinate_jobs "
            "where task_name = 'channels.whatsapp_turn'"
        )

    def audits(self, action: str) -> list[str]:
        return self.rows(
            "select target_type || ' ' || payload::text from public.audit_events "
            f"where business_id = '{self.business}' and action = '{action}' "
            "order by created_at"
        )


@pytest.fixture
def api(
    chat: Chat, api_engine: AsyncEngine, auth_users: AuthUsers, throwaway: Target
) -> Api:
    chat.table("delete from procrastinate.procrastinate_jobs")
    return Api(chat, api_engine, auth_users, throwaway)


async def paused_chat(api: Api) -> str:
    """The customer asks for a person and the model hands off: her chat is paused."""
    await handed_off(api.world)
    (conversation,) = api.world.chats()
    return conversation


def close_window(api: Api) -> None:
    api.world.table(
        "update public.channel_messages set provider_timestamp = provider_timestamp "
        f"- interval '25 hours' where business_id = '{api.business}'"
    )


# --- criterion 7 and 8: the owner's reply -------------------------------------


async def test_a_reply_is_stored_once_audited_by_id_and_wakes_the_contacts_job(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    api.world.table("delete from procrastinate.procrastinate_jobs")

    made = await api.reply(chat_id)

    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["text"], body["delivery_status"]) == (OWNER_TEXT, "queued")
    assert body["conversation_id"] == chat_id
    assert api.count("staff_replies") == 1
    assert api.audits("staff_reply.created") == [
        f'staff_reply {{"conversation_id": "{chat_id}"}}'
    ]
    (job,) = api.rows(
        "select args::text from procrastinate.procrastinate_jobs "
        "where task_name = 'channels.whatsapp_turn'"
    )
    assert json.loads(job)["payload"] == {
        "contact_id": str(api.world.contact),
        "connection_id": str(api.world.connection),
    }
    # The route sends nothing: the worker does (`test_whatsapp_staff_delivery.py`).
    assert len(api.world.port.sent) == 1  # her one handoff reply, as before
    assert api.world.outbound() == ["1.1:sent:wamid.fake.1"]

    # The same client key again: the same reply, nothing stored, audited or queued.
    again = await api.reply(chat_id, text="טקסט אחר לגמרי")
    assert again.status_code == 200
    assert again.json()["id"] == body["id"] and again.json()["text"] == OWNER_TEXT
    assert (api.count("staff_replies"), api.jobs()) == (1, 1)
    assert len(api.audits("staff_reply.created")) == 1

    # Another key is another reply, kept in the order it was written.
    second = await api.reply(chat_id, text="עוד משהו", key="k2")
    assert second.status_code == 201
    assert api.rows(
        "select body from public.staff_replies order by created_at, id"
    ) == [OWNER_TEXT, "עוד משהו"]


async def test_the_same_key_after_the_chat_was_resumed_is_still_that_reply(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    first = await api.reply(chat_id)
    assert (
        await api.call("POST", f"/conversations/{chat_id}/resume")
    ).status_code == 200
    again = await api.reply(chat_id)  # a retry that arrives late
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert api.count("staff_replies") == 1


async def test_a_reply_is_refused_when_the_chat_is_not_paused(api: Api) -> None:
    world = api.world
    world.inbound("מה השעות שלכם בבוקר")
    world.model.queue.append(said("אנחנו פתוחים", outcome="answered"))
    await world.run()
    (chat_id,) = world.chats()  # answered, never handed off

    refused = await api.reply(chat_id)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "not_paused"
    assert (api.count("staff_replies"), api.jobs()) == (0, 0)
    assert api.audits("staff_reply.created") == []


async def test_a_reply_after_a_resume_is_refused(api: Api) -> None:
    chat_id = await paused_chat(api)
    await api.call("POST", f"/conversations/{chat_id}/resume")
    refused = await api.reply(chat_id, key="late")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "not_paused")


async def test_a_reply_is_refused_when_the_customers_message_is_over_a_day_old(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    close_window(api)
    refused = await api.reply(chat_id)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "window_closed"
    assert api.count("staff_replies") == 0
    # The chat's own detail says so, for the screen's notice in place of the box.
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert (seen["paused"], seen["window_open"]) == (True, False)


@pytest.mark.parametrize(
    "text",
    ["", "   \n ", "x" * 4097, "a\tb", "a\rb", "a\x00b", "a\x1bb"],
    ids=["empty", "blank", "too_long", "tab", "cr", "nul", "esc"],
)
async def test_a_reply_that_is_empty_too_long_or_has_a_control_character_is_422(
    api: Api, text: str
) -> None:
    chat_id = await paused_chat(api)
    refused = await api.reply(chat_id, text=text)
    assert refused.status_code == 422
    assert text not in refused.text if text.strip() else True
    assert api.count("staff_replies") == 0


async def test_a_lone_surrogate_in_a_reply_is_422_and_stores_nothing(api: Api) -> None:
    chat_id = await paused_chat(api)
    # Written as JSON's own escape: a client library cannot encode it as UTF-8.
    refused = await api.client.post(
        f"/v1/businesses/{api.business}/conversations/{chat_id}/replies",
        content=b'{"text": "a\\ud800b", "client_key": "k"}',
        headers={**bearer(api.a), "content-type": "application/json"},
    )
    assert refused.status_code == 422, refused.text
    assert api.count("staff_replies") == 0


async def test_a_windows_line_break_is_folded_and_the_limit_is_4096(api: Api) -> None:
    chat_id = await paused_chat(api)
    made = await api.reply(chat_id, text="שורה אחת\r\nשורה שתיים")
    assert made.status_code == 201 and made.json()["text"] == "שורה אחת\nשורה שתיים"
    full = await api.reply(chat_id, text="ש" * 4096, key="long")
    assert full.status_code == 201


async def test_a_bad_client_key_is_422(api: Api) -> None:
    chat_id = await paused_chat(api)
    assert (await api.reply(chat_id, key="a b")).status_code == 422
    assert (await api.reply(chat_id, key="")).status_code == 422
    assert (await api.reply(chat_id, key="x" * 65)).status_code == 422


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_an_operator_and_a_viewer_may_not_write_to_a_customer(
    api: Api, role: str
) -> None:
    chat_id = await paused_chat(api)
    api.role(role)
    assert (await api.reply(chat_id)).status_code == 403
    assert (
        await api.call("POST", f"/conversations/{chat_id}/resume")
    ).status_code == 403
    assert (
        await api.call("POST", f"/conversations/{chat_id}/take-over")
    ).status_code == 403
    assert api.count("staff_replies") == api.count("conversation_resumes") == 0
    # They read, as every member does.
    assert (await api.call("GET", f"/conversations/{chat_id}/inbox")).status_code == 200
    assert (await api.call("GET", "/conversations")).status_code == 200


async def test_an_administrator_may(api: Api) -> None:
    chat_id = await paused_chat(api)
    api.role("administrator")
    assert (await api.reply(chat_id)).status_code == 201
    assert (
        await api.call("POST", f"/conversations/{chat_id}/resume")
    ).status_code == 200


async def test_another_business_a_stranger_and_a_chat_that_is_not_whatsapp_are_404(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    world, target = api.world, api.target
    # A WhatsApp chat of business B, a playground chat and a simulation chat of A.
    snap_b = make_snapshot(target, api.other, api.b.id)
    (contact_b,) = target.sql(
        f"insert into public.contacts (business_id) values ('{api.other}') returning id"
    )
    (chat_b,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{api.other}', '{snap_b}', 'whatsapp', '{contact_b}') "
        "returning id"
    )
    (live,) = target.sql(
        f"select snapshot_id from public.active_snapshots where business_id = "
        f"'{world.business}'"
    )
    (playground,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{world.business}', '{live}', 'playground') returning id"
    )
    (simulation,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{world.business}', '{live}', 'simulation') returning id"
    )
    nowhere = uuid.uuid4()

    async def all_404(user: AuthUser, business: uuid.UUID, chat_id: Any) -> None:
        for method, path, body in (
            ("GET", f"/conversations/{chat_id}/inbox", None),
            (
                "POST",
                f"/conversations/{chat_id}/replies",
                {"text": "x", "client_key": "k"},
            ),
            ("POST", f"/conversations/{chat_id}/resume", None),
            ("POST", f"/conversations/{chat_id}/take-over", None),
        ):
            answer = await api.call(method, path, body, user=user, business=business)
            assert answer.status_code == 404, (method, path, answer.text)
            assert answer.json()["error"]["code"] == "not_found"

    await all_404(api.b, api.business, chat_id)  # B is not a member of A
    await all_404(api.a, api.other, chat_id)  # A is not a member of B
    await all_404(api.a, api.business, chat_b)  # B's chat under A's path
    await all_404(api.b, api.other, chat_id)  # A's chat under B's path
    for other in (playground, simulation, nowhere):
        await all_404(api.a, api.business, other)
    assert (await api.call("GET", "/conversations", user=api.b)).status_code == 404
    assert api.count("staff_replies") == 0
    assert api.rows(
        f"select count(*) from public.staff_replies where business_id = '{api.other}'"
    ) == ["0"]


async def test_a_reply_with_no_job_queue_is_503_and_stores_nothing(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    api.app.state.job_queue = None
    refused = await api.reply(chat_id)
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "unavailable"
    assert api.count("staff_replies") == 0 and api.audits("staff_reply.created") == []


# --- criterion 10: resume -----------------------------------------------------


async def test_a_resume_writes_one_row_and_one_event_and_again_changes_nothing(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)

    first = await api.call("POST", f"/conversations/{chat_id}/resume")
    again = await api.call("POST", f"/conversations/{chat_id}/resume")

    assert (first.status_code, first.json()["repeat"]) == (200, False)
    assert (again.status_code, again.json()["repeat"]) == (200, True)
    assert api.count("conversation_resumes") == 1
    assert api.audits("conversation.resumed") == [
        f'conversation {{"conversation_id": "{chat_id}"}}'
    ]
    assert api.rows("select resumed_by from public.conversation_resumes") == [
        str(api.a.id)
    ]


async def test_a_resume_of_a_chat_that_is_not_paused_is_409(api: Api) -> None:
    world = api.world
    world.inbound("שלום")
    world.model.queue.append(said("היי", outcome="answered"))
    await world.run()
    (chat_id,) = world.chats()
    refused = await api.call("POST", f"/conversations/{chat_id}/resume")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "not_paused")
    assert api.count("conversation_resumes") == 0


async def test_after_a_resume_her_next_message_starts_a_new_chat_and_is_answered(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    await api.call("POST", f"/conversations/{chat_id}/resume")
    world = api.world
    world.inbound("תודה, יש לי עוד שאלה")
    world.model.queue.append(said("בשמחה", outcome="answered"))

    await world.run(quiet_gap_seconds=0.0)

    assert len(world.chats()) == 2 and world.bodies()[-1] == "בשמחה"
    # The list says so: her outcome is the new chat's, the handoff stays counted.
    (row,) = (await api.call("GET", "/conversations")).json()["rows"]
    assert (row["outcome"], row["paused"]) == ("answered", False)
    assert row["counts"]["handoffs"] == 1 and row["counts"]["chats"] == 2
    assert row["conversation_id"] != chat_id


# --- criterion 10, I-part: a message racing a resume; two replies with one key ---


class ContactLock:
    """Holds the contact's advisory lock in a transaction of its own, so a test starts
    two writers that must queue for it and sets them going in the order it chooses."""

    def __init__(self, engine: AsyncEngine, contact: uuid.UUID) -> None:
        self.engine, self.contact = engine, contact

    async def __aenter__(self) -> Self:
        self.conn = await self.engine.connect()
        await self.conn.execute(
            text(
                "select pg_advisory_xact_lock(hashtext('channels.contact'), "
                "hashtext(:c))"
            ),
            {"c": str(self.contact)},
        )
        return self

    async def release(self) -> None:
        await self.conn.rollback()
        await self.conn.close()

    async def __aexit__(self, *_: object) -> None:
        if not self.conn.closed:
            await self.release()


async def settle() -> None:
    await asyncio.sleep(0.4)  # the writers have reached the lock and are waiting


@pytest.mark.parametrize("first", ["job", "resume"])
async def test_a_message_racing_a_resume_is_in_exactly_one_turn(
    api: Api, engine: AsyncEngine, first: str
) -> None:
    """Both writers wait for the contact's lock (a writer that ignored it would finish
    while it is held); whichever goes first, the customer's message is taken ONCE:
    silently before the resume, or answered in the new chat after it, never both and
    never neither."""
    world = api.world
    chat_id = await paused_chat(api)
    mine = world.inbound("עוד שאלה אחת")
    world.model.queue.append(said("בשמחה", outcome="answered"))
    asked = world.asked()

    async def the_job() -> Any:
        return await world.run(quiet_gap_seconds=0.0)

    async def the_resume() -> httpx.Response:
        return await api.call("POST", f"/conversations/{chat_id}/resume")

    async with ContactLock(engine, world.contact) as held:
        order = [the_job, the_resume] if first == "job" else [the_resume, the_job]
        tasks = []
        for step in order:
            tasks.append(asyncio.create_task(step()))
            await settle()
        assert not any(t.done() for t in tasks), "a writer ignored the contact's lock"
        await held.release()
    await asyncio.wait_for(asyncio.gather(*tasks), 30)

    homes = world.table(
        "select e.conversation_id || ':' || coalesce(f.payload ->> 'code', 'answered') "
        "from public.conversation_events e left join public.conversation_events f "
        "on f.business_id = e.business_id and f.conversation_id = e.conversation_id "
        "and f.turn = e.turn and f.kind in ('turn_failed', 'reply') "
        "where e.kind = 'customer_message' and e.payload -> 'sources' ? "
        f"'{mine}'"
    )
    assert len(homes) == 1  # taken once, in one turn
    # Which comes first is the database's to say (the job takes the lock twice: its
    # staff round, then its claim); either way the message has ONE home.
    if homes[0].endswith(":paused"):  # before the resume: silent, in the paused chat
        assert homes == [f"{chat_id}:paused"] and world.asked() == asked
        assert len(world.chats()) == 1
    else:  # after it: a new chat, answered by her
        assert homes[0].endswith(":answered") and not homes[0].startswith(chat_id)
        assert world.asked() == asked + 1 and world.bodies()[-1] == "בשמחה"
        assert len(world.chats()) == 2
    assert api.count("conversation_resumes") == 1


async def test_two_replies_with_one_client_key_at_once_are_one_row_and_no_error(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)

    first, second = await asyncio.gather(
        api.reply(chat_id, key="same"), api.reply(chat_id, key="same")
    )

    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert first.json()["id"] == second.json()["id"]
    assert (
        api.count("staff_replies") == 1 and len(api.audits("staff_reply.created")) == 1
    )
    assert api.jobs() >= 1


# --- criterion 11: take-over --------------------------------------------------


async def test_a_take_over_writes_a_handoff_and_the_next_batch_is_silent(
    api: Api,
) -> None:
    world = api.world
    world.inbound("מה המחיר של תספורת")
    world.model.queue.append(said("120 שקלים", outcome="answered"))
    await world.run()
    (chat_id,) = world.chats()
    asked = world.asked()

    made = await api.call("POST", f"/conversations/{chat_id}/take-over")

    assert made.status_code == 201, made.text
    assert api.rows("select reason || '|' || (summary <> '') from public.handoffs") == [
        "owner_took_over|true"
    ]
    assert api.audits("handoff.requested") == [
        'handoff {"reason": "owner_took_over", "source": "code"}'
    ]
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert (seen["paused"], seen["outcome"]) == (True, "paused")

    world.inbound("אפשר להקדים את התור?")
    await world.run(quiet_gap_seconds=0.0)
    assert world.asked() == asked and len(world.port.sent) == 1
    assert paused_turns(world) == ["2"]
    # The owner may now write.
    assert (await api.reply(chat_id)).status_code == 201


async def test_a_turn_already_running_when_the_owner_takes_over_finishes_and_is_sent(
    api: Api,
) -> None:
    """Criterion 11, second half: the turn the job has claimed is not cut off by the
    take-over. Her answer goes out once; only the NEXT batch is silent."""
    world = api.world
    world.inbound("מה המחיר של תספורת")
    world.model.hold = True
    world.model.queue.append(said("120 שקלים", outcome="answered"))
    running = asyncio.create_task(world.run())
    await asyncio.wait_for(world.model.entered.wait(), 10)
    (chat_id,) = world.chats()
    assert world.table(  # claimed, not ended: turn 1 has no ending yet
        "select kind from public.conversation_events order by seq"
    ) == ["customer_message"]

    made = await api.call("POST", f"/conversations/{chat_id}/take-over")
    assert made.status_code == 201, made.text
    world.model.hold = False
    world.model.release.set()
    report = await asyncio.wait_for(running, 30)

    assert report.sent.sent == 1 and world.bodies() == ["120 שקלים"]
    asked = world.asked()
    world.inbound("אפשר להקדים את התור?")
    await world.run(quiet_gap_seconds=0.0)
    assert world.asked() == asked and world.bodies() == ["120 שקלים"]
    assert paused_turns(world) == ["2"]


async def test_a_take_over_is_refused_when_paused_over_or_the_window_is_closed(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    paused = await api.call("POST", f"/conversations/{chat_id}/take-over")
    assert (paused.status_code, paused.json()["error"]["code"]) == (
        409,
        "already_paused",
    )

    await api.call("POST", f"/conversations/{chat_id}/resume")
    over = await api.call("POST", f"/conversations/{chat_id}/take-over")
    assert (over.status_code, over.json()["error"]["code"]) == (409, "chat_over")
    assert api.count("handoffs") == 1  # the model's, and no other


async def test_a_take_over_on_a_closed_window_is_409(api: Api) -> None:
    world = api.world
    world.inbound("שלום")
    world.model.queue.append(said("היי", outcome="answered"))
    await world.run()
    (chat_id,) = world.chats()
    close_window(api)
    refused = await api.call("POST", f"/conversations/{chat_id}/take-over")
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "window_closed",
    )
    assert api.count("handoffs") == 0


# --- criterion 12, 13, 14: the reads ------------------------------------------


class Seeder:
    """Rows as `postgres`: contacts, chats and what happened in them, with no model."""

    def __init__(self, api: Api) -> None:
        self.api, self.world = api, api.world
        (self.snapshot,) = api.world.table(
            "select snapshot_id from public.active_snapshots where business_id = "
            f"'{api.business}'"
        )
        self.seq: dict[str, int] = {}
        self.n = 0

    def sql(self, sql: str) -> list[str]:
        return self.world.table(sql)

    def contact(self, phone: str | None = None) -> uuid.UUID:
        given = "null" if phone is None else f"'{phone}'"
        (made,) = self.sql(
            "insert into public.contacts (business_id, phone, phone_verified) values "
            f"('{self.api.business}', {given}, {'true' if phone else 'false'}) "
            "returning id"
        )
        return uuid.UUID(made)

    def chat(
        self,
        contact: uuid.UUID | None,
        *,
        channel: str = "whatsapp",
        hours_ago: float = 0.0,
    ) -> str:
        who = "null" if contact is None else f"'{contact}'"
        (made,) = self.sql(
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id, created_at) values ('{self.api.business}', "
            f"'{self.snapshot}', "
            f"'{channel}', {who}, now() - interval '{hours_ago} hours') returning id"
        )
        return made

    def event(self, chat: str, turn: int, kind: str, payload: Json) -> None:
        self.seq[chat] = self.seq.get(chat, 0) + 1
        key = f"'{uuid.uuid4()}'" if kind == "customer_message" else "null"
        self.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) values "
            f"('{self.api.business}', '{chat}', {self.seq[chat]}, {turn}, '{kind}', "
            f"$j${json.dumps(payload)}$j$::jsonb, {key})"
        )

    def turn(self, chat: str, turn: int, ending: str, said: str = "שאלה") -> None:
        """One turn: what she wrote and how it ended: an outcome of a reply, or a
        failure code written `code:<code>`."""
        self.event(chat, turn, "customer_message", {"text": said, "sources": []})
        if ending.startswith("code:"):
            self.event(chat, turn, "turn_failed", {"code": ending[5:]})
        else:
            self.event(
                chat,
                turn,
                "reply",
                {
                    "outcome": ending,
                    "parts": [{"type": "text", "text": "תשובה"}],
                    "facts": [],
                },
            )

    def cost(self, chat: str, usd: str) -> None:
        self.sql(
            "insert into public.llm_calls (business_id, conversation_id, provider, "
            "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome) "
            f"values ('{self.api.business}', '{chat}', 'fake', 'm', 'v', "
            "'receptionist',"
            f" 1, 1, 0, 0, {usd}, 1, 'ok')"
        )

    def booking(self, chat: str, *, simulated: bool = False) -> None:
        self.n += 1
        contact = (
            "null"
            if simulated
            else f"(select contact_id from public.conversations where id = '{chat}')"
        )
        self.sql(
            "insert into public.bookings (business_id, conversation_id, booking_key, "
            "event_id, calendar_provider, service_id, service_name, starts_at, "
            "ends_at, "
            "customer_name, phone, simulated, contact_id) values "
            f"('{self.api.business}', '{chat}', 'bk{self.n}', 'evt{self.n}abc', "
            "'demo', "
            f"'{uuid.uuid4()}', 'תספורת', now() + interval '2 days', "
            f"now() + interval '2 days 1 hour', 'דנה', '{PHONE}', {simulated}, "
            f"{contact})"
        )

    def message(self, chat: str) -> None:
        self.sql(
            "insert into public.messages_taken (business_id, conversation_id, "
            "customer_name, phone, message) values "
            f"('{self.api.business}', '{chat}', 'רוני', '{PHONE}', 'תחזרו אליי')"
        )

    def lead(self, chat: str) -> None:
        self.sql(
            "insert into public.leads (business_id, conversation_id, customer_name, "
            f"phone, note) values ('{self.api.business}', '{chat}', 'רוני', '{PHONE}', "
            "'רוצה צבע')"
        )

    def refused_tool(self, chat: str) -> None:
        self.sql(
            "insert into public.tool_invocations (business_id, conversation_id, turn, "
            "status, error_code) values "
            f"('{self.api.business}', '{chat}', 1, 'refused', 'slot_taken')"
        )

    def handoff(self, chat: str) -> None:
        self.sql(
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary) values ('{self.api.business}', '{chat}', 'customer_requested', "
            "'רוצה אדם')"
        )

    def resume(self, chat: str) -> None:
        self.sql(
            "insert into public.conversation_resumes (business_id, conversation_id, "
            f"resumed_by) values ('{self.api.business}', '{chat}', '{self.api.a.id}')"
        )

    def message_in(
        self, contact: uuid.UUID, body: str | None, minutes: float = 0
    ) -> None:
        self.world.inbound(
            body, contact=contact, age=minutes * 60 + 5, sent_ago=minutes * 60 + 5
        )


async def rows_of(api: Api, query: str = "") -> Json:
    answer = await api.call("GET", f"/conversations{query}")
    assert answer.status_code == 200, answer.text
    page: Json = answer.json()
    return page


def by_phone(page: Json) -> dict[str, Json]:
    return {r["phone_last4"] or "none": r for r in page["rows"]}


async def seeded_mix(api: Api) -> Seeder:
    """One customer per outcome, the last four digits of each phone tell them apart."""
    s = Seeder(api)
    spec = {
        "1001": "booked",
        "1002": "message",
        "1003": "lead",
        "1004": "unknown",
        "1005": "tool",
        "1006": "failed",
        "1007": "paused",
        "1008": "answered",
    }
    for last4, kind in spec.items():
        contact = s.contact(f"+97250123{last4}")
        chat = s.chat(contact)
        s.message_in(contact, f"שאלה של {last4}")
        if kind == "booked":
            s.turn(chat, 1, "booked")
            s.booking(chat)
            s.cost(chat, "0.010000")
            s.cost(chat, "0.020000")
        elif kind == "message":
            s.turn(chat, 1, "message_taken")
            s.message(chat)
        elif kind == "lead":
            s.turn(chat, 1, "lead_captured")
            s.lead(chat)
        elif kind == "unknown":
            s.turn(chat, 1, "unknown")
            s.turn(chat, 2, "unknown")
        elif kind == "tool":
            s.turn(chat, 1, "answered")
            s.refused_tool(chat)
        elif kind == "failed":
            s.turn(chat, 1, "code:model_timeout")
            # Silent records are no failure.
            s.turn(chat, 2, "code:paused")
            s.turn(chat, 3, "code:duplicate")
        elif kind == "paused":
            s.turn(chat, 1, "handed_off")
            s.handoff(chat)
        else:
            s.turn(chat, 1, "answered")
            # A turn handed back to the next one is a record, not a failure.
            s.turn(chat, 2, "code:interrupted")
    return s


async def test_the_list_is_one_row_per_customer_with_the_right_counts_and_cost(
    api: Api,
) -> None:
    await seeded_mix(api)

    page = await rows_of(api)
    rows = by_phone(page)

    assert len(page["rows"]) == 8 and page["next_cursor"] is None
    assert {k: r["outcome"] for k, r in rows.items()} == {
        "1001": "booked",
        "1002": "message_taken",
        "1003": "lead",
        "1004": "unanswered",
        "1005": "failed",
        "1006": "failed",
        "1007": "paused",
        "1008": "answered",
    }
    counts = {k: r["counts"] for k, r in rows.items()}
    assert counts["1001"]["bookings"] == 1 and rows["1001"][
        "cost_usd"
    ] == pytest.approx(0.03)
    assert counts["1002"]["messages_taken"] == 1
    assert counts["1003"]["leads"] == 1
    assert counts["1004"]["unanswered"] == 2
    assert (counts["1005"]["refused_tools"], counts["1005"]["failed_turns"]) == (1, 0)
    assert (counts["1006"]["failed_turns"], counts["1006"]["refused_tools"]) == (1, 0)
    assert counts["1007"]["handoffs"] == 1 and rows["1007"]["paused"] is True
    assert counts["1008"]["failed_turns"] == 0  # `interrupted` is no failure
    assert sum(r["cost_usd"] for r in rows.values()) == pytest.approx(0.03)
    # The paused one is first, the rest by their newest message, newest first.
    assert page["rows"][0]["phone_last4"] == "1007"
    assert page["totals"] == {
        "contacts": 8,
        "waiting": 1,
        "unanswered": 1,
        "blocked": 0,
    }
    # A preview of what she wrote last, a phone never whole.
    assert rows["1008"]["last_message_preview"] == "שאלה של 1008"
    assert PHONE not in json.dumps(page) and "+97250123" not in json.dumps(page)


async def test_a_customer_with_no_number_has_no_digits_and_a_voice_note_no_preview(
    api: Api,
) -> None:
    s = Seeder(api)
    contact = s.contact(None)
    chat = s.chat(contact)
    s.turn(chat, 1, "answered")
    s.world.inbound(None, kind="audio", handled="fixed_reply", contact=contact)
    (row,) = (await rows_of(api))["rows"]
    assert row["phone_last4"] is None
    assert (row["last_message_kind"], row["last_message_preview"]) == ("audio", None)


async def test_a_customers_row_is_her_newest_chat_with_every_chat_counted(
    api: Api,
) -> None:
    s = Seeder(api)
    contact = s.contact(PHONE)
    old = s.chat(contact, hours_ago=72)
    s.turn(old, 1, "handed_off")
    s.handoff(old)
    s.booking(old)
    s.cost(old, "0.5")
    new = s.chat(contact)
    s.turn(new, 1, "unknown")
    s.cost(new, "0.25")
    s.message_in(contact, "שוב אני")

    (row,) = (await rows_of(api))["rows"]

    assert row["conversation_id"] == new and row["outcome"] == "unanswered"
    assert row["paused"] is False  # the old handoff is over: a newer chat exists
    assert (row["counts"]["chats"], row["counts"]["handoffs"]) == (2, 1)
    assert (row["counts"]["bookings"], row["counts"]["unanswered"]) == (1, 1)
    assert row["cost_usd"] == pytest.approx(0.75)
    detail = (await api.call("GET", f"/conversations/{new}/inbox")).json()
    assert [
        (c["conversation_id"], c["outcome"], c["current"])
        for c in detail["other_chats"]
    ] == [
        (new, "unanswered", True),
        (old, "handed_off", False),
    ]
    # The old chat is read as itself, not paused, with the contact's booking.
    older = (await api.call("GET", f"/conversations/{old}/inbox")).json()
    assert (older["paused"], older["live"], older["outcome"]) == (
        False,
        False,
        "handed_off",
    )
    assert (
        len(older["bookings"]) == 1 and older["bookings"][0]["service_name"] == "תספורת"
    )


async def test_a_paused_chat_gone_quiet_for_a_day_is_handed_off_not_paused(
    api: Api,
) -> None:
    s = Seeder(api)
    contact = s.contact(PHONE)
    chat = s.chat(contact, hours_ago=30)
    s.turn(chat, 1, "handed_off")
    s.handoff(chat)
    s.sql(
        "update public.conversation_events set created_at = created_at - "
        "interval '30 hours'"
    )
    (row,) = (await rows_of(api))["rows"]
    assert (row["outcome"], row["paused"]) == ("handed_off", False)
    assert (await rows_of(api, "?filter=paused"))["rows"] == []


async def test_the_filters_and_the_cursor_pages(api: Api) -> None:
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"inbox_page_size": 10}
    )
    s = Seeder(api)
    made: list[uuid.UUID] = []
    for i in range(23):
        contact = s.contact(f"+9725000{i:04d}")
        made.append(contact)
        chat = s.chat(contact)
        s.turn(chat, 1, "unknown" if i % 5 == 0 else "answered")
        if i in (3, 11):
            s.handoff(chat)  # two are paused
        s.message_in(contact, f"הודעה {i}", minutes=i)  # newer for a smaller i

    first = await rows_of(api)
    assert len(first["rows"]) == 10 and first["next_cursor"]
    second = await rows_of(api, f"?cursor={first['next_cursor']}")
    third = await rows_of(api, f"?cursor={second['next_cursor']}")
    assert (len(second["rows"]), len(third["rows"]), third["next_cursor"]) == (
        10,
        3,
        None,
    )
    ids = [r["contact_id"] for p in (first, second, third) for r in p["rows"]]
    assert len(ids) == len(set(ids)) == 23  # each once
    # Paused first (3 is newer than 11), then the newest message first.
    last4 = [r["phone_last4"] for p in (first, second, third) for r in p["rows"]]
    assert last4[:2] == ["0003", "0011"]
    rest = [int(x) for x in last4[2:]]
    assert rest == sorted(rest)
    assert first["totals"] == {
        "contacts": 23,
        "waiting": 2,
        "unanswered": 5,
        "blocked": 0,
    }

    waiting = await rows_of(api, "?filter=paused")
    assert [r["phone_last4"] for r in waiting["rows"]] == ["0003", "0011"]
    assert waiting["totals"]["contacts"] == 23  # the totals are of the whole list
    open_questions = await rows_of(api, "?filter=unanswered")
    assert sorted(r["phone_last4"] for r in open_questions["rows"]) == [
        "0000",
        "0005",
        "0010",
        "0015",
        "0020",
    ]

    for bad in ("?cursor=nonsense", "?filter=zzz"):
        assert (await api.call("GET", f"/conversations{bad}")).status_code == 422


async def test_the_job_the_routes_and_the_list_agree_on_what_a_paused_chat_is(
    api: Api,
) -> None:
    """The rule is written in three places (the claim in `turn.py`, `chat_state.py`
    for the routes, the list's SQL in `inbox_reads.py`); on the same seeded chats all
    three say the same: a handoff, no resume, her newest chat, quiet under 24 hours,
    and the chat's 40 turns never end it."""
    world = api.world
    s = Seeder(api)

    def aged(chat: str, hours: float) -> None:
        s.sql(
            "update public.conversation_events set created_at = created_at - "
            f"interval '{hours} hours' where conversation_id = '{chat}'; "
            "update public.conversations set created_at = created_at - "
            f"interval '{hours} hours' where id = '{chat}'"
        )

    def many_turns(chat: str, count: int = 41) -> None:
        s.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) select "
            f"'{api.business}', '{chat}', g + 100, g, 'customer_message', "
            '\'{"text": "x", "sources": []}\'::jsonb, gen_random_uuid() '
            f"from generate_series(2, {count}) g"
        )

    cases: dict[str, tuple[str, bool]] = {}  # last four digits -> (chat, paused?)

    def make(last4: str, expected: bool) -> tuple[uuid.UUID, str]:
        contact = s.contact(f"+97250123{last4}")
        chat = s.chat(contact)
        s.turn(chat, 1, "handed_off")
        s.message_in(contact, "שלום")
        cases[last4] = (chat, expected)
        return contact, chat

    _, c = make("2301", True)
    s.handoff(c)
    aged(c, 23)  # quiet 23 hours: still paused
    _, c = make("2501", False)
    s.handoff(c)
    aged(c, 25)  # quiet 25 hours: over
    _, c = make("2502", False)
    s.handoff(c)
    s.resume(c)  # given back
    _, c = make("4001", True)
    s.handoff(c)
    many_turns(c)  # 41 turns, and still her chat
    _, c = make("4002", False)
    s.handoff(c)
    many_turns(c)
    aged(c, 25)
    _, c = make("0000", False)  # no handoff at all
    contact, old = make("0001", False)
    s.handoff(old)
    s.chat(contact)  # a newer chat exists: the old handoff is no pause

    by_job: dict[str, bool] = {}
    by_route: dict[str, bool] = {}
    async with world.scope.side(world.business) as session:
        for last4, (chat_id, _) in cases.items():
            who = uuid.UUID(
                s.sql(
                    "select contact_id from public.conversations where id = "
                    f"'{chat_id}'"
                )[0]
            )
            newest = await latest_contact_chat(session, world.business, who, "whatsapp")
            assert newest is not None
            handed, resumed = await _pause_state(
                session, world.business, newest.conversation_id
            )
            by_job[last4] = (
                handed
                and not resumed
                and chat_reusable(newest, paused=True, resumed=False)
            )
            state = await read_chat_state(session, world.business, uuid.UUID(chat_id))
            assert state is not None
            by_route[last4] = state.paused
    page = await rows_of(api)
    by_list = {r["phone_last4"]: r["paused"] for r in page["rows"]}

    expected = {k: want for k, (_, want) in cases.items()}
    assert by_job == expected
    assert by_route == expected
    assert by_list == expected


async def test_simulated_and_playground_rows_change_no_list_count_or_cost(
    api: Api,
) -> None:
    s = await seeded_mix(api)
    before = await rows_of(api)
    detail_chat = before["rows"][0]["conversation_id"]
    detail_before = (
        await api.call("GET", f"/conversations/{detail_chat}/inbox")
    ).json()

    # The database itself refuses a contact on a playground or a simulation chat
    # (`conversations_contact_channel_check`) and a simulated booking in a chat that is
    # not simulated (the bookings' foreign key): a row of a real contact cannot be made
    # to look like one. So only the channel is what keeps these out, and it is enough.
    simulation = s.chat(None, channel="simulation")
    s.turn(simulation, 1, "handed_off")
    s.handoff(simulation)
    s.booking(simulation, simulated=True)
    s.cost(simulation, "9.999")
    s.message(simulation)
    s.lead(simulation)
    s.refused_tool(simulation)
    playground = s.chat(None, channel="playground")
    s.turn(playground, 1, "unknown")
    s.cost(playground, "5")

    assert await rows_of(api) == before
    assert (
        await api.call("GET", f"/conversations/{detail_chat}/inbox")
    ).json() == detail_before
    for hidden in (simulation, playground):
        assert (
            await api.call("GET", f"/conversations/{hidden}/inbox")
        ).status_code == 404


async def test_the_detail_holds_everything_the_owner_reads(api: Api) -> None:
    chat_id = await paused_chat(api)
    s = Seeder(api)
    s.message(chat_id)
    s.lead(chat_id)
    s.booking(chat_id)
    s.cost(chat_id, "0.125")
    await api.reply(chat_id)
    world = api.world
    world.inbound("עוד הודעה בזמן ההשהיה", age=0.0)  # after the reply: she waits
    await world.run(quiet_gap_seconds=0.0)

    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()

    assert (seen["paused"], seen["live"], seen["window_open"]) == (True, True, True)
    assert seen["outcome"] == "paused" and seen["version"] == 1
    assert seen["phone_last4"] == PHONE[-4:] and seen["contact_id"] == str(
        world.contact
    )
    assert seen["window_closes_at"] and not seen["resumed"]
    turns = seen["turns"]
    assert [t["turn"] for t in turns] == [1, 2]
    assert turns[0]["customer_text"] == CUSTOMER_TEXT
    assert turns[0]["reply"]["outcome"] == "handed_off"
    assert [a["tool"] for a in turns[0]["actions"]] == ["handoff_to_human"]
    # The silent record is marked by its code, and shows what she did not answer.
    assert (turns[1]["failure_code"], turns[1]["reply"]) == ("paused", None)
    assert turns[1]["customer_text"] == "עוד הודעה בזמן ההשהיה"
    # The job that took her message in silence sent the owner's reply first (step 4).
    assert [(r["text"], r["delivery_status"]) for r in seen["staff_replies"]] == [
        (OWNER_TEXT, "sent")
    ]
    (handoff,) = seen["handoffs"]
    assert handoff["reason"] == "customer_requested" and handoff["summary"]
    assert [m["message"] for m in seen["messages_taken"]] == ["תחזרו אליי"]
    assert [lead["note"] for lead in seen["leads"]] == ["רוצה צבע"]
    assert [b["service_name"] for b in seen["bookings"]] == ["תספורת"]
    assert seen["cost_usd"] >= 0.125
    assert [c["current"] for c in seen["other_chats"]] == [True]
    assert spent_rows(world) >= 1


async def test_a_chat_older_than_the_newest_listed_is_read_and_the_limits_are_settings(
    api: Api,
) -> None:
    """The detail used to take the chat from the contact's newest 200 and raised
    (500) for the 201st; the limit is `INBOX_DETAIL_LIMIT` now (its lowest, 20, here)
    and the chat is read by its id."""
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"inbox_detail_limit": 20, "inbox_bookings_limit": 5}
    )
    s = Seeder(api)
    contact = s.contact(PHONE)
    made = [s.chat(contact, hours_ago=float(n) * 0.01) for n in range(21, 0, -1)]
    oldest = made[0]  # created longest ago
    for _ in range(7):
        s.booking(oldest)
    s.message_in(contact, "שלום")

    seen = await api.call("GET", f"/conversations/{oldest}/inbox")

    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["conversation_id"] == oldest
    chats = [c["conversation_id"] for c in body["other_chats"]]
    assert len(chats) == 21 and chats[-1] == oldest  # the newest 20, then this one
    assert [c["current"] for c in body["other_chats"]].count(True) == 1
    assert len(body["bookings"]) == 5  # the bookings' own limit


# --- criterion 17: nothing private in a log or an audit payload ---------------


async def test_no_text_phone_or_provider_id_reaches_a_log_or_an_audit_payload(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    chat_id = await paused_chat(api)
    await api.reply(chat_id)
    await api.reply(chat_id, text="x" * 5000)  # refused
    await api.call("POST", f"/conversations/{chat_id}/resume")
    await api.call("GET", "/conversations")
    await api.call("GET", f"/conversations/{chat_id}/inbox")

    private = [OWNER_TEXT, CUSTOMER_TEXT, PHONE, "IL.1111", "7788"]
    for secret in private:
        assert secret not in caplog.text
    payloads = api.rows(
        "select payload::text from public.audit_events where business_id = "
        f"'{api.business}' and action in ('staff_reply.created', "
        "'conversation.resumed', 'handoff.requested')"
    )
    assert payloads
    for payload in payloads:
        for secret in private:
            assert secret not in payload
        assert re.fullmatch(r"[\x20-\x7e]+", payload)  # ASCII codes and ids only


# --- T360: who is waiting -------------------------------------------------------------


async def standing(api: Api, chat_id: str) -> tuple[Json, Json, int, list[str]]:
    """What the screen is told of the one customer: her row, her chat, how many wait
    and who the filter "ממתינות לך" lists."""
    page = await rows_of(api)
    (row,) = [r for r in page["rows"] if r["conversation_id"] == chat_id]
    detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    waiting = await rows_of(api, "?filter=paused")
    listed = [r["conversation_id"] for r in waiting["rows"]]
    return row, detail, page["totals"]["waiting"], listed


async def test_a_reply_answers_her_until_she_writes_again_or_it_fails(api: Api) -> None:
    chat_id = await paused_chat(api)
    row, detail, waiting, listed = await standing(api, chat_id)
    assert (row["outcome"], detail["outcome"]) == ("paused", "paused")
    assert (waiting, listed) == (1, [chat_id])

    # Queued, not sent yet: she is answered. The chat stays paused.
    assert (await api.reply(chat_id)).status_code == 201
    row, detail, waiting, listed = await standing(api, chat_id)
    assert (row["outcome"], row["paused"]) == ("staff_answered", True)
    assert (detail["outcome"], detail["paused"]) == ("staff_answered", True)
    assert [c["outcome"] for c in detail["other_chats"]] == ["staff_answered"]
    assert (waiting, listed) == (0, [])

    # She writes again: she waits again.
    await api.world.run(quiet_gap_seconds=0.0)
    api.world.inbound("ועוד משהו", age=0.0)
    row, detail, waiting, listed = await standing(api, chat_id)
    assert (row["outcome"], detail["outcome"]) == ("paused", "paused")
    assert (waiting, listed) == (1, [chat_id])

    # A second reply answers her, unless its delivery failed.
    second = (await api.reply(chat_id, text="עניתי", key="k2")).json()
    await api.world.run(quiet_gap_seconds=0.0)
    assert (await standing(api, chat_id))[2] == 0
    api.world.table(
        "update public.channel_messages set delivery_status = 'failed' where "
        f"staff_reply_id = '{second['id']}'"
    )
    row, detail, waiting, listed = await standing(api, chat_id)
    assert (row["outcome"], detail["outcome"]) == ("paused", "paused")
    assert (waiting, listed) == (1, [chat_id])


async def test_a_blocked_customer_is_never_counted_as_waiting(api: Api) -> None:
    chat_id = await paused_chat(api)
    blocked = await api.call("POST", f"/conversations/{chat_id}/block", {})
    assert blocked.status_code == 200, blocked.text
    page = await rows_of(api)
    assert (page["totals"]["waiting"], page["totals"]["blocked"]) == (0, 1)
    assert (await rows_of(api, "?filter=paused"))["rows"] == []


async def test_another_businesss_reply_answers_nobody_here(api: Api) -> None:
    chat_id = await paused_chat(api)
    # Business B holds a chat with the very same id as A's, and answered it.
    snap_b = make_snapshot(api.target, api.other, api.b.id)
    api.world.table(
        "insert into public.conversations (business_id, id, snapshot_id, channel) "
        f"values ('{api.other}', '{chat_id}', '{snap_b}', 'playground')"
    )
    api.world.table(
        "insert into public.staff_replies (business_id, conversation_id, author_id, "
        f"body, client_key) values ('{api.other}', '{chat_id}', '{api.b.id}', 'x', 'k')"
    )
    row, _, waiting, listed = await standing(api, chat_id)
    assert (row["outcome"], waiting, listed) == ("paused", 1, [chat_id])


async def test_pages_of_one_cross_the_three_ranks_with_no_repeat_and_no_gap(
    api: Api,
) -> None:
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"inbox_page_size": 1}
    )
    s = Seeder(api)
    # Minutes since her message: the newest are the ones that need nothing, so only the
    # rank puts those who wait first.
    spec = [("other", 0), ("answered", 2), ("waiting", 4)]
    spec += [("other", 1), ("answered", 3), ("waiting", 5)]
    for i, (kind, minutes) in enumerate(spec):
        contact = s.contact(f"+9725000{i:04d}")
        chat = s.chat(contact)
        s.message_in(contact, f"הודעה {i}", minutes=minutes)
        if kind == "other":
            s.turn(chat, 1, "answered")
            continue
        s.turn(chat, 1, "handed_off")
        s.handoff(chat)
        if kind == "answered":
            s.sql(
                "insert into public.staff_replies (business_id, conversation_id, "
                f"author_id, body, client_key) values ('{api.business}', '{chat}', "
                f"'{api.a.id}', 'עניתי', 'k')"
            )

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(len(spec)):
        page = await rows_of(api, "" if cursor is None else f"?cursor={cursor}")
        seen += [r["phone_last4"] for r in page["rows"]]
        cursor = page["next_cursor"]

    assert cursor is None
    assert seen == ["0002", "0005", "0001", "0004", "0000", "0003"]
    waiting = await rows_of(api, "?filter=paused")
    assert waiting["totals"]["waiting"] == 2
