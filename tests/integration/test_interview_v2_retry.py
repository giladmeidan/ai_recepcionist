"""The v2 reply's one retry on a guard refusal (T235 step 4, criterion 13), on a
throwaway database and a scripted model.

A reply a guard refuses (`reply.Refused`: the answer is recorded and the question was
not fit to show) is asked for ONCE more, with the refusal's code as a note and never
its text. A second refusal falls back as it did before. What is not retried: a provider
error, a turn past its time, a business at the day's cap. No test here races a timer:
"no time" is the retry's own minimum made larger than the whole deadline."""

import logging
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.llm import ProviderOverloaded
from aibos_api.modules.onboarding import agent

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import Heard, extracted
from tests.integration.test_interview_v2 import (
    CITY,
    QUESTIONS,
    SUNDAY,
    V2Rig,
    replied,
    reply_requests,
    rig,
    text_of,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "rig", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t235r_"
LIE = "נרשם גם פן 80."  # a row this turn did not write: `ungrounded`


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def refused(question: str = QUESTIONS[0]) -> Any:
    return replied(f"נרשמו השעות. {LIE} {question}")


def asks(rig: V2Rig) -> list[str]:
    return [c for c in rig.calls() if c.startswith("interview_ask")]


async def test_a_refused_reply_is_asked_for_once_more_with_the_code_and_not_the_text(
    rig: V2Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    heard = Heard()
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        refused(),
        replied(f"נרשמו השעות. {QUESTIONS[0]}"),
        sink=heard,
    )
    assert (turn.state, turn.fallback, turn.asked) == ("replied", None, CITY)
    assert turn.reply == f"נרשמו השעות. {QUESTIONS[0]}"
    assert len(asks(rig)) == 2 and len(rig.salon.rows("business_hours")) == 1
    first, second = reply_requests(rig)
    assert "previous_reply_refused" not in text_of(first)
    assert (
        "<system_note>\nprevious_reply_refused: ungrounded\n</system_note>"
        in text_of(second)
    )
    assert LIE not in text_of(second)  # the code only, never the refused text
    # the screen heard the true first sentence, then the second attempt: no partial
    # holds the refused sentence, and the last is the stored text
    assert not any(LIE in t for t in heard.texts)
    assert heard.texts[-1] == turn.reply
    # one log line says it was retried, once, and why
    (line,) = [r for r in caplog.records if r.getMessage() == "interview reply retried"]
    assert line.fields == {  # type: ignore[attr-defined]
        "code": "ungrounded",
        "retries": 1,
        "business_id": str(rig.salon.id),
        "turn": turn.turn,
    }


async def test_a_second_refusal_falls_back_as_before(rig: V2Rig) -> None:
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        refused(),
        refused(QUESTIONS[1]),
    )
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, "ungrounded")
    assert turn.asked == CITY and len(asks(rig)) == 2  # never a third call
    assert len(rig.salon.rows("business_hours")) == 1  # the answer stays recorded


async def test_a_provider_error_is_not_retried(rig: V2Rig) -> None:
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19", extracted([SUNDAY]), ProviderOverloaded("down")
    )
    assert (turn.reply, turn.fallback) == (None, "model_overloaded")
    assert len(asks(rig)) == 1


async def test_a_turn_with_too_little_time_left_is_not_retried(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the minimum time a retry needs, made larger than the deadline itself: the retry
    # is skipped however fast the runner is (no timer is raced)
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 10_000.0)
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19", extracted([SUNDAY]), refused(), replied(QUESTIONS[0])
    )
    assert (turn.reply, turn.fallback) == (None, "ungrounded")
    assert len(asks(rig)) == 1


async def test_a_business_that_reached_the_days_cap_on_the_first_attempt_is_not_retried(
    rig: V2Rig,
) -> None:
    # a scripted call costs 0.0000035: the extraction leaves 0.0000035 < the cap, the
    # first reply attempt makes it 0.000007, past it
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        refused(),
        replied(QUESTIONS[0]),
        daily_cap_usd=Decimal("0.000005"),
    )
    assert (turn.reply, turn.fallback) == (None, "ungrounded")
    assert len(asks(rig)) == 1
