"""tools: typed tool contracts, validation, execution and idempotency (T105 step 2).

The registry holds the receptionist's two tools, `take_message` and `handoff_to_human`.
`execute` runs one call in the caller's session; the receptionist's turn owns the
transaction around it (see `service.py`). T301 adds `capture_lead` (also run by
`execute`), and `check_availability` and `create_booking`, which reach a calendar and so
run in three steps with no transaction open during the calendar call
(`execute_calendar_tool`, see `booking.py`). The model is shown them by
`chat_tools`, only when the pinned configuration (and a calendar) allow it. T324 adds
the read of a returning customer's bookings and their read-back from the calendar
(`contact_bookings.py`): no tool, the receptionist's core calls it by code. This
module never imports `receptionist`.
"""

from aibos_api.modules.integrations.calendar_port import (
    CalendarError,
    CalendarEvent,
    CalendarPort,
    PeopleRules,
    knows_people,
)
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.tools.booking import (
    CALENDAR_TOOLS,
    booked_events,
    describe_booking_tools,
    execute_calendar_tool,
)
from aibos_api.modules.tools.booking_proposal import (
    CARD_ANSWERS,
    SIMPLE_CALENDAR_TOOLS,
    card_declined,
    execute_simple_tool,
    numbers_off_card,
)
from aibos_api.modules.tools.chat import (
    chat_permissions,
    chat_tools,
    simple_chat_tools,
)
from aibos_api.modules.tools.claims import (
    RECONCILE_KEY_PREFIX,
    ClaimStore,
    DueClaim,
    Held,
    KeyState,
    ReconcilePolicy,
    ReconcileResult,
    reconcile_business,
)
from aibos_api.modules.tools.claims_store import (
    SqlClaimStore,
    calendar_due_businesses,
)
from aibos_api.modules.tools.common import as_data
from aibos_api.modules.tools.confirmation import agreed_time, asks_to_book, times_named
from aibos_api.modules.tools.contact_bookings import (
    MAX_LISTED,
    BookingCheck,
    ChatBooking,
    EarlierBooking,
    Upcoming,
    chat_bookings,
    listed_bookings,
    read_back,
    upcoming_bookings,
)
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    PERMISSION_CAPTURE_LEAD,
    PERMISSION_REQUEST_HANDOFF,
    PERMISSION_TAKE_MESSAGE,
    BookingSummary,
    CaptureLeadInput,
    Change,
    CheckAvailabilityInput,
    ConfirmBookingInput,
    CreateBookingInput,
    EarlierOnCard,
    HandoffInput,
    LookedTime,
    Proposal,
    ProposeBookingInput,
    Proposed,
    TakeMessageInput,
    ToolContext,
    ToolDefinition,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
    ToolResult,
)
from aibos_api.modules.tools.diary_booking import (
    DIARY_PROPOSE_BOOKING,
    looked_times,
)
from aibos_api.modules.tools.diary_change import (
    CHANGE,
    DIARY_PROPOSE_CHANGE,
    ChangeAnswer,
    PresentAppointment,
    PresentAppointments,
    confirm_change,
    describe_change_tool,
    execute_change_proposal,
    present_appointments,
)
from aibos_api.modules.tools.diary_change_words import accepts_change, change_text
from aibos_api.modules.tools.diary_summary import (
    execute_diary_proposal,
    holds_summary,
    is_asked,
    summary_text,
)
from aibos_api.modules.tools.inbox_reads import (
    BookingRecord,
    HandoffRecord,
    LeadRecord,
    MessageTakenRecord,
    chat_tool_counts_sql,
    count_whatsapp_bookings_made,
    count_whatsapp_bookings_starting,
    count_whatsapp_handoff_chats,
    handed_off_sql,
    read_chat_handoffs,
    read_chat_leads,
    read_chat_messages_taken,
    read_contact_bookings,
    read_whatsapp_bookings_starting,
)
from aibos_api.modules.tools.pinned import booking_permissions, opening_hours_of
from aibos_api.modules.tools.policy import is_open_now
from aibos_api.modules.tools.reply_check import (
    leaves_it_open,
    offers_a_time,
    reads_back,
    unlooked_time,
)
from aibos_api.modules.tools.service import (
    EXECUTABLE,
    HINTS,
    RECEPTIONIST_PERMISSIONS,
    REGISTRY,
    describe_tools,
    execute,
    record_code_handoff,
)
from aibos_api.modules.tools.usage_reads import confirmed_booking_keys
from aibos_api.modules.tools.validation import (
    display_phone,
    is_unsafe_character,
    normalize_phone,
    phone_in_texts,
    phone_written,
    strip_invisible,
)

__all__ = [
    "CALENDAR_TOOLS",
    "CARD_ANSWERS",
    "CHANGE",
    "DIARY_PROPOSE_BOOKING",
    "DIARY_PROPOSE_CHANGE",
    "EXECUTABLE",
    "HINTS",
    "MAX_LISTED",
    "PERMISSION_BOOK",
    "PERMISSION_CAPTURE_LEAD",
    "PERMISSION_REQUEST_HANDOFF",
    "PERMISSION_TAKE_MESSAGE",
    "RECEPTIONIST_PERMISSIONS",
    "RECONCILE_KEY_PREFIX",
    "REGISTRY",
    "SIMPLE_CALENDAR_TOOLS",
    "BookingCheck",
    "BookingRecord",
    "BookingSummary",
    "CalendarDirectory",
    "CalendarError",
    "CalendarEvent",
    "CalendarPort",
    "CaptureLeadInput",
    "Change",
    "ChangeAnswer",
    "ChatBooking",
    "CheckAvailabilityInput",
    "ClaimStore",
    "ConfirmBookingInput",
    "CreateBookingInput",
    "DueClaim",
    "EarlierBooking",
    "EarlierOnCard",
    "HandoffInput",
    "HandoffRecord",
    "Held",
    "KeyState",
    "LeadRecord",
    "LookedTime",
    "MessageTakenRecord",
    "PeopleRules",
    "PresentAppointment",
    "PresentAppointments",
    "Proposal",
    "ProposeBookingInput",
    "Proposed",
    "ReconcilePolicy",
    "ReconcileResult",
    "SqlClaimStore",
    "TakeMessageInput",
    "ToolContext",
    "ToolDefinition",
    "ToolDescription",
    "ToolOutcome",
    "ToolRefusal",
    "ToolResult",
    "Upcoming",
    "accepts_change",
    "agreed_time",
    "as_data",
    "asks_to_book",
    "booked_events",
    "booking_permissions",
    "business_zone",
    "calendar_due_businesses",
    "card_declined",
    "change_text",
    "chat_bookings",
    "chat_permissions",
    "chat_tool_counts_sql",
    "chat_tools",
    "confirm_change",
    "confirmed_booking_keys",
    "count_whatsapp_bookings_made",
    "count_whatsapp_bookings_starting",
    "count_whatsapp_handoff_chats",
    "describe_booking_tools",
    "describe_change_tool",
    "describe_tools",
    "display_phone",
    "execute",
    "execute_calendar_tool",
    "execute_change_proposal",
    "execute_diary_proposal",
    "execute_simple_tool",
    "handed_off_sql",
    "holds_summary",
    "is_asked",
    "is_open_now",
    "is_unsafe_character",
    "knows_people",
    "leaves_it_open",
    "listed_bookings",
    "looked_times",
    "normalize_phone",
    "numbers_off_card",
    "offers_a_time",
    "opening_hours_of",
    "phone_in_texts",
    "phone_written",
    "present_appointments",
    "read_back",
    "read_chat_handoffs",
    "read_chat_leads",
    "read_chat_messages_taken",
    "read_contact_bookings",
    "read_whatsapp_bookings_starting",
    "reads_back",
    "reconcile_business",
    "record_code_handoff",
    "simple_chat_tools",
    "strip_invisible",
    "summary_text",
    "times_named",
    "unlooked_time",
    "upcoming_bookings",
]
