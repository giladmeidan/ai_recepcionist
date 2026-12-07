"""The invented salon sites of the demo (T207, ADR-027 decision 4):
`https://dana-salon.example` read with no network, on a laptop that says it is one.

WHAT IT IS. A `FetchPort` that decides for EACH `fetch()` call, so `robots.txt` and
every redirect hop are routed again. It answers only a URL whose parsed, normalized
host is `example` itself or ends with `.example` at a label boundary (RFC 2606: never
a real name). Every other URL goes, unchanged, to the real port it was built with,
which is the guarded adapter (`aibos_api.core.fetch.guarded_fetcher`: no parameter
that widens its rule, and nothing here passes it one). It opens no socket, and it
never joins a file path from a URL.

WHERE THE PAGES COME FROM. A table made once, at the worker's start, from
`packages/eval-datasets/websites/<host>/`: `index.html` is `/`, `a/b.html` is `/a/b`,
`robots.txt` is itself. A URL is looked up in that table; a path of a URL (`/../../.env`
survives `urlsplit`) is only ever a key, and nothing outside the table is read at fetch
time. A file that resolves outside its site's folder (a symlink) is not loaded.

WHEN IT IS ON. Only when the setting `WEBSITE_DEMO_SITES` is on AND `APP_ENV` was set to
`local` explicitly (the default is `local`, so a hosted deployment that never set it
must not pass, as for `--enqueue-sample`). Checked once, at the worker's start: with the
setting on and anything else, the worker does not start. The API process neither reads
nor needs the setting.
"""

import dataclasses
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from aibos_api.core import settings as settings_module
from aibos_api.core.fetch import (
    FakeFetcher,
    FetchCode,
    FetchError,
    FetchLimits,
    FetchPort,
    FetchResponse,
)
from aibos_api.core.jobs.port import JobError
from aibos_api.core.settings import Settings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = [
    "SITES_ROOT",
    "DemoSiteFetcher",
    "DemoSitesRefused",
    "check_demo_setting",
    "demo_host",
    "load_demo_sites",
]

# aibos_workers/ -> src/ -> workers/ -> apps/ -> repo root.
SITES_ROOT = Path(__file__).resolve().parents[4] / "packages/eval-datasets/websites"

_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*")
_REFUSED_OUTSIDE_LOCAL = (
    "WEBSITE_DEMO_SITES is on, and the demo sites are for a local stack that says so: "
    "it needs APP_ENV=local set explicitly."
)
_REFUSED_MISSING = (
    "WEBSITE_DEMO_SITES is on, but the folder of the demo sites is missing."
)
_REFUSED_VALUE = "WEBSITE_DEMO_SITES must be 1 or 0."


class DemoSitesRefused(JobError):
    """The worker will not start with the demo sites on. The message is fixed text."""


class _DemoSetting(BaseSettings):
    """The one setting, read by the worker only (the API's `Settings` ignores it)."""

    model_config = SettingsConfigDict(extra="ignore")

    website_demo_sites: bool = False


def demo_host(url: str) -> str | None:
    """The host of `url` when it is a demo host: `example` or a name under `.example`,
    lower-case, one trailing dot dropped, nothing else in the authority (no user name,
    no port). None for everything else, including a URL that does not parse: that one
    belongs to the guarded adapter, which refuses what it must."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme not in ("http", "https") or "@" in parts.netloc:
            return None
        if parts.port is not None:
            return None
    except ValueError:
        return None
    if host is None:
        return None
    host = host.removesuffix(".")
    if _HOST.fullmatch(host) is None:
        return None
    return host if host == "example" or host.endswith(".example") else None


def load_demo_sites(root: Path = SITES_ROOT) -> dict[str, FetchResponse]:
    """The table: `https://<host><path>` to its page, for every `<host>` folder of
    `root` that is a demo host. Only `.html` files and `robots.txt` are pages, and
    only a file that resolves inside its own site's folder."""
    base = root.resolve()
    if not base.is_dir():
        raise DemoSitesRefused(_REFUSED_MISSING)
    limit = FetchLimits().max_body_bytes
    table: dict[str, FetchResponse] = {}
    for folder in sorted(base.iterdir()):
        host = folder.name
        if demo_host(f"https://{host}/") != host:
            continue
        site = folder.resolve()
        if not site.is_dir() or not site.is_relative_to(base):
            continue
        for file in sorted(site.rglob("*")):
            real = file.resolve()
            if not real.is_file() or not real.is_relative_to(site):
                continue
            relative = real.relative_to(site).as_posix()
            if relative == "robots.txt":
                path, kind = "/robots.txt", "text/plain; charset=utf-8"
            elif relative.endswith(".html"):
                stem = relative.removesuffix(".html")
                path = "/" if stem == "index" else "/" + stem.removesuffix("/index")
                kind = "text/html; charset=utf-8"
            else:
                continue
            body = real.read_bytes()
            if len(body) > limit:
                continue
            url = f"https://{host}{path}"
            table[url] = FetchResponse(
                url=url, status=200, content_type=kind, body=body
            )
    return table


class DemoSiteFetcher:
    """A `FetchPort` that answers the demo hosts from `pages` and hands every other URL
    to `real`. `pages` is the table of `load_demo_sites`; a demo host with no page in it
    is a name that does not exist (`unreachable`), never a request to the network."""

    def __init__(self, real: FetchPort, pages: Mapping[str, FetchResponse]) -> None:
        self._real = real
        self._demo = FakeFetcher(answers=dict(pages))
        self._hosts = frozenset(host for url in pages if (host := demo_host(url)))

    async def fetch(
        self,
        url: str,
        *,
        accept: frozenset[str] | None = None,
        max_seconds: float | None = None,
    ) -> FetchResponse:
        host = demo_host(url)
        if host is None:
            return await self._real.fetch(url, accept=accept, max_seconds=max_seconds)
        if host not in self._hosts:
            raise FetchError(FetchCode.UNREACHABLE)
        # The query and the fragment are not part of a page of the demo; the scheme
        # is not either (the table is `https`). The path is only ever a key.
        path = urlsplit(url).path or "/"
        answer = await self._demo.fetch(
            f"https://{host}{path}", accept=accept, max_seconds=max_seconds
        )
        return dataclasses.replace(answer, url=url)

    async def aclose(self) -> None:
        await self._real.aclose()


def check_demo_setting(settings: Settings) -> bool:
    """Is the demo on? Read the setting from the root `.env` and the environment (the
    worker's own: the API never reads it). On with anything but an explicit
    `APP_ENV=local` raises `DemoSitesRefused`, which stops the worker's start."""
    try:
        on = _DemoSetting(_env_file=settings_module.ENV_FILE).website_demo_sites
    except ValidationError:
        raise DemoSitesRefused(_REFUSED_VALUE) from None
    if not on:
        return False
    if not ("app_env" in settings.model_fields_set and settings.app_env == "local"):
        raise DemoSitesRefused(_REFUSED_OUTSIDE_LOCAL)
    return True
