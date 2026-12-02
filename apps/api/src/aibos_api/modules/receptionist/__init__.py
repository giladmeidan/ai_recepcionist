"""receptionist: the conversation core (T105, ADR-023). A conversation pins one
snapshot;
a turn stores the customer's message, asks the model through `LLMPort`, and stores one
ending. Tools (`tools`) are called from the turn; channels (playground, simulation) call
the core with an `Inbound` and a session scope.
"""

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
    "ConversationStart",
    "ConversationView",
    "Inbound",
    "StoredReply",
    "TurnOutput",
    "TurnView",
    "begin_turn",
    "finish_turn",
    "get_conversation",
    "run_turn",
    "start_conversation",
]
