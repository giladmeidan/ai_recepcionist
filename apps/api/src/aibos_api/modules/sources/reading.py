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


async def read_chunks(
    chunks: Sequence[Chunk],
    ask: Callable[[Chunk], Awaitable[Extraction]],
    *,
    limit: int = CONCURRENCY,
) -> list[tuple[Chunk, Extraction]]:
    """Every chunk with its extraction, in the document's order, at most `limit` at a
    time. The first failure is raised as it is, after the rest are cancelled."""
    gate = asyncio.Semaphore(limit)

    async def one(chunk: Chunk) -> tuple[Chunk, Extraction]:
        async with gate:
            return chunk, await ask(chunk)

    tasks = [asyncio.ensure_future(one(chunk)) for chunk in chunks]
    try:
        return list(await asyncio.gather(*tasks))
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
) -> Extraction:
    """`ask(chunk)`; when its answer is cut off (`OutputTruncated`), each half of the
    chunk is asked in its turn (recursively, at line breaks, down to about `floor`
    characters) and the facts are joined in the page's order. A part that cannot be cut
    further and is still cut off raises the same error, so the source fails
    `model_cut_off`. Every call goes through `ask`, so each has its own log record. Any
    other error is raised as it is: only a cut-off answer is asked again."""
    try:
        return await ask(chunk)
    except OutputTruncated:
        halves = halve(chunk, floor)
        if halves is None:
            raise
    facts = []
    for half in halves:
        facts += (await ask_in_halves(half, ask, floor=floor)).facts
    return Extraction(facts=facts)
