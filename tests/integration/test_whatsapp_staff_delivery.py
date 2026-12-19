# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""The worker sends what the owner wrote from "שיחות" (T309 step 4, ADR-042 decision 4),
on a throwaway database: the real routes write the reply, the real turn job delivers it
through the fake port. Time is the database's clock; a window "closes" by ageing the
customer's message.

What is pinned (the brief's criteria): 7 the I-part (one text on the fake port to the
contact's id, its row `pending` then `sent` then `delivered`, a job retry or a recovery
sends nothing, replies go in the order written, never between an automatic reply's
parts), 8's I-part (the window closed between the write and the send: nothing sent, the
row says so, one audit event), 9 (a sent reply is one `usage_events` row; none of the
limits' counts moves), 17 (no text, phone or id of the customer in a log or an audit
payload). Also at most once: an `unknown` result is never resent, a refusal is not
retried, a row left `pending` by a dead process is settled `unknown` and not sent."""

import json
import re
import uuid
from collections.abc import Awaitable, Callable

import pytest
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS
from aibos_api.modules.channels.port import MessagingCode, SendResult, TextMessage
from aibos_api.modules.channels.store import apply_status
from aibos_api.modules.channels.turn import TurnReport, read_contact_counts
from aibos_api.modules.channels.updates import StatusUpdate

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (  # noqa: F401 - fixtures
    CUSTOMER_TEXT,
    OWNER_TEXT,
    PHONE,
    Api,
    Seeder,
    api,
    close_window,
    paused_chat,
)
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_pause import (
    HANDOFF,
    WANT_A_PERSON,
    age_all,
    outbound_rows,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    LIMITS,
    USER_ID,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)

pytestmark = pytest.mark.anyio

SECOND = "ועוד משהו שרציתי להוסיף"


def staff_rows(world: Chat) -> list[str]:
    """Each staff reply's outbound row: `status|error|provider id`, in the order the
    replies were written."""
    return world.table(
        "select coalesce(m.delivery_status, 'none') || '|' || "
        "coalesce(m.delivery_error_code, '') || '|' || "
        "coalesce(m.provider_message_id, '') "
        "from public.staff_replies r left join public.channel_messages m "
        "on m.business_id = r.business_id and m.staff_reply_id = r.id "
        f"where r.business_id = '{world.business}' order by r.created_at, r.id"
    )


def usage_of_staff(world: Chat) -> int:
    return world.number(
        "select count(*) from public.usage_events u join public.channel_messages m "
        "on m.business_id = u.business_id and m.id::text = u.source_id "
        "where u.source_kind = 'channel_message' and m.staff_reply_id is not null "
        f"and u.business_id = '{world.business}'"
    )


# --- criterion 7: one text, once, in order -------------------------------------


async def test_a_staff_reply_is_sent_once_as_text_and_moves_forward_with_the_statuses(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    sent_before = len(world.port.sent)
    assert (await api.reply(chat_id)).status_code == 201
    assert staff_rows(world) == ["none||"]  # nothing is sent by the route

    report = await world.run()

    assert report.sent.sent == 1
    reply = world.port.sent[-1]
    assert len(world.port.sent) == sent_before + 1
    assert (reply.to, reply.account_id) == (USER_ID, "acc-a")
    assert reply.message == TextMessage(OWNER_TEXT)
    (row,) = world.table(
        "select turn is null and part is null and kind = 'text' "
        "and direction = 'outbound' and contact_id = "
        f"'{world.contact}' and conversation_id = '{chat_id}' "
        "from public.channel_messages where staff_reply_id is not null"
    )
    assert row == "t"
    assert staff_rows(world) == [f"sent||{reply.provider_message_id}"]
    # the detail the screen reads says the same, and moves with the provider's statuses
    detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert [r["delivery_status"] for r in detail["staff_replies"]] == ["sent"]
    async with world.scope.side(world.business) as session:
        moved = await apply_status(
            session,
            world.business,
            StatusUpdate(reply.provider_message_id, "delivered", world.now),
        )
    assert moved
    detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert [r["delivery_status"] for r in detail["staff_replies"]] == ["delivered"]


async def test_a_retry_a_recovery_and_another_job_send_the_reply_no_second_time(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id)
    await world.run()
    sent, rows = len(world.port.sent), outbound_rows(world)

    await world.run()  # the queue runs the same job again
    age_all(world, RECOVER_AFTER_SECONDS + 5)
    await world.run()  # `recover` looks again at the newest chat's last turn
    assert (len(world.port.sent), outbound_rows(world)) == (sent, rows)
    assert staff_rows(world)[0].startswith("sent|")


async def test_replies_go_in_the_order_they_were_written(api: Api) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id, text=OWNER_TEXT, key="k1")
    await api.reply(chat_id, text=SECOND, key="k2")
    await api.reply(chat_id, text="והשלישית", key="k3")

    report = await world.run()

    assert report.sent.sent == 3
    assert world.bodies()[-3:] == [OWNER_TEXT, SECOND, "והשלישית"]
    assert [s.split("|")[0] for s in staff_rows(world)] == ["sent"] * 3


class HookedPort(FakeMessaging):
    """A port that runs `hook` once, when the first message is being sent: what another
    process does while this one is between two parts of a reply."""

    def __init__(self, after: FakeMessaging | None = None) -> None:
        super().__init__()
        self.hook: Callable[[], Awaitable[None]] | None = None
        if after is not None:  # goes on from the ids the earlier port handed out
            self.sent = list(after.sent)

    async def send_text(
        self,
        account_id: str,
        to: str,
        message: TextMessage,
        *,
        phone: str | None = None,
    ) -> SendResult:
        hook, self.hook = self.hook, None
        if hook is not None:
            await hook()
        return await super().send_text(account_id, to, message, phone=phone)


async def test_a_reply_is_never_sent_between_the_parts_of_an_automatic_reply(
    api: Api,
) -> None:
    world = api.world
    hooked = HookedPort()
    world.port = hooked
    seen: list[TurnReport] = []

    async def owner_writes_and_another_job_runs() -> None:
        # Her handoff turn is sending its first part (its row is written, the second
        # part has none yet): the owner sees a paused chat and answers, and the
        # contact's job runs in another process.
        (chat_id,) = world.chats()
        assert (await api.reply(chat_id)).status_code == 201
        seen.append(await world.run(quiet_gap_seconds=0.0))

    hooked.hook = owner_writes_and_another_job_runs
    world.inbound(WANT_A_PERSON)
    world.inbound(None, kind="audio", handled="fixed_reply")  # a second part follows
    world.model.queue += [asking(HANDOFF), said("העברתי לצוות", outcome="handed_off")]
    await world.run(quiet_gap_seconds=0.0)

    (other,) = seen
    assert other.sent.sent == 0 and other.deferred_seconds is not None
    # Her two parts, then the owner's text: never between them.
    assert len(world.port.sent) == 3
    assert world.bodies()[0] == "העברתי לצוות"
    assert world.bodies()[2] == OWNER_TEXT
    assert [s.split("|")[0] for s in staff_rows(world)] == ["sent"]


# --- criterion 8, I-part: the window closes between the write and the send ----


async def test_a_window_that_closes_before_the_send_sends_nothing_and_says_so(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    sent = len(world.port.sent)
    await api.reply(chat_id)
    close_window(api)  # the customer's message is now 25 hours old

    report = await world.run()

    assert len(world.port.sent) == sent
    assert report.sent.sent == 0 and report.sent.skipped == 1
    assert staff_rows(world) == ["failed|window_closed_at_send|"]
    assert usage_of_staff(world) == 0
    detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    (shown,) = detail["staff_replies"]
    assert (shown["delivery_status"], shown["delivery_error_code"]) == (
        "failed",
        "window_closed_at_send",
    )
    # one audit event, with ids and a code only
    (event,) = world.table(
        "select payload::text from public.audit_events "
        f"where business_id = '{world.business}' "
        "and action = 'channel.message_skipped'"
    )
    assert json.loads(event) == {
        "channel": "whatsapp",
        "reason": "window_closed_at_send",
        "conversation_id": chat_id,
    }
    # a retry finds the row: no second event, nothing sent
    await world.run()
    assert len(world.port.sent) == sent
    assert world.audited() == ["window_closed_at_send"]


# --- at most once ---------------------------------------------------------------


async def test_a_result_nobody_saw_is_never_sent_again(api: Api) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id)
    world.port.fail_next(MessagingCode.UNKNOWN)  # recorded by the port, then raises

    await world.run()
    sent = len(world.port.sent)
    assert staff_rows(world) == ["unknown|unknown|"]
    assert usage_of_staff(world) == 0  # not known to have been sent: not counted

    await world.run()
    age_all(world, RECOVER_AFTER_SECONDS + 5)
    await world.run()
    assert len(world.port.sent) == sent
    assert staff_rows(world) == ["unknown|unknown|"]


async def test_a_refusal_is_recorded_and_not_retried_and_the_next_reply_still_goes(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id, key="k1")
    await api.reply(chat_id, text=SECOND, key="k2")
    world.port.fail_next(MessagingCode.REFUSED)  # nothing reached the customer

    await world.run()

    first, second = staff_rows(world)
    assert first == "failed|refused|" and second.startswith("sent||")
    assert world.bodies()[-1] == SECOND
    await world.run()
    assert world.bodies().count(SECOND) == 1 and len(world.bodies()) == 2


async def test_a_row_a_dead_process_left_pending_is_waited_for_then_settled_unknown(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    first = (await api.reply(chat_id, key="k1")).json()["id"]
    await api.reply(chat_id, text=SECOND, key="k2")
    # The process died between the row and the call.
    world.table(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, delivery_status, staff_reply_id) values "
        f"('{world.business}', '{world.connection}', '{world.contact}', "
        f"'{chat_id}', 'outbound', 'text', 'pending', '{first}')"
    )
    sent = len(world.port.sent)

    young = await world.run()
    # It may still be sending: nothing goes ahead of it, the job comes back.
    assert len(world.port.sent) == sent and young.deferred_seconds is not None

    age_all(world, RECOVER_AFTER_SECONDS + 5)
    await world.run()
    first_row, second_row = staff_rows(world)
    assert first_row == "unknown|interrupted|"  # never sent again
    assert second_row.startswith("sent||")
    assert world.bodies()[sent:] == [SECOND]


# --- criterion 9: the ledger and the limits --------------------------------------


async def test_a_sent_reply_is_one_usage_row_and_no_count_of_the_limits(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)

    async def counts() -> tuple[int, int, int, object]:
        async with world.scope.side(world.business) as session:
            got = await read_contact_counts(
                session,
                world.business,
                world.contact,
                uuid.UUID(chat_id),
                LIMITS,
                typed_text=None,
            )
        return (got.parts, got.replies, got.turns_in_window, got.contact_spent_usd)

    before = await counts()
    usage_before = world.number(
        "select count(*) from public.usage_events "
        f"where business_id = '{world.business}'"
    )
    await api.reply(chat_id, key="k1")
    await api.reply(chat_id, text=SECOND, key="k2")
    await world.run()
    await world.run()  # a retry adds nothing

    assert await counts() == before
    assert usage_of_staff(world) == 2
    assert (
        world.number(
            "select count(*) from public.usage_events "
            f"where business_id = '{world.business}'"
        )
        == usage_before + 2
    )
    assert world.table(
        "select distinct metric from public.usage_events u "
        "join public.channel_messages m on m.business_id = u.business_id "
        "and m.id::text = u.source_id where m.staff_reply_id is not null"
    ) == ["whatsapp.outbound_part"]


# --- criterion 17: nothing private in a log or an audit payload ---------------------


async def test_the_delivery_logs_and_audits_no_text_phone_or_id_of_the_customer(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id, key="k1")
    world.port.fail_next(MessagingCode.UNKNOWN)
    await world.run()  # an unknown result
    await api.reply(chat_id, text=SECOND, key="k2")
    close_window(api)
    await world.run()  # a closed window

    private = [OWNER_TEXT, SECOND, CUSTOMER_TEXT, PHONE, USER_ID, "7788"]
    for secret in private:
        assert secret not in caplog.text
    payloads = world.table(
        "select payload::text from public.audit_events "
        f"where business_id = '{world.business}' "
        "and action = 'channel.message_skipped'"
    )
    assert payloads
    for payload in payloads:
        for secret in private:
            assert secret not in payload
        assert re.fullmatch(r"[\x20-\x7e]+", payload)


# --- review M1: what the in-flight check looks at ------------------------------------


async def test_a_reply_waits_for_a_handoff_turns_parts_even_after_a_silent_record(
    api: Api,
) -> None:
    """The chat's LAST turn can be a silent `paused` record (nothing to send) while the
    turn before it, her handoff reply, is still between two parts: the reply must wait
    for those parts, not look only at the last turn."""
    world = api.world
    hooked = HookedPort()
    world.port = hooked
    seen: list[TurnReport] = []

    async def customer_writes_then_owner_replies() -> None:
        (chat_id,) = world.chats()
        world.inbound("יש מישהו?")
        await world.run(quiet_gap_seconds=0.0)  # taken in silence: turn 2, `paused`
        assert world.table(
            "select count(*) from public.conversation_events "
            "where kind = 'turn_failed' and payload ->> 'code' = 'paused'"
        ) == ["1"]
        assert (await api.reply(chat_id)).status_code == 201
        seen.append(await world.run(quiet_gap_seconds=0.0))

    hooked.hook = customer_writes_then_owner_replies
    world.inbound(WANT_A_PERSON)
    world.inbound(None, kind="audio", handled="fixed_reply")  # a second part follows
    world.model.queue += [asking(HANDOFF), said("העברתי לצוות", outcome="handed_off")]
    await world.run(quiet_gap_seconds=0.0)

    (other,) = seen
    assert other.sent.sent == 0 and other.deferred_seconds is not None
    assert len(world.port.sent) == 3
    assert world.bodies()[0] == "העברתי לצוות" and world.bodies()[2] == OWNER_TEXT


async def test_a_chat_with_no_events_does_not_stick_the_contacts_job(api: Api) -> None:
    """A chat the claim made and committed, then a throttle (or a crash) left with no
    event at all; the owner takes it over and writes: the job sends the reply and goes
    on (it used to raise on `rows[-1]` for every later job of the contact)."""
    world = api.world
    empty = Seeder(api).chat(world.contact)
    world.inbound("שלום, יש לי שאלה")
    assert world.table("select count(*) from public.conversation_events") == ["0"]
    assert (
        await api.call("POST", f"/conversations/{empty}/take-over")
    ).status_code == 201
    assert (await api.reply(empty)).status_code == 201

    report = await world.run(quiet_gap_seconds=0.0)

    assert report.sent.sent == 1 and world.bodies() == [OWNER_TEXT]
    # and her message was taken in silence by the paused chat, as for any other
    assert world.table(
        "select payload ->> 'code' from public.conversation_events "
        "where kind = 'turn_failed'"
    ) == ["paused"]
    await world.run(quiet_gap_seconds=0.0)  # the next job is no different


# --- review M6: the row is there BEFORE the port is called ---------------------------


async def test_the_pending_row_is_committed_and_visible_before_the_port_is_called(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    reply = (await api.reply(chat_id)).json()["id"]
    hooked = HookedPort(world.port)
    world.port = hooked
    seen: list[list[str]] = []

    async def look_from_another_connection() -> None:
        seen.append(
            world.table(
                "select delivery_status || '|' || coalesce(provider_message_id, '') "
                "from public.channel_messages where staff_reply_id = "
                f"'{reply}' and business_id = '{world.business}'"
            )
        )

    hooked.hook = look_from_another_connection
    await world.run()

    assert seen == [["pending|"]]  # one committed row, `pending`, no id yet
    assert staff_rows(world)[0].startswith("sent||")


# --- review QA: a port that raises, a reply written while paused ---------------------


async def test_a_port_that_raises_is_unknown_adapter_error_and_never_sent_again(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id)
    hooked = HookedPort(world.port)
    world.port = hooked

    async def break_down() -> None:
        raise RuntimeError("the adapter has a bug")

    hooked.hook = break_down
    await world.run()
    sent = len(world.port.sent)
    assert staff_rows(world) == ["unknown|adapter_error|"]
    assert usage_of_staff(world) == 0

    await world.run()
    age_all(world, RECOVER_AFTER_SECONDS + 5)
    await world.run()
    assert len(world.port.sent) == sent
    assert staff_rows(world) == ["unknown|adapter_error|"]


async def test_a_reply_written_while_paused_is_still_sent_after_a_resume(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    await api.reply(chat_id)
    assert (
        await api.call("POST", f"/conversations/{chat_id}/resume")
    ).status_code == 200

    report = await world.run()

    assert report.sent.sent == 1 and world.bodies()[-1] == OWNER_TEXT
    assert staff_rows(world)[0].startswith("sent||")


# --- review QA: the window's edge, by the database's clock ---------------------------


def window_age(world: Chat, interval: str) -> None:
    """The customer's message was sent `interval` ago (every inbound row)."""
    world.table(
        "update public.channel_messages set provider_timestamp = now() - "
        f"interval '{interval}' where business_id = '{world.business}' "
        "and direction = 'inbound'"
    )


async def test_at_23h59_a_reply_is_taken_and_sent_at_24h01_it_is_refused(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    window_age(world, "24 hours 1 minute")
    refused = await api.reply(chat_id, key="late")
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "window_closed",
    )

    window_age(world, "23 hours 59 minutes")
    assert (await api.reply(chat_id, key="ontime")).status_code == 201
    report = await world.run()
    assert report.sent.sent == 1 and world.bodies()[-1] == OWNER_TEXT


async def test_a_reply_written_at_23h59_and_sent_after_the_edge_is_not_sent(
    api: Api,
) -> None:
    world = api.world
    chat_id = await paused_chat(api)
    window_age(world, "23 hours 59 minutes")
    assert (await api.reply(chat_id)).status_code == 201
    window_age(world, "24 hours 1 minute")  # two minutes pass before the worker looks

    report = await world.run()

    assert report.sent.sent == 0 and report.sent.skipped == 1
    assert staff_rows(world) == ["failed|window_closed_at_send|"]
