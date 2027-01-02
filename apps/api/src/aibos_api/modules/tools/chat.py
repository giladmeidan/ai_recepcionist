"""What a chat is given, from its pinned version and the calendar there is (T301).

One place for two questions the receptionist's turn asks before the model is: which
tools does this chat show the model, and which permissions does it grant? Both follow
the pinned configuration (what the owner allows) and whether a calendar is there, and
nothing else: the same bytes for every turn of a chat (the tools are the first part of
the cached prefix, ADR-023), but for `create_booking` (T386: `chat_tools`). A version
published before Phase 3 has no configuration and gets today's two tools, the message
and the handoff (the owner's defaults, Q4).

The tools check the same rule themselves when they run
(`pinned.booking_permissions`), so a caller that grants more than this cannot book
what the configuration does not allow.
"""

from collections.abc import Mapping

from aibos_api.modules.integrations.calendar_port import CalendarPort, knows_people
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools.booking import CALENDAR_TOOLS
from aibos_api.modules.tools.booking_proposal import (
    SIMPLE_CALENDAR_TOOLS,
    describe_simple_booking_tools,
)
from aibos_api.modules.tools.booking_summary import describe_summed_booking_tools
from aibos_api.modules.tools.contracts import (
    PERMISSION_REQUEST_HANDOFF,
    PERMISSION_TAKE_MESSAGE,
    ToolDescription,
)
from aibos_api.modules.tools.diary_booking import describe_diary_booking_tools
from aibos_api.modules.tools.leads import CAPTURE_LEAD
from aibos_api.modules.tools.pinned import booking_permissions
from aibos_api.modules.tools.service import REGISTRY, describe_tools

__all__ = ["chat_permissions", "chat_tools", "simple_chat_tools"]

# The permission each tool the model may be shown needs.
_PERMISSION_OF: Mapping[str, str] = {
    **{name: tool.permission for name, tool in REGISTRY.items()},
    CAPTURE_LEAD.name: CAPTURE_LEAD.permission,
    **{name: tool.permission for name, tool in CALENDAR_TOOLS.items()},
    **{name: tool.permission for name, tool in SIMPLE_CALENDAR_TOOLS.items()},
}


_BOOKING_NAMES = frozenset({*CALENDAR_TOOLS, *SIMPLE_CALENDAR_TOOLS})


def chat_permissions(
    document: SnapshotDocument, calendar: CalendarPort | None
) -> frozenset[str]:
    """What the pinned configuration allows, with the calendar there is. Taking a
    message is always allowed; the hand-over unless the owner switched it off (a version
    with no configuration hands over, as before Phase 3); booking and a lead as
    `pinned.booking_permissions` says."""
    configuration = document.configuration
    granted = {PERMISSION_TAKE_MESSAGE}
    if configuration is None or configuration.handoff:
        granted.add(PERMISSION_REQUEST_HANDOFF)
    return frozenset(granted) | booking_permissions(document, calendar)


def chat_tools(
    document: SnapshotDocument,
    calendar: CalendarPort | None,
    *,
    summary_shown: bool = False,
) -> tuple[ToolDescription, ...]:
    """The tools the model is shown, by name (a fixed order: it is part of the cached
    prefix): the ones this chat's permissions allow. On a calendar that knows people the
    booking tools have the diary's shapes (T352). On any other `create_booking` is
    shown only where a summary was shown in the chat (`summary_shown`, T386): the one
    change of these bytes within a chat."""
    booking = (
        describe_diary_booking_tools()
        if knows_people(calendar)
        else describe_summed_booking_tools(summary_shown=summary_shown)
    )
    return _allowed([*describe_tools(), *booking], document, calendar)


def simple_chat_tools(
    document: SnapshotDocument, calendar: CalendarPort | None
) -> tuple[ToolDescription, ...]:
    """`chat_tools` for the second receptionist (T344): `propose_booking` and
    `confirm_booking` in place of `create_booking`, under the same permissions. It does
    not know people: on such a calendar it is shown no booking tool (T352 point 14)."""
    everything = [*describe_tools(), *describe_simple_booking_tools()]
    if knows_people(calendar):
        everything = [t for t in everything if t.name not in _BOOKING_NAMES]
    return _allowed(everything, document, calendar)


def _allowed(
    everything: list[ToolDescription],
    document: SnapshotDocument,
    calendar: CalendarPort | None,
) -> tuple[ToolDescription, ...]:
    allowed = chat_permissions(document, calendar)
    return tuple(
        sorted(
            (t for t in everything if _PERMISSION_OF[t.name] in allowed),
            key=lambda t: t.name,
        )
    )
