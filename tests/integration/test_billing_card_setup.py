"""The owner adds or replaces the card (T460, ADR-041 note): the routes, the consent,
the job and the charge that follows, on a throwaway database. The routes run as a member
through RLS, the job as the job principal (`business_scope`), the gateway is the demo's
or the fake, and the queue is the in-memory one, run by hand. THROWAWAY ONLY. The sealed
attempt's own rules are `apps/api/tests/test_billing_card_setup.py`; another business's
owner is the tenant-isolation suite's too.
"""

import asyncio
import base64
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import Binding
from aibos_api.modules.billing.charges import MAX_ATTEMPTS
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_api.modules.billing.jobs import CARD_JOBS, SAVE_CARD
from aibos_api.modules.billing.payment_port import (
    CardSetup,
    PaymentMethodInfo,
    PaymentPort,
)
from aibos_workers.billing import configure_payments, handle_billing_save_card
from fastapi import FastAPI
from pydantic import SecretStr

from tests.integration.test_billing_charges import MINUTE, T0, Pay, ready
from tests.integration.test_billing_close import built, engine, throwaway
from tests.integration.test_billing_subscription import Billing, api_engine, billing
from tests.integration.test_businesses import Seed, Target, bearer, seed

__all__ = ["api_engine", "billing", "built", "engine", "throwaway"]

pytestmark = pytest.mark.anyio

KEY = "t1:" + base64.urlsafe_b64encode(os.urandom(32)).decode()
KEYRING = CredentialKeyring.from_setting(SecretStr(KEY))
CONSENT = {"consent_version": "2026-12-31"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


class Cards:
    """The app with a gateway, its queue, and the worker's side of the same gateway."""

    def __init__(
        self,
        b: Billing,
        target: Target,
        port: PaymentPort | None,
        *,
        key: str = KEY,
        app: FastAPI | None = None,
    ) -> None:
        self.b, self.port, self.clock = b, port, Clock()
        self.queue = InMemoryJobQueue(CARD_JOBS)
        settings = target.settings.model_copy(
            update={"connection_credentials_key": SecretStr(key)}
        )
        app = app or create_app(
            settings, jobs=self.queue, clock=self.clock, payments=port
        )
        app.state.session_factory = create_session_factory(b.api_engine)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://t",
        )
        self.base = f"/v1/businesses/{b.business}/billing/card"

    async def post(
        self, tail: str, body: dict[str, Any], who: int = 0
    ) -> httpx.Response:
        return await self.client.post(
            self.base + tail, json=body, headers=bearer(self.b.users[who])
        )

    async def get(self, tail: str = "", who: int = 0) -> httpx.Response:
        return await self.client.get(
            self.base + tail, headers=bearer(self.b.users[who])
        )

    async def start(self, who: int = 0) -> str:
        made = await self.post("/setup", CONSENT, who)
        assert made.status_code == 200, made.text
        return str(made.json()["attempt"])

    async def choose(self, attempt: str, outcome: str = "approve", who: int = 0) -> str:
        body = {"attempt": attempt, "outcome": outcome}
        made = await self.post("/test", body, who)
        assert made.json()["status"] == "chosen", made.text
        return str(made.json()["attempt"])

    async def finish(self, attempt: str, who: int = 0) -> str:
        made = await self.post("/finish", {"attempt": attempt}, who)
        assert made.json()["status"] == "saving", made.text
        return str(made.json()["attempt_id"])

    async def work(self) -> None:
        await self.queue.run_pending(
            (Binding(SAVE_CARD, handle_billing_save_card),), self.b.scope
        )

    async def run_again(self, job: Any) -> None:
        """This queued job's payload, run on a queue of its own."""
        one = InMemoryJobQueue(CARD_JOBS)
        async with self.b.scope(self.b.business) as session:
            await one.enqueue(
                session,
                SAVE_CARD,
                business_id=self.b.business,
                payload=SAVE_CARD.payload_model.model_validate(job.stored["payload"]),
            )
        await one.run_pending(
            (Binding(SAVE_CARD, handle_billing_save_card),), self.b.scope
        )
        assert [(j.status.value, j.attempts) for j in one.jobs] == [("succeeded", 1)]

    async def add(self, outcome: str = "approve", who: int = 0) -> str:
        """The whole way, as the owner and the worker do it. The attempt's id."""
        chosen = await self.choose(await self.start(who), outcome, who)
        attempt = await self.finish(chosen, who)
        await self.work()
        return attempt

    async def state(self, attempt_id: str, who: int = 0) -> str:
        made = await self.get(f"/setup/{attempt_id}", who)
        return str(made.json()["state"])

    async def payment(self) -> tuple[str, bool, bool]:
        """What the statements route says of the newest statement's payment."""
        made = await self.client.get(
            f"/v1/businesses/{self.b.business}/billing/statements",
            headers=bearer(self.b.users[0]),
        )
        payment = made.json()["statements"][0]["payment"]
        return payment["state"], payment["no_tries_left"], payment["new_card"]

    def rows(self) -> list[str]:
        return self.b.target.sql(
            "select id || '|' || provider || '|' || last_four || '|' || status "
            "from public.billing_payment_methods "
            f"where business_id = '{self.b.business}' order by created_at, ctid"
        )

    def events(self) -> list[tuple[str, dict[str, Any]]]:
        return [e for e in self.b.audit() if e[0].startswith("billing_card.")]


@pytest.fixture
async def made(billing: Billing, throwaway: Target) -> AsyncIterator[list["Cards"]]:
    """The apps a test builds, closed and the worker's gateway forgotten after."""
    apps: list[Cards] = []
    try:
        yield apps
    finally:
        configure_payments(None, KEYRING)
        for app in apps:
            await app.client.aclose()


def logged(caplog: pytest.LogCaptureFixture) -> str:
    """Everything the records hold, structured fields too, not only their messages."""
    return caplog.text + "".join(repr(vars(record)) for record in caplog.records)


def member(b: Billing, role: str) -> None:
    b.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{b.business}', '{b.users[1].id}', '{role}')"
    )


def cards(
    made: list[Cards],
    b: Billing,
    target: Target,
    port: PaymentPort | None = None,
    *,
    key: str = KEY,
) -> Cards:
    port = DemoPayments() if port is None else port
    configure_payments(port, KEYRING)
    one = Cards(b, target, port, key=key)
    made.append(one)
    return one


async def test_the_owner_adds_a_card_and_the_consent_is_recorded_once(
    billing: Billing,
    throwaway: Target,
    made: list[Cards],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    app = cards(made, billing, throwaway)
    assert (await app.get()).json() == {"card": None, "adding": "test"}
    started = (await app.post("/setup", CONSENT)).json()
    assert started["test_page"] is True
    assert started["redirect_url"] == (
        f"/businesses/{billing.business}/billing/test-card"
    )
    attempt_id = await app.finish(await app.choose(started["attempt"]))
    assert await app.state(attempt_id) == "saving"
    assert app.rows() == []  # nothing until the provider answers the worker
    await app.work()
    assert await app.state(attempt_id) == "saved"
    assert app.rows() == [f"{attempt_id}|demo|4242|active"]
    seen = (await app.get()).json()["card"]
    assert (seen["last_four"], seen["expiry_month"], seen["expiry_year"]) == (
        "4242",
        12,
        2030,
    )
    assert app.events() == [
        ("billing_card.consent_given", {"version": "2026-12-31"}),
        ("billing_card.returned", {}),
    ]
    (who,) = billing.target.sql(
        "select actor_user_id || '|' || target_id from public.audit_events "
        f"where business_id = '{billing.business}' "
        "and action = 'billing_card.consent_given' and created_at is not null"
    )
    assert who == f"{billing.users[0].id}|{attempt_id}"
    # no token in a job's arguments, an audit payload or a log line
    everything = (
        json.dumps([j.stored for j in app.queue.jobs])
        + "".join(billing.target.sql("select payload::text from public.audit_events"))
        + logged(caplog)
    )
    assert "demo-approve" not in everything.replace("demo-setup-approve", "")


@pytest.mark.parametrize(
    "body", [{}, {"consent_version": "2026-01-01"}, {"consent_version": True}]
)
async def test_without_the_consent_nothing_starts(
    billing: Billing,
    throwaway: Target,
    made: list[Cards],
    body: dict[str, Any],
) -> None:
    port = DemoPayments()
    app = cards(made, billing, throwaway, port)
    assert (await app.post("/setup", body)).status_code == 422
    assert port.calls == [] and app.events() == []


async def test_a_new_card_replaces_the_old_one_and_only_it_is_charged(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    port = DemoPayments()
    app = cards(made, billing, throwaway, port)
    pay: Pay = await ready(billing, port, card=False)
    pay.keyring = KEYRING
    first = await app.add("decline")
    second = await app.add("approve")
    assert app.rows() == [
        f"{first}|demo|0002|replaced",
        f"{second}|demo|4242|active",
    ]
    await pay.collect(T0)
    assert billing.target.sql(
        "select payment_method_id || '|' || status from public.billing_charges "
        f"where business_id = '{billing.business}'"
    ) == [f"{second}|succeeded"]


async def test_after_a_declined_charge_a_new_card_is_charged_at_once(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    port = DemoPayments()
    app = cards(made, billing, throwaway, port)
    pay: Pay = await ready(billing, port, card=False)
    pay.keyring = KEYRING
    await app.add("decline")
    await pay.collect(T0)
    assert pay.rows()[-1][1:3] == ["failed", "declined"]
    assert billing.status() == ["past_due"]
    assert await app.payment() == ("retrying", False, False)
    await app.add("approve")
    # The failure was the old card's: the screen is told the new one is still to try.
    assert await app.payment() == ("retrying", False, True)
    await pay.collect(T0 + MINUTE)
    assert pay.rows()[-1][1] == "succeeded" and billing.status() == ["active"]
    assert await app.payment() == ("paid", False, False)


async def test_a_statement_out_of_tries_says_so_and_no_new_card_is_charged_for_it(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    port = DemoPayments()
    app = cards(made, billing, throwaway, port)
    pay: Pay = await ready(billing, port, card=False)
    pay.keyring = KEYRING
    for attempt in range(MAX_ATTEMPTS):
        await app.add("decline")
        await pay.collect(T0 + attempt * MINUTE)
    assert len(pay.rows()) == MAX_ATTEMPTS
    assert await app.payment() == ("exhausted", True, False)
    await app.add("approve")  # adding stays possible
    await pay.collect(T0 + 2 * MAX_ATTEMPTS * MINUTE)
    assert len(pay.rows()) == MAX_ATTEMPTS
    assert await app.payment() == ("exhausted", True, False)


async def test_a_second_return_saves_one_card_even_after_a_newer_one(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    attempt = await app.choose(await app.start())
    first = await app.finish(attempt)
    await app.finish(attempt)  # the browser came back twice before the worker ran
    await app.work()
    assert app.rows() == [f"{first}|demo|4242|active"]
    second = await app.add("decline")
    await app.finish(attempt)  # and once more, after the card was replaced
    await app.work()
    assert app.rows() == [
        f"{first}|demo|4242|replaced",
        f"{second}|demo|0002|active",
    ]
    # An old address never says a replaced card is the one that is charged.
    assert await app.state(first) == "superseded"
    assert await app.state(second) == "saved"


async def test_one_attempt_queues_one_job_however_often_it_comes_back(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    attempt = await app.choose(await app.start())
    ids = await asyncio.gather(*(app.finish(attempt) for _ in range(5)))
    ids += [await app.finish(attempt) for _ in range(5)]
    assert len(set(ids)) == 1 and len(app.queue.jobs) == 1


async def test_an_older_attempt_never_replaces_a_newer_card(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    older = await app.choose(await app.start())
    newer = await app.add("decline")
    older_id = await app.finish(older)
    await app.work()
    assert app.rows() == [f"{newer}|demo|0002|active"]
    assert await app.state(older_id) == "superseded"
    assert app.events()[-1] == ("billing_card.setup_failed", {"code": "superseded"})


async def test_an_attempt_overtaken_while_the_provider_answers_saves_nothing(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    class Overtaken(DemoPayments):
        between: Callable[[], Awaitable[None]] | None = None

        async def complete_card_setup(self, reference: str) -> PaymentMethodInfo:
            info = await super().complete_card_setup(reference)
            if self.between is not None:
                hook, self.between = self.between, None
                await hook()
            return info

    port = Overtaken()
    app = cards(made, billing, throwaway, port)
    older = await app.finish(await app.choose(await app.start()))
    newer: list[str] = []

    async def newer_is_saved() -> None:
        newer.append(await app.finish(await app.choose(await app.start())))
        await app.run_again(app.queue.jobs[-1])

    port.between = newer_is_saved
    await app.work()
    assert app.rows() == [f"{newer[0]}|demo|4242|active"]
    assert await app.state(older) == "superseded"


async def test_an_attempt_whose_job_is_lost_or_late_ends_as_failed_and_saves_nothing(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    attempt_id = await app.finish(await app.choose(await app.start()))
    app.clock.now += timedelta(minutes=40)
    assert await app.state(attempt_id) == "saving"
    app.clock.now += timedelta(minutes=2)
    assert await app.state(attempt_id) == "failed"
    # The job turns up after all, an hour after the start: it may no longer save.
    payload = app.queue.jobs[-1].stored["payload"]
    started = datetime.fromisoformat(payload["started_at"])
    payload["started_at"] = (started - timedelta(hours=1)).isoformat()
    await app.work()
    assert app.rows() == []
    assert app.events()[-1] == ("billing_card.setup_failed", {"code": "too_late"})


async def test_two_runs_at_once_save_one_card_and_neither_fails(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    # Both ask the provider before either saves: the hardest overlap.
    both = asyncio.Barrier(2)

    class Together(DemoPayments):
        async def complete_card_setup(self, reference: str) -> PaymentMethodInfo:
            info = await super().complete_card_setup(reference)
            async with asyncio.timeout(10):
                await both.wait()
            return info

    app = cards(made, billing, throwaway, Together())
    attempt = await app.choose(await app.start())
    attempt_id = await app.finish(attempt)

    (job,) = app.queue.jobs
    await asyncio.gather(app.run_again(job), app.run_again(job))
    assert app.rows() == [f"{attempt_id}|demo|4242|active"]


async def test_a_setup_nobody_finished_fails_and_leaves_the_card_as_it_was(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    card = await app.add()
    attempt_id = await app.finish(await app.start())  # back with nothing chosen
    await app.work()
    assert await app.state(attempt_id) == "failed"
    assert app.rows() == [f"{card}|demo|4242|active"]
    assert app.events()[-1] == ("billing_card.setup_failed", {"code": "not_found"})
    assert [j.status.value for j in app.queue.jobs][-1] == "succeeded"


@pytest.mark.parametrize(("failures", "state"), [(2, "saved"), (3, "failed")])
async def test_a_lookup_with_no_answer_is_tried_three_times(
    billing: Billing,
    throwaway: Target,
    made: list[Cards],
    caplog: pytest.LogCaptureFixture,
    failures: int,
    state: str,
) -> None:
    caplog.set_level(logging.DEBUG)

    class Flaky(DemoPayments):
        left = failures

        async def complete_card_setup(self, reference: str) -> PaymentMethodInfo:
            if self.left:
                self.left -= 1
                raise RuntimeError("secret-token-in-an-error")
            return await super().complete_card_setup(reference)

    app = cards(made, billing, throwaway, Flaky())
    attempt_id = await app.add()
    assert await app.state(attempt_id) == state
    assert app.queue.jobs[-1].attempts == 3
    assert app.queue.jobs[-1].status.value == "succeeded"
    assert len(app.rows()) == (1 if state == "saved" else 0)
    if state == "failed":
        assert app.events()[-1] == ("billing_card.setup_failed", {"code": "no_answer"})
    assert "secret-token-in-an-error" not in logged(caplog)


async def test_a_worker_with_no_gateway_ends_the_attempt_as_failed(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    attempt_id = await app.finish(await app.choose(await app.start()))
    configure_payments(None, KEYRING)
    await app.work()
    assert await app.state(attempt_id) == "failed" and app.rows() == []
    assert app.events()[-1] == ("billing_card.setup_failed", {"code": "unavailable"})


async def test_the_provider_is_asked_with_no_transaction_open(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    held: list[int] = []

    class Watched(DemoPayments):
        async def start_card_setup(self, business_id: UUID, url: str) -> CardSetup:
            held.append(billing.api_engine.pool.checkedout())  # type: ignore[attr-defined]
            return await super().start_card_setup(business_id, url)

        async def complete_card_setup(self, reference: str) -> PaymentMethodInfo:
            held.append(billing.engine.pool.checkedout())  # type: ignore[attr-defined]
            return await super().complete_card_setup(reference)

    app = cards(made, billing, throwaway, Watched())
    await app.add()
    # The worker holds the job's own transaction, which has written and locked nothing,
    # and none of the handler's.
    assert held == [0, 1]


async def test_a_provider_that_fails_at_the_start_leaves_nothing(
    billing: Billing,
    throwaway: Target,
    made: list[Cards],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    class Down(DemoPayments):
        async def start_card_setup(self, business_id: UUID, url: str) -> CardSetup:
            raise RuntimeError("secret-token-in-an-error")

    app = cards(made, billing, throwaway, Down())
    answer = await app.post("/setup", CONSENT)
    assert answer.status_code == 503, answer.text
    assert answer.json()["error"]["code"] == "unavailable"
    assert app.events() == [] and app.queue.jobs == []
    assert "secret-token-in-an-error" not in logged(caplog) + answer.text


async def test_with_a_real_gateway_there_is_no_test_page(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway, FakePayments())
    assert (await app.get()).json()["adding"] == "provider"
    attempt = await app.start()
    chosen = await app.post("/test", {"attempt": attempt, "outcome": "approve"})
    assert chosen.status_code == 404, chosen.text


async def test_an_administrator_adds_a_card(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    member(billing, "administrator")
    attempt_id = await app.add("approve", who=1)
    assert app.rows() == [f"{attempt_id}|demo|4242|active"]
    assert await app.state(attempt_id, who=1) == "saved"
    assert billing.target.sql(
        "select distinct actor_user_id from public.audit_events "
        f"where business_id = '{billing.business}' and action like 'billing_card.%'"
    ) == [str(billing.users[1].id)]


async def test_the_real_api_process_can_queue_the_card_job(
    billing: Billing,
    throwaway: Target,
    made: list[Cards],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = throwaway.settings.model_copy(
        update={
            "connection_credentials_key": SecretStr(KEY),
            "payments_demo": True,
            "app_env": "local",
        }
    )
    monkeypatch.setattr("aibos_api.app.load_settings", lambda: settings)
    # Given nothing, so the queue is the one `make start` gets.
    app = Cards(billing, throwaway, None, app=create_app())
    made.append(app)
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    try:
        await app.finish(await app.choose(await app.start()))
        assert throwaway.sql(
            "select task_name from procrastinate.procrastinate_jobs"
        ) == ["billing.save_card"]
    finally:
        throwaway.sql("delete from procrastinate.procrastinate_jobs")


async def test_an_attempt_that_is_late_altered_or_not_the_callers_saves_nothing(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    attempt = await app.choose(await app.start())
    billing.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{billing.business}', '{billing.users[1].id}', 'administrator')"
    )
    other = (await app.post("/finish", {"attempt": attempt}, who=1)).json()
    assert other == {"status": "invalid", "attempt_id": None}
    altered = attempt[:-4] + ("AAAA" if attempt[-4:] != "AAAA" else "BBBB")
    assert (await app.post("/finish", {"attempt": altered})).json() == {
        "status": "invalid",
        "attempt_id": None,
    }
    app.clock.now += timedelta(minutes=30)
    assert (await app.post("/finish", {"attempt": attempt})).json() == {
        "status": "expired",
        "attempt_id": None,
    }
    late = await app.post("/test", {"attempt": attempt, "outcome": "approve"})
    assert late.json() == {"status": "expired", "attempt": None}
    assert app.queue.jobs == [] and app.rows() == []


async def test_another_business_can_neither_finish_nor_learn_of_an_attempt(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    app = cards(made, billing, throwaway)
    saved = await app.add()
    attempt = await app.choose(await app.start())
    (other,) = seed(throwaway, Seed(billing.users[1].id, "B", role="owner"))
    theirs = f"/v1/businesses/{other}/billing/card"
    headers = bearer(billing.users[1])
    finished = await app.client.post(
        theirs + "/finish", json={"attempt": attempt}, headers=headers
    )
    assert finished.json() == {"status": "invalid", "attempt_id": None}
    for asked in (saved, str(uuid4())):
        state = await app.client.get(f"{theirs}/setup/{asked}", headers=headers)
        assert state.json() == {"state": "saving"}
    await app.work()
    assert len(app.rows()) == 1


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_only_an_owner_or_an_administrator_can_start_or_finish(
    billing: Billing, throwaway: Target, made: list[Cards], role: str
) -> None:
    app = cards(made, billing, throwaway)
    attempt = await app.start()
    routes = (
        ("/setup", CONSENT),
        ("/finish", {"attempt": attempt}),
        ("/test", {"attempt": attempt, "outcome": "approve"}),
    )
    # A stranger: the business does not exist for them.
    for tail, body in routes:
        assert (await app.post(tail, body, who=1)).status_code == 404
    assert (await app.get(f"/setup/{uuid4()}", who=1)).status_code == 404
    # Signed out.
    assert (await app.client.post(app.base + "/setup", json=CONSENT)).status_code == 401
    billing.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{billing.business}', '{billing.users[1].id}', '{role}')"
    )
    for tail, body in routes:
        assert (await app.post(tail, body, who=1)).status_code == 403
    assert (await app.get(f"/setup/{uuid4()}", who=1)).status_code == 403
    assert app.queue.jobs == [] and len(app.events()) == 1


async def test_with_no_gateway_or_no_key_no_card_can_be_added(
    billing: Billing, throwaway: Target, made: list[Cards]
) -> None:
    for port, key in ((None, KEY), (DemoPayments(), "")):
        app = Cards(billing, throwaway, port, key=key)
        made.append(app)
        assert (await app.get()).json() == {"card": None, "adding": "unavailable"}
        for tail, body in (("/setup", CONSENT), ("/finish", {"attempt": "x"})):
            answer = await app.post(tail, body)
            assert answer.status_code == 503, answer.text
            assert answer.json()["error"]["code"] == "unavailable"
        chosen = await app.post("/test", {"attempt": "x", "outcome": "approve"})
        assert chosen.status_code == 404
        assert app.events() == [] and app.queue.jobs == []
