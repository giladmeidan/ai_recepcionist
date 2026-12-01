"""The replay cases: one request per cassette, and what a good answer looks like.

`test_llm_replay.py` replays each case from its cassette (that is `make llm-replay`).
The same definitions drive the one opt-in recording session (`LLM_RECORD=1`), so a
cassette always holds the response to exactly the request defined here.
"""

import re
from collections.abc import Callable

from aibos_api.modules.llm import (
    LLMRequest,
    LLMResponse,
    Message,
    SystemBlock,
    ToolSpec,
)
from pydantic import BaseModel

PLAIN = "plain_hebrew"
STRUCTURED = "structured_output"
TOOL_USE = "tool_use"
STREAM = "stream_probe"
CASSETTE_NAMES = (PLAIN, STRUCTURED, TOOL_USE, STREAM)

HEBREW = re.compile(r"[֐-׿]")


class TableRequest(BaseModel):
    name: str
    party_size: int
    time: str


_BOOK = ToolSpec(
    name="create_booking",
    description="Books an appointment at the salon for the given number of people.",
    input_schema={
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "Start time, HH:MM"},
            "people": {"type": "integer"},
        },
        "required": ["time", "people"],
    },
)

# Generous max_tokens: the current models think by default, and thinking counts.
PLAIN_REQUEST = LLMRequest(
    max_tokens=1500,
    system=(
        SystemBlock(text="את עוזרת וירטואלית של סלון יופי. ענו בעברית, במשפט אחד."),
    ),
    messages=(Message(role="user", content="שלום, מה שעות הפתיחה שלכם?"),),
    purpose="replay-plain",
    prompt_version="replay-v1",
)
STRUCTURED_REQUEST = LLMRequest(
    max_tokens=1500,
    system=(SystemBlock(text="חלצו את פרטי ההזמנה מההודעה של הלקוח."),),
    messages=(
        Message(
            role="user", content="היי, אני דנה, אנחנו 4 אנשים ונרצה להגיע בשעה 18:30"
        ),
    ),
    output_model=TableRequest,
    purpose="replay-structured",
    prompt_version="replay-v1",
)
TOOL_REQUEST = LLMRequest(
    max_tokens=1500,
    system=(
        SystemBlock(
            text="קבעו תורים עם הכלי create_booking. קראו לכלי מיד, בלי לשאול שאלות."
        ),
    ),
    messages=(Message(role="user", content="תקבעו לי תור לשלושה אנשים בשעה 10:00"),),
    tools=(_BOOK,),
    purpose="replay-tool",
    prompt_version="replay-v1",
)
STREAM_PROMPT = "אמור שלום במילה אחת."
STREAM_MAX_TOKENS = 1500

REQUESTS: dict[str, LLMRequest] = {
    PLAIN: PLAIN_REQUEST,
    STRUCTURED: STRUCTURED_REQUEST,
    TOOL_USE: TOOL_REQUEST,
}


def check_plain(response: LLMResponse) -> None:
    assert response.stop_reason == "end_turn"
    assert HEBREW.search(response.text), response.text
    assert response.usage.output_tokens > 0 and response.cost_usd > 0


def check_structured(response: LLMResponse) -> None:
    assert isinstance(response.parsed, TableRequest)
    assert response.parsed.party_size == 4
    assert HEBREW.search(response.parsed.name), response.parsed.name


def check_tool_use(response: LLMResponse) -> None:
    assert response.stop_reason == "tool_use"
    (call,) = response.tool_calls
    assert call.name == "create_booking"
    assert call.input["people"] == 3


CHECKS: dict[str, Callable[[LLMResponse], None]] = {
    PLAIN: check_plain,
    STRUCTURED: check_structured,
    TOOL_USE: check_tool_use,
}
