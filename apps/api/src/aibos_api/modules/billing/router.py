"""billing's HTTP edge (T452, ADR-038). Only `app.py` imports this.

- `GET .../billing` (any member): the live subscription with its items, their catalog
  prices and the current period, and whether the caller may edit the billing details.
  Read-only: a member never writes a status or a price.
- `GET .../billing/account` and `PUT .../billing/account` (owner, administrator): the
  buyer's details for a tax invoice. `PUT` replaces the four details; an empty one is
  cleared. The database enforces the same roles.
- `GET .../billing/card` (owner, administrator, T457): the card on file, never its
  token. Each statement carries `payment`, its charge's state (paid, checking, ...).
- `GET .../billing/preview` and `GET .../billing/statements` (owner, administrator,
  T455):
  what the current period would cost now (computed by `rate()` from the same inputs the
  close uses, never stored, nothing charged), and the closed statements, newest first.
  Money is read by those two roles only (RLS says the same).

A price is shown from the checked-in catalog by its id (ADR-038 decision 6); an id the
catalog no longer holds is shown without its price, never an error.

The subscription also carries this period's usage (T453): per catalog metric, the units
the ledger holds for `[period.start, period.end)` and the units the subscription's items
include over that period (`rating.included_units`, the engine's own arithmetic, prorated
by days). Units only, no money: statements are later. When the items cannot be rated (a
price the catalog lost), `included` is null and the used numbers still show.
"""

import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import text

from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.billing.accounts import (
    ADDRESS_MAX,
    EMAIL,
    EMAIL_MAX,
    LEGAL_NAME_MAX,
    TAX_NUMBER,
    Account,
    AccountDetails,
    read_account,
    save_account,
)
from aibos_api.modules.billing.catalog import Catalog, load_catalog
from aibos_api.modules.billing.charges import held_by_amounts, payment_summaries
from aibos_api.modules.billing.payment_methods import read_card_summary
from aibos_api.modules.billing.periods import Period
from aibos_api.modules.billing.rating import LineKind, RatingError
from aibos_api.modules.billing.statements import (
    Computed,
    StatementLine,
    StatementRow,
    list_statements,
    period_windows,
    pinned_items,
    preview,
)
from aibos_api.modules.billing.subscriptions import (
    Subscription,
    current_period,
    items_overlapping,
    read_live,
)
from aibos_api.modules.billing.usage import usage_totals
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(tags=["billing"])

_BUSINESS = "/v1/businesses/{business_id}/billing"
MEMBERS = frozenset(Role)
ACCOUNT_ROLES = frozenset({Role.OWNER, Role.ADMINISTRATOR})


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PriceView(_Model):
    """A catalog price, before VAT, in minor units."""

    id: str
    kind: Literal["plan", "addon"]
    cycle: Literal["monthly", "yearly"]
    currency: str
    amount_minor: int


class ItemView(_Model):
    id: uuid.UUID
    price_id: str
    quantity: int
    active_from: date
    active_to: date | None
    price: PriceView | None


class PeriodView(_Model):
    """The current period, as local dates and as instants (both half open)."""

    first_day: date
    end_day: date
    start: datetime
    end: datetime


class UsageLine(_Model):
    """One catalog metric in the current period: units used (the ledger) and units
    included (the items' allowances, prorated), null when the items cannot be rated."""

    metric: str
    unit: str
    used: int
    included: int | None


class TrialUseLine(_Model):
    """Units a metric recorded during the trial (not billed unless the catalog gives the
    trial a threshold)."""

    metric: str
    unit: str
    used: int


class SubscriptionView(_Model):
    id: uuid.UUID
    status: Literal["trialing", "active", "past_due", "suspended", "canceled"]
    cycle: Literal["monthly", "yearly"]
    anchor_date: date
    catalog_version: int
    trial_ends_at: datetime | None
    period: PeriodView
    items: list[ItemView]
    usage: list[UsageLine]
    trial_end_day: date | None
    trial_usage: list[TrialUseLine]


class BillingView(_Model):
    """`subscription` is null until one is started. `placeholder_prices`: the catalog
    is invented, so a screen must not present an amount as a real price."""

    subscription: SubscriptionView | None
    can_edit_account: bool
    placeholder_prices: bool


class LineView(_Model):
    """One line of a statement: a charge (a price, and for an overage its metric) or an
    adjustment (negative, with its reason). `amount_minor` is before VAT."""

    kind: Literal["base", "proration", "overage", "trial_overage", "adjustment"]
    price_id: str | None
    metric: str | None
    quantity: int
    amount_minor: int
    currency: str
    reason: str | None


class PreviewView(_Model):
    """What the current period would cost with the usage so far. Not a bill: nothing is
    charged and nothing is stored. `usage` is the billed days' usage against what the
    items include over them; `trial_usage` is the trial's own (empty outside
    period 0)."""

    as_of: datetime
    period: PeriodView
    status: Literal["trialing", "active", "past_due", "suspended", "canceled"]
    trial_end_day: date | None
    currency: str
    lines: list[LineView]
    net_minor: int
    vat_minor: int
    gross_minor: int
    vat_basis_points: int
    carry_forward_minor: int
    limits_exceeded: list[str]
    usage: list[UsageLine]
    trial_usage: list[TrialUseLine]
    placeholder_prices: bool


class PreviewResponse(_Model):
    """`preview` is null until a subscription is started."""

    preview: PreviewView | None


class PaymentView(_Model):
    """Where a statement's payment stands (T457), from its charges: `paid` (with its
    date and tax document number), `checking` (the provider has not answered yet),
    `retrying` (failed; `next_try_at` when set, `reason` the last failure's code),
    `exhausted` (no try left), `refused` (for a person), `held` (an unusual bill,
    for a person to release), `waiting` (not tried yet) and `nothing_to_charge` (no
    amount)."""

    state: Literal[
        "paid",
        "checking",
        "retrying",
        "exhausted",
        "refused",
        "held",
        "ready",
        "waiting",
        "nothing_to_charge",
    ]
    reason: str | None
    next_try_at: datetime | None
    paid_at: datetime | None
    document_number: str | None
    attempts: int


class CardView(_Model):
    """The card on file. Never the token."""

    provider: str
    last_four: str
    expiry_month: int
    expiry_year: int
    added_at: datetime


class CardResponse(_Model):
    """`card` is null until one is saved."""

    card: CardView | None


class StatementView(_Model):
    """One closed period: immutable, written once by the close. `payment` is its
    charge's state, read from the charges (the statement itself never changes)."""

    id: uuid.UUID
    period_number: int
    period: PeriodView
    currency: str
    lines: list[LineView]
    net_minor: int
    vat_minor: int
    gross_minor: int
    vat_basis_points: int
    carry_forward_minor: int
    limits_exceeded: list[str]
    trial_end_day: date | None
    created_at: datetime
    payment: PaymentView


class StatementsView(_Model):
    statements: list[StatementView]
    placeholder_prices: bool


class AccountView(_Model):
    legal_name: str | None
    tax_number: str | None
    address: str | None
    billing_email: str | None
    currency: str


# Unicode categories a detail must not contain, as a business name must not
# (`identity/businesses.py`): `Cc` (control characters, a newline included), `Cs`
# (a lone surrogate), `Cf` (format characters: bidi overrides, zero-width), `Zl`, `Zp`.
_REFUSED = frozenset({"Cc", "Cs", "Cf", "Zl", "Zp"})


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    # Refused before trimming: a newline at the end is a control character too, not
    # something to strip quietly (and a NUL would be a 500 at the database).
    if any(unicodedata.category(char) in _REFUSED for char in value):
        raise ValueError("must not contain control or invisible characters")
    value = value.strip()
    return value or None


class AccountUpdate(_Model):
    """The four details. An absent or empty one is cleared."""

    legal_name: Annotated[str | None, StringConstraints(max_length=LEGAL_NAME_MAX)] = (
        None
    )
    tax_number: Annotated[str | None, StringConstraints(max_length=32)] = None
    address: Annotated[str | None, StringConstraints(max_length=ADDRESS_MAX)] = None
    billing_email: Annotated[str | None, StringConstraints(max_length=EMAIL_MAX)] = None

    @field_validator(
        "legal_name", "tax_number", "address", "billing_email", mode="before"
    )
    @classmethod
    def _trim(cls, value: object) -> object:
        return (
            _blank_to_none(value) if isinstance(value, str) or value is None else value
        )

    @field_validator("tax_number")
    @classmethod
    def _tax_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        digits = re.sub(r"[\s-]", "", value)
        if TAX_NUMBER.fullmatch(digits) is None:
            raise ValueError("a tax id is eight or nine digits")
        return digits

    @field_validator("billing_email")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        if value is not None and EMAIL.fullmatch(value) is None:
            raise ValueError("not an email address")
        return value


def _price(catalog: Catalog, price_id: str) -> PriceView | None:
    try:
        price = catalog.price(price_id)
    except KeyError:
        return None
    return PriceView(
        id=price.id,
        kind=price.kind,
        cycle=price.cycle.value,
        currency=price.currency,
        amount_minor=price.amount_minor,
    )


def _account_view(account: Account) -> AccountView:
    return AccountView(
        legal_name=account.legal_name,
        tax_number=account.tax_number,
        address=account.address,
        billing_email=account.billing_email,
        currency=account.currency,
    )


@router.get(_BUSINESS, responses=BUSINESS_RESPONSES)
async def get_billing(business_id: uuid.UUID, session: UserSessionDep) -> BillingView:
    """The subscription, its items and the current period. Any member."""
    membership = await require_role(session, business_id, MEMBERS)
    catalog = load_catalog()
    live = await read_live(session, business_id)
    subscription: SubscriptionView | None = None
    if live is not None:
        sub, items = live
        period = await current_period(session, sub, await _now(session))
        usage = await _usage(session, catalog, sub, period)
        subscription = SubscriptionView(
            id=sub.id,
            status=sub.status.value,
            cycle=sub.cycle.value,
            anchor_date=sub.anchor_date,
            catalog_version=sub.catalog_version,
            trial_ends_at=sub.trial_ends_at,
            period=PeriodView(
                first_day=period.first_day,
                end_day=period.end_day,
                start=period.start,
                end=period.end,
            ),
            usage=usage.lines,
            trial_end_day=usage.trial_end_day,
            trial_usage=usage.trial_lines,
            items=[
                ItemView(
                    id=i.id,
                    price_id=i.price_id,
                    quantity=i.quantity,
                    active_from=i.active_from,
                    active_to=i.active_to,
                    price=_price(catalog, i.price_id),
                )
                for i in items
            ],
        )
    return BillingView(
        subscription=subscription,
        can_edit_account=membership.role in ACCOUNT_ROLES,
        placeholder_prices=catalog.placeholder,
    )


@dataclass(frozen=True, slots=True)
class UsageCard:
    lines: list[UsageLine]
    trial_end_day: date | None
    trial_lines: list[TrialUseLine]


async def _usage(
    session: UserSessionDep,
    catalog: Catalog,
    subscription: Subscription,
    period: Period,
) -> UsageCard:
    """This period's usage as the engine counts it (`period_windows`, the same call the
    preview and the close make): the paid window against the allowance over the billed
    days, and the trial's own units apart. A line for every catalog metric. When it
    cannot be rated (a price the catalog lost, a trial that does not end at midnight)
    the whole period's units show with no allowance."""
    items = await items_overlapping(session, subscription, period)
    try:
        windows = await period_windows(
            session, subscription, period, pinned_items(items), catalog
        )
    except RatingError:
        used = await usage_totals(
            session, subscription.business_id, period.start, period.end
        )
        return UsageCard(
            [
                UsageLine(
                    metric=m.code, unit=m.unit, used=used.get(m.code, 0), included=None
                )
                for m in catalog.metrics
            ],
            None,
            [],
        )
    return UsageCard(
        [
            UsageLine(
                metric=m.code,
                unit=m.unit,
                used=windows.usage.get(m.code, 0),
                included=windows.included.get(m.code, 0),
            )
            for m in catalog.metrics
        ],
        windows.trial_end_day,
        [
            TrialUseLine(
                metric=m.code, unit=m.unit, used=windows.trial_usage.get(m.code, 0)
            )
            for m in catalog.metrics
        ]
        if windows.trial_end_day is not None
        else [],
    )


async def _now(session: UserSessionDep) -> datetime:
    """The database's clock, so a period never depends on the API machine's."""
    now: datetime = (await session.execute(text("select now()"))).scalar_one()
    return now


@router.get(f"{_BUSINESS}/account", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES})
async def get_billing_account(
    business_id: uuid.UUID, session: UserSessionDep
) -> AccountView:
    """The billing details; empty fields when none were saved. Owner, administrator."""
    await require_role(session, business_id, ACCOUNT_ROLES)
    return _account_view(await read_account(session, business_id))


@router.put(f"{_BUSINESS}/account", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES})
async def update_billing_account(
    business_id: uuid.UUID, body: AccountUpdate, session: UserSessionDep
) -> AccountView:
    """Save the billing details (the four fields replace the old ones). Owner and
    administrator."""
    await require_role(session, business_id, ACCOUNT_ROLES)
    account = await save_account(
        session,
        business_id,
        AccountDetails(
            legal_name=body.legal_name,
            tax_number=body.tax_number,
            address=body.address,
            billing_email=body.billing_email,
        ),
    )
    return _account_view(account)


def _line_views(lines: list[StatementLine]) -> list[LineView]:
    return [
        LineView(
            kind=line.kind.value,
            price_id=line.price_id,
            metric=line.metric,
            quantity=line.quantity,
            amount_minor=line.amount_minor,
            currency=line.currency,
            reason=line.reason,
        )
        for line in lines
    ]


def _preview_view(computed: Computed, catalog: Catalog, as_of: datetime) -> PreviewView:
    draft, period = computed.draft, computed.period
    lines = [
        LineView(
            kind=line.kind.value,
            price_id=line.price_id,
            metric=line.metric,
            quantity=line.quantity,
            amount_minor=line.amount.minor,
            currency=line.amount.currency,
            reason=line.reason,
        )
        for line in draft.lines
    ]
    return PreviewView(
        as_of=as_of,
        period=PeriodView(
            first_day=period.first_day,
            end_day=period.end_day,
            start=period.start,
            end=period.end,
        ),
        status=computed.subscription.status.value,
        trial_end_day=computed.trial_end_day,
        currency=draft.net.currency,
        lines=lines,
        net_minor=draft.net.minor,
        vat_minor=draft.vat.minor,
        gross_minor=draft.gross.minor,
        vat_basis_points=draft.vat_basis_points,
        carry_forward_minor=draft.carry_forward.minor,
        limits_exceeded=list(draft.limits_exceeded),
        usage=[
            UsageLine(
                metric=m.code,
                unit=m.unit,
                used=computed.usage.get(m.code, 0),
                included=computed.included.get(m.code, 0),
            )
            for m in catalog.metrics
        ],
        trial_usage=[
            TrialUseLine(
                metric=m.code, unit=m.unit, used=computed.trial_usage.get(m.code, 0)
            )
            for m in catalog.metrics
        ]
        if computed.trial_end_day is not None
        else [],
        placeholder_prices=catalog.placeholder,
    )


@router.get(
    f"{_BUSINESS}/preview",
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": "`billing_not_rateable`: the subscription cannot be priced.",
        },
    },
)
async def get_billing_preview(
    business_id: uuid.UUID, session: UserSessionDep
) -> PreviewResponse:
    """What the current period would cost now, or null with no subscription. Owner,
    administrator. A subscription that cannot be rated (a price the catalog lost) is
    409 `billing_not_rateable`, never a 500."""
    await require_role(session, business_id, ACCOUNT_ROLES)
    now = await _now(session)
    try:
        computed = await preview(session, business_id, now)
    except RatingError:
        raise AppError(
            ErrorCode.BILLING_NOT_RATEABLE,
            409,
            "The subscription cannot be priced right now.",
        ) from None
    if computed is None:
        return PreviewResponse(preview=None)
    return PreviewResponse(preview=_preview_view(computed, load_catalog(), now))


def _statement_view(row: StatementRow, payment: PaymentView) -> StatementView:
    return StatementView(
        id=row.id,
        period_number=row.period_number,
        period=PeriodView(
            first_day=row.period_first_day,
            end_day=row.period_end_day,
            start=row.period_start,
            end=row.period_end,
        ),
        currency=row.currency,
        lines=_line_views(row.lines),
        net_minor=row.net_minor,
        vat_minor=row.vat_minor,
        gross_minor=row.gross_minor,
        vat_basis_points=row.vat_basis_points,
        carry_forward_minor=row.carry_forward_minor,
        limits_exceeded=row.limits_exceeded,
        trial_end_day=row.trial_end_day,
        created_at=row.created_at,
        payment=payment,
    )


def _held_rule(row: StatementRow) -> bool:
    over = sum(
        line.amount_minor
        for line in row.lines
        if line.kind in (LineKind.OVERAGE, LineKind.TRIAL_OVERAGE)
    )
    base = sum(
        line.amount_minor
        for line in row.lines
        if line.kind in (LineKind.BASE, LineKind.PRORATION)
    )
    return held_by_amounts(over, base)


@router.get(f"{_BUSINESS}/card", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES})
async def get_billing_card(
    business_id: uuid.UUID, session: UserSessionDep
) -> CardResponse:
    """The card on file (provider, last four, expiry, when it was added), or null. Never
    the token. Owner, administrator."""
    await require_role(session, business_id, ACCOUNT_ROLES)
    card = await read_card_summary(session, business_id)
    if card is None:
        return CardResponse(card=None)
    return CardResponse(
        card=CardView(
            provider=card.provider,
            last_four=card.last_four,
            expiry_month=card.expiry_month,
            expiry_year=card.expiry_year,
            added_at=card.created_at,
        )
    )


@router.get(
    f"{_BUSINESS}/statements", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES}
)
async def get_billing_statements(
    business_id: uuid.UUID, session: UserSessionDep
) -> StatementsView:
    """The closed statements, newest first, at most 24, with their lines. Owner,
    administrator."""
    await require_role(session, business_id, ACCOUNT_ROLES)
    rows = await list_statements(session, business_id)
    card = await read_card_summary(session, business_id)
    payments = await payment_summaries(
        session,
        business_id,
        [(r.id, r.gross_minor, _held_rule(r)) for r in rows],
        await _now(session),
        None if card is None else card.id,
    )
    return StatementsView(
        statements=[
            _statement_view(row, PaymentView(**asdict(payments[row.id])))
            for row in rows
        ],
        placeholder_prices=load_catalog().placeholder,
    )
