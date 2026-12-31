"""llm: Runs `LLMPort` calls; logs every call; prompt versions.

The port, its types and errors, the scripted fake, the budget and the call record are
re-exported here. The Claude adapter is `build_claude_port`; nothing outside this
package imports the provider SDK (ADR-008).
"""

from aibos_api.modules.llm._claude import build_claude_port
from aibos_api.modules.llm._db_sink import (
    DatabaseCallSink,
    SessionScope,
    persisting_sinks,
)
from aibos_api.modules.llm.budget import PRICES, Budget, SpendGate, cost_usd
from aibos_api.modules.llm.calls import (
    CallSink,
    CollectingSink,
    LLMCallRecord,
    LogCallSink,
)
from aibos_api.modules.llm.errors import (
    AuthenticationFailed,
    BudgetExceeded,
    InvalidOutput,
    LLMConfigurationError,
    LLMError,
    ModelRefused,
    Outcome,
    OutputTruncated,
    PlatformCapReached,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    RecordingMissing,
    RequestRejected,
    ScriptExhausted,
    SpendCheckFailed,
    SpendLimitReached,
    UnknownModelPrice,
)
from aibos_api.modules.llm.fake import Broken, ScriptedLLM, scripted_reply
from aibos_api.modules.llm.platform_cap import (
    DatabasePlatformSpend,
    PlatformSpendGate,
    PlatformSpendReader,
    build_platform_gate,
)
from aibos_api.modules.llm.port import (
    Capabilities,
    Effort,
    LLMPort,
    LLMRequest,
    LLMResponse,
    Message,
    ProviderBlock,
    SystemBlock,
    TextBlock,
    TextCallback,
    ToolCall,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
    Usage,
)
from aibos_api.modules.llm.runner import Reply, SinkBinder
from aibos_api.modules.llm.settings import LLMSettings, load_llm_settings
from aibos_api.modules.llm.spend import SpendCap, spent_since

__all__ = [
    "PRICES",
    "AuthenticationFailed",
    "Broken",
    "Budget",
    "BudgetExceeded",
    "CallSink",
    "Capabilities",
    "CollectingSink",
    "DatabaseCallSink",
    "DatabasePlatformSpend",
    "Effort",
    "InvalidOutput",
    "LLMCallRecord",
    "LLMConfigurationError",
    "LLMError",
    "LLMPort",
    "LLMRequest",
    "LLMResponse",
    "LLMSettings",
    "LogCallSink",
    "Message",
    "ModelRefused",
    "Outcome",
    "OutputTruncated",
    "PersistingCallSink",
    "PlatformCapReached",
    "PlatformSpendGate",
    "PlatformSpendReader",
    "ProviderBlock",
    "ProviderOverloaded",
    "ProviderTimeout",
    "ProviderUnavailable",
    "RateLimited",
    "RecordingMissing",
    "Reply",
    "RequestRejected",
    "ScriptExhausted",
    "ScriptedLLM",
    "SessionScope",
    "SinkBinder",
    "SpendCap",
    "SpendCheckFailed",
    "SpendGate",
    "SpendLimitReached",
    "SystemBlock",
    "TextBlock",
    "TextCallback",
    "ToolCall",
    "ToolResultBlock",
    "ToolSpec",
    "ToolUseBlock",
    "UnknownModelPrice",
    "Usage",
    "build_claude_port",
    "build_platform_gate",
    "cost_usd",
    "load_llm_settings",
    "persisting_sinks",
    "scripted_reply",
    "spent_since",
]
