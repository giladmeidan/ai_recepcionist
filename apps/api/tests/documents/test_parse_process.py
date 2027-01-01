"""T378 step 4: a file is read in a process of its own (criteria 5, 6, 7 and 9).

The real command runs the real reading. Where a test needs a process that misbehaves, it
gives the constructor a stand-in command: a few lines that call the child's own
`confine` (its limits, and dying with its parent) and then do the thing. No file here is
made to abuse a parser."""

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import BinaryIO

import pytest
from aibos_api.modules.sources.limits import (
    MAX_BYTES,
    MAX_CHARACTERS,
    MAX_PDF_PAGES,
    DocumentRefused,
    Refusal,
)
from aibos_api.modules.sources.parse_process import (
    ANSWER_BYTES,
    ReadingFault,
    ReadingProcess,
)
from aibos_api.modules.sources.parsing import ParsedDocument, parse_document

from .support import (
    EXE,
    JPEG,
    OLE_DOC,
    locked_pdf,
    pdf_with_text,
    prose,
    scanned_pdf,
    xlsx_zip,
)

pytestmark = pytest.mark.anyio

# Where a test waits for the reading's time limit: the stand-in has to start inside it,
# also on a slow or busy machine.
STARTS_WITHIN = 10.0
FIXTURES = Path(__file__).parent.parent / "fixtures" / "documents"
TXT = "תספורת נשים 120 ש״ח".encode()


def opened(data: bytes) -> BinaryIO:
    """As the worker hands it over: an unnamed temporary file, at its start."""
    file = tempfile.TemporaryFile()  # noqa: SIM115 - closed by the collector
    file.write(data)
    file.seek(0)
    return file


def stand_in(body: str) -> tuple[str, ...]:
    """A command that confines itself as the real child does, then runs `body`."""
    script = (
        "import os, signal, sys, time\n"
        "from aibos_api.modules.sources.parse_process import confine\n"
        "confine(int(sys.argv[1]))\n"
    ) + textwrap.dedent(body)
    return (sys.executable, "-I", "-c", script)


def says_its_pid(path: Path) -> tuple[str, ...]:
    """A confined process may write no file: it tells its process id as a link's
    target."""
    return stand_in(f"""
        os.symlink(str(os.getpid()), {str(path)!r})
        time.sleep(600)
        """)


def pid_of(path: Path) -> int:
    return int(os.readlink(path))


def answers(text: str, without_text: int = 0) -> str:
    """The body of a stand-in that answers one page holding `text` (an expression)."""
    return f"""
        import json
        page = {{"number": 1, "text": {text}}}
        document = {{"kind": "txt", "pages": [page]}}
        document["pages_without_text"] = {without_text}
        sys.stdout.write(json.dumps({{"document": document}}))
        """


async def read(
    command: tuple[str, ...] | None = None, data: bytes = TXT, seconds: float = 20.0
) -> ParsedDocument:
    process = (
        ReadingProcess(timeout_seconds=seconds)
        if command is None
        else ReadingProcess(command, timeout_seconds=seconds)
    )
    with opened(data) as file:
        return await process.read(file)


async def refusal(
    command: tuple[str, ...] | None = None, data: bytes = TXT, seconds: float = 20.0
) -> Refusal:
    with pytest.raises(DocumentRefused) as raised:
        await read(command, data, seconds)
    return raised.value.code


def gone(pid: int) -> bool:
    """No process of this id is running (a zombie nobody has reaped is not)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    try:
        return stat.read_text().rpartition(")")[2].split()[0] == "Z"
    except OSError:
        return False


def wait_for(condition: Callable[[], bool], seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition never came true"
        time.sleep(0.02)


async def pid_from(path: Path) -> int:
    deadline = time.monotonic() + 20
    while not path.is_symlink():
        assert time.monotonic() < deadline, "the process never started"
        await asyncio.sleep(0.02)
    return pid_of(path)


# --- criterion 5: the same pages or code as `parse_document` gives --------------------


def _cases() -> dict[str, Callable[[], bytes]]:
    cases: dict[str, Callable[[], bytes]] = {
        path.name: path.read_bytes
        for path in sorted(FIXTURES.iterdir())
        if path.suffix in (".pdf", ".docx", ".txt", ".csv")
    }
    cases |= {
        "empty": lambda: b"",
        "blank": lambda: b" \n\t ",
        "too large": lambda: b"a" * (MAX_BYTES + 1),
        "too much text": lambda: prose(MAX_CHARACTERS + 1).encode(),
        "too many pages": lambda: pdf_with_text([prose(100)] * (MAX_PDF_PAGES + 1)),
        "empty pages": lambda: pdf_with_text([prose(300), "", "hi", prose(300)]),
        "a picture": lambda: JPEG,
        "a scan": lambda: scanned_pdf(2),
        "a password": lambda: locked_pdf([prose(100)], "sesame"),
        "a spreadsheet": xlsx_zip,
        "an old word file": lambda: OLE_DOC,
        "a program": lambda: EXE,
        "cut off": lambda: pdf_with_text([prose(100)])[:-200],
        "not a zip": lambda: b"PK\x03\x04 not a zip",
    }
    return cases


def _outcome(call: Callable[[], ParsedDocument]) -> ParsedDocument | Refusal:
    try:
        return call()
    except DocumentRefused as error:
        return error.code


@pytest.mark.parametrize("case", sorted(_cases()))
async def test_the_process_gives_what_parse_document_gives(case: str) -> None:
    data = _cases()[case]()
    try:
        there: ParsedDocument | Refusal = await read(data=data)
    except DocumentRefused as error:
        there = error.code
    assert there == _outcome(lambda: parse_document(data))


def test_the_cases_reach_every_refusal_and_every_kind() -> None:
    data = [case() for case in _cases().values()]
    outcomes = [_outcome(partial(parse_document, each)) for each in data]
    assert {o for o in outcomes if isinstance(o, Refusal)} == set(Refusal)
    assert {o.kind.value for o in outcomes if isinstance(o, ParsedDocument)} == {
        "pdf",
        "docx",
        "txt",
        "csv",
    }


# --- criterion 6: what never ends, or asks for too much -------------------------------


async def test_a_reading_that_never_ends_is_killed_and_waited_for(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "pid"
    code = await refusal(says_its_pid(pid_file), seconds=STARTS_WITHIN)
    assert code is Refusal.FILE_UNREADABLE
    pid = pid_of(pid_file)
    # Not even a zombie: it was waited for.
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_it_is_killed_when_the_job_is_cancelled(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    reading = asyncio.ensure_future(read(says_its_pid(pid_file)))
    pid = await pid_from(pid_file)
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_it_does_not_outlive_a_worker_that_was_killed(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    worker = textwrap.dedent(f"""
        import asyncio, tempfile
        from aibos_api.modules.sources.parse_process import ReadingProcess

        async def main():
            with tempfile.TemporaryFile() as file:
                await ReadingProcess({says_its_pid(pid_file)!r}).read(file)

        asyncio.run(main())
        """)
    parent = subprocess.Popen([sys.executable, "-I", "-c", worker])
    pid = None
    try:
        wait_for(pid_file.is_symlink)
        pid = pid_of(pid_file)
        assert not gone(pid)
        parent.send_signal(signal.SIGKILL)
        parent.wait(timeout=20)
        wait_for(lambda: gone(pid))
    finally:
        parent.kill()
        parent.wait()
        if pid is not None and not gone(pid):
            os.kill(pid, signal.SIGKILL)


@pytest.mark.skipif(
    sys.platform != "linux", reason="the memory limit is Linux only (macOS enforces no)"
)
async def test_a_reading_that_asks_for_over_512_mb_is_refused() -> None:
    def asks_for(megabytes: int) -> tuple[str, ...]:
        take = f"held = bytearray({megabytes} * 1024 * 1024)"
        return stand_in(take + "\n" + textwrap.dedent(answers("'read'")))

    # The control: the same stand-in under the limit reads.
    assert (await read(asks_for(100))).pages[0].text == "read"
    assert await refusal(asks_for(600)) is Refusal.FILE_UNREADABLE


async def test_processor_time_is_limited_from_inside() -> None:
    """The backstop where nobody is left to kill it."""
    script = (
        "import sys\n"
        "from aibos_api.modules.sources.parse_process import confine\n"
        "confine(int(sys.argv[1]), cpu_seconds=1)\n"
        "while True: pass\n"
    )
    command = (sys.executable, "-I", "-c", script)
    started = time.monotonic()
    assert await refusal(command, seconds=60) is Refusal.FILE_UNREADABLE
    assert time.monotonic() - started < 30


# --- review S7: what a reading started ------------------------------------------------

_SLEEPS = "import time; time.sleep(600)"
_FLOODS = "import os\nwhile True: os.write(1, b'x' * 65536)"


@pytest.mark.parametrize(
    ("does", "left_the_group"),
    [(_SLEEPS, False), (_SLEEPS, True), (_FLOODS, True)],
    ids=["holds the output", "holds it from elsewhere", "floods it from elsewhere"],
)
async def test_what_a_reading_started_is_killed_or_not_waited_for(
    tmp_path: Path, does: str, left_the_group: bool
) -> None:
    pid_file = tmp_path / "pid"
    command = stand_in(f"""
        import subprocess
        other = subprocess.Popen(
            [sys.executable, "-c", {does!r}], start_new_session={left_the_group}
        )
        os.symlink(str(other.pid), {str(pid_file)!r})
        os._exit(0)
        """)
    started = time.monotonic()
    try:
        async with asyncio.timeout(40):
            code = await refusal(command, seconds=STARTS_WITHIN)
        assert code is Refusal.FILE_UNREADABLE
        assert time.monotonic() - started < STARTS_WITHIN + 6
        if not left_the_group:
            wait_for(lambda: gone(pid_of(pid_file)))
    finally:
        if pid_file.is_symlink() and not gone(pid_of(pid_file)):
            os.kill(pid_of(pid_file), signal.SIGKILL)


# --- review S9: the process writes no file --------------------------------------------


async def test_the_process_cannot_write_to_a_file_not_even_its_input(
    tmp_path: Path,
) -> None:
    target = str(tmp_path / "written")
    tries = f"""
        said = []
        for attempt in (
            lambda: os.write(os.open({target!r}, os.O_WRONLY | os.O_CREAT), b"text"),
            lambda: os.pwrite(0, b"more", 100),
        ):
            try:
                attempt()
                said.append("written")
            except OSError:
                said.append("refused")
        """
    body = textwrap.dedent(tries) + textwrap.dedent(answers("' '.join(said)"))
    assert (await read(stand_in(body))).pages[0].text == "refused refused"
    assert Path(target).read_bytes() == b""


async def test_a_crash_of_the_process_writes_no_core_file() -> None:
    """A core file would hold the file's text."""
    told = "str(resource.getrlimit(resource.RLIMIT_CORE))"
    body = "import resource\n" + textwrap.dedent(answers(told))
    assert (await read(stand_in(body))).pages[0].text == "(0, 0)"


# --- a broken answer is the file's; a process that did not start is ours --------------


def reason_logged(caplog: pytest.LogCaptureFixture) -> str:
    (line,) = [r for r in caplog.records if r.name == "aibos_api.modules.sources"]
    return str(line.fields["reason"])  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("os._exit(3)", "crashed"),
        ("os.kill(os.getpid(), signal.SIGSEGV)", "crashed"),
        ("sys.stdout.write('not an answer')", "bad_answer"),
        ("sys.stdout.write('{}')", "bad_answer"),
        (f"sys.stdout.write(' ' * {ANSWER_BYTES + 1})", "too_long"),
        (answers("''"), "bad_answer"),
        (answers("'read'") + "sys.stdout.flush(); os._exit(1)", "crashed"),
    ],
    ids=[
        "ends with no answer",
        "crashed",
        "not the schema",
        "neither pages nor a code",
        "too long",
        "no text",
        "an answer and a failed exit",
    ],
)
async def test_a_broken_reading_is_unreadable(
    body: str, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    assert await refusal(stand_in(body)) is Refusal.FILE_UNREADABLE
    assert reason_logged(caplog) == reason


@pytest.mark.parametrize(
    "body",
    [
        answers("'read '"),
        answers("'re\\u200bad'"),
        answers("'one\\r\\ntwo'"),
        answers("'e\\u0301'"),
        answers("'read'", without_text=2),
    ],
    ids=["a space left", "a hidden mark", "a return", "not composed", "more pages"],
)
async def test_an_answer_no_reading_of_ours_would_give_is_unreadable(body: str) -> None:
    """Review S8: the parent takes nothing on the child's word."""
    assert await refusal(stand_in(body)) is Refusal.FILE_UNREADABLE


async def test_an_answer_with_more_text_than_the_tables_hold_is_too_long() -> None:
    command = stand_in(answers(f"'x' * {MAX_CHARACTERS + 1}"))
    assert await refusal(command) is Refusal.FILE_TOO_LONG


@pytest.mark.parametrize(
    "command",
    [
        ("/nonexistent/python",),
        (sys.executable, "-I", "-c", "import nothing_of_this_name"),
        stand_in("os.kill(os.getpid(), signal.SIGTERM)"),
    ],
    ids=["no program", "ends before it is ready", "stopped from outside"],
)
async def test_a_reading_that_did_not_happen_is_not_the_files_fault(
    command: tuple[str, ...],
) -> None:
    with pytest.raises(ReadingFault):
        await read(command)


# --- criterion 9 and the logs ---------------------------------------------------------


async def test_the_process_gets_no_environment_and_no_folder_of_ours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("STORAGE_READ_KEY_SECRET", "DATABASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "PLANTED-MARKER")
    told = "json.dumps([dict(os.environ), os.getcwd()])"
    document = await read(stand_in("import json\n" + textwrap.dedent(answers(told))))
    environment, folder = json.loads(document.pages[0].text)
    assert "PLANTED-MARKER" not in document.pages[0].text
    # Python itself may set the locale of an empty environment, and macOS gives every
    # process a user's number and text encoding.
    of_the_system = {"LC_CTYPE"}
    if sys.platform == "darwin":
        of_the_system.add("__CF_USER_TEXT_ENCODING")
    assert set(environment) <= of_the_system
    assert folder == "/"


async def test_one_line_is_logged_and_nothing_of_the_file_or_of_its_errors(
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    noisy = stand_in("""
        data = sys.stdin.buffer.read()
        sys.stderr.write("ERRORS-MARKER " + data.decode())
        sys.stderr.flush()  # `_exit` would drop what is buffered
        os._exit(1)
        """)
    assert await refusal(noisy, data=b"FILE-MARKER") is Refusal.FILE_UNREADABLE
    # The child's own writing does not pass through our logging: its descriptors do.
    written = capfd.readouterr()
    assert "MARKER" not in caplog.text + written.out + written.err
    (line,) = [r for r in caplog.records if r.name == "aibos_api.modules.sources"]
    fields = line.fields  # type: ignore[attr-defined]
    assert set(fields) == {"reason", "exit_status", "seconds"}
    assert (fields["reason"], fields["exit_status"]) == ("crashed", 1)


def test_the_real_child_imports_no_settings_database_or_storage() -> None:
    script = (
        "import sys, aibos_api.modules.sources.parse_process\n"
        "print('\\n'.join(sys.modules))\n"
    )
    imported = subprocess.run(
        [sys.executable, "-I", "-c", script], capture_output=True, text=True, check=True
    ).stdout.split()
    ours = sorted(m for m in imported if m.startswith("aibos"))
    assert ours == [
        "aibos_api",
        "aibos_api.modules",
        "aibos_api.modules.sources",
        "aibos_api.modules.sources.limits",
        "aibos_api.modules.sources.parse_process",
        "aibos_api.modules.sources.parsing",
    ]
    assert not {"sqlalchemy", "botocore", "psycopg", "pydantic_settings"} & set(
        imported
    )
