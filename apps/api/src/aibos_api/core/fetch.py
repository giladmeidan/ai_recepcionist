"""`FetchPort`: how application code reads one page of the public web (T207, ADR-008,
overview section 4).

One GET, no redirect followed (the caller sees the 3xx and decides, so every hop goes
through here again), at most 2 MiB of body, 5 s to connect and 10 s for the whole page
(a server that trickles bytes ends there), `Accept-Encoding: identity` (an answer that
is compressed anyway is refused), no proxy and no environment (`HTTPS_PROXY` is never
read), no cookies, one fixed User-Agent that names the product.

THE GUARD IS HERE, AT CONNECT TIME (decision 3). `GuardedFetcher` builds its own
connection pool whose network backend resolves the host itself, refuses unless EVERY
address it got is public, and connects only to an address it checked while the TLS name
stays the host. So every redirect hop and a DNS answer that changes between two lookups
are covered by construction: there is no second lookup to trick. `guarded_fetcher()` is
the production factory and takes no parameter that widens the rule. Nothing outside this
file connects to an owner-given address.

The fake keeps a table of canned answers and records every request; every test and CI
use it, none touches the network. Nothing here puts a URL or a page's text in a message
or a log line: an error carries a code only."""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol
from urllib.parse import quote, urlsplit

import httpcore

USER_AGENT = (
    "AIBusinessOS-SiteReader/1.0 (reads a business's own website for its owner)"
)
# The name a `robots.txt` group is matched against (`User-agent: <this>`).
ROBOTS_AGENT = "AIBusinessOS-SiteReader"
_URL_SAFE = "/%:@!$&'()*+,;=-._~?"


@dataclass(frozen=True)
class FetchLimits:
    max_body_bytes: int = 2 * 1024 * 1024
    connect_seconds: float = 5.0
    page_seconds: float = 10.0


class FetchCode(StrEnum):
    BLOCKED_ADDRESS = "blocked_address"  # the name resolves (also) to a non-public one
    UNREACHABLE = "unreachable"  # no such name, refused, reset, bad TLS, bad HTTP
    TIMEOUT = "timeout"
    TOO_LARGE = "too_large"
    ENCODED = "encoded"  # a compressed answer: not read
    NOT_ALLOWED_TYPE = "not_allowed_type"
    BAD_URL = "bad_url"


class FetchError(Exception):
    """What the port raises on purpose. The message is the code: no URL, host or page
    text is in it."""

    def __init__(self, code: FetchCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class FetchResponse:
    url: str  # the URL asked for (never followed)
    status: int
    content_type: str = ""  # the header as sent
    location: str | None = None  # the header of a redirect, as sent
    body: bytes = b""  # only for a 2xx; empty for anything else

    @property
    def media_type(self) -> str:
        return self.content_type.split(";")[0].strip().lower()


class FetchPort(Protocol):
    async def fetch(
        self,
        url: str,
        *,
        accept: frozenset[str] | None = None,
        max_seconds: float | None = None,
    ) -> FetchResponse:
        """GET `url` once. `accept` lists the media types a 2xx may have (None: any);
        another type raises `NOT_ALLOWED_TYPE` before the body is read. `max_seconds`
        can only shorten the port's own limit for the page. Raises `FetchError`."""
        ...

    async def aclose(self) -> None:
        """Give back what the port holds (open connections). The caller of one reading
        calls it once, whatever the reading's end (T207)."""
        ...


def vet_head(
    *,
    status: int,
    content_type: str,
    content_encoding: str | None,
    content_length: int | None,
    accept: frozenset[str] | None,
    max_body_bytes: int,
) -> None:
    """The checks made on an answer's head, before its body is read; shared by the real
    adapter and the fake so the fake cannot be kinder. Only a 2xx has its body read."""
    if not 200 <= status < 300:
        return
    if content_encoding and content_encoding.strip().lower() not in ("", "identity"):
        raise FetchError(FetchCode.ENCODED)
    media = content_type.split(";")[0].strip().lower()
    if accept is not None and media not in accept:
        raise FetchError(FetchCode.NOT_ALLOWED_TYPE)
    if content_length is not None and content_length > max_body_bytes:
        raise FetchError(FetchCode.TOO_LARGE)


# --- which addresses are public -----------------------------------------------

_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def _public_v4(ip: ipaddress.IPv4Address) -> bool:
    # Python 3.12 says 224.0.0.1 is global, so multicast and reserved are named too.
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def is_public_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for an address on the public internet. An IPv6 address that carries an
    IPv4 one (`::ffff:0:0/96`, `64:ff9b::/96`, `2002::/16`) is judged by the IPv4 inside
    it: `::ffff:127.0.0.1` is loopback. Site-local `fec0::/10`, which Python calls
    global, is refused too."""
    if isinstance(ip, ipaddress.IPv4Address):
        return _public_v4(ip)
    embedded: ipaddress.IPv4Address | None = ip.ipv4_mapped or ip.sixtofour
    if embedded is None and ip in _NAT64:
        embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if embedded is not None:
        return _public_v4(embedded)
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_site_local
    )


Resolver = Callable[[str, int], Awaitable[list[str]]]


async def system_resolver(host: str, port: int) -> list[str]:
    """Every address the system resolver gives for `host`, in its order, once each."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except OSError:
        raise FetchError(FetchCode.UNREACHABLE) from None
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]").split("%")[0])
    except ValueError:
        return None


def _looks_numeric(host: str) -> bool:
    """`127.1`, `2130706433`, `0x7f.1`: spelled like an IP address but not one Python
    reads. A resolver may still read it as one, so it is refused before any lookup."""
    last = host.rstrip(".").rsplit(".", 1)[-1].lower()
    return last[:1].isdigit()


class _GuardedBackend(httpcore.AsyncNetworkBackend):
    """The one place that opens a connection to an owner-given host."""

    def __init__(
        self,
        *,
        resolver: Resolver,
        allow: Callable[[ipaddress.IPv4Address | ipaddress.IPv6Address], bool],
        inner: httpcore.AsyncNetworkBackend,
    ) -> None:
        self._resolve = resolver
        self._allow = allow
        self._inner = inner

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        literal = _literal(host)
        if literal is not None:
            addresses = [str(literal)]
        elif _looks_numeric(host):
            raise FetchError(FetchCode.BLOCKED_ADDRESS)
        else:
            addresses = await self._resolve(host, port)
        if not addresses:
            raise FetchError(FetchCode.UNREACHABLE)
        parsed: list[str] = []
        for text in addresses:
            ip = _literal(text)
            # ONE bad address refuses the host: a name that also points inside is a
            # rebinding set-up, and the answer may differ on the next lookup.
            if ip is None or not self._allow(ip):
                raise FetchError(FetchCode.BLOCKED_ADDRESS)
            parsed.append(str(ip))
        last: BaseException | None = None
        for address in parsed:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise FetchError(FetchCode.BAD_URL)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class GuardedFetcher:
    """The production `FetchPort`. Build it with `guarded_fetcher()`; the arguments here
    are for tests (a resolver that answers from a table, a predicate that lets the
    loopback listener through, a backend that records)."""

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        allow: Callable[
            [ipaddress.IPv4Address | ipaddress.IPv6Address], bool
        ] = is_public_address,
        limits: FetchLimits = FetchLimits(),
        network_backend: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        self._limits = limits
        backend = _GuardedBackend(
            resolver=resolver or system_resolver,
            allow=allow,
            inner=network_backend or httpcore.AnyIOBackend(),
        )
        # httpcore, not httpx: httpx's transport takes no backend, and building the pool
        # ourselves means no proxy, no environment, no cookies and no redirects exist.
        # No connection is kept alive, so each page is one checked connection.
        self._pool = httpcore.AsyncConnectionPool(
            max_connections=4,
            max_keepalive_connections=0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=backend,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()

    async def fetch(
        self,
        url: str,
        *,
        accept: frozenset[str] | None = None,
        max_seconds: float | None = None,
    ) -> FetchResponse:
        limits = self._limits
        seconds = limits.page_seconds
        if max_seconds is not None:
            seconds = min(seconds, max_seconds)
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise FetchError(FetchCode.BAD_URL) from None
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise FetchError(FetchCode.BAD_URL)
        if parts.username is not None or parts.password is not None:
            raise FetchError(FetchCode.BAD_URL)
        target = quote(parts.path or "/", safe=_URL_SAFE)
        if parts.query:
            target += f"?{quote(parts.query, safe=_URL_SAFE)}"
        host = parts.hostname
        netloc = f"[{host}]" if ":" in host else host
        if port is not None:
            netloc += f":{port}"
        try:
            async with asyncio.timeout(seconds):
                return await self._get(
                    url, f"{parts.scheme}://{netloc}{target}", accept
                )
        except TimeoutError:
            raise FetchError(FetchCode.TIMEOUT) from None

    async def _get(
        self, asked: str, url: str, accept: frozenset[str] | None
    ) -> FetchResponse:
        limits = self._limits
        headers = [
            (b"User-Agent", USER_AGENT.encode()),
            (b"Accept", b"text/html,application/xhtml+xml,text/plain;q=0.9"),
            (b"Accept-Encoding", b"identity"),
            (b"Connection", b"close"),
        ]
        timeouts = {
            "connect": limits.connect_seconds,
            "read": limits.page_seconds,
            "write": limits.page_seconds,
            "pool": limits.page_seconds,
        }
        try:
            async with self._pool.stream(
                "GET", url, headers=headers, extensions={"timeout": timeouts}
            ) as response:
                seen = _headers(response.headers)
                length = seen.get("content-length", "")
                vet_head(
                    status=response.status,
                    content_type=seen.get("content-type", ""),
                    content_encoding=seen.get("content-encoding"),
                    content_length=int(length) if length.isdigit() else None,
                    accept=accept,
                    max_body_bytes=limits.max_body_bytes,
                )
                body = bytearray()
                if 200 <= response.status < 300:
                    async for chunk in response.aiter_stream():
                        body += chunk
                        if len(body) > limits.max_body_bytes:
                            raise FetchError(FetchCode.TOO_LARGE)
                return FetchResponse(
                    url=asked,
                    status=response.status,
                    content_type=seen.get("content-type", ""),
                    location=seen.get("location"),
                    body=bytes(body),
                )
        except httpcore.TimeoutException:
            raise FetchError(FetchCode.TIMEOUT) from None
        except httpcore.UnsupportedProtocol:
            raise FetchError(FetchCode.BAD_URL) from None
        except (httpcore.NetworkError, httpcore.ProtocolError, OSError):
            raise FetchError(FetchCode.UNREACHABLE) from None


def _headers(raw: Iterable[tuple[bytes, bytes]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in raw:
        out.setdefault(name.decode("latin-1").lower(), value.decode("latin-1"))
    return out


def guarded_fetcher() -> GuardedFetcher:
    """The adapter the worker uses. No parameter: the rule cannot be widened from a
    caller (a test reads this signature)."""
    return GuardedFetcher()


# --- the fake -----------------------------------------------------------------

Canned = FetchResponse | FetchError


@dataclass
class FakeFetcher:
    """A site (or any set of pages) in memory: URL to an answer or an error. A URL not
    in the table answers 404. It applies the same head checks as the real adapter and
    records every URL asked, in order, and the `max_seconds` each came with. `on_fetch`
    is called before each answer (a test moves its fake clock there)."""

    answers: dict[str, Canned] = field(default_factory=dict)
    limits: FetchLimits = FetchLimits()
    on_fetch: Callable[[str], None] | None = None
    requests: list[str] = field(default_factory=list)
    seconds: list[float | None] = field(
        default_factory=list
    )  # each `max_seconds` given
    closed: int = 0  # how many times `aclose` was called

    async def aclose(self) -> None:
        self.closed += 1

    def page(
        self,
        url: str,
        body: bytes | str = b"",
        *,
        content_type: str = "text/html; charset=utf-8",
        status: int = 200,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """Add a page. `headers` may hold `content-encoding` or `content-length`."""
        data = body.encode() if isinstance(body, str) else body
        self.answers[url] = FetchResponse(
            url=url,
            status=status,
            content_type=content_type,
            body=data,
        )
        if headers:
            self._extra[url] = {k.lower(): v for k, v in headers.items()}

    def redirect(self, url: str, to: str, status: int = 301) -> None:
        self.answers[url] = FetchResponse(url=url, status=status, location=to)

    def fail(self, url: str, code: FetchCode) -> None:
        self.answers[url] = FetchError(code)

    def __post_init__(self) -> None:
        self._extra: dict[str, dict[str, str]] = {}

    async def fetch(
        self,
        url: str,
        *,
        accept: frozenset[str] | None = None,
        max_seconds: float | None = None,
    ) -> FetchResponse:
        self.requests.append(url)
        self.seconds.append(max_seconds)
        if self.on_fetch is not None:
            self.on_fetch(url)
        answer = self.answers.get(url) or FetchResponse(url=url, status=404)
        if isinstance(answer, FetchError):
            raise FetchError(answer.code)
        extra = self._extra.get(url, {})
        length = extra.get("content-length")
        vet_head(
            status=answer.status,
            content_type=answer.content_type,
            content_encoding=extra.get("content-encoding"),
            content_length=int(length) if length else len(answer.body),
            accept=accept,
            max_body_bytes=self.limits.max_body_bytes,
        )
        return answer
