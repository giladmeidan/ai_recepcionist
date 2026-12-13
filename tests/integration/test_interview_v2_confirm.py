"""Rule C on a throwaway database and a scripted model (T235, steps 2 to 4).

The model is the scripted fake through the real runner, budget and `llm_calls` sink; a
plain v2 turn takes two replies (the extraction, then the REPLY). Step 2 (this file's
first half): THE OFFER. Code picks one eligible waiting suggestion and writes its line;
the reply call is told it as `<confirm_target alias="p1">`, the model's only part is a
lead-in, and what is stored is the lead-in, a line break and code's line.

Test data: a salon with one waiting suggestion from the website, "פן 130"."""

from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.modules.onboarding.prompts import REPLY_V2_VERSION, ReplyV4
from aibos_api.modules.proposals.suggest import Suggestion, suggest

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import Heard, extracted
from tests.integration.test_interview_v2 import (
    CITY,
    QUESTIONS,
    V2Rig,
    replied,
    reply_requests,
    rig,
    says,
    text_of,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "rig", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t235c_"
LEAD = "אם הבנתי נכון:"
LINE = "פן: מחיר 130 ₪ (מהאתר). לאשר?"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def website(**fields: Any) -> Suggestion:
    return Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "פן", "price_kind": "fixed", "price_amount": "130", **fields},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="פן 130 ש״ח",
    )


async def wait_for(rig: V2Rig, *suggestions: Suggestion) -> None:
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await suggest(session, rig.salon.id, list(suggestions))


def offering(text: str = LEAD, alias: str | None = "p1") -> Any:
    return replied(text, "none", confirms=alias)


# --- the offer (step 2) ------------------------------------------------------------


async def test_the_reply_is_told_the_one_suggestion_code_may_offer_and_its_line(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    await rig.turn("שלום", extracted(), offering())
    request = reply_requests(rig)[0]
    assert request.output_model is ReplyV4
    assert request.prompt_version == REPLY_V2_VERSION == "interview-reply-v4"
    assert f'<confirm_target alias="p1">{LINE}</confirm_target>' in text_of(request)


async def test_an_offer_is_stored_as_the_lead_in_and_codes_line_and_asks_nothing(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    heard = Heard()
    turn = await rig.turn("שלום", extracted(), offering(), sink=heard)
    assert (turn.state, turn.fallback, turn.asked) == ("replied", None, None)
    assert turn.reply == f"{LEAD}\n{LINE}"
    assert heard.texts[-1] == turn.reply  # the line is the last thing heard
    # nothing was approved by offering: the suggestion still waits
    assert [p["status"] for p in rig.proposals()] == ["proposed"]
    assert rig.salon.rows("services") == []


async def test_no_target_is_listed_when_nothing_is_eligible(rig: V2Rig) -> None:
    await rig.turn("שלום", extracted(), replied(QUESTIONS[0]))
    assert "<confirm_target" not in text_of(reply_requests(rig)[0])


async def test_a_model_that_names_an_alias_nobody_listed_gets_the_hint_instead(
    rig: V2Rig,
) -> None:
    turn = await rig.turn("שלום", extracted(), offering())
    assert (turn.reply, turn.fallback, turn.asked) == (None, "confirm_unlisted", CITY)


async def test_a_lead_in_that_asks_is_refused_and_the_line_is_never_shown(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    turn = await rig.turn("שלום", extracted(), offering("רוצים לאשר את זה?"))
    assert (turn.reply, turn.fallback) == (None, "lead_in")


async def test_the_same_offer_is_not_made_again_for_three_turns(rig: V2Rig) -> None:
    await wait_for(rig, website())
    first = await rig.turn("שלום", extracted(), offering())
    assert first.reply == f"{LEAD}\n{LINE}"
    for n in range(3):
        await rig.turn(f"עוד משהו {n}", extracted(), says("בסדר."))
        assert "<confirm_target" not in text_of(reply_requests(rig)[1 + n])
    await rig.turn("ועוד", extracted(), says("בסדר."))
    assert "<confirm_target" in text_of(reply_requests(rig)[4])
