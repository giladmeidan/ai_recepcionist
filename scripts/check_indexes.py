"""Names every index of our schemas that PostgreSQL cannot use (T384).

    uv run --all-packages python scripts/check_indexes.py

`create index concurrently` that is interrupted leaves an index behind that is marked
not valid: no query uses it, and writes may still pay for it. A build that is still
running looks the same. The repair is in `docs/runbooks/large-tables.md`.

Reads the catalog only, which the API's own login may do. The database is the local
stack's (`DATABASE_URL`); any other one only from `INDEX_CHECK_DATABASE_URL`, and no URL
or password is ever printed. An address or a variable that could send the connection
elsewhere is refused, as in `retention.py`. Exit 0: all usable; 1: some are not; 2: not
checked.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import psycopg
from aibos_api.core.settings import load_settings
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

URL_VARIABLE = "INDEX_CHECK_DATABASE_URL"
SCHEMAS = ("public", "private", "procrastinate")
CLEAN = "Every index of public, private and procrastinate is valid and ready."
UNFINISHED = """
select n.nspname, c.relname, t.relname, i.indisvalid, i.indisready
from pg_catalog.pg_index i
join pg_catalog.pg_class c on c.oid = i.indexrelid
join pg_catalog.pg_class t on t.oid = i.indrelid
join pg_catalog.pg_namespace n on n.oid = c.relnamespace
where n.nspname = any(%s) and not (i.indisvalid and i.indisready)
order by 1, 2
"""


class NotChecked(Exception):
    """Why no database was checked, in text that holds no URL and no password."""


def database_url(environ: Mapping[str, str]) -> tuple[str, str]:
    """The libpq URL to check, and what to call that database."""
    moved = [name for name in demo_salon.CONNECTION_VARIABLES if environ.get(name)]
    if moved:
        raise NotChecked(f"{moved[0]} is set: it could send the connection elsewhere.")
    given = environ.get(URL_VARIABLE)
    if given is not None:
        if not given.strip():
            raise NotChecked(f"{URL_VARIABLE} is set and empty.")
        url = given.replace("postgresql+psycopg://", "postgresql://", 1)
        try:
            parts = [name for name, _ in parse_qsl(urlsplit(url).query, True)]
        except ValueError:
            raise NotChecked(f"{URL_VARIABLE} is not an address.") from None
        _harmless(URL_VARIABLE, parts)
        return url, f"the database of {URL_VARIABLE}"
    try:
        engine_url = load_settings().engine_url
    except ValidationError:
        raise NotChecked(
            "The settings could not be read. Run make up, which writes DATABASE_URL "
            "to the root .env."
        ) from None
    if not demo_salon.is_loopback(engine_url.host):
        raise NotChecked(
            f"DATABASE_URL is not on this computer. To check another database, put its "
            f"URL in {URL_VARIABLE}."
        )
    _harmless("DATABASE_URL", engine_url.query)
    local = engine_url.set(drivername="postgresql")
    return local.render_as_string(hide_password=False), "the local database"


def _harmless(variable: str, parts: Iterable[str]) -> None:
    if {part.lower() for part in parts} - demo_salon.HARMLESS_URL_PARTS:
        raise NotChecked(f"{variable} has extra settings that could send it elsewhere.")


def unfinished(url: str) -> list[str]:
    with psycopg.connect(url, connect_timeout=5) as connection:
        rows = connection.execute(UNFINISHED, (list(SCHEMAS),)).fetchall()
    return [
        f"{schema}.{index} on {schema}.{table}: "
        + ("not valid" if not valid else "not ready")
        for schema, index, table, valid, _ready in rows
    ]


def main(environ: Mapping[str, str] | None = None) -> int:
    try:
        url, name = database_url(os.environ if environ is None else environ)
        found = unfinished(url)
    except NotChecked as why:
        print(f"Indexes were NOT checked. {why}")
        return 2
    except psycopg.Error as error:
        # The class only: the driver's text can hold the address and the user.
        print(
            f"Indexes were NOT checked: the database failed ({type(error).__name__})."
        )
        return 2
    print(f"Checked {name}.")
    if not found:
        print(CLEAN)
        return 0
    for line in found:
        print(line)
    print(
        f"{len(found)} index(es) cannot be used. If no build is running, see "
        "docs/runbooks/large-tables.md."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
