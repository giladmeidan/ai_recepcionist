"""What the owner sets aside, on a throwaway database (T234, design 4.3).

Step 1: `sessions.pass_requirement`, the writer a decline of an optional question had
none of. In ONE statement it adds the id to `passed` and takes it out of `skipped` (the
table refuses an id in both), writes `onboarding.passed` only when it changed, and is
for the owner and the administrator only. A critical requirement, and one the setup
never asks, are a 422 and write nothing: those are put off with `skip`."""

import asyncio
import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.onboarding import agent, interview
from aibos_api.modules.onboarding import sessions as onboarding_sessions
from aibos_api.modules.onboarding.agent import run_turn_v2
from aibos_api.modules.onboarding.messages import begin_turn
from aibos_api.modules.onboarding.sessions import Skip
from aibos_api.modules.onboarding.status import read_status

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import (
    Rig,
    asked,
    candidates_sent,
    extracted,
    fact,
)
from tests.integration.test_interview_v2 import CITY, V2Rig, replied, reply_requests
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin what one refused reply does (T235 added a retry: it has its own
    tests, `test_interview_v2_retry.py`), so the retry is switched off here: no time is
    ever enough for one."""
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


DB_PREFIX = "t234s_"
EMAIL = "location.email"
FRIDAY = "hours.friday"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def lists(salon: Salon) -> list[str]:
    return salon.target.sql(
        "select skipped::text || '|' || passed::text "
        f"from public.onboarding_sessions where business_id = '{salon.id}'"
    )


def passed_events(salon: Salon) -> list[Any]:
    return [e for e in salon.events() if e[0] == "onboarding.passed"]


async def pass_it(
    salon: Salon, sessions: SessionFactory, requirement: str, user: Any = None
) -> Any:
    async with scope(sessions, user or salon.user.id) as session:
        return await onboarding_sessions.pass_requirement(
            session, salon.id, Skip(requirement=requirement)
        )


async def test_passing_an_optional_question_keeps_it_once_with_one_event(
    salon: Salon, sessions: SessionFactory
) -> None:
    first = await pass_it(salon, sessions, EMAIL)
    assert (first.passed, first.skipped) == ([EMAIL], [])
    assert passed_events(salon) == [("onboarding.passed", {"requirement": EMAIL})]
    before = (salon.rows("onboarding_sessions"), salon.events())
    again = await pass_it(salon, sessions, EMAIL)
    assert again.passed == [EMAIL]
    assert (salon.rows("onboarding_sessions"), salon.events()) == before


async def test_passing_what_was_put_off_moves_it_in_one_statement(
    salon: Salon, sessions: SessionFactory
) -> None:
    """In `skipped` first: after the pass it is only in `passed` (the table's check
    `passed && skipped` would have refused a plain append), the other put-off stays."""
    await salon.call("POST", "/onboarding/session", ok=200)
    salon.target.sql(
        "update public.onboarding_sessions set "
        f"skipped = array['{EMAIL}', '{FRIDAY}'] where business_id = '{salon.id}'"
    )
    done = await pass_it(salon, sessions, EMAIL)
    assert (done.skipped, done.passed) == ([FRIDAY], [EMAIL])
    assert len(passed_events(salon)) == 1


@pytest.mark.parametrize("requirement", [FRIDAY, "preferences.tone"])
async def test_a_critical_or_a_never_asked_requirement_is_refused_and_writes_nothing(
    salon: Salon, sessions: SessionFactory, requirement: str
) -> None:
    await salon.call("POST", "/onboarding/session", ok=200)
    before = (salon.rows("onboarding_sessions"), salon.events())
    with pytest.raises(AppError) as refused:
        await pass_it(salon, sessions, requirement)
    assert refused.value.status_code == 422
    assert (salon.rows("onboarding_sessions"), salon.events()) == before


async def test_pass_requirement_as_a_viewer_is_refused_and_writes_nothing(
    http: Any, throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    reader = Salon(http, throwaway, auth_users[0], "viewer")
    reader.target.sql(
        "insert into public.onboarding_sessions (business_id, state, chapter) "
        f"values ('{reader.id}', 'discovery', 'business')"
    )
    before = (reader.rows("onboarding_sessions"), reader.events())
    with pytest.raises(AppError) as refused:
        await pass_it(reader, sessions, EMAIL)
    assert refused.value.status_code == 403
    assert (reader.rows("onboarding_sessions"), reader.events()) == before


# --- the turn keeps what the owner sets aside -------------------------------------
#
# T234, design 4.3. The v2 turn's one write transaction, after the facts, nones and
# suggestions, keeps a set-aside the model proposed and `said.set_aside` accepted:
# a declined optional question goes to `passed`, a declined critical one and every
# "later" to `skipped`, never both, and never a Brain row, a none or a suggestion. What
# was kept is a `<recorded>` row of class `set_aside`; the reply may say "דילגתי" only
# with one.

CITY_PHONE_STREET = fact(
    "location",
    "בחיפה, הטלפון 04-9550123, ברחוב הגעתון 12",
    city="חיפה",
    phone="04-9550123",
    street="הגעתון 12",
)
PHONE = fact("location", "בחיפה, הטלפון 04-9550123", city="חיפה", phone="04-9550123")
DECLINE = "את המייל אני לא רוצה לתת עכשיו, תדלגו על זה"
WEBSITE = "location.website"


def aside(requirement: str, quote: str, why: str = "declined") -> dict[str, Any]:
    return {"requirement": requirement, "quote": quote, "why": why}


def ex(
    facts: list[dict[str, Any]] | None = None,
    set_aside: list[dict[str, Any]] | None = None,
    nones: list[dict[str, Any]] | None = None,
) -> Any:
    body = {
        "facts": facts or [],
        "nones": nones or [],
        "set_aside": set_aside or [],
        "like_days": [],
    }
    return scripted_reply(json.dumps(body, ensure_ascii=False))


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


def session_lists(rig: V2Rig) -> tuple[str, str]:
    """`skipped` and `passed` of the session, each as one comma-joined string."""
    (row,) = rig.salon.target.sql(
        "select coalesce(array_to_string(skipped, ','), '') || '|' || "
        "coalesce(array_to_string(passed, ','), '') "
        f"from public.onboarding_sessions where business_id = '{rig.salon.id}'"
    )
    skipped, passed = row.split("|")
    return skipped, passed


def events_of(rig: V2Rig, action: str) -> list[Any]:
    return [e[1] for e in rig.salon.events() if e[0] == action]


def candidates_of_request(request: Any) -> list[str]:
    body = request.messages[0].content
    block = body.split("<candidates>\n")[1].split("\n</candidates>")[0]
    return [line[2:].split(":")[0] for line in block.splitlines()]


def recorded_of_request(request: Any) -> str:
    body = request.messages[0].content
    return str(body.split("<recorded>\n")[1].split("\n</recorded>")[0])


def asked_ever(rig: V2Rig) -> list[str]:
    return rig.salon.target.sql(
        "select coalesce(asked, '') from public.onboarding_messages "
        f"where business_id = '{rig.salon.id}' and kind = 'reply' order by seq"
    )


async def test_a_decline_of_an_optional_question_is_passed_once_and_never_asked_again(
    rig: V2Rig,
) -> None:
    await rig.turn(
        "בחיפה, הטלפון 04-9550123, ברחוב הגעתון 12",
        ex([CITY_PHONE_STREET]),
        replied("נרשמו הפרטים.", "none"),
    )
    before = rig.brain_rows(), rig.proposals()
    assert session_lists(rig) == ("", "")
    declined = await rig.turn(
        DECLINE,
        ex(set_aside=[aside(EMAIL, "את המייל אני לא רוצה לתת")]),
        replied("בסדר, דילגתי על המייל.", "none"),
    )
    assert (declined.state, declined.fallback) == ("replied", None)
    assert session_lists(rig) == ("", EMAIL)
    # the audit event says it came from the chat (the owner's click leaves it out)
    assert events_of(rig, "onboarding.passed") == [
        {"requirement": EMAIL, "source": "interview_turn", "turn": 2}
    ]
    assert events_of(rig, "onboarding.skipped") == []
    # No Brain row, no none, no suggestion: a decline is not a fact.
    assert (rig.brain_rows(), rig.proposals()) == before
    row = recorded_of_request(reply_requests(rig)[-1])
    assert "r1 (set_aside): set aside (declined)" in row and "no row was written" in row
    for text in ("שלום", "עוד משהו", "אפשר שאלה"):
        await rig.turn(text, ex(), replied("בשמחה.", "none"))
    for request in reply_requests(rig)[1:]:
        assert EMAIL not in candidates_of_request(request)
    assert EMAIL not in asked_ever(rig)
    assert len(events_of(rig, "onboarding.passed")) == 1


async def test_a_later_is_put_off_with_nothing_written_to_the_brain(rig: V2Rig) -> None:
    await rig.begin()
    before = rig.brain_rows(), rig.proposals()
    turn = await rig.turn(
        "שישי עוד לא החלטנו",
        ex(set_aside=[aside("hours.friday", "שישי עוד לא החלטנו", "later")]),
        replied("בסדר, את שישי נשאיר לאחר כך. מה הכתובת?", "location.street"),
    )
    assert turn.state == "replied" and turn.fallback is None
    assert session_lists(rig) == ("hours.friday", "")
    assert events_of(rig, "onboarding.skipped") == [
        {"requirement": "hours.friday", "source": "interview_turn", "turn": 1}
    ]
    assert events_of(rig, "onboarding.passed") == []
    assert (rig.brain_rows(), rig.proposals()) == before


async def test_a_decline_of_a_critical_requirement_stays_on_the_publish_warning(
    rig: V2Rig, sessions: SessionFactory
) -> None:
    await rig.turn(
        "ביום שישי אנחנו לא רוצים לתת",
        ex(set_aside=[aside("hours.friday", "שישי אנחנו לא רוצים לתת")]),
        replied("בסדר. מה הכתובת?", "location.street"),
    )
    assert session_lists(rig) == ("hours.friday", "")  # put off, never passed
    async with scope(sessions, rig.salon.user.id) as session:
        status = await read_status(session, rig.salon.id)
    assert "hours.friday" in status.missing_critical


async def test_a_decline_never_costs_the_turn_its_facts(rig: V2Rig) -> None:
    turn = await rig.turn(
        "בחיפה, הטלפון 04-9550123, ואת המייל תדלגו",
        ex([PHONE], [aside(EMAIL, "ואת המייל תדלגו")]),
        replied("נרשם הטלפון. באיזה רחוב?", "location.street"),
    )
    assert turn.state == "replied" and len(turn.changes) == 1
    assert len(rig.salon.rows("business_locations")) == 1
    assert session_lists(rig) == ("", EMAIL)
    assert len(events_of(rig, "onboarding.passed")) == 1


async def test_a_decline_of_a_requirement_already_put_off_moves_it_and_keeps_the_facts(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", skipped=f"array['{EMAIL}', 'location.street']")
    turn = await rig.turn(
        "בחיפה, הטלפון 04-9550123, ואת המייל תדלגו",
        ex([PHONE], [aside(EMAIL, "ואת המייל תדלגו")]),
        replied("נרשם הטלפון. באיזה רחוב?", "location.street"),
    )
    assert turn.state == "replied" and len(turn.changes) == 1
    assert session_lists(rig) == ("location.street", EMAIL)  # one statement, no overlap
    assert len(events_of(rig, "onboarding.passed")) == 1


async def test_a_later_of_a_passed_requirement_is_dropped_and_the_facts_stay(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=f"array['{EMAIL}']")
    events_of_before = events_of(rig, "onboarding.passed")
    turn = await rig.turn(
        "בחיפה, הטלפון 04-9550123, ואת המייל עוד נחליט",
        ex([PHONE], [aside(EMAIL, "ואת המייל עוד נחליט", "later")]),
        replied("נרשם הטלפון. באיזה רחוב?", "location.street"),
    )
    assert turn.state == "replied" and len(turn.changes) == 1
    assert session_lists(rig) == ("", EMAIL)  # already out: not put off as well
    assert events_of(rig, "onboarding.passed") == events_of_before
    assert events_of(rig, "onboarding.skipped") == []
    assert "set_aside" not in recorded_of_request(reply_requests(rig)[-1])


async def test_a_decline_of_an_answered_requirement_is_dropped(rig: V2Rig) -> None:
    email = fact("location", "dana@salon.example", email="dana@salon.example")
    await rig.turn("dana@salon.example", ex([email]), replied("יש אתר?", WEBSITE))
    turn = await rig.turn(
        "את המייל לא רוצה לתת",
        ex(set_aside=[aside(EMAIL, "את המייל לא רוצה לתת")]),
        replied("יש אתר?", WEBSITE),
    )
    assert turn.state == "replied"
    assert session_lists(rig) == ("", "")  # answered before: nothing to set aside
    # and by this very message: the fact is in when the set-aside is judged
    again = await rig.turn(
        "dana@salon.example, ואת הכתובת תדלגו",
        ex([email], [aside("location.street", "ואת הכתובת תדלגו")]),
        replied("יש אתר?", WEBSITE),
    )
    assert again.state == "replied"
    other = await rig.turn(
        "ac@salon.example ולא רוצה לתת מייל",
        ex(
            [fact("location", "ac@salon.example", email="ac@salon.example")],
            [aside(EMAIL, "לא רוצה לתת מייל")],
        ),
        replied("יש אתר?", WEBSITE),
    )
    assert other.state == "replied"
    assert session_lists(rig) == ("", "location.street")  # not the answered email


async def test_a_message_that_gives_and_declines_the_email_keeps_the_email(
    rig: V2Rig,
) -> None:
    """R2, criterion 5: on a fresh business, ONE message gives the email and declines
    it. The fact is in when the set-aside is judged, so nothing is passed."""
    email = fact(
        "location",
        "בחיפה, dana@salon.example",
        city="חיפה",
        email="dana@salon.example",
    )
    turn = await rig.turn(
        "בחיפה, dana@salon.example. ואת המייל לא רוצה לתת",
        ex([email], [aside(EMAIL, "ואת המייל לא רוצה לתת")]),
        replied("מה הטלפון?", "location.phone"),
    )
    assert turn.state == "replied" and len(turn.changes) == 1
    assert session_lists(rig) == ("", "")
    assert events_of(rig, "onboarding.passed") == []
    assert events_of(rig, "onboarding.skipped") == []
    assert rig.salon.target.sql(
        "select email from public.business_locations "
        f"where business_id = '{rig.salon.id}'"
    ) == ["dana@salon.example"]


async def test_a_passed_requirement_is_reopened_by_complete(rig: V2Rig) -> None:
    await rig.turn(
        DECLINE,
        ex(set_aside=[aside(EMAIL, "את המייל אני לא רוצה לתת")]),
        replied("בסדר. יש אתר לסלון?", WEBSITE),
    )
    assert session_lists(rig) == ("", EMAIL)
    await rig.chapter("ready", passed=f"array['{EMAIL}']")
    body = {"from_chapter": "ready", "to_chapter": "business", "requirement": EMAIL}
    done = (
        await rig.salon.call("POST", "/onboarding/session/state", body, ok=200)
    ).json()
    assert (done["skipped"], done["passed"]) == ([], [])
    await rig.turn("שלום", ex(), replied("מה כתובת המייל?", EMAIL))
    assert candidates_of_request(reply_requests(rig)[-1])[0] == EMAIL


# --- atomicity, with a set-aside in the plan ----------------------------------------


async def test_a_v2_turn_that_fails_half_way_keeps_no_set_aside(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("PRIVATE-EXCEPTION-TEXT")

    await rig.begin()
    # the last statement of the write, after the set-aside was kept
    monkeypatch.setattr(interview, "read_changes", broken)
    before = rig.brain_rows(), rig.proposals(), rig.salon.events()
    turn = await rig.turn(
        "בחיפה, הטלפון 04-9550123, ואת המייל תדלגו",
        ex([PHONE], [aside(EMAIL, "ואת המייל תדלגו")]),
        replied("יש אתר?", WEBSITE),
    )
    assert (turn.state, turn.failure_code) == ("failed", "internal_error")
    assert session_lists(rig) == ("", "")
    assert (rig.brain_rows(), rig.proposals(), rig.salon.events()) == before


async def test_a_failure_after_a_put_off_rolls_the_put_off_back(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q2: the twin that fails AFTER a `skip` (a "later"), not after a pass."""

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("PRIVATE-EXCEPTION-TEXT")

    await rig.begin()
    monkeypatch.setattr(interview, "read_changes", broken)
    before = rig.brain_rows(), rig.proposals(), rig.salon.events()
    turn = await rig.turn(
        "שישי עוד לא החלטנו",
        ex(set_aside=[aside(FRIDAY, "שישי עוד לא החלטנו", "later")]),
        replied("יש אתר?", WEBSITE),
    )
    assert (turn.state, turn.failure_code) == ("failed", "internal_error")
    assert session_lists(rig) == ("", "")
    assert (rig.brain_rows(), rig.proposals(), rig.salon.events()) == before


async def test_a_second_later_for_the_same_day_writes_no_second_event(
    rig: V2Rig,
) -> None:
    later = ex(set_aside=[aside(FRIDAY, "שישי עוד לא החלטנו", "later")])
    await rig.turn(
        "שישי עוד לא החלטנו", later, replied("מה הכתובת?", "location.street")
    )
    await rig.turn(
        "שישי עוד לא החלטנו",
        ex(set_aside=[aside(FRIDAY, "שישי עוד לא החלטנו", "later")]),
        replied("מה הרחוב?", "location.street"),
    )
    assert session_lists(rig) == (FRIDAY, "")
    assert len(events_of(rig, "onboarding.skipped")) == 1


async def test_a_v2_turn_closed_between_its_claim_and_its_write_keeps_no_set_aside(
    rig: V2Rig,
) -> None:
    script = rig.model._script
    send = script.send

    async def late(request: Any, model: str) -> Any:
        found = await send(request, model)
        if request.purpose == "interview_extract":
            async with rig.scope()() as session:
                await begin_turn(
                    session, rig.salon.id, uuid.uuid4(), "עוד", stale_seconds=0
                )
        return found

    script.send = late  # type: ignore[method-assign]
    turn = await rig.turn(
        DECLINE,
        ex(set_aside=[aside(EMAIL, "את המייל אני לא רוצה לתת")]),
        replied("יש אתר?"),
    )
    assert (turn.state, turn.failure_code) == ("failed", "interrupted")
    assert session_lists(rig) == ("", "")
    assert events_of(rig, "onboarding.passed") == []


# a turn deadline the scripted extract always meets, even on a slow CI runner
DEADLINE = 3.0


async def test_the_deadline_never_cuts_a_v2_write_so_the_set_aside_is_kept(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = onboarding_sessions.pass_requirement

    async def passing(*args: Any, **kwargs: Any) -> Any:
        # the write has begun when this runs and outlives the deadline, so the turn
        # times out after the write, never before it, however slow the runner
        await asyncio.sleep(DEADLINE + 0.5)
        return await real(*args, **kwargs)

    monkeypatch.setattr(interview, "pass_requirement", passing)
    rig.model.add(ex(set_aside=[aside(EMAIL, "את המייל אני לא רוצה לתת")]))
    rig.model.add(replied("יש אתר?", WEBSITE))
    await rig.begin()
    turn = await run_turn_v2(
        rig.scope(),
        rig.model,
        salon_catalog(),
        rig.salon.id,
        uuid.uuid4(),
        DECLINE,
        deadline_seconds=DEADLINE,
        cap=None,
    )
    assert (turn.state, turn.failure_code) == ("failed", "turn_timeout")
    assert session_lists(rig) == ("", EMAIL)  # committed, never half
    assert len(events_of(rig, "onboarding.passed")) == 1


# --- the reply says only what was set aside ------------------------------------------


async def test_a_set_aside_row_lets_the_reply_say_it_skipped(rig: V2Rig) -> None:
    turn = await rig.turn(
        DECLINE,
        ex(set_aside=[aside(EMAIL, "את המייל אני לא רוצה לתת")]),
        replied("בסדר, דילגתי על המייל. באיזו עיר הסלון?", CITY),
    )
    assert (turn.state, turn.fallback) == ("replied", None)
    assert turn.reply == "בסדר, דילגתי על המייל. באיזו עיר הסלון?"


async def test_without_a_row_the_same_words_are_refused_and_the_answer_stays(
    rig: V2Rig,
) -> None:
    for one in (
        ex([PHONE]),  # the model proposed nothing
        ex([PHONE], [aside(EMAIL, "לא רוצה לתת")]),  # a quote the message lacks
    ):
        turn = await rig.turn(
            "בחיפה, הטלפון 04-9550123, ואת המייל נשאיר",
            one,
            replied("בסדר, דילגתי על המייל. באיזה רחוב?", "location.street"),
        )
        assert (turn.state, turn.reply, turn.fallback) == (
            "replied",
            None,
            "ungrounded",
        )
        assert turn.asked == "location.street"
    assert session_lists(rig) == ("", "")
    assert events_of(rig, "onboarding.passed") == []


async def test_v1_honours_passed_and_skipped_written_by_a_v2_turn(rig: V2Rig) -> None:
    await rig.turn(
        "ואת המייל תדלגו, ושישי עוד נחליט",
        ex(
            set_aside=[
                aside(EMAIL, "ואת המייל תדלגו"),
                aside("hours.friday", "ושישי עוד נחליט", "later"),
            ]
        ),
        replied("בסדר. יש אתר לסלון?", WEBSITE),
    )
    assert session_lists(rig) == ("hours.friday", EMAIL)
    await Rig.turn(rig, "היי", extracted(), asked())
    assert EMAIL not in candidates_sent(rig)
    await rig.chapter("later")
    await Rig.turn(rig, "עוד", extracted(), asked("hours.friday", "מה בשישי?"))
    assert candidates_sent(rig) == ["hours.friday"]  # put off: asked only in `later`
