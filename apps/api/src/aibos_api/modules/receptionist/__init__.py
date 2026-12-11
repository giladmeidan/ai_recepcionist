"""receptionist: the conversation core (T105, ADR-023). A conversation pins one
snapshot; a turn stores the customer's message, asks the model through `LLMPort`, runs
the tools it asks for (`tools`) and stores one ending. Channels (playground, simulation)
call the core with an `Inbound` and a session scope.
"""

from aibos_api.modules.receptionist.contacts import (
    ContactRecord,
    contact_for_core,
    normalize_phone,
    resolve_contact,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    begin_turn,
    get_conversation,
    start_conversation,
)
from aibos_api.modules.receptionist.models import (
    Contact,
    ConversationStart,
    ConversationView,
    Inbound,
    StoredReply,
    TurnOutput,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import PROMPT_VERSION
from aibos_api.modules.receptionist.turn import finish_turn, run_turn

__all__ = [
    "PROMPT_VERSION",
    "BegunTurn",
    "Contact",
    "ContactRecord",
    "ConversationStart",
    "ConversationView",
    "Inbound",
    "StoredReply",
    "TurnOutput",
    "TurnView",
    "begin_turn",
    "contact_for_core",
    "finish_turn",
    "get_conversation",
    "normalize_phone",
    "resolve_contact",
    "run_turn",
    "start_conversation",
]
