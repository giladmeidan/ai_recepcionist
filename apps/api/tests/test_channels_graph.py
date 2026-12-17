"""The Graph adapter and the fake Graph (T318 step 3, ADR-031 decisions 1 and 4), on
`httpx.MockTransport`: no network, no database. What each message becomes on the wire,
what each answer of Meta means for the at-most-once send, and that the token never
leaves through an exception, a log line or an address. The worker's use of it is
`tests/integration/test_whatsapp_graph.py`."""

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from aibos_api.modules.channels import (
    ButtonsMessage,
    Choice,
    ListMessage,
    MessagingCode,
    MessagingError,
    TextMessage,
)
from aibos_api.modules.channels.fake_graph import FakeGraph
from aibos_api.modules.channels.graph import (
    GRAPH_HOST,
    REFUSED_CODES,
    UNKNOWN_CODES,
    GraphMessaging,
    TokenSource,
    outcome_of,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

NUMBER = "104000000000001"
TOKEN = "EAAB-token-sentinel-0123456789"
BSUID = "IL.13491208655302741918"
PHONE = "+972501234567"


def source(token: str | None = TOKEN) -> TokenSource:
    async def open_() -> SecretStr | None:
        return None if token is None else SecretStr(token)

    return open_


def world(
    *, token: str | None = TOKEN, send_seconds: float = 5.0, version: str = "v25.0"
) -> tuple[FakeGraph, GraphMessaging]:
    graph = FakeGraph(version=version)
    graph.add_number(NUMBER, TOKEN)
    port = GraphMessaging(
        graph.client(),
        version=version,
        send_seconds=send_seconds,
        connect_seconds=1.0,
        app_secret="app-secret",
        token_source=source(token),
    )
    return graph, port


def choices(count: int) -> tuple[Choice, ...]:
    return tuple(Choice(f"slot-{n}", f"יום ד׳ 1{n}:00") for n in range(count))


# --- what goes on the wire ---------------------------------------------------------


async def test_a_text_goes_to_the_phone_when_the_contact_has_a_verified_one() -> None:
    graph, port = world()
    sent = await port.send_text(NUMBER, BSUID, TextMessage("שלום"), phone=PHONE)
    (one,) = graph.sent
    assert sent.provider_message_id == one.message_id
    assert (one.number_id, one.bearer) == (NUMBER, TOKEN)
    assert (one.to, one.recipient) == (PHONE, None)
    assert one.body == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": PHONE,
        "type": "text",
        "text": {"body": "שלום"},
    }
    assert graph.problems == []


async def test_a_text_goes_to_the_user_id_as_recipient_only_without_a_phone() -> None:
    graph, port = world()
    await port.send_text(NUMBER, BSUID, TextMessage("שלום"))
    (one,) = graph.sent
    assert (one.to, one.recipient) == (None, BSUID)
    assert "to" not in one.body and one.body["recipient"] == BSUID
    assert graph.problems == []


async def test_buttons_go_as_an_interactive_reply_button_message() -> None:
    graph, port = world()
    message = ButtonsMessage("לאשר?", (Choice("yes", "כן"), Choice("no", "לא")))
    await port.send_buttons(NUMBER, BSUID, message, phone=PHONE)
    assert graph.sent[0].body["interactive"] == {
        "type": "button",
        "body": {"text": "לאשר?"},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": "yes", "title": "כן"}},
                {"type": "reply", "reply": {"id": "no", "title": "לא"}},
            ]
        },
    }
    assert graph.problems == []


@pytest.mark.parametrize("rows", [1, 4])
async def test_a_list_always_carries_a_section_title_even_with_one_section(
    rows: int,
) -> None:
    graph, port = world()
    message = ListMessage("בחרי שעה", "בחירת שעה", choices(rows))
    await port.send_list(NUMBER, BSUID, message, phone=PHONE)
    (section,) = graph.sent[0].body["interactive"]["action"]["sections"]
    assert section["title"] == "בחירת שעה" and 1 <= len(section["title"]) <= 24
    assert [r["id"] for r in section["rows"]] == [f"slot-{n}" for n in range(rows)]
    assert graph.problems == []


async def test_the_fake_refuses_a_list_without_a_section_title() -> None:
    """The fake is as strict as Meta's page: what the adapter must never send."""
    graph, _ = world()
    body = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": PHONE,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "x"},
            "action": {
                "button": "בחירה",
                "sections": [{"rows": [{"id": "a", "title": "b"}]}],
            },
        },
    }
    answer = await graph.client().post(
        f"{GRAPH_HOST}/v25.0/{NUMBER}/messages",
        json=body,
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert answer.status_code == 400 and answer.json()["error"]["code"] == 100
    assert graph.problems == ["list.section.title"]


async def test_a_message_over_the_channels_limits_is_refused_before_any_call() -> None:
    graph, port = world()
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x" * 5000))
    assert caught.value.code is MessagingCode.BAD_REQUEST
    assert graph.calls == []


# --- the address -------------------------------------------------------------------


async def test_the_address_is_the_fixed_host_the_version_setting_and_the_number() -> (
    None
):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    port = GraphMessaging(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False),
        version="v26.0",
        send_seconds=5,
        connect_seconds=1,
        app_secret="s",
        token_source=source(),
    )
    await port.send_text(NUMBER, BSUID, TextMessage("x"), phone=PHONE)
    (request,) = seen
    assert str(request.url) == f"https://graph.facebook.com/v26.0/{NUMBER}/messages"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.url.query == b"" and TOKEN not in str(request.url)


@pytest.mark.parametrize(
    "account", ["../../x", "104/../9", "104000000000001?x=1", "", "abc", "1 2"]
)
async def test_a_number_id_that_is_not_digits_never_joins_the_address(
    account: str,
) -> None:
    graph, port = world()
    with pytest.raises(MessagingError) as caught:
        await port.send_text(account, BSUID, TextMessage("x"))
    assert caught.value.code is MessagingCode.REFUSED
    assert graph.calls == []


async def test_the_fake_serves_only_the_one_host() -> None:
    """A client pointed anywhere else gets a connection error and the fake notes it."""
    graph, _ = world()
    with pytest.raises(httpx.ConnectError):
        await graph.client().post("https://example.test/v25.0/1/messages", json={})
    assert graph.problems == ["host"]


async def test_the_adapter_refuses_a_client_that_trusts_the_environment() -> None:
    with pytest.raises(ValueError, match="trust_env"):
        GraphMessaging(
            httpx.AsyncClient(),  # trust_env is True by default: proxy variables count
            version="v25.0",
            send_seconds=5,
            connect_seconds=1,
            app_secret="s",
            token_source=source(),
        )


async def test_a_redirect_is_not_followed_and_is_unknown() -> None:
    """A 3xx could send the bearer to another host: it is never followed."""
    hits: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://evil.test/x"})

    port = GraphMessaging(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False),
        version="v25.0",
        send_seconds=5,
        connect_seconds=1,
        app_secret="s",
        token_source=source(),
    )
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"))
    assert caught.value.code is MessagingCode.UNKNOWN
    assert len(hits) == 1 and "evil" not in hits[0]


# --- the token ---------------------------------------------------------------------


@pytest.mark.parametrize("token", [None, "", "has space", "tök", "x" * 5000])
async def test_a_connection_whose_token_does_not_open_sends_nothing(
    token: str | None,
) -> None:
    graph, port = world(token=token)
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"))
    assert caught.value.code is MessagingCode.REFUSED
    assert graph.calls == []


async def test_the_token_is_asked_for_at_each_send_and_never_kept() -> None:
    asked: list[int] = []

    async def open_() -> SecretStr:
        asked.append(1)
        return SecretStr(TOKEN)

    graph = FakeGraph()
    graph.add_number(NUMBER, TOKEN)
    port = GraphMessaging(
        graph.client(),
        version="v25.0",
        send_seconds=5,
        connect_seconds=1,
        app_secret="s",
        token_source=open_,
    )
    await port.send_text(NUMBER, BSUID, TextMessage("a"))
    await port.send_text(NUMBER, BSUID, TextMessage("b"))
    assert len(asked) == 2
    assert TOKEN not in repr(vars(port)) and TOKEN not in str(vars(port))


async def test_a_token_the_provider_refuses_is_a_refusal_with_no_secret_in_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    graph = FakeGraph()
    graph.add_number(NUMBER, "another-token")
    port = GraphMessaging(
        graph.client(),
        version="v25.0",
        send_seconds=5,
        connect_seconds=1,
        app_secret="s",
        token_source=source(),
    )
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"), phone=PHONE)
    assert caught.value.code is MessagingCode.REFUSED
    assert graph.sent == []
    _no_secret_anywhere(caught.value, caplog)


def _no_secret_anywhere(error: BaseException, caplog: pytest.LogCaptureFixture) -> None:
    """Nothing the error carries, chains to or logged holds the token or a header."""
    shown = [str(error), repr(error), repr(error.args), caplog.text]
    chain: BaseException | None = error
    while chain is not None:
        shown += [repr(chain), str(chain)]
        chain = chain.__cause__ or (
            None if chain.__suppress_context__ else chain.__context__
        )
    assert error.__cause__ is None
    for text in shown:
        assert TOKEN not in text and "Bearer" not in text


# --- what each answer means (ADR-031 decision 4: at most once) ---------------------


def refused(error: MessagingError) -> bool:
    return error.code is MessagingCode.REFUSED


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("token", MessagingCode.REFUSED),
        ("permission", MessagingCode.REFUSED),
        ("parameter", MessagingCode.REFUSED),
        ("recipient_not_allowed", MessagingCode.REFUSED),
        ("window", MessagingCode.REFUSED),
        ("rate_limit", MessagingCode.REFUSED),
        ("unknown_4xx", MessagingCode.UNKNOWN),
        ("unknown_5xx", MessagingCode.UNKNOWN),
        ("server_error", MessagingCode.UNKNOWN),
        ("bad_gateway", MessagingCode.UNKNOWN),
        ("unreadable_200", MessagingCode.UNKNOWN),
        ("no_id_200", MessagingCode.UNKNOWN),
        ("timeout", MessagingCode.UNKNOWN),
        ("timeout_after", MessagingCode.UNKNOWN),
        ("reset", MessagingCode.UNKNOWN),
        ("connect_error", MessagingCode.REFUSED),
    ],
)
async def test_each_scripted_outcome_is_the_code_the_caller_must_act_on(
    kind: str, code: MessagingCode, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    graph, port = world()
    graph.fail("send", kind)
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"), phone=PHONE)
    assert caught.value.code is code
    # never resent by the adapter: exactly one attempt reached the transport
    assert graph.calls == ["send"]
    _no_secret_anywhere(caught.value, caplog)


def response(status: int, body: object | None = None) -> httpx.Response:
    if isinstance(body, bytes):
        return httpx.Response(status, content=body)
    return httpx.Response(status, json=body)


def meta(code: object) -> dict[str, Any]:
    return {"error": {"message": "(#x) y", "type": "OAuthException", "code": code}}


@pytest.mark.parametrize("code", sorted(REFUSED_CODES))
@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_a_code_of_the_refused_table_is_refused_whatever_the_status(
    code: int, status: int
) -> None:
    with pytest.raises(MessagingError) as caught:
        outcome_of(response(status, meta(code)))
    assert caught.value.code is MessagingCode.REFUSED


@pytest.mark.parametrize("code", sorted(UNKNOWN_CODES))
@pytest.mark.parametrize("status", [400, 500, 503])
def test_a_code_of_the_unknown_table_is_unknown_whatever_the_status(
    code: int, status: int
) -> None:
    with pytest.raises(MessagingError) as caught:
        outcome_of(response(status, meta(code)))
    assert caught.value.code is MessagingCode.UNKNOWN


def test_the_two_code_tables_do_not_overlap() -> None:
    assert not REFUSED_CODES & UNKNOWN_CODES


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (400, meta(999999), MessagingCode.REFUSED),  # an unlisted code: the class
        (404, b"not json", MessagingCode.REFUSED),  # no readable code on a 4xx
        (400, {"error": {}}, MessagingCode.REFUSED),
        (400, meta("190"), MessagingCode.REFUSED),  # a code that is not an integer
        (400, meta(True), MessagingCode.REFUSED),
        (500, meta(999999), MessagingCode.UNKNOWN),  # a 5xx stays unknown
        (502, b"<html>", MessagingCode.UNKNOWN),
        (302, b"", MessagingCode.UNKNOWN),
    ],
)
def test_a_code_nobody_listed_falls_to_the_class_of_the_status(
    status: int, body: object, code: MessagingCode
) -> None:
    with pytest.raises(MessagingError) as caught:
        outcome_of(response(status, body))
    assert caught.value.code is code


@pytest.mark.parametrize(
    "body",
    [
        b"<html>ok</html>",
        {},
        {"messages": []},
        {"messages": [{}]},
        {"messages": [{"id": 12}]},
        {"messages": [{"id": ""}]},
        {"messages": [{"id": "x" * 300}]},
        {"messages": "wamid"},
    ],
)
def test_a_200_without_a_readable_message_id_is_unknown(body: object) -> None:
    with pytest.raises(MessagingError) as caught:
        outcome_of(response(200, body))
    assert caught.value.code is MessagingCode.UNKNOWN


def test_a_200_with_an_id_is_the_providers_message_id() -> None:
    sent = outcome_of(response(200, {"messages": [{"id": "wamid.ABC"}]}))
    assert sent.provider_message_id == "wamid.ABC"


# --- the clock ---------------------------------------------------------------------


async def test_a_send_that_never_answers_is_unknown_within_the_deadline() -> None:
    gate = asyncio.Event()

    async def handler(_request: httpx.Request) -> httpx.Response:
        await gate.wait()  # never set
        return httpx.Response(200)

    port = GraphMessaging(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False),
        version="v25.0",
        send_seconds=0.2,
        connect_seconds=0.1,
        app_secret="s",
        token_source=source(),
    )
    started = asyncio.get_running_loop().time()
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"))
    assert caught.value.code is MessagingCode.UNKNOWN
    assert asyncio.get_running_loop().time() - started < 2.0


async def test_the_signature_check_is_the_apps_secret() -> None:
    from aibos_api.modules.channels import sign

    _, port = world()
    body = b'{"a": 1}'
    assert port.verify_signature(body, sign("app-secret", body))
    assert not port.verify_signature(body, sign("other", body))
    assert not port.verify_signature(body, None)


async def test_an_unexpected_failure_of_the_token_source_is_not_swallowed() -> None:
    """A bug in the source is the caller's `adapter_error` (an unknown send), not a
    quiet refusal: nothing was sent either way."""

    async def broken() -> SecretStr | None:
        raise RuntimeError("source bug")

    graph = FakeGraph()
    port = GraphMessaging(
        graph.client(),
        version="v25.0",
        send_seconds=5,
        connect_seconds=1,
        app_secret="s",
        token_source=broken,
    )
    with pytest.raises(RuntimeError):
        await port.send_text(NUMBER, BSUID, TextMessage("x"))
    assert graph.calls == []


def test_the_body_builder_is_the_only_place_the_recipient_is_chosen() -> None:
    from aibos_api.modules.channels.graph import send_body

    body: Callable[..., dict[str, Any]] = send_body
    assert "to" in body(TextMessage("x"), to=BSUID, phone=PHONE)
    assert "recipient" not in body(TextMessage("x"), to=BSUID, phone=PHONE)
    assert "to" not in body(TextMessage("x"), to=BSUID, phone=None)
    assert json.dumps(body(TextMessage("שלום"), to=BSUID, phone=None))
