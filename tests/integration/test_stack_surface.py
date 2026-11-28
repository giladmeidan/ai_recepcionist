"""The local stack exposes only what the product uses (T020). Read-only.

Each test pins one thing `supabase/config.jsonc` and `make up` do. A stack that still
runs the CLI's built-in defaults (a public signing key, PostgREST) fails here with the
reason, on any machine and in CI. Studio is not checked: it is a deliberate toggle, and
`make status` warns while it runs. Two database checks (the JWT secret setting and
supabase_admin's default grants) are in the follow-up row.
"""

import os
from pathlib import Path

import httpx
import pytest
from aibos_api.core.settings import Settings
from dotenv import dotenv_values

# The kid of the signing key built into the Supabase CLI. Its private part ships in
# every copy of the CLI, so anyone can forge a token it signs. A public identifier, safe
# to commit; it is what the JWKS of an unhardened stack lists (CLI 3.4.0).
CLI_DEMO_KID = "b81269f1-21d8-4f2e-b719-c2240a840d90"
ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
OLD_CONFIG = "The stack runs the old config: see docs/runbooks/local-stack.md."


def test_auth_trusts_one_es256_key_and_it_is_not_the_cli_demo_key(
    settings: Settings,
) -> None:
    url = f"{settings.supabase_url}/auth/v1/.well-known/jwks.json"
    response = httpx.get(url, timeout=10)
    assert response.status_code == 200
    keys = response.json()["keys"]
    assert len(keys) == 1, (
        f"Auth publishes {len(keys)} keys, expected one. {OLD_CONFIG}"
    )
    assert keys[0]["alg"] == "ES256"
    assert keys[0]["kid"] != CLI_DEMO_KID, (
        f"Auth trusts the CLI's built-in signing key (its private part is public). "
        f"{OLD_CONFIG}"
    )


@pytest.mark.parametrize("path", ["/rest/v1/", "/graphql/v1"])
def test_postgrest_is_off(settings: Settings, path: str) -> None:
    # Read here, not as a fixture argument: a failing test prints its arguments.
    name = "SUPABASE_PUBLISHABLE_KEY"
    key = os.environ.get(name) or dotenv_values(ROOT_ENV).get(name)
    assert key, f"{name} is not set. Run make up."
    response = httpx.get(
        f"{settings.supabase_url}{path}", headers={"apikey": key}, timeout=10
    )
    # Kong has no upstream for PostgREST: 503 (F3). 200 means PostgREST answers; 401
    # would mean the key in `.env` is stale (run make up), which proves nothing.
    code = response.status_code
    assert code == 503, f"{path} gave HTTP {code}, expected 503. {OLD_CONFIG}"
