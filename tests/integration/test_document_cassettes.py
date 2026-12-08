"""The document reading's recorded conversation, replayed through the real adapter, and
the one session that records it (T206 step 3, criterion 12).

TWO DOCUMENTS, three real calls on Haiku (cap `MAX_RECORDED_CALLS`), recorded once into
`cassettes/documents/`:

    price_list   three pages in one chunk: prices, hours with a closed Saturday and a
                 dated day, a policy, a rule with no topic, a person, a question; its
                 first page says "מעודכן לנובמבר 2026", so (T209, `document-extract-v3`)
                 every suggestion of it carries that month as `document`
    two_chunks   two pages that make two chunks, a fact on each; it states no date, so
                 its suggestions keep the day read

Each is read by the real job (`extract_source`: chunks, the prompt, the adapter over a
replay transport, `verify`, `suggest`) on a throwaway database as the job role. So each
request (the system block and the pages as the chunker cuts them) must be byte for byte
what the recording saw, and what the model said must still pass code's checks.

IF A CHECK FAILS AFTER THE CALLS, THE CASSETTE STAYS (`RecordTransport` writes it after
every answer): fix the check, empty `PENDING_RECORDING`, and the replay runs the checks
from the file with no key and no network.

REPLAY runs in `make integration` and fails on a request nobody recorded. UNTIL THE
RECORDING EXISTS it skips by name (`PENDING_RECORDING`); a cassette that exists while it
is marked pending FAILS, and one that is absent without the mark FAILS.
`test_the_harness_records_and_replays_the_same_requests` shows the harness works with
hand-built answers (no key).

RECORDING: `make record-documents` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this test
named). One attempt: it refuses when a cassette exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku; it never retries. It reads the key
the way the adapter does (the root `.env`); nothing here prints it.
"""

import json
import os
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.jobs.port import JobStatus
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from pydantic import SecretStr

from tests.integration.test_extraction import (
    PAGE_1,
    PAGE_2,
    PAGE_3,
    Salon,
    built,
    job_settings,
    salon,
    throwaway,
)

__all__ = ["built", "job_settings", "salon", "throwaway"]

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "documents"
RECORD_TEST = "test_record_document_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
MAX_RECORDED_CALLS = 5  # three expected
PRICE_LIST = "price_list"
TWO_CHUNKS = "two_chunks"
CASSETTE_NAMES = (PRICE_LIST, TWO_CHUNKS)
# The cassettes that are not recorded yet. Whoever records them empties it in the same
# change.
# T209 step 3: `document-extract-v3` changed the system block, so both are to be
# recorded again (`make record-documents` refuses over an existing cassette, so they
# were deleted).
PENDING_RECORDING: frozenset[str] = frozenset({PRICE_LIST, TWO_CHUNKS})
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
TEST_BASE_URL = "https://configured.example"
STORY = (
    "אנחנו מאמינים שכל אחד ואחת ראויים להרגיש טוב עם עצמם.\n"
    "האווירה אצלנו רגועה, עם מוזיקה נעימה וריח של קפה טוב.\n"
)
DATE_LINE = "מעודכן לנובמבר 2026"
DOCUMENTS: dict[str, list[str]] = {
    PRICE_LIST: [PAGE_1 + "\n" + DATE_LINE, PAGE_2, PAGE_3],
    TWO_CHUNKS: [
        PAGE_1 + "\n" + STORY * 30,
        STORY * 30 + PAGE_2,
    ],
}


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


def replay_port(transport: httpx2.AsyncBaseTransport) -> SinkBinder:
    return build_claude_port(
        LLMSettings(anthropic_api_key=TEST_KEY),
        base_url=TEST_BASE_URL,
        transport=transport,
        max_retries=0,
    )


async def play(salon: Salon, name: str, port: SinkBinder) -> uuid.UUID:
    source = salon.add_source(DOCUMENTS[name])
    job = await salon.arun(source, port)
    assert job.status is JobStatus.SUCCEEDED, job.last_error
    return source


# --- what the conversation must show (replayed and just recorded) -------------------


def check_price_list(salon: Salon, source: uuid.UUID) -> None:
    """What the model said about the three pages passed code's checks and waits as
    suggestions with the file, the page and the words; nothing else changed."""
    status = salon.source(source).split("|")
    assert status[0] == "done" and status[1] == ""
    suggested = int(status[2])
    assert suggested >= 6, salon.source(source)
    rows = salon.rows(
        "select kind || '|' || source_place || '|' || quote from public.proposals "
        "where business_id = :b order by created_at, id"
    )
    # the recording session reads both documents in one salon: the second may add more
    assert len(rows) >= suggested
    kinds = {row.split("|")[0] for row in rows}
    assert {"service", "hours"} <= kinds, kinds
    places: dict[str, set[str]] = {row.split("|")[0]: set() for row in rows}
    for row in rows:
        places[row.split("|")[0]].add(row.split("|")[1])
    assert places["service"] == {"1"} and places["hours"] == {"2"}
    saturday = salon.rows(
        "select source_place from public.proposals where business_id = :b "
        "and kind = 'hours' and suggested ->> 'weekday' = '6'"
    )
    assert saturday == ["2"]
    assert (
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and (kind = 'preferences' or status <> 'proposed' or source <> 'file')"
        )
        == "0"
    )
    # The page says its own date: every suggestion of this file has it, as the month
    # (the first day) and as `document`, never the day it was read. In the recording
    # session the second document is read in the same salon and may add its own rows,
    # which keep the day read, so only the price list's rows are counted.
    dated = int(
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and source_date_kind = 'document' and source_date = '2026-11-01'"
        )
    )
    assert dated >= suggested, (dated, suggested)
    assert (
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and source_date_kind = 'document' and source_date <> '2026-11-01'"
        )
        == "0"
    )
    # The cost of the call is kept, in the job's own side transaction.
    assert (
        int(
            salon.one(
                "select count(*) from public.llm_calls where business_id = :b "
                "and outcome = 'ok' and purpose = 'document_extract'"
            )
        )
        >= 1  # the recording session reads both documents in one salon
    )


def check_two_chunks(salon: Salon, source: uuid.UUID) -> None:
    status = salon.source(source).split("|")
    # Read in the salon that already holds the price list's facts, so the same facts
    # may be "already known" rather than new: what counts is that they were found.
    assert status[0] == "done" and int(status[2]) + int(status[3]) >= 2, salon.source(
        source
    )
    assert (
        int(
            salon.one(
                "select count(*) from public.llm_calls where business_id = :b "
                "and outcome = 'ok'"
            )
        )
        >= 2
    )
    pages = set(
        salon.rows("select source_place from public.proposals where business_id = :b")
    )
    assert {"1", "2"} <= pages, pages


CHECKS = {PRICE_LIST: check_price_list, TWO_CHUNKS: check_two_chunks}


# --- the pending marker ---------------------------------------------------------------


def test_the_pending_marker_matches_the_files() -> None:
    for name in CASSETTE_NAMES:
        assert cassette(name).exists() != (name in PENDING_RECORDING), (
            f"{name}: pending={name in PENDING_RECORDING}, "
            f"file exists={cassette(name).exists()}; whoever records the cassettes "
            "empties PENDING_RECORDING in the same change"
        )


# --- replay ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_replay_the_recorded_documents_through_the_real_adapter(
    name: str, salon: Salon
) -> None:
    if name in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {name}.json is not recorded yet (T206 step 3: "
            "`make record-documents`); marked in PENDING_RECORDING"
        )
    transport = ReplayTransport(cassette(name))
    source = await play(salon, name, replay_port(transport))
    CHECKS[name](salon, source)
    if name == TWO_CHUNKS:
        # It states no date: read alone, none of its suggestions has one (T209).
        assert (
            salon.one(
                "select count(*) from public.proposals where business_id = :b "
                "and source_date_kind = 'document'"
            )
            == "0"
        )
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness, with hand-built answers (no key, no recording) ----------------------


def whole(data: dict[str, Any]) -> httpx2.Response:
    """A non-streamed Messages response whose text is `data` as JSON."""
    body = {
        "id": "msg_01HandBuilt",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 3000,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 200,
        },
    }
    return httpx2.Response(
        200,
        content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"content-type": "application/json", "request-id": "req_01Hand"},
    )


def fact(
    kind: str, quote: str, page: int, *, rule: bool = False, **fields: str
) -> dict[str, Any]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "page": page,
        "quote": quote,
        "confidence": "high",
        "reads_like_a_rule": rule,
    }


def hand_built() -> list[httpx2.Response]:
    days = [
        fact(
            "hours",
            "א׳–ה׳ 9:00–19:00",
            2,
            weekday=d,
            is_closed="false",
            opens_at="09:00",
            closes_at="19:00",
        )
        for d in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    ]
    return [
        whole(
            {
                "document_date": {"quote": DATE_LINE, "year": 2026, "month": 11},
                "facts": [
                    fact(
                        "service",
                        "תספורת נשים 120 ש״ח",
                        1,
                        name="תספורת נשים",
                        price_kind="fixed",
                        price_amount="120",
                    ),
                    fact(
                        "service",
                        "פן החל מ-90 ש״ח",
                        1,
                        name="פן",
                        price_kind="from",
                        price_amount="90",
                    ),
                    *days,
                    fact(
                        "hours",
                        "שבת: סגור",
                        2,
                        weekday="saturday",
                        is_closed="true",
                    ),
                ],
            }
        ),
        whole(
            {
                "facts": [
                    fact(
                        "service",
                        "תספורת נשים 120 ש״ח",
                        1,
                        name="תספורת נשים",
                        price_kind="fixed",
                        price_amount="120",
                    )
                ]
            }
        ),
        whole(
            {
                "facts": [
                    fact(
                        "hours",
                        "שבת: סגור",
                        2,
                        weekday="saturday",
                        is_closed="true",
                    )
                ]
            }
        ),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    salon: Salon, tmp_path: Path
) -> None:
    served = iter(hand_built())
    recorded = {n: tmp_path / f"{n}.json" for n in CASSETTE_NAMES}
    sources = {}
    for name in CASSETTE_NAMES:
        transport = RecordTransport(
            recorded[name], httpx2.MockTransport(lambda request: next(served))
        )
        sources[name] = await play(salon, name, replay_port(transport))
    assert next(served, None) is None  # three calls, no more and no fewer
    assert '"json_schema"' in recorded[PRICE_LIST].read_text(encoding="utf-8")
    first = salon.rows(
        "select suggested::text from public.proposals where business_id = :b"
    )
    assert len(first) >= 7
    # The date the first answer gave is in the price list's rows (and the rows of the
    # second document, which only repeat what is known, add none).
    assert salon.one(
        "select count(*) from public.proposals where business_id = :b "
        "and source_date_kind = 'document' and source_date = '2026-11-01'"
    ) == str(len(first))
    # Again, from the files alone: the same requests, the same rows.
    salon.target.sql(
        f"delete from public.proposals where business_id = '{salon.business}'"
    )
    for name in CASSETTE_NAMES:
        replaying = ReplayTransport(recorded[name])
        await play(salon, name, replay_port(replaying))
        assert len(replaying._used) == len(replaying._entries)
    assert sorted(
        salon.rows(
            "select suggested::text from public.proposals where business_id = :b"
        )
    ) == sorted(first)


# --- recording (opt-in: `make record-documents`) --------------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


async def test_record_document_cassettes(
    request: pytest.FixtureRequest, salon: Salon
) -> None:
    """Records the two documents, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-documents` makes the real calls")
    settings = load_llm_settings()
    assert settings.anthropic_api_key is not None, "no key: nothing was recorded"
    if settings.llm_run_budget_usd > RECORD_BUDGET_USD:
        pytest.fail(
            f"refusing to record: LLM_RUN_BUDGET_USD is above {RECORD_BUDGET_USD}; "
            "no call was made"
        )
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    existing = [name for name in CASSETTE_NAMES if cassette(name).exists()]
    if existing:
        pytest.fail(
            f"refusing to record: {existing} exist; delete them on purpose to "
            "re-record (one attempt, no retry loop); no call was made"
        )
    budget = Budget(settings.llm_run_budget_usd)
    played: dict[str, uuid.UUID] = {}
    calls = 0
    for name in CASSETTE_NAMES:
        transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
        port = build_claude_port(
            settings, transport=transport, budget=budget, max_retries=0
        )
        played[name] = await play(salon, name, port)
        calls += transport.requests_seen
        assert calls <= MAX_RECORDED_CALLS
    print(f"DOCUMENTS RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    for name in CASSETTE_NAMES:
        CHECKS[name](salon, played[name])


class _NoCall(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("a refused recording made a call")


async def test_the_recording_refuses_a_high_budget_and_an_existing_cassette(
    request: pytest.FixtureRequest,
    salon: Salon,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import sys

    module = sys.modules[__name__]
    monkeypatch.setattr(module, "recording_requested", lambda config: True)
    monkeypatch.setattr(module.httpx2, "AsyncHTTPTransport", _NoCall)
    monkeypatch.setattr(module, "CASSETTES", tmp_path)

    def settings(budget: str) -> LLMSettings:
        return LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal(budget)
        )

    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("1.00"))
    with pytest.raises(pytest.fail.Exception, match="above 0.25"):
        await test_record_document_cassettes(request, salon)
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    (tmp_path / f"{PRICE_LIST}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_document_cassettes(request, salon)
    assert (
        salon.one(
            "select count(*) from public.knowledge_sources where business_id = :b"
        )
        == "0"
    )
