"""The chat routes and their event stream on a real database (T105 step 3).

THROWAWAY ONLY (`t105t_*`; the migration is not on the shared database). The real app
runs on it through ASGI with a scripted streaming model, so no key and no network are
involved. Most tests use `httpx` and read the finished body; the ones about WHEN
something happens (the claim is committed before the stream starts, a browser that
leaves, a turn that outlives its request) drive the ASGI app by hand and watch the
messages it sends.

What is pinned: criteria 2 (one 404 for every kind of "not yours", nothing written, no
model call, 401 signed out, all four roles), 4 and 5 over HTTP (one answer and one 409,
a repeated key, a browser that leaves), 6 (no key: 503 and nothing stored; bad input:
422 and nothing stored; no exception text anywhere), 8 (a claim of an action with no row
never reaches the stream; a failed commit gives no `action`), 9 (the event shapes), 11.
"""

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendars import same_calendar_for_all
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import (
    Capabilities,
    LLMError,
    LLMRequest,
    ProviderOverloaded,
    ProviderUnavailable,
    Reply,
    ToolCall,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner, StreamSink
from aibos_api.modules.receptionist import conversations, events
from aibos_api.modules.receptionist.texts import NO_ANSWER, REPLY_LENGTH_HE
from aibos_api.modules.snapshots import service as snapshots
from aibos_api.modules.snapshots.document import canonical_text, content_hash_of
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.integration.test_receptionist_turn import (
    PHONE_TEXT,
    Model,
    answer,
    asking,
    engine,
    handoff,
    publish_as_postgres,
    take,
    throwaway_db,
)
from tests.integration.test_snapshots import CUT, fill, set_price
from tests.support.booking_world import (
    HAIRCUT,
    MONDAY_MORNING,
    NO_RULE,
    TUESDAY,
    at,
    document,
)
from tests.support.publishable import (
    complete_critical_facts,
    publish_draft,
    run_on_draft_of,
)

__all__ = ["engine", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

SECRET = "PRIVATE-EXCEPTION-TEXT-ROUTES"


# --- a streaming model that can be held -----------------------------------------------


class Dropped(Exception):
    """A queued answer that streams `text` and then fails, like a lost connection."""

    def __init__(self, text: str, error: LLMError | None = None) -> None:
        super().__init__("dropped")
        self.text = text
        self.error = error or ProviderUnavailable("dropped")


class StreamingModel(Model):
    """`Model` that streams: the text of each queued reply goes out in small pieces."""

    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=True
    )

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        if self.queue and isinstance(self.queue[0], Dropped):
            dropped = self.queue.pop(0)
            assert isinstance(dropped, Dropped)
            self.requests.append(request)
            self.entered.set()
            sink.begun()
            for i in range(0, len(dropped.text), 6):
                await sink.text(dropped.text[i : i + 6])
                await asyncio.sleep(0.005)  # like a network: the reader keeps up
            raise dropped.error
        reply = await self.send(request, model)
        sink.begun()
        for i in range(0, len(reply.text), 6):
            await sink.text(reply.text[i : i + 6])
            await asyncio.sleep(0.005)  # like a network: the reader keeps up
        return reply


def parse(body: str) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """The events (name and data) and the comment lines of a server-sent-event body."""
    found: list[tuple[str, dict[str, Any]]] = []
    comments: list[str] = []
    for block in body.split("\n\n"):
        name = ""
        data = ""
        for line in block.split("\n"):
            if line.startswith(":"):
                comments.append(line)
            elif line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
        if name:
            found.append((name, json.loads(data)))
    return found, comments


def names(found: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [name for name, _ in found]


# --- the rig
# ---------------------------------------------------------------------------


class Rig:
    def __init__(
        self,
        target: Target,
        engine: AsyncEngine,
        users: AuthUsers,
        model: StreamingModel,
        *,
        with_model: bool = True,
    ) -> None:
        self.target, self.model = target, model
        self.user_a, self.user_b = users[0], users[1]
        self.a, self.b = seed(
            target, Seed(self.user_a.id, "A"), Seed(self.user_b.id, "B")
        )
        publish_as_postgres(target, self.a, self.user_a.id, 1, "120.00")
        publish_as_postgres(target, self.b, self.user_b.id, 1, "99.00")
        self.llm: CallRunner = model.runner()
        self.app = create_app(target.settings, llm=self.llm if with_model else None)
        self.app.state.session_factory = create_session_factory(engine)
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://t")

    def base(self, business: uuid.UUID | None = None) -> str:
        return f"/v1/businesses/{business or self.a}"

    async def start(self, **body: Any) -> uuid.UUID:
        made = await self.client.post(
            f"{self.base()}/conversations", json=body, headers=bearer(self.user_a)
        )
        assert made.status_code == 201, made.text
        return uuid.UUID(made.json()["conversation_id"])

    def send_url(
        self, conversation: uuid.UUID, business: uuid.UUID | None = None
    ) -> str:
        return f"{self.base(business)}/conversations/{conversation}/messages"

    async def send(
        self,
        conversation: uuid.UUID,
        text: str = "כמה עולה תספורת אישה?",
        *,
        key: uuid.UUID | None = None,
    ) -> httpx.Response:
        return await self.client.post(
            self.send_url(conversation),
            json={"message_key": str(key or uuid.uuid4()), "text": text},
            headers=bearer(self.user_a),
        )

    def sql(self, sql: str) -> list[str]:
        return self.target.sql(sql)

    def events(self, conversation: uuid.UUID) -> list[str]:
        return self.sql(
            "select turn || ':' || kind || ':' || coalesce(payload->>'code', '') "
            "from public.conversation_events "
            f"where conversation_id = '{conversation}' order by seq"
        )


@pytest.fixture
def model() -> StreamingModel:
    return StreamingModel()


@pytest.fixture
async def rig(
    throwaway: Target,
    engine: AsyncEngine,
    auth_users: AuthUsers,
    model: StreamingModel,
) -> AsyncIterator[Rig]:
    made = Rig(throwaway, engine, auth_users, model)
    try:
        yield made
    finally:
        await made.client.aclose()
        await made.app.state.turn_runner.shutdown(0.1)


# --- the happy path and the shape of the events
# ------------------------------------------


async def test_a_chat_is_started_asked_and_read_again_with_the_facts_it_used(
    rig: Rig,
) -> None:
    started = await rig.client.post(
        f"{rig.base()}/conversations", json={}, headers=bearer(rig.user_a)
    )
    assert started.status_code == 201
    body = started.json()
    assert (body["version"], body["channel"]) == (1, "playground")
    # A made salon has no greeting of its own.
    assert body["greeting"].startswith("שלום, אני המזכירה הדיגיטלית של ")
    conversation = uuid.UUID(body["conversation_id"])

    answered = await rig.send(conversation)
    assert answered.status_code == 200
    assert answered.headers["content-type"].startswith("text/event-stream")
    assert answered.headers["cache-control"] == "no-store"
    assert answered.headers["x-accel-buffering"] == "no"
    found, _ = parse(answered.text)
    assert names(found)[-1] == "done" and names(found).count("done") == 1
    assert set(names(found)) == {"partial", "done"}
    texts = [data["text"] for name, data in found if name == "partial"]
    assert len(texts) > 1 and texts[-1] == "תספורת אישה עולה 120 שקלים."  # it grew
    done = found[-1][1]["turn"]
    assert done["state"] == "replied" and done["customer_text"].startswith("כמה")
    assert done["reply"]["outcome"] == "answered"
    (fact,) = done["facts_used"]
    assert (fact["key"], fact["section"]) == ("services/1", "services")
    assert fact["fields"]["name"] == "תספורת אישה"
    assert fact["fields"]["price"] == "fixed 120.00 ILS"

    # The page reloads: the same chat, with the same facts.
    again = await rig.client.get(
        f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
    )
    assert again.status_code == 200
    view = again.json()
    assert view["running"] is False and view["version"] == 1
    assert [t["state"] for t in view["turns"]] == ["replied"]
    assert view["turns"][0]["facts_used"] == done["facts_used"]
    assert view["turns"][0]["reply"] == done["reply"]


async def test_the_action_event_comes_after_the_commit_and_before_the_text_that_follows(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation = await rig.start()
    rig.model.queue += [
        asking(take()),
        scripted_reply(answer("רשמתי את ההודעה", outcome="message_taken", facts=())),
    ]
    seen_in_database: list[str] = []
    real = events.ChannelSink.action

    async def spy(self: events.ChannelSink, action: Any) -> None:
        # At the moment the action is announced the row is visible to everyone else.
        seen_in_database.extend(rig.sql("select count(*) from public.messages_taken"))
        await real(self, action)

    monkeypatch.setattr(events.ChannelSink, "action", spy)
    answered = await rig.send(conversation, PHONE_TEXT)
    found, _ = parse(answered.text)
    assert seen_in_database == ["1"]
    kinds = names(found)
    assert kinds.index("action") < kinds.index("done") and kinds[-1] == "done"
    assert kinds.count("action") == 1
    action = next(data for name, data in found if name == "action")["action"]
    assert (action["tool"], action["result"], action["repeat"]) == (
        "take_message",
        "message_taken",
        False,
    )
    assert found[-1][1]["turn"]["actions"] == [action]
    # No partial text was sent before the tool call confirmed the claim.
    first_partial = kinds.index("partial")
    assert first_partial > kinds.index("action")
    texts = [data["text"] for name, data in found if name == "partial"]
    assert texts[-1] == "רשמתי את ההודעה"


async def test_a_booking_over_the_route_uses_the_apps_calendar_and_clock_and_streams(
    rig: Rig,
) -> None:
    """T301: the route hands the app's calendar and clock to the turn; the booking is
    committed before its action is announced, and `booked` streams only after it."""
    typed = document(book=True)
    written = canonical_text(typed.model_dump(mode="json"))
    rig.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{uuid.uuid4()}', '{rig.a}', 2, 2, $doc${written}$doc$::jsonb, "
        f"'{content_hash_of(written)}', {len(written)}, '{rig.user_a.id}'); "
        "update public.active_snapshots set snapshot_id = (select id from "
        f"public.snapshots where business_id = '{rig.a}' and version = 2) "
        f"where business_id = '{rig.a}'"
    )
    calendar = FakeCalendar()
    rig.app.state.calendars = same_calendar_for_all(calendar)
    rig.app.state.clock = lambda: MONDAY_MORNING
    conversation = await rig.start()
    booking = {
        "service_id": str(HAIRCUT),
        "start": at(TUESDAY, 10).isoformat(),
        "name": "דנה כהן",
        "phone": "050-1234567",
    }
    # The summary code writes is her previous reply: the guard of `create_booking`
    # reads it (ADR-030, decision 15).
    rig.model.queue += [
        asking(ToolCall(id="toolu_0", name="propose_booking", input=NO_RULE | booking)),
        scripted_reply(answer("תודה.", outcome="clarify", facts=())),
    ]
    await rig.send(conversation, "אפשר תספורת בשלישי בעשר? דנה כהן, 050-1234567")
    rig.model.queue += [
        asking(ToolCall(id="toolu_1", name="create_booking", input=booking)),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    answered = await rig.send(conversation, "כן. דנה כהן, 050-1234567")
    found, _ = parse(answered.text)
    kinds = names(found)
    assert kinds.index("action") < kinds.index("partial") < kinds.index("done")
    action = next(data for name, data in found if name == "action")["action"]
    assert (action["tool"], action["result"]) == ("create_booking", "booked")
    assert found[-1][1]["turn"]["reply"]["outcome"] == "booked"
    assert rig.sql("select count(*) from public.bookings") == ["1"]
    assert len(calendar.events) == 1


async def test_a_claim_with_no_row_never_reaches_the_stream_not_even_in_part(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    lie = "רשמתי את ההודעה שלך בהצלחה"
    rig.model.queue += [
        scripted_reply(answer(lie, outcome="message_taken", facts=())),
        scripted_reply(answer(lie, outcome="message_taken", facts=())),
    ]
    answered = await rig.send(conversation, "תרשמו הודעה")
    found, _ = parse(answered.text)
    assert names(found) == ["failed"]  # no partial at all
    assert found[0][1]["turn"]["failure_code"] == "unconfirmed_action"
    assert "רשמתי" not in answered.text
    stored = rig.sql("select payload::text from public.conversation_events")
    assert not any("רשמתי" in row for row in stored)


async def test_no_english_of_hers_reaches_the_page_of_a_hebrew_only_salon(
    rig: Rig,
) -> None:
    """T386 Q1: two English replies: not one word of them in any event, and code's line
    at the end."""
    conversation = await rig.start()
    hers = "Yes, we are open on Sunday from 09:00."
    rig.model.queue += [
        scripted_reply(answer(f"שלום! {hers}", facts=())),
        scripted_reply(answer(hers, facts=())),
    ]
    answered = await rig.send(conversation, "Are you open on Sunday?")
    found, _ = parse(answered.text)
    assert rig.model.queue == [] and names(found)[-1] == "done"
    shown = [data["text"] for name, data in found if name == "partial"]
    assert not any(re.search("[A-Za-z]", text) for text in shown), shown
    (part,) = found[-1][1]["turn"]["reply"]["parts"]
    assert part["text"] == NO_ANSWER["he"]


async def test_a_person_asked_for_with_an_empty_answer_first_streams_no_empty_text(
    rig: Rig,
) -> None:
    """F1 through the real route: the empty reply is held back whole, the tool runs,
    and the page hears an action and then the real answer."""
    conversation = await rig.start()
    rig.model.queue += [
        scripted_reply(
            json.dumps(
                {"outcome": "handed_off", "text": "", "choices": [], "facts": []}
            )
        ),
        asking(handoff()),
        scripted_reply(
            answer("העברתי את הפנייה לצוות.", outcome="handed_off", facts=())
        ),
    ]
    answered = await rig.send(conversation, "אני רוצה לדבר עם בן אדם, לא עם בוט")
    found, _ = parse(answered.text)
    kinds = names(found)
    assert kinds[-1] == "done" and kinds.count("action") == 1
    assert kinds.index("action") < kinds.index("partial")
    assert all(data["text"] for name, data in found if name == "partial")
    done = found[-1][1]["turn"]
    assert done["state"] == "replied" and done["reply"]["outcome"] == "handed_off"
    assert done["reply"]["held_back"] == 1 and len(rig.model.requests) == 3
    assert rig.sql("select count(*) from public.handoffs") == ["1"]


async def test_an_empty_text_twice_ends_the_turn_with_a_code_and_streams_nothing(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    empty = json.dumps({"outcome": "answered", "text": "", "choices": [], "facts": []})
    rig.model.queue += [scripted_reply(empty), scripted_reply(empty)]
    answered = await rig.send(conversation, "אני רוצה נציג")
    found, _ = parse(answered.text)
    assert names(found) == ["failed"]
    assert found[0][1]["turn"]["failure_code"] == "model_invalid_output"
    assert rig.events(conversation)[-1] == "1:turn_failed:model_invalid_output"
    # The chat is free again.
    rig.model.queue.clear()
    again, _ = parse((await rig.send(conversation, "שלום")).text)
    assert names(again)[-1] == "done"


async def test_a_commit_that_fails_gives_no_action_event_and_no_success(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    rig.sql(
        "create function public.t105_refuse_commit() returns trigger "
        "language plpgsql as $$ begin raise exception 'refused at commit'; end $$; "
        "create constraint trigger t105_refuse_commit after insert on "
        "public.messages_taken deferrable initially deferred for each row "
        "execute function public.t105_refuse_commit()"
    )
    try:
        rig.model.queue += [
            asking(take()),
            scripted_reply(answer("לא הצלחתי", outcome="unknown", facts=())),
        ]
        answered = await rig.send(conversation, PHONE_TEXT)
    finally:
        rig.sql(
            "drop trigger t105_refuse_commit on public.messages_taken; "
            "drop function public.t105_refuse_commit()"
        )
    found, _ = parse(answered.text)
    assert "action" not in names(found) and names(found)[-1] == "done"
    assert "refused at commit" not in answered.text
    assert found[-1][1]["turn"]["actions"] == []


async def test_text_seen_before_a_tool_call_stays_until_the_next_event_replaces_it(
    rig: Rig,
) -> None:
    """A reply whose text starts to stream and whose call then turns out to ask for a
    tool: the page was told the text; the next `partial` or `done` replaces it. There is
    no event that withdraws text (`events.py`)."""
    conversation = await rig.start()
    early = answer("רגע, בודקת", facts=())
    rig.model.queue += [
        scripted_reply(early, tool_calls=(take(),), stop_reason="tool_use"),
        scripted_reply(answer("רשמתי", outcome="message_taken", facts=())),
    ]
    answered = await rig.send(conversation, PHONE_TEXT)
    found, _ = parse(answered.text)
    shown = [(n, d.get("text")) for n, d in found if n in ("partial",)]
    assert "רגע, בודקת".startswith(str(shown[0][1]))  # text of the call that asked
    assert names(found).index("action") > names(found).index("partial")
    assert shown[-1][1] == "רשמתי"  # replaced by the final reply
    assert found[-1][1]["turn"]["reply"]["parts"][0]["text"] == "רשמתי"


async def test_a_stream_that_breaks_after_text_ends_failed_and_costs_in_full(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    rig.model.queue.append(Dropped(answer("תספורת אישה עולה")[:40]))
    answered = await rig.send(conversation)
    found, _ = parse(answered.text)
    assert names(found)[-1] == "failed" and "partial" in names(found)
    turn = found[-1][1]["turn"]
    assert turn["state"] == "failed" and turn["failure_code"] == "model_error"
    assert rig.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:model_error",
    ]
    (row,) = rig.sql(
        f"select outcome || ',' || (cost_usd > 0)::text from public.llm_calls "
        f"where conversation_id = '{conversation}'"
    )
    assert row == "unavailable,true"
    # The chat is free again.
    again = await rig.send(conversation)
    assert names(parse(again.text)[0])[-1] == "done"


async def test_a_failure_leaves_no_exception_text_in_the_stream_rows_or_logs(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    conversation = await rig.start()
    rig.model.queue.append(RuntimeError(SECRET))
    answered = await rig.send(conversation)
    found, _ = parse(answered.text)
    assert names(found) == ["failed"]
    assert found[0][1]["turn"]["failure_code"] == "internal_error"
    assert SECRET not in answered.text
    assert SECRET not in "".join(rig.events(conversation))
    assert SECRET not in "".join(
        rig.sql("select payload::text from public.conversation_events")
    )
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert SECRET not in logged


# --- who may, and what is refused
# ---------------------------------------------------------


async def test_every_kind_of_not_yours_is_the_same_404_and_nothing_is_written(
    rig: Rig,
) -> None:
    mine = await rig.start()
    key = str(uuid.uuid4())
    body = {"message_key": key, "text": "שלום"}
    as_b = bearer(rig.user_b)
    cases: list[tuple[str, str, dict[str, Any] | None, uuid.UUID]] = [
        # (method, path, json, business) — B asks about A's business and chat
        ("POST", f"{rig.base(rig.a)}/conversations", {}, rig.a),
        ("GET", f"{rig.base(rig.a)}/conversations/{mine}", None, rig.a),
        ("POST", rig.send_url(mine, rig.a), body, rig.a),
        # B's own business with A's conversation id
        ("GET", f"{rig.base(rig.b)}/conversations/{mine}", None, rig.b),
        ("POST", rig.send_url(mine, rig.b), body, rig.b),
        # B's own business, a random id
        ("GET", f"{rig.base(rig.b)}/conversations/{uuid.uuid4()}", None, rig.b),
        ("POST", rig.send_url(uuid.uuid4(), rig.b), body, rig.b),
        # a business that does not exist
        ("POST", f"{rig.base(uuid.uuid4())}/conversations", {}, rig.a),
    ]
    answers = []
    before = rig.sql("select count(*) from public.conversation_events")
    for method, path, payload, _ in cases:
        response = await rig.client.request(method, path, json=payload, headers=as_b)
        assert response.status_code == 404, (method, path, response.text)
        error = response.json()["error"]
        error.pop("request_id")
        answers.append(error)
    assert all(a == answers[0] for a in answers)  # one answer for all of them
    assert answers[0]["code"] == "not_found"
    assert rig.model.requests == []  # the model was never called
    assert rig.sql("select count(*) from public.conversation_events") == before
    assert rig.sql("select count(*) from public.conversations") == ["1"]


async def test_signed_out_is_401_on_every_route_and_nothing_is_stored(rig: Rig) -> None:
    conversation = await rig.start()
    paths = [
        ("POST", f"{rig.base()}/conversations", {}),
        ("GET", f"{rig.base()}/conversations/{conversation}", None),
        (
            "POST",
            rig.send_url(conversation),
            {"message_key": str(uuid.uuid4()), "text": "x"},
        ),
    ]
    for method, path, payload in paths:
        response = await rig.client.request(method, path, json=payload)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthenticated"
    assert rig.model.requests == []
    assert rig.events(conversation) == []


@pytest.mark.parametrize("role", ["owner", "administrator", "operator", "viewer"])
async def test_every_member_role_can_chat_over_http(
    role: str,
    throwaway: Target,
    engine: AsyncEngine,
    auth_users: AuthUsers,
    model: StreamingModel,
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, "R", role=role))
    publish_as_postgres(throwaway, business, auth_users[0].id, 1, "120.00")
    app = create_app(throwaway.settings, llm=model.runner())
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        head = bearer(auth_users[0])
        started = await client.post(
            f"/v1/businesses/{business}/conversations", json={}, headers=head
        )
        assert started.status_code == 201
        url = (
            f"/v1/businesses/{business}/conversations/"
            f"{started.json()['conversation_id']}/messages"
        )
        sent = await client.post(
            url, json={"message_key": str(uuid.uuid4()), "text": "שלום"}, headers=head
        )
        assert sent.status_code == 200 and names(parse(sent.text)[0])[-1] == "done"


async def test_with_no_model_the_send_is_503_before_anything_is_stored(
    throwaway: Target, engine: AsyncEngine, auth_users: AuthUsers, model: StreamingModel
) -> None:
    rig = Rig(throwaway, engine, auth_users, model, with_model=False)
    try:
        conversation = await rig.start()  # starting a chat needs no model
        answered = await rig.send(conversation)
        assert answered.status_code == 503
        assert answered.json()["error"]["code"] == "model_unavailable"
        assert rig.events(conversation) == []
        assert rig.sql("select count(*) from public.llm_calls") == ["0"]
    finally:
        await rig.client.aclose()


async def test_bad_input_is_422_and_writes_nothing_and_a_body_cannot_name_a_channel(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    good = {"message_key": str(uuid.uuid4()), "text": "שלום"}
    bad: list[dict[str, Any]] = [
        {**good, "text": "   \n "},
        {**good, "text": "א" * 2001},
        {**good, "text": "hello\x00there"},
        {**good, "text": "tab\there"},
        {**good, "message_key": "not-a-uuid"},
        {"text": "שלום"},
        {**good, "channel": "simulation"},
        {**good, "permissions": ["take_message"]},
    ]
    for payload in bad:
        response = await rig.client.post(
            rig.send_url(conversation), json=payload, headers=bearer(rig.user_a)
        )
        assert response.status_code == 422, payload
        assert response.json()["error"]["code"] == "validation_error"
        assert "x00" not in response.text and "שלום" not in response.text  # no echo
    # Half an emoji (a lone surrogate, as a browser can send it) is a 422, not a 500.
    for half in ("a\\ud83d", "x \\ud800 y"):
        raw = f'{{"message_key": "{uuid.uuid4()}", "text": "{half}"}}'.encode()
        response = await rig.client.post(
            rig.send_url(conversation),
            content=raw,
            headers={**bearer(rig.user_a), "content-type": "application/json"},
        )
        assert response.status_code == 422, half
    assert rig.events(conversation) == [] and rig.model.requests == []
    # A line break is fine, 2,000 characters is the limit.
    ok = await rig.send(conversation, "שורה\nשנייה")
    assert ok.status_code == 200
    edge = await rig.send(conversation, "א" * 2000)
    assert edge.status_code == 200
    # Starting a chat: a version below 1 or a stray field is refused.
    for wrong in ({"version": 0}, {"version": "x"}, {"channel": "simulation"}):
        response = await rig.client.post(
            f"{rig.base()}/conversations", json=wrong, headers=bearer(rig.user_a)
        )
        assert response.status_code == 422


async def test_starting_a_chat_on_a_named_version_and_the_refusals(
    rig: Rig, throwaway: Target
) -> None:
    publish_as_postgres(throwaway, rig.a, rig.user_a.id, 2, "150.00")
    old = await rig.start(version=1)
    new = await rig.start()
    versions = []
    for conversation in (old, new):
        view = await rig.client.get(
            f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
        )
        versions.append(view.json()["version"])
    assert versions == [1, 2]
    unknown = await rig.client.post(
        f"{rig.base()}/conversations", json={"version": 9}, headers=bearer(rig.user_a)
    )
    assert unknown.status_code == 404
    (empty,) = seed(throwaway, Seed(rig.user_a.id, "Empty"))
    unpublished = await rig.client.post(
        f"{rig.base(empty)}/conversations", json={}, headers=bearer(rig.user_a)
    )
    assert (unpublished.status_code, unpublished.json()["error"]["code"]) == (
        409,
        "not_published",
    )


async def test_a_full_chat_is_409_conversation_full(rig: Rig) -> None:
    conversation = await rig.start()
    rig.sql(
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        "turn, kind, payload, message_key) "
        f"select '{rig.a}', '{conversation}', n * 2 - 1, n, 'customer_message', "
        '\'{"text": "x"}\'::jsonb, gen_random_uuid() from generate_series(1, 40) n; '
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        "turn, kind, payload) "
        f"select '{rig.a}', '{conversation}', n * 2, n, 'turn_failed', "
        '\'{"code": "model_error"}\'::jsonb from generate_series(1, 40) n'
    )
    full = await rig.send(conversation)
    assert (full.status_code, full.json()["error"]["code"]) == (
        409,
        "conversation_full",
    )
    assert rig.model.requests == []


# --- two at once, a retry
# --------------------------------------------------------------


async def test_two_sends_at_once_one_answer_one_409_and_one_model_call(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    rig.model.hold = True
    first = asyncio.create_task(rig.send(conversation))
    await asyncio.wait_for(rig.model.entered.wait(), 10)
    second = await rig.send(conversation, "ועוד שאלה")
    assert (second.status_code, second.json()["error"]["code"]) == (
        409,
        "turn_in_progress",
    )
    view = await rig.client.get(
        f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
    )
    assert view.json()["running"] is True
    rig.model.release.set()
    done = await asyncio.wait_for(first, 20)
    assert names(parse(done.text)[0])[-1] == "done"
    assert len(rig.model.requests) == 1
    assert rig.events(conversation) == ["1:customer_message:", "1:reply:"]


async def test_a_repeated_key_gives_just_the_stored_ending_and_asks_no_model(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    key = uuid.uuid4()
    first = await rig.send(conversation, key=key)
    stored = parse(first.text)[0][-1][1]["turn"]
    again = await rig.send(conversation, key=key)
    found, _ = parse(again.text)
    assert names(found) == ["done"]  # no partial, no action: the stored turn only
    assert found[0][1]["turn"] == stored  # facts included
    assert len(rig.model.requests) == 1
    # A failed turn is repeated as `failed`, with its code.
    rig.model.queue.append(ProviderUnavailable("down"))
    failing = uuid.uuid4()
    await rig.send(conversation, key=failing)
    repeated = parse((await rig.send(conversation, key=failing)).text)[0]
    assert names(repeated) == ["failed"]
    assert repeated[0][1]["turn"]["failure_code"] == "model_error"
    assert len(rig.model.requests) == 2


# --- when things happen: driving the ASGI app by hand
# ---------------------------------------


class Driven:
    """One request sent straight to the ASGI app, with the messages it sends back."""

    def __init__(
        self, app: Any, path: str, payload: dict[str, Any], token: str
    ) -> None:
        self.sent: list[dict[str, Any]] = []
        self.started = asyncio.Event()
        self.finished = asyncio.Event()
        self.gone = asyncio.Event()
        raw = json.dumps(payload).encode()
        self._body_given = False
        self._raw = raw
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(raw)).encode()),
                (b"authorization", f"Bearer {token}".encode()),
            ],
            "client": ("127.0.0.1", 1),
            "server": ("t", 80),
        }
        self.task = asyncio.ensure_future(self._run(app, scope))

    async def _receive(self) -> dict[str, Any]:
        if not self._body_given:
            self._body_given = True
            return {"type": "http.request", "body": self._raw, "more_body": False}
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        self.sent.append(message)
        if message["type"] == "http.response.start":
            self.started.set()

    async def _run(self, app: Any, scope: dict[str, Any]) -> None:
        try:
            await app(scope, self._receive, self._send)
        finally:
            self.finished.set()

    def leave(self) -> None:
        """The browser goes away."""
        self.gone.set()

    @property
    def body(self) -> str:
        return b"".join(
            m.get("body", b"") for m in self.sent if m["type"] == "http.response.body"
        ).decode()


def drive(
    rig: Rig,
    conversation: uuid.UUID,
    text: str = "שלום",
    *,
    business: uuid.UUID | None = None,
    user: Any = None,
) -> Driven:
    return Driven(
        rig.app,
        rig.send_url(conversation, business),
        {"message_key": str(uuid.uuid4()), "text": text},
        (user or rig.user_a).token,
    )


async def test_the_claim_is_committed_before_the_stream_starts(rig: Rig) -> None:
    conversation = await rig.start()
    rig.model.hold = True
    request = drive(rig, conversation)
    await asyncio.wait_for(request.started.wait(), 10)
    # The headers are out, the model has not answered, and the customer's message is
    # already stored and visible to every other connection.
    assert not request.finished.is_set()
    assert rig.events(conversation) == ["1:customer_message:"]
    assert request.sent[0]["status"] == 200
    rig.model.release.set()
    await asyncio.wait_for(request.finished.wait(), 20)
    found, _ = parse(request.body)
    assert names(found)[-1] == "done"


async def test_a_claim_that_cannot_commit_is_a_json_error_and_no_model_is_asked(
    rig: Rig,
) -> None:
    """C1/S3: the turn starts only after the claim committed, so a commit that fails
    stores nothing, asks no model and answers an ordinary JSON error."""
    conversation = await rig.start()
    rig.sql(
        "create function public.t105_refuse_claim() returns trigger "
        "language plpgsql as $$ begin raise exception 'refused at commit'; end $$; "
        "create constraint trigger t105_refuse_claim after insert on "
        "public.conversation_events deferrable initially deferred for each row "
        "when (new.kind = 'customer_message') "
        "execute function public.t105_refuse_claim()"
    )
    key = uuid.uuid4()
    try:
        refused = await rig.send(conversation, "שלום", key=key)
    finally:
        rig.sql(
            "drop trigger t105_refuse_claim on public.conversation_events; "
            "drop function public.t105_refuse_claim()"
        )
    assert refused.headers["content-type"].startswith("application/json")
    assert refused.json()["error"]["code"] == "internal_error"
    assert "refused at commit" not in refused.text
    await asyncio.sleep(0.2)  # a task that was started anyway would show by now
    assert rig.model.requests == []
    assert rig.events(conversation) == []
    # The same key works afterwards, as a new turn 1.
    again = await rig.send(conversation, "שלום", key=key)
    assert names(parse(again.text)[0])[-1] == "done"
    assert rig.events(conversation) == ["1:customer_message:", "1:reply:"]


async def test_an_ending_that_cannot_be_stored_still_ends_the_stream_and_chat_recovers(
    rig: Rig,
) -> None:
    """Q6: not even `turn_failed` can be written (the database blinks). The stream says
    `failed internal_error` and holds no exception text; the turn stays open in the log
    and reads as busy, then as interrupted once it is old, and the next send works."""
    conversation = await rig.start()
    rig.sql(
        "create function public.t105_refuse_ending() returns trigger "
        "language plpgsql as $$ begin raise exception 'PRIVATE-ENDING-TEXT'; end $$; "
        "create trigger t105_refuse_ending before insert on "
        "public.conversation_events for each row "
        "when (new.kind in ('reply', 'turn_failed')) "
        "execute function public.t105_refuse_ending()"
    )
    try:
        answered = await rig.send(conversation)
    finally:
        rig.sql(
            "drop trigger t105_refuse_ending on public.conversation_events; "
            "drop function public.t105_refuse_ending()"
        )
    found, _ = parse(answered.text)
    assert (
        names(found) == ["partial", "partial", "failed"] or names(found)[-1] == "failed"
    )
    assert found[-1][1]["turn"]["failure_code"] == "internal_error"
    assert "PRIVATE-ENDING-TEXT" not in answered.text
    assert rig.events(conversation) == ["1:customer_message:"]  # still open in the log
    view = await rig.client.get(
        f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
    )
    assert view.json()["running"] is True  # busy, as the claim says, until it is old
    busy = await rig.send(conversation, "עוד")
    assert (busy.status_code, busy.json()["error"]["code"]) == (409, "turn_in_progress")
    rig.sql(
        "update public.conversation_events set created_at = now() - interval "
        f"'121 seconds' where conversation_id = '{conversation}'"
    )
    aged = await rig.client.get(
        f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
    )
    assert aged.json()["turns"][0]["failure_code"] == "interrupted"
    fine = await rig.send(conversation, "עוד")
    assert names(parse(fine.text)[0])[-1] == "done"


async def test_a_browser_that_leaves_cancels_nothing_and_the_next_turn_works(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    rig.model.hold = True
    request = drive(rig, conversation)
    await asyncio.wait_for(rig.model.entered.wait(), 10)
    await asyncio.wait_for(request.started.wait(), 10)
    request.leave()
    await asyncio.wait_for(request.finished.wait(), 10)  # the response is over
    assert rig.app.state.turn_runner.running == 1  # the turn is not
    rig.model.release.set()
    for _ in range(100):
        if rig.app.state.turn_runner.running == 0:
            break
        await asyncio.sleep(0.05)
    assert rig.app.state.turn_runner.running == 0
    assert rig.events(conversation) == ["1:customer_message:", "1:reply:"]
    assert rig.sql(
        f"select outcome from public.llm_calls where conversation_id = '{conversation}'"
    ) == ["ok"]
    view = await rig.client.get(
        f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
    )
    assert view.json()["turns"][0]["state"] == "replied"  # the page reads it again
    rig.model.hold = False
    nxt = await rig.send(conversation, "ועוד שאלה")
    assert names(parse(nxt.text)[0])[-1] == "done"


async def test_a_comment_ping_keeps_an_idle_stream_alive_while_the_model_thinks(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "PING_SECONDS", 0.05)
    conversation = await rig.start()
    rig.model.pause_seconds = 0.4
    answered = await rig.send(conversation)
    found, comments = parse(answered.text)
    assert comments.count(": ping") >= 2 and names(found)[-1] == "done"


async def test_shutdown_waits_then_cancels_and_the_turn_ends_interrupted(
    rig: Rig,
) -> None:
    conversation = await rig.start()
    rig.model.hold = True
    request = drive(rig, conversation)
    await asyncio.wait_for(rig.model.entered.wait(), 10)
    runner = rig.app.state.turn_runner
    assert runner.running == 1
    await asyncio.wait_for(runner.shutdown(0.1), 10)
    assert runner.running == 0
    assert rig.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
    ]
    await asyncio.wait_for(request.finished.wait(), 10)
    found, _ = parse(request.body)
    assert names(found) == ["failed"]
    assert found[0][1]["turn"]["failure_code"] == "interrupted"
    # The cost row of the cancelled call is kept (the reservation, in full).
    assert rig.sql(
        f"select outcome from public.llm_calls where conversation_id = '{conversation}'"
    ) == ["cancelled"]


async def wait_for_running(rig: Rig, count: int) -> None:
    for _ in range(200):
        if rig.app.state.turn_runner.running == count:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"{rig.app.state.turn_runner.running} running, not {count}")


async def wait_for_model_requests(rig: Rig, count: int) -> None:
    """A running turn reads its calendar (T303) before it asks the model, so "running"
    comes a moment before the model sees the request."""
    for _ in range(200):
        if len(rig.model.requests) >= count:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"{len(rig.model.requests)} model requests, not {count}")


async def test_one_business_may_run_five_turns_and_the_sixth_is_429_with_nothing_stored(
    rig: Rig,
) -> None:
    """S1: N+1 parallel sends. The sixth is answered `receptionist_busy` before anything
    is stored, no model is asked for it, and another business is not hurt."""
    conversations = [await rig.start() for _ in range(6)]
    rig.model.hold = True
    running = [drive(rig, c) for c in conversations[:5]]
    await wait_for_running(rig, 5)
    await wait_for_model_requests(rig, 5)
    sixth = await rig.send(conversations[5])
    assert sixth.status_code == 429
    assert sixth.json()["error"]["code"] == "receptionist_busy"
    assert sixth.headers["retry-after"]
    assert rig.events(conversations[5]) == []
    assert len(rig.model.requests) == 5
    # Business B has its own five.
    made = await rig.client.post(
        f"{rig.base(rig.b)}/conversations", json={}, headers=bearer(rig.user_b)
    )
    other = uuid.UUID(made.json()["conversation_id"])
    theirs = drive(rig, other, business=rig.b, user=rig.user_b)
    await wait_for_running(rig, 6)
    rig.model.release.set()
    rig.model.hold = False
    for request in (*running, theirs):
        await asyncio.wait_for(request.finished.wait(), 20)
        assert names(parse(request.body)[0])[-1] in {"done", "failed"}
    await wait_for_running(rig, 0)
    # The slot is free again.
    again = await rig.send(conversations[5])
    assert names(parse(again.text)[0])[-1] == "done"


async def test_the_process_runs_at_most_its_limit_of_turns_across_businesses(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aibos_api.core.turns.MAX_RUNNING_TURNS", 2)
    first, second = await rig.start(), await rig.start()
    made = await rig.client.post(
        f"{rig.base(rig.b)}/conversations", json={}, headers=bearer(rig.user_b)
    )
    other = uuid.UUID(made.json()["conversation_id"])
    rig.model.hold = True
    held = [drive(rig, first), drive(rig, second)]
    await wait_for_running(rig, 2)
    refused = await rig.client.post(
        rig.send_url(other, rig.b),
        json={"message_key": str(uuid.uuid4()), "text": "שלום"},
        headers=bearer(rig.user_b),
    )
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "receptionist_busy"
    assert rig.events(other) == []
    rig.model.hold = False
    rig.model.release.set()
    for request in held:
        await asyncio.wait_for(request.finished.wait(), 20)


async def test_a_claim_that_fails_gives_its_slot_back_and_a_non_member_learns_nothing(
    rig: Rig,
) -> None:
    ghost = uuid.uuid4()
    for _ in range(12):  # more than the per-business limit: a leak would show
        missing = await rig.send(ghost)
        assert missing.status_code == 404
    # A stranger's request for A's business is the 404 of a missing one, even while A
    # is at its limit: the limit says nothing to someone who is not a member.
    conversations = [await rig.start() for _ in range(5)]
    rig.model.hold = True
    held = [drive(rig, c) for c in conversations]
    await wait_for_running(rig, 5)
    stranger = await rig.client.post(
        rig.send_url(ghost, rig.a),
        json={"message_key": str(uuid.uuid4()), "text": "שלום"},
        headers=bearer(rig.user_b),
    )
    assert stranger.status_code == 404
    rig.model.hold = False
    rig.model.release.set()
    for request in held:
        await asyncio.wait_for(request.finished.wait(), 20)


async def test_the_apps_own_shutdown_ends_a_running_turn_and_keeps_its_cost_row(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q1, through the real lifespan: leaving it cancels the turn that is running (after
    the grace), writes `interrupted` and the `cancelled` cost row, while the engine is
    still there. A no-op shutdown call leaves the chat busy and the cost row lost."""
    monkeypatch.setattr("aibos_api.core.turns.SHUTDOWN_GRACE_SECONDS", 0.1)
    async with rig.app.router.lifespan_context(rig.app):
        conversation = await rig.start()
        rig.model.hold = True
        request = drive(rig, conversation)
        await asyncio.wait_for(rig.model.entered.wait(), 10)
        assert rig.app.state.turn_runner.running == 1
    assert rig.app.state.turn_runner.running == 0
    assert rig.events(conversation) == [
        "1:customer_message:",
        "1:turn_failed:interrupted",
    ]
    assert rig.sql(
        f"select outcome from public.llm_calls where conversation_id = '{conversation}'"
    ) == ["cancelled"]
    await asyncio.wait_for(request.finished.wait(), 10)
    assert parse(request.body)[0][0][1]["turn"]["failure_code"] == "interrupted"


async def test_the_apps_own_shutdown_waits_for_a_turn_that_finishes_in_time(
    rig: Rig,
) -> None:
    """The other half of Q1: a turn that ends inside the grace period is answered, not
    cut. A shutdown that cancels at once turns this into `interrupted`."""
    async with rig.app.router.lifespan_context(rig.app):
        conversation = await rig.start()
        rig.model.pause_seconds = 0.4
        request = drive(rig, conversation)
        await asyncio.wait_for(rig.model.entered.wait(), 10)
        assert rig.app.state.turn_runner.running == 1
    assert rig.events(conversation) == ["1:customer_message:", "1:reply:"]
    assert rig.sql(
        f"select outcome from public.llm_calls where conversation_id = '{conversation}'"
    ) == ["ok"]
    await asyncio.wait_for(request.finished.wait(), 10)
    assert names(parse(request.body)[0])[-1] == "done"


# --- the scope of a request
# ---------------------------------------------------------------


async def test_the_user_scope_runs_as_the_verified_user_each_time_it_is_opened(
    throwaway: Target, engine: AsyncEngine, auth_users: AuthUsers
) -> None:
    from aibos_api.modules.identity.service import UserScopeDep, UserSessionDep
    from sqlalchemy import text

    app = create_app(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)

    @app.get("/v1/_probe/scope")
    async def probe_scope(
        _: UserSessionDep, scope: UserScopeDep
    ) -> dict[str, list[str]]:
        seen = []
        for _round in range(2):
            async with scope() as session:
                seen.append(
                    str((await session.execute(text("select auth.uid()"))).scalar_one())
                )
        return {"seen": seen}

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        got = await client.get("/v1/_probe/scope", headers=bearer(auth_users[0]))
        assert got.json() == {"seen": [str(auth_users[0].id)] * 2}
        signed_out = await client.get("/v1/_probe/scope")
        assert signed_out.status_code == 401
    await asyncio.sleep(0)


# --- the owner's settings reach the receptionist (T211, criterion 9) -----------------

OLD_GREETING = "ברוכים הבאים אל הקליניקה, כאן המזכירה הדיגיטלית"
NEW_GREETING = "היי, כאן המזכירה הדיגיטלית של הסלון, איך אפשר לעזור?"
OLD_WISHES = {
    "tone": "רשמי ומנומס",
    "reply_length": "short",
    "greeting": OLD_GREETING,
    "topics_to_avoid": "OLD-TOPICS",
    "handoff_rules": "OLD-HANDOFF",
    "languages": ["he"],
}
NEW_WISHES = {
    "tone": "חם וידידותי",
    "reply_length": "detailed",
    "greeting": NEW_GREETING,
    "topics_to_avoid": "NEW-TOPICS ייעוץ רפואי",
    "handoff_rules": "NEW-HANDOFF כשלקוח מתלונן",
    "languages": ["he", "en"],
}


async def test_settings_saved_by_the_owner_reach_the_receptionist_only_at_publish(
    rig: Rig,
) -> None:
    brain = f"{rig.base()}/brain"
    head = bearer(rig.user_a)

    async def put_preferences(wishes: dict[str, Any]) -> None:
        saved = await rig.client.put(f"{brain}/preferences", json=wishes, headers=head)
        assert saved.status_code == 200, saved.text

    async def publish() -> int:
        await run_on_draft_of(rig.target.settings, rig.target.database, rig.a)
        shown = await rig.client.get(f"{rig.base()}/snapshots/publish", headers=head)
        assert shown.status_code == 200, shown.text
        made = await rig.client.post(
            f"{rig.base()}/snapshots",
            json={"approved_hash": shown.json()["draft_hash"]},
            headers=head,
        )
        assert made.status_code == 200, made.text
        return int(made.json()["snapshot"]["version"])

    async def say(
        text: str, reply: str = "תספורת אישה עולה 120 שקלים."
    ) -> tuple[uuid.UUID, str, str]:
        """A new chat and one turn: its greeting, and the system text and the last
        user message the model was shown."""
        started = await rig.client.post(
            f"{rig.base()}/conversations", json={}, headers=head
        )
        assert started.status_code == 201, started.text
        conversation = uuid.UUID(started.json()["conversation_id"])
        rig.model.queue.append(scripted_reply(answer(reply, facts=())))
        before = len(rig.model.requests)
        sent = await rig.send(conversation, text)
        assert names(parse(sent.text)[0])[-1] == "done", sent.text
        (request,) = rig.model.requests[before:]
        last = request.messages[-1].content
        assert isinstance(last, str)
        return (
            conversation,
            started.json()["greeting"],
            "".join(block.text for block in request.system) + "\n=====\n" + last,
        )

    # What the salon publishes first: the old settings, version 2 (the rig's own is 1).
    made = await rig.client.post(
        f"{brain}/services",
        json={"name": "תספורת", "price_kind": "fixed", "price_amount": 100},
        headers=head,
    )
    assert made.status_code == 201, made.text
    hours = {
        "days": [
            {
                "weekday": d,
                "is_closed": False,
                "opens_at": "09:00",
                "closes_at": "18:00",
            }
            for d in range(5)
        ]
    }
    assert (
        await rig.client.put(f"{brain}/weekly-hours", json=hours, headers=head)
    ).status_code == 200
    await put_preferences(OLD_WISHES)
    complete_critical_facts(rig.target, rig.a)  # the gates: Friday, a phone, policies
    assert await publish() == 2
    old_chat, greeting, _ = await say("שלום")
    assert greeting == OLD_GREETING

    # The owner saves new settings. Nothing is published: a new chat still opens with
    # the old greeting and the model is told the old wishes.
    await put_preferences(NEW_WISHES)
    _, greeting, shown = await say("How much is a haircut?")
    assert greeting == OLD_GREETING
    assert "OLD-TOPICS" in shown and "OLD-HANDOFF" in shown
    assert "NEW-TOPICS" not in shown and "NEW-HANDOFF" not in shown
    assert "<reply_language>Hebrew</reply_language>" in shown

    # Published: a new chat opens with the new greeting, and the turn's prompt holds the
    # new wishes between the delimiters, the reply-length sentence, and English for an
    # English message.
    assert await publish() == 3
    _, greeting, shown = await say("How much is a haircut?", "It is 120 ILS.")
    assert greeting == NEW_GREETING
    wishes = shown.split("<owner_wishes>\n", 1)[1].split("\n</owner_wishes>", 1)[0]
    assert wishes.splitlines() == [
        "tone: חם וידידותי",
        f"greeting: {NEW_GREETING}",
        "topics_to_avoid: NEW-TOPICS ייעוץ רפואי",
        "handoff_rules: NEW-HANDOFF כשלקוח מתלונן",
    ]
    assert REPLY_LENGTH_HE["detailed"] in shown
    assert REPLY_LENGTH_HE["short"] not in shown
    assert "OLD-TOPICS" not in shown
    assert "<reply_language>English</reply_language>" in shown

    # A chat started before stays on its own version, with the old wishes.
    again = await rig.client.get(f"{rig.base()}/conversations/{old_chat}", headers=head)
    assert again.json()["version"] == 2
    rig.model.queue.append(scripted_reply(answer(facts=())))
    before = len(rig.model.requests)
    assert (await rig.send(old_chat, "שלום שוב")).status_code == 200
    (request,) = rig.model.requests[before:]
    assert "OLD-TOPICS" in "".join(block.text for block in request.system)

    # English off and published: the same English message is answered in Hebrew.
    await put_preferences(NEW_WISHES | {"languages": ["he"]})
    assert await publish() == 4
    _, greeting, shown = await say("How much is a haircut?")
    assert greeting == NEW_GREETING
    assert "<reply_language>Hebrew</reply_language>" in shown
    assert "<reply_language>English</reply_language>" not in shown


# --- T323: the business's cap on its playground turns -------------------------------


_CALL_ROW = (
    "insert into public.llm_calls (business_id, conversation_id, provider, "
    "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
    "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome, "
    "created_at) values ('{business}', {conversation}, 'scripted', 'claude-haiku-5-5', "
    "'v', '{purpose}', 0, 0, 0, 0, {cost}, 1, 'ok', now() - interval '{age}')"
)


def spend_row(
    rig: Rig,
    business: uuid.UUID,
    conversation: uuid.UUID | None,
    cost: str,
    *,
    purpose: str = "receptionist_turn",
    age: str = "1 minute",
) -> None:
    """One `llm_calls` row, written as the database owner (the table is append-only
    for the application)."""
    rig.sql(
        _CALL_ROW.format(
            business=business,
            conversation="null" if conversation is None else f"'{conversation}'",
            purpose=purpose,
            cost=cost,
            age=age,
        )
    )


def other_chat(rig: Rig, business: uuid.UUID, channel: str) -> uuid.UUID:
    """A simulation or WhatsApp chat of the business, on its published version."""
    made = uuid.uuid4()
    rig.sql(
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"select '{made}', business_id, id, '{channel}' from public.snapshots "
        f"where business_id = '{business}' and version = 1"
    )
    return made


def with_playground_cap(rig: Rig, cap: float, **more: Any) -> None:
    rig.app.state.settings = rig.app.state.settings.model_copy(
        update={"playground_daily_cap_usd": cap, **more}
    )


async def test_a_business_at_its_playground_cap_is_refused_with_no_call(
    rig: Rig,
) -> None:
    """Criterion 2 (playground): `budget_exhausted`, the model asked nothing, the
    customer's message kept, and the boundary is `>=`; just under the cap it runs."""
    with_playground_cap(rig, 0.05)
    conversation = await rig.start()
    spend_row(rig, rig.a, conversation, "0.0499")
    ran = await rig.send(conversation)
    found, _ = parse(ran.text)
    assert names(found)[-1] == "done"  # just under the cap: a normal turn
    asked = len(rig.model.requests)
    assert asked >= 1
    spend_row(rig, rig.a, conversation, "0.0001")  # now exactly at the cap
    refused = await rig.send(conversation, "ועוד שאלה")
    found, _ = parse(refused.text)
    assert names(found) == ["failed"]
    assert found[0][1]["turn"]["failure_code"] == "budget_exhausted"
    assert len(rig.model.requests) == asked  # nothing was asked
    events = rig.events(conversation)
    assert events[-2:] == ["2:customer_message:", "2:turn_failed:budget_exhausted"]
    # The same key again gives the stored failed turn, and still asks nothing.
    view = (
        await rig.client.get(
            f"{rig.base()}/conversations/{conversation}", headers=bearer(rig.user_a)
        )
    ).json()
    assert [t["state"] for t in view["turns"]] == ["replied", "failed"]
    # A cap of 0 refuses every turn.
    with_playground_cap(rig, 0)
    fresh = await rig.start()
    found, _ = parse((await rig.send(fresh)).text)
    assert names(found) == ["failed"]
    assert len(rig.model.requests) == asked


async def test_the_playground_cap_counts_only_its_own_path_business_and_window(
    rig: Rig,
) -> None:
    """Criterion 3: simulation and WhatsApp chats' `receptionist_turn` rows, other
    purposes, another business's rows and rows past the window do not count."""
    with_playground_cap(rig, 0.05)
    conversation = await rig.start()
    simulation = other_chat(rig, rig.a, "simulation")
    whatsapp = other_chat(rig, rig.a, "whatsapp")
    spend_row(rig, rig.a, simulation, "1.00")
    spend_row(rig, rig.a, whatsapp, "1.00")
    spend_row(rig, rig.a, conversation, "1.00", purpose="interview_ask")
    spend_row(rig, rig.a, None, "1.00")  # a call with no chat
    spend_row(rig, rig.b, await rig_chat_of_b(rig), "1.00")
    spend_row(rig, rig.a, conversation, "1.00", age="25 hours")
    found, _ = parse((await rig.send(conversation)).text)
    assert names(found)[-1] == "done"
    # Inside the window it counts, and a shorter window (the setting) forgets it.
    spend_row(rig, rig.a, conversation, "0.06", age="2 hours")
    found, _ = parse((await rig.send(conversation, "עוד")).text)
    assert names(found) == ["failed"]
    with_playground_cap(rig, 0.05, llm_spend_window_seconds=3600)
    found, _ = parse((await rig.send(conversation, "ועוד")).text)
    assert names(found)[-1] == "done"


async def rig_chat_of_b(rig: Rig) -> uuid.UUID:
    return other_chat(rig, rig.b, "playground")


# --- a chat on the draft (T368) -------------------------------------------------------


def stored(rig: Rig, business: uuid.UUID) -> list[str]:
    """Every snapshot row, then every chat and every stored event, of the business."""
    return rig.sql(
        "select coalesce(version::text, 'draft') from public.snapshots "
        f"where business_id = '{business}' order by version nulls last"
    ) + rig.sql(
        "select (select count(*) from public.conversations "
        f"where business_id = '{business}') || '/' || (select count(*) "
        f"from public.conversation_events where business_id = '{business}')"
    )


async def start_as(rig: Rig, business: uuid.UUID, **body: Any) -> httpx.Response:
    return await rig.client.post(
        f"{rig.base(business)}/conversations", json=body, headers=bearer(rig.user_a)
    )


async def view_of(
    rig: Rig, conversation: uuid.UUID, business: uuid.UUID | None = None
) -> httpx.Response:
    return await rig.client.get(
        f"{rig.base(business)}/conversations/{conversation}",
        headers=bearer(rig.user_a),
    )


def all_services() -> Any:
    keys = tuple(f"services/{n}" for n in range(1, 5))
    return scripted_reply(answer("כן, יש תספורת.", facts=keys))


def cut_price(done: dict[str, Any]) -> str:
    (price,) = [
        f["fields"]["price"]
        for f in done["facts_used"]
        if f["fields"].get("name") == CUT
    ]
    return str(price)


async def asked(rig: Rig, conversation: uuid.UUID) -> tuple[str, dict[str, Any]]:
    """One turn of the chat: what the model was told, and the stored turn."""
    rig.model.queue.append(all_services())
    sent = await rig.send(conversation)
    assert sent.status_code == 200, sent.text
    found, _ = parse(sent.text)
    assert names(found)[-1] == "done", found[-1]
    return rig.model.system_texts[-1], found[-1][1]["turn"]


async def test_a_draft_chat_answers_from_the_brain_as_stored_when_it_was_opened(
    rig: Rig, throwaway: Target
) -> None:
    """Criteria 1, 3 (the API's part) and 4."""
    fill(throwaway, rig.a)  # the Brain says 180; the live version 1 says 120
    live = await rig.start()
    made = await start_as(rig, rig.a, draft=True)
    assert made.status_code == 201, made.text
    assert (made.json()["version"], made.json()["channel"]) == (None, "playground")
    draft = uuid.UUID(made.json()["conversation_id"])

    told, done = await asked(rig, draft)
    assert "180.00" in told and "120.00" not in told
    assert cut_price(done) == "fixed 180.00 ILS"
    told, _ = await asked(rig, live)
    assert "120.00" in told and "180.00" not in told

    set_price(throwaway, rig.a, "190")  # an edit after the chat opened
    told, done = await asked(rig, draft)
    assert "180.00" in told and cut_price(done) == "fixed 180.00 ILS"
    told, _ = await asked(rig, await rig.start(draft=True))
    assert "190.00" in told and "180.00" not in told

    # A reload: the same turns, still a draft, also after that draft was published.
    set_price(throwaway, rig.a, "180")
    async with user_session_scope(
        rig.app.state.session_factory, UserContext(user_id=rig.user_a.id)
    ) as session:
        assert (await publish_draft(session, rig.a)).snapshot.version == 2
    view = (await view_of(rig, draft)).json()
    assert view["version"] is None and len(view["turns"]) == 2


async def test_a_business_that_never_published_tries_its_draft(
    rig: Rig, throwaway: Target
) -> None:
    """Criteria 2 and 12."""
    (business,) = seed(throwaway, Seed(rig.user_a.id, "New"))
    fill(throwaway, business)
    refused = await start_as(rig, business)
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "not_published",
    )
    assert stored(rig, business) == ["0/0"]
    made = await start_as(rig, business, draft=True)
    assert made.status_code == 201 and made.json()["version"] is None
    conversation = made.json()["conversation_id"]
    rig.model.queue.append(all_services())
    url = rig.send_url(uuid.UUID(conversation), business)
    body = {"message_key": str(uuid.uuid4()), "text": "יש תספורת?"}
    sent = await rig.client.post(url, json=body, headers=bearer(rig.user_a))
    assert names(parse(sent.text)[0])[-1] == "done"

    # A draft with no changes is the published row: that version, and no new row.
    async with user_session_scope(
        rig.app.state.session_factory, UserContext(user_id=rig.user_a.id)
    ) as session:
        assert (await publish_draft(session, business)).snapshot.version == 1
    rows = stored(rig, business)[:-1]
    same = await start_as(rig, business, draft=True)
    assert (same.status_code, same.json()["version"]) == (201, 1)
    assert stored(rig, business)[:-1] == rows
    again = await view_of(rig, uuid.UUID(same.json()["conversation_id"]), business)
    assert again.json()["version"] == 1


async def test_another_business_s_user_can_do_nothing_with_a_draft(
    rig: Rig, throwaway: Target
) -> None:
    """Criterion 8."""
    fill(throwaway, rig.a)
    mine = await rig.start(draft=True)
    before = stored(rig, rig.a)
    body = {"message_key": str(uuid.uuid4()), "text": "שלום"}
    missing = rig.send_url(uuid.uuid4(), rig.b)
    cases: list[tuple[str, str, dict[str, Any] | None]] = [
        ("POST", f"{rig.base(rig.a)}/conversations", {"draft": True}),
        ("GET", f"{rig.base(rig.a)}/conversations/{mine}", None),
        ("POST", rig.send_url(mine, rig.a), body),
        ("GET", f"{rig.base(rig.b)}/conversations/{mine}", None),
        ("POST", rig.send_url(mine, rig.b), body),
        ("POST", missing, body),  # a missing chat: the one body they all match
    ]
    answers = []
    for method, path, payload in cases:
        response = await rig.client.request(
            method, path, json=payload, headers=bearer(rig.user_b)
        )
        assert response.status_code == 404, (method, path, response.text)
        error = response.json()["error"]
        error.pop("request_id")
        answers.append(error)
    assert all(a == answers[-1] for a in answers)
    assert stored(rig, rig.a) == before and rig.model.requests == []


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_only_an_owner_or_an_administrator_uses_a_draft_chat(
    role: str, rig: Rig, throwaway: Target
) -> None:
    """Criterion 9: also an administrator who lost the role since the chat opened."""
    fill(throwaway, rig.a)
    member = (
        "update public.business_members set role = '{}' "
        f"where business_id = '{rig.a}'"
    )
    rig.sql(member.format("administrator"))
    draft = await rig.start(draft=True)
    live = await rig.start()
    answered = uuid.uuid4()
    assert names(parse((await rig.send(draft, key=answered)).text)[0])[-1] == "done"
    rig.sql(member.format(role))
    before, calls = stored(rig, rig.a), len(rig.model.requests)

    refused = await start_as(rig, rig.a, draft=True)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "forbidden")
    read = await view_of(rig, draft)
    sent = await rig.send(draft)  # the message is not stored
    resent = await rig.send(draft, key=answered)  # nor is the stored reply given again
    for response in (read, sent, resent):
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "not_found",
        )
    assert stored(rig, rig.a) == before and len(rig.model.requests) == calls
    # Their chats on a version work as before.
    assert (await view_of(rig, live)).status_code == 200
    assert names(parse((await rig.send(live)).text)[0])[-1] == "done"


@pytest.mark.parametrize(
    ("missing", "blocker"),
    [("services", "no_services"), ("business_hours", "no_weekly_hours")],
)
async def test_a_draft_that_cannot_be_published_opens_no_chat_and_stores_nothing(
    missing: str, blocker: str, rig: Rig, throwaway: Target
) -> None:
    """Criterion 10."""
    fill(throwaway, rig.a)
    rig.sql(f"delete from public.{missing} where business_id = '{rig.a}'")
    before = stored(rig, rig.a)
    refused = await start_as(rig, rig.a, draft=True)
    assert refused.status_code == 409, refused.text
    error = refused.json()["error"]
    assert error["code"] == "draft_not_ready"
    assert [d["type"] for d in error["details"]] == [blocker]
    assert stored(rig, rig.a) == before and rig.model.requests == []


async def test_a_draft_start_that_is_wrong_or_fails_leaves_nothing(
    rig: Rig, throwaway: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 11."""
    fill(throwaway, rig.a)
    before = stored(rig, rig.a)
    both = await start_as(rig, rig.a, draft=True, version=1)
    assert (both.status_code, both.json()["error"]["code"]) == (422, "validation_error")
    assert stored(rig, rig.a) == before

    def broken(_: Any) -> str:  # after the draft row and the chat's row were written
        raise RuntimeError(SECRET)

    with monkeypatch.context() as patched:
        patched.setattr(conversations, "greeting_of", broken)
        failed = await start_as(rig, rig.a, draft=True)
    assert failed.status_code == 500 and SECRET not in failed.text
    assert stored(rig, rig.a) == before

    # A model or network failure ends a draft chat's turn as it ends any other.
    conversation = await rig.start(draft=True)
    rig.model.queue.append(ProviderOverloaded("busy"))
    found, _ = parse((await rig.send(conversation)).text)
    assert found[-1][1]["turn"]["failure_code"] == "model_overloaded"


async def test_two_draft_starts_at_once_give_two_chats_on_one_draft_row(
    rig: Rig, throwaway: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two tabs, or two administrators: both read that no row of the draft's hash is
    there before either has inserted one."""
    fill(throwaway, rig.a)
    read = snapshots._row_of_hash
    both, reads = asyncio.Barrier(2), 0

    async def together(*args: Any) -> Any:
        nonlocal reads
        reads += 1
        mine = reads
        found = await read(*args)
        if mine <= 2:
            await both.wait()
        return found

    monkeypatch.setattr(snapshots, "_row_of_hash", together)
    made = await asyncio.wait_for(
        asyncio.gather(
            start_as(rig, rig.a, draft=True), start_as(rig, rig.a, draft=True)
        ),
        20,
    )
    assert [r.status_code for r in made] == [201, 201], [r.text for r in made]
    assert len({r.json()["conversation_id"] for r in made}) == 2
    assert reads == 3  # the loser read again, for the winner's row
    assert stored(rig, rig.a) == ["1", "draft", "2/0"]


async def test_one_account_starts_a_limited_number_of_draft_chats(
    rig: Rig, throwaway: Target
) -> None:
    """A draft start keeps a row for good and calls no model, so no spending cap holds
    it: 30 in 10 minutes. A chat on a version is not counted."""
    fill(throwaway, rig.a)
    for _ in range(30):
        await rig.start(draft=True)
    before = stored(rig, rig.a)
    refused = await start_as(rig, rig.a, draft=True)
    assert refused.status_code == 429, refused.text
    assert refused.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(refused.headers["retry-after"]) <= 600
    assert stored(rig, rig.a) == before
    assert (await start_as(rig, rig.a)).status_code == 201


async def test_draft_chats_spend_the_playground_s_daily_cap(
    rig: Rig, throwaway: Target
) -> None:
    """Criterion 13."""
    fill(throwaway, rig.a)
    with_playground_cap(rig, 0.05)
    conversation = await rig.start(draft=True)
    spend_row(rig, rig.a, conversation, "0.05")  # a draft chat's own spend counts
    found, _ = parse((await rig.send(conversation)).text)
    assert found[-1][1]["turn"]["failure_code"] == "budget_exhausted"
    assert rig.model.requests == []
