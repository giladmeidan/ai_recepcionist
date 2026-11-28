"""The local stack exposes only what the product uses (T020). Read-only.

Each test pins one thing `make up` and `supabase/config.jsonc` do. A stack that still
runs the CLI's built-in defaults (a public signing key, a readable JWT secret setting,
default grants to the Data API roles, PostgREST) fails here with the reason, on any
machine and in CI. Studio is not checked: it is a deliberate toggle, and `make status`
warns while it runs.
"""

import os
from pathlib import Path

import httpx
import pytest
from aibos_api.core.settings import Settings
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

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


@pytest.mark.anyio
async def test_the_jwt_secret_is_not_readable_from_sql(engine: AsyncEngine) -> None:
    query = (
        "select coalesce(current_setting('app.settings.jwt_secret', true), '') <> ''"
    )
    async with engine.connect() as connection:
        user = (await connection.execute(text("select current_user"))).scalar_one()
        # A bool, never the value: a failing assert prints its operands.
        present = (await connection.execute(text(query))).scalar_one()
    assert user == "aibos_api"
    assert not present, "the database holds a readable copy of the JWT secret"


@pytest.mark.anyio
async def test_supabase_admin_defaults_grant_nothing_to_the_data_api_roles(
    engine: AsyncEngine,
) -> None:
    query = (
        "select defaclobjtype from pg_default_acl "
        "where defaclrole = 'supabase_admin'::regrole "
        "and defaclnamespace = 'public'::regnamespace "
        "and defaclacl::text ~ '(anon|authenticated|service_role)='"
    )
    async with engine.connect() as connection:
        granting = (await connection.execute(text(query))).scalars().all()
    assert granting == [], (
        "supabase_admin's default privileges in public grant to anon, authenticated "
        "or service_role (make up removes them)"
    )


def test_postgrest_is_off(settings: Settings) -> None:
    # Read here, not as a fixture argument: a failing test prints its arguments.
    name = "SUPABASE_PUBLISHABLE_KEY"
    key = os.environ.get(name) or dotenv_values(ROOT_ENV).get(name)
    assert key, f"{name} is not set. Run make up."
    url = f"{settings.supabase_url}/rest/v1/"
    response = httpx.get(url, headers={"apikey": key}, timeout=10)
    assert response.status_code != 200, f"the Data API answers. {OLD_CONFIG}"
