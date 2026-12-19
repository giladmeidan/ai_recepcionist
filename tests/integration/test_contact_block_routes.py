# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""Blocking and unblocking a contact from "שיחות" over HTTP (T321 step 3, ADR-043), on a
throwaway database: the real app, the real job queue, the worker's real turn, the fake
port, a scripted model. `Api` and the chat helpers are `test_conversations_inbox.py`'s.

What is pinned (the brief's criteria): 2 block (reason `spam`), unblock, block (no
reason), unblock: two rows with their reasons and actors, four audit events (ids and
codes only), both periods in the detail newest first; 4 a repeat is 200 `repeat: true`
and writes nothing; 5 operator and viewer 403, another business, a stranger, a
playground and a simulation chat 404, an unknown reason 422; 9 a message racing the
block ROUTE is answered before it or held, never both, never lost from the detail, and
a turn running at the block sends its one reply; 12 reply and take-over on a blocked
chat are 409 `contact_blocked` and write nothing, resume still works; 13 the filter
`blocked`, the totals and what Q2 leaves out of the other filters, the detail's block,
history and held messages (any member, bounded); 15 no text, phone or user id in an
audit payload or a log."""

import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    Customer,
    PayloadBuilder,
    block_actions,
    chat_state,
)
from aibos_api.modules.channels.door import DatabaseDoor
from aibos_api.modules.channels.webhook import handle_body
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUser, AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (
    PHONE,
    Api,
    ContactLock,
    Seeder,
    api,  # noqa: F401 - the fixture
    paused_chat,
    settle,
)
from tests.integration.test_receptionist_tables import make_snapshot
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    ACCOUNT,
    PRIVATE_TEXT,
    USER_ID,
    VERIFIED_PHONE,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)
from tests.integration.test_whatsapp_webhook import SECRET

pytestmark = pytest.mark.anyio

Json = dict[str, Any]


async def answered_chat(api: Api) -> str:
    """The customer asks something and she answers: a chat that is not paused."""
    api.world.inbound("מה השעות שלכם בבוקר")
    api.world.model.queue.append(said("אנחנו פתוחים", outcome="answered"))
    await api.world.run(quiet_gap_seconds=0.0)
    (conversation,) = api.world.chats()
    return conversation


async def block(
    api: Api, chat_id: str, reason: str | None = None, **kw: Any
) -> httpx.Response:
    body: Json | None = None if reason is None else {"reason": reason}
    return await api.call("POST", f"/conversations/{chat_id}/block", body, **kw)


async def unblock(api: Api, chat_id: str, **kw: Any) -> httpx.Response:
    return await api.call("POST", f"/conversations/{chat_id}/unblock", **kw)


def periods(api: Api) -> list[str]:
    return api.rows(
        "select coalesce(reason, '-') || ':' || (unblocked_at is not null)::text "
        "|| ':' || (blocked_by = '" + str(api.a.id) + "')::text || ':' || "
        "coalesce((unblocked_by = '" + str(api.a.id) + "')::text, '-') "
        "from public.contact_blocks "
        f"where business_id = '{api.business}' order by blocked_at, id"
    )


def audits_of_blocks(api: Api) -> list[Json]:
    return [
        {"action": row.split(" ", 1)[0], "payload": json.loads(row.split(" ", 1)[1])}
        for row in api.rows(
            "select action || ' ' || payload::text from public.audit_events "
            f"where business_id = '{api.business}' "
            "and action in ('contact.blocked', 'contact.unblocked') "
            "order by created_at, id"
        )
    ]


# --- criterion 2: two periods, four events, the detail ------------------------------


async def test_block_unblock_block_unblock_keeps_two_periods_four_events_and_the_detail(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    chat_id = await answered_chat(api)

    first = await block(api, chat_id, "spam")
    assert first.status_code == 200, first.text
    one = first.json()
    assert (one["repeat"], one["conversation_id"]) == (False, chat_id)
    assert one["contact_id"] == str(api.world.contact) and one["block_id"]
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert seen["block"]["reason"] == "spam" and seen["block"]["blocked_by_you"] is True
    assert seen["block"]["unblocked_at"] is None
    assert (await unblock(api, chat_id)).status_code == 200
    second = await block(api, chat_id)  # no reason
    assert second.status_code == 200 and second.json()["block_id"] != one["block_id"]
    last = await unblock(api, chat_id)
    assert last.status_code == 200 and last.json()["repeat"] is False

    # Two rows, each with its reason, both unblocked, all by the caller.
    assert periods(api) == ["spam:true:true:true", "-:true:true:true"]
    assert audits_of_blocks(api) == [
        {
            "action": action,
            "payload": {
                "contact_id": str(api.world.contact),
                "conversation_id": chat_id,
                "reason": reason,
            },
        }
        for action, reason in (
            ("contact.blocked", "spam"),
            ("contact.unblocked", "spam"),
            ("contact.blocked", None),
            ("contact.unblocked", None),
        )
    ]
    assert api.rows(
        "select target_id::text from public.audit_events where business_id = "
        f"'{api.business}' and action = 'contact.blocked' order by created_at, id"
    ) == [one["block_id"], second.json()["block_id"]]
    detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert detail["block"] is None
    history = detail["block_history"]  # newest first
    assert [h["reason"] for h in history] == [None, "spam"]
    assert [h["id"] for h in history] == [second.json()["block_id"], one["block_id"]]
    assert all(h["unblocked_at"] and h["unblocked_by_you"] for h in history)
    assert all(h["blocked_by_you"] for h in history)
    # Criterion 15: ids and codes only; nothing she or the owner wrote.
    written = caplog.text + "".join(
        api.rows("select payload::text from public.audit_events")
    )
    for private in (PHONE, VERIFIED_PHONE, PRIVATE_TEXT, str(api.a.id)):
        assert private not in written


async def test_a_block_after_an_unblock_is_a_new_period_not_a_rewrite(api: Api) -> None:
    chat_id = await answered_chat(api)
    await block(api, chat_id, "abuse")
    await unblock(api, chat_id)
    before = api.rows(
        "select id::text || blocked_at::text from public.contact_blocks "
        f"where business_id = '{api.business}'"
    )
    await block(api, chat_id, "other")
    assert api.count("contact_blocks") == 2
    assert before[0] in api.rows(
        "select id::text || blocked_at::text from public.contact_blocks "
        f"where business_id = '{api.business}'"
    )


# --- criterion 4: a repeat writes nothing --------------------------------------------


async def test_a_repeat_of_either_is_200_repeat_and_writes_nothing(api: Api) -> None:
    chat_id = await answered_chat(api)

    nothing_to_lift = await unblock(api, chat_id)  # not blocked yet
    assert nothing_to_lift.status_code == 200 and nothing_to_lift.json()["repeat"]
    assert nothing_to_lift.json()["block_id"] is None
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (0, 0)

    assert (await block(api, chat_id, "spam")).status_code == 200
    again = await block(api, chat_id, "abuse")  # already blocked: the reason stays
    assert again.status_code == 200 and again.json()["repeat"] is True
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (1, 1)
    assert periods(api) == ["spam:false:true:-"]

    assert (await unblock(api, chat_id)).status_code == 200
    lifted = await unblock(api, chat_id)
    assert lifted.status_code == 200 and lifted.json()["repeat"] is True
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (1, 2)


# --- criterion 5: who may, which chats, which reasons -------------------------------


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_an_operator_and_a_viewer_may_neither_block_nor_unblock(
    api: Api, role: str
) -> None:
    chat_id = await answered_chat(api)
    assert (await block(api, chat_id, "spam")).status_code == 200  # as the owner
    api.role(role)

    refused = await unblock(api, chat_id)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "forbidden"
    api.role("owner")
    await unblock(api, chat_id)
    api.role(role)
    assert (await block(api, chat_id, "spam")).status_code == 403
    assert periods(api) == ["spam:true:true:true"]
    assert len(audits_of_blocks(api)) == 2
    # They read: the detail and the list say so.
    assert (await api.call("GET", f"/conversations/{chat_id}/inbox")).status_code == 200


async def test_an_administrator_may(api: Api) -> None:
    chat_id = await answered_chat(api)
    api.role("administrator")
    assert (await block(api, chat_id)).status_code == 200
    assert (await unblock(api, chat_id)).status_code == 200


async def test_another_business_a_stranger_and_a_chat_that_is_not_whatsapp_are_404(
    api: Api,
) -> None:
    chat_id = await answered_chat(api)
    target = api.target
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
        "select snapshot_id from public.active_snapshots where business_id = "
        f"'{api.business}'"
    )
    (playground,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{api.business}', '{live}', 'playground') returning id"
    )
    (simulation,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{api.business}', '{live}', 'simulation') returning id"
    )

    async def all_404(user: AuthUser, business: uuid.UUID, target_chat: Any) -> None:
        for step in (block, unblock):
            answer = await step(api, target_chat, user=user, business=business)
            assert answer.status_code == 404, (step.__name__, answer.text)
            assert answer.json()["error"]["code"] == "not_found"

    await all_404(api.b, api.business, chat_id)  # B is not a member of A
    await all_404(api.a, api.other, chat_id)  # A is not a member of B
    await all_404(api.a, api.business, chat_b)  # B's chat under A's path
    await all_404(api.b, api.other, chat_id)  # A's chat under B's path
    for other in (playground, simulation, uuid.uuid4()):
        await all_404(api.a, api.business, other)
    assert api.rows("select count(*) from public.contact_blocks") == ["0"]


async def test_an_unknown_reason_or_a_stray_field_is_422_and_writes_nothing(
    api: Api,
) -> None:
    chat_id = await answered_chat(api)
    for body in (
        {"reason": "annoying"},
        {"reason": ""},
        {"reason": "Spam"},
        {"reason": 7},
        {"reason": "spam", "note": "free text"},
        {"why": "spam"},
    ):
        answer = await api.call("POST", f"/conversations/{chat_id}/block", body)
        assert answer.status_code == 422, (body, answer.text)
        assert answer.json()["error"]["code"] == "validation_error"
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (0, 0)
    # The four codes and `null` are fine, and an empty object is no reason.
    nothing: list[Json] = [{"reason": None}, {}]
    for empty in nothing:
        assert (
            await api.call("POST", f"/conversations/{chat_id}/block", empty)
        ).status_code == 200
        await unblock(api, chat_id)
    for code in ("spam", "abuse", "not_a_customer", "other"):
        assert (await block(api, chat_id, code)).status_code == 200
        await unblock(api, chat_id)


# --- criterion 12: the owner writes to nobody blocked ------------------------------


async def test_reply_and_take_over_on_a_blocked_chat_are_409_and_resume_still_works(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)
    api.world.table("delete from procrastinate.procrastinate_jobs")
    assert (await block(api, chat_id)).status_code == 200
    audited = len(api.rows("select id from public.audit_events"))

    reply = await api.reply(chat_id)
    assert reply.status_code == 409, reply.text
    assert reply.json()["error"]["code"] == "contact_blocked"
    taken = await api.call("POST", f"/conversations/{chat_id}/take-over")
    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "contact_blocked"
    assert (api.count("staff_replies"), api.jobs()) == (0, 0)
    assert len(api.rows("select id from public.audit_events")) == audited

    # The chat is given back all the same (nothing is sent to her by it).
    back = await api.call("POST", f"/conversations/{chat_id}/resume")
    assert back.status_code == 200 and back.json()["repeat"] is False
    assert api.count("conversation_resumes") == 1

    # The block is the first refusal, whatever else is true of the chat.
    assert (await api.call("POST", f"/conversations/{chat_id}/take-over")).json()[
        "error"
    ]["code"] == "contact_blocked"

    # Unblocked, the same calls answer by today's rules (the chat was given back).
    await unblock(api, chat_id)
    assert (await api.reply(chat_id, key="k9")).json()["error"]["code"] == "not_paused"


async def test_a_reply_key_already_stored_is_still_that_reply_when_blocked(
    api: Api,
) -> None:
    """A retry of a reply written before the block is the stored one, no new write."""
    chat_id = await paused_chat(api)
    first = await api.reply(chat_id)
    assert first.status_code == 201
    await block(api, chat_id)
    again = await api.reply(chat_id)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert (await api.reply(chat_id, key="new")).status_code == 409


# --- criterion 9: the route's race and a turn that is running ----------------------


@pytest.mark.parametrize("first", ["job", "block"])
async def test_a_message_racing_the_block_route_is_answered_or_held_never_both(
    api: Api, engine: AsyncEngine, first: str
) -> None:
    world = api.world
    chat_id = await answered_chat(api)
    answered = world.asked()
    mine = world.inbound("עוד שאלה אחת", age=0)
    world.model.queue.append(said("בשמחה", outcome="answered"))

    async def the_job() -> Any:
        return await world.run(quiet_gap_seconds=0.0)

    async def the_block() -> httpx.Response:
        return await block(api, chat_id, "spam")

    async with ContactLock(engine, world.contact) as held:
        order = [the_job, the_block] if first == "job" else [the_block, the_job]
        tasks = []
        for step in order:
            tasks.append(asyncio.create_task(step()))
            await settle()
        assert not any(t.done() for t in tasks), "a writer ignored the contact's lock"
        await held.release()
    await asyncio.wait_for(asyncio.gather(*tasks), 30)

    taken = world.table(
        "select count(*) from public.conversation_events e where e.kind = "
        f"'customer_message' and e.payload -> 'sources' ? '{mine}'"
    )
    reply_sent = world.bodies()[-1:] == ["בשמחה"]
    if taken == ["1"]:  # answered before the block: one turn, one reply
        assert reply_sent and world.asked() == answered + 1
    else:  # the block came first: held, nothing asked, nothing sent
        assert taken == ["0"] and not reply_sent and world.asked() == answered
    assert periods(api) == ["spam:false:true:-"]  # blocked in both orders
    # Never lost: the owner reads it in the detail, answered or held.
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    if taken == ["0"]:
        assert [m["text"] for m in seen["held_messages"]] == ["עוד שאלה אחת"]
    else:
        assert seen["held_messages"] == []
        assert any(t["customer_text"] == "עוד שאלה אחת" for t in seen["turns"])


async def test_a_turn_running_when_the_route_blocks_sends_its_one_reply(
    api: Api,
) -> None:
    world = api.world
    chat_id = await answered_chat(api)
    sent = len(world.port.sent)
    world.inbound("עוד שאלה אחת", age=5)
    world.model.hold = True
    world.model.entered.clear()  # the first turn set it
    world.model.queue.append(said("בשמחה", outcome="answered"))
    job = asyncio.create_task(world.run(quiet_gap_seconds=0.0))
    await asyncio.wait_for(world.model.entered.wait(), 30)  # claimed, asking the model

    assert (await block(api, chat_id)).status_code == 200  # the claim's lock is free
    world.inbound("ועוד אחת", age=0)  # arrives while she works, and is blocked
    world.model.release.set()
    await asyncio.wait_for(job, 30)

    assert len(world.port.sent) == sent + 1 and world.bodies()[-1] == "בשמחה"
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    # Only the one that came after the block is held; the one she answered is not.
    assert [m["text"] for m in seen["held_messages"]] == ["ועוד אחת"]


# --- criterion 13: the list, the filter, the totals and the detail ------------------


async def test_the_blocked_filter_and_what_q2_leaves_out_of_the_others(
    api: Api,
) -> None:
    chat_id = await paused_chat(api)  # paused, so it is in "paused" and "all" now

    async def page(filter_: str) -> Json:
        answer = await api.call("GET", f"/conversations?filter={filter_}")
        assert answer.status_code == 200, answer.text
        body: Json = answer.json()
        return body

    for name in ("all", "paused"):
        assert len((await page(name))["rows"]) == 1
    assert (await page("blocked"))["rows"] == []
    everything = await page("all")
    assert everything["totals"] == {
        "contacts": 1,
        "waiting": 1,
        "unanswered": 0,
        "blocked": 0,
    }
    assert everything["rows"][0]["blocked"] is False

    await block(api, chat_id, "spam")
    for name in ("all", "paused", "unanswered"):
        assert (await page(name))["rows"] == [], name
    blocked = await page("blocked")
    assert [r["conversation_id"] for r in blocked["rows"]] == [chat_id]
    assert blocked["rows"][0]["blocked"] is True
    assert blocked["totals"] == {
        "contacts": 0,
        "waiting": 0,
        "unanswered": 0,
        "blocked": 1,
    }

    await unblock(api, chat_id)
    assert len((await page("all"))["rows"]) == 1
    assert (await page("blocked"))["rows"] == []
    back = await page("all")
    assert back["totals"]["blocked"] == 0 and back["totals"]["contacts"] == 1
    assert back["rows"][0]["blocked"] is False


async def test_an_unknown_filter_is_422(api: Api) -> None:
    assert (await api.call("GET", "/conversations?filter=banned")).status_code == 422


async def test_the_detail_holds_the_block_the_history_and_her_held_messages(
    api: Api,
) -> None:
    world = api.world
    chat_id = await answered_chat(api)
    waiting = world.inbound("ההודעה שחיכתה", age=20)  # unanswered when it is placed
    assert (await block(api, chat_id, "not_a_customer")).status_code == 200
    world.inbound("שלום 1", age=0)
    world.inbound(None, kind="audio", handled="fixed_reply", age=0)
    world.inbound(None, kind="reaction", handled="ignored", age=0)  # not a message

    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()

    assert seen["block"]["reason"] == "not_a_customer"
    assert [h["reason"] for h in seen["block_history"]] == ["not_a_customer"]
    held = seen["held_messages"]
    assert [(m["kind"], m["text"]) for m in held] == [
        ("text", "ההודעה שחיכתה"),
        ("text", "שלום 1"),
        ("audio", None),
    ]  # in the order she sent them; the earlier, answered message is not here
    assert all(m["at"] for m in held)
    # The first of them is the very message that was waiting when the block was placed.
    assert (
        held[0]["id"]
        == world.table(
            "select id from public.channel_messages "
            f"where business_id = '{api.business}' "
            f"and provider_message_id = '{waiting}'"
        )[0]
    )
    # Any member reads them.
    api.role("viewer")
    again = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert again["block"]["id"] == seen["block"]["id"]
    assert again["block"]["blocked_by_you"] is True  # it is this user's own block
    assert len(again["held_messages"]) == 3
    # After the unblock they stay listed as held, and a new message is not.
    api.role("owner")
    await unblock(api, chat_id)
    world.inbound("אחרי הביטול", age=0)
    after = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert after["block"] is None and len(after["block_history"]) == 1
    assert [m["text"] for m in after["held_messages"]] == [
        "ההודעה שחיכתה",
        "שלום 1",
        None,
    ]


async def test_the_lists_in_the_detail_are_bounded_by_the_detail_limit(
    chat: Chat, api_engine: AsyncEngine, auth_users: AuthUsers, throwaway: Target
) -> None:
    api = Api(chat, api_engine, auth_users, throwaway)
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"inbox_detail_limit": 20}
    )
    chat_id = await answered_chat(api)
    for _ in range(22):  # 22 periods: more than the limit
        await block(api, chat_id)
        await unblock(api, chat_id)
    await block(api, chat_id)
    for n in range(25):
        chat.inbound(f"m{n}", age=0, sent_ago=60.0 - n)

    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()

    assert len(seen["block_history"]) == 20
    assert (
        seen["block"] is not None and seen["block_history"][0]["unblocked_at"] is None
    )
    assert len(seen["held_messages"]) == 20
    # The newest twenty, still in the order she sent them.
    assert [m["text"] for m in seen["held_messages"]] == [f"m{n}" for n in range(5, 25)]


async def test_a_chat_with_no_block_has_none_and_nothing_held(api: Api) -> None:
    chat_id = await answered_chat(api)
    api.world.inbound("שאלה", age=1)  # waiting, not blocked: not held
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert (seen["block"], seen["block_history"], seen["held_messages"]) == (
        None,
        [],
        [],
    )


async def test_another_businesss_blocks_are_not_read(api: Api) -> None:
    """B's member reads none of A's blocks (the routes are 404, the rows invisible)."""
    chat_id = await answered_chat(api)
    await block(api, chat_id)
    assert (
        await api.call("GET", f"/conversations/{chat_id}/inbox", user=api.b)
    ).status_code == 404
    assert (await api.call("GET", "/conversations", user=api.b)).status_code == 404


# --- T321's review: Q1 (two contacts), Q2 (at once), R1 (unblock time), R2 ---


async def test_blocking_one_contact_leaves_another_in_the_list_and_unblocked(
    api: Api,
) -> None:
    """Q1: the list's `blocked` column and its filters key on the contact."""
    chat_x = await answered_chat(api)
    other = Seeder(api)
    chat_y = other.chat(other.contact("+972502223333"))

    await block(api, chat_x, "spam")

    shown = (await api.call("GET", "/conversations?filter=all")).json()
    assert [r["conversation_id"] for r in shown["rows"]] == [chat_y]
    assert shown["rows"][0]["blocked"] is False
    assert (shown["totals"]["contacts"], shown["totals"]["blocked"]) == (1, 1)
    held = (await api.call("GET", "/conversations?filter=blocked")).json()
    assert [r["conversation_id"] for r in held["rows"]] == [chat_x]
    other_detail = (await api.call("GET", f"/conversations/{chat_y}/inbox")).json()
    assert (other_detail["blocked"], other_detail["block"]) == (False, None)

    await unblock(api, chat_x)
    both = (await api.call("GET", "/conversations?filter=all")).json()
    assert {r["conversation_id"] for r in both["rows"]} == {chat_x, chat_y}


async def test_two_blocks_at_once_are_one_period_and_no_error_and_so_are_two_unblocks(
    api: Api,
) -> None:
    """Q2: the contact's lock and the one-open-block index make the loser a repeat."""
    chat_id = await answered_chat(api)

    first, second = await asyncio.gather(
        block(api, chat_id, "spam"), block(api, chat_id, "abuse")
    )

    assert (first.status_code, second.status_code) == (200, 200)
    assert sorted([first.json()["repeat"], second.json()["repeat"]]) == [False, True]
    assert first.json()["block_id"] == second.json()["block_id"]
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (1, 1)

    first, second = await asyncio.gather(unblock(api, chat_id), unblock(api, chat_id))

    assert (first.status_code, second.status_code) == (200, 200)
    assert sorted([first.json()["repeat"], second.json()["repeat"]]) == [False, True]
    assert (api.count("contact_blocks"), len(audits_of_blocks(api))) == (1, 2)
    assert api.rows(
        "select (unblocked_at is not null)::text from public.contact_blocks "
        f"where business_id = '{api.business}'"
    ) == ["true"]


async def test_a_message_held_while_an_unblock_waits_is_never_answered_late(
    api: Api, built: tuple[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1/S1: the unblock request has begun (its transaction's `now()` is taken) and is
    waiting for the contact's lock when the real webhook stores and HOLDS a message of
    hers (its own transaction starts later). The unblock then lifts the block. The
    message was held, so it is listed as held and her next message is answered alone;
    with the unblock stamped at the transaction's start it would count as received after
    the unblock and be answered with the next one, late."""
    world = api.world
    chat_id = await answered_chat(api)
    assert (await block(api, chat_id)).status_code == 200
    at_the_lock, go = asyncio.Event(), asyncio.Event()
    real = chat_state.lock_contact

    async def gated(*args: Any, **kwargs: Any) -> bool:
        at_the_lock.set()
        await go.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(block_actions, "lock_contact", gated)
    lifting = asyncio.create_task(unblock(api, chat_id))
    await asyncio.wait_for(at_the_lock.wait(), 30)

    sender = PayloadBuilder(
        SECRET, ACCOUNT, customer=Customer(USER_ID, None), id_prefix="wamid.race"
    )
    delivery = sender.deliver(sender.text("נכתבה בזמן שהביטול מחכה"))
    door = DatabaseDoor(world.engine, job_role=built[1].role)
    queue = ProcrastinateJobQueue(api.target.settings, CHANNEL_JOBS)
    outcome = await handle_body(door, queue, json.loads(delivery.body))
    assert (outcome.stored, outcome.held, outcome.turns_queued) == (1, 1, 0)
    go.set()
    lifted = await asyncio.wait_for(lifting, 30)
    assert lifted.status_code == 200 and lifted.json()["repeat"] is False

    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert [m["text"] for m in seen["held_messages"]] == ["נכתבה בזמן שהביטול מחכה"]
    asked = world.asked()
    mine = world.inbound("שאלה חדשה אחרי הביטול", age=0)
    world.model.queue.append(said("בשמחה", outcome="answered"))
    await world.run(quiet_gap_seconds=0.0)
    assert world.asked() == asked + 1 and world.bodies()[-1] == "בשמחה"
    (sources,) = world.table(
        "select (select string_agg(s, ',' order by s) from "
        "jsonb_array_elements_text(payload -> 'sources') s) "
        "from public.conversation_events where kind = 'customer_message' "
        "and payload -> 'sources' ? '" + mine + "'"
    )
    assert sources == mine  # her new message alone: nothing held rode along


async def test_the_detail_says_whether_it_is_the_contacts_newest_chat(api: Api) -> None:
    """R2: held messages are the contact's, so a screen shows them in a chat's timeline
    only for her newest chat; an older one says so."""
    newest = await answered_chat(api)
    older = Seeder(api).chat(api.world.contact, hours_ago=48.0)
    await block(api, newest)
    api.world.inbound("בזמן החסימה", age=0)

    for chat_id, is_newest in ((newest, True), (older, False)):
        seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
        assert seen["newest_chat"] is is_newest, chat_id
        # The fold is the contact's: the older chat lists her held message too.
        assert [m["text"] for m in seen["held_messages"]] == ["בזמן החסימה"]
