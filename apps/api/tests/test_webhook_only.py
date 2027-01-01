"""The listener the tunnel reaches (T318 step 6): the webhook's two requests reach the
application, every other request is 404 before the application sees it.

No database: the door is a fake that knows no number, so a request that reaches the
webhook is a 200 and a refused one never reaches it."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api import app as app_module
from aibos_api.app import create_app
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.settings import (
    LOCAL_TEST_APP_SECRET,
    LOCAL_TEST_VERIFY_TOKEN,
    Settings,
    WorkerDatabaseUrlMissing,
)
from aibos_api.core.webhook_only import WHATSAPP_WEBHOOK_PATH, WebhookOnly
from aibos_api.modules.channels import WHATSAPP_TURN, PayloadBuilder
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from starlette.websockets import WebSocketDisconnect

SECRET = "unit-test-app-secret"
TOKEN = "unit-test-verify-token"
NUMBER = "104000000000001"
PATH = "/v1/webhooks/whatsapp"


class NoNumbers:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    async def connection_for(self, provider: str, account_id: str) -> None:
        self.asked.append((provider, account_id))

    def business_session(self, business_id: Any) -> Any:
        raise AssertionError("the listener test touched a business")


@pytest.fixture
def door() -> NoNumbers:
    return NoNumbers()


@pytest.fixture
def client(make_settings: Callable[..., Settings], door: NoNumbers) -> TestClient:
    settings = make_settings(
        whatsapp_webhook_enabled=True,
        whatsapp_app_secret=SecretStr(SECRET),
        whatsapp_verify_token=SecretStr(TOKEN),
    )
    inner = create_app(
        settings, jobs=InMemoryJobQueue([WHATSAPP_TURN]), webhook_door=door
    )
    return TestClient(WebhookOnly(inner), raise_server_exceptions=False)


def test_the_constant_is_the_one_route_the_application_serves_for_the_webhook(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(), jobs=InMemoryJobQueue([WHATSAPP_TURN]))
    served = {
        path: set(methods)
        for path, methods in app.openapi()["paths"].items()
        if "webhooks" in path
    }
    assert served == {WHATSAPP_WEBHOOK_PATH: {"get", "post"}}


def test_the_handshake_with_the_verify_token_reaches_the_webhook(
    client: TestClient,
) -> None:
    answer = client.get(
        PATH,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": TOKEN,
            "hub.challenge": "1158201444",
        },
    )
    assert (answer.status_code, answer.text) == (200, "1158201444")


def test_the_handshake_with_a_wrong_token_is_the_webhooks_403(
    client: TestClient,
) -> None:
    answer = client.get(
        PATH,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "nope",
            "hub.challenge": "1",
        },
    )
    assert answer.status_code == 403


def test_a_post_with_a_valid_signature_reaches_the_webhook(
    client: TestClient, door: NoNumbers
) -> None:
    builder = PayloadBuilder(SECRET, NUMBER)
    delivery = builder.deliver(builder.text("שלום"))
    answer = client.post(
        PATH,
        content=delivery.body,
        headers={
            "content-type": "application/json",
            "x-hub-signature-256": delivery.headers["X-Hub-Signature-256"],
        },
    )
    assert answer.status_code == 200 and answer.json() == {"status": "ok"}
    assert door.asked == [("whatsapp_cloud", NUMBER)]  # it got as far as the lookup


def test_a_post_with_a_bad_signature_is_refused_by_the_webhook(
    client: TestClient, door: NoNumbers
) -> None:
    answer = client.post(
        PATH,
        content=json.dumps({"object": "whatsapp_business_account"}),
        headers={"x-hub-signature-256": "sha256=" + "0" * 64},
    )
    assert answer.status_code == 403 and door.asked == []


@pytest.mark.parametrize(
    "path",
    [
        "/health",
        "/health/service",
        "/",
        "/v1/businesses",
        "/v1/me",
        "/v1/businesses/00000000-0000-0000-0000-000000000000/channels/whatsapp",
        "/v1/webhooks",
        "/v1/webhooks/whatsapp/",  # the application would redirect it
        "/v1/webhooks/whatsapp/extra",
        "/V1/webhooks/whatsapp",
        "/v1/webhooks/whatsapp/../../health",
        "/openapi.json",
        "/docs",
    ],
)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_every_other_path_is_404_whatever_the_method(
    client: TestClient, path: str, method: str
) -> None:
    answer = client.request(method, path, follow_redirects=False)
    assert answer.status_code == 404
    assert answer.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
def test_another_method_on_the_webhook_path_is_404_too(
    client: TestClient, method: str
) -> None:
    assert client.request(method, PATH).status_code == 404


def test_a_websocket_is_closed_before_the_application(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(PATH):
        pass


def test_the_lifespan_passes_through_so_the_engine_opens_and_closes() -> None:
    seen: list[str] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        assert scope["type"] == "lifespan"
        while True:
            event = await receive()
            seen.append(event["type"])
            if event["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            else:
                await send({"type": "lifespan.shutdown.complete"})
                return

    with TestClient(WebhookOnly(inner)):
        pass
    assert seen == ["lifespan.startup", "lifespan.shutdown"]


def test_the_listener_refuses_to_start_with_the_webhook_off(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    monkeypatch.setattr(app_module, "load_settings", lambda: make_settings())
    with pytest.raises(RuntimeError, match="WHATSAPP_WEBHOOK_ENABLED=1"):
        app_module.create_webhook_listener()


class Spy:
    """The application behind the wrapper: it records the path of what reached it."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.paths.append(scope["path"])
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})


async def hit(app: Any, path: str, method: str = "GET") -> int:
    status: list[int] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(event: dict[str, Any]) -> None:
        if event["type"] == "http.response.start":
            status.append(event["status"])

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
    }
    await app(scope, receive, send)
    return status[0]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "path",
    [
        "//v1/webhooks/whatsapp",
        "/v1/webhooks/whatsapp%2F",
        "/v1/webhooks/whatsapp/",
        "/v1/webhooks/whatsapp ",
        "/v1/webhooks/whatsapp\x00",
        "/v1/webhooks/whatsapp;x=1",
        "/v1/webhooks/whatsapp/..",
        "/v1/webhooks/./whatsapp",
        "/v1/webhooks/%77hatsapp",
        "/v1/webhooks/whatsapp.json",
        "v1/webhooks/whatsapp",
        "",
        "/",
    ],
)
async def test_a_path_that_is_not_exactly_the_webhooks_never_reaches_the_application(
    path: str,
) -> None:
    spy = Spy()
    assert await hit(WebhookOnly(spy), path) == 404
    assert spy.paths == []


@pytest.mark.anyio
async def test_the_exact_path_with_get_or_post_does_reach_it() -> None:
    spy = Spy()
    app = WebhookOnly(spy)
    assert [await hit(app, PATH, m) for m in ("GET", "POST")] == [204, 204]
    assert spy.paths == [PATH, PATH]


# --- the listener refuses to start on anything the internet could forge (S1) ---


def listener_with(
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
    **values: Any,
) -> Any:
    values.setdefault("whatsapp_webhook_enabled", True)
    monkeypatch.setattr(app_module, "load_settings", lambda: make_settings(**values))
    return app_module.create_webhook_listener()


@pytest.mark.parametrize(
    ("app_env", "secret", "token"),
    [
        ("local", LOCAL_TEST_APP_SECRET, TOKEN),
        ("local", SECRET, LOCAL_TEST_VERIFY_TOKEN),
        ("local", LOCAL_TEST_APP_SECRET, LOCAL_TEST_VERIFY_TOKEN),
        ("staging", LOCAL_TEST_APP_SECRET, LOCAL_TEST_VERIFY_TOKEN),
    ],
)
def test_the_listener_refuses_the_public_test_values_whatever_app_env_says(
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
    app_env: str,
    secret: str,
    token: str,
) -> None:
    values: dict[str, Any] = {
        "app_env": app_env,
        "whatsapp_app_secret": SecretStr(secret),
        "whatsapp_verify_token": SecretStr(token),
    }
    # APP_ENV=local is what turns off Settings' own refusal, which is the point.
    if app_env == "staging":
        with pytest.raises(ValidationError):
            make_settings(whatsapp_webhook_enabled=True, **values)
        return
    with pytest.raises(RuntimeError, match="public test"):
        listener_with(monkeypatch, make_settings, **values)


def test_the_listener_refuses_to_start_without_the_workers_login(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    """T043: its door logs in as the worker; without `WORKER_DATABASE_URL` there is no
    listener, with a fixed line (no URL) and no fall back to `DATABASE_URL`."""
    with pytest.raises(WorkerDatabaseUrlMissing) as raised:
        listener_with(
            monkeypatch,
            make_settings,
            whatsapp_app_secret=SecretStr(SECRET),
            whatsapp_verify_token=SecretStr(TOKEN),
        )
    assert "WORKER_DATABASE_URL" in str(raised.value)
    assert "postgresql" not in str(raised.value)
    assert "pw-sentinel" not in str(raised.value)


def test_the_listener_refuses_an_empty_secret_or_token_when_settings_allow_it(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    # Settings refuse an empty value with the webhook on; the factory does not lean
    # on that.
    class Blank:
        whatsapp_webhook_enabled = True
        whatsapp_app_secret = SecretStr("   ")
        whatsapp_verify_token = SecretStr(TOKEN)

    monkeypatch.setattr(app_module, "load_settings", lambda: Blank())
    with pytest.raises(RuntimeError, match="WHATSAPP_APP_SECRET"):
        app_module.create_webhook_listener()


def test_the_listener_starts_on_real_values_and_with_the_three_secrets_blank(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    """S2: `make start-live` blanks them on the command line; Settings still load, and
    nothing of the listener needs them (the model is none, no token can be opened)."""
    from aibos_api.modules.llm.settings import load_llm_settings

    for name in (
        "CONNECTION_CREDENTIALS_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_OAUTH_CLIENT_SECRET",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("WHATSAPP_WEBHOOK_ENABLED", "1")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", TOKEN)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@127.0.0.1:1/db")
    monkeypatch.setenv("WORKER_DATABASE_URL", "postgresql://w:pw@127.0.0.1:1/db")
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    settings = Settings(_env_file=None)
    assert settings.connection_credentials_key.get_secret_value() == ""
    assert settings.google_oauth_client_secret.get_secret_value() == ""
    assert load_llm_settings(None).anthropic_api_key is None
    monkeypatch.setattr(app_module, "load_settings", lambda: settings)
    listener = app_module.create_webhook_listener()
    inner: Any = listener.inner
    assert inner.state.whatsapp.configured is False
    assert inner.state.llm is None
