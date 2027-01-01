"""`make demo-gift` (T373), hermetic: it refuses anything that is not this computer's
stack before a byte is sent. What it writes is `tests/integration/test_demo_gift.py`."""

import importlib
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.core.settings import Settings
from pydantic import SecretStr

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
demo_gift: Any = importlib.import_module("demo_gift")


@pytest.mark.parametrize(
    "changed",
    [
        {"app_env": "production"},
        {"supabase_url": "https://project.supabase.co"},
        {"database_url": SecretStr("postgresql://u:p@db.example.com/db")},
    ],
    ids=["env", "auth", "database"],
)
def test_it_refuses_a_stack_that_is_not_local_and_sends_nothing(
    changed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    local: dict[str, Any] = {
        "app_env": "local",
        "supabase_url": "http://127.0.0.1:54321",
        "database_url": SecretStr("postgresql://u:p@127.0.0.1:1/db"),
    }
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500)

    code = demo_gift.main(
        [],
        settings=Settings(**{**local, **changed}),
        transport=httpx.MockTransport(answer),
    )
    assert code == 2 and sent == []
    assert "Nothing was done" in capsys.readouterr().out
