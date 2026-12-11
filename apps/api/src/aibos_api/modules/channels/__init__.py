"""channels: messaging providers behind `MessagingPort` (T315, ADR-021 decision 7,
ADR-031, ADR-032). Owns `channel_connections` and `channel_messages`; may import
identity, audit, integrations and receptionist. `receptionist` never imports it, so
the conversation core stays channel-agnostic by contract (`make imports`). Contacts
are `receptionist`'s (ADR-021 decision 5).

Step 2 holds the port, its fake, the signature checks and the webhook lookup; step 3
the webhook (`router`, `webhook`, `store`, `updates`, `door`: import them from their
files, only `app.py` imports the router), the turn job's definition and the payload
builder the simulator, the tests and the evals use. The worker turn and the simulator
follow."""

from aibos_api.modules.channels.builder import (
    Customer,
    Delivery,
    PayloadBuilder,
    Update,
)
from aibos_api.modules.channels.connections import ConnectionRef, connection_for_webhook
from aibos_api.modules.channels.fake import FakeMessaging, Sent
from aibos_api.modules.channels.jobs import (
    CHANNEL_JOBS,
    WHATSAPP_TURN,
    WhatsappTurnPayload,
)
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
    "CHANNEL_JOBS",
    "WHATSAPP_TURN",
    "ButtonsMessage",
    "Choice",
    "ConnectionRef",
    "Customer",
    "Delivery",
    "FakeMessaging",
    "ListMessage",
    "MessagingCapabilities",
    "MessagingCode",
    "MessagingError",
    "MessagingPort",
    "PayloadBuilder",
    "SendResult",
    "Sent",
    "TextMessage",
    "Update",
    "WhatsappTurnPayload",
    "connection_for_webhook",
    "sign",
    "verify_signature",
    "verify_token_matches",
]
