"""The demo salon (T101 step 4), hermetic: the data file, the refusals, the Hebrew
printing and the sign-in steps, with no database and no stack. What the two commands do
to a database is `tests/integration/test_demo_salon.py`.
"""

import asyncio
import datetime
import http.server
import importlib.util
import json
import re
import sys
import threading
import uuid
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.brain.models import (
    Brain,
    EmployeeEntry,
    FaqEntry,
    HoursEntry,
    LocationEntry,
    PolicyEntry,
    PolicyTopic,
    PreferencesEntry,
    PriceKind,
    ServiceData,
    ServiceEntry,
)
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.document import (
    MAX_SIZE_CHARS,
    BusinessFacts,
    publish_blockers,
)
from pydantic import BaseModel, SecretStr
from sqlalchemy.exc import OperationalError

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/demo_salon.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_salon", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_salon"] = module
    spec.loader.exec_module(module)
    return module


demo_salon: Any = load_script()

LOCAL_DB = "postgresql://u:pw-sentinel@127.0.0.1:1/db"
WORKER_DB = "postgresql://w:pw-sentinel@127.0.0.1:1/db"
HEBREW = re.compile("[א-ת]")


def settings(
    *,
    app_env: str = "local",
    database: str = LOCAL_DB,
    worker: str = WORKER_DB,
    supabase: str = "http://127.0.0.1:54321",
) -> Settings:
    return Settings(
        app_env=app_env,
        database_url=SecretStr(database),
        worker_database_url=SecretStr(worker),
        supabase_url=supabase,
    )


# --- the data file (criterion 16) ----------------------------------------------------


def brain_of(entries: tuple[Any, ...]) -> Brain:
    """The file as a Brain, as the services would read it back."""
    extra = {
        "id": uuid.uuid4(),
        "source": "owner",
        "updated_at": datetime.datetime.now(),
    }
    one = {"source": "owner", "updated_at": datetime.datetime.now()}

    def made(model: type[BaseModel], data: Any, fields: dict[str, Any]) -> Any:
        return model.model_validate({**data.model_dump(), **fields})

    def of(kind: type) -> list[Any]:
        return [e for e in entries if isinstance(e, kind)]

    from aibos_api.modules.brain import models as m

    return Brain(
        business_id=uuid.uuid4(),
        location=made(LocationEntry, of(m.LocationData)[0], one),
        hours=[
            made(HoursEntry, e, {**extra, "id": uuid.uuid4()}) for e in of(m.HoursData)
        ],
        services=[
            made(ServiceEntry, e, {**extra, "id": uuid.uuid4()})
            for e in of(m.ServiceData)
        ],
        employees=[
            made(EmployeeEntry, e, {**extra, "id": uuid.uuid4()})
            for e in of(m.EmployeeData)
        ],
        policies=[
            made(PolicyEntry, e, {**extra, "id": uuid.uuid4()})
            for e in of(m.PolicyData)
        ],
        faqs=[made(FaqEntry, e, {**extra, "id": uuid.uuid4()}) for e in of(m.FaqData)],
        preferences=made(PreferencesEntry, of(m.PreferencesData)[0], one),
    )


def test_the_demo_file_loads_compiles_and_is_the_salon_the_brief_describes() -> None:
    demo = demo_salon.load_demo()
    brain = brain_of(demo.entries)
    facts = BusinessFacts(
        name=demo.business.name,
        category=demo.business.category,
        time_zone=demo.business.time_zone,
    )
    compiled = compile_document(facts, brain)
    assert publish_blockers(compiled.document, compiled.size_chars) == ()
    assert compiled.size_chars < MAX_SIZE_CHARS // 2
    assert demo.business.name == "מספרת דנה"

    services = brain.services
    assert len(services) == 15
    # Every service has a price kind (T301, Q5: the hair extensions are "by
    # consultation" so the salon passes the critical-facts gate of T307), and the one
    # service with no duration is the bridal trial, which a consultation comes first.
    assert {s.price_kind for s in services} == {
        PriceKind.FIXED,
        PriceKind.FROM,
        PriceKind.ON_CONSULTATION,
    }
    assert [s.name for s in services if s.duration_minutes is None] == [
        "תסרוקת כלה וניסיון"
    ]

    weekly = {h.weekday: h for h in brain.hours if h.weekday is not None}
    assert sorted(weekly) == list(range(7))  # Sunday 0 to Saturday 6
    assert weekly[6].is_closed
    friday, sunday = weekly[5], weekly[0]
    assert friday.closes_at is not None and sunday.closes_at is not None
    assert friday.closes_at < sunday.closes_at  # a short Friday

    # Checked on 2026-12-02 against Hebcal (hebcal.com), the Hebrew calendar: erev
    # Pesach 5787, Pesach I, and Yom Kippur 5788.
    dated = {h.on_date: h for h in brain.hours if h.on_date is not None}
    assert {d.isoformat(): d.strftime("%A") for d in dated} == {
        "2027-04-21": "Wednesday",
        "2027-04-22": "Thursday",
        "2027-10-11": "Monday",
    }
    assert not dated[datetime.date(2027, 4, 21)].is_closed
    assert dated[datetime.date(2027, 4, 22)].is_closed
    assert dated[datetime.date(2027, 10, 11)].is_closed

    assert len(brain.employees) == 4
    assert len(brain.faqs) == 8
    topics = {p.topic for p in brain.policies}
    assert PolicyTopic.DEPOSIT in topics
    assert set(PolicyTopic) - topics == {  # unknown on purpose
        PolicyTopic.REFUNDS,
        PolicyTopic.SENSITIVITY_TEST,
        PolicyTopic.GIFT_VOUCHERS,
        PolicyTopic.PRODUCT_RETURNS,
        PolicyTopic.PETS,
    }
    assert brain.preferences is not None and brain.preferences.languages[0] == "he"

    # Hebrew, written for the salon: every name and sentence has Hebrew letters.
    for entry in (*services, *brain.employees, *brain.policies, *brain.faqs):
        texts = [v for v in entry.model_dump().values() if isinstance(v, str)]
        assert any(HEBREW.search(t) for t in texts), entry


def test_the_contact_details_cannot_belong_to_a_real_person_or_business() -> None:
    demo = demo_salon.load_demo()
    location = next(e for e in demo.entries if type(e).__name__ == "LocationData")
    assert location.phone == "03-000-0000"  # no real number starts 03-0
    assert location.email is not None and location.email.endswith(".example")
    assert location.website is not None
    assert re.fullmatch(r"https://[a-z0-9.-]+\.example", location.website)


def test_the_price_the_versions_demo_raises_is_a_fixed_price_that_changes() -> None:
    demo = demo_salon.load_demo()
    base = demo.service(demo.price_change.service)
    assert isinstance(base, ServiceData) and base.price_kind is PriceKind.FIXED
    assert base.price_amount == Decimal("120.00")
    assert demo.price_change.new_price == Decimal("140.00")


# --- the refusals --------------------------------------------------------------------


@pytest.mark.parametrize(
    "case",
    [
        settings(app_env="production"),
        settings(app_env="staging"),
        settings(supabase="https://abcd.supabase.co"),
        settings(supabase="http://192.168.1.20:54321"),
        settings(supabase="http://127.0.0.1.evil.example:54321"),
        settings(database="postgresql://u:p@db.example.com:5432/postgres"),
        settings(database="postgresql://u:p@10.0.0.5:5432/postgres"),
        settings(database="postgresql://u:p@/postgres"),  # no host: a socket, not asked
    ],
)
def test_a_stack_that_is_not_local_is_refused(case: Settings) -> None:
    assert demo_salon.refusal(case, {}) is not None


def test_an_app_env_nobody_gave_is_refused_though_its_default_is_local() -> None:
    unset = Settings(
        database_url=LOCAL_DB,  # type: ignore[arg-type]
        supabase_url="http://127.0.0.1:54321",
    )
    assert unset.app_env == "local" and "app_env" not in unset.model_fields_set
    assert demo_salon.refusal(unset, {}) == "APP_ENV is not set to 'local'."
    assert demo_salon.refusal(settings(), {}) is None  # given: allowed


LOOPBACK_DB = "postgresql://u:pw-sentinel@127.0.0.1:5432/postgres"
# A part of the database address after `?` that the driver reads as "connect there
# instead": the host in the address is then a lie (review C4).
MOVING_PARTS = [
    "host=db.example.com",
    "host=db.example.com,127.0.0.1",
    "host=/var/run/postgresql",
    "hostaddr=10.0.0.5",
    "service=production",
    "port=5999",
    "HOST=db.example.com",
    "sslmode=disable&host=db.example.com",
    "target_session_attrs=any",  # not known to be harmless: refused
    "host=127.0.0.1&host=db.example.com",
]


@pytest.mark.parametrize("part", MOVING_PARTS)
def test_a_database_address_that_carries_a_moving_part_is_refused(part: str) -> None:
    case = settings(database=f"{LOOPBACK_DB}?{part}")
    reason = demo_salon.refusal(case, {})
    assert reason is not None and "extra settings" in reason
    assert "pw-sentinel" not in reason and "example.com" not in reason  # no value


@pytest.mark.parametrize("name", demo_salon.CONNECTION_VARIABLES)
def test_a_variable_that_moves_the_database_connection_is_refused(name: str) -> None:
    reason = demo_salon.refusal(settings(), {name: "10.0.0.5"})
    assert reason is not None and name in reason and "10.0.0.5" not in reason
    assert demo_salon.refusal(settings(), {name: ""}) is None  # set but empty: unused
    assert demo_salon.refusal(settings(), {"PGPASSWORD": "x", "PATH": "/bin"}) is None


@pytest.mark.parametrize(
    "case",
    [
        settings(),
        settings(supabase="http://localhost:54321"),
        settings(database="postgresql://u:p@[::1]:5432/postgres"),
        settings(database="postgresql://u:p@localhost:5432/postgres"),
        settings(database=f"{LOOPBACK_DB}?sslmode=disable&application_name=demo"),
    ],
)
def test_a_local_stack_is_accepted(case: Settings) -> None:
    assert demo_salon.refusal(case, {}) is None


def test_a_worker_login_that_is_not_on_this_computer_is_refused() -> None:
    reason = demo_salon.refusal(
        settings(worker="postgresql://w:pw-sentinel@10.0.0.5:5432/db"), {}
    )
    assert reason == "The database is not on this computer."


def test_the_job_steps_need_the_workers_login_and_say_so_without_a_url() -> None:
    """T043: a job scope runs on `WORKER_DATABASE_URL`; without it the command stops
    with plain words, never a URL (and never a silent fall back to the API's login)."""
    with pytest.raises(demo_salon.DemoError) as raised:
        demo_salon.worker_engine(settings(worker=""))
    assert str(raised.value) == demo_salon.WORKER_LOGIN_MISSING
    assert "postgresql" not in str(raised.value) and "pw-sentinel" not in str(
        raised.value
    )


@pytest.mark.parametrize("command", ["salon", "versions", "demo", "proposals"])
def test_a_refused_run_sends_nothing_reads_no_key_and_opens_no_connection(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def never(*_: Any, **__: Any) -> None:
        raise AssertionError("something was reached after the refusal")

    def refuse_to_answer(request: httpx.Request) -> httpx.Response:
        raise AssertionError("something was sent after the refusal")

    transport = httpx.MockTransport(refuse_to_answer)
    monkeypatch.setattr(demo_salon, "create_engine", never)
    monkeypatch.setattr(demo_salon, "publishable_key", never)
    monkeypatch.setattr(demo_salon, "load_demo", never)
    code = demo_salon.main(
        [command],
        settings=settings(supabase="https://abcd.supabase.co"),
        transport=transport,
    )
    out = capsys.readouterr().out
    assert code == 2
    assert "Nothing was done" in out
    assert demo_salon.DEMO_PASSWORD not in out


@pytest.mark.parametrize("command", ["salon", "versions", "demo", "proposals"])
@pytest.mark.parametrize(
    ("database", "variable"),
    [
        (f"{LOOPBACK_DB}?host=db.example.com", None),
        (f"{LOOPBACK_DB}?hostaddr=10.0.0.5", None),
        (f"{LOOPBACK_DB}?service=production", None),
        (LOOPBACK_DB, "PGHOSTADDR"),
        (LOOPBACK_DB, "PGSERVICE"),
    ],
)
def test_a_database_that_could_be_elsewhere_stops_the_run_before_anything_is_sent(
    command: str,
    database: str,
    variable: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never(*_: Any, **__: Any) -> None:
        raise AssertionError("something was reached after the refusal")

    def refuse_to_answer(request: httpx.Request) -> httpx.Response:
        raise AssertionError("something was sent after the refusal")

    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    if variable is not None:
        monkeypatch.setenv(variable, "10.0.0.5")
    monkeypatch.setattr(demo_salon, "create_engine", never)
    monkeypatch.setattr(demo_salon, "publishable_key", never)
    monkeypatch.setattr(demo_salon, "load_demo", never)
    monkeypatch.setattr(demo_salon, "missing_tables", never)
    code = demo_salon.main(
        [command],
        settings=settings(database=database),
        transport=httpx.MockTransport(refuse_to_answer),
    )
    out = capsys.readouterr().out
    assert code == 2 and "Nothing was done" in out
    assert demo_salon.DEMO_PASSWORD not in out and "pw-sentinel" not in out
    assert "example.com" not in out and "10.0.0.5" not in out


# --- plain messages: stack down, tables missing --------------------------------------


class FakeEngine:
    async def dispose(self) -> None:
        return None


def run_with(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    missing: Any,
    transport: httpx.MockTransport,
) -> int:
    monkeypatch.setattr(demo_salon, "create_engine", lambda *_, **__: FakeEngine())
    monkeypatch.setattr(demo_salon, "create_session_factory", lambda _: None)
    monkeypatch.setattr(demo_salon, "missing_tables", missing)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    return int(demo_salon.main([command], settings=settings(), transport=transport))


@pytest.mark.parametrize("command", ["salon", "versions", "demo", "proposals"])
def test_missing_tables_stop_the_run_before_anything_is_sent(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sent: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500)

    async def missing(_: Any) -> list[str]:
        return ["snapshots"]

    code = run_with(monkeypatch, command, missing, httpx.MockTransport(record))
    out = capsys.readouterr().out
    assert code == 1 and sent == []  # no sign-in, so no account was made
    assert "does not have the Brain tables yet" in out
    assert "Nothing was created" in out


@pytest.mark.parametrize("command", ["salon", "versions", "demo", "proposals"])
def test_a_database_that_is_down_says_run_make_up(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def down(_: Any) -> list[str]:
        raise OperationalError("select 1", {}, ConnectionRefusedError())

    code = run_with(
        monkeypatch, command, down, httpx.MockTransport(lambda r: httpx.Response(500))
    )
    assert code == 1
    assert "make up" in capsys.readouterr().out


def test_auth_that_is_down_says_run_make_up(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async def fine(_: Any) -> list[str]:
        return []

    code = run_with(monkeypatch, "salon", fine, httpx.MockTransport(refuse))
    assert code == 1
    assert "make up" in capsys.readouterr().out


# --- signing in ----------------------------------------------------------------------


def token_for(
    monkeypatch: pytest.MonkeyPatch, answers: list[httpx.Response], may_sign_up: bool
) -> tuple[str | Exception, list[str]]:
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    paths: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.headers["apikey"] == "test-key"
        return answers[len(paths) - 1]

    try:
        got = asyncio.run(
            demo_salon.get_token(
                settings(), httpx.MockTransport(answer), may_sign_up=may_sign_up
            )
        )
    except demo_salon.DemoError as problem:
        return problem, paths
    return str(got), paths


class Recorder(http.server.BaseHTTPRequestHandler):
    """A local HTTP server that records what reaches it and answers like Auth."""

    seen: list[str]

    def do_POST(self) -> None:
        self.seen.append(self.requestline)
        body = json.dumps({"access_token": "from-the-listener"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        return None


def listener() -> tuple[http.server.ThreadingHTTPServer, list[str]]:
    seen: list[str] = []
    handler = type("Handler", (Recorder,), {"seen": seen})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


def test_the_sign_in_ignores_proxy_settings_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With `HTTP_PROXY` set, a client that trusts the environment would send the demo
    password to the proxy. Two real listeners on this computer: the stand-in for Auth,
    and the stand-in for the proxy (review E3)."""
    auth, reached_auth = listener()
    proxy, reached_proxy = listener()
    try:
        port = auth.server_address[1]
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_address[1]}")
        monkeypatch.setenv("NO_PROXY", "")
        monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
        got = asyncio.run(
            demo_salon.get_token(
                settings(supabase=f"http://127.0.0.1:{port}"), None, may_sign_up=True
            )
        )
    finally:
        auth.shutdown()
        proxy.shutdown()
    assert got == "from-the-listener"
    assert len(reached_auth) == 1 and "/auth/v1/token" in reached_auth[0]
    assert reached_proxy == []  # the password did not go to the proxy


def test_an_account_that_exists_signs_in_and_is_not_made_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got, paths = token_for(
        monkeypatch, [httpx.Response(200, json={"access_token": "t1"})], True
    )
    assert got == "t1" and paths == ["/auth/v1/token"]


def test_salon_makes_the_account_when_it_is_missing_and_versions_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrong = httpx.Response(400, json={"error_code": "invalid_credentials"})
    got, paths = token_for(
        monkeypatch, [wrong, httpx.Response(200, json={"access_token": "t2"})], True
    )
    assert got == "t2" and paths == ["/auth/v1/token", "/auth/v1/signup"]
    problem, paths = token_for(monkeypatch, [wrong], False)
    assert isinstance(problem, Exception) and "make demo-salon" in str(problem)
    assert paths == ["/auth/v1/token"]  # nothing was made


def test_an_account_with_another_password_is_explained_not_overwritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrong = httpx.Response(400, json={"error_code": "invalid_credentials"})
    taken = httpx.Response(422, json={"error_code": "user_already_exists"})
    problem, _ = token_for(monkeypatch, [wrong, taken], True)
    assert isinstance(problem, Exception) and "not with this password" in str(problem)
    assert demo_salon.DEMO_PASSWORD not in str(problem)


def test_the_key_check_says_whether_it_is_set_and_nothing_more(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    monkeypatch.setattr(demo_salon, "ENV_FILE", env_file)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert demo_salon.anthropic_key_is_set() is False  # no file, no variable
    env_file.write_text("ANTHROPIC_API_KEY=\n")
    assert demo_salon.anthropic_key_is_set() is False  # an empty line is not a key
    env_file.write_text("ANTHROPIC_API_KEY=value-in-the-file\n")
    assert demo_salon.anthropic_key_is_set() is True
    env_file.unlink()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
    assert demo_salon.anthropic_key_is_set() is False  # blanks are not a key
    monkeypatch.setenv("ANTHROPIC_API_KEY", "value-in-the-environment")
    assert demo_salon.anthropic_key_is_set() is True
