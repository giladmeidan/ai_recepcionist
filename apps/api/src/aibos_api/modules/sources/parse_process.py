"""Reading an uploaded file's text in a process of its own (T378), so that a damaged
file harms only itself: `parse_document` there, and here what starts it, ends it and
checks what it answers.

THE PROCESS gets the open file as its input (no path), `python -I`, an empty
environment, a neutral folder and a session of its own (a Ctrl-C at the worker's
terminal does not reach it). It imports the parser and nothing of the settings, the
database or the storage. Before it reads a byte it limits itself (`confine`): processor
time, no core file, no byte written to any file, on Linux its address space, and it dies
when its parent does. Then it says `ready`, reads, and writes one JSON answer.

THE PARENT kills its whole process group (it never asks) at the time limit and on
cancel, and waits for it; what is left of its output is drained for a short time only.
It reads the answer up to a fixed size and checks it by a strict schema and against what
a reading of ours can give. Too long, broken, crashed or out of memory is
`file_unreadable`. A process that did not start, or that
somebody else stopped, says nothing about the file: `ReadingFault`, and the job tries
again. One line is logged per run: the reason, the exit status and the time; never a
word of the file or of the process's errors (they are thrown away)."""

import asyncio
import contextlib
import ctypes
import logging
import os
import resource
import signal
import sys
import threading
import time
from collections.abc import Sequence
from typing import BinaryIO, Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aibos_api.modules.sources.limits import (
    MAX_BYTES,
    MAX_CHARACTERS,
    PARSE_TIMEOUT_SECONDS,
    DocumentRefused,
    Refusal,
)
from aibos_api.modules.sources.parsing import (
    DocumentKind,
    Page,
    ParsedDocument,
    clean_text,
    parse_document,
)

_log = logging.getLogger("aibos_api.modules.sources")

CPU_SECONDS: Final = 25  # a little over the parent's limit: for when no parent is left
# 285 MB was the most an ordinary file needed.
MEMORY_BYTES: Final = 512 * 1024 * 1024
# Far above the answer for the largest document we keep.
ANSWER_BYTES: Final = 4 * 1024 * 1024
# How long the output of a killed process is waited for.
DRAIN_SECONDS: Final = 2.0
_READY: Final = b"ready\n"
_COMMAND: Final = (
    sys.executable,
    "-I",
    "-m",
    "aibos_api.modules.sources.parse_process",
)
# Signals by which somebody stops a process: nothing to do with what it was reading.
_STOPPED: Final = frozenset(
    {signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT}
)
_PR_SET_PDEATHSIG: Final = 1  # Linux, <sys/prctl.h>


class ReadingFault(Exception):
    """The reading did not happen, for a reason of ours."""


class _Page(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    number: int = Field(ge=1, le=100_000)
    text: str


class _Document(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: DocumentKind
    pages: list[_Page] = Field(min_length=1)
    pages_without_text: int = Field(ge=0)

    @model_validator(mode="after")
    def _holds_text(self) -> Self:
        if not any(page.text for page in self.pages):
            raise ValueError("a document with no text")
        return self


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    refused: Refusal | None = None
    document: _Document | None = None

    @model_validator(mode="after")
    def _one_of_the_two(self) -> Self:
        if (self.refused is None) == (self.document is None):
            raise ValueError("either a document or a refusal")
        return self


class ReadingProcess:
    def __init__(
        self,
        # Only tests pass another command. The parent's process id is added to it.
        command: Sequence[str] = _COMMAND,
        *,
        timeout_seconds: float = PARSE_TIMEOUT_SECONDS,
    ) -> None:
        self._command = tuple(command)
        self._timeout_seconds = timeout_seconds

    async def read(self, file: BinaryIO) -> ParsedDocument:
        """What `parse_document` gives for the bytes of `file` from where it stands.
        Raises `DocumentRefused` or `ReadingFault`."""
        loop = asyncio.get_running_loop()
        started = loop.time()
        reason, result = "not_started", None
        process: asyncio.subprocess.Process | None = None
        try:
            with contextlib.suppress(OSError):
                process = await asyncio.create_subprocess_exec(
                    *self._command,
                    str(os.getpid()),
                    stdin=file,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env={},
                    cwd="/",
                    start_new_session=True,
                )
            if process is not None:
                reason, result = await self._answer_of(process)
        except asyncio.CancelledError:
            reason = "cancelled"
            raise
        finally:
            if process is not None:
                await _end(process)
            _log.info(
                "document reading ended",
                extra={
                    "fields": {
                        "reason": reason,
                        "exit_status": None if process is None else process.returncode,
                        "seconds": round(loop.time() - started, 3),
                    }
                },
            )
        if isinstance(result, ParsedDocument):
            return result
        if result is not None:
            raise DocumentRefused(result)
        raise ReadingFault(f"the file was not read: {reason}")

    async def _answer_of(
        self, process: asyncio.subprocess.Process
    ) -> tuple[str, ParsedDocument | Refusal | None]:
        """Why it ended, and what that says about the file (None: nothing)."""
        assert process.stdout is not None
        ready = False
        try:
            async with asyncio.timeout(self._timeout_seconds):
                with contextlib.suppress(asyncio.IncompleteReadError):
                    ready = await process.stdout.readexactly(len(_READY)) == _READY
                if not ready:
                    return "not_started", None
                answer = await _at_most(process.stdout, ANSWER_BYTES)
                if answer is None:
                    return "too_long", Refusal.FILE_UNREADABLE
                status = await process.wait()
        except TimeoutError:
            if not ready:
                return "not_started", None
            return "timeout", Refusal.FILE_UNREADABLE
        if -status in _STOPPED:
            return "stopped", None
        if status != 0:
            return "crashed", Refusal.FILE_UNREADABLE
        try:
            parsed = _Answer.model_validate_json(answer)
        except ValidationError:
            return "bad_answer", Refusal.FILE_UNREADABLE
        if parsed.document is None:
            return "refused", parsed.refused
        document = ParsedDocument(
            kind=parsed.document.kind,
            pages=tuple(Page(p.number, p.text) for p in parsed.document.pages),
            pages_without_text=parsed.document.pages_without_text,
        )
        # What the tables hold at most (cleaning can lengthen a text a little).
        if max(len(document.pages), document.characters) > MAX_CHARACTERS:
            return "refused", Refusal.FILE_TOO_LONG
        # Every page's text is a cleaned text, and only a page can be without text.
        if document.pages_without_text > len(document.pages) or any(
            page.text != clean_text(page.text) for page in document.pages
        ):
            return "bad_answer", Refusal.FILE_UNREADABLE
        return "read", document


async def _at_most(stream: asyncio.StreamReader, limit: int) -> bytes | None:
    """Everything to the end of the stream, or None once it is longer than `limit`."""
    pieces: list[bytes] = []
    size = 0
    while piece := await stream.read(65536):
        size += len(piece)
        if size > limit:
            return None
        pieces.append(piece)
    return b"".join(pieces)


async def _end(process: asyncio.subprocess.Process) -> None:
    """Killed, not asked, with whatever it started (it has a process group of its own),
    and waited for. What left that group can hold the output open or keep writing to
    it: the drain ends by time and by size, and the pipe is then closed on it."""
    # Also when the child has ended and been waited for: what it started may still be
    # in its group, and while it is, nothing else is given the group's number. With the
    # group empty, the signal finds nothing; for it to reach a stranger, the number
    # would have to be given out again, to a group's leader, in the moment since.
    # PermissionError: macOS answers it for a group whose processes have all ended.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    assert process.stdout is not None
    try:
        async with asyncio.timeout(DRAIN_SECONDS):
            # A pipe left unread would keep `wait` waiting.
            drained = 0
            while piece := await process.stdout.read(65536):
                drained += len(piece)
                if drained > ANSWER_BYTES:
                    raise TimeoutError
            await process.wait()
    except TimeoutError:
        # No public way to close a subprocess's pipes.
        process._transport.close()  # type: ignore[attr-defined]
        await process.wait()


# --- the process itself ---------------------------------------------------------------


def confine(
    parent: int,
    *,
    memory_bytes: int = MEMORY_BYTES,
    cpu_seconds: int = CPU_SECONDS,
) -> None:
    """Limit this process, tie it to `parent`, and say it is ready to read."""
    _die_with(parent)
    _limit(resource.RLIMIT_CPU, cpu_seconds)
    _limit(resource.RLIMIT_CORE, 0)  # a crash must not write the file's text to disk
    # Nor may anything else: no file can grow. Python ignores the signal, so a write
    # fails. The answer goes to a pipe, which this does not limit.
    _limit(resource.RLIMIT_FSIZE, 0)
    if sys.platform == "linux":  # macOS enforces none
        _limit(resource.RLIMIT_AS, memory_bytes)
    sys.stdout.buffer.write(_READY)
    sys.stdout.buffer.flush()


def _limit(which: int, value: int) -> None:
    _, hard = resource.getrlimit(which)
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    resource.setrlimit(which, (value, value))


def _die_with(parent: int) -> None:
    """End when `parent` does, however it does. Linux has the kernel do it; elsewhere
    a thread looks (on Linux a thread would also take from the memory limit)."""
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    else:
        threading.Thread(target=_watch, args=(parent,), daemon=True).start()
    if os.getppid() != parent:  # it ended before we could tie ourselves to it
        os._exit(1)


def _watch(parent: int) -> None:
    while os.getppid() == parent:
        time.sleep(0.2)
    os._exit(1)


def main() -> None:
    confine(int(sys.argv[1]))
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    try:
        document = parse_document(data)
    except DocumentRefused as error:
        answer = _Answer(refused=error.code)
    else:
        answer = _Answer(
            document=_Document(
                kind=document.kind,
                pages=[_Page(number=p.number, text=p.text) for p in document.pages],
                pages_without_text=document.pages_without_text,
            )
        )
    sys.stdout.buffer.write(answer.model_dump_json().encode())


if __name__ == "__main__":
    main()
