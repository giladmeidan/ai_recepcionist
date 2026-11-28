"""The local stack exposes only what the product uses (T020). Read-only.

Each test pins one thing `supabase/config.jsonc` and `make up` do. A stack that still
runs the CLI's built-in defaults (a public signing key, PostgREST) fails here with the
reason, on any machine and in CI. Studio is not checked: it is a deliberate toggle, and
`make status` warns while it runs. Two database checks (T039) read the catalog as
`aibos_api`, exactly as an injection in the API would: no JWT secret setting, and no
default grants from `supabase_admin` to the Data API roles. They compare booleans and
counts only, so a failure never prints a secret.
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


NOT_HARDENED = "The database is not hardened: run make up (no restart needed)."


@pytest.mark.anyio
async def test_the_jwt_secret_is_not_readable_from_sql(engine: AsyncEngine) -> None:
    # The CLI stores the JWT secret in `app.settings.jwt_secret` of the database, where
    # any role reads it (on a fresh volume it is the per-machine HS256 service_role key,
    # T039). Booleans and counts only: a message must never hold the value.
    async with engine.connect() as conn:
        who, readable, copies = (
            await conn.execute(
                text(
                    "select current_user, "
                    "coalesce(current_setting('app.settings.jwt_secret', true), '')"
                    " <> '', "
                    "(select count(*) from pg_db_role_setting, unnest(setconfig) c "
                    "where c like 'app.settings.jwt_secret=%')"
                )
            )
        ).one()
    assert who == "aibos_api"
    assert readable is False, f"A session reads app.settings.jwt_secret. {NOT_HARDENED}"
    assert copies == 0, (
        f"{copies} role or database settings hold app.settings.jwt_secret. "
        f"{NOT_HARDENED}"
    )


@pytest.mark.anyio
async def test_supabase_admin_defaults_grant_nothing_to_the_data_api_roles(
    engine: AsyncEngine,
) -> None:
    # A new table, sequence or function made by supabase_admin must not reach the Data
    # API roles (S3), neither through its rows in `public` nor through a global row
    # (no schema) or a PUBLIC entry, which also reach new `public` objects (none exist
    # on a fresh volume). `postgres` keeps its entries in `public`: a revoke that is too
    # broad would break migrations that use objects supabase_admin creates.
    async with engine.connect() as conn:
        who = (await conn.execute(text("select current_user"))).scalar_one()
        rows = (
            await conn.execute(
                text(
                    "select d.defaclnamespace = 0, d.defaclobjtype, "
                    "a.grantee = 0, a.grantee::regrole::text "
                    "from pg_default_acl d, aclexplode(d.defaclacl) a "
                    "where d.defaclrole = 'supabase_admin'::regrole "
                    "and d.defaclnamespace in (0, 'public'::regnamespace)"
                )
            )
        ).all()
    assert who == "aibos_api"
    api_roles = {"anon", "authenticated", "service_role"}
    in_public = sorted(
        {kind for g, kind, pub, who in rows if not g and not pub and who in api_roles}
    )
    assert in_public == [], (
        f"supabase_admin's defaults in public still grant to the Data API roles for "
        f"object types {in_public}. {NOT_HARDENED}"
    )
    other = sorted(
        {kind for g, kind, pub, who in rows if pub or (g and who in api_roles)}
    )
    assert other == [], (
        f"a global supabase_admin default or a PUBLIC entry grants to new objects "
        f"(object types {other}). make up cannot remove it: see "
        f"docs/runbooks/local-stack.md (the db line)."
    )
    kept = {
        kind
        for is_global, kind, is_public, grantee in rows
        if not is_global and grantee == "postgres"
    }
    assert {"r", "S", "f"} <= kept, (
        f"postgres lost default privileges from supabase_admin (kept: {sorted(kept)})"
    )
