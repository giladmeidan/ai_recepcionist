"""Chunks are read a few at a time (T206 review C3): bounded, in order, and the first
failure stops the rest."""

import asyncio

import pytest
from aibos_api.modules.sources.chunking import Chunk
from aibos_api.modules.sources.parsing import Page
from aibos_api.modules.sources.prompts import Extraction
from aibos_api.modules.sources.reading import CONCURRENCY, read_chunks

pytestmark = pytest.mark.anyio


def chunks(count: int) -> list[Chunk]:
    return [Chunk((Page(n, f"עמוד {n}"),)) for n in range(1, count + 1)]


async def test_at_most_the_limit_run_at_once_and_the_answers_keep_their_order() -> None:
    running = peak = 0

    async def ask(chunk: Chunk) -> Extraction:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        # the first chunks take longest: they would finish last without the order kept
        await asyncio.sleep(0.05 / chunk.pages[0].number)
        running -= 1
        return Extraction(facts=[])

    parts = await read_chunks(chunks(10), ask)
    assert [c.pages[0].number for c, _ in parts] == list(range(1, 11))
    assert peak == CONCURRENCY


async def test_the_first_failure_is_raised_as_it_is_and_the_others_are_cancelled() -> (
    None
):
    started: list[int] = []
    finished: list[int] = []

    async def ask(chunk: Chunk) -> Extraction:
        number = chunk.pages[0].number
        started.append(number)
        if number == 2:
            raise TimeoutError
        await asyncio.sleep(5)
        finished.append(number)
        return Extraction(facts=[])

    with pytest.raises(TimeoutError):
        await read_chunks(chunks(8), ask, limit=3)
    await asyncio.sleep(0.05)
    assert finished == [] and 8 not in started
