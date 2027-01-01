"""T383: the load run (`tests/load/two_copies.py`) is run by hand and signs a user up
with local Auth, so it refuses any stack that is not on this computer before it does."""

from collections.abc import Callable

import pytest
from aibos_api.core.settings import Settings
from pydantic import SecretStr

from tests.load import two_copies

FAR = SecretStr("postgresql://u:p@db.example.com:5432/postgres")
LOCAL = SecretStr("postgresql://u:p@127.0.0.1:54322/postgres")


@pytest.mark.parametrize(
    "elsewhere",
    [
        {"supabase_url": "https://auth.example.com"},
        {"database_url": FAR},
        {"worker_database_url": FAR},
    ],
    ids=["auth", "database", "worker"],
)
def test_the_load_run_signs_nobody_up_on_a_stack_that_is_not_local(
    elsewhere: dict[str, object],
    make_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        **{
            "app_env": "local",
            "supabase_url": "http://127.0.0.1:54321",
            "database_url": LOCAL,
            "worker_database_url": LOCAL,
        }
        | elsewhere
    )
    signed_up: list[object] = []
    monkeypatch.setattr(two_copies, "load_settings", lambda: settings)
    monkeypatch.setattr(two_copies, "sign_up", lambda *given: signed_up.append(given))
    with pytest.raises(SystemExit) as refused, two_copies.throwaway_user():
        pass
    assert "not on this computer" in str(refused.value)
    assert signed_up == []
