"""The v2 cooldown through the turn (T234 step 4, criterion 8; ScriptedLLM, real DB).

A question that one of the two latest stored replies asked is not offered to the next
reply while the owner talks of something else: it is off `<candidates>`, so it is off
the reply's `asked` and the fallback's. It is back at the third turn. Not when the
message was about its group, not when a move opened it, and never when it would leave
nothing to ask."""

from collections.abc import Iterator

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding import agent, chapters

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import PRICE_FACT, fact
from tests.integration.test_interview_v2 import (
    MONDAY,
    V2Rig,
    replied,
    reply_requests,
)
from tests.integration.test_interview_v2_set_aside import candidates_of_request, ex
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin what one refused reply does; T235's retry has its own tests
    (`test_interview_v2_retry.py`), so it is off here: no time is enough for one."""
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


DB_PREFIX = "t234c_"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


SUNDAY = "hours.sunday"
MON, TUE, WED, THU = (
    f"hours.{d}" for d in ("monday", "tuesday", "wednesday", "thursday")
)


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


def sent(rig: V2Rig) -> list[str]:
    """The whole candidate list of the last reply request: since T237 it holds up to
    six, the chapter's first and some of other parts'. A `not in` check reads all of
    it; an order check reads `[:3]` (`first(rig)`): the chapter's own."""
    return candidates_of_request(reply_requests(rig)[-1])


def first(rig: V2Rig) -> list[str]:
    return sent(rig)[:3]


async def test_an_unanswered_question_is_not_asked_again_in_the_next_two_turns(
    rig: V2Rig,
) -> None:
    await rig.chapter("hours")
    await rig.turn("היי", ex(), replied("ביום ראשון?", SUNDAY))
    assert first(rig) == [SUNDAY, MON, TUE]
    # the owner talks of prices (another group): Sunday is off, and so is the next turn
    await rig.turn("תספורת 80", ex([PRICE_FACT]), replied("ביום שני?", MON))
    assert first(rig) == [MON, TUE, WED]
    await rig.turn("עוד משהו", ex(), replied("ביום שלישי?", TUE))
    assert first(rig) == [TUE, WED, THU]  # Sunday and Monday both cooled
    assert SUNDAY not in sent(rig) and MON not in sent(rig)  # and nowhere in the six
    # the third turn after it was asked: back, first
    await rig.turn("ועוד", ex(), replied("ביום ראשון?", SUNDAY))
    assert first(rig) == [SUNDAY, WED, THU]


async def test_a_question_whose_group_this_message_touched_is_not_cooled(
    rig: V2Rig,
) -> None:
    await rig.chapter("hours")
    await rig.turn("היי", ex(), replied("ביום ראשון?", SUNDAY))
    await rig.turn("ביום שני פתוחים 9–19", ex([MONDAY]), replied("ביום ראשון?", SUNDAY))
    assert sent(rig)[0] == SUNDAY


async def test_a_question_asked_twice_running_is_cooled_even_when_the_group_is_touched(
    rig: V2Rig,
) -> None:
    """E2: three turns in the policies group. The owner keeps answering other policy
    questions, the reply asks the same one twice; the third may not ask it again."""
    cancellation = "policies.cancellation"
    await rig.chapter("policies")
    await rig.turn("היי", ex(), replied("ומה מדיניות הביטול?", cancellation))
    pets = fact("policy", "אין חיות", topic="pets", statement="אין חיות")
    await rig.turn("אין חיות", ex([pets]), replied("ומה מדיניות הביטול?", cancellation))
    assert sent(rig)[0] == cancellation  # asked once: the group exemption holds
    refunds = fact("policy", "אין החזרים", topic="refunds", statement="אין החזרים")
    await rig.turn(
        "אין החזרים",
        ex([refunds]),
        replied("ומה בנושא איחורים?", "policies.late_arrival"),
    )
    assert cancellation not in sent(rig)


async def test_the_focus_of_a_move_beats_the_cooldown(rig: V2Rig) -> None:
    await rig.chapter("hours")
    await rig.turn("היי", ex(), replied("ביום ראשון?", SUNDAY))
    await rig.chapter("ready")
    body = {"from_chapter": "ready", "to_chapter": "hours", "requirement": SUNDAY}
    done = (
        await rig.salon.call("POST", "/onboarding/session/state", body, ok=200)
    ).json()
    assert done["chapter"] == "hours"
    await rig.turn("שלום", ex(), replied("ביום ראשון?", SUNDAY))
    assert sent(rig)[0] == SUNDAY


async def test_the_cooldown_never_empties_the_candidates(rig: V2Rig) -> None:
    catalog = salon_catalog()
    others = [
        r.id
        for r in catalog.requirements
        if chapters.chapter_of(r.id) == chapters.Chapter.HOURS and r.id != SUNDAY
    ]
    skipped = ", ".join(f"'{i}'" for i in others)
    await rig.chapter("hours", skipped=f"array[{skipped}]")
    await rig.turn("היי", ex(), replied("ביום ראשון?", SUNDAY))
    turn = await rig.turn("עוד משהו", ex(), replied("ביום ראשון?", SUNDAY))
    # asked a moment ago, but all this part has left: it stays, first (T237: beside
    # what is kept of other parts)
    assert sent(rig)[0] == SUNDAY
    assert turn.state == "replied" and turn.asked == SUNDAY and turn.fallback is None


async def test_a_fallbacks_asked_is_the_first_candidate_after_the_cooldown(
    rig: V2Rig,
) -> None:
    await rig.chapter("hours")
    await rig.turn("היי", ex(), replied("ביום ראשון?", SUNDAY))
    # the model asks the cooled question: not a candidate now, so the code's own
    # question stands, the next one
    turn = await rig.turn("תספורת 80", ex([PRICE_FACT]), replied("ביום ראשון?", SUNDAY))
    assert turn.fallback == "off_list" and turn.asked == MON


async def test_a_stored_fallbacks_asked_cools_that_requirement_on_the_next_turn(
    rig: V2Rig,
) -> None:
    """Q3: a refused reply is stored with the code's own question (`asked`); that
    question counts as asked for the cooldown."""
    await rig.chapter("hours")
    # the model asks what is not a candidate: the fallback asks the first one, Sunday
    first = await rig.turn("היי", ex(), replied("יש אתר?", "location.website"))
    assert (first.fallback, first.asked) == ("off_list", SUNDAY)
    await rig.turn("עוד משהו", ex(), replied("ביום שני?", MON))
    assert SUNDAY not in sent(rig)
