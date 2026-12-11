"""The refusals the booking tools share, decided by code (T301).

Each function raises `ToolRefusal` with a code from `service.HINTS` or returns. They
read the pinned document and the clock the caller handed over, never the model's words.
"""

import datetime
from zoneinfo import ZoneInfo

from aibos_api.modules.integrations.availability import is_open_at
from aibos_api.modules.integrations.zones import UnknownZone, business_zone
from aibos_api.modules.snapshots.document import OutsideHours, SnapshotDocument
from aibos_api.modules.tools.contracts import ToolRefusal
from aibos_api.modules.tools.pinned import opening_hours_of

__all__ = ["is_open_now", "outside_hours_refusal", "zone_of"]


def zone_of(document: SnapshotDocument) -> ZoneInfo:
    """The business's zone, its rules from `tzdata`. A name the package does not know
    makes the tool unavailable: nothing is guessed."""
    try:
        return business_zone(document.business.time_zone)
    except UnknownZone:
        raise ToolRefusal("not_available") from None


def is_open_now(document: SnapshotDocument, now: datetime.datetime) -> bool | None:
    """Is the business open at `now`, in its own zone, by its pinned hours? None when
    that cannot be said (a zone the package does not know, a clock with no offset): the
    prompt then says nothing, and the tools refuse by themselves."""
    if now.utcoffset() is None:
        return None
    try:
        zone = business_zone(document.business.time_zone)
    except UnknownZone:
        return None
    return is_open_at(hours=opening_hours_of(document.hours), zone=zone, now=now)


def outside_hours_refusal(
    document: SnapshotDocument, now: datetime.datetime | None
) -> None:
    """Under `message_only`, refuse when the business is closed at `now` (in its own
    zone). Under `as_usual`, nothing. A caller that gave no clock cannot be asked: the
    tool is not available."""
    configuration = document.configuration
    if (
        configuration is None
        or configuration.outside_hours is not OutsideHours.MESSAGE_ONLY
    ):
        return
    if now is None or now.utcoffset() is None:
        raise ToolRefusal("not_available")
    if not is_open_at(
        hours=opening_hours_of(document.hours), zone=zone_of(document), now=now
    ):
        raise ToolRefusal("outside_hours")
