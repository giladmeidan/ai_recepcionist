"""tools: typed tool contracts, validation, execution and idempotency (T105 step 2).

The registry holds the receptionist's two tools, `take_message` and `handoff_to_human`.
`execute` runs one call in the caller's session; the receptionist's turn owns the
transaction around it (see `service.py`). T301 adds `capture_lead` (also run by
`execute`), and `check_availability` and `create_booking`, which reach a calendar and so
run in three steps with no transaction open during the calendar call
(`execute_calendar_tool`, see `booking.py`). The model is not shown the three until the
prompt asks for them. This module never imports `receptionist`.
"""

from aibos_api.modules.tools.booking import (
    CALENDAR_TOOLS,
    describe_booking_tools,
    execute_calendar_tool,
)
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    PERMISSION_CAPTURE_LEAD,
    PERMISSION_REQUEST_HANDOFF,
    PERMISSION_TAKE_MESSAGE,
    CaptureLeadInput,
    CheckAvailabilityInput,
    CreateBookingInput,
    HandoffInput,
    TakeMessageInput,
    ToolContext,
    ToolDefinition,
    ToolDescription,
    ToolOutcome,
    ToolResult,
)
from aibos_api.modules.tools.pinned import booking_permissions, opening_hours_of
from aibos_api.modules.tools.service import (
    EXECUTABLE,
    HINTS,
    RECEPTIONIST_PERMISSIONS,
    REGISTRY,
    describe_tools,
    execute,
)
from aibos_api.modules.tools.validation import (
    is_unsafe_character,
    normalize_phone,
    phone_in_texts,
)

__all__ = [
    "CALENDAR_TOOLS",
    "EXECUTABLE",
    "HINTS",
    "PERMISSION_BOOK",
    "PERMISSION_CAPTURE_LEAD",
    "PERMISSION_REQUEST_HANDOFF",
    "PERMISSION_TAKE_MESSAGE",
    "RECEPTIONIST_PERMISSIONS",
    "REGISTRY",
    "CaptureLeadInput",
    "CheckAvailabilityInput",
    "CreateBookingInput",
    "HandoffInput",
    "TakeMessageInput",
    "ToolContext",
    "ToolDefinition",
    "ToolDescription",
    "ToolOutcome",
    "ToolResult",
    "booking_permissions",
    "describe_booking_tools",
    "describe_tools",
    "execute",
    "execute_calendar_tool",
    "is_unsafe_character",
    "normalize_phone",
    "opening_hours_of",
    "phone_in_texts",
]
