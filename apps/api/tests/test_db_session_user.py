"""T044: the connect-time guard refuses a login whose `session_user` differs from its
`current_user`. Decision and wiring only; the real-database cases are in
`tests/integration/test_engine_bypass_session_user.py`. No database."""

from typing import Any

import pytest
from aibos_api.core import db

ROLE_FINE = ("aibos_api", False, False, False)


class _Cursor:
    """Answers each query by its text and records the order they ran in."""

    def __init__(self, conn: "_Connection") -> None:
        self.conn = conn
        self._last = ""

    def execute(self, sql: str) -> None:
        self._last = sql
        kind = {db._LOGIN_QUERY: "login", db._API_SWITCH_QUERY: "member"}
        self.conn.log.append(kind.get(sql, "role"))

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._last == db._API_SWITCH_QUERY:
            return None  # a member of nothing it must not be (T043)
        return self.conn.login if self._last == db._LOGIN_QUERY else self.conn.role

    def close(self) -> None:
        self.conn.log.append("cursor-close")


class _Connection:
    def __init__(
        self, login: tuple[Any, ...] | None, role: tuple[Any, ...] | None
    ) -> None:
        self.login, self.role = login, role
        self.log: list[str] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def rollback(self) -> None:
        self.log.append("rollback")

    def close(self) -> None:
        self.log.append("close")


# AC 1: the decision ----------------------------------------------------------------


def test_session_user_the_same_role_is_accepted() -> None:
    assert db.role_switch_refusal("a", "a") is None


def test_session_user_a_different_role_is_refused_with_the_reason() -> None:
    message = db.role_switch_refusal("login_x", "role_y")
    assert message is not None
    # The login is named as the login and the target as the role, not the other way.
    assert "login 'login_x' is running as the role 'role_y'" in message
    assert "make up" in message
    assert "://" not in message


# AC 2: the connect event -----------------------------------------------------------


def test_session_user_a_mismatch_is_refused_even_when_the_role_row_is_fine() -> None:
    connection = _Connection(("supabase_admin", "aibos_api"), ROLE_FINE)
    with pytest.raises(db.UnsafeDatabaseRole, match="running as the role") as raised:
        db.refuse_bypass_role(connection, None)
    assert "login 'supabase_admin' is running as the role 'aibos_api'" in str(
        raised.value
    )
    assert "close" in connection.log
    assert "rollback" not in connection.log  # never accepted
    assert connection.log[0] == "login"  # the login query runs first


def test_session_user_a_match_passes_with_no_transaction_left_open() -> None:
    connection = _Connection(("aibos_api", "aibos_api"), ROLE_FINE)
    db.refuse_bypass_role(connection, None)
    assert connection.log == ["login", "role", "member", "cursor-close", "rollback"]


def test_session_user_a_missing_login_row_is_refused() -> None:
    connection = _Connection(None, ROLE_FINE)
    with pytest.raises(db.UnsafeDatabaseRole, match="could not be checked"):
        db.refuse_bypass_role(connection, None)
    assert "close" in connection.log


@pytest.mark.parametrize(
    "role_row",
    [
        ("postgres", True, False, False),
        ("some_login", False, True, False),
        ("authenticator", False, False, True),
        None,
    ],
    ids=["superuser", "bypassrls", "can-set-bypass-role", "missing-role-row"],
)
def test_session_user_every_existing_refusal_still_refuses(
    role_row: tuple[Any, ...] | None,
) -> None:
    name = role_row[0] if role_row else "x"
    connection = _Connection((name, name), role_row)
    with pytest.raises(db.UnsafeDatabaseRole):
        db.refuse_bypass_role(connection, None)
    assert "close" in connection.log
    assert "rollback" not in connection.log
