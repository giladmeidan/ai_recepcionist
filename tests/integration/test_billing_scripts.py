"""`make billing-adjust` and `make billing-close` (T455) end to end on a throwaway
database, as `main` runs them: the safety checks, the sign-in (an in-memory Auth), the
demo salon made by `demo_salon`, the aging through psql (here on the throwaway database,
by the `run_sql` seam), the close as the job principal and the printing. The close's own
rules are `test_billing_close.py`'s; the refusals that need no database are
`apps/api/tests/test_billing_scripts.py`."""

import asyncio
import base64
import importlib
import json
import os
import subprocess
import sys
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import create_engine
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.modules.billing.charges import collect
from aibos_api.modules.billing.demo_payments import DemoPayments
from pydantic import SecretStr

from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_demo_salon import (
    FakeAuth,
    FakeVerifier,
    app_env_is_given,
    demo_salon,
)
from tests.support.migration_window import require_real_worker_role
from tests.support.throwaway_db import MIGRATIONS, container, throwaway_database

__all__ = ["app_env_is_given", "throwaway"]

pytestmark = pytest.mark.anyio

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load(name: str) -> Any:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    return importlib.import_module(name)


adjust: Any = load("billing_adjust")
closer: Any = load("billing_close")


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        "t455s_", MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def psql_with(database: str) -> Any:
    """The `run_sql` seam: `docker exec psql` on the throwaway database, as the script
    runs it on the local one, variables as `-v` arguments."""

    def run(sql: str, variables: Mapping[str, str]) -> list[str]:
        args = ["docker", "exec", "-i", container()]
        args += ["psql", "-U", "postgres", "-d", database, "-X", "-q", "-At"]
        args += ["-v", "ON_ERROR_STOP=1"]
        for name, value in variables.items():
            args += ["-v", f"{name}={value}"]
        done = subprocess.run(
            args + ["-f", "-"], input=sql, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr
        return done.stdout.splitlines()

    return run


async def make_salon(
    target: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> str:
    """The demo salon as `make demo-salon` makes it, with its billing anchored on the
    latest 10th that is not in the future (a day every month has, so a month back is
    always the same day) and the trial in step with it. The commands open job scopes as
    the real `aibos_job` on the worker's login (T043): a stand-in database has
    neither."""
    require_real_worker_role()
    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    monkeypatch.setattr(
        demo_salon, "create_token_verifier", lambda _: FakeVerifier(auth_users[0].id)
    )
    code = await asyncio.to_thread(
        demo_salon.main,
        ["salon"],
        settings=target.settings,
        transport=httpx.MockTransport(FakeAuth(exists=False)),
    )
    assert code == 0, capsys.readouterr().out
    capsys.readouterr()
    (business,) = target.sql("select id from public.businesses")
    today = date.fromisoformat(
        target.sql("select (now() at time zone 'Asia/Jerusalem')::date")[0]
    )
    anchor = today.replace(day=10) if today.day >= 10 else _month_before(today)
    target.sql(
        "set timezone = 'Asia/Jerusalem'; "
        "update public.billing_subscriptions set "
        f"anchor_date = '{anchor}', trial_ends_at = '{anchor} 00:00'::timestamp "
        f"+ interval '14 days' where business_id = '{business}'; "
        f"update public.billing_subscription_items set active_from = '{anchor}' "
        f"where business_id = '{business}'"
    )
    return business


def _month_before(today: date) -> date:
    year, month = (
        (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    )
    return date(year, month, 10)


async def run_script(
    module: Any,
    argv: list[str],
    target: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    **seams: Any,
) -> tuple[int, str]:
    # the script holds the `demo_salon` module it imported, which another test file may
    # have replaced in `sys.modules` since: patch the one the script uses
    monkeypatch.setattr(
        module.demo_salon,
        "create_token_verifier",
        lambda _: FakeVerifier(auth_users[0].id),
    )
    code = await asyncio.to_thread(
        module.main,
        argv,
        settings=target.settings,
        transport=httpx.MockTransport(FakeAuth(exists=True)),
        **seams,
    )
    return int(code), capsys.readouterr().out


def statements(target: Target) -> list[str]:
    return target.sql(
        "select period_number from public.billing_statements order by period_number"
    )


async def test_billing_close_ages_closes_and_prints_two_consecutive_statements(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await make_salon(throwaway, auth_users, monkeypatch, capsys)
    seams: dict[str, Any] = {
        "docker_check": lambda: None,
        "run_sql": psql_with(throwaway.database),
    }
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 0, out
    assert (
        "STATEMENT 0:" in out and "total " in out and "Missing from the ledger" in out
    )
    assert statements(throwaway) == ["0"]
    # the second run is the period after the first, and the first is still period 0
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 0 and "STATEMENT 1:" in out, out
    assert statements(throwaway) == ["0", "1"]
    firsts = throwaway.sql(
        "select period_first_day from public.billing_statements order by period_number"
    )
    assert firsts[0] < firsts[1]
    # --no-age: nothing is due now, so nothing is written
    code, out = await run_script(
        closer, ["--no-age"], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 0 and "no period to close" in out
    assert statements(throwaway) == ["0", "1"]
    assert throwaway.sql(
        "select count(*) from public.audit_events "
        "where action = 'billing_period.closed'"
    ) == ["2"]


async def test_billing_close_refuses_a_day_after_the_28th_and_a_non_local_docker(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await make_salon(throwaway, auth_users, monkeypatch, capsys)
    seams: dict[str, Any] = {
        "docker_check": lambda: None,
        "run_sql": psql_with(throwaway.database),
    }
    throwaway.sql("update public.billing_subscriptions set anchor_date = '2026-11-30'")
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 1 and "day 30" in out and "Nothing was changed" in out
    assert throwaway.sql("select anchor_date from public.billing_subscriptions") == [
        "2026-11-30"
    ]
    # nothing was aged: no statement, and the trial still has its end
    assert statements(throwaway) == []
    # a Docker that is not this computer's: refused before anything is read or moved
    throwaway.sql("update public.billing_subscriptions set anchor_date = '2026-11-10'")
    seams["docker_check"] = lambda: "DOCKER_HOST names a Docker that is not local."
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 2 and "Nothing was changed" in out
    assert throwaway.sql("select anchor_date from public.billing_subscriptions") == [
        "2026-11-10"
    ]


async def test_billing_adjust_adds_a_pending_credit_with_one_audit_event(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await make_salon(throwaway, auth_users, monkeypatch, capsys)
    code, out = await run_script(
        adjust,
        ["--credit-minor", "5000", "--reason", "goodwill"],
        throwaway,
        auth_users,
        monkeypatch,
        capsys,
    )
    assert code == 0 and "credit of 50.00 ILS" in out, out
    assert throwaway.sql(
        "select kind, amount_minor, currency, source from public.billing_adjustments"
    ) == ["credit|5000|ILS|operator"]
    (payload,) = throwaway.sql(
        "select payload::text from public.audit_events "
        "where action = 'billing_adjustment.added'"
    )
    assert json.loads(payload) == {
        "kind": "credit",
        "source": "operator",
        "currency": "ILS",
        "amount_minor": 5000,
        "basis_points": None,
    }
    # another currency is refused and writes nothing
    code, out = await run_script(
        adjust,
        ["--credit-minor", "5000", "--reason", "goodwill", "--currency", "USD"],
        throwaway,
        auth_users,
        monkeypatch,
        capsys,
    )
    assert code == 1 and "currency" in out and "Nothing was written" in out
    assert throwaway.sql("select count(*) from public.billing_adjustments") == ["1"]


async def test_billing_adjust_refuses_percents_that_pass_one_hundred_and_writes_nothing(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await make_salon(throwaway, auth_users, monkeypatch, capsys)
    for bp, expected in (("6000", 0), ("5000", 1)):
        code, out = await run_script(
            adjust,
            ["--percent-bp", bp, "--reason", "offer"],
            throwaway,
            auth_users,
            monkeypatch,
            capsys,
        )
        assert code == expected, out
    assert "more than 100%" in out and "Nothing was written" in out
    assert throwaway.sql("select count(*) from public.billing_adjustments") == ["1"]


# --- T457: `make billing-card` and `make billing-collect` ----------------------------


card_script: Any = load("billing_card")
collect_script: Any = load("billing_collect")


def keyed(target: Target) -> tuple[Any, CredentialKeyring]:
    """The target's settings with a credentials key of this test's own, and its ring."""
    raw = "k1:" + base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    settings = target.settings.model_copy(
        update={"connection_credentials_key": SecretStr(raw)}
    )
    return settings, CredentialKeyring.from_setting(SecretStr(raw))


async def worker_tick(
    target: Target, settings: Any, keyring: CredentialKeyring, business: str
) -> None:
    """What the worker's tick does for the business: `collect` on the demo gateway."""
    engine = create_engine(settings, login="worker")  # T043: the worker's login
    try:
        await collect(
            UUID(business),
            side=lambda: business_scope(engine, job_role=JOB_ROLE)(UUID(business)),
            port=DemoPayments(),
            keyring=keyring,
        )
    finally:
        await engine.dispose()


def charges(target: Target) -> list[str]:
    return target.sql(
        "select attempt || ':' || status || ':' || coalesce(reason, '') "
        "from public.billing_charges order by attempt"
    )


async def test_billing_card_and_collect_age_a_declining_card_to_suspension_then_pay(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    business = await make_salon(throwaway, auth_users, monkeypatch, capsys)
    seams: dict[str, Any] = {
        "docker_check": lambda: None,
        "run_sql": psql_with(throwaway.database),
    }
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 0 and statements(throwaway) == ["0"], out
    throwaway.sql(
        "insert into public.billing_accounts (business_id, legal_name, tax_number, "
        f"address, billing_email) values ('{business}', 'Dana Ltd', '123456789', "
        "'Haifa', 'dana@example.com')"
    )
    settings, keyring = keyed(throwaway)
    # no key: nothing is written, and it says how to get one
    keyless = throwaway.settings.model_copy(
        update={"connection_credentials_key": SecretStr("")}
    )
    code, out = await asyncio.to_thread(
        lambda: (
            card_script.main(
                ["--card", "decline"],
                settings=keyless,
                transport=httpx.MockTransport(FakeAuth(exists=True)),
            ),
            capsys.readouterr().out,
        )
    )
    assert code == 1 and "CONNECTION_CREDENTIALS_KEY" in out
    assert throwaway.sql("select count(*) from public.billing_payment_methods") == ["0"]
    # a declining card: saved (sealed), the business is due, nothing says the token
    code, out = await asyncio.to_thread(
        lambda: (
            card_script.main(
                ["--card", "decline"],
                settings=settings,
                transport=httpx.MockTransport(FakeAuth(exists=True)),
            ),
            capsys.readouterr().out,
        )
    )
    assert code == 0 and "**** 4242" in out and "demo-decline" not in out, out
    assert throwaway.sql(
        "select provider || '|' || status from public.billing_payment_methods"
    ) == ["demo|active"]
    assert "demo-decline" not in "".join(
        throwaway.sql("select payload::text from public.audit_events")
    )
    # four times `--age` on a declining card, a collection between: the fifth failure
    # suspends the subscription (never canceled)
    await worker_tick(throwaway, settings, keyring, business)
    for _ in range(4):
        code, out = await asyncio.to_thread(
            lambda: (
                collect_script.main(
                    ["--age"],
                    settings=settings,
                    transport=httpx.MockTransport(FakeAuth(exists=True)),
                    wait_seconds=0,
                    **seams,
                ),
                capsys.readouterr().out,
            )
        )
        assert code == 0, out
        await worker_tick(throwaway, settings, keyring, business)
    assert charges(throwaway) == [f"{n}:failed:declined" for n in range(1, 6)]
    assert throwaway.sql("select status from public.billing_subscriptions") == [
        "suspended"
    ]
    # a new card that approves: tried at once, paid, active again
    code, out = await asyncio.to_thread(
        lambda: (
            card_script.main(
                ["--card", "approve"],
                settings=settings,
                transport=httpx.MockTransport(FakeAuth(exists=True)),
            ),
            capsys.readouterr().out,
        )
    )
    assert code == 0, out
    await worker_tick(throwaway, settings, keyring, business)
    assert charges(throwaway)[-1] == "6:succeeded:"
    assert throwaway.sql("select status from public.billing_subscriptions") == [
        "active"
    ]
    code, out = await asyncio.to_thread(
        lambda: (
            collect_script.main(
                [],
                settings=settings,
                transport=httpx.MockTransport(FakeAuth(exists=True)),
                wait_seconds=0,
                **seams,
            ),
            capsys.readouterr().out,
        )
    )
    assert code == 0 and "PAID" in out and "The subscription is: active" in out, out


async def test_billing_collect_release_writes_the_control_row_for_a_held_statement_only(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    business = await make_salon(throwaway, auth_users, monkeypatch, capsys)
    seams: dict[str, Any] = {
        "docker_check": lambda: None,
        "run_sql": psql_with(throwaway.database),
    }
    settings, _ = keyed(throwaway)

    def collect_cli(argv: list[str]) -> tuple[int, str]:
        return (
            collect_script.main(
                argv,
                settings=settings,
                transport=httpx.MockTransport(FakeAuth(exists=True)),
                wait_seconds=0,
                **seams,
            ),
            capsys.readouterr().out,
        )

    # nothing held yet (and nothing closed): it says so and writes nothing
    code, out = await asyncio.to_thread(collect_cli, ["--release"])
    assert code == 0 and "no statement waiting to be released" in out, out
    # a period with far more messages than the plan includes is held
    throwaway.sql(
        "insert into public.usage_events (business_id, metric, quantity, source_kind, "
        f"source_id, recorded_at) values ('{business}', 'whatsapp.outbound_part', "
        "100000, 't', 'big', "
        "(select anchor_date + 20 from public.billing_subscriptions limit 1))"
    )
    code, out = await run_script(
        closer, [], throwaway, auth_users, monkeypatch, capsys, **seams
    )
    assert code == 0, out
    assert throwaway.sql(
        "select count(*) from public.audit_events "
        "where action = 'billing_statement.held'"
    ) == ["1"], "the usage must land in the closed period for this test to hold"
    code, out = await asyncio.to_thread(collect_cli, ["--release"])
    assert code == 0 and "Released statement 0." in out, out
    assert charges(throwaway) == ["1:failed:released"]
    code, out = await asyncio.to_thread(collect_cli, ["--release"])
    assert "no statement waiting to be released" in out or "not held" in out
    assert charges(throwaway) == ["1:failed:released"]


# --- T458: `make billing-shadow` ----------------------------------------------------


shadow_script: Any = load("billing_shadow")


async def test_billing_shadow_counts_local_days_of_the_salons_zone_and_no_phone(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """23:59 local is that day and 00:00 local is the next, on the day the clocks go
    forward (Israel, 26 March 2027, 02:00 to 03:00: +02 before, +03 after). The clock
    is the test's: the third day is the 28th, so the window is the 26th to the 28th."""
    business = await make_salon(throwaway, auth_users, monkeypatch, capsys)
    # (instant, what it is): the first is before the window, the rest inside it
    edges = (
        "2027-03-25 23:59:59+02",  # the 25th: outside the three days
        "2027-03-26 00:00:00+02",  # the 26th, its first instant
        "2027-03-26 23:59:00+03",  # the 26th, its last minute
        "2027-03-27 00:00:00+03",  # the 27th, its first instant
    )
    for n, instant in enumerate(edges):
        throwaway.sql(
            "insert into public.contacts (business_id, phone, phone_verified, "
            f"created_at) values ('{business}', '+97250123456{n}', true, "
            f"'{instant}')"
        )
    for n, (metric, instant) in enumerate(
        (
            ("receptionist.turn", "2027-03-26 23:59:00+03"),
            ("receptionist.turn", "2027-03-27 00:00:00+03"),
            ("booking.confirmed", "2027-03-27 00:00:00+03"),
        )
    ):
        throwaway.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            f"source_kind, source_id, recorded_at) values ('{business}', '{metric}', "
            f"1, 't', 's{n}', '{instant}')"
        )
    for event, reason, instant in (
        ("turn", "no_subscription", "2027-03-26 23:59:00+03"),
        ("booking", "feature_not_included", "2027-03-27 00:00:00+03"),
        ("booking", "feature_not_included", "2027-03-27 10:00:00+03"),
    ):
        payload = json.dumps({"event": event, "reason": reason})
        throwaway.sql(
            "insert into public.audit_events (business_id, action, target_type, "
            "target_id, payload, created_at) values "
            f"('{business}', 'billing_entitlement.would_limit', 'business', "
            f"'{business}', '{payload}', '{instant}')"
        )
    code, out = await run_script(
        shadow_script,
        ["--days", "3"],
        throwaway,
        auth_users,
        monkeypatch,
        capsys,
        clock=lambda: datetime(2027, 3, 28, 9, 0, tzinfo=UTC),
    )
    assert code == 0, out
    lines = {
        line.split()[0]: line.split() for line in out.splitlines() if line[:3] == "202"
    }
    assert list(lines) == ["2027-03-26", "2027-03-27", "2027-03-28"]
    assert lines["2027-03-26"][1:5] == ["2", "1", "0", "turn"]
    assert lines["2027-03-26"][5:7] == ["no_subscription", "x1"]
    assert lines["2027-03-27"][1:4] == ["1", "1", "1"]
    assert lines["2027-03-27"][4:7] == ["booking", "feature_not_included", "x2"]
    assert lines["2027-03-28"][1:5] == ["0", "0", "0", "-"]
    assert "In these days: 3 new contacts, 2 turns, 1 bookings." in out
    # counts only: not a phone, not a contact id
    assert "+97250" not in out and "97250123456" not in out
    # nothing was written by reading
    assert throwaway.sql(
        "select count(*) from public.audit_events "
        "where action = 'billing_entitlement.would_limit'"
    ) == ["3"]


async def test_billing_shadow_today_is_the_salons_date_and_the_end_is_exclusive(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """22:30 UTC on the 28th is 01:30 on the 29th in Jerusalem: the last of the two
    days is the 29th (the UTC date would end the window a day early), and an instant
    at the next local midnight is not in it."""
    business = await make_salon(throwaway, auth_users, monkeypatch, capsys)
    for n, instant in enumerate(
        (
            "2027-03-27 23:59:59+03",  # the 27th: before the window
            "2027-03-28 00:00:00+03",  # the 28th, its first instant
            "2027-03-29 23:59:59+03",  # the 29th, its last second
            "2027-03-30 00:00:00+03",  # the next midnight: not in it
        )
    ):
        throwaway.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            f"source_kind, source_id, recorded_at) values ('{business}', "
            f"'receptionist.turn', 1, 't', 's{n}', '{instant}'); "
            "insert into public.contacts (business_id, phone, phone_verified, "
            f"created_at) values ('{business}', '+97250123457{n}', true, '{instant}')"
        )
    code, out = await run_script(
        shadow_script,
        ["--days", "2"],
        throwaway,
        auth_users,
        monkeypatch,
        capsys,
        clock=lambda: datetime(2027, 3, 28, 22, 30, tzinfo=UTC),
    )
    assert code == 0, out
    lines = {
        line.split()[0]: line.split() for line in out.splitlines() if line[:3] == "202"
    }
    assert list(lines) == ["2027-03-28", "2027-03-29"]
    assert lines["2027-03-28"][1:3] == ["1", "1"]  # contacts, turns
    assert lines["2027-03-29"][1:3] == ["1", "1"]
    assert "In these days: 2 new contacts, 2 turns, 0 bookings." in out


async def test_billing_shadow_with_no_demo_salon_says_what_to_run(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out = await run_script(
        shadow_script, [], throwaway, auth_users, monkeypatch, capsys
    )
    assert code == 1 and "make demo-salon" in out
