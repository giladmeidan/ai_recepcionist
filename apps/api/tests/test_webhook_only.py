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
from aibos_api.core.settings import Settings
from aibos_api.core.webhook_only import WHATSAPP_WEBHOOK_PATH, WebhookOnly
from aibos_api.modules.channels import WHATSAPP_TURN, PayloadBuilder
from aibos_api.modules.channels.router import router as channels_router
from fastapi.testclient import TestClient
from pydantic import SecretStr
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


def test_the_constant_is_the_route_the_application_serves() -> None:
    paths = {route.path for route in channels_router.routes}  # type: ignore[attr-defined]
    assert WHATSAPP_WEBHOOK_PATH == PATH
    assert PATH in paths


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
