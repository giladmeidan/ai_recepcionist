"""`FreezableProxy.freeze()` means "nothing more is forwarded" (T049, T036 QA Q4).

The proxy sits in front of a tiny local TCP server that records what it gets and sends
what the test tells it to. No Postgres is involved. The old `freeze()` only set a flag
that each pump thread looked at once per pass of a 0.1 s `select`, so a chunk that
arrived during that wait was forwarded after `freeze()` had returned. Every case here
sends its bytes immediately after `freeze()` returns, which is the moment that race
lives in.

`FreezableProxy` itself comes from the `make_proxy` fixture: a test file cannot import
`conftest.py`.
"""

import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

ROUNDS = 20
SILENT_SECONDS = 0.3  # how long nothing may arrive after freeze() has returned
ARRIVE_SECONDS = 2.0  # how long it may take after thaw()


class RecordingServer:
    """Accepts connections, records every byte received per connection, and sends bytes
    when told to. It never answers by itself."""

    def __init__(self) -> None:
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self._lock = threading.Lock()
        self._connections: list[socket.socket] = []
        self._received: list[bytearray] = []
        self.reading = threading.Event()  # clear it and the server stops reading
        self.reading.set()
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._listener.getsockname()
        return str(host), int(port)

    def _accept(self) -> None:
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            with self._lock:
                self._connections.append(connection)
                self._received.append(bytearray())
                index = len(self._received) - 1
            threading.Thread(
                target=self._read, args=(connection, index), daemon=True
            ).start()

    def _read(self, connection: socket.socket, index: int) -> None:
        try:
            while self.reading.wait() and (data := connection.recv(65536)):
                with self._lock:
                    self._received[index] += data
        except OSError:
            return

    def received(self, index: int) -> bytes:
        with self._lock:
            return bytes(self._received[index])

    def connection(self, index: int) -> socket.socket:
        with self._lock:
            return self._connections[index]

    def wait_for(self, index: int, expected: bytes, seconds: float) -> bool:
        """True when connection `index` has received at least `expected` (exactly, from
        the start) within `seconds`."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if self.received(index) == expected:
                    return True
            except IndexError:
                pass
            time.sleep(0.005)
        return False

    def close(self) -> None:
        self.reading.set()
        self._listener.close()
        with self._lock:
            for connection in self._connections:
                connection.close()


@pytest.fixture
def server() -> Iterator[RecordingServer]:
    made = RecordingServer()
    yield made
    made.close()


def read_for(client: socket.socket, seconds: float) -> bytes:
    """Everything the client receives in the next `seconds`."""
    client.settimeout(0.02)
    got = b""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            chunk = client.recv(65536)
        except TimeoutError:
            continue
        if not chunk:
            break
        got += chunk
    return got


def read_until(client: socket.socket, expected: bytes, seconds: float) -> bytes:
    """Reads until `expected` has arrived whole or `seconds` pass; returns what came."""
    got = b""
    deadline = time.monotonic() + seconds
    while len(got) < len(expected) and time.monotonic() < deadline:
        got += read_for(client, 0.02)
    return got


def connect_warm(port: int, server: RecordingServer, index: int) -> socket.socket:
    """A fresh client through the proxy, warmed with one round trip each way, so every
    pump is idle in its wait when the test freezes. `index` is the connection's place
    among the server's connections."""
    client = socket.create_connection(("127.0.0.1", port))
    client.sendall(b"ping")
    assert server.wait_for(index, b"ping", ARRIVE_SECONDS)
    server.connection(index).sendall(b"pong")
    assert read_until(client, b"pong", ARRIVE_SECONDS) == b"pong"
    return client


def assert_quiet_then_whole(
    proxy: Any, server: RecordingServer, client: socket.socket, index: int, round_: str
) -> None:
    """Freeze, send both ways at once, see nothing cross, thaw, see it all arrive whole
    and in order. `index` is the connection's place among the server's connections."""
    before = server.received(index)
    proxy.freeze()
    # Immediately: the bytes the old proxy's pumps were still waiting to forward.
    client.sendall(b"up-1")
    client.sendall(b"up-2")
    server.connection(index).sendall(b"down-1")
    server.connection(index).sendall(b"down-2")
    to_client = read_for(client, SILENT_SECONDS)
    crossed = []
    if to_client:
        crossed.append(f"to the client {to_client!r}")
    if server.received(index) != before:
        crossed.append(f"to the server {server.received(index)[len(before) :]!r}")
    assert not crossed, f"{round_}: bytes crossed a frozen proxy: {'; '.join(crossed)}"
    proxy.thaw()
    assert read_until(client, b"down-1down-2", ARRIVE_SECONDS) == b"down-1down-2"
    assert server.wait_for(index, before + b"up-1up-2", ARRIVE_SECONDS)


def test_nothing_is_forwarded_after_freeze_returns_and_all_of_it_after_thaw(
    make_proxy: Callable[[tuple[str, int]], Any], server: RecordingServer
) -> None:
    proxy = make_proxy(server.address)
    port = proxy.start()
    for index in range(ROUNDS):  # fresh connections, one after the other
        client = connect_warm(port, server, index)
        try:
            assert_quiet_then_whole(proxy, server, client, index, f"connection {index}")
        finally:
            client.close()


def test_a_second_freeze_on_the_same_connection_is_quiet_too(
    make_proxy: Callable[[tuple[str, int]], Any], server: RecordingServer
) -> None:
    proxy = make_proxy(server.address)
    client = connect_warm(proxy.start(), server, 0)
    try:
        assert_quiet_then_whole(proxy, server, client, 0, "first freeze")
        assert_quiet_then_whole(proxy, server, client, 0, "second freeze")
    finally:
        client.close()


def test_freeze_with_no_connection_returns_at_once(
    make_proxy: Callable[[tuple[str, int]], Any], server: RecordingServer
) -> None:
    proxy = make_proxy(server.address)
    proxy.start()
    started = time.monotonic()
    proxy.freeze()
    assert time.monotonic() - started < 0.1
    proxy.thaw()


def test_freeze_after_the_connections_were_killed_does_not_wait_for_dead_pumps(
    make_proxy: Callable[[tuple[str, int]], Any], server: RecordingServer
) -> None:
    proxy = make_proxy(server.address)
    client = connect_warm(proxy.start(), server, 0)
    try:
        proxy.kill_connections()
        started = time.monotonic()
        proxy.freeze()
        assert time.monotonic() - started < 0.5
    finally:
        client.close()


STALL_SETTLE_SECONDS = 0.5  # no byte accepted for this long: the pump has stopped


def stall_the_pump(client: socket.socket, server: RecordingServer) -> int:
    """Send until the proxy's client-to-server pump is stuck in `sendall`; return the
    bytes sent. The server stops reading, so its buffers and the proxy's fill. A full
    client buffer alone proves nothing (the pump may still be draining it into buffers
    that have room), so it keeps going until a whole settle interval accepts nothing:
    only a pump blocked in `sendall` stops taking bytes from the client that long."""
    server.reading.clear()
    client.setblocking(False)
    chunk = b"x" * 65536
    sent = 0
    last_progress = time.monotonic()
    deadline = last_progress + 30
    while time.monotonic() < deadline:
        try:
            sent += client.send(chunk)
            last_progress = time.monotonic()
        except BlockingIOError:
            time.sleep(0.01)
        if time.monotonic() - last_progress >= STALL_SETTLE_SECONDS:
            return sent
    raise AssertionError(f"could not stall the proxy after {sent} bytes")


def test_a_pump_that_cannot_park_makes_freeze_fail_instead_of_hang(
    make_proxy: Callable[[tuple[str, int]], Any], server: RecordingServer
) -> None:
    """The server never reads, so the client-to-server pump ends up blocked in
    `sendall`, which no flag can interrupt. `freeze()` must say so within its bound."""
    proxy = make_proxy(server.address)
    client = connect_warm(proxy.start(), server, 0)
    try:
        stall_the_pump(client, server)
        started = time.monotonic()
        with pytest.raises(TimeoutError, match="did not go quiet"):
            proxy.freeze(quiesce_seconds=0.5)
        assert time.monotonic() - started < 2  # bounded, not a hang
    finally:
        client.close()
