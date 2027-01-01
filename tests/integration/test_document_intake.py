"""T378 step 4: the worker takes in a file that went straight to file storage (criteria
3, 6, 7 and 9), on a throwaway database as the job role, with the fake storage, the real
reading process and the scripted model. One test uses the real adapter against a real S3
server.

A worker "killed" here is an exception nothing catches: the attempt's transaction is
rolled back and what the side transactions committed stays, which is what a killed
process leaves. The job then runs again, as the queue's sweep has it."""

import asyncio
import fcntl
import hashlib
import importlib.util
import json
import logging
import os
import sys
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.core.jobs.port import JobStatus
from aibos_api.core.logs import configure_logging
from aibos_api.core.storage import (
    PIECE_BYTES,
    FakeStorage,
    StorageMissing,
    StoragePort,
    StorageUnavailable,
)
from aibos_api.core.storage_s3 import s3_storage
from aibos_api.core.storage_settings import (
    ReadStorageSettings,
    StorageNotConfigured,
    UploadStorageSettings,
)
from aibos_api.modules.llm import (
    CallSink,
    LLMRequest,
    LLMResponse,
    ProviderUnavailable,
)
from aibos_api.modules.sources import intake
from aibos_api.modules.sources.limits import (
    MAX_BYTES,
    MAX_CHARACTERS,
    DocumentRefused,
    Refusal,
)
from aibos_api.modules.sources.parse_process import ReadingProcess
from aibos_api.modules.sources.parsing import ParsedDocument
from pydantic import SecretStr

from tests.integration.test_extraction import (
    PAGE_1,
    PRICE_LIST,
    Salon,
    built,
    job_settings,
    reply,
    salon,
    scripted,
    throwaway,
)
from tests.support.s3_servers import S3Server, S3ServerUnavailable, versity

__all__ = ["built", "job_settings", "salon", "throwaway"]

pytestmark = pytest.mark.anyio


def _builders() -> Any:
    """The builders of small documents, loaded by path: the module sits in another test
    directory."""
    path = Path(__file__).resolve().parents[2] / "apps/api/tests/documents/support.py"
    spec = importlib.util.spec_from_file_location("t378_document_builders", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


files = _builders()
TEXT = PAGE_1.encode()
PICTURE = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64
_NEVER_ENDS_SCRIPT = (
    "import sys, time\n"
    "from aibos_api.modules.sources.parse_process import confine\n"
    "confine(int(sys.argv[1]))\n"
    "time.sleep(600)\n"
)
NEVER_ENDS = (sys.executable, "-I", "-c", _NEVER_ENDS_SCRIPT)


class Killed(BaseException):
    """The worker process ends here: nothing of the application may catch it."""


@dataclass
class Storage(FakeStorage):
    """The fake, with faults to plant: `faults[operation]` are raised, one per call."""

    faults: dict[str, list[BaseException]] = field(default_factory=dict)
    pulled: int = 0

    def _fault(self, operation: str) -> None:
        if self.faults.get(operation):
            self.operations.append((operation, "fault"))
            raise self.faults[operation].pop(0)

    async def size(self, path: str) -> int:
        self._fault("size")
        return await super().size(path)

    def read(self, path: str) -> Any:
        self._fault("read")
        return super().read(path)

    async def delete(self, path: str) -> None:
        self._fault("delete")
        await super().delete(path)

    async def _pieces(self, content: bytes) -> AsyncIterator[bytes]:
        async for piece in super()._pieces(content):
            self.pulled += len(piece)
            yield piece

    def did(self) -> list[str]:
        return [operation for operation, _ in self.operations]


class NoReading(ReadingProcess):
    async def read(self, file: Any) -> ParsedDocument:
        raise AssertionError("the file was parsed")


class Upload:
    def __init__(
        self, salon: Salon, storage: FakeStorage, source: uuid.UUID, path: str
    ) -> None:
        self.salon, self.storage, self.source, self.path = salon, storage, source, path

    @property
    def kept(self) -> bool:
        return ("documents", self.path) in self.storage.objects

    def row(self, columns: str) -> str:
        return self.salon.one(
            f"select {columns} from public.knowledge_sources "
            f"where business_id = :b and id = '{self.source}'"
        )

    def status(self) -> str:
        return self.row("status || '|' || coalesce(failure_code, '')")

    def pages(self) -> list[tuple[int, int, str]]:
        return [
            tuple(json.loads(row))
            for row in self.salon.rows(
                "select json_build_array(position, page_number, text)::text from "
                "public.documents where business_id = :b "
                f"and source_id = '{self.source}' order by position"
            )
        ]

    def failures(self) -> list[dict[str, Any]]:
        return [
            json.loads(payload)
            for payload in self.salon.rows(
                "select payload::text from public.audit_events where business_id = :b "
                f"and target_id = '{self.source}' "
                "and action = 'knowledge_source.failed'"
            )
        ]

    async def arun(
        self,
        llm: Any = None,
        *,
        storage: Callable[[], StoragePort] | None = None,
        parser: ReadingProcess | None = None,
    ) -> Any:
        return await self.salon.arun(
            self.source,
            llm if llm is not None else scripted(reply(*PRICE_LIST)),
            storage=storage or (lambda: self.storage),
            parser=parser,
        )


def add_upload(
    salon: Salon,
    storage: FakeStorage,
    content: bytes | None = TEXT,
    *,
    name: str = "מחירון.txt",
    file_type: str = "txt",
) -> Upload:
    """A source as the two upload routes leave it (`queued`, the type from the name,
    the size as declared, no hash and no page), and its file in storage."""
    source = uuid.uuid4()
    salon.target.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, "
        f"file_type, size_bytes) values ('{salon.business}', '{source}', 'file', "
        f"'{name}', '{file_type}', {min(len(content or b'') or 1, MAX_BYTES)})"
    )
    path = f"{salon.business}/{source}"
    if content is not None:
        storage.objects[("documents", path)] = content
    return Upload(salon, storage, source, path)


@pytest.fixture
def storage() -> Storage:
    return Storage()


def proposals(salon: Salon) -> int:
    return int(
        salon.one("select count(*) from public.proposals where business_id = :b")
    )


def silent() -> Any:
    """A model that may not be asked."""
    return scripted()


# --- a file is measured, read and stored ----------------------------------------------


async def test_an_upload_is_measured_read_stored_and_becomes_suggestions(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage)
    llm = scripted(reply(*PRICE_LIST))
    job = await upload.arun(llm)
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 1)
    assert upload.status() == "done|"
    assert upload.row(
        "file_type || '|' || size_bytes || '|' || sha256 || '|' || pages || '|' || "
        "characters || '|' || pages_without_text || '|' || suggested_count"
    ) == (f"txt|{len(TEXT)}|{hashlib.sha256(TEXT).hexdigest()}|1|{len(PAGE_1)}|0|4")
    assert upload.pages() == [(1, 1, PAGE_1)]
    assert proposals(salon) == 4
    assert storage.did() == ["size", "read"]
    assert upload.kept  # a file that was read stays


async def test_the_bytes_decide_the_type_not_the_name(
    salon: Salon, storage: Storage
) -> None:
    table = "שירות,מחיר\nתספורת,120\nפן,90\n".encode()
    upload = add_upload(salon, storage, table)
    await upload.arun(scripted(reply()))
    assert upload.row("file_type || '|' || size_bytes") == f"csv|{len(table)}"


async def test_an_empty_page_of_a_pdf_is_counted_and_keeps_the_numbers(
    salon: Salon, storage: Storage
) -> None:
    """T206 review Q2: a page with no text is counted, not stored, so a page's number is
    not its position: "עמ׳ N" rests on this."""
    pdf = files.pdf_with_text(
        [
            "First page with enough letters to be read",
            "",
            "Third page with enough letters to be read",
        ]
    )
    upload = add_upload(salon, storage, pdf, name="three.pdf", file_type="pdf")
    await upload.arun(scripted(reply()))
    assert upload.row("pages || '|' || pages_without_text") == "3|1"
    assert [(position, number) for position, number, _ in upload.pages()] == [
        (1, 1),
        (2, 3),
    ]


async def test_the_reading_process_gets_the_file_to_read_only(
    salon: Salon, storage: Storage
) -> None:
    """Review S9."""
    got: list[tuple[int, int]] = []

    class Looks(ReadingProcess):
        async def read(self, file: Any) -> ParsedDocument:
            flags = fcntl.fcntl(file.fileno(), fcntl.F_GETFL)
            got.append((flags & os.O_ACCMODE, os.fstat(file.fileno()).st_nlink))
            return await super().read(file)

    upload = add_upload(salon, storage)
    await upload.arun(parser=Looks())
    assert upload.status() == "done|" and upload.pages() == [(1, 1, PAGE_1)]
    assert got == [(os.O_RDONLY, 0)]  # and it has no name


# --- criterion 3: refused by the worker, whatever got past the screen and the API -----


@pytest.mark.parametrize(
    ("content", "code", "did"),
    [
        pytest.param(
            b"a" * (MAX_BYTES + 1),
            "file_too_large",
            ["size", "delete"],  # never read
            id="over 10 MB",
        ),
        pytest.param(b"", "file_empty", ["size", "delete"], id="empty"),
        pytest.param(
            PICTURE, "file_is_image", ["size", "read", "delete"], id="a picture"
        ),
        pytest.param(
            b"MZ\x90\x00\x03\x00\x00\x00",
            "file_type_unsupported",
            ["size", "read", "delete"],
            id="a program",
        ),
        pytest.param(
            b"a" * (MAX_CHARACTERS + 1),
            "file_too_long",
            ["size", "read", "delete"],
            id="too much text",
        ),
    ],
)
async def test_a_refused_file_ends_with_its_code_and_is_deleted(
    salon: Salon, storage: Storage, content: bytes, code: str, did: list[str]
) -> None:
    upload = add_upload(salon, storage, content)
    job = await upload.arun(silent())
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert upload.status() == f"failed|{code}"
    assert upload.failures() == [{"code": code, "attempt": 1}]
    assert storage.did() == did
    assert not upload.kept
    assert upload.pages() == [] and proposals(salon) == 0


async def test_a_file_longer_than_storage_said_is_read_no_further_than_the_limit(
    salon: Salon, storage: Storage
) -> None:
    class Grown(Storage):
        async def size(self, path: str) -> int:
            await super().size(path)
            return 10

    grown = Grown()
    upload = add_upload(salon, grown, b"a" * (MAX_BYTES + 5 * PIECE_BYTES))
    await upload.arun(silent())
    assert upload.status() == "failed|file_too_large"
    assert MAX_BYTES < grown.pulled <= MAX_BYTES + PIECE_BYTES
    assert not upload.kept


async def test_finished_with_no_file_is_upload_missing(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage, None)
    job = await upload.arun(silent())
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert upload.status() == "failed|upload_missing"
    # `size` cannot tell a missing file from a missing bucket, so `read` is asked.
    assert storage.did() == ["size", "read", "delete"]


# --- storage that does not answer: a second attempt, and the file is kept ------------


async def test_a_missing_bucket_is_not_taken_for_a_missing_file(
    salon: Salon, storage: Storage
) -> None:
    """A HEAD answer has no body, so a worker pointed at a bucket that is not there
    hears "missing" from `size`. `upload_missing` is final; this must not be."""
    upload = add_upload(salon, storage)
    storage.faults = {
        "size": [StorageMissing("no body"), StorageMissing("no body")],
        "read": [StorageUnavailable("no such bucket")] * 2,
    }
    job = await upload.arun(silent())
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)
    assert upload.status() == "failed|storage_unavailable"
    assert "delete" not in storage.did() and upload.kept


async def test_storage_that_fails_once_is_read_on_the_second_attempt(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage)
    storage.faults = {"read": [StorageUnavailable("down")]}
    job = await upload.arun()
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 2)
    assert upload.status() == "done|" and proposals(salon) == 4


async def test_a_worker_with_no_storage_settings_ends_storage_unavailable(
    salon: Salon, storage: Storage
) -> None:
    def unset() -> StoragePort:
        raise StorageNotConfigured("STORAGE_ENDPOINT_URL is not set. Run make up.")

    upload = add_upload(salon, storage)
    job = await upload.arun(silent(), storage=unset)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)
    assert upload.status() == "failed|storage_unavailable" and upload.kept


async def test_storage_that_takes_too_long_is_given_up_on(
    salon: Salon, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Slow(Storage):
        async def size(self, path: str) -> int:
            await asyncio.sleep(600)
            raise AssertionError("not reached")

    monkeypatch.setattr(intake, "STORAGE_SECONDS", 0.2)
    slow = Slow()
    upload = add_upload(salon, slow)
    await upload.arun(silent())
    assert upload.status() == "failed|storage_unavailable"


# --- criterion 6: a reading that does not end -----------------------------------------


async def test_a_reading_that_never_ends_fails_its_file_and_the_next_is_read(
    salon: Salon, storage: Storage
) -> None:
    stuck = add_upload(salon, storage, b"one\n")
    following = add_upload(salon, storage)
    # Long enough for the stand-in to start on a slow machine.
    parser = ReadingProcess(NEVER_ENDS, timeout_seconds=10)
    job = await stuck.arun(silent(), parser=parser)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert stuck.status() == "failed|file_unreadable" and not stuck.kept
    await following.arun()
    assert following.status() == "done|"


async def test_a_reading_process_that_does_not_start_is_not_the_files_fault(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage)
    parser = ReadingProcess(("/nonexistent/python",))
    job = await upload.arun(silent(), parser=parser)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)
    assert upload.status() == "failed|internal_error" and upload.kept


# --- the same bytes are one live source -----------------------------------------------


def add_holder(
    salon: Salon, status: str, minutes: int, content: bytes = TEXT
) -> uuid.UUID:
    """A source that already holds the hash of `content`, last moved `minutes` ago."""
    source = uuid.uuid4()
    failure = "'model_failed'" if status == "failed" else "null"
    salon.target.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, "
        "file_type, size_bytes, sha256, pages, characters, status, failure_code, "
        f"updated_at) values ('{salon.business}', '{source}', 'file', 'first.txt', "
        f"'txt', {len(content)}, '{hashlib.sha256(content).hexdigest()}', 1, 1, "
        f"'{status}', {failure}, now() - interval '{minutes} minutes')"
    )
    return source


def status_of(salon: Salon, source: uuid.UUID) -> str:
    return salon.source(source).split("|")[0] + "|" + salon.source(source).split("|")[1]


@pytest.mark.parametrize(
    ("status", "minutes", "holder_after", "new_one"),
    [
        pytest.param("done", 60, "done|", "failed|duplicate", id="read before"),
        pytest.param("queued", 1, "queued|", "failed|duplicate", id="queued"),
        pytest.param("reading", 14, "reading|", "failed|duplicate", id="being read"),
        pytest.param(
            "reading", 16, "failed|timed_out", "done|", id="stuck while reading"
        ),
        pytest.param("queued", 16, "failed|timed_out", "done|", id="stuck queued"),
        pytest.param("failed", 1, "failed|model_failed", "done|", id="failed"),
    ],
)
async def test_the_same_bytes_again(
    salon: Salon,
    storage: Storage,
    status: str,
    minutes: int,
    holder_after: str,
    new_one: str,
) -> None:
    holder = add_holder(salon, status, minutes)
    upload = add_upload(salon, storage)
    duplicate = new_one == "failed|duplicate"
    llm = silent() if duplicate else scripted(reply(*PRICE_LIST))
    job = await upload.arun(llm, parser=NoReading() if duplicate else None)
    assert job.attempts == 1
    assert upload.status() == new_one
    assert status_of(salon, holder) == holder_after
    assert upload.kept is not duplicate


async def test_the_same_bytes_at_the_same_moment_give_one_reading(
    salon: Salon,
) -> None:
    together = asyncio.Barrier(2)

    class Together(Storage):
        async def size(self, path: str) -> int:
            await together.wait()
            return await super().size(path)

    storage = Together()
    first, second = add_upload(salon, storage), add_upload(salon, storage)
    models = [scripted(reply(*PRICE_LIST)), scripted(reply(*PRICE_LIST))]
    await asyncio.gather(first.arun(models[0]), second.arun(models[1]))
    assert sorted([first.status(), second.status()]) == ["done|", "failed|duplicate"]
    assert sorted(len(m.requests) for m in models) == [0, 1]
    assert proposals(salon) == 4


async def test_two_runs_of_one_source_at_once_store_it_once(salon: Salon) -> None:
    together = asyncio.Barrier(2)

    class Together(Storage):
        async def size(self, path: str) -> int:
            await together.wait()
            return await super().size(path)

    upload = add_upload(salon, Together())
    jobs = await asyncio.gather(upload.arun(), upload.arun())
    assert [job.status for job in jobs] == [JobStatus.SUCCEEDED] * 2
    assert upload.status() == "done|"
    assert len(upload.pages()) == 1 and proposals(salon) == 4


# --- review C4: two runs of one source, and one of them is refused late ---------------


class Held:
    """A place where a run waits until the test lets it go."""

    def __init__(self) -> None:
        self.reached, self.go = asyncio.Event(), asyncio.Event()

    async def wait(self) -> None:
        self.reached.set()
        await self.go.wait()


class RefusesLate(ReadingProcess):
    """A reading that ends in a refusal only after the other run has stored pages, as a
    time limit on a loaded machine can."""

    def __init__(self, held: Held) -> None:
        super().__init__()
        self.held = held

    async def read(self, file: Any) -> ParsedDocument:
        await self.held.wait()
        raise DocumentRefused(Refusal.FILE_UNREADABLE)


class HeldModel:
    """A model whose answer waits."""

    capabilities = scripted().capabilities

    def __init__(self, llm: Any, held: Held) -> None:
        self.llm, self.held = llm, held

    def with_sinks(self, sinks: Sequence[CallSink]) -> "HeldModel":
        return HeldModel(self.llm.with_sinks(sinks), self.held)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        await self.held.wait()
        answer: LLMResponse = await self.llm.complete(request)
        return answer

    async def stream(self, request: LLMRequest, on_text: Any) -> LLMResponse:
        raise NotImplementedError


@pytest.mark.parametrize("late", ["a refusal", "no file"])
async def test_a_late_refusal_of_one_run_leaves_what_another_run_stored(
    salon: Salon, storage: Storage, late: str
) -> None:
    upload = add_upload(salon, storage)
    first, model = Held(), Held()

    class Gone(Storage):
        async def size(self, path: str) -> int:
            await first.wait()
            raise StorageMissing("there is no such file")

        def read(self, path: str) -> Any:
            raise StorageMissing("there is no such file")

    slow = (
        upload.arun(silent(), parser=RefusesLate(first))
        if late == "a refusal"
        else upload.arun(silent(), storage=Gone)
    )
    refused_late = asyncio.ensure_future(slow)
    await first.reached.wait()
    reading = asyncio.ensure_future(
        upload.arun(HeldModel(scripted(reply(*PRICE_LIST)), model))
    )
    await model.reached.wait()
    first.go.set()
    await refused_late
    # The source is the other run's: still being read, and its file kept.
    assert upload.status() == "reading|"
    assert upload.kept and "delete" not in storage.did()
    assert upload.failures() == []
    model.go.set()
    await reading
    assert upload.status() == "done|" and proposals(salon) == 4


async def test_the_refused_file_of_a_source_someone_else_ended_is_still_deleted(
    salon: Salon, storage: Storage
) -> None:
    """Another upload of the same bytes times this one out, and then its reading
    refuses the file: nothing is marked, and no run is left to delete it."""

    class EndedThenRefused(ReadingProcess):
        async def read(self, file: Any) -> ParsedDocument:
            salon.target.sql(
                "update public.knowledge_sources set status = 'failed', "
                f"failure_code = 'timed_out' where id = '{upload.source}'"
            )
            raise DocumentRefused(Refusal.FILE_UNREADABLE)

    upload = add_upload(salon, storage)
    job = await upload.arun(silent(), parser=EndedThenRefused())
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert upload.status() == "failed|timed_out"
    assert not upload.kept and storage.did()[-1] == "delete"
    assert upload.pages() == [] and upload.failures() == []


# --- review Q5: the source changes while its first run works -------------------------


@pytest.mark.parametrize("when", ["while it is fetched", "while it is read"])
async def test_a_source_that_is_no_longer_in_flight_gets_no_page(
    salon: Salon, storage: Storage, when: str
) -> None:
    """Another upload of the same bytes times a stuck source out, for one."""

    def leaves() -> None:
        salon.target.sql(
            "update public.knowledge_sources set status = 'failed', "
            f"failure_code = 'timed_out' where id = '{upload.source}'"
        )

    class Leaves(Storage):
        async def size(self, path: str) -> int:
            leaves()
            return await super().size(path)

    class Reads(ReadingProcess):
        async def read(self, file: Any) -> ParsedDocument:
            document = await super().read(file)
            leaves()
            return document

    fetched = when == "while it is fetched"
    held = Leaves() if fetched else storage
    upload = add_upload(salon, held)
    job = await upload.arun(silent(), parser=NoReading() if fetched else Reads())
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 1)
    assert upload.status() == "failed|timed_out"
    assert upload.pages() == [] and proposals(salon) == 0
    assert upload.kept and upload.failures() == []


async def test_a_run_that_ends_its_reading_second_stores_no_second_copy(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage)
    reading, model = Held(), Held()

    class Waits(ReadingProcess):
        async def read(self, file: Any) -> ParsedDocument:
            await reading.wait()
            return await super().read(file)

    slow = asyncio.ensure_future(upload.arun(parser=Waits()))
    await reading.reached.wait()
    first = asyncio.ensure_future(
        upload.arun(HeldModel(scripted(reply(*PRICE_LIST)), model))
    )
    await model.reached.wait()
    assert upload.pages() == [(1, 1, PAGE_1)]
    reading.go.set()
    second = await slow
    model.go.set()
    await first
    assert (second.status, second.attempts) == (JobStatus.SUCCEEDED, 1)
    assert upload.status() == "done|"
    assert upload.pages() == [(1, 1, PAGE_1)] and proposals(salon) == 4


# --- criterion 7: a worker killed in each phase ---------------------------------------


class KilledModel:
    capabilities = scripted().capabilities

    def with_sinks(self, sinks: Sequence[CallSink]) -> "KilledModel":
        return self

    async def complete(self, request: LLMRequest) -> LLMResponse:
        raise Killed

    async def stream(self, request: LLMRequest, on_text: Any) -> LLMResponse:
        raise NotImplementedError


class KilledParser(ReadingProcess):
    async def read(self, file: Any) -> ParsedDocument:
        raise Killed


@pytest.mark.parametrize("phase", ["while fetching", "while reading"])
async def test_a_worker_killed_before_the_pages_are_stored_reads_the_file_again(
    salon: Salon, storage: Storage, phase: str
) -> None:
    upload = add_upload(salon, storage)
    parser = None
    if phase == "while fetching":
        storage.faults = {"read": [Killed()]}
    else:
        parser = KilledParser()
    with pytest.raises(Killed):
        await upload.arun(silent(), parser=parser)
    assert upload.status() == "reading|" and upload.pages() == []
    await upload.arun()
    assert upload.status() == "done|"
    assert len(upload.pages()) == 1 and proposals(salon) == 4


async def test_a_worker_killed_while_the_model_works_fetches_and_parses_nothing_again(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage)
    with pytest.raises(Killed):
        await upload.arun(KilledModel())
    assert upload.status() == "reading|"
    stored = upload.pages()
    assert stored == [(1, 1, PAGE_1)]
    # A second write to the same path (some servers allow it) is read by nobody.
    storage.objects[("documents", upload.path)] = b"something else"
    storage.operations.clear()
    await upload.arun(parser=NoReading())
    assert upload.status() == "done|"
    assert storage.operations == []
    assert upload.pages() == stored and proposals(salon) == 4


async def test_a_worker_killed_after_the_refusal_deletes_the_file_on_the_next_run(
    salon: Salon, storage: Storage
) -> None:
    upload = add_upload(salon, storage, PICTURE)
    storage.faults = {"delete": [Killed()]}
    with pytest.raises(Killed):
        await upload.arun(silent())
    assert upload.status() == "failed|file_is_image" and upload.kept
    storage.operations.clear()
    job = await upload.arun(silent(), parser=NoReading())
    assert job.status is JobStatus.SUCCEEDED
    assert storage.did() == ["delete"] and not upload.kept
    assert len(upload.failures()) == 1


@pytest.mark.parametrize("failures", [1, 2], ids=["once", "every time"])
async def test_a_delete_that_fails_is_tried_again_by_the_second_attempt(
    salon: Salon, storage: Storage, failures: int
) -> None:
    upload = add_upload(salon, storage, PICTURE)
    storage.faults = {"delete": [StorageUnavailable("down")] * failures}
    job = await upload.arun(silent())
    assert job.attempts == 2
    assert upload.status() == "failed|file_is_image"
    assert upload.failures() == [{"code": "file_is_image", "attempt": 1}]
    assert upload.kept is (failures == 2)


async def test_a_model_failure_keeps_the_file(salon: Salon, storage: Storage) -> None:
    upload = add_upload(salon, storage)
    await upload.arun(scripted(ProviderUnavailable("x"), ProviderUnavailable("x")))
    assert upload.status() == "failed|model_failed" and upload.kept
    await upload.arun(silent(), parser=NoReading())  # a delivery after the end
    assert upload.kept and "delete" not in storage.did()


# --- the real adapter, a real server, and the logs at DEBUG ---------------------------


@pytest.fixture(scope="module")
def server() -> Iterator[S3Server]:
    try:
        with versity() as running:
            yield running
    except S3ServerUnavailable as error:
        pytest.fail(str(error), pytrace=False)


@pytest.fixture
def debug_logging() -> Iterator[None]:
    """The process's own logging at DEBUG, and everything put back afterwards."""
    names = ("", "botocore", "urllib3", "httpx", "httpcore")
    saved = [
        (
            logging.getLogger(n),
            logging.getLogger(n).level,
            logging.getLogger(n).handlers[:],
        )
        for n in names
    ]
    configure_logging("DEBUG")
    yield
    for logger, level, handlers in saved:
        logger.setLevel(level)
        logger.handlers[:] = handlers


async def test_the_worker_against_a_real_server_says_nothing_of_the_file_or_a_key(
    salon: Salon,
    server: S3Server,
    debug_logging: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    common: dict[str, Any] = {
        "storage_endpoint_url": server.endpoint_url,
        "storage_region": server.region,
        "storage_bucket": server.bucket,
    }
    read_settings = ReadStorageSettings(
        **common,
        storage_read_key_id=SecretStr(server.read_key_id),
        storage_read_key_secret=SecretStr(server.read_key_secret),
    )
    worker = s3_storage(read_settings)
    elsewhere = s3_storage(read_settings.model_copy(update={"storage_bucket": "none"}))
    api = s3_storage(
        UploadStorageSettings(
            **common,
            storage_upload_key_id=SecretStr(server.upload_key_id),
            storage_upload_key_secret=SecretStr(server.upload_key_secret),
        )
    )

    async def browser(path: str, content: bytes) -> None:
        signed = await api.sign_upload(
            path=path, content_type="text/plain", size=len(content)
        )
        async with httpx.AsyncClient(trust_env=False) as client:
            answer = await client.put(
                signed.url, headers=dict(signed.headers), content=content
            )
        assert answer.status_code == 200

    nowhere = FakeStorage()  # holds nothing: the files go to the server
    marked = (PAGE_1 + "\nFILE-CONTENT-MARKER").encode()
    good = add_upload(salon, nowhere, marked, name="FILE-NAME-MARKER.txt")
    await browser(good.path, marked)
    await good.arun(storage=lambda: worker)
    assert good.status() == "done|" and await worker.size(good.path) == len(marked)

    refused = add_upload(salon, nowhere, None, name="REFUSED-NAME-MARKER.txt")
    await browser(refused.path, PICTURE + b"REFUSED-CONTENT-MARKER")
    await refused.arun(silent(), storage=lambda: worker)
    assert refused.status() == "failed|file_is_image"
    with pytest.raises(StorageMissing):
        await worker.size(refused.path)

    missing = add_upload(salon, nowhere, None, name="MISSING-NAME-MARKER.txt")
    await missing.arun(silent(), storage=lambda: worker)
    assert missing.status() == "failed|upload_missing"

    misconfigured = add_upload(salon, nowhere, None, name="BUCKET-NAME-MARKER.txt")
    await browser(misconfigured.path, b"BUCKET-CONTENT-MARKER")
    await misconfigured.arun(silent(), storage=lambda: elsewhere)
    assert misconfigured.status() == "failed|storage_unavailable"

    written = capfd.readouterr()
    said = written.out + written.err + caplog.text
    assert "document reading ended" in said
    # Each failure is in the log, by its code.
    for code in ("file_is_image", "upload_missing", "storage_unavailable"):
        assert code in said
    for planted in (
        server.read_key_secret,
        server.read_key_id,
        server.upload_key_secret,
        "X-Amz-Signature",
        "NAME-MARKER",
        "CONTENT-MARKER",
    ):
        assert planted not in said, planted
