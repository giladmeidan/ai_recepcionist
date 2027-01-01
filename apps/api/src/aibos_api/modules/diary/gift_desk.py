"""The gift of a regular customer over the stored diary (T373): the rule, the marks
beside a day, the press of "given" and the suggested terms. What is counted and what a
press does are `gift`'s; here is what is read and written, and who may.

Off, or on Google, no appointment is read for the gift. No owner text and no phone is
logged or put in the audit.
"""

import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.diary.appointments import audit_appointment, find_appointment
from aibos_api.modules.diary.gift import (
    GiftAppointment,
    Refusal,
    Rule,
    count,
    press,
)
from aibos_api.modules.diary.gift_read import Language, suggest
from aibos_api.modules.diary.gift_terms import GiftTerms, gift_terms
from aibos_api.modules.diary.models import (
    AppointmentStatus,
    AppointmentView,
    GiftDay,
    GiftMarkView,
    GiftReplayRow,
    GiftRuleRequest,
    GiftRuleView,
    GiftSuggestionAnswer,
    GiftTermsView,
    GiftWindow,
    Mode,
    SuggestedGift,
)
from aibos_api.modules.diary.store import (
    DESK,
    MANAGERS,
    not_found,
    read_services,
    refused,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import (
    business_zone,
    get_business,
    require_role,
)
from aibos_api.modules.identity.service import UserScope
from aibos_api.modules.llm import SinkBinder, SpendCap

# A member may insert an appointment at any finite time; a year the code cannot read
# would break the read that meets it. No real visit is outside these (the range the
# database holds the gift's own dates to).
_EARLIEST = datetime(2020, 1, 1, tzinfo=UTC)
_LATEST = datetime(2101, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class _Stored:
    mode: Mode = Mode.GOOGLE
    visits: int | None = None
    gift: str | None = None
    since: date | None = None  # null: off

    @property
    def rule(self) -> Rule | None:
        """What is counted: None while off, and on Google."""
        if self.mode is not Mode.OWN or self.visits is None or self.since is None:
            return None
        return Rule(self.visits, self.since)


async def _stored(session: AsyncSession, business_id: uuid.UUID) -> _Stored:
    row = (
        await session.execute(
            text(
                "select mode, gift_visits, gift_text, gift_from "
                "from public.diary_settings where business_id = :b"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    if row is None:
        return _Stored()
    return _Stored(Mode(row.mode), row.gift_visits, row.gift_text, row.gift_from)


async def _zone(session: AsyncSession, business_id: uuid.UUID) -> ZoneInfo:
    """A member's only: 404 for anyone else."""
    return business_zone((await get_business(session, business_id)).time_zone)


def _require_own(stored: _Stored) -> None:
    if stored.mode is not Mode.OWN:
        raise refused(ErrorCode.DIARY_OFF, "This business does not use our diary.")


async def _history(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    *,
    phones: Sequence[str] | None = None,
    ended_by: datetime | None = None,
) -> list[GiftAppointment]:
    """The booked appointments that start from `since` on; of `phones` only, when
    given. No name and no treatment is read."""
    result = await session.execute(
        text(
            "select id, phone, starts_at, ends_at, gift_given_at "
            "from public.diary_appointments "
            "where business_id = :b and status = 'booked' "
            "and starts_at >= :since and starts_at < :until "
            "and (cast(:phones as text[]) is null or phone = any(:phones)) "
            "and (cast(:ended as timestamptz) is null or ends_at <= :ended)"
        ),
        {
            "b": business_id,
            "since": since,
            "until": _LATEST,
            "phones": None if phones is None else list(phones),
            "ended": ended_by,
        },
    )
    return [
        GiftAppointment(
            id=row.id,
            phone=row.phone,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            status=AppointmentStatus.BOOKED,
            given_at=row.gift_given_at,
        )
        for row in result
    ]


async def _counted(
    session: AsyncSession,
    business_id: uuid.UUID,
    rule: Rule,
    zone: ZoneInfo,
    phones: Sequence[str] | None = None,
) -> list[GiftAppointment]:
    """What the count needs: everything from the first day that counts (a day early:
    `count` itself leaves out what is before it)."""
    first = datetime.combine(rule.since, time.min, tzinfo=zone) - timedelta(days=1)
    return await _history(session, business_id, first, phones=phones)


# --- the rule ------------------------------------------------------------------------


async def read_rule(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> GiftRuleView:
    zone = await _zone(session, business_id)
    stored = await _stored(session, business_id)
    middle = 0
    if stored.rule is not None:
        history = await _counted(session, business_id, stored.rule, zone)
        middle = count(history, stored.rule, zone, now).in_the_middle
    return GiftRuleView(
        visits=stored.visits,
        gift=stored.gift,
        on=stored.since is not None,
        since=stored.since,
        in_the_middle=middle,
    )


async def save_rule(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: GiftRuleRequest,
    now: datetime,
) -> GiftRuleView:
    """Turned on from off, today is the first day that counts; a changed number or
    words leave it."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    stored = await _stored(session, business_id)
    _require_own(stored)
    since = None
    if data.on:
        zone = await _zone(session, business_id)
        since = stored.since or now.astimezone(zone).date()
    await session.execute(
        text(
            "update public.diary_settings set gift_visits = :visits, "
            "gift_text = :gift, gift_from = :since, updated_at = now() "
            "where business_id = :b"
        ),
        {"b": business_id, "visits": data.visits, "gift": data.gift, "since": since},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_GIFT_RULE_SAVED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"visits": data.visits, "on": data.on},
    )
    return await read_rule(session, business_id, now)


# --- the marks and the press ---------------------------------------------------------


async def day_marks(
    session: AsyncSession,
    business_id: uuid.UUID,
    listed: Sequence[AppointmentView],
    now: datetime,
) -> GiftDay | None:
    """The gift beside `listed`, which the caller read in this transaction. One read
    of their phones' history; none while off or on Google."""
    stored = await _stored(session, business_id)
    rule = stored.rule
    if rule is None or stored.gift is None:
        return None
    zone = await _zone(session, business_id)
    history = (
        await _counted(
            session, business_id, rule, zone, sorted({a.phone for a in listed})
        )
        if listed
        else []
    )
    counted = count(history, rule, zone, now)
    return GiftDay(
        visits=rule.visits,
        gift=stored.gift,
        marks={
            one.id: GiftMarkView.model_validate(asdict(counted.marks[one.id]))
            for one in listed
            if one.id in counted.marks
        },
        due_today=counted.due_today,
    )


def _cannot(why: Refusal) -> AppError:
    return refused(
        ErrorCode.APPOINTMENT_STATE,
        "The gift cannot be marked this way.",
        [why.value],
    )


async def press_gift(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    given: bool,
    now: datetime,
) -> GiftWindow:
    """ "Given" or its undo, under the diary's write lock, so two presses are one after
    the other. A second press writes nothing and answers the same."""
    await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    found = await find_appointment(session, business_id, "id", appointment_id)
    if found is None:
        raise not_found()
    zone = await _zone(session, business_id)
    stored = await _stored(session, business_id)
    rule = stored.rule
    if rule is None or stored.gift is None:
        raise _cannot(Refusal.OFF)
    history = await _counted(session, business_id, rule, zone, [found.phone])
    outcome = press(history, rule, zone, now, appointment_id, given=given)
    if outcome.refusal:
        raise _cannot(outcome.refusal)
    if outcome.write:
        await session.execute(
            text(
                "update public.diary_appointments set gift_given_at = :at, "
                "updated_at = now() where business_id = :b and id = any(:ids)"
            ),
            {
                "b": business_id,
                "ids": list(outcome.write),
                "at": now if given else None,
            },
        )
        await audit_appointment(
            session,
            business_id,
            AuditAction.DIARY_GIFT_GIVEN if given else AuditAction.DIARY_GIFT_UNDONE,
            found,
            {"appointments": len(outcome.write)},
        )
        history = await _counted(session, business_id, rule, zone, [found.phone])
    mark = count(history, rule, zone, now).marks[appointment_id]
    return GiftWindow(
        visits=rule.visits,
        gift=stored.gift,
        mark=GiftMarkView.model_validate(asdict(mark)),
    )


# --- the suggested terms -------------------------------------------------------------


async def _terms(
    session: AsyncSession,
    business_id: uuid.UUID,
    zone: ZoneInfo,
    now: datetime,
) -> GiftTerms:
    """From the last 365 days, whether or not the gift is on."""
    history = await _history(
        session, business_id, now - timedelta(days=366), ended_by=now
    )
    first = await session.scalar(
        text(
            "select min(starts_at) from public.diary_appointments "
            "where business_id = :b and status = 'booked' and ends_at <= :now "
            "and starts_at >= :earliest"
        ),
        {"b": business_id, "now": now, "earliest": _EARLIEST},
    )
    return gift_terms(
        history,
        zone,
        now,
        first_visit=None if first is None else first.astimezone(zone).date(),
    )


async def read_terms(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> GiftTermsView:
    zone = await _zone(session, business_id)
    _require_own(await _stored(session, business_id))
    terms = await _terms(session, business_id, zone, now)
    return GiftTermsView(
        suggested=terms.suggested,
        little_data=terms.little_data,
        under_a_year=terms.under_a_year,
        gap_days=terms.gap_days,
        returning=terms.returning,
        recent_visits=terms.visits,
        replay=[GiftReplayRow(visits=n, gifts=g) for n, g in terms.gifts.items()],
    )


async def ai_terms(
    scope: UserScope,
    llm: SinkBinder | None,
    business_id: uuid.UUID,
    language: Language,
    now: datetime,
    *,
    settings: Settings,
) -> GiftSuggestionAnswer:
    """One press. The role, the mode and the data are read and closed before the call:
    no transaction is held while the model works."""
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
        business = await get_business(session, business_id)
        _require_own(await _stored(session, business_id))
        terms = await _terms(
            session, business_id, business_zone(business.time_zone), now
        )
        treatments = [
            one.name for one in (await read_services(session, business_id)).values()
        ]
    made = await suggest(
        scope,
        llm,
        business_id,
        terms,
        category=business.category.value,
        language=language,
        treatments=treatments,
        cap=SpendCap.of(
            settings.diary_gift_daily_cap_usd, settings.llm_spend_window_seconds
        ),
    )
    return GiftSuggestionAnswer(
        suggestion=None if made is None else SuggestedGift.model_validate(asdict(made))
    )
