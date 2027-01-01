"""A TCP forwarder in front of the copies of `two_copies.py` (T383), on `asyncio`
alone: a new connection goes to the next copy, or to the other when one does not
answer. It reads nothing of what it carries, and an open connection stays on its
copy."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Sequence

HOST = "127.0.0.1"


async def _pipe(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
    try:
        while data := await source.read(65536):
            sink.write(data)
            await sink.drain()
    except OSError:
        pass  # the other end went away (a copy that was killed)
    finally:
        sink.close()


@contextlib.asynccontextmanager
async def balancer(ports: Sequence[int]) -> AsyncIterator[int]:
    """Serve on a free port, and yield it."""
    turn = 0
    open_now: set[asyncio.Task[None]] = set()

    async def forward(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        nonlocal turn
        task = asyncio.current_task()
        assert task is not None
        open_now.add(task)
        task.add_done_callback(open_now.discard)
        for _ in ports:
            port, turn = ports[turn % len(ports)], turn + 1
            try:
                back, out = await asyncio.open_connection(HOST, port)
            except OSError:
                continue
            with contextlib.suppress(asyncio.CancelledError):  # the balancer stops
                await asyncio.gather(_pipe(reader, out), _pipe(back, writer))
            return
        writer.close()

    server = await asyncio.start_server(forward, HOST, 0)
    try:
        yield int(server.sockets[0].getsockname()[1])
    finally:
        server.close()
        for task in open_now:
            task.cancel()
        await server.wait_closed()
