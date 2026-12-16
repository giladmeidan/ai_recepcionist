"""Reading a document's chunks a few at a time (T206 review C3). Pure asyncio.

A 60,000-character document is about ten chunks, and a dense chunk can take a minute
of output on its own: read one after another, the whole could pass the attempt's 300 s
and both attempts would restart from zero. So at most `CONCURRENCY` chunks are asked at
once, the answers are kept in the document's order, and the first error stops the rest
(the others are cancelled, never left running behind the attempt). The eval harness
reads its chunks the same way (`scripts/document_evals.py`), so what it times is what
the job does.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from aibos_api.modules.llm import OutputTruncated
from aibos_api.modules.sources.chunking import HALVING_FLOOR, Chunk, halve
from aibos_api.modules.sources.prompts import Extraction

CONCURRENCY = 3
# A reading may ask the model at most this many times more than it has chunks, however
# its answers are cut off (T207 review S6): a tree of halves costs about 31 calls for
# one 6,000-character chunk, and the spend counts against the platform cap and the
# business's sources cap (T323).
EXTRA_CALLS = 10


class TooManyCalls(OutputTruncated):
    """The answers were cut off so often that the reading used its calls. It is a
    cut-off answer for the owner (`model_cut_off`) and, like one cut off at the floor,
    is not tried again: a second attempt would run the same tree."""


async def read_chunks(
    chunks: Sequence[Chunk],
    ask: Callable[[Chunk], Awaitable[Extraction]],
    *,
    limit: int = CONCURRENCY,
) -> list[tuple[Chunk, Extraction]]:
    """Every chunk with its extraction, in the document's order, at most `limit` at a
    time. The first failure is raised as it is, after the rest are cancelled."""

    async def one(chunk: Chunk) -> list[tuple[Chunk, Extraction]]:
        return [(chunk, await ask(chunk))]

    return await _in_order(chunks, one, limit)


async def read_in_halves(
    chunks: Sequence[Chunk],
    call: Callable[[Chunk], Awaitable[Extraction]],
    *,
    limit: int = CONCURRENCY,
    floor: int = HALVING_FLOOR,
    max_calls: int | None = None,
) -> list[tuple[Chunk, Extraction]]:
    """`read_chunks`, with a cut-off answer asked again in halves (`ask_in_halves`). The
    result has one entry per CALL that was answered (a chunk, or the part of it that was
    asked), in the document's order: `verify` caps and checks each answer against what
    the model was shown. At most `max_calls` calls, counted over every chunk and every
    half (default `2 × chunks + EXTRA_CALLS`); the call after that raises
    `TooManyCalls`."""
    allowed = 2 * len(chunks) + EXTRA_CALLS if max_calls is None else max_calls
    used = 0

    async def counted(chunk: Chunk) -> Extraction:
        nonlocal used
        used += 1
        if used > allowed:
            raise TooManyCalls("the reading used its calls")
        return await call(chunk)

    async def one(chunk: Chunk) -> list[tuple[Chunk, Extraction]]:
        return await ask_in_halves(chunk, counted, floor=floor)

    return await _in_order(chunks, one, limit)


async def _in_order(
    chunks: Sequence[Chunk],
    one: Callable[[Chunk], Awaitable[list[tuple[Chunk, Extraction]]]],
    limit: int,
) -> list[tuple[Chunk, Extraction]]:
    gate = asyncio.Semaphore(limit)

    async def gated(chunk: Chunk) -> list[tuple[Chunk, Extraction]]:
        async with gate:
            return await one(chunk)

    tasks = [asyncio.ensure_future(gated(chunk)) for chunk in chunks]
    try:
        return [part for parts in await asyncio.gather(*tasks) for part in parts]
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def ask_in_halves(
    chunk: Chunk,
    ask: Callable[[Chunk], Awaitable[Extraction]],
    *,
    floor: int = HALVING_FLOOR,
) -> list[tuple[Chunk, Extraction]]:
    """`ask(chunk)`; when its answer is cut off (`OutputTruncated`), each half of the
    chunk is asked in its turn (recursively, at line breaks, down to about `floor`
    characters). The result is one (part, answer) per answered call, in the page's
    order: the answers are NOT joined, so each keeps its own cap and is checked against
    the part the model was shown. A part that cannot be cut further and is still cut off
    raises the same error, so the source fails `model_cut_off`. Every call goes through
    `ask`, so each has its own log record. Any other error is raised as it is: only a
    cut-off answer is asked again."""
    try:
        return [(chunk, await ask(chunk))]
    except TooManyCalls:
        raise
    except OutputTruncated:
        halves = halve(chunk, floor)
        if halves is None:
            raise
    parts: list[tuple[Chunk, Extraction]] = []
    for half in halves:
        parts += await ask_in_halves(half, ask, floor=floor)
    return parts
