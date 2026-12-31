"""receptionist: the conversation core (T105, ADR-023). A conversation pins one
snapshot; a turn stores the customer's message, asks the model through `LLMPort`, runs
the tools it asks for (`tools`) and stores one ending. Channels (playground, simulation)
call the core with an `Inbound` and a session scope.
"""

from aibos_api.modules.llm import SinkBinder
from aibos_api.modules.receptionist.contacts import (
    ContactRecord,
    contact_for_core,
    normalize_phone,
    resolve_contact,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    ContactChat,
    SimulationChat,
    begin_turn,
    begin_turn_as_job,
    get_conversation,
    latest_contact_chat,
    read_events,
    read_simulation_chat,
    settle_open_turn,
    start_contact_conversation,
    start_conversation,
    start_simulation_chat,
    turn_views,
    write_closed_turn,
)
from aibos_api.modules.receptionist.models import (
    Contact,
    ConversationStart,
    ConversationView,
    Inbound,
    SimulationTranscript,
    StoredReply,
    TurnOutput,
    TurnView,
    sanitize_customer_text,
)
from aibos_api.modules.receptionist.prompt import PROMPT_VERSION
from aibos_api.modules.receptionist.simple import SimpleSettings, simple_settings
from aibos_api.modules.receptionist.simple_prompt import SIMPLE_PROMPT_VERSION
from aibos_api.modules.receptionist.turn import finish_turn, run_turn

__all__ = [
    "PROMPT_VERSION",
    "SIMPLE_PROMPT_VERSION",
    "BegunTurn",
    "Contact",
    "ContactChat",
    "ContactRecord",
    "ConversationStart",
    "ConversationView",
    "Inbound",
    "SimpleSettings",
    "SimulationChat",
    "SimulationTranscript",
    "SinkBinder",
    "StoredReply",
    "TurnOutput",
    "TurnView",
    "begin_turn",
    "begin_turn_as_job",
    "contact_for_core",
    "finish_turn",
    "get_conversation",
    "latest_contact_chat",
    "normalize_phone",
    "read_events",
    "read_simulation_chat",
    "resolve_contact",
    "run_turn",
    "sanitize_customer_text",
    "settle_open_turn",
    "simple_settings",
    "start_contact_conversation",
    "start_conversation",
    "start_simulation_chat",
    "turn_views",
    "write_closed_turn",
]
