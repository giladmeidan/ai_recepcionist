"""The e2e API's scripted reply knows `interview-reply-v6` (T237 step 3): it asks the
first candidate marked "(another part)" when the owner's words lead there, and at a
chapter's end it answers and asks nothing. `tests/e2e/support/chat_api.py` is test-only
and not a package, so it is loaded by path."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

from aibos_api.modules.llm.port import LLMRequest, Message
from aibos_api.modules.onboarding.prompts import Reply

PATH = Path(__file__).parents[3] / "tests" / "e2e" / "support" / "chat_api.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("chat_api_under_test", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(owner: str, candidates: str, note: str | None = None) -> LLMRequest:
    blocks = [
        "<recorded>\nno row was written this turn.\n</recorded>",
        f"<candidates>\n{candidates}\n</candidates>",
    ]
    if note is not None:
        blocks.append(f"<system_note>\n{note}\n</system_note>")
    blocks.append(f"<owner_message>\n{owner}\n</owner_message>")
    return LLMRequest(
        max_tokens=100,
        system=(),
        messages=(Message(role="user", content="\n\n".join(blocks)),),
        output_model=Reply,
        purpose="interview_ask",
        prompt_version="interview-reply-v6",
    )


def said(reply: object) -> dict[str, object]:
    text = reply.text  # type: ignore[attr-defined]
    body: dict[str, object] = json.loads(text)
    return body


LISTED = (
    "- policies.cancellation: the cancellation policy (important) (this part)\n"
    "- hours.saturday: opening hours on one weekday (important) (another part)"
)


def test_a_message_that_leads_to_another_part_asks_its_candidate() -> None:
    chat = load()
    plain = said(chat._reply_v2(request("שלום", LISTED)))
    assert plain["asks"] == "policies.cancellation"
    back = said(chat._reply_v2(request("נחזור לחלק אחר", LISTED)))
    assert back["asks"] == "hours.saturday"


def test_at_a_chapters_end_the_reply_asks_nothing_and_has_no_question_mark() -> None:
    chat = load()
    body = said(chat._reply_v2(request("שלום, ומה אתם?", "(none)", "chapter_end")))
    assert body["asks"] == "none" and "?" not in str(body["text"])
