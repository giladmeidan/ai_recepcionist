"""A server on this machine that answers any request with some bytes and then says
nothing more, or one byte at a time (T378 review C1): a storage server that stalls
inside an answer. It runs in threads of its own, so a test can see an event loop stand
still."""

import contextlib
import socket
import threading
import time
from collections.abc import Iterator

# How long it goes on before it gives up itself, so that a failing test ends.
SERVER_SECONDS = 8.0
# A header line that never ends, and a body shorter than it says.
IN_THE_HEADERS = b"HTTP/1.1 200 OK\r\nX-Slow: "
IN_THE_BODY = b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\nfirst"


@contextlib.contextmanager
def slow_server(
    start: bytes,
    *,
    drip: bool = False,
    seconds: float = SERVER_SECONDS,
    heard: list[bytes] | None = None,
) -> Iterator[str]:
    """Its address, answering for `seconds` after a request. What the first bytes of
    each request were goes into `heard`."""
    stop = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.05)

    def answer(connection: socket.socket) -> None:
        with connection, contextlib.suppress(OSError):
            request = connection.recv(65536)
            if heard is not None:
                heard.append(request)
            connection.sendall(start)
            end = time.monotonic() + seconds
            while not stop.wait(0.1) and time.monotonic() < end:
                if drip:
                    connection.sendall(b"x")

    def serve() -> None:
        while not stop.is_set():
            with contextlib.suppress(TimeoutError, OSError):
                connection, _ = listener.accept()
                threading.Thread(target=answer, args=(connection,), daemon=True).start()

    serving = threading.Thread(target=serve, daemon=True)
    serving.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        stop.set()
        serving.join()
        listener.close()
