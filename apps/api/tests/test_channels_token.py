"""The WhatsApp token's reader asks the database function, never the table (T043, D7).

After the T043 migration the job role has no SELECT on the sealed-credentials table; the
one path to a sealed token is `private.job_channel_token(business, connection,
purpose)`. The database side is proved in
`tests/tenant-isolation/test_job_isolation.py`; this file fails when the Python caller
goes back to the table (which would be a 42501 in the worker, found only after the
window)."""

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aibos_api.modules.channels.token as token_module
import pytest
from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    SealedCredential,
)
from aibos_api.modules.channels.token import (
    WHATSAPP_TOKEN_PURPOSE,
    open_whatsapp_token,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

KEY = "k1:" + "A" * 43
BUSINESS = uuid.UUID("11111111-1111-4111-8111-111111111111")
CONNECTION = uuid.UUID("22222222-2222-4222-8222-222222222222")


class _Session:
    def __init__(self, row: object | None) -> None:
        self.row = row
        self.statements: list[str] = []
        self.parameters: list[dict[str, Any]] = []

    async def execute(self, statement: Any, parameters: dict[str, Any]) -> Any:
        self.statements.append(str(statement))
        self.parameters.append(parameters)
        return SimpleNamespace(first=lambda: self.row)


def _side(session: _Session) -> Any:
    @asynccontextmanager
    async def side() -> AsyncIterator[_Session]:
        yield session

    return side


async def test_the_token_is_read_through_the_function_with_its_three_names() -> None:
    keyring = CredentialKeyring.from_setting(SecretStr(KEY))
    sealed: SealedCredential = keyring.seal(
        CredentialBinding(BUSINESS, CONNECTION, WHATSAPP_TOKEN_PURPOSE), "tok-a"
    )
    session = _Session(
        SimpleNamespace(
            key_id=sealed.key_id, nonce=sealed.nonce, ciphertext=sealed.ciphertext
        )
    )

    opened = await open_whatsapp_token(_side(session), keyring, BUSINESS, CONNECTION)

    assert opened == SecretStr("tok-a")
    (statement,) = session.statements
    assert re.search(r"from\s+private\.job_channel_token\(", statement)
    assert "channel_credentials" not in statement
    assert session.parameters == [
        {"b": BUSINESS, "c": CONNECTION, "p": WHATSAPP_TOKEN_PURPOSE}
    ]


def test_the_module_never_names_the_table_in_code() -> None:
    source = Path(token_module.__file__).read_text()
    code = re.sub(r'""".*?"""', "", source, flags=re.DOTALL)
    code = re.sub(r"#.*", "", code)
    assert "channel_credentials" not in code
    assert "private.job_channel_token" in code
