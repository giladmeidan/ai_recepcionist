"""channels: messaging providers behind `MessagingPort` (T315, ADR-021 decision 7,
ADR-031, ADR-032). Owns `channel_connections` and `channel_messages`; may import
identity, audit, integrations and receptionist. `receptionist` never imports it, so
the conversation core stays channel-agnostic by contract (`make imports`). Contacts
are `receptionist`'s (ADR-021 decision 5).

Step 2 holds the port, its fake, the signature checks and the webhook lookup; step 3
the webhook (`router`, `webhook`, `store`, `updates`, `door`: import them from their
files, only `app.py` imports the router), the turn job's definition and the payload
builder the simulator, the tests and the evals use; step 4 the worker turn (`inbox`,
`render`, `outbox`, `turn`); step 5 the simulator's adapter (`simulator`, local only)
and `ensure_simulated_connection` (the demo salon's connection, made as its owner). The
window itself is `scripts/whatsapp_sim.py`. T318 step 3 adds Meta's adapter (`graph`:
the Graph API, one connection's sender, no secret held), its scriptable fake
(`fake_graph`: import it from the file) and the sealed token's reader (`token`)."""

from aibos_api.modules.channels.builder import (
    Customer,
    Delivery,
    PayloadBuilder,
    Update,
)
from aibos_api.modules.channels.connections import (
    ConnectionRef,
    SimulatedConnection,
    connection_for_webhook,
    connection_is_simulated,
    ensure_simulated_connection,
)
from aibos_api.modules.channels.fake import FakeMessaging, Sent
from aibos_api.modules.channels.graph import GraphMessaging, TokenSource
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
from aibos_api.modules.channels.simulator import (
    SimulatorMessaging,
    simulator_messaging,
)
from aibos_api.modules.channels.token import (
    WHATSAPP_TOKEN_PURPOSE,
    open_whatsapp_token,
)
from aibos_api.modules.channels.usage_reads import sent_part_ids

__all__ = [
    "CHANNEL_JOBS",
    "WHATSAPP_TOKEN_PURPOSE",
    "WHATSAPP_TURN",
    "ButtonsMessage",
    "Choice",
    "ConnectionRef",
    "Customer",
    "Delivery",
    "FakeMessaging",
    "GraphMessaging",
    "ListMessage",
    "MessagingCapabilities",
    "MessagingCode",
    "MessagingError",
    "MessagingPort",
    "PayloadBuilder",
    "SendResult",
    "Sent",
    "SimulatedConnection",
    "SimulatorMessaging",
    "TextMessage",
    "TokenSource",
    "Update",
    "WhatsappTurnPayload",
    "connection_for_webhook",
    "connection_is_simulated",
    "ensure_simulated_connection",
    "open_whatsapp_token",
    "sent_part_ids",
    "sign",
    "simulator_messaging",
    "verify_signature",
    "verify_token_matches",
]
