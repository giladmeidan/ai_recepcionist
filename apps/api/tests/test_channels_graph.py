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
    NUMBER_NOT_FOUND_CODES,
    REFUSED_CODES,
    TOKEN_REFUSED_CODES,
    UNKNOWN_CODES,
    GraphMessaging,
    NumberError,
    NumberRefused,
    TokenSource,
    outcome_of,
    read_number,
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
        typing_seconds=2,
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
        typing_seconds=2,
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
            typing_seconds=2,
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
        typing_seconds=2,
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
    assert caught.value.code is MessagingCode.TOKEN_REFUSED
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
        typing_seconds=2,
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
        typing_seconds=2,
        app_secret="s",
        token_source=source(),
    )
    with pytest.raises(MessagingError) as caught:
        await port.send_text(NUMBER, BSUID, TextMessage("x"), phone=PHONE)
    assert caught.value.code is MessagingCode.TOKEN_REFUSED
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
        ("token", MessagingCode.TOKEN_REFUSED),
        ("permission", MessagingCode.TOKEN_REFUSED),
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


async def test_a_refused_send_logs_meta_s_code_and_status_and_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    graph, port = world()
    graph.fail("send", "recipient_not_allowed")
    with pytest.raises(MessagingError):
        await port.send_text(NUMBER, BSUID, TextMessage("x"), phone=PHONE)
    (line,) = [r for r in caplog.records if r.message == "graph send not accepted"]
    assert line.fields == {"http_status": 400, "meta_code": 131030}  # type: ignore[attr-defined]
    for shown in (caplog.text, repr(line.__dict__)):
        assert TOKEN not in shown and "Bearer" not in shown and PHONE not in shown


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
    assert caught.value.code in {
        MessagingCode.REFUSED,
        MessagingCode.TOKEN_REFUSED,
        MessagingCode.ACCOUNT_REFUSED,
    }


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        ((190, 10, 200, 299), MessagingCode.TOKEN_REFUSED),
        ((368, 131031, 133010, 131042), MessagingCode.ACCOUNT_REFUSED),
        # one recipient, the window, the rate, a parameter: the next send may pass
        ((100, 131030, 131047, 131056, 130429, 131005), MessagingCode.REFUSED),
    ],
)
def test_the_token_s_and_the_account_s_refusals_are_named(
    codes: tuple[int, ...], expected: MessagingCode
) -> None:
    for code in codes:
        with pytest.raises(MessagingError) as caught:
            outcome_of(response(400, meta(code)))
        assert caught.value.code is expected, code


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
        typing_seconds=2,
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
        typing_seconds=2,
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


# --- the read of a number: the proof of a connect and of a check ----------------------


async def read(graph: FakeGraph, token: str = TOKEN, number: str = NUMBER) -> Any:
    return await read_number(
        graph.client(),
        version=graph.version,
        number_id=number,
        token=SecretStr(token),
        deadline_seconds=1.0,
        connect_seconds=0.5,
    )


async def refusal(graph: FakeGraph, token: str = TOKEN, number: str = NUMBER) -> str:
    with pytest.raises(NumberError) as caught:
        await read(graph, token, number)
    return caught.value.code.value


async def test_a_read_that_answers_for_the_number_is_the_proof_with_its_names() -> None:
    graph, _ = world()
    proof = await read(graph)
    assert (proof.number_id, proof.display_phone_number, proof.verified_name) == (
        NUMBER,
        "15550001234",
        "Test Number",
    )
    assert graph.calls == ["read"]


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("token", "token_refused"),  # 190
        ("permission", "token_refused"),  # 10
        ("parameter", "number_not_found"),  # 100
        ("timeout", "unavailable"),
        ("connect_error", "unavailable"),
        ("server_error", "unavailable"),
        ("bad_gateway", "unavailable"),
        ("unknown_4xx", "unavailable"),  # a code nobody listed
        ("unknown_5xx", "unavailable"),
        ("rate_limit", "unavailable"),
        ("unreadable_200", "unavailable"),
        ("no_id_200", "unavailable"),
    ],
)
async def test_each_answer_of_a_read_is_one_code(kind: str, code: str) -> None:
    graph, _ = world()
    graph.fail("read", kind)
    assert await refusal(graph) == code


async def test_a_token_meta_does_not_know_and_a_number_the_token_cannot_use() -> None:
    graph, _ = world()
    assert await refusal(graph, "EAAB-unknown-token") == "token_refused"
    graph.add_number("104000000000002", "EAAB-token-of-another-number")
    assert await refusal(graph, TOKEN, "104000000000002") == "number_not_found"


async def test_a_200_for_another_number_is_not_the_proof() -> None:
    graph = FakeGraph()
    graph.add_number(NUMBER, TOKEN)

    def other(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "999", "display_phone_number": "1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(other), trust_env=False)
    with pytest.raises(NumberError) as caught:
        await read_number(
            client,
            version="v25.0",
            number_id=NUMBER,
            token=SecretStr(TOKEN),
            deadline_seconds=1.0,
            connect_seconds=0.5,
        )
    assert caught.value.code is NumberRefused.NUMBER_NOT_FOUND


async def test_a_read_goes_to_the_fixed_host_with_the_token_in_the_header() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": NUMBER})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer), trust_env=False)
    proof = await read_number(
        client,
        version="v25.0",
        number_id=NUMBER,
        token=SecretStr(TOKEN),
        deadline_seconds=1.0,
        connect_seconds=0.5,
    )
    (request,) = seen
    assert str(request.url) == f"{GRAPH_HOST}/v25.0/{NUMBER}"
    assert request.method == "GET"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url) and not request.content
    assert (proof.display_phone_number, proof.verified_name) == (None, None)


@pytest.mark.parametrize("number", ["", "12ab", "1" * 33, "../x", "1/messages"])
async def test_a_number_id_that_is_not_digits_is_refused_before_any_call(
    number: str,
) -> None:
    graph, _ = world()
    assert await refusal(graph, TOKEN, number) == "number_not_found"
    assert graph.calls == []


@pytest.mark.parametrize("token", ["", "has a space", "line\nbreak", "é" * 3])
async def test_a_token_that_cannot_be_a_header_is_refused_before_any_call(
    token: str,
) -> None:
    graph, _ = world()
    assert await refusal(graph, token) == "token_refused"
    assert graph.calls == []


async def test_a_read_that_never_answers_is_unavailable_within_its_deadline() -> None:
    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError("unreachable")

    client = httpx.AsyncClient(transport=httpx.MockTransport(never), trust_env=False)
    with pytest.raises(NumberError) as caught:
        await asyncio.wait_for(
            read_number(
                client,
                version="v25.0",
                number_id=NUMBER,
                token=SecretStr(TOKEN),
                deadline_seconds=0.1,
                connect_seconds=0.05,
            ),
            timeout=2,
        )
    assert caught.value.code is NumberRefused.UNAVAILABLE


async def test_a_failed_read_says_no_token_in_its_error_or_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    graph, _ = world()
    for kind in ("token", "timeout", "server_error"):
        graph.fail("read", kind)
        with pytest.raises(NumberError) as caught:
            await read(graph)
        assert TOKEN not in repr(caught.value) and TOKEN not in str(caught.value)
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None or caught.value.__suppress_context__
    assert TOKEN not in caplog.text


def test_the_two_read_code_tables_do_not_overlap() -> None:
    assert not TOKEN_REFUSED_CODES & NUMBER_NOT_FOUND_CODES
    assert {190, 10, 200, 299} <= TOKEN_REFUSED_CODES
    assert 100 in NUMBER_NOT_FOUND_CODES and 300 not in TOKEN_REFUSED_CODES


@pytest.mark.parametrize(
    ("token", "code"),
    [
        ("fake-token", None),
        ("fake-token-refused", "token_refused"),
        ("fake-token-permission", "token_refused"),
        ("fake-token-down", "unavailable"),
        ("fake-token-garbage", "unavailable"),
    ],
)
async def test_the_permissive_fake_lets_the_token_pick_the_answer(
    token: str, code: str | None
) -> None:
    graph = FakeGraph(permissive=True)
    if code is None:
        proof = await read(graph, token, "104000012345678")
        assert proof.display_phone_number == "15552345678"
        assert proof.verified_name == "Fake Salon"
    else:
        assert await refusal(graph, token, "104000012345678") == code
    assert await refusal(graph, "fake-token", "999000000000001") == "number_not_found"


# --- the typing indicator (T326) ---------------------------------------------------

WAMID = "wamid.HBgLinbound0123"


async def test_the_typing_call_is_the_documented_body_to_the_numbers_messages() -> None:
    graph, port = world()
    await port.show_typing(NUMBER, WAMID)
    (one,) = graph.typing
    assert (one.number_id, one.bearer, one.message_id) == (NUMBER, TOKEN, WAMID)
    assert one.body == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": WAMID,
        "typing_indicator": {"type": "text"},
    }
    assert graph.sent == [] and graph.problems == []  # no message was sent


@pytest.mark.parametrize(
    "kind", ["token", "permission", "rate_limit", "server_error", "bad_gateway"]
)
async def test_a_typing_call_meta_does_not_accept_is_a_refusal_and_a_log_of_codes(
    kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    graph, port = world()
    graph.fail("typing", kind)
    with pytest.raises(MessagingError):
        await port.show_typing(NUMBER, WAMID)
    (line,) = [r for r in caplog.records if r.message == "graph typing not accepted"]
    assert set(line.fields) == {"http_status", "meta_code"}  # type: ignore[attr-defined]
    for shown in (caplog.text, repr(line.__dict__)):
        assert TOKEN not in shown and WAMID not in shown and "Bearer" not in shown


async def test_a_typing_answer_that_is_not_success_true_is_an_error() -> None:
    graph, port = world()
    graph.fail("typing", "unreadable_200")
    with pytest.raises(MessagingError):
        await port.show_typing(NUMBER, WAMID)


async def test_a_typing_call_with_no_token_or_a_bad_number_sends_nothing() -> None:
    graph, port = world(token=None)
    with pytest.raises(MessagingError) as caught:
        await port.show_typing(NUMBER, WAMID)
    assert caught.value.code is MessagingCode.REFUSED
    graph, port = world()
    with pytest.raises(MessagingError):
        await port.show_typing("../x", WAMID)
    assert graph.calls == []


async def test_a_typing_call_has_its_own_timeout() -> None:
    gate = asyncio.Event()

    async def handler(_request: httpx.Request) -> httpx.Response:
        await gate.wait()  # never set
        return httpx.Response(200)

    port = GraphMessaging(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False),
        version="v25.0",
        send_seconds=5,  # the send's own deadline is long; typing must not use it
        connect_seconds=1,
        typing_seconds=0.2,
        app_secret="s",
        token_source=source(),
    )
    started = asyncio.get_running_loop().time()
    with pytest.raises(MessagingError):
        await port.show_typing(NUMBER, WAMID)
    assert asyncio.get_running_loop().time() - started < 2.0


async def test_a_text_that_mentions_status_is_still_a_send_not_a_typing_call() -> None:
    graph, port = world()
    await port.send_text(NUMBER, BSUID, TextMessage('מה ה"status"'), phone=PHONE)
    assert len(graph.sent) == 1 and graph.typing == [] and graph.problems == []
