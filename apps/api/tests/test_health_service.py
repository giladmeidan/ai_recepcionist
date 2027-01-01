"""GET /health/service, the address an outside monitor asks (T381): absent without its
key, ok or the names of the parts that are not, kept for some seconds. The database is a
stub here; the real function is read by the integration stage."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core import health
from aibos_api.core.settings import Settings
from aibos_api.core.webhook_only import WebhookOnly
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

SENT = "sentinel-monitor-value-0123456789"
PATH = "/health/service"


class Probe:
    """Stands for `private.service_health`: what it says, and how often it was asked."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.error: Exception | None = None
        self.asked: list[tuple[int, int]] = []

    async def __call__(
        self, factory: Any, lane_silent_seconds: int, look_stale_seconds: int
    ) -> list[str]:
        self.asked.append((lane_silent_seconds, look_stale_seconds))
        if self.error is not None:
            raise self.error
        return list(self.parts)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> Probe:
    made = Probe()
    monkeypatch.setattr(health, "read_service_parts", made)
    return made


Client = Callable[..., tuple[TestClient, Clock]]


@pytest.fixture
def client(make_settings: Callable[..., Settings]) -> Client:
    def make(key: str = SENT) -> tuple[TestClient, Clock]:
        clock = Clock()
        app = create_app(make_settings(health_service_key=SecretStr(key)), clock=clock)
        app.state.session_factory = object()  # only handed to the stub
        return TestClient(app), clock

    return make


def ask(given: TestClient, key: str | None = SENT) -> Any:
    return given.get(PATH, headers={} if key is None else {"X-Health-Key": key})


def without_request_id(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body["error"].items() if k != "request_id"}


@pytest.mark.parametrize(
    ("configured", "given"),
    [
        ("", SENT),
        ("", ""),
        ("", None),
        (SENT, None),
        (SENT, ""),
        (SENT, SENT[:-1]),
        (SENT, SENT + "x"),
        (SENT, "x" * len(SENT)),
    ],
)
def test_without_the_key_it_is_as_if_there_were_no_such_address(
    configured: str, given: str | None, client: Client, probe: Probe
) -> None:
    probe.parts = ["model_failing"]
    asking, _ = client(configured)
    answer = ask(asking, given)
    absent = asking.get("/health/nothing-here")
    assert answer.status_code == absent.status_code == 404
    assert without_request_id(answer.json()) == without_request_id(absent.json())
    assert probe.asked == []


@pytest.mark.parametrize(
    "method", ["CONNECT", "DELETE", "OPTIONS", "PATCH", "POST", "PUT", "TRACE"]
)
@pytest.mark.parametrize(("configured", "given"), [("", None), (SENT, SENT)])
def test_another_method_is_as_if_there_were_no_such_address(
    method: str, configured: str, given: str | None, client: Client, probe: Probe
) -> None:
    asking, _ = client(configured)
    headers = {} if given is None else {"X-Health-Key": given}
    answer = asking.request(method, PATH, headers=headers)
    absent = asking.request(method, "/health/nothing-here", headers=headers)
    assert answer.status_code == absent.status_code == 404
    assert without_request_id(answer.json()) == without_request_id(absent.json())
    assert "allow" not in answer.headers
    assert probe.asked == []


def test_head_answers_as_get_does_and_only_with_the_key(
    client: Client, probe: Probe
) -> None:
    asking, clock = client()
    assert asking.head(PATH).status_code == 404
    assert probe.asked == []
    with_key = {"X-Health-Key": SENT}
    assert asking.head(PATH, headers=with_key).status_code == 200
    probe.parts = ["watch_stale"]
    clock.now += timedelta(seconds=11)
    assert asking.head(PATH, headers=with_key).status_code == 503


def test_everything_ok_is_200_and_one_word(client: Client, probe: Probe) -> None:
    asking, _ = client()
    answer = ask(asking)
    assert (answer.status_code, answer.json()) == (200, {"status": "ok"})
    # WATCH_LANE_SILENT_SECONDS and WATCH_LOOK_STALE_SECONDS
    assert probe.asked == [(120, 300)]


def test_a_part_that_is_not_ok_is_503_with_its_name_and_nothing_else(
    client: Client, probe: Probe
) -> None:
    probe.parts = ["background_lane_silent", "message_unanswered"]
    asking, _ = client()
    answer = ask(asking)
    assert answer.status_code == 503
    assert without_request_id(answer.json()) == {
        "code": "unavailable",
        "message": "Not ok.",
        "details": [
            {"loc": ["parts", name], "msg": "not ok", "type": name}
            for name in probe.parts
        ],
    }


def test_a_database_that_is_down_is_503_and_says_no_more(
    client: Client, probe: Probe, caplog: pytest.LogCaptureFixture
) -> None:
    probe.error = OperationalError(
        "select 1", {}, Exception("host secret-host.invalid")
    )
    asking, _ = client()
    with caplog.at_level(logging.DEBUG):
        answer = ask(asking)
    assert answer.status_code == 503
    assert [d["type"] for d in answer.json()["error"]["details"]] == ["database"]
    for said in (answer.text, caplog.text):
        assert "secret-host" not in said and SENT not in said


def test_the_answer_is_kept_so_asking_cannot_load_the_database(
    client: Client, probe: Probe
) -> None:
    asking, clock = client()
    for _ in range(5):
        assert ask(asking).status_code == 200
    probe.parts = ["job_failed"]
    clock.now += timedelta(seconds=9)
    assert ask(asking).status_code == 200
    assert len(probe.asked) == 1
    clock.now += timedelta(seconds=2)
    assert ask(asking).status_code == 503
    assert ask(asking).status_code == 503
    assert len(probe.asked) == 2


def test_the_listener_the_internet_reaches_has_no_such_address(
    make_settings: Callable[..., Settings], probe: Probe
) -> None:
    inner = create_app(
        make_settings(health_service_key=SecretStr(SENT)), webhook_only=True
    )
    answer = ask(TestClient(WebhookOnly(inner)))
    assert answer.status_code == 404
    # Nor does the application behind it, which has no database engine of its own.
    assert ask(TestClient(inner)).status_code == 404
    assert probe.asked == []
