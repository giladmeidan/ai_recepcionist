"""billing's HTTP edge (T452, ADR-038). Only `app.py` imports this.

- `GET .../billing` (any member): the live subscription with its items, their catalog
  prices and the current period, and whether the caller may edit the billing details.
  Read-only: a member never writes a status or a price.
- `GET .../billing/account` and `PUT .../billing/account` (owner, administrator): the
  buyer's details for a tax invoice. `PUT` replaces the four details; an empty one is
  cleared. The database enforces the same roles.

A price is shown from the checked-in catalog by its id (ADR-038 decision 6); an id the
catalog no longer holds is shown without its price, never an error.
"""

import re
import unicodedata
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import text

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
from aibos_api.modules.billing.subscriptions import current_period, read_live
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


class SubscriptionView(_Model):
    id: uuid.UUID
    status: Literal["trialing", "active", "past_due", "suspended", "canceled"]
    cycle: Literal["monthly", "yearly"]
    anchor_date: date
    catalog_version: int
    trial_ends_at: datetime | None
    period: PeriodView
    items: list[ItemView]


class BillingView(_Model):
    """`subscription` is null until one is started. `placeholder_prices`: the catalog
    is invented, so a screen must not present an amount as a real price."""

    subscription: SubscriptionView | None
    can_edit_account: bool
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
