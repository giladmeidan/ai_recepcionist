"""Wire helpers of the llm tests: a mock transport and the real adapter on top of it."""

from typing import Any

import httpx2
from aibos_api.modules.llm import Budget, LLMSettings, build_claude_port
from aibos_api.modules.llm.runner import CallRunner
from pydantic import SecretStr

from .support import TEST_BASE_URL, TEST_KEY


class Wire:
    """A `MockTransport` handler that keeps the requests and answers from a queue."""

    def __init__(self, *answers: httpx2.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self)


def claude_port(
    transport: httpx2.AsyncBaseTransport,
    *,
    sinks: list[Any] | None = None,
    key: str = TEST_KEY,
    budget_usd: str = "1.00",
    max_retries: int = 0,
    budget: Budget | None = None,
) -> CallRunner:
    settings = LLMSettings(
        anthropic_api_key=SecretStr(key),
        llm_run_budget_usd=budget_usd,  # type: ignore[arg-type]
    )
    return build_claude_port(
        settings,
        base_url=TEST_BASE_URL,
        max_retries=max_retries,
        transport=transport,
        sinks=sinks,
        budget=budget,
    )
