"""`queue_clock_skew`, the pure check behind the job-queue clock guard (T049).

Injected readings, no database and no stack: these tests replace the stack gate of
`conftest.py` with a no-op, and they sit apart from `test_job_queue.py` so that its
database-backed autouse fixtures cannot hide a failure here. Change the function's
margin and these cases go red on their own, even when the guard cannot run.
"""

import pytest
from aibos_api.core.jobs.procrastinate_adapter import CLOCK_SKEW_SECONDS

from tests.integration.test_job_queue import queue_clock_skew

MARGIN = CLOCK_SKEW_SECONDS - 1  # worked out here, not read from the module under test


@pytest.fixture(scope="session", autouse=True)
def stack_is_up() -> None:
    """Replaces the conftest gate: nothing here needs a reachable database."""


def test_in_step_is_fine() -> None:
    assert queue_clock_skew(1000.0, 1000.0, 1000.2) is None


def test_the_database_six_seconds_behind_names_the_cause() -> None:
    message = queue_clock_skew(1006.0, 1000.0, 1006.2)
    assert message is not None
    assert "+6" in message
    assert f"{MARGIN} s margin" in message
    assert f"{CLOCK_SKEW_SECONDS} s back" in message
    assert "`todo`" in message
    assert "restart Docker Desktop" in message


def test_the_database_six_seconds_ahead_is_fine() -> None:
    """A retry stamped even further in the past still runs."""
    assert queue_clock_skew(1000.0, 1006.0, 1000.2) is None


def test_the_margin_is_exactly_one_second_inside_the_adapters() -> None:
    host = 1000.0
    at_margin = host - MARGIN  # the database's reading, exactly at the margin
    assert queue_clock_skew(host, at_margin, host) is None
    assert queue_clock_skew(host, at_margin - 0.01, host) is not None
