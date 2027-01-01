"""Which event in Google stands for which appointment of our diary (T354,
`diary_copies`), for the switch in both directions.

A LINK is made when a booking moves here from Google (the event it came from) and when
an appointment is copied to Google (before Google is called, so a lost answer is looked
up by its id). An appointment may have had more than one event over time: Google does
not take a deleted event's id again. The last one made is the one that counts.

`account` is the Google account that holds the event (`connections.google_account`). In
another account nothing is known of it: "not there" is no "deleted". Of an appointment's
links, only the connected account's are its.

`version` is Google's, as the event was when we last found it to agree with the
appointment; None: never read back. So an event that is still at it was touched by
nobody since. `KEPT` is no version of Google's: the event is there and is not ours to
change, because the owner let it stand though it does not agree, or made it a series.

GIVEN UP. An owner who stays on our diary has this attempt's copies removed from Google,
and a removal whose answer was lost may still land later. Such an event must never be
taken for a copy again. The mark is `updated_at` before `created_at`, which nothing else
makes: `see` writes both by the same clock. A given-up link is deleted once its event is
known to be gone.

Every function is inside the caller's transaction; the caller has checked the role, and
Row-Level Security lets only an owner or an administrator through. Times of this table
are the database's clock at the statement, under the diary's write lock, so "since the
pause began" is a true order."""

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_list import ListedEvent

__all__ = [
    "KEPT",
    "Link",
    "Linked",
    "ahead",
    "forget",
    "give_up",
    "given_up",
    "last_link",
    "link",
    "link_moved",
    "linked",
    "see",
    "seen_version",
    "unsee",
]


KEPT = "kept"


def seen_version(event: ListedEvent) -> str:
    """What to store as the version of an event that was just read. Never one of a
    series or of an all-day event: with its version we could change or remove it."""
    return KEPT if event.all_day or event.series_id is not None else event.version


@dataclass(frozen=True)
class Link:
    event_id: str
    version: str | None
    seen_at: datetime
    given_up: bool
    account: str
    # Made so long ago that a create with no answer lands no more.
    settled: bool
    # The last one made for its appointment in that account.
    last: bool = True


@dataclass(frozen=True)
class Linked:
    """An appointment of our diary with one event of its own in Google, if any."""

    id: uuid.UUID
    request_key: uuid.UUID
    staff_id: uuid.UUID
    person: str
    service_id: uuid.UUID
    service_name: str
    starts_at: datetime
    ends_at: datetime
    booked: bool
    created_at: datetime
    # The receptionist booked it moments ago: her own row may not be written yet.
    just_booked: bool
    link: Link | None
    # It has a link in an account that is not the one asked for (`ahead` alone says it).
    elsewhere: bool
    customer_name: str = field(repr=False)
    phone: str = field(repr=False)


_COLUMNS = (
    "a.id, a.request_key, a.staff_id, s.name as person, a.service_id, a.service_name, "
    "a.starts_at, a.ends_at, a.status = 'booked' as booked, a.created_at, "
    "a.by_receptionist and a.created_at > now() - interval '90 seconds' "
    "as just_booked, "
    "a.customer_name, a.phone, c.event_id, c.version, c.updated_at as seen_at, "
    "c.updated_at < c.created_at as given_up, c.account, "
    "c.created_at < now() - interval '5 minutes' as settled"
)
_PERSON = (
    "join public.diary_staff s on s.business_id = a.business_id and s.id = a.staff_id "
)
_LATER = (
    "(select from public.diary_copies n where n.business_id = c.business_id "
    "and n.appointment_id = c.appointment_id and n.account = c.account "
    "and n.created_at > c.created_at)"
)


def _linked(row: Any) -> Linked:
    values = dict(row)
    of_link = (
        "event_id",
        "version",
        "seen_at",
        "given_up",
        "account",
        "settled",
        "last",
    )
    link = Link(*(values.pop(name) for name in of_link))
    return Linked(**values, link=None if link.event_id is None else link)


async def ahead(
    session: AsyncSession, business_id: uuid.UUID, since: datetime, account: str | None
) -> list[Linked]:
    """The booked appointments that end after `since`, earliest first, each with its
    last link in this account."""
    rows = await session.execute(
        text(
            f"select {_COLUMNS}, true as last, exists (select "
            "from public.diary_copies o where o.business_id = a.business_id "
            "and o.appointment_id = a.id "
            "and o.account is distinct from cast(:account as text)) as elsewhere "
            f"from public.diary_appointments a {_PERSON}"
            "left join public.diary_copies c on c.business_id = a.business_id "
            "and c.appointment_id = a.id and c.account = cast(:account as text) "
            f"and not exists {_LATER} "
            "where a.business_id = :b and a.status = 'booked' and a.ends_at > :since "
            "order by a.starts_at, a.id"
        ),
        {"b": business_id, "since": since, "account": account},
    )
    return [_linked(row) for row in rows.mappings()]


async def linked(
    session: AsyncSession, business_id: uuid.UUID, event_ids: Collection[str]
) -> list[Linked]:
    """The appointments, whatever their status and time, that these events were made
    for or came from; each with THAT link, in whatever account it is."""
    return await _by_link(
        session, business_id, "c.event_id = any(:ids)", {"ids": list(event_ids)}
    )


async def given_up(session: AsyncSession, business_id: uuid.UUID) -> list[Linked]:
    return await _by_link(session, business_id, "c.updated_at < c.created_at", {})


async def _by_link(
    session: AsyncSession, business_id: uuid.UUID, which: str, values: dict[str, Any]
) -> list[Linked]:
    rows = await session.execute(
        text(
            f"select {_COLUMNS}, not exists {_LATER} as last, false as elsewhere "
            "from public.diary_copies c join public.diary_appointments a "
            "on a.business_id = c.business_id and a.id = c.appointment_id "
            f"{_PERSON}where c.business_id = :b and {which} "
            "order by a.starts_at, a.id, c.event_id"
        ),
        {"b": business_id, **values},
    )
    return [_linked(row) for row in rows.mappings()]


async def last_link(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    account: str,
) -> Link | None:
    row = (
        await session.execute(
            text(
                "select event_id, version, updated_at, updated_at < created_at, "
                "account, created_at < now() - interval '5 minutes' "
                "from public.diary_copies where business_id = :b "
                "and appointment_id = :a and account = :account "
                "order by created_at desc limit 1"
            ),
            {"b": business_id, "a": appointment_id, "account": account},
        )
    ).one_or_none()
    return None if row is None else Link(*row)


async def link(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    event_id: str,
    account: str,
) -> None:
    """Write down the id a copy is about to be made under."""
    await session.execute(
        text(
            "insert into public.diary_copies (business_id, event_id, appointment_id, "
            "account, created_at, updated_at) "
            "select :b, :e, :a, :account, t.now, t.now "
            "from (select clock_timestamp() as now) t"
        ),
        {"b": business_id, "e": event_id, "a": appointment_id, "account": account},
    )


async def link_moved(
    session: AsyncSession,
    business_id: uuid.UUID,
    moved: Iterable[tuple[str, uuid.UUID, str]],
    account: str | None,
) -> None:
    """The events that appointments came here from: event id, the appointment's request
    key and the version read."""
    rows = [
        {"b": business_id, "e": event_id, "k": key, "v": version or None, "c": account}
        for event_id, key, version in moved
    ]
    if rows:
        await session.execute(
            text(
                "insert into public.diary_copies (business_id, event_id, "
                "appointment_id, account, version, created_at, updated_at) "
                "select :b, :e, a.id, :c, :v, t.now, t.now "
                "from public.diary_appointments a, "
                "(select clock_timestamp() as now) t "
                "where a.business_id = :b and a.request_key = :k"
            ),
            rows,
        )


async def see(
    session: AsyncSession, business_id: uuid.UUID, seen: Iterable[tuple[str, str]]
) -> None:
    """Google has these events, at these versions, as the diary has them."""
    rows = [{"b": business_id, "e": e, "v": version or None} for e, version in seen]
    if rows:
        await session.execute(
            text(
                "update public.diary_copies set version = :v, "
                "updated_at = clock_timestamp() "
                "where business_id = :b and event_id = :e"
            ),
            rows,
        )


async def unsee(
    session: AsyncSession, business_id: uuid.UUID, event_ids: Collection[str]
) -> None:
    """Google no longer has these events as they were read back."""
    await session.execute(
        text(
            "update public.diary_copies set version = null "
            "where business_id = :b and event_id = any(:ids)"
        ),
        {"b": business_id, "ids": list(event_ids)},
    )


async def give_up(
    session: AsyncSession, business_id: uuid.UUID, since: datetime
) -> None:
    """Mark the links made at `since` or later (see the module docstring)."""
    await session.execute(
        text(
            "update public.diary_copies "
            "set updated_at = created_at - interval '1 second' "
            "where business_id = :b and created_at >= :since"
        ),
        {"b": business_id, "since": since},
    )


async def forget(
    session: AsyncSession, business_id: uuid.UUID, event_ids: Collection[str]
) -> None:
    """Delete given-up links whose events are gone."""
    await session.execute(
        text(
            "delete from public.diary_copies where business_id = :b "
            "and event_id = any(:ids) and updated_at < created_at"
        ),
        {"b": business_id, "ids": list(event_ids)},
    )
