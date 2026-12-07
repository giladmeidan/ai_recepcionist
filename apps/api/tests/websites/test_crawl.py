"""T207 step 1, criteria 3 and 4: the reading's limits and its scope, on a fake site
(`FakeFetcher`): no network, no database, no model."""

import time
from collections.abc import Callable

import pytest
from aibos_api.core.fetch import FakeFetcher, FetchCode
from aibos_api.modules.sources.crawl import (
    MAX_CHARACTERS,
    MAX_PAGES,
    Robots,
    WebsiteCode,
    WebsiteFailure,
    WebsiteReading,
    read_website,
)
from aibos_api.modules.sources.website import normalize_address

pytestmark = pytest.mark.anyio

HOME = "https://dana.example/"
WORDS = "שלום וברוכים הבאים למספרה שלנו " * 12  # well over 200 letters


def html(body: str, *links: str) -> str:
    anchors = "".join(f'<a href="{href}">x</a>' for href in links)
    return f"<html><body><p>{WORDS}</p>{body}{anchors}</body></html>"


def site(**pages: str) -> FakeFetcher:
    """`/path` keys (`_` for `/`) to bodies, on https://dana.example."""
    fake = FakeFetcher()
    for path, body in pages.items():
        fake.page(f"https://dana.example/{path.strip('_').replace('__', '/')}", body)
    return fake


async def read(
    fake: FakeFetcher,
    address: str = "dana.example",
    clock: Callable[[], float] = time.monotonic,
) -> WebsiteReading:
    return await read_website(fake, normalize_address(address), clock=clock)


async def fails(fake: FakeFetcher, address: str = "dana.example") -> WebsiteCode:
    with pytest.raises(WebsiteFailure) as failure:
        await read(fake, address)
    assert "dana" not in str(failure.value)
    return failure.value.code


# --- limits -------------------------------------------------------------------


async def test_twenty_one_pages_read_twenty_and_the_rest_is_counted() -> None:
    links = [f"/p{n}" for n in range(20)]
    fake = site(_=html("", *links), **{f"p{n}": html(f"page {n}") for n in range(20)})
    reading = await read(fake)
    assert len(reading.pages) == MAX_PAGES == 20
    assert reading.pages_not_read == 1
    assert [p.url for p in reading.pages][:3] == [HOME, f"{HOME}p0", f"{HOME}p1"]
    assert f"{HOME}p19" not in fake.requests


async def test_what_cannot_be_read_is_skipped_and_counted() -> None:
    fake = site(_=html("", "/pdf", "/zip", "/big", "/loop0", "/gone", "/ok"))
    fake.page(f"{HOME}pdf", b"%PDF", content_type="application/pdf")
    fake.page(f"{HOME}zip", "zz", headers={"Content-Encoding": "gzip"})
    fake.page(f"{HOME}big", "x" * (2 * 1024 * 1024 + 1))
    for n in range(6):  # a sixth redirect is one too many
        fake.redirect(f"{HOME}loop{n}", f"{HOME}loop{n + 1}")
    fake.page(f"{HOME}loop6", html("end"))
    fake.fail(f"{HOME}gone", FetchCode.UNREACHABLE)
    fake.page(f"{HOME}ok", html("fine"))
    reading = await read(fake)
    assert [p.url for p in reading.pages] == [HOME, f"{HOME}ok"]
    assert reading.skipped == {
        "not_html": 1,
        "encoded": 1,
        "too_large": 1,
        "redirects": 1,
        "error": 1,
    }
    assert reading.pages_not_read == 5


async def test_five_redirects_are_followed() -> None:
    fake = site(_=html("", "/r0"))
    for n in range(5):
        fake.redirect(f"{HOME}r{n}", f"{HOME}r{n + 1}")
    fake.page(f"{HOME}r5", html("end"))
    reading = await read(fake)
    assert [p.url for p in reading.pages] == [HOME, f"{HOME}r5"]
    assert reading.pages_not_read == 0


async def test_the_whole_reading_stops_at_sixty_seconds_keeping_what_it_read() -> None:
    now = [0.0]

    def slow(_: str) -> None:
        now[0] += 25

    fake = site(_=html("", "/a", "/b", "/c", "/d"), **{p: html(p) for p in "abcd"})
    fake.on_fetch = slow
    reading = await read(fake, clock=lambda: now[0])
    # robots.txt took 25 s, the home page 25 s, /a 25 s (started at 50 s); 75 s is over.
    assert [p.url for p in reading.pages] == [HOME, f"{HOME}a"]
    assert reading.pages_not_read == 3


async def test_sixty_thousand_characters_in_all_cutting_the_last_page_at_a_line() -> (
    None
):
    line = "ש" * 99
    big = "".join(f"<p>{line}</p>" for _ in range(400))  # 40,000 characters
    fake = site(_=html(big, "/a", "/b"), a=html(big), b=html(big))
    reading = await read(fake)
    assert reading.characters <= MAX_CHARACTERS
    assert len(reading.pages) == 2
    assert reading.pages[1].text.endswith(line)  # cut at a line, not in one
    assert reading.pages_not_read == 1


# --- scope --------------------------------------------------------------------


async def test_the_site_only_and_each_page_once() -> None:
    fake = site(
        _=html(
            "",
            "/a",
            "/a#team",
            "HTTPS://DANA.example/a",
            "https://www.dana.example/b",  # the twin
            "http://dana.example/c",  # back to http: an https start does not
            "https://dana.example:443/d",  # the default port
            "https://other.example/x",
            "https://shop.dana.example/x",  # a subdomain
            "https://dana.example:8443/x",
            "mailto:dana@dana.example",
            "tel:031234567",
            "javascript:void(0)",
            "data:text/html,hi",
            "/menu.pdf",
            "/photo.JPG",
            "/prices.xlsx",
            "//other.example/y",
            "../a",
            "/a?x=1",
        ),
    )
    for path in "abcd":
        fake.page(f"https://dana.example/{path}", html(path))
        fake.page(f"https://www.dana.example/{path}", html(path))
        fake.page(f"http://dana.example/{path}", html(path))
    fake.page("https://dana.example/a?x=1", html("query"))
    reading = await read(fake)
    asked = [u for u in fake.requests if not u.endswith("robots.txt")]
    assert asked == [
        HOME,
        f"{HOME}a",
        "https://www.dana.example/b",
        f"{HOME}d",
        f"{HOME}a?x=1",
    ]
    assert len(reading.pages) == 5
    assert reading.pages_not_read == 0


async def test_the_www_twin_and_the_http_start_are_in_scope() -> None:
    fake = FakeFetcher()
    fake.page(
        "http://www.dana.example/",
        html("", "https://dana.example/a", "http://dana.example/b"),
    )
    fake.page("https://dana.example/a", html("a"))
    fake.page("http://dana.example/b", html("b"))
    reading = await read(fake, "http://www.dana.example")
    assert [p.url for p in reading.pages] == [
        "http://www.dana.example/",
        "https://dana.example/a",
        "http://dana.example/b",
    ]


async def test_an_address_on_https_never_goes_back_to_http() -> None:
    fake = site(_=html("", "http://dana.example/a"))
    fake.page("http://dana.example/a", html("a"))
    reading = await read(fake)
    assert [p.url for p in reading.pages] == [HOME]
    assert "http://dana.example/a" not in fake.requests


async def test_a_redirect_is_followed_inside_the_site_and_skipped_outside_it() -> None:
    fake = site(_=html("", "/old", "/away", "/same"))
    fake.redirect(f"{HOME}old", "https://www.dana.example/new")
    fake.page("https://www.dana.example/new", html("new"))
    fake.redirect(f"{HOME}away", "https://other.example/x")
    fake.redirect(
        f"{HOME}same", "https://www.dana.example/new#top"
    )  # the same page again
    reading = await read(fake)
    assert [p.url for p in reading.pages] == [HOME, "https://www.dana.example/new"]
    assert reading.skipped == {"off_domain": 1}
    assert reading.pages_not_read == 1
    assert "https://other.example/x" not in fake.requests


async def test_the_start_page_leaving_the_site_fails_the_reading() -> None:
    fake = FakeFetcher()
    fake.redirect(HOME, "https://other.example/")
    fake.page("https://other.example/", html("elsewhere"))
    assert await fails(fake) is WebsiteCode.OFF_DOMAIN
    assert "https://other.example/" not in fake.requests


async def test_a_start_address_that_is_a_file_link_is_not_html_and_not_off_domain() -> (
    None
):
    """Orchestrator decision on step 1: `/menu.pdf` is a file, not a page of another
    site, so the owner is told the address is not a web page."""
    fake = site(_=html("x"))
    assert await fails(fake, "dana.example/menu.pdf") is WebsiteCode.NOT_HTML
    assert fake.requests == []  # nothing was asked for, not even robots.txt


# --- robots.txt ---------------------------------------------------------------


async def test_robots_is_fetched_through_the_port_and_its_disallow_is_honoured() -> (
    None
):
    fake = site(_=html("", "/private/a", "/open", "/admin"), open=html("o"))
    fake.page(
        f"{HOME}robots.txt",
        "User-agent: *\nDisallow: /private/\nDisallow: /adm*\n",
        content_type="text/plain",
    )
    reading = await read(fake)
    assert fake.requests[0] == f"{HOME}robots.txt"
    assert [p.url for p in reading.pages] == [HOME, f"{HOME}open"]
    assert reading.skipped == {"robots": 2}
    assert f"{HOME}private/a" not in fake.requests


async def test_robots_disallowing_everything_fails_the_reading() -> None:
    fake = site(_=html("", "/a"))
    fake.page(
        f"{HOME}robots.txt", "User-agent: *\nDisallow: /\n", content_type="text/plain"
    )
    assert await fails(fake) is WebsiteCode.ROBOTS
    assert fake.requests == [f"{HOME}robots.txt"]  # the page itself was never asked for


async def test_a_missing_or_unreadable_robots_allows_everything() -> None:
    for broken in (None, "html", "down"):
        fake = site(_=html("", "/a"), a=html("a"))
        if broken == "html":
            fake.page(f"{HOME}robots.txt", "<html>Disallow: /</html>")  # not text/plain
        if broken == "down":
            fake.fail(f"{HOME}robots.txt", FetchCode.UNREACHABLE)
        assert len((await read(fake)).pages) == 2  # a 404 for None


def test_robots_rules_longest_match_and_our_agent() -> None:
    text = (
        "User-agent: *\nDisallow: /\nAllow: /salon\n\n"
        "User-agent: googlebot\nDisallow: /g\n\n"
        "User-agent: AIBusinessOS-SiteReader\nDisallow: /secret$\n"
        "Disallow: /*.php\nDisallow:\n"
    )
    ours = Robots.parse(text)
    assert ours.allows("/") and ours.allows("/salon") and ours.allows("/secrets")
    assert not ours.allows("/secret") and not ours.allows("/a/b.php?x")
    everyone = Robots.parse(
        "User-agent: *\nDisallow: /\nAllow: /salon\n# c\nDisallow: /x # c"
    )
    assert not everyone.allows("/") and everyone.allows("/salon/prices")
    assert Robots.parse("").allows("/anything")
    assert Robots.parse("Disallow: /").allows("/")  # a rule outside a group is nothing
    assert Robots.parse("User-agent: *\nDisallow: " + "/*" * 50).allows(
        "/a"
    )  # too wild


# --- failures of the start page -----------------------------------------------


async def test_the_start_page_failing_gives_a_code_and_never_a_partial_reading() -> (
    None
):
    down = FakeFetcher()
    down.fail(HOME, FetchCode.UNREACHABLE)
    assert await fails(down) is WebsiteCode.UNREACHABLE
    missing = FakeFetcher()
    assert await fails(missing) is WebsiteCode.UNREACHABLE  # 404
    blocked = FakeFetcher()
    blocked.fail(HOME, FetchCode.BLOCKED_ADDRESS)
    assert await fails(blocked) is WebsiteCode.BLOCKED_ADDRESS
    pdf = FakeFetcher()
    pdf.page(HOME, b"%PDF", content_type="application/pdf")
    assert await fails(pdf) is WebsiteCode.NOT_HTML
    slow = FakeFetcher()
    slow.fail(HOME, FetchCode.TIMEOUT)
    assert await fails(slow) is WebsiteCode.UNREACHABLE


async def test_a_page_that_needs_javascript_has_no_text() -> None:
    app = (
        '<html><body><div id="root"></div><script>render("שלום '
        + "ש" * 500
        + '")</script></body></html>'
    )
    fake = site(_=app)
    assert await fails(fake) is WebsiteCode.NO_TEXT
    few = site(_="<p>" + "ש" * 199 + "</p>")
    assert await fails(few) is WebsiteCode.NO_TEXT
    assert len((await read(site(_="<p>" + "ש" * 200 + "</p>"))).pages) == 1
