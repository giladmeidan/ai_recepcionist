"""channels: messaging providers behind `MessagingPort` (T315, ADR-021 decision 7,
ADR-031, ADR-032). Owns `channel_connections` and `channel_messages`; may import
identity, audit, integrations and receptionist. `receptionist` never imports it, so
the conversation core stays channel-agnostic by contract (`make imports`). Contacts
are `receptionist`'s (ADR-021 decision 5).

Step 2 holds the port, its fake, the signature checks and the webhook lookup; the
webhook, the worker turn and the simulator follow."""

from aibos_api.modules.channels.connections import ConnectionRef, connection_for_webhook
from aibos_api.modules.channels.fake import FakeMessaging, Sent
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    Choice,
    ListMessage,
    MessagingCapabilities,
    MessagingCode,
    MessagingError,
    MessagingPort,
    SendResult,
    TextMessage,
)
from aibos_api.modules.channels.signature import (
    sign,
    verify_signature,
    verify_token_matches,
)

__all__ = [
    "ButtonsMessage",
    "Choice",
    "ConnectionRef",
    "FakeMessaging",
    "ListMessage",
    "MessagingCapabilities",
    "MessagingCode",
    "MessagingError",
    "MessagingPort",
    "SendResult",
    "Sent",
    "TextMessage",
    "connection_for_webhook",
    "sign",
    "verify_signature",
    "verify_token_matches",
]
