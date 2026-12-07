"""T207 step 1, criteria 2 and 3: the guarded fetch adapter, over a real socket on
loopback with an injected resolver (no name is looked up, nothing reaches the internet),
and the fake that every other test uses."""

import asyncio
import inspect
import ipaddress
import socket
from collections.abc import Iterable

import httpcore
import pytest
from aibos_api.core.fetch import (
    USER_AGENT,
    FakeFetcher,
    FetchCode,
    FetchError,
    FetchLimits,
    FetchResponse,
    GuardedFetcher,
    Resolver,
    guarded_fetcher,
    is_public_address,
    system_resolver,
)

from .loopback import Handler, listening, ok

pytestmark = pytest.mark.anyio

BLOCKED = [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "100.64.0.1",
    "169.254.169.254",
    "0.0.0.0",
    "224.0.0.1",
    "::1",
    "fe80::1",
    "fd00:ec2::254",
    "::ffff:127.0.0.1",
    "64:ff9b::7f00:1",
    "2002:7f00:1::",
    "ff02::1",
    "fec0::1",
]
PUBLIC = ["93.184.216.34", "8.8.8.8", "2606:4700::1111", "::ffff:8.8.8.8"]


def table(**names: list[str]) -> tuple[Resolver, list[str]]:
    """A resolver that answers from a table and counts its lookups."""
    asked: list[str] = []

    async def resolve(host: str, port: int) -> list[str]:
        asked.append(host)
        return names[host.replace("-", "_").replace(".", "_")]

    return resolve, asked


def loopback_only(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """The test-only allow rule: the guard's own, plus the listener's address."""
    return is_public_address(ip) or str(ip) == "127.0.0.1"


@pytest.mark.parametrize("address", BLOCKED)
@pytest.mark.parametrize("second", [None, "93.184.216.34"])
async def test_a_name_resolving_inside_is_refused_and_nothing_connects(
    address: str, second: str | None
) -> None:
    answers = [address] if second is None else [second, address]
    async with listening(ok(b"secret")) as server:
        resolve, _ = table(evil_example=answers)
        fetcher = GuardedFetcher(resolver=resolve)
        with pytest.raises(FetchError) as refused:
            await fetcher.fetch(f"http://evil.example:{server.port}/")
        assert refused.value.code is FetchCode.BLOCKED_ADDRESS
        assert "evil" not in str(refused.value)
        await asyncio.sleep(0.05)
        assert server.connections == 0
    await fetcher.aclose()


@pytest.mark.parametrize(
    "literal", ["127.1", "2130706433", "0x7f.0.0.1", "[::1]", "127.0.0.1"]
)
async def test_an_address_spelled_as_a_host_is_refused_with_no_lookup(
    literal: str,
) -> None:
    async with listening(ok(b"secret")) as server:
        resolve, asked = table()
        fetcher = GuardedFetcher(resolver=resolve)
        with pytest.raises(FetchError) as refused:
            await fetcher.fetch(f"http://{literal}:{server.port}/")
        assert refused.value.code is FetchCode.BLOCKED_ADDRESS
        assert asked == []
        assert server.connections == 0
    await fetcher.aclose()


@pytest.mark.parametrize("address", PUBLIC)
def test_public_addresses_pass_the_rule(address: str) -> None:
    assert is_public_address(ipaddress.ip_address(address))


@pytest.mark.parametrize("address", BLOCKED)
def test_inside_addresses_fail_the_rule(address: str) -> None:
    assert not is_public_address(ipaddress.ip_address(address))


async def test_a_redirect_hop_to_a_name_that_resolves_inside_is_refused() -> None:
    async def redirect(_: bytes, writer: asyncio.StreamWriter) -> None:
        writer.write(
            b"HTTP/1.1 302 Found\r\nLocation: http://inner.example:1/x\r\n"
            b"Content-Length: 0\r\nConnection: close\r\n\r\n"
        )
        await writer.drain()

    async with listening(redirect) as server:
        resolve, asked = table(ok_example=["127.0.0.1"], inner_example=["10.0.0.1"])
        fetcher = GuardedFetcher(resolver=resolve, allow=loopback_only)
        first = await fetcher.fetch(f"http://ok.example:{server.port}/")
        assert (first.status, first.location) == (302, "http://inner.example:1/x")
        assert first.body == b""  # a redirect's body is not read
        with pytest.raises(FetchError) as refused:
            await fetcher.fetch(first.location or "")
        assert refused.value.code is FetchCode.BLOCKED_ADDRESS
        assert asked == ["ok.example", "inner.example"]
        assert server.connections == 1
    await fetcher.aclose()


async def test_the_checked_address_is_connected_and_the_name_is_the_tls_name() -> None:
    connected: list[str] = []
    tls_names: list[str] = []

    class Stream(httpcore.AsyncNetworkStream):
        async def start_tls(
            self,
            ssl_context: object,
            server_hostname: str | None = None,
            timeout: float | None = None,
        ) -> httpcore.AsyncNetworkStream:
            tls_names.append(server_hostname or "")
            raise httpcore.ConnectError("stop here")

        async def aclose(self) -> None:
            pass

    class Recorder(httpcore.AsyncNetworkBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[object] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            connected.append(host)
            return Stream()

    lookups = [["93.184.216.34"], ["10.0.0.1"]]
    asked: list[str] = []

    async def changing(host: str, port: int) -> list[str]:
        asked.append(host)
        return lookups.pop(0)

    fetcher = GuardedFetcher(resolver=changing, network_backend=Recorder())
    with pytest.raises(FetchError) as failed:
        await fetcher.fetch("https://dana.example/")
    assert failed.value.code is FetchCode.UNREACHABLE
    # One lookup for the one connection; the TCP peer is the checked address; the
    # certificate is checked against the host, never the address.
    assert asked == ["dana.example"]
    assert connected == ["93.184.216.34"]
    assert tls_names == ["dana.example"]
    await fetcher.aclose()


async def test_proxy_settings_in_the_environment_change_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    async with listening(ok("שלום".encode())) as server:
        resolve, _ = table(ok_example=["127.0.0.1"])
        fetcher = GuardedFetcher(resolver=resolve, allow=loopback_only)
        page = await fetcher.fetch(f"http://ok.example:{server.port}/a?b=1")
        assert page.status == 200
        assert page.body == "שלום".encode()
        assert server.connections == 1
    await fetcher.aclose()


async def test_the_request_is_fixed_no_cookie_no_compression() -> None:
    async with listening(ok(b"x")) as server:
        resolve, _ = table(ok_example=["127.0.0.1"])
        fetcher = GuardedFetcher(resolver=resolve, allow=loopback_only)
        await fetcher.fetch(f"http://ok.example:{server.port}/p")
        raw = server.requests[0].decode("latin-1")
        lines = raw.split("\r\n")
        assert lines[0] == "GET /p HTTP/1.1"
        headers = {
            k.lower(): v for k, _, v in (x.partition(": ") for x in lines[1:] if x)
        }
        assert headers["accept-encoding"] == "identity"
        assert headers["user-agent"] == USER_AGENT
        assert headers["host"] == f"ok.example:{server.port}"
        assert "cookie" not in headers
    await fetcher.aclose()


def test_the_production_factory_has_no_parameter_and_the_limits_are_the_briefs() -> (
    None
):
    assert list(inspect.signature(guarded_fetcher).parameters) == []
    limits = FetchLimits()
    assert (limits.max_body_bytes, limits.connect_seconds, limits.page_seconds) == (
        2 * 1024 * 1024,
        5.0,
        10.0,
    )


async def test_the_production_adapter_refuses_loopback_with_no_help() -> None:
    async with listening(ok(b"secret")) as server:
        fetcher = guarded_fetcher()
        with pytest.raises(FetchError) as refused:
            await fetcher.fetch(f"http://127.0.0.1:{server.port}/")
        assert refused.value.code is FetchCode.BLOCKED_ADDRESS
        assert server.connections == 0
    await fetcher.aclose()


# --- limits -------------------------------------------------------------------


async def get(
    handler: Handler,
    limits: FetchLimits | None = None,
    accept: frozenset[str] | None = None,
) -> FetchResponse:
    async with listening(handler) as server:
        resolve, _ = table(ok_example=["127.0.0.1"])
        fetcher = GuardedFetcher(
            resolver=resolve, allow=loopback_only, limits=limits or FetchLimits()
        )
        try:
            return await fetcher.fetch(
                f"http://ok.example:{server.port}/", accept=accept
            )
        finally:
            await fetcher.aclose()


async def code_of(
    handler: Handler,
    limits: FetchLimits | None = None,
    accept: frozenset[str] | None = None,
) -> FetchCode:
    with pytest.raises(FetchError) as refused:
        await get(handler, limits, accept)
    return refused.value.code


async def test_exactly_two_mib_is_read_and_one_byte_more_is_not() -> None:
    limit = FetchLimits().max_body_bytes
    page = await get(ok(b"a" * limit))
    assert len(page.body) == limit
    assert await code_of(ok(b"a" * (limit + 1))) is FetchCode.TOO_LARGE

    async def without_length(_: bytes, writer: asyncio.StreamWriter) -> None:
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n"
        )
        writer.write(b"a" * (limit + 1))
        await writer.drain()

    assert await code_of(without_length) is FetchCode.TOO_LARGE  # no length announced


async def test_a_server_that_trickles_ends_at_the_page_deadline() -> None:
    async def trickle(_: bytes, writer: asyncio.StreamWriter) -> None:
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n"
        )
        while True:
            writer.write(b"x")
            await writer.drain()
            await asyncio.sleep(0.05)

    loop = asyncio.get_running_loop()
    began = loop.time()
    assert await code_of(trickle, FetchLimits(page_seconds=0.4)) is FetchCode.TIMEOUT
    assert loop.time() - began < 2


async def test_a_compressed_answer_and_a_pdf_are_refused_before_their_body() -> None:
    assert (
        await code_of(ok(b"zz", extra="Content-Encoding: gzip\r\n"))
        is FetchCode.ENCODED
    )
    pdf = ok(b"%PDF-1.7", content_type="application/pdf")
    assert (
        await code_of(pdf, accept=frozenset({"text/html"}))
        is FetchCode.NOT_ALLOWED_TYPE
    )
    html = await get(ok(b"<p>x"), accept=frozenset({"text/html"}))
    assert html.body == b"<p>x"


# --- the fake -----------------------------------------------------------------


async def test_the_fake_answers_like_the_adapter_and_records() -> None:
    fake = FakeFetcher(limits=FetchLimits(max_body_bytes=10))
    fake.page("https://a.example/", "<p>hi")
    fake.page("https://a.example/big", "x" * 11)
    fake.page("https://a.example/doc", b"%PDF", content_type="application/pdf")
    fake.page("https://a.example/gz", "zz", headers={"Content-Encoding": "gzip"})
    fake.redirect("https://a.example/old", "https://a.example/")
    fake.fail("https://a.example/down", FetchCode.UNREACHABLE)
    html = frozenset({"text/html"})
    assert (await fake.fetch("https://a.example/", accept=html)).body == b"<p>hi"
    assert (await fake.fetch("https://a.example/old")).location == "https://a.example/"
    assert (await fake.fetch("https://a.example/missing")).status == 404
    for url, code in [
        ("big", FetchCode.TOO_LARGE),
        ("doc", FetchCode.NOT_ALLOWED_TYPE),
        ("gz", FetchCode.ENCODED),
        ("down", FetchCode.UNREACHABLE),
    ]:
        with pytest.raises(FetchError) as refused:
            await fake.fetch(f"https://a.example/{url}", accept=html)
        assert refused.value.code is code
    assert fake.requests[0] == "https://a.example/"
    assert len(fake.requests) == 7


# --- the system resolver and the connect fallback (offline) ---------------------


async def test_the_production_adapter_refuses_localhost_by_name_unconnected() -> None:
    """The real `system_resolver` runs: `localhost` is answered by the hosts file, with
    no network, and every address it gives is inside."""
    async with listening(ok(b"secret")) as server:
        fetcher = guarded_fetcher()
        with pytest.raises(FetchError) as refused:
            await fetcher.fetch(f"http://localhost:{server.port}/")
        assert refused.value.code is FetchCode.BLOCKED_ADDRESS
        await asyncio.sleep(0.05)
        assert server.connections == 0
    await fetcher.aclose()


def _answers(monkeypatch: pytest.MonkeyPatch, result: object) -> list[tuple[str, int]]:
    """Make the running loop's `getaddrinfo` answer `result` (or raise it)."""
    asked: list[tuple[str, int]] = []
    loop = asyncio.get_running_loop()

    async def getaddrinfo(host: str, port: int, **_: object) -> object:
        asked.append((host, port))
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(loop, "getaddrinfo", getaddrinfo)
    return asked


async def test_the_system_resolver_gives_each_address_once_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    infos = [
        (2, 1, 6, "", ("93.184.216.34", 80)),
        (10, 1, 6, "", ("2606:4700::1111", 80, 0, 0)),
        (2, 1, 6, "", ("93.184.216.34", 80)),
    ]
    asked = _answers(monkeypatch, infos)
    assert await system_resolver("dana.example", 80) == [
        "93.184.216.34",
        "2606:4700::1111",
    ]
    assert asked == [("dana.example", 80)]


async def test_a_name_that_does_not_resolve_is_unreachable_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, socket.gaierror(-2, "Name or service not known"))
    with pytest.raises(FetchError) as failed:
        await system_resolver("nowhere.example", 443)
    assert failed.value.code is FetchCode.UNREACHABLE
    fetcher = guarded_fetcher()
    with pytest.raises(FetchError) as through:
        await fetcher.fetch("http://nowhere.example/")
    assert through.value.code is FetchCode.UNREACHABLE
    await fetcher.aclose()


async def test_an_empty_answer_is_unreachable_and_connects_to_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, [])
    assert await system_resolver("dana.example", 80) == []
    connected: list[str] = []

    class Nothing(httpcore.AsyncNetworkBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            connected.append(host)
            raise AssertionError("nothing may connect")

    fetcher = GuardedFetcher(network_backend=Nothing())
    with pytest.raises(FetchError) as failed:
        await fetcher.fetch("http://dana.example/")
    assert failed.value.code is FetchCode.UNREACHABLE
    assert connected == []
    await fetcher.aclose()


async def test_the_second_checked_address_is_tried_after_a_connect_error() -> None:
    connected: list[str] = []

    class Down(httpcore.AsyncNetworkBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            connected.append(host)
            raise httpcore.ConnectError("refused")

    async def two(host: str, port: int) -> list[str]:
        return ["93.184.216.34", "8.8.8.8"]

    fetcher = GuardedFetcher(resolver=two, network_backend=Down())
    with pytest.raises(FetchError) as failed:
        await fetcher.fetch("http://dana.example/")
    assert failed.value.code is FetchCode.UNREACHABLE
    assert connected == ["93.184.216.34", "8.8.8.8"]  # both, in the order answered
    await fetcher.aclose()


async def test_max_seconds_shortens_the_pages_own_limit_and_never_lengthens_it() -> (
    None
):
    async def trickle(_: bytes, writer: asyncio.StreamWriter) -> None:
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n"
        )
        while True:
            writer.write(b"x")
            await writer.drain()
            await asyncio.sleep(0.05)

    loop = asyncio.get_running_loop()
    async with listening(trickle) as server:
        resolve, _ = table(ok_example=["127.0.0.1"])
        url = f"http://ok.example:{server.port}/"
        shorter = GuardedFetcher(resolver=resolve, allow=loopback_only)  # 10 s default
        began = loop.time()
        with pytest.raises(FetchError) as cut:
            await shorter.fetch(url, max_seconds=0.3)
        assert cut.value.code is FetchCode.TIMEOUT
        assert loop.time() - began < 2
        longer = GuardedFetcher(
            resolver=resolve, allow=loopback_only, limits=FetchLimits(page_seconds=0.3)
        )
        began = loop.time()
        with pytest.raises(FetchError) as capped:
            await longer.fetch(url, max_seconds=30.0)  # the port's own 0.3 s wins
        assert capped.value.code is FetchCode.TIMEOUT
        assert loop.time() - began < 2
    await shorter.aclose()
    await longer.aclose()
