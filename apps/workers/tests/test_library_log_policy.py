"""The worker's policy for library log records, and its ready hook (T053, D5 and D4).

No Docker: every record is built here and goes through the same `JsonFormatter` the
process uses, with the policy filter on the handler, as `install_library_record_policy`
puts it on the process's root handler. The job in case 4 is the library's own
`procrastinate.jobs.Job`, so its `call_string` is the library's.
"""

import asyncio
import io
import json
import logging
from collections.abc import Iterator
from typing import Any

import procrastinate
import pytest
from aibos_api.core.jobs.procrastinate_adapter import (
    LibraryRecordPolicy,
    _WorkerRecords,
    install_library_record_policy,
)
from aibos_api.core.logs import JsonFormatter, configure_logging

ERROR_SENTINEL = "t053-exception-sentinel"
PAYLOAD_SENTINEL = "t053-payload-sentinel"


class Lines:
    """A logger whose records go through `JsonFormatter` and the policy."""

    def __init__(self, name: str) -> None:
        self.stream = io.StringIO()
        handler = logging.StreamHandler(self.stream)
        handler.setFormatter(JsonFormatter())
        handler.addFilter(LibraryRecordPolicy())
        self.logger = logging.getLogger(name)
        # Restored by `close`: these are the library's shared loggers.
        self.saved = (
            list(self.logger.handlers),
            self.logger.propagate,
            self.logger.level,
        )
        self.logger.handlers[:] = [handler]
        self.logger.propagate = False
        self.logger.setLevel(logging.DEBUG)

    def entries(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def text(self) -> str:
        return self.stream.getvalue()

    def close(self) -> None:
        handlers, propagate, level = self.saved
        self.logger.handlers[:] = handlers
        self.logger.propagate = propagate
        self.logger.setLevel(level)


@pytest.fixture
def lines(request: pytest.FixtureRequest) -> Iterator[Lines]:
    made = Lines(request.param)
    yield made
    made.close()


def failure() -> RuntimeError:
    try:
        raise RuntimeError(f"postgresql://u:{ERROR_SENTINEL}@h/db")
    except RuntimeError as error:
        return error


@pytest.mark.parametrize("lines", ["procrastinate.worker"], indirect=True)
def test_an_exception_record_keeps_its_class_name_and_loses_its_text(
    lines: Lines,
) -> None:
    lines.logger.error(
        "Job t053.probe[1] ended with status: Error, lasted 0.001 s",
        exc_info=failure(),
        extra={"action": "job_error", "fields": {"kept": "yes"}},
    )
    (entry,) = lines.entries()
    assert ERROR_SENTINEL not in lines.text() and "Traceback" not in lines.text()
    assert "exception" not in entry
    assert entry["error"] == "RuntimeError"
    assert entry["kept"] == "yes"


@pytest.mark.parametrize("lines", ["procrastinate.worker.worker"], indirect=True)
def test_an_exception_text_inside_the_message_becomes_its_class_name(
    lines: Lines,
) -> None:
    error = failure()
    lines.logger.error(
        f"Side task listener failed with exception: {error}, stopping worker",
        exc_info=error,
        extra={"action": "side_task_failed", "exception": str(error)},
    )
    lines.logger.error(f"listener error: {error!r}", exc_info=error)
    first, second = lines.entries()
    assert ERROR_SENTINEL not in lines.text()
    assert first["message"] == (
        "Side task listener failed with exception: RuntimeError, stopping worker"
    )
    assert second["message"] == "listener error: RuntimeError"


@pytest.mark.parametrize("lines", ["psycopg.pool"], indirect=True)
def test_an_exception_passed_as_a_format_argument_becomes_its_class_name(
    lines: Lines,
) -> None:
    lines.logger.warning("error connecting in %r: %s", "pool-1", failure())
    (entry,) = lines.entries()
    assert entry["message"] == "error connecting in 'pool-1': RuntimeError"
    assert ERROR_SENTINEL not in lines.text()


def probe_job() -> procrastinate.jobs.Job:
    return procrastinate.jobs.Job(
        id=7,
        queue="default",
        lock=None,
        queueing_lock=None,
        task_name="t053.probe",
        task_kwargs={"payload": {"tag": PAYLOAD_SENTINEL}, "business_id": "b"},
    )


@pytest.mark.parametrize("lines", ["procrastinate.worker.worker"], indirect=True)
def test_a_job_call_string_becomes_task_and_id(lines: Lines) -> None:
    job = probe_job()
    assert PAYLOAD_SENTINEL in job.call_string  # the library's own text holds it
    lines.logger.info(
        f"Starting job {job.call_string}",
        extra={"action": "start_job", "job": job.log_context()},
    )
    # A later record of the same job without the `job` extra (the library's
    # "Waiting for job to finish" line) is cleaned too.
    lines.logger.info(f"Waiting for job to finish: worker: {job.call_string} (x)")
    first, second = lines.entries()
    assert first["message"] == "Starting job t053.probe[7]"
    assert second["message"] == "Waiting for job to finish: worker: t053.probe[7] (x)"
    assert PAYLOAD_SENTINEL not in lines.text()


@pytest.mark.parametrize("lines", ["aibos_workers.t053"], indirect=True)
def test_our_own_records_keep_their_message_and_lose_the_traceback(
    lines: Lines,
) -> None:
    """Security S4: a handler's own `exc_info` would print crawled or customer text."""
    lines.logger.error("our line %s", "kept", exc_info=failure())
    lines.logger.info("plain %s", "line")
    first, second = lines.entries()
    assert first["message"] == "our line kept"
    assert first["error"] == "RuntimeError"
    assert "exception" not in first
    assert ERROR_SENTINEL not in lines.text() and "Traceback" not in lines.text()
    assert second["message"] == "plain line" and "error" not in second


# --- fix pass: Code 1, Code 6 / Security S3, QA 2 ------------------------------------


def crawl_job(job_id: int, **kwargs: Any) -> procrastinate.jobs.Job:
    return procrastinate.jobs.Job(
        id=job_id,
        queue="default",
        lock=None,
        queueing_lock=None,
        task_name="crawl",
        task_kwargs=dict(kwargs),
    )


@pytest.mark.parametrize("lines", ["procrastinate.worker"], indirect=True)
def test_an_exception_whose_text_is_a_job_argument_does_not_break_the_call_string(
    lines: Lines,
) -> None:
    """Code 1: the call string goes first, so `ValueError(payload.url)` cannot change it
    before it is matched."""
    url = "https://shop.example/x"
    job = crawl_job(5, payload={"url": url, "note": PAYLOAD_SENTINEL})
    lines.logger.error(
        f"Job {job.call_string} ended with status: Error, lasted 0.001 s",
        exc_info=ValueError(url),
        extra={"action": "job_error", "job": job.log_context()},
    )
    (entry,) = lines.entries()
    assert entry["message"] == "Job crawl[5] ended with status: Error, lasted 0.001 s"
    assert entry["error"] == "ValueError"
    assert PAYLOAD_SENTINEL not in lines.text() and url not in lines.text()


@pytest.mark.parametrize("lines", ["procrastinate.worker"], indirect=True)
def test_a_short_exception_text_leaves_ids_and_numbers_alone(lines: Lines) -> None:
    job = crawl_job(11, payload={"note": PAYLOAD_SENTINEL})
    lines.logger.error(
        f"Job {job.call_string} ended with status: Error, lasted 0.001 s",
        exc_info=KeyError(1),
        extra={"action": "job_error", "job": job.log_context()},
    )
    (entry,) = lines.entries()
    assert entry["message"] == "Job crawl[11] ended with status: Error, lasted 0.001 s"
    assert entry["error"] == "KeyError"
    assert PAYLOAD_SENTINEL not in lines.text()


@pytest.mark.parametrize("lines", ["procrastinate.x"], indirect=True)
def test_an_exception_as_the_message_itself_becomes_its_class_name(
    lines: Lines,
) -> None:
    lines.logger.error(failure())
    (entry,) = lines.entries()
    assert entry["message"] == "RuntimeError"
    assert ERROR_SENTINEL not in lines.text()


@pytest.mark.parametrize("lines", ["procrastinate.x"], indirect=True)
def test_an_exception_inside_a_container_argument_becomes_its_class_name(
    lines: Lines,
) -> None:
    lines.logger.warning("errors: %s", [failure()])
    lines.logger.warning("nested: %s", {"in": (failure(),)})
    first, second = lines.entries()
    assert first["message"] == "errors: [RuntimeError]"
    assert second["message"] == "nested: {'in': (RuntimeError,)}"
    assert ERROR_SENTINEL not in lines.text()


@pytest.mark.parametrize("lines", ["procrastinate.x"], indirect=True)
def test_an_exception_group_member_text_becomes_its_class_name(lines: Lines) -> None:
    member = failure()
    group = ExceptionGroup("several failures", [member])
    lines.logger.error("%s / %s", group, member.args[0])
    lines.logger.warning("eg: %r", group.exceptions)
    first, second = lines.entries()
    assert ERROR_SENTINEL not in lines.text()
    assert first["message"] == "ExceptionGroup / RuntimeError"
    assert second["message"] == "eg: (RuntimeError,)"


@pytest.mark.parametrize("lines", ["procrastinate.x"], indirect=True)
def test_a_cause_text_in_the_message_becomes_its_class_name(lines: Lines) -> None:
    """QA 2a: only the outer exception is an argument; its cause's text is in the
    message."""
    try:
        try:
            raise ConnectionError(f"login t034_x {ERROR_SENTINEL}")
        except ConnectionError as inner:
            raise RuntimeError("outer failure") from inner
    except RuntimeError as outer:
        lines.logger.error("failed: %s (%s)", outer, str(outer.__cause__))
    (entry,) = lines.entries()
    assert entry["message"] == "failed: RuntimeError (ConnectionError)"
    assert ERROR_SENTINEL not in lines.text()


@pytest.mark.parametrize("lines", ["procrastinate.x"], indirect=True)
def test_mapping_arguments_lose_their_exception_text(lines: Lines) -> None:
    """QA 2b."""
    lines.logger.warning("err %(e)s at %(where)s", {"e": failure(), "where": "here"})
    (entry,) = lines.entries()
    assert entry["message"] == "err RuntimeError at here"
    assert ERROR_SENTINEL not in lines.text()


@pytest.fixture
def clean_root() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_the_policy_goes_once_on_our_json_handler_and_on_no_other(
    clean_root: None,
) -> None:
    other = logging.NullHandler()  # a handler someone else added, as pytest's capture
    logging.getLogger().addHandler(other)
    configure_logging("INFO")
    install_library_record_policy()
    install_library_record_policy()
    ours = [h for h in logging.getLogger().handlers if getattr(h, "_aibos_json", False)]
    assert len(ours) == 1
    policies = [f for f in ours[0].filters if isinstance(f, LibraryRecordPolicy)]
    assert len(policies) == 1
    assert not other.filters


# --- AC 15: the ready hook keys on the library's `action`, not on its text ----------


def record(message: str, **extra: object) -> logging.LogRecord:
    made = logging.LogRecord(
        "procrastinate.worker.worker", logging.INFO, __file__, 1, message, (), None
    )
    for key, value in extra.items():
        setattr(made, key, value)
    return made


def test_the_ready_hook_fires_once_on_the_start_action_through_call_soon() -> None:
    calls: list[str] = []

    async def scenario() -> list[str]:
        records = _WorkerRecords(lambda: calls.append("ready"))
        assert records.filter(record("anything at all", action="start_worker"))
        assert calls == []  # not inside the record: on the next loop iteration
        await asyncio.sleep(0)
        records.filter(record("again", action="start_worker"))
        await asyncio.sleep(0)
        return list(calls)

    assert asyncio.run(scenario()) == ["ready"]


def test_the_start_text_without_the_action_does_not_fire_it() -> None:
    calls: list[str] = []

    async def scenario() -> None:
        records = _WorkerRecords(lambda: calls.append("ready"))
        records.filter(record("Starting worker on all queues"))
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert calls == []


def test_a_failed_side_task_is_recorded_by_name_and_class_only() -> None:
    records = _WorkerRecords(None)
    records.filter(
        record(
            f"Side task listener failed with exception: {ERROR_SENTINEL}, stopping",
            action="side_task_failed",
            task_name="listener",
            exc_info=(RuntimeError, failure(), None),
        )
    )
    records.filter(
        record("second", action="side_task_failed", task_name="update_heartbeats")
    )
    assert records.side_task == ("listener", "RuntimeError")  # the first one
