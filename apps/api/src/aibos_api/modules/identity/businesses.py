"""Business workspaces: create, list, read, and the role check later modules call.

Every function takes the user's session (`UserSessionDep`) and never opens one, so
Row-Level Security decides what is visible (ADR-017, ADR-019). The SQL is bound
parameters only; the caller is `auth.uid()` in the database, never an argument that
could be forged. Logs carry business ids and error class names, never a business name.
"""

import unicodedata
import uuid
from datetime import datetime
from enum import StrEnum
from functools import cache
from importlib.resources import files
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    StrictStr,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.identity.service import UserContext


class Role(StrEnum):
    """The same four strings as the `business_members.role` check constraint."""

    OWNER = "owner"
    ADMINISTRATOR = "administrator"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Category(StrEnum):
    """The same five strings as the `businesses.category` check constraint."""

    HAIR_SALON = "hair_salon"
    BARBERSHOP = "barbershop"
    NAIL_STUDIO = "nail_studio"
    BEAUTY_SALON = "beauty_salon"
    OTHER = "other"


# The role of the one membership `create_business` writes.
_CREATOR_ROLE = Role.OWNER
_NAME_MAX = 120


@cache
def known_time_zones() -> frozenset[str]:
    """The IANA names in the declared `tzdata` package (read once), not the machine's.

    `zoneinfo.available_timezones()` adds every zone file under the system `TZPATH`, so
    it differs between a laptop, CI and a container. `tzdata`'s own `zones` list, pinned
    by `uv.lock`, is the same everywhere. If the package is missing this raises.
    """
    text = files("tzdata").joinpath("zones").read_text(encoding="utf-8")
    return frozenset(line for line in text.splitlines() if line)


class UnknownZone(ValueError):
    """The name is not in the `tzdata` package. The message carries no input."""

    def __init__(self) -> None:
        super().__init__("not a time zone of the tzdata package")


def business_zone(name: str) -> ZoneInfo:
    """The zone `name`, its rules from `tzdata` and never from the machine (T061).

    `ZoneInfo(name)` looks in the machine's zone directories first, so a laptop, a CI
    runner and a container could hold different daylight-saving rules for one name.
    Raises `UnknownZone` for a name that is not in the package's own list (case counts).
    Scheduling and billing code gets a zone only through here.
    """
    if name not in known_time_zones():
        raise UnknownZone
    return _load(name)


@cache
def _load(name: str) -> ZoneInfo:
    # The package is the name's folders ("America/Argentina/Buenos_Aires" is the file
    # `Buenos_Aires` of `tzdata.zoneinfo.America.Argentina`), as the standard library
    # reads it.
    folders, _, resource = name.rpartition("/")
    package = ".".join(
        ["tzdata", "zoneinfo", *folders.split("/")]
        if folders
        else ["tzdata", "zoneinfo"]
    )
    with files(package).joinpath(resource).open("rb") as handle:
        return ZoneInfo.from_file(handle, key=name)


# Unicode categories a name must not contain: `Cc` (control characters, newline and tab
# included), `Cs` (a lone surrogate cannot be stored as UTF-8), `Cf` (format characters:
# bidi overrides and isolates, zero-width characters, the byte order mark, so a name
# cannot read like another business's), `Zl` and `Zp` (line and paragraph separators).
_REFUSED_NAME_CATEGORIES = frozenset({"Cc", "Cs", "Cf", "Zl", "Zp"})


def _clean_name(value: str) -> str:
    # Refused before trimming: a newline at the end is a control character too, not
    # something to quietly strip.
    if any(unicodedata.category(char) in _REFUSED_NAME_CATEGORIES for char in value):
        raise ValueError("must not contain control or invisible characters")
    trimmed = value.strip()
    if not 1 <= len(trimmed) <= _NAME_MAX:
        raise ValueError(f"must be 1 to {_NAME_MAX} characters after trimming")
    if not any(char.isalnum() for char in trimmed):
        raise ValueError("must contain at least one letter or digit")
    return trimmed


def _known_zone(value: str) -> str:
    # An exact, case-sensitive membership test. `ZoneInfo(name)` is not used: on a
    # case-insensitive disk (macOS) it accepts `asia/jerusalem`. The policy (T008 review
    # C4): `UTC`, or an `Area/Location` name. That refuses the tz database's placeholder
    # `Factory`, names without a region (`EST`, `GMT`, `Israel`) and the offset zones
    # `Etc/*` (other than `Etc/UTC`), none of which a business means by its time zone.
    if (
        value not in known_time_zones()
        or not (value == "UTC" or "/" in value)
        or (value.startswith("Etc/") and value != "Etc/UTC")
    ):
        raise ValueError("must be an IANA time zone name such as Asia/Jerusalem")
    return value


class CreateBusinessRequest(BaseModel):
    """The body of `POST /v1/businesses`. Extra fields are refused, so a client cannot
    send `id`, `created_by` or `role`."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[StrictStr, AfterValidator(_clean_name)]
    time_zone: Annotated[StrictStr, AfterValidator(_known_zone)]
    category: Category


class BusinessView(BaseModel):
    """What the API returns about a business. Never `created_by`."""

    id: uuid.UUID
    name: str
    time_zone: str
    category: Category
    role: Role
    created_at: datetime


class Membership(BaseModel):
    """The caller's membership of one business."""

    business_id: uuid.UUID
    user_id: uuid.UUID
    role: Role


_NOT_FOUND = "Business not found."

# The caller's membership (the join) gives the role. RLS already limits both tables to
# the caller; the join keeps the answer to one row per business.
_VIEW_COLUMNS = (
    "select b.id, b.name, b.time_zone, b.category, m.role, b.created_at "
    "from public.businesses b "
    "join public.business_members m "
    "on m.business_id = b.id and m.user_id = (select auth.uid()) "
)


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, _NOT_FOUND)


def _view(row: Any) -> BusinessView:
    return BusinessView(
        id=row[0],
        name=row[1],
        time_zone=row[2],
        category=row[3],
        role=row[4],
        created_at=row[5],
    )


async def require_room_for_one_more(
    session: AsyncSession, user: UserContext, most: int
) -> None:
    """T051: one account creates at most `most` businesses (409
    `business_limit_reached`, nothing written). Called first by `POST /v1/businesses`,
    in its transaction.

    An advisory lock for the user comes first and is held until the transaction ends, so
    the count and the insert that follows it are one step: two creates at once with one
    place left give one 201 and one 409. The count is in the caller's own Row-Level
    Security (no definer function, no service role): the businesses THEY created
    (`created_by`), never the ones they are only a member of, and there is no delete
    path, so every business ever created counts."""
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('identity.businesses'), "
            "hashtext(:user_id))"
        ),
        {"user_id": str(user.user_id)},
    )
    created = (
        await session.execute(
            text(
                "select count(*) from public.businesses "
                "where created_by = (select auth.uid())"
            )
        )
    ).scalar_one()
    if created >= most:
        raise AppError(
            ErrorCode.BUSINESS_LIMIT_REACHED,
            409,
            "This account has reached the most businesses it can create.",
        )


async def create_business(
    session: AsyncSession, user: UserContext, data: CreateBusinessRequest
) -> BusinessView:
    """Insert the business and its `owner` membership in the caller's one transaction,
    then read it back through the SELECT policy. The database makes the id:
    `authenticated` cannot name `businesses.id` (T052), so a held UUID never reveals
    that a business exists. RETURNING hands the id back; it passes the SELECT policy
    through the creator clause (`created_by = auth.uid()`) before any membership
    exists.

    Two audit events follow in the same transaction (T010, invariant 13):
    `business.created` (payload: the category and the time zone, codes only, never the
    name) and `business_member.added` (the owner membership, payload `role`). They come
    after the membership insert because the audit insert policy checks membership. If an
    audit write fails the request fails and nothing is kept."""
    business_id = (
        await session.execute(
            text(
                "insert into public.businesses (name, time_zone, category) "
                "values (:name, :time_zone, :category) returning id"
            ),
            {
                "name": data.name,
                "time_zone": data.time_zone,
                "category": data.category.value,
            },
        )
    ).scalar_one()
    await session.execute(
        text(
            "insert into public.business_members (business_id, user_id, role) "
            "values (:business_id, :user_id, :role)"
        ),
        {
            "business_id": business_id,
            "user_id": user.user_id,
            "role": _CREATOR_ROLE.value,
        },
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BUSINESS_CREATED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"category": data.category.value, "time_zone": data.time_zone},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BUSINESS_MEMBER_ADDED,
        target_type=AuditTarget.USER,
        target_id=user.user_id,
        payload={"role": _CREATOR_ROLE.value},
    )
    row = (
        await session.execute(
            text(_VIEW_COLUMNS + "where b.id = :id"), {"id": business_id}
        )
    ).one_or_none()
    if row is None:  # the policy hid what was just written: never answer with a guess
        raise RuntimeError("created business is not visible to its creator")
    return _view(row)


async def list_businesses(session: AsyncSession) -> list[BusinessView]:
    """The businesses the caller belongs to, oldest first."""
    result = await session.execute(text(_VIEW_COLUMNS + "order by b.created_at, b.id"))
    return [_view(row) for row in result.all()]


async def require_role(
    session: AsyncSession, business_id: uuid.UUID, allowed: frozenset[Role]
) -> Membership:
    """The caller's membership of `business_id`, if their role is in `allowed`.

    Not a member (or no such business): 404, so the answer never says the business
    exists. A member with another role: 403 `forbidden`. There is no role hierarchy:
    the caller lists every role it allows.
    """
    row = (
        await session.execute(
            text(
                "select m.business_id, m.user_id, m.role "
                "from public.business_members m "
                "where m.business_id = :id and m.user_id = (select auth.uid())"
            ),
            {"id": business_id},
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    membership = Membership(business_id=row[0], user_id=row[1], role=row[2])
    if membership.role not in allowed:
        raise AppError(
            ErrorCode.FORBIDDEN, 403, "Your role does not allow this action."
        )
    return membership


async def read_time_zone(session: AsyncSession, business_id: uuid.UUID) -> str:
    """The business's time zone. IT CHECKS NO ROLE: only Row-Level Security limits it,
    so the caller has checked the membership (or is a job, which reads its own
    business's row, T352). 404 for any other id."""
    name = await session.scalar(
        text("select time_zone from public.businesses where id = :id"),
        {"id": business_id},
    )
    if name is None:
        raise _not_found()
    return str(name)


async def get_business(session: AsyncSession, business_id: uuid.UUID) -> BusinessView:
    """One business the caller belongs to; 404 for any other id."""
    await require_role(session, business_id, frozenset(Role))
    row = (
        await session.execute(
            text(_VIEW_COLUMNS + "where b.id = :id"), {"id": business_id}
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    return _view(row)
