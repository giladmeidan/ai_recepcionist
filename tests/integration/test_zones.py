"""T061: SQL that uses a business's zone (`at time zone`) knows every name the API
accepts, because `known_time_zones()` (the `tzdata` package) must be a subset of the
database's own list."""

import pytest
from aibos_api.modules.identity.businesses import known_time_zones
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio


async def test_zones_every_known_zone_is_in_pg_timezone_names(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as connection:
        rows = await connection.execute(text("select name from pg_timezone_names"))
        in_database = {row[0] for row in rows}
    missing = sorted(known_time_zones() - in_database)
    assert missing == []
    assert "Asia/Jerusalem" in in_database
