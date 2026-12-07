"""Chunks are read a few at a time (T206 review C3): bounded, in order, and the first
failure stops the rest."""

import asyncio

import pytest
from aibos_api.modules.llm import OutputTruncated
from aibos_api.modules.sources.chunking import Chunk
from aibos_api.modules.sources.parsing import Page
from aibos_api.modules.sources.prompts import Extraction, FactOut
from aibos_api.modules.sources.reading import CONCURRENCY, ask_in_halves, read_chunks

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


# --- a cut-off answer is asked again in halves (T207 criterion 12) --------------------


def long_chunk() -> Chunk:
    return Chunk((Page(1, "\n".join(f"שורה {n:03d} " + "ש" * 80 for n in range(40))),))


async def test_a_cut_off_answer_is_asked_again_in_halves_and_the_facts_are_joined() -> (
    None
):
    asked: list[Chunk] = []

    async def ask(chunk: Chunk) -> Extraction:
        asked.append(chunk)
        if sum(len(p.text) for p in chunk.pages) > 2_000:
            raise OutputTruncated("cut")
        first = chunk.pages[0].text.split("\n")[0]
        return Extraction(
            facts=[
                FactOut(
                    kind="faq",
                    fields=[],
                    page=1,
                    quote=first,
                    confidence="high",
                    reads_like_a_rule=False,
                )
            ]
        )

    whole = long_chunk()
    joined = await ask_in_halves(whole, ask)
    assert asked[0] == whole and len(asked) == 3
    # One fact from each half, in the order of the page.
    assert [f.quote for f in joined.facts] == [
        asked[1].pages[0].text.split("\n")[0],
        asked[2].pages[0].text.split("\n")[0],
    ]
    assert asked[1].pages[0].text + "\n" + asked[2].pages[0].text == (
        whole.pages[0].text
    )


async def test_a_part_that_is_still_cut_off_at_the_floor_raises_the_cut_off() -> None:
    calls = 0

    async def ask(chunk: Chunk) -> Extraction:
        nonlocal calls
        calls += 1
        raise OutputTruncated("cut")

    with pytest.raises(OutputTruncated):
        await ask_in_halves(long_chunk(), ask)
    # 40 lines of about 90 characters: halved down to parts of at most the floor; the
    # first part to reach it ends everything (no part is asked twice).
    assert 3 <= calls <= 2 * 8


async def test_another_error_is_not_asked_again() -> None:
    calls = 0

    async def ask(chunk: Chunk) -> Extraction:
        nonlocal calls
        calls += 1
        raise TimeoutError

    with pytest.raises(TimeoutError):
        await ask_in_halves(long_chunk(), ask)
    assert calls == 1
