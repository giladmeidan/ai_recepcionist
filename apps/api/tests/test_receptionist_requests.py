"""What a request to start a chat may say (T368): a version or the draft, never both."""

import pytest
from aibos_api.modules.receptionist.router import StartConversationRequest
from pydantic import ValidationError


@pytest.mark.parametrize(
    "body", [{}, {"version": 2}, {"draft": True}, {"version": None, "draft": True}]
)
def test_the_live_version_a_numbered_one_or_the_draft(body: dict[str, object]) -> None:
    StartConversationRequest.model_validate(body)


def test_a_draft_chat_names_no_version() -> None:
    with pytest.raises(ValidationError, match="names no version"):
        StartConversationRequest.model_validate({"draft": True, "version": 2})
