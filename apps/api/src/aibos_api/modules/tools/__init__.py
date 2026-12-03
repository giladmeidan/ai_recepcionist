"""tools: typed tool contracts, validation, execution and idempotency (T105 step 2).

The registry holds the receptionist's two tools, `take_message` and `handoff_to_human`.
`execute` runs one call in the caller's session; the receptionist's turn owns the
transaction around it (see `service.py`). This module never imports `receptionist`.
"""

from aibos_api.modules.tools.contracts import (
    PERMISSION_REQUEST_HANDOFF,
    PERMISSION_TAKE_MESSAGE,
    HandoffInput,
    TakeMessageInput,
    ToolContext,
    ToolDefinition,
    ToolDescription,
    ToolOutcome,
    ToolResult,
)
from aibos_api.modules.tools.service import (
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
    "HINTS",
    "PERMISSION_REQUEST_HANDOFF",
    "PERMISSION_TAKE_MESSAGE",
    "RECEPTIONIST_PERMISSIONS",
    "REGISTRY",
    "HandoffInput",
    "TakeMessageInput",
    "ToolContext",
    "ToolDefinition",
    "ToolDescription",
    "ToolOutcome",
    "ToolResult",
    "describe_tools",
    "execute",
    "is_unsafe_character",
    "normalize_phone",
    "phone_in_texts",
]
