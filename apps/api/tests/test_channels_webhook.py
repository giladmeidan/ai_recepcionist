"""The WhatsApp webhook's request edge, its parsing and the payload builder (T315
step 3).

No database: a refusal must reach nothing, so the doors and the queue handed to the app
here fail the test if anything calls them. What the webhook writes, and that it writes
it once, is `tests/integration/test_whatsapp_webhook.py`."""

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core.errors import ErrorCode
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.settings import (
    LOCAL_TEST_APP_SECRET,
    LOCAL_TEST_VERIFY_TOKEN,
    Settings,
)
from aibos_api.modules.channels import (
    WHATSAPP_TURN,
    ConnectionRef,
    Customer,
    PayloadBuilder,
    sign,
    verify_signature,
)
from aibos_api.modules.channels.router import MAX_BODY_BYTES
from aibos_api.modules.channels.store import STATUS_RANK
from aibos_api.modules.channels.updates import (
    HANDLED_FIXED_REPLY,
    HANDLED_IGNORED,
    HANDLED_TURN,
    parse_body,
)
from aibos_api.modules.channels.webhook import PROVIDER
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import OperationalError

SECRET = "unit-test-app-secret"
TOKEN = "unit-test-verify-token"
NUMBER = "104000000000001"
OTHER_NUMBER = "104000000000002"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
PATH = "/v1/webhooks/whatsapp"
# Words that must reach no log line.
HEBREW = "רציתי לקבוע תור לתספורת"


class Tripwire:
    """A door that fails the test if the webhook touches the database."""

    async def connection_for(self, provider: str, account_id: str) -> ConnectionRef:
        raise AssertionError("a refused request reached the database")

    def business_session(self, business_id: Any) -> AbstractAsyncContextManager[Any]:
        raise AssertionError("a refused request reached the database")


class KnownNumbers(Tripwire):
    """A door that knows no number (every body is 200 and nothing is stored) and keeps
    what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    async def connection_for(  # type: ignore[override]
        self, provider: str, account_id: str
    ) -> ConnectionRef | None:
        self.asked.append((provider, account_id))
        return None


class Broken(Tripwire):
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def connection_for(self, provider: str, account_id: str) -> ConnectionRef:
        raise self.error


def builder(**values: Any) -> PayloadBuilder:
    values.setdefault("clock", lambda: NOW)
    return PayloadBuilder(SECRET, NUMBER, **values)


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings(
        whatsapp_webhook_enabled=True,
        whatsapp_app_secret=SecretStr(SECRET),
        whatsapp_verify_token=SecretStr(TOKEN),
    )


@pytest.fixture
def make(settings: Settings) -> Callable[..., TestClient]:
    def build(door: Any = None, **values: Any) -> TestClient:
        app: FastAPI = create_app(
            values.pop("settings", settings),
            jobs=InMemoryJobQueue([WHATSAPP_TURN]),
            webhook_door=door or Tripwire(),
        )
        return TestClient(app, raise_server_exceptions=False)

    return build


def post(client: TestClient, body: bytes, header: str | None) -> Any:
    headers = {"content-type": "application/json"}
    if header is not None:
        headers["x-hub-signature-256"] = header
    return client.post(PATH, content=body, headers=headers)


def code_of(response: Any) -> str:
    return str(response.json()["error"]["code"])


# --- the handshake ---


def test_the_handshake_echoes_the_challenge_for_the_right_token(
    make: Callable[..., TestClient],
) -> None:
    response = make().get(
        PATH,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": TOKEN,
            "hub.challenge": "1158201444",
        },
    )
    assert response.status_code == 200
    assert response.text == "1158201444"
    assert response.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize(
    "params",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.challenge": "1"},
        {"hub.mode": "unsubscribe", "hub.verify_token": TOKEN, "hub.challenge": "1"},
        {"hub.verify_token": TOKEN, "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.verify_token": TOKEN},
        {"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "<b>"},
        {
            "hub.mode": "subscribe",
            "hub.verify_token": TOKEN,
            "hub.challenge": "1" * 129,
        },
        {},
    ],
)
def test_a_wrong_token_mode_or_challenge_is_refused_with_403(
    make: Callable[..., TestClient], params: dict[str, str]
) -> None:
    response = make().get(PATH, params=params)
    assert response.status_code == 403
    assert code_of(response) == ErrorCode.FORBIDDEN
    assert TOKEN not in response.text


def test_the_webhook_is_off_by_default_and_both_routes_say_not_found(
    make_settings: Callable[..., Settings], make: Callable[..., TestClient]
) -> None:
    client = make(settings=make_settings())
    delivery = builder().deliver(builder().text("hi"))
    assert client.get(PATH, params={"hub.mode": "subscribe"}).status_code == 404
    assert (
        post(client, delivery.body, delivery.headers["X-Hub-Signature-256"]).status_code
        == 404
    )


# --- the POST's refusals reach nothing ---


def test_a_missing_or_bad_signature_is_refused_and_touches_nothing(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    delivery = builder().deliver(builder().text(HEBREW))
    good = delivery.headers["X-Hub-Signature-256"]
    other = PayloadBuilder("another-secret", NUMBER, clock=lambda: NOW)
    foreign = other.deliver(other.text(HEBREW))
    cases = {
        "missing": (delivery.body, None),
        "empty": (delivery.body, ""),
        "no_prefix": (delivery.body, good.removeprefix("sha256=")),
        "tampered_body": (delivery.tampered().body, good),
        "other_secret": (
            foreign.body,
            foreign.headers["X-Hub-Signature-256"],
        ),
    }
    for name, (body, header) in cases.items():
        response = post(client, body, header)
        assert response.status_code == 403, name
        assert code_of(response) == ErrorCode.FORBIDDEN, name


def test_a_body_over_the_cap_is_refused_before_it_is_read_or_checked(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    big = b"x" * (MAX_BODY_BYTES + 1)
    # The declared length alone refuses it, whatever the signature says.
    response = post(client, big, "sha256=" + "0" * 64)
    assert response.status_code == 413

    # The same with no declared length: a stream that grows past the cap stops there.
    def chunks() -> Iterator[bytes]:
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536

    streamed = client.post(
        PATH,
        content=chunks(),
        headers={"x-hub-signature-256": "sha256=" + "0" * 64},
    )
    assert streamed.status_code == 413


def test_a_body_just_under_the_cap_is_checked_by_its_signature_not_refused_for_size(
    make: Callable[..., TestClient],
) -> None:
    body = b"x" * MAX_BODY_BYTES
    response = post(make(), body, "sha256=" + "0" * 64)
    assert response.status_code == 403  # read in full, then the signature said no


def test_a_signed_body_of_1_mb_is_not_cut_by_the_general_body_limit(
    make: Callable[..., TestClient],
) -> None:
    """T051: the app caps every other body at 256 KB; the webhook caps its own (3 MB),
    so a signed delivery of 1 MB is read, verified and answered like any other."""
    body = json.dumps({"object": "page", "pad": "x" * 1_000_000}).encode()
    assert 1_000_000 < len(body) < MAX_BODY_BYTES
    response = post(make(), body, sign(SECRET, body))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_a_signed_body_that_is_not_json_or_not_ours_is_200_and_touches_nothing(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    for body in (
        b"not json",
        b"[1, 2",
        b"[" * 100_000,  # deeper than the parser's recursion limit
        b"[]",
        b'{"object": "page", "entry": []}',
        b'{"object": "whatsapp_business_account", "entry": "x"}',
        b'{"object": "whatsapp_business_account", "entry": [{"changes": [1, {}]}]}',
    ):
        response = post(client, body, sign(SECRET, body))
        assert response.status_code == 200, body[:30]
        assert response.json() == {"status": "ok"}


def test_a_signature_over_hebrew_verifies_written_either_way(
    make: Callable[..., TestClient],
) -> None:
    for escape in (False, True):
        door = KnownNumbers()
        client = make(door)
        sender = builder(escape=escape)
        delivery = sender.deliver(sender.text(HEBREW))
        assert (b"\\u05" in delivery.body) is escape
        assert verify_signature(
            SECRET, delivery.body, delivery.headers["X-Hub-Signature-256"]
        )
        response = post(client, delivery.body, delivery.headers["X-Hub-Signature-256"])
        assert response.status_code == 200
        assert door.asked == [(PROVIDER, NUMBER)]


def test_a_body_for_several_numbers_asks_about_each_once_in_order(
    make: Callable[..., TestClient],
) -> None:
    door = KnownNumbers()
    client = make(door)
    sender = builder()
    delivery = sender.deliver(
        sender.text("a"),
        sender.text("b", phone_number_id=OTHER_NUMBER),
        sender.text("c"),
        sender.status("wamid.out.1", "read"),
    )
    response = post(client, delivery.body, delivery.headers["X-Hub-Signature-256"])
    assert response.status_code == 200
    assert door.asked == [(PROVIDER, NUMBER), (PROVIDER, OTHER_NUMBER)]


def test_a_database_failure_is_5xx_so_meta_retries(
    make: Callable[..., TestClient],
) -> None:
    delivery = builder().deliver(builder().text("a"))
    header = delivery.headers["X-Hub-Signature-256"]
    down = make(Broken(OperationalError("select 1", {}, Exception("down"))))
    response = post(down, delivery.body, header)
    assert response.status_code == 503
    assert code_of(response) == ErrorCode.DATABASE_UNAVAILABLE
    bug = make(Broken(RuntimeError("a bug")))
    assert post(bug, delivery.body, header).status_code == 500


def test_the_app_without_a_queue_or_a_door_answers_503_after_the_signature(
    settings: Settings,
) -> None:
    delivery = builder().deliver(builder().text("a"))
    header = delivery.headers["X-Hub-Signature-256"]
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    assert post(client, delivery.body, header).status_code == 503
    assert post(client, delivery.body, "sha256=" + "0" * 64).status_code == 403


def test_a_request_logs_counts_and_never_what_the_customer_wrote(
    make: Callable[..., TestClient], logged: Callable[[], list[dict[str, object]]]
) -> None:
    sender = builder(customer=Customer("IL.9999000011112222", "972509998877"))
    delivery = sender.deliver(sender.text(HEBREW), sender.audio())
    post(make(KnownNumbers()), delivery.body, delivery.headers["X-Hub-Signature-256"])
    post(make(), delivery.body, "sha256=" + "0" * 64)
    written = json.dumps(logged(), ensure_ascii=False)
    assert "whatsapp webhook" in written
    for secret in (
        HEBREW,
        "9999000011112222",
        "972509998877",
        delivery.message_ids[0],
        SECRET,
        TOKEN,
    ):
        assert secret not in written


# --- the settings ---


@pytest.mark.parametrize(
    ("secret", "token"), [("", TOKEN), (SECRET, ""), ("", ""), (" ", TOKEN)]
)
def test_the_webhook_enabled_with_an_empty_secret_or_token_refuses_to_start(
    make_settings: Callable[..., Settings], secret: str, token: str
) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(
            whatsapp_webhook_enabled=True,
            whatsapp_app_secret=SecretStr(secret),
            whatsapp_verify_token=SecretStr(token),
        )
    assert "WHATSAPP_APP_SECRET" in str(error.value)
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize(
    ("secret", "token"),
    [
        (LOCAL_TEST_APP_SECRET, TOKEN),
        (SECRET, LOCAL_TEST_VERIFY_TOKEN),
        (LOCAL_TEST_APP_SECRET, LOCAL_TEST_VERIFY_TOKEN),
    ],
)
def test_the_committed_test_values_are_accepted_only_with_an_explicit_local_app_env(
    make_settings: Callable[..., Settings], secret: str, token: str
) -> None:
    """T315 review S3: the values in `.env.example` are public."""
    values: dict[str, Any] = {
        "whatsapp_webhook_enabled": True,
        "whatsapp_app_secret": SecretStr(secret),
        "whatsapp_verify_token": SecretStr(token),
    }
    for env in ("staging", "production"):
        with pytest.raises(ValidationError) as error:
            make_settings(app_env=env, **values)
        assert "APP_ENV=local" in str(error.value)
        assert secret not in str(error.value)
    # The default `app_env` is "local" but was not SAID: refused too.
    with pytest.raises(ValidationError):
        make_settings(**values)
    assert make_settings(app_env="local", **values).whatsapp_webhook_enabled
    # a real secret and token work anywhere
    real = {**values}
    real["whatsapp_app_secret"] = SecretStr("a-real-secret-value")
    real["whatsapp_verify_token"] = SecretStr("a-real-token-value")
    assert make_settings(app_env="production", **real).whatsapp_webhook_enabled


def test_the_webhook_off_needs_no_secret_and_defaults_to_off(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    assert settings.whatsapp_webhook_enabled is False
    assert settings.whatsapp_app_secret.get_secret_value() == ""
    assert "unit-test" not in repr(make_settings(whatsapp_app_secret=SecretStr(SECRET)))


# --- parsing ---


def test_a_batch_over_two_entries_and_two_numbers_splits_per_number_in_order() -> None:
    sender = builder()
    other = Customer("IL.2222", None)
    body = json.loads(
        sender.deliver(
            sender.text("one"),
            sender.text("two", phone_number_id=OTHER_NUMBER, customer=other),
            sender.text("three"),
            sender.status("wamid.out.1", "delivered"),
            one_change_each=True,
        ).body
    )
    first, second = parse_body(body)
    assert first.phone_number_id == NUMBER
    assert [m.body for m in first.messages] == ["one", "three"]
    assert [s.status for s in first.statuses] == ["delivered"]
    assert second.phone_number_id == OTHER_NUMBER
    assert [m.body for m in second.messages] == ["two"]
    # A number named in two `entry` elements is still one batch.
    again = json.loads(sender.deliver(sender.text("x")).body)
    again["entry"].append(json.loads(sender.deliver(sender.text("y")).body)["entry"][0])
    (merged,) = parse_body(again)
    assert [m.body for m in merged.messages] == ["x", "y"]


def test_the_identity_is_the_bsuid_and_the_phone_only_what_whatsapp_sent() -> None:
    sender = builder()
    with_phone = Customer("IL.1111", "972501111111")
    no_phone = Customer("IL.2222", None)
    body = json.loads(
        sender.deliver(
            sender.text("a", customer=with_phone), sender.text("b", customer=no_phone)
        ).body
    )
    ((batch),) = parse_body(body)
    a, b = batch.messages
    assert (a.user_id, a.phone) == ("IL.1111", "972501111111")
    assert (b.user_id, b.phone) == ("IL.2222", None)
    assert "from" not in body["entry"][0]["changes"][0]["value"]["messages"][1]
    # Never `from` or `wa_id` as the identity: no `from_user_id`, no message.
    stripped = json.loads(sender.deliver(sender.text("c", customer=with_phone)).body)
    del stripped["entry"][0]["changes"][0]["value"]["messages"][0]["from_user_id"]
    assert parse_body(stripped) == []


def test_each_kind_is_classified_for_the_turn_a_fixed_reply_or_nothing() -> None:
    sender = builder()
    delivery = sender.deliver(
        sender.text(HEBREW),
        sender.button_reply("slot:1", "מחר 10:00", context_id="wamid.out.1"),
        sender.list_reply("slot:2", "מחר 11:00", "יום ו׳"),
        sender.audio(),
        sender.image("caption"),
        sender.reaction("wamid.out.1", None),  # no emoji: the user took it back
        sender.reaction("wamid.out.1", "👍"),
        sender.unsupported(),
    )
    ((batch),) = parse_body(json.loads(delivery.body))
    seen = [(m.kind, m.handled_as) for m in batch.messages]
    assert seen == [
        ("text", HANDLED_TURN),
        ("button_reply", HANDLED_TURN),
        ("list_reply", HANDLED_TURN),
        ("audio", HANDLED_FIXED_REPLY),
        ("image", HANDLED_FIXED_REPLY),
        ("reaction", HANDLED_IGNORED),
        ("reaction", HANDLED_IGNORED),
        ("unsupported", HANDLED_FIXED_REPLY),
    ]
    text, button, row = batch.messages[:3]
    assert (text.body, text.reply_id) == (HEBREW, None)
    assert (button.body, button.reply_id) == ("מחר 10:00", "slot:1")
    assert (row.body, row.reply_id) == ("מחר 11:00", "slot:2")
    assert all(m.body is None for m in batch.messages[3:])


def test_a_type_we_do_not_know_and_a_broken_tap_get_the_fixed_reply() -> None:
    sender = builder()
    body = json.loads(sender.deliver(sender.text("x"), sender.text("y")).body)
    messages = body["entry"][0]["changes"][0]["value"]["messages"]
    messages[0]["type"] = "order"
    messages[1].update({"type": "interactive", "interactive": {"type": "nfm_reply"}})
    del messages[1]["text"]
    ((batch),) = parse_body(body)
    assert [(m.kind, m.handled_as, m.body) for m in batch.messages] == [
        ("unsupported", HANDLED_FIXED_REPLY, None)
    ] * 2


def test_a_failed_status_has_no_contacts_and_carries_its_error_code() -> None:
    sender = builder()
    delivery = sender.deliver(
        sender.status("wamid.out.1", "failed", error_code=131047),
        sender.status("wamid.out.2", "played"),  # not a status we keep
        sender.status("wamid.out.3", "read"),
    )
    value = json.loads(delivery.body)["entry"][0]["changes"][0]["value"]
    assert [c["user_id"] for c in value["contacts"]] == [sender.customer.user_id]
    only_failed = json.loads(
        sender.deliver(sender.status("wamid.out.1", "failed")).body
    )["entry"][0]["changes"][0]["value"]
    assert "contacts" not in only_failed
    ((batch),) = parse_body(json.loads(delivery.body))
    assert [
        (s.provider_message_id, s.status, s.error_code) for s in batch.statuses
    ] == [
        ("wamid.out.1", "failed", "131047"),
        ("wamid.out.3", "read", None),
    ]


@pytest.mark.parametrize(
    "timestamp", [None, "", "abc", "-5", "0", "99999999999999", True, 1.5e20]
)
def test_a_message_or_status_with_no_usable_time_is_dropped(timestamp: object) -> None:
    sender = builder()
    body = json.loads(sender.deliver(sender.text("a"), sender.status("w", "sent")).body)
    value = body["entry"][0]["changes"][0]["value"]
    value["messages"][0]["timestamp"] = timestamp
    value["statuses"][0]["timestamp"] = timestamp
    assert parse_body(body) == []


def test_status_ranks_only_go_forward_and_a_failed_outranks_a_late_sent() -> None:
    rank = STATUS_RANK
    assert rank["pending"] < rank["unknown"] < rank["sent"] < rank["failed"]
    assert rank["failed"] < rank["delivered"] < rank["read"]


# --- the payload builder ---


def test_a_delivery_is_signed_over_its_exact_bytes() -> None:
    delivery = builder().deliver(builder().text("שלום"))
    header = delivery.headers["X-Hub-Signature-256"]
    assert verify_signature(SECRET, delivery.body, header)
    assert not verify_signature(SECRET, delivery.tampered().body, header)
    assert "X-Hub-Signature-256" not in delivery.without_signature().headers


def test_a_duplicate_is_the_same_bytes_and_ids_are_unique_per_builder() -> None:
    sender = builder()
    delivery = sender.deliver(sender.text("a"), sender.text("b"))
    assert sender.duplicate(delivery) == delivery
    assert len(set(delivery.message_ids)) == 2
    assert builder(id_prefix="wamid.other").next_id() != builder().next_id()


def test_swapped_messages_are_delivered_in_reverse_of_their_send_order() -> None:
    sender = builder()
    delivered_first, delivered_second = sender.swapped("ראשון", "שני")
    assert delivered_first.message is not None and delivered_second.message is not None
    assert int(delivered_first.message["timestamp"]) > int(
        delivered_second.message["timestamp"]
    )
    ((batch),) = parse_body(
        json.loads(sender.deliver(delivered_first, delivered_second).body)
    )
    assert [m.body for m in batch.messages] == ["שני", "ראשון"]  # as delivered
    assert [m.body for m in sorted(batch.messages, key=lambda m: m.at)] == [
        "ראשון",
        "שני",
    ]


def test_a_burst_is_ordered_and_a_late_message_is_outside_the_window() -> None:
    sender = builder()
    ((batch),) = parse_body(
        json.loads(sender.deliver(*sender.burst(["היי", "רציתי לקבוע", "תספורת"])).body)
    )
    times = [m.at for m in batch.messages]
    assert times == sorted(times) and len(set(times)) == 3
    ((late),) = parse_body(json.loads(sender.deliver(sender.late()).body))
    assert NOW - late.messages[0].at > timedelta(hours=24)
