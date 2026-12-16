"""A business's billing account and subscription on a throwaway database (T452):
the state machine and its audit events, a trial's refusals, the demo's repeatable trial,
and the three routes. The writes run as the job principal (`business_scope`), as the
billing service does; the reads and the details run as a member, through RLS. THROWAWAY
ONLY (the T315 database with the job role). The tables' grants are the tenant-isolation
suite's.
"""

import importlib.util
import json
import sys
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import business_scope
from aibos_api.modules.billing.subscriptions import (
    EDGES,
    TRIAL_DAYS,
    Status,
    SubscriptionExists,
    TransitionRefused,
    UnknownPrice,
    read_live,
    start_trial,
    transition,
)
from aibos_api.modules.identity.businesses import BusinessView, Category, Role
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Seed, Target, bearer, seed
from tests.integration.test_channel_tables import built, throwaway
from tests.support.throwaway_db import JobPrincipal

__all__ = ["built", "throwaway"]

pytestmark = pytest.mark.anyio

PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"
YEARLY = "plan.placeholder.yearly.ils.v1"
TODAY = date(2027, 3, 1)


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


class Billing:
    """A business of user A (the owner), and the job principal's scope for it."""

    def __init__(
        self,
        target: Target,
        users: AuthUsers,
        engine: AsyncEngine,
        job_role: str,
        role: str = "owner",
    ) -> None:
        self.target, self.engine, self.users, self.job_role = (
            target,
            engine,
            users,
            job_role,
        )
        (self.business,) = seed(target, Seed(users[0].id, "A", role=role))
        self.scope = business_scope(engine, job_role=job_role)

    def audit(self) -> list[tuple[str, dict[str, Any]]]:
        """The business's billing audit events, oldest first: action and payload."""
        rows = self.target.sql(
            "select action, payload from public.audit_events "
            f"where business_id = '{self.business}' and action like 'billing_%' "
            "order by created_at, ctid"
        )
        return [(r.split("|", 1)[0], json.loads(r.split("|", 1)[1])) for r in rows]

    async def start(self, prices: list[str] | None = None) -> Any:
        async with self.scope(self.business) as session:
            return await start_trial(
                session, self.business, [PLAN] if prices is None else prices, TODAY
            )

    def status(self) -> list[str]:
        return self.target.sql(
            "select status from public.billing_subscriptions "
            f"where business_id = '{self.business}' order by created_at"
        )


@pytest.fixture
def billing(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Billing:
    return Billing(throwaway, auth_users, engine, built[1].role)


# --- start_trial ------------------------------------------------------------------


async def test_a_trial_starts_with_its_items_and_one_audit_event(
    billing: Billing,
) -> None:
    subscription = await billing.start([PLAN, ADDON])
    assert subscription.status is Status.TRIALING
    assert subscription.anchor_date == TODAY and subscription.catalog_version == 1
    # Local midnight in Asia/Jerusalem (UTC+2 in March), TRIAL_DAYS later.
    # Local midnight in Asia/Jerusalem (UTC+2 on 15 March), TRIAL_DAYS after the anchor.
    assert TRIAL_DAYS == 14
    assert subscription.trial_ends_at == datetime(2027, 3, 14, 22, 0, tzinfo=UTC)
    async with billing.scope(billing.business) as session:
        live = await read_live(session, billing.business)
    assert live is not None
    _, items = live
    assert [i.price_id for i in items] == [ADDON, PLAN]
    assert all(i.quantity == 1 and i.active_from == TODAY for i in items)
    assert billing.audit() == [
        (
            "billing_subscription.started",
            {"status": "trialing", "items": 2, "catalog": 1},
        )
    ]


@pytest.mark.parametrize(
    "prices",
    [
        ["plan.placeholder.monthly.ils.v9"],  # not in the catalog
        [PLAN, "plan.nope.monthly.ils.v1"],
        [],  # no plan
        [ADDON],  # an add-on alone
        [PLAN, YEARLY],  # two plans
        [PLAN, PLAN],  # a repeat
        [YEARLY, ADDON],  # mixed cycles
    ],
)
async def test_a_trial_refuses_an_unknown_or_unsellable_set_and_writes_nothing(
    billing: Billing, prices: list[str]
) -> None:
    with pytest.raises(UnknownPrice):
        await billing.start(prices)
    assert billing.status() == [] and billing.audit() == []


async def test_a_second_live_subscription_is_refused_until_the_first_is_canceled(
    billing: Billing,
) -> None:
    first = await billing.start()
    with pytest.raises(SubscriptionExists):
        await billing.start()
    assert billing.status() == ["trialing"]
    async with billing.scope(billing.business) as session:
        await transition(session, first, Status.CANCELED, "owner_request")
    await billing.start()  # a canceled one is history, not live
    assert sorted(billing.status()) == ["canceled", "trialing"]


# --- transition --------------------------------------------------


@pytest.mark.parametrize("current", list(Status))
@pytest.mark.parametrize("to", list(Status))
async def test_a_move_follows_the_edge_table_and_writes_one_event_or_none(
    billing: Billing, current: Status, to: Status
) -> None:
    subscription = await billing.start()
    canceled = "now()" if current is Status.CANCELED else "null"
    billing.target.sql(
        f"update public.billing_subscriptions set status = '{current.value}', "
        f"canceled_at = {canceled} where business_id = '{billing.business}'"
    )
    before = billing.audit()
    async with billing.scope(billing.business) as session:
        if to in EDGES[current]:
            moved = await transition(session, subscription, to, "test_reason")
            assert moved.status is to
            assert (moved.canceled_at is not None) == (to is Status.CANCELED)
        else:
            with pytest.raises(TransitionRefused):
                await transition(session, subscription, to, "test_reason")
    after = billing.audit()
    if to in EDGES[current]:
        assert after[len(before) :] == [
            (
                "billing_subscription.moved",
                {"from": current.value, "to": to.value, "reason": "test_reason"},
            )
        ]
        assert billing.status() == [to.value]
    else:
        assert after == before and billing.status() == [current.value]


# --- the demo's trial --------------------------------------------


def load_demo_script() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts/demo_salon.py"
    spec = importlib.util.spec_from_file_location("demo_salon", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_salon"] = module
    spec.loader.exec_module(module)
    return module


async def test_the_demo_gives_the_salon_one_trial_however_often_it_runs(
    billing: Billing, engine: AsyncEngine
) -> None:
    demo = load_demo_script()
    business = BusinessView(
        id=billing.business,
        name="A",
        time_zone="Asia/Jerusalem",
        category=Category.HAIR_SALON,
        role=Role.OWNER,
        created_at=datetime.now(UTC),
    )
    runs = [
        await demo.ensure_trial(engine, business, job_role=billing.job_role)
        for _ in range(2)
    ]
    assert runs == ["started", "kept"]
    assert billing.status() == ["trialing"]
    assert [a for a, _ in billing.audit()] == ["billing_subscription.started"]
    assert demo.DEMO_PLAN == PLAN


# --- the routes --------------------------------------------------


class Api:
    def __init__(self, billing: Billing, throwaway: Target, member: Any) -> None:
        self.base = f"/v1/businesses/{billing.business}/billing"
        app = create_app(throwaway.settings)
        app.state.session_factory = create_session_factory(billing.engine)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://t")
        self.headers = bearer(member)

    async def get(self, tail: str = "") -> httpx.Response:
        return await self.client.get(self.base + tail, headers=self.headers)

    async def put(self, body: dict[str, Any]) -> httpx.Response:
        return await self.client.put(
            self.base + "/account", json=body, headers=self.headers
        )


@pytest.fixture
async def api(billing: Billing, throwaway: Target) -> AsyncIterator[Api]:
    made = Api(billing, throwaway, billing.users[0])
    try:
        yield made
    finally:
        await made.client.aclose()


async def test_the_screen_reads_nothing_then_the_trial_with_its_period_and_prices(
    billing: Billing, api: Api
) -> None:
    empty = await api.get()
    assert empty.status_code == 200
    assert empty.json() == {
        "subscription": None,
        "can_edit_account": True,
        "placeholder_prices": True,
    }
    await billing.start([PLAN, ADDON])
    seen = (await api.get()).json()["subscription"]
    assert seen["status"] == "trialing" and seen["cycle"] == "monthly"
    assert seen["anchor_date"] == "2027-03-01"
    assert seen["period"]["first_day"] == "2027-03-01"
    assert seen["period"]["end_day"] == "2027-04-01"
    prices = {i["price_id"]: i["price"]["amount_minor"] for i in seen["items"]}
    assert set(prices) == {PLAN, ADDON} and all(v > 0 for v in prices.values())


async def test_the_billing_details_save_replace_and_audit_only_a_count(
    billing: Billing, api: Api
) -> None:
    blank = await api.client.get(api.base + "/account", headers=api.headers)
    assert blank.status_code == 200
    assert blank.json() == {
        "legal_name": None,
        "tax_number": None,
        "address": None,
        "billing_email": None,
        "currency": "ILS",
    }
    saved = await api.put(
        {
            "legal_name": " מספרת דנה בע״מ ",
            "tax_number": "51-234567-8",
            "address": "הרצל 1, תל אביב",
            "billing_email": "billing@example.com",
        }
    )
    assert saved.status_code == 200
    assert saved.json()["legal_name"] == "מספרת דנה בע״מ"
    assert saved.json()["tax_number"] == "512345678"
    # A second save replaces: what is left out is cleared.
    again = await api.put({"legal_name": "דנה"})
    assert again.json()["tax_number"] is None and again.json()["currency"] == "ILS"
    assert billing.audit() == [
        ("billing_account.updated", {"filled": 4}),
        ("billing_account.updated", {"filled": 1}),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"tax_number": "12345"},
        {"tax_number": "12345678x"},
        {"billing_email": "not an email"},
        {"legal_name": "x" * 201},
        {"currency": "USD"},
    ],
)
async def test_bad_billing_details_are_a_422_and_save_nothing(
    billing: Billing, api: Api, body: dict[str, Any]
) -> None:
    refused = await api.put(body)
    assert refused.status_code == 422
    assert billing.audit() == []


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_a_viewer_or_operator_sees_the_plan_but_not_the_details(
    billing: Billing,
    throwaway: Target,
    engine: AsyncEngine,
    role: str,
) -> None:
    member = billing.users[1]
    throwaway.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{billing.business}', '{member.id}', '{role}')"
    )
    await billing.start()
    other = Api(billing, throwaway, member)
    try:
        seen = await other.get()
        assert seen.status_code == 200
        assert seen.json()["can_edit_account"] is False
        assert seen.json()["subscription"]["status"] == "trialing"
        assert (await other.get("/account")).status_code == 403
        assert (await other.put({"legal_name": "x"})).status_code == 403
    finally:
        await other.client.aclose()
    assert billing.audit() == [
        (
            "billing_subscription.started",
            {"status": "trialing", "items": 1, "catalog": 1},
        )
    ]


async def test_a_stranger_gets_not_found_on_all_three_routes(
    billing: Billing, throwaway: Target
) -> None:
    other = Api(billing, throwaway, billing.users[1])  # a user, not a member
    try:
        assert (await other.get()).status_code == 404
        assert (await other.get("/account")).status_code == 404
        assert (await other.put({"legal_name": "x"})).status_code == 404
    finally:
        await other.client.aclose()
