"""The server-side bounds of a user transaction (T068, criteria 1 and 2).

The context statement sets two bounds that the server enforces, both transaction-local:
`statement_timeout` under the client's deadline, so a slow statement on a healthy
network ends on the server and the connection is kept; and
`idle_in_transaction_session_timeout` above the client's whole bound, so a backend whose
client gave up is ended by the server and releases its locks. Real-stack behaviour is in
`tests/integration/test_user_server_bounds.py`.
"""

import re
from typing import Any
from uuid import UUID

import pytest
from aibos_api.core.db import DEADLINE_CLEANUP_SECONDS
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.identity.service import (
    USER_TRANSACTION_DEADLINE_SECONDS,
    UserContext,
)

USER_ID = UUID("22222222-2222-4222-8222-222222222222")


def seconds(value: str) -> float:
    """A Postgres duration as this code writes it: `3s` or `200ms`."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s)", value)
    assert match, f"not a duration this code writes: {value!r}"
    number, unit = float(match[1]), match[2]
    return number / 1000 if unit == "ms" else number


def test_the_bounds_have_their_decided_values() -> None:
    assert _auth_context.USER_STATEMENT_TIMEOUT == "3s"
    assert _auth_context.USER_IDLE_IN_TRANSACTION_TIMEOUT == "5s"


def test_the_statement_timeout_is_shorter_than_the_deadline() -> None:
    # A single slow statement ends on the server (57014) before the client's deadline
    # cancels it, so the connection is rolled back and kept, not cancelled and thrown
    # away.
    statement = seconds(_auth_context.USER_STATEMENT_TIMEOUT)
    assert 0 < statement < USER_TRANSACTION_DEADLINE_SECONDS


def test_the_idle_timeout_is_longer_than_the_whole_client_bound() -> None:
    # A live client ends its transaction within the deadline plus two interruption gaps
    # of the scope opening, and the context statement is the transaction's first
    # statement. So the server never ends a live request's transaction for idling;
    # only a backend whose client is gone stays idle this long.
    idle = seconds(_auth_context.USER_IDLE_IN_TRANSACTION_TIMEOUT)
    assert idle > USER_TRANSACTION_DEADLINE_SECONDS + 2 * DEADLINE_CLEANUP_SECONDS


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> None:
        self.calls.append((str(statement), params))


@pytest.mark.anyio
async def test_the_context_statement_sets_both_bounds_transaction_local() -> None:
    recorder = _Recorder()
    await _auth_context.apply_user_context(recorder, UserContext(user_id=USER_ID))  # type: ignore[arg-type]
    assert len(recorder.calls) == 1  # still one statement, one round trip
    sql, params = recorder.calls[0]
    assert sql.count("set_config(") == 8
    assert sql.count(", true)") == 8  # every one transaction-local
    assert "set_config('statement_timeout', :timeout, true)" in sql
    assert (
        "set_config('idle_in_transaction_session_timeout', :idle_timeout, true)" in sql
    )
    assert params["timeout"] == _auth_context.USER_STATEMENT_TIMEOUT
    assert params["idle_timeout"] == _auth_context.USER_IDLE_IN_TRANSACTION_TIMEOUT
    # Bound parameters, never formatted into the SQL.
    for value in (params["timeout"], params["idle_timeout"]):
        assert value not in sql


@pytest.mark.anyio
async def test_a_patched_bound_reaches_the_statement() -> None:
    # The integration tests patch the module constants; the statement must read them at
    # call time, not capture them at import.
    recorder = _Recorder()
    patch = pytest.MonkeyPatch()
    try:
        patch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "200ms")
        patch.setattr(_auth_context, "USER_IDLE_IN_TRANSACTION_TIMEOUT", "300ms")
        await _auth_context.apply_user_context(recorder, UserContext(user_id=USER_ID))  # type: ignore[arg-type]
    finally:
        patch.undo()
    _, params = recorder.calls[0]
    assert (params["timeout"], params["idle_timeout"]) == ("200ms", "300ms")
