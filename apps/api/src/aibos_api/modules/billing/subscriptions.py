"""A business's subscription and its state machine (T452, ADR-038).

One live (not canceled) subscription per business, with the catalog price ids it was
sold as items. The status moves only along `EDGES`, a literal table; every start and
every move writes one audit event in the same transaction as the change.

WHO CALLS THIS. The functions here write, so they run in a session that may: the job
principal's (`core.jobs.business.business_scope`) or a test's. No `authenticated`
privilege writes a subscription or an item (the migration pins it), so a route that
reaches these with a user's session fails with a permission error, which is the point:
a later row's owner action checks `require_role` and then enqueues a job (or calls a
definer function that checks the user's role); it never opens a job scope in the
request.
T043 (ADR-044) closed the API side of that rule: the API's login (`aibos_api`) cannot
become the job role, so no request can open a job scope, and the database enforces it.
What stays is the worker login's trust boundary (D6, accepted by the owner on
2026-12-18): code running on the worker's login can become the job role for any
business.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.catalog import Catalog, Price, load_catalog
from aibos_api.modules.billing.periods import Cycle, Period, period_at, period_number
from aibos_api.modules.identity.businesses import business_zone

__all__ = [
    "EDGES",
    "TRIAL_DAYS",
    "Item",
    "NoSubscription",
    "Status",
    "Subscription",
    "SubscriptionExists",
    "TransitionRefused",
    "UnknownPrice",
    "current_period",
    "items_overlapping",
    "lock_live",
    "read_live",
    "set_next_close",
    "start_trial",
    "transition",
    "zone_of",
]

# The length of a trial in local days. An invented number, like the placeholder catalog.
TRIAL_DAYS = 14


class Status(StrEnum):
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    SUSPENDED = "suspended"
    CANCELED = "canceled"


# The allowed edges, written out. Anything not listed is refused, `canceled` is final.
EDGES: dict[Status, frozenset[Status]] = {
    Status.TRIALING: frozenset({Status.ACTIVE, Status.CANCELED}),
    Status.ACTIVE: frozenset({Status.PAST_DUE, Status.CANCELED}),
    Status.PAST_DUE: frozenset({Status.ACTIVE, Status.SUSPENDED, Status.CANCELED}),
    Status.SUSPENDED: frozenset({Status.ACTIVE, Status.CANCELED}),
    Status.CANCELED: frozenset(),
}


class UnknownPrice(ValueError):
    """A price id the catalog does not hold, or a set of prices that cannot be sold
    together (no plan, two plans, mixed cycles or currencies, a repeat)."""


class SubscriptionExists(Exception):
    """The business already has a live (not canceled) subscription."""


class NoSubscription(Exception):
    """The subscription is not there (another business's, or gone)."""


class TransitionRefused(Exception):
    """The edge is not in `EDGES`. `current` and `to` are the two statuses."""

    def __init__(self, current: Status, to: Status) -> None:
        super().__init__(f"{current.value} -> {to.value} is not an allowed move")
        self.current = current
        self.to = to


@dataclass(frozen=True, slots=True)
class Subscription:
    id: uuid.UUID
    business_id: uuid.UUID
    status: Status
    cycle: Cycle
    anchor_date: date
    catalog_version: int
    trial_ends_at: datetime | None
    canceled_at: datetime | None


@dataclass(frozen=True, slots=True)
class Item:
    id: uuid.UUID
    price_id: str
    quantity: int
    active_from: date
    active_to: date | None


_COLUMNS = (
    "id, business_id, status, cycle, anchor_date, catalog_version, trial_ends_at, "
    "canceled_at"
)


def _subscription(row: Row[Any] | tuple[Any, ...]) -> Subscription:
    (id_, business_id, status, cycle, anchor, version, trial_ends, canceled) = tuple(
        row
    )
    return Subscription(
        id_,
        business_id,
        Status(status),
        Cycle(cycle),
        anchor,
        version,
        trial_ends,
        canceled,
    )


def _sellable(catalog: Catalog, price_ids: list[str]) -> list[Price]:
    """The catalog's prices for `price_ids`: each known, none twice, exactly one plan,
    and one cycle and one currency throughout."""
    if len(set(price_ids)) != len(price_ids):
        raise UnknownPrice("a price is listed twice")
    prices: list[Price] = []
    for price_id in price_ids:
        try:
            prices.append(catalog.price(price_id))
        except KeyError:
            raise UnknownPrice("a price id is not in the catalog") from None
    if sum(p.kind == "plan" for p in prices) != 1:
        raise UnknownPrice("a subscription has exactly one plan price")
    if len({p.cycle for p in prices}) != 1 or len({p.currency for p in prices}) != 1:
        raise UnknownPrice("the prices must share one cycle and one currency")
    return prices


async def _zone(session: AsyncSession, business_id: uuid.UUID) -> ZoneInfo:
    name = (
        await session.execute(
            text("select time_zone from public.businesses where id = :b"),
            {"b": business_id},
        )
    ).scalar_one_or_none()
    if name is None:
        raise NoSubscription("no such business")
    return business_zone(name)


zone_of = _zone  # the business's zone, for the statements' windows (T455)

_ONE_LIVE = "billing_subscriptions_one_live"


def _lost_the_race(error: IntegrityError) -> bool:
    """A unique violation (23505) of the one-live index and nothing else."""
    driver = error.orig
    diag = getattr(driver, "diag", None)
    return (
        getattr(driver, "sqlstate", None) == "23505"
        and getattr(diag, "constraint_name", None) == _ONE_LIVE
    )


async def start_trial(
    session: AsyncSession,
    business_id: uuid.UUID,
    price_ids: list[str],
    today: date,
    *,
    catalog: Catalog | None = None,
) -> Subscription:
    """Start the business's trial on `price_ids` (one plan and any add-ons of the
    catalog), anchored at the local date `today`. The trial ends `TRIAL_DAYS` local days
    later. Refuses an unknown or unsellable set (`UnknownPrice`) and a second live
    subscription (`SubscriptionExists`); writes one `billing_subscription.started`."""
    catalog = catalog or load_catalog()
    prices = _sellable(catalog, price_ids)
    zone = await _zone(session, business_id)
    live = (
        await session.execute(
            text(
                "select 1 from public.billing_subscriptions "
                "where business_id = :b and status <> 'canceled'"
            ),
            {"b": business_id},
        )
    ).first()
    if live is not None:
        raise SubscriptionExists("the business already has a live subscription")
    ends = datetime.combine(today + timedelta(days=TRIAL_DAYS), time(0), tzinfo=zone)
    try:
        async with session.begin_nested():
            row = (
                await session.execute(
                    text(
                        "insert into public.billing_subscriptions (business_id, "
                        "status, cycle, anchor_date, catalog_version, "
                        "trial_ends_at) "
                        "values (:b, 'trialing', :cycle, :anchor, :version, :ends) "
                        f"returning {_COLUMNS}"
                    ),
                    {
                        "b": business_id,
                        "cycle": prices[0].cycle.value,
                        "anchor": today,
                        "version": catalog.version,
                        "ends": ends.astimezone(UTC),
                    },
                )
            ).one()
            subscription = _subscription(row)
            for price in prices:
                await session.execute(
                    text(
                        "insert into public.billing_subscription_items (business_id, "
                        "subscription_id, price_id, quantity, active_from) "
                        "values (:b, :s, :price, 1, :from)"
                    ),
                    {
                        "b": business_id,
                        "s": subscription.id,
                        "price": price.id,
                        "from": today,
                    },
                )
    except IntegrityError as error:
        # Only the unique index of one live row, lost to a concurrent start, is a second
        # subscription; any other violation is a fault and goes on as it is.
        if not _lost_the_race(error):
            raise
        raise SubscriptionExists(
            "the business already has a live subscription"
        ) from None
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_SUBSCRIPTION_STARTED,
        target_type=AuditTarget.BILLING_SUBSCRIPTION,
        target_id=subscription.id,
        payload={
            "status": "trialing",
            "items": len(prices),
            "catalog": catalog.version,
        },
    )
    return subscription


async def transition(
    session: AsyncSession,
    subscription: Subscription,
    to: Status,
    reason: str,
) -> Subscription:
    """Move the subscription to `to` if `EDGES` allows it from its status in the
    database now (the object passed may be stale). Writes one
    `billing_subscription.moved` with the two statuses and `reason`, a short code
    (`payment_succeeded`, `owner_request`, ...). `canceled` stamps `canceled_at`.
    Refuses with `TransitionRefused`; writes nothing then."""
    # `canceled` is final, and the database hides a canceled row from the job's
    # UPDATE (its policy), so a lock on it finds nothing: read it plainly first.
    where = {"b": subscription.business_id, "id": subscription.id}
    seen = (
        await session.execute(
            text(
                "select status from public.billing_subscriptions "
                "where business_id = :b and id = :id"
            ),
            where,
        )
    ).scalar_one_or_none()
    if seen is None:
        raise NoSubscription("no such subscription")
    if Status(seen) is Status.CANCELED:
        raise TransitionRefused(Status.CANCELED, to)
    # Then the row is locked, so two moves cannot both read the same status. A row
    # that was canceled in between is no longer there to lock.
    current = (
        await session.execute(
            text(
                "select status from public.billing_subscriptions "
                "where business_id = :b and id = :id for update"
            ),
            where,
        )
    ).scalar_one_or_none()
    if current is None:
        raise TransitionRefused(Status.CANCELED, to)
    current_status = Status(current)
    if to not in EDGES[current_status]:
        raise TransitionRefused(current_status, to)
    row = (
        await session.execute(
            text(
                "update public.billing_subscriptions set status = :to, "
                "canceled_at = case when :to = 'canceled' then now() else canceled_at "
                "end, updated_at = now() "
                f"where business_id = :b and id = :id returning {_COLUMNS}"
            ),
            {"to": to.value, "b": subscription.business_id, "id": subscription.id},
        )
    ).one()
    await record(
        session,
        business_id=subscription.business_id,
        action=AuditAction.BILLING_SUBSCRIPTION_MOVED,
        target_type=AuditTarget.BILLING_SUBSCRIPTION,
        target_id=subscription.id,
        payload={"from": current_status.value, "to": to.value, "reason": reason},
    )
    return _subscription(row)


async def read_live(
    session: AsyncSession, business_id: uuid.UUID
) -> tuple[Subscription, list[Item]] | None:
    """The business's live subscription and its open items, or None. Any session that
    may read the tables (a member's, the job's)."""
    row = (
        await session.execute(
            text(
                f"select {_COLUMNS} from public.billing_subscriptions "
                "where business_id = :b and status <> 'canceled'"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    if row is None:
        return None
    subscription = _subscription(row)
    items = (
        await session.execute(
            text(
                "select id, price_id, quantity, active_from, active_to "
                "from public.billing_subscription_items "
                "where business_id = :b and subscription_id = :s and active_to is null "
                "order by price_id"
            ),
            {"b": business_id, "s": subscription.id},
        )
    ).all()
    return subscription, [Item(*tuple(i)) for i in items]


async def lock_live(
    session: AsyncSession, business_id: uuid.UUID
) -> tuple[Subscription, datetime | None] | None:
    """The live subscription, row-locked until the transaction ends, with its
    `next_close_at` (the period close, T455), or None. A job principal's session: the
    lock needs UPDATE on the row."""
    row = (
        await session.execute(
            text(
                f"select {_COLUMNS}, next_close_at from public.billing_subscriptions "
                "where business_id = :b and status <> 'canceled' for update"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    if row is None:
        return None
    values = tuple(row)
    return _subscription(values[:-1]), values[-1]


async def set_next_close(
    session: AsyncSession, subscription: Subscription, at: datetime
) -> None:
    """Set when the subscription is next due for a close (an aware instant)."""
    if at.tzinfo is None:
        raise ValueError("next_close_at is an aware instant")
    await session.execute(
        text(
            "update public.billing_subscriptions set next_close_at = :at "
            "where business_id = :b and id = :id"
        ),
        {"at": at, "b": subscription.business_id, "id": subscription.id},
    )


async def items_overlapping(
    session: AsyncSession, subscription: Subscription, period: Period
) -> list[Item]:
    """Every item of the subscription active on some local day of `period`, closed or
    open (a statement rates what was sold in its period, not only what is sold now)."""
    rows = (
        await session.execute(
            text(
                "select id, price_id, quantity, active_from, active_to "
                "from public.billing_subscription_items "
                "where business_id = :b and subscription_id = :s "
                "and active_from < :end_day "
                "and (active_to is null or active_to > :first_day) "
                "order by price_id, active_from, id"
            ),
            {
                "b": subscription.business_id,
                "s": subscription.id,
                "first_day": period.first_day,
                "end_day": period.end_day,
            },
        )
    ).all()
    return [Item(*tuple(i)) for i in rows]


async def current_period(
    session: AsyncSession, subscription: Subscription, now: datetime
) -> Period:
    """The period of the subscription that holds `now`, in the business's zone (the
    first one if `now` is before it starts)."""
    zone = await _zone(session, subscription.business_id)
    try:
        return period_at(subscription.anchor_date, subscription.cycle, now, zone)
    except ValueError:
        return period_number(subscription.anchor_date, subscription.cycle, 0, zone)
