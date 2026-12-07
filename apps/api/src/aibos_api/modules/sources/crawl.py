"""Reading an owner's website: breadth first from the address, inside the site only
(T207 step 1, KA-5). Everything it fetches goes through the `FetchPort`, whose guarded
adapter checks every connection; the scope rules here are a second, separate check
(decision 3).

What is in scope: the host of the address or its `www.` twin, `http` or `https` on the
default port, and `http` to `https` but never back (an address that starts on `https`
stays on it). A link to another host, a subdomain, another port, `mailto:`, `tel:`,
`javascript:`, `data:` or a file (`.pdf`, a picture, an office file, media) is not
followed. One page is read once, however its address is spelled (fragment dropped, host
lower-cased, `www.` and the scheme not part of the identity).

Limits: 20 pages, 60,000 characters, 60 s, five redirects for a page, each hop checked.
`robots.txt` is fetched through the port and its `Disallow` for `*` or for our agent is
honoured; none, or one that cannot be read, allows everything. The start page failing
fails the reading with a code; any other page is skipped and counted in
`pages_not_read`, with the reason in `skipped`.

No URL or page text is logged or put in an error here."""

import asyncio
import re
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import quote, urljoin, urlsplit

from aibos_api.core.fetch import (
    ROBOTS_AGENT,
    FetchCode,
    FetchError,
    FetchPort,
    FetchResponse,
)
from aibos_api.modules.sources.html_text import read_html
from aibos_api.modules.sources.website import (
    AddressInvalid,
    WebsiteAddress,
    normalize_host,
)

MAX_PAGES = 20
MAX_CHARACTERS = 60_000
MAX_SECONDS = 60.0
MAX_REDIRECTS = 5
MIN_LETTERS = 200  # fewer in the whole reading: the site needs JavaScript
MAX_DISCOVERED = 500  # links remembered, so a page of 100,000 links costs nothing
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_ROBOTS_TYPES = frozenset({"text/plain"})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_DEFAULT_PORT = {"http": 80, "https": 443}
_URL_SAFE = "/%:@!$&'()*+,;=-._~"
_FILE_SUFFIXES = frozenset(
    [
        "pdf",
        "jpg",
        "jpeg",
        "png",
        "gif",
        "webp",
        "svg",
        "ico",
        "bmp",
        "tif",
        "tiff",
        "avif",
        "heic",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "odt",
        "ods",
        "odp",
        "rtf",
        "zip",
        "rar",
        "7z",
        "gz",
        "tar",
        "mp3",
        "mp4",
        "mov",
        "avi",
        "wav",
        "webm",
        "m4a",
        "ogg",
        "csv",
        "xml",
        "json",
        "css",
        "js",
        "txt",
        "apk",
        "exe",
        "dmg",
    ]
)


class WebsiteCode(StrEnum):
    UNREACHABLE = "website_unreachable"
    BLOCKED_ADDRESS = "blocked_address"
    OFF_DOMAIN = "website_off_domain"
    ROBOTS = "website_robots"
    NOT_HTML = "website_not_html"
    NO_TEXT = "website_no_text"


class WebsiteFailure(Exception):
    """The reading failed as a whole, with a code the owner sees translated. The
    message is the code only."""

    def __init__(self, code: WebsiteCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class ReadPage:
    url: str  # the page's address after redirects, in the form the scope uses
    text: str


@dataclass(frozen=True)
class WebsiteReading:
    pages: tuple[ReadPage, ...]  # reading order; a page with no text is not among them
    pages_not_read: int  # in scope, found, and not read: limits, errors, robots
    pages_without_text: int  # read, but nothing a person sees
    skipped: Mapping[str, int] = field(default_factory=dict)  # reason to count

    @property
    def characters(self) -> int:
        return sum(len(page.text) for page in self.pages)


# --- robots.txt ---------------------------------------------------------------

_MAX_WILDCARDS = 4  # a rule with more is ignored: nothing here backtracks for long


class Robots:
    """The `Disallow` and `Allow` rules that apply to us: the groups naming our agent,
    else those for `*`. The longest matching rule wins and `Allow` wins a tie; `*`
    matches anything and a final `$` anchors the end. An empty `Disallow` is nothing."""

    def __init__(self, rules: list[tuple[bool, str]]) -> None:
        self._rules = [
            (allow, len(path), _pattern(path))
            for allow, path in rules
            if path.count("*") <= _MAX_WILDCARDS and len(path) <= 500
        ]

    @classmethod
    def parse(cls, text: str) -> "Robots":
        ours: list[tuple[bool, str]] = []
        anyone: list[tuple[bool, str]] = []
        agents: list[str] = []
        in_rules = False
        for raw in text.splitlines()[:5_000]:
            field_, _, value = raw.split("#", 1)[0].partition(":")
            field_, value = field_.strip().lower(), value.strip()
            if field_ == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
            elif field_ in ("allow", "disallow") and agents:
                in_rules = True
                if field_ == "disallow" and not value:
                    continue
                rule = (field_ == "allow", value)
                if any(a != "*" and a and a in ROBOTS_AGENT.lower() for a in agents):
                    ours.append(rule)
                elif "*" in agents:
                    anyone.append(rule)
        return cls(ours or anyone)

    def allows(self, path_and_query: str) -> bool:
        best: tuple[int, bool] | None = None
        for allow, length, pattern in self._rules:
            if pattern.match(path_and_query) and (
                best is None or (length, allow) > best
            ):
                best = (length, allow)
        return best is None or best[1]


def _pattern(path: str) -> "re.Pattern[str]":
    anchored = path.endswith("$")
    body = path[:-1] if anchored else path
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""), re.DOTALL)


# --- scope --------------------------------------------------------------------


class _Scope:
    def __init__(self, address: WebsiteAddress) -> None:
        self.base = address.host.removeprefix("www.")
        self.hosts = {self.base, f"www.{self.base}"}
        self.https_only = address.scheme == "https"

    def canonical(self, url: str, *, files: bool = False) -> str | None:
        """The page's one spelling, or None if it is not in scope or not a page. With
        `files`, a link to a file is not refused here (the start address, which the
        reading then fails as `website_not_html`)."""
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            return None
        if parts.scheme not in ("http", "https") or parts.hostname is None:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        if port is not None and port != _DEFAULT_PORT[parts.scheme]:
            return None
        if self.https_only and parts.scheme != "https":
            return None
        try:
            host = normalize_host(parts.hostname)
        except AddressInvalid:
            return None
        if host not in self.hosts:
            return None
        path = quote(parts.path or "/", safe=_URL_SAFE)
        name = path.rsplit("/", 1)[-1]
        if (
            not files
            and "." in name
            and name.rpartition(".")[2].lower() in _FILE_SUFFIXES
        ):
            return None
        query = f"?{quote(parts.query, safe=_URL_SAFE + '?')}" if parts.query else ""
        return f"{parts.scheme}://{host}{path}{query}"

    @staticmethod
    def key(canonical: str) -> tuple[str, str]:
        parts = urlsplit(canonical)
        host = (parts.hostname or "").removeprefix("www.")
        return host, parts.path + (f"?{parts.query}" if parts.query else "")


class _Skip(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_START_FAILURES = {
    "off_domain": WebsiteCode.OFF_DOMAIN,
    "blocked": WebsiteCode.BLOCKED_ADDRESS,
    "robots": WebsiteCode.ROBOTS,
    "not_html": WebsiteCode.NOT_HTML,
}


async def read_website(
    fetcher: FetchPort,
    address: WebsiteAddress,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> WebsiteReading:
    """Read the site at `address`. Raises `WebsiteFailure` when the start page cannot be
    read or the whole site has no text; otherwise returns what was read, which may be
    less than the site holds (see `pages_not_read`)."""
    began = clock()
    scope = _Scope(address)
    start = scope.canonical(address.url, files=True)
    if start is None:  # an address that passed `normalize_address` always is in scope
        raise WebsiteFailure(WebsiteCode.OFF_DOMAIN)
    if scope.canonical(start) is None:  # in scope, but a file, not a page
        raise WebsiteFailure(WebsiteCode.NOT_HTML)

    def remaining() -> float:
        return MAX_SECONDS - (clock() - began)

    async def get(
        url: str, accept: frozenset[str], robots: Robots | None
    ) -> tuple[str, FetchResponse]:
        """The page at `url` after at most five redirects, each hop in scope and
        allowed by `robots`. Raises `_Skip` with the reason."""
        current = url
        for hop in range(MAX_REDIRECTS + 1):
            left = remaining()
            if left <= 0:
                raise _Skip("time")
            if robots is not None and not robots.allows(_target(current)):
                raise _Skip("robots")
            try:
                response = await fetcher.fetch(current, accept=accept, max_seconds=left)
            except FetchError as error:
                raise _Skip(_REASONS.get(error.code, "error")) from None
            if response.status in _REDIRECTS and response.location:
                if hop == MAX_REDIRECTS:
                    raise _Skip("redirects")
                target = scope.canonical(urljoin(current, response.location.strip()))
                if target is None:
                    raise _Skip("off_domain")
                current = target
                continue
            if not 200 <= response.status < 300:
                raise _Skip("status")
            return current, response
        raise _Skip("redirects")  # pragma: no cover

    robots = await _read_robots(get, start)

    queue: deque[str] = deque([start])
    discovered = {scope.key(start)}
    done: set[tuple[str, str]] = set()
    pages: list[ReadPage] = []
    without_text = 0
    characters = 0
    skipped: Counter[str] = Counter()
    first = True
    full = False  # a page was cut: the budget is spent

    while queue and len(pages) < MAX_PAGES and not full:
        if remaining() <= 0:
            break
        url = queue.popleft()
        if scope.key(url) in done:
            continue
        done.add(scope.key(url))
        try:
            final, response = await get(url, _HTML_TYPES, robots)
            final_key = scope.key(final)
            if final_key != scope.key(url):
                if final_key in done:
                    raise _Skip("duplicate")
                done.add(final_key)
        except _Skip as skip:
            if first:
                raise WebsiteFailure(
                    _START_FAILURES.get(skip.reason, WebsiteCode.UNREACHABLE)
                ) from None
            skipped[skip.reason] += 1
            continue
        first = False
        page = await asyncio.to_thread(read_html, response.body, response.content_type)
        for href in page.links:
            if len(discovered) >= MAX_DISCOVERED:
                break
            link = scope.canonical(urljoin(final, href))
            if link is not None and scope.key(link) not in discovered:
                discovered.add(scope.key(link))
                queue.append(link)
        text = page.text
        if not text:
            without_text += 1
            continue
        room = MAX_CHARACTERS - characters
        if len(text) > room:
            full = True
            text = (
                text[:room].rsplit("\n", 1)[0] if "\n" in text[:room] else text[:room]
            )
        pages.append(ReadPage(url=final, text=text))
        characters += len(text)
        full = full or characters >= MAX_CHARACTERS

    if sum(1 for page in pages for c in page.text if c.isalpha()) < MIN_LETTERS:
        raise WebsiteFailure(WebsiteCode.NO_TEXT)
    skipped.pop("duplicate", None)  # read already, under another spelling
    return WebsiteReading(
        pages=tuple(pages),
        pages_not_read=len(queue) + sum(skipped.values()),
        pages_without_text=without_text,
        skipped=dict(skipped),
    )


_REASONS = {
    FetchCode.BLOCKED_ADDRESS: "blocked",
    FetchCode.NOT_ALLOWED_TYPE: "not_html",
    FetchCode.TOO_LARGE: "too_large",
    FetchCode.ENCODED: "encoded",
}


def _target(url: str) -> str:
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


_Getter = Callable[
    [str, frozenset[str], Robots | None], Awaitable[tuple[str, FetchResponse]]
]


async def _read_robots(get: _Getter, start: str) -> Robots | None:
    parts = urlsplit(start)
    try:
        _, response = await get(
            f"{parts.scheme}://{parts.netloc}/robots.txt", _ROBOTS_TYPES, None
        )
    except _Skip:
        return None  # none, or unreadable: everything is allowed
    return Robots.parse(response.body.decode("utf-8", errors="replace"))
