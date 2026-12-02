"""The demo salon (T101 step 4), hermetic: the data file, the refusals, the Hebrew
printing and the sign-in steps, with no database and no stack. What the two commands do
to a database is `tests/integration/test_demo_salon.py`.
"""

import asyncio
import datetime
import importlib.util
import re
import sys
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
from pydantic import BaseModel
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
HEBREW = re.compile("[א-ת]")


def settings(
    *,
    app_env: str = "local",
    database: str = LOCAL_DB,
    supabase: str = "http://127.0.0.1:54321",
) -> Settings:
    return Settings(app_env=app_env, database_url=database, supabase_url=supabase)  # type: ignore[arg-type]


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
    assert {s.price_kind for s in services} == {
        PriceKind.FIXED,
        PriceKind.FROM,
        PriceKind.ON_CONSULTATION,
        None,
    }
    assert [s.name for s in services if s.price_kind is None] == ["תוספות שיער"]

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
    assert set(PolicyTopic) - topics == {PolicyTopic.REFUNDS}  # the one unknown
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
    assert demo_salon.refusal(case) is not None


@pytest.mark.parametrize(
    "case",
    [
        settings(),
        settings(supabase="http://localhost:54321"),
        settings(database="postgresql://u:p@[::1]:5432/postgres"),
        settings(database="postgresql://u:p@localhost:5432/postgres"),
    ],
)
def test_a_local_stack_is_accepted(case: Settings) -> None:
    assert demo_salon.refusal(case) is None


@pytest.mark.parametrize("command", ["salon", "versions"])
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
    monkeypatch.setattr(demo_salon, "create_engine", lambda _: FakeEngine())
    monkeypatch.setattr(demo_salon, "create_session_factory", lambda _: None)
    monkeypatch.setattr(demo_salon, "missing_tables", missing)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    return int(demo_salon.main([command], settings=settings(), transport=transport))


@pytest.mark.parametrize("command", ["salon", "versions"])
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


@pytest.mark.parametrize("command", ["salon", "versions"])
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


# --- Hebrew in a terminal ------------------------------------------------------------


@pytest.mark.parametrize(
    ("logical", "shown"),
    [
        ("שלום", "םולש"),
        ("Cut: גבר", "Cut: רבג"),
        ("אב 20 גד x", "דג 20 בא x"),  # a number inside a run keeps its own order
        ("אב.", "בא."),  # the full stop stays after the sentence
        ("(אב גד)", "(דג בא)"),  # a bracket outside the run stays
        ("א(ב)ג", "ג(ב)א"),  # a bracket inside it is mirrored, so it still encloses
        ("מ-120", "120-מ"),  # a number joined by a hyphen or a space is part of it
        ("אב 12", "12 בא"),
        ("אב  price ₪90", "בא  price ₪90"),  # a Latin word ends the run
        ("no Hebrew here 09:00", "no Hebrew here 09:00"),
    ],
)
def test_hebrew_is_printed_in_visual_order(logical: str, shown: str) -> None:
    assert demo_salon.visual(logical) == shown


def test_a_paragraph_is_wrapped_before_it_is_reversed_and_set_to_the_right(
    capsys: pytest.CaptureFixture[str],
) -> None:
    term = demo_salon.Terminal("visual", width=30)
    term.paragraph("Q:", "אבג דהו זחט יכל מנס עפצ קרש 24.")
    label, *lines = capsys.readouterr().out.splitlines()
    assert label == "  Q:"
    assert len(lines) > 1 and {len(line) for line in lines} == {30}
    # The first words end the first line (the right edge); the last line begins with the
    # sentence's full stop, then its number kept readable.
    assert lines[0].rstrip().endswith("גבא")
    assert lines[-1].startswith(" ") and lines[-1].strip().startswith(".24")


def test_logical_mode_prints_the_text_as_it_is() -> None:
    assert demo_salon.Terminal("logical").line("שלום 12") == "שלום 12"
