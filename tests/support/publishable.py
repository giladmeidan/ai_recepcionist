"""Publishing in tests, now that publishing has gates and takes the hash (T307).

`complete_critical_facts` writes, as `postgres` and only where missing, what every gate
needs besides services: the seven weekdays, a city and phone, a policy of each critical
topic (the Brain's critical requirements, `salon-template.json`) and the owner's words
about handing over. The handoff gate reads T301's typed rules first (their defaults
hand over for a person asked for and a complaint), and the words are its other "when",
so the helper's words also cover a configuration saved with no rule; a test that wants
the gate blocked saves one (`handoff_off_sql`). A price is the caller's: a service with
no price is left alone, so a test that wants one blocked can have it. `publish_draft`
and `publish_over_http` do what the screen does: read the draft's hash, then publish it.
A test of a refusal calls `publish` itself, with the hash it means to refuse.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import httpx
from aibos_api.modules.snapshots.service import (
    PublishResult,
    publish,
    publish_view,
)
from sqlalchemy.ext.asyncio import AsyncSession

# Not a draft's hash: 64 hex characters nobody compiled.
NOT_THE_DRAFT = "0" * 64
CRITICAL_POLICIES = (
    "cancellation",
    "late_arrival",
    "no_show",
    "deposit",
    "payment_methods",
)


class Sql(Protocol):
    def sql(self, sql: str) -> list[str]: ...


def complete_critical_facts_sql(business: uuid.UUID) -> str:
    b = f"'{business}'"
    topics = ", ".join(f"'{t}'" for t in CRITICAL_POLICIES)
    hours = (
        "insert into public.business_hours (business_id, weekday, is_closed) "
        f"select {b}, d, true from generate_series(0, 6) d where not exists "
        "(select 1 from public.business_hours h "
        f"where h.business_id = {b} and h.weekday = d)"
    )
    location = (
        "insert into public.business_locations (business_id, city) "
        f"select {b}, 'תל אביב' where not exists "
        f"(select 1 from public.business_locations where business_id = {b})"
    )
    phone = (
        "update public.business_locations set phone = '03-000-0000' "
        f"where business_id = {b} and phone is null"
    )
    policies = (
        "insert into public.policies (business_id, topic, statement) "
        f"select {b}, t, 'מדיניות ' || t from unnest(array[{topics}]) t "
        "where not exists (select 1 from public.policies p "
        f"where p.business_id = {b} and p.topic = t)"
    )
    preferences = (
        f"insert into public.preferences (business_id) select {b} where not exists "
        f"(select 1 from public.preferences where business_id = {b})"
    )
    handoff = (
        "update public.preferences set handoff_rules = 'מעבירים לבעלת העסק' "
        f"where business_id = {b} and handoff_rules is null"
    )
    return f"{hours}; {location}; {phone}; {policies}; {preferences}; {handoff}"


def handoff_off_sql(business: uuid.UUID) -> str:
    """The owner's switch "hand a conversation to a person" off: the `handoff` gate
    fails with `handoff_off`. (The rules stay as the defaults.)"""
    return (
        "insert into public.receptionist_configuration (business_id, handoff) "
        f"values ('{business}', false) on conflict (business_id) do update "
        "set handoff = false"
    )


def handoff_on_sql(business: uuid.UUID) -> str:
    """The way back: the switch on again."""
    return (
        "update public.receptionist_configuration set handoff = true "
        f"where business_id = '{business}'"
    )


def complete_critical_facts(target: Sql, business: uuid.UUID) -> None:
    target.sql(complete_critical_facts_sql(business))


async def publish_draft(session: AsyncSession, business: uuid.UUID) -> PublishResult:
    """What the owner does: read the view, publish the hash it shows."""
    view = await publish_view(session, business)
    return await publish(session, business, view.draft_hash)


Call = Callable[..., Awaitable[httpx.Response]]


async def publish_over_http(call: Call, **kwargs: Any) -> httpx.Response:
    """`call(method, path, body, **kwargs)` is a test's own caller of the business's
    routes; this reads the view, then posts its hash."""
    view = await call("GET", "/snapshots/publish", ok=200)
    return await call(
        "POST", "/snapshots", {"approved_hash": view.json()["draft_hash"]}, **kwargs
    )
