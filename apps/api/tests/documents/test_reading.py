"""Chunks are read a few at a time (T206 review C3): bounded, in order, and the first
failure stops the rest."""

import asyncio
import datetime

import pytest
from aibos_api.modules.llm import OutputTruncated
from aibos_api.modules.sources.chunking import HALVING_FLOOR, Chunk
from aibos_api.modules.sources.extract import failure_code
from aibos_api.modules.sources.parsing import Page
from aibos_api.modules.sources.prompts import Extraction, FactOut, FieldValue
from aibos_api.modules.sources.reading import (
    CONCURRENCY,
    EXTRA_CALLS,
    TooManyCalls,
    ask_in_halves,
    read_chunks,
    read_in_halves,
)
from aibos_api.modules.sources.verify import verify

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


async def test_a_cut_off_answer_is_asked_again_in_halves_one_answer_a_call() -> None:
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
    parts = await ask_in_halves(whole, ask)
    assert asked[0] == whole and len(asked) == 3
    # One answer for each half, in the order of the page, each with the half it was
    # asked about (not joined: each keeps its own cap, review C8).
    assert [part for part, _ in parts] == asked[1:]
    assert [f.quote for _, extraction in parts for f in extraction.facts] == [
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


def full_tree_chunk() -> Chunk:
    """About 6,000 characters: halved to parts under the floor, 31 calls if every part
    that can be halved is cut off."""
    return Chunk((Page(1, "\n".join(f"שורה {n:03d} " + "ש" * 90 for n in range(60))),))


def cut_off_while_halvable(calls: list[Chunk]) -> object:
    async def ask(chunk: Chunk) -> Extraction:
        calls.append(chunk)
        if sum(len(p.text) for p in chunk.pages) > HALVING_FLOOR:
            raise OutputTruncated("cut")
        return Extraction(facts=[])

    return ask


async def test_the_reading_asks_the_model_a_bounded_number_of_times() -> None:
    calls: list[Chunk] = []
    ask = cut_off_while_halvable(calls)
    # Without a limit the tree is 31 calls for one chunk (review S6) ...
    await read_in_halves([full_tree_chunk()], ask, max_calls=1_000)  # type: ignore[arg-type]
    assert len(calls) == 31
    # ... with the default, 2 x chunks + EXTRA_CALLS, the call after the last is not
    # made, and the error is a cut-off answer (so the source fails `model_cut_off`).
    calls.clear()
    with pytest.raises(TooManyCalls) as caught:
        await read_in_halves([full_tree_chunk()], ask)  # type: ignore[arg-type]
    assert len(calls) == 2 * 1 + EXTRA_CALLS
    assert isinstance(caught.value, OutputTruncated)


async def test_the_limit_is_counted_over_every_chunk_of_the_reading() -> None:
    calls: list[Chunk] = []
    ask = cut_off_while_halvable(calls)
    chunks = [full_tree_chunk(), full_tree_chunk(), full_tree_chunk()]
    with pytest.raises(TooManyCalls):
        await read_in_halves(chunks, ask, limit=1)  # type: ignore[arg-type]
    assert len(calls) == 2 * 3 + EXTRA_CALLS


ROWS = [f"שירות מספר {n:03d} במחיר {100 + n} ש״ח" for n in range(200)]


def price_of(n: int) -> FactOut:
    return FactOut(
        kind="service",
        fields=[
            FieldValue(name="name", value=f"שירות מספר {n:03d}"),
            FieldValue(name="price_kind", value="fixed"),
            FieldValue(name="price_amount", value=str(100 + n)),
        ],
        page=1,
        quote=ROWS[n],
        confidence="high",
        reads_like_a_rule=False,
    )


async def test_the_facts_of_both_halves_are_kept_not_cut_to_one_chunks_cap() -> None:
    whole = Chunk((Page(1, "\n".join(ROWS)),))

    async def ask(chunk: Chunk) -> Extraction:
        rows = chunk.pages[0].text.split("\n")
        if len(rows) > 100:
            raise OutputTruncated("cut")  # the first call: 200 rows, cut off
        return Extraction(facts=[price_of(ROWS.index(row)) for row in rows])

    parts = await read_in_halves([whole], ask)
    assert [len(e.facts) for _, e in parts] == [100, 100]
    kept = verify(parts, file_name="x", uploaded_on=datetime.date(2026, 12, 6))
    assert (len(kept.suggestions), kept.dropped) == (200, 0)


def test_a_cut_off_that_halving_could_not_cure_is_not_tried_again() -> None:
    # A part cut off at the floor, or a reading out of calls: the same tree would run
    # again in a second attempt (review S6), so both are final, as `model_cut_off`.
    for error in (OutputTruncated("cut"), TooManyCalls("calls")):
        assert failure_code(error) == ("model_cut_off", True)
