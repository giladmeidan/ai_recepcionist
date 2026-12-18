"""T207 step 4, criterion 17: the invented `.example` sites of the demo (ADR-027,
decision 4). The adapter answers only a demo host from a table made at start, hands
every other URL to the real port, never builds a path from a URL, and the worker does
not start with it on outside an explicit `APP_ENV=local`. No network, no database."""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core import fetch
from aibos_api.core import settings as settings_module
from aibos_api.core.fetch import FakeFetcher, FetchCode, FetchError, FetchResponse
from aibos_api.core.settings import Settings
from aibos_api.modules.sources.crawl import WebsiteCode, WebsiteFailure, read_website
from aibos_api.modules.sources.website import normalize_address
from aibos_workers import website, worker
from aibos_workers.demo_sites import (
    DemoSiteFetcher,
    DemoSitesRefused,
    check_demo_setting,
    demo_host,
    load_demo_sites,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

DANA = "https://dana-salon.example"


@pytest.mark.parametrize(
    "url",
    [
        f"{DANA}/",
        "https://DANA-salon.EXAMPLE/prices",
        "http://dana-salon.example./prices?ref=nav#top",
        "https://www.dana-salon.example/",
        "https://example/",
    ],
)
def test_a_name_under_example_is_a_demo_host(url: str) -> None:
    assert demo_host(url) is not None


@pytest.mark.parametrize(
    "url",
    [
        "https://evil-example.com/",
        "https://example.evil.com/",
        "https://dana-salon.example.evil.com/",
        "https://xexample/",
        "https://notexample/",
        "https://dana-salon.example@evil.com/",
        "https://evil.com@dana-salon.example/",
        "https://evil.com\\@dana-salon.example/",
        "https://dana-salon.example:8443/",
        "ftp://dana-salon.example/",
        "https://exa%6dple/",
        "https://dana_salon.example/",
        "https://דנה.example/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://[::1/",
        "https://a..example/",
        "not a url",
        "",
    ],
)
def test_nothing_else_is_a_demo_host(url: str) -> None:
    assert demo_host(url) is None


# --- the table ----------------------------------------------------------------


def test_the_table_is_the_invented_sites_by_their_urls() -> None:
    table = load_demo_sites()
    assert set(table) >= {
        f"{DANA}/",
        f"{DANA}/prices",
        f"{DANA}/about",
        f"{DANA}/contact",
    }
    assert all(demo_host(url) for url in table)
    assert table[f"{DANA}/prices"].content_type.startswith("text/html")
    assert "120" in table[f"{DANA}/prices"].body.decode()


def test_a_file_outside_its_site_a_stray_name_and_a_stray_type_are_not_loaded(
    tmp_path: Path,
) -> None:
    secret = tmp_path / "outside.html"
    secret.write_text("<p>SECRET</p>")
    root = tmp_path / "sites"
    (root / "ok.example").mkdir(parents=True)
    (root / "ok.example" / "index.html").write_text("<p>hi</p>")
    (root / "ok.example" / "robots.txt").write_text("User-agent: *\n")
    (root / "ok.example" / "notes.txt").write_text("x")  # not a page
    (root / "ok.example" / "leak.html").symlink_to(secret)  # leaves the folder
    (root / "real-site.com").mkdir()
    (root / "real-site.com" / "index.html").write_text("<p>not a demo name</p>")
    (root / "linked.example").symlink_to(tmp_path)  # a whole folder that leaves
    table = load_demo_sites(root)
    assert set(table) == {"https://ok.example/", "https://ok.example/robots.txt"}
    assert b"SECRET" not in b"".join(r.body for r in table.values())


def test_a_missing_folder_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(DemoSitesRefused):
        load_demo_sites(tmp_path / "nope")


# --- the adapter --------------------------------------------------------------


def demo(*extra: tuple[str, FetchResponse]) -> tuple[DemoSiteFetcher, FakeFetcher]:
    real = FakeFetcher()
    real.page("https://real-salon.co.il/", "<p>real</p>")
    return DemoSiteFetcher(real, {**load_demo_sites(), **dict(extra)}), real


async def test_a_demo_page_is_served_from_the_table_without_the_real_port() -> None:
    port, real = demo()
    answer = await port.fetch(f"{DANA}/prices?ref=nav#x")
    assert answer.status == 200 and answer.url == f"{DANA}/prices?ref=nav#x"
    assert "תספורת נשים" in answer.body.decode()
    assert (await port.fetch("http://dana-salon.example/")).status == 200
    assert (await port.fetch(f"{DANA}/robots.txt")).status == 404  # no such file
    assert real.requests == []


@pytest.mark.parametrize(
    "path",
    [
        "/../../.env",
        "/..%2f..%2f.env",
        "/%2e%2e/%2e%2e/.env",
        "/prices/../../x",
        "//etc/passwd",
    ],
)
async def test_a_traversal_path_is_a_page_that_does_not_exist(path: str) -> None:
    port, real = demo()
    answer = await port.fetch(f"{DANA}{path}")
    assert answer.status == 404 and answer.body == b""
    assert real.requests == []


async def test_a_demo_name_not_in_the_table_does_not_exist_and_is_not_asked() -> None:
    port, real = demo()
    with pytest.raises(FetchError) as error:
        await port.fetch("https://nobody-here.example/")
    assert error.value.code is FetchCode.UNREACHABLE
    assert real.requests == []


@pytest.mark.parametrize(
    "url",
    [
        "https://real-salon.co.il/",
        "https://evil-example.com/",
        "https://example.evil.com/",
        "https://dana-salon.example@evil.com/",
        "https://dana-salon.example:8443/",
    ],
)
async def test_every_other_url_goes_to_the_real_port_unchanged(url: str) -> None:
    port, real = demo()
    answer = await port.fetch(url, accept=frozenset({"text/html"}), max_seconds=3.0)
    assert real.requests == [url] and real.seconds == [3.0]
    assert answer.status in (200, 404)


async def test_a_redirect_from_a_demo_page_to_a_real_host_is_routed_again_per_hop() -> (
    None
):
    hop = FetchResponse(f"{DANA}/old", 301, location="https://real-salon.co.il/")
    port, real = demo((f"{DANA}/old", hop))
    first = await port.fetch(f"{DANA}/old")
    assert first.location == "https://real-salon.co.il/" and real.requests == []
    second = await port.fetch(first.location or "")
    assert real.requests == ["https://real-salon.co.il/"] and second.status == 200


async def test_the_reading_never_follows_a_demo_page_out_of_the_site() -> None:
    hop = FetchResponse(f"{DANA}/", 301, location="https://real-salon.co.il/")
    port, real = demo((f"{DANA}/", hop))
    with pytest.raises(WebsiteFailure) as failure:
        await read_website(port, normalize_address("dana-salon.example"))
    assert failure.value.code is WebsiteCode.OFF_DOMAIN
    assert real.requests == []


async def test_the_demo_site_is_read_by_the_real_reading_with_no_network() -> None:
    port, real = demo()
    reading = await read_website(port, normalize_address("https://dana-salon.example"))
    assert next(p.url for p in reading.pages).endswith("dana-salon.example/")
    assert len(reading.pages) == 4
    assert real.requests == []


async def test_closing_closes_the_real_port() -> None:
    port, real = demo()
    await port.aclose()
    assert real.closed == 1


# --- when it is on ------------------------------------------------------------


def settings(**values: Any) -> Settings:
    values.setdefault("database_url", SecretStr("postgresql://u:p@127.0.0.1:5432/d"))
    values.setdefault(
        "worker_database_url", SecretStr("postgresql://w:p@127.0.0.1:5432/d")
    )
    values.setdefault("supabase_url", "http://127.0.0.1:54321")
    return Settings(**values)


@pytest.fixture
def clean_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    logging.captureWarnings(False)
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[[str | None], None]:
    monkeypatch.setattr(settings_module, "ENV_FILE", tmp_path / "none.env")
    # Neither setting comes from the shell the tests run in: `APP_ENV` exported as
    # `local` would fill `model_fields_set` and the "explicit local" cases would not
    # tell (T207 review Q8).
    monkeypatch.delenv("WEBSITE_DEMO_SITES", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)

    def set_it(value: str | None) -> None:
        if value is not None:
            monkeypatch.setenv("WEBSITE_DEMO_SITES", value)

    return set_it


def test_off_by_default(env: Callable[[str | None], None]) -> None:
    env(None)
    assert check_demo_setting(settings(app_env="production")) is False
    assert check_demo_setting(settings()) is False


def test_on_only_with_an_explicit_local(env: Callable[[str | None], None]) -> None:
    env("1")
    assert check_demo_setting(settings(app_env="local")) is True
    for bad in (
        settings(),
        settings(app_env="production"),
        settings(app_env="staging"),
    ):
        with pytest.raises(DemoSitesRefused):
            check_demo_setting(bad)


def test_a_value_that_is_not_a_yes_or_a_no_stops_the_start(
    env: Callable[[str | None], None],
) -> None:
    env("maybe")
    with pytest.raises(DemoSitesRefused):
        check_demo_setting(settings(app_env="local"))


def test_the_worker_does_not_start_with_it_on_outside_local(
    env: Callable[[str | None], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    env("1")
    monkeypatch.setattr(website, "_demo_pages", None)  # put back after the test
    served: list[int] = []

    async def serve(*args: object, **kwargs: object) -> None:
        served.append(1)

    monkeypatch.setattr(worker, "load_settings", lambda: settings(app_env="production"))
    monkeypatch.setattr(worker, "_serve", serve)
    assert worker.run_process(worker.Options()) == 1
    assert served == [] and "APP_ENV=local" in capsys.readouterr().out
    monkeypatch.setattr(worker, "load_settings", lambda: settings(app_env="local"))
    assert worker.run_process(worker.Options()) == 0 and served == [1]


def test_the_binding_hands_the_job_the_guarded_adapter_unless_the_demo_is_on(
    env: Callable[[str | None], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(website, "_demo_pages", None)
    assert website.fetcher_factory() is fetch.guarded_fetcher
    env("1")
    website.enable_demo_sites(settings(app_env="local"))
    port = website.fetcher_factory()()
    assert isinstance(port, DemoSiteFetcher)
    assert isinstance(port._real, fetch.GuardedFetcher)
